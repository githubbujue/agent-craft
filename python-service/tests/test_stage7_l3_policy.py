import pytest
from unittest.mock import Mock
from types import SimpleNamespace
from core.config import ConfigManager, config
from workflows import reasoning_agent as legacy
from workflows import verified_reasoning_agent as verified

@pytest.mark.parametrize('value',['','strict','VERIFY','typo'])
def test_l3_policy_invalid(monkeypatch,value):
    monkeypatch.setenv('RAG_L3_EVIDENCE_POLICY',value)
    with pytest.raises(ValueError,match='RAG_L3_EVIDENCE_POLICY'):
        ConfigManager()

def test_l3_default_legacy(monkeypatch):
    monkeypatch.delenv('RAG_L3_EVIDENCE_POLICY',raising=False)
    assert ConfigManager().RAG_L3_EVIDENCE_POLICY=='legacy'
    monkeypatch.setattr(config,'RAG_L3_EVIDENCE_POLICY','legacy')
    ctor=Mock(side_effect=AssertionError('verified must not initialize on legacy'))
    monkeypatch.setattr(verified,'VerifiedReasoningAgent',ctor)
    monkeypatch.setattr(legacy,'format_user_memory',lambda _: '')
    monkeypatch.setattr(legacy,'trigger_faithfulness_judge',Mock())
    a=legacy.ReasoningAgent.__new__(legacy.ReasoningAgent)
    a.llm_service=SimpleNamespace(llm=True);a.vector_store=Mock()
    a.vector_store.search.return_value=[];a._decompose_question=Mock(return_value=['legacy test'])
    a._reason_sub_question=Mock(return_value='legacy generic answer')
    a._synthesize_answer=Mock(return_value='legacy result')
    out=a.reason('legacy question')
    assert 'legacy result' in out['answer'] and '通用知识推理' in out['answer'];ctor.assert_not_called()
    a.vector_store.search.assert_called_once_with('legacy test',k=3,similarity_threshold=.45)

def test_l3_verified_delegates_shared_dependencies(monkeypatch):
    monkeypatch.setenv('RAG_L3_EVIDENCE_POLICY','verified')
    assert ConfigManager().RAG_L3_EVIDENCE_POLICY=='verified'
    monkeypatch.setattr(config,'RAG_L3_EVIDENCE_POLICY','verified')
    a=legacy.ReasoningAgent.__new__(legacy.ReasoningAgent);a.llm_service=object();a.vector_store=object()
    strict=Mock();strict.reason.return_value={'answer':'verified answer','sources':[]}
    factory=Mock(return_value=strict);monkeypatch.setattr(verified,'VerifiedReasoningAgent',factory)
    assert a.reason('q','context','cid','uid')['answer']=='verified answer'
    factory.assert_called_once_with(a.llm_service,a.vector_store)
    strict.reason.assert_called_once_with('q','context','cid','uid')