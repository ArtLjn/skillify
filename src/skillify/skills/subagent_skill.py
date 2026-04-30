"""Subagent Skill — LLM 驱动的多轮对话 Skill。

基于 Markdown 配置中的指令和工具声明，自动执行多轮对话和工具调用，
适用于需要复杂推理、多步操作、澄清询问的场景（如提醒管理、日程安排等）。

执行流程::

    1. body 作为 system prompt
    2. 注入 frontmatter 中声明的 tools
    3. LLM 推理 → tool_call → 执行 → 回传 → 继续推理
    4. 直到 LLM 返回纯文本回复或达到轮次上限

支持会话延续：通过 params["history"] 传入历史 messages，
实现跨请求的多轮对话（如 LLM 追问后用户补充信息）。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Callable

from skillify.core.locale import get_lang_name
from skillify.models.schemas import ResultStatus, SkillResult, SkillType
from skillify.tools.builtin import ToolRegistry, get_tool_registry

from .base import Skill

if TYPE_CHECKING:
    from skillify.core.context import SkillContext

logger = logging.getLogger(__name__)

__all__ = ["SubagentSkill"]

MAX_TURNS = 10
# 回复质量 retry 次数上限
MAX_REPLY_RETRIES = 2
# 会话历史保留的最大轮数（1 轮 = 1 user + 1 assistant）
MAX_HISTORY_ROUNDS = 8
# tool 结果截断长度
TOOL_RESULT_MAX_LEN = 500
# 单次 LLM 调用超时（秒）
LLM_CALL_TIMEOUT = 30


class SubagentSkill(Skill):
    """Subagent Skill — LLM 会话 + 工具调用能力。"""

    def __init__(
        self,
        config: dict,
        source_file: str = "",
    ) -> None:
        self._config = config
        self._source = source_file
        self._body = config.get("body", "")
        self._tools = config.get("tools", [])
        # preprocess 快思考函数引用（由 registry 加载后注入）
        self._preprocess_fn: Callable | None = None

    def set_preprocess(self, fn: Callable) -> None:
        """注入 preprocess 函数（由 SkillRegistry 在加载 scripts 时调用）。"""
        self._preprocess_fn = fn

    @classmethod
    def from_config(
        cls,
        config: dict,
        source_file: str = "",
    ) -> SubagentSkill:
        """从配置字典创建实例（Registry 使用此方法）。"""
        return cls(config, source_file=source_file)

    @classmethod
    def from_file(cls, path: str) -> SubagentSkill:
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

    def description(self) -> str:
        return self._config.get("description", "")

    def skill_type(self) -> str:
        return SkillType.SUBAGENT

    def body(self) -> str:
        return self._body

    def context_requirements(self) -> list:
        """从 frontmatter 的 context 字段解析 context 需求。"""
        return self.parse_context_config(self._config)

    async def preprocess(
        self, params: dict, context: "SkillContext"
    ) -> tuple[bool, str | None]:
        """Preprocess 快思考：条件满足时跳过 LLM 直接返回话术。

        由 scripts/preprocess.py 中的 preprocess 函数实现，
        通过 set_preprocess() 注入。
        """
        if not self._preprocess_fn:
            return False, None
        try:
            return await self._preprocess_fn(params, context)
        except Exception as e:
            logger.warning(f"[Subagent:{self.name()}] preprocess 异常: {e}")
            return False, None

    def triggers(self) -> list[str]:
        """优先使用 YAML 中的 triggers 字段，否则从 description 提取。"""
        explicit = self._config.get("triggers")
        if explicit and isinstance(explicit, list):
            return [str(t) for t in explicit if str(t).strip()]
        return super().triggers()

    def parameters_schema(self) -> dict:
        """Subagent 参数定义：接收用户原始输入和上下文。"""
        return {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "用户原始输入内容"},
                "context": {"type": "string", "description": "对话上下文历史"},
            },
            "required": ["task"],
        }

    async def execute(self, params: dict, context: "SkillContext") -> SkillResult:
        """执行 Subagent 逻辑。

        支持两种模式：
        - 结构化模式：params 含 action 字段 → 走 dispatch 直接执行（D02=B）
        - 自然语言模式：params 含 task 字段 → LLM 会话循环 + 工具调用

        Args:
            params: 参数字典（action / task / history）
            context: Skill 上下文（含 LLM 客户端、模型名等）

        Returns:
            SkillResult，metadata 中携带操作数据或会话消息。
        """
        # Preprocess 快思考：条件满足时跳过 LLM 直接返回
        intercepted, reply = await self.preprocess(params, context)
        if intercepted and reply:
            return SkillResult(status=ResultStatus.SUCCESS, reply=reply)

        # 结构化模式：有 action 字段 → 走 dispatch
        if params.get("action"):
            return await self._execute_structured(params, context)

        # 自然语言模式：参数校验
        if not context or not context.llm_client:
            return SkillResult(
                status=ResultStatus.FAILED,
                reply="Subagent 执行失败: 未注入 LLM 客户端（需设置 context.llm_client）",
            )
        task = params.get("task", params.get("text", ""))
        if not task:
            return SkillResult(
                status=ResultStatus.FAILED,
                reply="Subagent 执行失败: 缺少用户输入",
            )

        # 构建消息 + 获取工具 + LLM 循环
        messages = self._build_messages(params, context, task)
        tool_registry = get_tool_registry()
        tools = tool_registry.get_definitions(self._tools) if self._tools else None

        # 自动执行 get_current_time 并注入结果，省掉一轮 LLM 调用
        tools, messages = await self._precinct_current_time(
            tools, messages, context, tool_registry
        )

        return await self._llm_loop(context, messages, tools, tool_registry)

    def _build_messages(
        self, params: dict, context: "SkillContext", task: str
    ) -> list[dict]:
        """构建初始消息列表：优先续接 history，否则从 system prompt 构建。"""
        messages: list[dict] = list(params.get("history") or [])
        if messages:
            # 会话续接：在 user message 前注入时间刷新，避免 LLM 使用过时时间
            now = datetime.now()
            weekday_names = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
            time_refresh = (
                f"[系统] 当前真实时间已更新为：{now.strftime('%Y年%m月%d日')} "
                f"{weekday_names[now.weekday()]} {now.strftime('%H:%M')}。"
                "请基于此时间处理后续请求。"
            )
            messages.append({"role": "user", "content": time_refresh})
            messages.append({"role": "assistant", "content": "收到，已更新时间。"})
            messages.append({"role": "user", "content": task})
            return messages

        # 从零构建：system prompt + user message
        if self._body:
            system_prompt = self._body
            locale = context.locale
            if locale:
                lang_name = get_lang_name(locale)
                system_prompt += (
                    f"\n\n## 语言要求\n"
                    f"默认使用 {lang_name} 回复用户。"
                    f"如果用户使用其他语言输入，可以用该语言回复。"
                    f"工具调用的参数保持原格式不变。"
                )
            # 注入当前真实时间，防止 LLM 用训练数据猜测年份
            now = datetime.now()
            weekday_names = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
            system_prompt += (
                f"\n\n## 当前时间（重要）\n"
                f"当前真实时间：{now.strftime('%Y年%m月%d日')} {weekday_names[now.weekday()]} "
                f"{now.strftime('%H:%M')}。"
                f"所有日期推理必须基于此时间，禁止用自己的训练数据推断当前日期。"
            )
            # 语音播报格式要求
            system_prompt += (
                "\n\n## 回复格式要求（重要）\n"
                "回复通过语音播报，必须口语化、自然流畅，像跟人聊天一样。\n"
                "禁止使用 Markdown 格式（标题#、加粗**、表格|、代码块```、列表-）。\n"
                "禁止使用特殊符号和表情。用简短的句子。"
            )
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": task})
        return messages

    async def _precinct_current_time(
        self,
        tools: list[dict] | None,
        messages: list[dict],
        context: "SkillContext",
        tool_registry: ToolRegistry,
    ) -> tuple[list[dict] | None, list[dict]]:
        """自动执行 get_current_time 并注入到 user message，省掉一轮 LLM 调用。

        将时间结果直接拼入 user message 开头，确保 LLM 一定能看到。
        同时从 tools 中移除 get_current_time，防止重复调用。
        """
        if not tools:
            return tools, messages

        has_time_tool = any(
            t.get("function", {}).get("name") == "get_current_time" for t in tools
        )
        if not has_time_tool:
            return tools, messages

        # 执行 get_current_time
        inject: dict = {}
        if context.storage_factory:
            inject["_storage"] = context.storage_factory(self.name())
        if context.timezone:
            inject["_timezone"] = context.timezone
        time_result = await tool_registry.execute("get_current_time", {}, inject=inject)

        # 将时间结果拼入最后一条 user message 开头（LLM 不可能忽略 user 消息）
        for i in range(len(messages) - 1, -1, -1):
            if messages[i].get("role") == "user":
                original = messages[i].get("content", "")
                messages[i]["content"] = (
                    f"[系统已获取当前时间: {time_result}]\n\n{original}"
                )
                break

        # 从 tools 列表中移除 get_current_time
        filtered = [t for t in tools if t.get("function", {}).get("name") != "get_current_time"]
        return filtered if filtered else None, messages

    async def _llm_loop(
        self,
        context: "SkillContext",
        messages: list[dict],
        tools: list[dict] | None,
        tool_registry: object,
    ) -> SkillResult:
        """LLM 多轮循环：推理 → tool_call → 执行 → 回传，直到返回纯文本或超限。"""
        llm = context.llm_client
        model = context.llm_model

        for turn in range(MAX_TURNS):
            # 调用 LLM（带超时保护）
            try:
                import asyncio

                response = await asyncio.wait_for(
                    llm.chat.completions.create(
                        model=model,
                        messages=messages,
                        tools=tools,
                        tool_choice="auto" if tools else None,
                    ),
                    timeout=LLM_CALL_TIMEOUT,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    f"[Subagent:{self.name()}] LLM 调用超时 ({LLM_CALL_TIMEOUT}s)，"
                    f"第 {turn + 1} 轮"
                )
                messages.append({"role": "assistant", "content": "LLM 响应超时，请重试"})
                messages.append({"role": "user", "content": "请继续"})
                continue
            except Exception as e:
                logger.error(f"[Subagent:{self.name()}] LLM 调用失败: {e}")
                return SkillResult(
                    status=ResultStatus.FAILED, reply=f"LLM 调用失败: {e}"
                )

            assistant_msg = response.choices[0].message

            # 无 tool_call → 最终回复（检查回复质量，不合格则 retry）
            if not assistant_msg.tool_calls:
                reply = assistant_msg.content or ""
                quality_issue = self._check_reply_quality(reply)
                if quality_issue and turn < MAX_TURNS - 1:
                    logger.warning(
                        f"[Subagent:{self.name()}] 第 {turn + 1} 轮回复质量不合格: "
                        f"{quality_issue}，要求重新生成"
                    )
                    messages.append({"role": "assistant", "content": reply})
                    messages.append({
                        "role": "user",
                        "content": (
                            f"你的回复格式不合适：{quality_issue}。"
                            "请用简洁的自然语言重新回答，不要使用表格、Markdown格式或特殊符号，"
                            "直接说人话，适合语音播报。"
                        ),
                    })
                    continue
                return self._build_final_result(assistant_msg, messages, turn)

            # 有 tool_call → 执行并追加结果
            # 只保留必要字段，避免 Groq 等供应商不支持 annotations 等额外字段
            assistant_dict = {
                "role": "assistant",
                "content": assistant_msg.content,
            }
            if assistant_msg.tool_calls:
                assistant_dict["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in assistant_msg.tool_calls
                ]
            messages.append(assistant_dict)
            await self._execute_tool_calls(
                assistant_msg.tool_calls, messages, context, tool_registry, turn
            )

        # 超过轮次限制
        return SkillResult(
            status=ResultStatus.FAILED,
            reply="抱歉，处理超时，请稍后再试。",
            metadata={"turns": MAX_TURNS, "messages": self._compact_messages(messages)},
        )

    @staticmethod
    def _check_reply_quality(reply: str) -> str | None:
        """检查回复质量，返回问题描述或 None（合格）。

        检测项: Markdown 表格/代码块、乱码字符、标题格式。
        语音场景下这些格式无法被 TTS 正确播报。
        """
        if not reply:
            return None
        issues: list[str] = []
        # 表格
        if reply.count("|") >= 3:
            issues.append("包含Markdown表格")
        # 代码块
        if "```" in reply:
            issues.append("包含代码块")
        # 乱码
        if "\ufffd" in reply:
            issues.append("包含乱码字符")
        # 加粗（成对 ** 算一对）
        if reply.count("**") >= 2:
            issues.append("包含Markdown加粗")
        # 标题
        if "###" in reply:
            issues.append("包含Markdown标题")
        return "；".join(issues) if issues else None

    def _build_final_result(
        self, assistant_msg: object, messages: list[dict], turn: int
    ) -> SkillResult:
        """构建最终回复结果。"""
        reply = assistant_msg.content or ""
        messages.append({"role": "assistant", "content": reply})
        logger.info(f"[Subagent:{self.name()}] 第 {turn + 1} 轮完成，回复: {reply[:100]}")
        return SkillResult(
            status=ResultStatus.SUCCESS,
            reply=reply,
            metadata={"turns": turn + 1, "messages": self._compact_messages(messages)},
        )

    async def _execute_tool_calls(
        self,
        tool_calls: list,
        messages: list[dict],
        context: "SkillContext",
        tool_registry: object,
        turn: int,
    ) -> None:
        """执行所有 tool_calls 并将结果追加到 messages。"""
        for tc in tool_calls:
            args = self._parse_tool_args(tc.function.arguments, turn)
            call_id = tc.id or f"call_fallback_{turn}_{tc.function.name}"
            logger.info(f"[Subagent:{self.name()}] tool_call: {tc.function.name}({args})")

            # 注入引擎依赖
            inject = {}
            if context.storage_factory:
                inject["_storage"] = context.storage_factory(self.name())
            if context.timezone:
                inject["_timezone"] = context.timezone

            result = await tool_registry.execute(tc.function.name, args, inject=inject)
            logger.info(f"[Subagent:{self.name()}] tool_result: {result[:200]}")

            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": result[:TOOL_RESULT_MAX_LEN],
            })

    async def _execute_structured(
        self, params: dict, context: "SkillContext"
    ) -> SkillResult:
        """结构化执行：dispatch 直接分发到工具，跳过 LLM 循环。

        执行后若有 LLM + locale，用轻量 LLM 调用生成自然语言回复；否则用兜底回复。
        """
        tool_registry = get_tool_registry()
        dispatch_fn = tool_registry.get_dispatch(self._tools) if self._tools else None

        if not dispatch_fn:
            return SkillResult(
                status=ResultStatus.FAILED,
                reply=f"Subagent 执行失败: 未找到 dispatch 函数（tools={self._tools}）",
            )

        # 构建注入了 storage 依赖的 execute_fn
        async def execute_fn(tool_name: str, args: dict) -> str:
            inject: dict = {}
            if context and context.storage_factory:
                inject["_storage"] = context.storage_factory(self.name())
            if context and context.timezone:
                inject["_timezone"] = context.timezone
            return await tool_registry.execute(tool_name, args, inject=inject)

        try:
            result = await dispatch_fn(params, execute_fn)
        except Exception as e:
            logger.error(f"[Subagent:{self.name()}] dispatch 异常: {e}")
            return SkillResult(
                status=ResultStatus.FAILED,
                reply=f"执行失败: {e}",
            )

        status = (
            ResultStatus.SUCCESS
            if result.get("status") == "success"
            else ResultStatus.FAILED
        )
        metadata = result.get("metadata", {})
        fallback_reply = result.get("reply", "")

        # 尝试用 LLM 生成 locale 感知的回复
        reply = await self._generate_reply(metadata, context)
        if not reply:
            reply = fallback_reply

        return SkillResult(status=status, reply=reply, metadata=metadata)

    async def _generate_reply(
        self, metadata: dict, context: "SkillContext"
    ) -> str | None:
        """用 LLM 根据操作结果和 locale 生成自然语言回复。

        返回 None 表示 LLM 不可用或生成失败，由调用方使用兜底回复。
        """
        if not context or not context.llm_client:
            return None

        locale = context.locale
        lang_name = get_lang_name(locale) if locale else ""
        if not lang_name or lang_name == "简体中文":
            # 中文默认不需要 LLM 生成，直接用兜底回复
            return None

        action = metadata.get("action", "")
        result_str = json.dumps(metadata, ensure_ascii=False, default=str)

        # CJK 语言用中文 prompt，其余用英文 prompt
        if locale.startswith("zh") or locale in ("ja-JP", "ko-KR"):
            prompt = (
                f"根据以下提醒操作结果，用{lang_name}生成一句简洁的回复。\n\n"
                f"操作: {action}\n"
                f"结果: {result_str}\n\n"
                f"要求: 一句话，包含关键信息（时间、内容等），使用{lang_name}。"
            )
        else:
            prompt = (
                f"Generate a brief reply in {lang_name} "
                f"for the following reminder operation.\n\n"
                f"Action: {action}\n"
                f"Result: {result_str}\n\n"
                f"Requirements: One sentence, include key details, use {lang_name}."
            )

        try:
            model = context.llm_model
            response = await context.llm_client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
            )
            return response.choices[0].message.content or None
        except Exception as e:
            logger.warning(f"[Subagent:{self.name()}] LLM 回复生成失败: {e}")
            return None

    @staticmethod
    def _parse_tool_args(raw_args: str | dict, turn: int) -> dict:
        """解析 tool_call arguments，容错非标准 JSON。"""
        if isinstance(raw_args, dict):
            return raw_args
        args: dict = {}
        if not raw_args or not raw_args.strip():
            return args
        try:
            args = json.loads(raw_args)
        except json.JSONDecodeError:
            # 提取第一个完整 JSON 对象（忽略尾部多余文字）
            depth, end = 0, 0
            for i, ch in enumerate(raw_args):
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
            if end > 0:
                try:
                    args = json.loads(raw_args[:end])
                except json.JSONDecodeError:
                    args = {}
            logger.warning(f"[Subagent] arguments 非标准 JSON: {raw_args[:100]}")
        return args

    @staticmethod
    def _compact_messages(messages: list[dict]) -> list[dict]:
        """压缩消息列表：保留 system + 最近 MAX_HISTORY_ROUNDS 轮对话。

        截断后从头部移除孤儿 tool 消息（对应 assistant 被截掉的情况），
        避免 LLM API 因上下文不完整报错。
        """
        system_msgs = [m for m in messages if m.get("role") == "system"]
        dialog_msgs = [m for m in messages if m.get("role") != "system"]

        max_msgs = MAX_HISTORY_ROUNDS * 4
        if len(dialog_msgs) > max_msgs:
            dialog_msgs = dialog_msgs[-max_msgs:]

        # 移除头部孤儿 tool 消息：截断后开头的 tool 消息没有对应 assistant
        while dialog_msgs and dialog_msgs[0].get("role") == "tool":
            dialog_msgs.pop(0)

        return system_msgs + dialog_msgs
