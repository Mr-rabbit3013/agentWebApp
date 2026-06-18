import math

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models import ClientDeviceModel
from app.schemas.dashboard import DashboardStats, Device
from app.services.device_service import DeviceService, resolve_connection_status
from app.services.device_ws_manager import device_ws_manager

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _fmt_dt(dt) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _to_dashboard_device(obj: ClientDeviceModel) -> Device:
    runtime = device_ws_manager.get_runtime_status(obj.device_id)
    conn = resolve_connection_status(obj, runtime)
    return Device(
        id=obj.id,
        device_id=obj.device_id,
        device_name=obj.device_name or "",
        ip=obj.ip,
        port=obj.port,
        ws_url=obj.ws_url,
        target_id=obj.target_id or "",
        status=obj.status or "offline",
        connection_status=conn,
        last_error=obj.last_error or "",
        registered_at=_fmt_dt(obj.registered_at),
        last_seen_at=_fmt_dt(obj.last_seen_at),
        subprocess_pid=device_ws_manager.get_subprocess_pid(obj.device_id),
        engine_core_available=device_ws_manager.engine_core_available,
    )


def _is_online_device(device: Device) -> bool:
    if device.status in ("connected", "connecting"):
        return True
    return device.connection_status in ("connected", "connecting")


@router.get("/stats", response_model=DashboardStats)
async def get_dashboard_stats(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> DashboardStats:
    svc = DeviceService(db)
    items = await svc.list_all()
    devices = [_to_dashboard_device(x) for x in items]

    total = len(devices)
    online = sum(1 for d in devices if _is_online_device(d))
    offline = total - online
    total_pages = max(1, math.ceil(total / page_size)) if total else 1

    start = (page - 1) * page_size
    end = start + page_size
    paged = devices[start:end]

    return DashboardStats(
        total_devices=total,
        online_devices=online,
        offline_devices=offline,
        devices=paged,
        total_pages=total_pages,
    )
