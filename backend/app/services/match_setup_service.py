"""App 进局初始化：从规则推断模版 + 生成两套动作序列。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.prompts import build_match_setup_infer_messages
from app.models import GameRuleModel
from app.schemas.app_ids import AppMatchSetup, MatchSetupActionItem
from app.schemas.match_setup import (
    normalize_match_setup_config,
    parse_match_setup_config_infer_output,
    parse_match_setup_llm_output,
)
from app.services.llm_config_factory import llm_config_from_model
from app.services.llm_service import LLMService
from app.services.model_config_service import ModelConfigService


def _utcnow_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


async def build_llm_service(db: AsyncSession) -> LLMService:
    model_svc = ModelConfigService(db)
    default_config = await model_svc.get_default()
    return LLMService(config=llm_config_from_model(default_config))


async def build_rules_text_by_names(db: AsyncSession, rule_names: list[str]) -> str:
    if not rule_names:
        return ""
    result = await db.execute(
        select(GameRuleModel).where(GameRuleModel.rule_name.in_(rule_names))
    )
    rules = list(result.scalars().all())
    by_name = {r.rule_name: r for r in rules}
    parts: list[str] = []
    for name in rule_names:
        rule = by_name.get(name)
        if not rule:
            parts.append(f"### {name}\n（规则库暂无正文）")
            continue
        content = (rule.content or "").strip() or "（无内容）"
        parts.append(f"### {rule.rule_name}\n{content}")
    return "\n\n".join(parts)


def _normalize_actions(raw_list: list | None) -> list[MatchSetupActionItem]:
    items: list[MatchSetupActionItem] = []
    for i, row in enumerate(raw_list or []):
        if not isinstance(row, dict):
            continue
        items.append(
            MatchSetupActionItem(
                step=int(row.get("step") or i + 1),
                command=str(row.get("command") or ""),
                cards=list(row.get("cards") or []),
                purpose=str(row.get("purpose") or ""),
            )
        )
    return items


def llm_output_to_app_match_setup(config: dict, output: dict) -> AppMatchSetup:
    return AppMatchSetup(
        config=config,
        setup_title=str(output.get("setup_title") or ""),
        setup_summary=str(output.get("setup_summary") or ""),
        protagonist_actions=_normalize_actions(output.get("protagonist_actions")),
        supporting_actions=_normalize_actions(output.get("supporting_actions")),
        verify_points=list(output.get("verify_points") or []),
        generated_at=_utcnow_str(),
    )


class MatchSetupService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def generate_for_app(
        self,
        rule_names: list[str],
        app_name: str = "",
        user_hint: str = "",
    ) -> AppMatchSetup:
        rules_text = await build_rules_text_by_names(self.db, rule_names)
        llm = await build_llm_service(self.db)
        if not llm.config.is_valid:
            raise ValueError("未配置默认模型 API Key，请先在「模型配置」中设置")

        def _sync_generate() -> AppMatchSetup:
            infer_sys, infer_usr = build_match_setup_infer_messages(rules_text, app_name)
            infer_raw = llm._invoke_sync(infer_sys, infer_usr)
            config = parse_match_setup_config_infer_output(infer_raw)
            config = normalize_match_setup_config(config).model_dump()
            setup_raw = llm.generate_match_setup(rules_text, config, user_hint)
            output = parse_match_setup_llm_output(setup_raw)
            return llm_output_to_app_match_setup(config, output)

        return await asyncio.to_thread(_sync_generate)
