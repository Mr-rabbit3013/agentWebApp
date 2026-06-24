"""项目日志目录：logs/{YYYY-MM-DD}/{HH-MM}/..."""

from __future__ import annotations

import os
from datetime import datetime

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_PROJECT_ROOT = os.path.abspath(os.path.join(_BACKEND_ROOT, ".."))


def resolve_logs_root(log_dir: str | None = None) -> str:
    if log_dir and log_dir.strip():
        root = os.path.abspath(log_dir.strip())
    else:
        root = os.path.join(_PROJECT_ROOT, "logs")
    os.makedirs(root, exist_ok=True)
    return root


def make_log_run_dir(logs_root: str, *, at: datetime | None = None) -> str:
    """
    创建并返回当前日志运行目录：logs/{date}/{hour-minute}/。

    同一进程启动时调用一次，后续子目录（workers / sessions / api）均在其下。
    """
    moment = at or datetime.now()
    day = moment.strftime("%Y-%m-%d")
    slot = moment.strftime("%H-%M")
    path = os.path.join(logs_root, day, slot)
    os.makedirs(path, exist_ok=True)
    return path
