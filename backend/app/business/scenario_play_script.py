"""场景 play_sequence + 主角（地主）按牌库牌型策略打完手牌 → 完整 Mock 剧本。"""



from __future__ import annotations



import copy

from typing import Any



from app.business.card_library_deal import (

    combo_enums_for_library_item,

    hand_enums_from_deal_payload,

    infer_card_type_for_role,

    pick_library_item_for_script,

    pick_next_library_throw_any_type,

    pick_next_library_throw_from_hand,

    protagonist_robot_id_from_scenario,

)

from app.business.card_rank_match import assign_combo_enums_from_hand, assign_library_combo_from_hand


RANK_ORDER = ["3", "4", "5", "6", "7", "8", "9", "X", "J", "Q", "K", "A", "2", "BL", "RB"]





def resolve_lead_actor_after_play_sequence(

    play_sequence: list[dict[str, Any]],

    *,

    role_count: int = 3,

) -> str:

    """

    场景步骤结束后持牌权（下一轮领出）的机器人编号。



    规则：取最后一步成功出牌（Btn_Throw 且 cards 非空）的 actor；

    若其后仅有 Pass/NoAfford，则该 actor 保留牌权。

    """

    if not play_sequence:

        return "0"



    last_throw_actor: str | None = None

    for step in play_sequence:

        if not isinstance(step, dict):

            continue

        action = str(step.get("action") or "")

        cards = step.get("cards") or []

        if action == "Btn_Throw" and isinstance(cards, list) and cards:

            last_throw_actor = str(step.get("actor", ""))



    if last_throw_actor is not None and last_throw_actor.isdigit():

        return last_throw_actor



    last_actor = str(play_sequence[-1].get("actor", "0"))

    return last_actor if last_actor.isdigit() else "0"


def resolve_extension_lead_actor(
    scenario_json: dict[str, Any],
    play_sequence: list[dict[str, Any]] | None = None,
    *,
    role_count: int = 3,
) -> str:
    """
    续出牌阶段主角：play_sequence 中最后一个成功出牌（Btn_Throw 且 cards 非空）的 actor。

    该角色打完剩余手牌；与 protagonist_robot_id（先领出/地主）可不同。
    若无有效出牌，回退 protagonist_robot_id。
    """
    last = resolve_lead_actor_after_play_sequence(play_sequence or [], role_count=role_count)
    if last.isdigit():
        return last
    fallback = protagonist_robot_id_from_scenario(scenario_json)
    return fallback if fallback.isdigit() else "0"


def build_play_script_end(
    *,
    full_play_sequence: list[dict[str, Any]],
    scenario_steps: list[dict[str, Any]],
    extension_lead_actor: str,
    extension_steps: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """完整剧本结束态：片段最后出牌者与续出主角、完整序列末步出牌者。"""
    from app.business.scenario_normalize import last_throw_actor

    scenario_last = last_throw_actor(scenario_steps) or extension_lead_actor
    full_last = last_throw_actor(full_play_sequence) or scenario_last
    last_step_no = 0
    last_card_type = ""
    for step in full_play_sequence:
        if not isinstance(step, dict):
            continue
        cards = step.get("cards") or []
        if step.get("action") == "Btn_Throw" and isinstance(cards, list) and cards:
            last_step_no = int(step.get("step") or 0)
            last_card_type = str(step.get("card_type") or "")

    ext = extension_steps or []
    note = f"片段最后出牌 {scenario_last} 号，续出主角 {extension_lead_actor} 号"
    if ext:
        note += f"；完整剧本末步 {full_last} 号（第 {last_step_no} 步）"

    return {
        "extension_lead_actor": extension_lead_actor,
        "scenario_last_throw_actor": scenario_last,
        "last_throw_actor": full_last,
        "last_throw_step": last_step_no,
        "last_throw_card_type": last_card_type,
        "has_extension": bool(ext),
        "note": note,
    }


def _roles_in_pass_order(lead_actor: str, role_count: int) -> list[str]:

    """领出者之后按轮转顺序的其他角色（不含领出者）。"""

    lead = int(lead_actor)

    return [str((lead + i) % role_count) for i in range(1, role_count)]





def _response_action_after_lead_throw(
    scenario_steps: list[dict[str, Any]],
    lead_actor: str,
    role: str,
) -> str:
    """片段中某角色紧随 lead 领出后的响应动作（Pass/NoAfford），缺省 Pass。"""
    lead = str(lead_actor)
    target = str(role)
    for idx, step in enumerate(scenario_steps):
        if not isinstance(step, dict) or str(step.get("actor")) != target or idx == 0:
            continue
        prev = scenario_steps[idx - 1]
        if not isinstance(prev, dict) or str(prev.get("actor")) != lead:
            continue
        if str(prev.get("action") or "") != "Btn_Throw":
            continue
        cards = prev.get("cards") or []
        if not (isinstance(cards, list) and cards):
            continue
        action = str(step.get("action") or "")
        if action in ("Btn_Pass", "Btn_NoAfford"):
            return action
    return "Btn_Pass"





def _find_picked_item_for_role(fill_meta: dict[str, Any], role: str) -> dict[str, Any] | None:

    for item in fill_meta.get("picked_items") or []:

        if not isinstance(item, dict):

            continue

        if str(item.get("role")) == str(role) and str(item.get("role")) != "bottom":

            return item

    return None





def _resolve_combo_enums(picked_item: dict[str, Any]) -> list[str]:

    combo_enums = list(picked_item.get("combo_enums") or [])

    if combo_enums:

        return combo_enums

    combo_ids = picked_item.get("combo_deal_ids") or []

    cards_str = str(picked_item.get("cards") or "")

    if combo_ids or cards_str:

        return combo_enums_for_library_item(list(combo_ids), cards_str)

    return []





def _resolve_lead_library_item(

    fill_meta: dict[str, Any],

    lead_actor: str,

    scenario_json: dict[str, Any],

) -> tuple[dict[str, Any] | None, str]:

    """

    解析主角（地主）的牌库续出条目。



    优先用组牌阶段的 picked_items；若无（常见于该 App 牌库条目均已标记已出），

    则从牌型库直接选取，保证剧本预览仍可生成续出步骤。

    """

    picked = _find_picked_item_for_role(fill_meta, lead_actor)

    if picked and _resolve_combo_enums(picked):

        return picked, "fill_meta"



    card_type, minor_size = infer_card_type_for_role(scenario_json, lead_actor)

    skip_ids = {

        int(x["item_id"])

        for x in fill_meta.get("picked_items") or []

        if x.get("item_id") is not None and str(x.get("role")) != str(lead_actor)

    }

    fallback = pick_library_item_for_script(

        card_type,

        minor_size,

        skip_item_ids=skip_ids,

    )

    if fallback:

        merged = {

            **fallback,

            "role": str(lead_actor),

            "source": "library_catalog",

        }

        if picked:

            merged["item_id"] = picked.get("item_id") or fallback.get("item_id")

            merged["cards"] = picked.get("cards") or fallback.get("cards")

        return merged, "library_catalog"



    if picked:

        return picked, "fill_meta_empty_combo"



    roles_meta = fill_meta.get("roles") or {}

    role_info = roles_meta.get(str(lead_actor)) or {}

    ct = str(role_info.get("card_type") or card_type)

    ms = int(role_info.get("minor_size") if role_info.get("minor_size") is not None else minor_size)

    fallback2 = pick_library_item_for_script(ct, ms, skip_item_ids=skip_ids)

    if fallback2:

        return {**fallback2, "role": str(lead_actor), "source": "library_catalog"}, "library_catalog"



    return None, "no_library_item"





def _hand_enums_from_payload(payload: dict[str, Any], role: str) -> list[str]:

    return hand_enums_from_deal_payload(payload, role)





def _cards_played_by_actor(steps: list[dict[str, Any]], actor: str) -> list[str]:

    played: list[str] = []

    for step in steps:

        if str(step.get("actor")) != str(actor):

            continue

        if str(step.get("action")) != "Btn_Throw":

            continue

        for card in step.get("cards") or []:

            if card:

                played.append(str(card))

    return played





def _remove_cards(hand: list[str], cards: list[str]) -> list[str]:
    """从手牌扣牌；场景步骤牌面枚举可能与发牌花色不一致，按点数匹配。"""
    if not cards:
        return list(hand)
    picked = assign_combo_enums_from_hand(list(hand), cards)
    if picked:
        remaining = list(hand)
        for card in picked:
            remaining.remove(card)
        return remaining
    remaining = list(hand)
    for card in cards:
        if card in remaining:
            remaining.remove(card)
    return remaining





def _card_rank(card_enum: str) -> str:

    if card_enum == "Card_BL":

        return "BL"

    if card_enum == "Card_RB":

        return "RB"

    if card_enum.startswith("Card_R"):

        return card_enum[6:]

    if card_enum.startswith("Card_B"):

        return card_enum[6:]

    return card_enum





def _rank_sort_key(rank: str) -> int:

    try:

        return RANK_ORDER.index(rank)

    except ValueError:

        return len(RANK_ORDER)





def _sort_cards(cards: list[str]) -> list[str]:

    return sorted(cards, key=lambda c: (_rank_sort_key(_card_rank(c)), c))





def _group_by_rank(cards: list[str]) -> dict[str, list[str]]:

    groups: dict[str, list[str]] = {}

    for card in _sort_cards(cards):

        rank = _card_rank(card)

        groups.setdefault(rank, []).append(card)

    return groups





def _pick_next_throw_by_card_type(

    hand: list[str],

    card_type: str,

    minor_size: int,

) -> tuple[list[str], str, int] | None:

    """按牌库牌型策略从剩余手牌中选取下一手出牌。"""

    if not hand:

        return None



    sorted_hand = _sort_cards(hand)

    groups = _group_by_rank(sorted_hand)



    if card_type == "rocket":

        jokers = [c for c in sorted_hand if c in ("Card_BL", "Card_RB")]

        if len(jokers) >= 2:

            return jokers[:2], "rocket", 0

        return [sorted_hand[0]], "single", 0



    if card_type == "couple":

        for rank in sorted(groups, key=_rank_sort_key):

            if len(groups[rank]) >= 2:

                return groups[rank][:2], "couple", 0

        return [sorted_hand[0]], "single", 0



    if card_type == "triple":

        for rank in sorted(groups, key=_rank_sort_key):

            if len(groups[rank]) >= 3:

                return groups[rank][:3], "triple", minor_size

        return [sorted_hand[0]], "single", 0



    if card_type == "bomb":

        for rank in sorted(groups, key=_rank_sort_key):

            if len(groups[rank]) >= 4:

                return groups[rank][:4], "bomb", 0

        return [sorted_hand[0]], "single", 0



    if card_type == "single_series":

        numeric_ranks = [r for r in groups if r not in ("2", "BL", "RB")]

        numeric_ranks.sort(key=_rank_sort_key)

        best_run: list[str] = []

        run: list[str] = []

        prev_idx: int | None = None

        for rank in numeric_ranks:

            idx = _rank_sort_key(rank)

            if prev_idx is not None and idx == prev_idx + 1:

                run.append(groups[rank][0])

            else:

                run = [groups[rank][0]]

            prev_idx = idx

            if len(run) >= 5 and len(run) > len(best_run):

                best_run = list(run)

        if best_run:

            return best_run, "single_series", 0

        return [sorted_hand[0]], "single", 0



    if card_type == "couple_series":

        pair_ranks = [r for r, cs in groups.items() if len(cs) >= 2 and r not in ("2", "BL", "RB")]

        pair_ranks.sort(key=_rank_sort_key)

        best_run: list[str] = []

        run: list[str] = []

        prev_idx: int | None = None

        for rank in pair_ranks:

            idx = _rank_sort_key(rank)

            if prev_idx is not None and idx == prev_idx + 1:

                run.extend(groups[rank][:2])

            else:

                run = groups[rank][:2]

            prev_idx = idx

            if len(run) >= 6 and len(run) > len(best_run):

                best_run = list(run)

        if best_run:

            return best_run, "couple_series", 0

        return _pick_next_throw_by_card_type(sorted_hand, "couple", 0)  # type: ignore[misc]



    # single / four / triple_series / 未知：默认单张逐出

    return [sorted_hand[0]], "single", 0





def _plan_lead_actor_plays(

    remaining_hand: list[str],

    *,

    card_type: str,

    minor_size: int,

    library_combo: list[str],

    picked_item: dict[str, Any] | None = None,

    played_item_ids: set[tuple[str, int]] | None = None,

) -> list[tuple[list[str], str, int, str]]:

    """

    规划主角（地主）从当前手牌打完的所有出牌（不含 Pass）。



    每一手均从牌型库中选取可组成的组合出牌，优先未出过的牌库条目；

    首出优先打组牌阶段选中的牌库组合。

    """

    played = played_item_ids or set()

    hand = list(remaining_hand)

    plays: list[tuple[list[str], str, int, str]] = []

    used_item_ids: set[int] = set()



    def append_play(throw_cards: list[str], ct: str, ms: int, label: str, item_id: int | None) -> None:

        plays.append((throw_cards, ct, ms, label))

        hand[:] = _remove_cards(hand, throw_cards)

        if item_id is not None:

            used_item_ids.add(int(item_id))



    if picked_item:

        cards_label = str(picked_item.get("cards") or "")

        ct0 = str(picked_item.get("card_type") or card_type)

        ms0 = int(picked_item.get("minor_size") if picked_item.get("minor_size") is not None else minor_size)

        iid_raw = picked_item.get("item_id")

        iid0 = int(iid_raw) if iid_raw is not None else None

        combo = _resolve_combo_enums(picked_item)

        throw0 = assign_combo_enums_from_hand(hand, combo) if combo else None

        if not throw0 and cards_label:

            throw0 = assign_library_combo_from_hand(hand, cards_label)

        if throw0:

            append_play(throw0, ct0, ms0, cards_label or ct0, iid0)

    elif library_combo:

        lib_in_hand = [c for c in library_combo if c in hand]

        if len(lib_in_hand) == len(library_combo):

            append_play(lib_in_hand, card_type, minor_size, str(card_type), None)



    while hand:

        pick = pick_next_library_throw_from_hand(

            hand,

            card_type,

            minor_size,

            played,

            exclude_item_ids=used_item_ids,

            prefer_unplayed=True,

        )

        if not pick:

            pick = pick_next_library_throw_any_type(

                hand,

                played,

                prefer_type=card_type,

                prefer_minor_size=minor_size,

                exclude_item_ids=used_item_ids,

                prefer_unplayed=True,

            )

        if not pick:

            nxt = _pick_next_throw_by_card_type(hand, card_type, minor_size)

            if not nxt:

                break

            cards, ct, ms = nxt

            append_play(cards, ct, ms, ct, None)

            continue

        append_play(

            pick["throw_cards"],

            str(pick["card_type"]),

            int(pick["minor_size"] or 0),

            str(pick.get("cards") or pick["card_type"]),

            int(pick["item_id"]),

        )



    return plays





def build_library_followup_steps(

    *,

    lead_actor: str,

    picked_item: dict[str, Any],

    start_step: int,

    role_count: int = 3,

    payload: dict[str, Any] | None = None,

    scenario_steps: list[dict[str, Any]] | None = None,

    played_item_ids: set[tuple[str, int]] | None = None,

) -> list[dict[str, Any]]:

    """

    片段最后出牌者按牌库牌型持续领出；其余角色依其在片段中对应该领出者的 Pass/NoAfford 响应。

    手牌来源：组牌 payload 中该角色 Chair* 分配 − 场景 steps 中已打出的牌。

    """

    card_type = str(picked_item.get("card_type") or "single")

    minor_size = int(picked_item.get("minor_size") or 0)

    cards_label = str(picked_item.get("cards") or "")

    library_combo = _resolve_combo_enums(picked_item)



    remaining: list[str] = []

    if payload:

        full_hand = _hand_enums_from_payload(payload, lead_actor)

        played = _cards_played_by_actor(scenario_steps or [], lead_actor)

        remaining = _remove_cards(full_hand, played)



    if not remaining and library_combo:

        remaining = list(library_combo)



    if not remaining:

        return []



    planned = _plan_lead_actor_plays(

        remaining,

        card_type=card_type,

        minor_size=minor_size,

        library_combo=library_combo,

        picked_item=picked_item,

        played_item_ids=played_item_ids,

    )

    if not planned:

        return []



    steps: list[dict[str, Any]] = []

    step_no = start_step

    round_idx = 0

    for throw_cards, throw_type, throw_minor, throw_label in planned:

        round_idx += 1

        purpose_suffix = f"第{round_idx}轮" if round_idx > 1 else "牌库续出"

        steps.append(

            {

                "step": step_no,

                "actor": str(lead_actor),

                "action": "Btn_Throw",

                "cards": list(throw_cards),

                "card_type": throw_type,

                "minor_size": throw_minor,

                "purpose": f"{lead_actor}号{purpose_suffix}（{throw_label or throw_type}）",

                "expected_result": "success",

                "source": "library_followup",

            }

        )

        step_no += 1

        for role in _roles_in_pass_order(str(lead_actor), role_count):
            response_action = _response_action_after_lead_throw(
                scenario_steps or [],
                str(lead_actor),
                role,
            )
            purpose_verb = "不出" if response_action == "Btn_Pass" else "要不起"

            steps.append(

                {

                    "step": step_no,

                    "actor": role,

                    "action": response_action,

                    "cards": [],

                    "card_type": None,

                    "minor_size": None,

                    "purpose": f"{role}号{purpose_verb}（{lead_actor}号续出第{round_idx}轮）",

                    "expected_result": "success",

                    "source": "library_followup",

                }

            )

            step_no += 1

    return steps





def build_full_play_script(

    scenario_json: dict[str, Any],

    fill_meta: dict[str, Any],

    payload: dict[str, Any] | None = None,

    *,

    role_count: int = 3,

    played_item_ids: set[tuple[str, int]] | None = None,

) -> dict[str, Any]:

    """

    合并场景原始 play_sequence 与片段最后出牌者打完手牌的续出步骤。

    :return: {

        scenario_steps, extension_steps, full_play_sequence,

        lead_actor, lead_library_item, ...

    }

    """

    base_seq = copy.deepcopy(scenario_json.get("play_sequence") or [])

    if not isinstance(base_seq, list):

        base_seq = []



    normalized_base: list[dict[str, Any]] = []

    for i, step in enumerate(base_seq):

        if not isinstance(step, dict):

            continue

        row = copy.deepcopy(step)

        row.setdefault("step", i + 1)

        row.setdefault("source", "scenario")

        normalized_base.append(row)



    lead_actor = resolve_extension_lead_actor(
        scenario_json, normalized_base, role_count=role_count
    )

    picked, pick_source = _resolve_lead_library_item(fill_meta, lead_actor, scenario_json)

    start_step = (max(int(s.get("step") or 0) for s in normalized_base) + 1) if normalized_base else 1



    extension: list[dict[str, Any]] = []

    extension_note = ""

    drain_rounds = 0

    if picked:

        extension = build_library_followup_steps(

            lead_actor=lead_actor,

            picked_item=picked,

            start_step=start_step,

            role_count=role_count,

            payload=payload,

            scenario_steps=normalized_base,

            played_item_ids=played_item_ids,

        )

        drain_rounds = sum(

            1 for s in extension if s.get("action") == "Btn_Throw" and str(s.get("actor")) == str(lead_actor)

        )

        if not extension:

            extension_note = "牌库条目无法解析或组牌后该角色无剩余手牌"

        elif pick_source == "library_catalog":

            extension_note = (

                f"组牌阶段未选中牌库条目（可能已全部标记为已出），已从牌型库兜底；"

                f"{lead_actor}号（片段最后出牌）续出 {drain_rounds} 轮直至手牌打完"

            )

        else:

            extension_note = f"{lead_actor}号（片段最后出牌）按牌库牌型 {picked.get('card_type')} 逐手组牌续出 {drain_rounds} 轮直至手牌打完"

    else:

        extension_note = (

            f"{lead_actor}号（片段最后出牌）在牌型库中无可用组合"

            f"（card_type={infer_card_type_for_role(scenario_json, lead_actor)[0]}）"

        )



    full_seq = normalized_base + extension

    if payload:
        from app.business.scenario_throw_validate import reconcile_play_sequence_with_hands

        init_hands = {
            str(role): hand_enums_from_deal_payload(payload, str(role), role_count=role_count)
            for role in (fill_meta.get("roles") or {}).keys()
        }
        if not init_hands:
            init_hands = {
                str(r): hand_enums_from_deal_payload(payload, str(r), role_count=role_count)
                for r in range(role_count)
            }
        full_seq = reconcile_play_sequence_with_hands(full_seq, init_hands)
        extension = [s for s in full_seq if s.get("source") == "library_followup"]

    play_script_end = build_play_script_end(
        full_play_sequence=full_seq,
        scenario_steps=normalized_base,
        extension_lead_actor=lead_actor,
        extension_steps=extension,
    )

    return {

        "scenario_title": scenario_json.get("scenario_title", ""),

        "lead_actor": lead_actor,

        "play_script_end": play_script_end,

        "lead_library_item": picked,

        "lead_library_source": pick_source,

        "extension_note": extension_note,

        "drain_rounds": drain_rounds,

        "scenario_steps": normalized_base,

        "extension_steps": extension,

        "full_play_sequence": full_seq,

        "role_count": role_count,

    }


