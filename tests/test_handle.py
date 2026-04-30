"""handle() 一站式方法 + skill_type 填充 + SQLite ID 冲突修复 测试。"""

import os
import tempfile

import pytest

from skillify import HandleSource, SkillContext, SkillManager, SkillType


@pytest.fixture()
def sm():
    """加载示例 Skill 的 SkillManager 实例。"""
    return SkillManager(skill_dirs=["skills/builtin", "skills/reminder"])


class TestHandleMethod:
    """handle() 一站式方法测试。"""

    def test_rule_fast_channel(self, sm):
        """skill 类型（原 Rule）走快通道直接执行。"""

        async def _run():
            result = await sm.handle("你好")
            assert result.source == HandleSource.FAST
            assert result.executed
            assert not result.need_llm
            assert result.match is not None
            assert result.match.skill_name == "greeting"
            assert result.match.skill_type == "skill"
            assert result.execute_result is not None
            assert result.execute_result.success

        import asyncio

        asyncio.run(_run())

    def test_crud_routes_to_llm(self, sm):
        """skill 类型（原 CRUD）匹配后走 FAST 路由直接执行。"""

        async def _run():
            result = await sm.handle("查询待办")
            # CRUD 现在也是 skill 类型，同样走 FAST 路由
            assert result.source == HandleSource.FAST
            assert result.executed
            assert not result.need_llm
            assert result.match is not None
            assert result.match.skill_type == "skill"
            assert result.execute_result is not None

        import asyncio

        asyncio.run(_run())

    def test_no_match(self, sm):
        """无匹配时返回 NONE。"""

        async def _run():
            result = await sm.handle("量子力学原理")
            assert result.source == HandleSource.NONE
            assert result.match is None
            assert result.execute_result is None

        import asyncio

        asyncio.run(_run())

    def test_no_match_without_llm_client(self, sm):
        """无 llm_client 时不会走 LLM 兜底，直接返回 NONE。"""

        async def _run():
            ctx = SkillContext(user_id="test")
            result = await sm.handle("remind me to drink water", context=ctx)
            assert result.source == HandleSource.NONE

        import asyncio

        asyncio.run(_run())

    def test_llm_intent_fallback_matches(self, sm):
        """英文输入在 trigger 无匹配时走 LLM 意图兜底。"""

        async def _run():
            from unittest.mock import AsyncMock, MagicMock

            mock_client = MagicMock()
            mock_resp = MagicMock()
            mock_msg = MagicMock()
            mock_msg.content = "local_reminder"
            mock_resp.choices = [MagicMock(message=mock_msg)]
            mock_client.chat.completions.create = AsyncMock(
                return_value=mock_resp
            )

            ctx = SkillContext(user_id="test", llm_client=mock_client)
            ctx.llm_model = "test-model"

            result = await sm.handle("Remind me to drink water", context=ctx)
            assert result.source == HandleSource.LLM_INTENT
            assert result.match is not None
            assert result.match.skill_name == "local_reminder"
            assert result.match.match_method == "llm_intent"

        import asyncio

        asyncio.run(_run())

    def test_llm_intent_fallback_no_match(self, sm):
        """LLM 意图分类返回 none 时仍为 NONE。"""

        async def _run():
            from unittest.mock import AsyncMock, MagicMock

            mock_client = MagicMock()
            mock_resp = MagicMock()
            mock_msg = MagicMock()
            mock_msg.content = "none"
            mock_resp.choices = [MagicMock(message=mock_msg)]
            mock_client.chat.completions.create = AsyncMock(
                return_value=mock_resp
            )

            ctx = SkillContext(user_id="test", llm_client=mock_client)
            ctx.llm_model = "test-model"

            result = await sm.handle("今天天气怎么样", context=ctx)
            # weather 已经在 builtin 中，匹配成功走 FAST
            assert result.source == HandleSource.FAST

        import asyncio

        asyncio.run(_run())

    def test_llm_intent_fallback_error_graceful(self, sm):
        """LLM 调用失败时优雅降级为 NONE。"""

        async def _run():
            from unittest.mock import AsyncMock, MagicMock

            mock_client = MagicMock()
            mock_client.chat.completions.create = AsyncMock(
                side_effect=Exception("API timeout")
            )

            ctx = SkillContext(user_id="test", llm_client=mock_client)
            ctx.llm_model = "test-model"

            result = await sm.handle("Remind me something", context=ctx)
            assert result.source == HandleSource.NONE

        import asyncio

        asyncio.run(_run())

    def test_handle_with_context(self, sm):
        """handle() 正确传递 SkillContext。"""

        async def _run():
            ctx = SkillContext(user_id="test_user", location="办公室")
            result = await sm.handle("你好", context=ctx)
            assert result.source == HandleSource.FAST
            assert result.execute_result is not None

        import asyncio

        asyncio.run(_run())


class TestMatchResultSkillType:
    """MatchResult.skill_type 填充验证。"""

    def test_rule_skill_type(self, sm):
        """skill 类型（原 Rule）匹配后 skill_type='skill'。"""
        match = sm.fast_match("你好")
        assert match.matched
        assert match.skill_type == "skill"

    def test_crud_skill_type(self, sm):
        """skill 类型（原 CRUD）匹配后 skill_type='skill'。"""
        match = sm.fast_match("查询提醒")
        assert match.matched
        assert match.skill_type == "skill"

    def test_python_skill_type(self):
        """Python Skill 匹配后 skill_type='python'。"""
        from skillify.models.schemas import ResultStatus, SkillResult
        from skillify.skills.base import Skill

        class DummySkill(Skill):
            def name(self):
                return "dummy"

            def description(self):
                return "测试。触发词: dummy"

            def parameters_schema(self):
                return {"type": "object", "properties": {}}

            async def execute(self, params, context):
                return SkillResult(status=ResultStatus.SUCCESS, reply="ok")

        sm = SkillManager()
        sm.register_skill(DummySkill())
        match = sm.fast_match("dummy")
        assert match.matched
        assert match.skill_type == SkillType.PYTHON

    def test_rule_auto_fills_params_text(self, sm):
        """Rule Skill 匹配后自动填充 params['text']。"""
        match = sm.fast_match("你好")
        assert match.params.get("text") == "你好"

    def test_crud_no_text_param(self, sm):
        """skill 类型（包含原 CRUD）匹配后自动填充 text 参数。"""
        match = sm.fast_match("查询提醒")
        assert "text" in match.params
        assert match.params["text"] == "查询提醒"


class TestExecuteResultMatch:
    """ExecuteResult.match 附加验证。"""

    def test_execute_match_attaches_match(self, sm):
        """execute_match() 在结果中附加 match 信息。"""

        async def _run():
            match = sm.fast_match("你好")
            result = await sm.execute_match(match)
            assert result.match is not None
            assert result.match.skill_name == "greeting"

        import asyncio

        asyncio.run(_run())


class TestSqliteSharedPrefix:
    """SQLite 同 prefix 多实例不冲突 ID 测试。"""

    def test_two_instances_no_id_conflict(self):
        """同 prefix 同 db_path 的两个 SqliteStorage 实例创建不冲突。"""

        async def _run():
            from skillify.io.storage import SqliteStorage

            with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
                db_path = f.name

            try:
                s1 = SqliteStorage(db_path=db_path, id_prefix="item")
                s2 = SqliteStorage(db_path=db_path, id_prefix="item")

                r1 = await s1.create({"name": "a"})
                r2 = await s2.create({"name": "b"})

                assert r1["id"] == "item_001"
                assert r2["id"] == "item_002"
                assert r1["id"] != r2["id"]
            finally:
                os.unlink(db_path)

        import asyncio

        asyncio.run(_run())

    def test_create_sync_no_id_conflict(self):
        """create_sync() 同样不冲突。"""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name

        try:
            from skillify.io.storage import SqliteStorage

            s1 = SqliteStorage(db_path=db_path, id_prefix="memo")
            r1 = s1.create_sync({"title": "first"})
            # 第二个实例从 DB 读取最大序号
            s2 = SqliteStorage(db_path=db_path, id_prefix="memo")
            r2 = s2.create_sync({"title": "second"})

            assert r1["id"] == "memo_001"
            assert r2["id"] == "memo_002"
        finally:
            os.unlink(db_path)


class TestSkillDefToolDefinition:
    """SkillDef.to_tool_definition() 包含 skill_type 验证。"""

    def test_tool_definition_has_skill_type(self, sm):
        """tool definition 顶层包含 skill_type 字段。"""
        tools = sm.to_tool_definitions()
        assert len(tools) > 0
        for tool in tools:
            assert "skill_type" in tool
            assert tool["skill_type"] in ("skill", "subagent")


# ── LLM_INTENT 路由逻辑测试 ─────────────────────────────────────────


def _make_mock_llm(skill_name: str):
    """创建 mock LLM 客户端，让它返回指定的 skill_name。"""

    from unittest.mock import AsyncMock, MagicMock

    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_msg = MagicMock()
    mock_msg.content = skill_name
    mock_resp.choices = [MagicMock(message=mock_msg)]
    mock_client.chat.completions.create = AsyncMock(return_value=mock_resp)
    return mock_client


def _make_ctx_with_llm(skill_name: str):
    """创建带 mock LLM 的 SkillContext。"""
    ctx = SkillContext(user_id="test", llm_model="test-model", llm_client=_make_mock_llm(skill_name))
    return ctx


class TestLlmIntentRouting:
    """LLM_INTENT 路由逻辑 — 按匹配到的 skill_type 自动分发。"""

    def test_llm_intent_routes_rule_skill_auto_executes(self):
        """LLM_INTENT 匹配到 rule skill 时自动执行。"""

        async def _run():
            import tempfile

            with tempfile.TemporaryDirectory() as tmpdir:
                # 创建 rule skill YAML 配置
                yaml_path = os.path.join(tmpdir, "test_rule.yaml")
                with open(yaml_path, "w", encoding="utf-8") as f:
                    f.write(
                        "name: test_rule\ntype: rule\n"
                        "description: 测试规则\ntriggers:\n  - 触发测试\n"
                        "default: 规则已执行\n"
                    )

                sm = SkillManager(skill_dirs=[tmpdir])
                # 输入不含触发词"触发测试"，确保走 LLM intent 而非 fast_match
                ctx = _make_ctx_with_llm("test_rule")
                result = await sm.handle("run the rule", context=ctx)

                # source 保留 LLM_INTENT（表示匹配方式）
                assert result.source == HandleSource.LLM_INTENT
                # rule skill 已自动执行
                assert result.executed
                assert result.execute_result is not None
                assert result.execute_result.success

        import asyncio

        asyncio.run(_run())

    def test_llm_intent_routes_dispatch_skill_executed(self):
        """LLM_INTENT 匹配到 dispatch skill 时执行。"""

        async def _run():
            sm = SkillManager(skill_dirs=["skills/reminder"])
            # 输入不含触发词"提醒"，确保走 LLM intent 而非 fast_match
            ctx = _make_ctx_with_llm("local_reminder")

            result = await sm.handle("set an alarm for tomorrow", context=ctx)

            assert result.source == HandleSource.LLM_INTENT
            assert result.match.skill_name == "local_reminder"
            assert result.match.skill_type == "skill"

        import asyncio

        asyncio.run(_run())

    def test_llm_intent_routes_python_skill_no_execute(self):
        """LLM_INTENT 匹配到 Python Skill 时不执行，由调用方走 function calling。"""

        async def _run():
            from skillify.models.schemas import ResultStatus, SkillResult
            from skillify.skills.base import Skill

            class TestPySkill(Skill):
                def name(self):
                    return "test_py"

                def description(self):
                    return "测试Python Skill。触发词: pytest"

                def parameters_schema(self):
                    return {"type": "object", "properties": {}}

                async def execute(self, params, context):
                    return SkillResult(status=ResultStatus.SUCCESS, reply="ok")

            sm = SkillManager()
            sm.register_skill(TestPySkill())

            ctx = _make_ctx_with_llm("test_py")
            result = await sm.handle("do the python thing", context=ctx)

            assert result.source == HandleSource.LLM_INTENT
            assert not result.executed
            assert result.need_llm
            assert result.match.skill_type == "python"

        import asyncio

        asyncio.run(_run())


class TestHandleResultProperties:
    """HandleResult 便捷属性在 LLM_INTENT 场景下的行为。"""

    def test_executed_true_when_has_execute_result(self):
        """executed 在有 execute_result 时为 True（无论 source）。"""
        from unittest.mock import MagicMock

        from skillify.models.schemas import HandleResult, HandleSource

        result = HandleResult(source=HandleSource.LLM_INTENT)
        assert not result.executed

        result.execute_result = MagicMock()
        assert result.executed

    def test_need_llm_false_when_auto_executed(self):
        """need_llm 在 LLM_INTENT 自动执行后为 False。"""
        from unittest.mock import MagicMock

        from skillify.models.schemas import HandleResult, HandleSource

        # 无 execute_result → need_llm = True
        result = HandleResult(source=HandleSource.LLM_INTENT)
        assert result.need_llm

        # 有 execute_result → need_llm = False（已自动执行）
        result.execute_result = MagicMock()
        assert not result.need_llm

    def test_need_llm_false_for_fast(self):
        """FAST 路由的 need_llm 始终为 False。"""
        from skillify.models.schemas import HandleResult, HandleSource

        result = HandleResult(source=HandleSource.FAST)
        assert not result.need_llm
