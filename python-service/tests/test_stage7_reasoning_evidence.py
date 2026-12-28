import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from langchain_core.documents import Document
from workflows import verified_reasoning_agent as mod
from workflows.verified_reasoning_agent import VerifiedReasoningAgent as ReasoningAgent
from workflows.router_agent import RouterAgent
from intent.classifier import IntentType

@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setattr(mod,'format_user_memory',lambda _: '')
    registry=Mock();registry.has_tool.side_effect=lambda name:name=='conversation_memory_write'
    monkeypatch.setattr(mod,'tool_registry',registry)
    monkeypatch.setattr(mod,'trigger_faithfulness_judge',Mock())
    a=ReasoningAgent.__new__(ReasoningAgent);a.llm_service=SimpleNamespace(llm=True)
    a.vector_store=SimpleNamespace(vector_store=object(),use_milvus=False,_faiss_cosine_search=Mock())
    a._invoke_json=Mock();return a,registry

def doc(text='Gold响应15分钟',did=1,chunk=0):
    return Document(page_content=text,metadata={'doc_id':did,'source':'fixture.md','chunk_index':chunk})

def result(answer,quote,label='E1'):
    return {'answer':answer,'evidence':[{'id':label,'quote':quote}]}

def ask(a,q='请分析Gold响应目标'):
    return a.reason(q,conversation_id='test',user_id='test')

def test_zero_hit(agent):
    a,r=agent;a._invoke_json.return_value=['响应目标'];a.vector_store._faiss_cosine_search.return_value=[]
    out=ask(a);assert '无法确认' in out['answer'] and not out['sources'];assert a._invoke_json.call_count==1
    assert r.invoke_tool.call_count==2

def test_one_good_hit_not_heuristic_refused(agent):
    a,r=agent;a._invoke_json.side_effect=[['响应目标'],result('15分钟','Gold响应15分钟')];a.vector_store._faiss_cosine_search.return_value=[(doc(),.52)]
    out=ask(a);assert out['evaluation']['is_sufficient'];assert '15分钟' in out['answer'];assert out['sources'][0]['doc_id']==1
    assert not out['reasoning_steps'][0]['retrieval_sufficient'];assert r.invoke_tool.call_count==2

def test_partial_and_source_dedup(agent):
    a,r=agent;a._invoke_json.side_effect=[['响应','恢复','缺失'],result('15分钟','Gold响应15分钟'),result('2小时','恢复目标2小时','E2')];a.vector_store._faiss_cosine_search.side_effect=[[(doc(),.6)],[(doc('恢复目标2小时',1,1),.7)],[]]
    out=ask(a);assert len(out['sources'])==1 and out['sources'][0]['chunk_count']==2;assert '缺失' in out['answer'];assert out['evaluation']['confidence']==.67
    assert a._invoke_json.call_count==3

@pytest.mark.parametrize('bad',[result('15分钟','Gold响应15分钟','FAKE'),result('15分钟','不存在的引用'),result('99分钟','Gold响应15分钟')])
def test_bogus_evidence(agent,bad):
    a,r=agent;a._invoke_json.side_effect=[['响应'],bad];a.vector_store._faiss_cosine_search.return_value=[(doc(),.6)]
    out=ask(a);assert not out['sources'] and '无法确认' in out['answer'];assert '99分钟' not in out['answer']

def test_decomposition_dedup_bounds(agent):
    a,_=agent;a._invoke_json.return_value=[' a ','a',123,'','b','c','d','e'];assert a._decompose_question('问题','history')==['a','b','c','d'];assert a._invoke_json.call_args.kwargs['context']=='history'

@pytest.mark.parametrize('failure',['retrieve','model','invalid'])
def test_operational_failure_no_memory(agent,failure):
    a,r=agent;a._invoke_json.side_effect=[['响应'],RuntimeError('synthetic') if failure=='model' else {'invalid':True}];a.vector_store._faiss_cosine_search.return_value=[(doc(),.7)]
    if failure=='retrieve':a.vector_store._faiss_cosine_search.side_effect=RuntimeError('synthetic')
    out=ask(a);assert out['error'];r.invoke_tool.assert_not_called()

def test_version_calc_checked(agent):
    a,r=agent
    q='请分析2027年5月普通租赁两天、活动两天并领取餐费和材料费的最高合计金额，说明采用哪个版本。'
    valid='生效日期：2027-04-01；本规范 RULE-2027.2 替代旧版本 RULE-2026.1。'
    a._invoke_json.side_effect=[['租赁','餐费','材料费','缺失'],result('普通租赁120元',valid+'普通租赁120元/天；高档租赁220元/天。'),result('餐费25元','餐费25元/天','E2'),result('材料费15元','材料费15元/天','E3')]
    a.vector_store._faiss_cosine_search.side_effect=[[(doc(valid+'普通租赁120元/天；高档租赁220元/天。'),.7)],[(doc('餐费25元/天'),.7)],[(doc('材料费15元/天'),.7)],[]]
    out=ask(a,q);assert '320 元' in out['answer'];assert 'RULE-2027.2' in out['answer'];assert '缺失' in out['answer'];assert a._invoke_json.call_count==4

@pytest.mark.parametrize('case',['omitted','ambiguous','conflict','unit','unmatched','version','incomplete_date','extra_requested','negative_scope'])
def test_total_refuses_incomplete(agent,case):
    a,_=agent
    q='请计算2027年5月普通租赁两天、活动两天并领取餐费和材料费的合计金额。'
    valid='生效日期：2027-04-01；本规范 RULE-2027.2 替代旧版本 RULE-2026.1。'
    evidence=[{'doc_id':1,'quote':valid+'普通租赁120元/天；高档租赁220元/天。'},{'doc_id':1,'quote':'餐费25元/天；材料费15元/天。'}]
    if case=='omitted':evidence[1]['quote']='餐费25元/天。'
    if case=='ambiguous':evidence[1]['quote']='餐费25元/天；餐费30元/天；材料费15元/天。'
    if case=='conflict':evidence.append({'doc_id':2,'quote':'餐费30元/天。'})
    if case=='unit':evidence[1]['quote']='餐费25元/次；材料费15元/天。'
    if case=='unmatched':evidence[1]['quote']='餐费25元/天；资料费15元/天。'
    if case=='version':evidence[1]['doc_id']=2
    if case=='incomplete_date':evidence[0]['quote']='本规范 RULE-2027.2。普通租赁120元/天。'
    if case=='extra_requested':q=q.replace('材料费','材料费和运输费')
    if case=='negative_scope':evidence[0]['quote']=valid+'非普通租赁120元/天。'
    assert not a._verified_total(q,[{'evidence':evidence,'reasoning':'rates'}])

def test_total_expired_conflict_explicit(agent):
    a,_=agent;q='请计算2027年5月普通租赁两天、活动两天并领取餐费和材料费的合计金额。';evidence=[{'doc_id':1,'quote':'生效日期：2027-04-01；本规范 RULE-2027.2。普通租赁120元/天；餐费25元/天；材料费15元/天。'},{'doc_id':2,'quote':'普通租赁130元/天；不适用于2027-04-01及以后。'}];assert '320 元' in a._verified_total(q,[{'evidence':evidence}]);a._invoke_json.assert_not_called()

def test_no_model_and_threshold(agent):
    a,r=agent;a.llm_service.llm=None;del a._invoke_json
    out=ask(a);assert out['error'];r.invoke_tool.assert_not_called()
    a.vector_store._faiss_cosine_search.return_value=[(doc(),.44),(doc(did=2),.45)]
    assert [d.metadata['doc_id'] for d in a._retrieve_strict('test')]==[2]
