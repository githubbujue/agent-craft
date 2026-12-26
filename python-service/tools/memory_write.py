from typing import Dict, Any
from tools.base import Tool, ToolSchema, SchemaProperty, ToolMetadata
from core.config import config
from core.redis_client import redis_client
from core.conversation_lifecycle import canonical_id, locked_conversation
import uuid


class ConversationMemoryWriteTool(Tool):
    """对话记忆写入工具（真实存储）"""

    def __init__(self):
        input_schema = ToolSchema(
            properties={
                "conversation_id": SchemaProperty(
                    type="string",
                    description="对话ID",
                    required=True
                ),
                "user_id": SchemaProperty(type="string", description="会话所属用户ID", required=True),
                "role": SchemaProperty(
                    type="string",
                    description="角色 (user 或 assistant)",
                    required=True
                ),
                "content": SchemaProperty(
                    type="string",
                    description="消息内容",
                    required=True
                )
            },
            type="object"
        )

        output_schema = ToolSchema(
            properties={
                "success": SchemaProperty(
                    type="boolean",
                    description="是否成功",
                    required=True
                ),
                "message_id": SchemaProperty(
                    type="string",
                    description="消息ID",
                    required=True
                ),
                "conversation_id": SchemaProperty(
                    type="string",
                    description="对话ID",
                    required=True
                )
            },
            type="object"
        )

        metadata = ToolMetadata(
            timeout_ms=5000,
            max_retries=0,
            permission="user",
            description="写入对话记忆"
        )

        super().__init__(
            name="conversation_memory_write",
            description="写入对话记忆",
            input_schema=input_schema,
            output_schema=output_schema,
            metadata=metadata
        )

    def execute(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """执行对话记忆写入（真实存储到Redis）"""
        conversation_id = canonical_id(parameters.get("conversation_id"))
        user_id = canonical_id(parameters.get("user_id"))
        role = parameters.get("role")
        content = parameters.get("content")

        # 验证角色
        if role not in ["user", "assistant"]:
            raise ValueError(f"Invalid role: {role}, must be 'user' or 'assistant'")

        # 生成消息ID
        message_id = str(uuid.uuid4())

        config.logger.info(f"Writing message to conversation {conversation_id}: role={role}")

        # Keep the active-row lock across the short Redis append: either it
        # finishes before deletion (and cleanup removes it), or deletion wins
        # and this late write never touches Redis.
        with locked_conversation(conversation_id, user_id) as connection:
            if connection is None:
                return {"success": False, "message_id": "", "conversation_id": conversation_id,
                        "skipped": "conversation_inactive_or_unavailable"}
            redis_client.add_message(conversation_id, role, content)

        # 注：这里曾有"超过 10 轮清除旧摘要"的逻辑，已移除。
        # 摘要的事实源在 MySQL，缓存的失效由 Java 侧在摘要写入后主动删除；
        # Python 不再维护 conversation:{id}:summary，再删就成了操作一个没人写的 key。

        return {
            "success": True,
            "message_id": message_id,
            "conversation_id": conversation_id
        }
