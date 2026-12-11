"""倒计时、提醒窗口、消息格式与下次提醒时刻的纯逻辑契约。"""

from datetime import date, datetime, time, timedelta, timezone

import pytest
from monthly_card_reminder.reminder import (
    initial_check_delay,
    is_due,
    next_notify_time,
    remaining_days,
    reminder_line,
)

UTC8 = timezone(timedelta(hours=8))
TODAY = date(2026, 12, 10)


def test_remaining_counts_down_by_calendar_day():
    assert remaining_days(30, TODAY, TODAY) == 30
    assert remaining_days(30, TODAY, date(2026, 12, 13)) == 27
    assert remaining_days(3, TODAY, date(2026, 12, 13)) == 0


@pytest.mark.parametrize(
    ("days", "expected"),
    [(4, False), (3, True), (2, True), (1, True), (0, False)],
)
def test_due_window_is_last_three_days(days: int, expected: bool):
    assert is_due(days, TODAY, TODAY, None) is expected


def test_same_day_dedup_blocks_second_reminder():
    assert is_due(3, TODAY, TODAY, TODAY) is False
    assert is_due(3, TODAY, TODAY, TODAY - timedelta(days=1)) is True


def test_reminder_line_format():
    assert (
        reminder_line("明日方舟", "逗芽", 3, "官服大号")
        == "【明日方舟|逗芽|3天|官服大号】"
    )
    assert reminder_line("明日方舟", "逗芽", 3, "") == "【明日方舟|逗芽|3天】"


@pytest.mark.parametrize(
    ("hour", "expected_day"),
    [(8, TODAY), (9, TODAY + timedelta(days=1)), (19, TODAY + timedelta(days=1))],
)
def test_next_notify_time_is_strictly_future(hour: int, expected_day: date):
    now = datetime(2026, 12, 10, hour, 0, tzinfo=UTC8)
    assert next_notify_time(now, time(9, 0)) == datetime(
        expected_day.year, expected_day.month, expected_day.day, 9, 0, tzinfo=UTC8
    )


def test_initial_check_delay_catches_up_same_day():
    before = datetime(2026, 12, 10, 8, 0, tzinfo=UTC8)
    assert initial_check_delay(before, time(9, 0)) == 3600
    past = datetime(2026, 12, 10, 19, 0, tzinfo=UTC8)
    assert initial_check_delay(past, time(9, 0)) == 0
