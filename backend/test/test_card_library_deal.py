"""牌库组合展开与场景补牌逻辑测试。"""

from app.business.card_library_deal import (
    build_full_deal_from_scenario,
    expand_library_cards_to_deal_ids,
    expand_required_enums_to_deal_ids,
    preflight_scenario_deal,
)
from app.core.automation_enums import card_enum_to_make_deal_id, make_deal_id_to_card_enum
from app.business.card_rank_match import card_enum_to_rank_token


def test_expand_required_enums_duplicate_rank():
    """重复 Card_RQ 应展开为两张不同花色的 Q。"""
    used: set[int] = set()
    ids = expand_required_enums_to_deal_ids(
        ["Card_RQ", "Card_BQ", "Card_RQ"],
        used,
    )
    assert len(ids) == 3
    ranks = [card_enum_to_rank_token(make_deal_id_to_card_enum(i)) for i in ids]
    assert ranks.count("Q") == 3


def test_expand_single_4_satisfied_by_existing_hand():
    """init_hands 已有 4 时，牌库单张 4 不应再占一张。"""
    r4 = card_enum_to_make_deal_id("Card_R4")
    assert expand_library_cards_to_deal_ids("4", set(), existing_hand_ids=[r4]) == []


def test_expand_single_4_skips_used():
    """全局 used 中已有该 4，应从其他花色再取一张。"""
    r4 = card_enum_to_make_deal_id("Card_R4")
    ids = expand_library_cards_to_deal_ids("4", {r4}, existing_hand_ids=[])
    assert len(ids) == 1
    assert ids[0] != r4


def test_expand_couple_4_with_one_in_hand():
    r4 = card_enum_to_make_deal_id("Card_R4")
    ids = expand_library_cards_to_deal_ids("4,4", set(), existing_hand_ids=[r4])
    assert len(ids) == 1
    assert r4 not in ids


def test_chair_seat_matches_robot_role():
    """三人局：机器人 0/1/2 与 Chair0/Chair1/Chair2 一一对应。"""
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_R3"],
                "1": ["Card_R5"],
                "2": ["Card_R4"],
            }
        },
        "play_sequence": [
            {"actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"], "card_type": "single"},
            {"actor": "1", "action": "Btn_Throw", "cards": ["Card_R5"], "card_type": "single"},
            {"actor": "2", "action": "Btn_Throw", "cards": ["Card_R4"], "card_type": "single"},
        ],
        "card_type_plan": {"type": "single", "minor_size": 0},
        "protagonist_robot_id": "1",
    }
    payload, _meta = build_full_deal_from_scenario(scenario, app_id="test", played_item_ids=set())
    r5 = str(card_enum_to_make_deal_id("Card_R5"))
    r4 = str(card_enum_to_make_deal_id("Card_R4"))
    assert r5 in payload["Chair1"].split("|")
    assert r4 in payload["Chair2"].split("|")
    assert payload["Banker"] == 1  # 机器人 1 地主 → Chair1


def test_build_deal_when_required_already_has_rank_for_library():
    """三角色均含单牌必要牌且牌库为单张时，不应因重复要 4 而失败。"""
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_R3"],
                "1": ["Card_R5", "Card_RJ"],
                "2": ["Card_R4"],
            }
        },
        "play_sequence": [
            {"actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"], "card_type": "single"},
            {"actor": "1", "action": "Btn_Throw", "cards": ["Card_R5"], "card_type": "single"},
            {"actor": "2", "action": "Btn_Throw", "cards": ["Card_R4"], "card_type": "single"},
        ],
        "card_type_plan": {"type": "single", "minor_size": 0},
    }
    payload, meta = build_full_deal_from_scenario(scenario, app_id="test", played_item_ids=set())
    assert "Chair0" in payload
    assert len(payload["Chair0"].split("|")) == 17
    assert len(payload["Bottom"].split("|")) == 3
    assert len(set(payload["Total"].split("|"))) == 54


def test_build_deal_skips_unexpandable_library_item():
    """牌库首条无法展开时，应自动尝试下一条。"""
    scenario = {
        "backend_payload": {"init_hands": {"0": [], "1": [], "2": []}},
        "play_sequence": [
            {"actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"], "card_type": "single"},
        ],
        "card_type_plan": {"type": "single", "minor_size": 0},
    }
    played = {("single", 0)}  # 跳过牌库 id=0 的「3」
    payload, _meta = build_full_deal_from_scenario(
        scenario,
        app_id="test",
        played_item_ids=played,
    )
    assert payload["Chair0"]


def test_build_deal_distinct_required_ids_across_roles_same_rank_enum():
    """多角色 init_hands 同为 Card_BQ 时，应按点数分配到不同造牌 ID，避免下一局造牌失败。"""
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_BQ"],
                "1": ["Card_BQ"],
                "2": ["Card_R4"],
            }
        },
        "play_sequence": [
            {"actor": "0", "action": "Btn_Throw", "cards": ["Card_BQ"], "card_type": "single"},
            {"actor": "1", "action": "Btn_Throw", "cards": ["Card_BQ"], "card_type": "single"},
            {"actor": "2", "action": "Btn_Throw", "cards": ["Card_R4"], "card_type": "single"},
        ],
        "card_type_plan": {"type": "single", "minor_size": 0},
        "protagonist_robot_id": "0",
    }
    payload, _meta = build_full_deal_from_scenario(scenario, app_id="test", played_item_ids=set())
    chair0 = set(payload["Chair0"].split("|"))
    chair1 = set(payload["Chair1"].split("|"))
    assert chair0.isdisjoint(chair1)
    assert len(set(payload["Total"].split("|"))) == 54


def test_build_deal_combo_larger_than_hand_slots_still_fills_bottom():
    """牌库 combo 展开张数超过手牌空位时，不应提前占用 used，导致底牌补不满。"""
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": [
                    "Card_R3", "Card_R3", "Card_R3", "Card_R4", "Card_R4", "Card_R4",
                    "Card_R7", "Card_B7", "Card_R8", "Card_B8",
                    "Card_RJ", "Card_RJ", "Card_RJ", "Card_RJ", "Card_RA",
                ],
                "1": [
                    "Card_R5", "Card_R5", "Card_R5", "Card_R6", "Card_R6", "Card_R6",
                    "Card_R9", "Card_B9", "Card_RX", "Card_BX",
                ],
                "2": [],
            }
        },
        "play_sequence": [
            {"actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"], "card_type": "triple_series", "minor_size": 4},
            {"actor": "1", "action": "Btn_Throw", "cards": ["Card_R5"], "card_type": "triple_series", "minor_size": 4},
            {"actor": "2", "action": "Btn_Throw", "cards": ["Card_R4"], "card_type": "triple_series", "minor_size": 4},
        ],
    }
    payload, _meta = build_full_deal_from_scenario(scenario, app_id="test", played_item_ids=set())
    assert len(payload["Chair0"].split("|")) == 17
    assert len(payload["Chair1"].split("|")) == 17
    assert len(payload["Chair2"].split("|")) == 17
    assert len(payload["Bottom"].split("|")) == 3
    assert len(set(payload["Total"].split("|"))) == 54


def test_preflight_rejects_rank_overflow_one_deck():
    """10连对 + 炸弹等同点数叠加时，1 副牌应提前拒绝。"""
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_R3"] * 4 + ["Card_R4", "Card_B4"],
                "1": ["Card_R2"] * 4 + ["Card_R4", "Card_B4"],
                "2": ["Card_B3", "Card_R3"],
            }
        },
        "play_sequence": [],
    }
    issues = preflight_scenario_deal(scenario, deck_count=1, role_count=3)
    assert issues
    assert any("3" in x and "超过" in x for x in issues)


def test_build_deal_rejects_rank_overflow_before_expand():
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_B4"] * 5,
                "1": [],
                "2": [],
            }
        },
        "play_sequence": [],
    }
    try:
        build_full_deal_from_scenario(scenario, app_id="test", played_item_ids=set())
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "场景牌局无法组牌" in str(exc)
        assert "4" in str(exc)


def test_build_deal_two_deck_allows_six_of_rank():
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_R3"] * 4,
                "1": ["Card_B3", "Card_R3"],
                "2": [],
            }
        },
        "play_sequence": [],
        "protagonist_robot_id": "0",
    }
    payload, _meta = build_full_deal_from_scenario(
        scenario,
        app_id="test",
        played_item_ids=set(),
        deck_config={"deck_count": 2, "hand_size": 17, "bottom_size": 3},
    )
    assert len(set(payload["Total"].split("|"))) == 108


def test_preflight_rejects_rank_overflow_one_deck():
    """10连对 + 炸弹等同点数叠加时，1 副牌应提前拒绝。"""
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_R3"] * 4 + ["Card_R4", "Card_B4"],
                "1": ["Card_R2"] * 4 + ["Card_R4", "Card_B4"],
                "2": ["Card_B3", "Card_R3"],
            }
        },
        "play_sequence": [],
    }
    issues = preflight_scenario_deal(scenario, deck_count=1, role_count=3)
    assert issues
    assert any("3" in x and "超过" in x for x in issues)


def test_build_deal_rejects_rank_overflow_before_expand():
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_B4"] * 5,
                "1": [],
                "2": [],
            }
        },
        "play_sequence": [],
    }
    try:
        build_full_deal_from_scenario(scenario, app_id="test", played_item_ids=set())
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "场景牌局无法组牌" in str(exc)
        assert "4" in str(exc)


def test_build_deal_two_deck_allows_six_of_rank():
    scenario = {
        "backend_payload": {
            "init_hands": {
                "0": ["Card_R3"] * 4,
                "1": ["Card_B3", "Card_R3"],
                "2": [],
            }
        },
        "play_sequence": [],
        "protagonist_robot_id": "0",
    }
    payload, _meta = build_full_deal_from_scenario(
        scenario,
        app_id="test",
        played_item_ids=set(),
        deck_config={"deck_count": 2, "hand_size": 17, "bottom_size": 3},
    )
    assert len(set(payload["Total"].split("|"))) == 108
