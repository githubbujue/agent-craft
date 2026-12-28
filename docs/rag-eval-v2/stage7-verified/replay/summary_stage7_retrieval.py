from pathlib import Path
import json,statistics
w=Path(__file__).resolve().parent
def read(n):return json.loads((w/n).read_text(encoding="utf8"))
p=read("retrieval-plan-budget-v2.json");f=read("stage7-frozen-retrieval.json")
out={}
for split in ("dev","heldout"):
 r=read("stage7-retrieval-"+split+".json")
 routes=p["splits"][split]["routes"]
 result={}
 for label,t,k in (("baseline",.45,5),("candidate",f["chosen"]["threshold"],f["chosen"]["top_k"])):
  xs=[]
  for x in r["results"]:
   c=x["config"];mode,method=("actual_rewrite","simple") if routes[x["id"]]=="L2" else ("direct","cosine")
   if (c["query_mode"],c["method"],c["threshold"],c["top_k"])==(mode,method,t,k):xs.append(x)
  assert len(xs)==len(routes),(split,label,len(xs))
  a=[x for x in xs if x["answerable"]];n=[x for x in xs if not x["answerable"]]
  result[label]={"n":len(xs),"answerable":len(a),"unanswerable":len(n),"hit":statistics.mean(x["metrics"]["hit"] for x in a),"recall":statistics.mean(x["metrics"]["recall"] for x in a),"mrr":statistics.mean(x["metrics"]["mrr"] for x in a),"literal_evidence_recall":statistics.mean(x["literal_evidence_recall"] for x in a if x["literal_evidence_recall"] is not None),"negative_nonempty_count":sum(x["metrics"]["negative_evidence_fp"] for x in n),"threshold":t,"top_k":k}
 out[split]=result
(w/"stage7-retrieval-summary.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")
print(json.dumps(out))
