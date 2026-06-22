"""Robot 动作队列构建测试。"""

import json
from pathlib import Path

from app.business.make_deal_service import build_play_script_preview_from_scenario
from app.services.robot_session_service import build_action_queue_for_role, _scene_role_id

REPORT = Path(__file__).resolve().parent / "output" / "20260610_172845_report.json"


def _load_scenario() -> dict:
    raw = json.loads(REPORT.read_text(encoding="utf-8"))
    return raw["data"]


def test_action_queue_starts_at_first_scenario_step():
    scenario = _load_scenario()
    preview = build_play_script_preview_from_scenario(scenario, app_id="test")
    full = preview["play_script"]["full_play_sequence"]
    scene_id = _scene_role_id(scenario)

    for role in ("0", "1", "2"):
        queue = build_action_queue_for_role(scenario, role, full_play_sequence=full)
        assert queue, f"role {role} should have pending actions"
        steps = [int(a.get("step") or 0) for a in queue]
        assert steps == sorted(steps), f"role {role} queue must be sorted by step"
        assert len(steps) == len(set(steps)), f"role {role} queue must not duplicate steps"

    role1 = build_action_queue_for_role(scenario, "1", full_play_sequence=full)
    assert role1[0]["step"] == 1
    assert role1[0]["command"] == "Btn_Throw"

    protagonist = build_action_queue_for_role(scenario, scene_id, full_play_sequence=full)
    first_scenario_step = next(
        s for s in scenario["play_sequence"] if str(s.get("actor")) == str(scene_id)
    )
    assert protagonist[0]["step"] == first_scenario_step["step"]
    assert protagonist[0]["command"] == first_scenario_step.get("action") or first_scenario_step.get("command")
