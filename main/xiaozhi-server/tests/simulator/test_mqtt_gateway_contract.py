"""Python 侧 MQTT 网关兼容路径：16 字节头的收发。"""

import asyncio
import queue

from core.connection import ConnectionHandler
from core.handle.sendAudioHandle import _send_to_mqtt_gateway
from device_simulator.protocol import (
    build_gateway_to_server_frame,
    build_server_to_gateway_frame,
)


class FakeWebSocket:
    def __init__(self):
        self.sent = []

    async def send(self, data):
        self.sent.append(data)


class FakeConn:
    def __init__(self):
        self.asr_audio_queue = queue.Queue()
        self.client_aec = False
        self.websocket = FakeWebSocket()

    def _decode_opus_packet(self, data):
        return b"PCM:" + data


def test_gateway_audio_frame_is_parsed_as_timestamp_and_payload():
    conn = FakeConn()
    frame = build_gateway_to_server_frame(b"opus-bytes", timestamp=0x11223344)
    handled = asyncio.run(ConnectionHandler._process_mqtt_audio_message(conn, frame))
    assert handled is True
    assert conn.asr_audio_queue.get_nowait() == b"PCM:opus-bytes"


def test_server_audio_frame_matches_gateway_wire_format():
    conn = FakeConn()
    asyncio.run(_send_to_mqtt_gateway(conn, b"opus-bytes", 0x11223344, 7))
    assert conn.websocket.sent == [build_server_to_gateway_frame(b"opus-bytes", 0x11223344, 7)]
