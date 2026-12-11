"""登记宿主与 SDK 源码路径，复用宿主测试的隔离夹具。"""

import sys
from pathlib import Path

_PLUGIN_ROOT = Path(__file__).resolve().parents[1]
_HOST_ROOT = _PLUGIN_ROOT.parents[1]
for _path in (
    _HOST_ROOT,
    _HOST_ROOT / "plugins" / "auto_mas_core" / "src",
    _PLUGIN_ROOT / "src",
):
    sys.path.insert(0, str(_path))

from tests.conftest import (  # noqa: E402, F401 - 夹具须在路径登记后导入并暴露给 pytest。
    isolated_app_paths,
    isolated_config_roots,
)
