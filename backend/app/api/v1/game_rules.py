from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.game_rules import GameRuleSchema, GameRuleCreate, GameRuleUpdate
from app.services.game_rule_service import GameRuleService

router = APIRouter(prefix="/game-rules", tags=["game-rules"])


def _to_schema(obj) -> GameRuleSchema:
    return GameRuleSchema(
        id=obj.id,
        app_id=obj.app_id or "",
        rule_name=obj.rule_name,
        rule_type=obj.rule_type or "card",
        description=obj.description or "",
        content=obj.content or "",
        version=obj.version or "1.0",
        is_active=obj.is_active if obj.is_active is not None else True,
        created_at=obj.created_at.strftime("%Y-%m-%d %H:%M") if obj.created_at else "",
        updated_at=obj.updated_at.strftime("%Y-%m-%d %H:%M") if obj.updated_at else "",
    )


@router.get("", response_model=list[GameRuleSchema])
async def list_rules(
    keyword: str = Query(default="", description="搜索关键词"),
    db: AsyncSession = Depends(get_db),
):
    svc = GameRuleService(db)
    rules = await svc.list_all(keyword=keyword)
    return [_to_schema(r) for r in rules]


@router.post("", response_model=GameRuleSchema, status_code=201)
async def create_rule(
    payload: GameRuleCreate,
    db: AsyncSession = Depends(get_db),
):
    svc = GameRuleService(db)
    obj = await svc.create(payload.model_dump())
    return _to_schema(obj)


@router.put("/{rule_id}", response_model=GameRuleSchema)
async def update_rule(
    rule_id: str,
    payload: GameRuleUpdate,
    db: AsyncSession = Depends(get_db),
):
    svc = GameRuleService(db)
    obj = await svc.update(rule_id, payload.model_dump(exclude_unset=True))
    if not obj:
        raise HTTPException(status_code=404, detail="规则不存在")
    return _to_schema(obj)


@router.delete("/{rule_id}", status_code=204)
async def delete_rule(rule_id: str, db: AsyncSession = Depends(get_db)):
    svc = GameRuleService(db)
    ok = await svc.delete(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="规则不存在")


@router.get("/by-app/{app_id}", response_model=list[GameRuleSchema])
async def list_rules_by_app(
    app_id: str,
    db: AsyncSession = Depends(get_db),
):
    """为测试大厅返回该 AppID 关联的完整规则（含 content markdown）"""
    svc = GameRuleService(db)
    rules = await svc.list_by_app(app_id)
    return [_to_schema(r) for r in rules]