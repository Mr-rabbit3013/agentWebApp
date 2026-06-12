"""牌面 rank token 解析与 multiset 比对（无 card_type_service 依赖）。"""

from __future__ import annotations

from app.core.automation_enums import MAKE_DEAL_RANK_OFFSET

RANK_TOKEN_ALIASES: dict[str, str] = {
    "10": "X",
    "L": "BL",
    "BL": "BL",
    "小王": "BL",
    "B": "RB",
    "RB": "RB",
    "大王": "RB",
}


def normalize_rank_token(token: str) -> str:
    t = (token or "").strip().upper()
    if t in RANK_TOKEN_ALIASES:
        return RANK_TOKEN_ALIASES[t]
    if t in MAKE_DEAL_RANK_OFFSET:
        return t
    raise ValueError(f"无法识别的牌面 token: {token!r}")


def card_enum_to_rank_token(card_enum: str) -> str:
    """Card_* 枚举 → 牌库 rank token（忽略花色，仅比点数）。"""
    c = (card_enum or "").strip()
    if c == "Card_BL":
        return "BL"
    if c == "Card_RB":
        return "RB"
    if c.startswith("Card_R") or c.startswith("Card_B"):
        return c[6:]
    if c.startswith("Card_"):
        return c[5:]
    return c


def library_cards_str_to_rank_tokens(cards_str: str) -> list[str]:
    """牌库 cards 字段 → 排序后的 rank token 列表。"""
    if not cards_str or not str(cards_str).strip():
        return []
    tokens: list[str] = []
    for segment in str(cards_str).split("_"):
        tokens.extend(t.strip() for t in segment.split(",") if t.strip())
    ranks = [normalize_rank_token(token) for token in tokens]
    return sorted(ranks)


def card_enums_to_rank_tokens(cards: list[str]) -> list[str]:
    """Card_* 列表 → 排序后的 rank token 列表。"""
    return sorted(card_enum_to_rank_token(c) for c in cards if c)


def library_cards_str_to_rank_multiset(cards_str: str) -> list[str]:
    """牌库 cards 字段 → rank 列表（保留重复，用于组牌匹配）。"""
    if not cards_str or not str(cards_str).strip():
        return []
    tokens: list[str] = []
    for segment in str(cards_str).split("_"):
        tokens.extend(t.strip() for t in segment.split(",") if t.strip())
    return [normalize_rank_token(token) for token in tokens]


def assign_library_combo_from_hand(hand: list[str], cards_str: str) -> list[str] | None:
    """按 rank  multiset 从手牌中取出对应牌库组合；无法组成则返回 None。"""
    needed = library_cards_str_to_rank_multiset(cards_str)
    if not needed:
        return None
    pool = list(hand)
    selected: list[str] = []
    for rank in needed:
        idx = next((i for i, c in enumerate(pool) if card_enum_to_rank_token(c) == rank), None)
        if idx is None:
            return None
        selected.append(pool.pop(idx))
    return selected


def assign_combo_enums_from_hand(hand: list[str], combo_enums: list[str]) -> list[str] | None:
    """按 combo_enums 的 rank 顺序从手牌取牌。"""
    if not combo_enums:
        return None
    needed = [card_enum_to_rank_token(c) for c in combo_enums]
    pool = list(hand)
    selected: list[str] = []
    for rank in needed:
        idx = next((i for i, c in enumerate(pool) if card_enum_to_rank_token(c) == rank), None)
        if idx is None:
            return None
        selected.append(pool.pop(idx))
    return selected


# 斗地主从小到大：3 … 2、小王、大王
RANK_ORDER = ["3", "4", "5", "6", "7", "8", "9", "X", "J", "Q", "K", "A", "2", "BL", "RB"]


def _rank_sort_index(rank: str) -> int:
    try:
        return RANK_ORDER.index(rank)
    except ValueError:
        return len(RANK_ORDER)


def sort_card_enums(cards: list[str]) -> list[str]:
    """Card_* 按牌面从小到大排序（同点数红牌先于黑牌）。"""
    return sorted(
        cards,
        key=lambda c: (_rank_sort_index(card_enum_to_rank_token(c)), c),
    )
