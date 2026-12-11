"""从 AUTO-MAS 源码根目录运行，验证本机 Webhook 投递和同日去重。"""

import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

PLUGIN = Path(__file__).resolve().parents[1]
HOST = PLUGIN.parents[1]
sys.path[:0] = [str(HOST), str(HOST / "plugins/auto_mas_core/src"), str(PLUGIN / "src")]

from auto_mas_core import config_manager  # noqa: E402
from monthly_card_reminder.config import (  # noqa: E402
    CardEntry,
    GameEntry,
    MonthlyCardConfig,
)
from monthly_card_reminder.plugin import MonthlyCardReminderPlugin  # noqa: E402

from app.core import Config  # noqa: E402
from app.models.config.queue import Webhook  # noqa: E402

SAMPLE_LINE = "【明日方舟|测试账号|3天|验收记录】"


async def verify(port: int, file: Path) -> None:
    # 使用独立的内存设置根，避免读取或修改真实通知配置。
    Config.setting = type(Config.setting).build()
    await Config.setting.activate()
    webhooks = Config.setting.Notify_CustomWebhooks
    webhooks.add(
        Webhook,
        payload={
            "Info": {"Enabled": True, "Name": "验收接收"},
            "Data": {"Url": f"http://127.0.0.1:{port}/hook", "Method": "POST"},
        },
    )
    await webhooks.commit()
    config = MonthlyCardConfig.build(file=file)
    await config.activate()
    game_uid = config.Games.add(GameEntry, payload={"Info": {"Name": "明日方舟"}})
    await config.Games.commit()
    cards = config.Games[game_uid].Cards
    cards.add(
        CardEntry,
        payload={"Info": {"User": "测试账号", "Days": 3, "Note": "验收记录"}},
    )
    await cards.commit()
    plugin = MonthlyCardReminderPlugin(config=config)
    test_response = await plugin.test_notification()
    assert json.loads(test_response.body)["code"] == 200
    first, second = await asyncio.gather(
        plugin.check_and_send(), plugin.check_and_send()
    )
    assert first.sent and first.due_count == 1, first
    assert not second.sent and second.due_count == 0, second
    await config_manager.flush()
    config_manager.unregister_root(config)
    reloaded = MonthlyCardConfig.build(file=file)
    await reloaded.activate()
    repeated = await MonthlyCardReminderPlugin(config=reloaded).check_and_send()
    assert not repeated.sent and repeated.due_count == 0, repeated


def main() -> None:
    received: list[tuple[str, bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, body))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

    with TemporaryDirectory(prefix="mcr-accept-") as tmp:
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                asyncio.run(
                    verify(server.server_port, Path(tmp) / "monthly_card_reminder.yaml")
                )
            finally:
                server.shutdown()
                worker.join()

    (test_path, test_body), (path, body) = received
    test_payload = json.loads(test_body)
    assert test_path == "/hook"
    assert test_payload["title"] == "月卡到期提醒（测试）"
    assert "【示例游戏|测试账号|3天|这是一条测试通知】" in test_payload["content"].splitlines()
    payload = json.loads(body)
    assert path == "/hook"
    assert payload["title"] == "月卡到期提醒"
    assert SAMPLE_LINE in payload["content"].splitlines()
    print(f"Webhook 验收通过（含重载去重）{SAMPLE_LINE}")


if __name__ == "__main__":
    main()
