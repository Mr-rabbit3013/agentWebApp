from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.deck_config import AppDeckConfig


class MatchSetupActionItem(BaseModel):
    step: int = 1
    command: str = ""
    cards: list[str] = Field(default_factory=list)
    purpose: str = ""


class AppMatchSetup(BaseModel):
    """App 进局初始化配置（两套动作序列 + 推断模版）。"""

    config: dict = Field(default_factory=dict)
    setup_title: str = ""
    setup_summary: str = ""
    protagonist_actions: list[MatchSetupActionItem] = Field(default_factory=list)
    supporting_actions: list[MatchSetupActionItem] = Field(default_factory=list)
    verify_points: list[str] = Field(default_factory=list)
    generated_at: str = ""


class AppIdRule(BaseModel):
    id: str
    app_id: str
    name: str
    description: str = ""
    role_count: int = Field(default=3, ge=2, le=9, description="房间机器人角色数量")
    deck_config: AppDeckConfig = Field(default_factory=AppDeckConfig, description="发牌：牌副数/每人张数/底牌")
    test_rules: list[str] = []
    match_setup: Optional[AppMatchSetup] = None
    created_at: str = ""


class AppIdRuleCreate(BaseModel):
    app_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    description: str = ""
    role_count: int = Field(default=3, ge=2, le=9, description="房间机器人角色数量")
    deck_config: Optional[AppDeckConfig] = None
    test_rules: list[str] = []
    generate_match_setup: bool = True
    match_setup: Optional[AppMatchSetup] = None


class AppIdRuleUpdate(BaseModel):
    app_id: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    role_count: Optional[int] = Field(default=None, ge=2, le=9)
    deck_config: Optional[AppDeckConfig] = None
    test_rules: Optional[list[str]] = None
    match_setup: Optional[AppMatchSetup] = None
    regenerate_match_setup: bool = False
