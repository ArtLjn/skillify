#!/usr/bin/env python3
"""测试 Markdown 配置加载器"""

from skillify.io.loader import load_config, load_configs_from_dir


def test_load_md_config():
    """测试加载 Markdown 格式配置"""
    print("=== 测试单个 Markdown 配置加载 ===")
    config = load_config("./skills/reminder/SKILL.md")

    print(f"name: {config['name']}")
    print(f"type: {config['type']}")
    print(f"tools: {config.get('tools', [])}")
    print(f"triggers: {config.get('triggers', [])}")
    print(f"description: {config.get('description', '')}")
    print(f"body 长度: {len(config.get('body', ''))}")

    # 验证字段正确性
    assert config["name"] == "local_reminder"
    assert config["type"] == "skill"
    assert "reminder_store" in config.get("tools", [])
    assert len(config.get("body", "")) > 100
    print("\n✅ Markdown 配置加载成功")


def test_load_dir_with_md():
    """测试加载包含 Markdown 文件的目录"""
    print("\n=== 测试目录加载（包含 Markdown） ===")
    configs, raw_configs = load_configs_from_dir("./skills/reminder")
    print(f"加载的配置总数: {len(configs)}")
    print(f"配置名称列表: {list(raw_configs.keys())}")

    # 验证 local_reminder 被加载
    assert "local_reminder" in raw_configs
    md_config = raw_configs["local_reminder"]
    assert md_config["name"] == "local_reminder"
    assert md_config["type"] == "skill"
    print("\n✅ 目录加载成功，Markdown 配置被正确识别")


if __name__ == "__main__":
    test_load_md_config()
    test_load_dir_with_md()
    print("\n🎉 所有测试通过！")
