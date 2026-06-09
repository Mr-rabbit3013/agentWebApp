# 客户端设备注册接口

`POST /api/v1/devices/register`

将 RPA 机器人客户端注册到 AgentWebApp，并由服务端**按设备拉起独立子进程**，在子进程内调用 `engine_core.async_main_with_websocket` 与 robot 建立 WebSocket 长连接。

实现位置：`backend/app/api/v1/devices.py`（`register_client`）

---

## 1. 适用场景

- 自动化测试客户端（robot）启动后，向平台上报自身网络信息与目标设备 ID
- 平台侧需要与多台 robot 同时保持长连接，且**进程隔离**，避免多连接在同一 Python 进程内互相干扰
- 注册成功后，后续测试任务可通过 `engine_core` / `engine_api` 远程驱动该 robot

---

## 2. 前置条件

| 项 | 说明 |
|----|------|
| Python | **3.9**（`backend/libs` 中 engine wheel 要求） |
| engine 依赖 | 启动时由 `app.core.bootstrap_libs` 从 `backend/libs/*.whl` 自动安装 |
| Robot WS 服务 | 需先启动 robot 侧 WebSocket 服务端（如 `wy_robot_websocket.py`），与 `ws_url` 一致 |
| target_id | 机器人目标 ID（如 `R28M701VJTJ`），与测试脚本 `TARGET_ID` 含义相同 |

参考测试脚本：`backend/test/cloud_engine_android_tests_robot_websocket.py`

```python
WS_URL = "ws://127.0.0.1:8765"
TARGET_ID = "R28M701VJTJ"
async_main_with_websocket(targetId=TARGET_ID, ws_url=WS_URL, logger_switch=True, role='robot')
```

---

## 3. 请求

### 方法与路径

```
POST /api/v1/devices/register
Content-Type: application/json
```

### 请求体（`ClientDeviceRegister`）

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `device_id` | string | 是 | 设备唯一 ID，同一 ID 重复注册会更新记录并重建连接 |
| `ip` | string | 是 | 客户端 IP |
| `port` | int | 是 | 客户端端口，1–65535 |
| `ws_url` | string | 否 | WebSocket 地址；为空时自动拼接为 `ws://{ip}:{port}` |
| `target_id` | string | 否 | `engine_core` 的 `targetId`；为空时使用服务端环境变量 `RPA_TARGET_ID` |
| `device_name` | string | 否 | 展示名称 |
| `extra` | object | 否 | 扩展 JSON 字段 |

### 请求示例

```json
{
  "device_id": "robot-lab-01",
  "device_name": "实验室 Android 机器人",
  "ip": "127.0.0.1",
  "port": 8765,
  "ws_url": "ws://127.0.0.1:8765",
  "target_id": "R28M701VJTJ",
  "extra": {
    "platform": "android",
    "appium": true
  }
}
```

### cURL 示例

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/devices/register" \
  -H "Content-Type: application/json" \
  -d '{
    "device_id": "robot-lab-01",
    "ip": "127.0.0.1",
    "port": 8765,
    "ws_url": "ws://127.0.0.1:8765",
    "target_id": "R28M701VJTJ"
  }'
```

---

## 4. 响应

### 成功（200）

```json
{
  "message": "设备注册成功，已启动独立子进程建立 robot WebSocket 长连接",
  "ws_connected": true,
  "device": {
    "id": "a1b2c3d4e5f6",
    "device_id": "robot-lab-01",
    "device_name": "实验室 Android 机器人",
    "ip": "127.0.0.1",
    "port": 8765,
    "ws_url": "ws://127.0.0.1:8765",
    "target_id": "R28M701VJTJ",
    "status": "connecting",
    "last_error": "",
    "extra": { "platform": "android" },
    "registered_at": "2026-06-03 14:30:00",
    "last_seen_at": "2026-06-03 14:30:00",
    "connection_status": "connecting",
    "engine_core_available": true
  }
}
```

| 字段 | 说明 |
|------|------|
| `message` | 人类可读结果说明 |
| `ws_connected` | 注册瞬间连接是否处于 `connecting` 或 `connected` |
| `device.status` | 持久化到数据库的设备状态 |
| `device.connection_status` | 运行时 WebSocket 管理器中的实时连接状态 |
| `device.engine_core_available` | 服务端是否已安装 `engine_core` 且 worker 脚本可用 |

> 注意：`ws_connected=true` 仅表示子进程已成功拉起并进入连接流程；完全建连后 `connection_status` 会异步变为 `connected`，可通过 `GET /api/v1/devices/{device_id}` 轮询。

### 错误

| HTTP | 原因 |
|------|------|
| 400 | 缺少 `target_id`，且环境变量 `RPA_TARGET_ID` 也未配置 |
| 422 | 请求体校验失败（如 `port` 非法） |

```json
{
  "detail": "缺少 target_id（机器人目标 ID，如 R28M701VJTJ），请在注册体或环境变量 RPA_TARGET_ID 中配置"
}
```

---

## 5. 服务端处理流程

```
客户端 POST /devices/register
    │
    ├─ 校验 target_id（body 或 RPA_TARGET_ID）
    ├─ 写入/更新 client_devices 表
    ├─ status → connecting
    │
    └─ DeviceWsManager.connect()
           │
           ├─ [有 engine_core] 启动独立子进程
           │     python -u app/workers/device_ws_worker.py
           │       --device-id ... --target-id ... --ws-url ...
           │     └─ async_main_with_websocket(targetId, ws_url, role, ...)
           │
           ├─ [无 engine_core] 返回 error，不启动子进程
           │
           └─ 监控子进程 stdout JSON 状态 → 回调更新 DB
                  connecting → connected → disconnected / error
```

子进程脚本：`backend/app/workers/device_ws_worker.py`

---

## 6. 连接状态说明

| 状态 | 含义 |
|------|------|
| `connecting` | 子进程已启动，正在建立 WebSocket |
| `connected` | 长连接已建立，robot 可被远程调度 |
| `disconnected` | 连接已断开或子进程正常退出 |
| `error` | 建连失败或子进程异常退出（详见 `last_error`） |
| `offline` | 主动断开后的持久化状态 |
| `unregistered` | 已解除注册（`POST /unregister`），记录保留 |

---

## 7. 环境变量

在 `backend/.env` 中配置（参见 `.env.example`）：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RPA_TARGET_ID` | 空 | 注册请求未传 `target_id` 时的默认值 |
| `RPA_WS_ROLE` | `robot` | 传给 `async_main_with_websocket` 的 `role` |
| `RPA_LOGGER_SWITCH` | `true` | 是否开启 engine 日志 |
| `RPA_WS_CONNECT_TIMEOUT` | `30` | 子进程建连超时（秒） |
| `DEVICE_RECONNECT_ON_STARTUP` | `true` | 服务重启后自动重连已注册设备 |

---

## 8. 相关接口

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/api/v1/devices` | 列出所有已注册设备 |
| `GET` | `/api/v1/devices/{device_id}` | 查询单台设备及实时 `connection_status` |
| `POST` | `/api/v1/devices/unregister` | 解除注册：终止子进程，状态置为 `unregistered`（见 [device-unregister-README.md](./device-unregister-README.md)） |
| `POST` | `/api/v1/devices/{device_id}/disconnect` | 断开长连接，状态置为 `offline` |
| `DELETE` | `/api/v1/devices/{device_id}` | 断开连接并删除注册记录 |

---

## 9. 联调建议

1. 启动 robot WebSocket 服务端（监听 `8765` 或与 `ws_url` 一致）
2. 启动 AgentWebApp 后端（`./start.sh`，确保 Python 3.9 + `backend/libs` 安装成功）
3. 调用 `POST /api/v1/devices/register`
4. 用 `GET /api/v1/devices/{device_id}` 确认 `connection_status` 变为 `connected`
5. 日志中应出现类似：`设备 robot-lab-01 已启动 robot 连接子进程 pid=...`

---

## 10. OpenAPI

启动服务后可在 Swagger 中在线调试：

- 文档地址：<http://127.0.0.1:8000/docs>
- Tag：**devices** → `POST /api/v1/devices/register`
