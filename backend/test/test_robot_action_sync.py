"""Robot 跳步 / report_action_result 自动补记跳过步骤测试。"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

from app.services.robot_session_service import (
    AUTO_COMPARE_NO_AFFORD,
    RobotSessionService,
    RobotSessionState,
    build_play_snapshot,
    _SESSIONS,
)


def _make_state(**overrides) -> RobotSessionState:
    base = dict(
        session_id="s0",
        game_id="g0",
        device_id="dev0",
        scenario_id="sc1",
        robot_role_id="0",
        scene_role_id="0",
        game_device_id="game0",
        app_id="app1",
        role_count=3,
        full_play_sequence=[
            {"step": 1, "actor": "0", "action": "Btn_Throw"},
            {"step": 2, "actor": "1", "action": "Btn_Pass"},
            {"step": 3, "actor": "2", "action": "Btn_NoAfford"},
            {"step": 4, "actor": "0", "action": "Btn_Throw"},
        ],
        action_queue=[
            {"step": 1, "command": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 4, "command": "Btn_Throw", "cards": ["Card_R5"]},
        ],
    )
    base.update(overrides)
    return RobotSessionState(**base)


def test_report_action_result_skips_prior_unexecuted_steps():
    svc = RobotSessionService(db=MagicMock())
    svc._persist_test_group_progress = AsyncMock()

    state = _make_state(action_index=0, execution_steps=[], current_step=4)
    action_id = f"act_{state.session_id}_step_4"
    state.pending_action_id = action_id
    _SESSIONS[state.session_id] = state

    body = {
        "robot_role_id": "0",
        "status": "success",
        "before_snapshot": {"screenshot_url": "http://before"},
        "after_snapshot": {"screenshot_url": "http://after"},
        "compare_result": "pass",
    }

    try:
        resp = asyncio.run(svc.report_action_result(state.session_id, action_id, body))
        assert resp.code == 0
        assert len(state.execution_steps) == 2
        assert state.execution_steps[0]["auto_skipped"] is True
        assert state.execution_steps[0]["step"] == 1
        assert state.execution_steps[0]["compare_result"] == AUTO_COMPARE_NO_AFFORD
        assert state.execution_steps[1]["step"] == 4
        assert state.action_index == 2
    finally:
        _SESSIONS.pop(state.session_id, None)


def test_report_action_result_no_skip_when_reporting_first_step():
    svc = RobotSessionService(db=MagicMock())
    svc._persist_test_group_progress = AsyncMock()

    state = _make_state(action_index=0, execution_steps=[], current_step=1)
    action_id = f"act_{state.session_id}_step_1"
    _SESSIONS[state.session_id] = state

    body = {
        "robot_role_id": "0",
        "status": "success",
        "before_snapshot": {},
        "after_snapshot": {},
        "compare_result": "pass",
    }

    try:
        resp = asyncio.run(svc.report_action_result(state.session_id, action_id, body))
        assert resp.code == 0
        assert len(state.execution_steps) == 1
        assert state.execution_steps[0].get("auto_skipped") is not True
        assert state.action_index == 1
    finally:
        _SESSIONS.pop(state.session_id, None)


def test_report_action_result_fills_gap_when_action_index_advanced():
    """action_index 已前进但 execution_steps 缺失时，补记跳过记录。"""
    svc = RobotSessionService(db=MagicMock())
    svc._persist_test_group_progress = AsyncMock()

    state = _make_state(action_index=1, execution_steps=[], current_step=4)
    action_id = f"act_{state.session_id}_step_4"
    _SESSIONS[state.session_id] = state

    body = {
        "robot_role_id": "0",
        "status": "success",
        "before_snapshot": {},
        "after_snapshot": {},
        "compare_result": "pass",
    }

    try:
        resp = asyncio.run(svc.report_action_result(state.session_id, action_id, body))
        assert resp.code == 0
        assert len(state.execution_steps) == 2
        assert state.execution_steps[0]["auto_skipped"] is True
        assert state.execution_steps[1]["step"] == 4
    finally:
        _SESSIONS.pop(state.session_id, None)


def test_report_action_result_skips_other_robots_on_global_timeline():
    """robot 0 汇报 step=42 时，中间其他机器人 step=40/41 应标记为全局跳过。"""
    svc = RobotSessionService(db=MagicMock())
    svc._persist_test_group_progress = AsyncMock()

    full_seq = [
        {"step": 39, "actor": "0", "action": "Btn_Throw", "source": "play_sequence"},
        {"step": 40, "actor": "1", "action": "Btn_Pass", "source": "play_sequence"},
        {"step": 41, "actor": "2", "action": "Btn_Pass", "source": "play_sequence"},
        {"step": 42, "actor": "0", "action": "Btn_Throw", "source": "play_sequence"},
    ]
    state = _make_state(
        test_group_id="tg1",
        full_play_sequence=full_seq,
        action_queue=[
            {"step": 39, "command": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 42, "command": "Btn_Throw", "cards": ["Card_R5"]},
        ],
        action_index=1,
        execution_steps=[
            {
                "step": 39,
                "before": "{}",
                "after": "{}",
                "compare_result": "pass",
            },
        ],
        current_step=42,
    )
    action_id = f"act_{state.session_id}_step_42"
    state.pending_action_id = action_id
    _SESSIONS[state.session_id] = state

    body = {
        "robot_role_id": "0",
        "status": "success",
        "before_snapshot": {},
        "after_snapshot": {},
        "compare_result": "pass",
    }

    try:
        resp = asyncio.run(svc.report_action_result(state.session_id, action_id, body))
        assert resp.code == 0
        assert state.timeline_skipped_steps[40]["auto_skipped"] is True
        assert state.timeline_skipped_steps[41]["auto_skipped"] is True
        assert state.timeline_skipped_steps[40]["actor"] == "1"
        assert state.timeline_skipped_steps[41]["actor"] == "2"

        snap = build_play_snapshot("tg1", full_seq)
        by_step = {sr["step"]: sr for sr in snap["step_results"]}
        assert by_step[40]["status"] == "skipped"
        assert by_step[41]["status"] == "skipped"
        assert by_step[42]["status"] == "done"
    finally:
        _SESSIONS.pop(state.session_id, None)


def test_get_next_action_skips_other_robots_before_returning():
    svc = RobotSessionService(db=MagicMock())
    svc._persist_test_group_progress = AsyncMock()

    full_seq = [
        {"step": 39, "actor": "0", "action": "Btn_Throw"},
        {"step": 40, "actor": "1", "action": "Btn_Pass"},
        {"step": 41, "actor": "2", "action": "Btn_Pass"},
        {"step": 42, "actor": "0", "action": "Btn_Throw"},
    ]
    state = _make_state(
        test_group_id="tg2",
        full_play_sequence=full_seq,
        action_queue=[
            {"step": 39, "command": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 42, "command": "Btn_Throw", "cards": ["Card_R5"]},
        ],
        action_index=1,
        execution_steps=[{"step": 39, "before": "{}", "after": "{}", "compare_result": "pass"}],
    )
    _SESSIONS[state.session_id] = state

    try:
        resp = asyncio.run(svc.get_next_action(state.session_id, robot_role_id="0"))
        assert resp.code == 0
        assert resp.data is not None
        assert resp.data.step == 42
        assert state.timeline_skipped_steps[40]["auto_skipped"] is True
        assert state.timeline_skipped_steps[41]["auto_skipped"] is True
    finally:
        _SESSIONS.pop(state.session_id, None)


def test_supporting_robot_blocked_before_protagonist_throw():
    """2 号在 0 号 step=10 未完成时不得拉取 step=12，且不得误跳过 step=10。"""
    svc = RobotSessionService(db=MagicMock())
    svc._persist_test_group_progress = AsyncMock()

    full_seq = [
        {"step": 7, "actor": "0", "action": "Btn_Throw"},
        {"step": 8, "actor": "1", "action": "Btn_Pass"},
        {"step": 9, "actor": "2", "action": "Btn_Pass"},
        {"step": 10, "actor": "0", "action": "Btn_Throw"},
        {"step": 11, "actor": "1", "action": "Btn_Pass"},
        {"step": 12, "actor": "2", "action": "Btn_Pass"},
    ]
    state0 = _make_state(
        session_id="s0",
        test_group_id="tg_block",
        full_play_sequence=full_seq,
        action_queue=[
            {"step": 7, "command": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 10, "command": "Btn_Throw", "cards": ["Card_R4"]},
        ],
        action_index=1,
        execution_steps=[{"step": 7, "before": "{}", "after": "{}", "compare_result": "pass"}],
    )
    state2 = _make_state(
        session_id="s2",
        robot_role_id="2",
        scene_role_id="0",
        device_id="dev2",
        test_group_id="tg_block",
        full_play_sequence=full_seq,
        action_queue=[
            {"step": 3, "command": "Btn_NoAfford", "cards": []},
            {"step": 6, "command": "Btn_NoAfford", "cards": []},
            {"step": 9, "command": "Btn_Pass", "cards": []},
            {"step": 12, "command": "Btn_Pass", "cards": []},
        ],
        action_index=3,
        execution_steps=[
            {"step": 3, "before": "{}", "after": "{}", "compare_result": "pass"},
            {"step": 6, "before": "{}", "after": "{}", "compare_result": "pass"},
            {"step": 9, "before": "{}", "after": "{}", "compare_result": "pass"},
        ],
    )
    _SESSIONS[state0.session_id] = state0
    _SESSIONS[state2.session_id] = state2

    try:
        skipped = svc._sync_global_timeline_skips(state2, 12)
        assert skipped == 0
        assert 10 not in state2.timeline_skipped_steps

        resp = asyncio.run(svc.get_next_action(state2.session_id, robot_role_id="2"))
        assert resp.code != 0
        assert "waiting_global_step_10" in (resp.message or "")
    finally:
        _SESSIONS.pop(state0.session_id, None)
        _SESSIONS.pop(state2.session_id, None)


def test_protagonist_waits_for_supporting_pass_at_next_global_step():
    """0 号在 step=8/9 未完成时不得拉取 step=10。"""
    svc = RobotSessionService(db=MagicMock())

    full_seq = [
        {"step": 7, "actor": "0", "action": "Btn_Throw"},
        {"step": 8, "actor": "1", "action": "Btn_Pass"},
        {"step": 9, "actor": "2", "action": "Btn_Pass"},
        {"step": 10, "actor": "0", "action": "Btn_Throw"},
    ]
    state0 = _make_state(
        test_group_id="tg_wait",
        full_play_sequence=full_seq,
        action_queue=[
            {"step": 7, "command": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 10, "command": "Btn_Throw", "cards": ["Card_R4"]},
        ],
        action_index=1,
        execution_steps=[{"step": 7, "before": "{}", "after": "{}", "compare_result": "pass"}],
    )
    state1 = _make_state(
        session_id="s1",
        robot_role_id="1",
        scene_role_id="0",
        device_id="dev1",
        test_group_id="tg_wait",
        full_play_sequence=full_seq,
        action_queue=[{"step": 8, "command": "Btn_Pass", "cards": []}],
        action_index=0,
        execution_steps=[],
    )
    _SESSIONS[state0.session_id] = state0
    _SESSIONS[state1.session_id] = state1

    try:
        resp = asyncio.run(svc.get_next_action(state0.session_id, robot_role_id="0"))
        assert resp.code != 0
        assert "waiting_global_step_8" in (resp.message or "")
    finally:
        _SESSIONS.pop(state0.session_id, None)
        _SESSIONS.pop(state1.session_id, None)


def test_supporting_turn_start_skips_prior_passive_when_blocked():
    """2 号 TURN_START 时，若局内已轮到本机，可补记 1 号 step=2 并 need_action。"""
    svc = RobotSessionService(db=MagicMock())

    full_seq = [
        {"step": 1, "actor": "0", "action": "Btn_Throw"},
        {"step": 2, "actor": "1", "action": "Btn_NoAfford"},
        {"step": 3, "actor": "2", "action": "Btn_NoAfford"},
    ]
    state0 = _make_state(
        session_id="s0",
        test_group_id="tg_turn",
        full_play_sequence=full_seq,
        action_queue=[{"step": 1, "command": "Btn_Throw", "cards": ["Card_R7"]}],
        action_index=1,
        execution_steps=[{"step": 1, "before": "{}", "after": "{}", "compare_result": "pass"}],
    )
    state1 = _make_state(
        session_id="s1",
        robot_role_id="1",
        scene_role_id="0",
        device_id="dev1",
        test_group_id="tg_turn",
        full_play_sequence=full_seq,
        action_queue=[{"step": 2, "command": "Btn_NoAfford", "cards": []}],
        action_index=0,
        execution_steps=[],
    )
    state2 = _make_state(
        session_id="s2",
        robot_role_id="2",
        scene_role_id="0",
        device_id="dev2",
        test_group_id="tg_turn",
        full_play_sequence=full_seq,
        action_queue=[{"step": 3, "command": "Btn_NoAfford", "cards": []}],
        action_index=0,
        execution_steps=[],
    )
    _SESSIONS[state0.session_id] = state0
    _SESSIONS[state1.session_id] = state1
    _SESSIONS[state2.session_id] = state2

    body = {
        "robot_role_id": "2",
        "reversal": {
            "action_type": "EVENT_GAME_TURN_START",
            "action_text": "",
            "action_view": "reversal_control",
        },
        "extra": {
            "is_current_turn_role": True,
            "current_turn": "2",
            "robot_role_id": "2",
        },
    }

    try:
        resp = svc.report_perception(state2.session_id, body)
        assert resp.code == 0
        assert resp.data is not None
        assert resp.data.need_action is True
        assert 2 in state2.timeline_skipped_steps
    finally:
        _SESSIONS.pop(state0.session_id, None)
        _SESSIONS.pop(state1.session_id, None)
        _SESSIONS.pop(state2.session_id, None)


def test_report_perception_syncs_hand_from_classified_cards():
    svc = RobotSessionService(db=MagicMock())
    state = _make_state(
        current_hand=["Card_R3", "Card_R4", "Card_R5", "Card_R6"],
        action_queue=[{"step": 4, "command": "Btn_Throw", "cards": ["Card_R5"]}],
    )
    _SESSIONS[state.session_id] = state

    body = {
        "robot_role_id": "0",
        "reversal": {"action_type": "EVENT_GAME_TURN_START"},
        "extra": {
            "is_current_turn_role": True,
            "classified_cards": {"my_hand": ["3", "4", "6"]},
        },
    }

    try:
        resp = svc.report_perception(state.session_id, body)
        assert resp.code == 0
        ranks = {c[6:] if c.startswith("Card_R") else c for c in state.current_hand}
        assert ranks == {"3", "4", "6"}
    finally:
        _SESSIONS.pop(state.session_id, None)


def test_get_next_action_skips_unplayable_throw_after_skip():
    """跳步后手牌已无剧本牌时，应自动跳过该 Throw 并返回下一步。"""
    svc = RobotSessionService(db=MagicMock())
    svc._persist_test_group_progress = AsyncMock()

    state = _make_state(
        current_hand=["Card_R3", "Card_R5", "Card_R6"],
        action_queue=[
            {"step": 4, "command": "Btn_Throw", "cards": ["Card_R4"]},
            {"step": 7, "command": "Btn_Throw", "cards": ["Card_R5"]},
        ],
        action_index=0,
        execution_steps=[{"step": 1, "compare_result": "pass"}],
    )
    _SESSIONS[state.session_id] = state

    try:
        resp = asyncio.run(svc.get_next_action(state.session_id, robot_role_id="0"))
        assert resp.code == 0
        assert resp.data is not None
        assert resp.data.step == 7
        assert state.action_index == 1
        assert len(state.execution_steps) == 2
        assert state.execution_steps[-1]["auto_skipped"] is True
        assert state.execution_steps[-1]["step"] == 4
    finally:
        _SESSIONS.pop(state.session_id, None)


def test_remove_cards_from_hand_accepts_scene_tokens():
    from app.services.robot_session_service import _remove_cards_from_hand

    hand = ["Card_R3", "Card_R4", "Card_R5"]
    remaining = _remove_cards_from_hand(hand, ["4"])
    assert remaining == ["Card_R3", "Card_R5"]
