"""Stage 6 stream boundary: failures must never look like saved successes."""
import json
from unittest.mock import Mock

import pytest

from core import llm as llm_module
from workflows import chitchat_agent as chat_module
from workflows.router_agent import RouterAgent, TaskType


class FakeChain:
    def __init__(self, chunks=(), failed=False):
        self.chunks = chunks
        self.failed = failed

    def __or__(self, other):
        return self

    def stream(self, _inputs):
        yield from self.chunks
        if self.failed:
            raise RuntimeError("synthetic private provider detail")


def fake_llm(monkeypatch, chunks=(), failed=False, missing=False):
    service = llm_module.LLMService.__new__(llm_module.LLMService)
    service.llm = None if missing else Mock()
    fake_chain = FakeChain(chunks, failed)
    monkeypatch.setattr(llm_module.PromptTemplate, "from_template", lambda *_: fake_chain)
    monkeypatch.setattr(chat_module, "llm", service)
    return service


def chat_events(monkeypatch, *, greeting=False):
    agent = chat_module.ChitChatAgent()
    saved = Mock()
    monkeypatch.setattr(agent, "_with_user_memory", lambda *_: "")
    monkeypatch.setattr(agent, "_save_to_memory", saved)
    monkeypatch.setattr(chat_module, "publish_step", Mock())
    monkeypatch.setattr(chat_module.tool_registry, "has_tool", lambda *_: False)
    if not greeting:
        monkeypatch.setattr(agent, "_match_rule_response", lambda *_: None)
    events = [json.loads(e) for e in agent.chat_stream("你好" if greeting else "synthetic query",
                                                        conversation_id="1", user_id="2")]
    return events, saved


@pytest.mark.parametrize("chunks,failed,missing", [
    (["partial"], True, False), ([], True, False), ([], False, False),
    ([" ", "\t"], False, False), ([], False, True),
])
def test_chitchat_strict_failure_never_saves_or_ends(monkeypatch, chunks, failed, missing):
    fake_llm(monkeypatch, chunks, failed, missing)
    events, saved = chat_events(monkeypatch)
    assert events[-1]["type"] == "error"
    assert [e["type"] for e in events].count("error") == 1
    assert all(e["type"] != "end" for e in events)
    assert "synthetic private provider detail" not in str(events)
    assert [e["content"] for e in events if e["type"] == "token"] == chunks
    saved.assert_not_called()


def test_chitchat_success_preserves_tokens_and_saves(monkeypatch):
    fake_llm(monkeypatch, ["answer", " ", "complete"])
    events, saved = chat_events(monkeypatch)
    assert [e["type"] for e in events] == ["token", "token", "token", "end"]
    assert events[-1]["content"]["answer"] == "answer complete"
    saved.assert_called_once_with("1", "synthetic query", "answer complete", "2")


def test_chitchat_rule_greeting_never_calls_provider(monkeypatch):
    service = fake_llm(monkeypatch, missing=True)
    monkeypatch.setattr(service, "generate_stream", Mock(side_effect=AssertionError("provider called")))
    events, saved = chat_events(monkeypatch, greeting=True)
    assert [e["type"] for e in events] == ["token", "end"]
    assert events[0]["content"] == events[-1]["content"]["answer"]
    saved.assert_called_once()
    service.generate_stream.assert_not_called()


def test_generate_stream_default_fallback_semantics_preserved(monkeypatch):
    service = fake_llm(monkeypatch, ["partial"], failed=True)
    assert list(service.generate_stream("synthetic query", fallback_text="fallback")) == ["partial", "fallback"]
    service.llm = None
    assert list(service.generate_stream("synthetic query", fallback_text="fallback")) == ["fallback"]
    service = fake_llm(monkeypatch, [], failed=False)
    assert list(service.generate_stream("synthetic query", fallback_text="fallback")) == []


def router_events(result, monkeypatch):
    router = RouterAgent.__new__(RouterAgent)
    router._reasoning_agent = Mock()
    router._reasoning_agent.reason.return_value = result
    monkeypatch.setattr(router, "classify_task", lambda *_: TaskType.REASONING)
    monkeypatch.setattr(router, "_publish_intent_event", Mock())
    return [json.loads(e) for e in router.route_stream("synthetic query", conversation_id="1", user_id="2")]


def test_reasoning_error_ignores_partial_answer_and_sources(monkeypatch):
    events = router_events({"error": True, "answer": "synthetic private provider detail",
                            "sources": [{"title": "partial"}]}, monkeypatch)
    assert [e["type"] for e in events] == ["routed", "error"]
    assert "synthetic private provider detail" not in str(events)


def test_reasoning_success_keeps_token_sources_end(monkeypatch):
    events = router_events({"error": False, "answer": "answer",
                            "sources": [{"title": "source"}]}, monkeypatch)
    assert [e["type"] for e in events] == ["routed", "token", "sources", "end"]
    assert events[-1]["content"] == "answer"
