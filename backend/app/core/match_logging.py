"""对局级日志：logs/{date}/{HH-MM-SS}_{slug}/match.log，整局事件写入同一文件。"""

from __future__ import annotations

import os
import re
import threading
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.log_paths import MATCH_LOG_FILENAME, make_match_log_dir, resolve_logs_root

_SESSION_ID_RE = re.compile(
    r"^rs_(?P<date>\d{8})_(?P<time>\d{6})_(?P<slug>[0-9a-f]{8})",
    re.IGNORECASE,
)

_lock = threading.Lock()
_path_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
_round_logs: dict[str, str] = {}


@dataclass(frozen=True)
class RoundLogKey:
    test_group_id: str
    scenario_index: int
    deal_round_index: int

    def as_str(self) -> str:
        return f"{self.test_group_id.strip()}:{self.scenario_index}:{self.deal_round_index}"


def _logs_root() -> str:
    from app.core.config import settings

    return resolve_logs_root(settings.worker_logs_path)


def _path_lock(path: str) -> threading.Lock:
    with _lock:
        return _path_locks[path]


def append_match_event(
    log_dir: str,
    message: str,
    *,
    source: str = "",
    level: str = "INFO",
) -> None:
    """线程安全追加一行到对局 match.log。"""
    if not log_dir or not log_dir.strip():
        return
    log_path = os.path.join(log_dir, MATCH_LOG_FILENAME)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    src = f"[{source}] " if source else ""
    line = f"{ts} [{level}] {src}{message}\n"
    with _path_lock(log_path):
        os.makedirs(log_dir, exist_ok=True)
        with open(log_path, "a", encoding="utf-8", buffering=1) as fh:
            fh.write(line)
            fh.flush()


def begin_round_log(
    *,
    test_group_id: str,
    scenario_id: str,
    scenario_index: int,
    deal_round_index: int,
    scenario_title: str = "",
    logs_root: str | None = None,
    at: datetime | None = None,
) -> str:
    """测试组新一轮对局开始时创建目录并写入文件头；返回 log_dir。"""
    gid = test_group_id.strip()
    if not gid:
        return ""
    key = RoundLogKey(gid, int(scenario_index), int(deal_round_index))
    with _lock:
        cached = _round_logs.get(key.as_str())
        if cached:
            return cached

    root = logs_root or _logs_root()
    slug = f"{gid[:8]}_s{scenario_index}_r{deal_round_index}"
    log_dir = make_match_log_dir(root, slug=slug, at=at)
    meta = (
        f"test_group_id={gid} scenario_id={scenario_id} "
        f"scenario_index={scenario_index} deal_round_index={deal_round_index}"
    )
    if scenario_title:
        meta += f" title={scenario_title}"
    append_match_event(log_dir, f"===== 对局开始 {meta} =====", source="system", level="MATCH")
    with _lock:
        _round_logs[key.as_str()] = log_dir
    return log_dir


def get_round_log_dir(
    test_group_id: str,
    scenario_index: int,
    deal_round_index: int,
) -> str:
    key = RoundLogKey(test_group_id.strip(), int(scenario_index), int(deal_round_index))
    with _lock:
        return _round_logs.get(key.as_str(), "")


def begin_session_log_from_session_id(session_id: str, *, logs_root: str | None = None) -> str:
    """非测试组会话：按 session_id 内嵌时间戳创建对局目录。"""
    sid = (session_id or "").strip()
    m = _SESSION_ID_RE.match(sid)
    if not m:
        return ""
    date_part = m.group("date")
    time_part = m.group("time")
    slug = m.group("slug")
    try:
        at = datetime.strptime(f"{date_part}{time_part}", "%Y%m%d%H%M%S")
    except ValueError:
        at = datetime.now()
    day = at.strftime("%Y-%m-%d")
    folder = f"{at.strftime('%H-%M-%S')}_{slug}"
    root = logs_root or _logs_root()
    log_dir = os.path.join(root, day, folder)
    os.makedirs(log_dir, exist_ok=True)
    append_match_event(
        log_dir,
        f"===== 对局开始 session_id={sid} =====",
        source="system",
        level="MATCH",
    )
    return log_dir


def end_round_log(
    test_group_id: str,
    scenario_index: int,
    deal_round_index: int,
    *,
    reason: str = "",
) -> None:
    key = RoundLogKey(test_group_id.strip(), int(scenario_index), int(deal_round_index))
    with _lock:
        log_dir = _round_logs.pop(key.as_str(), "")
    if not log_dir:
        return
    msg = "===== 对局结束 ====="
    if reason:
        msg += f" ({reason})"
    append_match_event(log_dir, msg, source="system", level="MATCH")


def reset_match_log_registry_for_tests() -> None:
    with _lock:
        _round_logs.clear()
        _path_locks.clear()
