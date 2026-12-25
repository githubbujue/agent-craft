"""测试内部向量接口：鉴权、裁剪、分批、失败处理。

与 test_internal_summarize.py 同一套路：只挂载 internal 路由，并用假模块替换
core.vector_store —— 避免为了测一个 HTTP 接口去初始化 FAISS。
"""
import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.internal_routes import (  # noqa: E402
    EMBED_BATCH_SIZE,
    MAX_EMBED_CHARS,
    MAX_EMBED_TEXTS,
    router,
)

TOKEN = "test-internal-token"


class FakeEmbeddings:
    model = "fake-embedding-v0"

    def __init__(self, dim=4, error=None, mismatch=False):
        self.dim = dim
        self.error = error
        self.mismatch = mismatch
        self.calls = []  # 每批收到的文本

    def embed_documents(self, texts):
        self.calls.append(list(texts))
        if self.error:
            raise self.error
        if self.mismatch:
            return [[0.0] * self.dim]  # 故意少返回一条
        return [[float(i)] * self.dim for i, _ in enumerate(texts)]


@pytest.fixture
def client(monkeypatch):
    from core.config import config

    monkeypatch.setattr(config, "INTERNAL_TOKEN", TOKEN, raising=False)
    app = FastAPI()
    app.include_router(router, prefix="/api")
    return TestClient(app)


@pytest.fixture
def fake_embeddings(monkeypatch):
    """把 core.vector_store 换成一个只有 embeddings 的假模块"""
    fake = FakeEmbeddings()
    module = types.ModuleType("core.vector_store")
    module.vector_store_manager = types.SimpleNamespace(embeddings=fake)
    monkeypatch.setitem(sys.modules, "core.vector_store", module)
    return fake


def _post(client, texts, token=TOKEN):
    return client.post("/api/internal/embed", json={"texts": texts},
                       headers={"X-Internal-Token": token})


class TestAuth:

    def test_rejects_when_token_not_configured(self, client, fake_embeddings, monkeypatch, tmp_path):
        from core.config import config

        monkeypatch.setattr(config, "INTERNAL_TOKEN", "", raising=False)
        # 显式指向不存在的密钥文件：否则本地跑测试时会读到真实 .secrets 里的 token
        monkeypatch.setattr("core.internal_token.TOKEN_FILE", tmp_path / "missing-token")

        r = _post(client, ["你好"], token="whatever")

        assert r.status_code == 503
        assert fake_embeddings.calls == []

    def test_rejects_wrong_token(self, client, fake_embeddings):
        r = _post(client, ["你好"], token="bad-token")

        assert r.status_code == 401
        assert fake_embeddings.calls == []


class TestValidation:

    def test_rejects_empty_texts(self, client, fake_embeddings):
        r = _post(client, ["", "   "])

        assert r.status_code == 400
        assert fake_embeddings.calls == []

    def test_rejects_too_many_texts(self, client, fake_embeddings):
        r = _post(client, ["文本"] * (MAX_EMBED_TEXTS + 1))

        assert r.status_code == 400
        assert fake_embeddings.calls == []

    def test_truncates_long_text(self, client, fake_embeddings):
        r = _post(client, ["长" * (MAX_EMBED_CHARS + 500)])

        assert r.status_code == 200
        assert len(fake_embeddings.calls[0][0]) == MAX_EMBED_CHARS


class TestEmbedding:

    def test_returns_vectors_and_dim(self, client, fake_embeddings):
        r = _post(client, ["部署方案", "监控方案"])

        assert r.status_code == 200
        body = r.json()
        assert len(body["vectors"]) == 2
        assert body["dim"] == 4
        assert body["model"] == "fake-embedding-v0"
        assert all(len(v) == 4 for v in body["vectors"])

    def test_batches_by_dashscope_limit(self, client, fake_embeddings):
        texts = [f"文本{i}" for i in range(EMBED_BATCH_SIZE + 3)]

        r = _post(client, texts)

        assert r.status_code == 200
        assert len(r.json()["vectors"]) == len(texts)
        # 25 条一批：30 条应该切成 2 批，而不是一次性丢给模型
        assert [len(batch) for batch in fake_embeddings.calls] == [EMBED_BATCH_SIZE, 3]

    def test_skips_blank_texts(self, client, fake_embeddings):
        r = _post(client, ["有效文本", "  ", ""])

        assert r.status_code == 200
        assert len(r.json()["vectors"]) == 1

    def test_upstream_error_becomes_500(self, client, fake_embeddings):
        fake_embeddings.error = RuntimeError("dashscope 超时")

        r = _post(client, ["部署方案"])

        assert r.status_code == 500
        assert "向量化失败" in r.json()["detail"]

    def test_mismatched_vector_count_becomes_500(self, client, fake_embeddings):
        fake_embeddings.mismatch = True

        r = _post(client, ["部署方案", "监控方案"])

        assert r.status_code == 500
        assert "条数不匹配" in r.json()["detail"]
