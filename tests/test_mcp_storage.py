"""MCPStorage 存储后端测试。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from skillify.io.mcp_storage import MCPStorage, _extract_data
from skillify.io.storage import StorageBackend, StorageType, create_storage

# ── Fixtures ─────────────────────────────────────────────────────────


@pytest.fixture
def mock_mcp():
    """模拟 MCP 客户端，记录所有 call_tool 调用。"""
    client = AsyncMock()
    # 默认返回 dict（模拟简单实现）
    client.call_tool.return_value = {"id": "rem_001", "title": "开会"}
    return client


@pytest.fixture
def storage(mock_mcp):
    return MCPStorage(skill_name="reminder", mcp_client=mock_mcp)


# ── _extract_data 单元测试 ──────────────────────────────────────────


class TestExtractData:
    """MCP 返回值解析。"""

    def test_extract_none(self):
        assert _extract_data(None) is None

    def test_extract_dict(self):
        assert _extract_data({"id": "1", "title": "test"}) == {"id": "1", "title": "test"}

    def test_extract_list(self):
        data = [{"id": "1"}, {"id": "2"}]
        assert _extract_data(data) == data

    def test_extract_call_tool_result_with_text(self):
        """CallToolResult 对象，content 为 TextContent 列表。"""
        text_content = SimpleNamespace(text='{"id": "1", "title": "解析测试"}')
        result = SimpleNamespace(content=[text_content])
        assert _extract_data(result) == {"id": "1", "title": "解析测试"}

    def test_extract_call_tool_result_plain_text(self):
        """CallToolResult 对象，content 为纯文本（非 JSON）。"""
        text_content = SimpleNamespace(text="操作成功")
        result = SimpleNamespace(content=[text_content])
        assert _extract_data(result) == "操作成功"

    def test_extract_call_tool_result_empty_content(self):
        """CallToolResult 对象，content 为空列表。"""
        result = SimpleNamespace(content=[])
        assert _extract_data(result) == []


# ── CRUD 操作测试 ──────────────────────────────────────────────────


class TestMCPCreate:
    """create 操作。"""

    @pytest.mark.asyncio
    async def test_create_calls_correct_tool(self, storage, mock_mcp):
        """create 调用 skill_storage_create，传递 skill_name 和 item。"""
        await storage.create({"title": "开会", "time": "10:00"})

        mock_mcp.call_tool.assert_called_once_with(
            "skill_storage_create",
            {"skill_name": "reminder", "item": {"title": "开会", "time": "10:00"}},
        )

    @pytest.mark.asyncio
    async def test_create_returns_item_with_id(self, storage, mock_mcp):
        """create 返回边侧生成的含 id 的记录。"""
        mock_mcp.call_tool.return_value = {"id": "rem_042", "title": "开会", "time": "10:00"}

        result = await storage.create({"title": "开会", "time": "10:00"})

        assert result == {"id": "rem_042", "title": "开会", "time": "10:00"}


class TestMCPQuery:
    """query 操作。"""

    @pytest.mark.asyncio
    async def test_query_without_filters(self, storage, mock_mcp):
        """不带过滤条件查询全部。"""
        await storage.query()

        mock_mcp.call_tool.assert_called_once_with(
            "skill_storage_query",
            {"skill_name": "reminder", "filters": None},
        )

    @pytest.mark.asyncio
    async def test_query_with_filters(self, storage, mock_mcp):
        """带过滤条件查询。"""
        await storage.query({"status": "enabled"})

        mock_mcp.call_tool.assert_called_once_with(
            "skill_storage_query",
            {"skill_name": "reminder", "filters": {"status": "enabled"}},
        )

    @pytest.mark.asyncio
    async def test_query_returns_list(self, storage, mock_mcp):
        """query 返回记录列表。"""
        mock_mcp.call_tool.return_value = [
            {"id": "rem_001", "title": "A"},
            {"id": "rem_002", "title": "B"},
        ]

        result = await storage.query()

        assert len(result) == 2
        assert result[0]["title"] == "A"


class TestMCPGet:
    """get 操作。"""

    @pytest.mark.asyncio
    async def test_get_calls_correct_tool(self, storage, mock_mcp):
        """get 调用 skill_storage_get。"""
        await storage.get("rem_001")

        mock_mcp.call_tool.assert_called_once_with(
            "skill_storage_get",
            {"item_id": "rem_001"},
        )

    @pytest.mark.asyncio
    async def test_get_existing_item(self, storage, mock_mcp):
        """获取存在的记录。"""
        mock_mcp.call_tool.return_value = {"id": "rem_001", "title": "开会"}

        result = await storage.get("rem_001")

        assert result == {"id": "rem_001", "title": "开会"}

    @pytest.mark.asyncio
    async def test_get_not_found(self, storage, mock_mcp):
        """获取不存在的记录返回 None。"""
        mock_mcp.call_tool.return_value = None

        result = await storage.get("nonexistent")

        assert result is None


class TestMCPUpdate:
    """update 操作。"""

    @pytest.mark.asyncio
    async def test_update_calls_correct_tool(self, storage, mock_mcp):
        """update 调用 skill_storage_update。"""
        await storage.update("rem_001", {"status": "done"})

        mock_mcp.call_tool.assert_called_once_with(
            "skill_storage_update",
            {"item_id": "rem_001", "updates": {"status": "done"}},
        )

    @pytest.mark.asyncio
    async def test_update_existing_item(self, storage, mock_mcp):
        """更新存在的记录。"""
        mock_mcp.call_tool.return_value = {
            "id": "rem_001",
            "title": "开会",
            "status": "done",
        }

        result = await storage.update("rem_001", {"status": "done"})

        assert result["status"] == "done"

    @pytest.mark.asyncio
    async def test_update_not_found(self, storage, mock_mcp):
        """更新不存在的记录返回 None。"""
        mock_mcp.call_tool.return_value = None

        result = await storage.update("nonexistent", {"status": "done"})

        assert result is None


class TestMCPDelete:
    """delete 操作。"""

    @pytest.mark.asyncio
    async def test_delete_calls_correct_tool(self, storage, mock_mcp):
        """delete 调用 skill_storage_delete。"""
        await storage.delete("rem_001")

        mock_mcp.call_tool.assert_called_once_with(
            "skill_storage_delete",
            {"item_id": "rem_001"},
        )

    @pytest.mark.asyncio
    async def test_delete_existing_item(self, storage, mock_mcp):
        """删除存在的记录，返回被删除的记录。"""
        mock_mcp.call_tool.return_value = {"id": "rem_001", "title": "开会"}

        result = await storage.delete("rem_001")

        assert result == {"id": "rem_001", "title": "开会"}

    @pytest.mark.asyncio
    async def test_delete_not_found(self, storage, mock_mcp):
        """删除不存在的记录返回 None。"""
        mock_mcp.call_tool.return_value = None

        result = await storage.delete("nonexistent")

        assert result is None


# ── 异常处理测试 ──────────────────────────────────────────────────


class TestMCPError:
    """MCP 调用失败时容错降级（返回 None）。"""

    @pytest.mark.asyncio
    async def test_create_returns_none_on_error(self, storage, mock_mcp):
        """MCP 调用失败时 create 返回 None。"""
        mock_mcp.call_tool.side_effect = RuntimeError("边侧连接断开")

        result = await storage.create({"title": "测试"})
        assert result is None

    @pytest.mark.asyncio
    async def test_query_returns_none_on_connection_error(self, storage, mock_mcp):
        """MCP 连接超时时 query 返回 None。"""
        mock_mcp.call_tool.side_effect = ConnectionError("timeout")

        result = await storage.query()
        assert result is None

    @pytest.mark.asyncio
    async def test_get_returns_none_on_error(self, storage, mock_mcp):
        """MCP 异常时 get 返回 None。"""
        mock_mcp.call_tool.side_effect = OSError("网络不可达")

        result = await storage.get("item_001")
        assert result is None

    @pytest.mark.asyncio
    async def test_update_returns_none_on_error(self, storage, mock_mcp):
        """MCP 异常时 update 返回 None。"""
        mock_mcp.call_tool.side_effect = TimeoutError("请求超时")

        result = await storage.update("item_001", {"status": "done"})
        assert result is None

    @pytest.mark.asyncio
    async def test_delete_returns_none_on_error(self, storage, mock_mcp):
        """MCP 异常时 delete 返回 None。"""
        mock_mcp.call_tool.side_effect = ConnectionError("连接重置")

        result = await storage.delete("item_001")
        assert result is None


# ── 工厂集成测试 ──────────────────────────────────────────────────


class TestMCPStorageFactory:
    """create_storage 工厂函数 MCP 分支。"""

    def test_create_mcp_storage_via_factory(self, mock_mcp):
        """通过 create_storage(StorageType.MCP) 创建 MCPStorage。"""
        storage = create_storage(
            StorageType.MCP, prefix="reminder", mcp_client=mock_mcp
        )
        assert isinstance(storage, MCPStorage)
        assert isinstance(storage, StorageBackend)

    def test_create_mcp_without_client_raises(self):
        """不提供 mcp_client 时抛出 ValueError。"""
        with pytest.raises(ValueError, match="mcp_client"):
            create_storage(StorageType.MCP, prefix="reminder")

    def test_mcp_storage_is_skill_backend(self, mock_mcp):
        """MCPStorage 是 StorageBackend 的子类。"""
        storage = MCPStorage(skill_name="test", mcp_client=mock_mcp)
        assert isinstance(storage, StorageBackend)
