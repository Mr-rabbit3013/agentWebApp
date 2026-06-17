"""
测试组自动凑桌编排。

按设备注册先后顺序，为指定 App 的测试组分配绑定编号 0..role_count-1；
真实机器人在线不足时自动创建虚拟机器人凑满一桌；
满桌后状态变为 ready，供前端聊天室弹出绑定场景卡片。
"""

from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClientDeviceModel, TestGroupModel
from app.services.app_id_service import AppIdService
from app.services.device_service import DeviceService
from app.services.test_group_service import TestGroupService

VIRTUAL_ROBOT_PREFIX = "virtual-robot"


def _is_simulated_device(device: ClientDeviceModel) -> bool:
    extra = device.extra if isinstance(device.extra, dict) else {}
    if extra.get("simulated"):
        return True
    did = (device.device_id or "").lower()
    return did.startswith("mock-robot") or did.startswith(VIRTUAL_ROBOT_PREFIX)


class TestGroupOrchestrator:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.group_svc = TestGroupService(db)
        self.app_svc = AppIdService(db)
        self.device_svc = DeviceService(db)

    async def auto_assign(self, app_id: str) -> tuple[int, int, list[TestGroupModel]]:
        """
        为指定 App 自动凑组。

        :return: (新分配设备数, 新创建虚拟机器人数, 当前活跃测试组列表)
        """
        app = await self.app_svc.get_by_id(app_id)
        if not app:
            return 0, 0, []

        role_count = max(2, min(9, app.role_count or 3))
        assigned_ids = await self.group_svc.get_globally_assigned_device_ids()
        all_devices = await self.group_svc.get_connected_devices_ordered()
        available = [d for d in all_devices if d.device_id not in assigned_ids]

        assigned_total = 0
        virtual_created = 0
        join_order_base = len(assigned_ids)

        async def take_device(*, allow_virtual: bool) -> Optional[ClientDeviceModel]:
            nonlocal virtual_created
            if available:
                return available.pop(0)
            if not allow_virtual:
                return None
            batch = await self.device_svc.simulate_register(
                count=1,
                name_prefix=VIRTUAL_ROBOT_PREFIX,
            )
            if not batch:
                return None
            virtual_created += 1
            return batch[0]

        def pool_has_real() -> bool:
            return any(not _is_simulated_device(d) for d in available)

        def member_is_real(device_id: str) -> bool:
            for d in all_devices:
                if d.device_id == device_id:
                    return not _is_simulated_device(d)
            return not (
                device_id.lower().startswith("mock-robot")
                or device_id.lower().startswith(VIRTUAL_ROBOT_PREFIX)
            )

        async def add_member_to_group(
            group: TestGroupModel,
            role_id: int,
            device: ClientDeviceModel,
        ) -> None:
            nonlocal assigned_total
            await self.group_svc.add_member(
                group_id=group.id,
                device_id=device.device_id,
                role_id=role_id,
                join_order=join_order_base + assigned_total,
                status="connected" if device.status == "connected" else "assigned",
            )
            assigned_total += 1

        # 1. 先填满已有 forming 组（不足时用虚拟机器人凑位）
        forming_groups = [
            g for g in await self.group_svc.list_by_app(app_id) if g.status == "forming"
        ]
        forming_groups.sort(key=lambda g: g.created_at or g.id)

        for group in forming_groups:
            taken_roles = {m.role_id for m in (group.members or [])}
            missing_roles = [r for r in range(role_count) if r not in taken_roles]
            if not missing_roles:
                continue

            has_real_in_group = any(member_is_real(m.device_id) for m in (group.members or []))
            allow_virtual = has_real_in_group or pool_has_real()

            for role_id in missing_roles:
                device = await take_device(allow_virtual=allow_virtual)
                if not device:
                    break
                await add_member_to_group(group, role_id, device)
            await self.group_svc.recalculate_group_status(group.id)

        # 2. 开新桌：满 role_count 直接开；有真实机器人但不足时用虚拟凑满
        while True:
            if len(available) >= role_count:
                allow_virtual = False
            elif pool_has_real() and len(available) >= 1:
                allow_virtual = True
            else:
                break

            picks: list[tuple[int, ClientDeviceModel]] = []
            for role_id in range(role_count):
                device = await take_device(allow_virtual=allow_virtual)
                if not device:
                    break
                picks.append((role_id, device))

            if not picks:
                break

            group = await self.group_svc.create_group(app_id, role_count)
            for role_id, device in picks:
                await add_member_to_group(group, role_id, device)
            await self.group_svc.recalculate_group_status(group.id)

            if len(picks) < role_count:
                break

        groups = await self.group_svc.list_by_app(app_id)
        return assigned_total, virtual_created, groups

    async def on_device_offline(self, device_id: str) -> None:
        """设备断开/注销时从活跃组移除并重新计算状态。"""
        affected = await self.group_svc.remove_device_from_active_groups(device_id)
        for gid in affected:
            await self.group_svc.recalculate_group_status(gid)

    async def manual_create(
        self,
        app_id: str,
        device_ids: list[str],
        name: str = "",
    ) -> TestGroupModel:
        """手动选定机器人编组，按选择顺序分配 role_id 0..role_count-1。"""
        app = await self.app_svc.get_by_id(app_id)
        if not app:
            raise HTTPException(status_code=404, detail="应用不存在")

        role_count = max(2, min(9, app.role_count or 3))
        if len(device_ids) != role_count:
            raise HTTPException(
                status_code=400,
                detail=f"请选择 {role_count} 台机器人（当前 App 需要 {role_count} 台）",
            )

        assigned_ids = await self.group_svc.get_globally_assigned_device_ids()
        for did in device_ids:
            if did in assigned_ids:
                raise HTTPException(status_code=400, detail=f"机器人 {did} 已在其他活跃测试组中")

        all_devices = await self.group_svc.get_connected_devices_ordered()
        device_map = {d.device_id: d for d in all_devices}
        missing = [did for did in device_ids if did not in device_map]
        if missing:
            raise HTTPException(status_code=400, detail=f"机器人不可用或未在线：{', '.join(missing)}")

        group = await self.group_svc.create_group(app_id, role_count, name=name)
        join_order_base = len(assigned_ids)
        for role_id, device_id in enumerate(device_ids):
            device = device_map[device_id]
            await self.group_svc.add_member(
                group_id=group.id,
                device_id=device_id,
                role_id=role_id,
                join_order=join_order_base + role_id,
                status="connected" if device.status == "connected" else "assigned",
            )

        updated = await self.group_svc.recalculate_group_status(group.id)
        if not updated:
            raise HTTPException(status_code=500, detail="创建测试组失败")
        refreshed = await self.group_svc.get_by_id(group.id)
        if not refreshed:
            raise HTTPException(status_code=500, detail="创建测试组失败")
        return refreshed
