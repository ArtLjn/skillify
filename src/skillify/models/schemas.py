"""核心数据结构 — 子系统对外契约。

定义 Skill 全生命周期中的所有数据类型：
- ResultStatus: 执行状态（成功/失败/需澄清）
- MatchConfidence: 匹配置信度（5 级）
- SkillDef: Skill 元数据（name/description/parameters）
- MatchResult: 快通道匹配结果
- SkillResult: Skill 执行结果
- ExecuteResult: 完整执行结果（含校验）
- ValidationResult: 校验结果
- FunctionCall: 标准化函数调用
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SkillType(str, Enum):
    """Skill 类型枚举。"""

    SKILL = "skill"
    SUBAGENT = "subagent"
    PYTHON = "python"


class Severity(str, Enum):
    """校验严重级别。"""

    ERROR = "error"
    WARNING = "warning"


class ResultStatus(Enum):
    """Skill 执行结果状态。"""

    SUCCESS = "success"
    FAILED = "failed"
    NEED_CLARIFY = "need_clarify"


class MatchConfidence(Enum):
    """快通道匹配置信度（从高到低 5 级）。"""

    EXACT = "exact"  # 精确匹配（name 直接命中）
    HIGH = "high"  # 高置信度（触发词命中）
    MEDIUM = "medium"  # 中置信度（预留）
    LOW = "low"  # 低置信度（预留）
    NONE = "none"  # 未匹配


@dataclass(frozen=True)
class FunctionCall:
    """标准化 function call（兼容 MCP / OpenAI tool_call）。

    Attributes:
        name: 函数/Skill 名称
        arguments: 调用参数
    """

    name: str
    arguments: dict = field(default_factory=dict, compare=False)


@dataclass
class SkillResult:
    """Skill 执行结果。

    Attributes:
        status: 执行状态
        reply: 回复文本（直接返回给用户或 LLM）
        data: 结构化数据（如查询结果列表）
        function_calls: 执行过程中产生的后续函数调用（预留）
        metadata: 扩展元数据
    """

    status: ResultStatus
    reply: str
    data: dict = field(default_factory=dict)
    function_calls: list[FunctionCall] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


@dataclass
class MatchResult:
    """快通道匹配结果。

    Attributes:
        skill_name: 匹配到的 Skill 名称（空表示未匹配）
        confidence: 匹配置信度
        params: 匹配时提取的参数（由调用方填充）
        latency_ms: 匹配耗时（毫秒）
        match_method: 匹配方式（如 "pattern"）
    """

    skill_name: str = ""
    confidence: MatchConfidence = MatchConfidence.NONE
    params: dict = field(default_factory=dict)
    latency_ms: float = 0.0
    match_method: str = ""
    skill_type: str = ""

    @property
    def matched(self) -> bool:
        """是否匹配成功。"""
        return self.skill_name != "" and self.confidence != MatchConfidence.NONE


@dataclass
class ExecuteResult:
    """完整执行结果（包装 SkillResult + 校验信息）。

    Attributes:
        skill_name: 执行的 Skill 名称
        result: Skill 执行结果
        validation: 校验结果（如果启用了 Harness）
        latency_ms: 总耗时（含校验，毫秒）
    """

    skill_name: str = ""
    result: SkillResult | None = None
    validation: ValidationResult | None = None
    latency_ms: float = 0.0
    match: MatchResult | None = None

    @property
    def success(self) -> bool:
        """执行是否成功。"""
        if not self.result:
            return False
        return self.result.status == ResultStatus.SUCCESS


@dataclass(frozen=True)
class ContextRequirement:
    """Skill 声明的 SkillContext 自定义字段需求（信息性，非约束性）。

    Attributes:
        key: 字段名（对应 SkillContext extras 的 key）
        description: 用途说明（供主 Agent 构建 prompt 时参考）
        required: 是否必须（仅文档性质，不做强制校验）
    """

    key: str
    description: str = ""
    required: bool = False


@dataclass
class SkillDef:
    """Skill 元数据定义 — 用于生成 LLM tool definition 和对外展示。

    Attributes:
        name: Skill 唯一标识（= LLM function calling 的 name）
        description: 功能描述（= LLM function calling 的 description）
        parameters: JSON Schema 格式的参数定义
        skill_type: Skill 类型（SkillType 枚举）
        source: 来源（配置文件路径或 "python"）
        version: 版本号
        body: Skill 主体内容（Markdown 格式）
        is_dispatch: 是否为 dispatch/CRUD 模式
        context_requirements: 该 Skill 需要的 SkillContext 自定义字段
    """

    name: str
    description: str
    parameters: dict
    skill_type: str = SkillType.SKILL
    source: str = ""
    version: str = "1.0"
    body: str = ""
    is_dispatch: bool = False
    context_requirements: list[ContextRequirement] = field(default_factory=list)

    def to_tool_definition(self) -> dict:
        """转为 OpenAI / Anthropic function calling 格式。

        返回格式示例::

            {
                "type": "function",
                "function": {
                    "name": "greeting",
                    "description": "快捷回复...",
                    "parameters": {"type": "object", ...}
                }
            }
        """
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
            "skill_type": self.skill_type,
        }


@dataclass
class ValidationIssue:
    """单条校验发现。

    Attributes:
        rule_name: 校验规则名称
        severity: 严重级别（Severity.ERROR 或 Severity.WARNING）
        message: 问题描述
        field_path: 问题字段路径（如 "params.title"、"reply"）
    """

    rule_name: str
    severity: Severity
    message: str
    field_path: str = ""


@dataclass
class ValidationResult:
    """结构化校验结果。

    Attributes:
        passed: 是否通过（有 error 级别问题则为 False）
        issues: 所有校验发现列表
        score: 评分（1.0 = 完美，0.0 = 有 error，0.5 = 有 warning）
    """

    passed: bool = True
    issues: list[ValidationIssue] = field(default_factory=list)
    score: float = 1.0

    def add_issue(
        self,
        rule_name: str,
        severity: Severity,
        message: str,
        field_path: str = "",
    ) -> None:
        """添加一条校验发现。

        Args:
            rule_name: 规则名称
            severity: Severity.ERROR（阻断）或 Severity.WARNING（仅告警）
            message: 问题描述
            field_path: 问题字段路径
        """
        self.issues.append(ValidationIssue(rule_name, severity, message, field_path))
        if severity == Severity.ERROR:
            self.passed = False
            self.score = min(self.score, 0.0)
        elif severity == Severity.WARNING:
            self.score = min(self.score, 0.5)


class HandleSource(str, Enum):
    """handle() 方法的路由来源。"""

    FAST = "fast"  # Rule 快通道已执行
    LLM = "llm"  # CRUD/Python，需 LLM 提取参数
    SUBAGENT = "subagent"  # Subagent 类型，需 handoff
    LLM_INTENT = "llm_intent"  # LLM 意图分类兜底匹配
    NONE = "none"  # 未匹配


@dataclass
class HandleResult:
    """handle() 一站式方法的返回结果。

    Attributes:
        source: 路由来源（FAST/LLM/NONE）
        match: 快通道匹配结果（未匹配时为 None）
        execute_result: 执行结果（仅 FAST 来源时有值）
    """

    source: HandleSource = HandleSource.NONE
    match: MatchResult | None = None
    execute_result: ExecuteResult | None = None

    @property
    def need_llm(self) -> bool:
        """是否需要 LLM 介入（CRUD/Python 类型需要 LLM 提取参数）。"""
        if self.source not in (HandleSource.LLM, HandleSource.LLM_INTENT):
            return False
        # 有 execute_result 说明已自动执行（rule skill），不需要 LLM
        if self.execute_result is not None:
            return False
        return True

    @property
    def executed(self) -> bool:
        """是否已自动执行完成（rule skill 通过 FAST 或 LLM_INTENT 路由后执行）。"""
        return self.execute_result is not None
