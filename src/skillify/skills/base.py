"""Skill 抽象基类 — 所有 Skill 必须实现此接口。

Skill 是 skillify 的核心抽象单元，每个 Skill 代表一个可被 LLM
调用的能力（如天气查询、快捷回复、日程管理等）。

使用方式：
    继承 Skill 基类，实现 4 个抽象方法，然后通过 SkillManager 注册即可。
    SkillManager 会自动将其转换为 LLM function calling 的 tool definition。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from skillify.models.schemas import SkillType

if TYPE_CHECKING:
    from skillify.core.context import SkillContext
    from skillify.models.schemas import ContextRequirement, SkillResult

__all__ = ["Skill"]


class Skill(ABC):
    """即插即用 Skill 标准接口。

    生命周期：on_load() → execute() × N → on_unload()

    SkillManager 在注册时自动调用 on_load()，卸载时调用 on_unload()。
    """

    # ── 必须实现（4 个抽象方法）──────────────────────────────────────────

    @abstractmethod
    def name(self) -> str:
        """Skill 唯一标识，同时作为 LLM function calling 的 name。"""
        ...

    @abstractmethod
    def description(self) -> str:
        """功能描述 + 触发词。格式: '功能描述。触发词: 词1、词2'。

        description 承担两个职责：
        1. 告诉 LLM 这个 Skill 能做什么（function calling 的 description）
        2. 提供快通道 Pattern 匹配的触发词（从"触发词:"后面提取）
        """
        ...

    @abstractmethod
    def parameters_schema(self) -> dict:
        """JSON Schema 格式的参数定义。

        示例：
            {
                "type": "object",
                "properties": {
                    "location": {"type": "string", "description": "城市名"},
                    "date": {"type": "string", "description": "日期，如 2026-04-13"},
                },
                "required": ["location"],
            }
        """
        ...

    @abstractmethod
    async def execute(self, params: dict, context: "SkillContext") -> "SkillResult":
        """执行 Skill 的核心逻辑。

        Args:
            params: LLM 传入的参数（与 parameters_schema 对应）
            context: 执行上下文，包含用户信息、会话状态等

        Returns:
            SkillResult 包含回复文本和状态
        """
        ...

    # ── 可选覆盖（有默认实现）──────────────────────────────────────────

    def skill_type(self) -> str:
        """Skill 类型标识。"""
        return SkillType.PYTHON

    def triggers(self) -> list[str]:
        """快通道触发词列表，供 PatternMatcher 使用。

        默认从 description 的"触发词:"部分自动提取。
        Python Skill 建议直接覆盖此方法，避免在 description 中嵌入触发词。
        """
        import re

        m = re.search(r"触发词[：:]\s*(.+)", self.description())
        if not m:
            return []
        return [t.strip() for t in re.split(r"[，、,;\s]+", m.group(1).strip()) if t.strip()]

    def body(self) -> str:
        """Skill 主体内容（Markdown 格式），仅 SubagentSkill 使用。"""
        return ""

    def is_dispatch(self) -> bool:
        """是否为 dispatch/CRUD 模式（需要主 Agent 提取结构化参数）。

        返回 True 表示此 Skill 需要 skill_call（含 action 的结构化参数）。
        返回 False 表示此 Skill 是简单 Pattern 匹配，用 load_skill 即可。
        """
        return False

    def context_requirements(self) -> list[ContextRequirement]:
        """声明该 Skill 需要的 SkillContext 自定义字段。

        上层主 Agent 通过 SkillManager.get_all_context_requirements() 聚合查询，
        据此在 system prompt 中注入上下文信息（如用户所在城市）。

        Returns:
            ContextRequirement 列表，默认空
        """
        return []

    @staticmethod
    def parse_context_config(cfg: dict) -> list[ContextRequirement]:
        """解析 frontmatter 的 context 字段为 ContextRequirement 列表。

        支持两种 YAML 格式::

            # 简洁列表
            context: [city, location]

            # 完整字典
            context:
              city:
                description: "用户所在城市"
                required: true

        Args:
            cfg: SKILL.md frontmatter 解析后的配置字典

        Returns:
            ContextRequirement 列表
        """
        from skillify.models.schemas import ContextRequirement

        raw = cfg.get("context")
        if not raw:
            return []
        if isinstance(raw, list):
            return [ContextRequirement(key=str(k)) for k in raw]
        if isinstance(raw, dict):
            return [
                ContextRequirement(
                    key=str(k),
                    description=str(v.get("description", "")) if isinstance(v, dict) else "",
                    required=bool(v.get("required", False)) if isinstance(v, dict) else False,
                )
                for k, v in raw.items()
            ]
        return []

    def output_schema(self) -> dict:
        """SkillResult.data 的 JSON Schema 定义（可选覆盖）。

        用于 Harness ResultSchemaRule 校验返回数据的结构是否符合预期。
        默认返回空 dict（不校验）。

        示例:
            {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "integer"},
                                "content": {"type": "string"},
                            },
                            "required": ["id", "content"],
                        },
                    },
                },
            }
        """
        return {}

    def validate_result(self, result: "SkillResult", context: "SkillContext") -> bool:
        """自定义结果校验逻辑，默认检查回复非空。

        也可通过 Harness 框架注册独立的校验规则（RequiredParamsRule 等），
        两者互不冲突，都会执行。

        Args:
            result: execute() 的返回值
            context: 执行上下文

        Returns:
            True 表示校验通过
        """
        return bool(result.reply and result.reply.strip())

    def on_load(self) -> None:
        """Skill 注册时调用，用于初始化资源（如加载种子数据、建立连接）。

        在 SkillRegistry.register() 中自动触发。
        """
        pass

    def on_unload(self) -> None:
        """Skill 卸载时调用，用于释放资源（如关闭连接、清理缓存）。

        在 SkillRegistry.unregister() 中自动触发。
        """
        pass
