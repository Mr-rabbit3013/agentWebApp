from __future__ import annotations

from typing import List, Optional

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
    device_ids: List[str] = Field(..., min_length=1, description="选中的机器人 device_id，数量须等于 App role_count")
    name: str = Field("", description="可选测试组名称")

    @model_validator(mode="after")
    def _unique_devices(self) -> "TestGroupManualCreateRequest":
        ids = [d.strip() for d in self.device_ids if d and d.strip()]
        if len(ids) != len(set(ids)):
            raise ValueError("device_ids 不能包含重复设备")
        self.device_ids = ids
        return self


class TestGroupAutoAssignRequest(BaseModel):
    app_id: str = Field(..., description="应用内部 ID（app_ids.id）")


class TestGroupAutoAssignResponse(BaseModel):
    assigned_count: int = 0
    virtual_created: int = 0
    groups: List[TestGroupOut] = Field(default_factory=list)
    message: str = ""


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


class TestGroupStartRequest(BaseModel):
    """预留：开始测试时可附带额外参数"""
    pass


class TestGroupStartResponse(BaseModel):
    group: TestGroupOut
    message: str = ""
