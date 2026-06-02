from datetime import datetime
from typing import Optional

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
    app_id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    test_rules: Optional[list[str]] = None