from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.game_rule_service import GameRuleService

router = APIRouter(prefix="/rule-pool", tags=["rule-pool"])


@router.get("", response_model=list[str])
async def list_available_rules(
    db: AsyncSession = Depends(get_db),
) -> list[str]:
    """返回规则库中所有测试规则的标题（rule_name），供 AppID 表单下拉选取。"""
    svc = GameRuleService(db)
    rules = await svc.list_all()
    seen: set[str] = set()
    titles: list[str] = []
    for rule in rules:
        if rule.is_active is False:
            continue
        name = rule.rule_name.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        titles.append(name)
    return titles