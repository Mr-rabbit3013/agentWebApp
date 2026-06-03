"""RPA 客户端 WebSocket 长连接管理。

注册设备后调用 engine_core.async_main_with_websocket 连接远程设备；
若未安装 engine_core，则使用 websockets 库维持备用长连接（便于本地联调）。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

_ENGINE_CORE_AVAILABLE = False
_async_main_with_websocket: Optional[Callable] = None

try:
    from engine_core.app import async_main_with_websocket as _engine_ws_main

    _async_main_with_websocket = _engine_ws_main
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
    stop_event: asyncio.Event = field(default_factory=asyncio.Event)


class DeviceWsManager:
    """按 device_id 维护 WebSocket 长连接任务。"""

    def __init__(self) -> None:
        self._runtime: Dict[str, _ConnectionRuntime] = {}
        self._lock = asyncio.Lock()

    @property
    def engine_core_available(self) -> bool:
        return _ENGINE_CORE_AVAILABLE

    def get_runtime_status(self, device_id: str) -> str:
        rt = self._runtime.get(device_id)
        return rt.status if rt else "disconnected"

    def get_runtime_error(self, device_id: str) -> str:
        rt = self._runtime.get(device_id)
        return rt.error if rt else ""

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

        if _ENGINE_CORE_AVAILABLE and _async_main_with_websocket is not None:
            rt.task = asyncio.create_task(
                self._run_engine_core(rt, on_status_change),
                name=f"engine-ws-{device_id}",
            )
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

    async def _run_engine_core(
        self,
        rt: _ConnectionRuntime,
        on_status_change: Optional[Callable[[str, str, str], None]],
    ) -> None:
        try:
            await asyncio.to_thread(
                _async_main_with_websocket,
                targetId=rt.target_id,
                ws_url=rt.ws_url,
            )
            if not rt.stop_event.is_set():
                rt.status = "connected"
                if on_status_change:
                    on_status_change(rt.device_id, "connected", "")
        except asyncio.CancelledError:
            rt.status = "disconnected"
            if on_status_change:
                on_status_change(rt.device_id, "disconnected", "")
            raise
        except Exception as exc:
            rt.status = "error"
            rt.error = str(exc)
            logger.exception("设备 %s engine_core 连接失败", rt.device_id)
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
                        logger.debug("设备 %s WS 消息: %s", rt.device_id, msg[:200] if msg else "")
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

    async def disconnect(self, device_id: str) -> None:
        async with self._lock:
            rt = self._runtime.pop(device_id, None)
        if not rt:
            return
        rt.stop_event.set()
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
