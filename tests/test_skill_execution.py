"""SkillManager 执行和 YAML 加载测试。"""

import pytest

from skillify import ResultStatus
from skillify.core.context import SkillContext
from skillify.io.storage import StorageBackend, StorageType, create_storage
from skillify.skills.config_skill import ConfigDrivenSkill


class TestSkillLoading:
    """Skill 加载和注册。"""

    def test_load_base_skills(self, sm):
        """加载 base_skills 目录下的 Skill。"""
        names = [s.name for s in sm.list_skills()]
        assert "greeting" in names
        assert "music" in names
        assert "reminder" in names
        assert "weather" in names

    def test_load_custom_skills(self, sm):
        """加载 custom_skills 目录下的 Skill。"""
        names = [s.name for s in sm.list_skills()]
        assert "shanghai_weather" in names
        assert "bedroom_greeting" in names
        assert "reminder_gentle" in names

    def test_extends_inherits_rules(self, sm):
        """shanghai_weather 继承 weather 的规则。"""
        skill = sm.get_skill("shanghai_weather")
        assert skill is not None
        triggers = skill.triggers()
        assert "上海天气" in triggers

    def test_no_name_conflict(self, sm):
        """reminder 和 reminder_gentle 不应冲突。"""
        names = [s.name for s in sm.list_skills()]
        assert names.count("reminder") == 1
        assert "reminder_gentle" in names


class TestRuleExecution:
    """Rule 类型 Skill 执行。"""

    @pytest.mark.asyncio
    async def test_rule_match_execute(self, sm):
        """快通道匹配 + Rule 执行。"""
        match = sm.fast_match("你好")
        assert match.matched
        match.params["text"] = "你好"
        result = await sm.execute_match(match)
        assert result.result.status == ResultStatus.SUCCESS

    @pytest.mark.asyncio
    async def test_rule_no_match_default(self, sm):
        """Rule 无匹配时返回默认回复。"""
        result = await sm.execute("greeting", {"text": "一些不存在的指令"})
        assert result.result.status == ResultStatus.SUCCESS


class TestCRUDExecution:
    """CRUD 类型 Skill 执行。"""

    @pytest.mark.asyncio
    async def test_crud_create(self, sm):
        """创建一条提醒。"""
        result = await sm.execute(
            "reminder",
            {
                "action": "create",
                "content": "测试提醒",
                "time": "18:00",
            },
        )
        assert result.result.status == ResultStatus.SUCCESS
        assert "创建" in result.result.reply

    @pytest.mark.asyncio
    async def test_crud_query(self, sm):
        """查询提醒列表。"""
        # 先创建一条
        await sm.execute(
            "reminder",
            {
                "action": "create",
                "content": "查询测试",
                "time": "20:00",
            },
        )
        # 再查询
        result = await sm.execute("reminder", {"action": "query"})
        assert result.result.status == ResultStatus.SUCCESS
        assert "查询测试" in result.result.reply

    @pytest.mark.asyncio
    async def test_crud_delete_by_content(self, sm):
        """按 content 删除提醒（而非 title）。"""
        # 创建
        await sm.execute(
            "reminder",
            {
                "action": "create",
                "content": "待删除提醒",
                "time": "21:00",
            },
        )
        # 删除
        result = await sm.execute(
            "reminder",
            {
                "action": "delete",
                "content": "待删除提醒",
            },
        )
        assert result.result.status == ResultStatus.SUCCESS
        assert "已删除" in result.result.reply

    @pytest.mark.asyncio
    async def test_crud_delete_not_found(self, sm):
        """删除不存在的提醒。"""
        result = await sm.execute(
            "reminder",
            {
                "action": "delete",
                "content": "不存在的提醒",
            },
        )
        assert result.result.status == ResultStatus.FAILED

    @pytest.mark.asyncio
    async def test_crud_missing_action_fails_validation(self, sm):
        """CRUD 缺少 action 参数时校验失败。"""
        result = await sm.execute("reminder", {"content": "没有 action"})
        assert result.result.status == ResultStatus.FAILED
        assert "校验失败" in result.result.reply or "参数" in result.result.reply


class TestToolDefinitions:
    """LLM function calling 格式输出。"""

    def test_tool_definitions_format(self, sm):
        """输出标准 tool definition 格式。"""
        tools = sm.to_tool_definitions()
        assert len(tools) >= 5

        for tool in tools:
            fn = tool["function"]
            assert "name" in fn
            assert "description" in fn
            assert "parameters" in fn
            assert fn["parameters"]["type"] == "object"

    def test_crud_schema_has_action(self, sm):
        """CRUD Skill 的 schema 包含 action 字段。"""
        tools = sm.to_tool_definitions()
        reminder = next(t for t in tools if t["function"]["name"] == "reminder")
        props = reminder["function"]["parameters"]["properties"]
        assert "action" in props
        assert "content" in props
        assert "time" in props


class TestCRUDUpdate:
    """CRUD update 操作测试。"""

    @pytest.fixture
    def crud_skill(self):
        """创建独立的 CRUD Skill 实例（隔离测试）。"""
        config = {
            "name": "test_todo",
            "type": "crud",
            "label": "待办",
            "fields": ["title", "priority"],
            "prefix": "todo",
        }
        skill = ConfigDrivenSkill(config)
        skill.on_load()
        return skill

    @pytest.mark.asyncio
    async def test_update_success(self, crud_skill, skill_dirs):
        """更新一条已存在的记录。"""
        # 先创建
        await crud_skill._storage.create({"title": "买菜", "priority": "高"})
        # 更新
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await crud_skill.execute(
            {"action": "update", "title": "买菜", "priority": "低"}, ctx
        )
        assert result.status == ResultStatus.SUCCESS
        assert "已更新" in result.reply
        # 验证数据确实更新了
        items = await crud_skill._storage.query()
        item = next(i for i in items if i["title"] == "买菜")
        assert item["priority"] == "低"

    @pytest.mark.asyncio
    async def test_update_not_found(self, crud_skill, skill_dirs):
        """更新不存在的记录。"""
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await crud_skill.execute(
            {"action": "update", "title": "不存在", "priority": "高"}, ctx
        )
        assert result.status == ResultStatus.FAILED
        assert "未找到" in result.reply

    @pytest.mark.asyncio
    async def test_update_missing_match_key(self, crud_skill, skill_dirs):
        """缺少匹配键时返回错误。"""
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await crud_skill.execute({"action": "update", "priority": "高"}, ctx)
        assert result.status == ResultStatus.FAILED
        assert "请指定" in result.reply

    @pytest.mark.asyncio
    async def test_update_no_fields_to_update(self, crud_skill, skill_dirs):
        """只传匹配键、没有其他更新字段时返回错误。"""
        await crud_skill._storage.create({"title": "买菜", "priority": "高"})
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await crud_skill.execute({"action": "update", "title": "买菜"}, ctx)
        assert result.status == ResultStatus.FAILED
        assert "请提供" in result.reply


class TestQueryFilters:
    """query filters 测试。"""

    @pytest.fixture
    def crud_skill(self):
        config = {
            "name": "test_filter",
            "type": "crud",
            "label": "任务",
            "fields": ["title", "status"],
            "prefix": "task",
        }
        skill = ConfigDrivenSkill(config)
        skill.on_load()
        return skill

    @pytest.mark.asyncio
    async def test_query_with_filter(self, crud_skill, skill_dirs):
        """按字段过滤查询。"""
        await crud_skill._storage.create({"title": "任务A", "status": "done"})
        await crud_skill._storage.create({"title": "任务B", "status": "pending"})
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await crud_skill.execute({"action": "query", "status": "done"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        assert "任务A" in result.reply
        assert "任务B" not in result.reply

    @pytest.mark.asyncio
    async def test_query_without_filter_returns_all(self, crud_skill, skill_dirs):
        """不带过滤字段时返回全部记录。"""
        await crud_skill._storage.create({"title": "任务A", "status": "done"})
        await crud_skill._storage.create({"title": "任务B", "status": "pending"})
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await crud_skill.execute({"action": "query"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        assert "任务A" in result.reply
        assert "任务B" in result.reply


class TestConfigConsumption:
    """YAML config 字段消费测试。"""

    @pytest.fixture
    def gentle_skill(self):
        """带 tone=gentle + confirm_before=true 的 Skill。"""
        config = {
            "name": "gentle_reminder",
            "type": "crud",
            "label": "提醒",
            "fields": ["content", "time"],
            "prefix": "grem",
            "config": {"tone": "gentle", "confirm_before": True},
        }
        skill = ConfigDrivenSkill(config)
        skill.on_load()
        return skill

    @pytest.mark.asyncio
    async def test_gentle_tone_prefix(self, gentle_skill, skill_dirs):
        """tone=gentle 时回复带温馨提示前缀。"""
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await gentle_skill.execute(
            {"action": "create", "content": "喝水", "time": "10:00"}, ctx
        )
        assert result.status == ResultStatus.SUCCESS
        assert result.reply.startswith("温馨提示：")

    @pytest.mark.asyncio
    async def test_confirm_before_suffix(self, gentle_skill, skill_dirs):
        """confirm_before=true 时写操作追加确认提示。"""
        ctx = __import__("skillify.core.context", fromlist=["SkillContext"]).SkillContext()
        result = await gentle_skill.execute(
            {"action": "create", "content": "喝水", "time": "10:00"}, ctx
        )
        assert result.status == ResultStatus.SUCCESS
        assert "如需修改" in result.reply

    @pytest.mark.asyncio
    async def test_default_no_prefix(self, sm):
        """默认配置不带温馨提示前缀。"""
        exec_result = await sm.execute(
            "reminder",
            {
                "action": "create",
                "content": "默认测试",
                "time": "12:00",
            },
        )
        assert exec_result.result.status == ResultStatus.SUCCESS
        assert not exec_result.result.reply.startswith("温馨提示：")


class TestSchemaEnum:
    """CRUD schema enum 包含 update。"""

    def test_crud_schema_enum_has_update(self, sm):
        """CRUD Skill 的 action enum 包含 update。"""
        tools = sm.to_tool_definitions()
        reminder = next(t for t in tools if t["function"]["name"] == "reminder")
        enum_values = reminder["function"]["parameters"]["properties"]["action"]["enum"]
        assert "update" in enum_values


class TestStorageInjection:
    """StorageBackend 可注入测试。"""

    def test_inject_custom_storage(self):
        """外部注入 StorageBackend 替代默认存储。"""
        config = {
            "name": "inject_test",
            "type": "crud",
            "label": "测试",
            "fields": ["title"],
        }
        custom_storage = create_storage(StorageType.MEMORY, prefix="custom")
        skill = ConfigDrivenSkill(config, storage=custom_storage)
        assert skill._storage is custom_storage

    def test_default_storage_when_none(self):
        """不传 storage 时通过全局工厂创建默认存储。"""
        config = {
            "name": "default_test",
            "type": "crud",
            "label": "测试",
            "fields": ["title"],
        }
        skill = ConfigDrivenSkill(config)
        assert isinstance(skill._storage, StorageBackend)

    def test_from_config_passes_storage(self):
        """from_config 正确透传 storage 参数。"""
        config = {
            "name": "factory_test",
            "type": "crud",
            "label": "测试",
            "fields": ["title"],
        }
        custom_storage = create_storage(StorageType.MEMORY, prefix="factory")
        skill = ConfigDrivenSkill.from_config(config, storage=custom_storage)
        assert skill._storage is custom_storage


class TestRuleContextConsumption:
    """Rule Skill 消费 context — 模板渲染。"""

    @pytest.fixture
    def rule_skill(self):
        config = {
            "name": "test_greeting",
            "type": "rule",
            "rules": [
                {"pattern": "你好", "response": "好的，已为{user_id}你好。{location}灯已打开。"},
                {"pattern": "再见", "response": "好的，{location}灯已关闭。"},
                {"pattern": "亮度", "response": "已将回复亮度调整到 80%。"},
            ],
        }
        return ConfigDrivenSkill(config)

    @pytest.mark.asyncio
    async def test_rule_template_rendering(self, rule_skill):
        """response 中的 context 占位符被正确替换。"""
        ctx = SkillContext(user_id="小明", location="办公室")
        result = await rule_skill.execute({"text": "你好"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        assert "小明" in result.reply
        assert "办公室" in result.reply

    @pytest.mark.asyncio
    async def test_rule_empty_context_fallback(self, rule_skill):
        """空 context 时保留原始占位符，向后兼容。"""
        ctx = SkillContext()
        result = await rule_skill.execute({"text": "亮度"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        assert "80%" in result.reply

    @pytest.mark.asyncio
    async def test_rule_no_placeholders_unchanged(self, rule_skill):
        """response 无占位符时不受 context 影响。"""
        ctx = SkillContext(user_id="测试用户")
        result = await rule_skill.execute({"text": "亮度"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        assert "测试用户" not in result.reply

    @pytest.mark.asyncio
    async def test_rule_partial_context_rendering(self, rule_skill):
        """部分 context 字段有值时只替换有值的占位符。"""
        ctx = SkillContext(user_id="小红")
        result = await rule_skill.execute({"text": "你好"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        assert "小红" in result.reply


class TestCRUDContextConsumption:
    """CRUD Skill 消费 context — 用户隔离和自动注入。"""

    @pytest.fixture
    def crud_skill(self):
        config = {
            "name": "test_ctx_crud",
            "type": "crud",
            "label": "备忘",
            "fields": ["title"],
        }
        skill = ConfigDrivenSkill(config)
        skill.on_load()
        return skill

    @pytest.mark.asyncio
    async def test_crud_create_auto_user_id(self, crud_skill):
        """创建记录时自动注入 context.user_id。"""
        ctx = SkillContext(user_id="u1001")
        result = await crud_skill.execute({"action": "create", "title": "测试备忘"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        items = await crud_skill._storage.query()
        assert items[0]["user_id"] == "u1001"

    @pytest.mark.asyncio
    async def test_crud_create_with_location(self, crud_skill):
        """创建记录时 context 有 location 则追加位置信息。"""
        ctx = SkillContext(user_id="u1001", location="北京")
        result = await crud_skill.execute({"action": "create", "title": "出差备忘"}, ctx)
        assert result.status == ResultStatus.SUCCESS
        assert "北京" in result.reply

    @pytest.mark.asyncio
    async def test_crud_query_user_isolation(self, crud_skill):
        """不同 user_id 的 query 结果互相隔离。"""
        ctx_a = SkillContext(user_id="alice")
        ctx_b = SkillContext(user_id="bob")

        await crud_skill.execute({"action": "create", "title": "Alice 的任务"}, ctx_a)
        await crud_skill.execute({"action": "create", "title": "Bob 的任务"}, ctx_b)

        result_a = await crud_skill.execute({"action": "query"}, ctx_a)
        assert "Alice 的任务" in result_a.reply
        assert "Bob 的任务" not in result_a.reply

        result_b = await crud_skill.execute({"action": "query"}, ctx_b)
        assert "Bob 的任务" in result_b.reply
        assert "Alice 的任务" not in result_b.reply

    @pytest.mark.asyncio
    async def test_crud_query_empty_user_id_returns_all(self, crud_skill):
        """context.user_id 为空时不做用户过滤，返回全部数据。"""
        ctx_a = SkillContext(user_id="alice")
        ctx_empty = SkillContext()

        await crud_skill.execute({"action": "create", "title": "共享任务"}, ctx_a)

        result = await crud_skill.execute({"action": "query"}, ctx_empty)
        assert "共享任务" in result.reply
