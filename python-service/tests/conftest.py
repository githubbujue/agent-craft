"""pytest 配置文件"""

import pytest
import sys
import os

# 添加项目根目录到 Python 路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def tool_registry():
    """创建干净的 ToolRegistry 实例"""
    from tools.registry import ToolRegistry
    # 每次测试创建新实例，避免污染
    registry = ToolRegistry()
    registry._tools.clear()
    return registry


@pytest.fixture
def mock_tool():
    """创建模拟工具"""
    from tools.base import Tool, ToolSchema, SchemaProperty, ToolMetadata

    class MockTool(Tool):
        def __init__(self):
            input_schema = ToolSchema(
                properties={
                    "query": SchemaProperty(type="string", description="查询内容", required=True)
                }
            )
            output_schema = ToolSchema(
                properties={
                    "result": SchemaProperty(type="string", description="结果", required=True)
                }
            )
            metadata = ToolMetadata(timeout_ms=5000, max_retries=2)
            super().__init__("mock_tool", "模拟工具", input_schema, output_schema, metadata)

        def execute(self, parameters):
            return {"result": f"处理: {parameters.get('query', '')}"}

    return MockTool()


@pytest.fixture
def mock_default_library_scope(monkeypatch):
    """Legacy HTTP tests already stub the QA/parser. Stub the new database scope
    as a known shared library rather than accidentally contacting configured MySQL.
    Stage8 tests exercise the real scope logic separately.
    """
    from contextlib import contextmanager
    from core.knowledge_scope import make_scope, Library
    from api import routes, agent_routes
    def authorize(ids, actor, admin, conversation_id=None, private_context=False, mode="manual"):
        assert not ids or ids == [1]
        assert not private_context and mode == "manual"
        return make_scope(ids, actor, admin)
    monkeypatch.setattr(routes, "authorize_read", authorize)
    monkeypatch.setattr(agent_routes, "authorize_read", authorize)
    @contextmanager
    def doc_lock(doc_id, kb_id, actor, admin, *, parse_path=None):
        assert kb_id == 1
        yield None, Library(1,"Synthetic shared","SHARED",None), {"file_path":parse_path,"doc_name":"synthetic"}
    monkeypatch.setattr(routes, "locked_document", doc_lock)
