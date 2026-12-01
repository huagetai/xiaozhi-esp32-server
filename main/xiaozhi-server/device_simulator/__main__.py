"""设备模拟器命令行入口。"""

import argparse
import asyncio
import json
import sys
import uuid

from .loadtest import run as run_load
from .mqtt_device import MqttUdpDevice
from .protocol import generate_ws_token
from .ws_device import WsDeviceSimulator


def _print_results(results, as_json):
    if as_json:
        print(json.dumps([{"case": c, "status": s, "detail": d} for c, s, d in results], ensure_ascii=False, indent=2))
    else:
        for case, status, detail in results:
            print(f"[{status.upper():4}] {case:14} {detail}")
    failed = [r for r in results if r[1] == "fail"]
    skipped = [r for r in results if r[1] == "skip"]
    passed = len(results) - len(failed) - len(skipped)
    print(f"\n{passed}/{len(results)} passed, {len(skipped)} skipped, {len(failed)} failed", file=sys.stderr)
    return 1 if failed else 0


def _simulator(args, gateway_mode):
    url = args.url
    if gateway_mode and "from=mqtt_gateway" not in url:
        url += ("&" if "?" in url else "?") + "from=mqtt_gateway"
    client_id = args.client_id or str(uuid.uuid4())
    token = args.token
    if token == "__generate__":
        token = generate_ws_token(args.secret, client_id, args.device_id)
    features = {"mcp": args.mcp, "aec": args.aec}
    return WsDeviceSimulator(
        url,
        device_id=args.device_id,
        client_id=client_id,
        token=token,
        features=features,
        hello_version=2 if gateway_mode else 1,
        gateway_mode=gateway_mode,
    )


def cmd_ws(args):
    async def main():
        async with _simulator(args, gateway_mode=False) as simulator:
            return await simulator.run_suite()

    return _print_results(asyncio.run(main()), args.json)


def cmd_gateway(args):
    async def main():
        async with _simulator(args, gateway_mode=True) as simulator:
            return await simulator.run_suite()

    return _print_results(asyncio.run(main()), args.json)


def cmd_mqtt(args):
    try:
        device = MqttUdpDevice(args.endpoint, args.model, args.device_id, args.signature_key)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        device.connect()
        results = device.run_smoke()
    except Exception as e:
        print(f"MQTT 联调失败: {e!r}", file=sys.stderr)
        return 1
    finally:
        device.close()
    return _print_results(results, args.json)


def cmd_load(args):
    result = asyncio.run(
        run_load(args.url, args.total, args.concurrency, args.timeout, args.device_id, args.secret)
    )
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0 if result["failed"] == 0 else 1


def build_parser():
    parser = argparse.ArgumentParser(description="xiaozhi 设备模拟器")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (("ws", "直连 xiaozhi-server WebSocket"), ("gateway", "模拟 MQTT 网关上游 WebSocket")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--url", required=True)
        p.add_argument("--device-id", default="aa:bb:cc:dd:ee:ff")
        p.add_argument("--client-id")
        p.add_argument("--token", help="Bearer token；传 __generate__ 时按 --secret 现场生成")
        p.add_argument("--secret", default="", help="服务端 server.auth_key")
        p.add_argument("--mcp", action="store_true", help="hello 中声明 MCP 能力")
        p.add_argument("--aec", action="store_true")
        p.add_argument("--json", action="store_true")
        p.set_defaults(func=cmd_ws if name == "ws" else cmd_gateway)

    p = sub.add_parser("mqtt", help="MQTT+UDP 设备（需要真实网关）")
    p.add_argument("--endpoint", required=True, help="网关 MQTT 地址 host:port")
    p.add_argument("--model", default="esp32s3")
    p.add_argument("--device-id", default="aa:bb:cc:dd:ee:ff")
    p.add_argument("--signature-key", required=True, help="网关 MQTT_SIGNATURE_KEY")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_mqtt)

    p = sub.add_parser("load", help="并发握手压测")
    p.add_argument("--url", required=True)
    p.add_argument("--total", type=int, default=100)
    p.add_argument("--concurrency", type=int, default=20)
    p.add_argument("--timeout", type=float, default=15)
    p.add_argument("--device-id", help="已绑定设备的 MAC；全模块部署必须指定")
    p.add_argument("--secret", help="服务端 server.secret / auth_key；开启认证时必须提供")
    p.add_argument("--out")
    p.set_defaults(func=cmd_load)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
