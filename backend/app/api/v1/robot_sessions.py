"""Robot 远程 RPC 会话编排 HTTP 接口（对齐 robot-rpc-session-README.md）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.robot_sessions import (
    RobotActionResultData,
    RobotActionResultRequest,
    RobotEnterGameData,
    RobotInitCommandData,
    RobotMockEnterTestMatchData,
    RobotMockRunData,
    RobotMockStartRequest,
    RobotMockEnterTestMatchRequest,
    RobotMockTickData,
    RobotNextActionData,
    RobotNextRoundData,
    RobotNextRoundRequest,
    RobotPendingSessionData,
    RobotPerceptionData,
    RobotPerceptionRequest,
    RobotReadyGameData,
    RobotIntoRoomTurnMarkData,
    RobotIntoRoomTurnMarkRequest,
    RobotIntoRoomTurnQueryData,
    RobotNextRoundTurnMarkData,
    RobotNextRoundTurnMarkRequest,
    RobotNextRoundTurnQueryData,
    RobotRpcResponse,
    RobotSessionEventRequest,
    RobotSetupEventRequest,
    RobotSessionStartData,
    RobotSessionStartRequest,
    RobotSessionStatusData,
)
from app.services.robot_session_service import RobotSessionService

router = APIRouter(prefix="/robot-sessions", tags=["robot-sessions"])


def _svc(db: AsyncSession) -> RobotSessionService:
    return RobotSessionService(db)


# ---------- Frontend / Worker 正式接口 ----------


@router.post("/start", response_model=RobotRpcResponse[RobotSessionStartData])
async def start_robot_session(
    body: RobotSessionStartRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotSessionStartData]:
    """启动 Robot 自动化会话（阶段 1：进入游戏）。"""
    svc = _svc(db)
    try:
        return await svc.start_session(
            device_id=body.device_id.strip(),
            scenario_id=body.scenario_id.strip(),
            robot_role_id=body.robot_role_id.strip(),
            game_device_id=body.game_device_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("", response_model=RobotRpcResponse[list[RobotSessionStatusData]])
async def list_robot_sessions(
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[list[RobotSessionStatusData]]:
    """列出内存中活跃/历史会话（开发调试）。"""
    _ = db
    return RobotRpcResponse(data=RobotSessionService.list_all_sessions())


@router.get("/pending", response_model=RobotRpcResponse[list[RobotPendingSessionData]])
async def list_pending_sessions(
    device_id: str = Query(..., description="Worker 轮询用"),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[list[RobotPendingSessionData]]:
    """Worker 轮询：获取指定设备待处理会话。"""
    svc = _svc(db)
    items = svc.list_pending_for_device(device_id.strip())
    return RobotRpcResponse(
        data=[
            RobotPendingSessionData(
                session_id=s.session_id,
                device_id=s.device_id,
                scenario_id=s.scenario_id,
                robot_role_id=s.robot_role_id,
                scene_role_id=s.scene_role_id,
                game_device_id=s.game_device_id,
                phase=s.phase,  # type: ignore[arg-type]
                match_log_dir=s.match_log_dir or "",
            )
            for s in items
        ]
    )


@router.get("/enter-game", response_model=RobotRpcResponse[RobotEnterGameData])
async def get_enter_game_by_device(
    device_id: str = Query(..., description="Worker 阶段 1：按设备拉取 enter_game_hall 上下文"),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotEnterGameData]:
    """Worker 进入游戏：返回与 mock/enter-game 一致的会话快照，供 invoke_native_method 下发 Robot。"""
    return _svc(db).get_enter_game_for_device(device_id.strip())


@router.get("/ready-game", response_model=RobotRpcResponse[RobotReadyGameData])
async def get_ready_game_by_device(
    device_id: str = Query(..., description="Worker 阶段 2：按设备拉取 ready_game 初始化命令"),
    session_id: str = Query("", description="可选：指定会话 ID，避免同设备多会话时取错"),
    include_room_id: bool = Query(
        False,
        description="首局进桌准备为 true，下发 RoomID；续局/重试准备为 false",
    ),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotReadyGameData]:
    """Worker 准备游戏：返回 init_command 结构 dict，供 invoke_native_method ready_game 下发 Robot。"""
    return await _svc(db).get_ready_game_for_device(
        device_id.strip(),
        include_room_id=include_room_id,
        session_id=session_id.strip(),
    )


@router.get("/into-room-turn", response_model=RobotRpcResponse[RobotIntoRoomTurnQueryData])
async def query_into_room_turn(
    device_id: str = Query(..., description="机器人设备 ID"),
    robot_role_id: str = Query(..., description="本机绑定角色编号 0..N-1"),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotIntoRoomTurnQueryData]:
    """Worker 查询是否轮到本角色执行 into_room（测试组内按 0→1→2 串行）。"""
    return _svc(db).query_into_room_turn(device_id.strip(), robot_role_id.strip())


@router.post("/into-room-turn/done", response_model=RobotRpcResponse[RobotIntoRoomTurnMarkData])
async def mark_into_room_turn_done(
    body: RobotIntoRoomTurnMarkRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotIntoRoomTurnMarkData]:
    """Worker into_room 成功后上报，放行下一顺位机器人进房。"""
    return _svc(db).mark_into_room_turn_done(
        body.device_id.strip(),
        body.robot_role_id.strip(),
        body.session_id.strip(),
    )


@router.get("/next-round-turn", response_model=RobotRpcResponse[RobotNextRoundTurnQueryData])
async def query_next_round_turn(
    device_id: str = Query(..., description="机器人设备 ID"),
    robot_role_id: str = Query(..., description="本机绑定角色编号 0..N-1"),
    session_id: str = Query("", description="刚结束的对局 session_id"),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotNextRoundTurnQueryData]:
    """Worker 查询是否轮到本角色执行 start_next_round（测试组内按 0→1→2 串行）。"""
    return _svc(db).query_next_round_turn(
        device_id.strip(),
        robot_role_id.strip(),
        session_id.strip(),
    )


@router.post("/next-round-turn/done", response_model=RobotRpcResponse[RobotNextRoundTurnMarkData])
async def mark_next_round_turn_done(
    body: RobotNextRoundTurnMarkRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotNextRoundTurnMarkData]:
    """Worker start_next_round 成功后上报，放行下一顺位机器人。"""
    return _svc(db).mark_next_round_turn_done(
        body.device_id.strip(),
        body.robot_role_id.strip(),
        body.session_id.strip(),
    )


@router.post("/{session_id}/next-round", response_model=RobotRpcResponse[RobotNextRoundData])
async def prepare_next_round(
    session_id: str,
    body: RobotNextRoundRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotNextRoundData]:
    """Worker 一局结束后：主角推进下一场景并造牌，配角阻塞至造牌完成后创建续局会话。"""
    return await _svc(db).prepare_next_round(
        session_id,
        device_id=body.device_id.strip(),
        trigger_make_deal=body.trigger_make_deal,
    )


@router.get("/{session_id}", response_model=RobotRpcResponse[RobotSessionStatusData])
async def get_robot_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotSessionStatusData]:
    """查询会话状态（Frontend 轮询）。"""
    return _svc(db).get_status(session_id)


@router.post("/{session_id}/events", response_model=RobotRpcResponse[RobotSessionStatusData])
async def report_session_event(
    session_id: str,
    body: RobotSessionEventRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotSessionStatusData]:
    """Worker 上报阶段事件（enter_game / init_command 等）。"""
    return _svc(db).report_event(session_id, phase=body.phase, code=body.code, message=body.message)


@router.post("/{session_id}/setup-events", response_model=RobotRpcResponse[RobotSessionStatusData])
async def report_setup_event(
    session_id: str,
    body: RobotSetupEventRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotSessionStatusData]:
    """Worker 上报进房/准备 RPC 执行结果（供测试计划弹框展示）。"""
    return await _svc(db).record_setup_event(
        session_id,
        method=body.method,
        code=body.code,
        message=body.message,
        robot_role_id=body.robot_role_id.strip(),
        device_id=body.device_id.strip(),
        screenshot_url=body.screenshot_url.strip(),
    )


@router.get("/{session_id}/init-command", response_model=RobotRpcResponse[RobotInitCommandData])
async def get_init_command(
    session_id: str,
    robot_role_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotInitCommandData]:
    """Worker 拉取初始化命令（阶段 2）。"""
    return await _svc(db).get_init_command(session_id, robot_role_id=robot_role_id.strip())


@router.post("/{session_id}/perception", response_model=RobotRpcResponse[RobotPerceptionData])
async def report_perception(
    session_id: str,
    body: RobotPerceptionRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotPerceptionData]:
    """Worker 上报 reversal 感知（阶段 3）。"""
    return _svc(db).report_perception(session_id, body.model_dump())


@router.get("/{session_id}/next-action", response_model=RobotRpcResponse)
async def get_next_action(
    session_id: str,
    robot_role_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotNextActionData | None]:
    """Worker 获取当前回合动作（阶段 4）。"""
    return await _svc(db).get_next_action(session_id, robot_role_id=robot_role_id.strip())


@router.post(
    "/{session_id}/actions/{action_id}/result",
    response_model=RobotRpcResponse[RobotActionResultData],
)
async def report_action_result(
    session_id: str,
    action_id: str,
    body: RobotActionResultRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotActionResultData]:
    """Worker 上报动作执行结果（阶段 5）。"""
    return await _svc(db).report_action_result(session_id, action_id, body.model_dump())


@router.delete("/{session_id}", response_model=RobotRpcResponse[dict])
async def delete_robot_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[dict]:
    """清除内存会话。"""
    ok = _svc(db).clear_session(session_id)
    if not ok:
        return RobotRpcResponse(code=1002, message="session not found", data=None)
    return RobotRpcResponse(data={"session_id": session_id, "cleared": True})


# ---------- Mock 测试接口（无需真实 Robot 连接） ----------


@router.post("/mock/start", response_model=RobotRpcResponse[RobotSessionStartData])
async def mock_start_session(
    body: RobotMockStartRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotSessionStartData]:
    """Mock：跳过设备连接检查启动会话。"""
    svc = _svc(db)
    try:
        return await svc.mock_start(
            scenario_id=body.scenario_id.strip(),
            robot_role_id=body.robot_role_id.strip(),
            device_id=body.device_id.strip(),
            game_device_id=body.game_device_id.strip(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/mock/enter-test-match", response_model=RobotRpcResponse[RobotMockEnterTestMatchData])
async def mock_enter_test_match(
    body: RobotMockEnterTestMatchRequest,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotMockEnterTestMatchData]:
    """一键进入 mock 测试局：按 sessionID 凑测试组，满桌后造牌并重启 worker。"""
    return await _svc(db).mock_enter_test_match(
        device_id=body.device_id.strip(),
        scenario_id=body.scenario_id.strip() if body.scenario_id else None,
        robot_role_id=body.robot_role_id.strip() or "0",
        game_device_id=body.game_device_id.strip(),
        trigger_make_deal=body.trigger_make_deal,
        reconnect_worker=body.reconnect_worker,
        app_id=body.app_id.strip() if body.app_id else None,
        mock_session_id=body.session_id.strip() if body.session_id else None,
        auto_group=body.auto_group,
    )


@router.post("/mock/{session_id}/enter-game", response_model=RobotRpcResponse[RobotEnterGameData])
async def mock_enter_game(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotEnterGameData]:
    """Mock：返回 enter_game 上下文并推进到 init_command。"""
    return _svc(db).mock_enter_game(session_id)


@router.post("/mock/{session_id}/apply-init", response_model=RobotRpcResponse[RobotInitCommandData])
async def mock_apply_init(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotInitCommandData]:
    """Mock：模拟阶段 2 初始化完成，返回按角色派发的 init_command JSON。"""
    return await _svc(db).mock_apply_init(session_id)


@router.post("/mock/{session_id}/perception", response_model=RobotRpcResponse[RobotPerceptionData])
async def mock_inject_perception(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotPerceptionData]:
    """Mock：注入「轮到本角色」感知事件。"""
    return _svc(db).mock_perception_turn(session_id)


@router.post("/mock/{session_id}/tick", response_model=RobotRpcResponse[RobotMockTickData])
async def mock_tick(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotMockTickData]:
    """Mock：单步推进（感知 → 取动作 → 回写结果）。"""
    return await _svc(db).mock_execute_one(session_id)


@router.post("/mock/{session_id}/run", response_model=RobotRpcResponse[RobotMockRunData])
async def mock_run_until_done(
    session_id: str,
    max_ticks: int = Query(200, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> RobotRpcResponse[RobotMockRunData]:
    """Mock：自动跑通全流程直至完成或失败。"""
    return await _svc(db).mock_run_until_done(session_id, max_ticks=max_ticks)
