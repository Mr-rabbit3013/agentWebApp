import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.make_deal_service import (
    build_make_deal_payload_from_scenario,
    build_play_script_preview_from_scenario,
    post_make_deal_start,
)
from app.core.config import settings
from app.core.database import get_db
from app.models import TestCaseModel, TestScenarioModel
from app.schemas.deck_config import AppDeckConfig, deck_config_from_app
from app.schemas.makedeal import (
    MakeDealConfigOut,
    MakeDealPlayScriptResponse,
    MakeDealPreviewRequest,
    MakeDealPreviewResponse,
    MakeDealStartRequest,
    MakeDealStartResponse,
)
from app.services.card_type_played_service import CardTypePlayedService
from app.services.app_id_service import AppIdService

router = APIRouter(prefix="/makedeal", tags=["makedeal"])


@router.get("/config", response_model=MakeDealConfigOut)
async def get_make_deal_config() -> MakeDealConfigOut:
    return MakeDealConfigOut(
        make_deal_api_url=settings.make_deal_api_url,
        room_id=settings.make_deal_room_id,
        razz_value=settings.make_deal_razz_value,
        banker=settings.make_deal_banker,
    )


async def _load_scenario(db: AsyncSession, scenario_id: str) -> TestScenarioModel:
    scenario = await db.get(TestScenarioModel, scenario_id)
    if not scenario:
        raise HTTPException(status_code=404, detail="测试场景不存在")
    return scenario


async def _load_app_deal_context(db: AsyncSession, scenario: TestScenarioModel) -> tuple[AppDeckConfig, int]:
    app = await AppIdService(db).get_by_id(scenario.app_id)
    if not app:
        return AppDeckConfig(), 3
    return deck_config_from_app(app), int(app.role_count or 3)


@router.post("/preview", response_model=MakeDealPreviewResponse)
async def preview_make_deal_payload(
    body: MakeDealPreviewRequest,
    db: AsyncSession = Depends(get_db),
) -> MakeDealPreviewResponse:
    """根据场景必要牌 + 牌库未出组合，生成完整造牌 payload 预览。"""
    scenario = await _load_scenario(db, body.test_scenario_id)
    deck_cfg, role_count = await _load_app_deal_context(db, scenario)
    sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
    backend = sj.get("backend_payload") or {}
    init_hands = backend.get("init_hands") or (sj.get("table_state") or {}).get("hands") or {}

    played_svc = CardTypePlayedService(db)
    played = await played_svc.get_played_set(scenario.app_id)

    try:
        payload, fill_meta = build_make_deal_payload_from_scenario(
            sj,
            app_id=scenario.app_id,
            played_item_ids=played,
            razz_value=settings.make_deal_razz_value,
            banker=settings.make_deal_banker,
            room_id=settings.make_deal_room_id,
            deck_config=deck_cfg,
            role_count=role_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    case_title = ""
    if scenario.test_case_id:
        case = await db.get(TestCaseModel, scenario.test_case_id)
        if case:
            case_title = case.title or ""

    init_summary = {
        str(k): [str(c) for c in (v or [])]
        for k, v in (init_hands.items() if isinstance(init_hands, dict) else [])
    }

    return MakeDealPreviewResponse(
        payload=payload,
        scenario_title=scenario.title or "",
        test_case_title=case_title,
        init_hands_summary=init_summary,
        fill_meta=fill_meta,
    )


@router.post("/play-script-preview", response_model=MakeDealPlayScriptResponse)
async def preview_play_script(
    body: MakeDealPreviewRequest,
    db: AsyncSession = Depends(get_db),
) -> MakeDealPlayScriptResponse:
    """场景 play_sequence + 牌权续出（牌库组合）→ 完整 Mock 剧本 JSON。"""
    scenario = await _load_scenario(db, body.test_scenario_id)
    deck_cfg, role_count = await _load_app_deal_context(db, scenario)
    sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}

    played_svc = CardTypePlayedService(db)
    played = await played_svc.get_played_set(scenario.app_id)

    try:
        result = build_play_script_preview_from_scenario(
            sj,
            app_id=scenario.app_id,
            played_item_ids=played,
            razz_value=settings.make_deal_razz_value,
            banker=settings.make_deal_banker,
            room_id=settings.make_deal_room_id,
            deck_config=deck_cfg,
            role_count=role_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    case_title = ""
    if scenario.test_case_id:
        case = await db.get(TestCaseModel, scenario.test_case_id)
        if case:
            case_title = case.title or ""

    backend = sj.get("backend_payload") or {}
    init_hands = backend.get("init_hands") or (sj.get("table_state") or {}).get("hands") or {}
    init_summary = {
        str(k): [str(c) for c in (v or [])]
        for k, v in (init_hands.items() if isinstance(init_hands, dict) else [])
    }

    script = result["play_script"]
    return MakeDealPlayScriptResponse(
        scenario_title=scenario.title or "",
        test_case_title=case_title,
        lead_actor=str(script.get("lead_actor") or ""),
        role_count=int(script.get("role_count") or role_count),
        scenario_steps=script.get("scenario_steps") or [],
        extension_steps=script.get("extension_steps") or [],
        full_play_sequence=script.get("full_play_sequence") or [],
        lead_library_item=script.get("lead_library_item"),
        lead_library_source=str(script.get("lead_library_source") or ""),
        extension_note=str(script.get("extension_note") or ""),
        drain_rounds=int(script.get("drain_rounds") or 0),
        payload=result["payload"],
        fill_meta=result["fill_meta"],
        init_hands_summary=init_summary,
    )


@router.post("/start", response_model=MakeDealStartResponse)
async def start_make_deal(
    body: MakeDealStartRequest,
    db: AsyncSession = Depends(get_db),
) -> MakeDealStartResponse:
    """从场景补满整副牌并调用外部造牌服务；成功后将所用牌库条目标记为已出。"""
    scenario = await _load_scenario(db, body.test_scenario_id)
    deck_cfg, role_count = await _load_app_deal_context(db, scenario)
    sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}

    played_svc = CardTypePlayedService(db)
    played = await played_svc.get_played_set(scenario.app_id)

    try:
        payload, fill_meta = build_make_deal_payload_from_scenario(
            sj,
            app_id=scenario.app_id,
            played_item_ids=played,
            razz_value=body.razz_value if body.razz_value is not None else settings.make_deal_razz_value,
            banker=body.banker if body.banker is not None else settings.make_deal_banker,
            room_id=settings.make_deal_room_id,
            deck_config=deck_cfg,
            role_count=role_count,
        )
        remote = await post_make_deal_start(
            payload,
            context={
                "source": "api/v1/makedeal/start",
                "test_scenario_id": body.test_scenario_id,
                "razz_value": body.razz_value if body.razz_value is not None else settings.make_deal_razz_value,
                "banker": body.banker if body.banker is not None else settings.make_deal_banker,
                "room_id": settings.make_deal_room_id,
                "role_count": role_count,
            },
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"造牌服务请求失败: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if remote.get("success"):
        await played_svc.mark_played(
            scenario.app_id,
            fill_meta.get("picked_items") or [],
            scenario_id=scenario.id,
        )

    return MakeDealStartResponse(
        success=bool(remote.get("success")),
        message=str(remote.get("message") or ""),
        payload=payload,
        remote_response=remote,
        fill_meta=fill_meta,
    )
