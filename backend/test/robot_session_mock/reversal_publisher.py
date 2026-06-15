# -*- coding: utf-8 -*-
"""
Robot 端上抛 reversal_control 事件（对齐 robot-rpc-session-README §7.3.2）。

Worker 子进程通过 wait_for_user_reversal 消费 common_user_reversal_control。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any

METHOD_COMMON_USER_REVERSAL_CONTROL = "common_user_reversal_control"
VIEW_ID_REVERSAL_CONTROL = "reversal_control"
EVENT_GAME_TURN_START = "EVENT_GAME_TURN_START"


def _build_action_id(params: dict[str, Any]) -> str:
    try:
        from auto_engine_client.utils import generate_plugin_code_hash

        seed = f"{METHOD_COMMON_USER_REVERSAL_CONTROL}:{json.dumps(params, ensure_ascii=False, sort_keys=True)}"
        return generate_plugin_code_hash(seed)
    except Exception:
        return uuid.uuid4().hex[:16]


def publish_reversal(
    res_id: str,
    text: str | dict[str, Any],
    *,
    delay_sec: float = 0.8,
    to_client: str = "",
) -> None:
    """
    异步上抛 reversal 事件到已连接的 Worker（WebSocket 广播兜底）。

    :param res_id: 感知类型，如 EVENT_GAME_TURN_START
    :param text: 纯文本或结构化 dict（会 json 序列化）
    :param delay_sec: 延迟秒数，便于 Worker 先进入 wait_for_user_reversal
    :param to_client: Worker topic；未知时传空字符串，由 WS 适配器广播
    """

    def _run() -> None:
        if delay_sec > 0:
            time.sleep(delay_sec)
        text_str = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
        params = {
            "viewId": VIEW_ID_REVERSAL_CONTROL,
            "resId": res_id,
            "text": text_str,
        }
        try:
            from auto_engine_client.communications.websocket_comm_adapter import WebSocketCommunicationAdapter
            from auto_engine_client.models.action_event_model import ActionEventModel

            event = ActionEventModel()
            event.actionId = _build_action_id(params)
            event.data.methodName = METHOD_COMMON_USER_REVERSAL_CONTROL
            event.data.params = params

            adapter = WebSocketCommunicationAdapter.get_instance()
            if not adapter.is_connected():
                print(
                    f"[reversal] 跳过上抛（无 WS 客户端） resId={res_id} text={text_str[:120]}",
                    flush=True,
                )
                return

            from_client = "TP_CHAT_RPA_TASK_CMD/p2p/GID_CHAT_RPA_TASK_CMD@@@robot_mock"
            adapter.publish_message(from_client=from_client, to_client=to_client, proto_model=event)
            print(f"[reversal] 已上抛 resId={res_id} delay={delay_sec}s", flush=True)
        except Exception as exc:
            print(f"[reversal] 上抛失败 resId={res_id}: {exc}", flush=True)

    threading.Thread(target=_run, daemon=True, name=f"reversal-{res_id}").start()


def publish_turn_start(
    *,
    session_id: str = "",
    robot_role_id: str = "0",
    delay_sec: float = 0.8,
    to_client: str = "",
) -> None:
    """模拟「轮到出牌」感知。"""
    payload = {
        "is_current_turn_role": True,
        "current_turn": robot_role_id,
        "robot_role_id": robot_role_id,
        "last_play": [],
        "hands_count": {"0": 17, "1": 17, "2": 17},
        "ui_state": "my_turn",
        "session_id": session_id,
    }
    publish_reversal(
        EVENT_GAME_TURN_START,
        payload,
        delay_sec=delay_sec,
        to_client=to_client,
    )
