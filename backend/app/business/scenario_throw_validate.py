"""校验剧本 Throw 步骤是否可由发牌后的手牌逐轮执行。"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.business.card_rank_match import assign_combo_enums_from_hand


def _throw_command(step: dict[str, Any]) -> str:
    return str(step.get("action") or step.get("command") or "")


def _is_throw(step: dict[str, Any]) -> bool:
    return _throw_command(step) in ("Btn_Throw", "Throw")


def validate_throw_steps_against_init_hands(
    full_play_sequence: list[dict[str, Any]],
    init_hands: dict[str, list[str]],
) -> list[str]:
    """
    按全局出牌顺序模拟扣牌，检查各 Throw 是否可执行。

    与「逐步对比初始 17 张手牌」不同，后续步骤用的是出牌后的剩余手牌。
    """
    if not full_play_sequence:
        return []

    hands: dict[str, list[str]] = {}
    for key, cards in (init_hands or {}).items():
        role = str(key).strip()
        if not role:
            continue
        hands[role] = [str(c) for c in (cards or []) if str(c or "").strip()]

    errors: list[str] = []
    for step in sorted(full_play_sequence, key=lambda x: int(x.get("step") or 0)):
        if not isinstance(step, dict) or not _is_throw(step):
            continue
        step_no = int(step.get("step") or 0)
        actor = str(step.get("actor") or "")
        cards = [str(c) for c in (step.get("cards") or []) if str(c or "").strip()]
        if not step_no or not actor or not cards:
            continue

        pool = list(hands.get(actor) or [])
        picked = assign_combo_enums_from_hand(pool, cards)
        if picked is None:
            purpose = str(step.get("purpose") or step.get("note") or "").strip()
            hint = f"（{purpose}）" if purpose else ""
            errors.append(
                f"step {step_no}：角色 {actor} 剩余手牌无法凑出出牌 "
                f"{cards}{hint}"
            )
            continue

        remaining = deepcopy(pool)
        for card in picked:
            remaining.remove(card)
        hands[actor] = remaining

    return errors


def validate_deal_payload_against_play_script(
    scenario_json: dict[str, Any],
    payload: dict[str, Any],
    fill_meta: dict[str, Any],
    *,
    role_count: int = 3,
) -> list[str]:
    """
    用造牌 payload 还原各角色初始手牌，模拟全局出牌序列，校验总量是否自洽。

    可检出「前面已出完某点数、后续步骤仍要求再出」类剧本错误。
    """
    from app.business.card_library_deal import hand_enums_from_deal_payload
    from app.business.scenario_play_script import build_full_play_script

    rc = int(role_count or fill_meta.get("role_count") or 3)
    script = build_full_play_script(
        scenario_json,
        fill_meta,
        payload,
        role_count=rc,
    )
    full_seq = script.get("full_play_sequence") or []
    if not full_seq:
        return []

    hands: dict[str, list[str]] = {}
    role_keys = fill_meta.get("roles") or {}
    keys = list(role_keys.keys()) if isinstance(role_keys, dict) and role_keys else ["0", "1", "2"]
    for role in keys:
        role_key = str(role).strip()
        if not role_key:
            continue
        hands[role_key] = hand_enums_from_deal_payload(payload, role_key, role_count=rc)

    return validate_throw_steps_against_init_hands(full_seq, hands)


def _fallback_throw_from_hand(hand: list[str]) -> list[str]:
    """无法按步骤牌型出牌时，兜底打剩余手牌中点数最小的一张。"""
    if not hand:
        return []
    from app.business.card_rank_match import sort_card_enums

    return [sort_card_enums(list(hand))[0]]


def reconcile_play_sequence_with_hands(
    full_play_sequence: list[dict[str, Any]],
    init_hands: dict[str, list[str]],
) -> list[dict[str, Any]]:
    """
    按发牌手牌模拟全局出牌，修正步骤中的 Card_* 枚举并兜底不可出的 Throw。

    场景 play_sequence 中的牌面可能与实际发牌花色不同；续出步骤也可能与剩余手牌
    不完全一致。此处统一按点数从手牌取牌并写回步骤，避免组场景时报错或总量对不上。
    """
    if not full_play_sequence:
        return []

    hands: dict[str, list[str]] = {}
    for key, cards in (init_hands or {}).items():
        role = str(key).strip()
        if not role:
            continue
        hands[role] = [str(c) for c in (cards or []) if str(c or "").strip()]

    reconciled: list[dict[str, Any]] = []
    for step in sorted(full_play_sequence, key=lambda x: int(x.get("step") or 0)):
        if not isinstance(step, dict):
            continue
        row = deepcopy(step)
        if not _is_throw(row):
            reconciled.append(row)
            continue

        actor = str(row.get("actor") or "")
        requested = [str(c) for c in (row.get("cards") or []) if str(c or "").strip()]
        if not actor:
            reconciled.append(row)
            continue

        pool = list(hands.get(actor) or [])
        if not requested:
            reconciled.append(row)
            continue

        picked = assign_combo_enums_from_hand(pool, requested)
        if not picked and pool:
            picked = _fallback_throw_from_hand(pool)
            row["reconciled"] = True
            row["reconcile_note"] = "原步骤牌型无法从剩余手牌组成，已兜底为首张可出牌"
        elif picked and picked != requested:
            row["reconciled"] = True

        if not picked:
            continue

        row["cards"] = list(picked)
        remaining = list(pool)
        for card in picked:
            remaining.remove(card)
        hands[actor] = remaining
        reconciled.append(row)

    return reconciled


def assert_deal_matches_play_script(
    scenario_json: dict[str, Any],
    payload: dict[str, Any],
    fill_meta: dict[str, Any],
    *,
    role_count: int = 3,
) -> None:
    """已废弃：组场景时改为 reconcile，不再抛错。"""
    _ = (scenario_json, payload, fill_meta, role_count)
