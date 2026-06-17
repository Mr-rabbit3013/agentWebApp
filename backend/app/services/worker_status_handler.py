"""Worker 子进程状态变更：持久化设备状态，并在测试组运行中处理 worker 中断。"""

from __future__ import annotations

import asyncio
import logging

from app.core.database import AsyncSessionLocal
from app.services.device_service import DeviceService

logger = logging.getLogger(__name__)


async def handle_worker_status_change(device_id: str, status: str, error: str = "") -> None:
    async with AsyncSessionLocal() as db:
        await DeviceService(db).update_status(device_id, status, error or "")
        if status in ("disconnected", "error"):
            from app.business.test_group_orchestrator import TestGroupOrchestrator

            orch = TestGroupOrchestrator(db)
            await orch.on_worker_stopped(
                device_id,
                reason=error.strip() or f"worker {status}",
            )


def schedule_worker_status_callback(device_id: str, status: str, error: str = "") -> None:
    """供 DeviceWsManager.on_status_change 同步回调使用。"""
    asyncio.create_task(handle_worker_status_change(device_id, status, error))
