"""xiaozhi-server WebSocket 协议集成测试（进程内真服务端 + 模拟设备）。"""

import asyncio

import pytest

from device_simulator.ws_device import WsDeviceSimulator
from tests.simulator.harness import ServerThread


@pytest.fixture(scope="module")
def server():
    srv = ServerThread().start()
    yield srv
    srv.stop()


def test_hello_ping_abort_and_unknown_input(server):
    async def flow():
        async with WsDeviceSimulator(server.url) as device:
            welcome = await device.send_hello()
            assert welcome["type"] == "hello"
            assert welcome["transport"] == "websocket"
            assert welcome["version"] == 1
            assert welcome["session_id"]
            # 采样率以服务端配置为准（测试配置 24000），不跟随客户端请求的 16000
            assert welcome["audio_params"]["sample_rate"] == 24000
            assert welcome["audio_params"]["format"] == "opus"

            pong = await device.ping()
            assert pong["type"] == "pong" and pong["timestamp"]

            stop = await device.abort()
            assert stop["type"] == "tts" and stop["state"] == "stop"
            assert stop["session_id"] == welcome["session_id"]

            await device.listen("start", mode="auto")
            await device.listen("stop")
            await device.listen("detect")
            await device.send_json({"type": "iot", "states": []})

            marker = "simulator-echo-not-json"
            await device.send_raw(marker)
            assert await device.expect_raw(lambda frame: frame == marker, 3) == marker

            # 未知类型与非法 JSON 后连接仍然存活
            await device.send_json({"type": "unknown-type"})
            assert (await device.ping())["type"] == "pong"

    asyncio.run(flow())


def test_mcp_handshake(server):
    async def flow():
        async with WsDeviceSimulator(server.url, features={"mcp": True, "aec": False}) as device:
            await device.send_hello()
            initialize = await device.expect_json(
                lambda m: m.get("type") == "mcp" and m.get("payload", {}).get("id") == 1, 5
            )
            tools_list = await device.expect_json(
                lambda m: m.get("type") == "mcp" and m.get("payload", {}).get("id") == 2, 5
            )
            assert initialize["payload"]["method"] == "initialize"
            assert tools_list["payload"]["method"] == "tools/list"

            await device.respond_mcp(
                1,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "serverInfo": {"name": "simulator", "version": "1.0.0"},
                },
            )
            await device.respond_mcp(2, {"tools": []})
            assert (await device.ping())["type"] == "pong"

    asyncio.run(flow())


def test_gateway_upstream_path(server):
    async def flow():
        url = server.url + "?from=mqtt_gateway"
        async with WsDeviceSimulator(url, gateway_mode=True, hello_version=2) as device:
            welcome = await device.send_hello()
            assert welcome["session_id"]
            await device.send_audio(b"fake-opus", timestamp=0x11223344)
            stop = await device.abort()
            assert stop["state"] == "stop"

    asyncio.run(flow())
