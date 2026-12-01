"""WebSocket 接入压测：N 个模拟设备并发握手，输出时延基线 JSON。

用法：
  python -m device_simulator load --url ws://127.0.0.1:8000/xiaozhi/v1/ --total 200 --concurrency 50
"""

import argparse
import asyncio
import json
import os
import platform
import sys
import time
import uuid
from datetime import datetime, timezone

from .protocol import generate_ws_token
from .ws_device import WsDeviceSimulator


def _percentile(sorted_values, percent):
    if not sorted_values:
        return None
    index = round((percent / 100) * (len(sorted_values) - 1))
    return sorted_values[int(index)]


async def one_connection(url, index, timeout, device_id=None, secret=None):
    started = time.perf_counter()
    client_id = str(uuid.uuid4())
    token = generate_ws_token(secret, client_id, device_id) if secret and device_id else None
    simulator = WsDeviceSimulator(
        url,
        device_id=device_id or f"load-{index}",
        client_id=client_id,
        token=token,
        connect_timeout=timeout,
    )
    try:
        await simulator.connect()
        await simulator.send_hello(timeout=timeout)
        return (time.perf_counter() - started) * 1000.0, None
    except Exception as e:
        return None, repr(e)
    finally:
        await simulator.close()


async def run(url, total, concurrency, timeout, device_id=None, secret=None):
    semaphore = asyncio.Semaphore(concurrency)

    async def bounded(index):
        async with semaphore:
            return await one_connection(url, index, timeout, device_id, secret)

    started = time.perf_counter()
    outcomes = await asyncio.gather(*(bounded(i) for i in range(total)))
    elapsed = time.perf_counter() - started

    latencies = sorted(latency for latency, error in outcomes if error is None)
    errors = [error for _latency, error in outcomes if error is not None]
    return {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "target": url,
        "total": total,
        "concurrency": concurrency,
        "elapsed_seconds": round(elapsed, 3),
        "success": len(latencies),
        "failed": len(errors),
        "handshake_ms": {
            "min": round(latencies[0], 2) if latencies else None,
            "avg": round(sum(latencies) / len(latencies), 2) if latencies else None,
            "p50": round(_percentile(latencies, 50), 2) if latencies else None,
            "p95": round(_percentile(latencies, 95), 2) if latencies else None,
            "p99": round(_percentile(latencies, 99), 2) if latencies else None,
            "max": round(latencies[-1], 2) if latencies else None,
        },
        "errors": errors[:10],
        "environment": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="WebSocket 接入压测基线")
    parser.add_argument("--url", required=True)
    parser.add_argument("--total", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--device-id", help="已绑定设备的 MAC；全模块部署必须用真实设备 ID，否则 hello 会被绑定流程丢弃")
    parser.add_argument("--secret", help="服务端 server.secret / auth_key；开启认证时必须提供")
    parser.add_argument("--out", help="基线 JSON 输出路径")
    args = parser.parse_args(argv)

    result = asyncio.run(
        run(args.url, args.total, args.concurrency, args.timeout, args.device_id, args.secret)
    )
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0 if result["failed"] == 0 else 1
