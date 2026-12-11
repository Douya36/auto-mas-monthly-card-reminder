"""调度生命周期：启用不长期占用后台席位，补发以短任务执行，停用可回收。

可达故障回归：无限循环占住后台任务席位会让宿主停用预检（drain）永远拒绝。
"""

import asyncio
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from auto_mas_core.notify import DispatchResult, Notify
from auto_mas_core.utils import UTC8
from monthly_card_reminder.config import CardEntry, GameEntry, MonthlyCardConfig
from monthly_card_reminder.plugin import MonthlyCardReminderPlugin

from app.core.background_tasks import BackgroundTaskManager


async def _config_with_card(tmp_path, notify_time: datetime):
    config = MonthlyCardConfig.build(file=tmp_path / "monthly_card_reminder.yaml")
    await config.activate()
    config.Settings.NotifyTime = notify_time
    await config.commit()
    game_uid = config.Games.add(GameEntry, payload={"Info": {"Name": "明日方舟"}})
    await config.Games.commit()
    game = config.Games[game_uid]
    card_uid = game.Cards.add(CardEntry, payload={"Info": {"User": "逗芽", "Days": 3}})
    await game.Cards.commit()
    return config, game_uid, card_uid


def _stub_notify(monkeypatch) -> list:
    sent: list = []

    async def fake_send(payload, **kwargs):
        sent.append(payload)
        return DispatchResult(
            attempted=1, succeeded=("测试渠道",), succeeded_ids=("test",)
        )

    monkeypatch.setattr(Notify, "send_global", fake_send)
    return sent


@pytest.mark.asyncio
async def test_catch_up_delivers_as_bounded_task_and_disable_reclaims(
    tmp_path, monkeypatch
):
    # 提醒时间设为今日已过点 → 启用即补发。
    config, game_uid, card_uid = await _config_with_card(
        tmp_path, datetime(2000, 1, 1, 0, 0, tzinfo=UTC8)
    )
    sent = _stub_notify(monkeypatch)
    group = BackgroundTaskManager.register_group(
        f"test:monthly:{uuid4()}", max_running=2, max_retained=4
    )
    plugin = MonthlyCardReminderPlugin(config=config)
    plugin.bind_background_tasks(group)
    try:
        await plugin.on_enable()
        card = config.Games[game_uid].Cards[card_uid]
        today = datetime.now(tz=UTC8).date()
        for _ in range(200):
            if card.Notify.LastDate.date() == today:
                break
            await asyncio.sleep(0.02)
        assert len(sent) == 1
        assert card.Notify.LastDate.date() == today
        # 补发完成后无运行中任务：下一轮由定时器等待，停用预检可通过。
        assert await group.drain(timeout=0) is True
        await plugin.on_disable()
        assert await BackgroundTaskManager.unregister_group(group) is True
    finally:
        plugin._active = False
        plugin._cancel_timer()
        await BackgroundTaskManager.unregister_group(group)


@pytest.mark.asyncio
async def test_enable_before_checkpoint_spawns_no_task(tmp_path, monkeypatch):
    # 提醒时间设为两小时后 → 启用只排定时器，不产生后台任务。
    future = datetime.now(tz=UTC8) + timedelta(hours=2)
    config, _, _ = await _config_with_card(
        tmp_path, datetime(2000, 1, 1, future.hour, future.minute, tzinfo=UTC8)
    )
    sent = _stub_notify(monkeypatch)
    group = BackgroundTaskManager.register_group(
        f"test:monthly:{uuid4()}", max_running=2, max_retained=4
    )
    plugin = MonthlyCardReminderPlugin(config=config)
    plugin.bind_background_tasks(group)
    try:
        await plugin.on_enable()
        await asyncio.sleep(0.1)
        assert sent == []
        assert await group.drain(timeout=0) is True
        await plugin.on_disable()
        assert await BackgroundTaskManager.unregister_group(group) is True
    finally:
        plugin._active = False
        plugin._cancel_timer()
        await BackgroundTaskManager.unregister_group(group)
