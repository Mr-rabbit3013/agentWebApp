from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.schemas.card_types import CardTypeItem, CardTypeListResponse, CardTypeSummary
from app.services.card_type_service import card_type_service

router = APIRouter(prefix="/card-types", tags=["card-types"])


@router.get("/summary", response_model=list[CardTypeSummary])
async def list_card_type_summary() -> list[CardTypeSummary]:
    """所有牌型及组合数量概览。"""
    rows = card_type_service.list_summary()
    return [CardTypeSummary(**r) for r in rows]


@router.get("/{card_type}", response_model=CardTypeListResponse)
async def list_card_type_items(
    card_type: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    minor_size: Optional[int] = Query(None, description="按 minor_size 筛选，如三带一/三带二"),
) -> CardTypeListResponse:
    """按牌型分页返回完整组合列表。"""
    meta = card_type_service.get_type_meta(card_type)
    if not meta:
        raise HTTPException(status_code=404, detail=f"未知牌型: {card_type}")

    items, total = card_type_service.list_items(
        card_type, page=page, page_size=page_size, minor_size=minor_size
    )
    minor_sizes = card_type_service.list_minor_sizes(card_type)

    return CardTypeListResponse(
        type=card_type,
        name=meta["name"],
        total=total,
        page=page,
        page_size=page_size,
        minor_size=minor_size,
        minor_sizes=minor_sizes,
        items=[CardTypeItem(**x) for x in items],
    )
