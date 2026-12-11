"""月卡提醒插件配置：游戏 → 月卡两级集合、提醒设置与送达状态。"""

from datetime import datetime
from typing import Annotated

from auto_mas_core import (
    ConfigCollection,
    ConfigEntry,
    ConfigGroup,
    PluginConfig,
    UiVisibility,
    collection,
    ui,
)
from auto_mas_core.host.config import tz
from auto_mas_core.utils import UTC8
from pydantic import Field

# 「从未提醒」哨兵日期，沿用宿主 LastSignDate 的既有约定。
NEVER_NOTIFIED = datetime(2000, 1, 1, tzinfo=UTC8)


class CardEntry(ConfigEntry):
    """一张月卡：填写时的剩余天数 + 计时基准日，到期后保留供续费改天数。"""

    class InfoFields(ConfigGroup):
        User: str = Field(default="", description="账号用户名")
        Days: int = Field(default=30, ge=0, description="填写时的月卡剩余天数")
        AnchorDate: Annotated[
            datetime, tz(UTC8), ui(format="date", visibility=UiVisibility.DISABLE)
        ] = Field(
            default_factory=lambda: datetime.now(tz=UTC8),
            description="计时基准日；填写或修改天数当天由后端重置",
        )
        Note: str = Field(default="", max_length=100, description="备注")

    Info: InfoFields = Field(default_factory=InfoFields)

    class NotifyFields(ConfigGroup):
        LastDate: Annotated[
            datetime, tz(UTC8), ui(format="date", visibility=UiVisibility.DISABLE)
        ] = Field(
            default_factory=lambda: NEVER_NOTIFIED,
            description="最近一次成功送达的自动提醒日期，用于自动提醒去重",
        )

    Notify: NotifyFields = Field(default_factory=NotifyFields)


class GameEntry(ConfigEntry):
    """一个游戏，名下可登记多张不同账号的月卡。"""

    class InfoFields(ConfigGroup):
        Name: str = Field(default="", description="游戏名称")

    Info: InfoFields = Field(default_factory=InfoFields)

    Cards: ConfigCollection[CardEntry] = collection(CardEntry)


class MonthlyCardConfig(PluginConfig):
    """插件自有配置根；由宿主绑定到 config/plugins/monthly_card_reminder.yaml。"""

    class SettingsFields(ConfigGroup):
        Enabled: bool = Field(default=True, description="是否启用月卡到期提醒")
        NotifyTime: Annotated[datetime, tz(UTC8), ui(format="hm")] = Field(
            default_factory=lambda: datetime(2000, 1, 1, 9, 0, tzinfo=UTC8),
            description="每日提醒时间（北京时间）",
        )

    Settings: SettingsFields = Field(default_factory=SettingsFields)

    Games: ConfigCollection[GameEntry] = collection(GameEntry)


__all__ = ["NEVER_NOTIFIED", "CardEntry", "GameEntry", "MonthlyCardConfig"]
