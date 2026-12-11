"""月卡到期提醒插件入口：每日检查循环、当日补发、合并通知与去重落盘。"""

import asyncio
from datetime import date, datetime

from auto_mas_core import BasePlugin, config_manager
from auto_mas_core.notify import Notify, NotifyPayload
from auto_mas_core.utils import UTC8, get_logger

from .api import MonthlyCardApi
from .config import NEVER_NOTIFIED, CardEntry, MonthlyCardConfig
from .reminder import (
    RETRY_INTERVAL_SECONDS,
    CheckOutcome,
    initial_check_delay,
    is_due,
    next_notify_time,
    remaining_days,
    reminder_line,
)

logger = get_logger("月卡提醒")


class MonthlyCardReminderPlugin(MonthlyCardApi, BasePlugin):
    """登记游戏月卡，到期前三天按全局通知渠道提醒续费。

    调度用「定时器 + 短任务」链：检查是限时后台任务，间隔由事件循环定时器等待，
    不长期占用后台任务席位，停用预检（drain）随时可通过。
    """

    config_class = MonthlyCardConfig
    config: MonthlyCardConfig

    def __init__(self, config=None, record=None) -> None:
        super().__init__(config=config, record=record)
        self._timer: asyncio.TimerHandle | None = None
        self._active = False
        self._check_lock = asyncio.Lock()

    async def on_enable(self) -> None:
        """排定首次检查；今日点已过则立即补发。"""
        self._active = True
        delay = initial_check_delay(
            datetime.now(tz=UTC8), self.config.Settings.NotifyTime.time()
        )
        self._schedule(delay)
        logger.info("月卡到期提醒已启用")

    async def on_disable(self) -> None:
        """取消待执行定时器；在途检查任务由宿主任务组回收。"""
        self._active = False
        self._cancel_timer()

    async def on_teardown(self) -> None:
        self._active = False
        self._cancel_timer()

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _schedule(self, delay: float) -> None:
        self._cancel_timer()
        loop = asyncio.get_running_loop()
        self._timer = loop.call_later(max(0.0, delay), self._spawn_check)

    def _spawn_check(self) -> None:
        self._timer = None
        if not self._active:
            return
        handle = self.background_tasks.spawn(
            lambda: self._run_check(), retain_result=False
        )
        if handle is None:
            logger.warning("月卡提醒检查任务未受理，稍后重试")
            self._schedule(RETRY_INTERVAL_SECONDS)

    async def _run_check(self) -> None:
        try:
            outcome = await self.check_and_send()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.opt(exception=error).warning("月卡提醒检查失败，稍后重试")
            outcome = CheckOutcome(retry_seconds=RETRY_INTERVAL_SECONDS)
        if not self._active:
            return
        if outcome.retry_seconds is not None:
            self._schedule(outcome.retry_seconds)
        else:
            now = datetime.now(tz=UTC8)
            next_at = next_notify_time(now, self.config.Settings.NotifyTime.time())
            self._schedule((next_at - now).total_seconds())

    async def check_and_send(self, *, automatic: bool = True) -> CheckOutcome:
        """检查到期月卡并发送一条合并通知。

        Returns:
            检查结果；retry_seconds 非 None 表示需要按该间隔当日重试。
        """
        async with self._check_lock:
            return await self._check_and_send_locked(automatic=automatic)

    async def _check_and_send_locked(self, *, automatic: bool) -> CheckOutcome:
        """串行执行检查，只有自动提醒读取和写入每日送达记录。"""
        config = self.config
        if not config.Settings.Enabled:
            return CheckOutcome()
        now = datetime.now(tz=UTC8)
        due = self._due_entries(now.date(), automatic=automatic)
        if not due:
            return CheckOutcome()
        payload = NotifyPayload(
            title="月卡到期提醒",
            body_title="【月卡到期提醒】",
            text="\n".join(
                reminder_line(game, card.Info.User, remaining, card.Info.Note)
                for game, card, remaining in due
            ),
        )
        # 与游戏活动提醒同一套全局渠道（含系统通知），渠道侧重试 3 次。
        result = await Notify.send_global(
            payload,
            include_system=True,
            empty_policy="skip",
            attempts=3,
            retry_delay=3,
        )
        if not result.succeeded:
            if result.attempted == 0 and not result.failed:
                logger.info("没有已启用的通知渠道，月卡提醒稍后重试")
            else:
                logger.warning(f"月卡提醒发送失败：{'、'.join(result.failed)}")
            return CheckOutcome(
                due_count=len(due), retry_seconds=RETRY_INTERVAL_SECONDS
            )
        if automatic:
            async with config_manager.transaction():
                for _, card, _ in due:
                    card.Notify.LastDate = now
                    await card.commit()
        logger.info(f"月卡到期提醒已发送：{len(due)} 条")
        return CheckOutcome(sent=True, due_count=len(due))

    def _due_entries(
        self, today: date, *, automatic: bool
    ) -> list[tuple[str, CardEntry, int]]:
        """按登记顺序收集今天应提醒的月卡及其当前剩余天数。"""
        due: list[tuple[str, CardEntry, int]] = []
        for game in self.config.Games.values():
            for card in game.Cards.values():
                anchor = card.Info.AnchorDate.date()
                last = card.Notify.LastDate.date()
                last_notify = last if automatic and last > NEVER_NOTIFIED.date() else None
                if is_due(card.Info.Days, anchor, today, last_notify):
                    due.append(
                        (
                            game.Info.Name,
                            card,
                            remaining_days(card.Info.Days, anchor, today),
                        )
                    )
        return due


__all__ = ["MonthlyCardReminderPlugin"]
