"""YAML/JSON 配置加载器 — 支持 extends 继承。

从文件系统加载 Skill 配置（YAML 或 JSON 格式），
并解析 extends 字段实现配置继承（递归 deep merge）。

配置加载流程::

    1. load_configs_from_dir() 扫描目录下所有 .yaml/.yml/.json 文件
    2. 对每个配置调用 resolve_extends() 解析继承关系
    3. 子配置和父配置通过 _deep_merge() 合并，子配置优先
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

__all__ = ["load_config", "resolve_extends", "load_configs_from_dir"]


def load_config(path: str) -> dict:
    """加载单个配置文件，支持 YAML/JSON/Markdown 格式。

    Markdown 格式：顶层是 YAML frontmatter（--- 包裹），下面是 Skill 描述。

    Args:
        path: 配置文件路径（.yaml/.yml/.json/.md）

    Returns:
        解析后的配置字典
    """
    with open(path, encoding="utf-8") as f:
        content = f.read()

        if path.endswith(".md"):
            # Markdown 格式：提取 frontmatter
            if content.startswith("---"):
                parts = content.split("---", 2)
                if len(parts) >= 3:
                    import yaml
                    yaml_part = parts[1].strip()
                    config = yaml.safe_load(yaml_part)
                    # body 独立存储，不拼入 description
                    body_part = parts[2].strip()
                    if body_part:
                        config["body"] = body_part
                    return config
            raise ValueError(f"Markdown 配置 {path} 格式错误，必须以 --- 开头的 frontmatter")

        elif path.endswith((".yaml", ".yml")):
            import yaml
            return yaml.safe_load(content)

        return json.loads(content)


def resolve_extends(
    config: dict, all_configs: dict[str, dict], _chain: set[str] | None = None
) -> dict:
    """解析 extends 继承，返回合并后的完整配置。

    extends 的值是父 Skill 的 name（不是文件名）。
    合并策略：递归 deep merge，子配置优先。

    Args:
        config: 当前配置（可能包含 extends 字段）
        all_configs: 同一批加载的所有原始配置 {name: config}
        _chain: 内部参数，用于检测循环继承

    Returns:
        合并后的完整配置

    Raises:
        ValueError: 检测到循环继承时抛出
    """
    extends_name = config.get("extends", "")
    if not extends_name:
        return config

    # 循环继承检测
    chain = _chain or set()
    if extends_name in chain:
        raise ValueError(f"检测到循环继承: {' -> '.join(chain)} -> {extends_name}")
    chain = chain | {extends_name}

    base = all_configs.get(extends_name)
    if not base:
        logger.warning(f"extends 基座 '{extends_name}' 未找到，跳过继承")
        return config

    # 递归解析父配置的 extends
    base = resolve_extends(base, all_configs, _chain=chain)

    merged = _deep_merge(base, config)
    # 子配置没写 name 则继承父配置的 name
    if "name" not in config:
        merged["name"] = base["name"]
    return merged


def _deep_merge(base: dict, override: dict) -> dict:
    """递归合并两个字典，override 中的值优先。

    - 字典值：递归合并
    - 列表值：合并（子配置元素在前，保证匹配优先级）
    - 其他值：直接覆盖
    """
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        elif key in result and isinstance(result[key], list) and isinstance(value, list):
            # 列表合并：子配置在前（匹配时优先命中），父配置在后
            result[key] = list(value) + list(result[key])
        else:
            result[key] = value
    return result


def load_configs_from_dir(
    config_dir: str,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """加载目录下所有 YAML/JSON/Markdown 配置文件。

    Args:
        config_dir: 配置目录路径

    Returns:
        元组:
        - configs: 配置列表（按文件名排序），每个配置注入 _source_path 字段
        - raw_configs: 原始配置字典 {name: config}（用于 extends 查找）
    """
    dir_path = Path(config_dir)
    if not dir_path.is_dir():
        return [], {}

    # 明确不是配置的 Markdown 文件名，跳过
    _SKIP_MD_NAMES = {"README.md", "CHANGELOG.md", "CONTRIBUTING.md", "LICENSE.md"}

    raw_configs: dict[str, dict] = {}
    for filename in sorted(dir_path.iterdir()):
        if filename.suffix in (".yaml", ".yml", ".json"):
            pass  # YAML/JSON 文件直接作为配置
        elif filename.suffix == ".md" and filename.name not in _SKIP_MD_NAMES:
            pass  # Markdown 配置文件（SKILL.md、greeting.md 等）
        else:
            continue
        try:
            cfg = load_config(str(filename))
            # 注入配置文件路径，供 registry 定位 scripts/ 目录
            cfg["_source_path"] = str(filename)
            name = cfg.get("name", filename.stem)
            raw_configs[name] = cfg
        except Exception as e:
            logger.warning(f"加载配置失败 {filename.name}: {e}")

    return list(raw_configs.values()), raw_configs
