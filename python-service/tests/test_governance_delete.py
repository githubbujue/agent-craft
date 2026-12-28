"""Governance: actual ASGI endpoint, recorded SQL policy and synthetic FAISS.
No actual MySQL, Redis, source files, model calls or network.
"""
from contextlib import contextmanager
from unittest.mock import Mock
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from core import knowledge_governance as kg, knowledge_scope as ks
from core.config import config
from api import governance_routes as routes
from test_stage8_multikb import state

TOKEN = "synthetic-governance-internal"
RID = "20261228-1234-4321-aaaa-bbbbbbbbbbbb"
BODY = {"admin_id":7,"doc_id":22,"kb_id":2,"request_id":RID}

class SyntheticDb:
    def __init__(self):
        self.admins = {7:True,8:False}
        self.library = {"id":2,"owner_id":7,"status":"ACTIVE","visibility":"PERSONAL"}
        self.doc = {"id":22,"kb_id":2,"status":"DELETING"}
        self.attempt = {"request_id":RID,"actor_admin_id":7,"target_kb_id":2,"target_doc_id":22,
                        "target_owner_id":7,"action":"DELETE","phase":"ATTEMPT","outcome":"STARTED","recent":True}
        self.finished = False
        self.queries = []
        self.committed = 0
        self.rolled_back = 0

    @contextmanager
    def connect(self):
        try:
            yield self
            self.committed += 1
        except BaseException:
            self.rolled_back += 1
            raise

    def rows(self, connection, sql, params):
        assert connection is self
        assert "FOR UPDATE" in sql
        self.queries.append((sql,params))
        if "FROM admin" in sql:
            assert "is_super_admin=1" in sql
            return [{"id":params[0]}] if self.admins.get(params[0]) else []
        if "FROM knowledge_base" in sql:
            # No name/content/path projection is needed.
            assert "owner_id" in sql
            return [self.library] if self.library and self.library["id"]==params[0] else []
        if "FROM knowledge_doc" in sql:
            assert sql.startswith("SELECT id,status") and "id=%s AND kb_id=%s" in sql
            return [self.doc] if self.doc and (self.doc["id"],self.doc["kb_id"])==params else []
        if "phase='ATTEMPT'" in sql:
            assert "action='DELETE'" in sql and "outcome='STARTED'" in sql
            assert "target_owner_id <=> %s" in sql
            assert "NOW(6) - INTERVAL 5 MINUTE" in sql and "created_at <= NOW(6)" in sql
            a=self.attempt
            if a and a["phase"]=="ATTEMPT" and a["action"]=="DELETE" and a["outcome"]=="STARTED" and a["recent"]:
                fields=(a["request_id"],a["actor_admin_id"],a["target_kb_id"],a["target_doc_id"],a["target_owner_id"])
                return [{"request_id":RID}] if fields==params else []
            return []
        if "phase='RESULT'" in sql:
            return [{"request_id":RID}] if self.finished and params==(RID,) else []
        raise AssertionError(sql)

@pytest.fixture
def service(monkeypatch):
    db=SyntheticDb()
    monkeypatch.setattr(kg,"connect",db.connect)
    monkeypatch.setattr(kg,"_rows",db.rows)
    monkeypatch.setattr(config,"INTERNAL_TOKEN",TOKEN)
    store=Mock()
    chunks=Mock()
    monkeypatch.setattr(routes,"vector_store",store)
    monkeypatch.setattr(routes,"replace_chunks",chunks)
    app=FastAPI()
    app.include_router(routes.router,prefix="/api")
    with TestClient(app) as client:
        yield client,db,store,chunks

def post(client,body=None,token=TOKEN):
    return client.post("/api/governance/delete",json=BODY if body is None else body,
                       headers={"X-Internal-Token":token} if token else {})

def test_internal_token_first(service):
    client,db,store,chunks=service
    for token in (None,"incorrect"):
        res=post(client,token=token)
        assert res.status_code==401
    assert db.queries==[]
    store.delete_scoped_document.assert_not_called()
    chunks.assert_not_called()

@pytest.mark.parametrize("bad",[
    {"admin_id":"7"},{"admin_id":True},{"admin_id":0},{"admin_id":9223372036854775808},
    {"doc_id":-1},{"kb_id":1.0},{"request_id":"bad"},{"request_id":RID.upper()},
    {"request_id":None},{"owner_id":7},{"is_super_admin":True},{"file_path":"private.txt"},
])
def test_strict_payload_rejects_before_db(service,bad):
    client,db,store,chunks=service
    assert post(client,{**BODY,**bad}).status_code==422
    assert not db.queries
    store.delete_scoped_document.assert_not_called()
    chunks.assert_not_called()

@pytest.mark.parametrize("case",[
    "non_super","role_revoked","no_admin","no_kb","wrong_kb","archived_kb","bad_owner_kind",
    "no_doc","wrong_doc","not_deleting","no_attempt","wrong_owner","other_actor","wrong_target_kb",
    "wrong_target_doc","not_delete","wrong_phase","failed_attempt","expired_attempt","terminal_result",
])
def test_non_authorized_governance_denied(service,case):
    client,db,store,chunks=service
    request=dict(BODY)
    if case=="non_super":request["admin_id"]=8
    elif case=="role_revoked":db.admins[7]=False
    elif case=="no_admin":db.admins={}
    elif case=="no_kb":db.library=None
    elif case=="wrong_kb":request["kb_id"]=3
    elif case=="archived_kb":db.library["status"]="ARCHIVED"
    elif case=="bad_owner_kind":db.library["visibility"]="SHARED"
    elif case=="no_doc":db.doc=None
    elif case=="wrong_doc":request["doc_id"]=23
    elif case=="not_deleting":db.doc["status"]="COMPLETED"
    elif case=="no_attempt":db.attempt=None
    elif case=="wrong_owner":db.attempt["target_owner_id"]=8
    elif case=="other_actor":db.attempt["actor_admin_id"]=8
    elif case=="wrong_target_kb":db.attempt["target_kb_id"]=3
    elif case=="wrong_target_doc":db.attempt["target_doc_id"]=23
    elif case=="not_delete":db.attempt["action"]="ARCHIVE"
    elif case=="wrong_phase":db.attempt["phase"]="RESULT"
    elif case=="failed_attempt":db.attempt["outcome"]="FAILED"
    elif case=="expired_attempt":db.attempt["recent"]=False
    elif case=="terminal_result":db.finished=True
    assert post(client,request).status_code==403
    assert db.committed==0 and db.rolled_back==1
    store.delete_scoped_document.assert_not_called()
    chunks.assert_not_called()

def test_pending_idempotence_and_terminal_replay(service):
    client,db,store,chunks=service
    for _ in range(2):
        result=post(client)
        assert result.status_code==200 and result.json()=={"status":"success"}
    assert db.committed==2
    assert store.delete_scoped_document.call_args_list==[(((2,22)),{})]*2
    assert chunks.call_count==2 and all(c.args==(db,22,[]) for c in chunks.call_args_list)
    first=[q[0] for q in db.queries[:5]]
    assert "FROM admin" in first[0] and "FROM knowledge_base" in first[1]
    assert "FROM knowledge_doc" in first[2] and "phase='ATTEMPT'" in first[3] and "phase='RESULT'" in first[4]
    db.finished=True
    assert post(client).status_code==403
    assert store.delete_scoped_document.call_count==2

def test_null_owner_shared_audit_matches(service):
    client,db,store,chunks=service
    db.library.update(owner_id=None,visibility="SHARED")
    db.attempt["target_owner_id"]=None
    assert post(client).status_code==200
    assert db.queries[3][1][-1] is None

def test_missing_schema_or_storage_failure_closed(service,monkeypatch):
    client,db,store,chunks=service
    @contextmanager
    def missing():
        raise HTTPException(status_code=503,detail="Knowledge-base storage unavailable")
        yield
    monkeypatch.setattr(kg,"connect",missing)
    assert post(client).status_code==503
    store.delete_scoped_document.assert_not_called()
    chunks.assert_not_called()

def test_vector_failure_never_commit_chunks(service):
    client,db,store,chunks=service
    store.delete_scoped_document.side_effect=RuntimeError("synthetic test failure")
    result=post(client)
    assert result.status_code==500 and result.json()["detail"]=="Governance deletion failed"
    assert db.committed==0 and db.rolled_back==1
    chunks.assert_not_called()

def test_chunk_failure_retry_safe(service):
    client,db,store,chunks=service
    chunks.side_effect=RuntimeError("synthetic chunk failure")
    assert post(client).status_code==500
    assert db.committed==0 and db.rolled_back==1
    chunks.side_effect=None
    assert post(client).status_code==200
    assert store.delete_scoped_document.call_count==2 and db.committed==1

def test_real_scoped_vector_delete_does_not_touch_other_libraries(state,service,monkeypatch):
    rows,docs,embedding,store,root=state
    client,db,_,chunks=service
    monkeypatch.setattr(routes,"vector_store",store)
    # The act of deleting must make zero model calls. Fail if any embedding
    # pathway gets invoked (FAISS already contains persisted synthetic vectors).
    original_query=embedding.embed_query
    query=Mock(side_effect=AssertionError("governance cannot embed query"))
    documents=Mock(side_effect=AssertionError("governance cannot embed document"))
    monkeypatch.setattr(embedding,"embed_query",query)
    monkeypatch.setattr(embedding,"embed_documents",documents)
    assert post(client).status_code==200
    assert post(client).status_code==200
    query.assert_not_called(); documents.assert_not_called()
    monkeypatch.setattr(embedding,"embed_query",original_query)
    with ks.use_scope(ks.authorize_read([2],"7",False,"90")):
        assert store.search("MATCH")==[]
    with ks.use_scope(ks.authorize_read([1,4],"7",True)):
        assert {d.metadata["kb_id"] for d in store.search("MATCH",k=5)}=={1,4}
    assert store._load(3).index.ntotal==1

def test_read_scope_and_metadata_unchanged(state,monkeypatch):
    rows,docs,emb,store,root=state
    assert ks.authorize_read([1,4],"7",True,mode="auto").ids==(1,4)
    with pytest.raises(HTTPException):ks.authorize_read([2],"7",True,"90")
    with pytest.raises(HTTPException):ks.authorize_read([1,2,4],"7",True,"90",mode="auto")
    docs[22]=(2,"Renamed-now.txt")
    scope=ks.authorize_read([2],"7",False,"90")
    with ks.use_scope(scope):
        result=store.search("MATCH")
        assert result[0].metadata["source"]=="Renamed-now.txt"
    # ARCHIVED document rows cannot reach ranking: the actual DB query has
    # status='COMPLETED', so this fake DB simulates no matching row.
    underlying=ks._rows
    def archive_doc(connection,sql,params):
        result=underlying(connection,sql,params)
        if "FROM knowledge_doc" in sql:
            assert "status='COMPLETED'" in sql
            return [d for d in result if d["id"]!=22]
        return result
    monkeypatch.setattr(ks,"_rows",archive_doc)
    with ks.use_scope(scope):
        assert store.search("MATCH")==[]



def test_concurrent_rename_uses_final_authorized_metadata(state,monkeypatch):
    rows,docs,emb,store,root=state
    original = store._rank
    def rename_after_rank(*args):
        result=original(*args)
        docs[22]=(2,"Renamed-during-retrieval.txt")
        return result
    monkeypatch.setattr(store,"_rank",rename_after_rank)
    with ks.use_scope(ks.authorize_read([2],"7",False,"90")):
        result=store.search("MATCH")
        assert result[0].metadata["source"]=="Renamed-during-retrieval.txt"


def test_same_second_fractional_audit_not_rejected_as_future(service,monkeypatch):
    # Governance audit created_at is DATETIME(6); comparing to NOW() truncates
    # fractional seconds. Model the exact bug: attempt at .250, current at .500.
    from datetime import datetime,timedelta
    client,db,store,chunks=service
    original=db.rows
    created=datetime(2026,12,28,13,0,0,250000)
    now=datetime(2026,12,28,13,0,0,500000)
    assert created > now.replace(microsecond=0)
    def fractional(connection,sql,params):
        if "phase='ATTEMPT'" in sql:
            current=now if "created_at <= NOW(6)" in sql else now.replace(microsecond=0)
            lower=current-timedelta(minutes=5)
            if not lower<=created<=current:
                return []
        return original(connection,sql,params)
    monkeypatch.setattr(kg,"_rows",fractional)
    assert post(client).status_code==200
    store.delete_scoped_document.assert_called_once_with(2,22)
    chunks.assert_called_once_with(db,22,[])
