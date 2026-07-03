"""日志运行目录固定于进程启动时刻。"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime

from app.core.log_paths import (
    LOG_RUN_DIR_ENV,
    ensure_log_run_dir,
    make_service_log_dir,
    reset_log_run_dir_cache_for_tests,
)


def test_ensure_log_run_dir_cached_per_process():
    reset_log_run_dir_cache_for_tests()
    with tempfile.TemporaryDirectory() as tmp:
        t0 = datetime(2026, 6, 29, 13, 37, 0)
        t1 = datetime(2026, 6, 29, 14, 5, 0)
        first = ensure_log_run_dir(tmp, at=t0)
        second = ensure_log_run_dir(tmp, at=t1)
        assert first == second
        assert first.endswith(os.path.join("2026-06-29", "service"))


def test_ensure_log_run_dir_honors_env_from_parent():
    reset_log_run_dir_cache_for_tests()
    with tempfile.TemporaryDirectory() as tmp:
        parent_slot = make_service_log_dir(tmp, at=datetime(2026, 6, 29, 9, 15, 0))
        old = os.environ.get(LOG_RUN_DIR_ENV)
        os.environ[LOG_RUN_DIR_ENV] = parent_slot
        try:
            reset_log_run_dir_cache_for_tests()
            child = ensure_log_run_dir(tmp, at=datetime(2026, 6, 29, 10, 0, 0))
            assert child == parent_slot
        finally:
            reset_log_run_dir_cache_for_tests()
            if old is None:
                os.environ.pop(LOG_RUN_DIR_ENV, None)
            else:
                os.environ[LOG_RUN_DIR_ENV] = old
