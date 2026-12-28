"""Stage7 controls: mock retrieval/model/memory, no provider calls."""
import pytest
from unittest.mock import Mock
from langchain_core.documents import Document
from core.config import ConfigManager, config
from workflows import knowledge_qa_agent as qa
from test_stream_rag_chains import setup, run_stream, Q1, Q2, REWRITTEN

@pytest.mark.parametrize('key,value', [('RAG_SIMILARITY_THRESHOLD','NaN'),('RAG_SIMILARITY_THRESHOLD','inf'),('RAG_SIMILARITY_THRESHOLD','-0.1'),('RAG_SIMILARITY_THRESHOLD','1.1'),('RAG_TOP_K','0'),('RAG_TOP_K','11'),('RAG_TOP_K','2.5'),('RAG_RETRIEVAL_POLICY','hybrid'),('RAG_EVIDENCE_POLICY','typo')])
def test_invalid_config(monkeypatch,key,value):
    monkeypatch.setenv(key,value)
    with pytest.raises(ValueError, match=key): ConfigManager()

@pytest.mark.parametrize('q,k',[(Q1,3),(Q2,10)])
@pytest.mark.parametrize('stream',[True,False])
def test_config_shared(setup,monkeypatch,q,k,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_TOP_K',k)
    monkeypatch.setattr(config,'RAG_SIMILARITY_THRESHOLD',.35)
    if stream: run_stream(s,q)
    else: s.agent.ask(q)
    if q==Q1:
        s.agent.vector_store.search.assert_called_once_with(query=q,k=k,similarity_threshold=.35,use_rerank=False)
    else:
        s.retriever._retrieve_documents.assert_called_once_with(REWRITTEN,k=k*3,similarity_threshold=.35)

@pytest.mark.parametrize('q',[Q1,Q2])
@pytest.mark.parametrize('stream',[True,False])
def test_strict_refusal(setup,monkeypatch,q,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_EVIDENCE_POLICY','kb_only')
    s.agent.vector_store.search.return_value=[]
    s.retriever._retrieve_documents.return_value=[]
    if stream:
        events=run_stream(s,q)
        assert [e['type'] for e in events]==['routed','start','token','end','sources']
        assert events[-2]['content']==events[-3]['content']==qa._NO_EVIDENCE_ANSWER
        assert events[-1]['sources']==[]
    else:
        result=s.agent.ask(q,conversation_id='test-cid',user_id='test-user')
        assert result['answer']==qa._NO_EVIDENCE_ANSWER and not result['has_sources']
    s.agent.llm_service.get_answer.assert_not_called()
    s.agent.llm_service.get_answer_stream.assert_not_called()
    s.agent._maybe_remember.assert_not_called()
    s.judge.assert_not_called()
    assert len(s.registry.invoke_tool.call_args_list)==2
    assert s.registry.invoke_tool.call_args_list[-1].args[1]['content']==qa._NO_EVIDENCE_ANSWER

@pytest.mark.parametrize('stream',[True,False])
def test_one_hit_900(setup,monkeypatch,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_EVIDENCE_POLICY','kb_only')
    s.agent.vector_store.search.return_value=[Document(page_content='一份资料',metadata={'doc_id':20,'source':'demo.md','score':.46})]
    if stream:
        events=run_stream(s,Q1)
        assert events[-1]['sources'][0]['doc_id']==20
        assert s.agent.llm_service.get_answer_stream.call_args.kwargs['grounded_only']
    else:
        answer=s.agent.ask(Q1)
        assert answer['has_sources']
        assert s.agent.llm_service.get_answer.call_args.kwargs['grounded_only']

@pytest.mark.parametrize('stream',[True,False])
def test_l2_error_direct_uses_config(setup,monkeypatch,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_SIMILARITY_THRESHOLD',.4)
    monkeypatch.setattr(config,'RAG_TOP_K',3)
    s.agent.retrieval_agent.retrieve=Mock(side_effect=RuntimeError('synthetic'))
    if stream: run_stream(s,Q2)
    else: s.agent.ask(Q2)
    s.agent.vector_store.search.assert_called_once_with(query=Q2,k=3,similarity_threshold=.4,use_rerank=False)

@pytest.mark.parametrize('stream',[True,False])
def test_strict_explicit_independent_web(setup,monkeypatch,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_EVIDENCE_POLICY','kb_only')
    monkeypatch.setattr(config,'WEB_SEARCH_MODE','tool')
    monkeypatch.setattr(config,'WEB_SEARCH_PROVIDER','deepseek')
    s.agent.vector_store.search.return_value=[]
    s.agent._try_web_search=Mock(return_value=[Document(page_content='public',metadata={'doc_id':'web-1','source':'public','url':'https://example.org'})])
    q='请联网搜索Python语言的基本语法规则'
    if stream:
        events=run_stream(s,q)
        assert events[-1]['sources'][0]['source']=='https://example.org'
        assert s.agent.llm_service.get_answer_stream.call_args.kwargs['grounded_only']
    else:
        result=s.agent.ask(q)
        assert result['sources'][0]['source']=='https://example.org'
        assert s.agent.llm_service.get_answer.call_args.kwargs['grounded_only']
    s.agent._try_web_search.assert_called_once()

@pytest.mark.parametrize('stream',[True,False])
def test_strict_empty_explicit_search_does_not_fake(setup,monkeypatch,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_EVIDENCE_POLICY','kb_only')
    monkeypatch.setattr(config,'WEB_SEARCH_MODE','tool')
    monkeypatch.setattr(config,'WEB_SEARCH_PROVIDER','deepseek')
    s.agent.vector_store.search.return_value=[]
    s.agent._try_web_search=Mock(return_value=[])
    q='请联网搜索Python语言的基本语法规则'
    if stream:
        assert run_stream(s,q)[-2]['content']==qa._NO_EVIDENCE_ANSWER
    else: assert s.agent.ask(q)['answer']==qa._NO_EVIDENCE_ANSWER
    s.agent.llm_service.get_answer.assert_not_called()
    s.agent.llm_service.get_answer_stream.assert_not_called()

@pytest.mark.parametrize('stream',[True,False])
def test_real_llm_prompt_policy_is_per_call(monkeypatch,stream):
    from core import llm as lm
    from langchain_core.runnables import RunnableLambda
    captured=[]
    def reply(prompt):
        captured.append(prompt.to_string())
        return 'synthetic grounded reply'
    monkeypatch.setattr(config,'LLM_API_KEY','synthetic-local-test')
    monkeypatch.setattr(lm,'ChatOpenAI',lambda **kwargs:RunnableLambda(reply))
    service=lm.LLMService()
    docs=[Document(page_content='unique test evidence')]
    method=service.get_answer_stream if stream else service.get_answer
    for strict in (True,False):
        value=method('synthetic question',docs,'synthetic history',grounded_only=strict)
        if stream: list(value)
    assert len(captured)==2
    assert '不要补造企业政策' in captured[0] and 'unique test evidence' in captured[0]
    assert '通用知识补充' not in captured[0]
    assert '通用知识补充' in captured[1] and '不要补造企业政策' not in captured[1]

@pytest.mark.parametrize('stream',[True,False])
def test_strict_native_public_search_only_explicit(setup,monkeypatch,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_EVIDENCE_POLICY','kb_only')
    monkeypatch.setattr(config,'WEB_SEARCH_MODE','bailian')
    s.agent.vector_store.search.return_value=[]
    q='请联网搜索Python语言的基本语法规则'
    s.agent._publish_bailian_search=Mock()
    if stream:
        run_stream(s,q)
        assert s.agent.llm_service.get_answer_stream.call_args.kwargs['enable_search']
    else:
        s.agent.ask(q)
        assert s.agent.llm_service.get_answer.call_args.kwargs['enable_search']
    s.agent._publish_bailian_search.assert_called_once()

@pytest.mark.parametrize('stream',[True,False])
def test_strict_native_search_implicit_does_not_generate(setup,monkeypatch,stream):
    s=setup
    monkeypatch.setattr(config,'RAG_EVIDENCE_POLICY','kb_only')
    monkeypatch.setattr(config,'WEB_SEARCH_MODE','bailian')
    s.agent.vector_store.search.return_value=[]
    if stream: assert run_stream(s,Q1)[-2]['content']==qa._NO_EVIDENCE_ANSWER
    else: assert s.agent.ask(Q1)['answer']==qa._NO_EVIDENCE_ANSWER
    s.agent.llm_service.get_answer.assert_not_called()
    s.agent.llm_service.get_answer_stream.assert_not_called()
