"""Prepare ONLY an isolated Stage7 source copy. No launch or provider request."""
from pathlib import Path
import argparse,json,shutil,secrets
from stage7_budget_guard import LIMITS,BYTES,MAX_OUTPUT,PROFILE,Ledger,file_identity
a=argparse.ArgumentParser()
a.add_argument("work",type=Path)
a.add_argument("--deepseek",type=int,required=True)
a.add_argument("--dashscope",type=int,required=True)
z=a.parse_args(); p=z.work.resolve()
m=json.loads((p/"demo-workspace.json").read_text(encoding="utf-8-sig"))
assert "temp" in str(p).lower() and m["kind"]=="agentcraft-isolated-demo-v1" and Path(m["work"]).resolve()==p
assert Path(m["project"]).resolve() not in p.parents and not (p/"python-service/.env").exists()
assert 1<=z.deepseek<=LIMITS["deepseek"] and 1<=z.dashscope<=LIMITS["dashscope"]
assert not (p/"stage7-budget.json").exists() and not (p/"stage7-provider-attempts.sqlite3").exists()
for name in ("stage7_budget_guard.py","guarded_run.py"):
    dest=p/name
    if dest.exists():assert dest.read_bytes()==(Path(__file__).parent/name).read_bytes()
    else:shutil.copyfile(Path(__file__).parent/name,dest)
llm=(p/"python-service/core/llm.py").resolve()
assert llm.parent==p/"python-service/core"
s=llm.read_text(encoding="utf8")
old="                streaming=True,\n                **provider_options,"
new="                streaming=True,\n                max_tokens=1000,\n                max_retries=0,\n                **provider_options,"
if new not in s:
    assert s.count(old)==1
    with (p/"llm-budget-before.py").open("x",encoding="utf8") as f:f.write(s)
    llm.write_text(s.replace(old,new),encoding="utf8")
ledger_id=secrets.token_hex(16)
limits={"deepseek":z.deepseek,"dashscope":z.dashscope}
Ledger(p/"stage7-provider-attempts.sqlite3",limits,ledger_id)
marker={"ledger_file_id":file_identity(p/"stage7-provider-attempts.sqlite3"),"profile":PROFILE,"ledger_id":ledger_id,"kind":"stage7-provider-budget-v1","work":str(p),"limits":{"deepseek":z.deepseek,"dashscope":z.dashscope},"input_bytes":BYTES,"max_output_tokens":MAX_OUTPUT}
with (p/"stage7-budget.json").open("x",encoding="utf8") as f:json.dump(marker,f,indent=2)
print("isolated budget guard prepared; no service or provider request")
