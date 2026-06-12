"""Robot 远程 RPC 会话编排 — 请求/响应模型（对齐 robot-rpc-session-README.md）."""

from __future__ import annotations

from typing import Any, Dict, Generic, List, Literal, Optional, TypeVar, Union

from pydantic import BaseModel, Field

T = TypeVar("T")


class RobotRpcResponse(BaseModel, Generic[T]):
    """统一 envelope：code=0 成功。"""

    code: int = 0
    message: str = "ok"
    data: Optional[T] = None


# ---- 错误码 ----
ROBOT_ERR_OK = 0
ROBOT_ERR_DEVICE_OFFLINE = 1001
ROBOT_ERR_SESSION_NOT_FOUND = 1002
ROBOT_ERR_INVALID_BINDING = 1003
ROBOT_ERR_ENTER_GAME = 2001
ROBOT_ERR_INIT_FAILED = 2002
ROBOT_ERR_INVALID_PERCEPTION = 2003
ROBOT_ERR_NO_PENDING_ACTION = 2004
ROBOT_ERR_ACTION_FAILED = 2005
ROBOT_ERR_INTERNAL = 5000


SessionPhase = Literal[
    "enter_game",
    "init_command",
    "perception_wait",
    "action_execute",
    "completed",
    "failed",
]


class RobotSessionStartRequest(BaseModel):
    device_id: str = Field(..., description="已注册设备 ID")
    scenario_id: str = Field(..., description="测试场景 ID")
    robot_role_id: str = Field(..., description="本 Robot 承担的角色编号")
    game_device_id: Optional[str] = Field(None, description="覆盖游戏设备号")


class RobotSessionStartData(BaseModel):
    session_id: str
    game_id: str
    device_id: str
    scenario_id: str
    robot_role_id: str
    game_device_id: str = ""
    phase: SessionPhase = "enter_game"
    connection_status: str = ""


class RobotSessionStatusData(BaseModel):
    session_id: str
    game_id: str
    phase: SessionPhase = "perception_wait"
    robot_role_id: str = ""
    scene_role_id: str = ""
    device_id: str = ""
    scenario_id: str = ""
    current_step: int = 0
    total_steps: int = 0
    last_error: str = ""
    mock_mode: bool = False
    updated_at: str = ""
    current_hand: List[str] = Field(default_factory=list, description="当前机器人剩余手牌 Card_*")
    initial_hand_count: int = 0


class InitCommandPayload(BaseModel):
    command_type: str = "match_init"
    setup_mode: str = "match_init"
    init_hands: Dict[str, List[str]] = Field(default_factory=dict)
    protagonist_actions: List[Dict[str, Any]] = Field(default_factory=list)
    supporting_actions: List[Dict[str, Any]] = Field(default_factory=list)
    verify_points: List[str] = Field(default_factory=list)


class RobotInitCommandData(BaseModel):
    session_id: str
    scenario_id: str
    scene_role_id: str
    robot_role_id: str
    init_command: InitCommandPayload


class ReversalRaw(BaseModel):
    viewId: str = ""
    resId: str = ""
    text: str = ""


class ReversalPerceptionBody(BaseModel):
    action_type: str = ""
    action_text: str = ""
    action_view: str = ""
    raw: Union[ReversalRaw, Dict[str, Any]] = Field(default_factory=dict)


class RobotPerceptionRequest(BaseModel):
    robot_role_id: str
    reversal: ReversalPerceptionBody
    extra: Dict[str, Any] = Field(default_factory=dict)
    observed_at: str = ""


class RobotPerceptionData(BaseModel):
    session_id: str
    accepted: bool = True
    need_action: bool = False
    is_current_turn_role: bool = False
    current_turn: str = ""
    next_phase: SessionPhase = "perception_wait"


class ScenarioStepRef(BaseModel):
    source: str = "play_sequence"
    step: int = 0


class ActionEventContext(BaseModel):
    event_type: str = "scene_action"
    event_name: str = "play_cards"
    timeout_ms: int = 30000
    expected_result: str = "success"


class RobotNextActionData(BaseModel):
    action_id: str
    step: int
    scenario_step_ref: ScenarioStepRef
    command: str
    cards: List[str] = Field(default_factory=list)
    card_type: Optional[str] = None
    minor_size: Optional[int] = None
    event: ActionEventContext = Field(default_factory=ActionEventContext)
    purpose: str = ""
    game_device_id: str = ""
    current_hand: List[str] = Field(default_factory=list, description="拉取动作时机器人剩余手牌")
    action_cards_in_hand: bool = True
    missing_cards: List[str] = Field(default_factory=list, description="动作所需但不在手牌中的牌")


class TableSnapshot(BaseModel):
    table_state: Dict[str, Any] = Field(default_factory=dict)
    hands: Dict[str, List[str]] = Field(default_factory=dict)
    screen_hash: str = ""
    captured_at: str = ""


class RobotActionResultRequest(BaseModel):
    robot_role_id: str
    status: Literal["success", "failed"] = "success"
    before_snapshot: Dict[str, Any] = Field(default_factory=dict)
    after_snapshot: Dict[str, Any] = Field(default_factory=dict)
    robot_raw: Dict[str, Any] = Field(default_factory=dict)
    compare_result: str = "pass"
    error: str = ""


class ExecutionStepRecord(BaseModel):
    step: int = 0
    before: str = ""
    after: str = ""
    compare_result: str = ""


class MatchedLibraryItem(BaseModel):
    type: str
    item_id: int
    cards: str = ""


class RobotActionResultData(BaseModel):
    action_id: str
    recorded: bool = True
    session_phase: SessionPhase = "perception_wait"
    execution_step: Optional[ExecutionStepRecord] = None
    current_hand: List[str] = Field(default_factory=list, description="汇报后机器人剩余手牌")
    played_cards: List[str] = Field(default_factory=list, description="本步打出的牌")
    matched_library_items: List[MatchedLibraryItem] = Field(
        default_factory=list,
        description="本步出牌匹配到的牌库组合（用于「所有牌型」打标）",
    )


class RobotSessionEventRequest(BaseModel):
    """Worker 上报阶段事件（进入游戏 / 初始化等）。"""

    phase: SessionPhase
    code: int = 0
    message: str = "ok"
    detail: Dict[str, Any] = Field(default_factory=dict)


class RobotPendingSessionData(BaseModel):
    session_id: str
    device_id: str
    scenario_id: str
    robot_role_id: str
    game_device_id: str = ""
    phase: SessionPhase = "enter_game"


# ---- Mock 测试 ----


class RobotMockStartRequest(BaseModel):
    scenario_id: str
    robot_role_id: str = "0"
    device_id: str = Field("", description="缺省使用 mock-robot-1")
    game_device_id: str = "MOCK-DEVICE-001"


class RobotMockTickData(BaseModel):
    session_id: str
    phase: SessionPhase
    action: str = ""
    detail: Dict[str, Any] = Field(default_factory=dict)
    completed: bool = False


class RobotMockRunData(BaseModel):
    session_id: str
    ticks: List[RobotMockTickData] = Field(default_factory=list)
    final_phase: SessionPhase = "completed"
    actions_executed: int = 0
