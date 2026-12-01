"""协议编解码黄金向量：改动协议实现必须同步更新 dazhi/协议契约.md。"""

import base64
import hashlib
import hmac

import pytest

from core.auth import AuthManager
from device_simulator import protocol


def test_gateway_upstream_frame_golden():
    frame = protocol.build_gateway_to_server_frame(b"abc", 0x11223344)
    assert frame.hex() == "00000000000000001122334400000003616263"


def test_server_downstream_frame_golden():
    frame = protocol.build_server_to_gateway_frame(b"abc", 0x11223344, 5)
    assert frame.hex() == "01000003000000051122334400000003616263"
    assert protocol.parse_server_to_gateway_frame(frame) == (5, 0x11223344, b"abc")


def test_udp_audio_packet_golden():
    if not protocol.aes_available():
        pytest.skip("需要 cryptography 才能跑 UDP 加解密向量")
    key = bytes(range(16))
    packet = protocol.build_udp_audio_packet(key, 0x01020304, 0x11223344, 5, b"abc")
    # 头部 + openssl aes-128-ctr 计算出的密文
    assert packet.hex() == "01000003010203041122334400000005cfa242"
    parsed = protocol.parse_udp_audio_packet(key, packet)
    assert parsed == {
        "flags": 0,
        "ssrc": 0x01020304,
        "timestamp": 0x11223344,
        "sequence": 5,
        "opus": b"abc",
    }


def test_udp_probe_packet_uses_truncated_hmac():
    key = bytes(range(16))
    packet = protocol.build_udp_probe_packet(key, 0x01020304, 5)
    assert packet[:16].hex() == "02000010010203040000000000000005"
    assert packet[16:] == hmac.new(key, packet[:16], hashlib.sha256).digest()[:16]


def test_ws_token_matches_server_authmanager():
    token = protocol.generate_ws_token("test-secret", "client-1", "aa:bb:cc:dd:ee:ff", 1700000000)
    assert token == "YJj7W0vtxh7Iy-f0nTjq3AnXNyugD_d9nucH0_nzRlU.1700000000"
    # 用服务端实现反向验证（黄金向量时间戳会过期，这里现生成），防止两边一起写错
    fresh = protocol.generate_ws_token("test-secret", "client-1", "aa:bb:cc:dd:ee:ff")
    assert AuthManager("test-secret").verify_token(fresh, "client-1", "aa:bb:cc:dd:ee:ff")


def test_mqtt_credentials_match_ota_rules():
    creds = protocol.mqtt_credentials("esp32s3", "aa:bb:cc:dd:ee:ff", "mqtt-secret")
    assert creds == {
        "client_id": "GID_esp32s3@@@aa_bb_cc_dd_ee_ff@@@aa_bb_cc_dd_ee_ff",
        "username": "eyJpcCI6ICJ1bmtub3duIn0=",
        "password": "KQTnEDtUC0xdxMYH2J0UHPH+LoTVJBoy2n1nODBzXcU=",
        "publish_topic": "device-server",
        "subscribe_topic": "devices/p2p/aa_bb_cc_dd_ee_ff",
    }
    expected = base64.b64encode(
        hmac.new(b"mqtt-secret", f"{creds['client_id']}|{creds['username']}".encode(), hashlib.sha256).digest()
    ).decode()
    assert creds["password"] == expected
