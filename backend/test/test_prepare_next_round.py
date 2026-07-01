"""prepare_next_round / resolve_next_scenario 幂等性测试。"""

from types import SimpleNamespace

import pytest

from app.services.robot_session_service import (
    NextRoundGateState,
    RobotSessionService,
    _NEXT_ROUND_GATES,
    _is_session_protagonist,
    _next_round_gate_key,
)
from app.services.test_group_service import TestGroupService


def test_is_session_protagonist():
    assert _is_session_protagonist(SimpleNamespace(robot_role_id="0", scene_role_id="0"))
    assert not _is_session_protagonist(SimpleNamespace(robot_role_id="1", scene_role_id="0"))
    assert not _is_session_protagonist(SimpleNamespace(robot_role_id="2", scene_role_id="1"))


def _group(**kwargs):
    defaults = {
        "id": "tg-1",
        "status": "running",
        "bound_scenarios": [
            {"test_scenario_id": "sc-a", "title": "场景 A"},
            {"test_scenario_id": "sc-b", "title": "场景 B"},
        ],
        "settings": {
            "scenario_round_index": 0,
            "deal_round_index": 0,
            "rounds_per_scenario": 1,
            "last_completed_scenario_id": "",
        },
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


@pytest.mark.asyncio
async def test_resolve_next_scenario_advances_once():
    svc = TestGroupService(db=None)  # type: ignore[arg-type]
    group = _group()

    first = await svc.resolve_next_scenario(group, "sc-a")
    assert first == ("sc-b", "场景 B")
    assert group.settings["scenario_round_index"] == 1
    assert group.settings["last_completed_scenario_id"] == "sc-a"

    second = await svc.resolve_next_scenario(group, "sc-a")
    assert second == ("sc-b", "场景 B")
    assert group.settings["scenario_round_index"] == 1


def test_peek_active_scenario_returns_current_binding():
    svc = TestGroupService(db=None)  # type: ignore[arg-type]
    group = _group(
        settings={
            "scenario_round_index": 1,
            "deal_round_index": 0,
            "rounds_per_scenario": 1,
            "last_completed_scenario_id": "sc-a",
        }
    )
    assert svc.peek_active_scenario(group) == ("sc-b", "场景 B")


def test_active_round_deal_matches_current_indices():
    svc = TestGroupService(db=None)  # type: ignore[arg-type]
    group = _group(
        settings={
            "scenario_round_index": 1,
            "deal_round_index": 0,
            "rounds_per_scenario": 1,
            "active_round_deal": {
                "scenario_id": "sc-b",
                "scenario_index": 1,
                "deal_round_index": 0,
            },
        }
    )
    assert svc.active_round_deal_matches(group, "sc-b") is True
    assert svc.active_round_deal_matches(group, "sc-a") is False


def test_ensure_next_round_gate_resets_on_scenario_change():
    svc = RobotSessionService(db=None)  # type: ignore[arg-type]
    gid = "tg-gate-reset"
    key = _next_round_gate_key(gid)
    _NEXT_ROUND_GATES[key] = NextRoundGateState(
        gate_key=key,
        role_count=3,
        current_turn=2,
        deal_ready=True,
        transition_from_scenario_id="sc-a",
    )
    try:
        state = SimpleNamespace(test_group_id=gid, role_count=3, scenario_id="sc-b")
        gate = svc._ensure_next_round_gate(state)  # type: ignore[arg-type]
        assert gate is not None
        assert gate.transition_from_scenario_id == "sc-b"
        assert gate.current_turn == 0
        assert gate.deal_ready is False
    finally:
        _NEXT_ROUND_GATES.pop(key, None)
