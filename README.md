<!-- auto-mas:i18n
{
  "display_name_i18n": {
    "zh_CN": "月卡到期提醒",
    "en": "Monthly Card Reminder"
  },
  "description_i18n": {
    "zh_CN": "登记各游戏账号的月卡剩余天数，到期前三天通过全局通知渠道提醒续费",
    "en": "Track monthly card days per game account and notify via global channels in the last three days"
  },
  "tags_i18n": {
    "zh_CN": [
      "提醒",
      "月卡",
      "通知"
    ],
    "en": [
      "reminder",
      "monthly card",
      "notification"
    ]
  }
}
-->

# 月卡到期提醒 (monthly_card_reminder)

登记「游戏 → 账号月卡」的剩余天数与备注，月卡到期前 3 天开始，每天按配置时间通过
MAS 全局通知渠道（与游戏活动提醒同一套渠道，含系统通知）发送一条合并提醒，每条记录一行：

```
【明日方舟|逗芽|3|官服大号】
【原神|豆芽|2】
```

## 运行环境

- AUTO-MAS：支持 `auto_mas_core>=5.10.0b1,<5.11` 与 `panelApi: 2`（`settings` 插件设置面板）的宿主版本
- Python：`>=3.12,<3.13`

## 行为约定

- 填写剩余天数后，插件以填写当天为基准倒数；修改天数会重新计时。
- 剩余 3 / 2 / 1 天各提醒一次，每条记录每天最多一条；到期当天不提醒，之后标记「已到期」。
- 每日提醒时间默认 09:00（可配置）；到点时 MAS 未运行，当天启动后补发，跨天不补发旧提醒。
- 发送失败当天内每 10 分钟重试；重启不重发已送达的当日提醒。
- 插件只在 MAS 后端运行期间工作；MAS 完全关闭期间不会发送通知。
- 卸载插件会清除本插件登记的全部月卡数据。

## 安装与使用

1. 在 AUTO-MAS **插件中心** 搜索安装并启用「月卡到期提醒」（或源码联调时将本仓库放到宿主的 `plugins/monthly_card_reminder/`）。
2. 在 MAS 的全局通知设置里启用至少一个通知渠道。
3. 在 **插件中心** 进入「月卡到期提醒」的 **插件设置** 页面，添加游戏和月卡，填写游戏里显示的剩余天数。提醒时间按北京时间计算。
4. 「立即检查」会发送符合剩余 3 / 2 / 1 天条件的提醒，不占用当天的自动提醒次数。「发送测试通知」使用示例内容验证全局通知渠道。

## 问题反馈

如遇到问题，请在 [GitHub Issues](https://github.com/Douya36/auto-mas-monthly-card-reminder/issues) 提交反馈，并附上 AUTO-MAS 版本、插件版本及 `debug/app.log` 相关日志。

## 开发

```powershell
# 在宿主仓库根目录运行插件测试
uv run --no-sync python -m pytest plugins/monthly_card_reminder/tests -q
```
