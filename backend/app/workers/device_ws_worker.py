#!/usr/bin/env python3
"""
独立子进程：engine_core WebSocket 建连 + 一次性牌局流程调用。

由 DeviceWsManager 按设备拉起，stdout 输出 JSON 状态行供父进程解析。
"""
from __future__ import annotations

import argparse
import json
import signal
import sys
import time


def _emit(event: str, status: str = "", error: str = "") -> None:
    print(
        json.dumps({"event": event, "status": status, "error": error}, ensure_ascii=False),
        flush=True,
    )


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="engine_core robot WebSocket worker")
    p.add_argument("--device-id", required=True)
    p.add_argument("--target-id", required=True)
    p.add_argument("--ws-url", required=True)
    p.add_argument("--role", default="robot")
    p.add_argument("--logger-switch", action="store_true")
    p.add_argument("--connect-timeout", type=float, default=30.0)  # DeviceWsManager 传入，保留兼容
    return p.parse_args()


def main() -> int:
    args = _parse_args()
    running = True

    def _stop(*_sig) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    _emit("status", "connecting")

    try:
        from engine_core.app import async_main_with_websocket
        from engine_api.remote.remote_controller import invoke_native_method

        async_main_with_websocket(
            targetId=args.target_id,
            ws_url=args.ws_url,
            logger_switch=args.logger_switch,
            role=args.role,
        )

        _emit("status", "connected")

        game_device_id = "RFCX60B0LBN"

        # 测试进入牌局
        enter_result = invoke_native_method(
            className="game_hall.game_entry_module",
            methodName="enter_game_hall",
            parameterTypes=["str"],
            params=[game_device_id],
        )
        _emit("invoke", "enter_game_hall", str(enter_result))
        time.sleep(1)

        # 测试地主功能
        bid_result = invoke_native_method(
            className="game_hall.game_entry_module",
            methodName="bid_landlord",
            parameterTypes=["str", "str"],
            params=["pass", game_device_id],
        )
        _emit("invoke", "bid_landlord", str(bid_result))
        time.sleep(12)

        # 测试开启托管
        hosting_result = invoke_native_method(
            className="game_hall.game_entry_module",
            methodName="enable_hosting",
            parameterTypes=["str"],
            params=[game_device_id],
        )
        _emit("invoke", "enable_hosting", str(hosting_result))

        # 一次性流程执行完毕，保持空闲等待
        while running:
            time.sleep(1)

    except BaseException as exc:
        _emit("status", "error", str(exc))
        return 1
    finally:
        _emit("status", "disconnected")

    return 0


if __name__ == "__main__":
    sys.exit(main())
