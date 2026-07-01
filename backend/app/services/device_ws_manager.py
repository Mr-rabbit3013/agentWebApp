"""RPA 客户端 WebSocket 长连接管理。

设备注册后，为每台设备启动**独立子进程**（device_ws_worker），
由子进程内 engine_core.async_main_with_websocket 发起连接请求；
主进程仅监控子进程状态，不直接连接 WebSocket。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import signal
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

from app.core.config import settings
from app.core.log_paths import ensure_log_run_dir, LOG_RUN_DIR_ENV, resolve_logs_root

logger = logging.getLogger(__name__)

# device_ws_manager.py 位于 app/services/，向上两级为 backend 根目录
_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
WORKER_SCRIPT = os.path.join(_BACKEND_ROOT, "app", "workers", "device_ws_worker.py")
_IS_WINDOWS = sys.platform == "win32"
_SUBPROCESS_ENCODING = "utf-8"


def _worker_subprocess_env() -> dict[str, str]:
    """子进程统一 UTF-8 输出，避免 Windows 默认 GBK 解码失败。"""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")
    workers_dir = _BACKEND_ROOT
    path_sep = ";" if _IS_WINDOWS else ":"
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = workers_dir if not existing else f"{workers_dir}{path_sep}{existing}"
    log_run_dir = ensure_log_run_dir(resolve_logs_root(settings.worker_logs_path))
    env[LOG_RUN_DIR_ENV] = log_run_dir
    return env


def _terminate_process_tree(proc: subprocess.Popen) -> None:
    """终止 worker 子进程（Windows 无 os.killpg，使用 taskkill /T）。"""
    if proc.poll() is not None:
        return
    if _IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
                check=False,
            )
            return
        except Exception:
            proc.terminate()
            return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except ProcessLookupError:
        return
    except Exception:
        proc.terminate()


def _kill_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if _IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
                check=False,
            )
            return
        except Exception:
            proc.kill()
            return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        proc.kill()


def _is_engine_core_importable() -> bool:
    return importlib.util.find_spec("engine_core") is not None


@dataclass
class _ConnectionRuntime:
    device_id: str
    ws_url: str
    target_id: str
    game_device_id: str = ""
    status: str = "disconnected"
    error: str = ""
    task: Optional[asyncio.Task] = None
    process: Optional[subprocess.Popen] = None
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)


class DeviceWsManager:
    """按 device_id 维护 WebSocket 长连接（engine_core 走子进程）。"""

    def __init__(self) -> None:
        self._runtime: Dict[str, _ConnectionRuntime] = {}
        self._lock = asyncio.Lock()

    @property
    def engine_core_available(self) -> bool:
        return _is_engine_core_importable() and os.path.isfile(WORKER_SCRIPT)

    def _connect_prerequisite_error(self) -> str:
        if not os.path.isfile(WORKER_SCRIPT):
            return f"worker 脚本不存在: {WORKER_SCRIPT}"
        if not _is_engine_core_importable():
            return "engine_core 未安装，请使用 Python 3.9 启动并确保 backend/libs wheel 已安装"
        return ""

    def get_runtime_status(self, device_id: str) -> str:
        rt = self._runtime.get(device_id)
        return rt.status if rt else "disconnected"

    def get_runtime_error(self, device_id: str) -> str:
        rt = self._runtime.get(device_id)
        return rt.error if rt else ""

    def get_subprocess_pid(self, device_id: str) -> Optional[int]:
        rt = self._runtime.get(device_id)
        if rt and rt.process and rt.process.poll() is None:
            return rt.process.pid
        return None

    async def connect(
        self,
        device_id: str,
        ws_url: str,
        target_id: str = "",
        on_status_change: Optional[Callable[[str, str, str], None]] = None,
        *,
        game_device_id: str = "",
    ) -> bool:
        """建立或重建到客户端 WebSocket 的长连接（每台设备至多一个 worker 子进程）。"""
        resolved_target = target_id or settings.rpa_target_id
        if not resolved_target:
            logger.error("设备 %s 缺少 target_id，无法建立 robot 连接", device_id)
            if on_status_change:
                on_status_change(device_id, "error", "缺少 target_id")
            return False

        resolved_game_device_id = (game_device_id or "").strip()

        async with self._lock:
            existing = self._runtime.get(device_id)
            if (
                existing
                and existing.process
                and existing.process.poll() is None
                and existing.ws_url == ws_url
                and existing.target_id == resolved_target
            ):
                if resolved_game_device_id:
                    existing.game_device_id = resolved_game_device_id
                logger.info(
                    "设备 %s worker 已在运行 pid=%s，跳过重复启动",
                    device_id,
                    existing.process.pid,
                )
                return True
            old_rt = self._runtime.pop(device_id, None)

        if old_rt:
            await self._terminate_rt(old_rt)

        stop_event = asyncio.Event()
        rt = _ConnectionRuntime(
            device_id=device_id,
            ws_url=ws_url,
            target_id=resolved_target,
            game_device_id=resolved_game_device_id,
            status="connecting",
            stop_event=stop_event,
        )

        async with self._lock:
            # 并发 connect 时，若已有其他协程先一步启动成功则不再重复 spawn
            racing = self._runtime.get(device_id)
            if (
                racing
                and racing.process
                and racing.process.poll() is None
                and racing.ws_url == ws_url
                and racing.target_id == resolved_target
            ):
                logger.info(
                    "设备 %s worker 已由并发请求启动 pid=%s，跳过重复 spawn",
                    device_id,
                    racing.process.pid,
                )
                return True
            self._runtime[device_id] = rt

        if on_status_change:
            on_status_change(device_id, "connecting", "")

        prereq_error = self._connect_prerequisite_error()
        if prereq_error:
            rt.status = "error"
            rt.error = prereq_error
            logger.error("设备 %s 无法启动连接子进程: %s", device_id, rt.error)
            if on_status_change:
                on_status_change(device_id, "error", rt.error)
            return False

        try:
            rt.process = self._spawn_worker_subprocess(rt)
            rt.task = asyncio.create_task(
                self._monitor_subprocess(rt, on_status_change),
                name=f"ws-monitor-{device_id}",
            )
            logger.info(
                "设备 %s 已启动 robot 连接子进程 pid=%s ws=%s target=%s log_dir=%s",
                device_id,
                rt.process.pid,
                ws_url,
                resolved_target,
                settings.worker_logs_path,
            )
        except Exception as exc:
            rt.status = "error"
            rt.error = str(exc)
            logger.exception("设备 %s 启动子进程失败", device_id)
            if on_status_change:
                on_status_change(device_id, "error", rt.error)
            return False
        return True

    def _spawn_worker_subprocess(self, rt: _ConnectionRuntime) -> subprocess.Popen:
        cmd = [
            sys.executable,
            "-u",
            WORKER_SCRIPT,
            "--device-id",
            rt.device_id,
            "--target-id",
            rt.target_id,
            "--ws-url",
            rt.ws_url,
            "--role",
            settings.rpa_ws_role,
            "--connect-timeout",
            str(settings.rpa_ws_connect_timeout),
            "--api-base-url",
            settings.robot_session_api_base,
            "--pending-poll-sec",
            str(settings.robot_session_pending_poll_sec),
            "--perception-timeout",
            str(settings.robot_session_perception_timeout_sec),
            "--next-round-timeout",
            str(settings.robot_session_next_round_timeout_sec),
        ]
        if settings.rpa_logger_switch:
            cmd.append("--logger-switch")
        game_device_id = (rt.game_device_id or "").strip()
        if game_device_id:
            cmd.extend(["--game-device-id", game_device_id])
        cmd.extend(["--log-dir", settings.worker_logs_path])

        popen_kwargs: dict = {
            "stdout": subprocess.PIPE,
            "stderr": None,
            "stdin": subprocess.DEVNULL,
            "cwd": _BACKEND_ROOT,
            "env": _worker_subprocess_env(),
            "encoding": _SUBPROCESS_ENCODING,
            "errors": "replace",
            "bufsize": 1,
        }
        if _IS_WINDOWS:
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        return subprocess.Popen(cmd, **popen_kwargs)

    async def _monitor_subprocess(
        self,
        rt: _ConnectionRuntime,
        on_status_change: Optional[Callable[[str, str, str], None]],
    ) -> None:
        proc = rt.process
        if not proc or not proc.stdout:
            return

        loop = asyncio.get_running_loop()

        def _read_line() -> str:
            if proc.stdout is None:
                return ""
            return proc.stdout.readline()

        try:
            while proc.poll() is None:
                line = await loop.run_in_executor(None, _read_line)
                if not line:
                    await asyncio.sleep(0.1)
                    continue
                line = line.strip()
                if not line:
                    continue
                logger.info("[worker:%s] %s", rt.device_id, line)
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if msg.get("event") != "status":
                    if msg.get("event") in ("device", "session", "reversal", "invoke"):
                        logger.info("[worker:%s] %s", rt.device_id, line)
                    continue
                status = msg.get("status") or ""
                error = msg.get("error") or ""
                if status:
                    rt.status = status
                    rt.error = error if status == "error" else ""
                    if on_status_change:
                        on_status_change(rt.device_id, status, rt.error)

            # 子进程已退出
            stderr_tail = ""
            if proc.stderr:
                stderr_tail = await loop.run_in_executor(None, proc.stderr.read)
            code = proc.returncode
            if rt.status not in ("disconnected", "error"):
                if code not in (0, None) and code != -signal.SIGTERM:
                    rt.status = "error"
                    rt.error = stderr_tail.strip()[:500] or f"子进程退出 code={code}"
                else:
                    rt.status = "disconnected"
                if on_status_change:
                    on_status_change(rt.device_id, rt.status, rt.error)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            rt.status = "error"
            rt.error = str(exc)
            logger.exception("设备 %s 子进程监控异常", rt.device_id)
            if on_status_change:
                on_status_change(rt.device_id, "error", rt.error)

    async def _terminate_subprocess(self, rt: _ConnectionRuntime) -> None:
        proc = rt.process
        if not proc:
            return
        if proc.poll() is not None:
            return
        _terminate_process_tree(proc)

        loop = asyncio.get_running_loop()

        def _wait() -> None:
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                _kill_process_tree(proc)
                proc.wait(timeout=3)

        await loop.run_in_executor(None, _wait)

    async def _terminate_rt(self, rt: _ConnectionRuntime) -> None:
        rt.stop_event.set()
        if rt.process:
            await self._terminate_subprocess(rt)
        if rt.task and not rt.task.done():
            rt.task.cancel()
            try:
                await rt.task
            except asyncio.CancelledError:
                pass
        rt.status = "disconnected"

    async def disconnect(self, device_id: str) -> None:
        async with self._lock:
            rt = self._runtime.pop(device_id, None)
        if not rt:
            return
        await self._terminate_rt(rt)

    async def shutdown_all(self) -> None:
        device_ids = list(self._runtime.keys())
        for device_id in device_ids:
            await self.disconnect(device_id)


device_ws_manager = DeviceWsManager()
