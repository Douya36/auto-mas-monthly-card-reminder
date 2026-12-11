"""月卡倒计时与提醒消息的纯逻辑：只依赖标准库，不触碰宿主与配置框架。"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

# 只在剩余 3/2/1 天提醒；到期当天（剩余 0）不再打扰。
REMIND_WINDOW_DAYS = 3
# 发送失败后的当日重试间隔，对齐游戏活动提醒的节奏。
RETRY_INTERVAL_SECONDS = 10 * 60


@dataclass(frozen=True)
class CheckOutcome:
    """一次检查的结果：供循环决定重试、供接口向用户报告。"""

    sent: bool = False
    due_count: int = 0
    retry_seconds: int | None = None


def remaining_days(days: int, anchor: date, today: date) -> int:
    """按自然日倒数：填写天数减去基准日到今天的实际天数。"""
    return days - (today - anchor).days


def is_due(days: int, anchor: date, today: date, last_notify: date | None) -> bool:
    """是否应在今天提醒：处于最后三天窗口，且今天尚未成功提醒过。"""
    remaining = remaining_days(days, anchor, today)
    return 1 <= remaining <= REMIND_WINDOW_DAYS and last_notify != today


def reminder_line(game: str, user: str, remaining: int, note: str) -> str:
    """单条提醒行：【游戏|用户|剩余天数|备注】；备注为空时省略末段。"""
    parts = [game, user, f"{remaining}天"]
    if note:
        parts.append(note)
    return "【" + "|".join(parts) + "】"


def next_notify_time(now: datetime, notify_time: time) -> datetime:
    """下一个严格晚于 now 的每日提醒时刻；今天的点已过则取明天。"""
    candidate = datetime.combine(now.date(), notify_time, tzinfo=now.tzinfo)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def initial_check_delay(now: datetime, notify_time: time) -> float:
    """启用时距首次检查的秒数；今日点已过则立即检查（当日补发）。"""
    today_at = datetime.combine(now.date(), notify_time, tzinfo=now.tzinfo)
    return max(0.0, (today_at - now).total_seconds())


__all__ = [
    "REMIND_WINDOW_DAYS",
    "RETRY_INTERVAL_SECONDS",
    "CheckOutcome",
    "initial_check_delay",
    "is_due",
    "next_notify_time",
    "remaining_days",
    "reminder_line",
]
