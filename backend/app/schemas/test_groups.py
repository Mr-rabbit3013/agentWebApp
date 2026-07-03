from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class TestGroupMemberOut(BaseModel):
    id: str
    device_id: str
    device_name: str = ""
    role_id: int
    join_order: int = 0
    status: str = "assigned"
    joined_at: str = ""


class BoundScenarioOut(BaseModel):
    test_scenario_id: str
    test_case_id: str = ""
    title: str = ""
    test_case_title: str = ""
    summary: str = ""
    status: str = ""


class TestGroupRoomSettings(BaseModel):
    room_id: Optional[int] = None
    game_device_id: str = ""
    razz_value: Optional[int] = None
    banker: Optional[int] = None
    room_name: str = ""
    members_locked: bool = False
    mock_session_id: str = ""
    make_deal_done: bool = False
    stop_reason: str = ""
    stopped_by_device_id: str = ""
    active_sessions: List[dict] = Field(default_factory=list)
    scenario_round_index: Optional[int] = None
    last_completed_scenario_id: str = ""
    rounds_per_scenario: int = 1
    deal_round_index: Optional[int] = None


class TestGroupMemberInput(BaseModel):
    role_id: int = Field(..., ge=0, le=8)
    device_id: str = Field(..., min_length=1)


class TestGroupSettingsUpdateRequest(BaseModel):
    name: str = ""
    room: Optional[TestGroupRoomSettings] = None
    members: Optional[List[TestGroupMemberInput]] = None


class TestGroupOut(BaseModel):
    id: str
    app_id: str
    name: str
    status: str
    role_count: int
    member_count: int = 0
    test_case_id: Optional[str] = None
    test_scenario_id: Optional[str] = None
    test_scenario_title: str = ""
    test_case_title: str = ""
    bound_scenarios: List[BoundScenarioOut] = Field(default_factory=list)
    settings: TestGroupRoomSettings = Field(default_factory=TestGroupRoomSettings)
    ready_at: str = ""
    started_at: str = ""
    created_at: str = ""
    members: List[TestGroupMemberOut] = Field(default_factory=list)


class TestGroupManualCreateRequest(BaseModel):
    app_id: str = Field(..., description="应用内部 ID（app_ids.id）")
    device_ids: List[str] = Field(
        default_factory=list,
        description="（兼容）按选择顺序分配 role_id；与 members 二选一",
    )
    members: Optional[List[TestGroupMemberInput]] = Field(
        None,
        description="显式 role_id ↔ device_id 绑定，发牌与对局均按此座位",
    )
    name: str = Field("", description="可选测试组名称")

    @model_validator(mode="after")
    def _validate_binding(self) -> "TestGroupManualCreateRequest":
        if self.members:
            ids = [m.device_id.strip() for m in self.members]
            roles = [m.role_id for m in self.members]
            if any(not x for x in ids):
                raise ValueError("members 中 device_id 不能为空")
            if len(set(ids)) != len(ids):
                raise ValueError("device_id 不能重复绑定")
            if len(set(roles)) != len(roles):
                raise ValueError("role_id 不能重复绑定")
            return self
        ids = [d.strip() for d in self.device_ids if d and d.strip()]
        if not ids:
            raise ValueError("请提供 members 或 device_ids")
        if len(ids) != len(set(ids)):
            raise ValueError("device_ids 不能包含重复设备")
        self.device_ids = ids
        return self


class BoundScenarioInput(BaseModel):
    test_scenario_id: str
    test_case_id: str = ""


class TestGroupBindScenarioRequest(BaseModel):
    """绑定测试场景（支持单选或多选）"""

    test_scenario_id: str = ""
    test_case_id: str = ""
    scenarios: List[BoundScenarioInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def _normalize(self) -> "TestGroupBindScenarioRequest":
        if not self.scenarios and self.test_scenario_id:
            self.scenarios = [
                BoundScenarioInput(
                    test_scenario_id=self.test_scenario_id,
                    test_case_id=self.test_case_id,
                )
            ]
        return self


class AppScenarioLibraryItem(BaseModel):
    id: str
    test_case_id: str
    test_case_title: str = ""
    title: str = ""
    summary: str = ""
    status: str = "ready"
    created_at: str = ""
    scenario_json: Dict[str, Any] = Field(default_factory=dict)


class TestGroupStartRequest(BaseModel):
    """预留：开始测试时可附带额外参数"""
    pass


class TestGroupStartSessionBrief(BaseModel):
    device_id: str
    role_id: int
    session_id: str
    worker_started: bool = False


class TestGroupStartResponse(BaseModel):
    group: TestGroupOut
    message: str = ""
    sessions: List[TestGroupStartSessionBrief] = Field(default_factory=list)
    workers_started: int = 0
    make_deal_success: bool = False
    make_deal_message: str = ""


class TestGroupRuntimeMember(BaseModel):
    role_id: int
    device_id: str
    device_name: str = ""
    session_id: str = ""
    worker_status: str = ""
    worker_pid: Optional[int] = None
    session_phase: str = ""
    current_step: int = 0
    total_steps: int = 0
    last_error: str = ""
    scenario_id: str = ""
    scenario_title: str = ""


class TestGroupRuntimeResponse(BaseModel):
    group: TestGroupOut
    started_at: str = ""
    scenario_round_index: int = 0
    deal_round_index: int = 0
    rounds_per_scenario: int = 1
    current_scenario_id: str = ""
    current_scenario_title: str = ""
    bound_scenario_count: int = 0
    members: List[TestGroupRuntimeMember] = Field(default_factory=list)


class TestGroupStopRequest(BaseModel):
    reason: str = Field("", description="中断原因，默认「手动中断」")


class TestGroupStopResponse(BaseModel):
    group: TestGroupOut
    message: str = ""
    workers_disconnected: int = 0


class TestGroupScenarioCardTypePlan(BaseModel):
    type: str = ""
    minor_size: int = 0
    type_value_hint: str = ""


class TestGroupPlayScriptEnd(BaseModel):
    extension_lead_actor: str = ""
    scenario_last_throw_actor: str = ""
    last_throw_actor: str = ""
    last_throw_step: int = 0
    last_throw_card_type: str = ""
    has_extension: bool = False
    note: str = ""


class TestGroupScenarioRoundPage(BaseModel):
    page_no: int = 0
    deal_round_index: int = 0
    deal_round_no: int = 1
    is_current: bool = False
    is_completed: bool = False
    status: str = "pending"
    banker: Optional[int] = None
    init_hands: dict[str, List[str]] = Field(default_factory=dict)
    bottom_cards: List[str] = Field(default_factory=list)
    full_play_sequence: List[dict] = Field(default_factory=list)
    current_step: int = 0
    step_results: List[dict] = Field(default_factory=list)
    setup_events: List[dict] = Field(default_factory=list)
    play_script_end: TestGroupPlayScriptEnd = Field(default_factory=TestGroupPlayScriptEnd)


class TestGroupScenarioPlanItem(BaseModel):
    test_scenario_id: str
    test_case_id: str = ""
    title: str = ""
    test_case_title: str = ""
    summary: str = ""
    status: str = ""
    order_index: int = 0
    is_current: bool = False
    is_completed: bool = False
    rounds_per_scenario: int = 1
    round_page_count: int = 1
    current_round_page: int = 0
    round_pages: List[TestGroupScenarioRoundPage] = Field(default_factory=list)
    card_type_plan: TestGroupScenarioCardTypePlan = Field(default_factory=TestGroupScenarioCardTypePlan)
    play_sequence: List[dict] = Field(default_factory=list)
    robot_script: List[dict] = Field(default_factory=list)
    verify_points: List[str] = Field(default_factory=list)
    full_play_sequence: List[dict] = Field(default_factory=list)
    banker: Optional[int] = None
    protagonist_robot_id: str = ""
    init_hands: dict[str, List[str]] = Field(default_factory=dict)
    bottom_cards: List[str] = Field(default_factory=list)
    current_step: int = 0
    step_results: List[dict] = Field(default_factory=list)
    setup_events: List[dict] = Field(default_factory=list)
    play_script_end: TestGroupPlayScriptEnd = Field(default_factory=TestGroupPlayScriptEnd)


class TestGroupPlanResponse(BaseModel):
    group_id: str
    group_name: str = ""
    group_status: str = ""
    scenario_round_index: int = 0
    deal_round_index: int = 0
    rounds_per_scenario: int = 1
    current_deal_round_no: int = 0
    make_deal_rules: str = ""
    role_devices: dict[str, dict] = Field(default_factory=dict)
    run_records: List[dict] = Field(default_factory=list)
    scenarios: List[TestGroupScenarioPlanItem] = Field(default_factory=list)


class TestGroupHistoryCardTypePlan(BaseModel):
    type: str = ""
    minor_size: int = 0


class TestGroupHistoryEntry(BaseModel):
    key: str
    scenario_id: str
    scenario_index: int = 0
    scenario_title: str = ""
    test_case_title: str = ""
    test_case_id: str = ""
    deal_round_index: int = 0
    deal_round_no: int = 1
    status: str = "completed"
    archived_at: str = ""
    data_lost: bool = False
    card_type_plan: TestGroupHistoryCardTypePlan = Field(default_factory=TestGroupHistoryCardTypePlan)
    full_play_sequence: List[dict] = Field(default_factory=list)
    step_results: List[dict] = Field(default_factory=list)
    setup_events: List[dict] = Field(default_factory=list)
    run_records: List[dict] = Field(default_factory=list)
    play_script_end: TestGroupPlayScriptEnd = Field(default_factory=TestGroupPlayScriptEnd)


class TestGroupHistoryResponse(BaseModel):
    group_id: str
    group_name: str = ""
    group_status: str = ""
    role_devices: dict[str, dict] = Field(default_factory=dict)
    entries: List[TestGroupHistoryEntry] = Field(default_factory=list)
