from typing import Optional

from pydantic import BaseModel, Field


class GameRuleSchema(BaseModel):
    id: str
    app_id: str = ""
    rule_name: str
    rule_type: str = "card"
    description: str = ""
    content: str
    version: str = "1.0"
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


class GameRuleCreate(BaseModel):
    rule_name: str = Field(..., min_length=1)
    rule_type: str = "card"
    description: str = ""
    content: str = Field(..., min_length=1)
    version: str = "1.0"


class GameRuleUpdate(BaseModel):
    rule_name: Optional[str] = None
    rule_type: Optional[str] = None
    description: Optional[str] = None
    content: Optional[str] = None
    version: Optional[str] = None
    is_active: Optional[bool] = None