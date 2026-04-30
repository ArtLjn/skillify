"""Reminder Store 工具和 Repeat 引擎测试。"""

import json

import pytest

from skillify.io.storage import StorageType, create_storage


@pytest.fixture(autouse=True)
def _storage(tmp_path):
    """每个测试用独立的 SQLite 存储实例，通过 args['_storage'] 注入。"""
    db_path = str(tmp_path / "test_reminder.db")
    return create_storage(StorageType.SQLITE, prefix="rem", db_path=db_path)


def _inject(storage, args: dict) -> dict:
    """给 executor args 注入 _storage。"""
    return {**args, "_storage": storage}


# ── _is_similar 测试 ────────────────────────────────────────────────


class TestIsSimilar:
    """_is_similar 内容相似度判断。"""

    def test_exact_match(self):
        from skills.reminder.scripts.reminder_store import _is_similar
        assert _is_similar("打扫油烟机", "打扫油烟机") is True

    def test_substring_match(self):
        from skills.reminder.scripts.reminder_store import _is_similar
        # 短内容是长内容的子串
        assert _is_similar("打扫油烟机", "打扫厨房油烟机") is True
        assert _is_similar("开会", "下午开会") is True

    def test_keyword_overlap(self):
        from skills.reminder.scripts.reminder_store import _is_similar
        # 共享关键词 ≥ 2
        assert _is_similar("打扫油烟机", "清洗油烟机") is True

    def test_not_similar(self):
        from skills.reminder.scripts.reminder_store import _is_similar
        assert _is_similar("打扫油烟机", "下午开会") is False
        assert _is_similar("跑步", "喝水") is False

    def test_empty_input(self):
        from skills.reminder.scripts.reminder_store import _is_similar
        assert _is_similar("", "打扫油烟机") is False
        assert _is_similar("打扫油烟机", "") is False

    def test_case_insensitive(self):
        from skills.reminder.scripts.reminder_store import _is_similar
        assert _is_similar("Drink Water", "drink water") is True
        assert _is_similar("drink", "DRINK WATER") is True


# ── repeat_engine 测试 ──────────────────────────────────────────────


class TestNextOccurrence:
    """next_occurrence 下次触发时间计算。"""

    def test_daily(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        assert next_occurrence("DAILY", "2026-04-21 08:00") == "2026-04-22 08:00"

    def test_weekday_from_monday(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        # 2026-04-20 是周一
        assert next_occurrence("WEEKDAY", "2026-04-20 08:00") == "2026-04-21 08:00"

    def test_weekday_from_friday(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        # 2026-04-24 是周五
        assert next_occurrence("WEEKDAY", "2026-04-24 08:00") == "2026-04-27 08:00"

    def test_w1_from_monday(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        # 2026-04-20 是周一，下次周一
        assert next_occurrence("W1", "2026-04-20 08:00") == "2026-04-27 08:00"

    def test_w1w3w5_from_monday(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        # 2026-04-20 是周一，下次是周三
        assert next_occurrence("W1W3W5", "2026-04-20 08:00") == "2026-04-22 08:00"

    def test_monthly(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        assert next_occurrence("MONTHLY", "2026-04-15 08:00") == "2026-05-15 08:00"

    def test_monthly_edge_case_jan31(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        # 1月31日 → 2月没有31日，取2月28日
        assert next_occurrence("MONTHLY", "2026-01-31 08:00") == "2026-02-28 08:00"

    def test_no_repeat_returns_same(self):
        from skills.reminder.scripts._repeat_engine import next_occurrence
        assert next_occurrence("", "2026-04-23 08:00") == "2026-04-23 08:00"


class TestExpandRepeat:
    """expand_repeat 展开多次触发时间。"""

    def test_expand_daily(self):
        from skills.reminder.scripts._repeat_engine import expand_repeat
        result = expand_repeat("DAILY", "2026-04-20 08:00", count=3)
        assert result == [
            "2026-04-20 08:00",
            "2026-04-21 08:00",
            "2026-04-22 08:00",
        ]

    def test_expand_weekday(self):
        from skills.reminder.scripts._repeat_engine import expand_repeat
        result = expand_repeat("WEEKDAY", "2026-04-20 08:00", count=5)
        # 周一到周五
        assert len(result) == 5
        assert result[0] == "2026-04-20 08:00"  # 周一
        assert result[4] == "2026-04-24 08:00"  # 周五


# ── reminder_store 工具测试 ─────────────────────────────────────────


class TestReminderCreate:
    """reminder_create 工具。"""

    @pytest.mark.asyncio
    async def test_basic_create(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        })))
        assert result["category"] == "alarm"
        assert result["content"] == "起床"
        assert result["time"] == "2026-04-23 07:00"
        assert result["status"] == "enabled"
        assert result["next_trigger"] == "2026-04-23 07:00"

    @pytest.mark.asyncio
    async def test_create_with_repeat(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "早起跑步",
            "time": "2026-12-25 07:00", "repeat": "DAILY",
        })))
        assert result["repeat"] == "DAILY"
        assert result["next_trigger"] == "2026-12-26 07:00"

    @pytest.mark.asyncio
    async def test_create_with_bell(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床",
            "time": "2026-04-23 07:00", "bell": "gentle",
        })))
        assert result["bell"] == "gentle"

    @pytest.mark.asyncio
    async def test_create_memo_no_time(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "memo", "content": "买菜",
        })))
        assert result["category"] == "memo"
        assert "time" not in result
        assert "next_trigger" not in result

    @pytest.mark.asyncio
    async def test_duplicate_rejected(self, _storage):
        """相同内容 + 相同日期 + 时间差 ≤ 30 分钟 → 精确查重拒绝。"""
        from skills.reminder.scripts.reminder_store import reminder_create
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2099-01-01 09:00",
        }))
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2099-01-01 09:00",
        })))
        assert result["duplicate"] is True
        assert "已经存在相同内容" in result["message"]

    @pytest.mark.asyncio
    async def test_same_content_different_time_allowed(self, _storage):
        """相同内容 + 同一天但时间段不同（如上午 vs 下午）→ 允许创建。"""
        from skills.reminder.scripts.reminder_store import reminder_create
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2026-04-23 09:00",
        }))
        # 下午 14:00，时间差 5 小时 >> 30 分钟
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2026-04-23 14:00",
        })))
        assert "duplicate" not in result
        assert result["content"] == "打扫油烟机"
        assert result["time"] == "2026-04-23 14:00"

    @pytest.mark.asyncio
    async def test_nearby_similar_warned(self, _storage):
        """同一天相邻时间段 + 相似内容 → nearby_duplicate 警告。"""
        from skills.reminder.scripts.reminder_store import reminder_create
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫厨房油烟机",
            "time": "2099-01-01 09:00",
        }))
        # "打扫油烟机" 是 "打扫厨房油烟机" 的子串 → 相似
        # 时间差 20 分钟 ≤ 30 分钟 → 相邻
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2099-01-01 09:20",
        })))
        assert result["nearby_duplicate"] is True
        assert len(result["existing"]) == 1

    @pytest.mark.asyncio
    async def test_nearby_not_similar_ok(self, _storage):
        """同一天相邻时间段但内容不相似 → 正常创建。"""
        from skills.reminder.scripts.reminder_store import reminder_create
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫厨房油烟机",
            "time": "2026-04-23 09:00",
        }))
        # "开会" 和 "打扫厨房油烟机" 不相似
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "开会",
            "time": "2026-04-23 09:15",
        })))
        assert "nearby_duplicate" not in result
        assert result["content"] == "开会"

    @pytest.mark.asyncio
    async def test_nearby_time_gap_too_large(self, _storage):
        """同一天但时间差超过 30 分钟 → 不触发 nearby 警告。"""
        from skills.reminder.scripts.reminder_store import reminder_create
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫厨房油烟机",
            "time": "2026-04-23 09:00",
        }))
        # 时间差 45 分钟 > 30 分钟
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2026-04-23 09:45",
        })))
        assert "nearby_duplicate" not in result

    @pytest.mark.asyncio
    async def test_nearby_disabled_ignored(self, _storage):
        """已禁用的提醒不参与 nearby 检查。"""
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_toggle,
        )
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫厨房油烟机",
            "time": "2026-04-23 09:00",
        })))
        await reminder_toggle(_inject(_storage, {
            "id": created["id"], "status": "disabled",
        }))
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2026-04-23 09:20",
        })))
        assert "nearby_duplicate" not in result

    @pytest.mark.asyncio
    async def test_force_bypass_all_checks(self, _storage):
        """force=true 跳过所有查重检查。"""
        from skills.reminder.scripts.reminder_store import reminder_create
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2026-04-23 09:00",
        }))
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫油烟机",
            "time": "2026-04-23 09:00",
            "force": True,
        })))
        assert result["content"] == "打扫油烟机"


class TestReminderQuery:
    """reminder_query 工具。"""

    @pytest.mark.asyncio
    async def test_query_all(self, _storage):
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_query,
        )
        await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        }))
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "喝水", "time": "2026-04-23 10:00",
        }))
        result = json.loads(await reminder_query(_inject(_storage, {"include_expired": True})))
        assert len(result) == 2

    @pytest.mark.asyncio
    async def test_query_by_keyword(self, _storage):
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_query,
        )
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "打扫厨房油烟机",
            "time": "2026-04-23 10:00",
        }))
        await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        }))
        # 子字符串匹配
        q = _inject(_storage, {"keyword": "油烟机", "include_expired": True})
        result = json.loads(await reminder_query(q))
        assert len(result) == 1
        assert result[0]["content"] == "打扫厨房油烟机"
        # 大小写不敏感（英文场景）
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "Drink Water",
            "time": "2026-04-23 12:00",
        }))
        q = _inject(_storage, {"keyword": "drink", "include_expired": True})
        result = json.loads(await reminder_query(q))
        assert len(result) == 1
        # 无匹配
        q = _inject(_storage, {"keyword": "跑步", "include_expired": True})
        result = json.loads(await reminder_query(q))
        assert len(result) == 0

    @pytest.mark.asyncio
    async def test_query_by_category(self, _storage):
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_query,
        )
        await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        }))
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "喝水", "time": "2026-04-23 10:00",
        }))
        q = _inject(_storage, {"category": "alarm", "include_expired": True})
        result = json.loads(await reminder_query(q))
        assert len(result) == 1
        assert result[0]["content"] == "起床"

    @pytest.mark.asyncio
    async def test_query_by_status(self, _storage):
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_query,
            reminder_toggle,
        )
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        })))
        await reminder_toggle(_inject(_storage, {"id": created["id"]}))
        result = json.loads(await reminder_query(_inject(_storage, {"status": "disabled"})))
        assert len(result) == 1
        assert result[0]["status"] == "disabled"

    @pytest.mark.asyncio
    async def test_query_sorted_by_next_trigger(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_query
        await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "晚起", "time": "2026-04-23 09:00",
        }))
        await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "早起", "time": "2026-04-23 07:00",
        }))
        result = json.loads(await reminder_query(_inject(_storage, {"include_expired": True})))
        assert result[0]["content"] == "早起"
        assert result[1]["content"] == "晚起"


class TestReminderToggle:
    """reminder_toggle 工具。"""

    @pytest.mark.asyncio
    async def test_toggle_disables(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_toggle
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        })))
        result = json.loads(await reminder_toggle(_inject(_storage, {"id": created["id"]})))
        assert result["success"] is True
        assert result["status"] == "disabled"

    @pytest.mark.asyncio
    async def test_toggle_enables(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_toggle
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        })))
        await reminder_toggle(_inject(_storage, {"id": created["id"], "status": "disabled"}))
        result = json.loads(await reminder_toggle(
            _inject(_storage, {"id": created["id"], "status": "enabled"})
        ))
        assert result["status"] == "enabled"

    @pytest.mark.asyncio
    async def test_toggle_with_repeat_recalculates(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_toggle
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "跑步",
            "time": "2026-04-20 07:00", "repeat": "DAILY",
        })))
        await reminder_toggle(_inject(_storage, {"id": created["id"], "status": "disabled"}))
        result = json.loads(await reminder_toggle(_inject(_storage, {
            "id": created["id"], "status": "enabled",
        })))
        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_toggle_not_found(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_toggle
        result = json.loads(await reminder_toggle(_inject(_storage, {"id": "nonexistent"})))
        assert result["success"] is False


class TestReminderDelete:
    """reminder_delete 工具。"""

    @pytest.mark.asyncio
    async def test_delete_existing(self, _storage):
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_delete,
            reminder_query,
        )
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "memo", "content": "临时笔记",
        })))
        result = json.loads(await reminder_delete(_inject(_storage, {"id": created["id"]})))
        assert result["success"] is True
        remaining = json.loads(await reminder_query(_inject(_storage, {})))
        assert len(remaining) == 0

    @pytest.mark.asyncio
    async def test_delete_not_found(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_delete
        result = json.loads(await reminder_delete(_inject(_storage, {"id": "nonexistent"})))
        assert result["success"] is False


class TestReminderReschedule:
    """reminder_reschedule 工具。"""

    @pytest.mark.asyncio
    async def test_reschedule_basic(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_reschedule
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2026-04-23 07:00",
        })))
        result = json.loads(await reminder_reschedule(_inject(_storage, {
            "id": created["id"], "time": "2026-04-23 08:00",
        })))
        assert result["success"] is True
        assert result["updated"]["time"] == "2026-04-23 08:00"
        assert result["updated"]["next_trigger"] == "2026-04-23 08:00"

    @pytest.mark.asyncio
    async def test_reschedule_with_repeat_recalculates(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_reschedule
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "跑步",
            "time": "2026-12-25 07:00", "repeat": "DAILY",
        })))
        # next_trigger 是 DAILY 的下一次 = time + 1天
        assert created["next_trigger"] == "2026-12-26 07:00"
        # 改到 12 月 27 号，next_trigger 应重算
        result = json.loads(await reminder_reschedule(_inject(_storage, {
            "id": created["id"], "time": "2026-12-27 07:00",
        })))
        assert result["success"] is True
        assert result["updated"]["next_trigger"] == "2026-12-28 07:00"

    @pytest.mark.asyncio
    async def test_reschedule_missing_time(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_reschedule
        result = json.loads(await reminder_reschedule(_inject(_storage, {"id": "rem_001"})))
        assert result["success"] is False


class TestReminderChangeRepeat:
    """reminder_change_repeat 工具。"""

    @pytest.mark.asyncio
    async def test_change_repeat(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_change_repeat, reminder_create
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "跑步", "time": "2026-12-25 07:00",
        })))
        result = json.loads(await reminder_change_repeat(_inject(_storage, {
            "id": created["id"], "repeat": "DAILY",
        })))
        assert result["success"] is True
        assert result["updated"]["repeat"] == "DAILY"
        assert result["updated"]["next_trigger"] == "2026-12-26 07:00"

    @pytest.mark.asyncio
    async def test_change_repeat_missing_param(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_change_repeat
        result = json.loads(await reminder_change_repeat(_inject(_storage, {"id": "rem_001"})))
        assert result["success"] is False

    @pytest.mark.asyncio
    async def test_change_repeat_clear_repeat(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_change_repeat, reminder_create
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "跑步",
            "time": "2026-04-20 07:00", "repeat": "DAILY",
        })))
        assert created["repeat"] == "DAILY"
        # 清除重复：传空字符串
        result = json.loads(await reminder_change_repeat(_inject(_storage, {
            "id": created["id"], "repeat": "",
        })))
        assert result["success"] is True
        assert result["updated"]["repeat"] == ""
        assert result["updated"]["next_trigger"] == "2026-04-20 07:00"


class TestReminderRename:
    """reminder_rename 工具。"""

    @pytest.mark.asyncio
    async def test_rename_content(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_rename
        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "喝水", "time": "2026-04-23 10:00",
        })))
        result = json.loads(await reminder_rename(_inject(_storage, {
            "id": created["id"], "content": "喝咖啡",
        })))
        assert result["success"] is True
        assert result["updated"]["content"] == "喝咖啡"
        # 时间不应改变
        assert result["updated"]["time"] == "2026-04-23 10:00"

    @pytest.mark.asyncio
    async def test_rename_missing_content(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_rename
        result = json.loads(await reminder_rename(_inject(_storage, {"id": "rem_001"})))
        assert result["success"] is False


# ── 过期过滤测试 ──────────────────────────────────────────────────────


class TestExpiredFilter:
    """过期提醒的自动过滤和 lazy 清理。"""

    @pytest.mark.asyncio
    async def test_query_filters_expired_by_default(self, _storage):
        """默认查询不返回已过期的一次性提醒。"""
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_query

        # 创建一条过期提醒（3 天前，远超 1 小时安全余量）
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "过期提醒", "time": "2020-01-01 09:00",
        }))
        # 创建一条未过期提醒
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "有效提醒", "time": "2030-01-01 09:00",
        }))

        result = json.loads(await reminder_query(_inject(_storage, {})))
        contents = [r["content"] for r in result]
        assert "有效提醒" in contents
        assert "过期提醒" not in contents

    @pytest.mark.asyncio
    async def test_query_include_expired_shows_all(self, _storage):
        """传 include_expired=true 时返回过期记录。"""
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_query

        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "过期提醒", "time": "2020-01-01 09:00",
        }))

        result = json.loads(await reminder_query(_inject(_storage, {"include_expired": True})))
        contents = [r["content"] for r in result]
        assert "过期提醒" in contents

    @pytest.mark.asyncio
    async def test_repeat_not_expired(self, _storage):
        """带 repeat 的提醒即使 next_trigger 过去也不算过期。"""
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_query

        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "每日跑步",
            "time": "2020-01-01 08:00", "repeat": "DAILY",
        }))

        result = json.loads(await reminder_query(_inject(_storage, {})))
        contents = [r["content"] for r in result]
        assert "每日跑步" in contents

    @pytest.mark.asyncio
    async def test_memo_not_expired(self, _storage):
        """memo 无 next_trigger，永不过期。"""
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_query

        await reminder_create(_inject(_storage, {
            "category": "memo", "content": "记住密码",
        }))

        result = json.loads(await reminder_query(_inject(_storage, {})))
        contents = [r["content"] for r in result]
        assert "记住密码" in contents

    @pytest.mark.asyncio
    async def test_create_skips_expired_in_dedup(self, _storage):
        """过期记录不参与查重，允许在相同时间创建新提醒。"""
        from skills.reminder.scripts.reminder_store import reminder_create

        # 先创建一条过期提醒
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "喝水", "time": "2020-01-01 10:00",
        }))
        # 相同内容 + 相同时间再创建，不应被查重拦截
        result = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "喝水", "time": "2020-01-01 10:00",
        })))
        assert "duplicate" not in result

    @pytest.mark.asyncio
    async def test_disabled_not_expired(self, _storage):
        """disabled 状态的提醒不算过期，不会被过滤。"""
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_query,
            reminder_toggle,
        )

        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "已关闭提醒", "time": "2020-01-01 09:00",
        }))
        # 关闭
        await reminder_toggle(_inject(_storage, {"id": "rem_001"}))

        result = json.loads(await reminder_query(_inject(_storage, {})))
        contents = [r["content"] for r in result]
        assert "已关闭提醒" in contents


# ── DISPATCH 结构化分发测试 ────────────────────────────────────────────


def _make_execute_fn(storage):
    """构建 dispatch 需要的 execute_fn，注入 _storage。"""

    async def execute_fn(tool_name: str, args: dict) -> str:
        from skills.reminder.scripts.reminder_store import EXECUTORS
        executor = EXECUTORS.get(tool_name)
        if not executor:
            return json.dumps({"error": f"未知工具: {tool_name}"})
        merged = {**args, "_storage": storage}
        return await executor(merged)

    return execute_fn


class TestDispatch:
    """reminder_dispatch 结构化参数分发。"""

    @pytest.mark.asyncio
    async def test_dispatch_create_basic(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_dispatch

        result = await reminder_dispatch(
            {
                "action": "create", "category": "alarm",
                "content": "起床", "time": "2030-01-01 07:00",
            },
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "起床" in result["reply"]
        assert result["metadata"]["category"] == "alarm"

    @pytest.mark.asyncio
    async def test_dispatch_create_with_repeat(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_dispatch

        result = await reminder_dispatch(
            {
                "action": "create", "category": "reminder",
                "content": "跑步", "time": "2030-01-01 08:00",
                "repeat": "DAILY",
            },
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "每天" in result["reply"]
        assert result["metadata"]["repeat"] == "DAILY"

    @pytest.mark.asyncio
    async def test_dispatch_create_memo(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_dispatch

        result = await reminder_dispatch(
            {"action": "create", "category": "memo", "content": "买菜"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "记住" in result["reply"]

    @pytest.mark.asyncio
    async def test_dispatch_query_all(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_dispatch

        await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2030-01-01 07:00",
        }))
        result = await reminder_dispatch(
            {"action": "query"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "1 条提醒" in result["reply"]
        assert len(result["metadata"]["items"]) == 1

    @pytest.mark.asyncio
    async def test_dispatch_query_empty(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_dispatch

        result = await reminder_dispatch(
            {"action": "query"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "没有" in result["reply"]

    @pytest.mark.asyncio
    async def test_dispatch_delete_by_keyword(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_dispatch

        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "拿快递", "time": "2030-01-01 16:00",
        })))
        result = await reminder_dispatch(
            {"action": "delete", "keyword": "快递"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "删除" in result["reply"]
        assert result["metadata"]["id"] == created["id"]

    @pytest.mark.asyncio
    async def test_dispatch_delete_by_id(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_dispatch

        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "开会", "time": "2030-01-01 14:00",
        })))
        result = await reminder_dispatch(
            {"action": "delete", "id": created["id"]},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "删除" in result["reply"]

    @pytest.mark.asyncio
    async def test_dispatch_keyword_no_match(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_dispatch

        result = await reminder_dispatch(
            {"action": "delete", "keyword": "不存在的内容"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "failed"
        assert "未找到" in result["reply"]

    @pytest.mark.asyncio
    async def test_dispatch_keyword_multiple_matches(self, _storage):
        from skills.reminder.scripts.reminder_store import (
            reminder_create,
            reminder_dispatch,
            reminder_query,
        )

        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "开会A", "time": "2030-01-01 10:00",
        }))
        await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "开会B", "time": "2030-01-01 14:00",
        }))
        result = await reminder_dispatch(
            {"action": "delete", "keyword": "开会"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "已删除 2 条" in result["reply"]
        assert "开会A" in result["reply"]
        assert "开会B" in result["reply"]
        # 验证确实已删除
        query_result = await reminder_query(
            _inject(_storage, {"keyword": "开会"})
        )
        remaining = json.loads(query_result)
        assert len(remaining) == 0

    @pytest.mark.asyncio
    async def test_dispatch_toggle_by_keyword(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_dispatch

        await reminder_create(_inject(_storage, {
            "category": "alarm", "content": "起床", "time": "2030-01-01 07:00",
        }))
        result = await reminder_dispatch(
            {"action": "toggle", "keyword": "起床"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "禁用" in result["reply"]

    @pytest.mark.asyncio
    async def test_dispatch_reschedule_by_id(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_dispatch

        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "跑步", "time": "2030-01-01 07:00",
        })))
        result = await reminder_dispatch(
            {"action": "reschedule", "id": created["id"], "time": "2030-01-05 08:00"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "时间" in result["reply"]

    @pytest.mark.asyncio
    async def test_dispatch_rename(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_create, reminder_dispatch

        created = json.loads(await reminder_create(_inject(_storage, {
            "category": "reminder", "content": "喝水", "time": "2030-01-01 10:00",
        })))
        result = await reminder_dispatch(
            {"action": "rename", "id": created["id"], "content": "喝咖啡"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "success"
        assert "内容" in result["reply"]

    @pytest.mark.asyncio
    async def test_dispatch_unknown_action(self, _storage):
        from skills.reminder.scripts.reminder_store import reminder_dispatch

        result = await reminder_dispatch(
            {"action": "fly_to_moon"},
            _make_execute_fn(_storage),
        )
        assert result["status"] == "failed"
        assert "未知操作" in result["reply"]
