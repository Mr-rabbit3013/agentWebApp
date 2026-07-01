"""续局场景切换后主角/配角绑定测试。"""

from __future__ import annotations

from app.services.robot_session_service import (
    RobotSessionState,
    build_action_queue_for_role,
    build_init_command_for_role,
    _scene_role_id,
)


def _scenario(protagonist: str) -> dict:
    return {
        "protagonist_robot_id": protagonist,
        "play_sequence": [
            {"step": 1, "actor": protagonist, "action": "Btn_Throw", "cards": ["Card_R3"]},
            {"step": 2, "actor": "1" if protagonist == "0" else "0", "action": "Btn_Pass", "cards": []},
        ],
        "robot_script": [
            {"robot_id": protagonist, "step": 1, "command": "Btn_Throw", "cards": ["Card_R3"]},
        ],
    }


def test_init_command_switches_protagonist_between_scenarios():
    """设备固定为 role 0：场景 A 主角、场景 B 配角。"""
    app_ms = {
        "config": {"protagonist_robot_id": "0", "supporting_robot_ids": ["1", "2"]},
        "protagonist_actions": [{"step": 1, "command": "Btn_Ready", "cards": []}],
        "supporting_actions": [{"step": 1, "command": "Btn_Pass", "cards": []}],
    }
    cmd_a = build_init_command_for_role(
        _scenario("0"),
        scene_role_id=_scene_role_id(_scenario("0")),
        robot_role_id="0",
        app_match_setup=app_ms,
    )
    cmd_b = build_init_command_for_role(
        _scenario("1"),
        scene_role_id=_scene_role_id(_scenario("1")),
        robot_role_id="0",
        app_match_setup=app_ms,
    )
    assert cmd_a.role_type == "protagonist"
    assert cmd_a.scene_role_id == "0"
    assert cmd_b.role_type == "supporting"
    assert cmd_b.scene_role_id == "1"
    assert cmd_b.init_actions[0]["command"] == "Btn_Pass"


def test_action_queue_respects_new_protagonist():
    sj_a = _scenario("0")
    sj_b = _scenario("1")
    full = sj_b["play_sequence"]
    q_b = build_action_queue_for_role(sj_b, "0", full_play_sequence=full)
    assert q_b
    assert all(a.get("command") != "Btn_Ready" for a in q_b)
    assert q_b[0]["step"] == 2


def test_pick_ready_game_prefers_session_id():
    from app.services.robot_session_service import RobotSessionService

    svc = RobotSessionService(db=None)  # type: ignore[arg-type]
    old = RobotSessionState(
        session_id="rs_old",
        game_id="rs_old",
        device_id="dev0",
        scenario_id="sc-a",
        robot_role_id="0",
        scene_role_id="0",
        game_device_id="g0",
        app_id="app",
        role_count=3,
        phase="init_command",
        updated_at="2026-01-01T00:00:00+00:00",
    )
    new = RobotSessionState(
        session_id="rs_new",
        game_id="rs_new",
        device_id="dev0",
        scenario_id="sc-b",
        robot_role_id="0",
        scene_role_id="1",
        game_device_id="g0",
        app_id="app",
        role_count=3,
        phase="init_command",
        updated_at="2026-01-02T00:00:00+00:00",
    )
    from app.services import robot_session_service as rss

    rss._SESSIONS["rs_old"] = old
    rss._SESSIONS["rs_new"] = new
    try:
        picked = svc._pick_ready_game_session("dev0", session_id="rs_old")
        assert picked is not None
        assert picked.session_id == "rs_old"
        picked_new = svc._pick_ready_game_session("dev0")
        assert picked_new is not None
        assert picked_new.session_id == "rs_new"
    finally:
        rss._SESSIONS.pop("rs_old", None)
        rss._SESSIONS.pop("rs_new", None)
