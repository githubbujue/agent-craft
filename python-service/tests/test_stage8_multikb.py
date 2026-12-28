"""Synthetic DB/FAISS regression. No provider credentials, no live data."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path
import json
import pytest
from fastapi import HTTPException
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_community.vectorstores import FAISS
from core import knowledge_scope as ks
from core import scoped_vector_store as sv

class SyntheticEmbedding(Embeddings):
    model = "stage8-test-embedding"
    def __init__(self):
        self.queries = []
    def embed_query(self, text):
        self.queries.append(text)
        return [1.,0.,0.]
    def embed_documents(self, texts):
        return [[1.,0.,0.] if "MATCH" in t else [0.,1.,0.] for t in texts]

@pytest.fixture
def state(monkeypatch, tmp_path):
    shared = {"id":1,"name":"Default","visibility":"SHARED","owner_id":None,"status":"ACTIVE"}
    private = {"id":2,"name":"Private A","visibility":"PERSONAL","owner_id":7,"status":"ACTIVE"}
    other = {"id":3,"name":"Private B","visibility":"PERSONAL","owner_id":8,"status":"ACTIVE"}
    demo = {"id":4,"name":"Demo","visibility":"SHARED","owner_id":None,"status":"ACTIVE"}
    rows = {1:shared,2:private,3:other,4:demo}
    docs = {11:(1,"Legacy.txt"),22:(2,"A.txt"),33:(3,"B.txt"),44:(4,"Demo.txt")}
    @contextmanager
    def connect():
        yield object()
    def result(connection,sql,params):
        if "SELECT id FROM knowledge_base WHERE" in sql:
            uid, admin = params
            return [{"id":r["id"]} for r in rows.values() if r["status"]=="ACTIVE"
                    and (r["visibility"]=="SHARED" or (not admin and r["owner_id"]==uid))]
        if "FROM knowledge_base" in sql:
            return [rows[k] for k in params if k in rows]
        if "FROM conversation" in sql:
            return [{"private_context": True}] if params[0]==90 and params[1]==7 else []
        if "FROM knowledge_doc" in sql:
            return [{"id":d,"kb_id":k,"doc_name":name} for d,(k,name) in docs.items() if k in params]
        raise AssertionError(sql)
    monkeypatch.setattr(ks,"connect",connect)
    monkeypatch.setattr(ks,"_rows",result)
    monkeypatch.setattr(sv,"publish_step",Mock())
    embedding=SyntheticEmbedding()
    legacy=FAISS.from_documents([Document(page_content="MATCH LEGACY",metadata={"doc_id":11})],embedding)
    legacy_path=tmp_path/"existing-legacy"
    legacy.save_local(str(legacy_path))
    root=SimpleNamespace(persist_directory=str(legacy_path),use_milvus=False,
                         embeddings=embedding,vector_store=legacy,reranker=None)
    store=sv.ScopedVectorStore(root)
    for kid,did in ((2,22),(3,33),(4,44)):
        store.replace_document(kid,did,[Document(page_content=f"MATCH LIBRARY{kid}",
                    metadata={"doc_id":did,"kb_id":kid,"chunk_index":0})])
    return rows,docs,embedding,store,root

def test_scope_default_and_admin_owner_collision(state):
    assert ks.authorize_read(None,"7",False).ids == (1,)
    assert ks.authorize_read([1,2],"7",False,"90").private_context
    for actor,admin,ids in (("7",True,[2]),("8",False,[2]),("7",False,[3]),("7",False,[99])):
        with pytest.raises(HTTPException) as err:ks.authorize_read(ids,actor,admin,"90")
        assert err.value.status_code==403
    with pytest.raises(HTTPException):ks.authorize_read([2],"7",False,None)
    with pytest.raises(HTTPException):ks.authorize_read([1,2,3,4,5,6],"7",False)
    with pytest.raises(HTTPException):ks.authorize_read([True],"7",False)

def test_auto_recalculates_canonical_acl(state):
    assert ks.authorize_read([1,2,4],"7",False,"90",mode="auto").ids==(1,2,4)
    assert ks.authorize_read([1,4],"7",True,mode="auto").ids==(1,4)
    for ids,actor,admin in (([1,2,3,4],"7",False),([1,4],"7",False),([1,2,4],"7",True)):
        with pytest.raises(HTTPException):ks.authorize_read(ids,actor,admin,"90",mode="auto")

def test_physical_selection_and_single_embedding(state):
    rows,docs,emb,store,root=state
    with ks.use_scope(ks.authorize_read([1,2,4],"7",False,"90",mode="auto")):
        results=store.search("MATCH",k=5,use_rerank=False)
        assert {d.metadata["doc_id"] for d in results}=={11,22,44}
        assert "MATCH LIBRARY3" not in [d.page_content for d in results]
        assert store.search_strict("MATCH",k=5)[0].metadata["kb_id"] in {1,2,4}
    assert emb.queries==["MATCH","MATCH"]
    assert ks.current_scope() is None
    assert (Path(root.persist_directory)/"index.faiss").exists()
    assert ((Path(root.persist_directory)/"_libraries")/"2"/"kb-manifest.json").exists()

def test_reload_membership_and_idempotent_replace(state):
    rows,docs,emb,store,root=state
    restarted=sv.ScopedVectorStore(root)
    scope=ks.authorize_read([2],"7",False,"90")
    with ks.use_scope(scope):
        assert restarted.search("MATCH")[0].metadata["kb_name"]=="Private A"
        restarted.replace_document(2,22,[Document(page_content="MATCH REPLACED",metadata={"doc_id":22,"kb_id":2})])
        assert [d.page_content for d in restarted.search("MATCH")] == ["MATCH REPLACED"]
        docs.pop(22)
        assert restarted.search("MATCH")==[]
        docs[22]=(2,"A.txt")
        restarted.delete_scoped_document(2,22)
        assert restarted.search("MATCH")==[]
    with ks.use_scope(ks.authorize_read([1],"7",False)):
        assert restarted.search("MATCH")[0].metadata["doc_id"]==11

def test_manifest_mismatch_fails_closed_and_never_falls_back(state):
    rows,docs,emb,store,root=state
    m=(Path(root.persist_directory)/"_libraries")/"2"/"kb-manifest.json"
    data=json.loads(m.read_text())
    data["kb_id"]=3
    m.write_text(json.dumps(data))
    with ks.use_scope(ks.authorize_read([2],"7",False,"90")):
        with pytest.raises(RuntimeError):store.search("MATCH")

def test_concurrent_scopes_do_not_cross(state):
    rows,docs,emb,store,root=state
    def work(ids,actor,admin,conv=None):
        with ks.use_scope(ks.authorize_read(ids,actor,admin,conv)):
            return {d.metadata["kb_id"] for d in store.search("MATCH",k=5)}
    with ThreadPoolExecutor(max_workers=3) as pool:
        first=pool.submit(work,[2],"7",False,"90")
        second=pool.submit(work,[1,4],"8",True)
        third=pool.submit(work,[1],"7",False)
        assert first.result()=={2}
        assert second.result()=={1,4}
        assert third.result()=={1}

def test_revoked_scope_rechecked(state):
    rows,docs,emb,store,root=state
    scope=ks.authorize_read([2],"7",False,"90")
    rows[2]["status"]="ARCHIVED"
    with ks.use_scope(scope):
        with pytest.raises(HTTPException):store.search("MATCH")



def test_actual_internal_http_sync_and_sse_scope(state, monkeypatch):
    from api import routes
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.config import config
    monkeypatch.setattr(config,"INTERNAL_TOKEN","synthetic-stage8-service-token")
    from core.knowledge_scope import current_scope
    rows,docs,emb,store,root=state
    observed=[]
    def route(**kwargs):
        observed.append(current_scope())
        hits=store.search("MATCH",k=5,use_rerank=False)
        return {"answer":"synthetic","sources":[{"doc_id":d.metadata["doc_id"],"kb_id":d.metadata["kb_id"]} for d in hits],
                "task_type":"knowledge_qa"}
    def stream(**kwargs):
        result=route(**kwargs)
        yield json.dumps({"type":"sources","sources":result["sources"]})
        yield json.dumps({"type":"token","content":"synthetic"})
        yield json.dumps({"type":"end","content":"synthetic"})
    monkeypatch.setattr(routes,"router_agent",SimpleNamespace(route=route,route_stream=stream))
    app=FastAPI()
    app.include_router(routes.router,prefix="/api")
    headers={"X-Internal-Token":config.INTERNAL_TOKEN}
    with TestClient(app) as client:
        body={"question":"public test","kb_ids":[2],"user_id":"7","conversation_id":"90"}
        assert client.post("/api/ask",json=body).status_code==401
        assert client.post("/api/ask",json={**body,"user_id":"8"},headers=headers).status_code==403
        assert client.post("/api/ask/stream",json={**body,"is_admin":True},headers=headers).status_code==403
        response=client.post("/api/ask",json=body,headers=headers)
        assert response.status_code==200,response.text
        assert response.json()["sources"]==[{"doc_id":22,"kb_id":2}]
        response=client.post("/api/ask/stream",json={**body,"kb_mode":"auto","kb_ids":[1,2,4]},headers=headers)
        assert response.status_code==200,response.text
        parsed=[json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]
        assert {s["kb_id"] for s in parsed[0]["sources"]}=={1,2,4}
        assert parsed[-1]["type"]=="end"
        assert client.post("/api/ask/stream",json={**body,"kb_mode":"auto","kb_ids":[2]},headers=headers).status_code==403
        response=client.post("/api/ask",json={"question":"default","user_id":"7"},headers=headers)
        assert response.status_code==200
        assert response.json()["sources"]==[{"doc_id":11,"kb_id":1}]
    assert observed[0].private_context and observed[1].private_context
    assert not observed[-1].private_context
    assert ks.current_scope() is None
    assert emb.queries==["MATCH","MATCH","MATCH"]

def test_private_context_blocks_history_and_preference_extraction(monkeypatch):
    from workflows.knowledge_qa_agent import KnowledgeQAAgent
    from core.config import config
    from tools.registry import tool_registry
    from workflows import knowledge_qa_agent as mod
    agent=KnowledgeQAAgent.__new__(KnowledgeQAAgent)
    monkeypatch.setattr(config,"WEB_SEARCH_MODE","tool")
    history=Mock(side_effect=AssertionError("private history accessed"))
    monkeypatch.setattr(tool_registry,"invoke_tool",history)
    remember=Mock(side_effect=AssertionError("private preference submitted"))
    monkeypatch.setattr(mod._pref_executor,"submit",remember)
    with ks.use_scope(ks.KnowledgeScope((2,),7,False,True)):
        plan=agent._public_web_plan("search online","90","7")
        assert not plan.query
        agent._maybe_remember("7","synthetic private preference","90")
    history.assert_not_called()
    remember.assert_not_called()


@pytest.mark.parametrize("private", [False, True])
def test_private_context_never_enables_bailian_native_search(monkeypatch, private):
    from workflows.knowledge_qa_agent import KnowledgeQAAgent
    from core.config import config
    from tools.public_web_query import PublicSearchPlan
    agent = KnowledgeQAAgent.__new__(KnowledgeQAAgent)
    agent.vector_store = Mock()
    agent.vector_store.search.return_value = []
    agent._publish_bailian_search = Mock()
    monkeypatch.setattr(config, "WEB_SEARCH_MODE", "bailian")
    monkeypatch.setattr(config, "WEB_SEARCH_ENABLED", True)
    monkeypatch.setattr(config, "RAG_EVIDENCE_POLICY", "legacy")
    question = "Python"
    plan = PublicSearchPlan(query=question, required=True)
    with ks.use_scope(ks.KnowledgeScope((2,) if private else (1,),7,False,private)):
        _, _, used, enable = agent._prepare_retrieval(question, "private or shared history", "L1", plan)
    assert used is (not private)
    assert enable is (not private)
    assert agent._publish_bailian_search.call_count == (0 if private else 1)
