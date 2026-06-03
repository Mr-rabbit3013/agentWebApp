from pydantic import BaseModel, Field


class TestCaseSchema(BaseModel):
    id: str
    app_id: str = ""
    title: str
    prompt: str = ""
    expected: str = ""
    status: str = "pending"
    priority: int = 0
    tags: list[str] = []
    created_at: str = ""
    scenario_count: int = 0


class TestCaseCreate(BaseModel):
    title: str = Field(..., min_length=1)
    prompt: str = ""
    expected: str = ""
    priority: int = 0
    tags: list[str] = []


class TestCaseBatchCreate(BaseModel):
    items: list[TestCaseCreate]