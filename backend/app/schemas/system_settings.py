from pydantic import BaseModel, Field


class TestDataStatsResponse(BaseModel):
    test_cases: int = 0
    test_scenarios: int = 0
    test_groups: int = 0
    card_type_played: int = 0
    running_test_groups: int = 0


class PurgeTestDataResponse(BaseModel):
    deleted_test_cases: int = 0
    deleted_test_scenarios: int = 0
    deleted_test_groups: int = 0
    deleted_card_type_played: int = 0
    cleared_robot_sessions: int = 0
    message: str = Field(default="已清理全部测试数据")
