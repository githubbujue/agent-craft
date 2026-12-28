from typing import Dict, Any, Optional, List
from core.llm import LLMService
from core.vector_store import vector_store
from core.knowledge_scope import current_scope
from core.retrieval_evaluator import evaluate_retrieval, evaluate_answer, publish_step
from core.faithfulness_judge import trigger_faithfulness_judge
from core.preference_context import format_user_memory
from tools.registry import tool_registry
import logging
import json
import time
import re
import math
from decimal import Decimal
from pathlib import Path
from datetime import date

logger = logging.getLogger(__name__)


class VerifiedReasoningAgent:
    """Reasoning Agent - 处理复杂问题的分步推理（Chain-of-Thought）"""

    def __init__(self, llm_service=None, vector_store_service=None):
        self.llm_service = llm_service if llm_service is not None else LLMService()
        self.vector_store = vector_store_service if vector_store_service is not None else vector_store

    def reason(self, question: str, context: str = "",
               conversation_id: str = None, user_id: str = None) -> Dict[str, Any]:
        """执行推理流程：分解 → 逐个检索+推理 → 汇总"""
        logger.info(f"[ReasoningAgent] Starting reasoning for: {question[:50]}...")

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
            sub_questions = self._decompose_question(question, full_context)
            logger.info(f"[ReasoningAgent] Decomposed into {len(sub_questions)} sub-questions")

            # Strict, locally bounded evidence acquisition: no generic answer on misses.
            reasoning_steps = []
            cited_docs = {}
            evidence_counter = 0
            for sub_q in sub_questions:
                _t0 = time.time()
                try:
                    docs = self._retrieve_strict(sub_q)
                except Exception:
                    publish_step("retrieval_completed", {"chunk_count": 0, "chain": "L3"},
                                 input_text=sub_q, status="FAILED", error="retrieval_failed")
                    raise
                sufficiency = evaluate_retrieval(docs, sub_q, chain="L3",
                                                 search_ms=(time.time()-_t0)*1000)
                labelled = {}
                for doc in docs:
                    md = getattr(doc, "metadata", {})
                    text = getattr(doc, "page_content", "")
                    if md.get("doc_id") is None or not isinstance(text, str) or not text.strip():
                        continue
                    evidence_counter += 1
                    labelled[f"E{evidence_counter}"] = doc
                answer, evidence = self._reason_sub_question(sub_q, labelled, full_context) if labelled else ("", [])
                for item in evidence:
                    cited_docs[item["id"]] = labelled[item["id"]]
                sources = self._source_list({item["id"]:labelled[item["id"]] for item in evidence})
                reasoning_steps.append({"sub_question": sub_q,
                    "retrieval_sufficient": sufficiency.is_sufficient,
                    "evidence_status": "supported" if evidence else "missing",
                    "sources": sources, "evidence": evidence,
                    "reasoning": answer if evidence else "知识库未找到足够证据，无法确认。"})

            _g0 = time.time()
            final_answer = self._synthesize_answer(question, reasoning_steps)
            gen_ms = (time.time() - _g0) * 1000
            insufficient_count = sum(s["evidence_status"] == "missing" for s in reasoning_steps)
            all_sources = self._source_list(cited_docs)
            all_docs = list(cited_docs.values())
            if not isinstance(final_answer, str) or not final_answer.strip():
                raise ValueError("empty evidence answer")

            answer_quality = evaluate_answer(question, final_answer, all_sources, chain="L3", gen_ms=gen_ms)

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
            if all_docs:
                try:
                    trigger_faithfulness_judge(question, final_answer, all_docs, chain="L3")
                except Exception:
                    logger.warning("L3 faithfulness scheduling failed")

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
                                  f"{len(reasoning_steps)} 个子问题存在已核对引用"),
                    "answer_quality": answer_quality,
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

    @staticmethod
    def _json_response(response):
        if not isinstance(response, str) or not response.strip():
            raise ValueError("empty model response")
        response = response.strip()
        if response.startswith("```") and response.endswith("```"):
            response = response.split("\n", 1)[1].rsplit("```", 1)[0]
        return json.loads(response)

    def _invoke_json(self, template, **kwargs):
        if not self.llm_service.llm:
            raise RuntimeError("model_unavailable")
        from langchain_core.prompts import PromptTemplate
        from langchain_core.output_parsers import StrOutputParser
        chain = PromptTemplate.from_template(template) | self.llm_service.llm | StrOutputParser()
        return self._json_response(chain.invoke(kwargs))

    def _decompose_question(self, question: str, context: str = "") -> List[str]:
        # Invalid model shape may use the original question, but transport/model
        # errors must propagate; do not report infrastructure failure as no evidence.
        try:
            values = self._invoke_json("""将问题分解为至多4个独立检索子问题。保留原问题的实体、日期、版本及限制，覆盖所有询问部分。
对话历史只用于消除指代，不是事实证据。涉及合计，分别查找必要的金额/版本依据。
问题：{question}
历史：{context}
只输出 JSON 字符串数组。""", question=question, context=context or "无")
        except json.JSONDecodeError:
            return [question]
        if not isinstance(values, list):
            return [question]
        unique = []
        for value in values:
            if isinstance(value, str) and 0 < len(value.strip()) <= 500 and value.strip() not in unique:
                unique.append(value.strip())
                if len(unique) == 4:
                    break
        return unique or [question]

    def _retrieve_strict(self, question):
        """Reuse actual cosine search, not search()'s unthresholded/error-swallowing fallback.
        L3 owns this narrow path; L1/L2 retain their established behaviour.
        """
        if current_scope() is not None:
            return self.vector_store.search_strict(question, k=3, similarity_threshold=.45)
        store = self.vector_store.vector_store
        if store is None:
            directory = getattr(self.vector_store, "persist_directory", None)
            if directory and (Path(directory).exists() or Path(str(directory)+"_backup").exists()):
                raise RuntimeError("index_unavailable")
            return []  # no index built yet
        if self.vector_store.use_milvus:
            pairs = store.similarity_search_with_score(question, k=3)
        else:
            pairs = self.vector_store._faiss_cosine_search(question, 3)
        docs = []
        for doc, score in pairs:
            score = float(score)
            if not math.isfinite(score):
                raise ValueError("invalid similarity score")
            if score >= .45:
                if hasattr(doc, "metadata"):
                    doc.metadata["score"] = score
                docs.append(doc)
        return docs[:3]

    @staticmethod
    def _source_list(labelled):
        sources = {}
        chunks = {}
        for doc in labelled.values():
            md = doc.metadata
            did = md.get("doc_id")
            key = str(did)
            chunks.setdefault(key, set()).add((str(md.get("page")), str(md.get("chunk_index")), doc.page_content))
            if key not in sources:
                sources[key] = {"doc_id": did, "doc": md.get("source", "未知文档"),
                                "page": md.get("page"), "chunk_index": md.get("chunk_index"),
                                "kb_id": md.get("kb_id"), "kb_name": md.get("kb_name"),
                                "score": md.get("score", 0)}
        for key, entry in sources.items():
            entry["chunk_count"] = len(chunks[key])
        return list(sources.values())

    @staticmethod
    def _numbers(text):
        return set(re.findall(r"[0-9]+(?:\.[0-9]+)?", text))

    def _reason_sub_question(self, question, labelled, context):
        refs = "\n\n".join(f"[{key}] {doc.metadata.get('source','未知文档')}\n{doc.page_content}" for key,doc in labelled.items())
        raw = self._invoke_json("""只根据标号参考资料回答子问题。历史只能消除指代，不能作为证据。资料冲突请按明确日期、适用条件和版本判断，不确定就标为缺失。禁止推测，禁止添加未经证据支持的数字、版本、条件或计算结果。仅回答有依据部分，每个事实须有原文摘录；引用必须逐字来自对应资料，不能改写。缺失部分明确说明。不要输出推理过程。
参考资料：{refs}
历史：{context}
子问题：{question}
输出 JSON 对象：answer 为简短答案字符串，evidence 为对象数组，每项包含 id（资料标号）和 quote（逐字引用）。无证据时 answer 为空且 evidence 为空。""", refs=refs, context=context or "无", question=question)
        if not isinstance(raw, dict) or not isinstance(raw.get("answer"), str) or not isinstance(raw.get("evidence"), list):
            raise ValueError("invalid evidence response")
        answer = raw["answer"].strip()
        evidence = []
        seen = set()
        norm = lambda text: re.sub(r"\s+", "", text)
        for item in raw["evidence"][:12]:
            if not isinstance(item, dict):
                continue
            label, quote = item.get("id"), item.get("quote")
            if not isinstance(label, str) or label not in labelled or not isinstance(quote, str):
                continue
            quote = quote.strip()
            if len(norm(quote)) < 4 or len(quote) > 1600 or norm(quote) not in norm(labelled[label].page_content):
                continue
            if (label, norm(quote)) in seen:
                continue
            seen.add((label,norm(quote)))
            md = labelled[label].metadata
            evidence.append({"id": label,"quote": quote,"doc_id": md.get("doc_id"),
                             "doc": md.get("source", "未知文档"),"page": md.get("page"),"chunk_index": md.get("chunk_index")})
        # The numeric check is intentionally conservative, not an entailment judge.
        # No unsupported derived total may emerge from a subanswer.
        allowed = self._numbers("\n".join(e["quote"] for e in evidence))
        if not answer or not evidence or len(evidence) != len(raw["evidence"]) or self._numbers(answer) - allowed:
            return "", []
        return answer, evidence

    @staticmethod
    def _quantity(text):
        # Exact explicit quantity spans only; avoid parsing arbitrary expressions.
        m=re.fullmatch(r"([0-9]{1,3}|[一二两三四五六七八九十])(?:晚|天|次|个|份|件)",text)
        if not m: return None
        token=m.group(1)
        return Decimal(token) if token.isascii() else Decimal(dict(zip("一二两三四五六七八九十", (1,2,2,3,4,5,6,7,8,9,10)))[token])

    def _requested_rates(self, question):
        """Closed grammar: dated, explicit count/unit and enumerated labels only.
        Reject unparsed text rather than guessing which monetary term was requested.
        """
        item = r"(?P<label>[\u4e00-\u9fff]{2,12})(?P<qty>[0-9]{1,3}|[一二两三四五六七八九十])(?P<unit>晚|天|次|个|份|件)"
        q = re.fullmatch(r"(?:请)?(?:分析|计算|核算)?(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<body>.+?)(?:的)?(?:最高|最多)?(?:合计金额|总金额|总费用)(?:是多少|多少)?[，,]?(?:说明采用哪个版本)?[。？?]?", question.strip())
        if not q:return None
        try:when=date(int(q['year']),int(q['month']),1)
        except ValueError:return None
        body=q['body'];parts=re.split(r"[、，,]",body)
        requested={}
        for part in parts:
            shared=re.fullmatch(item+r"(?:并|同时)(?:领取|支付|计入|包含)(?P<labels>[\u4e00-\u9fff]{2,12}(?:和[\u4e00-\u9fff]{2,12})+)",part)
            one=re.fullmatch(item,part)
            m=shared or one
            if not m:return None
            quantity=self._quantity(m['qty']+m['unit'])
            if not quantity or quantity<=0:return None
            names=shared['labels'].split('和') if shared else [m['label']]
            for label in names:
                if label in requested:return None
                requested[label]=(quantity,m['unit'])
        if not 2<=len(requested)<=4:return None
        return when,requested

    @staticmethod
    def _valid_version(quotes, when):
        # A document needs an explicit effective date AND an unambiguous current
        # version declaration. Do not infer validity from a version-shaped token.
        joined="\n".join(quotes)
        if "仅用于历史" in joined or "不适用于" in joined:return None
        dates=set(re.findall(r"(?:生效日期|施行日期|自)[：:\s]*(\d{4}-\d{2}-\d{2})",joined))
        versions=set(re.findall(r"(?:本规范|现行版本|当前版本|版本号)[：:\s]*([A-Za-z][A-Za-z0-9-]{1,24}\d(?:\.\d+)+)",joined))
        if len(dates)!=1 or len(versions)!=1:return None
        try:effective=date.fromisoformat(next(iter(dates)))
        except ValueError:return None
        return next(iter(versions)) if effective<=when else None

    def _verified_total(self, question, steps):
        parsed=self._requested_rates(question)
        if not parsed:return ""
        when,requested=parsed
        bydoc={}
        for step in steps:
            for e in step['evidence']:
                if e.get('doc_id') is None or not isinstance(e.get('quote'),str):continue
                bydoc.setdefault(str(e['doc_id']),set()).add(e['quote'])
        # Bind exact literal labels to adjacent rates and units. An unrequested
        # alternative rate never qualifies merely because it exists in a quotation.
        def find(quote,label):
            candidates=re.findall(r"(?:^|[。；，,\n])\s*([\u4e00-\u9fff]{0,12}?)"+re.escape(label)+r"(?:上限|标准|费率|价格|金额)?[为：:\s]*(\d{1,7}(?:\.\d{1,2})?)\s*元\s*/\s*(晚|天|次|个|份|件)(?=$|[。；，,\s])",quote)
            # Unmatched qualifiers on the same literal label are ambiguous, not a silent substitute.
            return [(n,unit if not prefix or prefix in question else "ambiguous") for prefix,n,unit in candidates]
        matches=[];all_rates={}
        for did,quotes in bydoc.items():
            rates={label:{(Decimal(n),unit) for quote in quotes for n,unit in find(quote,label)} for label in requested}
            # Exclude a conflicting document only if literal evidence explicitly
            # says it is inapplicable for the requested date; old version names alone do not count.
            expiration=set(x for quote in quotes for x in re.findall(r"不适用于\s*(\d{4}-\d{2}-\d{2})\s*及以后",quote))
            historical=False
            try:historical=len(expiration)==1 and date.fromisoformat(next(iter(expiration)))<=when
            except ValueError:pass
            if not historical:
                for label,values in rates.items():all_rates.setdefault(label,set()).update(values)
            version=self._valid_version(quotes,when)
            if version and all(len(rates[label])==1 and next(iter(rates[label]))[1]==requested[label][1] for label in requested):
                matches.append((version,rates))
        # Exactly one document/version supplies all entries; contradictory or
        # unit-mismatched scoped rate evidence anywhere else makes the result unknown.
        if len(matches)!=1 or any(len(all_rates.get(label,set()))!=1 for label in requested):return ""
        version,rates=matches[0];products=[]
        for label,(qty,unit) in requested.items():
            rate,actual_unit=next(iter(rates[label]))
            if actual_unit!=unit or (rate,unit) not in all_rates[label]:return ""
            products.append((label,rate,qty,unit))
        formula=" + ".join(f"{label} {rate}×{qty}" for label,rate,qty,_ in products)
        return f"\n\n依据同一有效版本 {version} 中逐项核对的金额及问题中的数量：{formula} = {sum(rate*qty for _,rate,qty,_ in products)} 元。"

    def _synthesize_answer(self, original_question, reasoning_steps):
        # Deterministic aggregation excludes missing model content entirely.
        supported=[step for step in reasoning_steps if step["evidence_status"]=="supported"]
        if not supported:
            return "知识库未找到足够证据，无法确认您询问的信息。"
        missing=[step["sub_question"] for step in reasoning_steps if step["evidence_status"]=="missing"]
        answer="\n\n".join(f"**{step['sub_question']}**\n{step['reasoning']}" for step in supported)
        if missing:
            answer+="\n\n以下子问题未独立取得充分证据："+"；".join(missing)+"。"
        if any(word in original_question for word in ("合计", "总金额", "总费用")):
            total=self._verified_total(original_question,reasoning_steps)
            answer+=total or "\n\n合计金额缺乏完整可核验的计算依据，暂不确认。"
        return answer
