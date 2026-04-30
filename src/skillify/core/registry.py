"""Skill 注册中心 — 发现、注册、管理所有 Skill。

职责:
    1. 扫描 YAML/JSON/Markdown 配置目录，自动加载配置驱动 Skill
    2. 扫描 Python 包，自动发现 Skill 子类
    3. 管理 Skill 生命周期（on_load / on_unload）
    4. 维护 Skill 元数据（SkillDef），生成 LLM tool definitions

内部存储:
    - _skills: {name: Skill 实例}
    - _skill_defs: {name: SkillDef 元数据}
    - _all_configs: {name: 原始配置}（用于 extends 查找）
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from pathlib import Path

from skillify.io.loader import load_configs_from_dir, resolve_extends
from skillify.models.schemas import SkillDef, SkillType
from skillify.skills.base import Skill
from skillify.skills.config_skill import ConfigDrivenSkill

logger = logging.getLogger(__name__)

__all__ = ["SkillRegistry"]

# 扫描 Python 包时跳过的模块名（避免把框架内部模块误识别为 Skill）
_SKIP_MODULES = {
    "base",
    "registry",
    "storage",
    "skills",
    "loader",
    "harness",
    "matcher",
    "executor",
    "context",
    "schemas",
    "manager",
    "__init__",
}


class SkillRegistry:
    """Skill 注册中心 — 管理 Skill 的发现、注册和生命周期。"""

    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}
        self._skill_defs: dict[str, SkillDef] = {}
        self._all_configs: dict[str, dict] = {}

    def register(self, skill: Skill) -> None:
        """注册 Skill 实例，触发 on_load() 生命周期钩子。"""
        name = skill.name()
        self._skills[name] = skill
        self._update_def(skill)
        skill.on_load()
        logger.info(f"[Registry] 注册 Skill: {name}")

    def unregister(self, name: str) -> None:
        """卸载 Skill，触发 on_unload() 生命周期钩子。"""
        skill = self._skills.pop(name, None)
        if skill:
            skill.on_unload()
            self._skill_defs.pop(name, None)

    def get(self, name: str) -> Skill | None:
        """按名称获取 Skill 实例。"""
        return self._skills.get(name)

    def get_all(self) -> dict[str, Skill]:
        """获取所有已注册 Skill（返回副本）。"""
        return dict(self._skills)

    def list_skills(self) -> list[SkillDef]:
        """列出所有 Skill 元数据。"""
        return list(self._skill_defs.values())

    def get_tool_definitions(self) -> list[dict]:
        """生成所有 Skill 的 LLM function calling tool 定义。"""
        return [sd.to_tool_definition() for sd in self._skill_defs.values()]

    def discover_configs(self, config_dir: str) -> int:
        """扫描配置目录，注册所有 Skill 配置（支持 extends 继承）。

        支持两种目录结构:
          1. 叶子目录: 直接包含 SKILL.md/.yaml 配置文件
          2. 父级目录: 包含多个 Skill 子目录，自动递归扫描

        自动根据 type 字段创建 SubagentSkill 或 ConfigDrivenSkill，
        并加载对应的 scripts/ 工具和 preprocess 函数。

        Args:
            config_dir: 配置目录路径（叶子或父级均可）

        Returns:
            成功注册的 Skill 数量
        """
        configs, raw = load_configs_from_dir(config_dir)
        self._all_configs.update(raw)

        # 父级目录模式: 顶层无配置文件 → 扫描子目录
        if not configs:
            dir_path = Path(config_dir)
            if dir_path.is_dir():
                for subdir in sorted(dir_path.iterdir()):
                    if not subdir.is_dir() or subdir.name.startswith((".", "_")):
                        continue
                    sub_configs, sub_raw = load_configs_from_dir(str(subdir))
                    configs.extend(sub_configs)
                    self._all_configs.update(sub_raw)

        count = 0
        for cfg in configs:
            name = cfg.get("name", "")
            if not name:
                continue
            cfg = resolve_extends(cfg, self._all_configs)
            cfg.setdefault("name", name)

            skill = self._create_skill(cfg, config_dir)
            self._load_scripts_and_preprocess(skill, cfg)
            self.register(skill)
            count += 1

        logger.info(f"[Registry] 从 {config_dir} 加载 {count} 个配置 Skill")
        return count

    def discover_python_package(self, package_path: str) -> int:
        """扫描 Python 包，自动发现并注册所有 Skill 子类。

        Args:
            package_path: Python 包的完整模块路径（如 "my_skills"）

        Returns:
            成功注册的 Skill 数量
        """
        try:
            package = importlib.import_module(package_path)
        except ImportError:
            logger.warning(f"[Registry] 无法导入包: {package_path}")
            return 0

        package_dir = Path(package.__file__).parent
        count = 0
        for _, sub_name, is_pkg in pkgutil.iter_modules([str(package_dir)]):
            if sub_name.startswith("_") or sub_name in _SKIP_MODULES:
                continue
            if is_pkg:
                count += self._load_subpackage(package_path, sub_name)
            else:
                count += self._load_module(package_path, sub_name)
        return count

    # ── 私有方法 ──────────────────────────────────────────

    def _create_skill(self, cfg: dict, config_dir: str) -> Skill:
        """根据配置的 type 字段创建对应 Skill 实例。"""
        skill_type = cfg.get("type", "skill")
        if skill_type == SkillType.SUBAGENT:
            from skillify.skills.subagent_skill import SubagentSkill
            return SubagentSkill.from_config(cfg, source_file=config_dir)
        return ConfigDrivenSkill.from_config(cfg, source_file=config_dir)

    def _load_scripts_and_preprocess(self, skill: Skill, cfg: dict) -> None:
        """加载 scripts/ 工具并注入 preprocess 函数。

        适用于 subagent 类型和 dispatch 模式的 skill。
        两种 preprocess 注入方式:
          1. 自动注入 — scripts/ 中导出的 PREPROCESS 变量
          2. 显式声明 — SKILL.md frontmatter 的 pre_process 字段（优先级更高）
        """
        needs_scripts = (
            cfg.get("type") == SkillType.SUBAGENT.value or cfg.get("dispatch")
        )
        if not needs_scripts:
            return

        source_path = cfg.get("_source_path", "")
        if not source_path:
            return

        scripts_dir = str(Path(source_path).parent / "scripts")
        skill_label = "subagent" if cfg.get("type") == SkillType.SUBAGENT.value else "dispatch"

        # 加载 scripts/ 工具
        from skillify.tools.builtin import load_tools_from_dir
        tool_count, preprocess_map = load_tools_from_dir(scripts_dir)
        if tool_count:
            logger.info(f"[Registry] 从 {scripts_dir} 加载 {tool_count} 个 {skill_label} 工具")

        # 方式 1: 自动注入 PREPROCESS 变量
        if preprocess_map and hasattr(skill, "set_preprocess"):
            for _gn, fn in preprocess_map.items():
                skill.set_preprocess(fn)
                logger.info(f"[Registry] 自动注入 preprocess ({skill_label}): {_gn}")
                break

        # 方式 2: 显式声明 pre_process 字段（优先级更高，可覆盖自动注入）
        pre_process = cfg.get("pre_process")
        if pre_process:
            pre_path = Path(scripts_dir) / f"{pre_process}.py"
            if pre_path.is_file():
                _load_preprocess(skill, str(pre_path))
            else:
                logger.warning(f"[Registry] preprocess 脚本未找到: {pre_path}")

    def _load_subpackage(self, package_path: str, sub_name: str) -> int:
        """加载子包中的 Skill 类。"""
        try:
            sub_module = importlib.import_module(f"{package_path}.{sub_name}")
            return sum(
                1 for attr_name in dir(sub_module)
                if self._try_register(getattr(sub_module, attr_name))
            )
        except Exception as e:
            logger.warning(f"[Registry] 加载子包 {sub_name} 失败: {e}")
            return 0

    def _load_module(self, package_path: str, sub_name: str) -> int:
        """加载单模块中的 Skill 类。"""
        try:
            module = importlib.import_module(f"{package_path}.{sub_name}")
            return sum(
                1 for attr_name in dir(module)
                if self._try_register(getattr(module, attr_name))
            )
        except Exception as e:
            logger.warning(f"[Registry] 加载模块 {sub_name} 失败: {e}")
            return 0

    def _try_register(self, attr: object) -> bool:
        """检查属性是否为可实例化的 Skill 子类，是则注册。"""
        if (
            isinstance(attr, type)
            and issubclass(attr, Skill)
            and attr is not Skill
            and not getattr(attr, "__abstractmethods__", None)
        ):
            self.register(attr())
            return True
        return False

    def _update_def(self, skill: Skill) -> None:
        """从 Skill 实例生成 SkillDef 元数据。"""
        self._skill_defs[skill.name()] = SkillDef(
            name=skill.name(),
            description=skill.description(),
            parameters=skill.parameters_schema(),
            skill_type=skill.skill_type(),
            source=getattr(skill, "source_file", "python"),
            body=skill.body(),
            is_dispatch=skill.is_dispatch(),
            context_requirements=skill.context_requirements(),
        )


def _load_preprocess(skill: Skill, script_path: str) -> None:
    """动态加载 preprocess 脚本并注入到 Skill 实例。

    脚本必须导出 preprocess(params, context) -> Coroutine[bool, str | None]。
    """
    import importlib.util

    try:
        spec = importlib.util.spec_from_file_location("_preprocess", script_path)
        if spec is None or spec.loader is None:
            logger.warning(f"[Registry] 无法加载 preprocess 脚本: {script_path}")
            return
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        fn = getattr(module, "preprocess", None)
        if fn is None:
            logger.warning(f"[Registry] preprocess 脚本缺少 preprocess 函数: {script_path}")
            return

        if hasattr(skill, "set_preprocess"):
            skill.set_preprocess(fn)
            logger.info(f"[Registry] 加载 preprocess: {script_path}")
        else:
            logger.warning(f"[Registry] Skill {skill.name()} 不支持 preprocess 注入")
    except Exception as e:
        logger.error(f"[Registry] 加载 preprocess 脚本失败 {script_path}: {e}")
