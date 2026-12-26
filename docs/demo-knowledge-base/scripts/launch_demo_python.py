from pathlib import Path
import os,sys,secrets,subprocess,logging
from dotenv import dotenv_values
root=Path(__import__("os").environ["AGENTCRAFT_PROJECT_ROOT"]).resolve()
work=Path(__file__).resolve().parent
p=work/"python-service"
assert p.is_dir() and not (p/".env").exists()
import mysql.connector
c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture")
q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");port,data,schema=q.fetchone();q.close();c.close()
assert port==33319 and Path(data).resolve()==(work/"mysql-data").resolve() and schema=="agentcraft_demo"
# Read only necessary provider settings in process memory. Never copy or emit .env or keys.
source=dotenv_values(root/"python-service/.env")
env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATHEXT","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA","HOME","PROGRAMDATA","HF_HOME","HUGGINGFACE_HUB_CACHE","TRANSFORMERS_CACHE"}}
allowed={"DASHSCOPE_API_KEY","EMBEDDING_MODEL","LOCAL_EMBEDDING_MODEL","LLM_MODEL","LLM_BASE_URL","LLM_API_KEY",
         "RERANKER_TYPE","COHERE_API_KEY","CHUNK_STRATEGY","CHUNK_SIZE","CHUNK_OVERLAP","MIN_CHUNK_SIZE","TESSERACT_PATH"}
for key in allowed:
    v=source.get(key)
    if v is not None:env[key]=str(v)
# No web search/tool requests except explicitly planned; benchmark uses private synthetic corpus only.
env.update({
    "DB_HOST":"127.0.0.1","DB_PORT":"33319","DB_NAME":"agentcraft_demo","DB_USER":"demo_test","DB_PASSWORD":"demo-isolated-db-fixture",
    "MYSQL_HOST":"127.0.0.1","MYSQL_PORT":"33319","MYSQL_DATABASE":"agentcraft_demo","MYSQL_USERNAME":"demo_test","MYSQL_PASSWORD":"demo-isolated-db-fixture",
    "REDIS_HOST":"127.0.0.1","REDIS_PORT":"36380","REDIS_PASSWORD":"","REDIS_DB":"0",
    "USE_MILVUS":"false","VECTOR_STORE_PERSIST_DIR":str(work/"faiss"),"VECTOR_STORE_COLLECTION_NAME":"agentcraft_demo_isolated",
    "TEMP_DIR":str(work/"py-temp"),"INTERNAL_TOKEN_FILE":str(work/".secrets/internal-token"),"JWT_SECRET":"agentcraft-synthetic-demo-signing-key-0123456789ABCDEF",
    "WEB_SEARCH_MODE":"off","WEB_SEARCH_ENABLED":"false","FAITHFULNESS_JUDGE_ENABLED":"false",
    "PYTHONUTF8":"1","PYTHONIOENCODING":"utf-8","PYTHONDONTWRITEBYTECODE":"1","HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"
})
for key in ("JWT_SECRET_FILE","INTERNAL_TOKEN","TAVILY_API_KEY","MILVUS_HOST","MILVUS_PASSWORD","MILVUS_USER"):
    env.pop(key,None)
assert env["VECTOR_STORE_PERSIST_DIR"]==str(work/"faiss") and env["DB_PORT"]=="33319" and env["REDIS_PORT"]=="36380"
# The test token was generated in the isolated working directory, not the production project.
assert Path(env["INTERNAL_TOKEN_FILE"]).resolve()==(work/".secrets/internal-token").resolve()
with open(work/"python-demo.log","ab") as out,open(work/"python-demo.err","ab") as err:
    process=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port","18001"],
        cwd=p,env=env,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
print("ISOLATED_PYTHON_LAUNCHED_PID",process.pid,"provider_key_present",bool(env.get("LLM_API_KEY") or env.get("DASHSCOPE_API_KEY")),"embedding_key_present",bool(env.get("DASHSCOPE_API_KEY")),"search_off",True,flush=True)
