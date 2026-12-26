from typing import Dict, Any, Optional, Generator
from core.llm import llm
from core.preference_context import format_user_memory
from core.retrieval_evaluator import publish_step
from tools.registry import tool_registry
import logging
import json
import time

logger = logging.getLogger(__name__)


class ChitChatAgent:
    """闲聊Agent - 专门处理日常对话和闲聊的工作流"""

    def __init__(self):
        self.chitchat_prompts = {
            "greeting": [
                "你好！很高兴见到你，有什么我可以帮助你的吗？",
                "您好！今天过得怎么样？有什么想聊的吗？",
                "Hi！有什么可以为你效劳的？",
            ],
            "thanks": [
                "不客气！能帮到你我很开心！",
                "不用谢，这是我应该做的！",
                "不客气，随时为你服务！",
            ],
            "identity": [
                "我是你的AI知识助手，可以帮你回答问题、查阅资料，也可以陪你聊聊天。你想了解什么？",
                "我是AI知识库助手，专注于知识问答，同时也可以陪你聊聊日常。",
            ],
            "weather": [
                "很抱歉，我无法实时获取天气信息。不过你可以查看天气预报APP来了解天气情况。",
            ],
            "time": [
                f"很抱歉，我无法告诉你当前时间，请查看你的设备时钟。",
            ],
            "joke": [
                "程序员最讨厌的季节是什么？是秋天！因为秋高气爽（bug少），但也会有很多落叶（bug）！",
                "你知道为什么程序员总是分不清万圣节和圣诞节吗？因为Oct 31 = Dec 25！",
                "为什么程序员喜欢黑暗模式？因为 Light attracts bugs！",
            ],
            "default": [
                "哈哈，这个话题挺有意思的！你最近有什么新鲜事想分享吗？",
                "嗯嗯，我听着呢～还有什么想聊的吗？",
                "有意思！能跟我说说更多吗？",
            ]
        }

    def chat(self, question: str, conversation_id: Optional[str] = None,
             user_id: Optional[str] = None, context: str = "",
             **kwargs) -> Dict[str, Any]:
        """
        处理闲聊

        Args:
            question: 用户问题
            conversation_id: 会话ID
            user_id: 用户ID
            context: 对话上下文
            **kwargs: 其他参数

        Returns:
            包含answer的字典
        """
        logger.info(f"[ChitChatAgent] Processing chitchat: {question[:50]}...")

        try:
            # 1. 读取会话记忆作为上下文
            conversation_history = ""
            if conversation_id and user_id and tool_registry.has_tool("conversation_memory_read"):
                _mt0 = time.time()
                try:
                    history = tool_registry.invoke_tool(
                        "conversation_memory_read",
                        {
                            "conversation_id": str(conversation_id),
                            "user_id": str(user_id),
                            "limit": 10
                        }
                    )
                    messages = history.get("messages", [])
                    publish_step("memory_read", {
                        "message_count": len(messages) if messages else 0,
                        "compressed": history.get("compressed", False),
                    }, duration_ms=(time.time() - _mt0) * 1000,
                                 status="SKIPPED" if history.get("skipped") else None)
                    if messages:
                        conversation_history = self._format_history(messages)
                        logger.info(f"[ChitChatAgent] Loaded {len(messages)} messages from memory")
                except Exception as e:
                    logger.warning(f"[ChitChatAgent] Failed to read conversation memory: {e}")

            # 1.5 用户长期偏好：闲聊也要"记得"用户说过的话。
            #     此前只有 L1/L2/L3 注入偏好，一旦问题被路由成闲聊
            #     （"我之前说过偏好吗？"很容易被判成闲聊），就会答"你没提过"，
            #     与刚写进 user_memory 的事实自相矛盾。
            conversation_history = self._with_user_memory(conversation_history, user_id)

            # 2. 生成回复（带会话上下文）
            _g0 = time.time()
            answer = self._generate_chitchat_response(question, conversation_history)
            publish_step("answer_generated", {
                "chain": "chitchat",
                "answer_length": len(answer),
            }, duration_ms=(time.time() - _g0) * 1000, input_text=question)

            # 3. 写入会话记忆
            self._save_to_memory(conversation_id, question, answer, user_id)

            return {
                "answer": answer,
                "sources": [],
                "has_sources": False,
                "task_type": "chitchat"
            }
        except Exception as e:
            logger.error(f"[ChitChatAgent] Error: {str(e)}")
            return {
                "answer": "抱歉，我现在状态不太好，稍后再聊吧。",
                "sources": [],
                "has_sources": False,
                "task_type": "chitchat",
                "error": True
            }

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

    def _with_user_memory(self, context: str, user_id: Optional[str]) -> str:
        """把用户长期偏好追加到上下文；无偏好或读取失败时原样返回。

        读侧实现见 core/preference_context（与 L1/L2/L3 共用同一份，
        置信度下限、条数与字符上限都在那里统一控制）。
        """
        memory_text = format_user_memory(user_id)
        if not memory_text:
            return context
        block = f"[用户长期偏好] {memory_text}"
        return f"{context}\n\n{block}" if context else block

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
            logger.info(f"[ChitChatAgent] Saved conversation to memory")
        except Exception as e:
            logger.warning(f"[ChitChatAgent] Failed to write conversation memory: {e}")

    def chat_stream(self, question: str, conversation_id: Optional[str] = None,
                    user_id: Optional[str] = None, context: str = "",
                    **kwargs) -> Generator[str, None, None]:
        """
        流式处理闲聊

        Args:
            question: 用户问题
            conversation_id: 会话ID
            user_id: 用户ID
            context: 对话上下文
            **kwargs: 其他参数

        Yields:
            JSON格式的事件流
        """
        logger.info(f"[ChitChatAgent] Stream chitchat: {question[:50]}...")

        full_response = ""
        try:
            # 1. 读取会话记忆作为上下文（与同步链路一致, 含留痕）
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
                except Exception as e:
                    logger.warning(f"[ChitChatAgent] Failed to read conversation memory: {e}")

            # 1.5 用户长期偏好（与同步链路一致）
            conversation_history = self._with_user_memory(conversation_history, user_id)

            # 2. 生成回复
            _g0 = time.time()
            rule_text = self._match_rule_response(question)
            if rule_text is not None:
                # 规则命中: 本来就没有生成过程, 整段一次下发（逐字回放是伪流式）
                full_response = rule_text
                yield json.dumps({"type": "token", "content": rule_text})
            else:
                # LLM 真流式: 边生成边下发, 首字延迟 = 首个 token 时间（而非整段生成时间）
                for chunk in llm.generate_stream(
                    self._build_chitchat_prompt(question, conversation_history),
                    temperature=0.7, max_tokens=300, strict=True
                ):
                    if not chunk:
                        continue
                    full_response += chunk
                    yield json.dumps({"type": "token", "content": chunk})
            if not full_response.strip():
                raise RuntimeError("Empty chitchat response")
            gen_ms = (time.time() - _g0) * 1000
            publish_step("answer_generated", {
                "chain": "chitchat",
                "answer_length": len(full_response),
            }, duration_ms=gen_ms, input_text=question)

            # 3. 写入会话记忆
            self._save_to_memory(conversation_id, question, full_response, user_id)

            yield json.dumps({
                "type": "end",
                "content": {
                    "answer": full_response,
                    "sources": [],
                    "task_type": "chitchat"
                }
            })
        except Exception as e:
            logger.warning("[ChitChatAgent] Stream failed")
            yield json.dumps({
                "type": "error",
                "content": "抱歉，回复生成失败，请稍后重试。"
            })

    def _generate_chitchat_response(self, question: str, conversation_history: str = "") -> str:
        """
        生成闲聊回复（同步链路）

        规则命中 → 秒回固定话术；否则调LLM生成自然回复。
        流式链路见 chat_stream（规则命中整段下发, 否则走 LLM 真流式）。
        """
        rule_text = self._match_rule_response(question)
        if rule_text is not None:
            return rule_text
        return self._llm_chitchat(question, conversation_history)

    def _match_rule_response(self, question: str) -> Optional[str]:
        """规则匹配: 命中即秒回, 无需调用 LLM

        只覆盖"答案与模型无关"的类别（问候/感谢/身份/时间）。
        其余场景（你知道X吗、天气、笑话、情感……）一律返回 None,
        交给 LLM 生成更自然的回复 —— 与改造前的分支语义一致。
        """
        lower_question = question.lower()

        # 问候类 — 简短直接，不需要LLM
        if any(kw in lower_question for kw in ["你好", "您好", "hello", "hi", "早上好", "下午好", "晚上好", "嗨", "嘿"]):
            return self.chitchat_prompts["greeting"][0]

        # 感谢类 — 简短直接，不需要LLM
        if any(kw in lower_question for kw in ["谢谢", "感谢", "多谢", "thanks", "thank you"]):
            return self.chitchat_prompts["thanks"][0]

        # 身份询问类 — 简短直接，不需要LLM
        if any(kw in lower_question for kw in ["你叫什么", "你是谁", "你是什么", "你的名字", "你是机器人", "你是AI"]):
            return self.chitchat_prompts["identity"][0]

        # 时间类 — 固定话术
        if any(kw in lower_question for kw in ["几点", "时间", "日期", "今天是"]):
            return self.chitchat_prompts["time"][0]

        return None

    def _build_chitchat_prompt(self, question: str, conversation_history: str = "") -> str:
        """构建闲聊 prompt —— 同步与流式链路共用, 避免两份提示词各写一遍后走样"""
        context_section = ""
        if conversation_history:
            context_section = f"""
对话历史：
{conversation_history}

请基于对话历史，理解上下文后回复用户。"""

        return f"""你是一个友好、健谈的AI助手。请用自然、亲切的方式回复用户，就像朋友之间聊天一样。
回复要简短有趣，100字以内。不要说"你可以问我知识类问题"这种话。
{context_section}

用户说：{question}"""

    def _llm_chitchat(self, question: str, conversation_history: str = "") -> str:
        """调用LLM生成自然的闲聊回复（同步, 阻塞式）"""
        try:
            response = llm.generate(self._build_chitchat_prompt(question, conversation_history),
                                    temperature=0.7, max_tokens=150)
            return response.strip()
        except:
            return self.chitchat_prompts["default"][0]
