# 设备模拟器

Phase 0 交付物：按 `dazhi/协议契约.md` 模拟 ESP32 设备的两种接入方式，另带一个接入压测工具。

## 安装

```bash
pip install -r requirements.txt   # 仅 MQTT 模式和 UDP 加解密测试需要
```

WebSocket 模式只依赖 xiaozhi-server 已有的 `websockets`。

## 用法

```bash
# 1) 直连 WebSocket，跑控制面全消息类型
python -m device_simulator ws --url ws://127.0.0.1:8000/xiaozhi/v1/ --mcp

# 服务端开启 server.auth.enabled 时，用 auth_key 现场生成 token
python -m device_simulator ws --url ws://127.0.0.1:8000/xiaozhi/v1/ --secret <auth_key> --token __generate__

# 2) 模拟 MQTT 网关的上游连接（验证 Python 的 ?from=mqtt_gateway 兼容路径）
python -m device_simulator gateway --url ws://127.0.0.1:8000/xiaozhi/v1/

# 3) MQTT+UDP 设备，需要先部署 xiaozhi-mqtt-gateway
python -m device_simulator mqtt --endpoint 127.0.0.1:1883 --device-id aa:bb:cc:dd:ee:ff --signature-key <MQTT_SIGNATURE_KEY>

# 4) 并发握手压测，输出 JSON 基线
python -m device_simulator load --url ws://127.0.0.1:8000/xiaozhi/v1/ --total 200 --concurrency 50 --out baseline.json
```

退出码：控制面用例全部通过返回 0；有 failed 返回 1；`skip` 不算失败（例如服务端未启用 ping）。

## 覆盖范围

| 用例 | WS 直连 | 网关上游 | MQTT+UDP 设备 |
|---|---|---|---|
| hello 握手 | ✅ | ✅ | ✅ |
| ping/pong | ✅（需服务端开启） | ✅ | MQTT |
| listen start/stop/detect | ✅ | ✅ | ✅ |
| iot states | ✅ | ✅ | ✅ |
| abort → tts stop | ✅ | ✅ | ✅ |
| MCP initialize / tools/list | ✅ | ✅ | 网关侧 |
| 非法 JSON 回显 | ✅ | ✅ | — |
| 二进制音频帧 | 裸 Opus | 16 字节头 | AES-CTR UDP |

MQTT+UDP 链路需要连接真实网关；CI 不执行，已在网关 `93f026a` 上做过一次本地联调（hello/listen/UDP 音频 3/3 通过）。CI 执行编码器单元测试和 WS/网关上游集成测试。

`server`（update_config/restart）是 manager-api 内部指令，不属于设备行为，模拟器不发。
