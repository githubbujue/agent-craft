import json
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from core import provider_telemetry as pt

@pytest.fixture
def captured(monkeypatch):
    rows=[]
    monkeypatch.setattr(pt,"_publish",lambda run,kind,output,status="COMPLETED":rows.append((run,kind,output,status)))
    monkeypatch.setattr(pt,"_current_run",lambda:"synthetic-run")
    return rows

def test_usage_raw_preferred_never_duplicate(captured):
    h=pt.ProviderCallHandler("deepseek","deepseek-flash")
    pt.begin_run("synthetic-run")
    h.on_chat_model_start({"secret":"synthetic private"},[["prompt"]],run_id="call")
    h.on_llm_new_token("",run_id="call")
    h.on_llm_new_token("private answer",run_id="call")
    h.on_retry(None,run_id="call")
    m=SimpleNamespace(usage_metadata={"input_tokens":10,"output_tokens":5,"total_tokens":15})
    r=SimpleNamespace(llm_output={"token_usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}},generations=[[SimpleNamespace(message=m)]])
    h.on_llm_end(r,run_id="call")
    h.on_llm_end(r,run_id="call")
    pt.finish_run("synthetic-run","knowledge_qa",True,"COMPLETED",time.perf_counter(),end_seen=True)
    assert len(captured)==2
    row=captured[0][2]; assert row["usage"]=={"input_tokens":10,"output_tokens":5,"total_tokens":15}
    assert row["ttft_ms"] is not None and row["observed_retry_callbacks"]==1
    assert captured[1][2]["provider_groups"][0]["complete_usage_totals"]["total_tokens"]==15
    assert "private answer" not in str(captured) and "synthetic private" not in str(captured)

def test_missing_failure_and_concurrent_call_ids(captured,monkeypatch):
    h=pt.ProviderCallHandler("compatible","sk-private")
    pt.begin_run("one");pt.begin_run("two")
    monkeypatch.setattr(pt,"_current_run",lambda:"one")
    h.on_chat_model_start(None,None,run_id="a")
    monkeypatch.setattr(pt,"_current_run",lambda:"two")
    h.on_chat_model_start(None,None,run_id="b")
    h.on_llm_error(RuntimeError("private failure"),run_id="b")
    h.on_llm_end(SimpleNamespace(llm_output={"token_usage":{"prompt_tokens":True,"completion_tokens":-1}},generations=[]),run_id="a")
    assert [x[0] for x in captured]==["two","one"]
    assert captured[0][2]["status"]=="FAILED" and captured[0][2]["model"]=="other"
    assert captured[1][2]["usage"]==dict.fromkeys(pt._FIELDS)
    pt.finish_run("one","unknown",False,"COMPLETED",time.perf_counter())
    pt.finish_run("two","unknown",True,"FAILED",time.perf_counter())
    assert "private failure" not in str(captured)
    assert captured[-1][2]["stream_complete"] is False

def test_embedding_client_preserves_response_and_records_observed_total(captured):
    original=Mock()
    resp=SimpleNamespace(status_code=200,usage={"total_tokens":31},output={"embeddings":[[1,2]]})
    original.call.return_value=resp
    client=pt.EmbeddingUsageClient(original,"text-embedding-v1")
    assert client.call(input=["private-a","private-b"]) is resp
    row=captured[0][2]
    assert row["embedding_text_count"]==2 and row["usage"]["total_tokens"]==31
    assert row["usage"]["input_tokens"] is None
    original.call.side_effect=RuntimeError("private key")
    with pytest.raises(RuntimeError):client.call(input="private-c")
    assert captured[1][2]["status"]=="FAILED" and captured[1][2]["usage"]["total_tokens"] is None
    assert "private" not in str(captured)

def test_aggregate_known_missing_not_fabricated():
    rows=[{"provider":"deepseek","model":"deepseek-flash","kind":"generation","status":"COMPLETED","usage":{"input_tokens":5,"output_tokens":2,"total_tokens":7}},
          {"provider":"deepseek","model":"deepseek-flash","kind":"generation","status":"FAILED","usage":{}}]
    g=pt.aggregate(rows)[0]
    assert g["known_usage_subtotal"]["total_tokens"]==7
    assert g["missing_usage_calls"]["total_tokens"]==1 and g["complete_usage_totals"]["total_tokens"] is None
    assert g["provider_http_attempts"] is None

def test_installed_sdk_usage_only_final_stream(captured,monkeypatch):
    import socket
    def deny(*a,**k):raise AssertionError("network forbidden")
    for name in ("connect","connect_ex"):monkeypatch.setattr(socket.socket,name,deny)
    monkeypatch.setattr(socket,"getaddrinfo",deny)
    monkeypatch.setattr(socket,"create_connection",deny)
    import httpx2
    frames=[
        {"id":"synthetic","object":"chat.completion.chunk","created":1,"model":"deepseek-flash","choices":[{"index":0,"delta":{"role":"assistant","content":"synthetic"},"finish_reason":None}]},
        {"id":"synthetic","object":"chat.completion.chunk","created":1,"model":"deepseek-flash","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]},
        {"id":"synthetic","object":"chat.completion.chunk","created":1,"model":"deepseek-flash","choices":[],"usage":{"prompt_tokens":9,"completion_tokens":2,"total_tokens":11}}]
    b=("".join("data: "+json.dumps(x)+"\n\n" for x in frames)+"data: [DONE]\n\n").encode()
    def mock_send(self,request):
        assert json.loads(request.content)["stream_options"]=={"include_usage":True}
        return httpx2.Response(200,request=request,headers={"content-type":"text/event-stream"},content=b)
    monkeypatch.setattr(httpx2.Client,"_send_single_request",mock_send)
    from langchain_openai import ChatOpenAI
    h=pt.ProviderCallHandler("deepseek","deepseek-flash")
    m=ChatOpenAI(api_key="synthetic-only",base_url="https://api.deepseek.com",model="deepseek-flash",max_retries=0,streaming=True,stream_usage=True,callbacks=[h])
    chunks=list(m.stream("synthetic"))
    assert len(captured)==1
    row=captured[0][2]
    assert row["usage"]=={"input_tokens":9,"output_tokens":2,"total_tokens":11}
    assert row["usage_source"]=="sdk_normalized_usage_metadata"
    assert row["ttft_ms"] is not None

# Exercise the same FastAPI entry points and private auth fixture, no provider calls.
from test_private_api_auth import private_client, TOKEN

def test_actual_sse_and_sync_metrics(private_client,monkeypatch):
    client,agent,*_=private_client
    seen=[]
    monkeypatch.setattr(pt,"_publish",lambda run,kind,output,status="COMPLETED":seen.append((run,kind,output,status)))
    headers={"X-Internal-Token":TOKEN}
    body={"question":"synthetic question","conversation_id":"11","user_id":"7","is_admin":False}
    res=client.post("/api/ask",json=body,headers=headers)
    assert res.status_code==200
    assert seen[-1][1]=="run_metrics" and seen[-1][2]["stream"] is False
    assert seen[-1][2]["observed_sdk_calls"]==0
    agent.route_stream.side_effect=lambda **kwargs:iter([json.dumps({"type":"routed","task_type":"knowledge_qa"}),json.dumps({"type":"token","content":"synthetic"}),json.dumps({"type":"end","content":"synthetic"})])
    assert client.post("/api/ask/stream",json=body,headers=headers).status_code==200
    metric=seen[-1][2]
    assert metric["stream_complete"] and metric["route"]=="knowledge_qa" and metric["ttft_ms"] is not None
    assert "synthetic question" not in str(seen)
    agent.route_stream.side_effect=lambda **kwargs:iter([json.dumps({"type":"routed","task_type":"reasoning"}),json.dumps({"type":"token","content":"synthetic partial"}),json.dumps({"type":"error","content":"synthetic private failure"})])
    assert client.post("/api/ask/stream",json=body,headers=headers).status_code==200
    metric=seen[-1][2]
    assert metric["route"]=="reasoning" and metric["status"]=="FAILED" and not metric["stream_complete"]
    assert "synthetic private failure" not in str(seen)
