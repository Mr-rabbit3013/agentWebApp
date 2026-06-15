# -*- coding: utf-8 -*-
"""阶段 2~4：初始化命令与场景动作（Robot 原生 RPC）。"""

from __future__ import annotations

import json
from typing import Any

from robot_session_mock.reversal_publisher import publish_turn_start
from robot_session_mock.rpc_helpers import log_rpc, ok

_sessions: dict[str, dict[str, Any]] = {}
_last_session_id = ""
_last_robot_role_id = "0"
_reversal_delay_sec = 0.8


def configure_session_mock(*, reversal_delay_sec: float = 0.8) -> None:
    global _reversal_delay_sec
    _reversal_delay_sec = max(0.1, float(reversal_delay_sec))


def notify_init_command_ready(session_id: str, robot_role_id: str) -> dict:
    log_rpc("notify_init_command_ready", session_id=session_id, robot_role_id=robot_role_id)
    global _last_session_id, _last_robot_role_id
    _last_session_id = str(session_id or "")
    _last_robot_role_id = str(robot_role_id or "0")
    _sessions[_last_session_id] = {
        "session_id": _last_session_id,
        "robot_role_id": _last_robot_role_id,
        "applied": False,
        "action_count": 0,
    }
    return ok({"ack": True})


def apply_init_command(init_command_json: str) -> dict:
    try:
        init_command = json.loads(init_command_json) if init_command_json else {}
    except json.JSONDecodeError as exc:
        log_rpc("apply_init_command", error=str(exc))
        return {"code": 2002, "message": f"invalid init_command json: {exc}", "data": None}

    session_id = _last_session_id
    robot_role_id = _last_robot_role_id
    if isinstance(init_command, dict):
        robot_role_id = str(init_command.get("robot_role_id") or robot_role_id)

    log_rpc(
        "apply_init_command",
        session_id=session_id,
        robot_role_id=robot_role_id,
        command_type=init_command.get("command_type") if isinstance(init_command, dict) else None,
    )

    state = _sessions.setdefault(
        session_id or "default",
        {"session_id": session_id, "robot_role_id": robot_role_id, "applied": False, "action_count": 0},
    )
    state["applied"] = True
    state["init_command"] = init_command

    publish_turn_start(
        session_id=session_id,
        robot_role_id=robot_role_id,
        delay_sec=_reversal_delay_sec,
    )

    return ok(
        {
            "applied": True,
            "session_id": session_id,
            "verify_points_passed": list(init_command.get("verify_points") or [])[:3]
            if isinstance(init_command, dict)
            else [],
        }
    )


def execute_scene_action(action_payload_json: str) -> dict:
    try:
        payload = json.loads(action_payload_json) if action_payload_json else {}
    except json.JSONDecodeError as exc:
        log_rpc("execute_scene_action", error=str(exc))
        return {"code": 2004, "message": f"invalid action payload: {exc}", "data": None}

    if not isinstance(payload, dict):
        payload = {}

    action_id = str(payload.get("action_id") or "")
    command = str(payload.get("command") or "Btn_Pass")
    cards = list(payload.get("cards") or [])
    game_device_id = str(payload.get("game_device_id") or "")

    log_rpc(
        "execute_scene_action",
        action_id=action_id,
        command=command,
        cards=cards,
        game_device_id=game_device_id,
    )

    session_id = _last_session_id
    robot_role_id = _last_robot_role_id
    state = _sessions.get(session_id) or {}
    state["action_count"] = int(state.get("action_count") or 0) + 1
    _sessions[session_id] = state

    before_snapshot = {
        "ui_state": "before_action",
        "command": command,
        "cards": cards,
        "session_id": session_id,
    }
    after_snapshot = {
        "ui_state": "after_action",
        "command": command,
        "cards_played": cards,
        "session_id": session_id,
    }

    publish_turn_start(
        session_id=session_id,
        robot_role_id=robot_role_id,
        delay_sec=_reversal_delay_sec,
    )

    return ok(
        {
            "action_id": action_id,
            "executed_command": command,
            "actual_cards": cards,
            "before_snapshot": before_snapshot,
            "after_snapshot": after_snapshot,
            "duration_ms": 120,
        }
    )
