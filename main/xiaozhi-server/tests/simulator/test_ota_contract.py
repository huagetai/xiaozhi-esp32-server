"""OTA 契约：设备通过 OTA 拿到 WebSocket 或 MQTT+UDP 参数。"""

import asyncio
import json

from core.api.ota_handler import OTAHandler
from device_simulator.protocol import mqtt_credentials


class FakeRequest:
    method = "POST"

    def __init__(self, body):
        self.headers = {
            "device-id": "aa:bb:cc:dd:ee:ff",
            "client-id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
            "device-model": "esp32s3",
            "device-version": "1.0.0",
        }
        self._body = json.dumps(body)

    async def text(self):
        return self._body


def make_config(mqtt_gateway=None):
    return {
        "server": {
            "ip": "127.0.0.1",
            "port": 8000,
            "http_port": 8003,
            "websocket": "ws://127.0.0.1:8000/xiaozhi/v1/",
            "vision_explain": "http://127.0.0.1:8003/mcp/vision/explain",
            "timezone_offset": 8,
            "auth_key": "simulator-test-secret",
            "auth": {"enabled": False, "allowed_devices": []},
            "mqtt_gateway": mqtt_gateway,
            "mqtt_signature_key": "mqtt-secret",
        },
        "firmware_cache_ttl": 30,
    }


def ota_response(config):
    handler = OTAHandler(config)
    response = asyncio.run(handler.handle_post(FakeRequest({"board": {"type": "esp32s3"}, "application": {"version": "1.0.0"}})))
    return json.loads(response.text)


def test_ota_returns_websocket_when_no_gateway():
    data = ota_response(make_config())
    assert data["websocket"] == {"url": "ws://127.0.0.1:8000/xiaozhi/v1/", "token": ""}
    assert "mqtt" not in data
    assert data["firmware"] == {"version": "1.0.0", "url": ""}
    assert data["server_time"]["timezone_offset"] == 480


def test_ota_returns_mqtt_credentials_matching_simulator():
    data = ota_response(make_config(mqtt_gateway="127.0.0.1:1883"))
    expected = mqtt_credentials("esp32s3", "aa:bb:cc:dd:ee:ff", "mqtt-secret")
    assert data["mqtt"] == {
        "endpoint": "127.0.0.1:1883",
        "client_id": expected["client_id"],
        "username": expected["username"],
        "password": expected["password"],
        "publish_topic": "device-server",
        "subscribe_topic": "devices/p2p/aa_bb_cc_dd_ee_ff",
    }
    assert "websocket" not in data
