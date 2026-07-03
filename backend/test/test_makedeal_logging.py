"""造牌 API 日志写入 logs/.../api/makedeal.log 测试。"""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import datetime

from app.core.log_paths import make_service_log_dir, reset_log_run_dir_cache_for_tests
from app.core.logging_config import (
    log_make_deal_request,
    setup_api_makedeal_logging,
)
import app.core.logging_config as logging_config_module


def _close_makedeal_logger() -> None:
    logger = logging_config_module._makedeal_logger
    if logger is None:
        return
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
    logging_config_module._makedeal_logger = None


def test_makedeal_log_writes_payload_to_api_dir():
    with tempfile.TemporaryDirectory() as tmp:
        reset_log_run_dir_cache_for_tests()
        logging_config_module._api_log_run_dir = make_service_log_dir(
            tmp,
            at=datetime(2026, 7, 1, 11, 23, 0),
        )
        logging_config_module._makedeal_logger = None

        log_path = setup_api_makedeal_logging()
        assert log_path.endswith(os.path.join("api", "makedeal.log"))
        assert "2026-07-01" in log_path
        assert "service" in log_path

        payload = {"Chair0": "1|2|3", "Banker": 0, "Total": "1|2|3"}
        log_make_deal_request(
            url="http://127.0.0.1:5000/api/makedeal/start",
            payload=payload,
            context={"source": "test", "test_scenario_id": "sc-1"},
        )

        _close_makedeal_logger()

        assert os.path.isfile(log_path)
        text = open(log_path, encoding="utf-8").read()
        assert "Chair0" in text
        assert "sc-1" in text
        assert "makedeal/start" in text

        reset_log_run_dir_cache_for_tests()
        logging_config_module._api_log_run_dir = None
