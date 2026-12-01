"""MQTT + UDP 设备模拟器（对应外部 xiaozhi-mqtt-gateway）。

需要 paho-mqtt：pip install paho-mqtt。CI 不跑真实网关用例，这里只做本地/联调使用。
"""

import json
import queue
import socket
import time
import uuid

from .protocol import build_udp_audio_packet, mqtt_credentials


class MqttUdpDevice:
    def __init__(
        self,
        endpoint,
        device_model,
        device_id,
        signature_key,
        keepalive=240,
        connect_timeout=10,
    ):
        try:
            import paho.mqtt.client as mqtt
        except ImportError as e:
            raise RuntimeError("MQTT 模拟器需要 paho-mqtt：pip install paho-mqtt") from e
        self._mqtt = mqtt
        host, _, port = endpoint.partition(":")
        self.host = host
        self.port = int(port or 1883)
        self.keepalive = keepalive
        self.connect_timeout = connect_timeout
        creds = mqtt_credentials(device_model, device_id, signature_key)
        self.publish_topic = creds["publish_topic"]
        self.subscribe_topic = creds["subscribe_topic"]
        self.client_id = creds["client_id"]
        self.username = creds["username"]
        self.password = creds["password"]
        self.client = None
        self.connected = None
        self.inbox = queue.Queue()
        self.udp = None
        self.udp_key = None
        self.udp_ssrc = None
        self.sequence = 0
        self.server_hello = None

    def _on_connect(self, _client, _userdata, _flags, reason_code, _properties=None):
        failed = getattr(reason_code, "is_failure", None)
        if failed is None:
            failed = reason_code != 0
        if not failed:
            self.connected.set()

    def _on_message(self, _client, _userdata, message):
        try:
            payload = json.loads(message.payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if isinstance(payload, dict) and payload.get("type") == "hello":
            self.server_hello = payload
            self.connected.set()
        self.inbox.put(payload)

    def connect(self):
        import threading

        self.connected = threading.Event()
        try:
            self.client = self._mqtt.Client(
                self._mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id, protocol=self._mqtt.MQTTv311
            )
        except AttributeError:  # paho-mqtt 1.x
            self.client = self._mqtt.Client(client_id=self.client_id, protocol=self._mqtt.MQTTv311)
        self.client.username_pw_set(self.username, self.password)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.connect(self.host, self.port, self.keepalive)
        self.client.loop_start()
        if not self.connected.wait(self.connect_timeout):
            raise TimeoutError(f"{self.connect_timeout}s 内未连上 MQTT {self.host}:{self.port}")
        self.client.subscribe(self.subscribe_topic, qos=0)
        return self

    def send_json(self, payload):
        self.client.publish(self.publish_topic, json.dumps(payload, ensure_ascii=False), qos=0)

    def recv_json(self, timeout=10):
        try:
            return self.inbox.get(timeout=timeout)
        except queue.Empty as e:
            raise TimeoutError(f"{timeout}s 内未收到 MQTT 下行消息") from e

    def _respond_mcp(self, payload):
        """网关会在 hello 前后发 MCP initialize/tools/list，设备需应答。"""
        method = payload.get("method")
        request_id = payload.get("id")
        if request_id is None:
            return
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "serverInfo": {"name": "xiaozhi-simulator", "version": "1.0.0"},
            }
        elif method == "tools/list":
            result = {"tools": []}
        else:
            result = {}
        self.send_json(
            {"type": "mcp", "payload": {"jsonrpc": "2.0", "id": request_id, "result": result}}
        )

    def open_audio_channel(self, timeout=15):
        self.send_json(
            {
                "type": "hello",
                "version": 3,
                "features": {"mcp": True, "aec": False},
                "transport": "udp",
                "audio_params": {
                    "format": "opus",
                    "sample_rate": 16000,
                    "channels": 1,
                    "frame_duration": 60,
                },
            }
        )
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{timeout}s 内未收到 UDP hello")
            message = self.recv_json(remaining)
            if message.get("type") == "mcp":
                self._respond_mcp(message.get("payload") or {})
                continue
            if message.get("type") == "hello":
                hello = message
                break
        udp = hello.get("udp") or {}
        self.udp_key = bytes.fromhex(udp["key"])
        nonce = bytes.fromhex(udp["nonce"])
        self.udp_ssrc = int.from_bytes(nonce[4:8], "big")
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.connect((udp["server"], int(udp["port"])))
        self.server_hello = hello
        return hello

    def send_audio(self, opus, timestamp=None):
        ts = int(time.time() * 1000) & 0xFFFFFFFF if timestamp is None else timestamp
        self.sequence += 1
        self.udp.send(build_udp_audio_packet(self.udp_key, self.udp_ssrc, ts, self.sequence, opus))

    def run_smoke(self):
        """hello -> listen start/stop -> 一个 UDP 音频包 -> goodbye，验证网关链路可用。"""
        results = []
        try:
            hello = self.open_audio_channel()
            has_udp = bool(hello.get("udp", {}).get("server"))
            results.append(("hello", "pass" if has_udp else "fail", f"session_id={hello.get('session_id')}"))
        except Exception as e:
            results.append(("hello", "fail", repr(e)))
            return results
        try:
            self.send_json({"type": "listen", "state": "start", "mode": "auto"})
            self.send_json({"type": "listen", "state": "stop"})
            results.append(("listen", "pass", "start/stop 已发送"))
        except Exception as e:
            results.append(("listen", "fail", repr(e)))
        try:
            # 网关会解密并转发给 Python；内容不要求是有效 Opus（本用例只验证 UDP 封装）
            self.send_audio(b"\xf8\xff\xfe")
            results.append(("audio", "pass", "UDP 加密音频包已发送"))
        except Exception as e:
            results.append(("audio", "fail", repr(e)))
        return results

    def close(self):
        try:
            if self.client is not None:
                try:
                    self.send_json({"type": "goodbye"})
                    time.sleep(0.2)
                except Exception:
                    pass
                try:
                    self.client.loop_stop()
                    self.client.disconnect()
                except Exception:
                    pass
        finally:
            if self.udp is not None:
                self.udp.close()
                self.udp = None
