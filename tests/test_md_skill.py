#!/usr/bin/env python3
"""测试 Markdown 格式 Skill 加载和执行"""

import asyncio

from skillify import SkillManager


async def main():
    # 初始化 SkillManager，加载包含 Markdown 配置的目录
    sm = SkillManager(skill_dirs=["./skills/reminder"])

    # 列出所有加载的 Skill，验证 Markdown 格式是否加载成功
    print("已加载的 Skill:")
    for skill in sm.list_skills():
        print(f"- {skill.name()} (type: {skill.skill_type}): {skill.description()[:60]}...")

    # 测试匹配
    print("\n=== 测试匹配 ===")
    test_inputs = [
        "明天下午3点提醒我开会",
        "我有哪些提醒？",
        "设个明天早上7点的闹钟",
        "倒计时15分钟提醒我关火",
    ]

    for user_input in test_inputs:
        match = sm.fast_match(user_input)
        print(f"输入: '{user_input}'")
        print(f"匹配: {match.skill_name} (type: {match.skill_type})")

    print("\n✅ Markdown 格式 Skill 加载测试完成")


if __name__ == "__main__":
    asyncio.run(main())
