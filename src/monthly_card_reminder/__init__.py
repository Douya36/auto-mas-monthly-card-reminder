"""月卡到期提醒插件：导出宿主加载入口与协议版本。"""

from auto_mas_core import PLUGIN_API_VERSION

from .plugin import MonthlyCardReminderPlugin as PLUGIN
from .plugin import upsert_monthly_card

__all__ = ["PLUGIN", "PLUGIN_API_VERSION", "upsert_monthly_card"]
