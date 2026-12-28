"""Stage7 isolation-only transport budget; never import in production."""
import os,sys,json,sqlite3,time,threading
from pathlib import Path
from urllib.parse import urlsplit

LIMITS={"deepseek":120,"dashscope":350}
BYTES={"deepseek":10000,"dashscope":3000}
MAX_OUTPUT=1000
COST_CAP=4_500_000  # microyuan (RMB 4.50), never released
OVERHEAD=128
MODELS={"deepseek":"deepseek-flash","dashscope":"text-embedding-v1"}
PROFILE={"version":2,"bytes":BYTES,"max_output":MAX_OUTPUT,"cost_cap_microyuan":COST_CAP,"overhead":OVERHEAD,"rates_microyuan_per_token":{"deepseek_input":2,"deepseek_output":8,"dashscope_input_tenths":7},"models":MODELS}
LOCAL_PORTS={13000,18081,18001}

class BudgetDenied(RuntimeError):
    pass

def _deny():
    raise BudgetDenied("isolated API budget guard denied request")

def parse(method,url,body):
    """Return provider,model,input bytes,output cap; local calls are free."""
    try:
        u=urlsplit(str(url))
        if u.scheme=="http" and u.hostname=="127.0.0.1" and u.port in LOCAL_PORTS and not u.username and not u.password:
            return None
        if (u.scheme!="https" or u.port not in (None,443) or u.username or u.password
                or u.query or u.fragment or str(method).upper()!="POST"):
            _deny()
        if isinstance(body,str): body=body.encode("utf8")
        if not isinstance(body,bytes):_deny()
        payload=json.loads(body.decode("utf8"))
        if not isinstance(payload,dict):_deny()
        if u.hostname=="api.deepseek.com" and u.path in ("/chat/completions","/v1/chat/completions"):
            if payload.get("model")!="deepseek-flash" or len(body)>BYTES["deepseek"]:_deny()
            cap=payload.get("max_tokens")
            if type(cap) is not int or not 1<=cap<=MAX_OUTPUT:_deny()
            if "max_completion_tokens" in payload:_deny()
            if not isinstance(payload.get("messages"),list) or not payload["messages"]:_deny()
            allowed={"model","messages","max_tokens","thinking","stream","stream_options","n","temperature","top_p","frequency_penalty","presence_penalty","stop","response_format","seed"}
            if set(payload)-allowed or type(payload.get("n",1)) is not int or payload.get("n",1)!=1:_deny()
            if "stream_options" in payload and (not isinstance(payload["stream_options"],dict) or set(payload["stream_options"])-{"include_usage"} or type(payload["stream_options"].get("include_usage")) is not bool):_deny()
            if "response_format" in payload and payload["response_format"] not in ({"type":"text"},{"type":"json_object"}):_deny()
            if payload.get("thinking")!={"type":"disabled"}:_deny()
            if len(payload["messages"])>32 or not all(isinstance(m,dict) and m.get("role") in ("system","user","assistant") and isinstance(m.get("content"),str) and set(m)=={"role","content"} for m in payload["messages"]):_deny()
            return ("deepseek","deepseek-flash",len(body),cap,OVERHEAD+32*len(payload["messages"]))
        if u.hostname=="dashscope.aliyuncs.com" and u.path=="/api/v1/services/embeddings/text-embedding/text-embedding":
            if payload.get("model")!="text-embedding-v1" or set(payload)-{"model","input","parameters"}:_deny()
            params=payload.get("parameters",{})
            if not isinstance(params,dict) or set(params)-{"text_type"} or params.get("text_type","document") not in ("document","query"):_deny()
            inp=payload.get("input")
            if not isinstance(inp,dict) or set(inp)!={"texts"}:_deny()
            texts=inp["texts"]
            if not isinstance(texts,list) or not texts or not all(isinstance(t,str) for t in texts):_deny()
            count=sum(len(t.encode("utf8")) for t in texts)
            if count>BYTES["dashscope"]:_deny()
            if len(texts)>25:_deny()
            return ("dashscope","text-embedding-v1",count,0,OVERHEAD+32*len(texts))
        _deny()
    except BudgetDenied:raise
    except Exception:raise BudgetDenied("isolated API budget guard rejected malformed request") from None


def normalize_deepseek(request,module,body):
    """Installed LangChain emits max_completion_tokens; wire DeepSeek max_tokens."""
    u=urlsplit(str(request.url))
    if u.hostname!="api.deepseek.com" or u.path not in ("/chat/completions","/v1/chat/completions"):
        return request,body
    try:
        obj=json.loads(body.decode("utf8"))
        if not isinstance(obj,dict):_deny()
        if "max_completion_tokens" not in obj:return request,body
        if "max_tokens" in obj:_deny()
        cap=obj.pop("max_completion_tokens")
        if type(cap) is not int or not 1<=cap<=MAX_OUTPUT:_deny()
        obj["max_tokens"]=cap
        out=json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode("utf8")
        headers=request.headers.copy()
        if "content-length" in headers:del headers["content-length"]
        return module.Request(request.method,request.url,headers=headers,content=out,extensions=request.extensions),out
    except BudgetDenied:raise
    except Exception:raise BudgetDenied("invalid DeepSeek max tokens") from None

def file_identity(path):
    st=Path(path).stat()
    return [st.st_dev,st.st_ino]


def workspace(path):
    p=Path(path).resolve()
    if not p.is_dir() or "temp" not in str(p).lower():_deny()
    if not (p/"python-service").is_dir() or (p/"python-service"/".env").exists():_deny()
    m=json.loads((p/"demo-workspace.json").read_text(encoding="utf-8-sig"))
    b=json.loads((p/"stage7-budget.json").read_text(encoding="utf-8-sig"))
    if (m.get("kind")!="agentcraft-isolated-demo-v1" or Path(m.get("work","")).resolve()!=p
            or Path(m["project"]).resolve() in p.parents or b.get("kind")!="stage7-provider-budget-v1"
            or Path(b.get("work","")).resolve()!=p or not isinstance(b.get("limits"),dict) or set(b["limits"])!=set(LIMITS)
            or any(type(b["limits"][k]) is not int or not 1<=b["limits"][k]<=LIMITS[k] for k in LIMITS)
            or b.get("input_bytes")!=BYTES or b.get("max_output_tokens")!=MAX_OUTPUT or b.get("profile")!=PROFILE
            or not isinstance(b.get("ledger_id"),str) or len(b["ledger_id"])!=32
            or b.get("ledger_file_id")!=file_identity(p/"stage7-provider-attempts.sqlite3")):
        _deny()
    return p

class Ledger:
    def __init__(self,path,limits=None,ledger_id="synthetic-test-ledger",create=True):
        self.limits=dict(LIMITS if limits is None else limits)
        if set(self.limits)!=set(LIMITS) or any(type(v) is not int or not 1<=v<=LIMITS[k] for k,v in self.limits.items()):_deny()
        self.path=Path(path)
        if not self.path.parent.is_dir() or self.path.is_symlink() or (not create and not self.path.is_file()):_deny()
        self.metadata=json.dumps({"ledger_id":ledger_id,"limits":self.limits,"profile":PROFILE},sort_keys=True,separators=(",",":"))
        with sqlite3.connect(self.path,timeout=20) as c:
            if create:
                c.execute("CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), policy TEXT NOT NULL)")
                c.execute("INSERT OR IGNORE INTO metadata VALUES(1,?)",(self.metadata,))
                c.execute("CREATE TABLE IF NOT EXISTS attempt (id INTEGER PRIMARY KEY, provider TEXT NOT NULL, model TEXT NOT NULL, input_bytes INTEGER NOT NULL, output_cap INTEGER NOT NULL, estimated_input_tokens INTEGER NOT NULL, reserved_microyuan INTEGER NOT NULL, created REAL NOT NULL, status INTEGER)")
            if c.execute("SELECT policy FROM metadata WHERE id=1").fetchone()!=(self.metadata,):_deny()
            # Refuse old/incompatible ledgers; do not migrate or reset reservations.
            c.execute("SELECT reserved_microyuan FROM attempt LIMIT 0")
        self.file_id=file_identity(self.path)
    def _check(self,c):
        if file_identity(self.path)!=self.file_id or c.execute("SELECT policy FROM metadata WHERE id=1").fetchone()!=(self.metadata,):_deny()
    def reserve(self,info):
        if info is None:return None
        provider,model,nb,cap,overhead=info
        if provider not in MODELS or model!=MODELS[provider] or type(nb) is not int or not 0<=nb<=BYTES[provider] or type(cap) is not int or not 0<=cap<=MAX_OUTPUT or type(overhead) is not int or overhead<OVERHEAD:_deny()
        if (provider=="deepseek" and cap<1) or (provider=="dashscope" and cap!=0):_deny()
        estimated=nb+overhead
        cost=2*estimated+8*cap if provider=="deepseek" else (7*estimated+9)//10
        c=sqlite3.connect(self.path,timeout=20,isolation_level=None)
        try:
            c.execute("BEGIN IMMEDIATE")
            self._check(c)
            used=c.execute("SELECT count(*) FROM attempt WHERE provider=?",(provider,)).fetchone()[0]
            spent=c.execute("SELECT COALESCE(sum(reserved_microyuan),0) FROM attempt").fetchone()[0]
            if used>=self.limits[provider] or spent+cost>COST_CAP:_deny()
            ident=c.execute("INSERT INTO attempt(provider,model,input_bytes,output_cap,estimated_input_tokens,reserved_microyuan,created) VALUES(?,?,?,?,?,?,?)",(provider,model,nb,cap,estimated,cost,time.time())).lastrowid
            c.execute("COMMIT")
            return ident
        except Exception:
            if c.in_transaction:c.rollback()
            raise
        finally:c.close()
    def status(self,ident,status):
        if ident is None:return
        with sqlite3.connect(self.path,timeout=20) as c:c.execute("UPDATE attempt SET status=? WHERE id=?",(int(status),ident))
    def summary(self):
        with sqlite3.connect(self.path,timeout=20) as c:
            result={provider:{"attempts":n,"total_input_bytes":nb,"total_output_caps":caps,"estimated_input_tokens":est,"reserved_microyuan":cost} for provider,n,nb,caps,est,cost in c.execute("SELECT provider,count(*),sum(input_bytes),sum(output_cap),sum(estimated_input_tokens),sum(reserved_microyuan) FROM attempt GROUP BY provider")}
            result["total_reserved_microyuan"]=sum(x["reserved_microyuan"] for x in result.values())
            return result


def batches(texts):
    """Prevalidate ALL chunks; do not truncate or reorder."""
    if not isinstance(texts,list):_deny()
    sizes=[len(t.encode("utf8")) if isinstance(t,str) else BYTES["dashscope"]+1 for t in texts]
    if any(n>BYTES["dashscope"] for n in sizes):_deny()
    result=[];current=[];nb=0
    for t,size in zip(texts,sizes):
        if current and nb+size>BYTES["dashscope"]:
            result.append(current);current=[];nb=0
        current.append(t);nb+=size
    if current:result.append(current)
    return result

_INSTALLED=None

def install(path):
    global _INSTALLED
    p=workspace(path)
    if _INSTALLED:
        if _INSTALLED!=p:_deny()
        return
    if Path.cwd().resolve() not in (p,p/"python-service"):_deny()
    # Disable env/system proxy resolution for the isolated provider clients.
    for k in tuple(os.environ):
        if k.lower() in ("http_proxy","https_proxy","all_proxy","no_proxy"):os.environ.pop(k,None)
    os.environ["NO_PROXY"]="*"
    import httpx, httpx2, requests, aiohttp
    from urllib3.util.retry import Retry
    budget=json.loads((p/"stage7-budget.json").read_text(encoding="utf-8-sig"))
    ledger=Ledger(p/"stage7-provider-attempts.sqlite3",budget["limits"],budget["ledger_id"],create=False)
    # No internal connection retries below our per-request reservation.
    def patch_httpx(http_module):
        hinit=http_module.HTTPTransport.__init__;ainit=http_module.AsyncHTTPTransport.__init__
        def init(self,*args,**kw):
            if kw.get("proxy") is not None:_deny()
            kw["retries"]=0
            return hinit(self,*args,**kw)
        def a_init(self,*args,**kw):
            if kw.get("proxy") is not None:_deny()
            kw["retries"]=0
            return ainit(self,*args,**kw)
        http_module.HTTPTransport.__init__=init;http_module.AsyncHTTPTransport.__init__=a_init
        old=http_module.Client._send_single_request;old_async=http_module.AsyncClient._send_single_request
        def http_send(self,request):
            request,body=normalize_deepseek(request,http_module,request.read())
            info=parse(request.method,str(request.url),body)
            if info and not isinstance(self._transport_for_url(request.url),http_module.HTTPTransport):_deny()
            ident=ledger.reserve(info)
            result=old(self,request)
            ledger.status(ident,result.status_code)
            return result
        async def http_send_async(self,request):
            request,body=normalize_deepseek(request,http_module,await request.aread())
            info=parse(request.method,str(request.url),body)
            if info and not isinstance(self._transport_for_url(request.url),http_module.AsyncHTTPTransport):_deny()
            ident=ledger.reserve(info)
            result=await old_async(self,request)
            ledger.status(ident,result.status_code)
            return result
        http_module.Client._send_single_request=http_send;http_module.AsyncClient._send_single_request=http_send_async
    patch_httpx(httpx)
    patch_httpx(httpx2)
    adapter_send=requests.adapters.HTTPAdapter.send
    def requests_send(self,request,*args,**kw):
        info=parse(request.method,request.url,request.body)
        if info:
            self.max_retries=Retry(total=0,connect=0,read=0,redirect=0,status=0,other=0)
            kw["proxies"]={}
        ident=ledger.reserve(info)
        result=adapter_send(self,request,*args,**kw)
        ledger.status(ident,result.status_code)
        return result
    requests.adapters.HTTPAdapter.send=requests_send
    # Installed DashScope TextEmbedding uses requests synchronously; prohibit
    # alternate aiohttp/WebSocket external paths rather than risk unmetered traffic.
    aio_req=aiohttp.ClientSession._request
    async def aio_send(self,method,str_or_url,*args,**kw):
        if parse(method,str(str_or_url),None) is not None:_deny()
        kw["allow_redirects"]=False
        return await aio_req(self,method,str_or_url,*args,**kw)
    aiohttp.ClientSession._request=aio_send
    # Reject direct raw external socket connect from other libraries. Allowed
    # official provider sockets need DNS/TLS; actual HTTP transport is guarded.
    # No claim of an OS sandbox: all known app provider paths covered above.
    from langchain_community.embeddings import DashScopeEmbeddings
    embed=DashScopeEmbeddings.embed_documents;query=DashScopeEmbeddings.embed_query
    def docs(self,texts):
        self.max_retries=1
        output=[]
        for group in batches(texts):output.extend(embed(self,group))
        return output
    def q(self,text):
        batches([text]);self.max_retries=1
        return query(self,text)
    DashScopeEmbeddings.embed_documents=docs;DashScopeEmbeddings.embed_query=q
    _INSTALLED=p
