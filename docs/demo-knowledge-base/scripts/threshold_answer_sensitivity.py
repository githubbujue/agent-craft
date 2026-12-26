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

import hashlib
from core.llm import llm_service
rows=json.loads((work/"upload-results.json").read_text(encoding="utf8"))
rows=[x for x in rows if Path(x["file"]).suffix.lower() not in (".jpg",".jpeg")]
idnames={str(x["doc_id"]):x["file"] for x in rows if x.get("doc_id") is not None and x["vector_chunks"]>0}
original_count=sum(x["vector_chunks"] for x in rows);assert original_count==10
fp=work/"faiss/index.faiss";pp=work/"faiss/index.pkl"
hashes=[hashlib.sha256(x.read_bytes()).hexdigest() for x in (fp,pp)]
store=vector_store.vector_store
extra=[v for v in store.index_to_docstore_id.values() if str(store.docstore.search(v).metadata.get("doc_id")) not in idnames]
if extra:assert store.delete(ids=extra)
assert store.index.ntotal==original_count
assert [hashlib.sha256(x.read_bytes()).hexdigest() for x in (fp,pp)]==hashes
questions={x["id"]:x for x in json.loads((corpus/"benchmark_questions.json").read_text(encoding="utf8"))}
matched=json.loads((work/"matched-retrieval-results.json").read_text(encoding="utf8"))
out=[]
for id in ("Q05","Q15","Q22"):
    v=questions[id]
    # Fix the retrieval query and context across thresholds; no extra stochastic rewrite.
    searchq=next((x["rewritten_query"] for x in matched if x["id"]==id and x["variant"]=="rewrite_rerank"),v["question"]) if id=="Q15" else v["question"]
    ctx="\\n".join(("用户: " if x["role"]=="user" else "AI: ")+x["content"] for x in (v.get("context") or []))
    # Correct literal line separator used by existing chat context.
    ctx=ctx.replace("\\n","\n")
    for threshold in (.45,.35):
        docs=vector_store.search(searchq,k=5,similarity_threshold=threshold,use_rerank=False)
        names=list(dict.fromkeys(idnames.get(str(d.metadata.get("doc_id"))) for d in docs if str(d.metadata.get("doc_id")) in idnames))
        start=time.perf_counter();parts=[];end=None;error=False
        for raw in llm_service.get_answer_stream(question=v["question"],context_docs=docs,conversation_context=ctx,enable_search=False):
            evt=json.loads(raw)
            if evt.get("type")=="token":parts.append(str(evt.get("content","")))
            elif evt.get("type")=="end":end=evt.get("content")
            elif evt.get("type")=="error":error=True
        answer=end if isinstance(end,str) else "".join(parts)
        row={"id":id,"fixed_search_query":searchq,"threshold":threshold,"source_docs":names,"selected_chunks":len(docs),"expected_answer":v["expected_answer"],"answer":answer,"success":not error and end is not None,"generation_ms":round((time.perf_counter()-start)*1000,1)}
        out.append(row)
        (work/"threshold-answer-sensitivity.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf8")
        print(json.dumps({k:row[k] for k in ("id","threshold","source_docs","selected_chunks","success","generation_ms")},ensure_ascii=False),flush=True)
assert [hashlib.sha256(x.read_bytes()).hexdigest() for x in (fp,pp)]==hashes
print("CONTROLLED_ANSWER_SENSITIVITY_DONE_DISK_UNCHANGED",len(out),flush=True)
