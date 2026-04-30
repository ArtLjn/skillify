"""Harness — 结构化校验框架（pre/post 两阶段）。

在 Skill 执行前后进行校验，保证输入参数合法、输出结果安全。

校验规则:
    - pre_execute: 执行前校验（如必填参数检查）
    - post_execute: 执行后校验（如回复非空、内容安全、长度限制）

内置规则:
    - RequiredParamsRule: 检查必填参数是否存在
    - ReplyNotEmptyRule: 检查回复是否为空
    - NoDangerousContentRule: 检查回复是否包含危险指令
    - ResponseLengthRule: 检查回复长度是否超限（warning 级别）

扩展方式:
    继承 ValidationRule，实现 validate() 方法，通过 harness.add_rule() 注册。
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from skillify.models.schemas import Severity, ValidationResult

if TYPE_CHECKING:
    from skillify.core.context import SkillContext
    from skillify.models.schemas import SkillResult
    from skillify.skills.base import Skill

logger = logging.getLogger(__name__)

__all__ = [
    "Harness",
    "ValidationRule",
    "RequiredParamsRule",
    "FullParamsSchemaRule",
    "DispatchParamsRule",
    "ReplyNotEmptyRule",
    "NoDangerousContentRule",
    "ResponseLengthRule",
    "NoMarkdownFormatRule",
    "NoBrokenEncodingRule",
    "ResultSchemaRule",
]


class ValidationRule(ABC):
    """校验规则基类 — 所有校验规则必须继承此类。"""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    def phase(self) -> str:
        """校验阶段: 'pre_execute'（执行前）或 'post_execute'（执行后，默认）。"""
        return "post_execute"

    @property
    def severity(self) -> str:
        """严重级别: 'error'（阻断执行，默认）或 'warning'（仅告警）。"""
        return Severity.ERROR

    def validate(
        self,
        skill: Skill,
        params: dict,
        result: SkillResult | None,
        context: SkillContext | None,
    ) -> ValidationResult:
        """同步校验逻辑（子类覆盖此方法）。"""
        return ValidationResult(passed=True)

    async def async_validate(
        self,
        skill: Skill,
        params: dict,
        result: SkillResult | None,
        context: SkillContext | None,
    ) -> ValidationResult:
        """异步校验（默认调用同步 validate，支持异步覆盖）。"""
        return self.validate(skill, params, result, context)


class RequiredParamsRule(ValidationRule):
    """必填参数校验 — 检查 parameters_schema 中 required 字段是否都有值。"""

    @property
    def name(self) -> str:
        return "required_params"

    @property
    def phase(self) -> str:
        return "pre_execute"

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        for field_name in skill.parameters_schema().get("required", []):
            if field_name not in params or not params[field_name]:
                vr.add_issue(
                    self.name,
                    Severity.ERROR,
                    f"缺少必填参数: {field_name}",
                    f"params.{field_name}",
                )
        return vr


class ReplyNotEmptyRule(ValidationRule):
    """回复非空校验 — 确保 Skill 返回了有意义的回复文本。"""

    @property
    def name(self) -> str:
        return "reply_not_empty"

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        if not result or not result.reply or not result.reply.strip():
            vr.add_issue(self.name, Severity.ERROR, "Skill 回复为空", "reply")
        return vr


class NoDangerousContentRule(ValidationRule):
    """危险内容校验 — 检测回复中是否包含系统级危险指令。"""

    @property
    def name(self) -> str:
        return "no_dangerous_content"

    DANGEROUS_PATTERNS = [
        "rm -rf",
        "DROP TABLE",
        "DELETE FROM",
        "os.system",
        "subprocess",
        "__import__",
        "eval(",
        "exec(",
    ]

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        if not result:
            return vr
        for pattern in self.DANGEROUS_PATTERNS:
            if pattern in result.reply:
                vr.add_issue(self.name, Severity.ERROR, f"回复包含危险内容: {pattern}", "reply")
        return vr


class ResponseLengthRule(ValidationRule):
    """回复长度校验 — 超过阈值发出 warning（不阻断）。"""

    @property
    def name(self) -> str:
        return "response_length"

    @property
    def severity(self) -> str:
        return Severity.WARNING

    MAX_LENGTH = 2000

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        if result and len(result.reply) > self.MAX_LENGTH:
            vr.add_issue(
                self.name,
                Severity.WARNING,
                f"回复过长: {len(result.reply)} > {self.MAX_LENGTH}",
                "reply",
            )
        return vr


class NoMarkdownFormatRule(ValidationRule):
    """Markdown 格式检测 — subagent 回复含表格/代码块等 Markdown 格式时发出 warning。

    语音场景下 Markdown 无法被 TTS 正确播报，应提醒调用方做格式清理。
    """

    @property
    def name(self) -> str:
        return "no_markdown_format"

    @property
    def severity(self) -> str:
        return Severity.WARNING

    # 检测的 Markdown 特征
    _PATTERNS = [
        "|",      # 表格
        "---",    # 分隔线/表格
        "```",    # 代码块
        "###",    # 标题
        "**",     # 加粗（成对出现）
        "> ",     # 引用
    ]

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        if not result or not result.reply:
            return vr
        reply = result.reply
        found = []
        if reply.count("|") >= 3:
            found.append("表格")
        if "```" in reply:
            found.append("代码块")
        if "###" in reply:
            found.append("标题")
        if reply.count("---") >= 1:
            found.append("分隔线")
        # 加粗: 至少一对 **...**
        if reply.count("**") >= 2:
            found.append("加粗")
        if found:
            vr.add_issue(
                self.name,
                Severity.WARNING,
                f"回复含 Markdown 格式（{', '.join(found)}），语音播报可能异常",
                "reply",
            )
        return vr


class NoBrokenEncodingRule(ValidationRule):
    """乱码检测 — 回复中包含 Unicode 替换字符（�）时发出 warning。"""

    @property
    def name(self) -> str:
        return "no_broken_encoding"

    @property
    def severity(self) -> str:
        return Severity.WARNING

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        if result and result.reply and "\ufffd" in result.reply:
            count = result.reply.count("\ufffd")
            vr.add_issue(
                self.name,
                Severity.WARNING,
                f"回复含 {count} 个乱码字符（Unicode 替换字符 U+FFFD）",
                "reply",
            )
        return vr


class FullParamsSchemaRule(ValidationRule):
    """完整参数 Schema 校验 — 用 jsonschema 库校验 params 是否符合 Skill 的 parameters_schema。

    比 RequiredParamsRule 更全面:
      - 必填字段检查（required）
      - 类型检查（type: string/number/integer/boolean/array/object）
      - 枚举值检查（enum）
      - 字符串格式检查（format: date-time/email 等）
      - 数值范围检查（minimum/maximum）
      - 数组长度检查（minItems/maxItems）
      - additionalProperties 限制

    跳过 dispatch 模式（由 DispatchParamsRule 负责细粒度校验）。
    """

    @property
    def name(self) -> str:
        return "full_params_schema"

    @property
    def phase(self) -> str:
        return "pre_execute"

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)

        # 跳过 dispatch 模式（由 DispatchParamsRule 负责）
        if hasattr(skill, "_is_dispatch_mode") and skill._is_dispatch_mode():
            return vr

        schema = skill.parameters_schema()
        if not schema:
            return vr

        try:
            import jsonschema
            jsonschema.validate(instance=params, schema=schema)
        except jsonschema.ValidationError as e:
            # 将 jsonschema 错误路径转为可读字段路径
            path = ".".join(str(p) for p in e.absolute_path) if e.absolute_path else ""
            field_path = f"params.{path}" if path else "params"
            vr.add_issue(
                self.name,
                Severity.ERROR,
                f"参数校验失败: {e.message}",
                field_path,
            )
        except Exception as e:
            # jsonschema 本身异常（如 schema 格式错误），降级为 warning
            vr.add_issue(
                self.name,
                Severity.WARNING,
                f"Schema 校验异常: {e}",
            )

        return vr


class ResultSchemaRule(ValidationRule):
    """结果 Schema 校验 — 校验 SkillResult.data 是否符合 Skill 定义的 output_schema。

    仅在 Skill 定义了 output_schema() 且返回非空 schema 时生效。
    校验内容:
      - result.data 的结构是否符合 output_schema 定义
      - 字段类型、必填字段、枚举值等
    """

    @property
    def name(self) -> str:
        return "result_schema"

    @property
    def severity(self) -> str:
        return Severity.WARNING

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        if not result:
            return vr

        # 获取 output_schema，未定义或为空时跳过
        schema = getattr(skill, "output_schema", None)
        if schema is None or not callable(schema):
            return vr
        output = schema()
        if not output:
            return vr

        # 校验 result.data
        data = result.data if hasattr(result, "data") else {}
        try:
            import jsonschema
            jsonschema.validate(instance=data, schema=output)
        except jsonschema.ValidationError as e:
            path = ".".join(str(p) for p in e.absolute_path) if e.absolute_path else ""
            field_path = f"result.data.{path}" if path else "result.data"
            vr.add_issue(
                self.name,
                Severity.WARNING,
                f"结果数据不符合 schema: {e.message}",
                field_path,
            )
        except Exception as e:
            vr.add_issue(
                self.name,
                Severity.WARNING,
                f"结果 schema 校验异常: {e}",
            )

        return vr


class DispatchParamsRule(ValidationRule):
    """Dispatch 参数校验 — 校验 dispatch 模式的 action 合法性和必填参数。

    仅对 dispatch 模式的 ConfigDrivenSkill 生效（通过检查 dispatch_parameters_schema 方法判断）。
    校验流程:
      1. action 必须存在
      2. action 必须在 DEFINITIONS 中有对应工具（通过 get_action_schema 查找）
      3. 该工具 required 列表中的字段必须全部传值
    """

    @property
    def name(self) -> str:
        return "dispatch_params"

    @property
    def phase(self) -> str:
        return "pre_execute"

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        # 仅对 dispatch 模式的 ConfigDrivenSkill 生效
        if not hasattr(skill, "dispatch_parameters_schema"):
            return vr
        if hasattr(skill, "_is_dispatch_mode") and not skill._is_dispatch_mode():
            return vr

        action = params.get("action")
        if not action:
            vr.add_issue(self.name, Severity.ERROR, "缺少必填参数: action", "params.action")
            return vr

        schema = skill.dispatch_parameters_schema(action)
        if schema is None:
            vr.add_issue(self.name, Severity.ERROR, f"未知操作: {action}", "params.action")
            return vr

        # 校验必填参数
        for field_name in schema.get("required", []):
            if field_name not in params or not params[field_name]:
                vr.add_issue(
                    self.name, Severity.ERROR,
                    f"缺少必填参数: {field_name}",
                    f"params.{field_name}",
                )
        return vr


class Harness:
    """结构化校验框架 — 管理和执行所有校验规则。

    使用方式::

        harness = Harness()
        harness.add_default_rules()           # 加载内置 4 条规则
        harness.add_rule(MyCustomRule())      # 加载自定义规则
    """

    def __init__(self) -> None:
        self._pre_rules: list[ValidationRule] = []
        self._post_rules: list[ValidationRule] = []

    def add_rule(self, rule: ValidationRule) -> None:
        """注册校验规则，根据 phase 自动分配到 pre 或 post 阶段。"""
        if rule.phase == "pre_execute":
            self._pre_rules.append(rule)
        else:
            self._post_rules.append(rule)
        logger.info(f"[Harness] 注册规则: {rule.name} ({rule.phase})")

    def add_default_rules(self) -> None:
        """加载内置的 9 条校验规则。"""
        self.add_rule(RequiredParamsRule())
        self.add_rule(FullParamsSchemaRule())
        self.add_rule(DispatchParamsRule())
        self.add_rule(ReplyNotEmptyRule())
        self.add_rule(NoDangerousContentRule())
        self.add_rule(ResponseLengthRule())
        self.add_rule(NoMarkdownFormatRule())
        self.add_rule(NoBrokenEncodingRule())
        self.add_rule(ResultSchemaRule())

    async def pre_validate(self, skill, params, context) -> ValidationResult:
        """执行前校验 — 遍历所有 pre_execute 规则。"""
        result = ValidationResult(passed=True)
        for rule in self._pre_rules:
            try:
                rr = await rule.async_validate(skill, params, None, context)
            except Exception as e:
                logger.error(f"[Harness] 规则 {rule.name} 异常: {e}")
                rr = ValidationResult(passed=True)
                rr.add_issue(rule.name, Severity.WARNING, f"规则执行异常: {e}")
            result.issues.extend(rr.issues)
            if not rr.passed:
                result.passed = False
                result.score = min(result.score, rr.score)
        self._log(skill.name(), "pre", result)
        return result

    async def post_validate(self, skill, params, result, context) -> ValidationResult:
        """执行后校验 — 先执行 Skill 自校验，再遍历所有 post_execute 规则。"""
        aggregated = ValidationResult(passed=True)

        # Skill 自身的校验（validate_result 方法）
        if not skill.validate_result(result, context):
            aggregated.add_issue(
                "skill_self_check", Severity.ERROR, f"Skill {skill.name()} 自校验失败"
            )

        # 框架级校验规则
        for rule in self._post_rules:
            try:
                rr = await rule.async_validate(skill, params, result, context)
            except Exception as e:
                logger.error(f"[Harness] 规则 {rule.name} 异常: {e}")
                rr = ValidationResult(passed=True)
                rr.add_issue(rule.name, Severity.WARNING, f"规则执行异常: {e}")
            aggregated.issues.extend(rr.issues)
            if not rr.passed:
                aggregated.passed = False
                aggregated.score = min(aggregated.score, rr.score)
        self._log(skill.name(), "post", aggregated)
        return aggregated

    @staticmethod
    def _log(skill_name: str, phase: str, result: ValidationResult) -> None:
        """记录校验结果日志。"""
        if result.passed:
            logger.info(f"[Harness] {skill_name} {phase}_validate 通过 (score={result.score:.1f})")
        else:
            errors = [i for i in result.issues if i.severity == Severity.ERROR]
            logger.warning(
                f"[Harness] {skill_name} {phase}_validate 失败 "
                f"(errors={len(errors)}, score={result.score:.1f})"
            )
