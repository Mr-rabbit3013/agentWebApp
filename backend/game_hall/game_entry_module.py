# -*- coding: utf-8 -*-
"""Robot 原生 RPC：进入游戏 / 准备 / 场景动作（invoke_native_method className=game_hall.game_entry_module）。"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

_sessions: dict[str, dict[str, Any]] = {}
_last_session_id = ""
_last_robot_role_id = "0"
_reversal_delay_sec = 0.8


def _log_cloud_params(method: str, params: Any) -> None:
    if isinstance(params, dict):
        text = json.dumps(params, ensure_ascii=False, indent=2)
    else:
        text = json.dumps(params, ensure_ascii=False, default=str)
    print(f"[RPC] {method} | cloud_params=\n{text}", flush=True)


def _ok(data: Any = None, message: str = "ok") -> dict[str, Any]:
    return {"code": 0, "message": message, "data": data}


def _fail(code: int, message: str, data: Any = None) -> dict[str, Any]:
    return {"code": code, "message": message, "data": data}


def _publish_turn_start_if_available(
    *,
    session_id: str,
    robot_role_id: str,
    delay_sec: float,
) -> None:
    """Mock 环境可选上抛 reversal；真实 Robot 无 test 依赖时静默跳过。"""
    try:
        backend_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        test_dir = os.path.join(backend_root, "test")
        if test_dir not in sys.path:
            sys.path.insert(0, test_dir)
        from robot_session_mock.reversal_publisher import publish_turn_start

        publish_turn_start(
            session_id=session_id,
            robot_role_id=robot_role_id,
            delay_sec=delay_sec,
        )
    except ImportError:
        pass


def configure_session_mock(*, reversal_delay_sec: float = 0.8) -> None:
    global _reversal_delay_sec
    _reversal_delay_sec = max(0.1, float(reversal_delay_sec))


def enter_game_hall(context: Any) -> dict[str, Any]:
    """Worker GET /enter-game 下发的 dict，进入游戏大厅。"""
    if isinstance(context, dict):
        _log_cloud_params("enter_game_hall", context)
        session_id = str(context.get("session_id") or "")
        device_id = str(context.get("device_id") or "")
        game_device_id = str(context.get("game_device_id") or device_id)
        return _ok(
            {
                "session_id": session_id,
                "game_device_id": game_device_id,
                "device_id": device_id,
                "entered": True,
                "hall_state": "in_table",
            }
        )

    _log_cloud_params("enter_game_hall", {"game_device_id": str(context or "")})
    return _ok(
        {
            "game_device_id": str(context or ""),
            "entered": True,
            "hall_state": "in_table",
        }
    )


def into_room(context: Any) -> dict[str, Any]:
    """Worker 按顺位进入游戏房间；context 为 {"device_id": "...", "RoomID": 123}。"""
    if not isinstance(context, dict):
        _log_cloud_params("into_room", {"error": "invalid context type", "raw": context})
        return _fail(2001, "into_room expects dict context")

    _log_cloud_params("into_room", context)
    device_id = str(context.get("device_id") or "")
    room_id = context.get("RoomID")
    if room_id is None:
        room_id = context.get("room_id")
    try:
        room_id_int = int(room_id) if room_id is not None else 0
    except (TypeError, ValueError):
        return _fail(2001, "into_room requires valid RoomID")

    if not device_id.strip():
        return _fail(2001, "into_room requires device_id")

    return _ok(
        {
            "device_id": device_id,
            "RoomID": room_id_int,
            "entered": True,
            "room_state": "in_room",
        }
    )


def ready_game(context: Any) -> dict[str, Any]:
    """Worker GET /ready-game 下发的 dict，执行准备游戏。"""
    if not isinstance(context, dict):
        _log_cloud_params("ready_game", {"error": "invalid context type", "raw": context})
        return _fail(2002, "ready_game expects dict context")

    _log_cloud_params("ready_game", context)

    robot_role_id = str(context.get("robot_role_id") or "")
    scene_role_id = str(context.get("scene_role_id") or "")
    init_actions = context.get("init_actions") or []
    action_count = len(init_actions) if isinstance(init_actions, list) else 0

    global _last_session_id, _last_robot_role_id
    _last_robot_role_id = robot_role_id
    if context.get("session_id"):
        _last_session_id = str(context.get("session_id"))

    _publish_turn_start_if_available(
        session_id=_last_session_id,
        robot_role_id=robot_role_id,
        delay_sec=_reversal_delay_sec,
    )

    return _ok(
        {
            "robot_role_id": robot_role_id,
            "scene_role_id": scene_role_id,
            "ready": True,
            "init_actions_applied": action_count,
            "verify_points_passed": list(context.get("verify_points") or [])[:3],
        }
    )


def notify_init_command_ready(session_id: str, robot_role_id: str) -> dict[str, Any]:
    _log_cloud_params(
        "notify_init_command_ready",
        {"session_id": session_id, "robot_role_id": robot_role_id},
    )
    global _last_session_id, _last_robot_role_id
    _last_session_id = str(session_id or "")
    _last_robot_role_id = str(robot_role_id or "0")
    _sessions[_last_session_id] = {
        "session_id": _last_session_id,
        "robot_role_id": _last_robot_role_id,
        "applied": False,
        "action_count": 0,
    }
    return _ok({"ack": True})


def apply_init_command(init_command_json: str) -> dict[str, Any]:
    try:
        init_command = json.loads(init_command_json) if init_command_json else {}
    except json.JSONDecodeError as exc:
        _log_cloud_params("apply_init_command", {"error": str(exc)})
        return _fail(2002, f"invalid init_command json: {exc}")

    session_id = _last_session_id
    robot_role_id = _last_robot_role_id
    if isinstance(init_command, dict):
        robot_role_id = str(init_command.get("robot_role_id") or robot_role_id)

    _log_cloud_params(
        "apply_init_command",
        init_command if isinstance(init_command, dict) else {"raw": init_command},
    )

    state = _sessions.setdefault(
        session_id or "default",
        {"session_id": session_id, "robot_role_id": robot_role_id, "applied": False, "action_count": 0},
    )
    state["applied"] = True
    state["init_command"] = init_command

    _publish_turn_start_if_available(
        session_id=session_id,
        robot_role_id=robot_role_id,
        delay_sec=_reversal_delay_sec,
    )

    return _ok(
        {
            "applied": True,
            "session_id": session_id,
            "verify_points_passed": list(init_command.get("verify_points") or [])[:3]
            if isinstance(init_command, dict)
            else [],
        }
    )


def execute_scene_action(action_payload_json: str) -> dict[str, Any]:
    """阶段 4：出牌/不出。支持 play|pass 新格式与 legacy command/cards 格式。"""
    try:
        payload = json.loads(action_payload_json) if action_payload_json else {}
    except json.JSONDecodeError as exc:
        _log_cloud_params("execute_scene_action", {"error": str(exc)})
        return _fail(2004, f"invalid action payload: {exc}")

    if not isinstance(payload, dict):
        payload = {}

    _log_cloud_params("execute_scene_action", payload)

    session_id = str(payload.get("match_id") or _last_session_id or "")
    device_id = str(payload.get("device_id") or payload.get("game_device_id") or "")
    action_kind = str(payload.get("action") or "").strip().lower()

    if action_kind in ("play", "pass"):
        cards_str = str(payload.get("cards") or "")
        cards_played = [c.strip() for c in cards_str.split(",") if c.strip()] if cards_str else []
        executed = action_kind
        before_snapshot = {
            "ui_state": "before_action",
            "action": executed,
            "cards": cards_played,
            "session_id": session_id,
            "device_id": device_id,
        }
        after_snapshot = {
            "ui_state": "after_action",
            "action": executed,
            "cards_played": cards_played,
            "session_id": session_id,
            "device_id": device_id,
        }
        state = _sessions.setdefault(
            session_id or "default",
            {"session_id": session_id, "robot_role_id": _last_robot_role_id, "applied": False, "action_count": 0},
        )
        state["action_count"] = int(state.get("action_count") or 0) + 1
        _sessions[session_id or "default"] = state

        _publish_turn_start_if_available(
            session_id=session_id,
            robot_role_id=_last_robot_role_id,
            delay_sec=_reversal_delay_sec,
        )
        return _ok(
            {
                "action": executed,
                "cards": cards_str,
                "device_id": device_id,
                "match_id": session_id,
                "before_snapshot": before_snapshot,
                "after_snapshot": after_snapshot,
                "duration_ms": 120,
            }
        )

    # legacy: command + cards[]
    action_id = str(payload.get("action_id") or "")
    command = str(payload.get("command") or "Btn_Pass")
    cards = list(payload.get("cards") or [])
    game_device_id = str(payload.get("game_device_id") or device_id)

    robot_role_id = _last_robot_role_id
    state = _sessions.get(session_id) or {}
    state["action_count"] = int(state.get("action_count") or 0) + 1
    _sessions[session_id] = state

    before_snapshot = {
        "ui_state": "before_action",
        "command": command,
        "cards": cards,
        "session_id": session_id,
        "game_device_id": game_device_id,
    }
    after_snapshot = {
        "ui_state": "after_action",
        "command": command,
        "cards_played": cards,
        "session_id": session_id,
    }

    _publish_turn_start_if_available(
        session_id=session_id,
        robot_role_id=robot_role_id,
        delay_sec=_reversal_delay_sec,
    )

    return _ok(
        {
            "action_id": action_id,
            "executed_command": command,
            "actual_cards": cards,
            "before_snapshot": before_snapshot,
            "after_snapshot": after_snapshot,
            "duration_ms": 120,
        }
    )


def start_next_round(device_id: str, match_id: str = "") -> dict[str, Any]:
    """
    开始下一局：按优先级匹配 UI — 1) 继续游戏 2) 快速开始 3) 准备。

    match_id: 可选对局 ID（上一局 session_id）。
    """
    _log_cloud_params(
        "start_next_round",
        {"device_id": device_id, "match_id": match_id or ""},
    )
    # Mock 默认命中最高优先级按钮
    action = "继续游戏"
    return _ok(
        {
            "action": action,
            "device_id": str(device_id or ""),
            "match_id": str(match_id or ""),
        }
    )


def cancel_event_wait(data: str) -> dict[str, Any]:
    """
    取消心跳线程阻塞，强制进入下一轮 detect_game_perception。

    data: JSON 字符串，如 {"device_id": "<device_id>"}；device_id 不传则取消当前全局心跳等待。
    """
    payload: dict[str, Any] = {}
    if isinstance(data, str) and data.strip():
        try:
            parsed = json.loads(data)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            _log_cloud_params("cancel_event_wait", {"error": "invalid json", "raw": data})
            return _fail(9001, "invalid cancel_event_wait payload")
    elif isinstance(data, dict):
        payload = data

    device_id = str(payload.get("device_id") or "").strip()
    _log_cloud_params("cancel_event_wait", payload or {"device_id": device_id})

    # Mock / 本地无心跳发布者时直接成功，便于联调
    robot_id = device_id or "mock-device"
    return _ok({"robot_id": robot_id}, message="已取消心跳等待")
