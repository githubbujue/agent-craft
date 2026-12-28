"""L1/L2 streaming regression; real workflows, synthetic retrieval/LLM/memory."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.documents import Document

from core.config import config
from core.events import EventBus
from core.run_context import set_run_id
from intent.classifier import IntentType
from workflows import knowledge_qa_agent as qa_module
from workflows.knowledge_qa_agent import KnowledgeQAAgent
from workflows.retrieval_agent import RetrievalAgent
from workflows.router_agent import RouterAgent
from tools.question_rewrite import QuestionRewriteTool
from tools.rerank import RerankTool


Q1 = "请解释Python语言的基本语法规则"
Q2 = "它有什么特点？"
Q3 = "请详细比较Redis缓存与MySQL数据库事务机制的优缺点"
REWRITTEN = "Redis缓存的特点"


def event(kind, content):
    return json.dumps({"type": kind, "content": content}, ensure_ascii=False)


def model_stream(**kwargs):
    yield event("start", "")
    yield event("token", "模拟")
    yield event("token", "回答")
    yield event("end", "模拟回答")


def decode(stream):
    return [json.loads(item) for item in stream]


@pytest.fixture
def setup(monkeypatch):
    records = []
    bus = EventBus()
    monkeypatch.setattr(bus, "_handlers", {})
    monkeypatch.setattr(bus, "_global_handlers", [records.append])
    set_run_id("synthetic-stage2-run")
    monkeypatch.setattr(config, "WEB_SEARCH_MODE", "none")
    monkeypatch.setattr(config, "INTERNAL_TOKEN", "synthetic-stage2-token")
    judge = Mock()
    monkeypatch.setattr(qa_module, "trigger_faithfulness_judge", judge)

    registry = Mock()
    registry.has_tool.side_effect = lambda name: name == "conversation_memory_write"
    monkeypatch.setattr(qa_module, "tool_registry", registry)

    a1 = {"content": "Redis 内容 A1", "metadata": {"doc_id": 1, "source": "redis.md",
           "page": 1, "chunk_index": 0, "score": 0.62}}
    a2 = {"content": "Redis 内容 A2", "metadata": {"doc_id": 1, "source": "redis.md",
           "page": 2, "chunk_index": 1, "score": 0.58}}
    b = {"content": "Redis 内容 B", "metadata": {"doc_id": 2, "source": "guide.md",
         "page": 3, "chunk_index": 2, "score": 0.78}}
    candidates = [a1, a2, b]
    reranked = [b, a1, a2]
    retriever = RetrievalAgent.__new__(RetrievalAgent)
    retriever.question_rewrite_tool = Mock()
    retriever.question_rewrite_tool.execute.return_value = {"rewritten_question": REWRITTEN}
    retriever._retrieve_documents = Mock(return_value=candidates)
    retriever.rerank_tool = Mock()
    # Very low reranker scores, deliberately different from cosine scores.
    retriever.rerank_tool.execute.return_value = {
        "reranked_documents": reranked,
        "scores": [0.02, 0.01, 0.005],
        "original_indices": [2, 0, 1],
    }
    retriever.citation_integrator = Mock()
    retriever.citation_integrator.integrate.return_value = {}

    agent = KnowledgeQAAgent.__new__(KnowledgeQAAgent)
    agent.retrieval_agent = retriever
    agent.vector_store = Mock()
    agent.vector_store.search.return_value = [
        Document(page_content=a1["content"], metadata=a1["metadata"]),
        Document(page_content=b["content"], metadata=b["metadata"]),
    ]
    agent._read_conversation_history = Mock(return_value="用户: Redis是什么")
    agent._read_user_memory = Mock(return_value="偏好中文")
    agent._maybe_remember = Mock()
    agent.llm_service = Mock()
    agent.llm_service.get_answer_stream.side_effect = model_stream
    agent.llm_service.get_answer.return_value = "模拟回答"

    router = RouterAgent.__new__(RouterAgent)
    router.knowledge_qa_agent = agent
    router.classifier = Mock()
    router.classifier.classify.return_value = SimpleNamespace(intent=IntentType.KNOWLEDGE_QA)
    router._reasoning_agent = Mock()
    router._reasoning_agent.reason.return_value = {
        "answer": "复杂问题答案", "sources": [{"doc_id": 88, "doc": "comparison.md"}],
    }
    agent._router = router

    yield SimpleNamespace(agent=agent, router=router, retriever=retriever, registry=registry,
                          records=records, judge=judge, candidates=candidates, reranked=reranked)
    set_run_id(None)


def run_stream(s, q=Q2):
    return decode(s.router.route_stream(q, conversation_id="test-cid", user_id="test-user",
                                        context="旧会话摘要"))


def event_records(s, kind):
    return [record for record in s.records if record.event_type == kind]


def assert_one_memory_write(s, expected):
    calls = s.registry.invoke_tool.call_args_list
    assert len(calls) == 2
    assert calls[0].args[0] == calls[1].args[0] == "conversation_memory_write"
    assert calls[0].args[1]["role"] == "user"
    assert calls[1].args[1]["role"] == "assistant"
    assert calls[1].args[1]["content"] == expected
    assert len(event_records(s, "memory_write")) == 1
    assert s.agent._maybe_remember.call_count == 1


def test_l1_keeps_direct_search(setup):
    s = setup
    events = run_stream(s, Q1)
    s.agent.vector_store.search.assert_called_once_with(
        query=Q1, k=5, similarity_threshold=0.45, use_rerank=False)
    s.retriever.question_rewrite_tool.execute.assert_not_called()
    s.retriever.rerank_tool.execute.assert_not_called()
    assert [item["type"] for item in events] == ["routed", "start", "token", "token", "end", "sources"]
    assert events[-2]["content"] == "模拟回答"
    assert events[-1]["task_type"] == "knowledge_qa"
    assert len(event_records(s, "retrieval_completed")) == 1
    assert event_records(s, "sufficiency_evaluated")[0].data["output"]["chain"] == "L1"
    assert_one_memory_write(s, "模拟回答")


def test_l2_rewrites_with_context_reranks_and_normalizes(setup):
    s = setup
    events = run_stream(s)
    assert events[0]["task_type"] == "knowledge_qa"
    s.agent.vector_store.search.assert_not_called()
    rewrite_args = s.retriever.question_rewrite_tool.execute.call_args.args[0]
    assert rewrite_args["question"] == Q2
    assert all(x in rewrite_args["conversation_context"] for x in
               ("旧会话摘要", "Redis是什么", "偏好中文"))
    s.retriever._retrieve_documents.assert_called_once_with(
        REWRITTEN, k=15, similarity_threshold=0.45)
    assert s.retriever.rerank_tool.execute.call_count == 1
    assert s.retriever.rerank_tool.execute.call_args.args[0]["top_k"] == 5
    generated_docs = s.agent.llm_service.get_answer_stream.call_args.kwargs["context_docs"]
    assert all(isinstance(doc, Document) for doc in generated_docs)
    assert [doc.page_content for doc in generated_docs] == [d["content"] for d in s.reranked]
    assert [doc.metadata["score"] for doc in generated_docs] == [0.78, 0.62, 0.58]
    sources = events[-1]["sources"]
    assert [source["doc_id"] for source in sources] == [2, 1]
    assert sources[1]["chunk_count"] == 2
    assert sources[0]["score"] == 0.78
    assert event_records(s, "sufficiency_evaluated")[0].data["output"]["avg_score"] == 0.66
    assert event_records(s, "sufficiency_evaluated")[0].data["output"]["chain"] == "L2"
    assert [record.event_type for record in s.records] == [
        "intent_recognized", "question_rewritten", "retrieval_completed",
        "rerank_completed", "sufficiency_evaluated", "answer_generated", "memory_write",
    ]
    assert_one_memory_write(s, "模拟回答")
    s.judge.assert_called_once()


def test_sync_l2_uses_same_preparation(setup):
    s = setup
    result = s.agent.ask(Q2, conversation_id="test-cid", user_id="test-user", context="摘要")
    assert result["answer"] == "模拟回答"
    assert [source["doc_id"] for source in result["sources"]] == [2, 1]
    s.retriever.question_rewrite_tool.execute.assert_called_once()
    s.retriever.rerank_tool.execute.assert_called_once()
    docs = s.agent.llm_service.get_answer.call_args.args[1]
    assert all(isinstance(doc, Document) for doc in docs)
    assert [doc.page_content for doc in docs] == [d["content"] for d in s.reranked]
    assert len(event_records(s, "retrieval_completed")) == 1
    assert_one_memory_write(s, "模拟回答")


def test_l3_router_unchanged(setup):
    s = setup
    events = run_stream(s, Q3)
    assert events[0]["task_type"] == "reasoning"
    assert [item["type"] for item in events] == ["routed", "token", "sources", "end"]
    assert events[-1]["content"] == "复杂问题答案"
    s.router._reasoning_agent.reason.assert_called_once()
    s.agent.llm_service.get_answer_stream.assert_not_called()
    s.retriever.question_rewrite_tool.execute.assert_not_called()


def test_rewrite_failure_uses_original_query(setup):
    s = setup
    s.retriever.question_rewrite_tool.execute.side_effect = RuntimeError("synthetic rewrite failure")
    events = run_stream(s)
    s.retriever._retrieve_documents.assert_called_once_with(Q2, k=15, similarity_threshold=0.45)
    assert event_records(s, "question_rewritten")[0].data["status"] == "FAILED"
    assert len(event_records(s, "retrieval_completed")) == 1
    assert events[-2]["content"] == "模拟回答"
    assert_one_memory_write(s, "模拟回答")


def test_rerank_failure_retains_candidates_and_citations(setup):
    s = setup
    s.retriever.rerank_tool.execute.side_effect = RuntimeError("synthetic rerank failure")
    events = run_stream(s)
    docs = s.agent.llm_service.get_answer_stream.call_args.kwargs["context_docs"]
    assert [doc.page_content for doc in docs] == [d["content"] for d in s.candidates]
    assert [source["doc_id"] for source in events[-1]["sources"]] == [1, 2]
    assert event_records(s, "rerank_completed")[0].data["status"] == "FAILED"
    assert len(event_records(s, "retrieval_completed")) == 1


def test_citation_auxiliary_failure_does_not_discard_documents(setup):
    s = setup
    s.retriever.citation_integrator.integrate.side_effect = RuntimeError("synthetic citation error")
    events = run_stream(s)
    assert [source["doc_id"] for source in events[-1]["sources"]] == [2, 1]
    assert len(event_records(s, "retrieval_completed")) == 1


def test_l2_zero_hit_uses_existing_general_fallback(setup):
    s = setup
    s.retriever._retrieve_documents.return_value = []
    events = run_stream(s)
    s.retriever.rerank_tool.execute.assert_not_called()
    args = s.agent.llm_service.get_answer_stream.call_args.kwargs
    assert args["context_docs"] == [] and args["enable_search"] is False
    assert events[-1]["sources"] == []
    assert len(event_records(s, "retrieval_completed")) == 1
    assert event_records(s, "sufficiency_evaluated")[0].data["output"]["is_sufficient"] is False
    assert_one_memory_write(s, events[-2]["content"])


def test_l2_retrieval_failure_has_single_failed_retrieval_event(setup):
    s = setup
    s.retriever._retrieve_documents.side_effect = RuntimeError("synthetic retrieval failure")
    events = run_stream(s)
    assert events[-1]["sources"] == []
    assert len(event_records(s, "retrieval_completed")) == 1
    assert event_records(s, "retrieval_completed")[0].data["status"] == "FAILED"
    assert event_records(s, "sufficiency_evaluated")[0].data["output"]["is_sufficient"] is False
    assert_one_memory_write(s, "模拟回答")


def test_l2_unexpected_agent_exception_tries_direct_search(setup):
    s = setup
    s.retriever.retrieve = Mock(side_effect=RuntimeError("unexpected agent exception"))
    events = run_stream(s)
    s.agent.vector_store.search.assert_called_once_with(
        query=Q2, k=5, similarity_threshold=0.45, use_rerank=False)
    assert events[-1]["sources"]
    assert len(event_records(s, "retrieval_completed")) == 1


@pytest.mark.parametrize("mode", ["tool", "bailian"])
def test_web_fallback_notice_is_in_end_and_memory(setup, monkeypatch, mode):
    s = setup
    monkeypatch.setattr(config, "WEB_SEARCH_MODE", mode)
    s.retriever._retrieve_documents.return_value = []
    s.agent._try_web_search = Mock(return_value=[
        Document(page_content="网页内容", metadata={"doc_id": "web:test", "source": "示例",
                 "url": "https://example.test/guide", "score": 0.8}),
    ])
    monkeypatch.setattr(config, "WEB_SEARCH_ENABLED", True)
    s.agent.vector_store.search.return_value = []
    events = run_stream(s, Q1)
    text = "".join(item["content"] for item in events if item["type"] == "token")
    assert text.startswith("🌐 已执行联网搜索" if mode == "tool" else "🌐 已请求联网检索")
    assert events[-2]["content"] == text
    assert_one_memory_write(s, text)
    args = s.agent.llm_service.get_answer_stream.call_args.kwargs
    assert args["enable_search"] is (mode == "bailian")
    if mode == "tool":
        assert events[-1]["sources"][0]["source"] == "https://example.test/guide"
    else:
        assert events[-1]["sources"] == []


def test_limited_knowledge_notice_is_persisted(setup):
    s = setup
    s.retriever._retrieve_documents.return_value = s.candidates[:1]
    s.retriever.rerank_tool.execute.return_value = {
        "reranked_documents": s.candidates[:1], "scores": [0.75],
    }
    events = run_stream(s)
    text = "".join(item["content"] for item in events if item["type"] == "token")
    assert text.startswith("❗知识库中相关内容有限")
    assert events[-2]["content"] == text
    assert_one_memory_write(s, text)


@pytest.mark.parametrize("failure", ["error_event", "missing_end", "exception"])
def test_incomplete_model_stream_never_writes_success_memory(setup, failure):
    s = setup

    def broken(**kwargs):
        yield event("start", "")
        yield event("token", "partial")
        if failure == "error_event":
            yield event("error", "synthetic provider error")
        elif failure == "exception":
            raise RuntimeError("synthetic generator error")

    s.agent.llm_service.get_answer_stream.side_effect = broken
    events = run_stream(s)
    assert events[-1]["type"] == "error"
    assert not any(item["type"] in ("end", "sources") for item in events)
    assert not event_records(s, "answer_generated")
    s.registry.invoke_tool.assert_not_called()
    s.agent._maybe_remember.assert_not_called()
    s.judge.assert_not_called()


def test_direct_generator_disconnect_closes_provider_without_memory(setup):
    s = setup
    closed = []

    def inner(**kwargs):
        try:
            yield event("start", "")
            yield event("token", "part")
            yield event("end", "part")
        finally:
            closed.append(True)

    s.agent.llm_service.get_answer_stream.side_effect = inner
    stream = s.agent.ask_stream(Q2, conversation_id="test-cid", user_id="test-user")
    assert json.loads(next(stream))["type"] == "start"
    assert json.loads(next(stream))["type"] == "token"
    stream.close()
    assert closed == [True]
    assert not event_records(s, "answer_generated")
    s.registry.invoke_tool.assert_not_called()


def test_completed_end_then_disconnect_writes_memory_once(setup):
    s = setup
    stream = s.agent.ask_stream(Q2, conversation_id="test-cid", user_id="test-user")
    for raw in stream:
        item = json.loads(raw)
        if item["type"] == "end":
            assert item["content"] == "模拟回答"
            break
    stream.close()
    assert_one_memory_write(s, "模拟回答")


def http_stream(s, monkeypatch):
    from api import routes
    monkeypatch.setattr(routes, "router_agent", s.router)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    with TestClient(app) as client:
        with client.stream("POST", "/api/ask/stream",
                           headers={"X-Internal-Token": config.INTERNAL_TOKEN},
                           json={"question": Q2, "conversation_id": "test-cid",
                                 "user_id": "test-user", "context": "旧会话摘要"}) as response:
            assert response.status_code == 200
            assert "text/event-stream" in response.headers["content-type"]
            return [json.loads(line[5:].strip()) for line in response.iter_lines()
                    if line.startswith("data:")]


def test_actual_authenticated_http_sse_has_correct_trajectory(setup, monkeypatch):
    s = setup
    events = http_stream(s, monkeypatch)
    assert [item["type"] for item in events] == ["routed", "start", "token", "token", "end", "sources"]
    assert events[-2]["content"] == "模拟回答"
    assert len(event_records(s, "run_started")) == 1
    completed = event_records(s, "run_completed")
    assert len(completed) == 1 and completed[0].data["output"] == "模拟回答"
    assert not event_records(s, "run_failed")
    assert len({record.run_id for record in s.records}) == 1
    assert len(event_records(s, "question_rewritten")) == 1
    assert len(event_records(s, "retrieval_completed")) == 1
    assert len(event_records(s, "rerank_completed")) == 1
    assert_one_memory_write(s, "模拟回答")


def test_actual_http_sse_error_has_failed_not_completed_trace(setup, monkeypatch):
    s = setup
    s.agent.llm_service.get_answer_stream.side_effect = lambda **kwargs: iter([
        event("start", ""), event("token", "partial"), event("error", "synthetic error"),
    ])
    events = http_stream(s, monkeypatch)
    assert events[-1]["type"] == "error"
    assert len(event_records(s, "run_failed")) == 1
    assert not event_records(s, "run_completed")
    s.registry.invoke_tool.assert_not_called()


def test_rewrite_tool_canned_llm_error_preserves_question():
    tool = QuestionRewriteTool.__new__(QuestionRewriteTool)
    tool.llm_service = Mock()
    tool.llm_service.get_answer.return_value = "抱歉，我暂时无法回答这个问题，请稍后再试。"
    out = tool.execute({"question": Q2, "conversation_context": "context"})
    assert out["rewritten_question"] == Q2
    assert out["fallback_reason"] == "rewrite_unavailable"


def test_rerank_tool_unavailable_reports_original_order():
    tool = RerankTool.__new__(RerankTool)
    tool.reranker = None
    tool.default_reranker_type = "simple"
    out = tool.execute({"query": Q2, "documents": [
        {"content": "document", "metadata": {"score": 0.7}},
    ], "top_k": 1})
    assert out["reranked_documents"][0]["metadata"]["score"] == 0.7
    assert out["fallback_reason"] == "reranker_unavailable"


pytestmark = pytest.mark.usefixtures('mock_default_library_scope')
