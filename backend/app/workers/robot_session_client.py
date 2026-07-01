"""Worker 侧调用 Backend Robot 会话 HTTP 接口（同步 httpx）。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import httpx


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


class RobotSessionClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 30.0,
        next_round_timeout: float | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.next_round_timeout = next_round_timeout if next_round_timeout is not None else max(timeout, 120.0)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        effective_timeout = self.timeout if timeout is None else timeout
        with httpx.Client(timeout=effective_timeout) as client:
            resp = client.request(method, url, params=params, json=json_body)
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                raise ValueError(f"invalid response: {data!r}")
            return data

    def list_pending(self, device_id: str) -> dict[str, Any]:
        return self._request("GET", "/robot-sessions/pending", params={"device_id": device_id})

    def get_enter_game(self, device_id: str) -> dict[str, Any]:
        return self._request("GET", "/robot-sessions/enter-game", params={"device_id": device_id})

    def get_ready_game(
        self,
        device_id: str,
        *,
        include_room_id: bool = False,
        session_id: str = "",
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"device_id": device_id, "include_room_id": include_room_id}
        if session_id.strip():
            params["session_id"] = session_id.strip()
        return self._request(
            "GET",
            "/robot-sessions/ready-game",
            params=params,
        )

    def query_into_room_turn(
        self,
        device_id: str,
        robot_role_id: str,
    ) -> dict[str, Any]:
        return self._request(
            "GET",
            "/robot-sessions/into-room-turn",
            params={"device_id": device_id, "robot_role_id": robot_role_id},
        )

    def mark_into_room_turn_done(
        self,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/robot-sessions/into-room-turn/done",
            json_body={
                "device_id": device_id,
                "robot_role_id": robot_role_id,
                "session_id": session_id,
            },
        )

    def query_next_round_turn(
        self,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "device_id": device_id,
            "robot_role_id": robot_role_id,
        }
        if session_id.strip():
            params["session_id"] = session_id.strip()
        return self._request(
            "GET",
            "/robot-sessions/next-round-turn",
            params=params,
        )

    def mark_next_round_turn_done(
        self,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/robot-sessions/next-round-turn/done",
            json_body={
                "device_id": device_id,
                "robot_role_id": robot_role_id,
                "session_id": session_id,
            },
        )

    def start_next_round(self, session_id: str, device_id: str, *, trigger_make_deal: bool = True) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/robot-sessions/{session_id}/next-round",
            json_body={"device_id": device_id, "trigger_make_deal": trigger_make_deal},
            timeout=self.next_round_timeout,
        )

    def get_status(self, session_id: str) -> dict[str, Any]:
        return self._request("GET", f"/robot-sessions/{session_id}")

    def report_event(
        self,
        session_id: str,
        *,
        phase: str,
        code: int = 0,
        message: str = "ok",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/robot-sessions/{session_id}/events",
            json_body={"phase": phase, "code": code, "message": message},
        )

    def report_setup_event(
        self,
        session_id: str,
        *,
        method: str,
        code: int = 0,
        message: str = "ok",
        robot_role_id: str = "",
        device_id: str = "",
        screenshot_url: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/robot-sessions/{session_id}/setup-events",
            json_body={
                "method": method,
                "code": code,
                "message": message,
                "robot_role_id": robot_role_id,
                "device_id": device_id,
                "screenshot_url": screenshot_url,
            },
        )

    def get_init_command(self, session_id: str, robot_role_id: str) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/robot-sessions/{session_id}/init-command",
            params={"robot_role_id": robot_role_id},
        )

    def report_perception(self, session_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/robot-sessions/{session_id}/perception", json_body=body)

    def get_next_action(self, session_id: str, robot_role_id: str) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/robot-sessions/{session_id}/next-action",
            params={"robot_role_id": robot_role_id},
        )

    def report_action_result(
        self,
        session_id: str,
        action_id: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/robot-sessions/{session_id}/actions/{action_id}/result",
            json_body=body,
        )


def envelope_ok(resp: dict[str, Any]) -> bool:
    return int(resp.get("code", -1)) == 0


def envelope_data(resp: dict[str, Any]) -> Any:
    return resp.get("data")


def normalize_robot_rpc(raw: Any) -> dict[str, Any]:
    """Robot 原生 RPC 返回值 → 统一 envelope。"""
    if isinstance(raw, dict) and "code" in raw:
        return {
            "code": int(raw.get("code", 0)),
            "message": str(raw.get("message") or "ok"),
            "data": raw.get("data"),
        }
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return normalize_robot_rpc(parsed)
        except json.JSONDecodeError:
            pass
    return {"code": 0, "message": "ok", "data": raw}


def build_perception_body(
    *,
    session_id: str,
    robot_role_id: str,
    action_type: str,
    action_text: str,
    action_view: str,
    extra: dict[str, Any],
    raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "robot_role_id": robot_role_id,
        "reversal": {
            "action_type": action_type,
            "action_text": action_text,
            "action_view": action_view,
            "raw": raw or {},
        },
        "extra": extra,
        "observed_at": utcnow_iso(),
    }


def build_action_result_body(
    *,
    robot_role_id: str,
    robot_raw: dict[str, Any],
    before_snapshot: dict[str, Any] | None = None,
    after_snapshot: dict[str, Any] | None = None,
    status: str = "success",
    compare_result: str = "pass",
) -> dict[str, Any]:
    data = robot_raw.get("data") if isinstance(robot_raw.get("data"), dict) else {}
    return {
        "robot_role_id": robot_role_id,
        "status": status,
        "before_snapshot": before_snapshot or {},
        "after_snapshot": after_snapshot or (data.get("after_snapshot") if isinstance(data, dict) else {}) or {},
        "robot_raw": robot_raw,
        "compare_result": compare_result,
    }
