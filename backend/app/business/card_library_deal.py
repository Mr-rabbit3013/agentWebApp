"""牌库组合 → 造牌 ID、按场景补满整副牌。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from app.core.automation_enums import (
    MAKE_DEAL_DECK_SIZE,
    MAKE_DEAL_RANK_OFFSET,
    MAKE_DEAL_SUIT_BASE,
    chair_seat_to_robot_role,
    make_deal_id_to_card_enum,
    robot_role_to_chair_seat,
)
from app.business.card_rank_match import assign_library_combo_from_hand, assign_combo_enums_from_hand
from app.schemas.deck_config import AppDeckConfig, normalize_deck_config
from app.services.card_type_service import CARD_TYPE_META, card_type_service

# 斗地主默认（单副 3×17+3=54）
DEFAULT_HAND_SIZE = 17
DEFAULT_BOTTOM_SIZE = 3
DEFAULT_ROLE_COUNT = 3

SUIT_DISPLAY: dict[str, str] = {"D": "♦", "C": "♣", "H": "♥", "S": "♠"}


@dataclass(frozen=True)
class DealBuildParams:
    deck_config: AppDeckConfig
    role_count: int = DEFAULT_ROLE_COUNT

    @property
    def deck_count(self) -> int:
        return self.deck_config.deck_count

    @property
    def hand_size(self) -> int:
        return self.deck_config.hand_size

    @property
    def bottom_size(self) -> int:
        return self.deck_config.bottom_size

    @property
    def total_cards(self) -> int:
        return self.deck_config.total_cards

    @property
    def full_deck_ids(self) -> list[int]:
        return list(range(self.total_cards))

    @property
    def role_keys(self) -> list[str]:
        n = max(2, min(9, self.role_count))
        return [str(i) for i in range(n)]


def resolve_deal_params(
    *,
    deck_config: dict[str, Any] | AppDeckConfig | None = None,
    role_count: int | None = None,
) -> DealBuildParams:
    cfg = normalize_deck_config(deck_config if isinstance(deck_config, (dict, AppDeckConfig)) else None)
    rc = max(2, min(9, int(role_count or DEFAULT_ROLE_COUNT)))
    cfg.validate_for_roles(rc)
    return DealBuildParams(deck_config=cfg, role_count=rc)


def banker_from_deal_payload(payload: dict[str, Any], *, default: int = 1) -> int:
    raw = payload.get("Banker")
    if raw is None:
        return int(default)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return int(default)


def bottom_enums_from_deal_payload(payload: dict[str, Any]) -> list[str]:
    pipe = str(payload.get("Bottom") or "")
    return [
        make_deal_id_to_card_enum(int(x))
        for x in pipe.split("|")
        if str(x).strip().isdigit()
    ]


def init_hands_map_from_deal_payload(
    payload: dict[str, Any],
    *,
    role_count: int = 3,
) -> dict[str, list[str]]:
    """从造牌 payload 解析各机器人角色（0..N-1）的 Chair 手牌枚举。"""
    out: dict[str, list[str]] = {}
    for role in range(role_count):
        out[str(role)] = chair_enums_from_deal_payload(payload, str(role), role_count=role_count)
    return out


def banker_robot_role_from_deal_payload(
    payload: dict[str, Any],
    *,
    role_count: int = 3,
    default_chair: int = 1,
) -> int:
    """payload.Banker 为 chair 座位，返回 robot role id。"""
    chair = banker_from_deal_payload(payload, default=default_chair)
    return chair_seat_to_robot_role(chair, role_count)


def chair_enums_from_deal_payload(
    payload: dict[str, Any],
    role: str,
    *,
    role_count: int = 3,
) -> list[str]:
    chair_seat = robot_role_to_chair_seat(role, role_count)
    pipe = str(payload.get(f"Chair{chair_seat}") or "")
    return [
        make_deal_id_to_card_enum(int(x))
        for x in pipe.split("|")
        if str(x).strip().isdigit()
    ]


def hand_enums_from_deal_payload(
    payload: dict[str, Any],
    role: str,
    *,
    merge_bottom_for_banker: bool = True,
    banker: int | None = None,
    role_count: int = 3,
) -> list[str]:
    """角色有效手牌：地主需合并 Chair 手牌与 Bottom 底牌。"""
    cards = chair_enums_from_deal_payload(payload, role, role_count=role_count)
    if not merge_bottom_for_banker:
        return cards
    resolved_banker_chair = banker if banker is not None else banker_from_deal_payload(payload)
    resolved_banker_robot = chair_seat_to_robot_role(resolved_banker_chair, role_count)
    if str(role) != str(resolved_banker_robot):
        return cards
    bottom = bottom_enums_from_deal_payload(payload)
    if not bottom:
        return cards
    return cards + bottom

def _normalize_rank_token(token: str) -> str:
    from app.business.card_rank_match import normalize_rank_token

    return normalize_rank_token(token)


def _rank_to_deck_ids(rank: str, deck_count: int = 1) -> list[int]:
    ids: list[int] = []
    for deck_idx in range(max(1, deck_count)):
        offset_add = deck_idx * MAKE_DEAL_DECK_SIZE
        if rank == "BL":
            ids.append(52 + offset_add)
            continue
        if rank == "RB":
            ids.append(53 + offset_add)
            continue
        rank_offset = MAKE_DEAL_RANK_OFFSET[rank]
        for suit in ("D", "C", "H", "S"):
            ids.append(MAKE_DEAL_SUIT_BASE[suit] + rank_offset + offset_add)
    return ids


def _deal_id_to_rank(card_id: int) -> str | None:
    """造牌 ID → 点数字符（含 BL/RB）。"""
    cid = card_id % MAKE_DEAL_DECK_SIZE if card_id >= MAKE_DEAL_DECK_SIZE else card_id
    if cid == 52:
        return "BL"
    if cid == 53:
        return "RB"
    for rank, offset in MAKE_DEAL_RANK_OFFSET.items():
        for base in MAKE_DEAL_SUIT_BASE.values():
            if base + offset == cid:
                return rank
    return None


def _count_ranks_in_deal_ids(ids: list[int]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for cid in ids:
        rank = _deal_id_to_rank(cid)
        if rank:
            counts[rank] = counts.get(rank, 0) + 1
    return counts


def make_deal_id_to_label(card_id: int) -> str:
    """造牌 ID → 可读牌面（含花色与副数）。"""
    deck_no = card_id // MAKE_DEAL_DECK_SIZE + 1 if card_id >= MAKE_DEAL_DECK_SIZE else 1
    cid = card_id % MAKE_DEAL_DECK_SIZE
    if cid == 52:
        base = "小王"
    elif cid == 53:
        base = "大王"
    else:
        rank_char = "?"
        suit_char = "?"
        for rank, offset in MAKE_DEAL_RANK_OFFSET.items():
            for suit, base_id in MAKE_DEAL_SUIT_BASE.items():
                if base_id + offset == cid:
                    rank_char = rank if rank != "X" else "10"
                    suit_char = SUIT_DISPLAY.get(suit, suit)
                    break
        base = f"{suit_char}{rank_char}"
    if deck_no > 1:
        return f"{base}[副{deck_no}]"
    return base


def library_cards_str_to_card_enums(cards_str: str) -> list[str]:
    """牌库 cards 字段 → Card_* 枚举列表（用于剧本续出，与发牌 ID 分配解耦）。"""
    if not cards_str or not str(cards_str).strip():
        return []

    tokens: list[str] = []
    for segment in str(cards_str).split("_"):
        tokens.extend(t.strip() for t in segment.split(",") if t.strip())

    rank_usage: dict[str, int] = {}
    color_cycle = ("R", "B")
    result: list[str] = []
    for token in tokens:
        rank = _normalize_rank_token(token)
        if rank == "BL":
            result.append("Card_BL")
            continue
        if rank == "RB":
            result.append("Card_RB")
            continue
        idx = rank_usage.get(rank, 0)
        color = color_cycle[idx % len(color_cycle)]
        rank_usage[rank] = idx + 1
        result.append(f"Card_{color}{rank}")
    return result


def combo_enums_for_library_item(combo_deal_ids: list[int], cards_str: str) -> list[str]:
    """优先用实际分配的造牌 ID，否则从牌库 cards 字符串推导 Card_*。"""
    if combo_deal_ids:
        return [make_deal_id_to_card_enum(int(i)) for i in combo_deal_ids]
    return library_cards_str_to_card_enums(cards_str)


def expand_required_enums_to_deal_ids(
    card_enums: Sequence[str],
    used: set[int],
    *,
    deck_count: int = 1,
) -> list[int]:
    """
    将场景必要牌 Card_* 列表展开为造牌 ID，保留同点数多张（如两个 Card_RQ → 两张 Q）。

    单枚举 Card_RQ / Card_BQ 仅映射一个花色；重复出现时会从该 rank 的牌池取不同 ID。
    """
    from app.core.automation_enums import card_enum_to_make_deal_id

    result: list[int] = []
    rank_usage: dict[str, int] = {}

    for raw in card_enums:
        key = str(raw or "").strip()
        if not key:
            continue
        try:
            primary = card_enum_to_make_deal_id(key, deck=1)
        except ValueError:
            continue

        rank = _deal_id_to_rank(primary)
        if not rank:
            result.append(primary)
            continue

        idx = rank_usage.get(rank, 0)
        pool = _rank_to_deck_ids(rank, deck_count)
        chosen: int | None = None
        occupied = used | set(result)
        if primary not in occupied:
            chosen = primary
        elif idx < len(pool):
            for cid in pool[idx:]:
                if cid not in occupied:
                    chosen = cid
                    break
        if chosen is None:
            for cid in pool:
                if cid not in occupied:
                    chosen = cid
                    break
        if chosen is None:
            limit = _expected_rank_limit(rank, deck_count)
            hint = "请检查 init_hands / play_sequence 是否同点数超限"
            if deck_count < 2:
                hint += "，或将 App 发牌配置改为 2 副牌"
            raise ValueError(
                f"必要牌 {key!r}（rank {rank}）在 {deck_count} 副牌下已无可用牌号；"
                f"同点数上限 {limit} 张，{hint}"
            )
        result.append(chosen)
        rank_usage[rank] = idx + 1

    return result


def _expected_rank_limit(rank: str, deck_count: int) -> int:
    if rank in ("BL", "RB"):
        return deck_count
    return 4 * deck_count


def _resolve_scenario_init_hands(scenario_json: dict[str, Any]) -> dict[str, Any]:
    backend = scenario_json.get("backend_payload") or {}
    init_hands = backend.get("init_hands")
    if isinstance(init_hands, dict):
        return init_hands
    table_hands = (scenario_json.get("table_state") or {}).get("hands")
    return table_hands if isinstance(table_hands, dict) else {}


def preflight_scenario_deal(
    scenario_json: dict[str, Any],
    *,
    deck_count: int = 1,
    role_count: int = 3,
) -> list[str]:
    """
    造牌前校验：按牌副数检查各点数是否超限，并模拟 init_hands 分配造牌 ID。
    """
    from app.utils.scenario_validate import validate_scenario_card_counts

    issues = validate_scenario_card_counts(
        scenario_json,
        deck_count=deck_count,
        role_count=role_count,
    )
    if issues:
        return issues

    init_hands = _resolve_scenario_init_hands(scenario_json)
    used: set[int] = set()
    rc = max(2, min(9, int(role_count)))
    for role in [str(i) for i in range(rc)]:
        required_enums = [
            str(c) for c in (init_hands.get(role) or init_hands.get(f"Chair{role}") or [])
        ]
        if not required_enums:
            continue
        try:
            required_ids = expand_required_enums_to_deal_ids(
                required_enums,
                used,
                deck_count=deck_count,
            )
        except ValueError as exc:
            issues.append(str(exc))
            break
        for cid in required_ids:
            if cid in used:
                issues.append(f"机器人 {role} 必要牌与其他角色造牌 ID 冲突: {cid}")
                return issues
        used.update(required_ids)
    return issues


def expand_library_cards_to_deal_ids(
    cards_str: str,
    used: set[int],
    *,
    existing_hand_ids: list[int] | None = None,
    deck_count: int = 1,
) -> list[int]:
    """
    将牌库 cards 字段（如 3,3 / 3,3,3_4 / L,B）展开为不重复的造牌 ID。

    existing_hand_ids：该角色 init_hands 等已有牌，可计入牌库组合需求（避免重复再要一张 4）。
    """
    if not cards_str or not str(cards_str).strip():
        return []

    tokens: list[str] = []
    for segment in str(cards_str).split("_"):
        tokens.extend(t.strip() for t in segment.split(",") if t.strip())

    result: list[int] = []
    rank_usage: dict[str, int] = {}
    existing_counts = _count_ranks_in_deal_ids(existing_hand_ids or [])

    def _rank_allocated_count(rank: str) -> int:
        n = existing_counts.get(rank, 0)
        for cid in result:
            if _deal_id_to_rank(cid) == rank:
                n += 1
        return n

    for token in tokens:
        rank = _normalize_rank_token(token)
        idx = rank_usage.get(rank, 0)
        if _rank_allocated_count(rank) > idx:
            rank_usage[rank] = idx + 1
            continue

        pool = _rank_to_deck_ids(rank, deck_count)
        if idx >= len(pool):
            raise ValueError(f"牌库组合 {cards_str!r} 在已用牌约束下无法展开（{rank} 已用尽）")
        chosen: int | None = None
        occupied = used | set(result) | set(existing_hand_ids or [])
        for cid in pool[idx:]:
            if cid not in occupied:
                chosen = cid
                break
        if chosen is None:
            for cid in pool:
                if cid not in occupied:
                    chosen = cid
                    break
        if chosen is None:
            raise ValueError(f"牌库组合 {cards_str!r} 无法分配牌号 {rank}")
        result.append(chosen)
        rank_usage[rank] = idx + 1

    return result


def protagonist_robot_id_from_scenario(scenario_json: dict[str, Any]) -> str:
    """场景主角机器人编号（与 robot_session_service._scene_role_id 同源字段）。"""
    ms = scenario_json.get("match_setup") or {}
    if not isinstance(ms, dict):
        ms = {}
    ms_ref = ms.get("config_ref") or ms.get("config") or {}
    if not isinstance(ms_ref, dict):
        ms_ref = {}
    return str(
        scenario_json.get("protagonist_robot_id")
        or scenario_json.get("test_robot_id")
        or ms_ref.get("protagonist_robot_id")
        or "0"
    )


def resolve_banker_for_scenario(
    scenario_json: dict[str, Any],
    banker: int | None = None,
) -> int:
    """
    造牌地主编号：优先场景 backend_payload.Banker，否则主角（拿底牌）。
    """
    backend = scenario_json.get("backend_payload") or {}
    raw = backend.get("Banker")
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    protagonist = protagonist_robot_id_from_scenario(scenario_json)
    if protagonist.isdigit():
        return int(protagonist)
    return int(banker if banker is not None else 1)


def infer_card_type_for_role(scenario_json: dict[str, Any], role: str) -> tuple[str, int]:
    """从 play_sequence / robot_script / card_type_plan 推断角色主牌型。"""
    return _infer_card_type_for_role(scenario_json, role)


def pick_library_item_for_script(
    card_type: str,
    minor_size: int,
    *,
    skip_item_ids: set[int] | None = None,
) -> dict[str, Any] | None:
    """
    剧本续出专用：不受「已出牌库条目」限制，从牌型库选一条可解析的组合。

    组牌阶段若条目均已标记为已出，fill_meta 中可能没有牌权角色的 picked_item；
    预览完整剧本时仍需要展示续出步骤。
    """
    skip_item_ids = skip_item_ids or set()
    for item in card_type_service.list_items_by_type(card_type, minor_size=minor_size):
        iid = int(item.get("id", -1))
        if iid in skip_item_ids:
            continue
        cards_str = str(item.get("cards") or "")
        if not cards_str.strip():
            continue
        try:
            combo_enums = combo_enums_for_library_item([], cards_str)
        except ValueError:
            continue
        if combo_enums:
            return {
                "item_id": iid,
                "cards": cards_str,
                "card_type": card_type,
                "minor_size": minor_size,
                "combo_deal_ids": [],
                "combo_enums": combo_enums,
            }
    return None


def pick_next_library_throw_from_hand(
    hand: list[str],
    card_type: str,
    minor_size: int,
    played_item_ids: set[tuple[str, int]],
    *,
    exclude_item_ids: set[int] | None = None,
    prefer_unplayed: bool = True,
) -> dict[str, Any] | None:
    """从指定牌型库中选取一手可从当前手牌打出的组合，优先未出过的条目。"""
    exclude = exclude_item_ids or set()
    items = card_type_service.list_items_by_type(card_type, minor_size=minor_size)

    def scan(*, only_unplayed: bool) -> dict[str, Any] | None:
        for item in items:
            iid = int(item.get("id", -1))
            ct = str(item.get("type") or card_type)
            ms = int(item.get("minor_size") or minor_size)
            if iid in exclude:
                continue
            if only_unplayed and (ct, iid) in played_item_ids:
                continue
            cards_str = str(item.get("cards") or "")
            throw_cards = assign_library_combo_from_hand(hand, cards_str)
            if not throw_cards:
                continue
            return {
                "item_id": iid,
                "cards": cards_str,
                "card_type": ct,
                "minor_size": ms,
                "throw_cards": throw_cards,
            }
        return None

    if prefer_unplayed:
        hit = scan(only_unplayed=True)
        if hit:
            return hit
    return scan(only_unplayed=False)


def pick_next_library_throw_any_type(
    hand: list[str],
    played_item_ids: set[tuple[str, int]],
    *,
    prefer_type: str = "single",
    prefer_minor_size: int = 0,
    exclude_item_ids: set[int] | None = None,
    prefer_unplayed: bool = True,
) -> dict[str, Any] | None:
    """跨牌型搜索：优先角色主牌型，再按组合规模从大到小尝试未出过的牌库条目。"""
    exclude = exclude_item_ids or set()
    type_order = [prefer_type] + [m["type"] for m in CARD_TYPE_META if m["type"] != prefer_type]

    def scan(*, only_unplayed: bool) -> dict[str, Any] | None:
        for ct in type_order:
            ms_filter = prefer_minor_size if ct == prefer_type else None
            items = card_type_service.list_items_by_type(ct, minor_size=ms_filter)
            for item in items:
                iid = int(item.get("id", -1))
                ct_key = str(item.get("type") or ct)
                ms = int(item.get("minor_size") or 0)
                if iid in exclude:
                    continue
                if only_unplayed and (ct_key, iid) in played_item_ids:
                    continue
                cards_str = str(item.get("cards") or "")
                throw_cards = assign_library_combo_from_hand(hand, cards_str)
                if not throw_cards:
                    continue
                return {
                    "item_id": iid,
                    "cards": cards_str,
                    "card_type": ct_key,
                    "minor_size": ms,
                    "throw_cards": throw_cards,
                }
        return None

    if prefer_unplayed:
        hit = scan(only_unplayed=True)
        if hit:
            return hit
    return scan(only_unplayed=False)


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


def _fill_to_size(hand: list[int], size: int, used: set[int], full_deck_ids: list[int]) -> list[int]:
    out = list(dict.fromkeys(hand))
    for cid in full_deck_ids:
        if len(out) >= size:
            break
        if cid not in used and cid not in out:
            out.append(cid)
    if len(out) < size:
        raise ValueError(f"牌池不足，无法补满 {size} 张（当前 {len(out)} 张）")
    return out[:size]


def _rebuild_total(all_ids: list[int], total_expected: int) -> str:
    if len(set(all_ids)) != total_expected:
        raise ValueError(f"整副牌须为 {total_expected} 张不重复，当前 {len(set(all_ids))} 张")
    if total_expected == 54:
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
    return "|".join(str(i) for i in sorted(set(all_ids)))


def build_full_deal_from_scenario(
    scenario_json: dict[str, Any],
    *,
    app_id: str,
    played_item_ids: set[tuple[str, int]],
    razz_value: int = 12,
    banker: int = 1,
    room_id: int = 14492,
    deck_config: dict[str, Any] | AppDeckConfig | None = None,
    role_count: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    从场景必要牌 + 牌库未出过牌型，为各角色补满手牌并生成造牌 payload。

    :param played_item_ids: 已出过的 (card_type, item_id) 集合
    :return: (payload, meta) meta 含各角色选用的牌库条目
    """
    params = resolve_deal_params(deck_config=deck_config, role_count=role_count)

    deal_issues = preflight_scenario_deal(
        scenario_json,
        deck_count=params.deck_count,
        role_count=params.role_count,
    )
    if deal_issues:
        raise ValueError("场景牌局无法组牌: " + "; ".join(deal_issues))

    backend = scenario_json.get("backend_payload") or {}
    init_hands = backend.get("init_hands") or (scenario_json.get("table_state") or {}).get("hands") or {}
    if not isinstance(init_hands, dict):
        init_hands = {}

    used_ids: set[int] = set()
    chair_pipes: dict[str, str] = {}
    fill_meta: dict[str, Any] = {
        "roles": {},
        "picked_items": [],
        "deck_config": params.deck_config.model_dump(),
        "role_count": params.role_count,
    }

    role_required: dict[str, tuple[list[str], list[int]]] = {}
    for role in params.role_keys:
        required_enums = [str(c) for c in (init_hands.get(role) or init_hands.get(f"Chair{role}") or [])]
        required_ids = (
            expand_required_enums_to_deal_ids(
                required_enums,
                used_ids,
                deck_count=params.deck_count,
            )
            if required_enums
            else []
        )
        for cid in required_ids:
            if cid in used_ids:
                raise ValueError(f"机器人 {role} 必要牌与其他角色重复: {cid}")
        used_ids.update(required_ids)
        role_required[role] = (required_enums, required_ids)

    for role in params.role_keys:
        required_enums, required_ids = role_required[role]

        card_type, minor_size = _infer_card_type_for_role(scenario_json, role)
        library_item, combo_ids = _pick_expandable_library_item(
            card_type,
            minor_size,
            played_item_ids,
            used_ids,
            required_ids,
            skip_ids={x["item_id"] for x in fill_meta["picked_items"] if x.get("item_id") is not None},
            deck_count=params.deck_count,
        )
        if library_item:
            for cid in combo_ids:
                if cid in used_ids:
                    raise ValueError(f"牌库条目 id={library_item.get('id')} 与已分配牌冲突")
            fill_meta["picked_items"].append(
                {
                    "role": role,
                    "card_type": card_type,
                    "minor_size": minor_size,
                    "item_id": library_item.get("id"),
                    "cards": library_item.get("cards"),
                    "combo_deal_ids": combo_ids,
                    "combo_enums": combo_enums_for_library_item(combo_ids, str(library_item.get("cards") or "")),
                }
            )

        hand_ids = list(required_ids)
        for c in combo_ids:
            if c not in hand_ids:
                hand_ids.append(c)
        hand_ids = _fill_to_size(hand_ids, params.hand_size, used_ids, params.full_deck_ids)
        used_ids.update(hand_ids)
        chair_seat = robot_role_to_chair_seat(role, params.role_count)
        chair_pipes[f"Chair{chair_seat}"] = "|".join(str(i) for i in hand_ids)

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
        bottom_ids = expand_required_enums_to_deal_ids(
            [str(c) for c in bottom_enums if str(c or "").strip()],
            used_ids,
            deck_count=params.deck_count,
        )
    elif params.bottom_size > 0:
        bottom_item, bottom_combo = _pick_expandable_library_item(
            "single",
            0,
            played_item_ids,
            used_ids,
            bottom_ids,
            skip_ids={x["item_id"] for x in fill_meta["picked_items"] if x.get("item_id") is not None},
            deck_count=params.deck_count,
        )
        if bottom_item:
            bottom_ids = list(dict.fromkeys(bottom_ids + bottom_combo))
            fill_meta["picked_items"].append(
                {
                    "role": "bottom",
                    "card_type": "single",
                    "minor_size": 0,
                    "item_id": bottom_item.get("id"),
                    "cards": bottom_item.get("cards"),
                    "combo_deal_ids": bottom_combo,
                    "combo_enums": combo_enums_for_library_item(
                        bottom_combo, str(bottom_item.get("cards") or "")
                    ),
                }
            )

    if params.bottom_size > 0:
        bottom_ids = _fill_to_size(bottom_ids, params.bottom_size, used_ids, params.full_deck_ids)
        used_ids.update(bottom_ids)

    all_ids: list[int] = []
    for role in params.role_keys:
        chair_seat = robot_role_to_chair_seat(role, params.role_count)
        all_ids.extend(int(x) for x in chair_pipes[f"Chair{chair_seat}"].split("|") if x)
    all_ids.extend(bottom_ids)

    dealt_set = set(all_ids)
    for cid in params.full_deck_ids:
        if cid not in dealt_set:
            all_ids.append(cid)
            dealt_set.add(cid)

    banker_robot = resolve_banker_for_scenario(scenario_json, banker)
    banker_chair = robot_role_to_chair_seat(banker_robot, params.role_count)

    payload: dict[str, Any] = {
        **chair_pipes,
        "Bottom": "|".join(str(i) for i in bottom_ids),
        "Total": _rebuild_total(all_ids, params.total_cards),
        "RazzValue": backend.get("RazzValue", razz_value),
        "Banker": banker_chair,
        "roomId": room_id,
    }

    return payload, fill_meta


def _pick_expandable_library_item(
    card_type: str,
    minor_size: int,
    played: set[tuple[str, int]],
    used: set[int],
    existing_hand_ids: list[int],
    skip_ids: set[int] | None = None,
    *,
    deck_count: int = 1,
) -> tuple[dict[str, Any] | None, list[int]]:
    """选取首个可展开且不与 used 冲突的未出牌库条目；冲突时尝试下一条。"""
    items = card_type_service.list_items_by_type(card_type, minor_size=minor_size)
    skip_ids = skip_ids or set()
    for item in items:
        iid = int(item.get("id", -1))
        if (card_type, iid) in played:
            continue
        if iid in skip_ids:
            continue
        try:
            combo_ids = expand_library_cards_to_deal_ids(
                item.get("cards", ""),
                used,
                existing_hand_ids=existing_hand_ids,
                deck_count=deck_count,
            )
        except ValueError:
            continue
        return item, combo_ids
    return None, []
