"""Run one guarded Stage7 retrieval split against the fixed isolated index."""
from pathlib import Path
import sys,os,json,subprocess,argparse
from dotenv import dotenv_values
w=Path(__file__).resolve().parent
root=Path(os.environ["AGENTCRAFT_PROJECT_ROOT"]).resolve()
a=argparse.ArgumentParser()
a.add_argument("--split",choices=("dev","heldout"),required=True)
a.add_argument("--plan",required=True)
a.add_argument("--output",required=True)
a.add_argument("--frozen")
v=a.parse_args()
assert w.parent==Path(os.environ["TEMP"]).resolve() and w.name.startswith("AgentCraft-stage7-isolated-")
m=json.loads((w/"demo-workspace.json").read_text(encoding="utf-8-sig"))
assert m["kind"]=="agentcraft-isolated-demo-v1" and Path(m["work"]).resolve()==w and Path(m["project"]).resolve()==root
for p in ["guarded_run.py","stage7_budget_guard.py","stage7-budget.json","stage7-provider-attempts.sqlite3","stage7-isolation.json","retrieval_ablation.py"]:
    assert (w/p).is_file(),p
for name in (v.plan,v.output,v.frozen):
    if name:assert Path(name).resolve().is_relative_to(w)
if v.split=="heldout":assert v.frozen and Path(v.frozen).is_file()
# Existing provider configuration is used through a process-local whitelist, never written or printed.
source=dotenv_values(root/"python-service/.env")
assert source.get("LLM_MODEL")=="deepseek-flash" and source.get("EMBEDDING_MODEL")=="dashscope"
from urllib.parse import urlsplit
base=urlsplit(source.get("LLM_BASE_URL",""))
assert base.scheme=="https" and base.hostname=="api.deepseek.com" and not base.username and not base.password
assert source.get("RERANKER_TYPE","simple")=="simple" and source.get("LLM_API_KEY") and source.get("DASHSCOPE_API_KEY")
safe={"PATH","SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATHEXT","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA","HOME","PROGRAMDATA","HF_HOME","HUGGINGFACE_HUB_CACHE","TRANSFORMERS_CACHE"}
env={k:x for k,x in os.environ.items() if k.upper() in safe}
for k in ("LLM_MODEL","LLM_BASE_URL","LLM_API_KEY","DASHSCOPE_API_KEY","EMBEDDING_MODEL","LOCAL_EMBEDDING_MODEL"):
    if source.get(k):env[k]=source[k]
env["STAGE7_ISOLATED_DB_PASSWORD"]="demo-isolated-db-fixture"
env["PYTHONUTF8"]="1"
env["PYTHONIOENCODING"]="utf-8"
cmd=[sys.executable,str(w/"guarded_run.py"),"--work",str(w),"--script",str(w/"retrieval_ablation.py"),"--","run","--dataset",str(w/"stage7-corpus/benchmark_questions.json"),"--plan",str(Path(v.plan).resolve()),"--work",str(w),"--out",str(Path(v.output).resolve()),"--split",v.split,"--allow-provider-calls"]
if v.frozen:cmd+=["--frozen",str(Path(v.frozen).resolve())]
print("GUARDED_RETRIEVAL_LAUNCH",v.split,flush=True)
raise SystemExit(subprocess.run(cmd,env=env,cwd=w).returncode)
