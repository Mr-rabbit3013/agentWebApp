"""牌库组合 → 造牌 ID、按场景补满整副牌。"""

from __future__ import annotations

from typing import Any

from app.core.automation_enums import (
    MAKE_DEAL_RANK_OFFSET,
    MAKE_DEAL_SUIT_BASE,
    card_enums_to_make_deal_ids,
)
from app.services.card_type_service import card_type_service

HAND_SIZE = 17
BOTTOM_SIZE = 3
FULL_DECK_IDS = list(range(54))

RANK_TOKEN_ALIASES: dict[str, str] = {
    "10": "X",
    "L": "BL",
    "BL": "BL",
    "小王": "BL",
    "B": "RB",
    "RB": "RB",
    "大王": "RB",
}


def _normalize_rank_token(token: str) -> str:
    t = (token or "").strip().upper()
    if t in RANK_TOKEN_ALIASES:
        return RANK_TOKEN_ALIASES[t]
    if t in MAKE_DEAL_RANK_OFFSET:
        return t
    raise ValueError(f"无法识别的牌面 token: {token!r}")


def _rank_to_deck_ids(rank: str) -> list[int]:
    if rank == "BL":
        return [52]
    if rank == "RB":
        return [53]
    offset = MAKE_DEAL_RANK_OFFSET[rank]
    return [MAKE_DEAL_SUIT_BASE[suit] + offset for suit in ("D", "C", "H", "S")]


def expand_library_cards_to_deal_ids(cards_str: str, used: set[int]) -> list[int]:
    """将牌库 cards 字段（如 3,3 / 3,3,3_4 / L,B）展开为不重复的造牌 ID。"""
    if not cards_str or not str(cards_str).strip():
        return []

    tokens: list[str] = []
    for segment in str(cards_str).split("_"):
        tokens.extend(t.strip() for t in segment.split(",") if t.strip())

    result: list[int] = []
    rank_usage: dict[str, int] = {}

    for token in tokens:
        rank = _normalize_rank_token(token)
        pool = _rank_to_deck_ids(rank)
        idx = rank_usage.get(rank, 0)
        if idx >= len(pool):
            raise ValueError(f"牌库组合 {cards_str!r} 在已用牌约束下无法展开（{rank} 已用尽）")
        chosen: int | None = None
        for cid in pool[idx:]:
            if cid not in used and cid not in result:
                chosen = cid
                break
        if chosen is None:
            for cid in pool:
                if cid not in used and cid not in result:
                    chosen = cid
                    break
        if chosen is None:
            raise ValueError(f"牌库组合 {cards_str!r} 无法分配牌号 {rank}")
        result.append(chosen)
        rank_usage[rank] = idx + 1

    return result


def _infer_card_type_for_role(scenario_json: dict[str, Any], role: str) -> tuple[str, int]:
    """从 play_sequence / robot_script / card_type_plan 推断角色主牌型。"""
    for step in scenario_json.get("play_sequence") or []:
        if str(step.get("actor", "")) != role:
            continue
        if step.get("action") == "Btn_Throw" and step.get("cards"):
            return str(step.get("card_type") or "single"), int(step.get("minor_size") or 0)

    for step in scenario_json.get("robot_script") or []:
        if str(step.get("robot_id", "")) != role:
            continue
        if step.get("command") == "Btn_Throw" and step.get("cards"):
            return str(step.get("card_type") or "single"), int(step.get("minor_size") or 0)

    plan = scenario_json.get("card_type_plan") or {}
    if isinstance(plan, dict) and plan.get("type"):
        return str(plan["type"]), int(plan.get("minor_size") or 0)

    return "single", 0


def _fill_to_size(hand: list[int], size: int, used: set[int]) -> list[int]:
    out = list(dict.fromkeys(hand))
    for cid in FULL_DECK_IDS:
        if len(out) >= size:
            break
        if cid not in used and cid not in out:
            out.append(cid)
    if len(out) < size:
        raise ValueError(f"牌池不足，无法补满 {size} 张（当前 {len(out)} 张）")
    return out[:size]


def _rebuild_total(all_ids: list[int]) -> str:
    if len(set(all_ids)) != 54:
        raise ValueError(f"整副牌须为 54 张不重复，当前 {len(set(all_ids))} 张")
    # 与 test_start 模板顺序对齐的默认 Total 顺序
    template_total = (
        "1|9|18|14|22|31|27|35|44|2|10|6|15|23|32|28|36|45|3|24|7|16|37|33|29|50|20|"
        "4|25|8|17|38|21|30|51|34|5|40|48|11|39|26|12|19|41|49|42|47|46|0|43|13|52|53"
    )
    template_order = [int(x) for x in template_total.split("|")]
    target = set(all_ids)
    remaining = list(all_ids)
    result: list[int] = []
    for tid in template_order:
        if tid in target and tid in remaining:
            result.append(tid)
            remaining.remove(tid)
    result.extend(remaining)
    return "|".join(str(i) for i in result)


def build_full_deal_from_scenario(
    scenario_json: dict[str, Any],
    *,
    app_id: str,
    played_item_ids: set[tuple[str, int]],
    razz_value: int = 12,
    banker: int = 1,
    room_id: int = 10801,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    从场景必要牌 + 牌库未出过牌型，为各角色补满 17 张并生成造牌 payload。

    :param played_item_ids: 已出过的 (card_type, item_id) 集合
    :return: (payload, meta) meta 含各角色选用的牌库条目
    """
    backend = scenario_json.get("backend_payload") or {}
    init_hands = backend.get("init_hands") or (scenario_json.get("table_state") or {}).get("hands") or {}
    if not isinstance(init_hands, dict):
        init_hands = {}

    used_ids: set[int] = set()
    chair_pipes: dict[str, str] = {}
    fill_meta: dict[str, Any] = {"roles": {}, "picked_items": []}

    for role in ("0", "1", "2"):
        required_enums = [str(c) for c in (init_hands.get(role) or init_hands.get(f"Chair{role}") or [])]
        required_ids = card_enums_to_make_deal_ids(required_enums) if required_enums else []
        for cid in required_ids:
            if cid in used_ids:
                raise ValueError(f"机器人 {role} 必要牌与其他角色重复: {cid}")
        used_ids.update(required_ids)

        card_type, minor_size = _infer_card_type_for_role(scenario_json, role)
        library_item = _pick_unplayed_item(card_type, minor_size, played_item_ids)
        combo_ids: list[int] = []
        if library_item:
            combo_ids = expand_library_cards_to_deal_ids(library_item.get("cards", ""), used_ids)
            for cid in combo_ids:
                if cid in used_ids:
                    raise ValueError(f"牌库条目 id={library_item.get('id')} 与已分配牌冲突")
            used_ids.update(combo_ids)
            fill_meta["picked_items"].append(
                {
                    "role": role,
                    "card_type": card_type,
                    "minor_size": minor_size,
                    "item_id": library_item.get("id"),
                    "cards": library_item.get("cards"),
                }
            )

        hand_ids = list(dict.fromkeys(required_ids + [c for c in combo_ids if c not in required_ids]))
        hand_ids = _fill_to_size(hand_ids, HAND_SIZE, used_ids)
        used_ids.update(hand_ids)
        chair_pipes[f"Chair{role}"] = "|".join(str(i) for i in hand_ids)

        fill_meta["roles"][role] = {
            "required_cards": required_enums,
            "card_type": card_type,
            "minor_size": minor_size,
            "library_item_id": library_item.get("id") if library_item else None,
            "hand_count": len(hand_ids),
        }

    bottom_enums = backend.get("bottom_cards") or backend.get("bottom") or []
    bottom_ids: list[int] = []
    if isinstance(bottom_enums, list) and bottom_enums:
        bottom_ids = card_enums_to_make_deal_ids(bottom_enums)
    else:
        bottom_item = _pick_unplayed_item("single", 0, played_item_ids, skip_ids={
            x["item_id"] for x in fill_meta["picked_items"] if x.get("item_id") is not None
        })
        if bottom_item:
            bottom_ids = expand_library_cards_to_deal_ids(bottom_item.get("cards", ""), used_ids)
            fill_meta["picked_items"].append(
                {
                    "role": "bottom",
                    "card_type": "single",
                    "minor_size": 0,
                    "item_id": bottom_item.get("id"),
                    "cards": bottom_item.get("cards"),
                }
            )

    bottom_ids = _fill_to_size(bottom_ids, BOTTOM_SIZE, used_ids)
    used_ids.update(bottom_ids)

    all_ids: list[int] = []
    for role in ("0", "1", "2"):
        all_ids.extend(int(x) for x in chair_pipes[f"Chair{role}"].split("|") if x)
    all_ids.extend(bottom_ids)

    payload: dict[str, Any] = {
        **chair_pipes,
        "Bottom": "|".join(str(i) for i in bottom_ids),
        "Total": _rebuild_total(all_ids),
        "RazzValue": backend.get("RazzValue", razz_value),
        "Banker": backend.get("Banker", banker),
        "roomId": room_id,
    }
    return payload, fill_meta


def _pick_unplayed_item(
    card_type: str,
    minor_size: int,
    played: set[tuple[str, int]],
    skip_ids: set[int] | None = None,
) -> dict[str, Any] | None:
    items = card_type_service.list_items_by_type(card_type, minor_size=minor_size)
    skip_ids = skip_ids or set()
    for item in items:
        iid = int(item.get("id", -1))
        if (card_type, iid) in played:
            continue
        if iid in skip_ids:
            continue
        return item
    return None
