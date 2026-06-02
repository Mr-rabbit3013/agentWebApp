from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models import AppIdModel, GameRuleModel
from app.schemas.app_ids import AppIdRule, AppIdRuleCreate, AppIdRuleUpdate
from app.services.app_id_service import AppIdService

router = APIRouter(prefix="/app-ids", tags=["app-ids"])


def _to_schema(obj) -> AppIdRule:
    rules = [r.rule_name for r in (obj.game_rules or [])]
    return AppIdRule(
        id=obj.id,
        app_id=obj.app_id,
        name=obj.name,
        description=obj.description or "",
        test_rules=rules,
        created_at=obj.created_at.strftime("%Y-%m-%d %H:%M") if obj.created_at else "",
    )


def _filter_db_fields(data: dict) -> dict:
    """去掉 DB 模型不存在的字段如 test_rules"""
    allowed = {"app_id", "name", "description"}
    return {k: v for k, v in data.items() if k in allowed}


async def _sync_rules(db: AsyncSession, app_db_id: str, rule_names: list[str]):
    """将选中的规则标题关联到 AppID（优先关联规则库已有记录）"""
    result = await db.execute(
        select(GameRuleModel).where(GameRuleModel.app_id == app_db_id)
    )
    existing = list(result.scalars().all())
    existing_names = {r.rule_name for r in existing}
    target_names = set(rule_names)

    # 取消关联：解除 app_id，保留规则库记录
    for rule in existing:
        if rule.rule_name not in target_names:
            rule.app_id = None

    # 新增关联：优先绑定规则库中未关联 App 的同名规则
    for name in rule_names:
        if name in existing_names:
            continue
        lib_result = await db.execute(
            select(GameRuleModel)
            .where(GameRuleModel.rule_name == name, GameRuleModel.app_id.is_(None))
            .limit(1)
        )
        library_rule = lib_result.scalar_one_or_none()
        if library_rule:
            library_rule.app_id = app_db_id
        else:
            db.add(
                GameRuleModel(
                    app_id=app_db_id,
                    rule_name=name,
                    content=f"规则：{name}（待完善）",
                )
            )

    await db.commit()


async def _load_app(app_db_id: str, db: AsyncSession) -> Optional[AppIdModel]:
    result = await db.execute(
        select(AppIdModel)
        .options(selectinload(AppIdModel.game_rules))
        .where(AppIdModel.id == app_db_id)
    )
    return result.scalar_one_or_none()


@router.get("", response_model=list[AppIdRule])
async def list_app_ids(db: AsyncSession = Depends(get_db)) -> list[AppIdRule]:
    result = await db.execute(
        select(AppIdModel)
        .options(selectinload(AppIdModel.game_rules))
        .order_by(AppIdModel.created_at.desc())
    )
    items = list(result.scalars().all())
    return [_to_schema(it) for it in items]


@router.post("", response_model=AppIdRule, status_code=201)
async def create_app_id(
    payload: AppIdRuleCreate, db: AsyncSession = Depends(get_db)
) -> AppIdRule:
    svc = AppIdService(db)
    existing = await svc.get_by_app_id(payload.app_id)
    if existing:
        raise HTTPException(status_code=409, detail="AppID 已存在")

    data = _filter_db_fields(payload.model_dump())
    obj = await svc.create(data)

    # 同步关联的规则
    if payload.test_rules:
        await _sync_rules(db, obj.id, payload.test_rules)

    obj = await _load_app(obj.id, db)
    return _to_schema(obj)


@router.put("/{app_id}", response_model=AppIdRule)
async def update_app_id(
    app_id: str, payload: AppIdRuleUpdate, db: AsyncSession = Depends(get_db)
) -> AppIdRule:
    svc = AppIdService(db)
    full = payload.model_dump(exclude_unset=True)
    test_rules = full.pop("test_rules", None)  # 单独处理
    data = _filter_db_fields(full)

    obj = await svc.update(app_id, data)
    if not obj:
        raise HTTPException(status_code=404, detail="AppID 不存在")

    if test_rules is not None:
        await _sync_rules(db, obj.id, test_rules)

    obj = await _load_app(obj.id, db)
    return _to_schema(obj)


@router.delete("/{app_id}", status_code=204)
async def delete_app_id(app_id: str, db: AsyncSession = Depends(get_db)):
    svc = AppIdService(db)
    ok = await svc.delete(app_id)
    if not ok:
        raise HTTPException(status_code=404, detail="AppID 不存在")