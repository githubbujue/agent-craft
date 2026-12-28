"""Relax public topic false positives without exporting sensitive values/history."""
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config import config
from intent.classifier import IntentType
from tools.public_web_query import (private_topic, resolve_public_query, resolve_conversation_query,
                                    public_reference_request, usable_result, contextual_candidate)
from tools.web_search import safe_public_query
from workflows import knowledge_qa_agent as qa
from test_stream_rag_chains import setup
from test_deepseek_web_search import deepseek_config
from test_public_web_query import with_history
from test_public_web_context_slots import clocked

CLOCK=date(2026,12,28)
def user(text):return {"role":"user","content":text}

@pytest.mark.parametrize("text",[
    "查询重庆大学官网联系方式","查北京大学官方邮箱","查询故宫博物院公开地址",
    "联网查询公开密码学论文","搜索OpenAI API key申请方法","查询账号安全规范",
    "查iPhone 17 Pro电池容量","查询DeepSeek API价格","查公开人物李白代表作",
    "查公开论文《Attention Is All You Need》","查公开学术内部机制研究",
])
def test_public_topic_keywords_are_not_personal_data(text):
    assert not private_topic(text)
    assert safe_public_query(text)

@pytest.mark.parametrize("text",[
    "查我的同学的联系方式","查张三手机号","查某教授私人电话","帮我查邮箱 user@example.test",
    "查手机号13900000000","查电话号码 139 0000 0000","查询账号12345678",
    "查询用户ID:abc12345","我的密码是synthetic123","API key=synthetic-value",
    "查公司的内部财务数据","查我们公司内部合同","搜索本地知识库资料","查我上传的论文主要方法",
    "我家附近天气","查当前GPS:29.12","查门牌123号楼的房间号","查C:\\private\\tok.txt",
    "不要联网查重庆大学官网",
])
def test_hard_privacy_and_optout_remain_closed(text):
    assert not safe_public_query(text)
    assert not resolve_public_query(text,True,today=CLOCK).query

@pytest.mark.parametrize("seq,expected",[
    (["查DeepSeek API价格","OpenAI的呢","这个公司官网呢","官方联系方式呢"],
     ["DeepSeek API 价格","OpenAI API 价格","OpenAI 官网","OpenAI 官方 联系方式"]),
    (["查论文《Attention Is All You Need》","它的主要方法","实验呢"],
     ["Attention Is All You Need 论文","Attention Is All You Need 论文 主要方法","Attention Is All You Need 论文 实验结果"]),
    (["查Python 3.12版本变化","3.13呢"],
     ["Python 3.12 版本变化 发行说明","Python 3.13 版本变化 发行说明"]),
    (["查iPhone 17 Pro电池容量","续航呢"],
     ["iPhone 17 Pro 电池容量","iPhone 17 Pro 续航"]),
    (["查李白代表作","杜甫呢"],
     ["李白 代表作","杜甫 代表作"]),
    (["今天重庆天气如何","巴黎的呢","明天呢"],
     ["重庆 天气 2026-12-28","巴黎 天气 2026-12-28","巴黎 天气 2026-12-29"]),
])
def test_reference_and_weather_slot_sequences(seq,expected):
    hist=[]
    for text,q in zip(seq,expected):
        plan=resolve_conversation_query(text,False,hist,CLOCK)
        assert plan.query==q and plan.required,(text,plan)
        hist.extend([user(text),{"role":"assistant","content":"PRIVATE_OLD_ASSISTANT_HISTORY"}])

def test_ordinary_technical_questions_do_not_force_web_and_switch_breaks_context():
    p=resolve_public_query("请解释Python语言的基本语法规则",False,today=CLOCK)
    assert not p.required
    p=resolve_conversation_query("它有什么特点？",False,[user("请解释Python语言的基本语法规则")],CLOCK)
    assert not p.required
    p=resolve_conversation_query("它的主要方法",False,[user("查论文《Attention Is All You Need》"),user("公司内部报销制度")],CLOCK)
    assert not p.query
    assert not resolve_conversation_query("我家附近的呢",False,[user("今天重庆天气如何")],CLOCK).query
    assert not resolve_conversation_query("官方联系方式呢",False,[user("查李白代表作")],CLOCK).query
    assert not resolve_conversation_query("不要联网，OpenAI的呢",False,[user("查DeepSeek API价格")],CLOCK).query

def test_weather_same_day_official_date_and_conflicting_long_range():
    plan=resolve_public_query("今天重庆天气如何",False,today=CLOCK)
    official={"title":"中国天气网 重庆沙坪坝天气预报","summary":"重庆沙坪坝 中央气象台数据 11:30更新 28日白天多云 13℃，28日夜间阴 6℃","date":"2026-12-28T00:00:00+08:00"}
    assert usable_result(plan,official)
    assert not usable_result(plan,{**official,"date":"2026-12-27T00:00:00+08:00"})
    longrange={"title":"重庆洪崖洞15天预报","summary":"重庆 2026年12月28日 周日 少云 12℃ / 5℃","date":"2026-12-28"}
    assert not usable_result(plan,longrange)
    missing_row={"title":"重庆洪崖洞15天预报","summary":"重庆 2026年12月28日 天气 页面更新，15天预报：周日 少云 12℃ / 5℃","date":"2026-12-28"}
    assert not usable_result(plan,missing_row)
    old_year={"title":"重庆天气 2025年12月28日","summary":"2025年12月28日 重庆天气 晴","date":"2025-12-28"}
    assert not usable_result(plan,old_year)
    tomorrow=resolve_public_query("明天重庆天气如何",False,today=CLOCK)
    future={"title":"重庆天气预报","summary":"重庆 29日白天 多云 12℃","date":"2026-12-28"}
    assert usable_result(tomorrow,future)

def test_static_price_reference_undated_official_evidence_and_not_wrong_entity():
    plan=resolve_public_query("查DeepSeek API价格",False,today=CLOCK)
    assert plan.domain=="pricing" and not plan.kind and plan.required
    assert usable_result(plan,{"title":"DeepSeek API pricing","summary":"DeepSeek API tokens public list price","url":"https://example.test/pricing"})
    assert not usable_result(plan,{"title":"DeepSeek API config tutorial","summary":"configure API key"})
    assert not usable_result(plan,{"title":"DifferentProvider API pricing","summary":"DifferentProvider API list price"})

def test_actual_private_sse_reference_queries_and_sync_safe_context(setup,deepseek_config,monkeypatch,clocked):
    s=setup
    history=[]
    post=with_history(s,monkeypatch,history,[])
    s.router.classifier.classify.return_value=SimpleNamespace(intent=IntentType.CHITCHAT)
    sent=[]
    def response(*args,**kwargs):
        q=kwargs["json"]["query"];sent.append(q)
        # The provider never receives the assistant response, old Java summary,
        # synthetic account ID, or any past turn beyond the final public query.
        hit={"url":"https://public.example.test/reference","title":q,
             "summary":q+" official public reference pricing API version documentation methods experiment contact support"}
        r=Mock(status_code=200);r.json.return_value={"results":[hit]};return r
    post.side_effect=response
    from api import routes
    monkeypatch.setattr(routes,"router_agent",s.router)
    app=FastAPI();app.include_router(routes.router,prefix="/api")
    headers={"X-Internal-Token":config.INTERNAL_TOKEN}
    cases=[("查DeepSeek API价格","DeepSeek API 价格"),
           ("OpenAI的呢","OpenAI API 价格"),
           ("这个公司官网呢","OpenAI 官网"),
           ("官方联系方式呢","OpenAI 官方 联系方式")]
    with TestClient(app) as client:
        assert client.post("/api/ask/stream",json={"question":"OpenAI的呢"}).status_code==401
        for text,q in cases:
            body={"question":text,"context":"PRIVATE_SYNTHETIC_HISTORY","conversation_id":"synthetic-cid","user_id":"synthetic-user"}
            with client.stream("POST","/api/ask/stream",headers=headers,json=body) as resp:
                assert resp.status_code==200
                events=[json.loads(l[5:].strip()) for l in resp.iter_lines() if l.startswith("data:")]
            assert events[0]["task_type"]=="knowledge_qa" and len([e for e in events if e["type"]=="end"])==1
            assert len(events[-1]["sources"])==3  # two KB documents + one public static source
            assert sent[-1]==q and s.agent.llm_service.get_answer_stream.call_args.kwargs["public_query"]==q
            history.extend([user(text),{"role":"assistant","content":"PRIVATE_SYNTHETIC_ASSISTANT"}])
        # Switch independent session history to explicit paper topic; sync entry.
        history[:]=[user("查论文《Attention Is All You Need》")]
        r=client.post("/api/ask",headers=headers,json={"question":"它的主要方法","conversation_id":"synthetic-cid","user_id":"synthetic-user"})
        assert r.status_code==200 and r.json()["task_type"]=="knowledge_qa"
        assert sent[-1]=="Attention Is All You Need 论文 主要方法"
    assert post.call_count==5
    assert all("PRIVATE" not in q for q in sent)

@pytest.mark.parametrize("text",["员工报销费用是多少","查员工报销费用","查询公司的采购费用","保修费用是多少"])
def test_ordinary_business_or_underspecified_price_not_automatic_web(text):
    plan=resolve_public_query(text,False,today=CLOCK)
    assert not plan.required and not plan.query
    assert not public_reference_request(text) or "保修" in text

def test_clear_public_regulatory_lookup_still_allowed():
    assert resolve_public_query("请联网搜索公开员工报销法规",True,today=CLOCK).query
    assert not resolve_public_query("请联网搜索公司内部报销记录",True,today=CLOCK).query

pytestmark = pytest.mark.usefixtures('mock_default_library_scope')
