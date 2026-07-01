"""造牌（makedeal）发牌配置构建与转发。"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.business.card_library_deal import build_full_deal_from_scenario
from app.business.scenario_normalize import normalize_scenario_json
from app.business.scenario_play_script import build_full_play_script
from app.core.config import settings
from app.schemas.deck_config import AppDeckConfig, normalize_deck_config


def build_make_deal_payload_from_scenario(
    scenario_json: dict[str, Any],
    *,
    app_id: str,
    played_item_ids: set[tuple[str, int]] | None = None,
    razz_value: int | None = None,
    banker: int | None = None,
    room_id: int | None = None,
    deck_config: dict[str, Any] | AppDeckConfig | None = None,
    role_count: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    从场景 JSON 生成造牌 payload。

    逻辑：保留 init_hands 必要牌 → 从牌库捞未出过的牌型 → 各角色补满手牌 + 底牌。
    """
    payload, meta = build_full_deal_from_scenario(
        scenario_json,
        app_id=app_id,
        played_item_ids=played_item_ids or set(),
        razz_value=razz_value if razz_value is not None else settings.make_deal_razz_value,
        banker=banker if banker is not None else settings.make_deal_banker,
        room_id=room_id if room_id is not None else settings.make_deal_room_id,
        deck_config=normalize_deck_config(deck_config) if deck_config else None,
        role_count=role_count,
    )
    return payload, meta


def build_play_script_preview_from_scenario(
    scenario_json: dict[str, Any],
    *,
    app_id: str,
    played_item_ids: set[tuple[str, int]] | None = None,
    razz_value: int | None = None,
    banker: int | None = None,
    room_id: int | None = None,
    deck_config: dict[str, Any] | AppDeckConfig | None = None,
    role_count: int | None = None,
) -> dict[str, Any]:
    """组牌 + 完整 play_sequence（含牌库续出）。"""
    scenario_json = normalize_scenario_json(
        scenario_json,
        role_count=int(role_count or 3),
    )
    payload, fill_meta = build_full_deal_from_scenario(
        scenario_json,
        app_id=app_id,
        played_item_ids=played_item_ids or set(),
        razz_value=razz_value if razz_value is not None else settings.make_deal_razz_value,
        banker=banker if banker is not None else settings.make_deal_banker,
        room_id=room_id if room_id is not None else settings.make_deal_room_id,
        deck_config=normalize_deck_config(deck_config) if deck_config else None,
        role_count=role_count,
    )
    return build_play_script_preview_from_payload(
        scenario_json,
        payload,
        fill_meta,
        role_count=role_count,
        played_item_ids=played_item_ids,
    )


def build_play_script_preview_from_payload(
    scenario_json: dict[str, Any],
    payload: dict[str, Any],
    fill_meta: dict[str, Any],
    *,
    role_count: int | None = None,
    played_item_ids: set[tuple[str, int]] | None = None,
) -> dict[str, Any]:
    """基于已生成的造牌 payload 构建出牌剧本（与造牌手牌一致）。"""
    rc = int(role_count or fill_meta.get("role_count") or 3)
    play_script = build_full_play_script(
        scenario_json,
        fill_meta,
        payload,
        role_count=rc,
        played_item_ids=played_item_ids or set(),
    )
    return {"payload": payload, "fill_meta": fill_meta, "play_script": play_script}


async def post_make_deal_start(
    payload: dict[str, Any],
    *,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """转发至外部造牌服务 POST /api/makedeal/start。"""
    from app.core.logging_config import log_make_deal_request, log_make_deal_response

    url = settings.make_deal_api_url
    timeout = float(settings.make_deal_http_timeout_sec or 90.0)
    log_make_deal_request(url=url, payload=payload, context=context)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                url,
                headers={"Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError(f"造牌服务响应不是 JSON 对象: {data!r}")
            log_make_deal_response(
                url=url,
                response=data,
                context=context,
                success=bool(data.get("success")),
            )
            return data
    except Exception as exc:
        from app.core.logging_config import get_makedeal_logger

        get_makedeal_logger().error(
            "POST %s failed | context=%s | error=%s",
            url,
            json.dumps(context or {}, ensure_ascii=False, default=str),
            exc,
        )
        raise
