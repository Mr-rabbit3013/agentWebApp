"""测试组牌局 runtime / archive 分表存储（热路径按步 upsert，归档时 copy）。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    RobotSessionExecutionStepRuntimeModel,
    TestGroupRoundArchiveModel,
    TestGroupRoundRuntimeModel,
    TestGroupSetupEventArchiveModel,
    TestGroupSetupEventRuntimeModel,
    TestGroupTimelineStepArchiveModel,
    TestGroupTimelineStepRuntimeModel,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _fmt_dt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _screenshot_url_from_snapshot(snap: dict[str, Any]) -> str:
    for key in ("screenshot_url", "screenshot", "image_url", "screen_image"):
        val = snap.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def _parse_snapshot_field(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def timeline_row_to_dict(row: TestGroupTimelineStepRuntimeModel | TestGroupTimelineStepArchiveModel) -> dict[str, Any]:
    return {
        "step": int(row.step_no or 0),
        "actor": str(row.actor or ""),
        "action": str(row.action or ""),
        "command": str(row.command or row.action or ""),
        "cards": list(row.cards or []),
        "card_type": str(row.card_type or ""),
        "minor_size": row.minor_size,
        "source": str(row.source or ""),
        "purpose": str(row.purpose or ""),
        "status": str(row.status or "pending"),
        "compare_result": str(row.compare_result or ""),
        "auto_skipped": bool(row.auto_skipped),
        "auto_reason": str(row.auto_reason or ""),
        "device_id": str(row.device_id or ""),
        "before_snapshot": dict(row.before_snapshot or {}),
        "after_snapshot": dict(row.after_snapshot or {}),
        "before_screenshot_url": str(row.before_screenshot_url or ""),
        "after_screenshot_url": str(row.after_screenshot_url or ""),
        "result": dict(row.result or {}),
    }


def setup_event_row_to_dict(row: TestGroupSetupEventRuntimeModel | TestGroupSetupEventArchiveModel) -> dict[str, Any]:
    recorded = row.recorded_at
    return {
        "order": int(row.order_no or 0),
        "method": str(row.method or ""),
        "actor": str(row.actor or ""),
        "device_id": str(row.device_id or ""),
        "session_id": str(row.session_id or ""),
        "status": str(row.status or ""),
        "message": str(row.message or ""),
        "screenshot_url": str(row.screenshot_url or ""),
        "source": str(row.source or "setup"),
        "recorded_at": _fmt_dt(recorded) if isinstance(recorded, datetime) else "",
    }


def round_archive_to_run_record(row: TestGroupRoundArchiveModel) -> dict[str, Any]:
    archived = row.archived_at
    return {
        "page_no": int(row.page_no or 0),
        "scenario_index": int(row.scenario_index or 0),
        "scenario_id": str(row.scenario_id or ""),
        "deal_round_index": int(row.deal_round_index or 0),
        "deal_round_no": int(row.deal_round_no or 0),
        "rounds_per_scenario": int(row.rounds_per_scenario or 1),
        "status": str(row.status or "completed"),
        "archived_at": _fmt_dt(archived) if isinstance(archived, datetime) else "",
        "banker": row.banker,
        "init_hands": dict(row.init_hands or {}),
        "bottom_cards": list(row.bottom_cards or []),
        "full_play_sequence": list(row.full_play_sequence or []),
        "current_step": int(row.current_step or 0),
    }


def _compute_current_step(step_results: list[dict[str, Any]]) -> int:
    current_step = 0
    for sr in step_results:
        if sr.get("status") == "current":
            return int(sr.get("step") or 0)
    for sr in step_results:
        if sr.get("status") == "pending":
            return int(sr.get("step") or 0)
    if step_results:
        return int(step_results[-1].get("step") or 0)
    return current_step


def merge_timeline_with_sequence(
    full_play_sequence: list[dict[str, Any]],
    persisted: dict[int, dict[str, Any]],
    *,
    in_progress_step: int | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """将 DB 已落库步骤与完整剧本合并，生成前端展示用 step_results。"""
    sorted_seq = sorted(
        [s for s in full_play_sequence if isinstance(s, dict)],
        key=lambda x: int(x.get("step") or 0),
    )
    step_results: list[dict[str, Any]] = []
    for step in sorted_seq:
        step_no = int(step.get("step") or 0)
        actor = str(step.get("actor") or "")
        action = str(step.get("action") or step.get("command") or "")
        cards = [str(c) for c in (step.get("cards") or [])]

        if step_no in persisted:
            rec = dict(persisted[step_no])
            rec.setdefault("step", step_no)
            step_results.append(rec)
        elif in_progress_step == step_no:
            step_results.append(
                {
                    "step": step_no,
                    "actor": actor,
                    "action": action,
                    "command": action,
                    "cards": cards,
                    "card_type": str(step.get("card_type") or ""),
                    "minor_size": step.get("minor_size"),
                    "source": str(step.get("source") or ""),
                    "purpose": str(step.get("purpose") or step.get("note") or ""),
                    "status": "current",
                    "compare_result": "",
                    "auto_skipped": False,
                    "auto_reason": "",
                    "device_id": "",
                    "before_snapshot": {},
                    "after_snapshot": {},
                    "before_screenshot_url": "",
                    "after_screenshot_url": "",
                    "result": {},
                }
            )
        else:
            step_results.append(
                {
                    "step": step_no,
                    "actor": actor,
                    "action": action,
                    "command": action,
                    "cards": cards,
                    "card_type": str(step.get("card_type") or ""),
                    "minor_size": step.get("minor_size"),
                    "source": str(step.get("source") or ""),
                    "purpose": str(step.get("purpose") or step.get("note") or ""),
                    "status": "pending",
                    "compare_result": "",
                    "auto_skipped": False,
                    "auto_reason": "",
                    "device_id": "",
                    "before_snapshot": {},
                    "after_snapshot": {},
                    "before_screenshot_url": "",
                    "after_screenshot_url": "",
                    "result": {},
                }
            )

    for sr in step_results:
        if sr.get("status") == "current":
            return step_results, int(sr.get("step") or 0)
    return step_results, _compute_current_step(step_results)


class TestGroupPlayStore:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def ensure_round_runtime(
        self,
        test_group_id: str,
        *,
        scenario_index: int = 0,
        deal_round_index: int = 0,
        scenario_id: str = "",
    ) -> None:
        gid = test_group_id.strip()
        if not gid:
            return
        row = await self.db.get(TestGroupRoundRuntimeModel, gid)
        if row is None:
            self.db.add(
                TestGroupRoundRuntimeModel(
                    test_group_id=gid,
                    scenario_index=int(scenario_index),
                    deal_round_index=int(deal_round_index),
                    scenario_id=str(scenario_id or ""),
                    current_step=0,
                )
            )
        else:
            row.scenario_index = int(scenario_index)
            row.deal_round_index = int(deal_round_index)
            if scenario_id:
                row.scenario_id = str(scenario_id)
            row.updated_at = _utcnow()
        await self.db.commit()

    async def update_current_step(self, test_group_id: str, current_step: int) -> None:
        gid = test_group_id.strip()
        if not gid:
            return
        row = await self.db.get(TestGroupRoundRuntimeModel, gid)
        if row is None:
            return
        row.current_step = int(current_step or 0)
        row.updated_at = _utcnow()
        await self.db.commit()

    async def upsert_timeline_step(self, test_group_id: str, step_row: dict[str, Any]) -> None:
        gid = test_group_id.strip()
        step_no = int(step_row.get("step") or 0)
        if not gid or not step_no:
            return

        before_snap = step_row.get("before_snapshot") if isinstance(step_row.get("before_snapshot"), dict) else {}
        after_snap = step_row.get("after_snapshot") if isinstance(step_row.get("after_snapshot"), dict) else {}
        before_url = str(step_row.get("before_screenshot_url") or "") or _screenshot_url_from_snapshot(before_snap)
        after_url = str(step_row.get("after_screenshot_url") or "") or _screenshot_url_from_snapshot(after_snap)

        result = await self.db.execute(
            select(TestGroupTimelineStepRuntimeModel).where(
                TestGroupTimelineStepRuntimeModel.test_group_id == gid,
                TestGroupTimelineStepRuntimeModel.step_no == step_no,
            )
        )
        row = result.scalar_one_or_none()
        fields = {
            "actor": str(step_row.get("actor") or ""),
            "action": str(step_row.get("action") or step_row.get("command") or ""),
            "command": str(step_row.get("command") or step_row.get("action") or ""),
            "cards": [str(c) for c in (step_row.get("cards") or [])],
            "card_type": str(step_row.get("card_type") or ""),
            "minor_size": step_row.get("minor_size"),
            "source": str(step_row.get("source") or ""),
            "purpose": str(step_row.get("purpose") or ""),
            "status": str(step_row.get("status") or "done"),
            "compare_result": str(step_row.get("compare_result") or ""),
            "auto_skipped": bool(step_row.get("auto_skipped")),
            "auto_reason": str(step_row.get("auto_reason") or ""),
            "device_id": str(step_row.get("device_id") or ""),
            "before_snapshot": before_snap,
            "after_snapshot": after_snap,
            "before_screenshot_url": before_url,
            "after_screenshot_url": after_url,
            "result": dict(step_row.get("result") or {}),
            "updated_at": _utcnow(),
        }
        if row is None:
            self.db.add(
                TestGroupTimelineStepRuntimeModel(
                    test_group_id=gid,
                    step_no=step_no,
                    **fields,
                )
            )
        else:
            for key, val in fields.items():
                setattr(row, key, val)
        await self.db.commit()

    async def upsert_session_execution_step(
        self,
        *,
        session_id: str,
        test_group_id: str,
        step_no: int,
        action_id: str,
        robot_role_id: str,
        payload: dict[str, Any],
    ) -> None:
        sid = session_id.strip()
        gid = test_group_id.strip()
        if not sid or not gid or not step_no:
            return
        result = await self.db.execute(
            select(RobotSessionExecutionStepRuntimeModel).where(
                RobotSessionExecutionStepRuntimeModel.session_id == sid,
                RobotSessionExecutionStepRuntimeModel.step_no == int(step_no),
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            self.db.add(
                RobotSessionExecutionStepRuntimeModel(
                    session_id=sid,
                    test_group_id=gid,
                    step_no=int(step_no),
                    action_id=str(action_id or ""),
                    robot_role_id=str(robot_role_id or ""),
                    payload=dict(payload or {}),
                )
            )
        else:
            row.action_id = str(action_id or "")
            row.robot_role_id = str(robot_role_id or "")
            row.payload = dict(payload or {})
            row.updated_at = _utcnow()
        await self.db.commit()

    async def upsert_setup_event(
        self,
        test_group_id: str,
        *,
        method: str,
        actor: str,
        device_id: str = "",
        session_id: str = "",
        code: int = 0,
        message: str = "ok",
        screenshot_url: str = "",
        order_no: int = 99,
    ) -> None:
        gid = test_group_id.strip()
        if not gid:
            return
        method_key = str(method or "").strip()
        actor_key = str(actor or "").strip()
        session_key = str(session_id or "").strip()
        status = "done" if int(code or 0) == 0 else "failed"

        result = await self.db.execute(
            select(TestGroupSetupEventRuntimeModel).where(
                TestGroupSetupEventRuntimeModel.test_group_id == gid,
                TestGroupSetupEventRuntimeModel.method == method_key,
                TestGroupSetupEventRuntimeModel.actor == actor_key,
                TestGroupSetupEventRuntimeModel.session_id == session_key,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            self.db.add(
                TestGroupSetupEventRuntimeModel(
                    test_group_id=gid,
                    order_no=int(order_no),
                    method=method_key,
                    actor=actor_key,
                    device_id=device_id.strip(),
                    session_id=session_key,
                    status=status,
                    message=str(message or ""),
                    screenshot_url=str(screenshot_url or "").strip(),
                )
            )
        else:
            row.status = status
            row.message = str(message or "")
            if device_id.strip():
                row.device_id = device_id.strip()
            if screenshot_url.strip():
                row.screenshot_url = screenshot_url.strip()
            row.recorded_at = _utcnow()
        await self.db.commit()

    async def list_timeline_persisted(self, test_group_id: str) -> dict[int, dict[str, Any]]:
        gid = test_group_id.strip()
        if not gid:
            return {}
        result = await self.db.execute(
            select(TestGroupTimelineStepRuntimeModel)
            .where(TestGroupTimelineStepRuntimeModel.test_group_id == gid)
            .order_by(TestGroupTimelineStepRuntimeModel.step_no)
        )
        rows = result.scalars().all()
        return {int(r.step_no): timeline_row_to_dict(r) for r in rows}

    async def list_setup_events_runtime(self, test_group_id: str) -> list[dict[str, Any]]:
        gid = test_group_id.strip()
        if not gid:
            return []
        result = await self.db.execute(
            select(TestGroupSetupEventRuntimeModel)
            .where(TestGroupSetupEventRuntimeModel.test_group_id == gid)
            .order_by(TestGroupSetupEventRuntimeModel.order_no, TestGroupSetupEventRuntimeModel.actor)
        )
        return [setup_event_row_to_dict(r) for r in result.scalars().all()]

    async def build_runtime_step_results(
        self,
        test_group_id: str,
        full_play_sequence: list[dict[str, Any]],
        *,
        in_progress_step: int | None = None,
    ) -> dict[str, Any]:
        persisted = await self.list_timeline_persisted(test_group_id)
        step_results, current_step = merge_timeline_with_sequence(
            full_play_sequence,
            persisted,
            in_progress_step=in_progress_step,
        )
        return {"step_results": step_results, "current_step": current_step}

    async def sync_timeline_from_snapshot(
        self,
        test_group_id: str,
        snapshot: dict[str, Any],
    ) -> None:
        """批量跳步等场景：将内存快照中已落库步骤同步到 runtime 表。"""
        gid = test_group_id.strip()
        if not gid:
            return
        for sr in snapshot.get("step_results") or []:
            if not isinstance(sr, dict):
                continue
            status = str(sr.get("status") or "")
            if status in ("done", "failed", "skipped", "current"):
                await self.upsert_timeline_step(gid, sr)
        await self.update_current_step(gid, int(snapshot.get("current_step") or 0))

    async def clear_runtime(self, test_group_id: str) -> None:
        gid = test_group_id.strip()
        if not gid:
            return
        await self.db.execute(
            delete(TestGroupTimelineStepRuntimeModel).where(
                TestGroupTimelineStepRuntimeModel.test_group_id == gid
            )
        )
        await self.db.execute(
            delete(TestGroupSetupEventRuntimeModel).where(
                TestGroupSetupEventRuntimeModel.test_group_id == gid
            )
        )
        await self.db.execute(
            delete(RobotSessionExecutionStepRuntimeModel).where(
                RobotSessionExecutionStepRuntimeModel.test_group_id == gid
            )
        )
        await self.db.execute(
            delete(TestGroupRoundRuntimeModel).where(
                TestGroupRoundRuntimeModel.test_group_id == gid
            )
        )
        await self.db.commit()

    async def clear_archive(self, test_group_id: str) -> None:
        gid = test_group_id.strip()
        if not gid:
            return
        result = await self.db.execute(
            select(TestGroupRoundArchiveModel).where(
                TestGroupRoundArchiveModel.test_group_id == gid
            )
        )
        round_ids = [r.id for r in result.scalars().all()]
        if round_ids:
            await self.db.execute(
                delete(TestGroupTimelineStepArchiveModel).where(
                    TestGroupTimelineStepArchiveModel.round_archive_id.in_(round_ids)
                )
            )
            await self.db.execute(
                delete(TestGroupSetupEventArchiveModel).where(
                    TestGroupSetupEventArchiveModel.round_archive_id.in_(round_ids)
                )
            )
            await self.db.execute(
                delete(TestGroupRoundArchiveModel).where(
                    TestGroupRoundArchiveModel.test_group_id == gid
                )
            )
        await self.db.commit()

    async def list_archived_run_records(self, test_group_id: str) -> list[dict[str, Any]]:
        gid = test_group_id.strip()
        if not gid:
            return []
        result = await self.db.execute(
            select(TestGroupRoundArchiveModel)
            .where(TestGroupRoundArchiveModel.test_group_id == gid)
            .order_by(
                TestGroupRoundArchiveModel.scenario_index,
                TestGroupRoundArchiveModel.deal_round_index,
            )
        )
        rounds = result.scalars().all()
        out: list[dict[str, Any]] = []
        for rnd in rounds:
            rec = round_archive_to_run_record(rnd)
            step_result = await self.db.execute(
                select(TestGroupTimelineStepArchiveModel)
                .where(TestGroupTimelineStepArchiveModel.round_archive_id == rnd.id)
                .order_by(TestGroupTimelineStepArchiveModel.step_no)
            )
            rec["step_results"] = [timeline_row_to_dict(s) for s in step_result.scalars().all()]
            setup_result = await self.db.execute(
                select(TestGroupSetupEventArchiveModel)
                .where(TestGroupSetupEventArchiveModel.round_archive_id == rnd.id)
                .order_by(TestGroupSetupEventArchiveModel.order_no, TestGroupSetupEventArchiveModel.actor)
            )
            rec["setup_events"] = [setup_event_row_to_dict(s) for s in setup_result.scalars().all()]
            out.append(rec)
        return out

    async def get_archived_round(
        self,
        test_group_id: str,
        scenario_index: int,
        deal_round_index: int,
    ) -> dict[str, Any] | None:
        gid = test_group_id.strip()
        if not gid:
            return None
        result = await self.db.execute(
            select(TestGroupRoundArchiveModel).where(
                TestGroupRoundArchiveModel.test_group_id == gid,
                TestGroupRoundArchiveModel.scenario_index == int(scenario_index),
                TestGroupRoundArchiveModel.deal_round_index == int(deal_round_index),
            )
        )
        rnd = result.scalar_one_or_none()
        if rnd is None:
            return None
        rec = round_archive_to_run_record(rnd)
        step_result = await self.db.execute(
            select(TestGroupTimelineStepArchiveModel)
            .where(TestGroupTimelineStepArchiveModel.round_archive_id == rnd.id)
            .order_by(TestGroupTimelineStepArchiveModel.step_no)
        )
        rec["step_results"] = [timeline_row_to_dict(s) for s in step_result.scalars().all()]
        setup_result = await self.db.execute(
            select(TestGroupSetupEventArchiveModel)
            .where(TestGroupSetupEventArchiveModel.round_archive_id == rnd.id)
            .order_by(TestGroupSetupEventArchiveModel.order_no, TestGroupSetupEventArchiveModel.actor)
        )
        rec["setup_events"] = [setup_event_row_to_dict(s) for s in setup_result.scalars().all()]
        return rec

    async def archive_active_round(
        self,
        test_group_id: str,
        *,
        scenario_index: int,
        deal_round_index: int,
        scenario_id: str,
        page_no: int,
        deal_round_no: int,
        rounds_per_scenario: int,
        status: str,
        banker: int | None,
        init_hands: dict[str, Any],
        bottom_cards: list[Any],
        full_play_sequence: list[dict[str, Any]],
        current_step: int,
        step_results: list[dict[str, Any]] | None = None,
        setup_events: list[dict[str, Any]] | None = None,
    ) -> None:
        """将 runtime 表数据 copy 到 archive 表，并清空 runtime。"""
        gid = test_group_id.strip()
        if not gid:
            return

        if step_results is None:
            snap = await self.build_runtime_step_results(gid, full_play_sequence)
            step_results = list(snap.get("step_results") or [])
            current_step = int(snap.get("current_step") or current_step)
        if setup_events is None:
            setup_events = await self.list_setup_events_runtime(gid)

        result = await self.db.execute(
            select(TestGroupRoundArchiveModel).where(
                TestGroupRoundArchiveModel.test_group_id == gid,
                TestGroupRoundArchiveModel.scenario_index == int(scenario_index),
                TestGroupRoundArchiveModel.deal_round_index == int(deal_round_index),
            )
        )
        existing = result.scalar_one_or_none()
        if existing is not None:
            await self.db.execute(
                delete(TestGroupTimelineStepArchiveModel).where(
                    TestGroupTimelineStepArchiveModel.round_archive_id == existing.id
                )
            )
            await self.db.execute(
                delete(TestGroupSetupEventArchiveModel).where(
                    TestGroupSetupEventArchiveModel.round_archive_id == existing.id
                )
            )
            await self.db.delete(existing)
            await self.db.flush()

        archive = TestGroupRoundArchiveModel(
            test_group_id=gid,
            page_no=int(page_no),
            scenario_index=int(scenario_index),
            scenario_id=str(scenario_id or ""),
            deal_round_index=int(deal_round_index),
            deal_round_no=int(deal_round_no),
            rounds_per_scenario=int(rounds_per_scenario),
            status=str(status or "completed"),
            archived_at=_utcnow(),
            banker=banker,
            init_hands=dict(init_hands or {}),
            bottom_cards=[str(c) for c in (bottom_cards or [])],
            full_play_sequence=list(full_play_sequence or []),
            current_step=int(current_step or 0),
        )
        self.db.add(archive)
        await self.db.flush()

        for sr in step_results or []:
            if not isinstance(sr, dict):
                continue
            step_no = int(sr.get("step") or 0)
            if not step_no:
                continue
            before_snap = sr.get("before_snapshot") if isinstance(sr.get("before_snapshot"), dict) else {}
            after_snap = sr.get("after_snapshot") if isinstance(sr.get("after_snapshot"), dict) else {}
            self.db.add(
                TestGroupTimelineStepArchiveModel(
                    round_archive_id=archive.id,
                    step_no=step_no,
                    actor=str(sr.get("actor") or ""),
                    action=str(sr.get("action") or sr.get("command") or ""),
                    command=str(sr.get("command") or sr.get("action") or ""),
                    cards=[str(c) for c in (sr.get("cards") or [])],
                    card_type=str(sr.get("card_type") or ""),
                    minor_size=sr.get("minor_size"),
                    source=str(sr.get("source") or ""),
                    purpose=str(sr.get("purpose") or ""),
                    status=str(sr.get("status") or "done"),
                    compare_result=str(sr.get("compare_result") or ""),
                    auto_skipped=bool(sr.get("auto_skipped")),
                    auto_reason=str(sr.get("auto_reason") or ""),
                    device_id=str(sr.get("device_id") or ""),
                    before_snapshot=before_snap,
                    after_snapshot=after_snap,
                    before_screenshot_url=str(sr.get("before_screenshot_url") or "")
                    or _screenshot_url_from_snapshot(before_snap),
                    after_screenshot_url=str(sr.get("after_screenshot_url") or "")
                    or _screenshot_url_from_snapshot(after_snap),
                    result=dict(sr.get("result") or {}),
                )
            )

        for ev in setup_events or []:
            if not isinstance(ev, dict):
                continue
            self.db.add(
                TestGroupSetupEventArchiveModel(
                    round_archive_id=archive.id,
                    order_no=int(ev.get("order") or 99),
                    method=str(ev.get("method") or ""),
                    actor=str(ev.get("actor") or ""),
                    device_id=str(ev.get("device_id") or ""),
                    session_id=str(ev.get("session_id") or ""),
                    status=str(ev.get("status") or "done"),
                    message=str(ev.get("message") or ""),
                    screenshot_url=str(ev.get("screenshot_url") or ""),
                    source=str(ev.get("source") or "setup"),
                    recorded_at=_utcnow(),
                )
            )

        await self.clear_runtime(gid)
        await self.db.commit()
