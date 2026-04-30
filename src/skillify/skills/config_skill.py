"""配置驱动的 Skill 实现 — 支持三种执行模式。

将 YAML/JSON 配置自动转换为可执行的 Skill 实例，无需编写 Python 代码。

执行模式由配置内容自动推断:

    - 有 dispatch 字段 → Dispatch 模式: 主 Agent 传结构化参数，直接调用 scripts/ 中的
      dispatch 函数，无需 LLM。适用于日历查询、提醒管理等需要工具调用但不需要子智能体
      LLM 循环的场景。
    - 有 rules 字段 → Pattern 模式: pattern → response 匹配，适用于回复、音乐等控制指令
    - 有 fields 字段 → CRUD 模式: 支持 query/create/update/delete，适用于提醒、待办等

Dispatch 模式遵循 Open Agent Skills 渐进式披露理念:
    - 主 Agent 负责 LLM 推理和参数提取
    - SKILL.md 正文作为主 Agent 的参考指令（包含参数 schema 和操作说明）
    - Skill 只做执行器，接收 JSON 参数直接调用工具
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Callable

from skillify.core.context import SkillContext
from skillify.io.storage import StorageBackend, get_default_factory
from skillify.models.schemas import ResultStatus, SkillResult, SkillType
from skillify.tools.builtin import get_tool_registry

from .base import Skill

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

__all__ = ["ConfigDrivenSkill"]

# dispatch 结果截断长度
_DISPATCH_RESULT_MAX_LEN = 500


class ConfigDrivenSkill(Skill):
    """从 YAML/JSON 配置自动生成的 Skill（支持 Pattern 和 CRUD 两种执行模式）。"""

    def __init__(
        self,
        config: dict,
        source_file: str = "",
        storage: StorageBackend | None = None,
    ) -> None:
        self._config = config
        self._source = source_file
        # 优先使用显式注入的存储，否则通过全局工厂创建
        if storage is not None:
            self._storage = storage
        else:
            factory = get_default_factory()
            self._storage = factory(config.get("prefix", config.get("name", "item")))
        self._seeded = False
        # dispatch 模式：由 Registry 在加载 scripts 后注入
        self._tools: list[str] = config.get("tools", [])
        # preprocess 快思考函数引用（由 Registry 注入）
        self._preprocess_fn: Callable | None = None

    @classmethod
    def from_config(
        cls,
        config: dict,
        source_file: str = "",
        storage: StorageBackend | None = None,
    ) -> ConfigDrivenSkill:
        """从配置字典创建实例（Registry 使用此方法）。"""
        return cls(config, source_file=source_file, storage=storage)

    @classmethod
    def from_file(cls, path: str) -> ConfigDrivenSkill:
        """从配置文件路径创建实例。"""
        from skillify.io.loader import load_config

        config = load_config(path)
        return cls(config, source_file=path)

    @property
    def source_file(self) -> str:
        """来源文件路径。"""
        return self._source

    def name(self) -> str:
        return self._config["name"]

    def skill_type(self) -> str:
        return SkillType.SKILL

    def body(self) -> str:
        return self._config.get("body", "")

    def triggers(self) -> list[str]:
        """优先使用 YAML 中的 triggers 字段，否则从 description 提取。"""
        explicit = self._config.get("triggers")
        if explicit and isinstance(explicit, list):
            return [str(t) for t in explicit if str(t).strip()]
        return super().triggers()

    def set_preprocess(self, fn: Callable) -> None:
        """注入 preprocess 函数（由 SkillRegistry 在加载 scripts 时调用）。"""
        self._preprocess_fn = fn

    def _is_dispatch_mode(self) -> bool:
        """判断是否为 dispatch 模式：配置中声明了 dispatch 字段。"""
        return bool(self._config.get("dispatch"))

    async def preprocess(
        self, params: dict, context: SkillContext
    ) -> tuple[bool, str | None]:
        """Preprocess 快思考：条件满足时跳过执行直接返回话术。"""
        if not self._preprocess_fn:
            return False, None
        try:
            return await self._preprocess_fn(params, context)
        except Exception as e:
            logger.warning(f"[Skill:{self.name()}] preprocess 异常: {e}")
            return False, None

    def description(self) -> str:
        desc = self._config.get("description", "")
        # 如果 description 中没有触发词，从 rules 的 pattern 自动提取
        if "触发词" not in desc:
            rules = self._config.get("rules", [])
            patterns = [r.get("pattern", "") for r in rules if r.get("pattern")]
            if patterns:
                desc = f"{desc}。触发词: {'、'.join(patterns)}"
                self._config["description"] = desc
        return desc

    def parameters_schema(self) -> dict:
        if self._is_crud_mode():
            return self._crud_schema()
        return self._rule_schema()

    def _is_crud_mode(self) -> bool:
        """根据配置内容推断执行模式：有 fields 字段则为 CRUD 模式。"""
        return bool(self._config.get("fields"))

    def _crud_schema(self) -> dict:
        """CRUD 参数 schema: action + 配置中定义的 fields。"""
        props: dict = {
            "action": {"type": "string", "enum": ["query", "create", "update", "delete"]}
        }
        for f in self._config.get("fields", ["title"]):
            props[f] = {"type": "string"}
        return {"type": "object", "properties": props, "required": ["action"]}

    def _rule_schema(self) -> dict:
        """Rule 参数 schema: 只需要一个 text 字段。"""
        return {"type": "object", "properties": {"text": {"type": "string"}}}

    def is_dispatch(self) -> bool:
        """dispatch 或 CRUD 模式需要主 Agent 提取结构化参数。"""
        return self._is_dispatch_mode() or self._is_crud_mode()

    def context_requirements(self) -> list:
        """从 frontmatter 的 context 字段解析 context 需求。"""
        return self.parse_context_config(self._config)

    def dispatch_parameters_schema(self, action: str) -> dict | None:
        """获取 dispatch 模式下指定 action 的参数 schema（供 Harness 校验用）。

        Args:
            action: 操作类型（如 create/query/delete）

        Returns:
            工具的 parameters dict，非 dispatch 模式或 action 未找到时返回 None
        """
        if not self._is_dispatch_mode() or not action:
            return None
        tool_registry = get_tool_registry()
        return tool_registry.get_action_schema(self._tools, action)

    def on_load(self) -> None:
        """加载 seed 数据（CRUD 类型在启动时同步预填充初始记录）。"""
        seed_data = self._config.get("seed", [])
        if not seed_data:
            return
        for item in seed_data:
            self._storage.create_sync(dict(item))
        logger.info(f"[{self.name()}] 已加载 {len(seed_data)} 条初始数据")

    async def execute(self, params: dict, context: SkillContext) -> SkillResult:
        """根据配置内容分发到 Dispatch / CRUD / Rule 执行逻辑。

        执行优先级：
        1. preprocess 快思考拦截（纯代码，<10ms）
        2. dispatch 模式（主 Agent 传结构化参数，直接调用工具，无 LLM）
        3. CRUD 模式（通用增删改查）
        4. Rule 模式（Pattern 匹配）
        """
        # 1. preprocess 快思考拦截
        if self._preprocess_fn:
            intercepted, reply = await self.preprocess(params, context)
            if intercepted and reply:
                return SkillResult(status=ResultStatus.SUCCESS, reply=reply)

        # 2. dispatch 模式：有 dispatch_fn 且 params 有 action
        if self._is_dispatch_mode() and params.get("action"):
            return await self._execute_dispatch(params, context)

        # 3. CRUD / Rule 模式
        if self._is_crud_mode():
            return await self._execute_crud(params, context)
        return await self._execute_rule(params, context)

    # ── CRUD 执行 ──────────────────────────────────────────

    async def _execute_crud(self, params: dict, context: SkillContext) -> SkillResult:
        """CRUD 分发器: 根据 action 参数路由到具体操作。"""
        action = params.get("action", "query")
        if action == "create":
            return self._apply_config_to_reply(await self._crud_create(params, context), action)
        if action == "update":
            return self._apply_config_to_reply(await self._crud_update(params), action)
        if action == "delete":
            return self._apply_config_to_reply(await self._crud_delete(params), action)
        return await self._crud_query(params, context)

    async def _crud_query(self, params: dict, context: SkillContext) -> SkillResult:
        """查询记录，支持按 fields 中定义的字段和 context.user_id 过滤。"""
        label = self._config.get("label", self.name())
        fields = self._config.get("fields", ["title"])
        display = self._config.get("display_format", "")
        # 从 params 提取 fields 定义的字段作为 filters
        filters = {f: params[f] for f in fields if f in params and params[f]}
        # context.user_id 非空时，按用户隔离数据
        if context.user_id:
            filters["user_id"] = context.user_id
        items = await self._storage.query(filters if filters else None)

        if not items:
            return SkillResult(
                status=ResultStatus.SUCCESS, reply=f"当前没有{label}。", data={"items": []}
            )

        lines = [f"共有 {len(items)} 条{label}:"]
        for item in items:
            if display:
                try:
                    lines.append(f"  - {display.format(**item)}")
                except KeyError:
                    # display_format 中的占位符在数据中不存在，降级为字段拼接
                    parts = [str(item.get(f, "")) for f in fields if item.get(f)]
                    lines.append(f"  - {' | '.join(parts)}")
            else:
                parts = [str(item.get(f, "")) for f in fields if item.get(f)]
                lines.append(f"  - {' | '.join(parts)}")

        return SkillResult(
            status=ResultStatus.SUCCESS, reply="\n".join(lines), data={"items": items}
        )

    async def _crud_create(self, params: dict, context: SkillContext) -> SkillResult:
        """创建一条记录，自动注入 context 中的 user_id 和 location。"""
        label = self._config.get("label", self.name())
        fields = self._config.get("fields", ["title"])
        item = {f: params.get(f, "") for f in fields}
        # 自动注入 user_id（仅当 fields 中没有手动指定时）
        if context.user_id and "user_id" not in item:
            item["user_id"] = context.user_id
        if not any(item.values()):
            return SkillResult(status=ResultStatus.FAILED, reply=f"请提供{label}内容。")

        created = await self._storage.create(item)
        name = created.get("title", created.get("content", ""))
        time_str = created.get("time", "")
        reply = f"已为您创建{label}: {name}"
        if time_str:
            reply += f"\n时间: {time_str}"
        # context 有 location 时追加位置信息
        location = context.get("location", "")
        if location:
            reply += f"\n位置: {location}"
        return SkillResult(status=ResultStatus.SUCCESS, reply=reply, data={"item": created})

    async def _crud_delete(self, params: dict) -> SkillResult:
        """按第一个 fields 字段值删除一条记录。"""
        label = self._config.get("label", self.name())
        fields = self._config.get("fields", ["title"])
        # 用第一个 field 作为匹配键（reminder 用 content，todo 用 title）
        match_key = fields[0]
        match_value = params.get(match_key, "")
        if not match_value:
            return SkillResult(
                status=ResultStatus.FAILED,
                reply=f"请指定要删除的{label}的{match_key}。",
            )

        items = await self._storage.query()
        target = next(
            (i for i in items if str(i.get(match_key, "")) == match_value),
            None,
        )
        if not target:
            return SkillResult(status=ResultStatus.FAILED, reply=f"未找到{label}: {match_value}")

        await self._storage.delete(target["id"])
        return SkillResult(status=ResultStatus.SUCCESS, reply=f"已删除{label}: {match_value}")

    async def _crud_update(self, params: dict) -> SkillResult:
        """按 fields[0] 匹配记录，更新其余字段值。"""
        label = self._config.get("label", self.name())
        fields = self._config.get("fields", ["title"])
        match_key = fields[0]
        match_value = params.get(match_key, "")
        if not match_value:
            return SkillResult(
                status=ResultStatus.FAILED,
                reply=f"请指定要更新的{label}的{match_key}。",
            )

        # 收集要更新的字段（排除匹配键和 action）
        updates = {f: params[f] for f in fields if f != match_key and f in params}
        if not updates:
            return SkillResult(
                status=ResultStatus.FAILED,
                reply=f"请提供要更新的{label}字段。",
            )

        items = await self._storage.query()
        target = next(
            (i for i in items if str(i.get(match_key, "")) == match_value),
            None,
        )
        if not target:
            return SkillResult(status=ResultStatus.FAILED, reply=f"未找到{label}: {match_value}")

        updated = await self._storage.update(target["id"], updates)
        return SkillResult(
            status=ResultStatus.SUCCESS,
            reply=f"已更新{label}: {match_value}",
            data={"item": updated},
        )

    # ── Dispatch 执行（主 Agent 推理模式）──────────────────

    async def _execute_dispatch(
        self, params: dict, context: SkillContext
    ) -> SkillResult:
        """Dispatch 执行：主 Agent 已提取好结构化参数，直接调用工具。

        遵循 Open Agent Skills 渐进式披露理念：
        - 主 Agent 负责 LLM 推理和参数提取（阶段2：激活）
        - Skill 只做执行器，调用 scripts/ 中的 dispatch 函数（阶段3：资源）
        - 无需 LLM 循环，延迟 < 100ms
        """
        tool_registry = get_tool_registry()
        dispatch_fn = tool_registry.get_dispatch(self._tools) if self._tools else None

        if not dispatch_fn:
            return SkillResult(
                status=ResultStatus.FAILED,
                reply=f"Skill 执行失败: 未找到 dispatch 函数（tools={self._tools}）",
            )

        # 构建注入了 storage/timezone 依赖的 execute_fn 闭包
        async def execute_fn(tool_name: str, args: dict) -> str:
            inject: dict = {}
            if context.storage_factory:
                inject["_storage"] = context.storage_factory(self.name())
            if context.timezone:
                inject["_timezone"] = context.timezone
            return await tool_registry.execute(tool_name, args, inject=inject)

        try:
            result = await dispatch_fn(params, execute_fn)
        except Exception as e:
            logger.error(f"[Skill:{self.name()}] dispatch 异常: {e}")
            return SkillResult(status=ResultStatus.FAILED, reply=f"执行失败: {e}")

        status = (
            ResultStatus.SUCCESS
            if result.get("status") == "success"
            else ResultStatus.FAILED
        )
        reply = result.get("reply", "")
        return SkillResult(status=status, reply=reply, metadata=result.get("metadata", {}))

    # ── Rule 执行 ──────────────────────────────────────────

    async def _execute_rule(self, params: dict, context: SkillContext) -> SkillResult:
        """Rule 执行 — 最长 pattern 匹配，返回对应 response。

        匹配策略:
        - 用户输入包含 pattern 时命中
        - 多个命中时取最长 pattern（且位置靠前的优先）
        - 无命中时返回 default 兜底回复

        Context 消费:
        - response 中的 {user_id}、{location}、{preferences.xxx} 占位符
          会被 context 对应字段替换
        - 缺少占位符时降级为原始 response（向后兼容）
        """
        text = params.get("text", params.get("raw_input", ""))
        rules = self._config.get("rules", [])
        default = self._config.get("default", "")

        best: dict | None = None
        best_score = (-1, -1)  # (pattern 长度, -位置) 越大越优先
        for rule in rules:
            pattern = rule.get("pattern", "")
            if not pattern:
                continue
            idx = text.find(pattern)
            if idx >= 0:
                score = (len(pattern), -idx)
                if score > best_score:
                    best = rule
                    best_score = score

        raw_reply = ""
        if best:
            raw_reply = best.get("response", "")
        elif default:
            raw_reply = default
        else:
            raw_reply = f"（{self.name()}）收到: {text}"

        # 用 context 字段渲染模板占位符
        reply = self._render_context_template(raw_reply, context)
        return SkillResult(status=ResultStatus.SUCCESS, reply=reply)

    @staticmethod
    def _render_context_template(template: str, context: SkillContext) -> str:
        """将 response 中的 {user_id}、{location} 等占位符替换为 context 字段值。

        支持的占位符: {user_id}, {location}, {preferences.xxx}
        缺少对应字段时保留原始占位符（向后兼容）。
        """
        if not template or "{" not in template:
            return template

        import re
        from collections import defaultdict

        format_kwargs: dict = {}
        if context.user_id:
            format_kwargs["user_id"] = context.user_id
        location = context.get("location", "")
        if location:
            format_kwargs["location"] = location
        # 将 preferences 扁平化，支持 {preferences.key} 形式
        for key, value in context.get("preferences", {}).items():
            format_kwargs[f"preferences_{key}"] = value

        if not format_kwargs:
            return template

        # 用 defaultdict 使缺失的 key 保留原始占位符
        class SafeDict(defaultdict):
            """缺失 key 返回原始 {key} 占位符。"""

            def __missing__(self, key: str) -> str:  # type: ignore[override]
                return f"{{{key}}}"

        safe_kwargs = SafeDict(None, **format_kwargs)
        # 先提取所有占位符，将未提供的 key 记录下来
        for placeholder in re.findall(r"\{(\w+)\}", template):
            if placeholder not in format_kwargs:
                safe_kwargs[placeholder] = f"{{{placeholder}}}"

        return template.format_map(safe_kwargs)

    # ── Config 消费 ─────────────────────────────────────────

    def _skill_config(self) -> dict:
        """读取 YAML 配置中的 config 段。"""
        return self._config.get("config", {})

    def _apply_config_to_reply(self, result: SkillResult, action: str) -> SkillResult:
        """根据 config 段调整回复内容。"""
        cfg = self._skill_config()
        if result.status != ResultStatus.SUCCESS:
            return result

        reply = result.reply

        # tone=gentle → 加温馨提示前缀
        if cfg.get("tone") == "gentle":
            reply = f"温馨提示：{reply}"

        # confirm_before=true → 写操作追加确认提示
        if cfg.get("confirm_before") and action in ("create", "update", "delete"):
            reply += "\n（如需修改，请随时告诉我）"

        if reply != result.reply:
            return SkillResult(
                status=result.status,
                reply=reply,
                data=result.data,
                function_calls=result.function_calls,
                metadata=result.metadata,
            )
        return result
