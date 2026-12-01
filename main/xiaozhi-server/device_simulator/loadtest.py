"""WebSocket 接入压测：N 个模拟设备并发握手，输出时延基线 JSON。

用法：
  python -m device_simulator load --url ws://127.0.0.1:8000/xiaozhi/v1/ --total 200 --concurrency 50
"""

import argparse
import asyncio
import json
import time
from datetime import datetime, timezone

from .ws_device import WsDeviceSimulator


def _percentile(sorted_values, percent):
    if not sorted_values:
        return None
    index = round((percent / 100) * (len(sorted_values) - 1))
    return sorted_values[int(index)]


async def one_connection(url, index, timeout):
    started = time.perf_counter()
    simulator = WsDeviceSimulator(url, device_id=f"load-{index}", connect_timeout=timeout)
    try:
        await simulator.connect()
        await simulator.send_hello(timeout=timeout)
        return (time.perf_counter() - started) * 1000.0, None
    except Exception as e:
        return None, repr(e)
    finally:
        await simulator.close()


async def run(url, total, concurrency, timeout):
    semaphore = asyncio.Semaphore(concurrency)

    async def bounded(index):
        async with semaphore:
            return await one_connection(url, index, timeout)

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
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="WebSocket 接入压测基线")
    parser.add_argument("--url", required=True)
    parser.add_argument("--total", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--out", help="基线 JSON 输出路径")
    args = parser.parse_args(argv)

    result = asyncio.run(run(args.url, args.total, args.concurrency, args.timeout))
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0 if result["failed"] == 0 else 1
