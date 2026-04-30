"""PatternMatcher 快通道匹配测试。"""

from skillify import SkillManager


class TestPatternMatch:
    """Pattern 快通道匹配。"""

    def setup_method(self):
        self.sm = SkillManager(skill_dirs=[
            "skills/builtin",
            "skills/reminder",
            "tests/test_skills/base_skills",
            "tests/test_skills/custom_skills",
        ])

    def test_exact_match_greeting(self):
        """'你好' 精确匹配 greeting skill。"""
        match = self.sm.fast_match("你好")
        assert match.matched
        assert match.skill_name == "greeting"

    def test_exact_match_weather(self):
        """'今天天气怎么样' 匹配 weather skill。"""
        match = self.sm.fast_match("今天天气怎么样")
        assert match.matched
        assert match.skill_name == "weather"

    def test_extends_match_shanghai_weather(self):
        """'上海天气' 匹配 shanghai_weather skill（继承 weather）。"""
        match = self.sm.fast_match("上海天气")
        assert match.matched
        assert match.skill_name == "shanghai_weather"

    def test_no_match(self):
        """无匹配时返回 NONE。"""
        from skillify import MatchConfidence

        match = self.sm.fast_match("量子力学原理")
        assert not match.matched
        assert match.confidence == MatchConfidence.NONE

    def test_name_hit_boost(self):
        """Skill name 直接命中时加分（如 'greeting' 出现在输入中）。"""
        match = self.sm.fast_match("打开 greeting")
        assert match.matched
        assert match.skill_name == "greeting"

    def test_latency_recorded(self):
        """匹配结果包含延迟时间。"""
        match = self.sm.fast_match("你好")
        assert match.latency_ms >= 0

    def test_empty_input(self):
        """空输入不匹配任何 skill。"""
        match = self.sm.fast_match("")
        assert not match.matched
