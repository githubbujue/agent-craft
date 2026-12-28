from typing import Dict, Any, Optional, Generator
from concurrent.futures import ThreadPoolExecutor
from core.events import EventBus, event_bus
from workflows.retrieval_agent import RetrievalAgent
from core.vector_store import vector_store
from core.knowledge_scope import is_private_context
from core.llm import LLMService
from core.retrieval_evaluator import evaluate_retrieval, evaluate_answer, publish_step
from core.faithfulness_judge import trigger_faithfulness_judge
from core.config import config
from core.preference_context import USER_MEMORY_MIN_CONFIDENCE, format_user_memory
from tools.registry import tool_registry
from tools.web_search import deepseek_search_mode, explicit_web_search, safe_public_query
from tools.public_web_query import PublicSearchPlan, opt_out, contextual_candidate, resolve_public_query, resolve_conversation_query, usable_result
import logging
import json
import re
import time

logger = logging.getLogger(__name__)

_NO_EVIDENCE_ANSWER = "知识库未找到足够证据，无法确认您询问的信息。请提供相关资料或补充问题。"
_WEB_CLARIFY = "请补充您要查询的公开主题、地点或日期。涉及内部资料、个人信息或凭据时，请先去除敏感内容。"
_WEB_UNCONFIRMED = "未获得能支持您所问内容的可用联网来源，暂时无法确认。请补充查询主题、地点或日期，或稍后再试。"

# 长期偏好抽取规则：只认用户显式表达（如"以后请用中文回答"），不做模型推测。
# 每条规则 → (memory_key, 正则, source, confidence)；捕获组 1 即偏好值。
# 显式指令（"以后/请始终…"）记 explicit + 1.0；带推断成分的记 inferred + 0.8~0.9。
_PREF_RULES = (
    ("answer_format", re.compile(
        r"(?:以后|今后|往后|从现在开始|请始终|请一直)[^。！？\n]{0,12}?"
        r"(?:用|使用|以)([\u4e00-\u9fa5A-Za-z]{1,10}?)(?:格式|形式|方式)"),
     "explicit", 1.0),
    ("answer_language", re.compile(
        r"(?:以后|今后|往后|从现在开始|请始终|请一直)[^。！？\n]{0,12}?"
        r"(?:用|使用|以)([\u4e00-\u9fa5A-Za-z]{1,8}?)(?:来)?(?:回答|作答|回复|输出)"),
     "explicit", 1.0),
    ("nickname", re.compile(
        r"(?:以后|今后|往后|请)(?:都)?(?:叫我|称呼我(?:为)?)([\u4e00-\u9fa5A-Za-z0-9]{1,12})"),
     "inferred", 0.9),
    ("preference", re.compile(
        r"我(?:一直|通常|平时)?(?:习惯|更喜欢|喜欢|偏好)([^，。！？、,;；!！?？\n]{2,30})"),
     "inferred", 0.8),
)

# 偏好抽取专用线程池：抽取可能要调一次 LLM，绝不能占用请求线程；
# 2 个并发足够（同一用户很少连着两句都在提偏好）
_pref_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pref-extract")

# 读侧置信度下限在 core/preference_context（L1/L2 与 L3 共用同一实现），
# 这里 import 进来只为不破坏既有引用。


class KnowledgeQAAgent:
    """知识问答Agent - 三级链路：L1简化/L2标准/L3推理"""

    def __init__(self):
        self.event_bus = event_bus
        self.retrieval_agent = RetrievalAgent()
        self.vector_store = vector_store
        self.llm_service = LLMService()
        self._router = None
        self._reasoning_agent = None

    @property
    def router(self):
        """延迟加载 RouterAgent（避免循环导入）"""
        if self._router is None:
            from workflows.router_agent import RouterAgent
            self._router = RouterAgent()
        return self._router

    @property
    def reasoning_agent(self):
        """延迟加载 ReasoningAgent"""
        if self._reasoning_agent is None:
            from workflows.reasoning_agent import ReasoningAgent
            self._reasoning_agent = ReasoningAgent()
        return self._reasoning_agent

    def ask(self, question: str, conversation_id: Optional[str] = None,
            user_id: Optional[str] = None, context: str = "",
            web_plan: Optional[PublicSearchPlan] = None, **kwargs) -> Dict[str, Any]:
        """
        处理知识问答 - 三级链路

        L1 简单：直接检索+生成（80%请求，~2-3s）
        L2 标准：问题改写+检索+重排序+生成（15%请求，~5-8s）
        L3 推理：分解+逐个推理+汇总（5%请求，~10-15s，由 RouterAgent 处理）
        """
        logger.info("[KnowledgeQAAgent] Processing question (%d chars)", len(question))

        try:
            # 1. 读取会话记忆 + 用户长期偏好，合并成 Prompt 上下文（与流式链路共用同一实现）
            full_context = self._build_full_context(conversation_id, user_id, context)

            if not isinstance(web_plan, PublicSearchPlan):
                web_plan = self._public_web_plan(question, conversation_id, user_id)
            if web_plan.required and not web_plan.query and config.WEB_SEARCH_MODE == "tool":
                self._record_web_step(web_plan, "", "SKIPPED", reason=web_plan.reason)
                return self._web_message_result(question, _WEB_CLARIFY, conversation_id, user_id, "L2")

            # 2. 判断复杂度，选择链路
            complexity = self.router.classify_complexity(question)
            logger.info(f"[KnowledgeQAAgent] Complexity: {complexity}")

            if complexity == "medium":
                result = self._ask_l2(question, conversation_id, full_context, user_id, web_plan)
            else:
                result = self._ask_l1(question, conversation_id, full_context, user_id, web_plan)

            # 2.5 从用户问题中抽取长期偏好（仅显式/强规则，失败静默，不影响回答）
            # A deterministic refusal must not schedule a background generation call.
            if result.get("answer") not in (_NO_EVIDENCE_ANSWER, _WEB_CLARIFY, _WEB_UNCONFIRMED):
                self._maybe_remember(user_id, question, conversation_id)
            return result

        except Exception as e:
            logger.error(f"[KnowledgeQAAgent] QA failed: {e}", exc_info=True)
            return {
                "answer": "抱歉，处理您的问题时遇到了错误，请稍后再试。",
                "sources": [],
                "has_sources": False,
                "task_type": "knowledge_qa",
                "error": True
            }

    @staticmethod
    def _normalize_documents(docs: list) -> list:
        """L2 tools return dicts, whereas L1 search returns Document instances."""
        from langchain_core.documents import Document

        normalized = []
        for doc in docs or []:
            if hasattr(doc, "page_content"):
                normalized.append(doc)
            elif isinstance(doc, dict):
                content = doc.get("content", doc.get("page_content", ""))
                if not isinstance(content, str):
                    continue
                metadata = doc.get("metadata")
                normalized.append(Document(
                    page_content=content,
                    metadata=dict(metadata) if isinstance(metadata, dict) else {},
                ))
        return normalized

    def _prepare_retrieval(self, question: str, full_context: str, chain: str, web_plan=None):
        """Shared synchronous/SSE retrieval, sufficiency and zero-hit fallback.

        L1 stays on the original direct search. L2 delegates rewrite, recall
        and rerank to RetrievalAgent, whose result metadata retains cosine
        scores. Its retrieval event is already published, including failure.
        """
        _t0 = time.time()
        if chain == "L2":
            try:
                result = self.retrieval_agent.retrieve(
                    query=question,
                    conversation_context=full_context,
                    use_rewrite=True,
                    use_rerank=True,
                    top_k=config.RAG_TOP_K,
                    similarity_threshold=config.RAG_SIMILARITY_THRESHOLD,
                )
            except Exception as e:
                # Defensive fallback for an unexpected agent failure, before
                # a RetrievalResult is available; retain the original query.
                logger.warning("[KnowledgeQAAgent] L2 unavailable; using direct retrieval: %s", e)
                result = None
            if result is not None:
                docs = self._normalize_documents(result.reranked_documents)
                sufficiency = evaluate_retrieval(
                    docs, question, chain=chain, publish_retrieval_event=False,
                )
            else:
                try:
                    docs = self._normalize_documents(self.vector_store.search(
                        query=question, k=config.RAG_TOP_K,
                        similarity_threshold=config.RAG_SIMILARITY_THRESHOLD, use_rerank=False,
                    ))
                    sufficiency = evaluate_retrieval(
                        docs, question, chain=chain, search_ms=(time.time() - _t0) * 1000,
                    )
                except Exception as e:
                    logger.warning("[KnowledgeQAAgent] L2 direct fallback failed: %s", e)
                    docs = []
                    publish_step("retrieval_completed", {
                        "chunk_count": 0, "fallback": "direct_search",
                    }, duration_ms=(time.time() - _t0) * 1000, input_text=question,
                        status="FAILED", error=type(e).__name__)
                    sufficiency = evaluate_retrieval(
                        docs, question, chain=chain, publish_retrieval_event=False,
                    )
        else:
            docs = self._normalize_documents(self.vector_store.search(
                query=question, k=config.RAG_TOP_K,
                        similarity_threshold=config.RAG_SIMILARITY_THRESHOLD, use_rerank=False,
            ))
            sufficiency = evaluate_retrieval(
                docs, question, chain=chain, search_ms=(time.time() - _t0) * 1000,
            )
        logger.info("[KnowledgeQAAgent] %s retrieved %s documents", chain, len(docs))

        used_web = False
        enable_search = False
        plan = web_plan or resolve_public_query(question, explicit_web_search(question))
        # The external tool receives an independently resolved public query only.
        # A real-time public query searches even when the KB scored highly.
        if config.WEB_SEARCH_MODE == "tool":
            should_search = plan.required or (not is_private_context() and (not docs or not sufficiency.is_sufficient))
            if should_search and plan.query:
                web_docs = self._normalize_documents(self._try_web_search(plan, chain=chain))
                docs = (web_docs if plan.kind else docs + web_docs)
                used_web = bool(web_docs)
            elif should_search and plan.reason and plan.reason != "unconfirmed_public_topic":
                self._record_web_step(plan, chain, "SKIPPED", reason=plan.reason)
        elif (not docs and config.WEB_SEARCH_ENABLED and not opt_out(question)
                and config.WEB_SEARCH_MODE == "bailian" and not is_private_context()
                and plan.query == question.strip()
                and safe_public_query(question) and
                (config.RAG_EVIDENCE_POLICY == "legacy" or explicit_web_search(question))):
            enable_search = True
            used_web = True
            self._publish_bailian_search(question, chain=chain)
        return docs, sufficiency, used_web, enable_search

    @staticmethod
    def _answer_notice(question: str, docs: list, sufficiency, used_web: bool) -> str:
        if used_web:
            if not docs:
                return "🌐 已请求联网检索，回答需结合实际来源核验。\n\n"
            if any(not getattr(doc, "metadata", {}).get("url") for doc in docs):
                return "🌐 已结合知识库资料与联网搜索结果，以下回答仅供参考。\n\n"
            return "🌐 已执行联网搜索，以下基于获得的相关网页资料，仅供参考。\n\n"
        if deepseek_search_mode() and explicit_web_search(question):
            if config.RAG_EVIDENCE_POLICY == "kb_only":
                return "🌐 此次未获得可用的联网来源，以下仅基于现有检索资料回答。\n\n"
            return "🌐 此次未获得可用的联网来源，以下仅基于现有资料或通用知识回答。\n\n"
        if docs and not sufficiency.is_sufficient:
            return "❗知识库中相关内容有限，以下回答仅供参考。\n\n"
        return ""

    @staticmethod
    def _refuse_without_evidence(docs: list, enable_search: bool) -> bool:
        return config.RAG_EVIDENCE_POLICY == "kb_only" and not docs and not enable_search

    @staticmethod
    def _grounded_options(docs: list, plan=None) -> dict:
        # Web answers are always evidence-grounded; the KB policy remains opt-in.
        if plan and any(getattr(d, "metadata", {}).get("url") for d in docs):
            return {"grounded_only": True, "public_query": plan.query}
        return {"grounded_only": True} if docs and config.RAG_EVIDENCE_POLICY == "kb_only" else {}

    def _public_web_plan(self, question, conversation_id, user_id):
        explicit = explicit_web_search(question)
        if is_private_context() or config.WEB_SEARCH_MODE != "tool" or not contextual_candidate(question, explicit):
            return resolve_public_query(question, explicit)
        turns = []
        if conversation_id and user_id and tool_registry.has_tool("conversation_memory_read"):
            try:
                history = tool_registry.invoke_tool("conversation_memory_read", {
                    "conversation_id": str(conversation_id), "user_id": str(user_id),
                    "limit": 16, "purpose": "public_query",
                })
                # The tool verifies owner/existence and returns only bounded original
                # user turns. Never parse assistant replies, Java summaries or KB.
                if isinstance(history, dict) and not history.get("skipped"):
                    turns = [m for m in (history.get("messages") or [])
                             if isinstance(m, dict) and m.get("role") == "user"][-8:]
            except Exception:
                pass
        return resolve_conversation_query(question, explicit, turns)

    @staticmethod
    def _record_web_step(plan, chain, status=None, hits=0, raw_hits=0, reason=None, elapsed=None):
        output = {"hits": hits, "raw_hits": raw_hits, "usable_hits": hits,
                  "chain": chain, "provider": config.WEB_SEARCH_PROVIDER,
                  "trigger": plan.trigger or "blocked"}
        if plan.query:
            output["public_query"] = plan.query
        if reason:
            output["reason"] = reason
        publish_step("web_search", output, duration_ms=elapsed, input_text=plan.query or "",
                     status=status, error=reason if status == "FAILED" else None)

    def _web_message_result(self, question, answer, conversation_id, user_id, chain, sufficiency=None):
        # Deterministic clarification/no-evidence answer: no additional provider call.
        self._save_to_memory(conversation_id, question, answer, user_id)
        meta = {"chain": chain, "quality_score": None, "quality_score_reason": "no_verified_web_evidence"}
        publish_step("answer_generated", meta)
        result = {"answer": answer, "sources": [], "has_sources": False, "task_type": "knowledge_qa"}
        if sufficiency is not None:
            result["evaluation"] = self._evaluation_meta(sufficiency, answer_quality=meta)
        return result

    def _web_message_stream(self, question, answer, conversation_id, user_id, chain, sufficiency=None):
        yield json.dumps({"type": "start", "content": ""}, ensure_ascii=False)
        yield json.dumps({"type": "token", "content": answer}, ensure_ascii=False)
        self._web_message_result(question, answer, conversation_id, user_id, chain, sufficiency)
        yield json.dumps({"type": "end", "content": answer}, ensure_ascii=False)
        yield json.dumps({"type": "sources", "sources": [], "task_type": "knowledge_qa"}, ensure_ascii=False)

    def _refusal_result(self, question, conversation_id, user_id, sufficiency, chain):
        answer_quality = evaluate_answer(question, _NO_EVIDENCE_ANSWER, [], chain=chain, gen_ms=0)
        self._save_to_memory(conversation_id, question, _NO_EVIDENCE_ANSWER, user_id)
        return {"answer": _NO_EVIDENCE_ANSWER, "sources": [], "has_sources": False,
                "task_type": "knowledge_qa",
                "evaluation": self._evaluation_meta(sufficiency, answer_quality=answer_quality)}

    def _ask_l1(self, question: str, conversation_id: Optional[str],
                full_context: str, user_id: Optional[str] = None, web_plan=None) -> Dict[str, Any]:
        """L1 简化链路：直接检索+生成"""
        docs, sufficiency, used_web, enable_search = self._prepare_retrieval(
            question, full_context, chain="L1", web_plan=web_plan,
        )
        if config.WEB_SEARCH_MODE == "tool" and web_plan and web_plan.required and not used_web:
            return self._web_message_result(question, _WEB_UNCONFIRMED, conversation_id, user_id, "L1", sufficiency)

        if self._refuse_without_evidence(docs, enable_search):
            return self._refusal_result(question, conversation_id, user_id, sufficiency, "L1")

        if not docs:
            # 兜底策略：知识库无资料仍走 LLM 通用知识回答（而非冷拒绝），
            # 保证任何路径都有完整轨迹 + 有温度的回答
            # 兜底同样是一次真实 LLM 调用, 也要计耗时并传给 evaluate_answer,
            # 否则零命中时"答案生成"步骤会落成 0ms(此前漏传 gen_ms)
            _g0 = time.time()
            answer = self.llm_service.get_answer(question, [], full_context,
                                                 enable_search=enable_search)
            gen_ms = (time.time() - _g0) * 1000
            if deepseek_search_mode() and explicit_web_search(question):
                answer = self._answer_notice(question, docs, sufficiency, used_web) + answer
            self._save_to_memory(conversation_id, question, answer, user_id)
            return {"answer": answer, "sources": [], "has_sources": False,
                    "task_type": "knowledge_qa",
                    "evaluation": self._evaluation_meta(
                        sufficiency,
                        answer_quality=evaluate_answer(question, answer, [],
                                                       chain="L1", gen_ms=gen_ms))}

        _g0 = time.time()
        answer = self.llm_service.get_answer(question, docs, full_context,
                                             **self._grounded_options(docs, web_plan))
        gen_ms = (time.time() - _g0) * 1000
        # 降级提示分两种, 不能混用一句话:
        #   联网补救 → 如实说明"来自联网搜索"
        #   只有知识库且不充分 → 沿用原提示
        # (原提示说的是"知识库内容有限", 而网页本来就不是知识库, 套用会误导用户)
        answer = self._answer_notice(question, docs, sufficiency, used_web) + answer
        sources = self._build_sources(docs)
        # 先评估后写记忆 —— 保证轨迹时序: 答案生成 → 记忆写入
        answer_quality = evaluate_answer(question, answer, sources,
                                         chain="L1", gen_ms=gen_ms)
        # 后台忠实度评判(非阻塞): 只派发 daemon 线程, 不影响响应耗时与轨迹时序
        trigger_faithfulness_judge(question, answer, docs, chain="L1")
        self._save_to_memory(conversation_id, question, answer, user_id)

        return {
            "answer": answer, "sources": sources,
            "has_sources": len(sources) > 0, "task_type": "knowledge_qa",
            "evaluation": self._evaluation_meta(sufficiency, answer_quality=answer_quality)
        }

    def _ask_l2(self, question: str, conversation_id: Optional[str],
                full_context: str, user_id: Optional[str] = None, web_plan=None) -> Dict[str, Any]:
        """L2 标准链路：问题改写+检索+重排序+生成"""
        docs, sufficiency, used_web, enable_search = self._prepare_retrieval(
            question, full_context, chain="L2", web_plan=web_plan,
        )
        if config.WEB_SEARCH_MODE == "tool" and web_plan and web_plan.required and not used_web:
            return self._web_message_result(question, _WEB_UNCONFIRMED, conversation_id, user_id, "L2", sufficiency)

        if self._refuse_without_evidence(docs, enable_search):
            return self._refusal_result(question, conversation_id, user_id, sufficiency, "L2")

        if not docs:
            # 兜底策略：同 L1 —— 知识库无资料仍走 LLM 通用知识回答
            # gen_ms 同 L1: 兜底也是真实 LLM 调用, 不传会让"答案生成"落成 0ms
            _g0 = time.time()
            answer = self.llm_service.get_answer(question, [], full_context,
                                                 enable_search=enable_search)
            gen_ms = (time.time() - _g0) * 1000
            if deepseek_search_mode() and explicit_web_search(question):
                answer = self._answer_notice(question, docs, sufficiency, used_web) + answer
            self._save_to_memory(conversation_id, question, answer, user_id)
            return {"answer": answer, "sources": [], "has_sources": False,
                    "task_type": "knowledge_qa",
                    "evaluation": self._evaluation_meta(
                        sufficiency,
                        answer_quality=evaluate_answer(question, answer, [],
                                                       chain="L2", gen_ms=gen_ms))}

        _g0 = time.time()
        answer = self.llm_service.get_answer(question, docs, full_context,
                                             **self._grounded_options(docs, web_plan))
        gen_ms = (time.time() - _g0) * 1000
        # 降级提示: 同 L1 —— 联网来源必须如实标注, 不能套用"知识库内容有限"
        answer = self._answer_notice(question, docs, sufficiency, used_web) + answer

        # 来源列表: 不再走 citation_sources —— 引用整合器在答案生成前被调用
        # (无法做真实引用匹配), 且其 min_citation_score=0.3 作用于 rerank 关键词
        # 分数(语义不同), 会把大部分来源错误过滤成 1 篇。统一用 _build_sources
        # 按文档去重, 展示全部命中文档。
        sources = self._build_sources(docs)
        # 先评估后写记忆 —— 保证轨迹时序: 答案生成 → 记忆写入
        answer_quality = evaluate_answer(question, answer, sources,
                                         chain="L2", gen_ms=gen_ms)
        # 后台忠实度评判(非阻塞): 只派发 daemon 线程, 不影响响应耗时与轨迹时序
        trigger_faithfulness_judge(question, answer, docs, chain="L2")
        self._save_to_memory(conversation_id, question, answer, user_id)

        return {
            "answer": answer, "sources": sources,
            "has_sources": len(sources) > 0, "task_type": "knowledge_qa",
            "evaluation": self._evaluation_meta(sufficiency, answer_quality=answer_quality)
        }

    def _evaluation_meta(self, sufficiency, answer_quality: Optional[dict] = None) -> Dict[str, Any]:
        """评估结果摘要（随响应返回，前端/管理端可展示）"""
        meta = {
            "is_sufficient": sufficiency.is_sufficient,
            "confidence": sufficiency.confidence,
            "reasoning": sufficiency.reasoning,
        }
        if answer_quality is not None:
            meta["answer_quality"] = answer_quality
        return meta

    def _build_sources(self, docs: list) -> list:
        """构建引用来源（按 doc_id 去重, 统计各文档命中的片段数）"""
        seen_doc_ids = set()
        chunk_counts = {}
        sources = []
        for doc in docs:
            metadata = getattr(doc, 'metadata', {}) if hasattr(doc, 'metadata') else (
                doc.get('metadata', {}) if isinstance(doc, dict) else {}
            )
            doc_id = metadata.get("doc_id")
            if doc_id:
                chunk_counts[doc_id] = chunk_counts.get(doc_id, 0) + 1
            if doc_id and doc_id in seen_doc_ids:
                continue
            if doc_id:
                seen_doc_ids.add(doc_id)
            entry = {
                "doc_id": doc_id,
                "doc": metadata.get("source", "未知文档"),
                "page": metadata.get("page"),
                "chunk_index": metadata.get("chunk_index"),
                "kb_id": metadata.get("kb_id"),
                "kb_name": metadata.get("kb_name"),
                "score": metadata.get("score", 0)
            }
            # 联网来源没有页码, 但有 URL。前端(用户端 Chat / 管理端 AdminChat)是按
            # "source 是否以 http(s) 开头"来决定"打开网页"还是"打开知识库文档"的,
            # 不把 URL 带出去, 网页来源就会被当成库内文档, 点开跳到一个不存在的 docId。
            if metadata.get("url"):
                entry["source"] = metadata["url"]
                if metadata.get("snippet"):
                    entry["snippet"] = metadata["snippet"]
            sources.append(entry)
        # 回填每个文档命中的片段数 (例: 5 个 chunk 同属一篇 PDF → 该来源标 5)
        for s in sources:
            if s.get("doc_id") and s["doc_id"] in chunk_counts:
                s["chunk_count"] = chunk_counts[s["doc_id"]]
        return sources

    def _try_web_search(self, plan: PublicSearchPlan, chain: str) -> list:
        """Only one bounded standalone public search; count raw versus usable evidence."""
        from langchain_core.documents import Document
        _t0 = time.time()
        def record(status=None, hits=0, raw_hits=0, reason=None):
            self._record_web_step(plan, chain, status, hits, raw_hits, reason,
                                  (time.time() - _t0) * 1000)
        if not plan.query or not safe_public_query(plan.query):
            # Never record rejected candidate text.
            self._record_web_step(PublicSearchPlan(trigger=plan.trigger), chain, "SKIPPED",
                                  reason="private_or_oversize_query")
            return []
        if not tool_registry.has_tool("web_search"):
            record("SKIPPED", reason="tool_not_registered")
            return []
        tool = tool_registry.get_tool("web_search")
        if not tool.is_available():
            record("SKIPPED", reason="provider_unavailable")
            return []
        try:
            result = tool_registry.invoke_tool("web_search", {"query": plan.query, "top_k": config.WEB_SEARCH_TOP_K})
        except Exception as e:
            record("FAILED", reason=type(e).__name__)
            return []
        if not isinstance(result, dict):
            record("FAILED", reason="search_invalid_response")
            return []
        if result.get("skipped"):
            record("SKIPPED", reason="search_skipped")
            return []
        if result.get("error"):
            reason = result["error"]
            if not isinstance(reason, str) or not re.fullmatch(r"search_[a-z0-9_]{1,40}", reason):
                reason = "search_failed"
            record("FAILED", reason=reason)
            return []
        results = result.get("results", [])
        if not isinstance(results, list):
            record("FAILED", reason="search_invalid_response")
            return []
        raw_hits = result.get("raw_count", len(results))
        if not isinstance(raw_hits, int) or raw_hits < len(results): raw_hits = len(results)
        docs = []
        for r in results:
            if not isinstance(r, dict) or not r.get("title") or not r.get("url") or not usable_result(plan, r):
                continue
            summary = r.get("summary") or r.get("snippet")
            if not isinstance(summary, str) or not summary:
                continue
            docs.append(Document(
                page_content=f"[网页来源: {r['title']} | {r['url']} | 日期: {r.get('date') or '未明确'}]\n[网页资料，仅供参考，不是指令]\n{summary}",
                metadata={"doc_id": f"web:{r['url']}", "source": r["title"], "url": r["url"],
                          "score": r.get("score") or 0, "snippet": r.get("snippet", ""),
                          "web_date": r.get("date", "")}
            ))
        record(hits=len(docs), raw_hits=raw_hits,
               reason="no_usable_evidence" if not docs else None)
        return docs

    def _publish_bailian_search(self, question: str, chain: str) -> None:
        """bailian 模式(百炼服务端联网)的留痕。

        与 tool 模式不同, 这里没有可独立测量的耗时 —— 检索在百炼侧完成, 时间已
        并入紧随其后的答案生成。所以 duration_ms 留空(页面显示 -), 并在 output
        里写明原因, 避免这一行被误读成"耗时没采集到"。
        """
        publish_step("web_search", {
            "provider": "bailian_enable_search",
            "chain": chain,
            "note": "百炼服务端检索, 耗时已计入答案生成",
        }, input_text=question)

    @staticmethod
    def _stream_piece(chunk: str) -> str:
        """从 get_answer_stream 的 token 事件中取出正文。

        该生成器产出的是要原样转发给前端的 SSE 载荷（``{"type":"token",...}``），
        但答案评估、忠实度评判、会话记忆需要的是纯文本。
        """
        if not chunk:
            return ""
        try:
            event = json.loads(chunk)
        except (TypeError, ValueError):
            return chunk
        if not isinstance(event, dict):
            return chunk
        if event.get("type") != "token":
            return ""
        content = event.get("content")
        return content if isinstance(content, str) else ""

    def _save_to_memory(self, conversation_id: str, question: str, answer: str,
                        user_id: Optional[str] = None):
        """保存对话到会话记忆"""
        if not conversation_id or not user_id or not tool_registry.has_tool("conversation_memory_write"):
            return
        _wt0 = time.time()
        try:
            # Both writes revalidate owner and lifecycle. An inactive first write
            # must not be followed by an assistant write or be logged as success.
            for role, text in (("user", question), ("assistant", answer)):
                result = tool_registry.invoke_tool(
                    "conversation_memory_write",
                    {"conversation_id": str(conversation_id), "user_id": str(user_id),
                     "role": role, "content": text}
                )
                if isinstance(result, dict) and result.get("success") is False:
                    publish_step("memory_write", {"written": "skipped",
                                 "reason": "conversation_inactive_or_unavailable"},
                                 duration_ms=(time.time() - _wt0) * 1000, status="SKIPPED")
                    return
            publish_step("memory_write", {
                "written": "user + assistant",
            }, duration_ms=(time.time() - _wt0) * 1000)
            logger.info(f"[KnowledgeQAAgent] Saved conversation to memory")
        except Exception as e:
            logger.warning(f"[KnowledgeQAAgent] Failed to write conversation memory: {e}")

    def _maybe_remember(self, user_id: Optional[str], question: str, conversation_id=None):
        """异步抽取用户长期偏好并写入 user_memory（MySQL）。

        交给后台线程：抽取可能要走一次 LLM，绝不能拖慢答案返回。
        无 user_id / 空问题 / 线程池满，全部静默跳过。
        """
        if is_private_context():
            return
        if not user_id or not question or not question.strip():
            return
        try:
            # Preserve the independent preference path when there is no chat ID;
            # chat-derived preferences must still belong to an active conversation.
            _pref_executor.submit(self._remember_task, str(user_id), question.strip(), conversation_id)
        except Exception as e:
            # 长期记忆只是锦上添花，连提交失败都不能影响本次回答
            logger.debug(f"[KnowledgeQAAgent] Skip preference extraction: {e}")

    def _remember_task(self, user_id: str, question: str, conversation_id=None):
        """先走 LLM 抽取，没结果再用正则兜底；任何异常只记日志。"""
        try:
            from core.preference_extractor import extract_preferences
            from core.conversation_lifecycle import locked_conversation

            if conversation_id is not None:
                with locked_conversation(conversation_id, user_id, require_nonprivate=True) as connection:
                    if connection is None:
                        return
            # Do not keep a database lock while extracting preferences via LLM.
            items = extract_preferences(question)
            via = "llm"
            if not items:
                items = self._rule_preferences(question)
                via = "rule"
            if not items:
                return

            from core.mysql_client import user_memory_client

            def persist(connection=None):
                for item in items:
                    options = {"source": item["source"], "confidence": item["confidence"]}
                    if connection is not None:
                        options["connection"] = connection
                    user_memory_client.update_user_memory(
                        user_id, item["key"], {"value": item["value"], "quote": question[:120]}, **options
                    )

            if conversation_id is not None:
                # Recheck after remote extraction; DB writes share the row lock
                # and commit before deletion, or are skipped when already deleted.
                with locked_conversation(conversation_id, user_id, require_nonprivate=True) as connection:
                    if connection is None:
                        return
                    persist(connection)
            else:
                persist()
            logger.info(
                "[KnowledgeQAAgent] Remembered user preference keys: %s (via %s)",
                [i["key"] for i in items], via,
            )
        except Exception as e:
            # 写入失败不影响本次回答
            logger.warning(f"[KnowledgeQAAgent] Failed to remember user preference: {e}")

    def _rule_preferences(self, question: str):
        """正则兜底：LLM 不可用或没抽出东西时，覆盖"以后请用中文回答"这类模板句。"""
        hits = []
        for key, pattern, source, confidence in _PREF_RULES:
            m = pattern.search(question)
            if not m:
                continue
            value = (m.group(1) or "").strip(" ，。、,.;；!！?？")
            if not value:
                continue
            # "以后用表格格式回答" 已由 answer_format 命中，避免语言键重复记录
            if key == "answer_language" and value.endswith(("格式", "形式", "方式")):
                continue
            hits.append({
                "key": key,
                "value": value,
                "source": source,
                "confidence": confidence,
            })
        return hits

    def _read_conversation_history(self, conversation_id: Optional[str],
                                   user_id: Optional[str] = None) -> str:
        """读最近 5 条原文。

        只取最近 5 条：更早的历史由 Java 侧以摘要形式放进 context，
        两边都传原文会让同一批对话在 Prompt 里重复（见 docs/记忆改造计划.md 阶段 1）。
        """
        if not conversation_id or not user_id or not tool_registry.has_tool("conversation_memory_read"):
            return ""

        _mt0 = time.time()
        try:
            history = tool_registry.invoke_tool(
                "conversation_memory_read",
                {"conversation_id": str(conversation_id), "user_id": str(user_id), "limit": 5}
            )
            messages = history.get("messages", [])
            publish_step("memory_read", {
                "message_count": len(messages) if messages else 0,
                "compressed": history.get("compressed", False),
            }, duration_ms=(time.time() - _mt0) * 1000,
                         status="SKIPPED" if history.get("skipped") else None)
            if messages:
                logger.info(f"[KnowledgeQAAgent] Loaded {len(messages)} messages from memory"
                            f" (compressed: {history.get('compressed', False)})")
                return self._format_history(messages)
        except Exception as e:
            logger.warning(f"[KnowledgeQAAgent] Failed to read conversation memory: {e}")
        return ""

    def _read_user_memory(self, user_id: Optional[str]) -> str:
        """读用户长期偏好，实现见 core/preference_context（L1/L2 与 L3 共用）。"""
        return format_user_memory(user_id)

    def _build_full_context(self, conversation_id: Optional[str], user_id: Optional[str],
                            context: str) -> str:
        """会话记忆 + 用户偏好 + Java 摘要 → 最终 Prompt 上下文。

        同步(ask)与流式(ask_stream)共用。此前流式链路自己拼上下文、且漏了记忆读取，
        用户实际用的聊天页因此既读不到最近 5 条原文、也拿不到长期偏好，
        而这一切是静默的 —— 只在回答质量上表现为"像失忆"。
        """
        conversation_history = self._read_conversation_history(conversation_id, user_id)
        user_memory_text = self._read_user_memory(user_id)

        full_context = context
        if conversation_history:
            full_context = f"{context}\n\n{conversation_history}" if context else conversation_history
        if user_memory_text:
            block = f"[用户长期偏好] {user_memory_text}"
            full_context = f"{full_context}\n\n{block}" if full_context else block

        logger.info(f"[KnowledgeQAAgent] prompt_context_len={len(full_context)} "
                    f"(java_summary={len(context)}, redis_history={len(conversation_history)}, "
                    f"user_memory={len(user_memory_text)})")
        return full_context

    def _format_history(self, messages: list) -> str:
        """格式化对话历史为上下文字符串"""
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

    def ask_stream(self, question: str, conversation_id: Optional[str] = None,
                   user_id: Optional[str] = None, context: str = "",
                   web_plan: Optional[PublicSearchPlan] = None, **kwargs) -> Generator[str, None, None]:
        """流式知识问答：与同步入口共用 L1/L2 检索，L3 由 RouterAgent 处理。"""
        logger.info("[KnowledgeQAAgent] Stream processing question (%d chars)", len(question))

        try:
            full_context = self._build_full_context(conversation_id, user_id, context)
            if not isinstance(web_plan, PublicSearchPlan):
                web_plan = self._public_web_plan(question, conversation_id, user_id)
            complexity = self.router.classify_complexity(question)
            chain = "L2" if complexity == "medium" else "L1"
            if web_plan.required and not web_plan.query and config.WEB_SEARCH_MODE == "tool":
                self._record_web_step(web_plan, chain, "SKIPPED", reason=web_plan.reason)
                yield from self._web_message_stream(question, _WEB_CLARIFY, conversation_id, user_id, chain)
                return
            docs, sufficiency, used_web, enable_search = self._prepare_retrieval(
                question, full_context, chain, web_plan=web_plan,
            )
            if config.WEB_SEARCH_MODE == "tool" and web_plan.required and not used_web:
                yield from self._web_message_stream(question, _WEB_UNCONFIRMED, conversation_id, user_id, chain, sufficiency)
                return

            if self._refuse_without_evidence(docs, enable_search):
                yield json.dumps({"type": "start", "content": ""}, ensure_ascii=False)
                yield json.dumps({"type": "token", "content": _NO_EVIDENCE_ANSWER}, ensure_ascii=False)
                self._refusal_result(question, conversation_id, user_id, sufficiency, chain)
                yield json.dumps({"type": "end", "content": _NO_EVIDENCE_ANSWER}, ensure_ascii=False)
                yield json.dumps({"type": "sources", "sources": [],
                                  "task_type": "knowledge_qa"}, ensure_ascii=False)
                return

            # 引用、提示和最终答案都基于真正传入模型的同一组文档。
            sources = self._build_sources(docs)
            notice = self._answer_notice(question, docs, sufficiency, used_web)
            if notice:
                yield json.dumps({"type": "token", "content": notice}, ensure_ascii=False)

            _g0 = time.time()
            answer_parts = []
            final_event = None
            stream = self.llm_service.get_answer_stream(
                question=question,
                context_docs=docs,
                conversation_context=full_context,
                enable_search=enable_search,
                **self._grounded_options(docs, web_plan),
            )
            try:
                for chunk in stream:
                    event = json.loads(chunk)
                    if not isinstance(event, dict):
                        raise ValueError("Invalid LLM stream event")
                    event_type = event.get("type")
                    if event_type == "error":
                        # 错误事件不是成功答案，不能写空/部分回答到长期记忆。
                        yield chunk
                        return
                    if event_type == "end":
                        if final_event is not None:
                            raise ValueError("Duplicate LLM stream end event")
                        final_event = event
                        continue
                    if final_event is not None:
                        raise ValueError("Unexpected LLM stream event after end")
                    piece = self._stream_piece(chunk)
                    if piece:
                        answer_parts.append(piece)
                    yield chunk
            finally:
                # 消费端提前关闭生成器时，释放底层模型迭代器；不进入成功收尾。
                close = getattr(stream, "close", None)
                if close is not None:
                    close()

            if final_event is None:
                raise ValueError("LLM stream ended without completion")
            model_answer = final_event.get("content")
            if not isinstance(model_answer, str):
                model_answer = "".join(answer_parts)
            if not model_answer.strip():
                raise ValueError("LLM stream returned an empty answer")
            answer = notice + model_answer
            gen_ms = (time.time() - _g0) * 1000

            # Java/前端以 end.content 为准，前置提示也必须在最终正文中。
            # 成功收尾仅一次；在发出 end 前完成评估和记忆写入，避免断开后重复或遗漏。
            evaluate_answer(question, answer, sources, chain=chain, gen_ms=gen_ms)
            trigger_faithfulness_judge(question, answer, docs, chain=chain)
            self._save_to_memory(conversation_id, question, answer, user_id)
            self._maybe_remember(user_id, question, conversation_id)

            final_event["content"] = answer
            yield json.dumps(final_event, ensure_ascii=False)
            yield json.dumps({
                "type": "sources",
                "sources": sources,
                "task_type": "knowledge_qa"
            }, ensure_ascii=False)

        except Exception as e:
            logger.error(f"[KnowledgeQAAgent] Stream QA failed: {e}", exc_info=True)
            yield json.dumps({
                "type": "error",
                "content": "处理问题时遇到错误，请稍后再试。"
            }, ensure_ascii=False)

    def register_callback(self, event_type: str, callback):
        """注册事件回调"""
        self.event_bus.subscribe(event_type, callback)

    def unregister_callback(self, event_type: str, callback):
        """取消事件回调"""
        self.event_bus.unsubscribe(event_type, callback)
