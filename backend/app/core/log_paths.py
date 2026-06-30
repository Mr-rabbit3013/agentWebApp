"""项目日志目录：logs/{YYYY-MM-DD}/{HH-MM}/...（按进程/服务启动时刻固定，不随时钟跨分钟/小时变化）。"""

from __future__ import annotations

import os
from datetime import datetime

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_PROJECT_ROOT = os.path.abspath(os.path.join(_BACKEND_ROOT, ".."))

LOG_RUN_DIR_ENV = "AGENT_WEBAPP_LOG_RUN_DIR"

# logs_root -> 本进程内固定的运行目录（首次 ensure 时按当时时刻生成）
_log_run_dir_cache: dict[str, str] = {}


def resolve_logs_root(log_dir: str | None = None) -> str:
    if log_dir and log_dir.strip():
        root = os.path.abspath(log_dir.strip())
    else:
        root = os.path.join(_PROJECT_ROOT, "logs")
    os.makedirs(root, exist_ok=True)
    return root


def make_log_run_dir(logs_root: str, *, at: datetime | None = None) -> str:
    """按给定时刻创建 logs/{date}/{hour-minute}/（仅内部或测试使用）。"""
    moment = at or datetime.now()
    day = moment.strftime("%Y-%m-%d")
    slot = moment.strftime("%H-%M")
    path = os.path.join(logs_root, day, slot)
    os.makedirs(path, exist_ok=True)
    return path


def ensure_log_run_dir(logs_root: str, *, at: datetime | None = None) -> str:
    """
    返回本进程固定的日志运行目录。

    - 子进程优先读环境变量 AGENT_WEBAPP_LOG_RUN_DIR（与 API 启动时刻一致）
    - 否则首次调用时按当前时刻生成并缓存，后续不再随时间变化
    """
    root = os.path.abspath(logs_root)
    env_path = os.environ.get(LOG_RUN_DIR_ENV, "").strip()
    if env_path:
        env_abs = os.path.abspath(env_path)
        os.makedirs(env_abs, exist_ok=True)
        _log_run_dir_cache[root] = env_abs
        return env_abs

    cached = _log_run_dir_cache.get(root)
    if cached:
        return cached

    path = make_log_run_dir(root, at=at)
    _log_run_dir_cache[root] = path
    return path


def reset_log_run_dir_cache_for_tests() -> None:
    """测试用：清空进程内缓存。"""
    _log_run_dir_cache.clear()
