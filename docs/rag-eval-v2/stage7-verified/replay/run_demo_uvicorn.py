"""Loopback isolated Uvicorn with cooperative shutdown via workspace-local marker."""
from pathlib import Path
import os,threading,time,uvicorn
work=Path(__file__).resolve().parent
from stage7_budget_guard import _INSTALLED,workspace
if _INSTALLED!=work or workspace(work)!=work:raise SystemExit('Budget guard not installed')
assert Path.cwd().resolve()==work
os.chdir(work/'python-service')
assert os.environ['DB_PORT']=='33319' and os.environ['REDIS_PORT']=='36380'
assert Path(os.environ['VECTOR_STORE_PERSIST_DIR']).resolve()==(work/'faiss').resolve()
request=work/'python-demo.shutdown'
assert not request.exists(), 'stale shutdown marker'
server=uvicorn.Server(uvicorn.Config('main:app',host='127.0.0.1',port=18001))
# Script directory differs from app path; use the isolated app source only.
import sys
sys.path.insert(0,str(work/'python-service'))
def watch():
    while not server.should_exit:
        if request.exists():
            server.should_exit=True
            return
        time.sleep(.25)
threading.Thread(target=watch,daemon=True).start()
server.run()
