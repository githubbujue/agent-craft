from pathlib import Path
import os,sys,json,csv,time,statistics
from dotenv import dotenv_values
work=Path(__file__).resolve().parent
root=Path(os.environ["AGENTCRAFT_PROJECT_ROOT"]).resolve()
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

rows=json.loads((work/"upload-results.json").read_text(encoding="utf8"))
rows=[x for x in rows if Path(x["file"]).suffix.lower() not in (".jpg",".jpeg")]
idnames={str(x["doc_id"]):x["file"] for x in rows if x.get("doc_id") is not None and x["vector_chunks"]>0}
expected_chunks=sum(x["vector_chunks"] for x in rows)
assert expected_chunks==10
old_results=json.loads((work/"matched-retrieval-results.json").read_text(encoding="utf8"))
total=vector_store.vector_store.index.ntotal
assert total>=expected_chunks
out=[]
for row in old_results:
    query=row["rewritten_query"]
    ranked=vector_store._faiss_cosine_search(query,total)
    # The JPEG was added after the benchmark; keep EXACT original ten chunks
    # by verified doc IDs, never modify the live or isolated vector store.
    original=[(idnames[str(d.metadata.get("doc_id"))],float(s)) for d,s in ranked if str(d.metadata.get("doc_id")) in idnames]
    assert len(original)==expected_chunks
    k=15 if row["variant"]=="rewrite_rerank" else 5
    candidates=original[:k]
    expected=set(row["expected_sources"])
    related=[(i+1,n,s) for i,(n,s) in enumerate(original) if n in expected]
    assert related, row["id"]
    counts={}
    for threshold in (.35,.40,.45,.50):
        eligible=[(n,s) for n,s in candidates if s>=threshold]
        counts[str(threshold)]={"candidate_chunks":len(eligible),"related_hit":bool(expected & {n for n,s in eligible})}
    result={"id":row["id"],"variant":row["variant"],"query":query,"k":k,"original_index_chunks":expected_chunks,
        "max_cosine":round(original[0][1],4),"best_related_cosine":round(related[0][2],4),"best_related_rank":related[0][0],
        "unthresholded_top5":[{"source":n,"cosine":round(s,4)} for n,s in original[:5]],
        "threshold_candidates":counts,"observed_candidate_chunk_count":row["candidate_chunk_count"],"recomputed_threshold_045_count":counts["0.45"]["candidate_chunks"]}
    out.append(result)
    (work/"retrieval-threshold-diagnostics.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps({k:result[k] for k in ("id","variant","best_related_cosine","best_related_rank","max_cosine","observed_candidate_chunk_count","recomputed_threshold_045_count")},ensure_ascii=False),flush=True)
print("DIAGNOSTIC_COMPLETE",len(out),flush=True)
