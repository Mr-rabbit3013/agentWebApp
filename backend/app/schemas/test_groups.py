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
    ready_at: str = ""
    started_at: str = ""
    created_at: str = ""
    members: List[TestGroupMemberOut] = Field(default_factory=list)


class TestGroupAutoAssignRequest(BaseModel):
    app_id: str = Field(..., description="应用内部 ID（app_ids.id）")


class TestGroupAutoAssignResponse(BaseModel):
    assigned_count: int = 0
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
