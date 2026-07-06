"""play_sequence 轮转校验与续出响应推断测试。"""

import pytest

from app.utils.scenario_validate import (
    assert_play_sequence_rotation,
    validate_play_sequence_rotation,
)
from app.business.scenario_play_script import (
    _response_action_after_lead_throw,
    build_library_followup_steps,
)


def _valid_seq(start: str = "0", steps: int = 6) -> list[dict]:
    start_i = int(start)
    out: list[dict] = []
    for i in range(steps):
        actor = str((start_i + i) % 3)
        action = "Btn_Throw" if i % 3 == 0 else "Btn_Pass"
        cards = ["Card_R3"] if action == "Btn_Throw" else []
        out.append({"step": i + 1, "actor": actor, "action": action, "cards": cards})
    return out


def test_validate_rotation_ok_from_zero():
    assert validate_play_sequence_rotation(_valid_seq("0", 6)) == []


def test_validate_rotation_ok_from_one():
    assert validate_play_sequence_rotation(_valid_seq("1", 6)) == []


def test_validate_rotation_rejects_skip():
    seq = _valid_seq("0", 6)
    seq[3]["actor"] = "2"
    issues = validate_play_sequence_rotation(seq)
    assert any("第 4 步" in x for x in issues)


def test_validate_rotation_rejects_missing_role():
    seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_R3"]},
        {"step": 2, "actor": "1", "action": "Btn_Pass", "cards": []},
        {"step": 3, "actor": "0", "action": "Btn_Pass", "cards": []},
        {"step": 4, "actor": "1", "action": "Btn_Pass", "cards": []},
        {"step": 5, "actor": "0", "action": "Btn_Pass", "cards": []},
        {"step": 6, "actor": "1", "action": "Btn_Pass", "cards": []},
    ]
    issues = validate_play_sequence_rotation(seq)
    assert any("缺少" in x and "2" in x for x in issues)


def test_validate_rotation_rejects_bomb_escalation_skip():
    """用户反馈：step5 为 1 号领出后，step6 直接跳到 0 号压牌，缺少 2 号回合。"""
    seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_R8", "Card_B8", "Card_R8"]},
        {"step": 2, "actor": "1", "action": "Btn_Throw", "cards": ["Card_R2", "Card_B2", "Card_R2", "Card_B2"]},
        {"step": 3, "actor": "2", "action": "Btn_Pass", "cards": []},
        {"step": 4, "actor": "0", "action": "Btn_Pass", "cards": []},
        {"step": 5, "actor": "1", "action": "Btn_Throw", "cards": ["Card_R3", "Card_B3"]},
        {"step": 6, "actor": "0", "action": "Btn_Throw", "cards": ["Card_RK", "Card_BK"]},
    ]
    issues = validate_play_sequence_rotation(seq)
    assert any("第 6 步" in x and "应为 2" in x for x in issues)


def test_assert_rotation_raises():
    with pytest.raises(ValueError, match="轮转校验失败"):
        assert_play_sequence_rotation([{"step": 1, "actor": "0", "action": "Btn_Pass", "cards": []}])


def test_response_action_infers_noafford_from_scenario():
    scenario_steps = [
        {"actor": "1", "action": "Btn_Throw", "cards": ["Card_R2"]},
        {"actor": "2", "action": "Btn_Throw", "cards": ["Card_BL", "Card_RB"]},
        {"actor": "0", "action": "Btn_Pass", "cards": []},
        {"actor": "1", "action": "Btn_Throw", "cards": ["Card_R6"]},
        {"actor": "2", "action": "Btn_NoAfford", "cards": []},
    ]
    assert _response_action_after_lead_throw(scenario_steps, "1", "2") == "Btn_NoAfford"
    assert _response_action_after_lead_throw(scenario_steps, "1", "0") == "Btn_Pass"


def test_followup_uses_noafford_when_scenario_did():
    picked = {
        "role": "1",
        "card_type": "single",
        "minor_size": 0,
        "item_id": 1,
        "cards": "4",
        "combo_enums": ["Card_B4"],
    }
    payload = {"Chair1": "1|5|9|13|17|21|25|29|33|37|41|45|2|6|10|14|18"}
    scenario_steps = [
        {"actor": "0", "action": "Btn_Throw", "cards": ["Card_R5"]},
        {"actor": "1", "action": "Btn_Throw", "cards": ["Card_R6"]},
        {"actor": "2", "action": "Btn_NoAfford", "cards": []},
    ]
    steps = build_library_followup_steps(
        lead_actor="1",
        picked_item=picked,
        start_step=4,
        role_count=3,
        payload=payload,
        scenario_steps=scenario_steps,
    )
    pass_steps = [s for s in steps if s["actor"] == "2" and s["action"] != "Btn_Throw"]
    assert pass_steps
    assert pass_steps[0]["action"] == "Btn_NoAfford"
