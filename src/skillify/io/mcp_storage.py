"""MCP 边侧存储后端 — 通过 MCP 协议访问边侧设备存储。

MCPStorage 实现 StorageBackend 接口，将 CRUD 操作委托给边侧
暴露的 MCP 工具（skill_storage_create / query / get / update / delete）。

MCP 客户端由设备端创建并注入，MCPStorage 只使用不管理。
数据按 skill_name 分区，不同 Skill 数据互不干扰。
所有 CRUD 方法带容错：MCP 连接异常时返回 None 而非抛异常，
避免主流程因存储层故障而崩溃。

用法::

    from skillify.io.mcp_storage import MCPStorage

    mcp_client = get_your_mcp_client()  # 需要实现 call_tool(name, args)
    storage = MCPStorage(skill_name="reminder", mcp_client=mcp_client)

    # 正常 CRUD
    item = await storage.create({"title": "开会", "time": "10:00"})
    items = await storage.query({"status": "enabled"})
"""

from __future__ import annotations

import logging
from typing import Any

from .storage import StorageBackend

__all__ = ["MCPStorage"]

logger = logging.getLogger(__name__)


class MCPStorage(StorageBackend):
    """MCP 边侧存储后端 — 通过 MCP 协议访问边侧用户数据。

    生命周期: MCP 客户端由设备端创建并注入，MCPStorage 只使用不管理。
    数据隔离: 按 skill_name 分区，不同 Skill 数据互不干扰。
    ID 生成: 由边侧生成，skillify 不干预。
    容错: MCP 连接异常时返回 None，上层 SkillResult 会返回友好提示。

    Args:
        skill_name: Skill 名称，用于数据分区
        mcp_client: MCP 客户端实例，需实现 ``call_tool(name, args) -> Any``
    """

    def __init__(self, skill_name: str, mcp_client: Any) -> None:
        self._skill_name = skill_name
        self._mcp = mcp_client

    async def create(self, item: dict) -> dict | None:
        """创建记录，边侧生成 ID。

        Args:
            item: 记录数据（不含 id，由边侧生成）

        Returns:
            包含 id 的完整记录，MCP 异常时返回 None
        """
        try:
            result = await self._mcp.call_tool(
                "skill_storage_create",
                {"skill_name": self._skill_name, "item": item},
            )
            return _extract_data(result)
        except (ConnectionError, TimeoutError, OSError) as e:
            logger.warning(f"[MCP] create 连接失败 ({self._skill_name}): {e}")
            return None
        except Exception as e:
            logger.warning(f"[MCP] create 异常 ({self._skill_name}): {e}")
            return None

    def create_sync(self, item: dict) -> dict | None:
        """同步创建（MCP 不支持同步，回退到 async 包装）。"""
        import asyncio

        return asyncio.get_event_loop().run_until_complete(self.create(item))

    async def query(self, filters: dict | None = None) -> list[dict] | None:
        """查询记录，按 filters 过滤。

        Args:
            filters: 过滤条件字典，精确匹配。为 None 时返回全部。

        Returns:
            匹配的记录列表，MCP 异常时返回 None
        """
        try:
            result = await self._mcp.call_tool(
                "skill_storage_query",
                {"skill_name": self._skill_name, "filters": filters},
            )
            return _extract_data(result)
        except (ConnectionError, TimeoutError, OSError) as e:
            logger.warning(f"[MCP] query 连接失败 ({self._skill_name}): {e}")
            return None
        except Exception as e:
            logger.warning(f"[MCP] query 异常 ({self._skill_name}): {e}")
            return None

    async def get(self, item_id: str) -> dict | None:
        """按 ID 获取单条记录。

        Args:
            item_id: 记录 ID

        Returns:
            记录字典，不存在或 MCP 异常时返回 None
        """
        try:
            result = await self._mcp.call_tool(
                "skill_storage_get",
                {"item_id": item_id},
            )
            return _extract_data(result)
        except (ConnectionError, TimeoutError, OSError) as e:
            logger.warning(f"[MCP] get 连接失败 ({self._skill_name}): {e}")
            return None
        except Exception as e:
            logger.warning(f"[MCP] get 异常 ({self._skill_name}): {e}")
            return None

    async def update(self, item_id: str, updates: dict) -> dict | None:
        """按 ID 更新记录（覆盖基类默认实现，直接调 MCP 更新更高效）。

        Args:
            item_id: 记录 ID
            updates: 要更新的字段

        Returns:
            更新后的完整记录，不存在或 MCP 异常时返回 None
        """
        try:
            result = await self._mcp.call_tool(
                "skill_storage_update",
                {"item_id": item_id, "updates": updates},
            )
            return _extract_data(result)
        except (ConnectionError, TimeoutError, OSError) as e:
            logger.warning(f"[MCP] update 连接失败 ({self._skill_name}): {e}")
            return None
        except Exception as e:
            logger.warning(f"[MCP] update 异常 ({self._skill_name}): {e}")
            return None

    async def delete(self, item_id: str) -> dict | None:
        """按 ID 删除记录。

        Args:
            item_id: 记录 ID

        Returns:
            被删除的记录，不存在或 MCP 异常时返回 None
        """
        try:
            result = await self._mcp.call_tool(
                "skill_storage_delete",
                {"item_id": item_id},
            )
            return _extract_data(result)
        except (ConnectionError, TimeoutError, OSError) as e:
            logger.warning(f"[MCP] delete 连接失败 ({self._skill_name}): {e}")
            return None
        except Exception as e:
            logger.warning(f"[MCP] delete 异常 ({self._skill_name}): {e}")
            return None


def _extract_data(result: Any) -> Any:
    """从 MCP 工具调用结果中提取实际数据。

    兼容多种 MCP SDK 返回格式：
    - ``CallToolResult`` 对象（有 ``content`` 属性，content 中包含 TextContent）
    - 直接返回的 dict / list（简易 mock 或自定义实现）
    - None
    """
    if result is None:
        return None

    # CallToolResult 对象：result.content 是列表，取第一个 TextContent 的 text
    if hasattr(result, "content"):
        content = result.content
        if isinstance(content, list) and content:
            first = content[0]
            # TextContent 对象有 text 属性
            if hasattr(first, "text"):
                import json

                text = first.text
                # 尝试 JSON 解析（MCP 工具通常返回 JSON 字符串）
                try:
                    return json.loads(text)
                except (json.JSONDecodeError, TypeError):
                    return text
        return content

    # 直接返回 dict / list（mock 或简单实现）
    if isinstance(result, (dict, list)):
        return result

    return result
