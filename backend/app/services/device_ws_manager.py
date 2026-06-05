"""RPA 客户端 WebSocket 长连接管理。

每个注册设备在**独立子进程**中运行 engine_core.async_main_with_websocket，
避免多设备连接在同一进程内互相干扰。
未安装 engine_core 时回退为 asyncio + websockets 备用连接。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
WORKER_SCRIPT = BACKEND_ROOT / "app" / "workers" / "device_ws_worker.py"

_ENGINE_CORE_AVAILABLE = False
try:
    import engine_core  # noqa: F401

    _ENGINE_CORE_AVAILABLE = True
except ImportError:
    pass


@dataclass
class _ConnectionRuntime:
    device_id: str
    ws_url: str
    target_id: str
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
        return _ENGINE_CORE_AVAILABLE and WORKER_SCRIPT.is_file()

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
    ) -> bool:
        """建立或重建到客户端 WebSocket 的长连接。"""
        await self.disconnect(device_id)

        resolved_target = target_id or settings.rpa_target_id
        if not resolved_target:
            logger.error("设备 %s 缺少 target_id，无法建立 robot 连接", device_id)
            if on_status_change:
                on_status_change(device_id, "error", "缺少 target_id")
            return False

        stop_event = asyncio.Event()
        rt = _ConnectionRuntime(
            device_id=device_id,
            ws_url=ws_url,
            target_id=resolved_target,
            status="connecting",
            stop_event=stop_event,
        )

        async with self._lock:
            self._runtime[device_id] = rt

        if on_status_change:
            on_status_change(device_id, "connecting", "")

        if self.engine_core_available:
            try:
                rt.process = self._spawn_worker_subprocess(rt)
                rt.task = asyncio.create_task(
                    self._monitor_subprocess(rt, on_status_change),
                    name=f"ws-monitor-{device_id}",
                )
                logger.info(
                    "设备 %s 已启动 robot 连接子进程 pid=%s ws=%s target=%s",
                    device_id,
                    rt.process.pid,
                    ws_url,
                    resolved_target,
                )
            except Exception as exc:
                rt.status = "error"
                rt.error = str(exc)
                logger.exception("设备 %s 启动子进程失败", device_id)
                if on_status_change:
                    on_status_change(device_id, "error", rt.error)
                return False
        else:
            logger.warning(
                "engine_core 未安装，设备 %s 使用 websockets 备用长连接: %s",
                device_id,
                ws_url,
            )
            rt.task = asyncio.create_task(
                self._run_fallback_ws(rt, on_status_change),
                name=f"fallback-ws-{device_id}",
            )
        return True

    def _spawn_worker_subprocess(self, rt: _ConnectionRuntime) -> subprocess.Popen:
        cmd = [
            sys.executable,
            "-u",
            str(WORKER_SCRIPT),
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
        ]
        if settings.rpa_logger_switch:
            cmd.append("--logger-switch")

        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            cwd=str(BACKEND_ROOT),
            env=os.environ.copy(),
            start_new_session=True,
            text=True,
            bufsize=1,
        )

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
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    logger.debug("设备 %s worker 输出: %s", rt.device_id, line[:200])
                    continue
                if msg.get("event") != "status":
                    continue
                status = msg.get("status") or ""
                error = msg.get("error") or ""
                if status:
                    rt.status = status
                    rt.error = error if status == "error" else ""
                    if on_status_change:
                        on_status_change(rt.device_id, status, rt.error)
                    logger.info(
                        "设备 %s 连接状态: %s%s",
                        rt.device_id,
                        status,
                        f" ({error})" if error else "",
                    )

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

    async def _run_fallback_ws(
        self,
        rt: _ConnectionRuntime,
        on_status_change: Optional[Callable[[str, str, str], None]],
    ) -> None:
        import websockets

        try:
            async with websockets.connect(rt.ws_url, ping_interval=20, ping_timeout=60) as ws:
                rt.status = "connected"
                if on_status_change:
                    on_status_change(rt.device_id, "connected", "")
                logger.info("设备 %s 备用 WS 已连接: %s", rt.device_id, rt.ws_url)
                while not rt.stop_event.is_set():
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=30.0)
                        logger.debug(
                            "设备 %s WS 消息: %s",
                            rt.device_id,
                            msg[:200] if msg else "",
                        )
                    except asyncio.TimeoutError:
                        await ws.ping()
        except asyncio.CancelledError:
            rt.status = "disconnected"
            if on_status_change:
                on_status_change(rt.device_id, "disconnected", "")
            raise
        except Exception as exc:
            rt.status = "error"
            rt.error = str(exc)
            logger.exception("设备 %s 备用 WS 连接失败", rt.device_id)
            if on_status_change:
                on_status_change(rt.device_id, "error", rt.error)

    async def _terminate_subprocess(self, rt: _ConnectionRuntime) -> None:
        proc = rt.process
        if not proc:
            return
        if proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except ProcessLookupError:
            return
        except Exception:
            proc.terminate()

        loop = asyncio.get_running_loop()

        def _wait() -> None:
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    proc.kill()
                proc.wait(timeout=3)

        await loop.run_in_executor(None, _wait)

    async def disconnect(self, device_id: str) -> None:
        async with self._lock:
            rt = self._runtime.pop(device_id, None)
        if not rt:
            return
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

    async def shutdown_all(self) -> None:
        device_ids = list(self._runtime.keys())
        for device_id in device_ids:
            await self.disconnect(device_id)


device_ws_manager = DeviceWsManager()
