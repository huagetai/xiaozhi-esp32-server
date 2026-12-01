# Phase 0 交付报告

| 项目 | 内容 |
|---|---|
| 阶段 | Phase 0 基线（PRD §7、技术架构 §12） |
| 日期 | 2026-12-01 |
| 代码基线 | `18049c7`（xiaozhi-esp32-server 0.9.8） |
| 关联文档 | `dazhi/PRD.md`、`dazhi/技术架构.md`、`dazhi/协议契约.md` |

## 1. 交付物

| PRD Phase 0 要求 | 交付物 | 状态 |
|---|---|---|
| 协议契约文档 | `dazhi/协议契约.md` v1.0 | 已交付，待评审 |
| 设备模拟器（WS + MQTT/UDP） | `main/xiaozhi-server/device_simulator/` | 已交付 |
| 模拟器全用例 | `main/xiaozhi-server/tests/simulator/` 13 个测试 | 13/13 通过 |
| CI 门禁 | `.github/workflows/test.yml` 纳入模拟器依赖与用例 | 已更新，待 CI 实跑 |
| 压测基线 | `dazhi/baseline/ws-baseline-2026-12-01.json` | 已归档（控制面基线） |

### 1.1 协议契约

覆盖四条链路：

- OTA：WebSocket 与 MQTT 参数下发、token/凭据算法。
- WebSocket 直连：握手、全部控制消息、裸 Opus 音频、超时行为。
- MQTT+UDP：主题、鉴权、UDP 16 字节头、AES-128-CTR、udp_probe、goodbye、呼叫。
- 内部接口：manager-api ↔ Python 的路径、鉴权与 `update_config`/`restart` 推送。

每条二进制格式都带黄金向量，测试直接引用同一组数值，防止文档与实现漂移。

### 1.2 设备模拟器

```bash
cd main/xiaozhi-server

# WebSocket 直连（7 类用例）
python -m device_simulator ws --url ws://127.0.0.1:8000/xiaozhi/v1/ --mcp

# 网关上游路径（验证 ?from=mqtt_gateway）
python -m device_simulator gateway --url ws://127.0.0.1:8000/xiaozhi/v1/

# MQTT+UDP 设备（需要真实网关 + paho-mqtt）
python -m device_simulator mqtt --endpoint <gw-host>:1883 \
  --device-id aa:bb:cc:dd:ee:ff --signature-key <MQTT_SIGNATURE_KEY>

# 压测
python -m device_simulator load --url ws://127.0.0.1:8000/xiaozhi/v1/ \
  --total 500 --concurrency 50 --out baseline.json
```

覆盖用例：hello、ping/pong、listen start/stop/detect、iot、abort、MCP initialize/tools/list、非法 JSON 回显、二进制音频（裸 Opus / 网关 16 字节帧 / UDP AES-CTR）。

### 1.3 CI 门禁

- 现有 Python/Java/Web 三条门禁保留。
- Python 任务新增 `cryptography`（仅模拟器 UDP 黄金向量需要），并自动收集 `tests/simulator/`。
- 模拟器测试不依赖模型密钥、MySQL、Redis、网关，进程内起真服务端，CI 可稳定执行。

### 1.4 压测基线

当前唯一部署形态是本机 Docker 全模块（Python + manager-api + MySQL + Redis），没有生产集群。基线分两层：

**部署基线（本地 Docker，真实鉴权 + manager-api 配置拉取）**

| 连接 / 并发 | 成功 / 失败 | P50 | P95 | P99 | 总耗时 |
|---|---|---|---|---|---|
| 100 / 20 | 100 / 0 | 330.82 ms | 351.16 ms | 358.32 ms | 1.816 s |
| 500 / 50 | 500 / 0 | 850.03 ms | 1045.68 ms | 1081.92 ms | 9.574 s |

文件：`dazhi/baseline/ws-docker-baseline-100-2026-12-01.json`、`dazhi/baseline/ws-docker-baseline-500-2026-12-01.json`。

口径：开发机 Windows 11 / 28 逻辑核 / Python 3.10.22；每连接使用同一已绑定设备 ID、独立 client-id 和 `server.secret` 生成的 token；每次握手包含鉴权、manager-api `agent-models` 查询和 hello，不触发 ASR/LLM/TTS 推理。

**接入层基线（进程内服务端，无模型）**

`dazhi/baseline/ws-baseline-2026-12-01.json`：

| 指标 | 值 |
|---|---|
| 连接总数 / 并发 | 500 / 50 |
| 成功 / 失败 | 500 / 0 |
| 握手时延 P50 | 75.47 ms |
| 握手时延 P95 | 86.43 ms |
| 握手时延 P99 | 87.95 ms |
| 总耗时 | 0.909 s |

该数据只用于接入层回归对比，不代表部署容量。

## 2. 验收证据

| 项 | 结果 |
|---|---|
| 契约文档 | `dazhi/协议契约.md` |
| 模拟器编码器黄金向量 | 通过（网关帧、UDP 头 + AES-CTR、HMAC token、MQTT 凭据） |
| OTA 契约 | 通过（WebSocket / MQTT 两个分支） |
| Python 网关兼容路径 | 通过（16 字节头收、发双向） |
| MQTT+UDP 模拟器联调 | 通过（网关 `93f026a`，hello/listen/UDP 加密音频 3/3；网关日志确认解密转发） |
| 真实 ESP32-S3 WebSocket | 通过（`bread-compact-wifi` 2.6.0，Docker 全模块，7 类消息 + ASR/LLM/TTS 对话） |
| 真实 ESP32-S3 MQTT+UDP | 通过（同一设备重启 OTA 后走 MQTT：鉴权、MCP 6 个工具、UDP 上行、TTS 下行、ASR/LLM 全链路；用户确认设备实际出声） |
| 进程内真服务端集成 | 通过（hello/ping/abort/listen/非法 JSON/MCP/网关 URL） |
| CLI 全用例 | 8/8 通过 |
| 压测基线 | 本地 Docker 500/50 成功；P95 1045.68 ms，已归档 |

本地执行记录：

```
$ pytest tests/simulator -q
13 passed

$ python -m device_simulator ws --url ws://127.0.0.1:<port>/xiaozhi/v1/ --mcp
[PASS] hello / mcp / ping / listen / iot / abort / invalid-json / audio
8/8 passed, 0 skipped, 0 failed

$ python -m device_simulator mqtt --endpoint 127.0.0.1:18883 \
    --device-id aa:bb:cc:dd:ee:ff --signature-key MqttSecret1
[PASS] hello / listen / audio
3/3 passed, 0 skipped, 0 failed
```

网关日志同时记录 `收到UDP音频数据 ... 转发到WebSocket，长度: 3, 时间戳: ..., 序列号: 1`，证明 UDP 头与 AES-128-CTR 解密正确；Python 侧收到 `连接来自:MQTT网关`、hello、listen 与 MCP `tools/list` 响应。

实机验证记录（2026-12-01，ESP32-S3 `bread-compact-wifi` 2.6.0）：

- WebSocket：`protocol-version:1`，hello 携带 `mcp/mcp_20260728/udp_probe/glyph_push/text_font`，设备 MCP 返回 6 个工具；ASR/LLM/TTS 完整对话。
- MQTT+UDP：重启后 OTA 返回 `mqtt.endpoint=192.168.0.100:1883`，固件优先 MQTT；网关日志出现 `通话开始` 与 UDP hello（`transport:udp`、`udp.server=192.168.0.100:8884`），上行 Opus 约 143 字节/包、sequence 递增；ASR 识别“在对你进行测试”、LLM 回复、TTS 下发均正常。

说明：本地开发环境的完整 `pytest tests/` 受 pytest 9 + anyio 插件兼容性问题阻断（`test_current_time.py` 收集报错，与本阶段改动无关），因此只跑了 `tests/simulator`；CI 使用既有 Python 3.10 环境执行全量用例。

## 3. G0 门禁状态

| G0 条件 | 状态 |
|---|---|
| 契约文档评审通过 | 文档已交付，评审待进行 |
| 模拟器跑通现有两种接入 | 通过：WS 直连、网关上游、MQTT+UDP 模拟器；实机 WS 与实机 MQTT+UDP 也已跑通 |
| CI 全绿 | 通过（fork PR #1：Python / Java / Vue 全绿） |

## 4. 协议决策与未闭环

### 4.1 已决策（2026-12-01）

1. **采样率回显**：服务端 hello 的 `audio_params.sample_rate` 以 `xiaozhi.audio_params.sample_rate` 为准；`format/channels/frame_duration` 保持回显客户端。代码与测试已更新。
2. **udp_probe**：Phase 4 Rust 网关首发实现并声明 `features.udp_probe=true`；Node 网关保持 legacy，双跑期间按网关分组对比指标。
3. **Java/Python OTA**：Phase 0 冻结两套凭据生成规则，设备必须原样使用同一响应里的 `client_id/username/password`；Phase 2 统一为一套算法（建议以 Java 全模块格式为准）并加共享契约测试。

### 4.2 未闭环与风险

| 项 | 说明 | 建议 |
|---|---|---|
| 真实网关联调 | 已完成模拟器 + 真实 ESP32-S3 的 WS/MQTT+UDP 全链路验证 | 无（Phase 4 再做新旧网关双跑） |
| 网关 token username 对齐 | 源码与实测确认：网关把 MAC 的 `_` 归一化为 `:`，token username 与 `device-id` 头一致 | 已闭环 |
| udp_probe | 决策：Phase 4 首发实现并声明；Node 网关 legacy | Phase 4 实现 + 黄金测试 |
| 设备呼叫接口 | Python 调用 `/device/address-book/lookup`，Java 当前无对应路由 | Phase 2 修复 |
| OTA 差异 | 决策：Phase 0 冻结两套实现，Phase 2 统一 | Phase 2 加共享契约测试 |
| 基线环境 | 当前只有本地 Docker 部署，已按该形态采集 100/20 和 500/50 握手基线 | 未来上集群后再补生产基线 |
| SAST/SCA 未接入 | 存量依赖与代码告警会让新门禁长期红，Phase 0 只保留原有的 pytest/Maven/前端门禁 | Phase 2 安全改造时一并接入，先以报告模式运行 |

## 5. 下一步（Phase 1 输入）

1. 评审并冻结 `dazhi/协议契约.md`；后续破坏性变更必须先改契约与黄金向量。
2. 把模拟器接入 Vue 3 迁移的契约测试（管理端 API 侧另建契约）。
3. Phase 2 统一 Java/Python OTA 凭据生成，并加共享契约测试。
4. Phase 4 实现并声明 `udp_probe`；完成新旧网关双跑对比。
5. 本地 Docker 上按 `device_simulator load` 回归；未来上集群后再采集生产基线。
