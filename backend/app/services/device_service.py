from datetime import datetime, timedelta, timezone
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


VIRTUAL_ROBOT_PREFIX = "virtual-robot"


def is_simulated_device(obj: ClientDeviceModel) -> bool:
    """模拟/虚拟机器人（不建立真实 WebSocket 子进程）。"""
    extra = obj.extra if isinstance(obj.extra, dict) else {}
    if extra.get("simulated"):
        return True
    did = (obj.device_id or "").lower()
    return did.startswith("mock-robot") or did.startswith(VIRTUAL_ROBOT_PREFIX)


def resolve_connection_status(obj: ClientDeviceModel, runtime_status: str = "") -> str:
    """对外展示的连接状态；模拟机器人恒为 connected。"""
    if is_simulated_device(obj):
        return "connected"
    rt = (runtime_status or "").strip()
    if rt and rt not in ("offline", "disconnected"):
        return rt
    st = (obj.status or "").strip()
    if st in ("connected", "connecting"):
        return st
    return rt or st or "offline"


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

    async def list_simulated(self) -> list[ClientDeviceModel]:
        result = await self.db.execute(
            select(ClientDeviceModel).order_by(ClientDeviceModel.registered_at.asc())
        )
        return [d for d in result.scalars().all() if (d.extra or {}).get("simulated")]

    async def simulate_register(
        self,
        count: int = 1,
        name_prefix: str = "mock-robot",
    ) -> list[ClientDeviceModel]:
        """写入模拟机器人记录（status=connected，不启动 WS 子进程）。"""
        prefix = (name_prefix or "mock-robot").strip() or "mock-robot"
        existing = await self.list_simulated()
        base_seq = len(existing)
        now = _utcnow()
        created: list[ClientDeviceModel] = []

        for i in range(count):
            seq = base_seq + i + 1
            device_id = f"{prefix}-{seq:03d}"
            # 避免与真实设备冲突
            if await self.get_by_device_id(device_id):
                device_id = f"{prefix}-{int(now.timestamp())}-{seq:03d}"

            registered_at = now + timedelta(milliseconds=i * 10)
            label = "虚拟机器人" if prefix.startswith("virtual") else "模拟机器人"
            obj = ClientDeviceModel(
                device_id=device_id,
                device_name=f"{label} #{seq}",
                ip="127.0.0.1",
                port=9000 + seq,
                ws_url=f"ws://127.0.0.1:{9000 + seq}/mock",
                target_id="SIMULATED",
                status="connected",
                last_error="",
                extra={"simulated": True, "sim_seq": seq},
                registered_at=registered_at,
                last_seen_at=registered_at,
            )
            self.db.add(obj)
            created.append(obj)

        await self.db.commit()
        for obj in created:
            await self.db.refresh(obj)
        return created

    async def clear_simulated(self) -> list[str]:
        """删除全部模拟设备，返回被删 device_id 列表。"""
        simulated = await self.list_simulated()
        removed_ids = [d.device_id for d in simulated]
        for obj in simulated:
            await self.db.delete(obj)
        if simulated:
            await self.db.commit()
        return removed_ids

