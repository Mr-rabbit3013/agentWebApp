"""
测试组自动凑桌编排。

按设备注册先后顺序，为指定 App 的测试组分配绑定编号 0..role_count-1；
满桌后状态变为 ready，供前端聊天室弹出绑定场景卡片。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TestGroupModel
from app.services.app_id_service import AppIdService
from app.services.test_group_service import TestGroupService


class TestGroupOrchestrator:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.group_svc = TestGroupService(db)
        self.app_svc = AppIdService(db)

    async def auto_assign(self, app_id: str) -> tuple[int, list[TestGroupModel]]:
        """
        为指定 App 自动凑组。

        :return: (新分配设备数, 当前活跃测试组列表)
        """
        app = await self.app_svc.get_by_id(app_id)
        if not app:
            return 0, []

        role_count = max(2, min(9, app.role_count or 3))
        assigned_ids = await self.group_svc.get_globally_assigned_device_ids()
        all_devices = await self.group_svc.get_connected_devices_ordered()
        available = [d for d in all_devices if d.device_id not in assigned_ids]

        assigned_total = 0
        join_order_base = len(assigned_ids)

        # 1. 先填满已有 forming 组
        forming_groups = [
            g for g in await self.group_svc.list_by_app(app_id) if g.status == "forming"
        ]
        forming_groups.sort(key=lambda g: g.created_at or g.id)

        for group in forming_groups:
            if not available:
                break
            taken_roles = {m.role_id for m in (group.members or [])}
            for role_id in range(role_count):
                if role_id in taken_roles or not available:
                    continue
                device = available.pop(0)
                await self.group_svc.add_member(
                    group_id=group.id,
                    device_id=device.device_id,
                    role_id=role_id,
                    join_order=join_order_base + assigned_total,
                    status="connected" if device.status == "connected" else "assigned",
                )
                assigned_total += 1
            await self.group_svc.recalculate_group_status(group.id)

        # 2. 剩余设备按 role_count 开新桌
        while len(available) >= role_count:
            group = await self.group_svc.create_group(app_id, role_count)
            for role_id in range(role_count):
                device = available.pop(0)
                await self.group_svc.add_member(
                    group_id=group.id,
                    device_id=device.device_id,
                    role_id=role_id,
                    join_order=join_order_base + assigned_total,
                    status="connected" if device.status == "connected" else "assigned",
                )
                assigned_total += 1
            await self.group_svc.recalculate_group_status(group.id)

        groups = await self.group_svc.list_by_app(app_id)
        return assigned_total, groups

    async def on_device_offline(self, device_id: str) -> None:
        """设备断开/注销时从活跃组移除并重新计算状态。"""
        affected = await self.group_svc.remove_device_from_active_groups(device_id)
        for gid in affected:
            await self.group_svc.recalculate_group_status(gid)
