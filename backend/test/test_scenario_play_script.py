"""场景剧本续出逻辑测试。"""

import json
from pathlib import Path

from app.business.card_library_deal import combo_enums_for_library_item, library_cards_str_to_card_enums
from app.business.make_deal_service import build_play_script_preview_from_scenario
from app.business.scenario_normalize import normalize_scenario_json
from app.business.scenario_play_script import (
    build_library_followup_steps,
    resolve_extension_lead_actor,
    resolve_lead_actor_after_play_sequence,
)

REPORT = Path(__file__).resolve().parent / "output" / "20260610_172845_report.json"


def _load_scenario() -> dict:
    raw = json.loads(REPORT.read_text(encoding="utf-8"))
    return normalize_scenario_json(raw["data"])


def test_library_cards_str_to_card_enums():
    assert library_cards_str_to_card_enums("4") == ["Card_R4"]
    assert library_cards_str_to_card_enums("3,3") == ["Card_R3", "Card_B3"]
    assert library_cards_str_to_card_enums("L,B") == ["Card_BL", "Card_RB"]


def test_combo_enums_fallback_from_cards_str():
    assert combo_enums_for_library_item([], "4") == ["Card_R4"]
    assert combo_enums_for_library_item([41], "4") == ["Card_B4"]


def test_library_followup_includes_bottom_for_banker():
    picked = {
        "role": "1",
        "card_type": "single",
        "minor_size": 0,
        "item_id": 1,
        "cards": "4",
        "combo_deal_ids": [],
        "combo_enums": ["Card_B4"],
    }
    payload = {
        "Chair1": "1|5|9|13|17|21|25|29|33|37|41|45|2|6|10|14|18",
        "Bottom": "22|26|30",
        "Banker": 1,
    }
    scenario_steps = [
        {"actor": "1", "action": "Btn_Throw", "cards": ["Card_B2"]},
        {"actor": "1", "action": "Btn_Throw", "cards": ["Card_B6"]},
    ]
    steps = build_library_followup_steps(
        lead_actor="1",
        picked_item=picked,
        start_step=11,
        role_count=3,
        payload=payload,
        scenario_steps=scenario_steps,
    )
    throws = [s for s in steps if s["action"] == "Btn_Throw" and s["actor"] == "1"]
    assert len(throws) == 18
    thrown_cards = [c for t in throws for c in t["cards"]]
    assert len(thrown_cards) == 18


def test_library_followup_drains_remaining_hand():
    picked = {
        "role": "1",
        "card_type": "single",
        "minor_size": 0,
        "item_id": 1,
        "cards": "4",
        "combo_deal_ids": [],
        "combo_enums": ["Card_B4"],
    }
    payload = {"Chair1": "1|5|9|13|17|21|25|29|33|37|41|45|2|6|10|14|18"}
    scenario_steps = [
        {"actor": "1", "action": "Btn_Throw", "cards": ["Card_B2"]},
        {"actor": "1", "action": "Btn_Throw", "cards": ["Card_B6"]},
    ]
    steps = build_library_followup_steps(
        lead_actor="1",
        picked_item=picked,
        start_step=11,
        role_count=3,
        payload=payload,
        scenario_steps=scenario_steps,
    )
    throws = [s for s in steps if s["action"] == "Btn_Throw" and s["actor"] == "1"]
    assert len(throws) == 15
    thrown_cards = [c for t in throws for c in t["cards"]]
    assert len(thrown_cards) == 15
    assert thrown_cards[0] == "Card_B4"
    assert steps[-1]["action"] == "Btn_Pass"


def test_lead_actor_after_rocket_scenario():
    scenario = _load_scenario()
    seq = scenario["play_sequence"]
    assert resolve_lead_actor_after_play_sequence(seq) == "1"


def test_extension_lead_actor_is_last_throw_not_protagonist():
    """续出主角 = play_sequence 最后出牌者，不必等于先领出 protagonist。"""
    scenario = {
        "protagonist_robot_id": "0",
        "play_sequence": [
            {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 2, "actor": "1", "action": "Btn_Throw", "cards": ["Card_R4"]},
            {"step": 3, "actor": "2", "action": "Btn_Pass", "cards": []},
        ],
    }
    seq = scenario["play_sequence"]
    assert resolve_lead_actor_after_play_sequence(seq) == "1"
    assert resolve_extension_lead_actor(scenario, seq) == "1"


def test_extension_lead_actor_fallback_protagonist_when_no_throw():
    scenario = {
        "protagonist_robot_id": "0",
        "play_sequence": [
            {"step": 1, "actor": "0", "action": "Btn_Pass", "cards": []},
        ],
    }
    assert resolve_extension_lead_actor(scenario, scenario["play_sequence"]) == "0"


def test_full_play_script_extends_until_hand_empty():
    scenario = _load_scenario()
    result = build_play_script_preview_from_scenario(scenario, app_id="test")
    script = result["play_script"]
    assert len(script["scenario_steps"]) == 10
    assert script["lead_actor"] == "1"
    assert script["play_script_end"]["extension_lead_actor"] == "1"
    assert script["play_script_end"]["scenario_last_throw_actor"] == "1"
    assert script["drain_rounds"] == 18
    assert len(script["extension_steps"]) == 18 * 3
    assert len(script["full_play_sequence"]) == 10 + 18 * 3

    ext_throws = [s for s in script["extension_steps"] if s["action"] == "Btn_Throw"]
    assert len(ext_throws) == 18
    assert ext_throws[0]["actor"] == "1"
    assert all(
        s["action"] in ("Btn_Pass", "Btn_NoAfford")
        for s in script["extension_steps"]
        if s["actor"] != "1"
    )


def test_followup_uses_library_catalog_not_raw_singles():
    """续出每一步应对应牌库组合（purpose 含牌面 token），而非匿名单张。"""
    scenario = _load_scenario()
    result = build_play_script_preview_from_scenario(scenario, app_id="test")
    ext_throws = [
        s
        for s in result["play_script"]["extension_steps"]
        if s.get("action") == "Btn_Throw" and s.get("actor") == "1"
    ]
    assert ext_throws
    for step in ext_throws[:4]:
        purpose = step.get("purpose", "")
        assert "牌库续出" in purpose or "第" in purpose
        assert step.get("card_type")


def test_full_play_script_fallback_when_all_singles_played():
    """组牌阶段因已出记录跳过 single 条目时，剧本仍应生成续出并打完手牌。"""
    from app.services.card_type_service import card_type_service

    scenario = _load_scenario()
    singles = card_type_service.list_items_by_type("single", minor_size=0)
    played = {("single", int(x["id"])) for x in singles}
    result = build_play_script_preview_from_scenario(
        scenario,
        app_id="test",
        played_item_ids=played,
    )
    script = result["play_script"]
    assert script["lead_actor"] == "1"
    assert script["drain_rounds"] == 18
    assert len(script["extension_steps"]) == 18 * 3
    assert script["lead_library_source"] == "library_catalog"


if __name__ == "__main__":
    test_library_cards_str_to_card_enums()
    test_combo_enums_fallback_from_cards_str()
    test_library_followup_includes_bottom_for_banker()
    test_library_followup_drains_remaining_hand()
    test_lead_actor_after_rocket_scenario()
    test_extension_lead_actor_is_last_throw_not_protagonist()
    test_extension_lead_actor_fallback_protagonist_when_no_throw()
    test_full_play_script_extends_until_hand_empty()
    test_full_play_script_fallback_when_all_singles_played()
    test_followup_uses_library_catalog_not_raw_singles()
    print("ok")

