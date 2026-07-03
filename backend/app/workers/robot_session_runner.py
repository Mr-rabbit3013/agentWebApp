"""Robot 会话五阶段状态机（Worker 子进程内执行）。"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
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

_log = logging.getLogger(__name__)


EmitFn = Callable[..., None]
InvokeFn = Callable[..., Any]

_PERSIST_EXECUTOR: ThreadPoolExecutor | None = None
_PERSIST_EXECUTOR_LOCK = threading.Lock()
_ACTION_PERSIST_WAIT_SEC = 90.0


def _get_persist_executor() -> ThreadPoolExecutor:
    global _PERSIST_EXECUTOR
    with _PERSIST_EXECUTOR_LOCK:
        if _PERSIST_EXECUTOR is None:
            _PERSIST_EXECUTOR = ThreadPoolExecutor(
                max_workers=4,
                thread_name_prefix="robot-action-persist",
            )
        return _PERSIST_EXECUTOR

# ---- reversal / 游戏感知事件（对齐 Robot 上抛 resId） ----
EVENT_GAME_TURN_START = "EVENT_GAME_TURN_START"
EVENT_GAME_RECOGNITION_ERROR = "EVENT_GAME_RECOGNITION_ERROR"
EVENT_GAME_OVER = "EVENT_GAME_OVER"
EVENT_GAME_HOSTED = "EVENT_GAME_HOSTED"
EVENT_GAME_TABLE_CHANGED = "EVENT_GAME_TABLE_CHANGED"
RES_BUSY = "BUSY"

# Backend next-action command → Robot execute_scene_action play/pass
_PASS_COMMANDS = frozenset(
    {
        "Btn_Pass",
        "Btn_NoAfford",
        "Btn_NoCall",
        "Btn_NotDouble",
        "Btn_NotSuperDouble",
    }
)


# 牌面编码规则（Robot execute_scene_action / detect_game_perception）
# | 编码 | 牌面     |
# | 3~9  | 数字3~9  |
# | X    | 10       |
# | J/Q/K/A/2 | 同左 |
# | L    | 小王     |
# | B    | 大王     |
_SCENE_CARD_RANKS = frozenset({"3", "4", "5", "6", "7", "8", "9", "X", "J", "Q", "K", "A", "2"})
_SCENE_JOKER_TOKENS = frozenset({"L", "B"})


def _perc_data_summary(data: dict[str, Any]) -> str:
    if not data:
        return "empty"
    parts = [
        f"need_action={data.get('need_action')}",
        f"next_phase={data.get('next_phase')}",
        f"is_current_turn_role={data.get('is_current_turn_role')}",
        f"current_turn={data.get('current_turn')}",
    ]
    if data.get("queue_head_step"):
        parts.append(f"queue_head_step={data.get('queue_head_step')}")
    if data.get("waiting_global_step"):
        parts.append(f"waiting_global_step={data.get('waiting_global_step')}")
    if data.get("unplayable_step"):
        parts.append(f"unplayable_step={data.get('unplayable_step')}")
    if data.get("missing_cards"):
        parts.append(f"missing_cards={data.get('missing_cards')}")
    if data.get("fail_reason"):
        parts.append(f"fail_reason={data.get('fail_reason')}")
    return " ".join(parts)


def _json_for_log(value: Any, *, max_len: int = 3000) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        text = repr(value)
    if len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


def _log_turn_start_api(
    step: str,
    *,
    session_id: str,
    robot_role_id: str,
    resp: Any,
) -> None:
    """出牌链路 HTTP/RPC 返回值（完整 envelope，便于 worker 日志排错）。"""
    _log.info(
        "turn_start api %s session=%s role=%s resp=%s",
        step,
        session_id,
        robot_role_id,
        _json_for_log(resp),
    )


def card_enum_to_scene_token(card: str) -> str:
    """Backend Card_* / 牌库 token → Robot 牌面编码（3~9, X, J, Q, K, A, 2, L, B）。"""
    key = (card or "").strip()
    if not key:
        return ""

    if key == "Card_BL":
        return "L"
    if key == "Card_RB":
        return "B"

    if key.startswith("Card_R") or key.startswith("Card_B"):
        rank = key[6:].upper()
        if rank in _SCENE_CARD_RANKS:
            return rank
        return rank

    normalized = key.upper()
    if normalized == "10":
        return "X"
    if normalized in _SCENE_CARD_RANKS or normalized in _SCENE_JOKER_TOKENS:
        return normalized
    if normalized in {"3", "4", "5", "6", "7", "8", "9", "2"}:
        return normalized

    return key


def scene_token_to_card_enum(token: str) -> str:
    """感知牌面编码 → Backend Card 枚举（兜底出牌落库用）。"""
    t = (token or "").strip().upper()
    if t == "L":
        return "Card_BL"
    if t == "B":
        return "Card_RB"
    if t == "X":
        return "Card_RX"
    if t in _SCENE_CARD_RANKS:
        return f"Card_R{t}"
    return f"Card_{t}" if t else "Card_R3"


def perception_my_hand_tokens(event: ReversalEvent) -> list[str]:
    """从 TURN_START 感知 extra 取 my_hand 牌面编码列表。"""
    classified = event.extra.get("classified_cards")
    if not isinstance(classified, dict):
        return []
    my_hand = classified.get("my_hand") or []
    tokens: list[str] = []
    for raw in my_hand:
        token = str(raw).strip().upper()
        if token:
            tokens.append(token)
    return tokens


def first_perception_scene_token(event: ReversalEvent) -> str | None:
    """从 TURN_START 感知 extra 取 my_hand 第一张牌（无则 cards 列表首项）。"""
    tokens = perception_my_hand_tokens(event)
    if tokens:
        return tokens[0]
    raw_cards = event.extra.get("cards") or []
    if raw_cards:
        token = str(raw_cards[0]).strip().upper()
        if token:
            return token
    return None


def random_perception_scene_token(event: ReversalEvent) -> str | None:
    """从 TURN_START 感知 my_hand 随机取一张牌面编码。"""
    tokens = perception_my_hand_tokens(event)
    if not tokens:
        return None
    return random.choice(tokens)


def build_perception_fallback_action(
    session_id: str,
    event: ReversalEvent,
    perc_data: dict[str, Any],
    *,
    token: str | None = None,
    antihost: bool = False,
) -> dict[str, Any] | None:
    """剧本/手牌不一致时，用感知手牌构造兜底出牌动作，避免 TURN_START 空转或托管。"""
    picked = (token or first_perception_scene_token(event) or "").strip().upper()
    if not picked:
        return None
    step = int(
        perc_data.get("queue_head_step")
        or perc_data.get("unplayable_step")
        or 0
    )
    action_id = f"act_{session_id}_step_{step}" if step else f"act_{session_id}_fallback"
    action: dict[str, Any] = {
        "action_id": action_id,
        "step": step,
        "command": "Btn_Throw",
        "cards": [scene_token_to_card_enum(picked)],
        "fallback_from_perception": True,
        "scene_token": picked,
    }
    if antihost:
        action["antihost_from_perception"] = True
    return action


def build_antihost_fallback_action(
    session_id: str,
    event: ReversalEvent,
    perc_data: dict[str, Any],
) -> dict[str, Any] | None:
    """need_action=false 但真实牌桌仍轮到本机时，随机出一张感知手牌以防托管。"""
    token = random_perception_scene_token(event)
    if not token:
        return None
    return build_perception_fallback_action(
        session_id,
        event,
        perc_data,
        token=token,
        antihost=True,
    )


def build_orphan_hand_play_action(
    session_id: str,
    event: ReversalEvent,
) -> dict[str, Any] | None:
    """剧本已无后续步骤但感知仍有手牌时，随机构造一张出牌（仅 RPC，不落库）。"""
    token = random_perception_scene_token(event)
    if not token:
        return None
    return {
        "action_id": f"act_{session_id}_orphan",
        "command": "Btn_Throw",
        "cards": [scene_token_to_card_enum(token)],
        "scene_token": token,
        "orphan_hand_play": True,
    }


def cards_to_scene_encoding(cards: list[str]) -> str:
    """Card 列表 → execute_scene_action 的 cards 字段（逗号分隔编码）。"""
    return ",".join(card_enum_to_scene_token(c) for c in cards if str(c or "").strip())


def build_execute_scene_action_payload(
    action: dict[str, Any],
    *,
    session_id: str,
    device_id: str,
) -> dict[str, Any]:
    """
    Backend GET /next-action → Robot execute_scene_action JSON。

    play: {"action":"play","cards":"3,3,X,K","device_id":"<本机注册 device_id>","match_id":"rs_..."}
    pass: {"action":"pass","device_id":"<本机注册 device_id>","match_id":"rs_..."}

    cards 编码：3~9 / X(10) / J / Q / K / A / 2 / L(小王) / B(大王)
    """
    command = str(action.get("command") or "Btn_Pass")
    cards_raw = action.get("cards") or []
    cards_list = [str(c) for c in cards_raw if c is not None and str(c).strip()]

    device = (device_id or "").strip()
    match_id = session_id.strip()

    is_pass = command in _PASS_COMMANDS or (
        not cards_list and ("Pass" in command or "NoAfford" in command)
    )
    if is_pass:
        return {"action": "pass", "device_id": device, "match_id": match_id}

    return {
        "action": "play",
        "cards": cards_to_scene_encoding(cards_list),
        "device_id": device,
        "match_id": match_id,
    }


@dataclass
class PendingSession:
    session_id: str
    device_id: str
    scenario_id: str
    robot_role_id: str
    scene_role_id: str = ""
    game_device_id: str = ""
    phase: str = "enter_game"
    match_log_dir: str = ""


@dataclass
class DeviceContext:
    device_id: str
    target_id: str
    ws_url: str
    role: str
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReversalEvent:
    """wait_for_user_reversal 解析后的事件。"""

    action_type: str
    action_text: str
    action_view: str
    robot_id: str
    extra: dict[str, Any]
    raw: dict[str, Any]


def string_to_action_type(res_id: str) -> str:
    return str(res_id or "")


def _load_reversal_data(text: str) -> dict[str, Any]:
    """解析 reversal text 字段（JSON 字符串或 dict）。"""
    if not text:
        return {}
    if isinstance(text, dict):
        return text
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _extract_screenshot_url(payload: Any) -> str:
    """从 Robot RPC / reversal 嵌套 JSON 中提取 screenshot_url。"""
    if isinstance(payload, str) and payload.strip():
        if payload.strip().startswith("{"):
            try:
                return _extract_screenshot_url(json.loads(payload))
            except json.JSONDecodeError:
                pass
        if payload.strip().startswith("http"):
            return payload.strip()
        return ""

    if not isinstance(payload, dict):
        return ""

    for key in ("screenshot_url", "screenshot", "image_url", "screen_image"):
        val = payload.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()

    for nested in (
        payload.get("data"),
        payload.get("response"),
        payload.get("value"),
        payload.get("result"),
    ):
        if nested is None:
            continue
        found = _extract_screenshot_url(nested)
        if found:
            return found

    resp = payload.get("response")
    if isinstance(resp, dict):
        data = resp.get("data")
        if isinstance(data, dict):
            found = _extract_screenshot_url(data.get("value") or data)
            if found:
                return found

    return ""


def _build_before_snapshot_from_event(event: ReversalEvent) -> dict[str, Any]:
    """EVENT_GAME_TURN_START 感知图 → 执行前快照。"""
    extra = event.extra if isinstance(event.extra, dict) else {}
    data = _load_reversal_data(event.action_text)
    merged = {**data, **extra}
    screenshot_url = _extract_screenshot_url(merged)
    return {
        "screenshot_url": screenshot_url,
        "event_type": str(merged.get("event_type") or event.action_type or ""),
        "cards": list(merged.get("cards") or []),
        "classified_cards": merged.get("classified_cards") if isinstance(merged.get("classified_cards"), dict) else {},
        "perception": merged,
    }


def _build_after_snapshot_from_execute(exec_env: dict[str, Any]) -> dict[str, Any]:
    """execute_scene_action 返回 → 执行后快照。"""
    data = exec_env.get("data") if isinstance(exec_env.get("data"), dict) else {}
    screenshot_url = _extract_screenshot_url(exec_env) or _extract_screenshot_url(data)
    inner: dict[str, Any] = {}
    if isinstance(data.get("value"), str):
        try:
            parsed = json.loads(data["value"])
            if isinstance(parsed, dict):
                inner = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
        except json.JSONDecodeError:
            inner = {}
    elif isinstance(data, dict):
        inner = data

    return {
        "screenshot_url": screenshot_url,
        "action": str(inner.get("action") or data.get("action") or ""),
        "button_text": str(inner.get("button_text") or ""),
        "coords": inner.get("coords") if isinstance(inner.get("coords"), dict) else {},
        "execute_result": exec_env,
    }


def _parse_reversal_text(text: str) -> dict[str, Any]:
    if not text:
        return {}
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    if isinstance(text, dict):
        return text
    return {}


def wait_reversal_event(*, timeout_seconds: float | None = None) -> ReversalEvent | None:
    """阻塞 wait_for_user_reversal，解析 resId / text / robotId。"""
    from engine_core.engine_bridge_remote.user_reversal_control import wait_for_user_reversal

    user_reversal = wait_for_user_reversal(timeout_seconds=timeout_seconds)
    if not user_reversal:
        return None

    action_type = string_to_action_type(str(user_reversal.get("resId") or ""))
    action_text = str(user_reversal.get("text") or "")
    action_view = str(user_reversal.get("viewId") or "reversal_control")
    robot_id = str(user_reversal.get("robotId") or "")

    extra = _parse_reversal_text(action_text)
    if action_type == EVENT_GAME_TURN_START:
        extra.setdefault("event_type", EVENT_GAME_TURN_START)

    raw = {
        "viewId": user_reversal.get("viewId"),
        "resId": user_reversal.get("resId"),
        "text": user_reversal.get("text"),
        "robotId": user_reversal.get("robotId"),
    }
    return ReversalEvent(
        action_type=action_type,
        action_text=action_text,
        action_view=action_view,
        robot_id=robot_id,
        extra=extra,
        raw=raw if isinstance(raw, dict) else {},
    )


def get_next_reversal_command(*, timeout_seconds: float | None = None) -> tuple[str, str, str, dict[str, Any]]:
    """兼容旧调用：返回 (action_type, action_text, action_view, extra)。"""
    event = wait_reversal_event(timeout_seconds=timeout_seconds)
    if not event:
        return "", "", "", {}
    return event.action_type, event.action_text, event.action_view, event.extra


class RobotSessionRunner:
    def __init__(
        self,
        *,
        client: RobotSessionClient,
        invoke: InvokeFn,
        emit: EmitFn,
        device: DeviceContext,
        perception_timeout: float = 120.0,
    ) -> None:
        self.client = client
        self.invoke = invoke
        self.emit = emit
        self.device = device
        self.perception_timeout = perception_timeout
        self._pending_action_persist: dict[str, Future] = {}
        self._persist_lock = threading.Lock()

    def _wait_pending_action_persist(self, session_id: str, timeout: float = _ACTION_PERSIST_WAIT_SEC) -> None:
        """下一轮出牌前等待上一轮动作结果落库，避免 action_index 与后端不同步。"""
        with self._persist_lock:
            fut = self._pending_action_persist.get(session_id)
        if fut is None or fut.done():
            return
        try:
            fut.result(timeout=timeout)
        except Exception as exc:
            self.emit(
                "session",
                session_id=session_id,
                phase="failed",
                code=5000,
                message=f"action persist wait failed: {exc}",
            )
        finally:
            with self._persist_lock:
                if self._pending_action_persist.get(session_id) is fut:
                    self._pending_action_persist.pop(session_id, None)

    def _submit_action_result_persist(
        self,
        session_id: str,
        action_id: str,
        result_body: dict[str, Any],
        *,
        executed_action: str = "",
    ) -> None:
        """HTTP 上报动作结果（含 DB 落库）放到线程池，不阻塞 Robot 执行线程。"""
        with self._persist_lock:
            prev_to_wait = self._pending_action_persist.get(session_id)

        def _persist_call() -> dict[str, Any]:
            if prev_to_wait is not None and not prev_to_wait.done():
                try:
                    prev_to_wait.result(timeout=_ACTION_PERSIST_WAIT_SEC)
                except Exception:
                    pass
            return self.client.report_action_result(session_id, action_id, result_body)

        fut = _get_persist_executor().submit(_persist_call)

        def _on_done(done_future: Future) -> None:
            try:
                result_resp = done_future.result()
                _log_turn_start_api(
                    "POST /actions/result",
                    session_id=session_id,
                    robot_role_id=str(result_body.get("robot_role_id") or ""),
                    resp=result_resp,
                )
                self.emit(
                    "session",
                    session_id=session_id,
                    phase="action_execute",
                    action_id=action_id,
                    code=result_resp.get("code", 0),
                    message=str(result_resp.get("message") or "persisted"),
                    executed_action=executed_action,
                    async_persist=True,
                )
                if not envelope_ok(result_resp):
                    self.emit(
                        "session",
                        session_id=session_id,
                        phase="failed",
                        code=int(result_resp.get("code") or 2005),
                        message=str(result_resp.get("message") or "report action result failed"),
                        async_persist=True,
                    )
                    return
                result_data = envelope_data(result_resp) or {}
                session_phase = str(result_data.get("session_phase") or "perception_wait")
                if session_phase in ("completed", "failed"):
                    self._report_event(session_id, phase=session_phase)
            except Exception as exc:
                self.emit(
                    "session",
                    session_id=session_id,
                    phase="failed",
                    code=5000,
                    message=f"action persist failed: {exc}",
                    async_persist=True,
                )
            finally:
                with self._persist_lock:
                    if self._pending_action_persist.get(session_id) is done_future:
                        self._pending_action_persist.pop(session_id, None)

        fut.add_done_callback(_on_done)
        with self._persist_lock:
            self._pending_action_persist[session_id] = fut

    def _self_device_id(self) -> str:
        """当前 Worker 注册设备 ID（execute_scene_action 的 device_id，非 game_device_id）。"""
        return (self.device.device_id or "").strip()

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

    def _cancel_event_wait(self, session_id: str) -> bool:
        """
        感知事件处理完成后通知 Robot：取消心跳 wait，进入下一轮 detect_game_perception。

        RPC: game_hall.game_entry_module.cancel_event_wait
        参数: JSON 字符串 {"device_id": "<本机注册 device_id>"}
        """
        device_id = self._self_device_id()
        payload = {"device_id": device_id}
        payload_json = json.dumps(payload, ensure_ascii=False)

        self.emit(
            "rpc",
            method="cancel_event_wait",
            session_id=session_id,
            cloud_params=payload,
        )
        env = self._invoke_rpc(
            class_name="game_hall.game_entry_module",
            method_name="cancel_event_wait",
            parameter_types=["str"],
            params=[payload_json],
            emit_method="cancel_event_wait",
        )
        code = int(env.get("code") or 0)
        if code != 0:
            self.emit(
                "reversal",
                session_id=session_id,
                action_type="cancel_event_wait",
                code=code,
                message=str(env.get("message") or "cancel_event_wait failed"),
            )
            return False
        return True

    def _notify_reversal_handled(self, session_id: str) -> None:
        """reversal 事件业务处理结束后，唤醒心跳线程进入下一轮感知。"""
        self._cancel_event_wait(session_id)

    def run_session(self, pending: PendingSession, *, running: Callable[[], bool]) -> None:
        """阶段 3~5：阻塞等待 reversal 事件，轮到我出牌则取动作并 execute_scene_action。"""
        session_id = pending.session_id
        robot_role_id = pending.robot_role_id

        while running():
            try:
                event = wait_reversal_event(timeout_seconds=self.perception_timeout)
                if event is None:
                    self.emit("reversal", session_id=session_id, code=2003, message="reversal timeout")
                    continue

                res_id = event.action_type
                text = event.action_text
                robot_id = event.robot_id
                self.emit(
                    "reversal",
                    session_id=session_id,
                    action_type=res_id,
                    action_view=event.action_view,
                    robot_id=robot_id,
                    code=0,
                )
                keep_running = True
                if res_id == EVENT_GAME_TURN_START:
                    data = _load_reversal_data(text)
                    cards = data.get("cards", [])
                    screenshot_url = data.get("screenshot_url", "")
                    event.extra.update(data)
                    event.extra["cards"] = cards
                    event.extra["screenshot_url"] = screenshot_url
                    event.extra["is_current_turn_role"] = True
                    event.extra["current_turn"] = robot_role_id
                    event.extra["robot_role_id"] = robot_role_id
                    keep_running = self._handle_turn_start(
                        session_id,
                        robot_role_id,
                        event,
                    )
                    _log.info(
                        "EVENT_GAME_TURN_START handled session=%s role=%s keep_running=%s",
                        session_id,
                        robot_role_id,
                        keep_running,
                    )
                    self._notify_reversal_handled(session_id)
                elif res_id == EVENT_GAME_OVER:
                    keep_running = self._handle_game_over(session_id, robot_role_id, event)
                    self._notify_reversal_handled(session_id)
                    break
                elif res_id == EVENT_GAME_HOSTED:
                    data = _load_reversal_data(text)
                    status = data.get("hosted_status", "")
                    event.extra.update(data)
                    keep_running = self._handle_game_hosted(session_id, event, status=status)

                elif res_id == EVENT_GAME_RECOGNITION_ERROR:
                    data = _load_reversal_data(text)
                    error = data.get("error") or event.action_text
                    screenshot_url = data.get("screenshot_url", "")
                    event.extra.update(data)
                    self.emit(
                        "reversal",
                        session_id=session_id,
                        action_type=res_id,
                        screenshot_url=screenshot_url,
                        code=2003,
                        message=str(error),
                    )
                    keep_running = self._handle_recognition_error(session_id, robot_role_id, event)
                elif res_id == RES_BUSY:
                    message = text.get("message") if isinstance(text, dict) else text
                    self.emit(
                        "reversal",
                        session_id=session_id,
                        action_type=res_id,
                        code=0,
                        message=str(message or "system busy"),
                    )
                else:
                    keep_running = self._handle_generic_perception(session_id, robot_role_id, event)
            except Exception as e:
                self.emit(
                    "run_session_error",
                    session_id=session_id,
                    code=0,
                    message=str(e or "system busy"),
                )
                continue
            time.sleep(0.05)

    def _report_perception_for_event(
        self,
        session_id: str,
        robot_role_id: str,
        event: ReversalEvent,
    ) -> tuple[bool, dict[str, Any]]:
        perc_body = build_perception_body(
            session_id=session_id,
            robot_role_id=robot_role_id,
            action_type=event.action_type,
            action_text=event.action_text,
            action_view=event.action_view,
            extra=event.extra,
            raw=event.raw,
        )
        perc_resp = self.client.report_perception(session_id, perc_body)
        _log_turn_start_api(
            "POST /perception",
            session_id=session_id,
            robot_role_id=robot_role_id,
            resp=perc_resp,
        )
        if not envelope_ok(perc_resp):
            code = perc_resp.get("code", 2003)
            message = str(perc_resp.get("message") or "report perception failed")
            _log.warning(
                "turn_start perception HTTP failed session=%s role=%s action=%s code=%s message=%s",
                session_id,
                robot_role_id,
                event.action_type,
                code,
                message,
            )
            self.emit(
                "session",
                session_id=session_id,
                phase="failed",
                code=code,
                message=message,
            )
            return False, {}
        perc_data = envelope_data(perc_resp) or {}
        _log.info(
            "turn_start perception OK session=%s role=%s action=%s %s",
            session_id,
            robot_role_id,
            event.action_type,
            _perc_data_summary(perc_data),
        )
        return True, perc_data

    def _handle_game_over(self, session_id: str, robot_role_id: str, event: ReversalEvent) -> bool:
        ok, perc_data = self._report_perception_for_event(session_id, robot_role_id, event)
        if not ok:
            return False
        next_phase = str(perc_data.get("next_phase") or "completed")
        self._report_event(session_id, phase=next_phase if next_phase in ("completed", "failed") else "completed")
        self.emit(
            "session",
            session_id=session_id,
            phase="completed",
            code=0,
            message="game over",
        )
        return False

    def _handle_recognition_error(self, session_id: str, robot_role_id: str, event: ReversalEvent) -> bool:
        error = str(event.extra.get("error") or event.action_text or "recognition error")
        self.emit(
            "reversal",
            session_id=session_id,
            action_type=event.action_type,
            code=2003,
            message=error,
        )
        ok, _ = self._report_perception_for_event(session_id, robot_role_id, event)
        return ok

    def _handle_game_hosted(self, session_id: str, event: ReversalEvent, *, status: str = "") -> bool:
        hosted_status = status or str(event.extra.get("hosted_status") or "")
        message = str(event.extra.get("message") or event.action_text or "")
        self.emit(
            "reversal",
            session_id=session_id,
            action_type=event.action_type,
            hosted_status=hosted_status,
            code=0 if hosted_status == "cancelled" else 2003,
            message=message,
        )
        if hosted_status == "error" and event.extra.get("error"):
            self.emit(
                "session",
                session_id=session_id,
                phase="perception_wait",
                code=2003,
                message=str(event.extra.get("error")),
            )
        return True

    def _handle_generic_perception(self, session_id: str, robot_role_id: str, event: ReversalEvent) -> bool:
        ok, perc_data = self._report_perception_for_event(session_id, robot_role_id, event)
        if not ok:
            return False
        next_phase = str(perc_data.get("next_phase") or "perception_wait")
        if next_phase in ("completed", "failed"):
            self._report_event(session_id, phase=next_phase)
            return False
        return True

    def _handle_turn_start(
        self,
        session_id: str,
        robot_role_id: str,
        event: ReversalEvent,
    ) -> bool:
        """
        出牌流程（对齐 mock/tick：感知 → next-action → execute → result）：
        1. POST /robot-sessions/{id}/perception  （等同 mock/perception 正式版）
        2. GET  /robot-sessions/{id}/next-action （mock/tick 取动作）
        3. RPC  execute_scene_action(play|pass)  （Robot 真实出牌）
        4. POST /robot-sessions/{id}/actions/{action_id}/result（线程池异步落库）
        """
        # 等待上一轮动作结果落库完成，避免与 get_next_action 跳步逻辑冲突
        self._wait_pending_action_persist(session_id)
        _log.info(
            "turn_start begin session=%s role=%s event=%s cards=%d",
            session_id,
            robot_role_id,
            event.action_type,
            len(event.extra.get("cards") or []),
        )

        # 1. 上报感知（必须同步：需 need_action / next_phase 才能决定是否出牌）
        ok, perc_data = self._report_perception_for_event(session_id, robot_role_id, event)
        if not ok:
            _log.warning(
                "turn_start exit: perception_not_ok session=%s role=%s",
                session_id,
                robot_role_id,
            )
            return False

        next_phase = str(perc_data.get("next_phase") or "perception_wait")
        need_action = bool(perc_data.get("need_action"))
        if next_phase == "completed":
            _log.info(
                "turn_start exit: next_phase=completed session=%s role=%s %s",
                session_id,
                robot_role_id,
                _perc_data_summary(perc_data),
            )
            self._report_event(session_id, phase="completed")
            return False

        fail_reason = str(perc_data.get("fail_reason") or "")
        if fail_reason or next_phase == "failed":
            if self._try_perception_fallback_play(
                session_id,
                robot_role_id,
                event,
                perc_data,
                reason=fail_reason or next_phase,
            ):
                return True
            if next_phase == "failed":
                _log.warning(
                    "turn_start exit: next_phase=failed session=%s role=%s %s",
                    session_id,
                    robot_role_id,
                    _perc_data_summary(perc_data),
                )
                return False
            _log.info(
                "turn_start exit: unplayable fallback skipped session=%s role=%s %s",
                session_id,
                robot_role_id,
                _perc_data_summary(perc_data),
            )
            return True

        if not need_action:
            if next_phase == "completed":
                if self._try_orphan_hand_play(
                    session_id,
                    robot_role_id,
                    event,
                    reason="script_completed",
                ):
                    return True
            if self._try_antihost_fallback_play(
                session_id,
                robot_role_id,
                event,
                perc_data,
            ):
                return True
            _log.info(
                "turn_start exit: need_action=false session=%s role=%s %s "
                "(skip get_next_action, wait next reversal)",
                session_id,
                robot_role_id,
                _perc_data_summary(perc_data),
            )
            return True

        _log.info(
            "turn_start proceed get_next_action session=%s role=%s %s",
            session_id,
            robot_role_id,
            _perc_data_summary(perc_data),
        )

        # 2. 获取本步应出牌/事件
        action_resp = self.client.get_next_action(session_id, robot_role_id)
        _log_turn_start_api(
            "GET /next-action",
            session_id=session_id,
            robot_role_id=robot_role_id,
            resp=action_resp,
        )
        if not envelope_ok(action_resp):
            code = int(action_resp.get("code", 0))
            message = str(action_resp.get("message") or "get next-action failed")
            if code == 2004:
                if self._try_orphan_hand_play(
                    session_id,
                    robot_role_id,
                    event,
                    reason=message or "no_pending_action",
                ):
                    return True
                _log.info(
                    "turn_start exit: get_next_action code=2004 (no action) session=%s role=%s message=%s",
                    session_id,
                    robot_role_id,
                    message,
                )
                return True
            if self._try_perception_fallback_play(
                session_id,
                robot_role_id,
                event,
                perc_data,
                reason=message,
            ):
                return True
            if code == 2005:
                _log.warning(
                    "turn_start exit: unplayable action (no fallback) session=%s role=%s message=%s",
                    session_id,
                    robot_role_id,
                    message,
                )
                return True
            _log.warning(
                "turn_start exit: get_next_action failed session=%s role=%s code=%s message=%s",
                session_id,
                robot_role_id,
                code,
                message,
            )
            self._report_event(
                session_id,
                phase="perception_wait",
                code=code or 2004,
                message=message,
            )
            return True

        action = envelope_data(action_resp)
        if not action:
            if self._try_perception_fallback_play(
                session_id,
                robot_role_id,
                event,
                perc_data,
                reason="empty next-action data",
            ):
                return True
            _log.info(
                "turn_start exit: get_next_action empty data session=%s role=%s resp=%s",
                session_id,
                robot_role_id,
                json.dumps(action_resp, ensure_ascii=False)[:500],
            )
            return True

        self.emit(
            "session",
            session_id=session_id,
            phase="action_execute",
            code=0,
            message="next-action fetched",
            command=str(action.get("command") or ""),
            cards=action.get("cards") or [],
        )

        # 3~4. 转化 payload → execute_scene_action → report_action_result（device_id=本机注册 ID）
        if not self._execute_action(session_id, robot_role_id, action, event):
            _log.warning(
                "turn_start exit: execute_action failed session=%s role=%s action_id=%s command=%s",
                session_id,
                robot_role_id,
                action.get("action_id"),
                action.get("command"),
            )
            return False

        _log.info(
            "turn_start done session=%s role=%s action_id=%s command=%s",
            session_id,
            robot_role_id,
            action.get("action_id"),
            action.get("command"),
        )
        return True

    def _try_perception_fallback_play(
        self,
        session_id: str,
        robot_role_id: str,
        event: ReversalEvent,
        perc_data: dict[str, Any],
        *,
        reason: str = "",
    ) -> bool:
        """剧本不可出时，用感知 my_hand 首牌兜底出牌，避免 TURN_START 空转。"""
        action = build_perception_fallback_action(session_id, event, perc_data)
        if not action:
            return False
        _log.warning(
            "turn_start perception fallback play session=%s role=%s reason=%s token=%s action_id=%s",
            session_id,
            robot_role_id,
            reason,
            action.get("scene_token"),
            action.get("action_id"),
        )
        return self._execute_action(session_id, robot_role_id, action, event)

    def _try_antihost_fallback_play(
        self,
        session_id: str,
        robot_role_id: str,
        event: ReversalEvent,
        perc_data: dict[str, Any],
    ) -> bool:
        """need_action=false 且真实牌桌仍轮到本机、感知仍有手牌时，随机出牌防托管。"""
        if event.action_type != "EVENT_GAME_TURN_START":
            return False
        if not bool(perc_data.get("is_current_turn_role")):
            return False
        if str(perc_data.get("next_phase") or "") == "completed":
            return False
        if str(perc_data.get("fail_reason") or "").strip():
            return False
        action = build_antihost_fallback_action(session_id, event, perc_data)
        if not action:
            return False
        _log.warning(
            "turn_start antihost fallback play session=%s role=%s token=%s action_id=%s "
            "waiting_global_step=%s queue_head_step=%s",
            session_id,
            robot_role_id,
            action.get("scene_token"),
            action.get("action_id"),
            perc_data.get("waiting_global_step"),
            perc_data.get("queue_head_step"),
        )
        return self._execute_action(session_id, robot_role_id, action, event)

    def _try_orphan_hand_play(
        self,
        session_id: str,
        robot_role_id: str,
        event: ReversalEvent,
        *,
        reason: str = "",
    ) -> bool:
        """剧本已无步骤但感知仍有手牌：随机出牌仅 RPC，不 report 落库。"""
        if event.action_type != "EVENT_GAME_TURN_START":
            return False
        action = build_orphan_hand_play_action(session_id, event)
        if not action:
            return False
        _log.warning(
            "turn_start orphan hand play session=%s role=%s reason=%s token=%s (no result record)",
            session_id,
            robot_role_id,
            reason,
            action.get("scene_token"),
        )
        return self._execute_action(
            session_id,
            robot_role_id,
            action,
            event,
            record_result=False,
        )

    def _execute_action(
        self,
        session_id: str,
        robot_role_id: str,
        action: dict[str, Any],
        event: ReversalEvent | None = None,
        *,
        record_result: bool = True,
    ) -> bool:
        action_id = str(action.get("action_id") or "")
        device_id = self._self_device_id()

        rpc_payload = build_execute_scene_action_payload(
            action,
            session_id=session_id,
            device_id=device_id,
        )
        payload_json = json.dumps(rpc_payload, ensure_ascii=False)

        before_snapshot = _build_before_snapshot_from_event(event) if event else {}
        if isinstance(event, ReversalEvent) and not before_snapshot.get("screenshot_url"):
            before_snapshot["screenshot_url"] = _extract_screenshot_url(event.extra)

        self.emit(
            "rpc",
            method="execute_scene_action",
            session_id=session_id,
            action_id=action_id,
            cloud_params=rpc_payload,
        )

        exec_env = self._invoke_rpc(
            class_name="game_hall.game_entry_module",
            method_name="execute_scene_action",
            parameter_types=["str"],
            params=[payload_json],
            emit_method="execute_scene_action",
        )
        _log_turn_start_api(
            "RPC execute_scene_action",
            session_id=session_id,
            robot_role_id=robot_role_id,
            resp=exec_env,
        )

        exec_data = exec_env.get("data") if isinstance(exec_env.get("data"), dict) else {}
        after_snapshot = _build_after_snapshot_from_execute(exec_env)
        if isinstance(exec_data.get("after_snapshot"), dict) and exec_data.get("after_snapshot"):
            after_snapshot = {**after_snapshot, **exec_data["after_snapshot"]}
        if not after_snapshot.get("screenshot_url"):
            after_snapshot["screenshot_url"] = _extract_screenshot_url(exec_data.get("after_snapshot"))

        result_body = build_action_result_body(
            robot_role_id=robot_role_id,
            robot_raw=exec_env,
            before_snapshot=before_snapshot,
            after_snapshot=after_snapshot,
            status="success" if exec_env.get("code") == 0 else "failed",
            compare_result="pass" if exec_env.get("code") == 0 else "fail",
        )
        if exec_env.get("code") != 0:
            result_body["error"] = str(exec_env.get("message") or "execute failed")

        rpc_failed = int(exec_env.get("code") or 0) != 0
        if record_result:
            self._submit_action_result_persist(
                session_id,
                action_id,
                result_body,
                executed_action=str(rpc_payload.get("action") or ""),
            )
        else:
            self.emit(
                "session",
                session_id=session_id,
                phase="action_execute",
                action_id=action_id,
                code=int(exec_env.get("code") or 0),
                message=str(exec_env.get("message") or "orphan play rpc only"),
                executed_action=str(rpc_payload.get("action") or ""),
                record_result=False,
            )
        if rpc_failed:
            _log.warning(
                "execute_scene_action RPC failed session=%s action_id=%s%s: %s",
                session_id,
                action_id,
                "" if record_result else " (orphan play, no result record)",
                result_body.get("error") or exec_env.get("message"),
            )
        return True
