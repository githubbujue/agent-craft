"""Explicit isolated launcher: a guard failure terminates before model imports."""
import argparse, os, runpy, sys
from pathlib import Path
from stage7_budget_guard import workspace,install

a=argparse.ArgumentParser()
a.add_argument("--work",required=True)
mode=a.add_mutually_exclusive_group(required=True)
mode.add_argument("--module",choices=("uvicorn",))
mode.add_argument("--script")
a.add_argument("rest",nargs=argparse.REMAINDER)
args=a.parse_args()
work=workspace(args.work)
if args.module:
    os.chdir(work/"python-service")
else:
    target=Path(args.script).resolve()
    if work not in target.parents or not target.is_file() or target.suffix!=".py":
        raise SystemExit("guarded script must be in isolated workspace")
    os.chdir(work)
sys.path.insert(0,str(work/"python-service"))
install(work)
rest=args.rest[1:] if args.rest[:1]==["--"] else args.rest
if args.module:
    sys.argv=[args.module,*rest]
    runpy.run_module(args.module,run_name="__main__",alter_sys=True)
else:
    sys.argv=[str(target),*rest]
    runpy.run_path(str(target),run_name="__main__")
