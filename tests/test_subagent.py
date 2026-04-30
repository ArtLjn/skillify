#!/usr/bin/env python3
"""Subagent Skill 端到端 Demo — 使用真实 LLM 测试提醒管理流程。"""

import asyncio
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from openai import AsyncOpenAI

# 加载 .env
load_dotenv(Path(__file__).parent.parent / "_example" / ".env")

from skillify import SkillContext, SkillManager  # noqa: E402

LLM_MODEL = os.environ.get("llm_model", "qwen3.5-flash")


def create_llm_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=os.environ["llm_key"],
        base_url=os.environ["llm_api"],
    )


def create_context() -> SkillContext:
    ctx = SkillContext(user_id="test_user")
    ctx.llm_client = create_llm_client()
    ctx.llm_model = LLM_MODEL
    return ctx


@pytest.mark.asyncio
async def test_basic():
    """基础测试：匹配和路由验证。"""
    print("=== 基础测试: 匹配 + 路由 ===\n")

    sm = SkillManager(skill_dirs=["./skills/reminder"])
    print(f"已加载 {len(sm.list_skills())} 个 Skill:")
    for sd in sm.list_skills():
        print(f"  - {sd.name} (type: {sd.skill_type})")
    print()

    inputs = [
        "明天早上7点叫我起床",
        "提醒我下午3点开会",
        "记一下明天要交报告",
        "设置10分钟倒计时煮鸡蛋",
        "你好",
    ]
    for text in inputs:
        hr = await sm.handle(text)
        print(f"  [{hr.source.value:>8}] {text}")
    print()


@pytest.mark.asyncio
async def test_subagent_create():
    """Subagent 测试：创建提醒（完整信息）。"""
    print("=== Subagent 测试: 创建提醒 ===\n")

    sm = SkillManager(skill_dirs=["./skills/reminder"])
    ctx = create_context()

    test_cases = [
        "帮我设置明天早上7点的闹钟，叫我起床",
        "30分钟后提醒我喝水",
        "记一下下周三要交季度报告",
    ]

    for text in test_cases:
        print(f"用户: {text}")
        skill = sm.get_skill("local_reminder")
        result = await skill.execute({"task": text}, ctx)
        print(f"助手: {result.reply}")
        print(f"  (状态: {result.status.value}, 轮次: {result.metadata.get('turns', '?')})")
        print()


@pytest.mark.asyncio
async def test_subagent_multi_turn():
    """Subagent 测试：缺信息→询问→补充→完成。"""
    print("=== Subagent 测试: 多轮对话 ===\n")

    sm = SkillManager(skill_dirs=["./skills/reminder"])
    ctx = create_context()
    skill = sm.get_skill("local_reminder")

    # 第一轮：信息不完整
    print("用户: 提醒我开会")
    result = await skill.execute({"task": "提醒我开会"}, ctx)
    print(f"助手: {result.reply}")
    print()

    # 如果 LLM 询问了时间，模拟用户补充
    if "几点" in result.reply or "什么时间" in result.reply:
        print("用户: 下午3点")
        result2 = await skill.execute({"task": "下午3点"}, ctx)
        print(f"助手: {result2.reply}")
        print()


@pytest.mark.asyncio
async def test_subagent_query_delete():
    """Subagent 测试：查询 + 删除。"""
    print("=== Subagent 测试: 查询 + 删除 ===\n")

    sm = SkillManager(skill_dirs=["./skills/reminder"])
    ctx = create_context()
    skill = sm.get_skill("local_reminder")

    # 先创建几条
    print("--- 创建测试数据 ---")
    for text in [
        "明天下午2点提醒我开周会",
        "明天下午4点提醒我拿快递",
        "后天上午10点提醒我体检",
    ]:
        result = await skill.execute({"task": text}, ctx)
        print(f"助手: {result.reply}")
    print()

    # 查询
    print("--- 查询 ---")
    print("用户: 我有哪些提醒？")
    result = await skill.execute({"task": "我有哪些提醒？"}, ctx)
    print(f"助手: {result.reply}")
    print()

    # 删除
    print("--- 删除 ---")
    print("用户: 删除拿快递的提醒")
    result = await skill.execute({"task": "删除拿快递的提醒"}, ctx)
    print(f"助手: {result.reply}")
    print()


async def main():
    await test_basic()
    await test_subagent_create()
    await test_subagent_multi_turn()
    await test_subagent_query_delete()
    print("=== 全部测试完成 ===")


if __name__ == "__main__":
    asyncio.run(main())
