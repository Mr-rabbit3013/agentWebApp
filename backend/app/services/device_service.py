from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClientDeviceModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def build_ws_url(ip: str, port: int, ws_url: str = "") -> str:
    if ws_url and ws_url.strip():
        return ws_url.strip()
    return f"ws://{ip}:{port}"


class DeviceService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_all(self) -> list[ClientDeviceModel]:
        result = await self.db.execute(
            select(ClientDeviceModel).order_by(ClientDeviceModel.registered_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_device_id(self, device_id: str) -> Optional[ClientDeviceModel]:
        result = await self.db.execute(
            select(ClientDeviceModel).where(ClientDeviceModel.device_id == device_id)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, id: str) -> Optional[ClientDeviceModel]:
        result = await self.db.execute(
            select(ClientDeviceModel).where(ClientDeviceModel.id == id)
        )
        return result.scalar_one_or_none()

    async def register(self, data: dict) -> ClientDeviceModel:
        device_id = data["device_id"]
        ws_url = build_ws_url(data["ip"], data["port"], data.get("ws_url", ""))
        existing = await self.get_by_device_id(device_id)
        now = _utcnow()
        fields = {
            "device_name": data.get("device_name", ""),
            "ip": data["ip"],
            "port": data["port"],
            "ws_url": ws_url,
            "target_id": data.get("target_id", ""),
            "extra": data.get("extra") or {},
            "last_seen_at": now,
        }
        if existing:
            for k, v in fields.items():
                setattr(existing, k, v)
            obj = existing
        else:
            obj = ClientDeviceModel(device_id=device_id, **fields)
            self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def update_status(
        self,
        device_id: str,
        status: str,
        last_error: str = "",
    ) -> Optional[ClientDeviceModel]:
        obj = await self.get_by_device_id(device_id)
        if not obj:
            return None
        obj.status = status
        obj.last_error = last_error or ""
        obj.last_seen_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def unregister(self, device_id: str) -> Optional[ClientDeviceModel]:
        obj = await self.get_by_device_id(device_id)
        if not obj:
            return None
        obj.status = "unregistered"
        obj.last_error = ""
        obj.last_seen_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def delete_by_device_id(self, device_id: str) -> bool:
        obj = await self.get_by_device_id(device_id)
        if not obj:
            return False
        await self.db.delete(obj)
        await self.db.commit()
        return True
