"""日历工具测试。"""

import asyncio
import json
from datetime import date

import pytest

from skillify.tools.builtin import ToolRegistry, load_tools_from_dir


@pytest.fixture(scope="session")
def registry():
    """加载 calendar_store 工具组（session 级别，避免重复加载导致模块缓存冲突）。"""
    reg = ToolRegistry()
    load_tools_from_dir("skills/calendar/scripts", reg)
    return reg


def _run(async_fn, *args):
    """同步运行异步函数。"""
    return asyncio.get_event_loop().run_until_complete(async_fn(*args))


# ── calendar_date_info 测试 ─────────────────────────────────────


class TestCalendarDateInfo:

    def test_today_default(self, registry):
        """不传 date 时默认查询今天。"""
        result = json.loads(_run(registry.execute, "calendar_date_info", {}))
        today = date.today()
        assert result["solar"]["year"] == today.year
        assert result["solar"]["month"] == today.month
        assert result["solar"]["day"] == today.day
        assert result["solar"]["weekday"] != ""
        assert result["lunar"]["month_cn"] != ""
        assert result["lunar"]["day_cn"] != ""
        assert result["zodiac"]["shengxiao"] != ""
        assert result["zodiac"]["tiangan_dizhi"] != ""
        assert result["constellation"] != ""
        assert "next_jieqi" in result

    def test_specific_date(self, registry):
        """查询指定日期。"""
        result = json.loads(_run(registry.execute, "calendar_date_info", {"date": "2026-04-21"}))
        assert result["solar"]["year"] == 2026
        assert result["solar"]["month"] == 4
        assert result["solar"]["day"] == 21
        assert result["solar"]["weekday"] == "星期二"
        assert result["solar"]["is_leap_year"] is False

    def test_leap_year(self, registry):
        """闰年判断。"""
        r1 = json.loads(_run(registry.execute, "calendar_date_info", {"date": "2004-01-01"}))
        assert r1["solar"]["is_leap_year"] is True

        r2 = json.loads(_run(registry.execute, "calendar_date_info", {"date": "2023-01-01"}))
        assert r2["solar"]["is_leap_year"] is False

    def test_zodiac_and_constellation(self, registry):
        """生肖和星座查询。"""
        result = json.loads(_run(registry.execute, "calendar_date_info", {"date": "2004-07-01"}))
        assert result["zodiac"]["shengxiao"] == "猴"
        assert result["zodiac"]["tiangan_dizhi"] == "甲申"
        assert result["constellation"] == "巨蟹"

    def test_birth_date_age(self, registry):
        """出生日期计算年龄。"""
        result = json.loads(_run(registry.execute, "calendar_date_info", {
            "date": "2004-07-01",
            "birth_date": "2004-07-01",
        }))
        today = date.today()
        expected_age = today.year - 2004
        if (today.month, today.day) < (7, 1):
            expected_age -= 1
        assert result["age"] == expected_age

    def test_no_birth_date_no_age(self, registry):
        """不传 birth_date 时 age 为 None。"""
        result = json.loads(_run(registry.execute, "calendar_date_info", {"date": "2004-01-01"}))
        assert result["age"] is None


# ── calendar_days_until 测试 ──────────────────────────────────────


class TestCalendarDaysUntil:

    def test_solar_festival(self, registry):
        """公历节日查询。"""
        result = json.loads(_run(registry.execute, "calendar_days_until", {"festival": "劳动节"}))
        assert result["target"] == "劳动节"
        assert result["target_date"] == "2026-05-01"
        assert result["days"] >= 0

    def test_lunar_festival(self, registry):
        """农历节日查询。"""
        result = json.loads(_run(registry.execute, "calendar_days_until", {"festival": "春节"}))
        assert result["target"] == "春节"
        assert result["is_past"] is False

    def test_specific_date(self, registry):
        """具体日期查询。"""
        result = json.loads(_run(registry.execute, "calendar_days_until", {"date": "2026-12-25"}))
        assert result["target"] == "2026-12-25"
        assert result["days"] > 0
        assert result["is_past"] is False

    def test_past_date(self, registry):
        """过去的日期返回 is_past=true。"""
        result = json.loads(_run(registry.execute, "calendar_days_until", {"date": "2020-01-01"}))
        assert result["is_past"] is True
        assert result["days"] > 0

    def test_unknown_festival(self, registry):
        """未知节日返回错误。"""
        result = json.loads(_run(
            registry.execute, "calendar_days_until", {"festival": "不存在的节日"},
        ))
        assert "error" in result

    def test_no_params(self, registry):
        """不传参数返回错误。"""
        result = json.loads(_run(registry.execute, "calendar_days_until", {}))
        assert "error" in result


# ── calendar_constellation_info 测试 ───────────────────────────────


class TestCalendarConstellationInfo:

    def test_by_name(self, registry):
        """按名称查询星座。"""
        result = json.loads(_run(registry.execute, "calendar_constellation_info", {
            "constellation": "金牛座",
        }))
        assert result["constellation"] == "金牛座"
        assert result["eng_name"] == "Taurus"
        assert result["date_range"]["start"] == "04-20"
        assert result["date_range"]["end"] == "05-20"
        assert result["element"] == "土象"
        assert "traits" in result

    def test_by_short_name(self, registry):
        """按短名查询星座（不带"座"字）。"""
        result = json.loads(_run(registry.execute, "calendar_constellation_info", {
            "constellation": "巨蟹",
        }))
        assert result["constellation"] == "巨蟹座"

    def test_by_english_name(self, registry):
        """按英文名查询星座。"""
        result = json.loads(_run(registry.execute, "calendar_constellation_info", {
            "constellation": "Leo",
        }))
        assert result["constellation"] == "狮子座"

    def test_by_date(self, registry):
        """按日期反查星座。"""
        result = json.loads(_run(registry.execute, "calendar_constellation_info", {
            "date": "2004-07-01",
        }))
        assert result["constellation"] == "巨蟹座"

    def test_unknown_constellation(self, registry):
        """未知星座返回错误。"""
        result = json.loads(_run(registry.execute, "calendar_constellation_info", {
            "constellation": "不存在座",
        }))
        assert "error" in result

    def test_no_params(self, registry):
        """不传参数返回错误。"""
        result = json.loads(_run(registry.execute, "calendar_constellation_info", {}))
        assert "error" in result


# ── calendar_historical_events 测试 ────────────────────────────────


class TestCalendarHistoricalEvents:

    def test_default_today(self, registry):
        """不传 date 时默认查询今天。"""
        result = json.loads(_run(registry.execute, "calendar_historical_events", {}))
        assert "date" in result
        assert "total" in result
        assert "events" in result

    def test_specific_date(self, registry):
        """查询指定日期。"""
        result = json.loads(_run(registry.execute, "calendar_historical_events", {
            "date": "04-21",
        }))
        assert result["date"] == "04-21"
        assert isinstance(result["events"], list)

    def test_full_date_format(self, registry):
        """支持 YYYY-MM-DD 格式。"""
        result = json.loads(_run(registry.execute, "calendar_historical_events", {
            "date": "2026-04-21",
        }))
        assert result["date"] == "04-21"

    def test_limit(self, registry):
        """limit 参数限制返回数量。"""
        result = json.loads(_run(registry.execute, "calendar_historical_events", {
            "date": "04-21",
            "limit": 2,
        }))
        assert len(result["events"]) <= 2

    def test_limit_max_10(self, registry):
        """limit 最大为 10。"""
        result = json.loads(_run(registry.execute, "calendar_historical_events", {
            "limit": 100,
        }))
        assert len(result["events"]) <= 10


# ── Dispatch 测试 ─────────────────────────────────────────────────


class TestCalendarDispatch:

    def test_date_info_dispatch(self, registry):
        """dispatch date_info action。"""
        dispatch_fn = registry.get_dispatch(["calendar_store"])
        result = asyncio.get_event_loop().run_until_complete(
            dispatch_fn({"action": "date_info", "date": "2026-04-21"}, registry.execute)
        )
        assert result["status"] == "success"
        assert "2026" in result["reply"]
        assert "丙午" in result["reply"]

    def test_days_until_dispatch(self, registry):
        """dispatch days_until action。"""
        dispatch_fn = registry.get_dispatch(["calendar_store"])
        result = asyncio.get_event_loop().run_until_complete(
            dispatch_fn({"action": "days_until", "festival": "劳动节"}, registry.execute)
        )
        assert result["status"] == "success"
        assert "劳动节" in result["reply"]

    def test_unknown_action(self, registry):
        """未知 action 返回 failed。"""
        dispatch_fn = registry.get_dispatch(["calendar_store"])
        result = asyncio.get_event_loop().run_until_complete(
            dispatch_fn({"action": "not_exist"}, registry.execute)
        )
        assert result["status"] == "failed"


# ── calendar_time_info 测试 ─────────────────────────────────────────


class TestCalendarTimeInfo:
    """calendar_time_info 时区查询测试。"""

    def test_local_time_no_params(self, registry):
        """无参数返回本地当前时间。"""
        result = json.loads(_run(registry.execute, "calendar_time_info", {}))
        assert "local_time" in result
        assert "weekday" in result
        # 格式校验: YYYY-MM-DD HH:MM:SS
        assert len(result["local_time"]) == 19

    def test_single_timezone(self, registry):
        """查询单时区当前时间。"""
        result = json.loads(_run(registry.execute, "calendar_time_info", {
            "timezone": "Asia/Shanghai",
            "city": "北京",
        }))
        assert result["city"] == "北京"
        assert result["timezone"] == "Asia/Shanghai"
        assert "current_time" in result
        assert result["utc_offset_hours"] == 8
        assert "weekday" in result

    def test_timezone_diff(self, registry):
        """计算两个时区的时差。"""
        result = json.loads(_run(registry.execute, "calendar_time_info", {
            "city": "北京",
            "timezone": "Asia/Shanghai",
            "city2": "纽约",
            "timezone2": "America/New_York",
        }))
        assert "diff_hours" in result
        assert "diff_desc" in result
        assert result["city1"] == "北京"
        assert result["city2"] == "纽约"
        # 夏令时时差 12h，冬令时 13h
        assert result["diff_hours"] in (12, 13)

    def test_invalid_timezone(self, registry):
        """无效时区名返回错误。"""
        result = json.loads(_run(registry.execute, "calendar_time_info", {
            "timezone": "Invalid/Zone",
        }))
        assert "error" in result

    def test_no_timezone_with_city(self, registry):
        """有 city 无 timezone 返回提示。"""
        result = json.loads(_run(registry.execute, "calendar_time_info", {
            "city": "东京",
        }))
        assert "error" in result
        assert "timezone" in result["error"]

    def test_invalid_timezone2(self, registry):
        """第二个时区无效返回错误。"""
        result = json.loads(_run(registry.execute, "calendar_time_info", {
            "timezone": "Asia/Shanghai",
            "timezone2": "Mars/Olympus",
        }))
        assert "error" in result

    def test_time_info_dispatch(self, registry):
        """dispatch time_info action。"""
        dispatch_fn = registry.get_dispatch(["calendar_store"])
        result = asyncio.get_event_loop().run_until_complete(
            dispatch_fn(
                {"action": "time_info", "timezone": "Asia/Tokyo", "city": "东京"},
                registry.execute,
            )
        )
        assert result["status"] == "success"
        assert "东京" in result["reply"]
