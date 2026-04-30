"""存储后端抽象 + 内存 / SQLite 实现。

StorageBackend 定义了 CRUD Skill 的数据存储接口，
MemoryStorage 提供进程内存储（开发/测试），
SqliteStorage 提供本地文件持久化（生产可用）。

所有存储创建通过工厂函数，消费方不直接引用具体实现类::

    from skillify.io.storage import create_storage, set_default_factory

    # 方式 1: 全局切换（推荐）
    set_default_factory(lambda name: create_storage(StorageType.SQLITE, prefix=name))
    sm = SkillManager(skill_dirs=["./skills"])  # 所有 CRUD 自动使用 SQLite

    # 方式 2: 通过 SkillManager 参数
    sm = SkillManager(
        skill_dirs=["./skills"],
        storage_factory=lambda name: create_storage(StorageType.SQLITE, prefix=name),
    )
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from abc import ABC, abstractmethod
from enum import Enum
from typing import Any, Callable

__all__ = [
    "StorageBackend",
    "MemoryStorage",
    "SqliteStorage",
    "StorageFactory",
    "StorageType",
    "create_storage",
    "get_default_factory",
    "set_default_factory",
]


class StorageType(str, Enum):
    """存储后端类型枚举。"""

    MEMORY = "memory"
    SQLITE = "sqlite"
    MCP = "mcp"


class StorageBackend(ABC):
    """存储后端抽象 — CRUD Skill 的数据存储接口。"""

    @abstractmethod
    async def create(self, item: dict) -> dict:
        """创建一条记录，自动生成 ID。"""
        ...

    @abstractmethod
    async def query(self, filters: dict | None = None) -> list[dict]:
        """查询记录，支持按字段过滤。"""
        ...

    @abstractmethod
    async def get(self, item_id: str) -> dict | None:
        """按 ID 获取单条记录。"""
        ...

    @abstractmethod
    async def delete(self, item_id: str) -> dict | None:
        """按 ID 删除记录。"""
        ...

    @abstractmethod
    def create_sync(self, item: dict) -> dict:
        """同步创建一条记录（供 on_load 等同步上下文使用）。"""
        ...

    async def update(self, item_id: str, updates: dict) -> dict | None:
        """按 ID 更新记录（默认实现: get → merge → delete → create）。"""
        existing = await self.get(item_id)
        if not existing:
            return None
        existing.update(updates)
        await self.delete(item_id)
        return await self.create(existing)


class MemoryStorage(StorageBackend):
    """内存存储 — 适用于开发/测试，数据不持久化。

    ID 格式: {prefix}_{序号}，如 rem_001、rem_002。
    """

    def __init__(self, id_prefix: str = "item") -> None:
        self._items: dict[str, dict] = {}
        self._counter = 0
        self._prefix = id_prefix

    async def create(self, item: dict) -> dict:
        """创建记录，自动生成自增 ID。"""
        self._counter += 1
        item["id"] = f"{self._prefix}_{self._counter:03d}"
        self._items[item["id"]] = dict(item)
        return dict(item)

    async def query(self, filters: dict | None = None) -> list[dict]:
        """查询所有记录，支持按字段精确过滤。"""
        results = list(self._items.values())
        if filters:
            for k, v in filters.items():
                results = [r for r in results if r.get(k) == v]
        return results

    async def get(self, item_id: str) -> dict | None:
        """按 ID 获取单条记录（返回副本）。"""
        item = self._items.get(item_id)
        return dict(item) if item else None

    async def update(self, item_id: str, updates: dict) -> dict | None:
        """原地更新记录（覆盖 MemoryStorage 的默认实现，更高效）。"""
        existing = self._items.get(item_id)
        if not existing:
            return None
        existing.update(updates)
        return dict(existing)

    async def delete(self, item_id: str) -> dict | None:
        """按 ID 删除记录，返回被删除的记录。"""
        return self._items.pop(item_id, None)

    def create_sync(self, item: dict) -> dict:
        """同步创建记录（用于 on_load 等非异步场景）。"""
        self._counter += 1
        item["id"] = f"{self._prefix}_{self._counter:03d}"
        self._items[item["id"]] = dict(item)
        return dict(item)


class SqliteStorage(StorageBackend):
    """SQLite 存储后端 — 数据持久化到本地数据库文件。

    每条记录以 JSON 格式存储在 skill_items 表中，
    接口与 MemoryStorage 完全一致，可无缝替换。

    使用内置 sqlite3 + asyncio.to_thread，无需额外依赖。
    线程安全：每次操作创建独立连接，避免多线程竞争。

    ID 格式: {prefix}_{序号}，如 rem_001、rem_002。
    """

    def __init__(
        self,
        db_path: str = "skill_data.db",
        id_prefix: str = "item",
    ) -> None:
        self._db_path = db_path
        self._prefix = id_prefix
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        """创建新的数据库连接（每次操作独立连接，线程安全）。"""
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        """初始化表结构。"""
        conn = self._get_conn()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS skill_items ("
                "  id TEXT PRIMARY KEY,"
                "  data TEXT NOT NULL"
                ")"
            )
            conn.commit()
        finally:
            conn.close()

    def _next_id(self, conn: sqlite3.Connection) -> str:
        """从 DB 实时查询当前最大序号，生成下一个 ID（避免多实例冲突）。"""
        row = conn.execute(
            "SELECT id FROM skill_items WHERE id LIKE ? ORDER BY id DESC LIMIT 1",
            (f"{self._prefix}_%",),
        ).fetchone()
        seq = 0
        if row:
            try:
                seq = int(row["id"].rsplit("_", 1)[1])
            except (ValueError, IndexError):
                seq = 0
        seq += 1
        return f"{self._prefix}_{seq:03d}"

    async def create(self, item: dict) -> dict:
        """创建记录，自动生成自增 ID，持久化到 SQLite。"""

        def _do() -> dict:
            conn = self._get_conn()
            try:
                item["id"] = self._next_id(conn)
                conn.execute(
                    "INSERT INTO skill_items (id, data) VALUES (?, ?)",
                    (item["id"], json.dumps(item, ensure_ascii=False)),
                )
                conn.commit()
            finally:
                conn.close()
            return dict(item)

        return await asyncio.to_thread(_do)

    async def query(self, filters: dict | None = None) -> list[dict]:
        """查询记录，支持按字段精确过滤。"""

        def _do() -> list[dict]:
            conn = self._get_conn()
            try:
                rows = conn.execute("SELECT data FROM skill_items").fetchall()
            finally:
                conn.close()
            results = [json.loads(r["data"]) for r in rows]
            if filters:
                for k, v in filters.items():
                    results = [r for r in results if r.get(k) == v]
            return results

        return await asyncio.to_thread(_do)

    async def get(self, item_id: str) -> dict | None:
        """按 ID 获取单条记录。"""

        def _do() -> dict | None:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT data FROM skill_items WHERE id = ?",
                    (item_id,),
                ).fetchone()
            finally:
                conn.close()
            return json.loads(row["data"]) if row else None

        return await asyncio.to_thread(_do)

    async def update(self, item_id: str, updates: dict) -> dict | None:
        """按 ID 更新记录（原地合并，不改变 ID）。"""

        def _do() -> dict | None:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT data FROM skill_items WHERE id = ?",
                    (item_id,),
                ).fetchone()
                if not row:
                    return None
                item = json.loads(row["data"])
                item.update(updates)
                conn.execute(
                    "UPDATE skill_items SET data = ? WHERE id = ?",
                    (json.dumps(item, ensure_ascii=False), item_id),
                )
                conn.commit()
                return item
            finally:
                conn.close()

        return await asyncio.to_thread(_do)

    async def delete(self, item_id: str) -> dict | None:
        """按 ID 删除记录，返回被删除的记录。"""

        def _do() -> dict | None:
            conn = self._get_conn()
            try:
                row = conn.execute(
                    "SELECT data FROM skill_items WHERE id = ?",
                    (item_id,),
                ).fetchone()
                if not row:
                    return None
                data = json.loads(row["data"])
                conn.execute(
                    "DELETE FROM skill_items WHERE id = ?",
                    (item_id,),
                )
                conn.commit()
                return data
            finally:
                conn.close()

        return await asyncio.to_thread(_do)

    def create_sync(self, item: dict) -> dict:
        """同步创建记录（用于 on_load 等非异步场景）。"""
        conn = self._get_conn()
        try:
            item["id"] = self._next_id(conn)
            conn.execute(
                "INSERT INTO skill_items (id, data) VALUES (?, ?)",
                (item["id"], json.dumps(item, ensure_ascii=False)),
            )
            conn.commit()
        finally:
            conn.close()
        return dict(item)


# ── 抽象工厂 ─────────────────────────────────────────────────────────

StorageFactory = Callable[[str], StorageBackend]
"""存储工厂类型: 接收 skill name（用作 ID 前缀），返回 StorageBackend 实例。

用法::

    from skillify.io.storage import create_storage, set_default_factory, StorageType

    set_default_factory(lambda name: create_storage(StorageType.SQLITE, prefix=name))
"""


def _default_memory_factory(name: str) -> StorageBackend:
    """默认工厂: 创建内存存储。"""
    return create_storage(StorageType.MEMORY, prefix=name)


# 全局默认工厂 — 所有 ConfigDrivenSkill 通过此工厂获取存储
_default_factory: StorageFactory = _default_memory_factory


def get_default_factory() -> StorageFactory:
    """获取当前全局默认存储工厂。"""
    return _default_factory


def set_default_factory(factory: StorageFactory) -> None:
    """设置全局默认存储工厂 — 一键切换所有 Skill 的存储方式。

    调用后，所有新创建的 ConfigDrivenSkill 都将使用新工厂。
    已创建的 Skill 实例不受影响。

    Args:
        factory: 存储工厂函数，接收 skill name 返回 StorageBackend
    """
    global _default_factory
    _default_factory = factory


def create_storage(
    backend: StorageType = StorageType.MEMORY,
    *,
    prefix: str = "item",
    db_path: str = "skill_data.db",
    mcp_client: Any | None = None,
) -> StorageBackend:
    """按类型创建存储后端。

    Args:
        backend: 存储类型（StorageType.MEMORY / StorageType.SQLITE / StorageType.MCP）
        prefix: ID 前缀（如 "reminder"、"todo"），MCP 模式作为 skill_name
        db_path: SQLite 数据库文件路径（仅 SQLITE 模式有效）
        mcp_client: MCP 客户端实例（仅 MCP 模式有效）

    Returns:
        对应的 StorageBackend 实例
    """
    if backend == StorageType.MEMORY:
        return MemoryStorage(id_prefix=prefix)
    if backend == StorageType.SQLITE:
        return SqliteStorage(db_path=db_path, id_prefix=prefix)
    if backend == StorageType.MCP:
        if mcp_client is None:
            raise ValueError("MCP 存储后端需要提供 mcp_client 参数")
        from .mcp_storage import MCPStorage

        return MCPStorage(skill_name=prefix, mcp_client=mcp_client)
    raise ValueError(f"不支持的存储类型: {backend!r}")
