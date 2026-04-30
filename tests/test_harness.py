"""Harness 校验框架测试。"""

import pytest

from skillify.core.harness import (
    FullParamsSchemaRule,
    Harness,
    NoDangerousContentRule,
    ReplyNotEmptyRule,
    RequiredParamsRule,
    ResponseLengthRule,
    ResultSchemaRule,
)
from skillify.models.schemas import ResultStatus, SkillResult


class MockSkill:
    """测试用 Mock Skill。"""

    def __init__(
        self,
        schema_required: list[str] | None = None,
        params_schema: dict | None = None,
        output: dict | None = None,
    ):
        self._schema_required = schema_required or []
        self._params_schema = params_schema
        self._output = output

    def name(self):
        return "mock"

    def description(self):
        return "测试 Skill"

    def parameters_schema(self):
        if self._params_schema is not None:
            return self._params_schema
        props = {"text": {"type": "string"}}
        if self._schema_required:
            props = {r: {"type": "string"} for r in self._schema_required}
        return {
            "type": "object",
            "properties": props,
            "required": self._schema_required,
        }

    def output_schema(self):
        return self._output or {}

    def triggers(self):
        return []

    def validate_result(self, result, context):
        return True

    async def execute(self, params, context):
        return SkillResult(status=ResultStatus.SUCCESS, reply="ok")


@pytest.fixture
def harness():
    h = Harness()
    h.add_default_rules()
    return h


class TestRequiredParamsRule:
    """必填参数校验。"""

    @pytest.mark.asyncio
    async def test_missing_required(self):
        """缺少必填参数时校验失败。"""
        skill = MockSkill(schema_required=["action"])
        rule = RequiredParamsRule()
        result = rule.validate(skill, {}, None, None)
        assert not result.passed
        assert any("action" in i.message for i in result.issues)

    @pytest.mark.asyncio
    async def test_all_present(self):
        """所有必填参数都有时通过。"""
        skill = MockSkill(schema_required=["action"])
        rule = RequiredParamsRule()
        result = rule.validate(skill, {"action": "query"}, None, None)
        assert result.passed

    def test_phase_is_pre(self):
        """phase 为 pre_execute。"""
        assert RequiredParamsRule().phase == "pre_execute"


class TestReplyNotEmptyRule:
    """回复非空校验。"""

    @pytest.mark.asyncio
    async def test_empty_reply(self):
        """空回复校验失败。"""
        skill = MockSkill()
        result_obj = SkillResult(status=ResultStatus.SUCCESS, reply="")
        rule = ReplyNotEmptyRule()
        result = rule.validate(skill, {}, result_obj, None)
        assert not result.passed

    @pytest.mark.asyncio
    async def test_valid_reply(self):
        """正常回复通过。"""
        skill = MockSkill()
        result_obj = SkillResult(status=ResultStatus.SUCCESS, reply="好的")
        rule = ReplyNotEmptyRule()
        result = rule.validate(skill, {}, result_obj, None)
        assert result.passed

    @pytest.mark.asyncio
    async def test_none_result(self):
        """result 为 None 时校验失败。"""
        skill = MockSkill()
        rule = ReplyNotEmptyRule()
        result = rule.validate(skill, {}, None, None)
        assert not result.passed


class TestNoDangerousContentRule:
    """危险内容校验。"""

    @pytest.mark.asyncio
    async def test_dangerous_content(self):
        """包含危险指令时校验失败。"""
        skill = MockSkill()
        result_obj = SkillResult(status=ResultStatus.SUCCESS, reply="rm -rf /")
        rule = NoDangerousContentRule()
        result = rule.validate(skill, {}, result_obj, None)
        assert not result.passed

    @pytest.mark.asyncio
    async def test_safe_content(self):
        """正常内容通过。"""
        skill = MockSkill()
        result_obj = SkillResult(status=ResultStatus.SUCCESS, reply="已为您你好")
        rule = NoDangerousContentRule()
        result = rule.validate(skill, {}, result_obj, None)
        assert result.passed


class TestResponseLengthRule:
    """回复长度校验（warning 级别）。"""

    @pytest.mark.asyncio
    async def test_long_reply_warning(self):
        """超长回复产生 warning。"""
        skill = MockSkill()
        long_reply = "x" * 3000
        result_obj = SkillResult(status=ResultStatus.SUCCESS, reply=long_reply)
        rule = ResponseLengthRule()
        result = rule.validate(skill, {}, result_obj, None)
        assert result.passed  # warning 不阻断
        assert any("warning" == i.severity for i in result.issues)

    def test_severity_is_warning(self):
        """severity 为 warning。"""
        assert ResponseLengthRule().severity == "warning"


class TestHarnessIntegration:
    """Harness 集成测试。"""

    @pytest.mark.asyncio
    async def test_pre_validate_fail(self, harness):
        """pre 校验失败时返回错误。"""
        skill = MockSkill(schema_required=["action"])
        result = await harness.pre_validate(skill, {}, None)
        assert not result.passed

    @pytest.mark.asyncio
    async def test_pre_validate_pass(self, harness):
        """pre 校验通过。"""
        skill = MockSkill()
        result = await harness.pre_validate(skill, {}, None)
        assert result.passed

    @pytest.mark.asyncio
    async def test_post_validate_pass(self, harness):
        """post 校验通过。"""
        skill = MockSkill()
        result_obj = SkillResult(status=ResultStatus.SUCCESS, reply="好的")
        result = await harness.post_validate(skill, {}, result_obj, None)
        assert result.passed


class TestFullParamsSchemaRule:
    """完整参数 Schema 校验。"""

    def test_phase_is_pre(self):
        """phase 为 pre_execute。"""
        assert FullParamsSchemaRule().phase == "pre_execute"

    def test_valid_params(self):
        """参数符合 schema 时通过。"""
        schema = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "query"]},
                "count": {"type": "integer", "minimum": 0},
            },
            "required": ["action"],
        }
        skill = MockSkill(params_schema=schema)
        rule = FullParamsSchemaRule()
        result = rule.validate(skill, {"action": "create", "count": 5}, None, None)
        assert result.passed

    def test_wrong_type(self):
        """参数类型不匹配时校验失败。"""
        schema = {
            "type": "object",
            "properties": {"count": {"type": "integer"}},
        }
        skill = MockSkill(params_schema=schema)
        rule = FullParamsSchemaRule()
        result = rule.validate(skill, {"count": "not_int"}, None, None)
        assert not result.passed
        assert any("count" in i.field_path for i in result.issues)

    def test_invalid_enum(self):
        """枚举值不合法时校验失败。"""
        schema = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "delete"]},
            },
            "required": ["action"],
        }
        skill = MockSkill(params_schema=schema)
        rule = FullParamsSchemaRule()
        result = rule.validate(skill, {"action": "fly"}, None, None)
        assert not result.passed
        assert any("enum" in i.message or "fly" in i.message for i in result.issues)

    def test_missing_required(self):
        """缺少必填字段时校验失败。"""
        schema = {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        }
        skill = MockSkill(params_schema=schema)
        rule = FullParamsSchemaRule()
        result = rule.validate(skill, {}, None, None)
        assert not result.passed

    def test_skip_dispatch_mode(self):
        """dispatch 模式跳过校验。"""
        schema = {
            "type": "object",
            "properties": {"action": {"type": "string"}},
            "required": ["action"],
        }
        skill = MockSkill(params_schema=schema)
        skill._is_dispatch_mode = lambda: True  # 模拟 dispatch 模式
        rule = FullParamsSchemaRule()
        result = rule.validate(skill, {}, None, None)
        assert result.passed

    def test_empty_params_with_no_required(self):
        """无 required 且 params 为空时通过。"""
        schema = {"type": "object", "properties": {"text": {"type": "string"}}}
        skill = MockSkill(params_schema=schema)
        rule = FullParamsSchemaRule()
        result = rule.validate(skill, {}, None, None)
        assert result.passed

    def test_number_range_violation(self):
        """数值超出范围时校验失败。"""
        schema = {
            "type": "object",
            "properties": {"priority": {"type": "integer", "minimum": 1, "maximum": 5}},
        }
        skill = MockSkill(params_schema=schema)
        rule = FullParamsSchemaRule()
        result = rule.validate(skill, {"priority": 10}, None, None)
        assert not result.passed


class TestResultSchemaRule:
    """结果 Schema 校验。"""

    def test_severity_is_warning(self):
        """severity 为 warning（不阻断）。"""
        assert ResultSchemaRule().severity == "warning"

    def test_no_output_schema_skips(self):
        """Skill 未定义 output_schema 时跳过校验。"""
        skill = MockSkill(output={})
        result_obj = SkillResult(status=ResultStatus.SUCCESS, reply="ok", data={"items": []})
        rule = ResultSchemaRule()
        result = rule.validate(skill, {}, result_obj, None)
        assert result.passed
        assert not result.issues

    def test_valid_result_data(self):
        """result.data 符合 output_schema 时通过。"""
        output = {
            "type": "object",
            "properties": {
                "items": {"type": "array"},
                "total": {"type": "integer"},
            },
            "required": ["items"],
        }
        skill = MockSkill(output=output)
        result_obj = SkillResult(
            status=ResultStatus.SUCCESS,
            reply="查询结果",
            data={"items": [{"id": 1}], "total": 1},
        )
        rule = ResultSchemaRule()
        result = rule.validate(skill, {}, result_obj, None)
        assert result.passed

    def test_invalid_result_data(self):
        """result.data 不符合 output_schema 时产生 warning。"""
        output = {
            "type": "object",
            "properties": {
                "total": {"type": "integer"},
            },
            "required": ["total"],
        }
        skill = MockSkill(output=output)
        result_obj = SkillResult(
            status=ResultStatus.SUCCESS,
            reply="查询结果",
            data={"total": "not_a_number"},
        )
        rule = ResultSchemaRule()
        result = rule.validate(skill, {}, result_obj, None)
        # warning 不阻断，但 issues 非空
        assert result.passed  # warning 级别不阻断
        assert any("total" in i.field_path or "schema" in i.message for i in result.issues)

    def test_none_result_skips(self):
        """result 为 None 时跳过校验。"""
        skill = MockSkill(output={"type": "object"})
        rule = ResultSchemaRule()
        result = rule.validate(skill, {}, None, None)
        assert result.passed
        assert not result.issues
