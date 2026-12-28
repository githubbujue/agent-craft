import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config import config
from intent.classifier import IntentType
from tools.web_search import WebSearchTool, safe_public_query, explicit_web_search
from test_stream_rag_chains import setup, run_stream, event_records


PUBLIC_QUERY = "请联网搜索NASA Artemis计划的官方介绍"
HIT = {
    "url": "https://www.example.test/artemis",
    "title": "Public Artemis facts",
    "snippet": "Short UI excerpt",
    "summary": "Detailed public search summary for the model",
    "rerank_score": 0.87,
}


@pytest.fixture
def deepseek_config(monkeypatch):
    for name, value in {
        "WEB_SEARCH_MODE": "tool", "WEB_SEARCH_PROVIDER": "deepseek",
        "WEB_SEARCH_ENABLED": True, "WEB_SEARCH_TOP_K": 5, "WEB_SEARCH_TIMEOUT_MS": 8000,
        "LLM_PROVIDER": "deepseek", "LLM_API_KEY": "synthetic-generation",
        "DASHSCOPE_API_KEY": "synthetic-embedding", "TAVILY_API_KEY": "synthetic-tavily",
    }.items():
        monkeypatch.setattr(config, name, value)


def response(status=200, payload=None):
    r = Mock(status_code=status)
    r.json.return_value = {"results": [HIT]} if payload is None else payload
    return r


def test_deepseek_search_official_endpoint_and_normalized_sources(deepseek_config, monkeypatch):
    raw = [HIT, HIT, None, {"url": "javascript:alert(1)", "snippet": "bad"},
           {"url": "http://127.0.0.1/test", "summary": "private"},
           {"url": "https://example.test/empty"}, {"url": ["bad"], "summary": "bad"}]
    post = Mock(return_value=response(payload={"results": raw}))
    monkeypatch.setattr(requests, "post", post)
    tool = WebSearchTool()
    out = tool.execute({"query": PUBLIC_QUERY, "top_k": 200})
    assert tool.metadata.max_retries == 0
    assert out["count"] == 1
    assert out["results"][0] == {"title": HIT["title"], "url": HIT["url"],
        "snippet": HIT["snippet"], "summary": HIT["summary"], "score": HIT["rerank_score"]}
    post.assert_called_once_with(
        "https://api.deepseek.com/v1/tools/search",
        headers={"Authorization": "Bearer synthetic-generation", "Content-Type": "application/json"},
        json={"query": PUBLIC_QUERY, "count": 10, "need_content": False},
        timeout=8.0, allow_redirects=False)


@pytest.mark.parametrize("status", [401, 402, 429, 500, 302])
def test_search_errors_not_retried_or_parsed(deepseek_config, monkeypatch, status):
    r = response(status=status)
    post = Mock(return_value=r)
    monkeypatch.setattr(requests, "post", post)
    result = WebSearchTool().execute({"query": PUBLIC_QUERY})
    assert result == {"results": [], "count": 0, "error": f"search_http_{status}"}
    post.assert_called_once()
    r.json.assert_not_called()


@pytest.mark.parametrize("payload", [{"results": []}, {"results": [{"url": "https://example.test", "title": "missing summary"}]}])
def test_zero_valid_results(deepseek_config, monkeypatch, payload):
    post = Mock(return_value=response(payload=payload))
    monkeypatch.setattr(requests, "post", post)
    assert WebSearchTool().execute({"query": PUBLIC_QUERY}) == {"results": [], "count": 0, "raw_count": len(payload["results"])}
    post.assert_called_once()


def test_timeout_and_malformed_response(deepseek_config, monkeypatch):
    post = Mock(side_effect=requests.Timeout("sensitive body must not be returned"))
    monkeypatch.setattr(requests, "post", post)
    tool = WebSearchTool()
    assert tool.execute({"query": PUBLIC_QUERY})["error"] == "search_timeout"
    post.assert_called_once()
    post.reset_mock(side_effect=True)
    post.return_value = response(payload={"bad": "response"})
    assert tool.execute({"query": PUBLIC_QUERY})["error"] == "search_invalid_response"
    post.assert_called_once()
    post.reset_mock()
    r = response()
    r.json.side_effect = ValueError("sensitive provider body")
    post.return_value = r
    assert tool.execute({"query": PUBLIC_QUERY})["error"] == "search_invalid_json"
    post.assert_called_once()


@pytest.mark.parametrize("query", [
    "联网搜索公司内部资料", "联网搜索 api_key=synthetic-value", "联网搜索 user@example.test",
    "不要联网搜索公开资料", "它有什么特点？", "a" * 301,
])
def test_private_context_or_opt_out_never_leaves_app(deepseek_config, monkeypatch, query):
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    assert not safe_public_query(query)
    assert WebSearchTool().execute({"query": query})["skipped"] == "private_or_oversize_query"
    post.assert_not_called()


def test_missing_generation_key_never_uses_embedding_key(deepseek_config, monkeypatch):
    monkeypatch.setattr(config, "LLM_API_KEY", "")
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    tool = WebSearchTool()
    assert not tool.is_available()
    assert tool.execute({"query": PUBLIC_QUERY})["skipped"] == "deepseek_key_missing"
    post.assert_not_called()


def test_mode_off_and_provider_mismatch_skip(deepseek_config, monkeypatch):
    post = Mock()
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(config, "WEB_SEARCH_MODE", "off")
    assert WebSearchTool().execute({"query": PUBLIC_QUERY})["skipped"] == "web_search_mode_off"
    monkeypatch.setattr(config, "WEB_SEARCH_MODE", "tool")
    monkeypatch.setattr(config, "LLM_PROVIDER", "bailian")
    assert WebSearchTool().execute({"query": PUBLIC_QUERY})["skipped"] == "deepseek_generation_provider_required"
    post.assert_not_called()


def test_existing_tavily_provider_preserved(deepseek_config, monkeypatch):
    monkeypatch.setattr(config, "WEB_SEARCH_PROVIDER", "tavily")
    post = Mock(return_value=response(payload={"results": [{"url": "https://example.test",
        "title": "Tavily", "content": "Public snippet", "score": 0.5}]}))
    monkeypatch.setattr(requests, "post", post)
    out = WebSearchTool().execute({"query": PUBLIC_QUERY, "top_k": 3})
    assert out["count"] == 1 and out["results"][0]["summary"] == "Public snippet"
    assert post.call_args.args[0] == "https://api.tavily.com/search"
    assert post.call_args.kwargs["json"]["max_results"] == 3


def attach_search(s, monkeypatch, payload=None, status=200):
    tool = WebSearchTool()
    post = Mock(return_value=response(status=status, payload=payload))
    monkeypatch.setattr(requests, "post", post)
    s.registry.has_tool.side_effect = lambda name: name in ("web_search", "conversation_memory_write")
    s.registry.get_tool.return_value = tool
    s.registry.invoke_tool.side_effect = lambda name, args: tool.execute(args) if name == "web_search" else {}
    return post


def test_explicit_search_actual_authenticated_sse_preserves_kb_and_citations(setup, deepseek_config, monkeypatch):
    s = setup
    post = attach_search(s, monkeypatch)
    s.router.classifier.classify.return_value = SimpleNamespace(intent=IntentType.CHITCHAT)
    from api import routes
    monkeypatch.setattr(routes, "router_agent", s.router)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    with TestClient(app) as client:
        with client.stream("POST", "/api/ask/stream",
                           headers={"X-Internal-Token": config.INTERNAL_TOKEN},
                           json={"question": PUBLIC_QUERY, "context": "PRIVATE SYNTHETIC CONTEXT",
                                 "conversation_id": "synthetic-test-cid"}) as result:
            assert result.status_code == 200
            events = [json.loads(line[5:].strip()) for line in result.iter_lines() if line.startswith("data:")]
    assert events[0]["task_type"] == "knowledge_qa"
    assert events[-2]["type"] == "end" and "已结合知识库资料与联网搜索结果" in events[-2]["content"]
    sources = events[-1]["sources"]
    assert len(sources) == 3
    web = sources[-1]
    assert web["doc_id"] == "web:" + HIT["url"]
    assert web["source"] == HIT["url"] and web["snippet"] == HIT["snippet"]
    post.assert_called_once()
    assert post.call_args.kwargs["json"]["query"] == PUBLIC_QUERY
    assert "PRIVATE SYNTHETIC CONTEXT" not in str(post.call_args.kwargs["json"])
    generation_docs = s.agent.llm_service.get_answer_stream.call_args.kwargs["context_docs"]
    assert HIT["summary"] in generation_docs[-1].page_content
    assert len(event_records(s, "web_search")) == 1
    assert event_records(s, "web_search")[0].data["output"]["provider"] == "deepseek"
    assert event_records(s, "web_search")[0].data["output"]["trigger"] == "explicit"
    assert len(event_records(s, "run_completed")) == 1
    assert not event_records(s, "run_failed")
    assert "".join(x["content"] for x in events if x["type"] == "token") == events[-2]["content"]


def test_sufficient_knowledge_no_paid_search(setup, deepseek_config, monkeypatch):
    s = setup
    post = attach_search(s, monkeypatch)
    events = run_stream(s, "请解释Python语言的基本语法规则")
    assert events[-1]["sources"]
    post.assert_not_called()
    assert not event_records(s, "web_search")


@pytest.mark.parametrize("kb_count", [0, 1])
def test_missing_or_weak_knowledge_uses_one_supplemental_search(setup, deepseek_config, monkeypatch, kb_count):
    s = setup
    s.agent.vector_store.search.return_value = s.agent.vector_store.search.return_value[:kb_count]
    post = attach_search(s, monkeypatch)
    events = run_stream(s, "请解释NASA Artemis计划的公开历史")
    post.assert_called_once()
    assert len(events[-1]["sources"]) == kb_count + 1
    assert events[-1]["sources"][-1]["source"] == HIT["url"]
    assert event_records(s, "web_search")[0].data["output"]["trigger"] == "insufficient_kb"


@pytest.mark.parametrize("status", [200, 429])
def test_explicit_no_hits_or_error_has_no_invented_web_citations(setup, deepseek_config, monkeypatch, status):
    s = setup
    s.agent.vector_store.search.return_value = []
    post = attach_search(s, monkeypatch, payload={"results": []}, status=status)
    events = run_stream(s, PUBLIC_QUERY)
    assert events[-1]["sources"] == []
    assert "可用联网来源" in events[-2]["content"]
    s.agent.llm_service.get_answer_stream.assert_not_called()
    trace = event_records(s, "web_search")
    assert len(trace) == 1 and trace[0].data["output"]["hits"] == 0
    assert trace[0].data.get("status") == ("FAILED" if status == 429 else None)
    post.assert_called_once()


def test_private_query_skipped_before_invocation(setup, deepseek_config, monkeypatch):
    s = setup
    s.agent.vector_store.search.return_value = []
    post = attach_search(s, monkeypatch)
    events = run_stream(s, "请联网搜索公司内部资料")
    assert events[-1]["sources"] == []
    assert event_records(s, "web_search")[0].data["status"] == "SKIPPED"
    assert not event_records(s, "web_search")[0].data["input"]
    post.assert_not_called()


pytestmark = pytest.mark.usefixtures('mock_default_library_scope')
