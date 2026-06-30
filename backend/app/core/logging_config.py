"""API 服务日志配置：将 SQLAlchemy 数据库操作写入 logs/，不输出到控制台。"""

from __future__ import annotations

import logging
import os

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
    api_dir = os.path.join(_api_log_run_dir, "api")
    os.makedirs(api_dir, exist_ok=True)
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
