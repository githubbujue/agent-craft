"""Installed SDK integration with mock underlying transports only."""
import json,tempfile,os
from pathlib import Path
from unittest.mock import patch
import socket
def network_forbidden(*args,**kwargs):
    raise AssertionError("NETWORK FORBIDDEN IN OFFLINE TEST")
socket.socket.connect=network_forbidden
socket.socket.connect_ex=network_forbidden
socket.create_connection=network_forbidden
socket.getaddrinfo=network_forbidden
import httpx,httpx2,requests
import stage7_budget_guard as g
with tempfile.TemporaryDirectory() as t:
    p=Path(t).resolve();(p/"python-service").mkdir()
    (p/"demo-workspace.json").write_text(json.dumps({"kind":"agentcraft-isolated-demo-v1","work":str(p),"project":"E:/synthetic-project"}))
    g.Ledger(p/"stage7-provider-attempts.sqlite3",{"deepseek":4,"dashscope":4},"a"*32)
    (p/"stage7-budget.json").write_text(json.dumps({"kind":"stage7-provider-budget-v1","work":str(p),"limits":{"deepseek":4,"dashscope":4},"input_bytes":g.BYTES,"max_output_tokens":g.MAX_OUTPUT,"ledger_file_id":g.file_identity(p/"stage7-provider-attempts.sqlite3"),"profile":g.PROFILE,"ledger_id":"a"*32}))
    old=Path.cwd();os.chdir(p)
    calls=[]
    def mock_http(_self,request):
        calls.append(("deepseek",json.loads(request.content).get("max_tokens")))
        return httpx2.Response(200,request=request,json={"id":"synthetic","object":"chat.completion","created":1,"model":"deepseek-flash","choices":[{"index":0,"message":{"role":"assistant","content":"synthetic"},"finish_reason":"stop"}]})
    def mock_req(_self,request,*args,**kwargs):
        body=json.loads(request.body);n=len(body["input"]["texts"])
        calls.append(("dashscope",n))
        r=requests.Response();r.status_code=200
        r._content=json.dumps({"request_id":"synthetic","output":{"embeddings":[{"embedding":[.1,.2],"text_index":i} for i in range(n)]},"usage":{"total_tokens":1}}).encode()
        r.headers["content-type"]="application/json"
        return r
    try:
        with patch.object(httpx2.Client,"_send_single_request",mock_http),patch.object(requests.adapters.HTTPAdapter,"send",mock_req):
            g.install(p)
            from langchain_openai import ChatOpenAI
            model=ChatOpenAI(api_key="synthetic-test-key",base_url="https://api.deepseek.com",model="deepseek-flash",max_tokens=1000,max_retries=0,extra_body={"thinking":{"type":"disabled"}})
            result=model.invoke("synthetic")
            assert result.content=="synthetic"
            from langchain_community.embeddings import DashScopeEmbeddings
            emb=DashScopeEmbeddings(model="text-embedding-v1",dashscope_api_key="synthetic-only-key")
            result=emb.embed_documents(["a"*2000,"中"*500])
            assert len(result)==2
            assert calls==[("deepseek",1000),("dashscope",1),("dashscope",1)]
            summary=g.Ledger(p/"stage7-provider-attempts.sqlite3",{"deepseek":4,"dashscope":4},"a"*32,create=False).summary()
            assert summary["deepseek"]["attempts"]==1 and summary["dashscope"]["attempts"]==2
            print("SDK_PAYLOAD_HOOKS_AND_BATCH_SPLIT_OK")
    finally:os.chdir(old)
