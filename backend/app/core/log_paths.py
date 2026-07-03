"""项目日志目录。

- 服务进程：logs/{YYYY-MM-DD}/service/（API、worker 进程级日志，按日固定）
- 对局：logs/{YYYY-MM-DD}/{HH-MM-SS}_{slug}/match.log（按对局开始时刻命名）
"""

from __future__ import annotations

import os
import re
from datetime import datetime

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_PROJECT_ROOT = os.path.abspath(os.path.join(_BACKEND_ROOT, ".."))

LOG_RUN_DIR_ENV = "AGENT_WEBAPP_LOG_RUN_DIR"
MATCH_LOG_FILENAME = "match.log"

_SAFE_SLUG = re.compile(r"[^\w.\-]+", re.UNICODE)

# logs_root -> 本进程内固定的服务日志目录
_log_run_dir_cache: dict[str, str] = {}


def resolve_logs_root(log_dir: str | None = None) -> str:
    if log_dir and log_dir.strip():
        root = os.path.abspath(log_dir.strip())
    else:
        root = os.path.join(_PROJECT_ROOT, "logs")
    os.makedirs(root, exist_ok=True)
    return root


def _sanitize_slug(slug: str, *, max_len: int = 48) -> str:
    cleaned = _SAFE_SLUG.sub("_", (slug or "").strip())
    if not cleaned:
        return "round"
    return cleaned[:max_len]


def make_service_log_dir(logs_root: str, *, at: datetime | None = None) -> str:
    """logs/{date}/service/"""
    moment = at or datetime.now()
    day = moment.strftime("%Y-%m-%d")
    path = os.path.join(logs_root, day, "service")
    os.makedirs(path, exist_ok=True)
    return path


def make_match_log_dir(
    logs_root: str,
    *,
    slug: str,
    at: datetime | None = None,
) -> str:
    """logs/{date}/{HH-MM-SS}_{slug}/"""
    moment = at or datetime.now()
    day = moment.strftime("%Y-%m-%d")
    folder = f"{moment.strftime('%H-%M-%S')}_{_sanitize_slug(slug)}"
    path = os.path.join(logs_root, day, folder)
    os.makedirs(path, exist_ok=True)
    return path


def make_log_run_dir(logs_root: str, *, at: datetime | None = None) -> str:
    """兼容旧名：返回服务日志目录 logs/{date}/service/。"""
    return make_service_log_dir(logs_root, at=at)


def ensure_log_run_dir(logs_root: str, *, at: datetime | None = None) -> str:
    """
    返回本进程固定的服务日志目录 logs/{date}/service/。

    - 子进程优先读环境变量 AGENT_WEBAPP_LOG_RUN_DIR
    - 否则首次调用时按当前日期生成并缓存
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

    path = make_service_log_dir(root, at=at)
    _log_run_dir_cache[root] = path
    return path


def reset_log_run_dir_cache_for_tests() -> None:
    """测试用：清空进程内缓存。"""
    _log_run_dir_cache.clear()
