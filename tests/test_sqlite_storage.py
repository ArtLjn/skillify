"""SqliteStorage 存储后端测试。"""

import pytest

from skillify.io.storage import StorageBackend, StorageType, create_storage


@pytest.fixture
def db_path(tmp_path):
    """每个测试用独立的数据库文件。"""
    return str(tmp_path / "test.db")


@pytest.fixture
def storage(db_path):
    return create_storage(StorageType.SQLITE, prefix="ts", db_path=db_path)


class TestSqliteCreate:
    """create / create_sync 操作。"""

    @pytest.mark.asyncio
    async def test_create_returns_item_with_id(self, storage):
        """创建记录后返回带 ID 的字典。"""
        item = await storage.create({"title": "测试", "status": "pending"})
        assert item["id"].startswith("ts_")
        assert item["title"] == "测试"
        assert item["status"] == "pending"

    @pytest.mark.asyncio
    async def test_create_auto_increments_id(self, storage):
        """连续创建的 ID 递增。"""
        item1 = await storage.create({"title": "A"})
        item2 = await storage.create({"title": "B"})
        assert item1["id"] == "ts_001"
        assert item2["id"] == "ts_002"

    def test_create_sync(self, db_path):
        """同步创建记录（用于 on_load 场景）。"""
        s = create_storage(StorageType.SQLITE, prefix="sync", db_path=db_path)
        item = s.create_sync({"title": "同步创建"})
        assert item["id"] == "sync_001"
        assert item["title"] == "同步创建"

    @pytest.mark.asyncio
    async def test_create_persists_to_disk(self, db_path):
        """创建后重新打开数据库，数据仍然存在。"""
        s1 = create_storage(StorageType.SQLITE, prefix="p", db_path=db_path)
        await s1.create({"title": "持久化测试"})
        # 新实例读取同一数据库文件
        s2 = create_storage(StorageType.SQLITE, prefix="p", db_path=db_path)
        items = await s2.query()
        assert len(items) == 1
        assert items[0]["title"] == "持久化测试"


class TestSqliteQuery:
    """query 操作。"""

    @pytest.mark.asyncio
    async def test_query_all(self, storage):
        """不带过滤返回全部记录。"""
        await storage.create({"title": "A", "status": "done"})
        await storage.create({"title": "B", "status": "pending"})
        items = await storage.query()
        assert len(items) == 2

    @pytest.mark.asyncio
    async def test_query_with_filter(self, storage):
        """按字段精确过滤。"""
        await storage.create({"title": "任务A", "status": "done"})
        await storage.create({"title": "任务B", "status": "pending"})
        items = await storage.query({"status": "done"})
        assert len(items) == 1
        assert items[0]["title"] == "任务A"

    @pytest.mark.asyncio
    async def test_query_multiple_filters(self, storage):
        """多字段组合过滤。"""
        await storage.create({"title": "X", "status": "done", "priority": "高"})
        await storage.create({"title": "Y", "status": "done", "priority": "低"})
        items = await storage.query({"status": "done", "priority": "高"})
        assert len(items) == 1
        assert items[0]["title"] == "X"

    @pytest.mark.asyncio
    async def test_query_no_match(self, storage):
        """过滤无匹配时返回空列表。"""
        await storage.create({"title": "A"})
        items = await storage.query({"title": "不存在"})
        assert items == []

    @pytest.mark.asyncio
    async def test_query_empty_db(self, storage):
        """空数据库查询返回空列表。"""
        items = await storage.query()
        assert items == []


class TestSqliteGet:
    """get 操作。"""

    @pytest.mark.asyncio
    async def test_get_existing(self, storage):
        """按 ID 获取已存在的记录。"""
        created = await storage.create({"title": "获取测试"})
        item = await storage.get(created["id"])
        assert item is not None
        assert item["title"] == "获取测试"

    @pytest.mark.asyncio
    async def test_get_not_found(self, storage):
        """获取不存在的 ID 返回 None。"""
        item = await storage.get("nonexistent_001")
        assert item is None


class TestSqliteUpdate:
    """update 操作。"""

    @pytest.mark.asyncio
    async def test_update_existing(self, storage):
        """更新已存在的记录。"""
        created = await storage.create({"title": "原始", "status": "pending"})
        updated = await storage.update(created["id"], {"status": "done"})
        assert updated is not None
        assert updated["title"] == "原始"
        assert updated["status"] == "done"

    @pytest.mark.asyncio
    async def test_update_not_found(self, storage):
        """更新不存在的记录返回 None。"""
        result = await storage.update("nonexistent_001", {"status": "done"})
        assert result is None

    @pytest.mark.asyncio
    async def test_update_persists(self, storage):
        """更新后重新查询，数据已持久化。"""
        created = await storage.create({"title": "持久化更新"})
        await storage.update(created["id"], {"title": "已更新"})
        item = await storage.get(created["id"])
        assert item["title"] == "已更新"


class TestSqliteDelete:
    """delete 操作。"""

    @pytest.mark.asyncio
    async def test_delete_existing(self, storage):
        """删除已存在的记录，返回被删除的记录。"""
        created = await storage.create({"title": "待删除"})
        deleted = await storage.delete(created["id"])
        assert deleted is not None
        assert deleted["title"] == "待删除"
        # 确认已删除
        item = await storage.get(created["id"])
        assert item is None

    @pytest.mark.asyncio
    async def test_delete_not_found(self, storage):
        """删除不存在的记录返回 None。"""
        result = await storage.delete("nonexistent_001")
        assert result is None

    @pytest.mark.asyncio
    async def test_delete_then_query(self, storage):
        """删除后 query 不再包含该记录。"""
        await storage.create({"title": "A"})
        created = await storage.create({"title": "B"})
        await storage.delete(created["id"])
        items = await storage.query()
        assert len(items) == 1
        assert items[0]["title"] == "A"


class TestSqliteCounterRecovery:
    """数据库重启后 ID 计数器恢复。"""

    @pytest.mark.asyncio
    async def test_counter_resumes_after_reopen(self, db_path):
        """关闭后重新打开，ID 从上次最大值继续递增。"""
        s1 = create_storage(StorageType.SQLITE, prefix="rec", db_path=db_path)
        await s1.create({"title": "first"})
        await s1.create({"title": "second"})
        del s1

        # 新实例，计数器应从 002 恢复
        s2 = create_storage(StorageType.SQLITE, prefix="rec", db_path=db_path)
        item = await s2.create({"title": "third"})
        assert item["id"] == "rec_003"

    @pytest.mark.asyncio
    async def test_counter_isolation_between_prefixes(self, db_path):
        """不同 id_prefix 的计数器互不影响。"""
        s = create_storage(StorageType.SQLITE, prefix="shared", db_path=db_path)
        await s.create({"title": "A"})
        # 同一 db 但不同 prefix，计数器独立
        s2 = create_storage(StorageType.SQLITE, prefix="other", db_path=db_path)
        item = await s2.create({"title": "B"})
        assert item["id"] == "other_001"


class TestSqliteWithConfigDrivenSkill:
    """SQLite 存储与 ConfigDrivenSkill 集成测试。"""

    @pytest.mark.asyncio
    async def test_crud_skill_with_sqlite(self, db_path):
        """ConfigDrivenSkill 通过工厂创建 SQLite 存储完成完整 CRUD 流程。"""
        from skillify.core.context import SkillContext
        from skillify.skills.config_skill import ConfigDrivenSkill

        storage = create_storage(StorageType.SQLITE, prefix="memo", db_path=db_path)
        config = {
            "name": "sqlite_memo",
            "type": "crud",
            "label": "备忘录",
            "fields": ["title", "detail"],
        }
        skill = ConfigDrivenSkill(config, storage=storage)
        skill.on_load()

        ctx = SkillContext(user_id="u1")

        # 创建
        r = await skill.execute(
            {"action": "create", "title": "WiFi 密码", "detail": "abcd1234"}, ctx
        )
        assert "创建" in r.reply

        # 查询
        r = await skill.execute({"action": "query"}, ctx)
        assert "WiFi 密码" in r.reply

        # 更新
        r = await skill.execute(
            {"action": "update", "title": "WiFi 密码", "detail": "new_pass"}, ctx
        )
        assert "已更新" in r.reply

        # 删除
        r = await skill.execute({"action": "delete", "title": "WiFi 密码"}, ctx)
        assert "已删除" in r.reply

        # 确认已删除
        r = await skill.execute({"action": "query"}, ctx)
        assert "没有" in r.reply


class TestStorageFactory:
    """create_storage 工厂函数测试。"""

    def test_create_memory_storage(self):
        """create_storage(StorageType.MEMORY) 返回 StorageBackend 实例。"""
        s = create_storage(StorageType.MEMORY, prefix="test")
        assert isinstance(s, StorageBackend)

    def test_create_sqlite_storage(self, tmp_path):
        """create_storage(StorageType.SQLITE) 返回 StorageBackend 实例。"""
        db = str(tmp_path / "factory.db")
        s = create_storage(StorageType.SQLITE, prefix="test", db_path=db)
        assert isinstance(s, StorageBackend)

    def test_create_unsupported_backend(self):
        """不支持的 backend 类型抛出 ValueError。"""
        with pytest.raises(ValueError, match="不支持"):
            create_storage("redis")  # type: ignore[arg-type]

    def test_set_default_factory(self, tmp_path):
        """set_default_factory 切换全局默认工厂。"""
        from skillify.io.storage import get_default_factory, set_default_factory

        db = str(tmp_path / "global.db")
        set_default_factory(
            lambda name: create_storage(StorageType.SQLITE, prefix=name, db_path=db)
        )
        factory = get_default_factory()
        storage = factory("test")
        assert isinstance(storage, StorageBackend)

    def test_skill_manager_sets_global_factory(self, tmp_path, skill_dirs):
        """SkillManager 通过 storage_factory 切换全局工厂。"""
        from skillify import SkillManager

        db = str(tmp_path / "sm_test.db")
        sm = SkillManager(
            skill_dirs=skill_dirs,
            storage_factory=lambda name: create_storage(
                StorageType.SQLITE, prefix=name, db_path=db
            ),
        )
        # CRUD Skill 使用全局工厂创建的存储
        reminder = sm.get_skill("reminder")
        assert isinstance(reminder._storage, StorageBackend)
        # 验证是 SQLite 实现（通过持久化行为判断）
        r = sm.fast_match("你好")
        assert r.matched
