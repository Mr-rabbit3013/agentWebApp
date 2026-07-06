"""API 服务日志：数据库 / 造牌等写入 logs/{date}/service/api/；对局事件写入 match.log。"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

from app.core.config import settings
from app.core.log_paths import ensure_log_run_dir, resolve_logs_root
from app.core.match_logging import append_match_event, get_round_log_dir

_DB_LOGGERS = (
    "sqlalchemy.engine",
    "sqlalchemy.engine.Engine",
    "sqlalchemy.pool",
    "sqlalchemy.orm",
)

_api_db_logging_configured = False
_api_log_run_dir: str | None = None
_makedeal_logger: logging.Logger | None = None
_api_request_logger: logging.Logger | None = None
_llm_logger: logging.Logger | None = None

_LLM_LOG_NAME = "app.llm"
_LLM_LOG_FORMAT = "%(asctime)s [LLM] %(levelname)s %(message)s"


def _ensure_api_log_dir() -> str:
    global _api_log_run_dir
    logs_root = resolve_logs_root(settings.worker_logs_path)
    if not _api_log_run_dir:
        _api_log_run_dir = ensure_log_run_dir(logs_root)
    api_dir = os.path.join(_api_log_run_dir, "api")
    os.makedirs(api_dir, exist_ok=True)
    return api_dir


def setup_api_makedeal_logging() -> str:
    """造牌请求/响应写入 logs/{date}/service/api/makedeal.log。"""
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


def setup_api_request_logging() -> str:
    """所有 /api HTTP 接口入参/返回写入 logs/{date}/service/api/api.log。"""
    global _api_request_logger
    api_dir = _ensure_api_log_dir()
    log_path = os.path.join(api_dir, "api.log")
    if _api_request_logger is not None:
        return log_path

    logger = logging.getLogger("app.api.request")
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(formatter)
    handler.setLevel(logging.INFO)
    logger.addHandler(handler)
    _api_request_logger = logger
    return log_path


def get_api_request_logger() -> logging.Logger:
    if _api_request_logger is None:
        setup_api_request_logging()
    assert _api_request_logger is not None
    return _api_request_logger


def setup_llm_logging() -> str:
    """
    LLM 调用日志：同时输出到控制台与 logs/{date}/service/api/llm.log。
    """
    global _llm_logger
    api_dir = _ensure_api_log_dir()
    log_path = os.path.join(api_dir, "llm.log")
    if _llm_logger is not None:
        return log_path

    logger = logging.getLogger(_LLM_LOG_NAME)
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter(_LLM_LOG_FORMAT)

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    console.setLevel(logging.INFO)
    logger.addHandler(console)

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)
    logger.addHandler(file_handler)

    _llm_logger = logger
    logger.info("LLM logging initialized -> console + %s", log_path)
    return log_path


def get_llm_logger() -> logging.Logger:
    if _llm_logger is None:
        setup_llm_logging()
    assert _llm_logger is not None
    return _llm_logger


def _append_makedeal_to_match_log(message: str, context: dict[str, Any] | None) -> None:
    if not context:
        return
    gid = str(context.get("test_group_id") or "").strip()
    if not gid:
        return
    scenario_index = context.get("scenario_index")
    deal_round_index = context.get("deal_round_index")
    log_dir = ""
    if scenario_index is not None and deal_round_index is not None:
        log_dir = get_round_log_dir(gid, int(scenario_index), int(deal_round_index))
    if not log_dir:
        log_dir = str(context.get("match_log_dir") or "").strip()
    if log_dir:
        append_match_event(log_dir, message, source="makedeal", level="INFO")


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
    line = " | ".join(parts)
    logger.info(line)
    _append_makedeal_to_match_log(line, context)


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
    line = " | ".join(parts)
    logger.info(line)
    _append_makedeal_to_match_log(line, context)


def setup_api_database_logging() -> str | None:
    """
    配置 SQLAlchemy 日志仅写入 logs/{date}/service/api/database.log。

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
