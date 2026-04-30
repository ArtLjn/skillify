"""SkillManager — 子系统唯一对外入口。

整合注册、匹配、执行、校验，对外提供简洁的 API。

使用方式::

    from skillify import SkillManager
    sm = SkillManager(skill_dirs=["./skills/builtin", "./skills/reminder"])

    # 快通道匹配
    match = sm.fast_match("你好")

    # 执行 Skill
    result = await sm.execute("greeting", {"text": "你好"})

    # 获取 LLM function calling 格式
    tools = sm.to_tool_definitions()

    # 运行时动态注册 Python Skill
    sm.register_skill(my_skill_instance)
"""

from __future__ import annotations

import logging
from typing import Any

from skillify.io.storage import StorageFactory, set_default_factory
from skillify.models.schemas import (
    ExecuteResult,
    HandleResult,
    HandleSource,
    MatchConfidence,
    MatchResult,
    SkillDef,
    SkillType,
)

from .core.context import SkillContext
from .core.executor import SkillExecutor
from .core.harness import Harness
from .core.matcher import PatternMatcher
from .core.registry import SkillRegistry
from .skills.base import Skill

logger = logging.getLogger(__name__)

__all__ = ["SkillManager"]


class SkillManager:
    """Skill 复用子系统 — 唯一对外入口。

    初始化时自动扫描配置目录和 Python 包，注册所有 Skill。
    """

    def __init__(
        self,
        skill_dirs: list[str] | None = None,
        python_packages: list[str] | None = None,
        enable_harness: bool = True,
        storage_factory: StorageFactory | None = None,
    ) -> None:
        """初始化 SkillManager。

        Args:
            skill_dirs: YAML/JSON 配置目录列表（支持多个目录）
            python_packages: Python 包名列表（自动发现 Skill 子类）
            enable_harness: 是否启用校验框架（默认启用）
            storage_factory: 存储工厂函数，一键切换所有 CRUD Skill 的存储方式。
                接收 skill name 返回 StorageBackend，为 None 时使用默认内存存储。

        一键切换示例::

            from skillify.io.storage import StorageType

            sm = SkillManager(
                skill_dirs=["./skills"],
                storage_factory=lambda name: create_storage(StorageType.SQLITE, prefix=name),
            )
        """
        # 设置全局工厂（必须在 Registry 创建之前，因为 discover 会触发 Skill 创建）
        if storage_factory:
            set_default_factory(storage_factory)
        self._registry = SkillRegistry()
        self._matcher = PatternMatcher()
        self._harness = Harness() if enable_harness else None
        self._executor = SkillExecutor(self._registry, self._harness)

        if self._harness:
            self._harness.add_default_rules()

        for d in skill_dirs or []:
            self._registry.discover_configs(d)
        for pkg in python_packages or []:
            self._registry.discover_python_package(pkg)

        logger.info(f"[SkillManager] 初始化完成，共加载 {len(self._registry.get_all())} 个 Skill")

    def list_skills(self) -> list[SkillDef]:
        """列出所有已注册 Skill 的元数据。"""
        return self._registry.list_skills()

    def get_skill(self, name: str) -> Skill | None:
        """按名称获取 Skill 实例。"""
        return self._registry.get(name)

    def to_tool_definitions(self) -> list[dict]:
        """转为 OpenAI / Anthropic function calling 格式，直接注入 LLM tools 参数。"""
        return self._registry.get_tool_definitions()

    def get_all_context_requirements(self) -> list:
        """聚合所有 Skill 的 context 需求，按 key 去重。

        Returns:
            ContextRequirement 列表（去重后）
        """
        from skillify.models.schemas import ContextRequirement

        seen: dict[str, ContextRequirement] = {}
        for sd in self._registry.list_skills():
            for req in sd.context_requirements:
                if req.key not in seen:
                    seen[req.key] = req
        return list(seen.values())

    def fast_match(self, user_input: str) -> MatchResult:
        """快通道匹配 — Pattern 关键词，延迟 < 1ms。

        用于高频指令直接拦截，不经过 LLM。
        """
        skills = list(self._registry.get_all().values())
        return self._matcher.match(user_input, skills)

    async def execute(
        self,
        skill_name: str,
        params: dict[str, Any] | None = None,
        context: SkillContext | None = None,
    ) -> ExecuteResult:
        """执行指定 Skill（含 pre/post 校验）。"""
        return await self._executor.execute(skill_name, params, context)

    async def execute_match(
        self, match: MatchResult, context: SkillContext | None = None
    ) -> ExecuteResult:
        """执行快通道匹配结果。"""
        return await self._executor.execute_match(match, context)

    async def handle(self, user_input: str, context: SkillContext | None = None) -> HandleResult:
        """一站式处理 — 快通道匹配 + LLM 意图兜底 + 自动路由。

        根据匹配结果自动决策:
        - Rule Skill: 快通道直接执行，返回 FAST
        - CRUD/Python Skill: 返回 LLM，由调用方走 LLM function calling
        - Subagent: 返回 SUBAGENT，由调用方 handoff 执行
        - 快通道无匹配 + 有 LLM: 意图分类兜底，返回 LLM_INTENT
        - 无匹配: 返回 NONE

        Args:
            user_input: 用户原始输入
            context: 执行上下文

        Returns:
            HandleResult 包含路由来源、匹配信息、执行结果
        """
        match = self.fast_match(user_input)
        if match.matched:
            return await self._route_match(match, context, source=HandleSource.FAST)

        # 第二层：LLM 意图分类兜底（多语言支持）
        if context and context.llm_client:
            llm_match = await self._llm_intent_match(user_input, context)
            if llm_match.matched:
                return await self._route_match(llm_match, context, source=HandleSource.LLM_INTENT)

        return HandleResult(source=HandleSource.NONE)

    async def _route_match(
        self,
        match: MatchResult,
        context: SkillContext | None,
        *,
        source: HandleSource,
    ) -> HandleResult:
        """根据匹配结果的 skill_type 路由到对应的处理逻辑。

        Args:
            match: 匹配结果（fast_match 或 llm_intent_match 返回）
            context: 执行上下文
            source: 路由来源（FAST 或 LLM_INTENT），保留匹配方式信息

        Returns:
            HandleResult，source 保留匹配方式，skill_type 决定是否自动执行
        """
        if match.skill_type == SkillType.SKILL:
            # 自动执行，结果附在 execute_result 中
            exec_result = await self.execute_match(match, context)
            return HandleResult(
                source=source,
                match=match,
                execute_result=exec_result,
            )
        if match.skill_type == SkillType.SUBAGENT:
            return HandleResult(source=source, match=match)
        # Python Skill 等其他类型
        return HandleResult(source=source, match=match)

    async def _llm_intent_match(
        self, user_input: str, context: SkillContext
    ) -> MatchResult:
        """LLM 意图分类 — 当 Pattern 快通道无匹配时兜底。

        构建轻量 prompt 列出所有 skill 的 name + description，
        让 LLM 判断用户意图最匹配哪个 skill，支持任意语言输入。
        """
        import time

        skills = list(self._registry.get_all().values())
        if not skills:
            return MatchResult(confidence=MatchConfidence.NONE)

        # 构建 skill 描述列表
        skill_descriptions = "\n".join(
            f"- {s.name()}: {s.description()}" for s in skills
        )
        none_names = ", ".join(s.name() for s in skills)

        prompt = (
            "You are an intent classifier. Given the user message below, "
            "determine which skill best matches the user's intent.\n"
            "Reply with ONLY the skill name, or 'none' if no skill matches.\n\n"
            f"Available skills:\n{skill_descriptions}\n\n"
            f"Skill names: {none_names}\n\n"
            f"User message: {user_input}\n"
            "Matched skill name:"
        )

        start = time.perf_counter()
        try:
            model = context.llm_model
            response = await context.llm_client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=50,
                temperature=0,
            )
            content = (response.choices[0].message.content or "").strip()
            latency = (time.perf_counter() - start) * 1000

            # 匹配 skill name
            matched_skill = None
            for s in skills:
                if s.name() == content:
                    matched_skill = s
                    break

            if not matched_skill:
                logger.debug(
                    f"[LLM Intent] 无匹配: LLM 返回 '{content}' "
                    f"({latency:.0f}ms)"
                )
                return MatchResult(
                    confidence=MatchConfidence.NONE, latency_ms=latency
                )

            logger.info(
                f"[LLM Intent] 命中: {matched_skill.name()} "
                f"({latency:.0f}ms)"
            )
            return MatchResult(
                skill_name=matched_skill.name(),
                confidence=MatchConfidence.HIGH,
                latency_ms=latency,
                match_method="llm_intent",
                skill_type=matched_skill.skill_type(),
            )
        except Exception as e:
            logger.warning(f"[LLM Intent] 分类失败: {e}")
            return MatchResult(confidence=MatchConfidence.NONE)

    @property
    def harness(self) -> Harness | None:
        """获取校验框架实例（用于添加自定义校验规则）。"""
        return self._harness

    def register_skill(self, skill: Skill) -> None:
        """运行时动态注册一个 Skill 实例。"""
        self._registry.register(skill)

    def unregister_skill(self, name: str) -> None:
        """运行时卸载一个 Skill。"""
        self._registry.unregister(name)
