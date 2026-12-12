"""插件 HTTP 接口契约：CRUD 与派生状态、局部更新语义、校验拒绝、立即检查报告。

直接调用路由处理函数（真实 starlette Request），配置读写与持久化走真实实现；
通知仅在 Notify.send_global 边界注入替身。网关分发本身由宿主既有测试覆盖。
"""

import inspect
import json
from datetime import datetime, timedelta
from uuid import UUID

import pytest
from auto_mas_core import config_manager
from auto_mas_core.notify import DispatchResult, Notify
from auto_mas_core.utils import UTC8
from monthly_card_reminder import upsert_monthly_card
from monthly_card_reminder.config import MonthlyCardConfig
from monthly_card_reminder.plugin import MonthlyCardReminderPlugin
from starlette.requests import Request


def _request(body) -> Request:
    if body is None:
        payload = b""
    elif isinstance(body, (bytes, str)):
        payload = body.encode("utf-8") if isinstance(body, str) else body
    else:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [],
            "query_string": b"",
        },
        receive,
    )


async def _call(handler, body=None) -> dict:
    if inspect.signature(handler).parameters:
        response = await handler(_request(body))
    else:
        response = await handler()
    return json.loads(response.body)


async def _plugin(tmp_path) -> MonthlyCardReminderPlugin:
    config = MonthlyCardConfig.build(file=tmp_path / "monthly_card_reminder.yaml")
    await config.activate()
    return MonthlyCardReminderPlugin(config=config)


async def _add_card(plugin, days: int = 3, note: str = "") -> tuple[str, str]:
    game = await _call(plugin.game_add, {"name": "明日方舟"})
    card = await _call(
        plugin.card_add,
        {"gameUid": game["data"], "user": "逗芽", "days": days, "note": note},
    )
    assert game["code"] == 200 and card["code"] == 200
    return game["data"], card["data"]


@pytest.mark.asyncio
async def test_crud_flow_derived_state_and_persistence(tmp_path):
    plugin = await _plugin(tmp_path)
    today = datetime.now(tz=UTC8).date()

    state = await _call(plugin.state)
    assert state["code"] == 200
    assert state["data"] == {"enabled": True, "notifyTime": "09:00", "games": []}

    game_uid, card_uid = await _add_card(plugin, days=3, note="官服大号")
    state = await _call(plugin.state)
    (game_view,) = state["data"]["games"]
    assert game_view["name"] == "明日方舟"
    (card_view,) = game_view["cards"]
    assert card_view["remaining"] == 3
    assert card_view["status"] == "reminding"
    assert card_view["anchorDate"] == today.isoformat()
    assert card_view["expireDate"] == (today + timedelta(days=3)).isoformat()
    assert card_view["lastNotifyDate"] is None

    # 模拟两天前登记的月卡：只改备注不重置基准，改天数才重新计时。
    card = plugin.config.Games[UUID(game_uid)].Cards[UUID(card_uid)]
    card.Info.AnchorDate = datetime.now(tz=UTC8) - timedelta(days=2)
    await card.commit()
    await _call(plugin.card_update, {"uid": card_uid, "note": "改备注"})
    state = await _call(plugin.state)
    card_view = state["data"]["games"][0]["cards"][0]
    assert card_view["note"] == "改备注"
    assert card_view["anchorDate"] == (today - timedelta(days=2)).isoformat()
    assert card_view["remaining"] == 1
    await _call(plugin.card_update, {"uid": card_uid, "days": 30})
    state = await _call(plugin.state)
    card_view = state["data"]["games"][0]["cards"][0]
    assert card_view["anchorDate"] == today.isoformat()
    assert card_view["remaining"] == 30
    assert card_view["status"] == "normal"
    assert card_view["expireDate"] == (today + timedelta(days=30)).isoformat()

    assert (await _call(plugin.game_rename, {"uid": game_uid, "name": "方舟"}))[
        "code"
    ] == 200
    state = await _call(plugin.state)
    assert state["data"]["games"][0]["name"] == "方舟"
    assert len(state["data"]["games"][0]["cards"]) == 1

    assert (await _call(plugin.card_remove, {"uid": card_uid}))["code"] == 200
    assert (await _call(plugin.game_remove, {"uid": game_uid}))["code"] == 200

    # 删除真实落盘：重载后登记树为空。
    await config_manager.flush()
    config_manager.unregister_root(plugin.config)
    reloaded = MonthlyCardConfig.build(file=tmp_path / "monthly_card_reminder.yaml")
    await reloaded.activate()
    state = await _call(MonthlyCardReminderPlugin(config=reloaded).state)
    assert state["data"]["games"] == []


@pytest.mark.asyncio
async def test_validation_rejections_and_missing_targets(tmp_path):
    plugin = await _plugin(tmp_path)
    game_uid, card_uid = await _add_card(plugin)

    assert (await _call(plugin.game_add, {"name": "   "}))["code"] == 400
    assert (await _call(plugin.game_add, {"name": "明日方舟"}))["code"] == 409
    other = await _call(plugin.game_add, {"name": "原神"})
    assert (await _call(plugin.game_rename, {"uid": game_uid, "name": "原神"}))[
        "code"
    ] == 409
    assert (await _call(plugin.game_remove, {"uid": other["data"]}))["code"] == 200
    assert (
        await _call(plugin.card_add, {"gameUid": game_uid, "user": "逗影", "days": -1})
    )["code"] == 400
    assert (await _call(plugin.card_add, {"gameUid": game_uid, "days": 3}))[
        "code"
    ] == 400
    assert (await _call(plugin.settings, {"notifyTime": "25:99"}))["code"] == 400
    assert (await _call(plugin.game_remove, {"uid": "not-a-uuid"}))["code"] == 400
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await _call(plugin.game_rename, {"uid": missing, "name": "x"}))[
        "code"
    ] == 404
    assert (await _call(plugin.card_update, {"uid": missing, "days": 3}))["code"] == 404
    assert (await _call(plugin.card_remove, {"uid": card_uid + "x"}))["code"] == 400
    assert (await _call(plugin.game_add, "{broken json"))["code"] == 400


@pytest.mark.asyncio
async def test_settings_partial_update_keeps_omitted_fields(tmp_path):
    plugin = await _plugin(tmp_path)

    assert (await _call(plugin.settings, {"notifyTime": "08:30"}))["code"] == 200
    state = await _call(plugin.state)
    assert state["data"]["notifyTime"] == "08:30"
    assert state["data"]["enabled"] is True

    assert (await _call(plugin.settings, {"enabled": False}))["code"] == 200
    state = await _call(plugin.state)
    assert state["data"]["enabled"] is False
    assert state["data"]["notifyTime"] == "08:30"


@pytest.mark.asyncio
async def test_check_now_does_not_consume_automatic_reminder(tmp_path, monkeypatch):
    plugin = await _plugin(tmp_path)
    await _add_card(plugin, days=3)
    results = [DispatchResult(attempted=1, failed=("测试渠道",))]

    async def fake_send(payload, **kwargs):
        return (
            results.pop(0)
            if results
            else DispatchResult(
                attempted=1, succeeded=("测试渠道",), succeeded_ids=("test",)
            )
        )

    monkeypatch.setattr(Notify, "send_global", fake_send)

    failed = await _call(plugin.check_now)
    assert failed["data"] == {"result": "failed", "dueCount": 1}
    sent = await _call(plugin.check_now)
    assert sent["data"] == {"result": "sent", "dueCount": 1}
    again = await _call(plugin.check_now)
    assert again["data"] == {"result": "sent", "dueCount": 1}

    assert (await plugin.check_and_send()).sent is True
    assert (await plugin.check_and_send()).sent is False
    after_automatic = await _call(plugin.check_now)
    assert after_automatic["data"] == {"result": "sent", "dueCount": 1}
    assert (await plugin.check_and_send()).sent is False

    await _call(plugin.settings, {"enabled": False})
    disabled = await _call(plugin.check_now)
    assert disabled["data"]["result"] == "disabled"


@pytest.mark.asyncio
async def test_notification_sample_does_not_consume_daily_reminders(tmp_path, monkeypatch):
    plugin = await _plugin(tmp_path)
    await _add_card(plugin, days=30)
    before = await _call(plugin.state)
    sent = []

    async def fake_send(payload, **kwargs):
        assert kwargs["include_system"] is True
        sent.append(payload)
        return DispatchResult(attempted=1, succeeded=("测试渠道",))

    monkeypatch.setattr(Notify, "send_global", fake_send)
    assert (await _call(plugin.check_now))["data"]["result"] == "nothing-due"
    assert not sent
    assert (await _call(plugin.test_notification))["code"] == 200
    assert [payload.text for payload in sent] == ["【示例游戏|测试账号|3天|这是一条测试通知】"]
    assert await _call(plugin.state) == before


def test_route_declarations_match_gateway_contract():
    from app.plugin.http import collect_route_decls

    plugin = MonthlyCardReminderPlugin(config=None)
    decls = {(decl.path, decl.methods) for decl in collect_route_decls(plugin)}
    assert decls == {
        ("/state", ("GET",)),
        ("/settings", ("POST",)),
        ("/game/add", ("POST",)),
        ("/game/rename", ("POST",)),
        ("/game/remove", ("POST",)),
        ("/card/add", ("POST",)),
        ("/card/update", ("POST",)),
        ("/card/remove", ("POST",)),
        ("/check-now", ("POST",)),
        ("/test-notification", ("POST",)),
    }


@pytest.mark.asyncio
async def test_upsert_card_creates_and_overwrites_by_game_and_user(tmp_path):
    plugin = await _plugin(tmp_path)
    await plugin.on_enable()
    try:
        # 1. 首次写入：自动新建游戏和月卡
        uid1 = await upsert_monthly_card(
            game="明日方舟", user="逗芽", days=15, note="官服"
        )
        state = await _call(plugin.state)
        assert len(state["data"]["games"]) == 1
        assert state["data"]["games"][0]["name"] == "明日方舟"
        assert len(state["data"]["games"][0]["cards"]) == 1
        card1 = state["data"]["games"][0]["cards"][0]
        assert card1["uid"] == str(uid1)
        assert card1["days"] == 15
        assert card1["note"] == "官服"

        # 2. 同游戏 + 同账号再次写入：覆盖更新剩余天数和备注，不新增记录
        uid2 = await upsert_monthly_card(
            game="明日方舟", user="逗芽", days=2, note="续费提醒"
        )
        assert uid2 == uid1
        state = await _call(plugin.state)
        assert len(state["data"]["games"][0]["cards"]) == 1
        card2 = state["data"]["games"][0]["cards"][0]
        assert card2["days"] == 2
        assert card2["note"] == "续费提醒"
        assert card2["status"] == "reminding"

        # 3. 同游戏 + 不同账号：在同一游戏下新增一条
        uid3 = await upsert_monthly_card(game="明日方舟", user="小号", days=30)
        assert uid3 != uid1
        state = await _call(plugin.state)
        assert len(state["data"]["games"][0]["cards"]) == 2
    finally:
        await plugin.on_disable()
