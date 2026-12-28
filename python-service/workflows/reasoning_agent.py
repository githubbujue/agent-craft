from typing import Dict, Any, Optional, List
from core.llm import LLMService
from core.config import config
from core.vector_store import vector_store
from core.retrieval_evaluator import evaluate_retrieval, evaluate_answer, publish_step
from core.faithfulness_judge import trigger_faithfulness_judge
from core.preference_context import format_user_memory
from tools.registry import tool_registry
import logging
import json
import time

logger = logging.getLogger(__name__)


class ReasoningAgent:
    """Reasoning Agent - 处理复杂问题的分步推理（Chain-of-Thought）"""

    def __init__(self):
        self.llm_service = LLMService()
        self.vector_store = vector_store

    def reason(self, question: str, context: str = "",
               conversation_id: str = None, user_id: str = None) -> Dict[str, Any]:
        """执行推理流程：分解 → 逐个检索+推理 → 汇总"""
        # Opt-in only. Keep legacy path and existing shared resources unchanged.
        if config.RAG_L3_EVIDENCE_POLICY == "verified":
            from workflows.verified_reasoning_agent import VerifiedReasoningAgent
            return VerifiedReasoningAgent(self.llm_service, self.vector_store).reason(
                question, context, conversation_id, user_id)
        logger.info("[ReasoningAgent] Starting reasoning (%d chars)",len(question))

        try:
            # 0. 读取会话记忆并入上下文
            #    L3 同样需要多轮记忆: 复杂问题里大量出现指代("它们的区别呢"),
            #    不读记忆会导致分解出的子问题丢失指代对象。
            #    (此前 L3 只写不读, 与 L1/L2、闲聊不一致 —— 属于遗漏而非设计)
            conversation_history = ""
            if conversation_id and user_id and tool_registry.has_tool("conversation_memory_read"):
                _mt0 = time.time()
                try:
                    history = tool_registry.invoke_tool(
                        "conversation_memory_read",
                        {"conversation_id": str(conversation_id), "user_id": str(user_id), "limit": 10}
                    )
                    messages = history.get("messages", [])
                    publish_step("memory_read", {
                        "message_count": len(messages) if messages else 0,
                        "compressed": history.get("compressed", False),
                    }, duration_ms=(time.time() - _mt0) * 1000,
                                 status="SKIPPED" if history.get("skipped") else None)
                    if messages:
                        conversation_history = self._format_history(messages)
                        logger.info(f"[ReasoningAgent] Loaded {len(messages)} messages from memory"
                                    f" (compressed: {history.get('compressed', False)})")
                except Exception as e:
                    logger.warning(f"[ReasoningAgent] Failed to read conversation memory: {e}")

            full_context = context
            if conversation_history:
                full_context = (f"{context}\n\n{conversation_history}"
                                if context else conversation_history)

            # 0.5 用户长期偏好：与 L1/L2 共用 core/preference_context
            #     L3 此前只写不读，用户说"后面都给我表格"时复杂问题仍不用表格
            user_memory_text = format_user_memory(user_id)
            if user_memory_text:
                block = f"[用户长期偏好] {user_memory_text}"
                full_context = f"{full_context}\n\n{block}" if full_context else block

            # Step 1：问题分解
            sub_questions = self._decompose_question(question)
            logger.info(f"[ReasoningAgent] Decomposed into {len(sub_questions)} sub-questions")

            # Step 2：逐个子问题检索 + 推理
            reasoning_steps = []
            all_docs = []  # 汇总各子问题命中的资料, 供答案生成后的后台忠实度评判
            for sub_q in sub_questions:
                _t0 = time.time()
                docs = self.vector_store.search(sub_q, k=3, similarity_threshold=0.45)
                search_ms = (time.time() - _t0) * 1000
                all_docs.extend(docs)
                # 评估层：每个子问题单独评估检索充分性（缺料推理是编造高发区）
                # search_ms 必须显式传入 —— L1/STREAM 都传了, L3 此前漏了,
                # 导致该步骤耗时落库为 NULL, 页面上显示 "-", 与"压根没跑这一步"无法区分
                sufficiency = evaluate_retrieval(docs, sub_q, chain="L3",
                                                 search_ms=search_ms)
                sub_answer = self._reason_sub_question(sub_q, docs, full_context)
                reasoning_steps.append({
                    "sub_question": sub_q,
                    "retrieval_sufficient": sufficiency.is_sufficient,
                    "sources": [
                        {"doc_id": getattr(doc, 'metadata', {}).get("doc_id"),
                         "kb_id": getattr(doc, 'metadata', {}).get("kb_id"),
                         "kb_name": getattr(doc, 'metadata', {}).get("kb_name"),
                         "doc": getattr(doc, 'metadata', {}).get("source", "未知文档")}
                        for doc in docs
                    ],
                    "reasoning": sub_answer
                })

            # Step 3：汇总生成最终答案
            # 计时: 这是真实的 LLM 调用(复杂问题答案常上千字), 耗时是用户等待
            # 时间的大头, 必须传给 evaluate_answer 才会落进"答案生成"步骤
            _g0 = time.time()
            final_answer = self._synthesize_answer(question, reasoning_steps)
            gen_ms = (time.time() - _g0) * 1000

            # 降级策略：所有子问题都缺料 → 整体提示，防止把通用推理当知识库事实
            insufficient_count = sum(
                1 for s in reasoning_steps if not s.get("retrieval_sufficient", True))
            if reasoning_steps and insufficient_count == len(reasoning_steps):
                final_answer = ("❗知识库中相关内容有限，以下回答主要基于通用知识推理，"
                                "仅供参考。\n\n" + final_answer)

            # 合并所有来源
            all_sources = []
            seen_ids = set()
            for step in reasoning_steps:
                for src in step["sources"]:
                    doc_id = src.get("doc_id")
                    if doc_id and doc_id not in seen_ids:
                        seen_ids.add(doc_id)
                        all_sources.append(src)

            # 写入会话记忆
            if conversation_id and user_id and tool_registry.has_tool("conversation_memory_write"):
                _wt0 = time.time()
                try:
                    for role, text in (("user", question), ("assistant", final_answer)):
                        result = tool_registry.invoke_tool(
                            "conversation_memory_write",
                            {"conversation_id": str(conversation_id), "user_id": str(user_id),
                             "role": role, "content": text}
                        )
                        if isinstance(result, dict) and result.get("success") is False:
                            publish_step("memory_write", {"written": "skipped",
                                         "reason": "conversation_inactive_or_unavailable"},
                                         duration_ms=(time.time() - _wt0) * 1000, status="SKIPPED")
                            break
                    else:
                        publish_step("memory_write", {"written": "user + assistant"},
                                     duration_ms=(time.time() - _wt0) * 1000)
                        logger.info("[ReasoningAgent] Saved conversation to memory")
                except Exception as e:
                    logger.warning(f"[ReasoningAgent] Failed to write memory: {e}")

            # 后台忠实度评判(非阻塞): L3 汇总答案同样要判"有没有编"
            trigger_faithfulness_judge(question, final_answer, all_docs, chain="L3")

            return {
                "answer": final_answer,
                "reasoning_steps": reasoning_steps,
                "sources": all_sources,
                "has_sources": len(all_sources) > 0,
                "task_type": "reasoning",
                "evaluation": {
                    "is_sufficient": insufficient_count == 0,
                    "confidence": round(
                        1 - insufficient_count / max(1, len(reasoning_steps)), 2),
                    "reasoning": (f"{len(reasoning_steps) - insufficient_count}/"
                                  f"{len(reasoning_steps)} 个子问题检索充分"),
                    "answer_quality": evaluate_answer(
                        question, final_answer, all_sources,
                        chain="L3", gen_ms=gen_ms),
                }
            }

        except Exception as e:
            logger.error(f"[ReasoningAgent] Reasoning failed: {e}", exc_info=True)
            return {
                "answer": "抱歉，处理您的复杂问题时遇到了错误，请稍后再试。",
                "reasoning_steps": [],
                "sources": [],
                "has_sources": False,
                "task_type": "reasoning",
                "error": True
            }

    def _format_history(self, messages: list) -> str:
        """格式化对话历史为上下文字符串

        与 knowledge_qa_agent / chitchat_agent 的实现保持一致 ——
        记忆格式化必须同构, 否则同一段历史在不同链路里呈现给 LLM 的样子不同。
        """
        if not messages:
            return ""

        formatted = []
        for msg in messages:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            if role == "system":
                formatted.append(content)
            elif role == "user":
                formatted.append(f"用户: {content}")
            elif role == "assistant":
                formatted.append(f"AI: {content}")

        return "\n".join(formatted)

    def _decompose_question(self, question: str) -> List[str]:
        """将复杂问题分解为子问题"""
        if not self.llm_service.llm:
            return [question]

        from langchain_core.prompts import PromptTemplate
        from langchain_core.output_parsers import StrOutputParser

        prompt = PromptTemplate.from_template(
            """请将以下复杂问题分解为 2-4 个简单的子问题，便于逐个检索和推理。

问题：{question}

请以 JSON 数组格式输出子问题列表，例如：["子问题1", "子问题2"]
只输出 JSON 数组，不要其他内容。"""
        )

        try:
            chain = prompt | self.llm_service.llm | StrOutputParser()
            response = chain.invoke({"question": question}).strip()

            # 处理可能的 markdown 代码块
            if response.startswith("```"):
                response = response.split("\n", 1)[1] if "\n" in response else response[3:]
                response = response.rsplit("```", 1)[0]

            sub_questions = json.loads(response.strip())
            if isinstance(sub_questions, list) and len(sub_questions) > 0:
                return sub_questions[:4]
        except Exception as e:
            logger.warning(f"[ReasoningAgent] Failed to decompose question: {e}")

        return [question]

    def _reason_sub_question(self, question: str, docs: list, context: str) -> str:
        """对单个子问题进行推理"""
        if not self.llm_service.llm:
            return "无法推理（LLM 不可用）"

        doc_text = "\n".join([
            getattr(doc, 'page_content', str(doc)) if hasattr(doc, 'page_content')
            else doc.get('content', str(doc)) if isinstance(doc, dict) else str(doc)
            for doc in docs
        ]) if docs else "（无相关文档）"

        from langchain_core.prompts import PromptTemplate
        from langchain_core.output_parsers import StrOutputParser

        prompt = PromptTemplate.from_template(
            """基于以下参考资料，回答子问题。

参考资料：
{doc_text}

对话上下文：{context}

子问题：{question}

请给出简洁准确的回答。"""
        )

        chain = prompt | self.llm_service.llm | StrOutputParser()
        return chain.invoke({
            "doc_text": doc_text,
            "context": context or "无",
            "question": question
        }).strip()

    def _synthesize_answer(self, original_question: str, reasoning_steps: list) -> str:
        """汇总推理结果，生成最终答案"""
        if not self.llm_service.llm:
            return "\n\n".join([step["reasoning"] for step in reasoning_steps])

        steps_text = "\n".join([
            (f"Q: {step['sub_question']}\n"
             + ("（注意：该子问题在知识库中缺乏资料，以下推理可能缺乏依据，请谨慎采纳）\n"
                if not step.get("retrieval_sufficient", True) else "")
             + f"A: {step['reasoning']}")
            for step in reasoning_steps
        ])

        from langchain_core.prompts import PromptTemplate
        from langchain_core.output_parsers import StrOutputParser

        prompt = PromptTemplate.from_template(
            """基于以下分步推理结果，回答用户的原始问题。

分步推理：
{steps_text}

原始问题：{original_question}

请给出完整、准确、结构化的回答。"""
        )

        chain = prompt | self.llm_service.llm | StrOutputParser()
        return chain.invoke({
            "steps_text": steps_text,
            "original_question": original_question
        }).strip()
