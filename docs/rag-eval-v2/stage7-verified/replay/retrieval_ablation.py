"""Stage7 paired retrieval ablation. No provider/DB work in plan/freeze/test."""
from __future__ import annotations
import argparse, ast, collections, hashlib, json, math, os, re, sys, time
from pathlib import Path

GRID=(.35,.40,.45)
TOPS=(3,5,10)
CAP=30
SPEC={"score":"production normalized float32 cosine; raw threshold >=; topK counts chunks then deduplicate document rank",
      "candidate_cap":"direct k, rerank 3*k (9/15/30); lexical union 3*k","thresholds":GRID,"topk":TOPS,"simple":"production SimpleReranker character Jaccard+coverage",
      "bm25":"unicode alnum unigram+bigram; k1=1.2,b=.75; RRF k=60; lexical union vector candidates",
      "no_answer":"any retrieved document = negative-evidence false positive, not an answer error",
      "objective":"dev actual routed L1 direct cosine/L2 actual rewrite simple require negative nonempty <= routed baseline; max mean recall then literal evidence recall then MRR, fewer no-answer hits, lower k, higher threshold; oracle/hybrid/forced rewrite diagnostic only"}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def canon(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"))
def digest(x):return hashlib.sha256(canon(x).encode()).hexdigest()
def read(p):return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def write(p,o,exclusive=False):
    with Path(p).open("x" if exclusive else "w",encoding="utf8") as f:json.dump(o,f,ensure_ascii=False,indent=2)
def question_rows(p):
    x=read(p)
    if isinstance(x,dict):x=x.get("questions")
    assert isinstance(x,list) and len({r["id"] for r in x})==len(x)
    assert all(r["split"] in ("dev","heldout","test","train","development","legacy") for r in x)
    return x
def split(r):return "legacy" if r["split"]=="legacy" else ("dev" if r["split"] in ("dev","train","development") else "heldout")
def key(r):return digest(["stage7-plan-v1",r["group"],r["id"]])
def choose(rows,n):
    by=collections.defaultdict(list)
    for r in rows:by[str(r["category"])].append(r)
    for q in by.values():q.sort(key=key)
    result=[];groups=set()
    # One per group before any repeated group; do not consult labels or answers.
    while len(result)<n and any(by.values()):
        for cat in sorted(by):
            if len(result)>=n:break
            q=by[cat]
            j=next((j for j,r in enumerate(q) if r["group"] not in groups),None)
            if j is not None:
                r=q.pop(j);result.append(r);groups.add(r["group"])
        if not any(any(r["group"] not in groups for r in q) for q in by.values()):break
    while len(result)<n and any(by.values()):
        for cat in sorted(by):
            if by[cat] and len(result)<n:result.append(by[cat].pop(0))
    return result
def context_text(ctx):
    if isinstance(ctx,str): return ctx
    if isinstance(ctx,list): return "\n".join(("用户: " if x.get("role")=="user" else "AI: ")+str(x.get("content","")) for x in ctx)
    if ctx is None:return ""
    raise ValueError("context format")
def route_classifier(source):
    tree=ast.parse(Path(source).read_text(encoding="utf-8-sig"))
    fn=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="classify_complexity")
    ns={};exec(compile(ast.Module(body=[fn],type_ignores=[]),"route_classifier","exec"),ns)
    return lambda q: {"simple":"L1","medium":"L2","complex":"L3"}[ns["classify_complexity"](None,q)]
def plan(a):
    rows=question_rows(a.dataset)
    dev=[r for r in rows if split(r)=="dev"];test=[r for r in rows if split(r)=="heldout"]
    assert set(r["group"] for r in dev).isdisjoint(r["group"] for r in test), "group leakage"
    classify=route_classifier(a.router_source)
    out={"dataset_sha256":sha(a.dataset),"router_source_sha256":sha(a.router_source),"spec":SPEC,"splits":{}}
    for name,p,n,rw in [("dev",dev,a.dev,a.dev_rewrite),("heldout",test,a.heldout,a.heldout_rewrite)]:
        picks=choose(p,n)
        # Rewrite subset is fixed from category-balanced order; only query-side metadata is published.
        routes={r["id"]:classify(r["question"]) for r in picks}
        l2=[r for r in picks if routes[r["id"]]=="L2"]
        assert len(l2)<=rw,"real L2 queries must all have rewrites for deployable freeze"
        assert "L3" not in routes.values(),"L3 excluded until separately preregistered reasoning experiment"
        subset=choose(l2,len(l2))+choose([r for r in picks if routes[r["id"]]!="L2"],rw-len(l2))
        split_file=Path(a.out).with_name(Path(a.out).stem+"-"+name+"-sealed.json")
        write(split_file,picks,True)
        out["splits"][name]={"ids":[r["id"] for r in picks],"rewrite_ids":[r["id"] for r in subset],"sealed_file":split_file.name,"sealed_sha256":sha(split_file),
                            "category_counts":dict(collections.Counter(r["category"] for r in picks)),"routes":routes}
    out["plan_sha256"]=digest(out);write(a.out,out,True)
    print("PLAN_READY",len(out["splits"]["dev"]["ids"]),len(out["splits"]["heldout"]["ids"]))
def validate_plan(p,ds):
    old=p["plan_sha256"]; assert digest({k:v for k,v in p.items() if k!="plan_sha256"})==old
    assert p["dataset_sha256"]==sha(ds)
def doc_ranks(chunks):
    return list(dict.fromkeys(x["file"] for x in chunks))
def metrics(chunks,gold,answerable):
    ranked=doc_ranks(chunks);gold=set(gold)
    if not answerable:return {"hit":None,"recall":None,"mrr":None,"negative_evidence_fp":int(bool(ranked))}
    assert gold
    return {"hit":int(bool(gold&set(ranked))),"recall":len(gold&set(ranked))/len(gold),
            "mrr":next((1/(i+1) for i,x in enumerate(ranked) if x in gold),0.),"negative_evidence_fp":None}
def terms(s):
    xs=[c.lower() for c in s if c.isalnum()]
    return xs+["".join(xs[i:i+2]) for i in range(len(xs)-1)]
def bm25(docs,q):
    q=set(terms(q)); bags=[collections.Counter(terms(d["text"])) for d in docs]
    lengths=[sum(b.values()) for b in bags];avg=sum(lengths)/max(1,len(docs)) or 1
    df=collections.Counter(t for bag in bags for t in bag)
    out=[]
    for i,bag in enumerate(bags):
        score=0.
        for t in q:
            f=bag[t]
            if f:score+=math.log(1+(len(docs)-df[t]+.5)/(df[t]+.5))*f*2.2/(f+1.2*(.25+.75*lengths[i]/avg))
        if score>0:out.append((i,score))
    return sorted(out,key=lambda x:(-x[1],x[0]))[:CAP]
def rrf(vector,lex):
    scores=collections.defaultdict(float)
    for seq in (vector,lex):
        for i,item in enumerate(seq):scores[item]+=1/(60+i+1)
    return sorted(scores,key=lambda x:(-scores[x],x))[:CAP]
def ev_hits(chunks,evidence):
    # Only literal evidence spans; unsupported evidence shapes => None, no fabricated coverage.
    if not isinstance(evidence,list) or not evidence:return None
    norm=lambda x:re.sub(r"\s+","",str(x)).casefold()
    pairs=[]
    for e in evidence:
        if not isinstance(e,dict):return None
        filename=e.get("file") or e.get("source") or e.get("filename")
        quote=e.get("excerpt") or e.get("quote") or e.get("text") or e.get("span")
        if not isinstance(filename,str) or not isinstance(quote,str) or not quote.strip():return None
        pairs.append((filename,norm(quote)))
    return sum(any(d["file"]==f and q in norm(d["text"]) for d in chunks) for f,q in pairs)/len(pairs)
def iso(a):
    assert a.allow_provider_calls, "explicit provider authorization required"
    w=Path(a.work).resolve()
    assert w.parent==Path(os.environ["TEMP"]).resolve() and w.name.startswith("AgentCraft-stage7-"),"not isolated temp root"
    marker=read(w/"stage7-isolation.json")
    assert marker["isolated"] is True and marker["database"]=="agentcraft_demo" and marker["db_user"]=="demo_test"
    port=int(marker["mysql_port"]);rp=int(marker["redis_port"])
    assert port==33319 and rp==36380
    f=(w/"faiss").resolve();assert f.parent==w and f.is_dir()
    up=w/"stage7-upload-results.json"
    assert sha(up)==marker["uploads_sha256"]
    for name in ("index.faiss","index.pkl"):
        assert sha(f/name)==marker["index_sha256"][name],"index changed"
    assert (w/"python-service").exists() and not (w/"python-service/.env").exists()
    passwd=os.environ["STAGE7_ISOLATED_DB_PASSWORD"]
    safe={"PATH","SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATHEXT","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA","HOME","PROGRAMDATA","HF_HOME","HUGGINGFACE_HUB_CACHE","TRANSFORMERS_CACHE"}
    providers={"DASHSCOPE_API_KEY","EMBEDDING_MODEL","LOCAL_EMBEDDING_MODEL","LLM_MODEL","LLM_BASE_URL","LLM_API_KEY"}
    safe_env={k:v for k,v in os.environ.items() if k.upper() in safe|providers}
    from urllib.parse import urlsplit
    endpoint=urlsplit(safe_env.get("LLM_BASE_URL","https://dashscope.aliyuncs.com/compatible-mode/v1"))
    assert endpoint.scheme=="https" and endpoint.hostname in {"api.deepseek.com","dashscope.aliyuncs.com","dashscope-intl.aliyuncs.com"} and not endpoint.username and not endpoint.password
    os.environ.clear();os.environ.update(safe_env);os.environ["NO_PROXY"]="*"
    os.environ.update({"MYSQL_HOST":"127.0.0.1","MYSQL_PORT":str(port),"MYSQL_DATABASE":marker["database"],"MYSQL_USERNAME":marker["db_user"],"MYSQL_PASSWORD":passwd,
      "REDIS_HOST":"127.0.0.1","REDIS_PORT":str(rp),"REDIS_DB":"0","REDIS_PASSWORD":"","USE_MILVUS":"false","VECTOR_STORE_PERSIST_DIR":str(f),
      "VECTOR_STORE_COLLECTION_NAME":"agentcraft_stage7_isolated","TEMP_DIR":str(w/"py-temp"),"WEB_SEARCH_MODE":"off","WEB_SEARCH_ENABLED":"false",
      "FAITHFULNESS_JUDGE_ENABLED":"false","RERANKER_TYPE":"simple","HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1","PYTHONDONTWRITEBYTECODE":"1"})
    import mysql.connector,redis
    c=mysql.connector.connect(host="127.0.0.1",port=port,database=marker["database"],user=marker["db_user"],password=passwd,connection_timeout=4)
    q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");p,data,schema=q.fetchone();q.close();c.close()
    assert p==port and Path(data).resolve()==(w/"mysql-data").resolve() and schema==marker["database"]
    r=redis.Redis(host="127.0.0.1",port=rp,socket_timeout=3)
    assert r.ping() and r.info("server")["tcp_port"]==rp;r.close()
    # Production package is imported only after verification of the fixed isolated index.
    os.chdir(w/"python-service");sys.path.insert(0,str(w/"python-service"))
    from core.vector_store import vector_store
    from core.config import config
    from core.reranker import SimpleReranker
    from tools.question_rewrite import QuestionRewriteTool
    from langchain_core.documents import Document
    assert not vector_store.use_milvus and Path(vector_store.persist_directory).resolve()==f
    uploads=read(up)
    verified=[x for x in uploads if x.get("outcome")=="parsed_indexed" and x.get("terminal_status")=="COMPLETED"
              and x.get("doc_id") is not None and int(x.get("vector_chunks",0))>0 and int(x["sql_chunks"])==int(x["vector_chunks"])]
    idnames={str(x["doc_id"]):x["file"] for x in verified}
    assert len(idnames)==len(verified) and len(set(idnames.values()))==len(idnames),"ambiguous corpus labels"
    assert int(uploads[-1]["vector_total"])==sum(int(x["vector_chunks"]) for x in verified)
    store=vector_store.vector_store;assert store is not None and store.index.ntotal>0 and idnames
    docs=[]
    for i in range(store.index.ntotal):
        doc=store.docstore.search(store.index_to_docstore_id[i]);meta=doc.metadata
        did=str(meta.get("doc_id"));assert did in idnames,"unknown index document"
        docs.append({"i":i,"doc_id":did,"file":idnames[did],"chunk_index":meta.get("chunk_index"),"text":doc.page_content})
    assert set(idnames)==set(d["doc_id"] for d in docs)
    expected_counts={str(x["doc_id"]):int(x["vector_chunks"]) for x in verified}
    assert collections.Counter(d["doc_id"] for d in docs)==expected_counts, "ingestion manifest chunk count mismatch"
    return vector_store,SimpleReranker(),QuestionRewriteTool(),Document,docs,marker,config
def run(a):
    p=read(a.plan);validate_plan(p,a.dataset)
    selected=p["splits"][a.split];out=Path(a.out).resolve();assert not out.exists()
    sealed_file=Path(a.plan).resolve().parent/selected["sealed_file"]
    assert sha(sealed_file)==selected["sealed_sha256"]
    rows={r["id"]:r for r in question_rows(sealed_file)}
    assert list(rows)==selected["ids"] and all(split(r)==a.split for r in rows.values())
    if a.split=="heldout":
        frozen=read(a.frozen);assert frozen["plan_sha256"]==p["plan_sha256"] and frozen["dataset_sha256"]==p["dataset_sha256"]
        lock=Path(a.frozen).with_suffix(".heldout-used");lock.open("x").close()
    v,reranker,rewriter,Document,docs,marker,cfg=iso(a)
    sealed=digest(marker)
    assert sha(Path(a.work)/"python-service/workflows/router_agent.py")==p["router_source_sha256"],"router code changed"
    if a.split=="heldout":
        assert frozen["corpus_seal"]==sealed
        assert (cfg.EMBEDDING_MODEL,cfg.LOCAL_EMBEDDING_MODEL,cfg.LLM_MODEL)==(frozen["embedding_model"],frozen["local_embedding_model"],frozen["llm_model"])
    # Query vectors are cached in memory once per exact query across all thresholds/methods.
    cache={};rank_cache={};calls={"embeddings":0,"rewrite":0}
    real_embed=v.embeddings.embed_query
    def embedding(q):
        if q not in cache:
            cache[q]=real_embed(q);calls["embeddings"]+=1
        return cache[q]
    class CachedEmbedding:
        def embed_query(self,q):return embedding(q)
    v.embeddings=CachedEmbedding()
    byid={v.vector_store.index_to_docstore_id[i]:i for i in range(len(docs))}
    objmap={id(v.vector_store.docstore.search(x)):i for x,i in byid.items()}
    def ranked(q):
        if q not in rank_cache:
            start=time.perf_counter();pairs=v._faiss_cosine_search(q,len(docs))
            rank_cache[q]=([(objmap[id(doc)],float(sim)) for doc,sim in pairs],round((time.perf_counter()-start)*1000,1))
        return rank_cache[q]
    results=[];rewrite_cache={}
    for qid in selected["ids"]:
        r=rows[qid];assert split(r)==a.split
        gold=r["expected_sources"];answerable=bool(r["answerable"]);q=r["question"];ctx=context_text(r.get("context"))
        variants={"direct":q,"oracle_standalone":r.get("standalone_query") or q}
        if qid in selected["rewrite_ids"]:
            start=time.perf_counter();calls["rewrite"]+=1
            try:rw=rewriter.execute({"question":q,"conversation_context":ctx})
            except Exception:rw={"fallback_reason":"rewrite_failed"}
            reason=rw.get("fallback_reason")
            candidate=rw.get("rewritten_question")
            if not isinstance(candidate,str) or not candidate.strip():reason=reason or "empty_rewrite"
            variants["actual_rewrite"]=q if reason else candidate.strip()
            rewrite_cache[qid]={"query":variants["actual_rewrite"],"fallback":reason,"ms":round((time.perf_counter()-start)*1000,1)}
        for mode,query in variants.items():
            ranks,elapsed=ranked(query);score=dict(ranks)
            # API parity on deterministic first question for each split: same cached embedding, no paid extra call.
            if qid==selected["ids"][0] and mode=="direct":
                expected=[i for i,s in ranks[:5] if s>=.45]
                actual=[objmap[id(d)] for d in v.search(query,k=5,similarity_threshold=.45,use_rerank=False)]
                assert actual==expected,"production threshold parity failed"
            lexical=bm25(docs,query)
            for t in GRID:
                for k in TOPS:
                    for method in ("cosine","simple","bm25_rrf"):
                        config={"query_mode":mode,"method":method,"threshold":t,"top_k":k}
                        if a.split=="heldout":
                            chosen=frozen["chosen"]
                            route_mode,route_method=("actual_rewrite","simple") if selected["routes"][qid]=="L2" else ("direct","cosine")
                            routed=(mode==route_mode and method==route_method and ((t,k)==(.45,5) or (t,k)==(chosen["threshold"],chosen["top_k"])))
                            direct_baseline=(mode,method,t,k)==("direct","cosine",.45,5)
                            diagnostic=(t==chosen["threshold"] and k==chosen["top_k"])
                            if not (routed or direct_baseline or diagnostic):continue
                        cap=k if method=="cosine" else 3*k
                        cand=[i for i,sim in ranks[:cap] if sim>=t]
                        rerank_start=time.perf_counter()
                        rerank_scores={}
                        if method=="cosine":ordered=cand
                        elif method=="simple":
                            dd=[Document(page_content=docs[i]["text"],metadata={"fixture_i":i}) for i in cand]
                            rr=reranker.rerank(query,dd,top_k=cap)
                            ordered=[int(z.document.metadata["fixture_i"]) for z in rr]
                            rerank_scores={int(z.document.metadata["fixture_i"]):float(z.score) for z in rr}
                        else:ordered=rrf(cand,[i for i,_ in lexical[:cap]])[:cap]
                        rerank_ms=round((time.perf_counter()-rerank_start)*1000,3)
                        top=[docs[i] for i in ordered[:k]]
                        results.append({"id":qid,"category":r["category"],"group":r["group"],"answerable":answerable,
                            "config":config,"route":selected["routes"][qid],"expected_sources":gold,"candidate_cap":cap,"candidate":doc_ranks([docs[i] for i in cand]),
                            "candidate_metrics":metrics([docs[i] for i in cand],gold,answerable),
                            "method_candidate_metrics":metrics([docs[i] for i in ordered[:cap]],gold,answerable),
                            "ranked":[{"file":docs[i]["file"],"doc_id":docs[i]["doc_id"],"chunk_index":docs[i]["chunk_index"],"cosine_score":score.get(i),"simple_rerank_score":rerank_scores.get(i)} for i in ordered[:k]],
                            "metrics":metrics(top,gold,answerable),"literal_evidence_recall":ev_hits(top,r.get("evidence")),
                            "embedding_plus_cosine_ms_cached":elapsed,"rerank_ms":rerank_ms,"rewrite":rewrite_cache.get(qid) if mode=="actual_rewrite" else None})
    report={"split":a.split,"plan_sha256":p["plan_sha256"],"dataset_sha256":p["dataset_sha256"],"corpus_seal":sealed,
            "chunk_count":len(docs),"embedding_model":cfg.EMBEDDING_MODEL,"local_embedding_model":cfg.LOCAL_EMBEDDING_MODEL,
            "llm_model":cfg.LLM_MODEL,"spec":SPEC,"calls":calls,"results":results}
    write(out,report,True); print("RETRIEVAL_RUN_COMPLETE",a.split,len(results),"embeddings",calls["embeddings"],"rewrites",calls["rewrite"])
def freeze(a):
    p=read(a.plan);d=read(a.dev_results);assert d["split"]=="dev" and d["plan_sha256"]==p["plan_sha256"]
    grouped=collections.defaultdict(list);direct_groups=collections.defaultdict(list)
    assert d["spec"]==json.loads(canon(SPEC)),"scoring specification changed"
    routes=p["splits"]["dev"]["routes"]
    for r in d["results"]:
        c=r["config"];route=routes[r["id"]]
        expected=("actual_rewrite","simple") if route=="L2" else ("direct","cosine")
        if (c["query_mode"],c["method"])==expected:
            grouped[(c["threshold"],c["top_k"])].append(r)
        if (c["query_mode"],c["method"])==("direct","cosine"):
            direct_groups[(c["threshold"],c["top_k"])].append(r)
    def count(xs):
        assert len(xs)==len(routes) and set(r["id"] for r in xs)==set(routes)
        pos=[r["metrics"] for r in xs if r["answerable"]];neg=[r["metrics"] for r in xs if not r["answerable"]]
        assert pos
        mean=lambda k:sum(x[k] for x in pos)/len(pos)
        c=xs[0]["config"];fp=sum(x["negative_evidence_fp"] for x in neg)/len(neg) if neg else 0
        evidence=[r["literal_evidence_recall"] for r in xs if r["answerable"] and r["literal_evidence_recall"] is not None]
        return (mean("recall"),sum(evidence)/len(evidence) if evidence else 0,mean("mrr"),-fp,-c["top_k"],c["threshold"])
    assert set(grouped)==set((t,k) for t in GRID for k in TOPS)
    score_table={pair:count(xs) for pair,xs in grouped.items()}
    assert set(direct_groups)==set(grouped)
    direct_table={pair:count(xs) for pair,xs in direct_groups.items()}
    baseline_fp=-score_table[(.45,5)][3]
    eligible=[pair for pair,scores in score_table.items() if -scores[3]<=baseline_fp]
    best_t,best_k=max(eligible,key=lambda pair:score_table[pair])
    best={"query_mode":"routed","method":"vector","threshold":best_t,"top_k":best_k}
    if a.choose:
        choice=read(a.choose)
        assert choice.get("query_mode")=="routed" and choice.get("method")=="vector" and (choice["threshold"],choice["top_k"]) in eligible
        best=choice
    out={"chosen":best,"plan_sha256":p["plan_sha256"],"dataset_sha256":d["dataset_sha256"],"corpus_seal":d["corpus_seal"],
         "selection":{"routed_baseline_negative_fp":baseline_fp,"direct_grid":[{"threshold":t,"top_k":k,"recall":sc[0],"literal_evidence_recall":sc[1],"mrr":sc[2],"negative_fp":-sc[3]} for (t,k),sc in sorted(direct_table.items())],"routed_grid":[{"threshold":t,"top_k":k,"recall":sc[0],"literal_evidence_recall":sc[1],"mrr":sc[2],"negative_fp":-sc[3],"eligible":(t,k) in eligible} for (t,k),sc in sorted(score_table.items())]},
         "dev_results_sha256":sha(a.dev_results),"embedding_model":d["embedding_model"],"local_embedding_model":d["local_embedding_model"],"llm_model":d["llm_model"],"spec":SPEC}
    write(a.out,out,True);print("DEV_CONFIG_FROZEN",canon(best))
def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="mode",required=True)
    x=sub.add_parser("plan");x.add_argument("--dataset",required=True);x.add_argument("--out",required=True);x.add_argument("--dev",type=int,default=48);x.add_argument("--heldout",type=int,default=24);x.add_argument("--dev-rewrite",type=int,default=8);x.add_argument("--heldout-rewrite",type=int,default=4);x.add_argument("--router-source",required=True)
    x=sub.add_parser("run");x.add_argument("--dataset",required=True);x.add_argument("--plan",required=True);x.add_argument("--work",required=True);x.add_argument("--out",required=True);x.add_argument("--split",choices=("dev","heldout"),required=True);x.add_argument("--frozen");x.add_argument("--allow-provider-calls",action="store_true")
    x=sub.add_parser("freeze");x.add_argument("--plan",required=True);x.add_argument("--dev-results",required=True);x.add_argument("--out",required=True);x.add_argument("--choose")
    a=p.parse_args()
    try:{"plan":plan,"run":run,"freeze":freeze}[a.mode](a)
    except Exception as e:print("STAGE7_BLOCKED",type(e).__name__,__import__("traceback").extract_tb(e.__traceback__)[-1].lineno);sys.exit(1)
if __name__=="__main__":main()
