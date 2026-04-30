"""Skill 执行引擎 — 负责 Skill 的调用调度和异常处理。

执行流程::

    pre_validate（参数校验）
        → skill.execute()（执行 Skill 逻辑，含整体超时保护）
        → post_validate（结果校验）
        → 返回 ExecuteResult

所有 Skill 的调用都经过此引擎，确保校验逻辑统一执行。
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from skillify.models.schemas import (
    ExecuteResult,
    MatchResult,
    ResultStatus,
    Severity,
    SkillResult,
)

from .context import SkillContext
from .harness import Harness
from .registry import SkillRegistry

logger = logging.getLogger(__name__)

__all__ = ["SkillExecutor"]

# 整体执行超时（秒），防止 Skill 无限挂起
EXECUTE_TIMEOUT = 60


class SkillExecutor:
    """Skill 执行引擎（pre/post Harness 校验）。"""

    def __init__(self, registry: SkillRegistry, harness: Harness | None = None) -> None:
        self._registry = registry
        self._harness = harness

    async def execute(
        self,
        skill_name: str,
        params: dict[str, Any] | None = None,
        context: SkillContext | None = None,
    ) -> ExecuteResult:
        """执行指定 Skill，返回完整结果（含校验信息）。

        Args:
            skill_name: Skill 名称
            params: 传入参数（与 Skill 的 parameters_schema 对应）
            context: 执行上下文，不传则自动创建空上下文

        Returns:
            ExecuteResult 包含执行结果、校验结果、耗时
        """
        start = time.perf_counter()
        skill = self._registry.get(skill_name)

        # Skill 不存在
        if not skill:
            return ExecuteResult(
                skill_name=skill_name,
                result=SkillResult(status=ResultStatus.FAILED, reply=f"未找到 Skill: {skill_name}"),
                latency_ms=(time.perf_counter() - start) * 1000,
            )

        params = params or {}
        ctx = context or SkillContext()
        ctx.set("raw_input", params.get("raw_input", ""))

        # Pre 校验（参数检查）
        if self._harness:
            pre = await self._harness.pre_validate(skill, params, ctx)
            if not pre.passed:
                errors = [i.message for i in pre.issues if i.severity == Severity.ERROR]
                return ExecuteResult(
                    skill_name=skill_name,
                    result=SkillResult(
                        status=ResultStatus.FAILED, reply=f"参数校验失败: {'; '.join(errors)}"
                    ),
                    validation=pre,
                    latency_ms=(time.perf_counter() - start) * 1000,
                )

        # 执行 Skill（带超时保护）
        try:
            result = await asyncio.wait_for(
                skill.execute(params, ctx),
                timeout=EXECUTE_TIMEOUT,
            )
        except asyncio.TimeoutError:
            latency = (time.perf_counter() - start) * 1000
            logger.warning(f"[Executor] {skill_name} 执行超时 ({EXECUTE_TIMEOUT}s)")
            result = SkillResult(
                status=ResultStatus.FAILED,
                reply="执行超时，请稍后再试",
                metadata={"error_type": "TimeoutError", "timeout": EXECUTE_TIMEOUT},
            )
        except Exception as e:
            logger.error(f"[Executor] {skill_name} 执行异常: {e}", exc_info=True)
            result = SkillResult(
                status=ResultStatus.FAILED,
                reply=f"执行异常: {e}",
                metadata={"error_type": type(e).__name__, "error": repr(e)},
            )

        # Post 校验（结果检查）
        validation = None
        if self._harness:
            validation = await self._harness.post_validate(skill, params, result, ctx)

        latency = (time.perf_counter() - start) * 1000
        logger.info(f"[Executor] {skill_name} 完成 (status={result.status.value}, {latency:.1f}ms)")
        return ExecuteResult(
            skill_name=skill_name,
            result=result,
            validation=validation,
            latency_ms=latency,
        )

    async def execute_match(
        self, match: MatchResult, context: SkillContext | None = None
    ) -> ExecuteResult:
        """执行快通道匹配结果（从 MatchResult 中提取 skill_name 和 params）。"""
        result = await self.execute(match.skill_name, match.params, context)
        result.match = match
        return result
