from datetime import datetime

from pydantic import BaseModel, Field


class AppIdRule(BaseModel):
    id: str
    app_id: str
    name: str
    description: str = ""
    test_rules: list[str] = []
    created_at: str = ""


class AppIdRuleCreate(BaseModel):
    app_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    description: str = ""
    test_rules: list[str] = []  # 选中的规则名称列表


class AppIdRuleUpdate(BaseModel):
    app_id: str | None = None
    name: str | None = None
    description: str | None = None
    test_rules: list[str] | None = None