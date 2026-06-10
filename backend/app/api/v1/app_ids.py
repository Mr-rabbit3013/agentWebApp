from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.models import AppIdModel, GameRuleModel
from app.schemas.app_ids import AppIdRule, AppIdRuleCreate, AppIdRuleUpdate, AppMatchSetup
from app.schemas.deck_config import AppDeckConfig, normalize_deck_config
from app.services.app_id_service import AppIdService
from app.services.match_setup_service import MatchSetupService

router = APIRouter(prefix="/app-ids", tags=["app-ids"])


def _match_setup_from_model(obj) -> Optional[AppMatchSetup]:
    raw = getattr(obj, "match_setup", None)
    if not raw or not isinstance(raw, dict):
        return None
    try:
        return AppMatchSetup.model_validate(raw)
    except Exception:
        return None


def _deck_config_from_model(obj) -> AppDeckConfig:
    raw = getattr(obj, "deck_config", None)
    return normalize_deck_config(raw if isinstance(raw, dict) else None)


def _to_schema(obj) -> AppIdRule:
    rules = [r.rule_name for r in (obj.game_rules or [])]
    return AppIdRule(
        id=obj.id,
        app_id=obj.app_id,
        name=obj.name,
        description=obj.description or "",
        role_count=getattr(obj, "role_count", None) or 3,
        deck_config=_deck_config_from_model(obj),
        test_rules=rules,
        match_setup=_match_setup_from_model(obj),
        created_at=obj.created_at.strftime("%Y-%m-%d %H:%M") if obj.created_at else "",
    )


def _filter_db_fields(data: dict) -> dict:
    allowed = {"app_id", "name", "description", "role_count", "deck_config", "match_setup"}
    out: dict = {}
    for k, v in data.items():
        if k not in allowed:
            continue
        if k == "match_setup" and v is not None:
            if isinstance(v, AppMatchSetup):
                out[k] = v.model_dump()
            elif isinstance(v, dict):
                out[k] = v
        elif k == "deck_config" and v is not None:
            if isinstance(v, AppDeckConfig):
                out[k] = v.model_dump()
            elif isinstance(v, dict):
                out[k] = normalize_deck_config(v).model_dump()
        else:
            out[k] = v
    return out


async def _sync_rules(db: AsyncSession, app_db_id: str, rule_names: list[str]):
    """将选中的规则标题关联到 AppID（优先关联规则库已有记录）"""
    result = await db.execute(
        select(GameRuleModel).where(GameRuleModel.app_id == app_db_id)
    )
    existing = list(result.scalars().all())
    existing_names = {r.rule_name for r in existing}
    target_names = set(rule_names)

    for rule in existing:
        if rule.rule_name not in target_names:
            rule.app_id = None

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


async def _maybe_generate_match_setup(
    db: AsyncSession,
    obj: AppIdModel,
    rule_names: list[str],
    *,
    force: bool = False,
    user_hint: str = "",
) -> None:
    if not rule_names:
        return
    if not force and obj.match_setup:
        return

    svc = MatchSetupService(db)
    try:
        setup = await svc.generate_for_app(rule_names, obj.name or obj.app_id, user_hint)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"进局初始化生成失败: {exc}") from exc

    app_svc = AppIdService(db)
    await app_svc.update(obj.id, {"match_setup": setup.model_dump()})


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

    create_data = _filter_db_fields(payload.model_dump(exclude={"test_rules", "generate_match_setup"}))
    if payload.match_setup:
        create_data["match_setup"] = payload.match_setup.model_dump()

    obj = await svc.create(create_data)

    if payload.test_rules:
        await _sync_rules(db, obj.id, payload.test_rules)

    if payload.generate_match_setup and payload.test_rules and not payload.match_setup:
        obj = await _load_app(obj.id, db)
        if obj:
            await _maybe_generate_match_setup(db, obj, payload.test_rules, force=True)

    obj = await _load_app(obj.id, db)
    return _to_schema(obj)


@router.put("/{app_id}", response_model=AppIdRule)
async def update_app_id(
    app_id: str, payload: AppIdRuleUpdate, db: AsyncSession = Depends(get_db)
) -> AppIdRule:
    svc = AppIdService(db)
    full = payload.model_dump(exclude_unset=True)
    test_rules = full.pop("test_rules", None)
    regenerate = full.pop("regenerate_match_setup", False)
    data = _filter_db_fields(full)

    obj = await svc.update(app_id, data)
    if not obj:
        raise HTTPException(status_code=404, detail="AppID 不存在")

    rule_names = test_rules
    if test_rules is not None:
        await _sync_rules(db, obj.id, test_rules)
        obj = await _load_app(obj.id, db)
        rule_names = test_rules
    else:
        obj = await _load_app(obj.id, db)
        rule_names = [r.rule_name for r in (obj.game_rules or [])] if obj else []

    if regenerate and rule_names and obj:
        await _maybe_generate_match_setup(db, obj, rule_names, force=True)

    obj = await _load_app(obj.id, db)
    return _to_schema(obj)


@router.post("/{app_id}/generate-match-setup", response_model=AppIdRule)
async def regenerate_match_setup(
    app_id: str,
    db: AsyncSession = Depends(get_db),
    hint: str = Query(default=""),
) -> AppIdRule:
    """根据关联规则重新 AI 生成进局初始化两套动作序列。"""
    obj = await _load_app(app_id, db)
    if not obj:
        raise HTTPException(status_code=404, detail="AppID 不存在")
    rule_names = [r.rule_name for r in (obj.game_rules or [])]
    if not rule_names:
        raise HTTPException(status_code=400, detail="请先关联测试规则")
    await _maybe_generate_match_setup(db, obj, rule_names, force=True, user_hint=hint)
    obj = await _load_app(app_id, db)
    return _to_schema(obj)


@router.delete("/{app_id}", status_code=204)
async def delete_app_id(app_id: str, db: AsyncSession = Depends(get_db)):
    svc = AppIdService(db)
    ok = await svc.delete(app_id)
    if not ok:
        raise HTTPException(status_code=404, detail="AppID 不存在")
