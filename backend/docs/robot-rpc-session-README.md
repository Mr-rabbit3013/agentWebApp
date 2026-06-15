# Robot 远程 RPC 会话编排接口

本文档定义 **AgentWebApp 后端 ↔ device_ws_worker 子进程 ↔ Robot 客户端** 之间的远程 RPC 与会话编排协议。

实现参考：`backend/app/workers/device_ws_worker.py`（`invoke_native_method` 调用方式）  
关联文档：[device-register-README.md](./device-register-README.md)

> **状态：设计稿（待审核）**  
> 本文档中的 HTTP 路径与 RPC 类名均为**拟定接口**，审核通过后再落地代码。

---

## 1. 适用场景

- 测试大厅选定场景后，对**已注册且 `connection_status=connected`** 的设备启动自动化牌局
- Worker 子进程通过 `engine_core` WebSocket 长连接，以 **Remote Function Call** 驱动 Robot 进入游戏、初始化、感知、执行动作
- 后端按场景 JSON（`test_robot_id` / `robot_script` / `play_sequence`）编排步骤，并记录每步 **action 执行前后** 数据

---

## 2. 参与方与职责

| 参与方 | 职责 |
|--------|------|
| **Frontend** | 发起会话、展示 `game_id` / 当前步骤 / 执行结果 |
| **Backend（FastAPI 主进程）** | 会话状态机、场景步骤解析、缓存、持久化 action 结果 |
| **device_ws_worker（子进程）** | 建连 Robot、发起 `invoke_native_method`、注册 `@called_remote_function` 回调、**阻塞 `wait_for_user_reversal` 消费感知** |
| **Robot 客户端** | 执行原生游戏操作、**经 `common_user_reversal_control` 上抛 reversal 事件**、接收 Worker 推送的初始化命令 |

```
Frontend ──HTTP──► Backend ◄──HTTP(local)── Worker 子进程
                                              │
                    ┌─────────────────────────┴─────────────────────────┐
                    │  WebSocket 长连接（engine_core）                    │
                    │  • invoke_native_method（Worker → Robot）         │
                    │  • called_remote_function（Robot → Worker 回调）    │
                    │  • common_user_reversal_control（Robot 上抛感知）   │
                    │    └─► wait_for_user_reversal（Worker 阻塞消费）    │
                    └─────────────────────────┬─────────────────────────┘
                                              │
                                           Robot 端
```

---

## 3. 统一响应 envelope

**所有 HTTP 接口、Robot 原生方法返回值、Worker 回调返回值** 均使用同一结构：

```json
{
  "code": 0,
  "message": "ok",
  "data": {}
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `code` | int | `0` 表示成功；非 `0` 为业务/系统错误（见 §10 错误码） |
| `message` | string | 人类可读说明，失败时必填 |
| `data` | object \| null | 成功时的业务载荷；失败时可为 `null` 或附带诊断字段 |

**判定规则：**

- Worker / Frontend 仅当 `code === 0` 时进入下一环节
- `code !== 0` 时记录 `message`，会话转入 `failed` 或按策略重试

---

## 4. 会话生命周期（五阶段）

```mermaid
sequenceDiagram
    participant FE as Frontend
    participant BE as Backend
    participant WK as device_ws_worker
    participant RB as Robot

    FE->>BE: POST /robot-sessions/start
    BE->>WK: 通知启动会话（game_id, scenario_id, robot_role_id）
    BE-->>FE: game_id + session_id

    WK->>BE: GET .../enter-game?device_id=...
    BE-->>WK: 会话快照（RobotEnterGameData）
    WK->>RB: RPC enter_game_hall(dict)
    RB-->>WK: {code, message, data}
    alt code != 0
        WK->>BE: POST .../events {phase: enter_game, failed}
    end

    WK->>RB: RPC notify_init_command_ready
    RB-->>WK: {code:0, data:{ack:true}}
    WK->>BE: GET .../init-command
    BE-->>WK: 初始化命令（App + 场景 + 角色绑定）
    WK->>RB: RPC apply_init_command(init_command)
    RB-->>WK: {code, message, data: apply_result}

    loop 对局循环
        Note over RB: Robot 感知后上抛 ActionEvent<br/>methodName=common_user_reversal_control
        RB->>WK: reversal_control {viewId,resId,text}
        WK->>WK: wait_for_user_reversal() 唤醒<br/>解析 action_type/action_text/action_view
        WK->>BE: POST .../perception
        BE-->>WK: {code, message, data: {need_action, ...}}
        alt need_action
            WK->>BE: GET .../next-action
            BE-->>WK: action_id + command + event
            WK->>RB: RPC execute_scene_action(...)
            RB-->>WK: {code, message, data: exec_snapshot}
            WK->>BE: POST .../actions/{action_id}/result
        end
    end
```

### 阶段概览

| 阶段 | 名称 | 触发 | 成功条件 |
|------|------|------|----------|
| 1 | 进入游戏 | 会话启动 | Robot RPC 返回 `code=0`；Frontend 已收到 `game_id` |
| 2 | 初始化命令 | 阶段 1 成功 | Worker 推送 init command 且 Robot `apply_init_command` 返回 `code=0` |
| 3 | 感知等待 | 阶段 2 成功 | `wait_for_user_reversal` 收到 reversal 事件并解析成功，Backend 确认可继续 |
| 4 | 场景动作执行 | 阶段 3 且 `need_action=true` | Robot 执行 `execute_scene_action` 返回 `code=0` |
| 5 | 结果回写 | 阶段 4 完成 | Backend 持久化 action 前后快照；进入下一感知循环或结束 |

---

## 5. 核心标识符

| 字段 | 来源 | 说明 |
|------|------|------|
| `session_id` | Backend 生成 | 一次自动化运行唯一 ID |
| `device_id` | 设备注册 | AgentWebApp 侧设备 ID（如 `robot-lab-01`） |
| `game_device_id` | 注册 `extra` 或会话参数 | Robot 端真实设备序列号，传给 `enter_game_hall`（如 `RFCX60B0LBN`） |
| `game_id` | Backend 生成 | 展示给 Frontend 的对局 ID（可与 `session_id` 相同或映射） |
| `scenario_id` | 测试场景 | `test_scenarios.id` |
| `scene_role_id` | 场景 JSON | 场景内角色编号：`test_robot_id`，取值 `"0"` … `"role_count-1"` |
| `robot_role_id` | 会话绑定 | 当前物理 Robot 在本局承担的角色编号，须在 AppId `role_count` 范围内 |
| `action_id` | Backend 步骤引擎 | 当前待执行步骤唯一 ID（对应 `play_sequence` / `robot_script` 一步） |
| `role_count` | **AppId 配置** | 应用级房间机器人数量，见 §5.1 |

### 5.1 AppId 角色数量（`role_count`）

创建 / 编辑 AppID 时必须指定 **`role_count`**（房间机器人角色数量）：

| 项 | 说明 |
|----|------|
| 存储位置 | `app_ids.role_count`（API：`POST/PUT /api/v1/app-ids`） |
| 默认值 | `3`（斗地主：编号 `"0"` / `"1"` / `"2"`） |
| 取值范围 | `2` ~ `9` |
| 编号规则 | 角色 ID 为字符串 `"0"` … `"N-1"`，其中 `N = role_count` |

**与会话编排的关系：**

- 启动 Robot 会话时，Backend 读取场景所属 App 的 `role_count`，校验 `robot_role_id ∈ [0, role_count)`
- 场景 JSON 中 `test_robot_id`、`play_sequence[].actor`、`backend_payload.init_hands` 的 key 均须在 `[0, role_count)` 范围内
- `match_setup` 中 `supporting_robot_ids` 数量通常为 `role_count - 1`（被测主角占 1 席）
- 文档其余处出现的 `"0"|"1"|"2"` 以 **`role_count=3`** 为例；其他游戏按 AppId 配置扩展

**请求示例（创建 AppID）：**

```json
{
  "app_id": "doudizhu-lab",
  "name": "斗地主自动化",
  "role_count": 3,
  "test_rules": ["叫地主规则", "出牌规则"]
}
```

---

**初始化命令绑定规则：**

Backend 根据 `(scenario_id, scene_role_id, robot_role_id)` 三元组解析命令：

- `scene_role_id`：场景 JSON 中的 `test_robot_id`
- `robot_role_id`：本次会话分配给该 `device_id` 的编号
- 仅当 `robot_role_id === scene_role_id` 时下发 `robot_script` + 该角色 `backend_payload.init_hands`；配角下发 `supporting_actions` 或 `play_sequence` 中该 actor 的前置步骤（与 [match_setup.py](../app/schemas/match_setup.py) 派发逻辑一致）

---

## 6. HTTP 接口（Backend ↔ Frontend / Worker）

前缀拟定：`/api/v1/robot-sessions`

### 6.1 启动会话

```
POST /api/v1/robot-sessions/start
Content-Type: application/json
```

**请求体**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `device_id` | string | 是 | 已注册设备 ID |
| `scenario_id` | string | 是 | 测试场景 ID |
| `robot_role_id` | string | 是 | 本 Robot 承担的角色编号；须在所属 App 的 `role_count` 范围内（如 3 人局为 `"0"`/`"1"`/`"2"`） |
| `game_device_id` | string | 否 | 覆盖默认游戏设备号；缺省从 `client_devices.extra.game_device_id` 读取 |

**成功响应 `data`**

```json
{
  "session_id": "rs_20260609_abc123",
  "game_id": "game_20260609_abc123",
  "device_id": "robot-lab-01",
  "scenario_id": "scn_xxx",
  "robot_role_id": "0",
  "game_device_id": "RFCX60B0LBN",
  "phase": "enter_game",
  "connection_status": "connected"
}
```

**行为**

1. 校验设备在线、场景存在
2. 生成 `session_id` / `game_id`，写入会话缓存（Redis 或内存 + DB）
3. **立即**向前端可订阅通道推送 `game_id`（SSE `robot_session` 事件，或响应体直接返回供 Frontend 展示）
4. 通知对应 `device_id` 的 Worker 子进程进入阶段 1（实现方式见 §12）

---

### 6.2 查询会话状态（Frontend 轮询）

```
GET /api/v1/robot-sessions/{session_id}
```

**成功响应 `data`**

```json
{
  "session_id": "rs_20260609_abc123",
  "game_id": "game_20260609_abc123",
  "phase": "perception_wait",
  "robot_role_id": "0",
  "current_step": 2,
  "last_error": "",
  "updated_at": "2026-06-09 15:30:00"
}
```

---

### 6.2.1 获取进入游戏上下文（Worker 阶段 1）

```
GET /api/v1/robot-sessions/enter-game?device_id={device_id}
```

返回该设备上 `phase=enter_game` 的待处理会话快照（`RobotEnterGameData`），Worker 原样作为 `enter_game_hall` 的 dict 参数下发 Robot。

---

### 6.3 获取初始化命令（Worker 调用）

```
GET /api/v1/robot-sessions/{session_id}/init-command
```

**Query**

| 参数 | 必填 | 说明 |
|------|------|------|
| `robot_role_id` | 是 | 与启动会话时一致 |

**成功响应 `data`**

```json
{
  "session_id": "rs_20260609_abc123",
  "scenario_id": "scn_xxx",
  "scene_role_id": "0",
  "robot_role_id": "0",
  "init_command": {
    "command_type": "match_init",
    "setup_mode": "match_init",
    "robot_role_id": "1",
    "scene_role_id": "0",
    "role_type": "supporting",
    "init_actions": [
      { "step": 1, "command": "Btn_Ready", "cards": [], "purpose": "配角准备" }
    ],
    "supporting_actions": [
      { "step": 1, "command": "Btn_Ready", "cards": [], "purpose": "配角准备" }
    ],
    "verify_points": ["进入出牌阶段"]
  }
}
```

**绑定逻辑**

| 条件 | 下发内容 |
|------|----------|
| `robot_role_id == scene_role_id`（主角） | `role_type=protagonist`，`init_actions`=主角前置序列 |
| `robot_role_id != scene_role_id`（配角） | `role_type=supporting`，`init_actions` / `supporting_actions`=配角前置序列 |
| 场景无 match_setup | 回退 App `match_setup`（`app_ids`）按 `protagonist_robot_id` 派发 |

> **不下发 Robot：** `init_hands`、`protagonist_actions`（手牌仅 Backend 内部用于会话状态）。

`command` / `action` 字段仅允许 `Btn_*` 枚举；`cards` 为 `Card_*` 数组（见 [automation_enums.py](../app/core/automation_enums.py)）。

---

### 6.4 上报 reversal 感知（Worker 调用）

Worker 在本地 `wait_for_user_reversal()` 被唤醒后，将解析结果转发 Backend。

```
POST /api/v1/robot-sessions/{session_id}/perception
Content-Type: application/json
```

**请求体** — 见 §8（由 `get_next_reversal_command()` 产出）

**成功响应 `data`**

```json
{
  "session_id": "rs_20260609_abc123",
  "accepted": true,
  "need_action": true,
  "is_current_turn_role": true,
  "current_turn": "0",
  "next_phase": "action_execute"
}
```

| 字段 | 说明 |
|------|------|
| `need_action` | 是否进入阶段 4 拉取并执行动作 |
| `is_current_turn_role` | Backend 结合场景 `table_state.current_turn` 与 `robot_role_id` 的判定结果 |
| `next_phase` | 建议 Worker 下一阶段：`action_execute` \| `perception_wait` \| `completed` |

---

### 6.5 获取当前回合动作（Worker 调用）

```
GET /api/v1/robot-sessions/{session_id}/next-action
```

**Query**

| 参数 | 必填 | 说明 |
|------|------|------|
| `robot_role_id` | 是 | 角色编号 |

**成功响应 `data`**

```json
{
  "action_id": "act_rs_001_step_2",
  "step": 2,
  "scenario_step_ref": {
    "source": "robot_script",
    "step": 1
  },
  "command": "Btn_Throw",
  "cards": ["Card_R5", "Card_B5"],
  "card_type": "couple",
  "minor_size": 0,
  "event": {
    "event_type": "scene_action",
    "event_name": "play_cards",
    "timeout_ms": 30000,
    "expected_result": "success"
  },
  "purpose": "被测机器人领出对子",
  "game_device_id": "RFCX60B0LBN"
}
```

**说明**

- `action_id`：Backend 步骤引擎生成，全局唯一，用于结果回写
- `event`：传给 Robot RPC 的动作上下文（超时、期望结果等）
- 若无待执行动作：`code=0`，`data=null`，`message="no_pending_action"`，Worker 回到阶段 3

---

### 6.6 上报动作执行结果（Worker 调用）

```
POST /api/v1/robot-sessions/{session_id}/actions/{action_id}/result
Content-Type: application/json
```

**请求体**

```json
{
  "robot_role_id": "0",
  "status": "success",
  "before_snapshot": {
    "table_state": { "current_turn": "0", "last_play": [] },
    "hands": { "0": ["Card_R5", "Card_B5", "Card_R3"] },
    "screen_hash": "abc123",
    "captured_at": "2026-06-09T15:30:01+08:00"
  },
  "after_snapshot": {
    "table_state": { "current_turn": "1", "last_play": ["Card_R5", "Card_B5"] },
    "hands": { "0": ["Card_R3"] },
    "screen_hash": "def456",
    "captured_at": "2026-06-09T15:30:03+08:00"
  },
  "robot_raw": {
    "code": 0,
    "message": "ok",
    "data": { "executed_command": "Btn_Throw", "actual_cards": ["Card_R5", "Card_B5"] }
  },
  "compare_result": "pass",
  "error": ""
}
```

**成功响应 `data`**

```json
{
  "action_id": "act_rs_001_step_2",
  "recorded": true,
  "session_phase": "perception_wait",
  "execution_step": {
    "step": 2,
    "before": "{...}",
    "after": "{...}",
    "compare_result": "pass"
  }
}
```

Backend 将结果写入会话缓存，并追加到 `TestScenario.execution_steps`（对应 [ScenarioExecutionStepSchema](../app/schemas/test_scenarios.py)）。

---

## 7. Remote RPC 接口（Worker ↔ Robot）

基于 `engine_api.remote.remote_controller`：

- **Worker → Robot**：`invoke_native_method(...)`
- **Robot → Worker**：`@called_remote_function` 装饰的回调方法

Robot 端原生方法 **必须** 返回 §3 规定的 `{code, message, data}` JSON（或等价 dict）。

### 7.1 阶段 1 — 进入游戏

参考现有测试代码：

```python
enter_result = invoke_native_method(
    className="game_hall.game_entry_module",
    methodName="enter_game_hall",
    parameterTypes=["dict"],
    params=[enter_game_payload],  # GET /enter-game 返回的 data
)
```

**Worker 逻辑**

1. `GET /robot-sessions/enter-game?device_id=...` 拉取 `enter_game_payload`
2. 调用 RPC，解析 `enter_result`
3. 若 `code != 0`：上报 Backend `phase=enter_game, failed`，终止会话
4. 若 `code == 0`：上报 Backend `phase=init_command`，进入阶段 2

---

### 7.2 阶段 2 — 初始化命令（Worker → Robot 推送）

#### 7.2.1 Worker → Robot：通知进入游戏 / 初始化就绪

Robot 完成进厅等本地准备后，Worker 先调用：

```python
invoke_native_method(
    className="game_hall.session_module",
    methodName="notify_init_command_ready",
    parameterTypes=["str", "str"],
    params=[session_id, robot_role_id],
)
```

**Robot 返回**

```json
{
  "code": 0,
  "message": "ok",
  "data": { "ack": true }
}
```

#### 7.2.2 Worker → Backend：拉取当前 App/场景初始化配置

收到 Robot `ack` 后，Worker 调用：

`GET /api/v1/robot-sessions/{session_id}/init-command?robot_role_id=...`

返回体含 `data.init_command`（由 Backend 按 App + 场景 + 角色绑定生成，见 `app_ids` / 场景 JSON）。

#### 7.2.3 Worker → Robot：推送并应用初始化命令

```python
invoke_native_method(
    className="game_hall.session_module",
    methodName="apply_init_command",
    parameterTypes=["str"],
    params=[json.dumps(init_command)],
)
```

**Robot 返回 `data`**

```json
{
  "applied": true,
  "verify_points_passed": ["进入出牌阶段"]
}
```

> **说明：** 初始化命令由 Worker 经 `invoke_native_method` 直接推送给 Robot，**不使用** `RemoteObject` / `@called_remote_function` 回调拉取，避免远程参数类型不匹配。

### 7.3 阶段 3 — reversal_control 感知等待

> **重要：** 感知**不是** Robot 通过 `@called_remote_function` 回调 Worker 上报。  
> 正确模型与 `BaseAutoMMAgents.__get_next_command` 一致：**Robot 上抛 `common_user_reversal_control` 事件 → Worker 阻塞 `wait_for_user_reversal()` 消费**。

参考实现：`cloud_user_reversal_control_post_sample.py`（EngineCore 测试目录）。

#### 7.3.1 协议常量（对齐 qt_bridge_facade / Android CloudAppScriptApi）

| 常量 | 值 | 说明 |
|------|-----|------|
| `METHOD_COMMON_USER_REVERSAL_CONTROL` | `"common_user_reversal_control"` | Robot 上抛 ActionEvent 的 `methodName` |
| `VIEW_ID_REVERSAL_CONTROL` | `"reversal_control"` | 固定 `params.viewId` |
| `params.resId` | 字符串 | 指令/感知类型 → Worker 映射为 `action_type` |
| `params.text` | 字符串 | 文本或 **JSON 字符串**（承载结构化感知字段） |

#### 7.3.2 Robot 端 — 上抛 reversal 事件

Robot 在本地感知（UI 变化、轮到出牌、牌桌状态变更等）后，构造 `ActionEventModel` 并投递：

```python
METHOD_COMMON_USER_REVERSAL_CONTROL = "common_user_reversal_control"
VIEW_ID_REVERSAL_CONTROL = "reversal_control"

def _build_reversal_action_event(params: dict) -> ActionEventModel:
    event = ActionEventModel()
    event.data.methodName = METHOD_COMMON_USER_REVERSAL_CONTROL
    event.data.params = params
    seed = f"{METHOD_COMMON_USER_REVERSAL_CONTROL}:{json.dumps(params, ensure_ascii=False, sort_keys=True)}"
    event.actionId = generate_plugin_code_hash(seed)  # 失败时 uuid
    return event
```

**牌局感知上抛示例**（`text` 内嵌 JSON 承载额外字段）：

```python
params = {
    "viewId": VIEW_ID_REVERSAL_CONTROL,
    "resId": "EVENT_GAME_TURN_START",
    "text": json.dumps({
        "is_current_turn_role": True,
        "current_turn": "0",
        "robot_role_id": "0",
        "last_play": [],
        "hands_count": {"0": 3, "1": 2, "2": 0},
        "ui_state": "my_turn",
        "session_id": "rs_20260609_abc123",
    }, ensure_ascii=False),
}
event = _build_reversal_action_event(params)
# 经 EngineBridge / WebSocket 投递，唤醒 Worker 侧 wait_for_user_reversal
```

> Robot **不**直接调用 Worker HTTP；事件经 engine_core 消息总线进入已建连 Worker 进程的 reversal 队列。

#### 7.3.3 Worker 端 — 阻塞消费（对齐 `__get_next_command`）

Worker 在 `async_main_with_websocket` 建连后，可选注册系统消息回调，主循环调用：

```python
from engine_core.engine_bridge_remote.user_reversal_control import wait_for_user_reversal
from engine_core.engine_manager import client_device_manager

def get_next_reversal_command(*, timeout_seconds: float | None = None) -> tuple[str, str, str, dict]:
    """
    对齐 BaseAutoMMAgents.__get_next_command。
    :return: (action_type, action_text, action_view, extra)
    """
    logger.info("waiting user_reversal:")
    user_reversal = wait_for_user_reversal(timeout_seconds=timeout_seconds)
    if user_reversal is None:
        return "", "", "", {}

    logger.info("user_reversal: %s", user_reversal)
    action_type = string_to_action_type(user_reversal.get("resId"))
    action_text = str(user_reversal.get("text") or "")
    action_view = str(user_reversal.get("viewId") or _random_view_id())

    extra = {}
    if action_text.startswith("{"):
        try:
            extra = json.loads(action_text)
            # text 同时保留原始串，供 Backend 审计
        except json.JSONDecodeError:
            pass

    return action_type, action_text, action_view, extra
```

**Worker 主循环片段：**

```python
action_type, action_text, action_view, extra = get_next_reversal_command(
    timeout_seconds=PERCEPTION_WAIT_TIMEOUT_SEC,
)
if not action_type and not action_text:
    # 超时 → 上报 Backend，按策略重试或失败
    ...

# 组装 §8 ReversalPerception，POST .../perception
# 根据 Backend 返回 need_action 决定是否进入阶段 4
```

#### 7.3.4 系统消息（可选，与 Agent init 对齐）

Worker 可注册 `client_device_manager.add_system_callback(on_engine_system_message)`，处理与 reversal 并行的系统 resId：

| resId | 含义 |
|-------|------|
| `INITIAL` | 引擎初始化查询 |
| `BUSY` | 系统忙 |
| `ROBOT_ENTER` | 机器人就绪 |
| `EVENT_GAME_CURRENT_TURN` | 当前出牌回合变更（`text` 为 JSON，含 `current_turn`: `"0"` \| `"1"` \| `"2"`） |

系统消息**不替代** reversal_control 感知；阶段 3 仍以 `wait_for_user_reversal` 为准。

---

### 7.4 阶段 4 — 执行场景动作

```python
action_payload = json.dumps({
    "action_id": action_id,
    "command": "Btn_Throw",
    "cards": ["Card_R5", "Card_B5"],
    "event": { "event_type": "scene_action", "event_name": "play_cards", "timeout_ms": 30000 },
    "game_device_id": game_device_id,
})

exec_result = invoke_native_method(
    className="game_hall.session_module",
    methodName="execute_scene_action",
    parameterTypes=["str"],
    params=[action_payload],
)
```

**Robot 返回 `data` 示例**

```json
{
  "action_id": "act_rs_001_step_2",
  "executed_command": "Btn_Throw",
  "actual_cards": ["Card_R5", "Card_B5"],
  "before_snapshot": { "..." : "..." },
  "after_snapshot": { "..." : "..." },
  "duration_ms": 1850
}
```

Worker 组装 §6.6 请求体，调用 Backend 回写；然后回到阶段 3。

---

## 8. reversal_control 感知数据格式

感知链路基于 EngineCore **`user_reversal_control`**，与 Agent `__get_next_command` / `wait_for_user_reversal` 完全对齐。

### 8.1 事件投递格式（Robot → EngineCore 消息总线）

Robot 上抛的 `ActionEventModel.data`：

```json
{
  "methodName": "common_user_reversal_control",
  "params": {
    "viewId": "reversal_control",
    "resId": "EVENT_GAME_TURN_START",
    "text": "{\"is_current_turn_role\":true,\"current_turn\":\"0\",\"robot_role_id\":\"0\",\"last_play\":[],\"hands_count\":{\"0\":3,\"1\":2,\"2\":0},\"ui_state\":\"my_turn\"}"
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `methodName` | 是 | 固定 `common_user_reversal_control` |
| `params.viewId` | 是 | 固定 `reversal_control` |
| `params.resId` | 是 | 感知/指令类型 ID → Worker 解析为 `action_type` |
| `params.text` | 否 | 纯文本或 **JSON 字符串**；结构化感知放此字段 |

`actionId` 由 `_build_reversal_action_event` 按 `methodName + params` 哈希生成，用于去重与追踪。

### 8.2 Worker 解析结果（`get_next_reversal_command` 产出）

| 变量 | 来源 | 说明 |
|------|------|------|
| `action_type` | `string_to_action_type(resId)` | 已知 resId 原样返回，未知则透传 |
| `action_text` | `params.text` | 原始文本；若为 JSON 则同时解析为 `extra` |
| `action_view` | `params.viewId` | 缺省则 Worker 生成随机 viewId |
| `extra` | `json.loads(text)` | 结构化附加感知（见下表） |

### 8.3 Worker → Backend 请求体（`ReversalPerception`）

Worker 将解析结果封装后 POST §6.4：

```json
{
  "session_id": "rs_20260609_abc123",
  "robot_role_id": "0",
  "reversal": {
    "action_type": "EVENT_GAME_TURN_START",
    "action_text": "{\"is_current_turn_role\":true,\"current_turn\":\"0\",...}",
    "action_view": "reversal_control",
    "raw": {
      "viewId": "reversal_control",
      "resId": "EVENT_GAME_TURN_START",
      "text": "..."
    }
  },
  "extra": {
    "is_current_turn_role": true,
    "current_turn": "0",
    "robot_role_id": "0",
    "last_play": [],
    "hands_count": { "0": 3, "1": 2, "2": 0 },
    "ui_state": "my_turn"
  },
  "observed_at": "2026-06-09T15:29:58+08:00"
}
```

**字段映射（与原 Agent 逻辑对齐）**

| Backend 字段 | 原字段 / 变量 | 说明 |
|--------------|---------------|------|
| `reversal.action_type` | `string_to_action_type(resId)` | 指令/感知类型 |
| `reversal.action_text` | `user_reversal.text` | 原始 text |
| `reversal.action_view` | `user_reversal.viewId` | 界面视图 ID |
| `extra.is_current_turn_role` | `text` JSON 内 | 是否轮到本角色出牌 |
| `extra.*` | `text` JSON 内 | 牌桌、手牌数、UI 状态等 |

### 8.4 `resId` / `action_type` 枚举

#### 8.4.2 牌局自动化扩展（本方案新增，Robot 感知上抛）

| resId | 含义 | Backend 典型行为 |
|-------|------|------------------|
| `EVENT_GAME_TURN_START` | 轮到本角色 | `extra.is_current_turn_role=true` 时 `need_action=true` |
| `EVENT_GAME_TURN_WAITING` | 非本角色回合 | `need_action=false`，Worker 继续 `wait_for_user_reversal` |
| `EVENT_GAME_TABLE_CHANGED` | 桌面状态变化 | 更新缓存，按步骤引擎判断 |
| `EVENT_GAME_OVER` | 牌局结束 | `next_phase=completed` |
| `EVENT_GAME_ERROR` | Robot 感知异常 | 会话失败或重试 |

> 新增枚举须同时在 Robot 上抛与 Worker `string_to_action_type` 白名单中登记。

### 8.5 `extra` 推荐字段（嵌入 `text` JSON）

| 字段 | 类型 | 说明 |
|------|------|------|
| `is_current_turn_role` | bool | 当前是否为该 robot 的出牌回合 |
| `current_turn` | string | `"0"` \| `"1"` \| `"2"` |
| `robot_role_id` | string | 本会话绑定角色 |
| `last_play` | string[] | 上家出牌 `Card_*` 列表 |
| `hands_count` | object | 各角色剩余手牌数 |
| `ui_state` | string | 如 `my_turn` / `waiting` / `bidding` |
| `session_id` | string | 可选，便于 Robot 侧关联会话 |
| `ocr_hints` | string[] | OCR 摘要 |

---

## 9. 缓存与持久化

| 键 / 表 | 内容 | TTL |
|---------|------|-----|
| `robot_session:{session_id}` | 会话元数据、phase、当前 step | 会话结束 + 24h |
| `robot_session:{session_id}:init_command` | 阶段 2 下发的 init command | 同会话 |
| `robot_session:{session_id}:action:{action_id}` | 执行前快照、执行后快照 | 持久化至 DB 后可选删 |
| `test_scenarios.execution_steps` | 前端报表展示用 before/after/compare | 永久 |

Worker 子进程内仅缓存**当前会话**的 init_command 与 pending action，不跨进程共享；跨 Worker 重启由 Backend 重新 `GET init-command` 恢复。

---

## 10. 错误码

| code | 含义 | 典型 message |
|------|------|--------------|
| `0` | 成功 | `ok` |
| `1001` | 设备未连接 | `device not connected` |
| `1002` | 会话不存在 | `session not found` |
| `1003` | 场景/角色绑定无效 | `invalid role binding` |
| `2001` | 进入游戏失败 | Robot RPC 返回或超时 |
| `2002` | 初始化命令应用失败 | `apply_init_command failed` |
| `2003` | reversal 感知非法 | `invalid reversal payload` / `wait_for_user_reversal` 超时 |
| `2004` | 无待执行动作 | `no_pending_action`（可视为软成功） |
| `2005` | 动作执行失败 | Robot 执行返回非 0 |
| `5000` | 服务端内部错误 | 异常堆栈摘要 |

HTTP 层：`code != 0` 时仍返回 200（业务错误），或 4xx/5xx（参数/系统错误）——**实现时二选一并保持一致**；建议业务错误用 200 + `code!=0`，便于 Worker 统一解析。

---

## 11. Worker 子进程状态输出（扩展）

在现有 stdout JSON 行基础上扩展 `event` 类型，供 `DeviceWsManager` 监控：

```json
{"event": "status", "status": "connected"}
{"event": "session", "session_id": "rs_xxx", "phase": "enter_game", "code": 0, "message": "ok"}
{"event": "reversal", "session_id": "rs_xxx", "action_type": "EVENT_GAME_TURN_START", "action_view": "reversal_control", "code": 0}
{"event": "session", "session_id": "rs_xxx", "phase": "action_execute", "action_id": "act_001", "code": 0}
{"event": "invoke", "method": "enter_game_hall", "code": 0, "message": "ok"}
```

---

## 12. 实现备注（审核后编码）

| 项 | 建议 |
|----|------|
| Backend → Worker 启动会话 | 短期：Worker 轮询 `GET /robot-sessions/pending?device_id=`；长期：Unix 域套接字 / 共享队列 |
| Frontend 收 game_id | 启动接口同步返回 + SSE `type: robot_session` 推送 |
| init_command 来源 | 优先读 `scenario_json.backend_payload` + `robot_script`；前置阶段读 match_setup 派发结果 |
| action 步骤引擎 | 按 `play_sequence` 顺序 + `robot_role_id` 过滤；被测机优先消费 `robot_script`；角色编号上限取自 App `role_count` |
| 感知等待 | Worker 调用 `wait_for_user_reversal(timeout)`；Robot 经 `common_user_reversal_control` 上抛；超时见 `PERCEPTION_WAIT_TIMEOUT_SEC`（默认 120s） |
| 超时 | 各阶段可配置：`enter_game` 60s、`perception_wait` 120s、`execute` 30s |
| 现有 worker | 替换 `device_ws_worker.py` 中硬编码测试流程为上述状态机；接入 `get_next_reversal_command` |



## 14. 审核清单

请确认以下设计点后再进入编码：

- [ ] HTTP 路径前缀 `/api/v1/robot-sessions` 是否合适，或合并到 `/api/v1/devices/{device_id}/sessions`
- [x] 初始化命令采用 **Worker 直接 push `apply_init_command`**（不经 Robot 回调拉取）
- [ ] 牌局感知 `resId` 枚举（§8.4.2）是否需要增减
- [ ] 结构化感知是否始终走 `text` JSON，或部分场景 `text` 保持纯文本
- [ ] `game_id` 与 `session_id` 是否需要分离
- [ ] 业务错误 HTTP 状态码策略（200 + code / 4xx）
- [ ] Frontend 获取进度：轮询 vs SSE

