"""SubagentSkill preprocess 快思考单元测试。

规范定义：pre_process 只针对 SUBAGENT 有效，
在进入 SUBAGENT 执行前执行，返回 continue/break。
"""

import pytest

from skillify import SkillContext
from skillify.skills.subagent_skill import SubagentSkill


class TestSubagentSkillPreprocess:
    """SubagentSkill preprocess 注入和调用测试。"""

    def test_set_preprocess_injects_function(self):
        """set_preprocess 注入 preprocess 函数。"""

        async def my_preprocess(params, context):
            return True, "拦截了"

        config = {"name": "test_sub", "type": "subagent", "tools": []}
        skill = SubagentSkill.from_config(config)
        assert skill._preprocess_fn is None

        skill.set_preprocess(my_preprocess)
        assert skill._preprocess_fn is my_preprocess

    @pytest.mark.asyncio
    async def test_preprocess_called_before_execute(self):
        """preprocess 在 execute 前被调用。"""

        async def my_preprocess(params, context):
            return True, "快回复"

        config = {"name": "test_sub", "type": "subagent", "tools": []}
        skill = SubagentSkill.from_config(config)
        skill.set_preprocess(my_preprocess)

        result = await skill.preprocess({}, SkillContext())
        assert result == (True, "快回复")

    @pytest.mark.asyncio
    async def test_preprocess_no_fn_returns_continue(self):
        """没有注入 preprocess 函数时返回 continue。"""
        config = {"name": "test_sub", "type": "subagent", "tools": []}
        skill = SubagentSkill.from_config(config)

        result = await skill.preprocess({}, SkillContext())
        assert result == (False, None)

    @pytest.mark.asyncio
    async def test_preprocess_exception_returns_continue(self):
        """preprocess 异常时返回 continue，不中断流程。"""

        async def broken_preprocess(params, context):
            raise ValueError("测试异常")

        config = {"name": "test_sub", "type": "subagent", "tools": []}
        skill = SubagentSkill.from_config(config)
        skill.set_preprocess(broken_preprocess)

        result = await skill.preprocess({}, SkillContext())
        assert result == (False, None)

    @pytest.mark.asyncio
    async def test_execute_intercepted_by_preprocess(self):
        """execute() 内部 preprocess 拦截后直接返回，不进入 LLM 循环。"""

        async def my_preprocess(params, context):
            return True, "被拦截"

        config = {"name": "test_sub", "type": "subagent", "tools": []}
        skill = SubagentSkill.from_config(config)
        skill.set_preprocess(my_preprocess)

        result = await skill.execute({"task": "测试"}, SkillContext())
        assert result.reply == "被拦截"

    @pytest.mark.asyncio
    async def test_execute_not_intercepted_when_continue(self):
        """preprocess 返回 continue 时，execute 正常进入（会因无 LLM 客户端而失败）。"""

        async def my_preprocess(params, context):
            return False, None

        config = {"name": "test_sub", "type": "subagent", "tools": []}
        skill = SubagentSkill.from_config(config)
        skill.set_preprocess(my_preprocess)

        result = await skill.execute({"task": "测试"}, SkillContext())
        assert result.status.value == "failed"
        assert "未注入 LLM 客户端" in result.reply
