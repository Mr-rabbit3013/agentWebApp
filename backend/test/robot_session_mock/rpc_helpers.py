# -*- coding: utf-8 -*-
"""Robot RPC 返回 envelope 与入口日志。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def log_rpc(method: str, **kwargs: Any) -> None:
    """RPC 入口打印（对齐 device_ws_worker invoke 事件）。"""
    parts = [f"[RPC] {method}"]
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
            if len(text) > 240:
                text = text[:240] + "..."
            parts.append(f"{key}={text}")
        else:
            parts.append(f"{key}={value}")
    print(" | ".join(parts), flush=True)


def ok(data: Any = None, message: str = "ok") -> dict[str, Any]:
    return {"code": 0, "message": message, "data": data}


def fail(code: int, message: str, data: Any = None) -> dict[str, Any]:
    return {"code": code, "message": message, "data": data}
