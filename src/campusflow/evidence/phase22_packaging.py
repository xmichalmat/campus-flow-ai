"""Document observed Phase 2.2 results and build two independently scanned archives."""
from datetime import datetime
import csv
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import shutil
import zipfile
from zoneinfo import ZoneInfo

from campusflow.audit import atomic_json
from campusflow.domain.loader import load, schedule, source_integrity
from campusflow.validation.validator import validate_complete
from campusflow.benchmark.scenarios import load_case
from campusflow.providers.router import PROMPT_VERSION
from .archive import scan_files

PROJECT=Path(__file__).resolve().parents[3]
ROOT=PROJECT/'report-evidence-phase2.2'
PORTABLE=PROJECT/'integrations/llm_http_templates'


def read(path): return json.loads(Path(path).read_text())
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_preservation():
    before=read(ROOT/'prior-evidence-hashes.json')
    actual={str(p.relative_to(PROJECT)) for p in (PROJECT/'report-evidence').rglob('*') if p.is_file()}
    changed=[name for name,digest in before.items() if not (PROJECT/name).is_file() or sha(PROJECT/name)!=digest]
    assert actual==set(before), 'prior evidence file inventory changed'
    assert not changed, 'prior evidence bytes changed'
    assert source_integrity(), 'canonical source hash changed'
    return {'previous_evidence_files':len(before),'all_previous_bytes_unchanged':True,
            'canonical_sources_unchanged':True,'source_sha256':{n:sha(PROJECT/n) for n in ['final.md','planner-prompt.md','buildings.md','subject-sets.md']}}


def files_under(root):
    result=[]
    for p in sorted(root.rglob('*')):
        if p.is_symlink(): raise ValueError('symlinks forbidden in delivery')
        if not p.is_file(): continue
        parts=p.relative_to(root).parts
        if any(x in ['.venv','__pycache__','.pytest_cache','build','dist'] or x.endswith('.egg-info') for x in parts): continue
        if p.name in ['.env','authorization.local.json'] or p.suffix in ['.pyc','.lock','.zip','.gguf','.safetensors']: continue
        result.append(p)
    return result


def archive(root,destination,prefix):
    files=files_under(root)
    findings=scan_files([(str(p.relative_to(root)),p.read_bytes()) for p in files])
    if findings:
        atomic_json(ROOT/'secret-scan-failure.json',{'passed':False,'findings':findings})
        raise ValueError('secret scan failed; no archive created')
    temp=destination.with_suffix('.tmp')
    try:
        with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
            for p in files: z.write(p,prefix+'/'+str(p.relative_to(root)))
        with zipfile.ZipFile(temp) as z:
            assert z.testzip() is None
            assert not scan_files([(n,z.read(n)) for n in z.namelist()])
            assert all(not n.endswith('/.env') and '/.venv/' not in n for n in z.namelist())
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)
    return {'name':destination.name,'files':len(files),'bytes':destination.stat().st_size,
            'sha256':sha(destination),'crc_valid':True,'uncompressed_member_secret_scan_passed':True}


def copy_reproduction():
    dest=ROOT/'reproduction'
    for name in ['src','tests','config','tools','data','docs']:
        for p in files_under(PROJECT/name):
            if p.suffix not in ['.py','.toml','.json','.md','.txt','.csv']: continue
            target=dest/p.relative_to(PROJECT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
    for name in ['README.md','pyproject.toml','requirements-lock.txt','.env.example','.gitignore','final.md','planner-prompt.md','buildings.md','subject-sets.md']:
        shutil.copy2(PROJECT/name,dest/name)
    # Reproduction has the same local integration path as the repository.
    for p in files_under(PORTABLE):
        target=dest/'integrations/llm_http_templates'/p.relative_to(PORTABLE)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)


def observations():
    bench=read(ROOT/'benchmark.json');manifest=read(ROOT/'run-manifest.json');c=load()
    verified=[]
    for row in bench['rows']:
        path=ROOT/next(e['path'] for e in manifest['pilots'] if e['run_id']==row['run_id'])
        final=schedule(path/'final_draft.json');validation=validate_complete(c,final)
        assert validation.as_dict()==row['global_validation']
        if row['status']=='COMMITTED':
            assert validation.valid and len(final)==52
            assert schedule(path/'schedule.json')==final
            verified.append(row['run_id'])
        else: assert not (path/'schedule.json').exists()
        calls=[json.loads(l) for l in (path/'provider_calls.jsonl').read_text().splitlines()] if (path/'provider_calls.jsonl').exists() else []
        invocations=[{'agent':x.get('agent_id'),**x['response']} for x in calls if 'response' in x]
        row['actual_invocations']=invocations
        row['llm_inference_time_s']=sum(x.get('latency_s') or 0 for x in invocations)
        row['configured_provider_count']=4 if row['experiment_id']=='P04' else None
        row['actual_provider_count']=len({x['requested_provider'] for x in invocations})
        row['priority_lock_exceptions']=row['priority_exceptions']
        row['priority_check_scope']='existing priority locks and independent patch validation; zero exceptions is not proof of a globally optimal ranking'
        commits=[x for x in [json.loads(l) for l in (path/'messages.jsonl').read_text().splitlines()] if x['message_type']=='COMMIT']
        committed_ids={cid for x in commits for cid in x['payload']['candidate_ids']}
        row['first_ranked_candidate_committed']=sum(bool(x['ranked_candidate_ids']) and x['ranked_candidate_ids'][0] in committed_ids for x in calls if x.get('event_type')=='ranking_validated')
        atomic_json(path/'observed-metrics.json',row)
    atomic_json(ROOT/'benchmark.json',bench)
    fields=['experiment_id','run_id','kind','status','initial_conflicts','final_conflicts','rounds','moved_blocks','proposals_committed','proposals_rejected','calls','solver_runtime_including_model_build_s','llm_inference_time_s','elapsed_s','priority_lock_exceptions','actual_provider_count','termination_reason','initial_hash']
    with (ROOT/'benchmark.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fields,extrasaction='ignore');writer.writeheader();writer.writerows(bench['rows'])
    return bench,manifest,verified


def verify_all_exports():
    c=load();records=[]
    for category in ['pilots','offline-start','offline-smoke']:
        for path in sorted((ROOT/category).rglob('metadata.json')):
            meta=read(path)
            if meta['status']!='COMMITTED': continue
            cc=load_case(c,meta['scenario'])[0] if meta.get('scenario') else c
            assignments=schedule(path.parent/'schedule.json')
            validation=validate_complete(cc,assignments)
            assert validation.valid and len(assignments)==52
            records.append({'run_id':meta['run_id'],'category':category,'scenario':meta.get('scenario'),'valid':True,'events':52})
    result={'all_valid':True,'committed_count':len(records),'runs':records}
    atomic_json(ROOT/'all-exports-revalidation.json',result)
    return result


def documents(bench,manifest,preserved,verified):
    rows=bench['rows'];old=read(PROJECT/'report-evidence/benchmark.json')['rows']
    comparison=[{k:r.get(k) for k in ['experiment_id','run_id','status','initial_conflicts','final_conflicts','rounds','moved_blocks','elapsed_s','initial_hash']} for r in old if r['experiment_id'] in ['E04','E05']]
    comparison.extend({k:r.get(k) for k in ['experiment_id','run_id','status','initial_conflicts','final_conflicts','rounds','moved_blocks','elapsed_s','initial_hash']} for r in rows if r['experiment_id'] in ['P01','P04'])
    atomic_json(ROOT/'baseline-comparison.json',{'rows':comparison,'same_initial_hash':len({r['initial_hash'] for r in comparison})==1,'controlled_causal_improvement_established':False})
    stamp=datetime.now(ZoneInfo('Europe/Prague')).isoformat()
    versions={p:importlib.metadata.version(p) for p in ['campusflow','llm-http-templates','ortools','pydantic','httpx','pytest']}
    environment={'timestamp':stamp,'python':platform.python_version(),'platform':platform.platform(),'versions':versions,'prompt_version':PROMPT_VERSION,'git_commit':None,'reason':'no Git repository present'}
    atomic_json(ROOT/'environment-sanitized.json',environment)
    for row in rows:
        path=ROOT/next(e['path'] for e in manifest['pilots'] if e['run_id']==row['run_id'])
        atomic_json(path/'software-versions.json',environment)
    ledger=read(ROOT/'session-ledger.json')
    manifest.update(complete=True,timestamp=stamp,preservation=preserved,independently_revalidated_committed_runs=verified,
        software=environment,gemini={'status':'TEMPORARILY_UNAVAILABLE','reason':'PROVIDER_OVERLOADED','new_inference_attempts':0},
        cumulative_cloud_attempts=ledger['attempts'],cumulative_total=ledger['total'],
        account_confirmation='account-confirmations.json',outbound_review='provider-tests/outbound-review.json',
        portable_tests='portable-library-tests.txt',isolated_tests='portable-independent-tests.txt')
    atomic_json(ROOT/'run-manifest.json',manifest)
    provider_rows=read(ROOT/'provider-tests/results.json')
    table=['| Provider | Test | Výsledek | HTTP | Latence s | Vstup/výstup tokenů |','|---|---|---|---:|---:|---|']
    for r in provider_rows:
        if r['provider']=='gemini': continue
        q=r.get('response',{})
        duration=q.get('duration_s',q.get('latency_s'))
        table.append(f"| {r['provider']} | {r['test']} | {r['status']} | {q.get('http_status',r.get('http_status','—'))} | {round(duration,3) if duration is not None else '—'} | {q.get('input_tokens')}/{q.get('output_tokens')} |")
    (ROOT/'provider-tests/summary.md').write_text('# Živé provider testy\n\n'+'\n'.join(table)+'\n\nOllama opakovaný samostatný lokální smoke: PASS, viz local-regression-retry.json.\nGemini: TEMPORARILY_UNAVAILABLE / PROVIDER_OVERLOADED, nula nových volání.\nChybějící usage je null; starší chybový wrapper některé hodnoty nezachoval.\nPředchozí chyby a routerové záznamy jsou v before-fixes/ a router-calls-before-compact.json.\n')
    (ROOT/'implementation-changes.md').write_text('''# Implementační změny Phase 2.2

- Samostatný instalovatelný Python balíček, pět přenositelných JSON šablon a zabalené resources.
  Typované placeholdery, registry, allowlist modelů, CLI list/render/smoke, příklady a testy.
- CampusFlow FreeAdapter.generate používá společný Renderer/HTTPClient. Modelové rozhodnutí
  stále ověřuje striktní schema, revizi a přesnou permutaci solverových kandidátů; změny dále
  kontroluje původní protokol, transakční board a nezávislý validátor. Žádná změna solveru.
- Cloudflare inference nyní native /ai/run/ s přesným uživatelským modelem Llama. Native
  result.response a usage se normalizují; reported backend ID se uchovává odděleně.
- OpenRouter přesný Nemotron :free, žádný response_format. Referenční šablona reasoning=true,
  explicitní experimentální profil false po chybě chybějící finální odpovědi.
- Gemini automaticky TEMPORARILY_UNAVAILABLE, volitelný explicitní jednorázový health check
  v přenositelné CLI. S3 v dočasném profilu používá vlastní kontext lokální Ollamy.
- Celkový deadline zahrnuje preflight/HTTP. Rozlišené transportní, timeout, HTTP, parse,
  missing-final a policy chyby; usage i finish_reason chybového výstupu zůstávají zachovány.
- Nový ledger přebírá staré počty. Známý Retry-After umožňuje obnovu, neznámý kvótový reset
  zůstává blokovaný. Timeout/503 má omezené opakování a jeden probe po cooldownu; auth/billing
  se tímto způsobem neobnovuje. Změna payloadu smí explicitně odblokovat response/model chybu.
- API klíče pouze z env; CF aliasy hlásí konflikt bez hodnot. Host/path/model allowlist,
  loopback Ollama, žádné redirecty/proxy z env, žádné nástroje nebo placené varianty.
- Původní zdroje a report-evidence zůstaly beze změny. Soukromý .env nebyl přepsán.
''')
    (ROOT/'findings.md').write_text('''# Zjištění a omezení

Cloudflare: uživatelský native Llama request prošel minimálním testem i konverzací. Původní
GLM timeout neprokazuje chybu samotného endpointu: při obnově se současně změnil model i
endpoint. První ranking měl HTTP 200, ale aplikace chybně odmítla reported model
@cf/meta/llama-3.3-70b-instruct-sd jako odlišný od požadovaného fp8-fast. Oprava zachovává
požadovaný allowlistovaný endpoint i skutečně hlášený backend; toto není důkaz shodných vah.
Opakovaný ranking i P02 prošly. Oba testy byly nezávisle ověřeny, nikoli pouze HTTP 200.

OpenRouter: předchozí Gemma konfigurace selhala při požadavku na vynucený response_format.
Nová Nemotron free šablona jej neposílá. Referenční strawberry test s reasoning=true vrátil
smysluplnou odpověď 3; reasoning=false bylo samostatně ověřeno. První ranking skončil
MISSING_FINAL_RESPONSE při omezeném výstupu. Po explicitním vypnutí reasoning přišel platný
JSON, avšak pořadí preferovalo přesun P před V, v rozporu s instrukcí i vlastním vysvětlením.
Jde o SEMANTIC_FAILURE, nikoli úspěšný prioritní test. Nízký limit/reasoning je hypotéza pro
chybějící finální odpověď, ne izolovaně dokázaná příčina. Schválený soubor pojmenovaný
compact-nemotron-review.json obsahuje skutečný plný serializovaný kontext/schema; označení
compact se vztahuje k vypnutí reasoning, nikoli k prokázané redukci vstupních polí.

P03 použil Nemotron k platnému pořadí lokálních solverových oprav a přijal první kandidát
při limitu jedné kombinace; audit propojuje ranking s COMMIT. To dokládá účast v rozhodnutí,
nikoli obecnou spolehlivost modelu nebo zlepšení oproti deterministické policy.

Groq smoke a P04 prošly. Ollama měla první síťovou chybu, následný lokální smoke i P04
prošly. Gemini nebylo automaticky voláno; přetížení je explicitní pozorování uživatele,
nikoli nově ověřený stav serveru nebo důkaz chybného klíče.

P01 a P04 sdílejí přesný původní E02 initial hash; oba 15 → 7 konfliktů, 6 přesunů a 3 kola.
P04: pět agentů nakonfigurovaných pro čtyři providery, skutečně voláni S5/OpenRouter,
S1/Ollama a S2/Groq; S3/S4 neměli inference. Žádné tvrzení o pěti providerech ani o výhodě LLM.
Starší opravená lokální Qwen baseline E05-v5 také 15 → 7 (97.39 s), P01 5.81 s a P04 46.43 s.
Jednotlivá časová měření z různých běhů nejsou kontrolovaný statistický odhad zrychlení.

P05 jsou simulované výjimky (timeout a 429), nikoli skutečné výpadky. Oba běhy skončily
PROVIDER_ERROR bez přesunu a bez potvrzeného exportu. Všechny COMMITTED piloty mají 52
unikátních eventů a prošly opětovnou nezávislou validací. Neúspěšné drafty zůstaly v auditu.

Nulový rozpočet je vynucen allowlistem, nulovými OpenRouter cenami, účtovým potvrzením,
počty a zákazem placených variant/fallbacku. Není nezávislým auditem faktur. Reported cost
zůstává null, pokud jej provider neposkytl. Kumulativní historie nebyla nulována.
Ověření cen/účtů záměrně expiruje; v jiném dni je nutná nová kontrola a potvrzení.
Přenositelný klient nemá vlastní session ledger ani retry; hostující aplikace je musí dodat.
''')
    ptable=['| Pilot | Stav | Konflikty | Kola | Přesuny | LLM volání | Čas s |','|---|---|---|---:|---:|---:|---:|']
    for r in rows: ptable.append(f"| {r['experiment_id']} | {r['status']} | {r['initial_conflicts']} → {r['final_conflicts']} | {r['rounds']} | {r['moved_blocks']} | {r['calls']} | {r['elapsed_s']:.2f} |")
    tests=(ROOT/'portable-library-tests.txt').read_text().splitlines()[-1]
    core=(ROOT/'campusflow-tests-after.txt').read_text().splitlines()[-1]
    (ROOT/'summary.md').write_text('# CampusFlow Phase 2.2 — výsledky\n\n'+
        'Hotovo: přenositelná knihovna, refaktor inference, ověření API, piloty, dokumentace a archivy.\n\n'+
        f'Testy knihovny: {tests}. CampusFlow: {core}. Samostatná kopie bez importu CampusFlow/ORTools prošla stejnými testy; wheel obsahuje všech pět šablon.\n\n'+
        'Cloudflare, OpenRouter, Groq a lokální Ollama mají skutečné úspěšné HTTP odpovědi. Nemotron má zachovaný neúspěšný prioritní test. Gemini zůstalo přetížené dle uživatele, bez nových volání.\n\n'+
        '\n'.join(ptable)+'\n\nP02/P03: jeden platný přesun V, P zachováno; první LLM kandidát byl potvrzen a rozvrh nezávisle validován. P04 skutečně použil tři providery ze čtyř nakonfigurovaných. P01/P04 uvázly shodně; přínos LLM neprokázán. P05 je simulace.\n\n'+
        f'Kumulativní cloud počty: {ledger["attempts"]}, celkem {ledger["total"]}; limity 15/provider a 60 celkem dodrženy. Gemini má 3 historické pokusy, 0 nových.\n\n'+
        f'Zachováno všech {preserved["previous_evidence_files"]} původních souborů evidence i čtyři zdrojové dokumenty. Soukromý .env se neexportuje. Závěrečné kontroly archivů jsou v secret-scan.json a delivery-manifest-phase2.2.json vedle ZIPů.\n\n'+
        'Přesné verze, konfigurace, prompty, skutečné chyby, účast providerů a tokeny jsou v run-manifest.json, provider-tests/ a pilots/. Další detaily a omezení: findings.md.\n')
    (ROOT/'next-steps.md').write_text('''# Další kroky

1. Před dalším cloud během znovu ověřit účtové plány a model eligibility; rozpočet $0,
   původní počty a zákaz fallbacku zachovat. Neprovádět další běhy pouze kvůli lepšímu výsledku.
2. Nemotron prioritní inverzi použít jako pevný regresní eval; samostatně zkoumat vstupní
   reprezentaci/omezení výstupu, až po novém schválení konkrétního experimentu.
3. Uvázlý monotónní protokol analyzovat nad uloženými komponentami. Nezaměňovat lokální
   nedostatek oprav za důkaz globální neproveditelnosti. Změnu policy porovnat offline.
4. Gemini pouze na výslovný pokyn jednou health-check; pak nově ověřit pět-provider profil.
5. Přenositelný balíček zkopírovat do jiného projektu a použít jeho vlastní klíče; instrukce
   níže. Cenové/účtové autorizace se nepřenášejí automaticky.

```bash
unzip llm-http-templates-portable.zip
cd llm-http-templates-portable
python3 -m venv .venv
source .venv/bin/activate
python -m pip install '.[test]'
cp .env.example .env
# Klíče doplnit lokálně; účet/datum ověřit v authorization.local.json.
cp config/authorization.example.json authorization.local.json
python -m llm_http_templates.cli list
python -m llm_http_templates.cli render --provider cloudflare --dry-run
python -m llm_http_templates.cli smoke --provider openrouter --model nvidia/nemotron-3.5-lightning:free --authorization authorization.local.json
pytest -q
```

Offline reprodukce celého projektu z reproduction/:
```bash
python -m pip install -e integrations/llm_http_templates
python -m pip install -e '.[dev]'
pytest -q tests integrations/llm_http_templates/tests
python -m campusflow validate-data
python -m campusflow demo --mode multi-rule --scenario N1
```
Živá reprodukce potřebuje uložený původní E02 initial draft a ledger v novém archivu;
P01/P04 mají jeho přesnou kopii. tools/phase22.py v původním checkoutu čte historický
manifest, který zůstává beze změny. Neexportované klíče a nová autorizace jsou nutné.
''')
    plan=ROOT/'implementation-plan.md'
    text=plan.read_text().split('\n## Completion evidence')[0]
    plan.write_text(text+'\n## Completion evidence\n\nSteps 1–7 executed. See before/after test logs, portable-independent-tests.txt, wheel proof,\nprovider-tests, all six pilot runs, final offline demo/18-run smoke, preservation-verification.json\nand secret-scan.json. Failed semantic/provider checks and unresolved negotiations are retained.\n')


def package():
    preserved=verify_preservation()
    atomic_json(ROOT/'preservation-verification.json',preserved)
    bench,manifest,verified=observations()
    exports=verify_all_exports()
    manifest['all_committed_exports_revalidated']=exports
    documents(bench,manifest,preserved,verified)
    copy_reproduction()
    portable=archive(PORTABLE,PROJECT/'llm-http-templates-portable.zip','llm-http-templates-portable')
    atomic_json(ROOT/'secret-scan.json',{'passed':True,'method':'exact local private credential/account values and credential/auth/URL patterns; archives rescanned after ZIP construction','portable_archive':portable,'findings':[]})
    files=[p for p in files_under(ROOT) if p.name!='file-manifest.json']
    atomic_json(ROOT/'file-manifest.json',{'files':[{'path':str(p.relative_to(ROOT)),'sha256':sha(p),'bytes':p.stat().st_size} for p in files]})
    evidence=archive(ROOT,PROJECT/'campusflow-report-evidence-phase2.2.zip','report-evidence-phase2.2')
    assert verify_preservation()==preserved
    atomic_json(PROJECT/'delivery-manifest-phase2.2.json',{'archives':[portable,evidence],'preservation':preserved})
    print(json.dumps({'archives':[portable,evidence],'validated_committed_pilots':len(verified),'previous_evidence_preserved':True},indent=2))


if __name__=='__main__': package()
