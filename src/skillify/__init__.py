"""skillify — LLM Skill 轻量级管理框架。

提供 Skill 的注册、匹配、执行、校验全生命周期管理，
并将 Skill 自动转换为 LLM function calling 的标准格式。

快速开始::

    from skillify import SkillManager
    sm = SkillManager(skill_dirs=["./skills/builtin", "./skills/reminder"])
    tools = sm.to_tool_definitions()       # 给 LLM 用
    match = sm.fast_match("你好")          # 快通道匹配
    result = await sm.execute("greeting", {"text": "你好"})  # 执行
"""

__version__ = "0.1.0"

from .core.context import SkillContext
from .manager import SkillManager
from .models.schemas import (
    ContextRequirement,
    ExecuteResult,
    FunctionCall,
    HandleResult,
    HandleSource,
    MatchConfidence,
    MatchResult,
    ResultStatus,
    Severity,
    SkillDef,
    SkillResult,
    SkillType,
    ValidationResult,
)

__all__ = [
    "SkillContext",
    "SkillManager",
    "ContextRequirement",
    "SkillDef",
    "SkillResult",
    "MatchResult",
    "MatchConfidence",
    "ExecuteResult",
    "HandleResult",
    "HandleSource",
    "ResultStatus",
    "FunctionCall",
    "ValidationResult",
    "SkillType",
    "Severity",
]
