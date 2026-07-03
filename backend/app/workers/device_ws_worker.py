#!/usr/bin/env python3
"""
独立子进程：engine_core WebSocket 建连 + Robot 会话五阶段状态机。

由 DeviceWsManager 按设备拉起，stdout 输出 JSON 状态行供父进程解析。
流程对齐 backend/docs/robot-rpc-session-README.md
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from typing import Any, Callable

import httpx
from engine_core import cloud_rpa_context
from engine_api.remote.remote_controller import invoke_native_method

# 使 invoke_native_method 能解析 backend/game_hall.game_entry_module
_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from app.workers.robot_session_client import (
    RobotSessionClient,
    envelope_data,
    envelope_ok,
    normalize_robot_rpc,
)
from app.schemas.robot_sessions import ready_game_payload_for_robot
from app.workers.robot_session_runner import (
    DeviceContext,
    PendingSession,
    RobotSessionRunner,
    _extract_screenshot_url,
)
from app.workers.worker_logging import get_worker_log_context, init_worker_logging


def log(event: str, status: str = "", error: str = "", **extra: Any) -> None:
    payload: dict[str, Any] = {"event": event, "status": status, "error": error}
    payload.update(extra)
    print(json.dumps(payload, ensure_ascii=False), flush=True)
    ctx = get_worker_log_context()
    if ctx is not None:
        ctx.log_emit(payload)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="engine_core robot WebSocket worker")
    p.add_argument("--device-id", required=True)
    p.add_argument("--target-id", required=True)
    p.add_argument("--ws-url", required=True)
    p.add_argument("--role", default="robot")
    p.add_argument("--logger-switch", action="store_true")
    p.add_argument("--connect-timeout", type=float, default=30.0)
    p.add_argument(
        "--api-base-url",
        default="http://127.0.0.1:8000/api/v1",
        help="Backend Robot 会话 API 前缀",
    )
    p.add_argument(
        "--pending-poll-sec",
        type=float,
        default=2.0,
        help="无会话时轮询 pending 间隔（秒）",
    )
    p.add_argument(
        "--perception-timeout",
        type=float,
        default=120.0,
        help="wait_for_user_reversal 超时（秒）",
    )
    p.add_argument(
        "--next-round-timeout",
        type=float,
        default=120.0,
        help="POST /next-round 超时（秒，含造牌与落库）",
    )
    p.add_argument(
        "--game-device-id",
        default="",
        help="可选：默认 game_device_id（会话未携带时使用）",
    )
    p.add_argument(
        "--log-dir",
        default="",
        help="日志根目录（默认项目根 logs/）",
    )
    return p.parse_args()


def _pick_pending_session(client: RobotSessionClient, device_id: str) -> PendingSession | None:
    resp = client.list_pending(device_id)
    if not envelope_ok(resp):
        return None
    items = envelope_data(resp) or []
    if not isinstance(items, list) or not items:
        return None

    # 优先处理 enter_game，其次按 phase 推进
    phase_rank = {"enter_game": 0, "init_command": 1, "perception_wait": 2, "action_execute": 3}
    items = sorted(
        [x for x in items if isinstance(x, dict)],
        key=lambda x: phase_rank.get(str(x.get("phase") or "enter_game"), 99),
    )
    row = items[0]
    return PendingSession(
        session_id=str(row.get("session_id") or ""),
        device_id=str(row.get("device_id") or device_id),
        scenario_id=str(row.get("scenario_id") or ""),
        robot_role_id=str(row.get("robot_role_id") or "0"),
        scene_role_id=str(row.get("scene_role_id") or row.get("robot_role_id") or "0"),
        game_device_id=str(row.get("game_device_id") or ""),
        phase=str(row.get("phase") or "enter_game"),
        match_log_dir=str(row.get("match_log_dir") or ""),
    )


def _screenshot_url_from_env(env: dict[str, Any]) -> str:
    """Robot RPC envelope → data.screenshot_url。"""
    data = env.get("data")
    url = _extract_screenshot_url(data) if data is not None else ""
    return url or _extract_screenshot_url(env)


def _report_setup_event(
        client: RobotSessionClient,
        *,
        session_id: str,
        method: str,
        code: int = 0,
        message: str = "ok",
        robot_role_id: str = "",
        device_id: str = "",
        screenshot_url: str = "",
) -> None:
    if not session_id:
        return
    try:
        client.report_setup_event(
            session_id,
            method=method,
            code=code,
            message=message,
            robot_role_id=robot_role_id,
            device_id=device_id,
            screenshot_url=screenshot_url,
        )
    except Exception:
        pass


def _try_enter_game(
        client: RobotSessionClient,
        *,
        device_id: str,
) -> bool:
    """GET /enter-game → invoke_native_method(enter_game_hall, dict) → 上报 init_command。"""
    resp = client.get_enter_game(device_id)
    if not envelope_ok(resp):
        log("invoke", method="enter_game_hall", code=int(resp.get("code") or 2001), message=str(resp.get("message") or "get enter-game failed"))
        return False

    data = envelope_data(resp) or {}
    if not isinstance(data, dict):
        log("invoke", method="enter_game_hall", code=2001, message="enter-game payload missing")
        return False

    sid = str(data.get("session_id") or "")
    if not sid:
        return False

    log("rpc", method="enter_game_hall", cloud_params=data)
    raw = invoke_native_method(
        className="game_hall.game_entry_module",
        methodName="enter_game_hall",
        parameterTypes=["str"],
        params=[json.dumps(data, ensure_ascii=False)],
    )
    env = normalize_robot_rpc(raw)
    log("invoke", method="enter_game_hall", code=env.get("code", 0), message=env.get("message", ""))
    role_id = str(data.get("robot_role_id") or "")
    screenshot_url = _screenshot_url_from_env(env)
    if env.get("code") != 0:
        _report_setup_event(
            client,
            session_id=sid,
            method="enter_game_hall",
            code=int(env.get("code") or 2001),
            message=str(env.get("message") or "enter_game_hall failed"),
            robot_role_id=role_id,
            device_id=device_id,
            screenshot_url=screenshot_url,
        )
        client.report_event(
            sid,
            phase="failed",
            code=2001,
            message=str(env.get("message") or "enter_game_hall failed"),
        )
        return False

    _report_setup_event(
        client,
        session_id=sid,
        method="enter_game_hall",
        code=0,
        message=str(env.get("message") or "ok"),
        robot_role_id=role_id,
        device_id=device_id,
        screenshot_url=screenshot_url,
    )
    report = client.report_event(sid, phase="init_command")
    log("session", session_id=sid, phase="init_command", code=report.get("code", 0), message=report.get("message", ""))
    return envelope_ok(report)


def _wait_for_into_room_turn(
        client: RobotSessionClient,
        *,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
        running: Callable[[], bool],
        poll_sec: float = 0.5,
) -> bool:
    """轮询服务端 into-room-turn，直到轮到本角色进房。"""
    while running():
        resp = client.query_into_room_turn(device_id, robot_role_id)
        if envelope_ok(resp):
            data = envelope_data(resp) or {}
            if isinstance(data, dict) and data.get("can_proceed"):
                return True
        time.sleep(max(0.3, poll_sec))
    return False


def _invoke_into_room(device_id: str, room_id: int) -> dict[str, Any]:
    payload = {"device_id": device_id, "RoomID": int(room_id)}
    log("rpc", method="into_room", cloud_params=payload)
    raw = invoke_native_method(
        className="game_hall.game_entry_module",
        methodName="into_room",
        parameterTypes=["str"],
        params=[json.dumps(payload, ensure_ascii=False)],
    )
    return normalize_robot_rpc(raw)


def _try_into_room_and_mark(
        client: RobotSessionClient,
        *,
        device_id: str,
        robot_role_id: str,
        session_id: str,
        room_id: int,
) -> bool:
    """invoke into_room 成功后标记 into-room-turn，放行下一顺位。"""
    env = _invoke_into_room(device_id, room_id)
    log("invoke", method="into_room", code=env.get("code", 0), message=env.get("message", ""))
    if env.get("code") != 0:
        _report_setup_event(
            client,
            session_id=session_id,
            method="into_room",
            code=int(env.get("code") or 2001),
            message=str(env.get("message") or "into_room failed"),
            robot_role_id=robot_role_id,
            device_id=device_id,
            screenshot_url=_screenshot_url_from_env(env),
        )
        if session_id:
            client.report_event(
                session_id,
                phase="failed",
                code=2001,
                message=str(env.get("message") or "into_room failed"),
            )
        return False

    _report_setup_event(
        client,
        session_id=session_id,
        method="into_room",
        code=0,
        message=str(env.get("message") or "ok"),
        robot_role_id=robot_role_id,
        device_id=device_id,
        screenshot_url=_screenshot_url_from_env(env),
    )
    mark_resp = client.mark_into_room_turn_done(device_id, robot_role_id, session_id)
    log("into_room_turn", device_id=device_id, robot_role_id=robot_role_id, code=mark_resp.get("code", 0), message=mark_resp.get("message", ""), data=envelope_data(mark_resp))
    return envelope_ok(mark_resp)


def _resolve_room_id(client: RobotSessionClient, device_id: str) -> tuple[int | None, str]:
    """从 ready-game 拉取 RoomID 与 session_id（首局 into_room 用）。"""
    resp = client.get_ready_game(device_id, include_room_id=True)
    if not envelope_ok(resp):
        return None, ""
    data = envelope_data(resp) or {}
    if not isinstance(data, dict):
        return None, ""
    sid = str(data.get("session_id") or "")
    room_id = data.get("RoomID")
    try:
        rid = int(room_id) if room_id is not None else None
    except (TypeError, ValueError):
        rid = None
    return rid, sid


def _try_into_room_flow(
        client: RobotSessionClient,
        *,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
        running: Callable[[], bool],
        poll_sec: float = 0.5,
) -> bool:
    """首局专用：等待进房顺位 → into_room → 标记放行下一角色。"""
    if not _wait_for_into_room_turn(
            client,
            device_id=device_id,
            robot_role_id=robot_role_id,
            session_id=session_id,
            running=running,
            poll_sec=poll_sec,
    ):
        return False

    room_id, resolved_sid = _resolve_room_id(client, device_id)
    sid = session_id or resolved_sid
    if room_id is None:
        log("invoke", method="into_room", code=2001, message="RoomID not available")
        if sid:
            client.report_event(
                sid,
                phase="failed",
                code=2001,
                message="RoomID not available for into_room",
            )
        return False

    return _try_into_room_and_mark(
        client,
        device_id=device_id,
        robot_role_id=robot_role_id,
        session_id=sid,
        room_id=room_id,
    )


def _try_ready_game(
        client: RobotSessionClient,
        *,
        device_id: str,
        session_id: str = "",
        include_room_id: bool = False,
) -> bool:
    """GET /ready-game → invoke ready_game → 上报 perception_wait。"""
    resp = client.get_ready_game(
        device_id,
        include_room_id=include_room_id,
        session_id=session_id,
    )
    if not envelope_ok(resp):
        log("invoke", method="ready_game", code=int(resp.get("code") or 2002), message=str(resp.get("message") or "get ready-game failed"))
        return False

    data = envelope_data(resp) or {}
    if not isinstance(data, dict):
        log("invoke", method="ready_game", code=2002, message="ready-game payload missing")
        return False

    sid = str(data.get("session_id") or session_id or "")
    if not sid:
        return False

    rpc_payload = ready_game_payload_for_robot(data, include_room_id=include_room_id)
    log("rpc", method="ready_game", cloud_params=rpc_payload)
    raw = invoke_native_method(
        className="game_hall.game_entry_module",
        methodName="ready_game",
        parameterTypes=["str"],
        params=[json.dumps(rpc_payload, ensure_ascii=False)],
    )
    env = normalize_robot_rpc(raw)
    log("invoke", method="ready_game", code=env.get("code", 0), message=env.get("message", ""))
    role_id = str(data.get("robot_role_id") or "")
    screenshot_url = _screenshot_url_from_env(env)
    if env.get("code") != 0:
        _report_setup_event(
            client,
            session_id=sid,
            method="ready_game",
            code=int(env.get("code") or 2002),
            message=str(env.get("message") or "ready_game failed"),
            robot_role_id=role_id,
            device_id=device_id,
            screenshot_url=screenshot_url,
        )
        client.report_event(
            sid,
            phase="failed",
            code=2002,
            message=str(env.get("message") or "ready_game failed"),
        )
        return False

    _report_setup_event(
        client,
        session_id=sid,
        method="ready_game",
        code=0,
        message=str(env.get("message") or "ok"),
        robot_role_id=role_id,
        device_id=device_id,
        screenshot_url=screenshot_url,
    )
    report = client.report_event(sid, phase="perception_wait")
    log("session", session_id=sid, phase="perception_wait", code=report.get("code", 0), message=report.get("message", ""))
    return envelope_ok(report)


def _invoke_start_next_round_native(
        client: RobotSessionClient,
        *,
        device_id: str,
        match_id: str,
        has_next: bool = True,
        next_session_id: str = "",
        previous_session_id: str = "",
) -> bool:
    """invoke_native_method(start_next_round)：点击继续游戏/快速开始/准备。"""
    log("rpc", method="start_next_round", cloud_params={"device_id": device_id, "match_id": match_id})
    raw = invoke_native_method(
        className="game_hall.game_entry_module",
        methodName="start_next_round",
        parameterTypes=["str", "str"],
        params=[device_id, match_id],
    )
    env = normalize_robot_rpc(raw)
    robot_action = ""
    env_data = env.get("data")
    if isinstance(env_data, dict):
        robot_action = str(env_data.get("action") or "")

    log("invoke", method="start_next_round", code=env.get("code", 0), message=env.get("message", ""), action=robot_action, has_next=has_next, next_session_id=next_session_id, previous_session_id=previous_session_id)
    if env.get("code") != 0:
        if has_next and next_session_id:
            client.report_event(
                next_session_id,
                phase="failed",
                code=2006,
                message=str(env.get("message") or "start_next_round failed"),
            )
        return False
    return True


def _wait_for_next_round_turn(
        client: RobotSessionClient,
        *,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
        running: Callable[[], bool],
        poll_sec: float = 0.5,
) -> bool:
    """轮询服务端 next-round-turn，直到轮到本角色进入下一局。"""
    while running():
        resp = client.query_next_round_turn(device_id, robot_role_id, session_id)
        if envelope_ok(resp):
            data = envelope_data(resp) or {}
            if isinstance(data, dict) and data.get("can_proceed"):
                return True
        time.sleep(max(0.3, poll_sec))
    return False


def _try_start_next_round_http(
        client: RobotSessionClient,
        *,
        device_id: str,
        session_id: str,
) -> tuple[bool, bool, bool, str]:
    """POST /next-round（服务端按 session 判定主角/配角）。返回 (http_ok, wait_gate, has_next, next_session_id)。"""
    try:
        resp = client.start_next_round(session_id, device_id)
    except httpx.TimeoutException:
        log("invoke", method="start_next_round", code=2006, message=f"next-round HTTP timeout after {client.next_round_timeout}s", previous_session_id=session_id)
        return False, False, False, ""
    except httpx.HTTPError as exc:
        log("invoke", method="start_next_round", code=2006, message=f"next-round HTTP error: {exc}", previous_session_id=session_id)
        return False, False, False, ""

    data = envelope_data(resp) if envelope_ok(resp) else {}
    if not isinstance(data, dict):
        data = {}
    has_next = bool(data.get("has_next"))
    next_session_id = str(data.get("next_session_id") or "")
    test_group_completed = bool(data.get("test_group_completed"))

    if not envelope_ok(resp):
        log("invoke", method="start_next_round", code=int(resp.get("code") or 2006), message=str(resp.get("message") or "prepare next round failed"), has_next=has_next, next_session_id=next_session_id, previous_session_id=session_id)
        return True, True, has_next, next_session_id

    if test_group_completed and not has_next:
        log("invoke", method="start_next_round", code=0, message="test group completed, no next round", has_next=False, previous_session_id=session_id)
        return True, False, False, next_session_id

    if not has_next:
        log("invoke", method="start_next_round", code=0, message="next-round deferred, wait turn gate", has_next=False, next_session_id=next_session_id, previous_session_id=session_id)
        return True, True, False, next_session_id

    return True, True, has_next, next_session_id


def _try_start_next_round_and_mark(
        client: RobotSessionClient,
        *,
        device_id: str,
        session_id: str,
        robot_role_id: str,
        has_next: bool,
        next_session_id: str,
) -> bool:
    """invoke start_next_round 成功后标记 next-round-turn，放行下一顺位。"""
    if not _invoke_start_next_round_native(
        client,
        device_id=device_id,
        match_id=session_id,
        has_next=has_next,
        next_session_id=next_session_id,
        previous_session_id=session_id,
    ):
        return False

    mark_resp = client.mark_next_round_turn_done(device_id, robot_role_id, session_id)
    log("next_round_turn", device_id=device_id, robot_role_id=robot_role_id, code=mark_resp.get("code", 0), message=mark_resp.get("message", ""), data=envelope_data(mark_resp))
    return envelope_ok(mark_resp)


def _try_start_next_round_flow(
        client: RobotSessionClient,
        *,
        device_id: str,
        session_id: str,
        robot_role_id: str = "",
        scene_role_id: str = "",
        running: Callable[[], bool],
        poll_sec: float = 0.5,
) -> bool:
    """续局：全员 POST /next-round（服务端判定主角）→ 按 role_id 0→1→2 串行 start_next_round RPC。"""
    role_id = str(robot_role_id or "")

    http_ok, wait_gate, has_next, next_session_id = _try_start_next_round_http(
        client,
        device_id=device_id,
        session_id=session_id,
    )
    if not http_ok:
        return False
    if not wait_gate:
        return True

    if not _wait_for_next_round_turn(
            client,
            device_id=device_id,
            robot_role_id=role_id,
            session_id=session_id,
            running=running,
            poll_sec=poll_sec,
    ):
        return False

    return _try_start_next_round_and_mark(
        client,
        device_id=device_id,
        session_id=session_id,
        robot_role_id=role_id,
        has_next=has_next,
        next_session_id=next_session_id,
    )


def main() -> int:
    args = _parse_args()
    log_ctx = init_worker_logging(
        device_id=args.device_id,
        log_dir=args.log_dir.strip() or None,
    )
    running = True

    def _stop(*_sig: Any) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    device_ctx = DeviceContext(
        device_id=args.device_id,
        target_id=args.target_id,
        ws_url=args.ws_url,
        role=args.role,
        extra={"game_device_id": args.game_device_id.strip()},
    )

    log("status", "connecting")
    log("device", status="registering", device_id=device_ctx.device_id, target_id=device_ctx.target_id, ws_url=device_ctx.ws_url, role=device_ctx.role)

    client = RobotSessionClient(
        args.api_base_url,
        next_round_timeout=args.next_round_timeout,
    )

    try:
        from engine_core.app import async_main_with_websocket

        async_main_with_websocket(
            targetId=args.target_id,
            ws_url=args.ws_url,
            logger_switch=args.logger_switch,
            role=args.role,
        )

        runner = RobotSessionRunner(
            client=client,
            invoke=invoke_native_method,
            emit=log,
            device=device_ctx,
            perception_timeout=args.perception_timeout,
        )

        # 轮询 pending → run_session：init → 感知循环
        active_session_id: str | None = None

        cloud_rpa_context.RPC_TIMEOUT = 30000.0
        cloud_rpa_context.WAIT_TIMEOUT = 30000.0
        cloud_rpa_context.FIND_TIMEOUT = 30000.0

        while running:
            try:
                if not active_session_id:
                    pending = _pick_pending_session(client, device_ctx.device_id)
                    if not pending or not pending.session_id:
                        time.sleep(max(0.5, args.pending_poll_sec))
                        continue

                    if not pending.game_device_id:
                        pending.game_device_id = device_ctx.extra.get("game_device_id", "")

                    # 首局：enter_game → into_room → ready_game
                    if pending.phase == "enter_game":
                        if not _try_enter_game(
                                client,
                                device_id=device_ctx.device_id,
                        ):
                            time.sleep(max(0.5, args.pending_poll_sec))
                            continue
                        if not _try_into_room_flow(
                                client,
                                device_id=device_ctx.device_id,
                                robot_role_id=pending.robot_role_id,
                                session_id=pending.session_id,
                                running=lambda: running,
                                poll_sec=args.pending_poll_sec,
                        ):
                            time.sleep(max(0.5, args.pending_poll_sec))
                            continue
                        if not _try_ready_game(
                                client,
                                device_id=device_ctx.device_id,
                                session_id=pending.session_id,
                                include_room_id=False,
                        ):
                            time.sleep(max(0.5, args.pending_poll_sec))
                            continue
                    # 续局 / 重试：已在房间内，仅 ready_game（不进厅、不进房）
                    elif pending.phase == "init_command":
                        if not _try_ready_game(
                                client,
                                device_id=device_ctx.device_id,
                                session_id=pending.session_id,
                                include_room_id=False,
                        ):
                            time.sleep(max(0.5, args.pending_poll_sec))
                            continue
                    elif pending.phase not in ("perception_wait", "action_execute"):
                        time.sleep(max(0.5, args.pending_poll_sec))
                        continue

                    log("status", "connected")
                    log("device", status="connected", device_id=device_ctx.device_id, target_id=device_ctx.target_id, ws_url=device_ctx.ws_url, role=device_ctx.role, api_base_url=args.api_base_url)
                    active_session_id = pending.session_id
                    log("session", session_id=pending.session_id, phase=pending.phase, code=0, message="session picked", scenario_id=pending.scenario_id, robot_role_id=pending.robot_role_id)
                    log_ctx.begin_session(
                        pending.session_id,
                        scenario_id=pending.scenario_id,
                        robot_role_id=pending.robot_role_id,
                        match_log_dir=pending.match_log_dir,
                    )
                    try:
                        runner.run_session(pending, running=lambda: running)
                    finally:
                        log_ctx.end_session()
                    # 牌局结束：通知 Robot 开下一局场景（后端创建 init_command 续局会话）
                    _try_start_next_round_flow(
                        client,
                        device_id=device_ctx.device_id,
                        session_id=pending.session_id,
                        robot_role_id=pending.robot_role_id,
                        scene_role_id=pending.scene_role_id,
                        running=lambda: running,
                        poll_sec=args.pending_poll_sec,
                    )
                    active_session_id = None
                    continue
                time.sleep(0.2)
            except BaseException as e:
                log("status", str(e))
    except BaseException as exc:
        log("status", "error", str(exc))
    finally:
        log("status", "disconnected")

    return 0


if __name__ == "__main__":
    sys.exit(main())
