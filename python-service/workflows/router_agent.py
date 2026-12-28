from typing import Dict, Any, Optional, Generator
from enum import Enum
from workflows.knowledge_qa_agent import KnowledgeQAAgent
from workflows.chitchat_agent import ChitChatAgent
from workflows.admin_copilot_agent import AdminCopilotAgent
from workflows.inspection_agent import InspectionAgent
from workflows.retrieval_agent import RetrievalAgent
from intent.classifier import IntentClassifier, IntentType
from core.events import EventBus, Event
from core.run_context import get_run_id
from tools.web_search import deepseek_search_mode, explicit_web_search
from tools.public_web_query import PublicSearchPlan, contextual_candidate, fresh_kind, public_reference_request
import logging
import json
import time

logger = logging.getLogger(__name__)


class TaskType(Enum):
    """任务类型枚举"""
    CHITCHAT = "chitchat"
    KNOWLEDGE_QA = "knowledge_qa"
    ADMIN_COPILOT = "admin_copilot"
    KNOWLEDGE_INSPECTION = "knowledge_inspection"
    REASONING = "reasoning"
    UNKNOWN = "unknown"


class RouterAgent:
    """路由Agent - 负责将用户请求路由到合适的工作流"""

    def __init__(self):
        self.knowledge_qa_agent = KnowledgeQAAgent()
        self.chitchat_agent = ChitChatAgent()
        self.admin_copilot_agent = AdminCopilotAgent()
        self.inspection_agent = InspectionAgent()
        self.retrieval_agent = RetrievalAgent()
        self.classifier = IntentClassifier()
        self._reasoning_agent = None

    @property
    def reasoning_agent(self):
        """延迟加载 ReasoningAgent"""
        if self._reasoning_agent is None:
            from workflows.reasoning_agent import ReasoningAgent
            self._reasoning_agent = ReasoningAgent()
        return self._reasoning_agent

    def _publish_intent_event(self, task_type, input_text: str,
                              duration_ms: int = None) -> None:
        """意图分类留痕：轨迹第一环（意图分类 → 知识检索 → 结果评估 → 答案生成）"""
        run_id = get_run_id()
        if not run_id:
            return
        try:
            EventBus().publish(Event(
                event_type="intent_recognized", run_id=run_id,
                data={
                    "input": input_text[:200],
                    "output": {"intent": task_type.value},
                    "duration_ms": duration_ms,
                },
            ))
        except Exception as e:
            logger.warning(f"[RouterAgent] publish intent event failed: {e}")

    def _contextual_web_plan(self, input_text, conversation_id, user_id):
        if not deepseek_search_mode() or not contextual_candidate(input_text, explicit_web_search(input_text)):
            return None
        try:
            plan = self.knowledge_qa_agent._public_web_plan(input_text, conversation_id, user_id)
            return plan if isinstance(plan, PublicSearchPlan) else None
        except Exception:
            return None

    def route(self, input_text: str, conversation_id: Optional[str] = None,
              user_id: Optional[str] = None, context: str = "",
              is_admin: bool = False, **kwargs) -> Dict[str, Any]:
        """
        路由并执行任务

        Args:
            input_text: 用户输入
            conversation_id: 会话ID
            user_id: 用户ID
            context: 对话上下文
            is_admin: 是否为管理员
            **kwargs: 其他参数

        Returns:
            执行结果
        """
        _t0 = time.time()
        public_plan = self._contextual_web_plan(input_text, conversation_id, user_id)
        force_qa = public_plan is not None and public_plan.required and (not is_admin or bool(public_plan.query))
        task_type = self._enforce_role(TaskType.KNOWLEDGE_QA if force_qa else self.classify_task(input_text, is_admin), is_admin)
        if public_plan is not None and task_type == TaskType.KNOWLEDGE_QA:
            kwargs["web_plan"] = public_plan
        logger.info("[RouterAgent] Routing to: %s (%d chars)",task_type.value,len(input_text))
        self._publish_intent_event(task_type, input_text,
                                   duration_ms=int((time.time() - _t0) * 1000))

        try:
            if task_type == TaskType.CHITCHAT:
                return self.chitchat_agent.chat(
                    input_text, conversation_id, user_id, context, **kwargs
                )

            elif task_type == TaskType.KNOWLEDGE_QA:
                return self.knowledge_qa_agent.ask(
                    input_text, conversation_id, user_id, context, **kwargs
                )

            elif task_type == TaskType.ADMIN_COPILOT:
                return self.admin_copilot_agent.handle(
                    input_text, conversation_id, user_id, context, **kwargs
                )

            elif task_type == TaskType.KNOWLEDGE_INSPECTION:
                # 从输入中解析巡检类型
                inspection_type = self._parse_inspection_type(input_text)
                return self.inspection_agent.inspect(
                    inspection_type, conversation_id, user_id, context, **kwargs
                )

            elif task_type == TaskType.REASONING:
                return self.reasoning_agent.reason(
                    input_text, context, conversation_id, user_id
                )

            else:
                return self.knowledge_qa_agent.ask(
                    input_text, conversation_id, user_id, context, **kwargs
                )
        except Exception as e:
            logger.error(f"[RouterAgent] Route error: {str(e)}")
            return {
                "answer": "抱歉，服务暂时不可用，请稍后再试。",
                "sources": [],
                "has_sources": False,
                "task_type": task_type.value,
                "error": True,
                "error_message": str(e)
            }

    def route_stream(self, input_text: str, conversation_id: Optional[str] = None,
                     user_id: Optional[str] = None, context: str = "",
                     is_admin: bool = False, **kwargs) -> Generator[str, None, None]:
        """
        流式路由并执行任务

        Args:
            input_text: 用户输入
            conversation_id: 会话ID
            user_id: 用户ID
            context: 对话上下文
            is_admin: 是否为管理员
            **kwargs: 其他参数

        Yields:
            JSON格式的事件流
        """
        _t0 = time.time()
        public_plan = self._contextual_web_plan(input_text, conversation_id, user_id)
        force_qa = public_plan is not None and public_plan.required and (not is_admin or bool(public_plan.query))
        task_type = self._enforce_role(TaskType.KNOWLEDGE_QA if force_qa else self.classify_task(input_text, is_admin), is_admin)
        if public_plan is not None and task_type == TaskType.KNOWLEDGE_QA:
            kwargs["web_plan"] = public_plan
        logger.info(f"[RouterAgent] Streaming route to: {task_type.value}")
        self._publish_intent_event(task_type, input_text,
                                   duration_ms=int((time.time() - _t0) * 1000))

        try:
            yield json.dumps({
                "type": "routed",
                "task_type": task_type.value
            })

            if task_type == TaskType.CHITCHAT:
                for event in self.chitchat_agent.chat_stream(
                    input_text, conversation_id, user_id, context, **kwargs
                ):
                    yield event

            elif task_type == TaskType.KNOWLEDGE_QA:
                for event in self.knowledge_qa_agent.ask_stream(
                    input_text, conversation_id, user_id, context, **kwargs
                ):
                    yield event

            elif task_type == TaskType.ADMIN_COPILOT:
                for event in self.admin_copilot_agent.handle_stream(
                    input_text, conversation_id, user_id, context, **kwargs
                ):
                    yield event

            elif task_type == TaskType.KNOWLEDGE_INSPECTION:
                inspection_type = self._parse_inspection_type(input_text)
                for event in self.inspection_agent.inspect_stream(
                    inspection_type, conversation_id, user_id, context, **kwargs
                ):
                    yield event

            elif task_type == TaskType.REASONING:
                # L3 本身不是流式（先分解再汇总），但事件契约必须与 L1/L2 同构。
                # 此前只发 {"type": "answer"}: Java 的落库 switch 与前端 Chat.jsx 的
                # switch 都只认 token/end，于是复杂问题的回答既不显示也不落库,
                # 刷新后直接消失 —— 用户侧表现是"复杂问题没有回答"。
                result = self.reasoning_agent.reason(
                    input_text, context, conversation_id, user_id
                )
                if result.get("error"):
                    yield json.dumps({"type": "error", "content": "抱歉，推理失败，请稍后重试。"}, ensure_ascii=False)
                    return
                answer = result.get("answer", "")
                if answer:
                    yield json.dumps({"type": "token", "content": answer}, ensure_ascii=False)
                sources = result.get("sources") or []
                if sources:
                    yield json.dumps({"type": "sources", "sources": sources,
                                      "task_type": "reasoning"}, ensure_ascii=False)
                yield json.dumps({"type": "end", "content": answer,
                                  "task_type": "reasoning"}, ensure_ascii=False)

            else:
                for event in self.knowledge_qa_agent.ask_stream(
                    input_text, conversation_id, user_id, context, **kwargs
                ):
                    yield event

        except Exception as e:
            logger.error(f"[RouterAgent] Stream route error: {str(e)}")
            yield json.dumps({
                "type": "error",
                "content": str(e)
            })

    @staticmethod
    def _enforce_role(task_type: TaskType, is_admin: bool) -> TaskType:
        """Intent classification is not authorization. Only the trusted admin entry may route here."""
        if is_admin is not True and task_type in (
                TaskType.ADMIN_COPILOT, TaskType.KNOWLEDGE_INSPECTION):
            logger.warning("[RouterAgent] Privileged intent rejected for ordinary request")
            return TaskType.KNOWLEDGE_QA
        return task_type

    def classify_task(self, input_text: str, is_admin: bool = False) -> TaskType:
        """
        分类任务类型 - 委托给统一分类器

        Args:
            input_text: 用户输入
            is_admin: 是否为管理员

        Returns:
            任务类型
        """
        # A user's explicit public web-search request should reach the bounded
        # search-enabled QA path, not be misclassified as chat or split into
        # multiple paid L3 subqueries. Ordinary L3/admin routing is unchanged.
        if deepseek_search_mode() and ((not is_admin and explicit_web_search(input_text))
                or bool(fresh_kind(input_text)) or public_reference_request(input_text)):
            return TaskType.KNOWLEDGE_QA
        result = self.classifier.classify(input_text, is_admin)

        # 将IntentType映射到TaskType
        intent_to_task = {
            IntentType.CHITCHAT: TaskType.CHITCHAT,
            IntentType.KNOWLEDGE_QA: TaskType.KNOWLEDGE_QA,
            IntentType.ADMIN_OPERATION: TaskType.ADMIN_COPILOT,
            IntentType.KNOWLEDGE_INSPECTION: TaskType.KNOWLEDGE_INSPECTION,
            IntentType.IDENTITY_QUERY: TaskType.CHITCHAT,
            IntentType.UNKNOWN: TaskType.KNOWLEDGE_QA,
        }

        task_type = intent_to_task.get(result.intent, TaskType.KNOWLEDGE_QA)
        # Do not route a non-admin to privileged workflows even if LLM or
        # keyword classification mistakenly selected an admin intent.
        permitted_task = self._enforce_role(task_type, is_admin)
        if permitted_task != task_type:
            return permitted_task

        # KNOWLEDGE_QA 进一步判断复杂度，可能升级为 REASONING
        if task_type == TaskType.KNOWLEDGE_QA:
            complexity = self.classify_complexity(input_text)
            if complexity == "complex":
                return TaskType.REASONING

        return task_type

    def classify_complexity(self, input_text: str) -> str:
        """
        判断问题复杂度，决定走哪条链路

        Returns:
            "simple"  — L1：直接检索+生成
            "medium" — L2：问题改写+检索+重排序+生成
            "complex" — L3：分解子问题+逐个推理+汇总
        """
        # L3：复杂问题指标（对比、分析、归纳类）
        l3_indicators = ["对比", "比较", "优缺点", "区别", "异同",
                         "分析", "总结", "归纳", "评估", "权衡"]
        if any(ind in input_text for ind in l3_indicators) and len(input_text) > 15:
            return "complex"

        # L2：需要改写/上下文的指标
        l2_indicators = ["它", "这个", "那个", "上面", "之前", "刚才"]
        has_pronoun = any(ind in input_text for ind in l2_indicators)

        if has_pronoun or len(input_text.strip()) < 10:
            return "medium"

        # L1：简单问题
        return "simple"

    def _parse_inspection_type(self, input_text: str) -> str:
        """从输入中解析巡检类型"""
        lower_text = input_text.lower()

        if "重复" in lower_text:
            return "duplicate"
        elif "低质量" in lower_text or "质量" in lower_text or "片段" in lower_text:
            return "low_quality"
        elif "过期" in lower_text or "陈旧" in lower_text:
            return "stale"
        elif "无人访问" in lower_text or "没人看" in lower_text or "访问" in lower_text:
            return "unpopular"
        else:
            return "full"

    def get_agent(self, task_type: TaskType):
        """获取对应的Agent"""
        agent_map = {
            TaskType.CHITCHAT: self.chitchat_agent,
            TaskType.KNOWLEDGE_QA: self.knowledge_qa_agent,
            TaskType.ADMIN_COPILOT: self.admin_copilot_agent,
            TaskType.KNOWLEDGE_INSPECTION: self.inspection_agent,
            TaskType.REASONING: self.reasoning_agent,
        }
        return agent_map.get(task_type, self.knowledge_qa_agent)

    def get_task_stats(self) -> Dict[str, int]:
        """获取各类关键词数量统计（用于调试和分析）"""
        return self.classifier.get_keyword_stats()
