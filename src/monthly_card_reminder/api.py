"""插件 HTTP 接口：游戏/月卡增删改查、状态视图、设置与立即检查。

路由经宿主通用网关挂载在 /api/plugin/monthly_card_reminder/*（不进 OpenAPI）；
业务错误用 OutBase 信封表达（HTTP 200 + code），与宿主业务端点惯例一致。
"""

from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

from auto_mas_core import plugin_route
from auto_mas_core.host.models_schema import OutBase
from auto_mas_core.notify import Notify, NotifyPayload
from auto_mas_core.utils import UTC8
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .config import NEVER_NOTIFIED, CardEntry, GameEntry, MonthlyCardConfig
from .reminder import REMIND_WINDOW_DAYS, remaining_days, reminder_line

# ==================== 端点模型 ====================


def _strip_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("名称不能为空")
    return value


class GameNameIn(BaseModel):
    name: str = Field(min_length=1, max_length=50, description="游戏名称")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _strip_name(value)


class GameRenameIn(GameNameIn):
    uid: str = Field(description="游戏标识")


class UidIn(BaseModel):
    uid: str = Field(description="目标标识")


class CardAddIn(BaseModel):
    gameUid: str = Field(description="所属游戏标识")
    user: str = Field(min_length=1, max_length=50, description="账号用户名")
    days: int = Field(ge=0, description="填写时的月卡剩余天数")
    note: str = Field(default="", max_length=100, description="备注")

    @field_validator("user")
    @classmethod
    def _user(cls, value: str) -> str:
        return _strip_name(value)


class CardUpdateIn(BaseModel):
    uid: str = Field(description="月卡标识")
    user: str | None = Field(default=None, min_length=1, max_length=50)
    days: int | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=100)

    @field_validator("user")
    @classmethod
    def _user(cls, value: str | None) -> str | None:
        return None if value is None else _strip_name(value)


class SettingsIn(BaseModel):
    enabled: bool | None = Field(default=None, description="提醒总开关")
    notifyTime: str | None = Field(default=None, description="每日提醒时间 HH:MM")


class CardView(BaseModel):
    uid: str
    user: str
    days: int
    anchorDate: str
    note: str
    remaining: int
    expireDate: str
    status: Literal["normal", "reminding", "expired"]
    lastNotifyDate: str | None


class GameView(BaseModel):
    uid: str
    name: str
    cards: list[CardView]


class StateData(BaseModel):
    enabled: bool
    notifyTime: str
    games: list[GameView]


class StateOut(OutBase):
    data: StateData | None = None


class UidOut(OutBase):
    data: str | None = None


class CheckNowData(BaseModel):
    result: Literal["sent", "nothing-due", "disabled", "failed"]
    dueCount: int = 0


class CheckNowOut(OutBase):
    data: CheckNowData | None = None


# ==================== 传输层辅助 ====================


class _ApiError(Exception):
    """业务拒绝：由路由统一转成信封错误。"""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def _ok(out: OutBase) -> Response:
    return JSONResponse(content=out.model_dump(mode="json"))


def _error(error: _ApiError) -> Response:
    return JSONResponse(
        content=OutBase(code=error.code, status="error", message=str(error)).model_dump(
            mode="json"
        )
    )


async def _parse_body[T: BaseModel](request: Request, model: type[T]) -> T:
    try:
        data = await request.json()
    except Exception:
        raise _ApiError(400, "请求体不是有效 JSON") from None
    try:
        return model.model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"]) or "请求体"
        raise _ApiError(400, f"{field}: {first['msg']}") from None


def _uid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise _ApiError(400, "标识格式无效") from None


def _parse_notify_time(value: str) -> datetime:
    try:
        clock = datetime.strptime(value.strip(), "%H:%M").time()
    except ValueError:
        raise _ApiError(400, "提醒时间格式应为 HH:MM") from None
    return datetime(2000, 1, 1, clock.hour, clock.minute, tzinfo=UTC8)


def _card_view(card: CardEntry, today: date) -> CardView:
    anchor = card.Info.AnchorDate.date()
    remaining = remaining_days(card.Info.Days, anchor, today)
    last = card.Notify.LastDate.date()
    return CardView(
        uid=str(card.uid),
        user=card.Info.User,
        days=card.Info.Days,
        anchorDate=anchor.isoformat(),
        note=card.Info.Note,
        remaining=remaining,
        expireDate=(anchor + timedelta(days=card.Info.Days)).isoformat(),
        status=(
            "expired"
            if remaining <= 0
            else "reminding"
            if remaining <= REMIND_WINDOW_DAYS
            else "normal"
        ),
        lastNotifyDate=None if last <= NEVER_NOTIFIED.date() else last.isoformat(),
    )


# ==================== 路由（混入插件类） ====================


class MonthlyCardApi:
    """声明式路由与业务写入；由插件类继承，经宿主网关对外提供。"""

    config: MonthlyCardConfig

    def _game(self, uid: str) -> GameEntry:
        game = self.config.Games.get(_uid(uid))
        if game is None:
            raise _ApiError(404, "游戏不存在")
        return game

    def _card(self, uid: str) -> tuple[GameEntry, CardEntry]:
        target = _uid(uid)
        for game in self.config.Games.values():
            card = game.Cards.get(target)
            if card is not None:
                return game, card
        raise _ApiError(404, "月卡不存在")

    @plugin_route("/state")
    async def state(self) -> Response:
        """整棵登记树 + 派生量（当前剩余、到期日、状态）+ 设置。"""
        today = datetime.now(tz=UTC8).date()
        settings = self.config.Settings
        return _ok(
            StateOut(
                data=StateData(
                    enabled=settings.Enabled,
                    notifyTime=settings.NotifyTime.strftime("%H:%M"),
                    games=[
                        GameView(
                            uid=str(game.uid),
                            name=game.Info.Name,
                            cards=[
                                _card_view(card, today) for card in game.Cards.values()
                            ],
                        )
                        for game in self.config.Games.values()
                    ],
                )
            )
        )

    @plugin_route("/settings", methods=["POST"])
    async def settings(self, request: Request) -> Response:
        """局部更新总开关与每日提醒时间；省略或 null 的字段保持原值。"""
        try:
            body = await _parse_body(request, SettingsIn)
            changes = body.model_dump(exclude_unset=True)
            settings = self.config.Settings
            if changes.get("enabled") is not None:
                settings.Enabled = changes["enabled"]
            if changes.get("notifyTime") is not None:
                settings.NotifyTime = _parse_notify_time(changes["notifyTime"])
            await self.config.commit()
            return _ok(OutBase(message="设置已保存"))
        except _ApiError as error:
            return _error(error)

    @plugin_route("/game/add", methods=["POST"])
    async def game_add(self, request: Request) -> Response:
        """新增游戏；同名游戏拒绝重复登记。"""
        try:
            body = await _parse_body(request, GameNameIn)
            if any(game.Info.Name == body.name for game in self.config.Games.values()):
                raise _ApiError(409, "同名游戏已存在")
            uid = self.config.Games.add(
                GameEntry, payload={"Info": {"Name": body.name}}
            )
            await self.config.Games.commit()
            return _ok(UidOut(data=str(uid), message="游戏已添加"))
        except _ApiError as error:
            return _error(error)

    @plugin_route("/game/rename", methods=["POST"])
    async def game_rename(self, request: Request) -> Response:
        """重命名游戏，不影响名下月卡与计时。"""
        try:
            body = await _parse_body(request, GameRenameIn)
            game = self._game(body.uid)
            if any(
                other.Info.Name == body.name and other.uid != game.uid
                for other in self.config.Games.values()
            ):
                raise _ApiError(409, "同名游戏已存在")
            game.Info.Name = body.name
            await game.commit()
            return _ok(OutBase(message="游戏已重命名"))
        except _ApiError as error:
            return _error(error)

    @plugin_route("/game/remove", methods=["POST"])
    async def game_remove(self, request: Request) -> Response:
        """删除游戏并级联删除名下月卡。"""
        try:
            body = await _parse_body(request, UidIn)
            game = self._game(body.uid)
            self.config.Games.remove(uid=game.uid)
            await self.config.Games.commit()
            return _ok(OutBase(message="游戏已删除"))
        except _ApiError as error:
            return _error(error)

    @plugin_route("/card/add", methods=["POST"])
    async def card_add(self, request: Request) -> Response:
        """新增月卡；计时基准日为添加当天。"""
        try:
            body = await _parse_body(request, CardAddIn)
            game = self._game(body.gameUid)
            uid = game.Cards.add(
                CardEntry,
                payload={
                    "Info": {
                        "User": body.user,
                        "Days": body.days,
                        "Note": body.note,
                    }
                },
            )
            await game.Cards.commit()
            return _ok(UidOut(data=str(uid), message="月卡已添加"))
        except _ApiError as error:
            return _error(error)

    @plugin_route("/card/update", methods=["POST"])
    async def card_update(self, request: Request) -> Response:
        """局部更新月卡；携带天数时重置计时基准日为今天（重新计时）。"""
        try:
            body = await _parse_body(request, CardUpdateIn)
            _, card = self._card(body.uid)
            changes = body.model_dump(exclude_unset=True)
            if changes.get("user") is not None:
                card.Info.User = changes["user"]
            if changes.get("note") is not None:
                card.Info.Note = changes["note"]
            if changes.get("days") is not None:
                card.Info.Days = changes["days"]
                card.Info.AnchorDate = datetime.now(tz=UTC8)
            await card.commit()
            return _ok(OutBase(message="月卡已更新"))
        except _ApiError as error:
            return _error(error)

    @plugin_route("/card/remove", methods=["POST"])
    async def card_remove(self, request: Request) -> Response:
        """删除单张月卡。"""
        try:
            body = await _parse_body(request, UidIn)
            game, card = self._card(body.uid)
            game.Cards.remove(uid=card.uid)
            await game.Cards.commit()
            return _ok(OutBase(message="月卡已删除"))
        except _ApiError as error:
            return _error(error)

    @plugin_route("/test-notification", methods=["POST"])
    async def test_notification(self) -> Response:
        """用示例正文测试全局渠道，不读取或更新月卡记录。"""
        result = await Notify.send_global(
            NotifyPayload(
                title="月卡到期提醒（测试）",
                text=reminder_line("示例游戏", "测试账号", 3, "这是一条测试通知"),
            ),
            include_system=True,
            empty_policy="skip",
        )
        if result.succeeded:
            return _ok(OutBase())
        if not result.attempted and not result.failed:
            return _error(_ApiError(400, "请先在 MAS 全局通知设置中启用一个渠道"))
        return _error(_ApiError(502, "测试通知未送达，请检查 MAS 全局通知渠道"))

    @plugin_route("/check-now", methods=["POST"])
    async def check_now(self) -> Response:
        """立即检查并发送到期提醒，保留自动提醒次数。"""
        if not self.config.Settings.Enabled:
            return _ok(CheckNowOut(data=CheckNowData(result="disabled")))
        outcome = await self.check_and_send(automatic=False)
        result = (
            "failed"
            if outcome.retry_seconds is not None
            else "sent"
            if outcome.sent
            else "nothing-due"
        )
        return _ok(
            CheckNowOut(data=CheckNowData(result=result, dueCount=outcome.due_count))
        )


__all__ = ["MonthlyCardApi"]
