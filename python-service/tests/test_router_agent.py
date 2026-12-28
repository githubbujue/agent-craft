"""测试 RouterAgent 路由Agent"""

import pytest
from unittest.mock import patch, Mock
import json
from workflows.router_agent import RouterAgent, TaskType
from intent.classifier import IntentType, IntentResult


@pytest.fixture
def router():
    return RouterAgent()


class TestClassifyTask:
    """测试任务分类"""

    def test_classify_chitchat_greeting(self, router):
        """测试识别闲聊-问候"""
        assert router.classify_task("你好") == TaskType.CHITCHAT

    def test_classify_chitchat_farewell(self, router):
        """测试识别闲聊-告别"""
        assert router.classify_task("谢谢，再见") == TaskType.CHITCHAT

    def test_classify_chitchat_identity(self, router):
        """测试识别闲聊-身份询问"""
        assert router.classify_task("你是谁") == TaskType.CHITCHAT

    def test_classify_chitchat_daily(self, router):
        """测试识别闲聊-日常"""
        assert router.classify_task("讲个笑话") == TaskType.CHITCHAT

    def test_classify_weather_goes_to_knowledge_qa(self, router):
        """天气类问题在关键词兜底路径下应走知识问答（而非闲聊）

        背景（2026-11 变更）：「时间天气类」关键词已从闲聊词库移除——归入闲聊会让
        「零命中 → 联网补救」整条链路失效，而这类问题恰恰最需要联网。

        这里直接断言关键词路径，不依赖本机是否配置 API Key：
        有 Key 时 `classify()` 走 LLM，CI 无 Key 时走关键词，两条路径行为不同。
        """
        result = router.classifier._classify_with_keywords("今天天气怎么样")
        assert result.intent == IntentType.KNOWLEDGE_QA

    def test_classify_knowledge_qa_technical(self, router):
        """测试识别知识问答-技术"""
        assert router.classify_task("什么是 RAG？请解释它的工作原理") == TaskType.KNOWLEDGE_QA

    def test_classify_knowledge_qa_programming(self, router):
        """测试识别知识问答-编程"""
        assert router.classify_task("Python 的装饰器怎么用？") == TaskType.KNOWLEDGE_QA

    def test_classify_knowledge_qa_database(self, router):
        """测试识别知识问答-数据库"""
        assert router.classify_task("MySQL 的事务隔离级别有哪些？") == TaskType.KNOWLEDGE_QA

    def test_classify_knowledge_qa_concept(self, router):
        """测试识别知识问答-概念（含'区别'且>15字，走推理链路）"""
        assert router.classify_task("深度学习和机器学习的区别是什么？") == TaskType.REASONING

    def test_classify_admin_normal_user(self, router):
        """测试普通用户不触发管理"""
        result = router.classify_task("查看后台统计数据", is_admin=False)
        # 普通用户：短文本 + 包含"后台""统计"等admin关键词，但无明确疑问词
        assert result in [TaskType.KNOWLEDGE_QA, TaskType.CHITCHAT]

    def test_classify_admin_admin_user(self, router):
        """测试管理员触发管理"""
        result = router.classify_task("查看后台统计数据", is_admin=True)
        assert result == TaskType.ADMIN_COPILOT

    def test_classify_inspection(self, router):
        """测试知识巡检"""
        result = router.classify_task("检查重复文档", is_admin=True)
        assert result == TaskType.KNOWLEDGE_INSPECTION

    def test_classify_inspection_low_quality(self, router):
        """测试低质量巡检"""
        result = router.classify_task("检查低质量片段", is_admin=True)
        assert result == TaskType.KNOWLEDGE_INSPECTION

    def test_classify_unknown_short_text(self, router):
        """测试无法识别的输入默认路由到知识问答 (mock LLM 分类, 保证单测确定性)"""
        # 分类器优先走 LLM, 无 key 时 fallback 关键词 —— 两种模式行为不同,
        # 单测必须 mock 掉外部依赖才能确定性断言
        with patch.object(router.classifier, "classify",
                          return_value=IntentResult(
                              intent=IntentType.UNKNOWN,
                              confidence=0.5, reasoning="mock")):
            result = router.classify_task("帮我写一篇文章")
        # UNKNOWN 意图 → 知识问答: 尝试检索比闲聊兜底更合理
        assert result == TaskType.KNOWLEDGE_QA

    def test_classify_unknown_long_text_defaults_to_knowledge(self, router):
        """测试长文本含'分析'时走推理链路"""
        result = router.classify_task("请帮我分析一下这个问题的具体情况并给出建议")
        assert result == TaskType.REASONING


class TestParseInspectionType:
    """测试巡检类型解析"""

    def test_parse_duplicate(self, router):
        """测试解析重复类型"""
        assert router._parse_inspection_type("检查重复文档") == "duplicate"

    def test_parse_low_quality(self, router):
        """测试解析低质量类型"""
        assert router._parse_inspection_type("检查低质量内容") == "low_quality"

    def test_parse_stale(self, router):
        """测试解析过期类型"""
        assert router._parse_inspection_type("检查过期文档") == "stale"

    def test_parse_unpopular(self, router):
        """测试解析无人访问类型"""
        assert router._parse_inspection_type("检查无人访问的文档") == "unpopular"

    def test_parse_full(self, router):
        """测试默认全量巡检"""
        assert router._parse_inspection_type("知识库巡检") == "full"


class TestGetAgent:
    """测试获取Agent"""

    def test_get_chitchat_agent(self, router):
        """测试获取闲聊Agent"""
        agent = router.get_agent(TaskType.CHITCHAT)
        assert agent is router.chitchat_agent

    def test_get_knowledge_agent(self, router):
        """测试获取知识问答Agent"""
        agent = router.get_agent(TaskType.KNOWLEDGE_QA)
        assert agent is router.knowledge_qa_agent

    def test_get_admin_agent(self, router):
        """测试获取管理Agent"""
        agent = router.get_agent(TaskType.ADMIN_COPILOT)
        assert agent is router.admin_copilot_agent

    def test_get_inspection_agent(self, router):
        """测试获取巡检Agent"""
        agent = router.get_agent(TaskType.KNOWLEDGE_INSPECTION)
        assert agent is router.inspection_agent

    def test_get_unknown_defaults_to_knowledge(self, router):
        """测试未知类型默认返回知识问答Agent"""
        agent = router.get_agent(TaskType.UNKNOWN)
        assert agent is router.knowledge_qa_agent


class TestGetTaskStats:
    """测试任务统计"""

    def test_stats_has_all_keys(self, router):
        """测试统计包含所有键"""
        stats = router.get_task_stats()
        assert "chitchat_keywords" in stats
        assert "knowledge_qa_keywords" in stats
        assert "admin_keywords" in stats
        assert "inspection_keywords" in stats
        assert "emotion_keywords" in stats

    def test_stats_values_positive(self, router):
        """测试统计值为正数"""
        stats = router.get_task_stats()
        for count in stats.values():
            assert count > 0

@pytest.mark.parametrize("intent", [IntentType.ADMIN_OPERATION, IntentType.KNOWLEDGE_INSPECTION])
def test_non_admin_misclassification_never_dispatches_privileged_agent(intent):
    router = RouterAgent.__new__(RouterAgent)
    router.classifier = Mock()
    router.classifier.classify.return_value = IntentResult(intent=intent, confidence=1.0, reasoning="synthetic")
    router.knowledge_qa_agent = Mock()
    router.knowledge_qa_agent.ask.return_value = {"answer": "synthetic"}
    router.knowledge_qa_agent.ask_stream.return_value = iter([
        json.dumps({"type": "token", "content": "synthetic"}),
        json.dumps({"type": "end", "content": "synthetic"}),
    ])
    router.admin_copilot_agent = Mock()
    router.inspection_agent = Mock()
    # No external model, database or network access: all dispatches mocked.
    question = "请读取合成设备标识"
    with patch("workflows.router_agent.deepseek_search_mode", return_value=False):
        assert router.classify_task(question, is_admin=False) == TaskType.KNOWLEDGE_QA
        assert router.route(question, user_id="1", is_admin=False) == {"answer": "synthetic"}
        stream = [json.loads(event) for event in router.route_stream(question, user_id="1", is_admin=False)]
    assert stream[0] == {"type": "routed", "task_type": "knowledge_qa"}
    assert stream[-1] == {"type": "end", "content": "synthetic"}
    router.knowledge_qa_agent.ask.assert_called_once()
    router.knowledge_qa_agent.ask_stream.assert_called_once()
    assert not router.admin_copilot_agent.mock_calls
    assert not router.inspection_agent.mock_calls


@pytest.mark.parametrize("task,agent,method,stream_method", [
    (TaskType.ADMIN_COPILOT, "admin_copilot_agent", "handle", "handle_stream"),
    (TaskType.KNOWLEDGE_INSPECTION, "inspection_agent", "inspect", "inspect_stream"),
])
def test_dispatch_role_guard_and_trusted_admin(task, agent, method, stream_method):
    router = RouterAgent.__new__(RouterAgent)
    router.classify_task = Mock(return_value=task)
    router.knowledge_qa_agent = Mock()
    router.knowledge_qa_agent.ask.return_value = {"answer": "ordinary"}
    router.knowledge_qa_agent.ask_stream.return_value = iter([json.dumps({"type":"end","content":"ordinary"})])
    router.admin_copilot_agent = Mock()
    router.inspection_agent = Mock()
    privileged = getattr(router, agent)
    getattr(privileged, method).return_value = {"answer": "admin mock"}
    getattr(privileged, stream_method).return_value = iter([json.dumps({"type":"end","content":"admin mock"})])

    assert router.route("synthetic", is_admin=False)["answer"] == "ordinary"
    ordinary = [json.loads(e) for e in router.route_stream("synthetic", is_admin=False)]
    assert ordinary[0]["task_type"] == "knowledge_qa"
    assert not privileged.mock_calls

    assert router.route("synthetic", is_admin=True)["answer"] == "admin mock"
    elevated = [json.loads(e) for e in router.route_stream("synthetic", is_admin=True)]
    assert elevated[0]["task_type"] == task.value
    getattr(privileged, method).assert_called_once()
    getattr(privileged, stream_method).assert_called_once()


def test_role_guard_preserves_normal_qa_and_explicit_search():
    router = RouterAgent.__new__(RouterAgent)
    router.classifier = Mock()
    router.classifier.classify.return_value = IntentResult(intent=IntentType.KNOWLEDGE_QA, confidence=1.0, reasoning="synthetic")
    with patch("workflows.router_agent.deepseek_search_mode", return_value=False):
        assert router.classify_task("设备标识是什么？", is_admin=False) == TaskType.KNOWLEDGE_QA
    router.classifier.classify.reset_mock()
    with patch("workflows.router_agent.deepseek_search_mode", return_value=True), patch(
            "workflows.router_agent.explicit_web_search", return_value=True):
        assert router.classify_task("公开搜索合成问题", is_admin=False) == TaskType.KNOWLEDGE_QA
    router.classifier.classify.assert_not_called()
