from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal, get_db
from app.models import ClientDeviceModel
from app.schemas.devices import (
    ClientDeviceOut,
    ClientDeviceRegister,
    ClientDeviceRegisterResponse,
)
from app.services.device_service import DeviceService
from app.services.device_ws_manager import device_ws_manager

router = APIRouter(prefix="/devices", tags=["devices"])


def _fmt_dt(dt) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _to_out(obj: ClientDeviceModel) -> ClientDeviceOut:
    conn_status = device_ws_manager.get_runtime_status(obj.device_id)
    return ClientDeviceOut(
        id=obj.id,
        device_id=obj.device_id,
        device_name=obj.device_name or "",
        ip=obj.ip,
        port=obj.port,
        ws_url=obj.ws_url,
        target_id=obj.target_id or "",
        status=obj.status or "offline",
        last_error=obj.last_error or "",
        extra=obj.extra or {},
        registered_at=_fmt_dt(obj.registered_at),
        last_seen_at=_fmt_dt(obj.last_seen_at),
        connection_status=conn_status,
        engine_core_available=device_ws_manager.engine_core_available,
    )


async def _persist_status(device_id: str, status: str, error: str = "") -> None:
    async with AsyncSessionLocal() as db:
        svc = DeviceService(db)
        await svc.update_status(device_id, status, error)


def _status_callback(device_id: str, status: str, error: str) -> None:
    import asyncio

    asyncio.create_task(_persist_status(device_id, status, error))


@router.post("/register", response_model=ClientDeviceRegisterResponse)
async def register_client(
    body: ClientDeviceRegister,
    db: AsyncSession = Depends(get_db),
) -> ClientDeviceRegisterResponse:
    """
    客户端设备注册接口。

    上报 IP、端口、设备 ID、WebSocket URL 等信息后，
    服务端通过 engine_core.async_main_with_websocket 建立长连接，拉齐 RPA work 服务。
    """
    svc = DeviceService(db)
    obj = await svc.register(body.model_dump())
    await svc.update_status(obj.device_id, "connecting", "")

    await device_ws_manager.connect(
        device_id=obj.device_id,
        ws_url=obj.ws_url,
        target_id=obj.target_id or "",
        on_status_change=_status_callback,
    )

    await db.refresh(obj)
    conn = device_ws_manager.get_runtime_status(obj.device_id)
    ws_ok = conn in ("connecting", "connected")

    return ClientDeviceRegisterResponse(
        message="设备注册成功，正在建立 WebSocket 长连接",
        device=_to_out(obj),
        ws_connected=ws_ok,
    )


@router.get("", response_model=list[ClientDeviceOut])
async def list_devices(db: AsyncSession = Depends(get_db)) -> list[ClientDeviceOut]:
    svc = DeviceService(db)
    items = await svc.list_all()
    return [_to_out(x) for x in items]


@router.get("/{device_id}", response_model=ClientDeviceOut)
async def get_device(device_id: str, db: AsyncSession = Depends(get_db)) -> ClientDeviceOut:
    svc = DeviceService(db)
    obj = await svc.get_by_device_id(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")
    return _to_out(obj)


@router.post("/{device_id}/disconnect")
async def disconnect_device(device_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    svc = DeviceService(db)
    obj = await svc.get_by_device_id(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")
    await device_ws_manager.disconnect(device_id)
    await svc.update_status(device_id, "offline", "")
    return {"message": "已断开连接", "device_id": device_id}


@router.delete("/{device_id}")
async def delete_device(device_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    svc = DeviceService(db)
    obj = await svc.get_by_device_id(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")
    await device_ws_manager.disconnect(device_id)
    await svc.delete_by_device_id(device_id)
    return {"message": "设备已注销", "device_id": device_id}
