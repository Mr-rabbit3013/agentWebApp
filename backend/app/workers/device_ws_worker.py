#!/usr/bin/env python3
"""
独立子进程：engine_core WebSocket 建连 + Robot 会话五阶段状态机。

由 DeviceWsManager 按设备拉起，stdout 输出 JSON 状态行供父进程解析。
流程对齐 backend/docs/robot-rpc-session-README.md
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from typing import Any

from app.workers.robot_session_client import RobotSessionClient, envelope_data, envelope_ok
from app.workers.robot_session_runner import DeviceContext, PendingSession, RobotSessionRunner


def _emit(event: str, status: str = "", error: str = "", **extra: Any) -> None:
    payload: dict[str, Any] = {"event": event, "status": status, "error": error}
    payload.update(extra)
    print(json.dumps(payload, ensure_ascii=False), flush=True)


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
        "--game-device-id",
        default="",
        help="可选：默认 game_device_id（会话未携带时使用）",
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
        game_device_id=str(row.get("game_device_id") or ""),
        phase=str(row.get("phase") or "enter_game"),
    )


def main() -> int:
    args = _parse_args()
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

    _emit("status", "connecting")
    _emit(
        "device",
        status="registering",
        device_id=device_ctx.device_id,
        target_id=device_ctx.target_id,
        ws_url=device_ctx.ws_url,
        role=device_ctx.role,
    )

    client = RobotSessionClient(args.api_base_url)
    bridge = None

    try:
        from engine_core.app import async_main_with_websocket
        from engine_api.remote.remote_controller import invoke_native_method
        from app.workers.robot_session_bridge import SessionRemoteBridge

        async_main_with_websocket(
            targetId=args.target_id,
            ws_url=args.ws_url,
            logger_switch=args.logger_switch,
            role=args.role,
        )

        _emit("status", "connected")
        _emit(
            "device",
            status="connected",
            device_id=device_ctx.device_id,
            target_id=device_ctx.target_id,
            ws_url=device_ctx.ws_url,
            role=device_ctx.role,
            api_base_url=args.api_base_url,
        )

        bridge = SessionRemoteBridge()
        runner = RobotSessionRunner(
            client=client,
            invoke=invoke_native_method,
            bridge=bridge,
            emit=_emit,
            device=device_ctx,
            perception_timeout=args.perception_timeout,
        )

        active_session_id: str | None = None

        while running:
            if not active_session_id:
                pending = _pick_pending_session(client, device_ctx.device_id)
                if not pending or not pending.session_id:
                    time.sleep(max(0.5, args.pending_poll_sec))
                    continue

                if not pending.game_device_id:
                    pending.game_device_id = device_ctx.extra.get("game_device_id", "")

                active_session_id = pending.session_id
                _emit(
                    "session",
                    session_id=pending.session_id,
                    phase=pending.phase,
                    code=0,
                    message="session picked",
                    scenario_id=pending.scenario_id,
                    robot_role_id=pending.robot_role_id,
                )
                runner.run_session(pending, running=lambda: running)
                active_session_id = None
                continue

            time.sleep(0.2)

    except BaseException as exc:
        _emit("status", "error", str(exc))
        return 1
    finally:
        if bridge is not None:
            bridge._init_commands.clear()
        _emit("status", "disconnected")

    return 0


if __name__ == "__main__":
    sys.exit(main())
