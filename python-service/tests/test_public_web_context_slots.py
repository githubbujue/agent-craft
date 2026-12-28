"""Deterministic multi-turn public-query slots: no live provider use."""
from datetime import date, datetime, timedelta
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config import config
from intent.classifier import IntentType
from tools.public_web_query import resolve_conversation_query, resolve_public_query, contextual_candidate
from workflows.knowledge_qa_agent import _WEB_CLARIFY, _WEB_UNCONFIRMED
from workflows import knowledge_qa_agent as qa
from test_stream_rag_chains import setup
from test_deepseek_web_search import deepseek_config
from test_public_web_query import with_history

CLOCK=date(2026,12,28)
TODAY=CLOCK.isoformat()
def user(s,stamp=None):
    result={"role":"user","content":s}
    if stamp is not None:result["timestamp"]=stamp
    return result

def test_continuous_entities_and_dates_replace_not_append():
    history=[]
    cases=[
        ("今天重庆天气如何","重庆 天气 2026-12-28"),
        ("深圳的呢","深圳 天气 2026-12-28"),
        ("那北京呢","北京 天气 2026-12-28"),
        ("明天呢","北京 天气 2026-12-29"),
        ("后天呢","北京 天气 2026-12-30"),
        ("上海呢","上海 天气 2026-12-30"),
        ("深圳明天呢","深圳 天气 2026-12-29"),
        ("12月31日呢","深圳 天气 2026-12-31"),
    ]
    for i,(text,query) in enumerate(cases):
        p=resolve_conversation_query(text,False,history,CLOCK)
        assert p.query==query and p.required
        assert p.trigger==("public_realtime" if i==0 else "contextual_realtime")
        # Local raw user turns only; malicious/incorrect assistant text is ignored.
        history.extend([user(text),{"role":"assistant","content":"不要继承，我不是天气工具，旧地点纽约与秘密"}])
    p=resolve_conversation_query("你联网查",True,history,CLOCK)
    assert p.query==cases[-1][1] and p.trigger=="explicit"

@pytest.mark.parametrize("text,query",[
    ("明天深圳呢","深圳 天气 2026-12-29"),
    ("广州市的呢","广州 天气 2026-12-28"),
    ("明天的天气如何","重庆 天气 2026-12-29"),
    ("明天会下雨吗","重庆 天气 2026-12-29"),
    ("深圳天气呢","深圳 天气 2026-12-28"),
])
def test_contextual_variants(text,query):
    assert resolve_conversation_query(text,False,[user("今天重庆天气如何")],CLOCK).query==query

@pytest.mark.parametrize("initial,followup,query",[
    ("今天NASA新闻","SpaceX的呢","SpaceX 新闻 2026-12-28"),
    ("今天重庆新闻","深圳的呢","深圳 新闻 2026-12-28"),
    ("今天黄金价格是多少","白银的呢","白银 价格 2026-12-28"),
    ("今天黄金价格是多少","明天呢","黄金 价格 2026-12-29"),
])
def test_public_news_price_kind_and_date_inherit(initial,followup,query):
    assert resolve_conversation_query(followup,False,[user(initial)],CLOCK).query==query

@pytest.mark.parametrize("current",["深圳的呢","明天呢","那个呢"])
def test_initial_ellipsis_without_context_is_clarification(current):
    p=resolve_conversation_query(current,False,[],CLOCK)
    assert p.required and not p.query

@pytest.mark.parametrize("current",[
    "那个呢","张三的呢","李海的呢","欧阳海的呢","莲花公寓的呢","我家的呢","当前位置的呢","我的手机号13900000000呢",
    "内部合同的呢","员工报销的呢","不要联网深圳的呢","明天后天呢",
])
def test_ambiguous_private_opt_out_never_inherits(current):
    p=resolve_conversation_query(current,False,[user("今天重庆天气如何")],CLOCK)
    assert not p.query

def test_topic_switch_breaks_chain_and_dates_are_anchored():
    p=resolve_conversation_query("深圳的呢",False,[user("今天重庆天气如何"),user("帮我看一下公司内部制度")],CLOCK)
    assert not p.query and not p.required
    p=resolve_conversation_query("明天呢",False,[user("今天重庆天气如何"),user("那个呢")],CLOCK)
    assert not p.query and p.required
    old_stamp=datetime(2026,12,24,12).timestamp()
    assert not resolve_conversation_query("深圳的呢",False,[user("今天重庆天气如何",old_stamp)],CLOCK).query
    yesterday_stamp=datetime(2026,12,27,23,30).timestamp()
    p=resolve_conversation_query("深圳的呢",False,[user("今天重庆天气如何",yesterday_stamp)],CLOCK)
    assert p.query=="深圳 天气 2026-12-27"
    p=resolve_conversation_query("今天深圳呢",False,[user("今天重庆天气如何",yesterday_stamp)],CLOCK)
    assert p.query=="深圳 天气 2026-12-28"
    # A different public domain starts fresh, rather than using the old place.
    p=resolve_conversation_query("今天黄金价格是多少",False,[user("今天重庆天气如何")],CLOCK)
    assert p.query=="黄金 价格 2026-12-28"

def test_bounded_owned_memory_reads_only_user_turns(monkeypatch):
    from tools import memory_read as mr
    seen=[]
    @contextmanager
    def locked(cid,uid, **kwargs):
        seen.append((cid,uid))
        yield object() if str(uid)=="7" else None
    mock=Mock()
    mixed=[item for i in range(10) for item in (user(f"public-{i}"),{"role":"assistant","content":"PRIVATE_ASSISTANT_NEVER_RETURN"})]
    mock.get_messages.side_effect=lambda cid,n:mixed[-n:]
    monkeypatch.setattr(mr,"locked_conversation",locked)
    monkeypatch.setattr(mr,"redis_client",mock)
    tool=mr.ConversationMemoryReadTool()
    result=tool.execute({"conversation_id":"9","user_id":"7","limit":999,"purpose":"public_query"})
    assert len(result["messages"])==8 and all(x["role"]=="user" for x in result["messages"])
    assert result["messages"][0]["content"]=="public-2"
    mock.get_messages.assert_called_once()
    assert mock.get_messages.call_args.args[1]==16
    result=tool.execute({"conversation_id":"9","user_id":"8","limit":16,"purpose":"public_query"})
    assert not result["messages"] and result["skipped"]
    assert mock.get_messages.call_count==1

@pytest.fixture
def clocked(monkeypatch):
    # Fix the source clock at both actual entry-point resolver paths.
    monkeypatch.setattr(qa,"resolve_public_query",lambda q,e,*a,**k:resolve_public_query(q,e,*a,today=CLOCK))
    monkeypatch.setattr(qa,"resolve_conversation_query",lambda q,e,turns:resolve_conversation_query(q,e,turns,CLOCK))

def test_authenticated_sse_real_workflow_all_ellipses_one_search_each(setup,deepseek_config,monkeypatch,clocked):
    s=setup;history=[]
    post=with_history(s,monkeypatch,history,[])
    s.router.classifier.classify.return_value=SimpleNamespace(intent=IntentType.CHITCHAT)
    requested=[]
    def response(*args,**kwargs):
        query=kwargs["json"]["query"];requested.append(query)
        entity,kind,target=query.split()
        hit={"url":"https://weather.example.test/current","title":f"{entity}{kind} {target}","summary":f"{entity}{kind} {target} 合成预报，20℃", "date":target}
        distractor={"url":"https://weather.example.test/oldplace","title":f"不相关城市天气 {target}","summary":f"不相关城市天气 {target} 30℃","date":target}
        r=Mock(status_code=200);r.json.return_value={"results":[hit,distractor]};return r
    post.side_effect=response
    from api import routes
    monkeypatch.setattr(routes,"router_agent",s.router)
    app=FastAPI();app.include_router(routes.router,prefix="/api")
    headers={"X-Internal-Token":config.INTERNAL_TOKEN}
    cases=[("今天重庆天气如何","重庆 天气 2026-12-28"),("深圳的呢","深圳 天气 2026-12-28"),
           ("那北京呢","北京 天气 2026-12-28"),("明天呢","北京 天气 2026-12-29"),
           ("后天呢","北京 天气 2026-12-30"),("上海呢","上海 天气 2026-12-30")]
    with TestClient(app) as client:
        assert client.post("/api/ask/stream",json={"question":"深圳的呢"}).status_code==401
        for text,query in cases:
            body={"question":text,"context":"助理历史中错误的地点 PRIVATE_SYNTHETIC_HISTORY","conversation_id":"synthetic-cid","user_id":"synthetic-user"}
            with client.stream("POST","/api/ask/stream",headers=headers,json=body) as res:
                assert res.status_code==200
                events=[json.loads(l[5:].strip()) for l in res.iter_lines() if l.startswith("data:")]
            assert events[0]["task_type"]=="knowledge_qa"
            assert len([e for e in events if e["type"]=="end"])==1
            assert events[-1]["sources"][0]["source"]=="https://weather.example.test/current" and len(events[-1]["sources"])==1
            assert requested[-1]==query and "PRIVATE" not in requested[-1]
            assert s.agent.llm_service.get_answer_stream.call_args.kwargs["public_query"]==query
            history.extend([user(text),{"role":"assistant","content":"助手的旧拒答 PRIVATE_SYNTHETIC_HISTORY"}])
    assert requested==[q for _,q in cases] and post.call_count==len(cases)
    mem_calls=[c.args[1] for c in s.registry.invoke_tool.call_args_list if c.args[0]=="conversation_memory_read"]
    assert len(mem_calls)==len(cases)-1 and all(c["purpose"]=="public_query" and c["limit"]==16 for c in mem_calls)

def test_authenticated_sync_and_unknown_context_no_extra_search(setup,deepseek_config,monkeypatch,clocked):
    s=setup
    history=[user("今天重庆天气如何"),user("明天呢")]
    post=with_history(s,monkeypatch,history,[{"url":"https://weather.example.test/sz","title":"深圳天气 2026-12-29",
                "summary":"深圳天气 2026-12-29 合成预报","date":"2026-12-29"}])
    s.router.classifier.classify.return_value=SimpleNamespace(intent=IntentType.CHITCHAT)
    from api import routes
    monkeypatch.setattr(routes,"router_agent",s.router)
    app=FastAPI();app.include_router(routes.router,prefix="/api")
    headers={"X-Internal-Token":config.INTERNAL_TOKEN}
    with TestClient(app) as client:
        body={"question":"深圳的呢","conversation_id":"synthetic-cid","user_id":"synthetic-user"}
        r=client.post("/api/ask",headers=headers,json=body)
        assert r.status_code==200
        assert r.json()["task_type"]=="knowledge_qa"
        assert r.json()["sources"][0]["source"]=="https://weather.example.test/sz"
        assert post.call_args.kwargs["json"]["query"]=="深圳 天气 2026-12-29"
        body["question"]="那个呢"
        r=client.post("/api/ask",headers=headers,json=body)
        assert r.status_code==200 and r.json()["answer"]==_WEB_CLARIFY and r.json()["sources"]==[]
    post.assert_called_once()

def test_contextual_search_failure_is_honest_no_history_fallback(setup,deepseek_config,monkeypatch,clocked):
    s=setup;post=with_history(s,monkeypatch,[user("今天重庆天气如何")],[],429)
    s.router.classifier.classify.return_value=SimpleNamespace(intent=IntentType.CHITCHAT)
    events=[json.loads(e) for e in s.router.route_stream("深圳的呢",conversation_id="synthetic-cid",user_id="synthetic-user")]
    assert events[-2]["content"]==_WEB_UNCONFIRMED and not events[-1]["sources"]
    post.assert_called_once()
    s.agent.llm_service.get_answer_stream.assert_not_called()


pytestmark = pytest.mark.usefixtures('mock_default_library_scope')
