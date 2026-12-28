from pathlib import Path
import argparse,math
import os,sys,secrets,subprocess,logging
from dotenv import dotenv_values
parser=argparse.ArgumentParser()
parser.add_argument('--top-k',type=int)
parser.add_argument('--threshold',type=float)
parser.add_argument('--retrieval-policy')
parser.add_argument('--evidence-policy')
parser.add_argument('--validate-only',action='store_true')
parser.add_argument('--verify-isolation-only',action='store_true')
parser.add_argument('--budget-enabled',action='store_true',help='require prepared persistent Stage7 budget guard')
args=parser.parse_args()
if args.top_k is not None and not 1<=args.top_k<=50:parser.error('top-k must be 1..50')
if args.threshold is not None and (not math.isfinite(args.threshold) or not 0<=args.threshold<=1):parser.error('threshold must be 0..1')
import re
for policy in (args.retrieval_policy,args.evidence_policy):
    if policy is not None and not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}',policy):parser.error('invalid policy identifier')
if args.validate_only:print('OVERRIDES_VALID');raise SystemExit(0)
root=Path(__import__("os").environ["AGENTCRAFT_PROJECT_ROOT"]).resolve()
work=Path(__file__).resolve().parent
p=work/"python-service"
assert p.is_dir() and not (p/".env").exists()
# Stage7 must never start without an explicitly approved prepared budget.
if not args.budget_enabled:parser.error('Stage7 launch requires --budget-enabled')
for name in ('stage7-budget.json','guarded_run.py','stage7_budget_guard.py','run_demo_uvicorn.py'):
    candidate=work/name
    if not candidate.is_file() or candidate.resolve().parent!=work:parser.error('budget guard or runner missing/unsafe')
from stage7_budget_guard import workspace
if workspace(work)!=work:parser.error('budget workspace mismatch')
import mysql.connector
c=mysql.connector.connect(host="127.0.0.1",port=33319,database="agentcraft_demo",user="demo_test",password="demo-isolated-db-fixture")
q=c.cursor();q.execute("SELECT @@port,@@datadir,DATABASE()");port,data,schema=q.fetchone();q.close();c.close()
assert port==33319 and Path(data).resolve()==(work/"mysql-data").resolve() and schema=="agentcraft_demo"
if args.verify_isolation_only:print('ISOLATION_VERIFIED');raise SystemExit(0)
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
for key,value in {"RAG_TOP_K":args.top_k,"RAG_SIMILARITY_THRESHOLD":args.threshold,"RAG_RETRIEVAL_POLICY":args.retrieval_policy,"RAG_EVIDENCE_POLICY":args.evidence_policy}.items():
    if value is not None:env[key]=str(value)
for key in ("JWT_SECRET_FILE","INTERNAL_TOKEN","TAVILY_API_KEY","MILVUS_HOST","MILVUS_PASSWORD","MILVUS_USER"):
    env.pop(key,None)
pdfexe=Path(os.environ["PDFTOPPM_PATH"]).resolve()
assert pdfexe.is_file() and pdfexe.name.lower()=="pdftoppm.exe"
env["PDFTOPPM_PATH"]=str(pdfexe)
assert env["VECTOR_STORE_PERSIST_DIR"]==str(work/"faiss") and env["DB_PORT"]=="33319" and env["REDIS_PORT"]=="36380"
# The test token was generated in the isolated working directory, not the production project.
assert Path(env["INTERNAL_TOKEN_FILE"]).resolve()==(work/".secrets/internal-token").resolve()
with open(work/"python-demo.log","ab") as out,open(work/"python-demo.err","ab") as err:
    process=subprocess.Popen([sys.executable,str(work/"guarded_run.py"),"--work",str(work),"--script",str(work/"run_demo_uvicorn.py"),"--"],
        cwd=p,env=env,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
print("ISOLATED_PYTHON_LAUNCHED_PID",process.pid,"provider_key_present",bool(env.get("LLM_API_KEY") or env.get("DASHSCOPE_API_KEY")),"embedding_key_present",bool(env.get("DASHSCOPE_API_KEY")),"search_off",True,flush=True)
