# 客户端设备解除注册接口

`POST /api/v1/devices/unregister`

终止指定设备对应的 **robot WebSocket 连接子进程**，并将数据库中的设备状态标记为 **`unregistered`**（保留历史记录，不删行）。

实现位置：`backend/app/api/v1/devices.py`（`unregister_client`）

---

## 1. 适用场景

- Robot 客户端即将下线，需由平台侧主动结束长连接与子进程
- 测试任务结束，释放服务端对该设备的调度能力
- 解除注册后自动从活跃测试组中移除该机器人
- 仪表盘点击「解除注册」，与本文档接口行为一致
- 需要保留设备注册历史（IP、端口、target_id 等），仅标记为已解除注册

> 若需**删除**数据库记录，请使用 `DELETE /api/v1/devices/{device_id}`。  
> 若仅需临时断开、状态为 `offline`，请使用 `POST /api/v1/devices/{device_id}/disconnect`。

---

## 2. 前置条件

| 项 | 说明 |
|----|------|
| 设备已存在 | `device_id` 须在 `client_devices` 表中有记录（通常由 `POST /register` 写入） |
| 子进程（可选） | 若设备曾注册成功，可能存在运行中的 `device_ws_worker.py` 子进程；本接口会尝试终止 |

---

## 3. 请求

### 方法与路径

```
POST /api/v1/devices/unregister
Content-Type: application/json
```

### 请求体（`ClientDeviceUnregister`）

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `device_id` | string | 是 | 要解除注册的设备唯一 ID，与注册时传入的 `device_id` 一致 |

### 请求示例

```json
{
  "device_id": "robot-lab-01"
}
```

### cURL 示例

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/devices/unregister" \
  -H "Content-Type: application/json" \
  -d '{"device_id": "robot-lab-01"}'
```

### Python 示例

```python
import urllib.request
import json

payload = {"device_id": "robot-lab-01"}
req = urllib.request.Request(
    "http://127.0.0.1:8000/api/v1/devices/unregister",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req) as resp:
    print(resp.read().decode())
```

---

## 4. 响应

### 成功（200）

```json
{
  "message": "设备已解除注册，子进程已结束",
  "subprocess_stopped": true,
  "device": {
    "id": "a1b2c3d4e5f6",
    "device_id": "robot-lab-01",
    "device_name": "实验室 Android 机器人",
    "ip": "127.0.0.1",
    "port": 8765,
    "ws_url": "ws://127.0.0.1:8765",
    "target_id": "R28M701VJTJ",
    "status": "unregistered",
    "last_error": "",
    "extra": { "platform": "android" },
    "registered_at": "2026-06-03 14:30:00",
    "last_seen_at": "2026-06-08 18:45:00",
    "connection_status": "disconnected",
    "engine_core_available": true
  }
}
```

| 字段 | 说明 |
|------|------|
| `message` | 人类可读结果说明 |
| `subprocess_stopped` | 解除注册**之前**是否存在运行中的子进程（`true` 表示曾拉起过 worker 子进程） |
| `device.status` | 固定为 `unregistered` |
| `device.connection_status` | 解除后运行时状态，通常为 `disconnected` |
| `device.last_error` | 解除注册时会清空 |

### 错误

| HTTP | 原因 | `detail` 示例 |
|------|------|----------------|
| 400 | `device_id` 为空或仅空白 | `"device_id 不能为空"` |
| 404 | 数据库中无该设备 | `"设备不存在"` |
| 422 | 请求体校验失败（缺少 `device_id`） | Pydantic 校验错误详情 |

```json
{
  "detail": "设备不存在"
}
```

---

## 5. 服务端处理流程

```
客户端 POST /devices/unregister
    │
    ├─ 校验 device_id 非空
    ├─ 查询 client_devices 表
    │
    ├─ 记录 had_subprocess = 子进程 PID 是否存在
    │
    ├─ DeviceWsManager.disconnect(device_id)
    │     ├─ SIGTERM 终止子进程组
    │     ├─ 取消 stdout 监控 asyncio 任务
    │     └─ 运行时 connection_status → disconnected
    │
    ├─ TestGroupOrchestrator.on_device_offline(device_id)
    │     └─ 从活跃测试组移除该机器人成员并重算组状态
    │
    ├─ DeviceService.unregister(device_id)
    │     ├─ status → unregistered
    │     ├─ last_error → ""
    │     └─ last_seen_at → 当前时间
    │
    └─ 返回 ClientDeviceUnregisterResponse
```

---

## 6. 状态说明

| 状态 | 含义 |
|------|------|
| `unregistered` | 已解除注册；记录保留，不会自动重连（除非再次调用 `POST /register`） |
| `disconnected` | 运行时连接管理器中的状态，表示当前无活跃 WebSocket 子进程 |

解除注册后再次上线：调用 `POST /api/v1/devices/register`，使用相同 `device_id` 会更新记录并重新拉起子进程。

---

## 7. 与其他接口对比

| 方法 | 路径 | 终止子进程 | 保留 DB 记录 | 持久化 `status` |
|------|------|------------|--------------|-----------------|
| `POST` | `/api/v1/devices/unregister` | 是 | 是 | `unregistered` |
| `POST` | `/api/v1/devices/{device_id}/disconnect` | 是 | 是 | `offline` |
| `DELETE` | `/api/v1/devices/{device_id}` | 是 | 否（删除行） | — |
| `POST` | `/api/v1/devices/register` | 先断旧连再建新连 | 是（更新） | `connecting` → … |

---

## 8. 前端联调

仪表盘 `DashboardView` 设备列表提供「解除注册」按钮，调用：

```
POST /api/v1/devices/unregister
Body: { "device_id": "<行内 device_id>" }
```

成功后刷新 `/api/v1/dashboard/stats`，对应设备 `status` 显示为「已解除注册」。

---

## 9. OpenAPI / Swagger

启动服务后在线调试：

- 文档地址：<http://127.0.0.1:8000/docs>
- Tag：**devices** → `POST /api/v1/devices/unregister`
