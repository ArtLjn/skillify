"""内置工具注册表 — tool definitions + 执行器 + scripts 自动加载。

将 Subagent Markdown frontmatter 中声明的 tools 名称
映射为 OpenAI function calling 格式的 tool definitions 和可执行函数。

脚本约定:
    skills/<name>/scripts/*.py 中每个工具文件必须导出:
    - DEFINITIONS: list[dict]  — OpenAI function calling 格式的 tool definitions
    - EXECUTORS: dict[str, Callable]  — {function_name: async_executor}
"""

from __future__ import annotations

import importlib.util
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Coroutine

logger = logging.getLogger(__name__)

__all__ = ["ToolRegistry", "get_tool_registry", "load_tools_from_dir"]

# 工具执行器类型：接收参数 dict，返回结果字符串
ToolExecutor = Callable[[dict], Coroutine[Any, Any, str]]


def _parse_timezone(tz_str: str):
    """解析时区字符串，支持 IANA 名称（Asia/Shanghai）和 UTC 偏移（+08:00）。"""
    tz_str = tz_str.strip()
    if not tz_str:
        return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(tz_str)
    except (ImportError, KeyError, ValueError):
        pass
    # 回退：解析 UTC 偏移格式（如 "+08:00" 或 "-05:00"）
    tz_str = tz_str.strip()
    if tz_str.startswith(("+", "-")) and ":" in tz_str:
        sign = 1 if tz_str[0] == "+" else -1
        parts = tz_str[1:].split(":")
        offset = timedelta(hours=int(parts[0]), minutes=int(parts[1]))
        return timezone(sign * offset)
    return None


async def _get_current_time(_args: dict) -> str:
    """返回当前时间（本地 + UTC）+ 明后天日期，供 LLM 时间推理使用。

    支持通过注入的 _timezone 参数指定用户所在时区（云端部署场景）。
    """
    tz_str = _args.get("_timezone", "")
    tz = _parse_timezone(tz_str) if tz_str else None

    if tz:
        now = datetime.now(tz)
    else:
        now = datetime.now(timezone.utc).astimezone()
    utc = now.astimezone(timezone.utc)
    tomorrow = now + timedelta(days=1)
    day_after = now + timedelta(days=2)
    offset_sec = int(now.utcoffset().total_seconds())
    offset_h, rem = divmod(abs(offset_sec), 3600)
    offset_m = rem // 60
    sign = "+" if offset_sec >= 0 else "-"
    return (
        f"本地: {now.strftime('%Y-%m-%d %H:%M')} (UTC{sign}{offset_h:02d}:{offset_m:02d}) | "
        f"UTC: {utc.strftime('%Y-%m-%d %H:%M')} | "
        f"明天: {tomorrow.strftime('%Y-%m-%d')} | "
        f"后天: {day_after.strftime('%Y-%m-%d')} | "
        f"星期: {now.strftime('%A')}"
    )


# ── 内置工具定义（OpenAI function calling 格式）────────────────────────

BUILTIN_DEFINITIONS: dict[str, list[dict]] = {
    "get_current_time": [
        {
            "type": "function",
            "function": {
                "name": "get_current_time",
                "description": "获取当前时间信息，返回当前时间、明天日期、后天日期和星期几",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            },
        }
    ],
}


class ToolRegistry:
    """工具注册表 — 按名称查找 tool definitions 和执行器。

    支持两类工具:
    - 内置工具: __init__ 中注册的通用工具（如 get_current_time）
    - 自定义工具: 通过 register() 从 SKILL scripts/ 目录动态加载
    """

    def __init__(self) -> None:
        self._executors: dict[str, ToolExecutor] = {
            "get_current_time": _get_current_time,
        }
        # 自定义工具定义：{group_name: [definitions]}
        self._custom_definitions: dict[str, list[dict]] = {}
        # 结构化分发函数：{group_name: dispatch_fn}
        self._dispatchers: dict[str, Callable] = {}

    def register(
        self,
        group_name: str,
        definitions: list[dict],
        executors: dict[str, ToolExecutor],
        dispatch: Callable | None = None,
    ) -> None:
        """注册一组自定义工具。

        Args:
            group_name: 工具组名称（如 "reminder_store"），对应 SKILL.md 中的 tools 声明
            definitions: OpenAI function calling 格式的 tool definitions
            executors: {function_name: async_executor} 执行器映射
            dispatch: 结构化分发函数（可选），用于 D02=B 结构化参数模式
        """
        self._custom_definitions[group_name] = definitions
        self._executors.update(executors)
        if dispatch:
            self._dispatchers[group_name] = dispatch
        func_names = list(executors.keys())
        logger.info(f"[ToolRegistry] 注册自定义工具组 '{group_name}': {func_names}")

    def get_definitions(self, tool_names: list[str]) -> list[dict]:
        """根据工具名称列表获取 OpenAI tool definitions。"""
        defs = []
        for name in tool_names:
            # 优先查自定义工具
            if name in self._custom_definitions:
                defs.extend(self._custom_definitions[name])
            elif name in BUILTIN_DEFINITIONS:
                defs.extend(BUILTIN_DEFINITIONS[name])
            else:
                logger.warning(f"未知工具: {name}")
        return defs

    async def execute(
        self, function_name: str, arguments: dict, *, inject: dict | None = None
    ) -> str:
        """执行工具调用，返回结果字符串。

        Args:
            function_name: 工具函数名
            arguments: LLM 传入的参数
            inject: 引擎注入的依赖（如 _storage），不暴露给 LLM
        """
        executor = self._executors.get(function_name)
        if not executor:
            return json.dumps({"error": f"未知工具: {function_name}"}, ensure_ascii=False)
        try:
            # 注入引擎依赖（以 _ 前缀区分，不会被 LLM 生成）
            merged = {**arguments}
            if inject:
                for k, v in inject.items():
                    merged.setdefault(k, v)
            return await executor(merged)
        except Exception as e:
            logger.error(f"工具执行异常 {function_name}: {e}")
            return json.dumps({"error": f"工具执行失败: {e}"}, ensure_ascii=False)

    def get_dispatch(self, tool_names: list[str]) -> Callable | None:
        """根据工具名称列表查找结构化分发函数。

        Args:
            tool_names: SKILL.md frontmatter 中的 tools 声明列表

        Returns:
            分发函数，或 None（未找到时）
        """
        for name in tool_names:
            if name in self._dispatchers:
                return self._dispatchers[name]
        return None

    def get_action_schema(self, tool_names: list[str], action: str) -> dict | None:
        """根据 action 查找对应工具的 parameters 定义（供 Harness 校验用）。

        匹配规则: 在 tool_names 对应的 DEFINITIONS 中，
        找 function.name 以 "_{action}" 结尾的工具定义。

        Args:
            tool_names: SKILL.md frontmatter 中的 tools 声明列表
            action: 操作类型（如 create/query/delete）

        Returns:
            工具的 parameters dict（含 required 列表），未找到返回 None
        """
        for group_name in tool_names:
            definitions = self._custom_definitions.get(group_name, [])
            for defn in definitions:
                func = defn.get("function", {})
                name = func.get("name", "")
                if name.endswith(f"_{action}"):
                    return func.get("parameters", {})
        return None


# ── scripts 目录扫描 ────────────────────────────────────────────────────


def load_tools_from_dir(scripts_dir: str, registry: ToolRegistry | None = None) -> int:
    """扫描 scripts/ 目录下所有 .py 文件，动态加载并注册自定义工具。

    每个脚本文件必须导出:
    - DEFINITIONS: list[dict]
    - EXECUTORS: dict[str, Callable]

    可选导出:
    - PREPROCESS: async (params, context) -> (bool, str|None) 快通道函数

    Args:
        scripts_dir: scripts 目录路径
        registry: 目标 ToolRegistry，为 None 时使用全局单例

    Returns:
        (count, preprocess_map): 注册数量 + 自动发现的 preprocess 函数
    """
    if registry is None:
        registry = get_tool_registry()

    dir_path = Path(scripts_dir)
    if not dir_path.is_dir():
        return 0, {}

    count = 0
    preprocess_map: dict[str, callable] = {}
    for py_file in sorted(dir_path.glob("*.py")):
        if py_file.name.startswith("_"):
            continue

        try:
            module_name = f"_tool_{py_file.stem}"
            spec = importlib.util.spec_from_file_location(module_name, str(py_file))
            if spec is None or spec.loader is None:
                logger.warning(f"[ToolRegistry] 无法加载脚本: {py_file}")
                continue

            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            definitions = getattr(module, "DEFINITIONS", None)
            executors = getattr(module, "EXECUTORS", None)

            if not definitions or not executors:
                logger.warning(f"[ToolRegistry] 脚本 {py_file.name} 缺少 DEFINITIONS 或 EXECUTORS")
                continue

            dispatch = getattr(module, "DISPATCH", None)
            group_name = py_file.stem
            registry.register(group_name, definitions, executors, dispatch=dispatch)
            count += 1

            # 自动收集 PREPROCESS 导出
            preprocess_fn = getattr(module, "PREPROCESS", None)
            if preprocess_fn:
                preprocess_map[group_name] = preprocess_fn
        except Exception as e:
            logger.error(f"[ToolRegistry] 加载脚本 {py_file.name} 失败: {e}")

    return count, preprocess_map


# ── 全局单例 ───────────────────────────────────────────────────────────

_registry: ToolRegistry | None = None


def get_tool_registry() -> ToolRegistry:
    """获取全局工具注册表单例。"""
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry
