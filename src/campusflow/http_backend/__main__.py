"""Explicit local host bootstrap and single-process HTTP launch."""
import argparse
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

import uvicorn

from campusflow.phase6_6.transport import LOCAL_ALLOWLIST

from .api import create_app
from .manager import validated_grants
from .storage import provision


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=("init","serve"))
    parser.add_argument("--state",type=Path,default=Path(".local/backend"))
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--config",type=Path)
    parser.add_argument("--mendelu-grant",action="store_true")
    parser.add_argument("--prep-root",type=Path)
    parser.add_argument("--prep-cli",type=Path)
    args=parser.parse_args()
    if args.command=="init":
        provision(args.state)
        print("Private local credentials provisioned.")
        return
    if not 1024<=args.port<=65535:
        parser.error("port outside local supported range")
    cfg=tomllib.loads(args.config.read_text()) if args.config else {}
    if set(cfg)-{"origins","models","peer_preferences"}:
        parser.error("unsupported server setting")
    origins=cfg.get("origins",["http://127.0.0.1:5173","http://localhost:5173"])
    if not isinstance(origins,list) or len(origins)>12:
        parser.error("origins must be an explicit bounded list")
    for origin in origins:
        if not isinstance(origin,str) or not re.fullmatch(r"https?://(?:127\.0\.0\.1|localhost):[0-9]{1,5}",origin):
            parser.error("origins must be exact local HTTP origins with ports")
        if not 1<=urlsplit(origin).port<=65535:
            parser.error("invalid origin port")
    models=cfg.get("models",{"default":"qwen3.5:4b"})
    if (not isinstance(models,dict) or "default" not in models or len(models)>128 or
            any(not isinstance(m,str) or m not in LOCAL_ALLOWLIST for m in models.values())):
        parser.error("model settings must reference supported local Ollama models")
    peers=cfg.get("peer_preferences",{})
    if not isinstance(peers,dict) or any(
        not re.fullmatch(r"[a-f0-9]{64}",fp) or not isinstance(entries,dict) or any(
            not isinstance(slot,list) or len(slot)!=2 or any(type(v) is not int or v<0 for v in slot)
            for slot in entries.values()) for fp,entries in peers.items()):
        parser.error("invalid host peer-preference mapping")
    if bool(args.prep_root) != bool(args.prep_cli):
        parser.error("--prep-root and --prep-cli must be configured together")
    preparation=(args.prep_root,args.prep_cli) if args.prep_root else None
    app=create_app(args.state,port=args.port,origins=origins,models=models,peer_preferences=peers,
                   private_grants=validated_grants() if args.mendelu_grant else (),preparation=preparation)
    uvicorn.run(app,host="127.0.0.1",port=args.port,workers=1,proxy_headers=False,access_log=False,
                timeout_keep_alive=5,timeout_graceful_shutdown=32,server_header=False)


if __name__=="__main__":
    main()
