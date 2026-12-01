"""手动采集接入基线：进程内启动服务端，跑并发握手，输出 JSON。

用法（在 main/xiaozhi-server 下）：
  python tests/simulator/run_baseline.py --total 100 --concurrency 20 --out ../../dazhi/baseline/ws-baseline.json
"""

import argparse
import asyncio
import json
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# 纯接入层基线不需要真实 Opus 编解码；本地没装 libopus 时用桩（与 conftest 同策略）
try:
    import opuslib_next  # noqa: F401
except Exception:
    import types

    stub = types.ModuleType("opuslib_next")

    class _Unavailable:
        def __init__(self, *_args, **_kwargs):
            pass

        def encode(self, *_args, **_kwargs):
            raise RuntimeError("libopus 未安装")

        def decode(self, *_args, **_kwargs):
            raise RuntimeError("libopus 未安装")

    stub.Encoder = _Unavailable
    stub.Decoder = _Unavailable
    stub.APPLICATION_AUDIO = 0
    stub.OpusError = type("OpusError", (Exception,), {})
    stub.constants = types.SimpleNamespace(APPLICATION_AUDIO=0, SIGNAL_VOICE=3001)
    sys.modules["opuslib_next"] = stub
    for _sub in ("api", "exceptions"):
        sys.modules[f"opuslib_next.{_sub}"] = types.ModuleType(f"opuslib_next.{_sub}")

# 不连 manager-api：模块导入期的 setup_logging() 只关心 log 段
import config.config_loader as _config_loader  # noqa: E402
import config.logger as _config_logger  # noqa: E402
import config.settings as _config_settings  # noqa: E402

_BASELINE_CONFIG = {
    "read_config_from_api": False,
    "log": {
        "log_format": "{message}",
        "log_format_file": "{message}",
        "log_level": "ERROR",
        "log_dir": "tmp",
        "log_file": "baseline.log",
        "data_dir": "data",
    },
}


async def _baseline_load_config(*_args, **_kwargs):
    return _BASELINE_CONFIG


_config_loader.load_config = _baseline_load_config
_config_logger.load_config = _baseline_load_config
_config_settings.load_config = _baseline_load_config

from device_simulator.loadtest import run  # noqa: E402
from tests.simulator.harness import ServerThread  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--total", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    server = ServerThread().start()
    try:
        result = asyncio.run(run(server.url, args.total, args.concurrency, args.timeout))
    finally:
        server.stop()

    result["environment"] = {
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "note": "进程内服务端，未初始化模型组件；仅用于接入层回归对比，不代表生产容量",
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
