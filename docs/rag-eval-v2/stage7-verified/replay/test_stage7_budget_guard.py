import asyncio,json,os,tempfile,unittest,socket
original_socketpair=socket.socketpair
original_connect=socket.socket.connect
def internal_socketpair(*args,**kwargs):
    # Windows asyncio self-pipe uses loopback socketpair, not provider I/O.
    socket.socket.connect=original_connect
    try:return original_socketpair(*args,**kwargs)
    finally:socket.socket.connect=network_forbidden
socket.socketpair=internal_socketpair
def network_forbidden(*args,**kwargs):
    raise AssertionError("NETWORK FORBIDDEN IN OFFLINE TEST")
socket.socket.connect=network_forbidden
socket.socket.connect_ex=network_forbidden
socket.create_connection=network_forbidden
socket.getaddrinfo=network_forbidden
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import stage7_budget_guard as g

GEN="https://api.deepseek.com/chat/completions"
EMB="https://dashscope.aliyuncs.com/api/v1/services/embeddings/text-embedding/text-embedding"
def gen(**kw):
    data={"model":"deepseek-flash","messages":[{"role":"user","content":"synthetic"}],"max_tokens":1000,"thinking":{"type":"disabled"}}
    data.update(kw)
    return json.dumps(data,ensure_ascii=False).encode()
def emb(*texts):
    return json.dumps({"model":"text-embedding-v1","input":{"texts":list(texts)}},ensure_ascii=False).encode()

class Tests(unittest.TestCase):
    def test_caps_and_unknown_hosts(self):
        self.assertEqual(g.parse("POST",GEN,gen())[0],"deepseek")
        self.assertEqual(g.parse("POST",EMB,emb("中"*1000))[2],3000)
        for method,url,body in [("POST",GEN,gen(max_tokens=1001)),("POST",GEN,gen(max_tokens=None)),("POST",GEN,gen(messages=["x"*10000])),("POST",EMB,emb("中"*1001)),("POST","https://api.deepseek.com.evil.invalid/chat/completions",gen()),("POST","https://api.deepseek.com/v1/tools/search",gen()),("POST",GEN,b"null"),("POST",GEN,gen(model="wrong")),("GET",GEN,gen())]:
            with self.assertRaises(g.BudgetDenied):g.parse(method,url,body)
        self.assertIsNone(g.parse("GET","http://127.0.0.1:13000/login",None))
    def test_batch_preserves(self):
        texts=["中"*500,"a"*1500,"c"*1000]
        groups=g.batches(texts)
        self.assertEqual([x for group in groups for x in group],texts)
        self.assertTrue(all(sum(len(x.encode()) for x in group)<=3000 for group in groups))
        with self.assertRaises(g.BudgetDenied):g.batches(["中"*1001])
    def test_atomic_budget_and_immutable_policy(self):
        with tempfile.TemporaryDirectory() as t:
            ledger=g.Ledger(Path(t)/"ledger.sqlite3",{"deepseek":3,"dashscope":1})
            def reserve(_):
                try:ledger.reserve(g.parse("POST",GEN,gen()));return True
                except g.BudgetDenied:return False
            with ThreadPoolExecutor(max_workers=8) as e:self.assertEqual(sum(e.map(reserve,range(20))),3)
            self.assertIsNotNone(ledger.reserve(g.parse("POST",EMB,emb("synthetic"))))
            with self.assertRaises(g.BudgetDenied):ledger.reserve(g.parse("POST",EMB,emb("synthetic")))
            with self.assertRaises(g.BudgetDenied):g.Ledger(Path(t)/"ledger.sqlite3",{"deepseek":4,"dashscope":1})
    def test_transport_paths_mocked_no_network(self):
        import httpx,requests
        with tempfile.TemporaryDirectory() as t:
            p=Path(t).resolve();(p/"python-service").mkdir()
            (p/"demo-workspace.json").write_text(json.dumps({"kind":"agentcraft-isolated-demo-v1","work":str(p),"project":"E:/synthetic-project"}))
            g.Ledger(p/"stage7-provider-attempts.sqlite3",{"deepseek":3,"dashscope":2},"a"*32)
            (p/"stage7-budget.json").write_text(json.dumps({"kind":"stage7-provider-budget-v1","work":str(p),"limits":{"deepseek":3,"dashscope":2},"input_bytes":g.BYTES,"max_output_tokens":g.MAX_OUTPUT,"ledger_file_id":g.file_identity(p/"stage7-provider-attempts.sqlite3"),"profile":g.PROFILE,"ledger_id":"a"*32}))
            pwd=Path.cwd();os.chdir(p)
            calls=[]
            def sync(_self,request):
                calls.append("httpx")
                if len(calls)==1:raise RuntimeError("synthetic transport failure")
                return httpx.Response(200)
            async def asynchronous(_self,request):
                calls.append("async")
                return httpx.Response(200)
            def request_adapter(_self,request,*args,**kw):
                calls.append("requests");r=requests.Response();r.status_code=200;return r
            # Replacing lower boundaries with mocks guarantees zero external I/O.
            with patch.object(httpx.Client,"_send_single_request",sync),patch.object(httpx.AsyncClient,"_send_single_request",asynchronous),patch.object(requests.adapters.HTTPAdapter,"send",request_adapter):
                try:
                    g.install(p)
                    with httpx.Client(trust_env=False) as client:
                        with self.assertRaises(RuntimeError):client._send_single_request(httpx.Request("POST",GEN,content=gen()))
                        self.assertEqual(client._send_single_request(httpx.Request("POST",GEN,content=gen())).status_code,200)
                        with self.assertRaises(g.BudgetDenied):client._send_single_request(httpx.Request("POST","https://untrusted.invalid/x",content=gen()))
                    async def use_async():
                        async with httpx.AsyncClient(trust_env=False) as client:
                            return await client._send_single_request(httpx.Request("POST",GEN,content=gen()))
                    self.assertEqual(asyncio.run(use_async()).status_code,200)
                    adapter=requests.adapters.HTTPAdapter()
                    prepared=requests.Request("POST",EMB,data=emb("test")).prepare()
                    self.assertEqual(adapter.send(prepared).status_code,200)
                    self.assertEqual(adapter.send(prepared).status_code,200)
                    with self.assertRaises(g.BudgetDenied):adapter.send(prepared)
                    summary=g.Ledger(p/"stage7-provider-attempts.sqlite3",{"deepseek":3,"dashscope":2},"a"*32,create=False).summary()
                    self.assertEqual(summary["deepseek"]["attempts"],3)
                    self.assertEqual(summary["dashscope"]["attempts"],2)
                    self.assertEqual(calls,["httpx","httpx","async","requests","requests"])
                finally:os.chdir(pwd)

class CostTests(unittest.TestCase):
    def test_conservative_cost_cap_never_refunds(self):
        with tempfile.TemporaryDirectory() as t:
            ledger=g.Ledger(Path(t)/"ledger.sqlite3")
            d=("deepseek","deepseek-flash",10000,1000,128+32*32)
            e=("dashscope","text-embedding-v1",3000,0,128+32*25)
            for _ in range(120):
                ident=ledger.reserve(d);ledger.status(ident,500)
            accepted=0
            for _ in range(350):
                try:ledger.reserve(e);accepted+=1
                except g.BudgetDenied:break
            self.assertLess(accepted,350)
            total=ledger.summary()["total_reserved_microyuan"]
            expected=120*(2*(10000+1152)+8*1000)+accepted*((7*(3000+928)+9)//10)
            self.assertEqual(total,expected)
            self.assertLessEqual(total,g.COST_CAP)
            self.assertGreater(total+((7*(3000+928)+9)//10),g.COST_CAP)
            with self.assertRaises(g.BudgetDenied):ledger.reserve(e)
            self.assertEqual(ledger.summary()["total_reserved_microyuan"],total)

    def test_cross_process_shared_ledger_and_missing_identity(self):
        import subprocess,sys
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"ledger.sqlite3";limits={"deepseek":3,"dashscope":1}
            g.Ledger(p,limits,"b"*32)
            code=r"""
import socket,sys
def deny(*a,**k):raise AssertionError("network forbidden")
socket.socket.connect=socket.socket.connect_ex=socket.create_connection=socket.getaddrinfo=deny
from stage7_budget_guard import Ledger,BudgetDenied
l=Ledger(sys.argv[1],{"deepseek":3,"dashscope":1},"b"*32,create=False)
try:l.reserve(("deepseek","deepseek-flash",100,100,128))
except BudgetDenied:sys.exit(15)
"""
            processes=[subprocess.Popen([sys.executable,"-c",code,str(p)],cwd=Path(__file__).parent) for _ in range(12)]
            codes=[x.wait(timeout=20) for x in processes]
            self.assertEqual(codes.count(0),3)
            self.assertEqual(codes.count(15),9)
            with self.assertRaises(g.BudgetDenied):g.Ledger(p,limits,"c"*32,create=False)
            with self.assertRaises(g.BudgetDenied):g.Ledger(Path(t)/"missing.sqlite3",limits,"b"*32,create=False)
            self.assertFalse((Path(t)/"missing.sqlite3").exists())

if __name__=="__main__":unittest.main()
