from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.business.make_deal_service import build_play_script_preview_from_scenario
from app.core.automation_enums import make_deal_id_to_card_enum
from app.core.config import settings
from app.models import ClientDeviceModel, TestCaseModel, TestGroupMemberModel, TestGroupModel, TestScenarioModel
from app.schemas.deck_config import deck_config_from_app
from app.services.app_id_service import AppIdService
from app.services.card_type_played_service import CardTypePlayedService
from app.services.device_service import DeviceService, is_simulated_device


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


MAKE_DEAL_RULES_TEXT = (
    "组牌规则：\n"
    "1. 按场景 card_type_plan 从牌库选取目标牌型，嵌入各角色 Chair 手牌；\n"
    "2. 非必要牌位随机补满至 17 张，底牌 Bottom 单独生成 3 张；\n"
    "3. 主角（protagonist_robot_id）为地主（Banker）并拿底牌，手牌 = Chair + 底牌；\n"
    "4. 出牌剧本 = 场景规划步 + 主角按牌库策略续出至手牌打完（片段末尾牌权不影响续出）；\n"
    "5. 每轮依次跑完所有绑定场景后再进入下一轮并重新造牌；同一场景各轮组牌结果按轮次页分别记录。"
)


def _rounds_per_scenario(settings: dict[str, Any]) -> int:
    try:
        return max(1, min(99, int(settings.get("rounds_per_scenario") or 1)))
    except (TypeError, ValueError):
        return 1


def _scenario_round_page_no(deal_round_index: int) -> int:
    """同一场景内的页码（第几次组牌/出牌剧本，从 1 起）。"""
    return int(deal_round_index) + 1


SETUP_EVENT_ORDER: dict[str, int] = {
    "enter_game_hall": 1,
    "into_room": 2,
    "ready_game": 3,
}


def _pending_step_results(full_seq: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "step": int(step.get("step") or 0),
            "actor": str(step.get("actor") or ""),
            "action": str(step.get("action") or step.get("command") or ""),
            "command": str(step.get("action") or step.get("command") or ""),
            "cards": [str(c) for c in (step.get("cards") or [])],
            "card_type": str(step.get("card_type") or ""),
            "minor_size": step.get("minor_size"),
            "source": str(step.get("source") or ""),
            "purpose": str(step.get("purpose") or step.get("note") or ""),
            "status": "pending",
            "compare_result": "",
            "device_id": "",
            "before_snapshot": {},
            "after_snapshot": {},
            "before_screenshot_url": "",
            "after_screenshot_url": "",
            "result": {},
        }
        for step in full_seq
        if isinstance(step, dict)
    ]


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
        "rounds_per_scenario": max(1, min(99, int(data.get("rounds_per_scenario") or 1))),
        "deal_round_index": max(0, int(data.get("deal_round_index") or 0)),
        "run_records": data.get("run_records") if isinstance(data.get("run_records"), list) else [],
        "active_round_deal": data.get("active_round_deal")
        if isinstance(data.get("active_round_deal"), dict)
        else None,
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
        return await self.recalculate_group_status(group_id)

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

    def peek_active_scenario(self, group: TestGroupModel) -> Optional[tuple[str, str]]:
        """返回测试组当前应执行的场景（不修改 settings）。"""
        if group.status != "running":
            return None
        entries = _bound_scenario_entries(group)
        if not entries:
            return None
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        idx = int(cfg.get("scenario_round_index") or 0)
        if idx < 0 or idx >= len(entries):
            return None
        nxt = entries[idx]
        title = str(nxt.get("title") or nxt.get("test_case_title") or "")
        return str(nxt.get("test_scenario_id") or "").strip(), title

    def active_round_deal_matches(
        self,
        group: TestGroupModel,
        scenario_id: str,
    ) -> bool:
        """当前 settings.active_round_deal 是否已覆盖指定场景与轮次。"""
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        active = cfg.get("active_round_deal")
        if not isinstance(active, dict):
            return False
        return (
            str(active.get("scenario_id") or "").strip() == scenario_id.strip()
            and int(active.get("scenario_index") or -1) == int(cfg.get("scenario_round_index") or 0)
            and int(active.get("deal_round_index") or -1) == int(cfg.get("deal_round_index") or 0)
        )

    async def resolve_next_scenario(
        self,
        group: TestGroupModel,
        current_scenario_id: str,
    ) -> Optional[tuple[str, str]]:
        """当前场景完成后返回下一场景；本轮场景跑完后进入下一轮（重新造牌）或结束测试。"""
        entries = _bound_scenario_entries(group)
        ids = [str(e.get("test_scenario_id") or "").strip() for e in entries]
        if not ids:
            return None
        cur = current_scenario_id.strip()
        try:
            cur_idx = ids.index(cur)
        except ValueError:
            return None

        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        if str(cfg.get("last_completed_scenario_id") or "").strip() == cur:
            return self.peek_active_scenario(group)
        rounds_per = _rounds_per_scenario(cfg)
        deal_round_idx = int(cfg.get("deal_round_index") or 0)
        scenario_count = len(ids)

        next_idx = cur_idx + 1
        if next_idx < len(ids):
            nxt = entries[next_idx]
            cfg["scenario_round_index"] = next_idx
            cfg["last_completed_scenario_id"] = cur
            group.settings = cfg
            group.updated_at = _utcnow()
            await self.db.commit()
            await self.db.refresh(group)
            title = str(nxt.get("title") or nxt.get("test_case_title") or "")
            return str(nxt.get("test_scenario_id") or "").strip(), title

        if deal_round_idx + 1 < rounds_per:
            nxt = entries[0]
            cfg["scenario_round_index"] = 0
            cfg["deal_round_index"] = deal_round_idx + 1
            cfg["last_completed_scenario_id"] = cur
            group.settings = cfg
            group.updated_at = _utcnow()
            await self.db.commit()
            await self.db.refresh(group)
            title = str(nxt.get("title") or nxt.get("test_case_title") or "")
            return str(nxt.get("test_scenario_id") or "").strip(), title

        group.status = "completed"
        group.completed_at = _utcnow()
        group.updated_at = _utcnow()
        cfg["last_completed_scenario_id"] = cur
        group.settings = cfg
        await self.db.commit()
        await self.db.refresh(group)
        return None

    def _deal_snapshot_from_preview(
        self,
        preview: dict[str, Any],
        *,
        scenario_index: int,
        deal_round_index: int,
        scenario_id: str,
        role_count: int,
    ) -> dict[str, Any]:
        from app.business.card_library_deal import chair_enums_from_deal_payload

        script = preview.get("play_script") if isinstance(preview.get("play_script"), dict) else {}
        full_seq = list(script.get("full_play_sequence") or [])
        payload = preview.get("payload") if isinstance(preview.get("payload"), dict) else {}
        init_hands: dict[str, list[str]] = {}
        for role in range(role_count):
            key = str(role)
            init_hands[key] = chair_enums_from_deal_payload(payload, key, role_count=role_count)
        banker_raw = payload.get("Banker")
        try:
            banker_chair = int(banker_raw) if banker_raw is not None else None
        except (TypeError, ValueError):
            banker_chair = None
        from app.core.automation_enums import chair_seat_to_robot_role

        banker_int = (
            chair_seat_to_robot_role(banker_chair, role_count) if banker_chair is not None else None
        )
        bottom_cards = self._bottom_cards_from_payload(payload)
        page_no = _scenario_round_page_no(deal_round_index)
        return {
            "page_no": page_no,
            "scenario_index": scenario_index,
            "scenario_id": scenario_id,
            "deal_round_index": deal_round_index,
            "deal_round_no": deal_round_index + 1,
            "banker": banker_int,
            "init_hands": init_hands,
            "bottom_cards": bottom_cards,
            "full_play_sequence": full_seq,
            "make_deal_payload": payload,
            "current_step": 0,
            "step_results": _pending_step_results(full_seq),
            "setup_events": [],
            "status": "running",
        }

    async def capture_active_round_deal(
        self,
        group_id: str,
        scenario_id: str,
        *,
        payload: dict[str, Any],
        fill_meta: dict[str, Any],
        scenario_json: dict[str, Any],
        role_count: int,
        played_item_ids: set[tuple[str, int]] | None = None,
    ) -> None:
        """造牌成功后，将本轮牌组与剧本写入 settings.active_round_deal。"""
        from app.business.make_deal_service import build_play_script_preview_from_payload

        group = await self.get_by_id(group_id)
        if not group:
            return
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        scenario_idx = int(cfg.get("scenario_round_index") or 0)
        deal_round_idx = int(cfg.get("deal_round_index") or 0)
        preview = build_play_script_preview_from_payload(
            scenario_json,
            payload,
            fill_meta,
            role_count=role_count,
            played_item_ids=played_item_ids or set(),
        )
        snapshot = self._deal_snapshot_from_preview(
            preview,
            scenario_index=scenario_idx,
            deal_round_index=deal_round_idx,
            scenario_id=scenario_id.strip(),
            role_count=role_count,
        )
        cfg["active_round_deal"] = snapshot
        group.settings = cfg
        group.updated_at = _utcnow()
        await self.db.commit()

    async def append_setup_event(
        self,
        group_id: str,
        *,
        method: str,
        actor: str,
        device_id: str = "",
        session_id: str = "",
        code: int = 0,
        message: str = "ok",
        screenshot_url: str = "",
    ) -> None:
        """记录进房/准备等 RPC 事件到 active_round_deal.setup_events。"""
        group = await self.get_by_id(group_id)
        if not group:
            return
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        active = cfg.get("active_round_deal")
        if not isinstance(active, dict):
            return
        active = dict(active)
        events = [
            e for e in (active.get("setup_events") or []) if isinstance(e, dict)
        ]
        method_key = str(method or "").strip()
        actor_key = str(actor or "").strip()
        session_key = str(session_id or "").strip()
        status = "done" if int(code or 0) == 0 else "failed"
        shot = str(screenshot_url or "").strip()
        for ev in events:
            if (
                str(ev.get("method") or "") == method_key
                and str(ev.get("actor") or "") == actor_key
                and str(ev.get("session_id") or "") == session_key
            ):
                ev["status"] = status
                ev["message"] = str(message or "")
                ev["device_id"] = device_id.strip() or str(ev.get("device_id") or "")
                if shot:
                    ev["screenshot_url"] = shot
                ev["recorded_at"] = _fmt_dt(_utcnow())
                break
        else:
            row: dict[str, Any] = {
                "order": SETUP_EVENT_ORDER.get(method_key, 99),
                "method": method_key,
                "actor": actor_key,
                "device_id": device_id.strip(),
                "session_id": session_key,
                "status": status,
                "message": str(message or ""),
                "source": "setup",
                "recorded_at": _fmt_dt(_utcnow()),
            }
            if shot:
                row["screenshot_url"] = shot
            events.append(row)
        events.sort(key=lambda e: (int(e.get("order") or 99), str(e.get("actor") or "")))
        active["setup_events"] = events
        cfg["active_round_deal"] = active
        group.settings = cfg
        group.updated_at = _utcnow()
        await self.db.commit()

    async def archive_current_round(
        self,
        group_id: str,
        *,
        scenario_id: str,
        full_seq: list[dict[str, Any]] | None = None,
        step_results: list[dict[str, Any]] | None = None,
        current_step: int = 0,
        status: str = "completed",
    ) -> None:
        """将当前轮次测试结果写入 run_records。"""
        group = await self.get_by_id(group_id)
        if not group:
            return
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        scenario_idx = int(cfg.get("scenario_round_index") or 0)
        deal_round_idx = int(cfg.get("deal_round_index") or 0)
        rounds_per = _rounds_per_scenario(cfg)
        active = cfg.get("active_round_deal") if isinstance(cfg.get("active_round_deal"), dict) else {}
        page_no = _scenario_round_page_no(deal_round_idx)

        record = {
            "page_no": page_no,
            "scenario_index": scenario_idx,
            "scenario_id": scenario_id.strip(),
            "deal_round_index": deal_round_idx,
            "deal_round_no": deal_round_idx + 1,
            "rounds_per_scenario": rounds_per,
            "status": status,
            "archived_at": _fmt_dt(_utcnow()),
            "banker": active.get("banker"),
            "init_hands": active.get("init_hands") if isinstance(active.get("init_hands"), dict) else {},
            "bottom_cards": list(active.get("bottom_cards") or []),
            "full_play_sequence": list(full_seq or active.get("full_play_sequence") or []),
            "step_results": list(step_results or active.get("step_results") or []),
            "setup_events": list(active.get("setup_events") or []),
            "current_step": int(current_step or 0),
        }
        run_records = [
            r
            for r in (cfg.get("run_records") or [])
            if isinstance(r, dict)
            and not (
                int(r.get("scenario_index") or -1) == scenario_idx
                and int(r.get("deal_round_index") or -1) == deal_round_idx
            )
        ]
        run_records.append(record)
        run_records.sort(
            key=lambda r: (
                int(r.get("scenario_index") or 0),
                int(r.get("deal_round_index") or 0),
            )
        )
        cfg["run_records"] = run_records
        cfg.pop("active_round_deal", None)
        group.settings = cfg
        group.updated_at = _utcnow()
        await self.db.commit()

    async def archive_completed_round_snapshot(
        self,
        group_id: str,
        *,
        scenario_id: str,
        scenario_index: int,
        deal_round_index: int,
        active_deal: dict[str, Any] | None = None,
        full_seq: list[dict[str, Any]] | None = None,
        step_results: list[dict[str, Any]] | None = None,
        current_step: int = 0,
        status: str = "completed",
    ) -> None:
        """将已完成轮次写入 run_records（显式索引，可在推进下一场景后异步落库）。"""
        group = await self.get_by_id(group_id)
        if not group:
            return
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        rounds_per = _rounds_per_scenario(cfg)
        active = dict(active_deal) if isinstance(active_deal, dict) else {}
        page_no = _scenario_round_page_no(deal_round_index)
        record = {
            "page_no": page_no,
            "scenario_index": int(scenario_index),
            "scenario_id": scenario_id.strip(),
            "deal_round_index": int(deal_round_index),
            "deal_round_no": int(deal_round_index) + 1,
            "rounds_per_scenario": rounds_per,
            "status": status,
            "archived_at": _fmt_dt(_utcnow()),
            "banker": active.get("banker"),
            "init_hands": active.get("init_hands") if isinstance(active.get("init_hands"), dict) else {},
            "bottom_cards": list(active.get("bottom_cards") or []),
            "full_play_sequence": list(full_seq or active.get("full_play_sequence") or []),
            "step_results": list(step_results or active.get("step_results") or []),
            "setup_events": list(active.get("setup_events") or []),
            "current_step": int(current_step or 0),
        }
        run_records = [
            r
            for r in (cfg.get("run_records") or [])
            if isinstance(r, dict)
            and not (
                int(r.get("scenario_index") or -1) == int(scenario_index)
                and int(r.get("deal_round_index") or -1) == int(deal_round_index)
            )
        ]
        run_records.append(record)
        run_records.sort(
            key=lambda r: (
                int(r.get("scenario_index") or 0),
                int(r.get("deal_round_index") or 0),
            )
        )
        cfg["run_records"] = run_records
        cfg.pop("active_round_deal", None)
        group.settings = cfg
        group.updated_at = _utcnow()
        await self.db.commit()

    async def sync_active_round_progress(
        self,
        group_id: str,
        *,
        step_results: list[dict[str, Any]],
        current_step: int = 0,
    ) -> None:
        """每步出牌后，将 step_results 写入 settings.active_round_deal 并落库。"""
        group = await self.get_by_id(group_id)
        if not group:
            return
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        active = cfg.get("active_round_deal")
        if not isinstance(active, dict):
            return
        active = dict(active)
        active["step_results"] = list(step_results)
        active["current_step"] = int(current_step or 0)
        cfg["active_round_deal"] = active
        group.settings = cfg
        group.updated_at = _utcnow()
        await self.db.commit()

    async def reset_test_run_state(self, group_id: str) -> None:
        """开始新一轮测试前重置轮次与结果记录。"""
        group = await self.get_by_id(group_id)
        if not group:
            return
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        cfg["scenario_round_index"] = 0
        cfg["deal_round_index"] = 0
        cfg["run_records"] = []
        cfg.pop("active_round_deal", None)
        cfg.pop("last_completed_scenario_id", None)
        group.settings = cfg
        group.updated_at = _utcnow()
        await self.db.commit()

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
            for key in ("room_id", "game_device_id", "razz_value", "banker", "room_name", "rounds_per_scenario"):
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
                if device and (
                    device.status in ("connected", "connecting") or is_simulated_device(device)
                ):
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

    @staticmethod
    def _bottom_cards_from_payload(payload: dict[str, Any]) -> list[str]:
        pipe = str(payload.get("Bottom") or "")
        cards: list[str] = []
        for part in pipe.split("|"):
            part = part.strip()
            if part.isdigit():
                cards.append(make_deal_id_to_card_enum(int(part)))
        return cards

    @staticmethod
    def _planned_hands_from_scenario_json(
        sj: dict[str, Any],
        role_count: int = 3,
    ) -> dict[str, list[str]]:
        """场景 JSON 中的规划必要牌（backend init_hands / table_state.hands）。"""
        backend = sj.get("backend_payload") if isinstance(sj.get("backend_payload"), dict) else {}
        table_state = sj.get("table_state") if isinstance(sj.get("table_state"), dict) else {}
        raw = backend.get("init_hands") or table_state.get("hands") or {}
        if not isinstance(raw, dict):
            raw = {}

        hands: dict[str, list[str]] = {}
        rc = max(2, min(9, int(role_count or 3)))
        for role in range(rc):
            key = str(role)
            cards = raw.get(key) or raw.get(f"Chair{key}") or raw.get(role) or []
            if isinstance(cards, list):
                hands[key] = [str(c) for c in cards if c is not None and str(c).strip()]
        for k, v in raw.items():
            ks = str(k)
            if ks in hands or not isinstance(v, list):
                continue
            hands[ks] = [str(c) for c in v if c is not None and str(c).strip()]
        return hands

    @staticmethod
    def _planned_play_sequence_from_scenario(sj: dict[str, Any]) -> list[dict[str, Any]]:
        """场景规划出牌步骤（不含牌库续出）。"""
        import copy

        raw = sj.get("play_sequence")
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for i, step in enumerate(raw):
            if not isinstance(step, dict):
                continue
            row = copy.deepcopy(step)
            row.setdefault("step", i + 1)
            row.setdefault("source", "scenario")
            out.append(row)
        return out

    @staticmethod
    def _apply_planned_scenario_page(
        planned_hands: dict[str, list[str]],
        planned_play_seq: list[dict[str, Any]],
        *,
        banker: int | None = None,
    ) -> dict[str, Any]:
        return {
            "init_hands": dict(planned_hands),
            "bottom_cards": [],
            "full_play_sequence": list(planned_play_seq),
            "step_results": _pending_step_results(planned_play_seq),
            "current_step": 0,
            "banker": banker,
            "status": "planned",
        }

    async def _build_scenario_deal_preview(
        self,
        group: TestGroupModel,
        scenario: TestScenarioModel,
        sj: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], dict[str, list[str]], int | None, list[str]]:
        """生成完整出牌序列与造牌后各角色手牌。"""
        group_settings = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        app = await AppIdService(self.db).get_by_id(scenario.app_id)
        if app:
            deck_cfg = deck_config_from_app(app)
            role_count = int(app.role_count or 3)
        else:
            from app.schemas.deck_config import AppDeckConfig

            deck_cfg = AppDeckConfig()
            role_count = 3

        played = await CardTypePlayedService(self.db).get_played_set(scenario.app_id)
        razz_value = group_settings.get("razz_value")
        if razz_value is None:
            razz_value = settings.make_deal_razz_value
        banker = group_settings.get("banker")
        if banker is None:
            banker = settings.make_deal_banker
        room_id = group_settings.get("room_id")
        if room_id is None:
            room_id = settings.make_deal_room_id

        try:
            preview = build_play_script_preview_from_scenario(
                sj,
                app_id=scenario.app_id,
                played_item_ids=played,
                razz_value=int(razz_value),
                banker=int(banker),
                room_id=int(room_id),
                deck_config=deck_cfg,
                role_count=role_count,
            )
        except Exception:
            return list(sj.get("play_sequence") or []), {}, banker, []

        script = preview.get("play_script") if isinstance(preview.get("play_script"), dict) else {}
        full_seq = list(script.get("full_play_sequence") or [])
        payload = preview.get("payload") if isinstance(preview.get("payload"), dict) else {}

        from app.business.card_library_deal import chair_enums_from_deal_payload

        init_hands: dict[str, list[str]] = {}
        for role in range(role_count):
            key = str(role)
            init_hands[key] = chair_enums_from_deal_payload(payload, key, role_count=role_count)

        resolved_banker = payload.get("Banker", banker)
        try:
            banker_chair = int(resolved_banker) if resolved_banker is not None else None
        except (TypeError, ValueError):
            banker_chair = int(banker) if banker is not None else None
        from app.core.automation_enums import chair_seat_to_robot_role

        banker_int = (
            chair_seat_to_robot_role(banker_chair, role_count) if banker_chair is not None else None
        )

        bottom_cards = self._bottom_cards_from_payload(payload)
        return full_seq, init_hands, banker_int, bottom_cards

    async def get_test_plan(self, group_id: str) -> Optional[dict]:
        """返回测试组绑定的场景列表及每场景的牌型计划、出牌剧本（含多轮分页）。"""
        group = await self.get_by_id(group_id)
        if not group:
            return None

        entries = _bound_scenario_entries(group)
        group_settings = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        round_idx = int(group_settings.get("scenario_round_index") or 0)
        deal_round_idx = int(group_settings.get("deal_round_index") or 0)
        rounds_per = _rounds_per_scenario(group_settings)
        run_records = [
            r for r in (group_settings.get("run_records") or []) if isinstance(r, dict)
        ]
        active_deal = (
            group_settings.get("active_round_deal")
            if isinstance(group_settings.get("active_round_deal"), dict)
            else None
        )
        is_running = (group.status or "") == "running"
        current_deal_round_no = deal_round_idx + 1 if is_running else 0

        scenarios_out: list[dict] = []
        role_devices: dict[str, dict] = {}
        for member in sorted(list(group.members or []), key=lambda m: m.role_id):
            did = str(member.device_id or "")
            dev = await DeviceService(self.db).get_by_device_id(did) if did else None
            role_devices[str(member.role_id)] = {
                "device_id": did,
                "device_name": (dev.device_name if dev else "") or did,
            }

        for i, entry in enumerate(entries):
            sid = str(entry.get("test_scenario_id") or "").strip()
            if not sid:
                continue

            scenario = await self.db.get(TestScenarioModel, sid)
            sj: dict = {}
            if scenario and isinstance(scenario.scenario_json, dict):
                sj = scenario.scenario_json

            raw_ctp = sj.get("card_type_plan")
            ctp = raw_ctp if isinstance(raw_ctp, dict) else {}
            verify_raw = sj.get("verify_points")
            verify_points: list[str] = []
            if isinstance(verify_raw, list):
                verify_points = [str(v) for v in verify_raw if v is not None and str(v).strip()]

            play_seq = sj.get("play_sequence")
            robot_scr = sj.get("robot_script")

            role_count = int(group.role_count or 3)
            if scenario and scenario.app_id:
                app = await AppIdService(self.db).get_by_id(scenario.app_id)
                if app:
                    role_count = int(app.role_count or role_count)

            planned_hands = self._planned_hands_from_scenario_json(sj, role_count)
            planned_play_seq = self._planned_play_sequence_from_scenario(sj)
            from app.business.card_library_deal import (
                protagonist_robot_id_from_scenario,
                resolve_banker_for_scenario,
            )

            banker_fallback = group_settings.get("banker")
            if banker_fallback is None:
                banker_fallback = settings.make_deal_banker
            planned_banker = resolve_banker_for_scenario(sj, banker_fallback)
            protagonist_robot_id = protagonist_robot_id_from_scenario(sj)

            preview_full_seq: list[dict] = []
            preview_init_hands: dict[str, list[str]] = {}
            preview_banker: int | None = planned_banker
            preview_bottom: list[str] = []
            is_current_scenario = is_running and i == round_idx
            if scenario and is_current_scenario:
                active_matches = (
                    isinstance(active_deal, dict)
                    and int(active_deal.get("scenario_index") or -1) == i
                    and int(active_deal.get("deal_round_index") or -1) == deal_round_idx
                    and bool(active_deal.get("full_play_sequence"))
                )
                if active_matches:
                    preview_full_seq = list(active_deal.get("full_play_sequence") or [])
                    preview_init_hands = dict(active_deal.get("init_hands") or {})
                    if active_deal.get("banker") is not None:
                        preview_banker = active_deal.get("banker")
                    preview_bottom = list(active_deal.get("bottom_cards") or [])
                else:
                    preview_full_seq, preview_init_hands, preview_banker, preview_bottom = (
                        await self._build_scenario_deal_preview(group, scenario, sj)
                    )

            round_pages: list[dict] = []
            scenario_current_step = 0
            scenario_step_results: list[dict] = []
            scenario_setup_events: list[dict] = []
            scenario_full_seq: list[dict] = []
            scenario_init_hands: dict[str, list[str]] = {}
            scenario_bottom: list[str] = []
            scenario_banker: int | None = preview_banker

            for deal_r in range(rounds_per):
                page_no = _scenario_round_page_no(deal_r)
                record = next(
                    (
                        r
                        for r in run_records
                        if int(r.get("scenario_index") or -1) == i
                        and int(r.get("deal_round_index") or -1) == deal_r
                    ),
                    None,
                )
                is_current_round = is_running and i == round_idx and deal_r == deal_round_idx
                is_round_completed = False
                if record and str(record.get("status") or "") in ("completed", "failed"):
                    is_round_completed = True
                elif (group.status or "") == "completed":
                    is_round_completed = True
                elif is_running:
                    if deal_r < deal_round_idx:
                        is_round_completed = True
                    elif deal_r == deal_round_idx and i < round_idx:
                        is_round_completed = True

                page_full_seq: list[dict] = []
                page_init_hands: dict[str, list[str]] = {}
                page_bottom: list[str] = []
                page_banker: int | None = preview_banker
                page_step_results: list[dict] = []
                page_setup_events: list[dict] = []
                page_current_step = 0
                page_status = "pending"

                if record:
                    page_full_seq = list(record.get("full_play_sequence") or [])
                    page_init_hands = dict(record.get("init_hands") or {})
                    page_bottom = list(record.get("bottom_cards") or [])
                    page_banker = record.get("banker")
                    page_step_results = list(record.get("step_results") or [])
                    page_setup_events = list(record.get("setup_events") or [])
                    page_current_step = int(record.get("current_step") or 0)
                    page_status = str(record.get("status") or "completed")
                elif is_current_round:
                    if (
                        active_deal
                        and int(active_deal.get("scenario_index") or -1) == i
                        and int(active_deal.get("deal_round_index") or -1) == deal_r
                    ):
                        page_full_seq = list(active_deal.get("full_play_sequence") or [])
                        page_init_hands = dict(active_deal.get("init_hands") or {})
                        page_bottom = list(active_deal.get("bottom_cards") or [])
                        page_banker = active_deal.get("banker")
                        page_setup_events = list(active_deal.get("setup_events") or [])
                    elif preview_full_seq:
                        page_full_seq = list(preview_full_seq)
                        page_init_hands = dict(preview_init_hands)
                        page_bottom = list(preview_bottom)
                        page_banker = preview_banker

                    if page_full_seq:
                        from app.services.robot_session_service import RobotSessionService

                        snap = RobotSessionService.build_play_snapshot(group_id, page_full_seq)
                        page_current_step = int(snap.get("current_step") or 0)
                        page_step_results = list(snap.get("step_results") or [])
                    page_status = "running"
                else:
                    planned = self._apply_planned_scenario_page(
                        planned_hands,
                        planned_play_seq,
                        banker=planned_banker,
                    )
                    page_init_hands = planned["init_hands"]
                    page_full_seq = planned["full_play_sequence"]
                    page_step_results = planned["step_results"]
                    page_bottom = planned["bottom_cards"]
                    page_banker = planned["banker"]
                    page_current_step = planned["current_step"]
                    page_status = planned["status"]

                round_pages.append(
                    {
                        "page_no": page_no,
                        "deal_round_index": deal_r,
                        "deal_round_no": deal_r + 1,
                        "is_current": is_current_round,
                        "is_completed": is_round_completed,
                        "status": page_status,
                        "banker": page_banker,
                        "init_hands": page_init_hands,
                        "bottom_cards": page_bottom,
                        "full_play_sequence": page_full_seq,
                        "current_step": page_current_step,
                        "step_results": page_step_results,
                        "setup_events": page_setup_events,
                    }
                )

                if is_current_round:
                    scenario_current_step = page_current_step
                    scenario_step_results = page_step_results
                    scenario_setup_events = page_setup_events
                    scenario_full_seq = page_full_seq
                    scenario_init_hands = page_init_hands
                    scenario_bottom = page_bottom
                    scenario_banker = page_banker

            if not scenario_full_seq and round_pages:
                pick = next((p for p in round_pages if p.get("is_current")), round_pages[0])
                scenario_full_seq = list(pick.get("full_play_sequence") or [])
                scenario_init_hands = dict(pick.get("init_hands") or {})
                scenario_bottom = list(pick.get("bottom_cards") or [])
                scenario_banker = pick.get("banker")
                scenario_step_results = list(pick.get("step_results") or [])
                scenario_setup_events = list(pick.get("setup_events") or [])
                scenario_current_step = int(pick.get("current_step") or 0)

            if not scenario_init_hands and planned_hands:
                scenario_init_hands = dict(planned_hands)
            if not scenario_full_seq and planned_play_seq:
                scenario_full_seq = list(planned_play_seq)
                scenario_step_results = _pending_step_results(planned_play_seq)

            scenario_completed = is_running and i < round_idx
            if (group.status or "") == "completed":
                scenario_completed = True

            case_title = str(entry.get("test_case_title") or "")
            case_id = str(entry.get("test_case_id") or "")
            if scenario and not case_id:
                case_id = scenario.test_case_id or ""
            if not case_title and case_id:
                case = await self.db.get(TestCaseModel, case_id)
                if case:
                    case_title = case.title or ""

            title = str(entry.get("title") or "") or (scenario.title if scenario else "") or "测试场景"
            summary = str(entry.get("summary") or "") or (scenario.summary if scenario else "") or str(
                sj.get("scenario_summary") or ""
            )
            status = str(entry.get("status") or "") or (scenario.status if scenario else "") or "ready"

            is_current_scenario = is_running and i == round_idx
            scenarios_out.append(
                {
                    "test_scenario_id": sid,
                    "test_case_id": case_id,
                    "title": title,
                    "test_case_title": case_title,
                    "summary": summary,
                    "status": status,
                    "order_index": i,
                    "is_current": is_current_scenario,
                    "is_completed": scenario_completed,
                    "rounds_per_scenario": rounds_per,
                    "round_page_count": rounds_per,
                    "current_round_page": (deal_round_idx + 1) if is_current_scenario else 0,
                    "round_pages": round_pages,
                    "card_type_plan": {
                        "type": str(ctp.get("type") or ""),
                        "minor_size": int(ctp.get("minor_size") or 0),
                        "type_value_hint": str(ctp.get("type_value_hint") or ""),
                    },
                    "play_sequence": play_seq if isinstance(play_seq, list) else [],
                    "robot_script": robot_scr if isinstance(robot_scr, list) else [],
                    "verify_points": verify_points,
                    "full_play_sequence": scenario_full_seq,
                    "banker": scenario_banker,
                    "protagonist_robot_id": protagonist_robot_id,
                    "init_hands": scenario_init_hands,
                    "bottom_cards": scenario_bottom,
                    "current_step": scenario_current_step,
                    "step_results": scenario_step_results,
                    "setup_events": scenario_setup_events,
                }
            )

        return {
            "group_id": group.id,
            "group_name": group.name or "测试组",
            "group_status": group.status or "forming",
            "scenario_round_index": round_idx if is_running else 0,
            "deal_round_index": deal_round_idx if is_running else 0,
            "rounds_per_scenario": rounds_per,
            "current_deal_round_no": current_deal_round_no,
            "make_deal_rules": MAKE_DEAL_RULES_TEXT,
            "role_devices": role_devices,
            "run_records": [
                r for r in run_records if isinstance(r, dict)
            ],
            "scenarios": scenarios_out,
        }
