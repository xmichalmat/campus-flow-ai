import json
import os
import tempfile
from pathlib import Path


def atomic_json(path,value):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name,dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            json.dump(__import__('campusflow.security',fromlist=['redact']).redact(value),stream,ensure_ascii=False,sort_keys=True,indent=2)
            stream.write('\n');stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def append_jsonl(path,value):
    with Path(path).open('a') as stream:
        stream.write(json.dumps(__import__('campusflow.security',fromlist=['redact']).redact(value),ensure_ascii=False,sort_keys=True)+'\n')
        stream.flush()
