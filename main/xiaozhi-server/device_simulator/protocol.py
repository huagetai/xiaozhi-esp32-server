"""设备模拟器共用的协议编解码。

黄金向量与字段偏移见 dazhi/协议契约.md，改动这里必须同步更新契约文档和测试。
"""

import base64
import hashlib
import hmac
import json
import time

GATEWAY_FRAME_SIZE = 16
UDP_HEADER_SIZE = 16
UDP_AUDIO_TYPE = 0x01
UDP_PROBE_TYPE = 0x02


def aes_available() -> bool:
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:
        return False


def aes_ctr(key: bytes, iv: bytes, data: bytes) -> bytes:
    """AES-128-CTR；网关与固件都用 16 字节包头的原始字节作为 IV。"""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as e:  # pragma: no cover - 由 aes_available 提前判断
        raise RuntimeError("UDP 加密需要 cryptography：pip install cryptography") from e
    encryptor = Cipher(algorithms.AES(key), modes.CTR(iv)).encryptor()
    return encryptor.update(data) + encryptor.finalize()


# ---------------------------------------------------------------------------
# 网关 <-> xiaozhi-server 的 WebSocket 二进制帧
# ---------------------------------------------------------------------------

def build_gateway_to_server_frame(opus: bytes, timestamp: int) -> bytes:
    """MQTT 网关发往 Python 的音频帧：[0:8]=0, [8:12]=时间戳, [12:16]=长度。"""
    return bytes(8) + timestamp.to_bytes(4, "big") + len(opus).to_bytes(4, "big") + opus


def build_server_to_gateway_frame(opus: bytes, timestamp: int, sequence: int) -> bytes:
    """Python 发往 MQTT 网关的音频帧（sendAudioHandle._send_to_mqtt_gateway）。"""
    return (
        bytes([UDP_AUDIO_TYPE, 0])
        + len(opus).to_bytes(2, "big")
        + sequence.to_bytes(4, "big")
        + timestamp.to_bytes(4, "big")
        + len(opus).to_bytes(4, "big")
        + opus
    )


def parse_server_to_gateway_frame(data: bytes):
    """解析 Python -> 网关帧，返回 (sequence, timestamp, opus)。"""
    if len(data) < GATEWAY_FRAME_SIZE or data[0] != UDP_AUDIO_TYPE:
        raise ValueError("不是合法的网关音频帧")
    sequence = int.from_bytes(data[4:8], "big")
    timestamp = int.from_bytes(data[8:12], "big")
    opus_len = int.from_bytes(data[12:16], "big")
    if len(data) != GATEWAY_FRAME_SIZE + opus_len:
        raise ValueError("音频帧长度与头部声明不一致")
    return sequence, timestamp, data[GATEWAY_FRAME_SIZE:]


# ---------------------------------------------------------------------------
# 设备 <-> 网关的 UDP 音频包
# ---------------------------------------------------------------------------

def build_udp_audio_packet(
    key: bytes,
    ssrc: int,
    timestamp: int,
    sequence: int,
    opus: bytes,
    flags: int = 0,
) -> bytes:
    """16 字节包头 + AES-128-CTR(opus)，包头同时作为加密 IV。"""
    header = (
        bytes([UDP_AUDIO_TYPE, flags])
        + len(opus).to_bytes(2, "big")
        + ssrc.to_bytes(4, "big")
        + timestamp.to_bytes(4, "big")
        + sequence.to_bytes(4, "big")
    )
    return header + aes_ctr(key, header, opus)


def parse_udp_audio_packet(key: bytes, data: bytes) -> dict:
    """解析并解密设备音频包。"""
    if len(data) < UDP_HEADER_SIZE or data[0] != UDP_AUDIO_TYPE:
        raise ValueError("不是合法的 UDP 音频包")
    payload_len = int.from_bytes(data[2:4], "big")
    if len(data) != UDP_HEADER_SIZE + payload_len:
        raise ValueError("UDP 音频长度与头部声明不一致")
    return {
        "flags": data[1],
        "ssrc": int.from_bytes(data[4:8], "big"),
        "timestamp": int.from_bytes(data[8:12], "big"),
        "sequence": int.from_bytes(data[12:16], "big"),
        "opus": aes_ctr(key, data[:UDP_HEADER_SIZE], data[UDP_HEADER_SIZE:]),
    }


def build_udp_probe_packet(key: bytes, ssrc: int, sequence: int) -> bytes:
    """固件 udp_probe 通道探测包：16 字节头 + 16 字节 HMAC-SHA256 截断。"""
    header = bytes([UDP_PROBE_TYPE, 0, 0, 16]) + ssrc.to_bytes(4, "big") + bytes(4) + sequence.to_bytes(4, "big")
    return header + hmac.new(key, header, hashlib.sha256).digest()[:16]


# ---------------------------------------------------------------------------
# 鉴权与 OTA 下发的 MQTT 参数
# ---------------------------------------------------------------------------

def generate_ws_token(secret_key: str, client_id: str, username: str, timestamp: int = None) -> str:
    """与 core/auth.py AuthManager.generate_token 完全一致。"""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    digest = hmac.new(
        secret_key.encode("utf-8"), f"{client_id}|{username}|{ts}".encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=") + f".{ts}"


def generate_mqtt_password(client_id: str, username: str, signature_key: str) -> str:
    """与 core/api/ota_handler.py generate_password_signature 完全一致（标准 Base64）。"""
    digest = hmac.new(
        signature_key.encode("utf-8"), f"{client_id}|{username}".encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def mqtt_credentials(device_model: str, device_id: str, signature_key: str) -> dict:
    """按 OTA 响应规则生成 MQTT 连接参数与主题。"""
    group_id = f"GID_{device_model}".replace(":", "_").replace(" ", "_")
    mac_safe = device_id.replace(":", "_")
    client_id = f"{group_id}@@@{mac_safe}@@@{mac_safe}"
    username = base64.b64encode(json.dumps({"ip": "unknown"}).encode("utf-8")).decode("utf-8")
    return {
        "client_id": client_id,
        "username": username,
        "password": generate_mqtt_password(client_id, username, signature_key),
        "publish_topic": "device-server",
        "subscribe_topic": f"devices/p2p/{mac_safe}",
    }
