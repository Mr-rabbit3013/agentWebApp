"""API 服务日志配置：数据库 / 造牌等业务日志写入 logs/{date}/{HH-MM}/api/。"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from app.core.config import settings
from app.core.log_paths import ensure_log_run_dir, resolve_logs_root

_DB_LOGGERS = (
    "sqlalchemy.engine",
    "sqlalchemy.engine.Engine",
    "sqlalchemy.pool",
    "sqlalchemy.orm",
)

_api_db_logging_configured = False
_api_log_run_dir: str | None = None
_makedeal_logger: logging.Logger | None = None


def _ensure_api_log_dir() -> str:
    global _api_log_run_dir
    logs_root = resolve_logs_root(settings.worker_logs_path)
    if not _api_log_run_dir:
        _api_log_run_dir = ensure_log_run_dir(logs_root)
    api_dir = os.path.join(_api_log_run_dir, "api")
    os.makedirs(api_dir, exist_ok=True)
    return api_dir


def setup_api_makedeal_logging() -> str:
    """造牌请求/响应写入 logs/{date}/{HH-MM}/api/makedeal.log。"""
    global _makedeal_logger
    api_dir = _ensure_api_log_dir()
    log_path = os.path.join(api_dir, "makedeal.log")
    if _makedeal_logger is not None:
        return log_path

    logger = logging.getLogger("app.api.makedeal")
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(formatter)
    handler.setLevel(logging.INFO)
    logger.addHandler(handler)
    _makedeal_logger = logger
    return log_path


def get_makedeal_logger() -> logging.Logger:
    if _makedeal_logger is None:
        setup_api_makedeal_logging()
    assert _makedeal_logger is not None
    return _makedeal_logger


def log_make_deal_request(
    *,
    url: str,
    payload: dict[str, Any],
    context: dict[str, Any] | None = None,
) -> None:
    """记录发牌接口 POST 参数（外部 /api/makedeal/start 或内部转发）。"""
    logger = get_makedeal_logger()
    parts = [f"POST {url}"]
    if context:
        parts.append(f"context={json.dumps(context, ensure_ascii=False, default=str)}")
    parts.append(f"payload={json.dumps(payload, ensure_ascii=False, default=str)}")
    logger.info(" | ".join(parts))


def log_make_deal_response(
    *,
    url: str,
    response: dict[str, Any],
    context: dict[str, Any] | None = None,
    success: bool | None = None,
) -> None:
    logger = get_makedeal_logger()
    parts = [f"POST {url} response"]
    if success is not None:
        parts.append(f"success={success}")
    if context:
        parts.append(f"context={json.dumps(context, ensure_ascii=False, default=str)}")
    parts.append(f"body={json.dumps(response, ensure_ascii=False, default=str)}")
    logger.info(" | ".join(parts))


def setup_api_database_logging() -> str | None:
    """
    配置 SQLAlchemy 日志仅写入 logs/{date}/{HH-MM}/api/database.log。

    须在 create_async_engine 之前调用；配合 engine echo=True 使用。
    """
    global _api_db_logging_configured, _api_log_run_dir
    if _api_db_logging_configured:
        return None

    if not settings.debug:
        return None

    logs_root = resolve_logs_root(settings.worker_logs_path)
    _api_log_run_dir = ensure_log_run_dir(logs_root)
    api_dir = _ensure_api_log_dir()
    log_path = os.path.join(api_dir, "database.log")

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(formatter)
    handler.setLevel(logging.INFO)

    for logger_name in _DB_LOGGERS:
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False

    _api_db_logging_configured = True
    return log_path
