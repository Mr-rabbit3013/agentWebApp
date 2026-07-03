"""API 请求/响应日志中间件测试。"""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.core.logging_config as logging_config_module
from app.core.api_request_logging import _safe_body_preview, api_request_logging_middleware
from app.core.log_paths import make_service_log_dir, reset_log_run_dir_cache_for_tests
from app.core.logging_config import setup_api_request_logging


def _close_api_request_logger() -> None:
    logger = logging_config_module._api_request_logger
    if logger is None:
        return
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
    logging_config_module._api_request_logger = None


def test_safe_body_preview_json():
    raw = b'{"a": 1}'
    assert _safe_body_preview(raw) == '{"a": 1}'


def test_safe_body_preview_skips_multipart():
    assert "omitted" in _safe_body_preview(b"abc", content_type="multipart/form-data; boundary=x")


def test_api_request_logging_middleware_writes_api_log():
    with tempfile.TemporaryDirectory() as tmp:
        reset_log_run_dir_cache_for_tests()
        logging_config_module._api_log_run_dir = make_service_log_dir(
            tmp,
            at=datetime(2026, 7, 3, 15, 53, 0),
        )
        logging_config_module._api_request_logger = None
        log_path = setup_api_request_logging()

        app = FastAPI()

        @app.middleware("http")
        async def _wrap(request, call_next):
            return await api_request_logging_middleware(request, call_next)

        @app.post("/api/v1/demo")
        async def demo(body: dict):
            return {"echo": body.get("name")}

        client = TestClient(app)
        resp = client.post("/api/v1/demo", json={"name": "test"})
        assert resp.status_code == 200
        assert resp.json() == {"echo": "test"}

        for handler in list(logging.getLogger("app.api.request").handlers):
            handler.flush()

        assert os.path.isfile(log_path)
        text = open(log_path, encoding="utf-8").read()
        assert "POST /api/v1/demo" in text
        assert '"name": "test"' in text
        assert '"echo": "test"' in text
        assert "status=200" in text

        _close_api_request_logger()
        reset_log_run_dir_cache_for_tests()
        logging_config_module._api_log_run_dir = None
