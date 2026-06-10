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
