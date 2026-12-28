"""Synthetic lifecycle/race tests: no real MySQL, Redis or model calls."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event, Lock
from unittest.mock import Mock

import pytest

from core.conversation_lifecycle import canonical_id, locked_conversation
from core import mysql_client
from tools import memory_read, memory_write
from tools.memory_read import ConversationMemoryReadTool
from tools.memory_write import ConversationMemoryWriteTool
from workflows.knowledge_qa_agent import KnowledgeQAAgent
from test_stream_rag_chains import setup, run_stream, event_records


CID, OWNER, OTHER = "901", "902", "903"


class FakeDatabase:
    def __init__(self):
        self.active = {int(CID): int(OWNER), int(OTHER): int(OWNER)}
        self.lock = Lock()
        self.queries = []
        self.commits = 0
        self.closed = 0

    def get_connection(self):
        return FakeConnection(self)

    def delete(self, cid, clear, cache_failure=False):
        # This stands for Java's SELECT ... FOR UPDATE + commit, then Redis cleanup.
        with self.lock:
            self.active.pop(int(cid), None)
        if not cache_failure:
            clear(cid)


class FakeConnection:
    def __init__(self, db):
        self.db = db
        self.acquired = False
        self.row = None

    def start_transaction(self, **kwargs):
        assert kwargs["isolation_level"] == "READ COMMITTED"

    def cursor(self):
        from types import SimpleNamespace
        return SimpleNamespace(execute=self.execute, fetchone=self.fetchone, close=lambda: None)

    def execute(self, query, params):
        assert "FOR UPDATE" in query and "user_id = %s" in query
        self.db.lock.acquire()
        self.acquired = True
        self.db.queries.append((query, params))
        cid, uid = params
        self.row = (cid,) if self.db.active.get(cid) == uid else None

    def fetchone(self):
        return self.row

    def commit(self):
        self.db.commits += 1
        self._release()

    def rollback(self):
        self._release()

    def _release(self):
        if self.acquired:
            self.acquired = False
            self.db.lock.release()

    def close(self):
        self._release()
        self.db.closed += 1


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.writes = 0
        self.reads = 0

    def add_message(self, cid, role, content):
        self.writes += 1
        self.data.setdefault(cid, []).append({"role": role, "content": content})

    def get_message_count(self, cid):
        self.reads += 1
        return len(self.data.get(cid, []))

    def get_messages(self, cid, limit):
        self.reads += 1
        return self.data.get(cid, [])[-limit:]

    def clear(self, cid):
        self.data.pop(cid, None)


@pytest.fixture
def store(monkeypatch):
    db, redis = FakeDatabase(), FakeRedis()
    monkeypatch.setattr(mysql_client.UserMemoryClient, "get_pool", classmethod(lambda cls: db))
    monkeypatch.setattr(memory_read, "redis_client", redis)
    monkeypatch.setattr(memory_write, "redis_client", redis)
    return db, redis


def write(cid=CID, owner=OWNER, content="synthetic", role="user"):
    return ConversationMemoryWriteTool().execute(
        {"conversation_id": cid, "user_id": owner, "content": content, "role": role})


def read(cid=CID, owner=OWNER):
    return ConversationMemoryReadTool().execute({"conversation_id": cid, "user_id": owner, "limit": 5})


def test_active_owned_conversation_guard_and_canonical_key(store):
    db, redis = store
    assert canonical_id("000901") == CID
    assert canonical_id(True) is None
    assert write("000901")["success"]
    assert redis.data[CID][0]["content"] == "synthetic"
    assert read()["messages"][0]["role"] == "user"
    assert all(params == (901, 902) for _, params in db.queries)
    assert db.commits == 2
    assert not db.lock.locked()


@pytest.mark.parametrize("cid, owner", [(CID, OTHER), ("999", OWNER), (CID, ""), ("not-an-id", OWNER)])
def test_wrong_owner_missing_deleted_or_invalid_never_touches_redis(store, cid, owner):
    _, redis = store
    assert not write(cid, owner)["success"]
    assert read(cid, owner)["messages"] == []
    assert redis.writes == redis.reads == 0


def test_database_unavailable_skips_memory_even_with_stale_cache(store, monkeypatch):
    _, redis = store
    redis.data[CID] = [{"role": "user", "content": "old synthetic"}]
    def unavailable(cls):
        raise RuntimeError("synthetic DB unavailable")
    monkeypatch.setattr(mysql_client.UserMemoryClient, "get_pool", classmethod(unavailable))
    assert read()["messages"] == []
    assert not write()["success"]
    assert redis.reads == redis.writes == 0


def test_delete_before_write_and_cache_failure_fail_closed(store):
    db, redis = store
    assert write(CID)["success"]
    assert write(OTHER, content="other conversation")["success"]
    db.delete(CID, redis.clear, cache_failure=True)
    reads, writes = redis.reads, redis.writes
    assert read(CID)["messages"] == []
    assert not write(CID, content="late assistant", role="assistant")["success"]
    assert redis.reads == reads and redis.writes == writes
    assert redis.data[CID]  # physical cache outage leaves stale data inaccessible
    assert read(OTHER)["messages"][0]["content"] == "other conversation"


def test_inflight_append_finishes_before_delete_cleanup(store, monkeypatch):
    db, redis = store
    entered, release, deleting, deleted = Event(), Event(), Event(), Event()
    original = redis.add_message
    def slow_write(cid, role, content):
        entered.set()
        assert release.wait(3)
        original(cid, role, content)
    monkeypatch.setattr(redis, "add_message", slow_write)
    def delete_row():
        deleting.set()
        db.delete(CID, redis.clear)
        deleted.set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(write)
        assert entered.wait(3)
        deletion = pool.submit(delete_row)
        assert deleting.wait(3)
        assert not deleted.is_set()  # Python owns the same DB row lock
        release.set()
        assert first.result(3)["success"]
        deletion.result(3)
    assert deleted.is_set() and CID not in redis.data
    assert not write()["success"]
    assert read()["messages"] == []


def test_preference_extraction_inflight_delete_cannot_create_late_memory(store, monkeypatch):
    db, redis = store
    from core import preference_extractor
    def extract(_):
        db.delete(CID, redis.clear)
        return [{"key": "answer_language", "value": "中文", "source": "explicit", "confidence": 1.0}]
    monkeypatch.setattr(preference_extractor, "extract_preferences", extract)
    persist = Mock()
    monkeypatch.setattr(mysql_client.user_memory_client, "update_user_memory", persist)
    agent = KnowledgeQAAgent.__new__(KnowledgeQAAgent)
    agent._remember_task(OWNER, "以后请用中文回答", CID)
    persist.assert_not_called()


def test_sse_answer_late_after_delete_marks_memory_skipped(setup, store, monkeypatch):
    s = setup
    db, redis = store
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api import routes
    import json
    original_stream = s.agent.llm_service.get_answer_stream.side_effect
    def deleted_while_generating(**kwargs):
        for event in original_stream(**kwargs):
            if json.loads(event)["type"] == "end":
                db.delete(CID, redis.clear)
            yield event
    s.agent.llm_service.get_answer_stream.side_effect = deleted_while_generating
    s.registry.invoke_tool.side_effect = lambda name, args: ConversationMemoryWriteTool().execute(args)
    monkeypatch.setattr(routes, "router_agent", s.router)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    with TestClient(app) as client:
        result = client.post("/api/ask/stream",
                             headers={"X-Internal-Token": "synthetic-stage2-token"},
                             json={"question": "请解释Python语言的基本语法规则",
                                   "conversation_id": CID, "user_id": OWNER})
        assert result.status_code == 200
        events = [json.loads(line[5:].strip()) for line in result.text.splitlines() if line.startswith("data:")]
    assert any(e["type"] == "end" for e in events)
    assert redis.writes == 0
    writes = event_records(s, "memory_write")
    assert len(writes) == 1 and writes[0].data["status"] == "SKIPPED"


pytestmark = pytest.mark.usefixtures('mock_default_library_scope')
