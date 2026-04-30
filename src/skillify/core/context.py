"""Skill 执行上下文 — 每次执行创建独立实例。

SkillContext 只保留 skillify 引擎运行所必需的基础字段，
上层主 Agent 可通过构造函数传入任意自定义字段（如 city、location、device_states 等），
通过 context.get()/set() 或直接属性访问读写。

示例:
    # 上层自定义字段
    ctx = SkillContext(user_id="u1", location="办公室", city="苏州")

    # Skill 中访问
    ctx.user_id    → "u1"   (引擎字段，直接访问)
    ctx.location   → "办公室"  (自定义字段，__getattr__ 兜底)
    ctx.city       → "苏州"  (自定义字段，__getattr__ 兜底)
    ctx.get("city") → "苏州"  (显式 get/set)
    ctx.set("city", "南京")
"""

from __future__ import annotations

from typing import Any

__all__ = ["SkillContext"]

# 引擎必需字段白名单，其余一律视为上层自定义
_ENGINE_FIELDS = frozenset({
    "user_id", "timezone", "locale",
    "llm_model", "llm_client", "storage_factory",
})


class SkillContext:
    """Skill 执行上下文。

    引擎基础字段（构造函数显式参数）:
        user_id:        用户唯一标识，CRUD 数据隔离
        timezone:       IANA 时区名（如 "Asia/Shanghai"），注入工具
        locale:         语言环境（如 "zh-CN"），控制 SubAgent 回复语言
        llm_model:      LLM 模型名称
        llm_client:     LLM 客户端实例（OpenAI 兼容接口）
        storage_factory: 存储工厂函数，为 Skill 提供持久化

    上层自定义字段通过 **extras 传入，属性访问时自动兜底到 _extras 字典。
    """

    def __init__(
        self,
        *,
        user_id: str = "",
        timezone: str = "Asia/Shanghai",
        locale: str = "zh-CN",
        llm_model: str = "",
        llm_client: Any = None,
        storage_factory: Any = None,
        **extras: Any,
    ):
        self.user_id = user_id
        self.timezone = timezone
        self.locale = locale
        self.llm_model = llm_model
        self.llm_client = llm_client
        self.storage_factory = storage_factory
        self._extras: dict[str, Any] = extras

    # ── 自定义字段访问 ──────────────────────────────────────

    def __getattr__(self, name: str) -> Any:
        """非引擎字段 → 从 _extras 中查找，找不到返回 None。"""
        if name.startswith("_"):
            raise AttributeError(name)
        return self._extras.get(name)

    def __setattr__(self, name: str, value: Any) -> None:
        """引擎字段正常赋值，其余写入 _extras。"""
        if name in _ENGINE_FIELDS or name == "_extras":
            object.__setattr__(self, name, value)
        else:
            self._extras[name] = value

    # ── 显式 get/set 接口 ──────────────────────────────────

    def get(self, key: str, default: Any = None) -> Any:
        """从自定义字段中读取。"""
        return self._extras.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """向自定义字段中写入。"""
        self._extras[key] = value

    # ── 序列化 ──────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """导出全部字段（引擎 + 自定义）为字典。"""
        result = {k: getattr(self, k) for k in _ENGINE_FIELDS}
        result["extras"] = dict(self._extras)
        return result

    def __repr__(self) -> str:
        extras_repr = ", ".join(f"{k}={v!r}" for k, v in self._extras.items())
        base = (
            f"SkillContext(user_id={self.user_id!r}, timezone={self.timezone!r}, "
            f"locale={self.locale!r}, llm_model={self.llm_model!r}"
        )
        if extras_repr:
            base += f", {extras_repr}"
        return base + ")"
