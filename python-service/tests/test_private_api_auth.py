"""Exercise the actual Python routes with fake dependencies, no database or LLM."""
import base64
import hashlib
import hmac
import importlib.util
import json
import sys
import time
import types
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.config import config
from core import internal_token, auth

TOKEN = "synthetic-stage1-service-token"
JWT_SECRET = "synthetic-stage5-private-api-fixture-key-only-0123456789"
ROOT = Path(__file__).resolve().parents[1]


def fake_module(monkeypatch, name, **members):
    module = types.ModuleType(name)
    for key, value in members.items():
        setattr(module, key, value)
    monkeypatch.setitem(sys.modules, name, module)
    return module


def load_router(filename):
    spec = importlib.util.spec_from_file_location(
        "stage1_" + filename, ROOT / "api" / (filename + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def private_client(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "INTERNAL_TOKEN", TOKEN)
    monkeypatch.setattr(internal_token, "TOKEN_FILE", tmp_path / "missing-token")
    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)
    monkeypatch.setattr(auth, "_lookup_stored_password", lambda role, uid: {
        ("USER", 7): "synthetic-user-stored", ("ADMIN", 1): "synthetic-admin-stored"
    }.get((role, uid)))

    agent = Mock()
    agent.route.return_value = {
        "answer": "synthetic answer", "sources": [], "task_type": "knowledge_qa"
    }
    agent.route_stream.side_effect = lambda **kwargs: iter([
        json.dumps({"type": "routed", "task_type": "knowledge_qa"}),
        json.dumps({"type": "token", "content": "synthetic answer"}),
        json.dumps({"type": "end", "content": "synthetic answer"}),
    ])
    event_bus = Mock()
    parser = Mock()
    vector_store = Mock()
    llm = Mock()
    mysql_client = Mock()
    memory = Mock()
    memory.list_user_memory.return_value = []
    fake_module(monkeypatch, "workflows", RouterAgent=Mock(return_value=agent))
    fake_module(monkeypatch, "core.parser", DocumentParser=Mock(return_value=parser))
    fake_module(monkeypatch, "core.vector_store", vector_store=vector_store)
    fake_module(monkeypatch, "core.llm", LLMService=Mock(return_value=llm))
    fake_module(monkeypatch, "core.mysql_client", mysql_client=mysql_client, user_memory_client=memory)
    fake_module(monkeypatch, "core.events", EventBus=Mock(return_value=event_bus),
                Event=Mock(), event_bus=event_bus)
    fake_module(monkeypatch, "core.run_context", set_run_id=Mock())

    from contextlib import contextmanager
    from core import knowledge_scope as ks
    def authorize(ids, actor, admin, conversation_id=None, private_context=False, mode="manual"):
        assert not ids or ids == [1]
        return ks.make_scope(ids, actor, admin, mode)
    @contextmanager
    def doc_lock(doc_id, kb_id, actor, admin, *, parse_path=None):
        yield None, ks.Library(1, "Synthetic shared", "SHARED", None), {"file_path":parse_path,"doc_name":"synthetic"}
    fake_module(monkeypatch, "core.knowledge_scope", authorize_read=authorize, use_scope=ks.use_scope,
                locked_document=doc_lock, replace_chunks=Mock())

    app = FastAPI()
    for name in ("routes", "agent_routes", "memory_routes", "internal_routes"):
        app.include_router(load_router(name), prefix="/api")
    with TestClient(app) as client:
        yield client, agent, parser, vector_store, memory


PRIVATE_CASES = [
    ("POST", "/api/parse", {"file_path": "synthetic.txt", "doc_id": 1}),
    ("POST", "/api/ask", {"question": "synthetic"}),
    ("POST", "/api/ask/stream", {"question": "synthetic"}),
    ("POST", "/api/delete", {"file_path": "", "doc_id": 1}),
    ("POST", "/api/summary", {"question": "synthetic"}),
    ("GET", "/api/vector-store/stats", None),
    ("POST", "/api/vector-store/migrate", None),
    ("DELETE", "/api/vector-store/collection", None),
    ("POST", "/api/agent/run", {"input": "synthetic"}),
    ("POST", "/api/agent/run/stream", {"input": "synthetic"}),
    ("GET", "/api/agent/tools", None),
    ("GET", "/api/agent/stats", None),
    ("GET", "/api/health", None),
    ("POST", "/api/internal/summarize", {"messages": [{"role": "user", "content": "test"}]}),
    ("POST", "/api/internal/embed", {"texts": ["test"]}),
]


@pytest.mark.parametrize("method,path,body", PRIVATE_CASES)
@pytest.mark.parametrize("header", [None, "wrong-service-token"])
def test_private_routes_reject_before_business_logic(private_client, method, path, body, header):
    client, agent, parser, store, _ = private_client
    headers = {"X-Internal-Token": header} if header else {}
    response = client.request(method, path, json=body, headers=headers)
    assert response.status_code == 401
    agent.route.assert_not_called()
    agent.route_stream.assert_not_called()
    assert not parser.mock_calls
    assert not store.mock_calls


def test_missing_server_token_fails_closed(private_client, monkeypatch):
    client, agent, *_ = private_client
    monkeypatch.setattr(config, "INTERNAL_TOKEN", "")
    response = client.post("/api/ask", json={"question": "test"}, headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 503
    agent.route.assert_not_called()


def test_valid_service_token_allows_sync_and_sse(private_client):
    client, agent, *_ = private_client
    headers = {"X-Internal-Token": TOKEN}
    body = {"question": "test", "conversation_id": "11", "user_id": "7", "is_admin": False}
    response = client.post("/api/ask", json=body, headers=headers)
    assert response.status_code == 200
    assert response.json()["answer"] == "synthetic answer"
    assert agent.route.call_args.kwargs["user_id"] == "7"
    assert agent.route.call_args.kwargs["is_admin"] is False
    with client.stream("POST", "/api/ask/stream", json=body, headers=headers) as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        events = [json.loads(line[5:].strip()) for line in response.iter_lines() if line.startswith("data:")]
    assert [event["type"] for event in events] == ["routed", "token", "end"]
    assert agent.route_stream.call_args.kwargs["conversation_id"] == "11"


def sign_jwt(user_id, original_role, **overrides):
    role = original_role.upper()
    stored = {("USER", 7): "synthetic-user-stored", ("ADMIN", 1): "synthetic-admin-stored"}.get((role, user_id), "synthetic-other")
    encode = lambda value: base64.urlsafe_b64encode(value).rstrip(b"=")
    head = encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    claims = {"userId": user_id, "role": role, "sub": str(user_id), "tokenType": "access",
              "credentialStamp": auth.credential_stamp(role, user_id, stored, JWT_SECRET), "exp": int(time.time()) + 120}
    claims.update(overrides)
    body = encode(json.dumps(claims).encode())
    signature = encode(hmac.new(JWT_SECRET.encode(), head + b"." + body, hashlib.sha256).digest())
    return b".".join((head, body, signature)).decode()


def test_jwt_memory_boundary_is_separate(private_client):
    client, _, _, _, memory = private_client
    assert client.get("/api/memory/7").status_code == 401
    assert client.get("/api/memory/7", headers={"X-Internal-Token": TOKEN}).status_code == 401
    user = {"Authorization": "Bearer " + sign_jwt(7, "user")}
    admin = {"Authorization": "Bearer " + sign_jwt(1, "admin")}
    assert client.get("/api/memory/7", headers=user).status_code == 200
    assert client.get("/api/memory/8", headers=user).status_code == 403
    assert client.get("/api/memory/8", headers=admin).status_code == 200
    assert client.post("/api/ask", json={"question": "test"}, headers=admin).status_code == 401
    assert memory.list_user_memory.call_count == 2

@pytest.mark.parametrize("method,path", [
    ("GET", "/api/memory/7"), ("DELETE", "/api/memory/7"),
    ("DELETE", "/api/memory/7/nickname"),
])
def test_memory_rejects_stale_stamp_on_every_route(private_client, monkeypatch, method, path):
    client, _, _, _, memory = private_client
    old = sign_jwt(7, "USER")
    monkeypatch.setattr(auth, "_lookup_stored_password", lambda role, uid: "synthetic-changed")
    assert client.request(method, path, headers={"Authorization": "Bearer " + old}).status_code == 401
    memory.list_user_memory.assert_not_called()
    memory.delete_user_memory.assert_not_called()


@pytest.mark.parametrize("overrides", [
    {"tokenType": "refresh"}, {"credentialStamp": None}, {"credentialStamp": "x"*64},
    {"sub": "8"}, {"userId": True}, {"userId": 7.0}, {"role": "user"},
    {"exp": None}, {"exp": float("inf")}, {"exp": float("nan")}, {"exp": "9999999999"}
])
def test_memory_rejects_bad_access_claims(private_client, monkeypatch, overrides):
    client, _, _, _, memory = private_client
    lookup = Mock(return_value="synthetic-user-stored")
    monkeypatch.setattr(auth, "_lookup_stored_password", lookup)
    token = sign_jwt(7, "USER", **overrides)
    assert client.get("/api/memory/7", headers={"Authorization": "Bearer " + token}).status_code == 401
    if overrides != {"credentialStamp": "x"*64}:
        lookup.assert_not_called()
    memory.list_user_memory.assert_not_called()


def test_memory_credential_namespace_and_database_failure(private_client, monkeypatch):
    client, _, _, _, memory = private_client
    lookup = Mock(return_value="synthetic-new-admin")
    monkeypatch.setattr(auth, "_lookup_stored_password", lookup)
    # Same ID but wrong role's stamp cannot authenticate.
    token = sign_jwt(7, "USER", credentialStamp=auth.credential_stamp("ADMIN", 7, "synthetic-new-admin", JWT_SECRET))
    assert client.get("/api/memory/7", headers={"Authorization": "Bearer " + token}).status_code == 401
    lookup.assert_called_once_with("USER", 7)
    lookup.side_effect = RuntimeError("synthetic internal detail")
    response = client.get("/api/memory/7", headers={"Authorization": "Bearer " + sign_jwt(7, "USER")})
    assert response.status_code == 401
    assert "synthetic internal detail" not in response.text
    memory.list_user_memory.assert_not_called()

def test_credential_lookup_parameterized_active_user_and_role_tables(monkeypatch):
    import mysql.connector
    conn, cursor = Mock(), Mock()
    conn.cursor.return_value = cursor
    cursor.fetchone.side_effect = [("synthetic-stored-admin",), ("synthetic-stored-user",), None]
    monkeypatch.setattr(mysql.connector, "connect", Mock(return_value=conn))
    assert auth._lookup_stored_password("ADMIN", 7) == "synthetic-stored-admin"
    assert auth._lookup_stored_password("USER", 7) == "synthetic-stored-user"
    assert auth._lookup_stored_password("USER", 8) is None
    calls = cursor.execute.call_args_list
    assert calls[0].args == ("SELECT password FROM admin WHERE id = %s", (7,))
    assert calls[1].args == ("SELECT password FROM \x60user\x60 WHERE id = %s AND status = 1", (7,))
    assert cursor.close.call_count == conn.close.call_count == 3


def test_memory_admin_stamp_revoked_without_affecting_colliding_user(private_client, monkeypatch):
    client, _, _, _, memory = private_client
    monkeypatch.setattr(auth, "_lookup_stored_password", lambda role, uid: {
        ("ADMIN", 7): "synthetic-after-admin-change", ("USER", 7): "synthetic-user-stored"
    }.get((role, uid)))
    prior = auth.credential_stamp("ADMIN", 7, "synthetic-before-admin-change", JWT_SECRET)
    stale = sign_jwt(7, "ADMIN", credentialStamp=prior)
    assert client.get("/api/memory/7", headers={"Authorization": "Bearer " + stale}).status_code == 401
    user = sign_jwt(7, "USER")
    assert client.get("/api/memory/7", headers={"Authorization": "Bearer " + user}).status_code == 200
    assert client.get("/api/memory/8", headers={"Authorization": "Bearer " + user}).status_code == 403

@pytest.mark.parametrize("name,status", [("synthetic.doc", 415), ("synthetic.txt", 422), ("synthetic.png", 422)])
def test_parse_prevents_unsupported_empty_and_ocr_placeholders(private_client, tmp_path, name, status):
    from types import SimpleNamespace
    client, _, parser, store, _ = private_client
    path = tmp_path / name
    path.write_bytes(b"synthetic")
    parser.parse.return_value = [] if name.endswith(".txt") else [
        SimpleNamespace(page_content="图片中未识别到文字", metadata={"file_type": "image"})
    ]
    result = client.post("/api/parse", json={"file_path": str(path), "doc_id": 99},
                         headers={"X-Internal-Token": TOKEN})
    assert result.status_code == status
    store.replace_document.assert_not_called()
    if status == 415:
        parser.parse.assert_not_called()

@pytest.mark.parametrize('name,status', [('bad_columns.csv',422),('p3_inventory.csv',413)])
def test_parse_csv_rejects_before_persistence(private_client,monkeypatch,name,status):
    from core import structured_parser as sp
    client,_,parser,store,_=private_client
    fixture=ROOT/'tests/fixtures/p3'/name
    if status==413:monkeypatch.setattr(sp,'MAX_ROWS',1)
    parser.parse.side_effect=lambda path:sp.parse_csv(path)
    result=client.post('/api/parse',json={'file_path':str(fixture),'doc_id':99},headers={'X-Internal-Token':TOKEN})
    assert result.status_code==status
    store.replace_document.assert_not_called()
