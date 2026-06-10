from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import ClientDeviceModel, TestCaseModel, TestGroupMemberModel, TestGroupModel, TestScenarioModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _fmt_dt(dt: datetime | None) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


ACTIVE_GROUP_STATUSES = ("forming", "ready", "running")


class TestGroupService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_by_app(
        self,
        app_id: str,
        *,
        status: str | None = None,
        include_completed: bool = False,
    ) -> list[TestGroupModel]:
        q = (
            select(TestGroupModel)
            .where(TestGroupModel.app_id == app_id)
            .options(selectinload(TestGroupModel.members))
            .order_by(TestGroupModel.created_at.desc())
        )
        if status:
            q = q.where(TestGroupModel.status == status)
        elif not include_completed:
            q = q.where(TestGroupModel.status.in_(ACTIVE_GROUP_STATUSES))
        result = await self.db.execute(q)
        return list(result.scalars().unique().all())

    async def get_by_id(self, group_id: str) -> Optional[TestGroupModel]:
        result = await self.db.execute(
            select(TestGroupModel)
            .where(TestGroupModel.id == group_id)
            .options(selectinload(TestGroupModel.members))
        )
        return result.scalar_one_or_none()

    async def create_group(self, app_id: str, role_count: int, name: str = "") -> TestGroupModel:
        count_result = await self.db.execute(
            select(func.count()).select_from(TestGroupModel).where(TestGroupModel.app_id == app_id)
        )
        seq = (count_result.scalar() or 0) + 1
        obj = TestGroupModel(
            app_id=app_id,
            role_count=role_count,
            name=name or f"测试组 #{seq}",
            status="forming",
        )
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def add_member(
        self,
        group_id: str,
        device_id: str,
        role_id: int,
        join_order: int,
        status: str = "assigned",
    ) -> TestGroupMemberModel:
        member = TestGroupMemberModel(
            group_id=group_id,
            device_id=device_id,
            role_id=role_id,
            join_order=join_order,
            status=status,
        )
        self.db.add(member)
        await self.db.commit()
        await self.db.refresh(member)
        return member

    async def get_assigned_device_ids(self, app_id: str | None = None) -> set[str]:
        """获取已分配到活跃测试组的 device_id（全局唯一，不重复分配）。"""
        q = (
            select(TestGroupMemberModel.device_id)
            .join(TestGroupModel, TestGroupMemberModel.group_id == TestGroupModel.id)
            .where(TestGroupModel.status.in_(ACTIVE_GROUP_STATUSES))
        )
        if app_id:
            q = q.where(TestGroupModel.app_id == app_id)
        result = await self.db.execute(q)
        return {row[0] for row in result.all()}

    async def get_globally_assigned_device_ids(self) -> set[str]:
        return await self.get_assigned_device_ids(app_id=None)

    async def get_connected_devices_ordered(self) -> list[ClientDeviceModel]:
        result = await self.db.execute(
            select(ClientDeviceModel)
            .where(ClientDeviceModel.status.in_(("connected", "connecting")))
            .order_by(ClientDeviceModel.registered_at.asc())
        )
        return list(result.scalars().all())

    async def remove_device_from_active_groups(self, device_id: str) -> list[str]:
        """设备离线时从活跃测试组移除，返回受影响的 group_id 列表。"""
        result = await self.db.execute(
            select(TestGroupMemberModel)
            .join(TestGroupModel, TestGroupMemberModel.group_id == TestGroupModel.id)
            .where(
                TestGroupMemberModel.device_id == device_id,
                TestGroupModel.status.in_(ACTIVE_GROUP_STATUSES),
            )
        )
        members = list(result.scalars().all())
        affected: list[str] = []
        for m in members:
            affected.append(m.group_id)
            await self.db.delete(m)
        if members:
            await self.db.commit()
        return affected

    async def recalculate_group_status(self, group_id: str) -> Optional[TestGroupModel]:
        group = await self.get_by_id(group_id)
        if not group or group.status in ("completed", "cancelled"):
            return group

        members = list(group.members or [])
        connected_count = len(members)
        role_count = group.role_count or 3

        if group.status == "running":
            return group

        if connected_count >= role_count:
            if group.status != "ready":
                group.status = "ready"
                group.ready_at = _utcnow()
        else:
            if group.status == "ready":
                group.ready_at = None
            group.status = "forming"

        group.updated_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(group)
        return group

    async def bind_scenario(
        self,
        group_id: str,
        test_scenario_id: str,
        test_case_id: str = "",
    ) -> Optional[TestGroupModel]:
        return await self.bind_scenarios(
            group_id,
            [{"test_scenario_id": test_scenario_id, "test_case_id": test_case_id}],
        )

    async def bind_scenarios(
        self,
        group_id: str,
        scenarios: list[dict],
    ) -> Optional[TestGroupModel]:
        group = await self.get_by_id(group_id)
        if not group:
            return None
        if not scenarios:
            return None

        bound: list[dict] = []
        for item in scenarios:
            sid = (item.get("test_scenario_id") or "").strip()
            if not sid:
                continue
            scenario = await self.db.get(TestScenarioModel, sid)
            if not scenario:
                continue
            case = await self.db.get(TestCaseModel, scenario.test_case_id)
            bound.append(
                {
                    "test_scenario_id": sid,
                    "test_case_id": item.get("test_case_id") or scenario.test_case_id,
                    "title": scenario.title or "",
                    "test_case_title": case.title if case else "",
                    "summary": scenario.summary or "",
                    "status": scenario.status or "ready",
                }
            )

        if not bound:
            return None

        group.bound_scenarios = bound
        group.test_scenario_id = bound[0]["test_scenario_id"]
        group.test_case_id = bound[0]["test_case_id"]
        group.updated_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(group)
        return group

    async def start_test(self, group_id: str) -> Optional[TestGroupModel]:
        group = await self.get_by_id(group_id)
        if not group:
            return None
        group.status = "running"
        group.started_at = _utcnow()
        group.updated_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(group)
        return group

    async def cancel_group(self, group_id: str) -> Optional[TestGroupModel]:
        group = await self.get_by_id(group_id)
        if not group:
            return None
        group.status = "cancelled"
        group.updated_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(group)
        return group

    @staticmethod
    def fmt_dt(dt: datetime | None) -> str:
        return _fmt_dt(dt)
