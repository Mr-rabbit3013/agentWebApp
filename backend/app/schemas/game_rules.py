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
    rule_name: str | None = None
    rule_type: str | None = None
    description: str | None = None
    content: str | None = None
    version: str | None = None
    is_active: bool | None = None