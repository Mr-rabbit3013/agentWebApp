"""prepare_next_round / resolve_next_scenario 幂等性测试。"""

from types import SimpleNamespace

import pytest

from app.services.test_group_service import TestGroupService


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
