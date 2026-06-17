from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models import ClientDeviceModel, TestCaseModel, TestGroupMemberModel, TestGroupModel, TestScenarioModel
from app.services.device_service import DeviceService


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _fmt_dt(dt: datetime | None) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


ACTIVE_GROUP_STATUSES = ("forming", "ready", "running")


def _bound_scenario_entries(group: TestGroupModel) -> list[dict]:
    raw = group.bound_scenarios if isinstance(group.bound_scenarios, list) else []
    entries = [
        x
        for x in raw
        if isinstance(x, dict) and str(x.get("test_scenario_id") or "").strip()
    ]
    if entries:
        return entries
    if group.test_scenario_id:
        return [{"test_scenario_id": str(group.test_scenario_id), "title": group.name or ""}]
    return []


def _normalize_group_settings(raw: dict | None) -> dict:
    data = raw if isinstance(raw, dict) else {}
    return {
        "room_id": data.get("room_id"),
        "game_device_id": str(data.get("game_device_id") or ""),
        "razz_value": data.get("razz_value"),
        "banker": data.get("banker"),
        "room_name": str(data.get("room_name") or ""),
        "members_locked": bool(data.get("members_locked")),
        "stop_reason": str(data.get("stop_reason") or ""),
        "stopped_by_device_id": str(data.get("stopped_by_device_id") or ""),
        "active_sessions": data.get("active_sessions") if isinstance(data.get("active_sessions"), list) else [],
        "scenario_round_index": data.get("scenario_round_index"),
        "last_completed_scenario_id": str(data.get("last_completed_scenario_id") or ""),
        "mock_session_id": str(data.get("mock_session_id") or ""),
        "make_deal_done": bool(data.get("make_deal_done")),
    }


def _group_members_locked(group: TestGroupModel) -> bool:
    settings = group.settings if isinstance(group.settings, dict) else {}
    return bool(settings.get("members_locked"))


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

    async def find_forming_group_by_mock_session_id(
        self,
        mock_session_id: str,
    ) -> Optional[TestGroupModel]:
        """查找 forming/ready/running 且 settings.mock_session_id 匹配的测试组。"""
        key = mock_session_id.strip()
        if not key:
            return None
        result = await self.db.execute(
            select(TestGroupModel)
            .where(TestGroupModel.status.in_(("forming", "ready", "running")))
            .options(selectinload(TestGroupModel.members))
        )
        for group in result.scalars().unique().all():
            cfg = group.settings if isinstance(group.settings, dict) else {}
            if str(cfg.get("mock_session_id") or "").strip() == key:
                return group
        return None

    async def create_mock_session_group(
        self,
        app_id: str,
        role_count: int,
        *,
        mock_session_id: str,
        game_device_id: str = "",
    ) -> TestGroupModel:
        label = mock_session_id.strip()[:16] or "default"
        obj = TestGroupModel(
            app_id=app_id,
            role_count=role_count,
            name=f"Mock · {label}",
            status="forming",
            settings=_normalize_group_settings({
                "room_id": settings.make_deal_room_id,
                "game_device_id": game_device_id or "MOCK-DEVICE-001",
                "razz_value": settings.make_deal_razz_value,
                "banker": settings.make_deal_banker,
                "mock_session_id": mock_session_id.strip(),
                "members_locked": True,
            }),
        )
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def mark_make_deal_done(self, group_id: str) -> None:
        group = await self.get_by_id(group_id)
        if not group:
            return
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        cfg["make_deal_done"] = True
        group.settings = cfg
        group.updated_at = _utcnow()
        await self.db.commit()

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
            settings=_normalize_group_settings({
                "room_id": settings.make_deal_room_id,
                "game_device_id": "MOCK-DEVICE-001",
                "razz_value": settings.make_deal_razz_value,
                "banker": settings.make_deal_banker,
            }),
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
        return await self.get_by_id(group_id)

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

    async def find_running_group_for_device(self, device_id: str) -> Optional[TestGroupModel]:
        """查找设备所在且状态为 running 的测试组。"""
        result = await self.db.execute(
            select(TestGroupModel)
            .join(TestGroupMemberModel, TestGroupMemberModel.group_id == TestGroupModel.id)
            .where(
                TestGroupMemberModel.device_id == device_id.strip(),
                TestGroupModel.status == "running",
            )
            .options(selectinload(TestGroupModel.members))
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def resolve_next_scenario(
        self,
        group: TestGroupModel,
        current_scenario_id: str,
    ) -> Optional[tuple[str, str]]:
        """当前场景完成后，返回 (下一场景 ID, 标题)；无下一场则标记测试组 completed。"""
        entries = _bound_scenario_entries(group)
        ids = [str(e.get("test_scenario_id") or "").strip() for e in entries]
        if not ids:
            return None
        cur = current_scenario_id.strip()
        try:
            cur_idx = ids.index(cur)
        except ValueError:
            return None
        next_idx = cur_idx + 1
        if next_idx >= len(ids):
            group.status = "completed"
            group.updated_at = _utcnow()
            await self.db.commit()
            await self.db.refresh(group)
            return None
        nxt = entries[next_idx]
        settings = dict(group.settings if isinstance(group.settings, dict) else {})
        settings["scenario_round_index"] = next_idx
        settings["last_completed_scenario_id"] = cur
        group.settings = settings
        group.updated_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(group)
        title = str(nxt.get("title") or nxt.get("test_case_title") or "")
        return str(nxt.get("test_scenario_id") or "").strip(), title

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

    async def delete_group(self, group_id: str) -> bool:
        group = await self.get_by_id(group_id)
        if not group:
            return False
        if group.status == "running":
            raise ValueError("测试组正在测试中，无法删除")
        # 显式删除成员，避免 sqlite 未开 FK 时残留占用记录
        for member in list(group.members or []):
            await self.db.delete(member)
        await self.db.flush()
        await self.db.delete(group)
        await self.db.commit()
        return True

    async def cleanup_orphan_members(self) -> int:
        """清理已无对应测试组的成员记录（历史残留）。"""
        from sqlalchemy import delete, select

        active_group_ids = select(TestGroupModel.id)
        result = await self.db.execute(
            select(TestGroupMemberModel).where(
                TestGroupMemberModel.group_id.not_in(active_group_ids)
            )
        )
        orphans = list(result.scalars().all())
        if not orphans:
            return 0
        for m in orphans:
            await self.db.delete(m)
        await self.db.commit()
        return len(orphans)

    async def update_settings(
        self,
        group_id: str,
        *,
        name: str = "",
        room: dict | None = None,
        members: list[dict] | None = None,
    ) -> TestGroupModel:
        group = await self.get_by_id(group_id)
        if not group:
            raise ValueError("测试组不存在")
        if group.status == "running":
            raise ValueError("测试组正在测试中，无法修改设置")
        if group.status in ("completed", "cancelled"):
            raise ValueError("测试组已结束，无法修改设置")

        if name.strip():
            group.name = name.strip()

        if room is not None:
            current = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
            for key in ("room_id", "game_device_id", "razz_value", "banker", "room_name"):
                if key in room:
                    current[key] = room[key]
            if current.get("room_id") is None:
                current["room_id"] = settings.make_deal_room_id
            if not current.get("game_device_id"):
                current["game_device_id"] = "MOCK-DEVICE-001"
            if current.get("razz_value") is None:
                current["razz_value"] = settings.make_deal_razz_value
            if current.get("banker") is None:
                current["banker"] = settings.make_deal_banker
            group.settings = current

        if members is not None:
            role_count = group.role_count or 3
            if len(members) != role_count:
                raise ValueError(f"请为 {role_count} 个机器人角色全部指定设备")
            role_ids = [int(m["role_id"]) for m in members]
            if len(set(role_ids)) != role_count or sorted(role_ids) != list(range(role_count)):
                raise ValueError(f"role_id 须为 0~{role_count - 1} 且不重复")
            device_ids = [str(m["device_id"]).strip() for m in members]
            if len(set(device_ids)) != role_count:
                raise ValueError("同一测试组内不能重复分配同一台机器人")
            if any(not did for did in device_ids):
                raise ValueError("device_id 不能为空")

            assigned_elsewhere = await self.get_globally_assigned_device_ids()
            current_member_devices = {m.device_id for m in (group.members or [])}
            for did in device_ids:
                if did in assigned_elsewhere and did not in current_member_devices:
                    raise ValueError(f"机器人 {did} 已在其他活跃测试组中")

            all_devices = await self.get_connected_devices_ordered()
            device_map = {d.device_id: d for d in all_devices}
            device_svc = DeviceService(self.db)
            for did in device_ids:
                if did in device_map:
                    continue
                device = await device_svc.get_by_device_id(did)
                if device and device.status in ("connected", "connecting"):
                    device_map[did] = device
            missing = [did for did in device_ids if did not in device_map]
            if missing:
                raise ValueError(f"机器人不可用或未在线：{', '.join(missing)}")

            for m in list(group.members or []):
                await self.db.delete(m)
            await self.db.flush()

            join_order_base = len(await self.get_globally_assigned_device_ids())
            for item in sorted(members, key=lambda x: int(x["role_id"])):
                role_id = int(item["role_id"])
                device_id = str(item["device_id"]).strip()
                device = device_map[device_id]
                member = TestGroupMemberModel(
                    group_id=group.id,
                    device_id=device_id,
                    role_id=role_id,
                    join_order=join_order_base + role_id,
                    status="connected" if device.status == "connected" else "assigned",
                )
                self.db.add(member)

            locked_settings = _normalize_group_settings(
                group.settings if isinstance(group.settings, dict) else {}
            )
            locked_settings["members_locked"] = True
            group.settings = locked_settings

        group.updated_at = _utcnow()
        await self.db.commit()
        await self.db.refresh(group)
        recalculated = await self.recalculate_group_status(group.id)
        return recalculated or group

    async def lock_members_assignment(self, group_id: str) -> Optional[TestGroupModel]:
        group = await self.get_by_id(group_id)
        if not group:
            return None
        locked_settings = _normalize_group_settings(
            group.settings if isinstance(group.settings, dict) else {}
        )
        locked_settings["members_locked"] = True
        group.settings = locked_settings
        group.updated_at = _utcnow()
        await self.db.commit()
        return await self.get_by_id(group_id)

    @staticmethod
    def fmt_dt(dt: datetime | None) -> str:
        return _fmt_dt(dt)
