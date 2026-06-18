"""场景 JSON 规范化测试。"""

import json
from pathlib import Path

from app.business.scenario_normalize import (
    coerce_play_sequence,
    infer_test_intent,
    normalize_scenario_json,
    play_sequence_actors,
    resolve_snippet_end,
)
from app.business.make_deal_service import build_play_script_preview_from_scenario

REPORT = Path(__file__).resolve().parent / "output" / "20260610_172845_report.json"


def _load_scenario() -> dict:
    raw = json.loads(REPORT.read_text(encoding="utf-8"))
    return raw["data"]


def test_protagonist_equals_first_throw():
    scenario = normalize_scenario_json(_load_scenario())
    assert scenario["protagonist_robot_id"] == "1"
    assert scenario["backend_payload"]["Banker"] == 1


def test_snippet_end_for_rocket_scenario():
    scenario = normalize_scenario_json(_load_scenario())
    end = scenario["snippet_end"]
    assert end["lead_actor"] == "1"
    assert end["last_throw_actor"] == "1"
    assert end["closure_type"] == "pass_after_beat"
    assert end["protagonist_blocked_at_end"] is False


def test_infer_negative_intent():
    assert infer_test_intent({"expected": "出牌失败，识别为非法"}) == "negative"
    assert infer_test_intent({"expected": "出牌成功"}) == "positive"


def test_play_script_uses_protagonist_lead():
    scenario = normalize_scenario_json(_load_scenario())
    result = build_play_script_preview_from_scenario(scenario, app_id="test")
    script = result["play_script"]
    assert script["lead_actor"] == "1"


def test_resolve_snippet_end_matches_helper():
    seq = _load_scenario()["play_sequence"]
    end = resolve_snippet_end(seq, protagonist_id="1")
    assert end["lead_actor"] == "1"


def test_coerce_play_sequence_from_json_string():
    raw = json.dumps([
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"]},
        {"step": 2, "actor": "1", "action": "Btn_Pass", "cards": []},
    ])
    seq = coerce_play_sequence(raw)
    assert len(seq) == 2
    assert play_sequence_actors(seq) == {"0", "1"}


def test_normalize_preserves_full_play_sequence():
    incoming = {
        "play_sequence": [
            {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 2, "actor": "1", "action": "Btn_Throw", "cards": ["Card_R5"]},
            {"step": 3, "actor": "2", "action": "Btn_Pass", "cards": []},
            {"step": 4, "actor": "0", "action": "Btn_Pass", "cards": []},
            {"step": 5, "actor": "1", "action": "Btn_Throw", "cards": ["Card_RJ"]},
            {"step": 6, "actor": "2", "action": "Btn_NoAfford", "cards": []},
        ],
        "robot_script": [
            {"robot_id": "0", "step": 1, "command": "Btn_Throw", "cards": ["Card_R3"]},
        ],
        "backend_payload": {"init_hands": {"0": ["Card_R3"], "1": ["Card_R5", "Card_RJ"], "2": []}},
        "_play_sequence_note": "示例说明，不应入库",
    }
    out = normalize_scenario_json(incoming)
    assert len(out["play_sequence"]) == 6
    assert play_sequence_actors(out["play_sequence"]) == {"0", "1", "2"}
    assert "_play_sequence_note" not in out
    assert len(out["robot_script"]) == 1
