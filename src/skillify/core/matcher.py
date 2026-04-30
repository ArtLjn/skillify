"""Skill 匹配引擎 — Pattern 快通道。

从用户输入中提取关键词，与所有 Skill 的触发词进行匹配，
采用最长匹配策略，延迟 < 1ms。

匹配流程::

    1. 从每个 Skill 的 triggers() 方法获取触发词列表
    2. 检查用户输入是否包含这些触发词
    3. 按匹配长度打分，取最高分的 Skill
    4. 如果 Skill name 本身出现在输入中，额外加 10 分（精确匹配）
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from skillify.models.schemas import MatchConfidence, MatchResult, SkillType

if TYPE_CHECKING:
    from skillify.skills.base import Skill

logger = logging.getLogger(__name__)

__all__ = ["PatternMatcher"]


class PatternMatcher:
    """快通道 — Pattern 关键词匹配（最长匹配策略）。"""

    def match(self, user_input: str, skills: list[Skill], context: object = None) -> MatchResult:
        """对用户输入进行快通道匹配。

        Args:
            user_input: 用户原始输入
            skills: 所有已注册的 Skill 实例列表
            context: 预留参数（暂未使用）

        Returns:
            MatchResult 包含匹配的 Skill 名称、置信度、耗时
        """
        start = time.perf_counter()
        best_skill: Skill | None = None
        best_score = 0
        best_name = ""

        for skill in skills:
            score = self._score(skill, user_input)
            if score > best_score:
                best_score = score
                best_skill = skill
                best_name = skill.name()

        latency = (time.perf_counter() - start) * 1000

        if not best_skill or best_score == 0:
            return MatchResult(confidence=MatchConfidence.NONE, latency_ms=latency)

        confidence = MatchConfidence.EXACT if best_score >= 10 else MatchConfidence.HIGH
        logger.debug(f"[Matcher] 命中: {best_name} (score={best_score}, {latency:.1f}ms)")

        # skill 类型自动填充 params["text"]
        params: dict = {}
        if best_skill.skill_type() == SkillType.SKILL:
            params["text"] = user_input

        return MatchResult(
            skill_name=best_name,
            confidence=confidence,
            latency_ms=latency,
            match_method="pattern",
            skill_type=best_skill.skill_type(),
            params=params,
        )

    # 否定词表 — 触发词紧邻否定词时跳过匹配
    _NEGATIONS = ("不", "别", "不要", "不用", "取消", "别要", "没", "没有", "无需")

    @classmethod
    def _is_negated(cls, trigger: str, user_input: str, pos: int) -> bool:
        """判断触发词在输入中是否被否定词修饰。

        检查触发词前面的 1~2 个字符是否匹配否定词。
        例: "别你好" 中 "你好" 前有 "别" → 被否定
        """
        for neg in cls._NEGATIONS:
            start = pos - len(neg)
            if start >= 0 and user_input[start:pos] == neg:
                return True
        return False

    @classmethod
    def _score(cls, skill: Skill, user_input: str) -> int:
        """计算单个 Skill 的匹配分数。

        计分规则:
        - 取最长命中触发词的长度作为分数（不累加，避免歧义）
        - 触发词被否定词修饰时跳过（"别你好" 不匹配 "你好"）
        - Skill name 直接出现在输入中，额外 +10 分
        """
        best_trigger_score = 0
        for trigger in skill.triggers():
            pos = user_input.find(trigger)
            if pos >= 0 and not cls._is_negated(trigger, user_input, pos):
                best_trigger_score = max(best_trigger_score, len(trigger))
        # name 直接命中加分
        if skill.name() in user_input:
            best_trigger_score += 10
        return best_trigger_score
