from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.schemas.test_cases import TestCaseSchema


class ScenarioExecutionStepSchema(BaseModel):
    """执行前后对比步骤（预留，当前返回空列表）"""

    step: int = 0
    before: str = ""
    after: str = ""
    compare_result: str = ""


class TestScenarioSchema(BaseModel):
    id: str
    test_case_id: str
    app_id: str = ""
    title: str
    summary: str = ""
    scenario_json: Dict[str, Any] = Field(default_factory=dict)
    status: str = "ready"
    created_at: str = ""
    execution_steps: List[ScenarioExecutionStepSchema] = Field(default_factory=list)


class TestScenarioCreate(BaseModel):
    test_case_id: str
    app_id: str
    title: str = ""
    summary: str = ""
    scenario_json: Dict[str, Any] = Field(default_factory=dict)
    scenario_raw: str = Field(default="", description="可选：LLM 原始 JSON 文本，优先于 scenario_json 解析")


class TestCaseDetailSchema(TestCaseSchema):
    scenarios: List[TestScenarioSchema] = Field(default_factory=list)


class TestReportSummary(BaseModel):
    total_cases: int = 0
    cases_with_scenario: int = 0
    cases_without_scenario: int = 0
    total_scenarios: int = 0
    case_status: Dict[str, int] = Field(default_factory=dict)


class TestReportScenarioRow(BaseModel):
    id: str
    title: str = ""
    summary: str = ""
    status: str = "ready"
    created_at: str = ""
    robot_step_count: int = 0
    has_backend_payload: bool = False


class TestReportCaseRow(BaseModel):
    case_id: str
    title: str
    status: str = "pending"
    prompt: str = ""
    expected: str = ""
    tags: List[str] = Field(default_factory=list)
    created_at: str = ""
    scenario_count: int = 0
    scenarios: List[TestReportScenarioRow] = Field(default_factory=list)


class TestReportSchema(BaseModel):
    app_id: str
    app_name: str = ""
    generated_at: str = ""
    summary: TestReportSummary
    rows: List[TestReportCaseRow] = Field(default_factory=list)
    csv_content: str = ""


class BatchResetResponse(BaseModel):
    deleted_scenarios: int = 0
    reset_cases: int = 0
    message: str = ""
