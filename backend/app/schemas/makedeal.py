from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class MakeDealConfigOut(BaseModel):
    make_deal_api_url: str
    room_id: int
    razz_value: int = 12
    banker: int = 1


class MakeDealPreviewRequest(BaseModel):
    test_scenario_id: str = Field(..., description="测试场景 ID")


class MakeDealPreviewResponse(BaseModel):
    payload: Dict[str, Any]
    scenario_title: str = ""
    test_case_title: str = ""
    init_hands_summary: Dict[str, List[str]] = Field(default_factory=dict)
    fill_meta: Dict[str, Any] = Field(default_factory=dict, description="牌库补牌详情")


class MakeDealPlayScriptResponse(BaseModel):
    scenario_title: str = ""
    test_case_title: str = ""
    lead_actor: str = ""
    role_count: int = 3
    scenario_steps: List[Dict[str, Any]] = Field(default_factory=list)
    extension_steps: List[Dict[str, Any]] = Field(default_factory=list)
    full_play_sequence: List[Dict[str, Any]] = Field(default_factory=list)
    play_script_end: Dict[str, Any] = Field(default_factory=dict)
    lead_library_item: Optional[Dict[str, Any]] = None
    lead_library_source: str = Field(default="", description="fill_meta | library_catalog | no_library_item")
    extension_note: str = Field(default="", description="续出步骤说明或失败原因")
    drain_rounds: int = Field(default=0, description="牌权角色续出领出轮数（直至手牌打完）")
    payload: Dict[str, Any] = Field(default_factory=dict)
    fill_meta: Dict[str, Any] = Field(default_factory=dict)
    init_hands_summary: Dict[str, List[str]] = Field(default_factory=dict)


class MakeDealStartRequest(BaseModel):
    test_scenario_id: str = Field(..., description="测试场景 ID")
    banker: Optional[int] = None
    razz_value: Optional[int] = None


class MakeDealStartResponse(BaseModel):
    success: bool = False
    message: str = ""
    payload: Dict[str, Any] = Field(default_factory=dict)
    remote_response: Dict[str, Any] = Field(default_factory=dict)
    fill_meta: Dict[str, Any] = Field(default_factory=dict)
    init_hands_summary: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="从 payload Chair* 解析的本局实际发牌",
    )
