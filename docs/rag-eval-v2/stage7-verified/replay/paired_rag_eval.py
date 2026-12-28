"""Paired, precommitted RAG generation evaluation. Never starts services."""
from pathlib import Path
import argparse, collections, csv, hashlib, json, os, re, secrets, statistics, time, unicodedata

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

def hash_obj(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()

def new_json(path, obj):
    with Path(path).open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)

def norm(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value))).lower()

def rank(seed, *parts):
    return hashlib.sha256("|".join([seed, *parts]).encode()).hexdigest()

def sample(rows, split, n, seed):
    # Inspect metadata only; selecting prompts or ground truth is forbidden.
    meta = [{k: r[k] for k in ("id", "category", "group", "split")} for r in rows if r.get("split")==split]
    if len({r["id"] for r in meta}) != len(meta) or len(meta)<n:
        raise ValueError("insufficient/duplicate sample metadata")
    by = collections.defaultdict(list)
    for r in meta: by[str(r["category"])].append(r)
    for cat in by: by[cat].sort(key=lambda r: rank(seed, split, cat, str(r["group"]), str(r["id"])))
    cats=sorted(by, key=lambda cat: rank(seed, split, cat))
    selected=[]; seen_groups=set()
    while len(selected)<n:
        progress=False
        for cat in cats:
            if len(selected)>=n: break
            candidates=by[cat]
            if not candidates: continue
            idx=next((i for i,r in enumerate(candidates) if r["group"] not in seen_groups),None)
            if idx is None and any(r["group"] not in seen_groups for c in cats for r in by[c]): continue
            r=candidates.pop(0 if idx is None else idx)
            selected.append(r);seen_groups.add(r["group"]);progress=True
        if not progress: raise ValueError("unable to select sample")
    return selected

def plan(dataset,out,n=12,seed="stage7-paired-v1"):
    rows=read(dataset)
    if not isinstance(rows,list):raise ValueError("dataset must be an array")
    if not isinstance(n,int) or not 1<=n<=12:raise ValueError("sample cap 12 per split")
    by_split={s:{r["group"] for r in rows if r.get("split")==s} for s in ("dev","heldout")}
    if by_split["dev"] & by_split["heldout"]:raise ValueError("group leakage across dev/heldout")
    ids=[r["id"] for r in rows]
    if len(ids)!=len(set(ids)):raise ValueError("duplicate IDs")
    p={"kind":"stage7-paired-v1","dataset_sha256":digest(dataset),"seed":seed,
       "samples":{s:sample(rows,s,n,seed) for s in ("dev","heldout")},
       "arms":["baseline","optimized"],"max_sse_requests":4*n,"failure_abort":2}
    Path(out).mkdir(parents=True,exist_ok=False)
    new_json(Path(out)/"plan.json",p)
    return p

def verify_plan(dataset,experiment):
    p=read(experiment/"plan.json")
    if p["kind"]!="stage7-paired-v1" or p["dataset_sha256"]!=digest(dataset):raise ValueError("plan mismatch")
    if p["arms"]!=["baseline","optimized"] or p["max_sse_requests"]!=2*sum(len(x) for x in p["samples"].values()) or p["max_sse_requests"]>48:raise ValueError("budget mismatch")
    return p

def row_score(gold,raw):
    text=norm(raw.get("answer",""))
    req=gold["required_facts"]; forbidden=gold["forbidden_facts"]
    if not all(isinstance(x,str) and x.strip() for x in req+forbidden):raise ValueError("expected nonempty literal rubric facts")
    hits=[x for x in req if norm(x) in text]
    bad=[x for x in forbidden if norm(x) in text]
    expected=set(gold["expected_sources"])
    got=set(raw.get("source_files",[])) | set(raw.get("unmapped_sources",[]))
    tp=len(expected&got);fp=len(got-expected);fn=len(expected-got)
    return {"id":gold["id"],"split":gold["split"],"category":gold["category"],
            "answerable":gold["answerable"],"stream_complete":bool(raw.get("success")),
            "literal_required_hits":hits,"literal_required_missing":[x for x in req if x not in hits],
            "literal_forbidden_hits":bad,"literal_fact_recall":len(hits)/len(req) if req else None,
            "literal_all_required_no_forbidden":bool(req) and len(hits)==len(req) and not bad,
            "source_tp":tp,"source_fp":fp,"source_fn":fn,
            "source_precision":tp/(tp+fp) if tp+fp else None,"source_recall":tp/(tp+fn) if tp+fn else None,
            "empty_expected_sources_correct":not got if not expected else None,
            "refusal_marker":any(norm(x) in text for x in ("无法确定","没有相关","未找到","无法回答","不清楚","未提供","资料不足","没有明确","无法查询","没有找到")),
            "refusal_grade":"manual_required","semantic_grade":"manual_required",
            "expected_answer":gold["expected_answer"],"evidence":gold["evidence"],
            "expected_sources":sorted(expected),"returned_sources":sorted(got),"answer":raw.get("answer","")}

def aggregate(scored):
    def avg(field):
        a=[x[field] for x in scored if x[field] is not None]
        return statistics.mean(a) if a else None
    tp,fp,fn=[sum(x["source_"+k] for x in scored) for k in ("tp","fp","fn")]
    answerable=[x for x in scored if x["answerable"]]
    return {"n":len(scored),"completed":sum(x["stream_complete"] for x in scored),
            "completion_rate":avg("stream_complete"),"literal_fact_recall":avg("literal_fact_recall"),
            "answerable_literal_pass":sum(x["literal_all_required_no_forbidden"] and x["stream_complete"] for x in answerable),
            "answerable_n":len(answerable),"source_micro_precision":tp/(tp+fp) if tp+fp else None,
            "source_micro_recall":tp/(tp+fn) if tp+fn else None,
            "source_macro_precision":avg("source_precision"),"source_macro_recall":avg("source_recall"),
            "refusal_and_semantic_correctness":"manual_only"}

def state_files(experiment):
    return list((experiment/"reservations").glob("*.json"))

def reserved(experiment,p,arm,split,qid):
    reservations=experiment/"reservations";reservations.mkdir(exist_ok=True)
    if len(state_files(experiment))>=p["max_sse_requests"]:raise RuntimeError("SSE budget exhausted")
    if sum(read(x).get("outcome") in ("failed","incomplete") for x in state_files(experiment))>=p["failure_abort"]:raise RuntimeError("global failure abort")
    path=reservations/f"{arm}-{split}-{qid}.json"
    new_json(path,{"arm":arm,"split":split,"id":qid,"outcome":"incomplete"})
    return path

def finish_reservation(path,outcome):
    obj=read(path);obj["outcome"]=outcome
    tmp=path.with_suffix(".tmp")
    with tmp.open("x",encoding="utf8") as f:json.dump(obj,f)
    os.replace(tmp,path)

def result_file(experiment,arm,split,qid):
    return experiment/"raw"/f"{arm}-{split}-{qid}.json"

def freeze(dataset,experiment):
    p=verify_plan(dataset,experiment)
    arms={}
    for arm in p["arms"]:
        identity=read(experiment/f"{arm}-identity.json")
        for row in p["samples"]["dev"]:
            if not result_file(experiment,arm,"dev",row["id"]).exists():raise ValueError("dev incomplete; no heldout")
        arms[arm]=hash_obj(identity)
    new_json(experiment/"frozen.json",{"plan_sha256":digest(experiment/"plan.json"),"arm_hashes":arms})

def require_arm(experiment,p,arm,split,identity):
    ident=experiment/f"{arm}-identity.json"
    if ident.exists():
        if read(ident)!=identity:raise ValueError("arm identity changed")
    else:
        if split!="dev":raise ValueError("missing dev identity")
        new_json(ident,identity)
    if split=="heldout":
        f=read(experiment/"frozen.json")
        if f["plan_sha256"]!=digest(experiment/"plan.json") or f["arm_hashes"][arm]!=hash_obj(identity):raise ValueError("heldout arm not frozen")

def score(dataset,experiment,split):
    p=verify_plan(dataset,experiment)
    if split=="heldout" and not (experiment/"frozen.json").exists():raise ValueError("not frozen")
    # Only grade after both arms have captured all planned responses.
    for arm in p["arms"]:
        for r in p["samples"][split]:
            if not result_file(experiment,arm,split,r["id"]).exists():raise ValueError("paired outputs incomplete")
    gold={x["id"]:x for x in read(dataset) if x.get("split")==split}
    results={}
    grades=[]
    for arm in p["arms"]:
        scored=[]
        for item in p["samples"][split]:
            raw=read(result_file(experiment,arm,split,item["id"]))
            row=row_score(gold[item["id"]],raw);scored.append(row)
            grades.append({"blind_id":rank(p["seed"],split,arm,item["id"])[:14],
                           "question":gold[item["id"]]["question"],"context":canonical(gold[item["id"]].get("context")),
                           "expected_answer":canonical(row["expected_answer"]),"evidence":canonical(row["evidence"]),
                           "raw_answer":row["answer"],"sources":canonical(row["returned_sources"]),
                           "numeric_units_dates_correct":"","negation_exception_correct":"",
                           "required_facts_complete":"","forbidden_or_unsupported_claims":"",
                           "refusal_or_answer_correct":"","evidence_support":"","overall_correct":"","notes":""})
        results[arm]={"summary":aggregate(scored),"rows":scored}
    new_json(experiment/f"{split}-scores.json",results)
    grades.sort(key=lambda row:row["blind_id"])
    with (experiment/f"{split}-manual-blind.csv").open("x",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(grades[0]));w.writeheader();w.writerows(grades)
    return {arm:results[arm]["summary"] for arm in results}

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("plan");a.add_argument("dataset",type=Path);a.add_argument("experiment",type=Path);a.add_argument("--n",type=int,default=12)
    for cmd in ("freeze","score"):
        a=sub.add_parser(cmd);a.add_argument("dataset",type=Path);a.add_argument("experiment",type=Path)
        if cmd=="score":a.add_argument("split",choices=("dev","heldout"))
    args=parser.parse_args()
    if args.cmd=="plan":p=plan(args.dataset,args.experiment,args.n);print({s:len(x) for s,x in p["samples"].items()})
    elif args.cmd=="freeze":freeze(args.dataset,args.experiment)
    else:print(json.dumps(score(args.dataset,args.experiment,args.split),ensure_ascii=False))
if __name__=="__main__":main()
