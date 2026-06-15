"""Robot 会话五阶段状态机（Worker 子进程内执行）。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from app.workers.robot_session_client import (
    RobotSessionClient,
    build_action_result_body,
    build_perception_body,
    envelope_data,
    envelope_ok,
    normalize_robot_rpc,
)


EmitFn = Callable[..., None]
InvokeFn = Callable[..., Any]


@dataclass
class PendingSession:
    session_id: str
    device_id: str
    scenario_id: str
    robot_role_id: str
    game_device_id: str
    phase: str = "enter_game"


@dataclass
class DeviceContext:
    device_id: str
    target_id: str
    ws_url: str
    role: str
    extra: dict[str, Any] = field(default_factory=dict)


def string_to_action_type(res_id: str) -> str:
    return str(res_id or "")


def get_next_reversal_command(*, timeout_seconds: float | None = None) -> tuple[str, str, str, dict[str, Any]]:
    """对齐 README §7.3.3：阻塞 wait_for_user_reversal 并解析。"""
    from engine_core.engine_bridge_remote.user_reversal_control import wait_for_user_reversal

    user_reversal = wait_for_user_reversal(timeout_seconds=timeout_seconds)
    if not user_reversal:
        return "", "", "", {}

    action_type = string_to_action_type(str(user_reversal.get("resId") or ""))
    action_text = str(user_reversal.get("text") or "")
    action_view = str(user_reversal.get("viewId") or "reversal_control")

    extra: dict[str, Any] = {}
    if action_text.startswith("{"):
        try:
            extra = json.loads(action_text)
        except json.JSONDecodeError:
            pass

    raw = {
        "viewId": user_reversal.get("viewId"),
        "resId": user_reversal.get("resId"),
        "text": user_reversal.get("text"),
    }
    return action_type, action_text, action_view, extra if isinstance(extra, dict) else {}


class RobotSessionRunner:
    def __init__(
        self,
        *,
        client: RobotSessionClient,
        invoke: InvokeFn,
        bridge: Any,
        emit: EmitFn,
        device: DeviceContext,
        perception_timeout: float = 120.0,
    ) -> None:
        self.client = client
        self.invoke = invoke
        self.bridge = bridge
        self.emit = emit
        self.device = device
        self.perception_timeout = perception_timeout

    def _invoke_rpc(
        self,
        *,
        class_name: str,
        method_name: str,
        parameter_types: list[str],
        params: list[Any],
        emit_method: str,
    ) -> dict[str, Any]:
        raw = self.invoke(
            className=class_name,
            methodName=method_name,
            parameterTypes=parameter_types,
            params=params,
        )
        env = normalize_robot_rpc(raw)
        self.emit(
            "invoke",
            method=emit_method,
            code=env.get("code", 0),
            message=env.get("message", ""),
        )
        return env

    def _report_event(self, session_id: str, *, phase: str, code: int = 0, message: str = "ok") -> bool:
        resp = self.client.report_event(session_id, phase=phase, code=code, message=message)
        self.emit(
            "session",
            session_id=session_id,
            phase=phase,
            code=resp.get("code", 0),
            message=resp.get("message", ""),
        )
        return envelope_ok(resp)

    def run_session(self, pending: PendingSession, *, running: Callable[[], bool]) -> None:
        session_id = pending.session_id
        robot_role_id = pending.robot_role_id
        game_device_id = pending.game_device_id or self.device.extra.get("game_device_id", "")

        phase = pending.phase or "enter_game"
        if phase == "enter_game":
            if not self._phase_enter_game(session_id, game_device_id):
                return
            phase = "init_command"

        if phase in ("init_command", "enter_game"):
            if not self._phase_init(session_id, robot_role_id):
                return
            phase = "perception_wait"

        if phase not in ("completed", "failed"):
            self._phase_loop(session_id, robot_role_id, game_device_id, running=running)

    def _phase_enter_game(self, session_id: str, game_device_id: str) -> bool:
        if not game_device_id:
            self._report_event(session_id, phase="failed", code=2001, message="missing game_device_id")
            return False

        env = self._invoke_rpc(
            class_name="game_hall.game_entry_module",
            method_name="enter_game_hall",
            parameter_types=["str"],
            params=[game_device_id],
            emit_method="enter_game_hall",
        )
        if env.get("code") != 0:
            self._report_event(
                session_id,
                phase="failed",
                code=2001,
                message=str(env.get("message") or "enter_game_hall failed"),
            )
            return False

        return self._report_event(session_id, phase="init_command")

    def _phase_init(self, session_id: str, robot_role_id: str) -> bool:
        resp = self.client.get_init_command(session_id, robot_role_id)
        if not envelope_ok(resp):
            self._report_event(
                session_id,
                phase="failed",
                code=int(resp.get("code") or 2002),
                message=str(resp.get("message") or "get init-command failed"),
            )
            return False

        data = envelope_data(resp) or {}
        init_command = data.get("init_command")
        if not isinstance(init_command, dict):
            self._report_event(session_id, phase="failed", code=2002, message="init_command missing")
            return False

        self.bridge.set_init_command(session_id, init_command)

        notify_env = self._invoke_rpc(
            class_name="game_hall.session_module",
            method_name="notify_init_command_ready",
            parameter_types=["str", "str"],
            params=[session_id, robot_role_id],
            emit_method="notify_init_command_ready",
        )
        if notify_env.get("code") != 0:
            self.bridge.clear_init_command(session_id)
            self._report_event(
                session_id,
                phase="failed",
                code=2002,
                message=str(notify_env.get("message") or "notify_init_command_ready failed"),
            )
            return False

        apply_env = self._invoke_rpc(
            class_name="game_hall.session_module",
            method_name="apply_init_command",
            parameter_types=["str"],
            params=[json.dumps(init_command, ensure_ascii=False)],
            emit_method="apply_init_command",
        )
        self.bridge.clear_init_command(session_id)

        if apply_env.get("code") != 0:
            self._report_event(
                session_id,
                phase="failed",
                code=2002,
                message=str(apply_env.get("message") or "apply_init_command failed"),
            )
            return False

        return self._report_event(session_id, phase="perception_wait")

    def _phase_loop(
        self,
        session_id: str,
        robot_role_id: str,
        game_device_id: str,
        *,
        running: Callable[[], bool],
    ) -> None:
        while running():
            action_type, action_text, action_view, extra = get_next_reversal_command(
                timeout_seconds=self.perception_timeout,
            )
            if not action_type and not action_text:
                self.emit("reversal", session_id=session_id, code=2003, message="reversal timeout")
                continue

            self.emit(
                "reversal",
                session_id=session_id,
                action_type=action_type,
                action_view=action_view,
                code=0,
            )

            perc_body = build_perception_body(
                session_id=session_id,
                robot_role_id=robot_role_id,
                action_type=action_type,
                action_text=action_text,
                action_view=action_view,
                extra=extra,
                raw={"viewId": action_view, "resId": action_type, "text": action_text},
            )
            perc_resp = self.client.report_perception(session_id, perc_body)
            if not envelope_ok(perc_resp):
                self.emit(
                    "session",
                    session_id=session_id,
                    phase="failed",
                    code=perc_resp.get("code", 2003),
                    message=perc_resp.get("message", ""),
                )
                return

            perc_data = envelope_data(perc_resp) or {}
            next_phase = str(perc_data.get("next_phase") or "perception_wait")
            if next_phase == "completed":
                self.emit("session", session_id=session_id, phase="completed", code=0)
                return
            if next_phase == "failed":
                return

            if not perc_data.get("need_action"):
                continue

            action_resp = self.client.get_next_action(session_id, robot_role_id)
            if not envelope_ok(action_resp):
                if int(action_resp.get("code", 0)) == 2004:
                    continue
                self._report_event(
                    session_id,
                    phase="failed",
                    code=int(action_resp.get("code") or 2004),
                    message=str(action_resp.get("message") or "get next-action failed"),
                )
                return

            action = envelope_data(action_resp)
            if not action:
                continue

            action_id = str(action.get("action_id") or "")
            command = str(action.get("command") or "Btn_Pass")
            cards = list(action.get("cards") or [])
            event = action.get("event") if isinstance(action.get("event"), dict) else {}

            payload = json.dumps(
                {
                    "action_id": action_id,
                    "command": command,
                    "cards": cards,
                    "event": event,
                    "game_device_id": game_device_id or action.get("game_device_id") or "",
                },
                ensure_ascii=False,
            )
            exec_env = self._invoke_rpc(
                class_name="game_hall.session_module",
                method_name="execute_scene_action",
                parameter_types=["str"],
                params=[payload],
                emit_method="execute_scene_action",
            )

            exec_data = exec_env.get("data") if isinstance(exec_env.get("data"), dict) else {}
            result_body = build_action_result_body(
                robot_role_id=robot_role_id,
                robot_raw=exec_env,
                before_snapshot=exec_data.get("before_snapshot") if isinstance(exec_data.get("before_snapshot"), dict) else {},
                after_snapshot=exec_data.get("after_snapshot") if isinstance(exec_data.get("after_snapshot"), dict) else {},
                status="success" if exec_env.get("code") == 0 else "failed",
                compare_result="pass" if exec_env.get("code") == 0 else "fail",
            )
            if exec_env.get("code") != 0:
                result_body["error"] = str(exec_env.get("message") or "execute failed")

            result_resp = self.client.report_action_result(session_id, action_id, result_body)
            self.emit(
                "session",
                session_id=session_id,
                phase="action_execute",
                action_id=action_id,
                code=result_resp.get("code", 0),
                message=result_resp.get("message", ""),
            )

            if not envelope_ok(result_resp):
                return

            result_data = envelope_data(result_resp) or {}
            session_phase = str(result_data.get("session_phase") or "perception_wait")
            if session_phase in ("completed", "failed"):
                self.emit("session", session_id=session_id, phase=session_phase, code=0)
                return

            time.sleep(0.05)
