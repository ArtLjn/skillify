"""测试公共 fixtures。"""

import sys
from pathlib import Path

import pytest

from skillify import SkillManager
from skillify.core.matcher import PatternMatcher

# 添加项目根目录到 Python path，让测试能导入 skills 模块
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


@pytest.fixture
def skill_dirs():
    return [
        str(_PROJECT_ROOT / "skills" / "builtin"),
        str(_PROJECT_ROOT / "skills" / "reminder"),
        str(_PROJECT_ROOT / "skills" / "calendar"),
        str(_PROJECT_ROOT / "tests" / "test_skills" / "base_skills"),
        str(_PROJECT_ROOT / "tests" / "test_skills" / "custom_skills"),
    ]


@pytest.fixture
def sm(skill_dirs):
    return SkillManager(skill_dirs=skill_dirs)


@pytest.fixture
def matcher():
    return PatternMatcher()
