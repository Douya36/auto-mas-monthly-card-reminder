"""提醒引擎行为：窗口筛选、合并发送、当日去重、失败重试与送达状态落盘。

通知只在 Notify.send_global 边界注入替身，筛选、去重、事务与持久化走真实实现。
"""

from datetime import datetime, time
from uuid import UUID

import pytest
from auto_mas_core import config_manager
from auto_mas_core.notify import DispatchResult, Notify, NotifyPayload
from auto_mas_core.utils import UTC8
from monthly_card_reminder.config import (
    NEVER_NOTIFIED,
    CardEntry,
    GameEntry,
    MonthlyCardConfig,
)
from monthly_card_reminder.plugin import MonthlyCardReminderPlugin
from monthly_card_reminder.reminder import RETRY_INTERVAL_SECONDS

# 游戏、用户、填写天数、备注；基准日默认为今天，天数即当前剩余。
SAMPLE_CARDS = [
    ("明日方舟", "逗芽", 3, "官服大号"),
    ("明日方舟", "逗影", 2, ""),
    ("原神", "逗雅", 1, "小号"),
    ("崩坏：星穹铁道", "逗花", 4, ""),
    ("碧蓝航线", "逗渣", 0, ""),
]
EXPECTED_TEXT = (
    "【明日方舟|逗芽|3天|官服大号】\n【明日方舟|逗影|2天】\n【原神|逗雅|1天|小号】"
)


async def _make_config(tmp_path, cards) -> MonthlyCardConfig:
    config = MonthlyCardConfig.build(file=tmp_path / "monthly_card_reminder.yaml")
    await config.activate()
    games: dict[str, UUID] = {}
    for game_name, user, days, note in cards:
        if game_name not in games:
            games[game_name] = config.Games.add(
                GameEntry, payload={"Info": {"Name": game_name}}
            )
            await config.Games.commit()
        game = config.Games[games[game_name]]
        game.Cards.add(
            CardEntry, payload={"Info": {"User": user, "Days": days, "Note": note}}
        )
        await game.Cards.commit()
    return config


def _stub_notify(monkeypatch, results: list[DispatchResult]) -> list[NotifyPayload]:
    sent: list[NotifyPayload] = []

    async def fake_send(payload: NotifyPayload, **kwargs) -> DispatchResult:
        sent.append(payload)
        return (
            results.pop(0)
            if results
            else DispatchResult(
                attempted=1, succeeded=("测试渠道",), succeeded_ids=("test",)
            )
        )

    monkeypatch.setattr(Notify, "send_global", fake_send)
    return sent


def _card(config: MonthlyCardConfig, user: str) -> CardEntry:
    for game in config.Games.values():
        for card in game.Cards.values():
            if card.Info.User == user:
                return card
    raise AssertionError(f"月卡不存在：{user}")


@pytest.mark.asyncio
async def test_window_merge_dedup_and_persisted_delivery(tmp_path, monkeypatch):
    config = await _make_config(tmp_path, SAMPLE_CARDS)
    sent = _stub_notify(monkeypatch, [])
    plugin = MonthlyCardReminderPlugin(config=config)

    outcome = await plugin.check_and_send()
    assert outcome.sent is True
    assert outcome.due_count == 3
    assert outcome.retry_seconds is None
    assert len(sent) == 1
    assert sent[0].title == "月卡到期提醒"
    assert sent[0].text == EXPECTED_TEXT

    # 当日第二次检查不再发送（去重契约）。
    again = await plugin.check_and_send()
    assert again.sent is False
    assert again.retry_seconds is None
    assert len(sent) == 1

    # 送达状态真实落盘：重载后仍不重发，未到期记录保持从未提醒。
    await config_manager.flush()
    config_manager.unregister_root(config)
    reloaded = MonthlyCardConfig.build(file=tmp_path / "monthly_card_reminder.yaml")
    await reloaded.activate()
    assert reloaded.Settings.Enabled is True
    assert reloaded.Settings.NotifyTime.time() == time(9, 0)
    today = datetime.now(tz=UTC8).date()
    for user in ("逗芽", "逗影", "逗雅"):
        assert _card(reloaded, user).Notify.LastDate.date() == today
    for user in ("逗花", "逗渣"):
        assert _card(reloaded, user).Notify.LastDate == NEVER_NOTIFIED
    plugin_reloaded = MonthlyCardReminderPlugin(config=reloaded)
    assert (await plugin_reloaded.check_and_send()).sent is False
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_failure_keeps_retry_and_success_marks_delivery(tmp_path, monkeypatch):
    config = await _make_config(tmp_path, [("明日方舟", "逗芽", 3, "")])
    results = [DispatchResult(attempted=1, failed=("测试渠道",))]
    sent = _stub_notify(monkeypatch, results)
    plugin = MonthlyCardReminderPlugin(config=config)

    failed = await plugin.check_and_send()
    assert failed.sent is False
    assert failed.retry_seconds == RETRY_INTERVAL_SECONDS
    assert _card(config, "逗芽").Notify.LastDate == NEVER_NOTIFIED

    # 重试送达后才标记当日已提醒。
    assert (await plugin.check_and_send()).sent is True
    assert len(sent) == 2
    assert _card(config, "逗芽").Notify.LastDate.date() == datetime.now(tz=UTC8).date()


@pytest.mark.asyncio
async def test_no_enabled_channel_retries_without_marking(tmp_path, monkeypatch):
    config = await _make_config(tmp_path, [("明日方舟", "逗芽", 3, "")])
    _stub_notify(monkeypatch, [DispatchResult()])
    plugin = MonthlyCardReminderPlugin(config=config)

    assert (await plugin.check_and_send()).retry_seconds == RETRY_INTERVAL_SECONDS
    assert _card(config, "逗芽").Notify.LastDate == NEVER_NOTIFIED


@pytest.mark.asyncio
async def test_disabled_switch_sends_nothing(tmp_path, monkeypatch):
    config = await _make_config(tmp_path, [("明日方舟", "逗芽", 3, "")])
    sent = _stub_notify(monkeypatch, [])
    config.Settings.Enabled = False
    await config.commit()
    plugin = MonthlyCardReminderPlugin(config=config)

    outcome = await plugin.check_and_send()
    assert outcome.sent is False
    assert outcome.retry_seconds is None
    assert sent == []
