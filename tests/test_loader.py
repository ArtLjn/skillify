"""配置加载器测试。"""

from pathlib import Path

import pytest

from skillify.io.loader import load_config, load_configs_from_dir, resolve_extends

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestLoadConfig:
    """单文件加载。"""

    def test_load_yaml(self):
        """加载 YAML 配置。"""
        with pytest.raises(FileNotFoundError):
            load_config("_example/nonexistent.yaml")

    def test_load_not_found(self):
        """加载不存在的文件。"""
        with pytest.raises(FileNotFoundError):
            load_config("_example/nonexistent.yaml")


class TestResolveExtends:
    """extends 继承解析。"""

    def test_extends_merge(self):
        """子配置继承父配置的规则。"""
        all_configs = {
            "weather": {
                "name": "weather",
                "description": "天气查询",
                "type": "rule",
                "rules": [
                    {"pattern": "天气", "response": "今天晴天"},
                    {"pattern": "温度", "response": "26度"},
                ],
            },
            "shanghai_weather": {
                "name": "shanghai_weather",
                "extends": "weather",
                "rules": [
                    {"pattern": "上海天气", "response": "上海晴天"},
                ],
            },
        }
        merged = resolve_extends(all_configs["shanghai_weather"], all_configs)
        # 子规则在前，父规则在后
        assert merged["rules"][0]["pattern"] == "上海天气"
        assert len(merged["rules"]) == 3

    def test_extends_inherit_name(self):
        """子配置未写 name 时继承父配置的 name。"""
        all_configs = {
            "parent": {"name": "parent", "rules": [{"pattern": "test", "response": "ok"}]},
            "child": {"extends": "parent", "rules": [{"pattern": "child", "response": "ok"}]},
        }
        merged = resolve_extends(all_configs["child"], all_configs)
        assert merged["name"] == "parent"

    def test_extends_missing_base(self):
        """extends 基座不存在时返回原配置。"""
        all_configs = {
            "orphan": {"name": "orphan", "extends": "nonexistent"},
        }
        merged = resolve_extends(all_configs["orphan"], all_configs)
        assert merged["name"] == "orphan"

    def test_extends_no_cycle(self):
        """无循环继承时正常解析。"""
        all_configs = {
            "a": {"name": "a", "rules": [{"pattern": "a", "response": "ok"}]},
            "b": {"name": "b", "extends": "a", "rules": [{"pattern": "b", "response": "ok"}]},
        }
        merged = resolve_extends(all_configs["b"], all_configs)
        assert merged["name"] == "b"
        assert len(merged["rules"]) == 2

    def test_extends_circular_raises(self):
        """循环继承抛出 ValueError。"""
        all_configs = {
            "a": {"name": "a", "extends": "b", "rules": []},
            "b": {"name": "b", "extends": "a", "rules": []},
        }
        with pytest.raises(ValueError, match="循环继承"):
            resolve_extends(all_configs["a"], all_configs)


class TestLoadConfigsFromDir:
    """目录批量加载。"""

    def test_load_dir(self):
        """加载 skills/reminder 目录。"""
        configs, raw = load_configs_from_dir(str(_PROJECT_ROOT / "skills" / "reminder"))
        names = {c.get("name") for c in configs}
        assert "local_reminder" in names

    def test_load_empty_dir(self, tmp_path):
        """空目录返回空结果。"""
        configs, raw = load_configs_from_dir(str(tmp_path))
        assert configs == []
        assert raw == {}
