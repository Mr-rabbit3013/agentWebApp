"""Robot 远程 RPC 会话编排 — 请求/响应模型（对齐 robot-rpc-session-README.md）."""

from __future__ import annotations

from typing import Any, Dict, Generic, List, Literal, Optional, TypeVar, Union

from pydantic import BaseModel, ConfigDict, Field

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
ROBOT_ERR_NEXT_ROUND = 2006
ROBOT_ERR_GROUP_FULL = 4001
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


class RobotEnterGameData(RobotSessionStatusData):
    """阶段 1 enter_game_hall RPC 入参（Worker 按 device_id 拉取后原样下发 Robot）。"""

    game_device_id: str = Field("", description="游戏设备序列号")


def enter_game_payload_for_robot(data: RobotEnterGameData) -> dict[str, Any]:
    """转为 invoke_native_method enter_game_hall 的 dict 参数。"""
    return data.model_dump()


class InitCommandPayload(BaseModel):
    """会话内存缓存（含 init_hands，供手牌计算；不下发 Robot）。"""

    command_type: str = "match_init"
    setup_mode: str = "match_init"
    robot_role_id: str = Field("", description="当前 Robot 承担的角色编号")
    scene_role_id: str = Field("", description="主角（被测）角色编号")
    role_type: Literal["protagonist", "supporting"] = Field(
        "protagonist",
        description="当前 Robot 是否为主角",
    )
    init_actions: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="按 robot_role_id 派发的本机初始化动作序列",
    )
    init_hands: Dict[str, List[str]] = Field(default_factory=dict)
    supporting_actions: List[Dict[str, Any]] = Field(default_factory=list)
    verify_points: List[str] = Field(default_factory=list)


class RobotInitCommandPayload(BaseModel):
    """下发 Robot / Mock / Worker apply_init_command 的 init 命令。"""

    command_type: str = "match_init"
    setup_mode: str = "match_init"
    robot_role_id: str = ""
    scene_role_id: str = ""
    role_type: Literal["protagonist", "supporting"] = "protagonist"
    init_actions: List[Dict[str, Any]] = Field(default_factory=list)
    supporting_actions: List[Dict[str, Any]] = Field(default_factory=list)
    verify_points: List[str] = Field(default_factory=list)


class RobotReadyGameData(RobotInitCommandPayload):
    """阶段 2 ready_game RPC 入参（Worker 按 device_id 拉取；session_id 仅用于上报）。"""

    session_id: str = Field(..., description="Worker 上报事件用，不下发 Robot")
    RoomID: Optional[int] = Field(None, description="首局准备时下发 Robot 的房间 ID")


def ready_game_payload_for_robot(
    data: RobotReadyGameData | dict[str, Any],
    *,
    include_room_id: bool = True,
) -> dict[str, Any]:
    """转为 invoke_native_method ready_game 的 dict 参数（不含 session_id）。"""
    if isinstance(data, RobotReadyGameData):
        payload = data.model_dump()
    else:
        payload = dict(data)
    payload.pop("session_id", None)
    if not include_room_id:
        payload.pop("RoomID", None)
        payload.pop("room_id", None)
    return payload


def init_command_to_robot(cmd: InitCommandPayload) -> RobotInitCommandPayload:
    """对外响应：不含 init_hands、protagonist_actions。"""
    supporting = list(cmd.supporting_actions) if cmd.role_type == "supporting" else []
    return RobotInitCommandPayload(
        command_type=cmd.command_type,
        setup_mode=cmd.setup_mode,
        robot_role_id=cmd.robot_role_id,
        scene_role_id=cmd.scene_role_id,
        role_type=cmd.role_type,
        init_actions=list(cmd.init_actions),
        supporting_actions=supporting,
        verify_points=list(cmd.verify_points),
    )


class RobotInitCommandData(BaseModel):
    session_id: str
    scenario_id: str
    scene_role_id: str
    robot_role_id: str
    init_command: RobotInitCommandPayload


class RobotIntoRoomTurnQueryData(BaseModel):
    """Worker 查询是否轮到本角色执行 into_room 进房。"""

    can_proceed: bool = False
    current_turn_role: int = 0
    robot_role_id: str = ""
    role_count: int = 0
    gate_id: str = ""
    message: str = ""
    waiting_ahead: int = 0


class RobotIntoRoomTurnMarkRequest(BaseModel):
    device_id: str = Field(..., description="机器人设备 ID")
    robot_role_id: str = Field(..., description="本机绑定角色编号 0..N-1")
    session_id: str = Field("", description="可选，用于校验会话")


class RobotIntoRoomTurnMarkData(BaseModel):
    marked: bool = False
    next_turn_role: int = Field(-1, description="下一顺位角色；-1 表示全员已完成")
    role_count: int = 0
    message: str = ""


class RobotNextRoundTurnQueryData(BaseModel):
    """Worker 查询是否轮到本角色执行 start_next_round 进入下一局。"""

    can_proceed: bool = False
    current_turn_role: int = 0
    robot_role_id: str = ""
    role_count: int = 0
    gate_id: str = ""
    deal_ready: bool = False
    message: str = ""
    waiting_ahead: int = 0


class RobotNextRoundTurnMarkRequest(BaseModel):
    device_id: str = Field(..., description="机器人设备 ID")
    robot_role_id: str = Field(..., description="本机绑定角色编号 0..N-1")
    session_id: str = Field("", description="刚结束的对局 session_id，用于校验")


class RobotNextRoundTurnMarkData(BaseModel):
    marked: bool = False
    next_turn_role: int = Field(-1, description="下一顺位角色；-1 表示全员已完成")
    role_count: int = 0
    message: str = ""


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
    queue_head_step: int = 0
    waiting_global_step: int = 0
    unplayable_step: int = 0
    missing_cards: List[str] = Field(default_factory=list)
    fail_reason: str = ""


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


class RobotSetupEventRequest(BaseModel):
    """Worker 上报进房/准备等 RPC 执行结果。"""

    method: str = Field(..., description="enter_game_hall | into_room | ready_game")
    code: int = 0
    message: str = "ok"
    robot_role_id: str = ""
    device_id: str = ""
    screenshot_url: str = ""


class RobotPendingSessionData(BaseModel):
    session_id: str
    device_id: str
    scenario_id: str
    robot_role_id: str
    scene_role_id: str = ""
    game_device_id: str = ""
    phase: SessionPhase = "enter_game"
    match_log_dir: str = ""


class RobotNextRoundRequest(BaseModel):
    """Worker 一局结束后请求开启下一场景测试。"""

    device_id: str = Field("", description="Worker 设备 ID，空则使用会话绑定设备")
    trigger_make_deal: bool = Field(
        True,
        description="是否等待/触发下一场景造牌（仅当前局主角实际调用造牌接口）",
    )


class RobotMockMakeDealBrief(BaseModel):
    success: bool = False
    message: str = ""


class RobotNextRoundData(BaseModel):
    has_next: bool = False
    previous_session_id: str = ""
    next_session_id: str = ""
    next_scenario_id: str = ""
    scenario_title: str = ""
    completed_scenario_id: str = ""
    test_group_id: str = ""
    test_group_completed: bool = False
    make_deal: RobotMockMakeDealBrief = Field(default_factory=RobotMockMakeDealBrief)


# ---- Mock 测试 ----


class RobotMockStartRequest(BaseModel):
    scenario_id: str
    robot_role_id: str = "0"
    device_id: str = Field("", description="缺省使用 mock-robot-1")
    game_device_id: str = "MOCK-DEVICE-001"


class RobotMockEnterTestMatchRequest(BaseModel):
    """Robot 注册后一键进入 mock 测试局（造 session + 造牌 + 重连 worker）。"""

    model_config = ConfigDict(populate_by_name=True)

    device_id: str = Field(..., description="已注册设备 ID")
    scenario_id: Optional[str] = Field(None, description="测试场景 ID，空则使用配置或库中最新场景")
    robot_role_id: str = "0"
    game_device_id: str = Field("", description="空则从设备 extra 读取")
    trigger_make_deal: bool = Field(True, description="是否调用造牌服务")
    reconnect_worker: bool = Field(True, description="是否重启 worker 以触发 enter_game/ready_game")
    app_id: Optional[str] = Field(None, description="测试组所属 App，空则从场景推断")
    session_id: Optional[str] = Field(
        None,
        validation_alias="sessionID",
        description="Mock 凑桌会话 ID：相同 ID 的机器人归入同一测试组，满员后报错",
    )
    auto_group: bool = Field(
        True,
        description="是否按 session_id 自动凑测试组（默认 true，空 session_id 使用 mock-default）",
    )


class RobotMockTestGroupBrief(BaseModel):
    test_group_id: str = ""
    mock_session_id: str = ""
    role_id: int = 0
    member_count: int = 0
    role_count: int = 0
    group_ready: bool = False
    group_status: str = ""


class RobotMockEnterTestMatchData(BaseModel):
    session_id: str = ""
    game_id: str = ""
    device_id: str
    scenario_id: str = ""
    robot_role_id: str = "0"
    game_device_id: str = ""
    phase: SessionPhase = "enter_game"
    make_deal: RobotMockMakeDealBrief = Field(default_factory=RobotMockMakeDealBrief)
    worker_reconnected: bool = False
    test_group: RobotMockTestGroupBrief = Field(default_factory=RobotMockTestGroupBrief)
    grouped_only: bool = Field(False, description="true 表示已入组但尚未满桌，未创建 robot 会话")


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
