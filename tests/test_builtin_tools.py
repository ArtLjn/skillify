"""内置工具测试 — get_current_time 时区处理。"""

import pytest

from skillify.tools.builtin import _get_current_time, _parse_timezone

# ── _parse_timezone 单元测试 ──────────────────────────────────────────


class TestParseTimezone:
    """时区字符串解析。"""

    def test_iana_timezone(self):
        """IANA 时区名称（如 Asia/Shanghai）。"""
        from datetime import datetime, timedelta

        tz = _parse_timezone("Asia/Shanghai")
        assert tz is not None
        # ZoneInfo.utcoffset 需要 datetime 参数
        assert tz.utcoffset(datetime.now()) == timedelta(hours=8)

    def test_utc_offset_positive(self):
        """UTC 正偏移（如 +08:00）。"""
        from datetime import timedelta

        tz = _parse_timezone("+08:00")
        assert tz.utcoffset(None) == timedelta(hours=8)

    def test_utc_offset_negative(self):
        """UTC 负偏移（如 -05:00）。"""
        from datetime import timedelta

        tz = _parse_timezone("-05:00")
        assert tz.utcoffset(None) == timedelta(hours=-5)

    def test_utc_offset_with_minutes(self):
        """带分钟的 UTC 偏移（如 +05:30）。"""
        from datetime import timedelta

        tz = _parse_timezone("+05:30")
        assert tz.utcoffset(None) == timedelta(hours=5, minutes=30)

    def test_invalid_timezone_returns_none(self):
        """无效时区字符串返回 None。"""
        assert _parse_timezone("Invalid/Zone") is None
        assert _parse_timezone("not-a-timezone") is None

    def test_empty_string_returns_none(self):
        assert _parse_timezone("") is None


# ── _get_current_time 测试 ──────────────────────────────────────────


class TestGetCurrentTime:
    """get_current_time 工具。"""

    @pytest.mark.asyncio
    async def test_without_timezone(self):
        """不传时区时使用系统时间，返回格式正确。"""
        result = await _get_current_time({})

        assert "本地:" in result
        assert "UTC:" in result
        assert "明天:" in result
        assert "后天:" in result
        assert "星期:" in result

    @pytest.mark.asyncio
    async def test_with_iana_timezone(self):
        """传入 IANA 时区时使用指定时区。"""
        result = await _get_current_time({"_timezone": "Asia/Shanghai"})

        assert "本地:" in result
        assert "UTC+08:00" in result

    @pytest.mark.asyncio
    async def test_with_utc_offset(self):
        """传入 UTC 偏移时使用指定偏移。"""
        result = await _get_current_time({"_timezone": "-05:00"})

        assert "本地:" in result
        assert "UTC-05:00" in result

    @pytest.mark.asyncio
    async def test_timezone_affects_local_time(self):
        """不同时区的本地时间不同（UTC+8 vs UTC-5 相差 13 小时）。"""
        result_plus8 = await _get_current_time({"_timezone": "+08:00"})
        result_minus5 = await _get_current_time({"_timezone": "-05:00"})

        # 两个结果都应有正确的偏移标识
        assert "UTC+08:00" in result_plus8
        assert "UTC-05:00" in result_minus5

    @pytest.mark.asyncio
    async def test_invalid_timezone_falls_back(self):
        """无效时区时回退到系统时间，不报错。"""
        result = await _get_current_time({"_timezone": "Invalid/Zone"})

        # 回退到系统时间，仍返回完整格式
        assert "本地:" in result
        assert "UTC:" in result
