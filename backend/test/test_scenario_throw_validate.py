"""发牌与剧本 Throw 步骤一致性校验测试。"""

from __future__ import annotations

from app.business.scenario_throw_validate import validate_throw_steps_against_init_hands


def test_validate_throw_steps_ok():
    seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_RQ", "Card_BQ", "Card_RQ", "Card_RK"]},
        {"step": 2, "actor": "1", "action": "Btn_Pass", "cards": []},
    ]
    hands = {
        "0": ["Card_RQ", "Card_BQ", "Card_RQ", "Card_RK", "Card_R3"],
        "1": ["Card_R5"],
    }
    assert validate_throw_steps_against_init_hands(seq, hands) == []


def test_validate_throw_steps_detects_impossible_bomb():
    seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_RQ", "Card_BQ", "Card_RQ", "Card_RK"]},
        {
            "step": 2,
            "actor": "1",
            "action": "Btn_Throw",
            "cards": ["Card_R6", "Card_B6", "Card_R6", "Card_B6"],
            "purpose": "炸弹 6666",
        },
    ]
    hands = {
        "0": ["Card_RQ", "Card_BQ", "Card_RQ", "Card_RK", "Card_R6"],
        "1": ["Card_R6", "Card_B6", "Card_R7"],
    }
    errors = validate_throw_steps_against_init_hands(seq, hands)
    assert len(errors) == 1
    assert "step 2" in errors[0]


def test_validate_simulation_allows_later_step_after_deduct():
    """后续步骤应基于扣牌后的剩余手牌，而非初始 17 张。"""
    seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_RQ", "Card_BK"]},
        {"step": 5, "actor": "0", "action": "Btn_Throw", "cards": ["Card_RA"]},
    ]
    hands = {
        "0": ["Card_RQ", "Card_BK", "Card_RA", "Card_R3"],
    }
    assert validate_throw_steps_against_init_hands(seq, hands) == []


def test_build_play_script_reconciles_overplayed_rank():
    """发牌仅 1 张 Q 时，续出步骤应自动修正而非报错。"""
    from app.business.card_library_deal import hand_enums_from_deal_payload
    from app.business.scenario_play_script import build_full_play_script

    scenario_json = {
        "play_sequence": [
            {
                "step": 1,
                "actor": "0",
                "action": "Btn_Throw",
                "cards": ["Card_RQ", "Card_BQ", "Card_RQ"],
                "card_type": "triple",
            },
        ],
        "card_type_plan": {"type": "single", "minor_size": 0},
        "protagonist_robot_id": "0",
    }
    payload = {
        "Chair0": "1|14|27",
        "Chair1": "",
        "Chair2": "",
        "Bottom": "",
        "Banker": 0,
    }
    fill_meta = {
        "role_count": 3,
        "roles": {"0": {"card_type": "single", "minor_size": 0}},
        "picked_items": [
            {
                "role": "0",
                "card_type": "single",
                "minor_size": 0,
                "item_id": 1,
                "cards": "Q",
                "combo_deal_ids": [14],
                "combo_enums": ["Card_BQ"],
            }
        ],
    }
    script = build_full_play_script(
        scenario_json,
        fill_meta,
        payload,
        role_count=3,
    )
    full_seq = script.get("full_play_sequence") or []
    hands = {"0": hand_enums_from_deal_payload(payload, "0", role_count=3)}
    assert validate_throw_steps_against_init_hands(full_seq, hands) == []


def test_reconcile_play_sequence_fixes_suit_mismatch():
    from app.business.scenario_throw_validate import reconcile_play_sequence_with_hands

    seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_BQ"]},
        {"step": 2, "actor": "0", "action": "Btn_Throw", "cards": ["Card_BQ"]},
    ]
    hands = {"0": ["Card_RQ", "Card_RK"]}
    fixed = reconcile_play_sequence_with_hands(seq, hands)
    assert len(fixed) == 2
    assert fixed[0]["cards"] == ["Card_RQ"]
    assert fixed[1]["cards"] == ["Card_RK"]


def test_reconcile_play_sequence_fallback_when_rank_exhausted():
    from app.business.scenario_throw_validate import reconcile_play_sequence_with_hands

    seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_BQ"]},
        {"step": 2, "actor": "0", "action": "Btn_Throw", "cards": ["Card_BQ"]},
    ]
    hands = {"0": ["Card_RQ", "Card_R2"]}
    fixed = reconcile_play_sequence_with_hands(seq, hands)
    assert len(fixed) == 2
    assert fixed[0]["cards"] == ["Card_RQ"]
    assert fixed[1].get("reconciled") is True
    assert fixed[1]["cards"] == ["Card_R2"]


def test_remove_cards_uses_rank_when_scenario_enum_differs():
    from app.business.scenario_play_script import _remove_cards

    hand = ["Card_RQ", "Card_RK"]
    assert _remove_cards(hand, ["Card_BQ"]) == ["Card_RK"]
