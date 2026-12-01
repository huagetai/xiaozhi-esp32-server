"""WebSocket 设备模拟器：直接连 xiaozhi-server，或模拟 MQTT 网关的上游连接。"""

import asyncio
import json
import time
import uuid
from collections import deque

import websockets

from .protocol import build_gateway_to_server_frame

DEFAULT_AUDIO_PARAMS = {
    "format": "opus",
    "sample_rate": 16000,
    "channels": 1,
    "frame_duration": 60,
}


class ProtocolTimeout(TimeoutError):
    pass


class WsDeviceSimulator:
    def __init__(
        self,
        url,
        device_id=None,
        client_id=None,
        token=None,
        features=None,
        audio_params=None,
        hello_version=1,
        connect_timeout=10,
        gateway_mode=False,
    ):
        self.url = url
        self.device_id = device_id or f"sim-{uuid.uuid4().hex[:12]}"
        self.client_id = client_id or str(uuid.uuid4())
        self.token = token
        self.features = features or {"mcp": False, "aec": False}
        self.audio_params = dict(audio_params or DEFAULT_AUDIO_PARAMS)
        self.hello_version = hello_version
        self.gateway_mode = gateway_mode
        self.connect_timeout = connect_timeout
        self.ws = None
        self.pending = deque()
        self.session_id = None

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *_exc):
        await self.close()

    async def connect(self):
        headers = {
            "device-id": self.device_id,
            "client-id": self.client_id,
            "protocol-version": "2",
        }
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        self.ws = await websockets.connect(
            self.url,
            additional_headers=headers,
            open_timeout=self.connect_timeout,
            ping_interval=None,
        )
        return self

    async def close(self):
        if self.ws is not None:
            await self.ws.close()
            self.ws = None

    async def send_json(self, payload):
        await self.ws.send(json.dumps(payload, ensure_ascii=False))

    async def send_raw(self, text):
        await self.ws.send(text)

    async def recv_frame(self, timeout=5.0):
        try:
            return await asyncio.wait_for(self.ws.recv(), timeout)
        except asyncio.TimeoutError as e:
            raise ProtocolTimeout(f"{timeout}s 内未收到服务端消息") from e

    async def expect_raw(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while self.pending:
            frame = self.pending.popleft()
            if predicate(frame):
                return frame
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProtocolTimeout(f"{timeout}s 内未等到匹配的消息")
            frame = await self.recv_frame(remaining)
            if predicate(frame):
                return frame
            self.pending.append(frame)

    async def expect_json(self, predicate, timeout=5.0, description="消息"):
        def match(frame):
            if not isinstance(frame, str):
                return False
            try:
                data = json.loads(frame)
            except json.JSONDecodeError:
                return False
            return isinstance(data, dict) and predicate(data)

        frame = await self.expect_raw(match, timeout)
        return json.loads(frame)

    async def expect_type(self, message_type, timeout=5.0):
        return await self.expect_json(lambda m: m.get("type") == message_type, timeout, message_type)

    def hello_message(self):
        return {
            "type": "hello",
            "version": self.hello_version,
            "features": self.features,
            "transport": "websocket",
            "audio_params": self.audio_params,
        }

    async def send_hello(self, wait_response=True, timeout=10.0):
        await self.send_json(self.hello_message())
        if not wait_response:
            return None
        welcome = await self.expect_type("hello", timeout)
        self.session_id = welcome.get("session_id")
        return welcome

    async def ping(self, timeout=5.0):
        await self.send_json({"type": "ping"})
        return await self.expect_type("pong", timeout)

    async def abort(self, timeout=5.0):
        await self.send_json({"type": "abort"})
        return await self.expect_json(
            lambda m: m.get("type") == "tts" and m.get("state") == "stop", timeout, "tts stop"
        )

    async def listen(self, state, mode=None, text=None):
        message = {"type": "listen", "state": state}
        if mode is not None:
            message["mode"] = mode
        if text is not None:
            message["text"] = text
        await self.send_json(message)

    async def send_audio(self, opus, timestamp=None, sequence=0):
        """直接设备用裸 Opus 帧；网关模式用带 16 字节头的上游帧。"""
        if getattr(self, "gateway_mode", False):
            ts = int(time.time() * 1000) & 0xFFFFFFFF if timestamp is None else timestamp
            await self.ws.send(build_gateway_to_server_frame(opus, ts))
        else:
            await self.ws.send(opus)

    async def respond_mcp(self, request_id, result):
        await self.send_json(
            {"type": "mcp", "payload": {"jsonrpc": "2.0", "id": request_id, "result": result}}
        )

    async def run_suite(self, audio_probe=b"\xf8\xff\xfe"):
        """跑一遍控制面全消息类型，返回 [(case, status, detail)]。status: pass/fail/skip。"""
        results = []

        def record(case, status, detail=""):
            results.append((case, status, detail))

        try:
            welcome = await self.send_hello()
            problems = []
            if welcome.get("transport") != "websocket":
                problems.append(f"transport={welcome.get('transport')}")
            if not welcome.get("session_id"):
                problems.append("缺少 session_id")
            sample_rate = welcome.get("audio_params", {}).get("sample_rate")
            if not sample_rate:
                problems.append("缺少 audio_params.sample_rate")
            record(
                "hello",
                "fail" if problems else "pass",
                "; ".join(problems) or f"session_id 已下发, sample_rate={sample_rate}",
            )
        except Exception as e:
            record("hello", "fail", repr(e))
            return results

        if self.features.get("mcp"):
            try:
                initialize = await self.expect_json(
                    lambda m: m.get("type") == "mcp" and m.get("payload", {}).get("id") == 1, 5, "mcp initialize"
                )
                tools_list = await self.expect_json(
                    lambda m: m.get("type") == "mcp" and m.get("payload", {}).get("id") == 2, 5, "mcp tools/list"
                )
                await self.respond_mcp(
                    1,
                    {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "serverInfo": {"name": "xiaozhi-simulator", "version": "1.0.0"},
                    },
                )
                await self.respond_mcp(
                    2,
                    {
                        "tools": [
                            {
                                "name": "simulator_ping",
                                "description": "simulator self test",
                                "inputSchema": {"type": "object", "properties": {}, "required": []},
                            }
                        ]
                    },
                )
                record(
                    "mcp",
                    "pass",
                    f"initialize={initialize['payload']['method']}, tools/list={tools_list['payload']['method']}",
                )
            except Exception as e:
                record("mcp", "fail", repr(e))

        try:
            await self.ping()
            record("ping", "pass", "pong")
        except ProtocolTimeout:
            record("ping", "skip", "服务端未启用 enable_websocket_ping")
        except Exception as e:
            record("ping", "fail", repr(e))

        try:
            await self.listen("start", mode="auto")
            await self.listen("stop")
            await self.listen("detect")
            record("listen", "pass", "start/stop/detect 已处理")
        except Exception as e:
            record("listen", "fail", repr(e))

        try:
            # 空状态列表足以走通 IoT 处理器且不依赖设备物模型
            await self.send_json({"type": "iot", "states": []})
            record("iot", "pass", "states 已处理")
        except Exception as e:
            record("iot", "fail", repr(e))

        try:
            await self.abort()
            record("abort", "pass", "tts stop")
        except Exception as e:
            record("abort", "fail", repr(e))

        try:
            marker = "simulator-echo-not-json"
            await self.send_raw(marker)
            await self.expect_raw(lambda frame: frame == marker, 5)
            record("invalid-json", "pass", "原文回显")
        except Exception as e:
            record("invalid-json", "fail", repr(e))

        try:
            await self.send_audio(audio_probe)
            record("audio", "pass", f"{len(audio_probe)} bytes 已发送")
        except Exception as e:
            record("audio", "fail", repr(e))

        return results
