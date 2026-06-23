"""Worker 子进程统一日志：写入项目根目录 logs/，按日期、进程、对局分文件。"""

from __future__ import annotations

import atexit
import logging
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, TextIO

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_PROJECT_ROOT = os.path.abspath(os.path.join(_BACKEND_ROOT, ".."))

_SAFE_NAME = re.compile(r"[^\w.\-]+", re.UNICODE)

_logger = logging.getLogger("app.workers")


def _sanitize(name: str, *, max_len: int = 64) -> str:
    cleaned = _SAFE_NAME.sub("_", (name or "").strip())
    if not cleaned:
        return "unknown"
    return cleaned[:max_len]


def resolve_logs_root(log_dir: str | None = None) -> str:
    if log_dir and log_dir.strip():
        root = os.path.abspath(log_dir.strip())
    else:
        root = os.path.join(_PROJECT_ROOT, "logs")
    os.makedirs(root, exist_ok=True)
    return root


def _date_dir(logs_root: str) -> str:
    day = datetime.now().strftime("%Y-%m-%d")
    path = os.path.join(logs_root, day)
    os.makedirs(path, exist_ok=True)
    return path


class _StderrTee:
    """stderr 双写：保留控制台输出，同时写入进程日志文件。"""

    def __init__(self, file_obj: TextIO, original: TextIO) -> None:
        self._file = file_obj
        self._original = original
        self._lock = threading.Lock()

    def write(self, data: str) -> int:
        if not data:
            return 0
        with self._lock:
            try:
                self._file.write(data)
                self._file.flush()
            except Exception:
                pass
        return self._original.write(data)

    def flush(self) -> None:
        with self._lock:
            try:
                self._file.flush()
            except Exception:
                pass
        self._original.flush()

    def fileno(self) -> int:
        return self._original.fileno()

    def isatty(self) -> bool:
        return self._original.isatty()


@dataclass
class WorkerLogContext:
    device_id: str
    pid: int
    logs_root: str
    process_log_path: str
    _process_file: TextIO
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _session_file: TextIO | None = None
    _session_log_path: str = ""
    _session_id: str = ""
    _original_stderr: TextIO | None = None
    _stderr_tee: _StderrTee | None = None
    _logging_handler: logging.Handler | None = None

    def _write(self, line: str, *, to_session: bool = True) -> None:
        text = line if line.endswith("\n") else f"{line}\n"
        with self._lock:
            try:
                self._process_file.write(text)
                self._process_file.flush()
            except Exception:
                pass
            if to_session and self._session_file is not None:
                try:
                    self._session_file.write(text)
                    self._session_file.flush()
                except Exception:
                    pass

    def write_line(self, message: str, *, level: str = "INFO", to_session: bool = True) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        self._write(f"{ts} [{level}] {message}", to_session=to_session)

    def log_emit(self, payload: dict[str, Any]) -> None:
        event = str(payload.get("event") or "")
        parts = [f"event={event}"]
        for key in (
            "status",
            "session_id",
            "phase",
            "method",
            "code",
            "message",
            "scenario_id",
            "robot_role_id",
            "action_id",
            "executed_action",
            "action",
            "error",
        ):
            if key in payload and payload[key] not in (None, ""):
                parts.append(f"{key}={payload[key]}")
        self.write_line(" ".join(parts))

    def begin_session(
        self,
        session_id: str,
        *,
        scenario_id: str = "",
        robot_role_id: str = "",
    ) -> str:
        self.end_session()
        sid = (session_id or "").strip()
        if not sid:
            return ""
        day_path = _date_dir(self.logs_root)
        sessions_dir = os.path.join(day_path, "sessions")
        os.makedirs(sessions_dir, exist_ok=True)
        fname = f"{_sanitize(sid)}_{_sanitize(self.device_id)}.log"
        path = os.path.join(sessions_dir, fname)
        fh = open(path, "a", encoding="utf-8", buffering=1)
        self._session_file = fh
        self._session_log_path = path
        self._session_id = sid
        meta = f"session_id={sid}"
        if scenario_id:
            meta += f" scenario_id={scenario_id}"
        if robot_role_id:
            meta += f" robot_role_id={robot_role_id}"
        self.write_line(f"===== 对局开始 {meta} -> {path} =====", level="SESSION")
        return path

    def end_session(self) -> None:
        if self._session_file is None:
            return
        sid = self._session_id
        try:
            self.write_line(f"===== 对局结束 session_id={sid} =====", level="SESSION")
        finally:
            try:
                self._session_file.close()
            except Exception:
                pass
            self._session_file = None
            self._session_log_path = ""
            self._session_id = ""

    def close(self) -> None:
        self.end_session()
        if self._stderr_tee is not None and self._original_stderr is not None:
            sys.stderr = self._original_stderr
            self._stderr_tee = None
        if self._logging_handler is not None:
            root = logging.getLogger()
            root.removeHandler(self._logging_handler)
            try:
                self._logging_handler.close()
            except Exception:
                pass
            self._logging_handler = None
        try:
            self.write_line(
                f"worker 进程退出 device_id={self.device_id} pid={self.pid}",
                level="INFO",
                to_session=False,
            )
            self._process_file.close()
        except Exception:
            pass


_context: WorkerLogContext | None = None
_context_lock = threading.Lock()


class _WorkerLogHandler(logging.Handler):
    def __init__(self, ctx: WorkerLogContext) -> None:
        super().__init__()
        self._ctx = ctx
        self.setFormatter(
            logging.Formatter("%(asctime)s.%(msecs)03d [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        )

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self._ctx.write_line(msg, level=record.levelname, to_session=True)
        except Exception:
            self.handleError(record)


def init_worker_logging(*, device_id: str, log_dir: str | None = None) -> WorkerLogContext:
    """在 worker 子进程入口调用：配置进程级日志文件并接管 stderr / logging。"""
    global _context
    with _context_lock:
        if _context is not None:
            return _context

        logs_root = resolve_logs_root(log_dir)
        day_path = _date_dir(logs_root)
        workers_dir = os.path.join(day_path, "workers")
        os.makedirs(workers_dir, exist_ok=True)

        pid = os.getpid()
        started = datetime.now().strftime("%H%M%S")
        dev = _sanitize(device_id)
        process_log_path = os.path.join(workers_dir, f"{dev}_{pid}_{started}.log")
        process_file = open(process_log_path, "a", encoding="utf-8", buffering=1)

        ctx = WorkerLogContext(
            device_id=device_id,
            pid=pid,
            logs_root=logs_root,
            process_log_path=process_log_path,
            _process_file=process_file,
        )

        original_stderr = sys.stderr
        ctx._original_stderr = original_stderr
        ctx._stderr_tee = _StderrTee(process_file, original_stderr)
        sys.stderr = ctx._stderr_tee

        handler = _WorkerLogHandler(ctx)
        handler.setLevel(logging.DEBUG)
        root = logging.getLogger()
        root.addHandler(handler)
        if root.level == logging.WARNING:
            root.setLevel(logging.INFO)
        ctx._logging_handler = handler

        ctx.write_line(
            f"worker 进程启动 device_id={device_id} pid={pid} log={process_log_path}",
            level="INFO",
            to_session=False,
        )
        _logger.info("worker logging initialized: %s", process_log_path)

        atexit.register(ctx.close)
        _context = ctx
        return ctx


def get_worker_log_context() -> WorkerLogContext | None:
    return _context
