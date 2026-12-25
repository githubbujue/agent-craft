import json

import pytest
from langchain_core.runnables import RunnableLambda

from core.config import ConfigManager, config
from core import llm as llm_module


def config_for(monkeypatch, base_url, generation_key="synthetic-generation", tavily_key="",
               web_mode="bailian"):
    monkeypatch.setenv("LLM_BASE_URL", base_url)
    monkeypatch.setenv("LLM_MODEL", "deepseek-flash")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-embedding")
    monkeypatch.setenv("TAVILY_API_KEY", tavily_key)
    monkeypatch.setenv("WEB_SEARCH_MODE", web_mode)
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    if generation_key is None:
        monkeypatch.delenv("LLM_API_KEY", raising=False)
    else:
        monkeypatch.setenv("LLM_API_KEY", generation_key)
    result = ConfigManager.__new__(ConfigManager)
    result._load_config()
    return result


def test_deepseek_uses_separate_generation_key_and_no_native_bailian_search(monkeypatch):
    c = config_for(monkeypatch, "https://api.deepseek.com")
    assert c.LLM_PROVIDER == "deepseek"
    assert c.LLM_API_KEY == "synthetic-generation"
    assert c.DASHSCOPE_API_KEY == "synthetic-embedding"
    assert c.WEB_SEARCH_MODE == "off"


def test_deepseek_never_falls_back_to_embedding_key(monkeypatch):
    c = config_for(monkeypatch, "https://api.deepseek.com/v1", generation_key=None)
    assert c.LLM_PROVIDER == "deepseek"
    assert c.LLM_API_KEY == ""
    assert c.DASHSCOPE_API_KEY == "synthetic-embedding"


def test_deepseek_retains_independent_search_fallback(monkeypatch):
    c = config_for(monkeypatch, "https://api.deepseek.com", tavily_key="synthetic-search")
    assert c.WEB_SEARCH_MODE == "tool"


def test_bailian_preserves_key_fallback_and_native_search(monkeypatch):
    c = config_for(monkeypatch, "https://dashscope.aliyuncs.com/compatible-mode/v1", generation_key=None)
    assert c.LLM_PROVIDER == "bailian"
    assert c.LLM_API_KEY == c.DASHSCOPE_API_KEY
    assert c.WEB_SEARCH_MODE == "bailian"


def service_for(monkeypatch, provider, base):
    for key, value in {
        "LLM_PROVIDER": provider, "LLM_MODEL": "deepseek-flash", "LLM_BASE_URL": base,
        "LLM_API_KEY": "synthetic-generation",
    }.items():
        monkeypatch.setattr(config, key, value)
    calls = []
    constructor = []

    def fake_factory(**kwargs):
        constructor.append(kwargs)

        def fake_generation(_prompt, **options):
            calls.append(options)
            return "synthetic reply"

        return RunnableLambda(fake_generation)

    monkeypatch.setattr(llm_module, "ChatOpenAI", fake_factory)
    return llm_module.LLMService(), constructor, calls


def test_deepseek_shared_nonthinking_client_and_no_bailian_specific_parameters(monkeypatch):
    svc, constructor, calls = service_for(monkeypatch, "deepseek", "https://api.deepseek.com")
    assert constructor[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert svc.get_answer("synthetic", [], enable_search=True) == "synthetic reply"
    stream = [json.loads(x) for x in svc.get_answer_stream("synthetic", [], enable_search=True)]
    assert [x["type"] for x in stream] == ["start", "token", "end"]
    assert stream[-1]["content"] == "synthetic reply"
    assert svc.generate_title("synthetic") == "synthetic reply"
    assert svc.generate("synthetic") == "synthetic reply"
    assert "".join(svc.generate_stream("synthetic")) == "synthetic reply"
    assert len(calls) == 5
    assert all("extra_body" not in kwargs for kwargs in calls)


def test_bailian_keeps_short_stream_thinking_flag(monkeypatch):
    svc, constructor, calls = service_for(monkeypatch, "bailian", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    assert "extra_body" not in constructor[0]
    assert "".join(svc.generate_stream("synthetic")) == "synthetic reply"
    assert calls[0]["extra_body"] == {"enable_thinking": False}


def test_other_compatible_hosts_receive_no_provider_specific_flags(monkeypatch):
    svc, constructor, calls = service_for(monkeypatch, "compatible", "https://example.invalid/v1")
    assert "extra_body" not in constructor[0]
    assert "".join(svc.generate_stream("synthetic")) == "synthetic reply"
    assert "extra_body" not in calls[0]
