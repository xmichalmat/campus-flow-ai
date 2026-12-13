"""Build a reproducible evidence bundle only after exact-secret and pattern scans pass."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import zipfile
from zoneinfo import ZoneInfo
from campusflow.audit import atomic_json
from campusflow.security import read_dotenv,SECRET_NAMES,KNOWN_SECRETS

PATTERNS=[re.compile(rb'gsk_[A-Za-z0-9]{24,}'),re.compile(rb'AIza[A-Za-z0-9_-]{30,}'),
          re.compile(rb'sk-or-v1-[A-Za-z0-9]{24,}'),re.compile(rb'cfut_[A-Za-z0-9_-]{24,}'),
          re.compile(rb'(?i)Authorization:\s*Bearer\s+[A-Za-z0-9_.-]{24,}'),
          re.compile(rb"""https?://[^\s/:"']+:[^\s/@"']+@""")]


def scan_files(files):
    # Values remain only in local memory. Findings contain paths, never matching strings.
    env=read_dotenv()
    secrets={v.encode() for k,v in env.items() if k in SECRET_NAMES and v}
    findings=[]
    for name,body in files:
        if any(s in body for s in secrets): findings.append({'file':name,'type':'exact_local_secret'})
        for pattern in PATTERNS:
            for match in pattern.finditer(body):
                # Literal public fake credentials used solely to test URL redaction.
                if '/tests/' in '/'+name and match.group() in [b'https://'+b'a:b@',b'https://'+b'user:password@']: continue
                findings.append({'file':name,'type':'credential_pattern'})
                break
    return findings


def archive(root='report-evidence',output='campusflow-report-evidence.zip'):
    root=Path(root);project=root.resolve().parent
    # Ship only explicitly selected code/config/source documents, never workspace traversal.
    for directory in ['src','tests','config','tools','data','docs']:
        for p in (project/directory).rglob('*'):
            if p.is_file() and p.suffix in ['.py','.toml','.json','.md','.txt','.csv'] and '__pycache__' not in p.parts:
                target=root/'reproduction'/p.relative_to(project);target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(p,target)
    for name in ['README.md','pyproject.toml','requirements-lock.txt','.gitignore','.env.example']:
        target=root/'reproduction'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(project/name,target)
    for name in ['final.md','planner-prompt.md','buildings.md','subject-sets.md']:
        target=root/'specifications'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(project/name,target)
        shutil.copy2(project/name,root/'reproduction'/name)
    files=[]
    for p in sorted(root.rglob('*')):
        if not p.is_file(): continue
        if p.is_symlink(): raise ValueError('evidence symlinks are forbidden')
        if p.name=='.env' or '.venv' in p.parts or p.suffix in ['.gguf','.safetensors','.bin','.zip','.pyc','.lock']:
            continue
        files.append(p)
    findings=scan_files([(str(p.relative_to(root)),p.read_bytes()) for p in files])
    if findings:
        atomic_json(root/'secret-scan.json',{'passed':False,'findings':findings})
        raise ValueError('secret scan failed; archive not created; inspect paths in secret-scan.json')
    atomic_json(root/'secret-scan.json',{'passed':True,'scanned_files':len(files),
        'method':'exact values from private .env + credential/auth/credential-URL patterns; no matched values exported',
        'findings':[],'timestamp':datetime.now(ZoneInfo('Europe/Prague')).isoformat()})
    files=[p for p in files if p.name not in ['file-manifest.json','secret-scan.json']]+[root/'secret-scan.json']
    atomic_json(root/'file-manifest.json',{'files':[{'path':str(p.relative_to(root)),
        'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for p in files]})
    files.append(root/'file-manifest.json')
    output=Path(output)
    temp=output.with_suffix('.tmp')
    try:
        with zipfile.ZipFile(temp,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for p in files: z.write(p,'report-evidence/'+str(p.relative_to(root)))
        with zipfile.ZipFile(temp) as z:
            assert all(not n.endswith('/.env') and '/.venv/' not in n for n in z.namelist())
            final_findings=scan_files([(n,z.read(n)) for n in z.namelist()])
            if final_findings: raise ValueError('archive content secret scan failed')
            assert z.testzip() is None
        temp.replace(output)
    finally:
        if temp.exists(): temp.unlink()
    print('Evidence archive created and rescanned:',str(output.resolve()))
    return output
