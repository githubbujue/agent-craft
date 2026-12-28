from typing import Dict, Any
from tools.base import Tool, ToolSchema, SchemaProperty, ToolMetadata
from core.config import config
from core.redis_client import redis_client
from core.conversation_lifecycle import canonical_id, locked_conversation

# 超过该轮数只返回最近几轮原文；更早的内容由 Java 侧的对话摘要承接
TRIM_THRESHOLD = 10
KEEP_RECENT = 5


class ConversationMemoryReadTool(Tool):
    """对话记忆读取工具（含上下文压缩）"""

    def __init__(self):
        input_schema = ToolSchema(
            properties={
                "conversation_id": SchemaProperty(
                    type="string",
                    description="对话ID",
                    required=True
                ),
                "user_id": SchemaProperty(type="string", description="会话所属用户ID", required=True),
                "limit": SchemaProperty(
                    type="number",
                    description="返回消息数量限制",
                    required=False,
                    default=10
                ),
                "purpose": SchemaProperty(type="string", description="本地读取用途", required=False, default="context")
            },
            type="object"
        )

        output_schema = ToolSchema(
            properties={
                "messages": SchemaProperty(
                    type="array",
                    description="对话消息列表",
                    required=True
                ),
                "conversation_id": SchemaProperty(
                    type="string",
                    description="对话ID",
                    required=True
                ),
                "total_count": SchemaProperty(
                    type="number",
                    description="总消息数量",
                    required=True
                ),
                "compressed": SchemaProperty(
                    type="boolean",
                    description="是否已压缩",
                    required=False
                )
            },
            type="object"
        )

        metadata = ToolMetadata(
            timeout_ms=10000,  # 压缩可能需要更长时间
            max_retries=1,
            permission="user",
            description="读取对话记忆"
        )

        super().__init__(
            name="conversation_memory_read",
            description="读取对话记忆",
            input_schema=input_schema,
            output_schema=output_schema,
            metadata=metadata
        )

        # 刻意不持有 LLM：摘要生成已收敛到 Java 调用的 /api/internal/summarize，
        # 这里只负责读原文，避免出现第二个摘要生成器

    def execute(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """执行对话记忆读取（含上下文压缩）"""
        conversation_id = canonical_id(parameters.get("conversation_id"))
        user_id = canonical_id(parameters.get("user_id"))
        limit = int(parameters.get("limit", 10))

        public_query = parameters.get("purpose") == "public_query"
        with locked_conversation(conversation_id, user_id, require_nonprivate=public_query) as connection:
            if connection is None:
                return {"messages": [], "conversation_id": conversation_id, "total_count": 0,
                        "compressed": False, "skipped": "conversation_inactive_or_unavailable"}
            if parameters.get("purpose") == "public_query":
                return self._read_public_user_turns(conversation_id, limit)
            return self._read_active(conversation_id, limit)

    def _read_public_user_turns(self, conversation_id: str, limit: int) -> Dict[str, Any]:
        """Local bounded slot resolution only; preserve the normal prompt history trim."""
        limit=max(1,min(int(limit),16))
        messages=redis_client.get_messages(conversation_id,limit)
        turns=[{"role":"user","content":m["content"],"timestamp":m.get("timestamp")}
               for m in messages if isinstance(m,dict) and m.get("role")=="user"
               and isinstance(m.get("content"),str)][-8:]
        return {"messages":turns,"conversation_id":conversation_id,
                "total_count":len(messages),"compressed":False}

    def _read_active(self, conversation_id: str, limit: int) -> Dict[str, Any]:
        config.logger.info(f"Reading conversation memory for ID: {conversation_id}")

        # 获取消息总数
        total_count = redis_client.get_message_count(conversation_id)

        if total_count == 0:
            # 没有消息，返回空列表
            return {
                "messages": [],
                "conversation_id": conversation_id,
                "total_count": 0,
                "compressed": False
            }

        if total_count <= TRIM_THRESHOLD:
            # 消息不多，直接返回最近的
            messages = redis_client.get_messages(conversation_id, limit)
            return {
                "messages": messages,
                "conversation_id": conversation_id,
                "total_count": total_count,
                "compressed": False,
                "truncated": False,
            }

        # 超过阈值：只返回最近 N 轮原文，更早的内容由 Java 侧的对话摘要承接。
        # 这里不再生成摘要 —— 摘要的唯一生成器是 /api/internal/summarize，
        # 生成结果落 MySQL 后随 context 传进来。两边各生成一份会让同一批对话在
        # Prompt 里出现两段摘要。
        recent_messages = redis_client.get_messages(conversation_id, KEEP_RECENT)
        config.logger.info(
            f"Truncated conversation {conversation_id}: total {total_count}, "
            f"returning latest {KEEP_RECENT} (history summary is provided by Java)"
        )
        return {
            "messages": recent_messages,
            "conversation_id": conversation_id,
            "total_count": total_count,
            "compressed": False,
            "truncated": True,
        }
