"""App 级发牌/牌副配置（一副或两副、每人手牌数、底牌数）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.automation_enums import MAKE_DEAL_DECK_SIZE


class AppDeckConfig(BaseModel):
    """与 AppId 绑定的造牌规则。"""

    deck_count: Literal[1, 2] = Field(default=1, description="牌副数：1=一副54张，2=两副108张")
    hand_size: int = Field(default=17, ge=1, le=54, description="每个机器人起手张数")
    bottom_size: int = Field(default=3, ge=0, le=20, description="底牌张数")

    @property
    def total_cards(self) -> int:
        return self.deck_count * MAKE_DEAL_DECK_SIZE

    def dealt_total(self, role_count: int) -> int:
        return role_count * self.hand_size + self.bottom_size

    def validate_for_roles(self, role_count: int) -> None:
        need = self.dealt_total(role_count)
        if need > self.total_cards:
            raise ValueError(
                f"{role_count} 人局需 {need} 张，超过 {self.total_cards} 张（{self.deck_count} 副）；"
                "请调整 hand_size、bottom_size 或 deck_count"
            )

    def deal_note_hint(self, role_count: int) -> str:
        return (
            f"片段最小发牌：仅含 play_sequence 必要牌，非完整 "
            f"{self.hand_size} 张/人；整副为 {self.deck_count} 副共 {self.total_cards} 张，"
            f"{role_count} 人各 {self.hand_size} 张 + 底牌 {self.bottom_size} 张"
        )

    def prompt_section(self, role_count: int) -> str:
        roles = "、".join(str(i) for i in range(role_count))
        return f"""## 发牌规则（App 配置，场景 init_hands 须遵守）
- 牌副：**{self.deck_count} 副**（共 {self.total_cards} 张）
- 机器人数量：**{role_count}**（编号 {roles}）
- 每人完整手牌：**{self.hand_size} 张**（本场景 init_hands **只写剧本必要牌**，禁止凑满 {self.hand_size} 张）
- 底牌：**{self.bottom_size} 张**
- Mock 组牌时会用必要牌 + 牌库未出组合 + 随机补牌凑满整副牌
- deal_note 示例：{self.deal_note_hint(role_count)!r}"""


def normalize_deck_config(raw: dict[str, Any] | AppDeckConfig | None) -> AppDeckConfig:
    if raw is None:
        return AppDeckConfig()
    if isinstance(raw, AppDeckConfig):
        return raw
    if not isinstance(raw, dict):
        return AppDeckConfig()
    try:
        return AppDeckConfig.model_validate(raw)
    except Exception:
        return AppDeckConfig()


def deck_config_from_app(app: Any) -> AppDeckConfig:
    raw = getattr(app, "deck_config", None)
    cfg = normalize_deck_config(raw if isinstance(raw, dict) else None)
    role_count = max(2, min(9, int(getattr(app, "role_count", None) or 3)))
    try:
        cfg.validate_for_roles(role_count)
    except ValueError:
        # 保留用户配置的牌副数，仅回退每人张数/底牌到默认值
        fallback = AppDeckConfig(deck_count=cfg.deck_count)
        try:
            fallback.validate_for_roles(role_count)
            return fallback
        except ValueError:
            return AppDeckConfig()
    return cfg
