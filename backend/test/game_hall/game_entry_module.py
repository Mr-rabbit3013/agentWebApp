# -*- coding: utf-8 -*-
"""阶段 1：进入游戏大厅（Robot 原生 RPC）。"""

from __future__ import annotations

from robot_session_mock.rpc_helpers import log_rpc, ok


def enter_game_hall(game_device_id: str) -> dict:
    log_rpc("enter_game_hall", game_device_id=game_device_id)
    return ok(
        {
            "game_device_id": game_device_id,
            "entered": True,
            "hall_state": "in_table",
        }
    )
