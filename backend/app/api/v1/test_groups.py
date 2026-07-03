from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.test_group_orchestrator import TestGroupOrchestrator
from app.core.database import get_db
from app.models import ClientDeviceModel, TestCaseModel, TestGroupModel, TestScenarioModel
from app.schemas.test_groups import (
    AppScenarioLibraryItem,
    BoundScenarioOut,
    TestGroupBindScenarioRequest,
    TestGroupManualCreateRequest,
    TestGroupMemberOut,
    TestGroupOut,
    TestGroupRoomSettings,
    TestGroupRuntimeMember,
    TestGroupRuntimeResponse,
    TestGroupSettingsUpdateRequest,
    TestGroupStartResponse,
    TestGroupStartSessionBrief,
    TestGroupPlanResponse,
    TestGroupPlayScriptEnd,
    TestGroupHistoryCardTypePlan,
    TestGroupHistoryEntry,
    TestGroupHistoryResponse,
    TestGroupScenarioCardTypePlan,
    TestGroupScenarioPlanItem,
    TestGroupScenarioRoundPage,
    TestGroupStopRequest,
    TestGroupStopResponse,
)
from app.services.app_id_service import AppIdService
from app.services.test_group_service import TestGroupService, _normalize_group_settings
from app.services.test_scenario_service import TestScenarioService

router = APIRouter(prefix="/test-groups", tags=["test-groups"])


def _play_script_end_out(raw: object) -> TestGroupPlayScriptEnd:
    data = raw if isinstance(raw, dict) else {}
    return TestGroupPlayScriptEnd(
        extension_lead_actor=str(data.get("extension_lead_actor") or ""),
        scenario_last_throw_actor=str(data.get("scenario_last_throw_actor") or ""),
        last_throw_actor=str(data.get("last_throw_actor") or ""),
        last_throw_step=int(data.get("last_throw_step") or 0),
        last_throw_card_type=str(data.get("last_throw_card_type") or ""),
        has_extension=bool(data.get("has_extension")),
        note=str(data.get("note") or ""),
    )


async def _device_name_map(db: AsyncSession, device_ids: list[str]) -> dict[str, str]:
    if not device_ids:
        return {}
    from sqlalchemy import select

    result = await db.execute(
        select(ClientDeviceModel.device_id, ClientDeviceModel.device_name).where(
            ClientDeviceModel.device_id.in_(device_ids)
        )
    )
    return {row[0]: row[1] or row[0] for row in result.all()}


async def _to_out(db: AsyncSession, group: TestGroupModel) -> TestGroupOut:
    members = list(group.members or [])
    device_ids = [m.device_id for m in members]
    names = await _device_name_map(db, device_ids)

    scenario_title = ""
    case_title = ""
    bound_out: list[BoundScenarioOut] = []
    raw_bound = group.bound_scenarios if isinstance(group.bound_scenarios, list) else []
    for item in raw_bound:
        if not isinstance(item, dict):
            continue
        bound_out.append(
            BoundScenarioOut(
                test_scenario_id=item.get("test_scenario_id") or "",
                test_case_id=item.get("test_case_id") or "",
                title=item.get("title") or "",
                test_case_title=item.get("test_case_title") or "",
                summary=item.get("summary") or "",
                status=item.get("status") or "",
            )
        )

    if bound_out:
        scenario_title = bound_out[0].title
        case_title = bound_out[0].test_case_title
    elif group.test_scenario_id:
        scenario = await db.get(TestScenarioModel, group.test_scenario_id)
        if scenario:
            scenario_title = scenario.title or ""
    if not case_title and group.test_case_id:
        case = await db.get(TestCaseModel, group.test_case_id)
        if case:
            case_title = case.title or ""

    return TestGroupOut(
        id=group.id,
        app_id=group.app_id,
        name=group.name or "测试组",
        status=group.status or "forming",
        role_count=group.role_count or 3,
        member_count=len(members),
        test_case_id=group.test_case_id,
        test_scenario_id=group.test_scenario_id,
        test_scenario_title=scenario_title,
        test_case_title=case_title,
        bound_scenarios=bound_out,
        settings=TestGroupRoomSettings(**_normalize_group_settings(group.settings)),
        ready_at=TestGroupService.fmt_dt(group.ready_at),
        started_at=TestGroupService.fmt_dt(group.started_at),
        created_at=TestGroupService.fmt_dt(group.created_at),
        members=[
            TestGroupMemberOut(
                id=m.id,
                device_id=m.device_id,
                device_name=names.get(m.device_id, m.device_id),
                role_id=m.role_id,
                join_order=m.join_order or 0,
                status=m.status or "assigned",
                joined_at=TestGroupService.fmt_dt(m.joined_at),
            )
            for m in sorted(members, key=lambda x: x.role_id)
        ],
    )


@router.get("", response_model=List[TestGroupOut])
async def list_test_groups(
    app_id: str = Query(..., description="应用内部 ID"),
    include_completed: bool = Query(False),
    db: AsyncSession = Depends(get_db),
) -> List[TestGroupOut]:
    app = await AppIdService(db).get_by_id(app_id)
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    groups = await TestGroupService(db).list_by_app(app_id, include_completed=include_completed)
    return [await _to_out(db, g) for g in groups]


@router.get("/scenario-library", response_model=List[AppScenarioLibraryItem])
async def list_app_scenario_library(
    app_id: str = Query(..., description="应用内部 ID"),
    db: AsyncSession = Depends(get_db),
) -> List[AppScenarioLibraryItem]:
    """列出当前 App 下全部已保存测试场景（供绑定选择器使用）。"""
    app = await AppIdService(db).get_by_id(app_id)
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")

    scenarios = await TestScenarioService(db).list_by_app(app_id)
    case_ids = {s.test_case_id for s in scenarios}
    case_titles: dict[str, str] = {}
    for cid in case_ids:
        case = await db.get(TestCaseModel, cid)
        if case:
            case_titles[cid] = case.title or ""

    return [
        AppScenarioLibraryItem(
            id=s.id,
            test_case_id=s.test_case_id,
            test_case_title=case_titles.get(s.test_case_id, ""),
            title=s.title or "测试场景",
            summary=s.summary or "",
            status=s.status or "ready",
            created_at=TestGroupService.fmt_dt(s.created_at),
            scenario_json=s.scenario_json if isinstance(s.scenario_json, dict) else {},
        )
        for s in scenarios
    ]


@router.get("/{group_id}", response_model=TestGroupOut)
async def get_test_group(group_id: str, db: AsyncSession = Depends(get_db)) -> TestGroupOut:
    group = await TestGroupService(db).get_by_id(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="测试组不存在")
    return await _to_out(db, group)


@router.post("/manual-create", response_model=TestGroupOut)
async def manual_create_test_group(
    body: TestGroupManualCreateRequest,
    db: AsyncSession = Depends(get_db),
) -> TestGroupOut:
    """手动选择机器人编组，按 members 或 device_ids 绑定角色位 0..N-1。"""
    group = await TestGroupOrchestrator(db).manual_create(
        body.app_id,
        device_ids=body.device_ids if body.device_ids else None,
        members=[m.model_dump() for m in body.members] if body.members else None,
        name=body.name.strip(),
    )
    refreshed = await TestGroupService(db).get_by_id(group.id)
    if not refreshed:
        raise HTTPException(status_code=500, detail="创建测试组失败")
    return await _to_out(db, refreshed)


@router.post("/{group_id}/bind-scenario", response_model=TestGroupOut)
async def bind_test_scenario(
    group_id: str,
    body: TestGroupBindScenarioRequest,
    db: AsyncSession = Depends(get_db),
) -> TestGroupOut:
    group = await TestGroupService(db).get_by_id(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="测试组不存在")
    if group.status not in ("ready", "forming"):
        raise HTTPException(status_code=400, detail="仅满桌或凑组中的测试组可绑定场景")

    updated = await TestGroupService(db).bind_scenarios(
        group_id,
        [s.model_dump() for s in body.scenarios],
    )
    if not updated:
        raise HTTPException(status_code=404, detail="场景不存在或未选择任何场景")
    updated = await TestGroupService(db).get_by_id(group_id)
    return await _to_out(db, updated)


@router.patch("/{group_id}/settings", response_model=TestGroupOut)
async def update_test_group_settings(
    group_id: str,
    body: TestGroupSettingsUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> TestGroupOut:
    """更新测试组名称、测试房间配置、机器人绑定。"""
    svc = TestGroupService(db)
    room_payload = body.room.model_dump(exclude_unset=True) if body.room else None
    members_payload = [m.model_dump() for m in body.members] if body.members else None
    try:
        updated = await svc.update_settings(
            group_id,
            name=body.name,
            room=room_payload,
            members=members_payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="测试组不存在")
    refreshed = await svc.get_by_id(group_id)
    if not refreshed:
        raise HTTPException(status_code=404, detail="测试组不存在")
    return await _to_out(db, refreshed)


@router.post("/{group_id}/start", response_model=TestGroupStartResponse)
async def start_group_test(
    group_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestGroupStartResponse:
    group = await TestGroupService(db).get_by_id(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="测试组不存在")

    svc = TestGroupService(db)
    group = await svc.recalculate_group_status(group_id) or group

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
    if not group.test_scenario_id and not (group.bound_scenarios or []):
        raise HTTPException(status_code=400, detail="请先绑定测试场景")

    try:
        result = await TestGroupOrchestrator(db).launch_group_test(group_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    sessions = [
        TestGroupStartSessionBrief(
            device_id=str(row.get("device_id") or ""),
            role_id=int(row.get("role_id") or 0),
            session_id=str(row.get("session_id") or ""),
            worker_started=bool(row.get("worker_started")),
        )
        for row in result.sessions
    ]
    msg_parts = ["测试已开始"]
    if result.workers_started:
        msg_parts.append(f"已启动 {result.workers_started} 个 worker")
    if result.make_deal_success:
        msg_parts.append("造牌成功")
    elif result.make_deal_message:
        msg_parts.append(f"造牌：{result.make_deal_message}")

    return TestGroupStartResponse(
        group=await _to_out(db, result.group),
        message="，".join(msg_parts),
        sessions=sessions,
        workers_started=result.workers_started,
        make_deal_success=result.make_deal_success,
        make_deal_message=result.make_deal_message,
    )


@router.get("/{group_id}/plan", response_model=TestGroupPlanResponse)
async def get_test_group_plan(
    group_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestGroupPlanResponse:
    """查看测试组绑定的场景列表、牌型计划与出牌剧本。"""
    plan = await TestGroupService(db).get_test_plan(group_id)
    if not plan:
        raise HTTPException(status_code=404, detail="测试组不存在")
    return TestGroupPlanResponse(
        group_id=str(plan.get("group_id") or ""),
        group_name=str(plan.get("group_name") or ""),
        group_status=str(plan.get("group_status") or ""),
        scenario_round_index=int(plan.get("scenario_round_index") or 0),
        deal_round_index=int(plan.get("deal_round_index") or 0),
        rounds_per_scenario=int(plan.get("rounds_per_scenario") or 1),
        current_deal_round_no=int(plan.get("current_deal_round_no") or 0),
        make_deal_rules=str(plan.get("make_deal_rules") or ""),
        role_devices=plan.get("role_devices") if isinstance(plan.get("role_devices"), dict) else {},
        run_records=plan.get("run_records") if isinstance(plan.get("run_records"), list) else [],
        scenarios=[
            TestGroupScenarioPlanItem(
                test_scenario_id=str(s.get("test_scenario_id") or ""),
                test_case_id=str(s.get("test_case_id") or ""),
                title=str(s.get("title") or ""),
                test_case_title=str(s.get("test_case_title") or ""),
                summary=str(s.get("summary") or ""),
                status=str(s.get("status") or ""),
                order_index=int(s.get("order_index") or 0),
                is_current=bool(s.get("is_current")),
                is_completed=bool(s.get("is_completed")),
                rounds_per_scenario=int(s.get("rounds_per_scenario") or 1),
                round_page_count=int(s.get("round_page_count") or s.get("rounds_per_scenario") or 1),
                current_round_page=int(s.get("current_round_page") or 0),
                round_pages=[
                    TestGroupScenarioRoundPage(
                        page_no=int(rp.get("page_no") or 0),
                        deal_round_index=int(rp.get("deal_round_index") or 0),
                        deal_round_no=int(rp.get("deal_round_no") or 1),
                        is_current=bool(rp.get("is_current")),
                        is_completed=bool(rp.get("is_completed")),
                        status=str(rp.get("status") or "pending"),
                        banker=rp.get("banker"),
                        init_hands=rp.get("init_hands") if isinstance(rp.get("init_hands"), dict) else {},
                        bottom_cards=rp.get("bottom_cards") if isinstance(rp.get("bottom_cards"), list) else [],
                        full_play_sequence=rp.get("full_play_sequence")
                        if isinstance(rp.get("full_play_sequence"), list)
                        else [],
                        current_step=int(rp.get("current_step") or 0),
                        step_results=rp.get("step_results") if isinstance(rp.get("step_results"), list) else [],
                        setup_events=rp.get("setup_events") if isinstance(rp.get("setup_events"), list) else [],
                        play_script_end=_play_script_end_out(rp.get("play_script_end")),
                    )
                    for rp in (s.get("round_pages") or [])
                    if isinstance(rp, dict)
                ],
                card_type_plan=TestGroupScenarioCardTypePlan(
                    **(s.get("card_type_plan") if isinstance(s.get("card_type_plan"), dict) else {})
                ),
                play_sequence=s.get("play_sequence") if isinstance(s.get("play_sequence"), list) else [],
                robot_script=s.get("robot_script") if isinstance(s.get("robot_script"), list) else [],
                verify_points=s.get("verify_points") if isinstance(s.get("verify_points"), list) else [],
                full_play_sequence=s.get("full_play_sequence") if isinstance(s.get("full_play_sequence"), list) else [],
                banker=s.get("banker"),
                protagonist_robot_id=str(s.get("protagonist_robot_id") or ""),
                init_hands=s.get("init_hands") if isinstance(s.get("init_hands"), dict) else {},
                bottom_cards=s.get("bottom_cards") if isinstance(s.get("bottom_cards"), list) else [],
                current_step=int(s.get("current_step") or 0),
                step_results=s.get("step_results") if isinstance(s.get("step_results"), list) else [],
                setup_events=s.get("setup_events") if isinstance(s.get("setup_events"), list) else [],
                play_script_end=_play_script_end_out(s.get("play_script_end")),
            )
            for s in (plan.get("scenarios") or [])
        ],
    )


@router.get("/{group_id}/history", response_model=TestGroupHistoryResponse)
async def get_test_group_history(
    group_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestGroupHistoryResponse:
    """查看测试组已完成场景/轮次的执行历史（归档数据）。"""
    history = await TestGroupService(db).get_test_history(group_id)
    if not history:
        raise HTTPException(status_code=404, detail="测试组不存在")
    return TestGroupHistoryResponse(
        group_id=str(history.get("group_id") or ""),
        group_name=str(history.get("group_name") or ""),
        group_status=str(history.get("group_status") or ""),
        role_devices=history.get("role_devices") if isinstance(history.get("role_devices"), dict) else {},
        entries=[
            TestGroupHistoryEntry(
                key=str(e.get("key") or ""),
                scenario_id=str(e.get("scenario_id") or ""),
                scenario_index=int(e.get("scenario_index") or 0),
                scenario_title=str(e.get("scenario_title") or ""),
                test_case_title=str(e.get("test_case_title") or ""),
                test_case_id=str(e.get("test_case_id") or ""),
                deal_round_index=int(e.get("deal_round_index") or 0),
                deal_round_no=int(e.get("deal_round_no") or 1),
                status=str(e.get("status") or "completed"),
                archived_at=str(e.get("archived_at") or ""),
                data_lost=bool(e.get("data_lost")),
                card_type_plan=TestGroupHistoryCardTypePlan(
                    **(e.get("card_type_plan") if isinstance(e.get("card_type_plan"), dict) else {})
                ),
                full_play_sequence=e.get("full_play_sequence")
                if isinstance(e.get("full_play_sequence"), list)
                else [],
                step_results=e.get("step_results") if isinstance(e.get("step_results"), list) else [],
                setup_events=e.get("setup_events") if isinstance(e.get("setup_events"), list) else [],
                run_records=e.get("run_records") if isinstance(e.get("run_records"), list) else [],
                play_script_end=_play_script_end_out(e.get("play_script_end")),
            )
            for e in (history.get("entries") or [])
            if isinstance(e, dict)
        ],
    )


@router.get("/{group_id}/runtime", response_model=TestGroupRuntimeResponse)
async def get_test_group_runtime(
    group_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestGroupRuntimeResponse:
    """查看测试组当前运行情况（会话阶段、worker 连接等）。"""
    orch = TestGroupOrchestrator(db)
    try:
        payload = await orch.get_runtime_status(group_id)
    except HTTPException:
        raise
    group = payload["group"]
    return TestGroupRuntimeResponse(
        group=await _to_out(db, group),
        started_at=str(payload.get("started_at") or ""),
        scenario_round_index=int(payload.get("scenario_round_index") or 0),
        deal_round_index=int(payload.get("deal_round_index") or 0),
        rounds_per_scenario=int(payload.get("rounds_per_scenario") or 1),
        current_scenario_id=str(payload.get("current_scenario_id") or ""),
        current_scenario_title=str(payload.get("current_scenario_title") or ""),
        bound_scenario_count=int(payload.get("bound_scenario_count") or 0),
        members=[TestGroupRuntimeMember(**m) for m in (payload.get("members") or [])],
    )


@router.post("/{group_id}/stop", response_model=TestGroupStopResponse)
async def stop_test_group(
    group_id: str,
    body: Optional[TestGroupStopRequest] = None,
    db: AsyncSession = Depends(get_db),
) -> TestGroupStopResponse:
    """中断运行中的测试：断开 worker、清理会话并将测试组置为已取消。"""
    group = await TestGroupService(db).get_by_id(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="测试组不存在")
    if group.status != "running":
        raise HTTPException(status_code=400, detail="仅运行中的测试组可中断")

    reason = (body.reason if body else "") or "手动中断"
    updated, workers_disconnected = await TestGroupOrchestrator(db).stop_running_test(
        group_id,
        reason=reason,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="测试组不存在")
    refreshed = await TestGroupService(db).get_by_id(group_id)
    if not refreshed:
        raise HTTPException(status_code=404, detail="测试组不存在")
    msg = "测试已中断"
    if workers_disconnected:
        msg += f"，已断开 {workers_disconnected} 个 worker"
    return TestGroupStopResponse(
        group=await _to_out(db, refreshed),
        message=msg,
        workers_disconnected=workers_disconnected,
    )


@router.post("/{group_id}/cancel", response_model=TestGroupOut)
async def cancel_test_group(
    group_id: str,
    db: AsyncSession = Depends(get_db),
) -> TestGroupOut:
    group = await TestGroupService(db).get_by_id(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="测试组不存在")
    updated = await TestGroupService(db).cancel_group(group_id)
    if not updated:
        raise HTTPException(status_code=404, detail="测试组不存在")
    updated = await TestGroupService(db).get_by_id(group_id)
    return await _to_out(db, updated)


@router.delete("/{group_id}", response_model=dict)
async def delete_test_group(
    group_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """删除测试组及其成员绑定（测试中不可删）。"""
    svc = TestGroupService(db)
    group = await svc.get_by_id(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="测试组不存在")
    try:
        ok = await svc.delete_group(group_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="测试组不存在")
    await svc.cleanup_orphan_members()
    return {"id": group_id, "deleted": True}
