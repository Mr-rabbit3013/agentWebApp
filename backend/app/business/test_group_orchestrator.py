"""
测试组编排：手动编组、Mock 凑桌、开始测试等。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClientDeviceModel, TestGroupModel, TestScenarioModel
from app.schemas.robot_sessions import RobotMockMakeDealBrief
from app.services.app_id_service import AppIdService
from app.services.device_service import DeviceService, is_simulated_device
from app.services.test_group_service import (
    TestGroupService,
    _bound_scenario_entries,
    _normalize_group_settings,
)
from app.services.device_ws_manager import device_ws_manager
from app.services.robot_session_service import RobotSessionService
from app.services.worker_status_handler import schedule_worker_status_callback

VIRTUAL_ROBOT_PREFIX = "virtual-robot"

logger = logging.getLogger(__name__)


DEFAULT_MOCK_GROUP_SESSION_ID = "mock-default"


@dataclass
class TestGroupLaunchResult:
    group: TestGroupModel
    sessions: list[dict] = field(default_factory=list)
    workers_started: int = 0
    make_deal_success: bool = False
    make_deal_message: str = ""


@dataclass
class MockGroupJoinResult:
    group: TestGroupModel
    role_id: int
    group_ready: bool
    member_count: int
    already_member: bool = False


class MockGroupFullError(Exception):
    """Mock 凑桌 sessionID 对应测试组已满。"""


def _is_simulated_device(device: ClientDeviceModel) -> bool:
    return is_simulated_device(device)


class TestGroupOrchestrator:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.group_svc = TestGroupService(db)
        self.app_svc = AppIdService(db)
        self.device_svc = DeviceService(db)

    async def on_device_offline(self, device_id: str) -> None:
        """设备断开/注销时：若正在测试则停止测试组，否则从凑组中移除。"""
        running = await self.group_svc.find_running_group_for_device(device_id)
        if running:
            await self.stop_running_test(
                running.id,
                stopped_by_device_id=device_id,
                reason="设备离线",
            )
            return
        affected = await self.group_svc.remove_device_from_active_groups(device_id)
        for gid in affected:
            await self.group_svc.recalculate_group_status(gid)

    async def on_worker_stopped(self, device_id: str, *, reason: str = "") -> None:
        """Worker 子进程异常退出或断开时，停止对应运行中的测试组。"""
        group = await self.group_svc.find_running_group_for_device(device_id.strip())
        if not group:
            return
        logger.info(
            "设备 %s worker 中断，停止测试组 %s：%s",
            device_id,
            group.id,
            reason,
        )
        await self.stop_running_test(
            group.id,
            stopped_by_device_id=device_id,
            reason=reason or "worker 中断",
        )

    async def stop_running_test(
        self,
        group_id: str,
        *,
        stopped_by_device_id: str = "",
        reason: str = "",
    ) -> tuple[Optional[TestGroupModel], int]:
        group = await self.group_svc.get_by_id(group_id)
        if not group or group.status != "running":
            return group, 0

        workers_disconnected = 0
        for member in list(group.members or []):
            pid = device_ws_manager.get_subprocess_pid(member.device_id)
            if pid is not None:
                await device_ws_manager.disconnect(member.device_id)
                workers_disconnected += 1

        settings = _normalize_group_settings(
            group.settings if isinstance(group.settings, dict) else {}
        )
        active = settings.get("active_round_deal")
        if isinstance(active, dict):
            full_seq = list(active.get("full_play_sequence") or [])
            if full_seq:
                snap = RobotSessionService.build_play_snapshot(group_id, full_seq)
                scenario_id = str(active.get("scenario_id") or "")
                await self.group_svc.archive_current_round(
                    group_id,
                    scenario_id=scenario_id,
                    full_seq=full_seq,
                    step_results=list(snap.get("step_results") or []),
                    current_step=int(snap.get("current_step") or 0),
                    status="failed",
                )
                group = await self.group_svc.get_by_id(group_id) or group
                settings = _normalize_group_settings(
                    group.settings if isinstance(group.settings, dict) else {}
                )

        RobotSessionService(self.db).clear_sessions_for_group(group_id)

        settings["stop_reason"] = reason or "测试已中断"
        settings["stopped_by_device_id"] = stopped_by_device_id.strip()
        settings["active_sessions"] = []
        group.settings = settings
        group.status = "cancelled"
        group.updated_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(group)
        return group, workers_disconnected

    async def get_runtime_status(self, group_id: str) -> dict:
        """汇总测试组运行中各成员 worker / 会话阶段。"""
        group = await self.group_svc.get_by_id(group_id)
        if not group:
            raise HTTPException(status_code=404, detail="测试组不存在")

        settings = _normalize_group_settings(
            group.settings if isinstance(group.settings, dict) else {}
        )
        active_rows = settings.get("active_sessions")
        if not isinstance(active_rows, list):
            active_rows = []
        session_by_device = {
            str(row.get("device_id") or ""): row
            for row in active_rows
            if isinstance(row, dict) and str(row.get("device_id") or "")
        }

        live_sessions = RobotSessionService.list_sessions_for_group(group_id)
        live_by_device = {s.device_id: s for s in live_sessions}

        bound = _bound_scenario_entries(group)
        round_idx = int(settings.get("scenario_round_index") or 0)
        deal_round_idx = int(settings.get("deal_round_index") or 0)
        rounds_per = max(1, int(settings.get("rounds_per_scenario") or 1))
        if round_idx < 0:
            round_idx = 0
        current_entry = bound[round_idx] if round_idx < len(bound) else (bound[0] if bound else {})
        current_scenario_id = str(current_entry.get("test_scenario_id") or "").strip()
        current_scenario_title = str(current_entry.get("title") or "").strip()

        device_ids = [m.device_id for m in (group.members or [])]
        names: dict[str, str] = {}
        for did in device_ids:
            dev = await self.device_svc.get_by_device_id(did)
            names[did] = (dev.device_name if dev else "") or did

        scenario_titles: dict[str, str] = {}
        members_out: list[dict] = []
        for member in sorted(list(group.members or []), key=lambda m: m.role_id):
            did = member.device_id
            row = session_by_device.get(did) or {}
            session_id = str(row.get("session_id") or "")
            live = live_by_device.get(did)
            if live:
                session_id = live.session_id
                sid = live.scenario_id
                if sid and sid not in scenario_titles:
                    scenario = await self.db.get(TestScenarioModel, sid)
                    if scenario:
                        scenario_titles[sid] = scenario.title or sid
                scenario_id = sid
                scenario_title = scenario_titles.get(sid, sid)
            else:
                scenario_id = current_scenario_id
                scenario_title = current_scenario_title

            dev = await self.device_svc.get_by_device_id(did)
            if dev and _is_simulated_device(dev):
                worker_status = "connected"
            else:
                worker_status = device_ws_manager.get_runtime_status(did)

            members_out.append(
                {
                    "role_id": member.role_id,
                    "device_id": did,
                    "device_name": names.get(did, did),
                    "session_id": session_id,
                    "worker_status": worker_status,
                    "worker_pid": device_ws_manager.get_subprocess_pid(did),
                    "session_phase": live.phase if live else "",
                    "current_step": live.current_step if live else 0,
                    "total_steps": live.total_steps if live else 0,
                    "last_error": live.last_error if live else "",
                    "scenario_id": scenario_id,
                    "scenario_title": scenario_title,
                }
            )

        return {
            "group": group,
            "started_at": TestGroupService.fmt_dt(group.started_at),
            "scenario_round_index": round_idx,
            "deal_round_index": deal_round_idx,
            "rounds_per_scenario": rounds_per,
            "current_scenario_id": current_scenario_id,
            "current_scenario_title": current_scenario_title,
            "bound_scenario_count": len(bound),
            "members": members_out,
        }

    async def join_mock_session_group(
        self,
        *,
        device_id: str,
        mock_session_id: str,
        app_id: str,
        scenario_id: str | None = None,
        game_device_id: str = "",
    ) -> MockGroupJoinResult:
        """相同 mock_session_id 的设备归入同一测试组；满员后拒绝新设备。"""
        app = await self.app_svc.get_by_id(app_id)
        if not app:
            raise ValueError(f"应用不存在: {app_id}")

        role_count = max(2, min(9, app.role_count or 3))
        resolved_sid = (mock_session_id or DEFAULT_MOCK_GROUP_SESSION_ID).strip()
        resolved_device_id = device_id.strip()
        if not resolved_device_id:
            raise ValueError("device_id required")

        device = await self.device_svc.get_by_device_id(resolved_device_id)
        if not device:
            raise ValueError(f"设备不存在: {resolved_device_id}")

        group = await self.group_svc.find_forming_group_by_mock_session_id(resolved_sid)
        assigned_ids = await self.group_svc.get_globally_assigned_device_ids()

        if group:
            members = list(group.members or [])
            for member in members:
                if member.device_id == resolved_device_id:
                    rc = group.role_count or role_count
                    return MockGroupJoinResult(
                        group=group,
                        role_id=member.role_id,
                        group_ready=len(members) >= rc,
                        member_count=len(members),
                        already_member=True,
                    )
            rc = group.role_count or role_count
            if len(members) >= rc:
                raise MockGroupFullError(
                    f"测试组已满（{len(members)}/{rc}），sessionID={resolved_sid}"
                )
        else:
            if resolved_device_id in assigned_ids:
                raise ValueError(f"设备 {resolved_device_id} 已在其他测试组中")
            resolved_game_device_id = game_device_id.strip() or "MOCK-DEVICE-001"
            group = await self.group_svc.create_mock_session_group(
                app_id=app_id,
                role_count=role_count,
                mock_session_id=resolved_sid,
                game_device_id=resolved_game_device_id,
            )
            members = []

        if resolved_device_id in assigned_ids:
            raise ValueError(f"设备 {resolved_device_id} 已在其他测试组中")

        next_role_id = len(members)
        rc = group.role_count or role_count
        if next_role_id >= rc:
            raise MockGroupFullError(
                f"测试组已满（{len(members)}/{rc}），sessionID={resolved_sid}"
            )

        await self.group_svc.add_member(
            group_id=group.id,
            device_id=resolved_device_id,
            role_id=next_role_id,
            join_order=len(assigned_ids),
            status="connected" if device.status == "connected" else "assigned",
        )

        if scenario_id and scenario_id.strip():
            await self.group_svc.bind_scenario(group.id, scenario_id.strip())

        updated = await self.group_svc.recalculate_group_status(group.id)
        refreshed = await self.group_svc.get_by_id((updated or group).id)
        if not refreshed:
            raise ValueError("测试组创建失败")

        members = list(refreshed.members or [])
        rc = refreshed.role_count or role_count
        return MockGroupJoinResult(
            group=refreshed,
            role_id=next_role_id,
            group_ready=len(members) >= rc,
            member_count=len(members),
            already_member=False,
        )

    async def ensure_mock_group_launched(
        self,
        group_id: str,
        *,
        scenario_id: str,
        trigger_make_deal: bool = True,
        reconnect_worker: bool = True,
    ) -> tuple[list[dict], RobotMockMakeDealBrief]:
        """满桌后为各成员 mock 启动会话、造牌并拉起 worker（幂等）。"""
        group = await self.group_svc.get_by_id(group_id)
        if not group:
            raise ValueError("测试组不存在")

        room_cfg = _normalize_group_settings(
            group.settings if isinstance(group.settings, dict) else {}
        )
        existing = room_cfg.get("active_sessions")
        if isinstance(existing, list) and existing:
            make_deal_brief = RobotMockMakeDealBrief(
                success=bool(room_cfg.get("make_deal_done")),
                message="",
            )
            return existing, make_deal_brief

        members = list(group.members or [])
        game_device_id = str(room_cfg.get("game_device_id") or "MOCK-DEVICE-001")
        robot_svc = RobotSessionService(self.db)
        scenario = await robot_svc._load_scenario(scenario_id)

        make_deal_brief = RobotMockMakeDealBrief()
        if trigger_make_deal and not room_cfg.get("make_deal_done"):
            await self.group_svc.reset_test_run_state(group_id)
            make_deal = await robot_svc.trigger_make_deal_for_scenario(
                scenario,
                room_id=room_cfg.get("room_id"),
                razz_value=room_cfg.get("razz_value"),
                banker=room_cfg.get("banker"),
                test_group_id=group_id,
            )
            make_deal_brief = RobotMockMakeDealBrief(
                success=make_deal.success,
                message=make_deal.message,
            )
            await self.group_svc.mark_make_deal_done(group_id)

        session_rows: list[dict] = []
        for member in sorted(members, key=lambda m: m.role_id):
            start_resp = await robot_svc.mock_start(
                scenario_id=scenario_id,
                robot_role_id=str(member.role_id),
                device_id=member.device_id,
                game_device_id=game_device_id,
                test_group_id=group_id,
            )
            if start_resp.code != 0 or not start_resp.data:
                robot_svc.clear_sessions_for_group(group_id)
                raise ValueError(start_resp.message or f"设备 {member.device_id} mock 启动失败")

            worker_ok = False
            if reconnect_worker:
                worker_ok = await robot_svc._reconnect_device_worker(member.device_id)

            session_rows.append(
                {
                    "device_id": member.device_id,
                    "role_id": member.role_id,
                    "session_id": start_resp.data.session_id,
                    "worker_reconnected": worker_ok,
                }
            )

        group = await self.group_svc.get_by_id(group_id)
        if group:
            settings = _normalize_group_settings(
                group.settings if isinstance(group.settings, dict) else {}
            )
            settings["active_sessions"] = session_rows
            settings["scenario_round_index"] = 0
            settings["deal_round_index"] = 0
            group.settings = settings
            group.status = "running"
            group.updated_at = datetime.now(timezone.utc)
            await self.db.commit()

        RobotSessionService.init_ready_room_gate(group_id, group.role_count if group else len(session_rows))

        return session_rows, make_deal_brief

    async def launch_group_test(self, group_id: str) -> TestGroupLaunchResult:
        """
        测试组开始测试：造牌 → 为各成员创建 robot 会话 → 拉起 device_ws_worker。
        参考 mock_enter_test_match 链路。
        """
        group = await self.group_svc.get_by_id(group_id)
        if not group:
            raise HTTPException(status_code=404, detail="测试组不存在")

        group = await self.group_svc.recalculate_group_status(group_id) or group

        if group.status == "running":
            raise HTTPException(status_code=400, detail="测试组已在运行中")
        if group.status in ("completed", "cancelled"):
            raise HTTPException(status_code=400, detail="测试组已结束，请新建测试组后再试")
        if group.status != "ready":
            member_count = len(group.members or [])
            role_count = int(group.role_count or 3)
            raise HTTPException(
                status_code=400,
                detail=(
                    f"测试组未满桌或未就绪（{member_count}/{role_count} 台，状态 {group.status or 'unknown'}）"
                ),
            )

        scenario_id = self._resolve_first_scenario_id(group)
        if not scenario_id:
            raise HTTPException(status_code=400, detail="请先绑定测试场景")

        members = list(group.members or [])
        if len(members) < (group.role_count or 3):
            raise HTTPException(status_code=400, detail="测试组成员不足")

        room_cfg = _normalize_group_settings(
            group.settings if isinstance(group.settings, dict) else {}
        )
        game_device_id = str(room_cfg.get("game_device_id") or "MOCK-DEVICE-001")

        await self.group_svc.reset_test_run_state(group_id)

        robot_svc = RobotSessionService(self.db)
        scenario = await robot_svc._load_scenario(scenario_id)

        make_deal = await robot_svc.trigger_make_deal_for_scenario(
            scenario,
            room_id=room_cfg.get("room_id"),
            razz_value=room_cfg.get("razz_value"),
            banker=room_cfg.get("banker"),
            test_group_id=group_id,
        )
        if not make_deal.success:
            raise HTTPException(
                status_code=502,
                detail=make_deal.message or "造牌失败，未向发牌服务写入本场景牌局",
            )

        session_rows: list[dict] = []
        workers_started = 0

        try:
            for member in sorted(members, key=lambda m: m.role_id):
                device = await self.device_svc.get_by_device_id(member.device_id)
                if not device:
                    raise HTTPException(
                        status_code=400,
                        detail=f"机器人 {member.device_id} 不存在",
                    )

                is_sim = _is_simulated_device(device)
                start_resp = await robot_svc.start_session(
                    device_id=member.device_id,
                    scenario_id=scenario_id,
                    robot_role_id=str(member.role_id),
                    game_device_id=game_device_id,
                    mock_mode=is_sim,
                    skip_connection_check=True,
                    test_group_id=group_id,
                )
                if start_resp.code != 0 or not start_resp.data:
                    raise HTTPException(
                        status_code=400,
                        detail=start_resp.message or f"设备 {member.device_id} 启动会话失败",
                    )

                worker_ok = False
                if not is_sim and device.ws_url:
                    worker_ok = await self._ensure_device_worker(device, game_device_id)
                    if worker_ok:
                        workers_started += 1

                session_rows.append(
                    {
                        "device_id": member.device_id,
                        "role_id": member.role_id,
                        "session_id": start_resp.data.session_id,
                        "worker_started": worker_ok,
                    }
                )
        except HTTPException:
            robot_svc.clear_sessions_for_group(group_id)
            raise

        needs_worker = False
        for m in members:
            dev = await self.device_svc.get_by_device_id(m.device_id)
            if dev and not _is_simulated_device(dev) and dev.ws_url:
                needs_worker = True
                break
        if needs_worker and workers_started == 0:
            RobotSessionService(self.db).clear_sessions_for_group(group_id)
            raise HTTPException(
                status_code=503,
                detail="未能启动任何 robot worker，请确认 engine_core 已安装且设备已注册",
            )

        updated = await self.group_svc.start_test(group_id)
        if not updated:
            raise HTTPException(status_code=500, detail="更新测试组状态失败")

        settings = _normalize_group_settings(
            updated.settings if isinstance(updated.settings, dict) else {}
        )
        settings["active_sessions"] = session_rows
        settings["scenario_round_index"] = 0
        settings["deal_round_index"] = 0
        settings.pop("stop_reason", None)
        settings.pop("stopped_by_device_id", None)
        updated.settings = settings
        updated.updated_at = updated.updated_at
        await self.db.commit()
        await self.db.refresh(updated)

        RobotSessionService.init_ready_room_gate(group_id, updated.role_count or len(members))

        refreshed = await self.group_svc.get_by_id(group_id)
        if not refreshed:
            raise HTTPException(status_code=500, detail="测试组不存在")

        return TestGroupLaunchResult(
            group=refreshed,
            sessions=session_rows,
            workers_started=workers_started,
            make_deal_success=make_deal.success,
            make_deal_message=make_deal.message,
        )

    async def _ensure_device_worker(
        self,
        device: ClientDeviceModel,
        game_device_id: str,
    ) -> bool:
        if not device.ws_url:
            return False
        existing_pid = device_ws_manager.get_subprocess_pid(device.device_id)
        if existing_pid is not None:
            return True
        await device_ws_manager.disconnect(device.device_id)
        await asyncio.sleep(0.5)
        return await device_ws_manager.connect(
            device.device_id,
            device.ws_url,
            target_id=device.target_id or "",
            game_device_id=game_device_id,
            on_status_change=schedule_worker_status_callback,
        )

    @staticmethod
    def _resolve_first_scenario_id(group: TestGroupModel) -> str:
        entries = _bound_scenario_entries(group)
        if entries:
            return str(entries[0].get("test_scenario_id") or "").strip()
        return str(group.test_scenario_id or "").strip()

    async def manual_create(
        self,
        app_id: str,
        *,
        device_ids: list[str] | None = None,
        members: list[dict] | None = None,
        name: str = "",
    ) -> TestGroupModel:
        """手动选定机器人编组，按 members 或 device_ids 绑定 role_id 0..role_count-1。"""
        app = await self.app_svc.get_by_id(app_id)
        if not app:
            raise HTTPException(status_code=404, detail="应用不存在")

        role_count = max(2, min(9, app.role_count or 3))
        if members:
            sorted_members = sorted(members, key=lambda m: m["role_id"])
            role_ids = [m["role_id"] for m in sorted_members]
            device_id_list = [m["device_id"].strip() for m in sorted_members]
            expected_roles = list(range(role_count))
            if sorted(role_ids) != expected_roles:
                raise HTTPException(
                    status_code=400,
                    detail=f"角色位须为 0~{role_count - 1} 各绑定一台机器人",
                )
            role_bindings = [(m["role_id"], m["device_id"].strip()) for m in sorted_members]
        else:
            device_id_list = list(device_ids or [])
            role_bindings = list(enumerate(device_id_list))

        if len(device_id_list) != role_count:
            raise HTTPException(
                status_code=400,
                detail=f"请选择 {role_count} 台机器人（当前 App 需要 {role_count} 台）",
            )

        assigned_ids = await self.group_svc.get_globally_assigned_device_ids()
        for did in device_id_list:
            if did in assigned_ids:
                raise HTTPException(status_code=400, detail=f"机器人 {did} 已在其他活跃测试组中")

        all_devices = await self.group_svc.get_connected_devices_ordered()
        device_map = {d.device_id: d for d in all_devices}
        device_svc = DeviceService(self.db)
        for did in device_id_list:
            if did in device_map:
                continue
            device = await device_svc.get_by_device_id(did)
            if device and (
                device.status in ("connected", "connecting") or is_simulated_device(device)
            ):
                device_map[did] = device
        missing = [did for did in device_id_list if did not in device_map]
        if missing:
            raise HTTPException(status_code=400, detail=f"机器人不可用或未在线：{', '.join(missing)}")

        group = await self.group_svc.create_group(app_id, role_count, name=name)
        join_order_base = len(assigned_ids)
        for role_id, device_id in role_bindings:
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
        locked = await self.group_svc.lock_members_assignment(refreshed.id)
        final = await self.group_svc.get_by_id((locked or refreshed).id)
        if not final:
            raise HTTPException(status_code=500, detail="创建测试组失败")
        return final
