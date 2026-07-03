"""对局日志目录与 match.log 写入。"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime

from app.core.log_paths import (
    ensure_log_run_dir,
    make_match_log_dir,
    make_service_log_dir,
    reset_log_run_dir_cache_for_tests,
)
from app.core.match_logging import (
    append_match_event,
    begin_round_log,
    get_round_log_dir,
    reset_match_log_registry_for_tests,
)


def test_service_log_dir_is_daily_not_minute():
    reset_log_run_dir_cache_for_tests()
    with tempfile.TemporaryDirectory() as tmp:
        path = make_service_log_dir(tmp, at=datetime(2026, 7, 3, 15, 21, 47))
        assert path.endswith(os.path.join("2026-07-03", "service"))
        assert "15-21" not in path


def test_match_log_dir_uses_second_precision():
    with tempfile.TemporaryDirectory() as tmp:
        path = make_match_log_dir(tmp, slug="abc123", at=datetime(2026, 7, 3, 15, 22, 47))
        assert path.endswith(os.path.join("2026-07-03", "15-22-47_abc123"))


def test_round_log_single_file_for_all_sources():
    reset_match_log_registry_for_tests()
    with tempfile.TemporaryDirectory() as tmp:
        log_dir = begin_round_log(
            test_group_id="group12345678",
            scenario_id="sc-1",
            scenario_index=0,
            deal_round_index=0,
            logs_root=tmp,
            at=datetime(2026, 7, 3, 15, 22, 47),
        )
        assert log_dir
        append_match_event(log_dir, "makedeal event", source="makedeal")
        append_match_event(log_dir, "worker event", source="dev1|role0")
        match_path = os.path.join(log_dir, "match.log")
        text = open(match_path, encoding="utf-8").read()
        assert "对局开始" in text
        assert "makedeal event" in text
        assert "worker event" in text
        assert get_round_log_dir("group12345678", 0, 0) == log_dir
        reset_match_log_registry_for_tests()


def test_ensure_log_run_dir_cached_per_process():
    reset_log_run_dir_cache_for_tests()
    with tempfile.TemporaryDirectory() as tmp:
        t0 = datetime(2026, 6, 29, 13, 37, 0)
        t1 = datetime(2026, 6, 29, 14, 5, 0)
        first = ensure_log_run_dir(tmp, at=t0)
        second = ensure_log_run_dir(tmp, at=t1)
        assert first == second
        assert first.endswith(os.path.join("2026-06-29", "service"))
