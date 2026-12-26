from pathlib import Path
import os,sys,json,csv,time,statistics
from dotenv import dotenv_values
work=Path(__file__).resolve().parent
root=Path(__import__("os").environ["AGENTCRAFT_PROJECT_ROOT"]).resolve()
corpus=Path(sys.argv[1])
assert not (work/"python-service/.env").exists()
for k in list(os.environ):
 if k.startswith(("JWT_","INTERNAL_TOKEN","MYSQL_","DB_","REDIS_","VECTOR_","MILVUS_","WEB_SEARCH","TAVILY_","QINIU_")):os.environ.pop(k,None)
src=dotenv_values(root/"python-service/.env")
for k in ("DASHSCOPE_API_KEY","EMBEDDING_MODEL","LOCAL_EMBEDDING_MODEL","LLM_MODEL","LLM_BASE_URL","LLM_API_KEY","RERANKER_TYPE","COHERE_API_KEY","CHUNK_STRATEGY","CHUNK_SIZE","CHUNK_OVERLAP","MIN_CHUNK_SIZE"):
    if src.get(k) is not None:os.environ[k]=str(src[k])
os.environ.update({"DB_HOST":"127.0.0.1","DB_PORT":"33319","DB_NAME":"agentcraft_demo","DB_USER":"demo_test","DB_PASSWORD":"demo-isolated-db-fixture",
"MYSQL_HOST":"127.0.0.1","MYSQL_PORT":"33319","MYSQL_DATABASE":"agentcraft_demo","MYSQL_USERNAME":"demo_test","MYSQL_PASSWORD":"demo-isolated-db-fixture",
"REDIS_HOST":"127.0.0.1","REDIS_PORT":"36380","REDIS_DB":"0","REDIS_PASSWORD":"","USE_MILVUS":"false","VECTOR_STORE_PERSIST_DIR":str(work/"faiss"),
"VECTOR_STORE_COLLECTION_NAME":"agentcraft_demo_isolated","TEMP_DIR":str(work/"py-temp"),"WEB_SEARCH_MODE":"off","WEB_SEARCH_ENABLED":"false","FAITHFULNESS_JUDGE_ENABLED":"false",
"PYTHONDONTWRITEBYTECODE":"1","HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"})
import mysql.connector
c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture")
q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");port,data,schema=q.fetchone();q.close();c.close()
assert port==33319 and Path(data).resolve()==(work/"mysql-data").resolve() and schema=="agentcraft_demo"
os.chdir(work/"python-service")
sys.path.insert(0,str(work/"python-service"))
from core.config import config
assert Path(config.VECTOR_STORE_PERSIST_DIR).resolve()==work/"faiss" and not config.USE_MILVUS and int(config.DB_PORT)==33319 and int(config.REDIS_PORT)==36380
import importlib
module=importlib.import_module("workflows.retrieval_agent")
from core.vector_store import vector_store
assert vector_store.vector_store is not None
agent=module.RetrievalAgent()
rows=json.loads((work/"upload-results.json").read_text(encoding="utf8"))
assert not any(Path(x["file"]).suffix.lower() in (".jpg",".jpeg") and x.get("vector_chunks",0)>0 for x in rows), "Run original paired retrieval before optional JPEG ingestion"
idnames={str(x["doc_id"]):x["file"] for x in rows if x.get("doc_id") is not None}
questions={x["id"]:x for x in json.loads((corpus/"benchmark_questions.json").read_text(encoding="utf8"))}
chosen=["Q04","Q05","Q13","Q14","Q15","Q16"]
events=[]
def record(kind,out,duration_ms=None,input_text=None,status=None,error=None):
    events.append({"step":kind,"output":out,"duration_ms":duration_ms,"status":status or "COMPLETED","error":error})
# Capture actual retrieval/rewrite/rerank telemetry without creating artificial DB trace records.
module.publish_step=record
def names(docs):
    arr=[]
    for d in docs:
        meta=d.get("metadata",{}) if isinstance(d,dict) else getattr(d,"metadata",{})
        name=idnames.get(str(meta.get("doc_id")))
        if name and name not in arr:arr.append(name)
    return arr
out=[]
def save():
    (work/"matched-retrieval-results.json").write_text(json.dumps(out,ensure_ascii=False,indent=2,default=str),encoding="utf8")
    if out:
        fields=["id","variant","query","rewritten_query","expected_sources","candidate_sources","ranked_sources","candidate_chunk_count","result_chunk_count","hit_at_5","recall_at_5","mrr_at_5","elapsed_ms","success","fallback"]
        with (work/"matched-retrieval-results.csv").open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");w.writeheader();w.writerows(out)
for i,k in enumerate(chosen):
    item=questions[k]
    ctx="\n".join(("用户: " if x["role"]=="user" else "AI: ")+x["content"] for x in (item.get("context") or []))
    expected=set(item["expected_sources"])
    for variant in (["direct","rewrite_rerank"] if i%2==0 else ["rewrite_rerank","direct"]):
        events.clear();start=time.perf_counter()
        result=agent.retrieve(item["question"],conversation_context=ctx,use_rewrite=variant!="direct",use_rerank=variant!="direct",top_k=5,similarity_threshold=.45)
        elapsed=round((time.perf_counter()-start)*1000,1)
        rank=names(result.reranked_documents)[:5];cand=names(result.retrieved_documents)
        h=bool(expected&set(rank));rr=next((1/(j+1) for j,n in enumerate(rank) if n in expected),0)
        row={"id":k,"variant":variant,"query":item["question"],"context":ctx,"rewritten_query":result.rewritten_query,"expected_sources":sorted(expected),"candidate_sources":cand,"ranked_sources":rank,
        "candidate_chunk_count":len(result.retrieved_documents),"result_chunk_count":len(result.reranked_documents),
        "hit_at_5":int(h),"recall_at_5":len(expected&set(rank))/len(expected),"mrr_at_5":rr,"elapsed_ms":elapsed,"success":result.success,"fallback":[x for x in events if x["status"]=="FAILED" or (isinstance(x["output"],dict) and x["output"].get("fallback"))],"steps":list(events)}
        out.append(row);save()
        print(json.dumps({k:row[k] for k in ("id","variant","hit_at_5","recall_at_5","mrr_at_5","elapsed_ms","candidate_chunk_count","result_chunk_count","fallback")},ensure_ascii=False),flush=True)
print("MATCHED_RETRIEVAL_DONE",len(out),flush=True)
