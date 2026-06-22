"""Robot 远程 RPC 会话编排 — 业务逻辑（内存会话 + 场景步骤引擎）。"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.business.card_library_deal import hand_enums_from_deal_payload
from app.business.make_deal_service import build_play_script_preview_from_scenario
from app.business.make_deal_service import build_make_deal_payload_from_scenario, post_make_deal_start
from app.business.card_rank_match import sort_card_enums
from app.core.config import settings
from app.models import ClientDeviceModel, TestScenarioModel
from app.schemas.deck_config import deck_config_from_app, AppDeckConfig
from app.schemas.match_setup import dispatch_match_setup_to_robots
from app.schemas.robot_sessions import (
    ROBOT_ERR_ACTION_FAILED,
    ROBOT_ERR_DEVICE_OFFLINE,
    ROBOT_ERR_INIT_FAILED,
    ROBOT_ERR_INVALID_BINDING,
    ROBOT_ERR_INVALID_PERCEPTION,
    ROBOT_ERR_NO_PENDING_ACTION,
    ROBOT_ERR_SESSION_NOT_FOUND,
    ROBOT_ERR_GROUP_FULL,
    InitCommandPayload,
    ROBOT_ERR_NEXT_ROUND,
    RobotActionResultData,
    RobotEnterGameData,
    RobotInitCommandData,
    RobotReadyGameData,
    RobotIntoRoomTurnMarkData,
    RobotIntoRoomTurnQueryData,
    RobotMockEnterTestMatchData,
    RobotMockMakeDealBrief,
    RobotMockTestGroupBrief,
    init_command_to_robot,
    RobotMockRunData,
    RobotMockTickData,
    RobotNextActionData,
    RobotNextRoundData,
    RobotPerceptionData,
    RobotRpcResponse,
    RobotSessionStartData,
    RobotSessionStatusData,
    ActionEventContext,
    ScenarioStepRef,
    ExecutionStepRecord,
)
from app.services.app_id_service import AppIdService
from app.services.card_type_played_service import CardTypePlayedService
from app.services.card_type_service import card_type_service
from app.services.device_service import DeviceService, is_simulated_device
from app.services.device_ws_manager import device_ws_manager
from app.services.test_group_service import TestGroupService

logger = logging.getLogger(__name__)

# 进程内会话缓存（文档 §9；生产可换 Redis）
_SESSIONS: dict[str, "RobotSessionState"] = {}


@dataclass
class ReadyRoomGateState:
    """测试组进房 ready_game 顺序闸门（按 role_id 0→1→2… 串行）。"""

    gate_key: str
    role_count: int
    current_turn: int = 0


_READY_GATES: dict[str, ReadyRoomGateState] = {}


def _ready_gate_key_for_group(test_group_id: str) -> str:
    return f"tg:{test_group_id.strip()}:entry"


def _utcnow_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _new_session_id() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"rs_{ts}_{uuid.uuid4().hex[:8]}"


def _scene_role_id(scenario_json: dict[str, Any], app_match_setup: dict[str, Any] | None = None) -> str:
    app_cfg = (app_match_setup or {}).get("config") or {}
    if not isinstance(app_cfg, dict):
        app_cfg = {}
    ms = scenario_json.get("match_setup") or {}
    if not isinstance(ms, dict):
        ms = {}
    ms_ref = ms.get("config_ref") or ms.get("config") or {}
    if not isinstance(ms_ref, dict):
        ms_ref = {}
    return str(
        scenario_json.get("protagonist_robot_id")
        or scenario_json.get("test_robot_id")
        or ms_ref.get("protagonist_robot_id")
        or app_cfg.get("protagonist_robot_id")
        or "0"
    )


def _as_match_setup_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    return {}


def _match_setup_for_dispatch(raw: dict[str, Any]) -> dict[str, Any]:
    if not raw:
        return {}
    out = dict(raw)
    if not out.get("config_ref"):
        cfg = out.get("config")
        if isinstance(cfg, dict) and cfg:
            out["config_ref"] = cfg
    return out


def _resolve_match_setup_source(
    scenario_json: dict[str, Any],
    app_match_setup: dict[str, Any] | None,
) -> dict[str, Any]:
    scenario_ms = _as_match_setup_dict(scenario_json.get("match_setup"))
    app_ms = _as_match_setup_dict(app_match_setup)
    if scenario_ms.get("protagonist_actions"):
        return _match_setup_for_dispatch(scenario_ms)
    if app_ms.get("protagonist_actions"):
        return _match_setup_for_dispatch(app_ms)
    return _match_setup_for_dispatch(scenario_ms or app_ms)


def _normalize_init_steps(steps: list[Any] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, row in enumerate(steps or []):
        if not isinstance(row, dict):
            continue
        out.append(
            {
                "step": int(row.get("step") or i + 1),
                "command": str(row.get("command") or row.get("action") or ""),
                "cards": [str(c) for c in (row.get("cards") or [])],
                "purpose": str(row.get("purpose") or row.get("note") or ""),
            }
        )
    return out


def _robot_script_to_actions(scenario_json: dict[str, Any], robot_role_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in scenario_json.get("robot_script") or []:
        if str(row.get("robot_id")) != str(robot_role_id):
            continue
        out.append(
            {
                "step": int(row.get("step") or len(out) + 1),
                "command": str(row.get("command") or row.get("action") or "Btn_Throw"),
                "cards": list(row.get("cards") or []),
                "card_type": row.get("card_type"),
                "minor_size": row.get("minor_size"),
                "purpose": str(row.get("note") or row.get("purpose") or ""),
            }
        )
    return out


def _play_step_to_action(step: dict[str, Any], *, source: str = "play_sequence") -> dict[str, Any]:
    return {
        "step": int(step.get("step") or 0),
        "command": str(step.get("action") or step.get("command") or "Btn_Pass"),
        "cards": list(step.get("cards") or []),
        "card_type": step.get("card_type"),
        "minor_size": step.get("minor_size"),
        "purpose": str(step.get("purpose") or ""),
        "source": str(step.get("source") or source),
    }


def build_action_queue_for_role(
    scenario_json: dict[str, Any],
    robot_role_id: str,
    *,
    full_play_sequence: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """为指定角色构建待执行动作队列（含完整剧本续出）。"""
    scene_id = _scene_role_id(scenario_json)
    queue: list[dict[str, Any]] = []

    if str(robot_role_id) == scene_id:
        queue.extend(_robot_script_to_actions(scenario_json, robot_role_id))

    steps = full_play_sequence if full_play_sequence is not None else (scenario_json.get("play_sequence") or [])
    seen_steps: set[int] = set()
    for step in steps:
        if not isinstance(step, dict):
            continue
        if str(step.get("actor")) != str(robot_role_id):
            continue
        step_no = int(step.get("step") or 0)
        if step_no in seen_steps:
            continue
        seen_steps.add(step_no)
        queue.append(_play_step_to_action(step))

    queue.sort(key=lambda x: int(x.get("step") or 0))
    return queue


def _hand_from_deal_payload(payload: dict[str, Any], role: str) -> list[str]:
    return hand_enums_from_deal_payload(payload, role)


def _cards_thrown_in_steps(steps: list[dict[str, Any]], actor: str) -> list[str]:
    thrown: list[str] = []
    for step in steps:
        if str(step.get("actor")) != str(actor):
            continue
        cmd = str(step.get("action") or step.get("command") or "")
        if cmd != "Btn_Throw":
            continue
        for card in step.get("cards") or []:
            if card:
                thrown.append(str(card))
    return thrown


def _remove_cards_from_hand(hand: list[str], cards: list[str]) -> list[str]:
    remaining = list(hand)
    for card in cards:
        if card in remaining:
            remaining.remove(card)
    return remaining


def _resolve_current_hand_at_start(
    *,
    payload: dict[str, Any],
    scenario_json: dict[str, Any],
    robot_role_id: str,
    init_command: InitCommandPayload,
) -> list[str]:
    """组牌后完整手牌 − 场景 play_sequence 中该角色已打出的牌。"""
    full_hand = _hand_from_deal_payload(payload, robot_role_id)
    if not full_hand:
        full_hand = list(init_command.init_hands.get(str(robot_role_id)) or [])

    scenario_only = scenario_json.get("play_sequence") or []
    scenario_played = _cards_thrown_in_steps(scenario_only, robot_role_id)
    return sort_card_enums(_remove_cards_from_hand(full_hand, scenario_played))


def _cards_for_action_result(body: dict[str, Any], fallback: list[str]) -> list[str]:
    robot_raw = body.get("robot_raw") if isinstance(body.get("robot_raw"), dict) else {}
    data = robot_raw.get("data") if isinstance(robot_raw.get("data"), dict) else {}
    actual = data.get("actual_cards")
    if isinstance(actual, list) and actual:
        return [str(c) for c in actual]
    return list(fallback)


def _filter_queue_after_scenario(
    queue: list[dict[str, Any]],
    scenario_json: dict[str, Any],
    robot_role_id: str,
) -> list[dict[str, Any]]:
    """会话启动时场景已打完，剔除 play_sequence 中该角色已执行过的步骤。"""
    scenario_keys: set[tuple[int, str, tuple[str, ...]]] = set()
    for step in scenario_json.get("play_sequence") or []:
        if str(step.get("actor")) != str(robot_role_id):
            continue
        scenario_keys.add(
            (
                int(step.get("step") or 0),
                str(step.get("action") or step.get("command") or ""),
                tuple(str(c) for c in (step.get("cards") or [])),
            )
        )
    filtered: list[dict[str, Any]] = []
    for action in queue:
        key = (
            int(action.get("step") or 0),
            str(action.get("command") or ""),
            tuple(str(c) for c in (action.get("cards") or [])),
        )
        if key in scenario_keys:
            continue
        filtered.append(action)
    return filtered


def build_init_command_for_role(
    scenario_json: dict[str, Any],
    *,
    scene_role_id: str,
    robot_role_id: str,
    app_match_setup: dict[str, Any] | None = None,
) -> InitCommandPayload:
    resolved_scene_id = scene_role_id or _scene_role_id(scenario_json, app_match_setup)
    is_protagonist = str(robot_role_id) == str(resolved_scene_id)

    backend = scenario_json.get("backend_payload") or {}
    table = scenario_json.get("table_state") or {}
    init_hands = backend.get("init_hands") or table.get("hands") or {}
    if not isinstance(init_hands, dict):
        init_hands = {}

    hands_out = {str(k): [str(c) for c in (v or [])] for k, v in init_hands.items()}

    match_setup = _resolve_match_setup_source(scenario_json, app_match_setup)
    init_actions: list[dict[str, Any]] = []
    supporting_actions: list[dict[str, Any]] = []

    if match_setup.get("protagonist_actions"):
        cfg_ref = match_setup.get("config_ref") or match_setup.get("config") or {}
        dispatched = dispatch_match_setup_to_robots(
            match_setup,
            cfg_ref if isinstance(cfg_ref, dict) else None,
        )
        init_actions = _normalize_init_steps(dispatched.get(str(robot_role_id)) or [])
        pid = str(
            (cfg_ref.get("protagonist_robot_id") if isinstance(cfg_ref, dict) else None)
            or resolved_scene_id
        )
        for rid, steps in dispatched.items():
            if str(rid) != pid:
                supporting_actions = _normalize_init_steps(steps)
                break
    elif is_protagonist:
        init_actions = _robot_script_to_actions(scenario_json, robot_role_id)
    else:
        prefix: list[dict[str, Any]] = []
        for step in scenario_json.get("play_sequence") or []:
            if str(step.get("actor")) != str(robot_role_id):
                continue
            prefix.append(_play_step_to_action(step))
        init_actions = prefix[:3]
        supporting_actions = list(init_actions)

    verify_points = list(scenario_json.get("verify_points") or [])
    if match_setup.get("verify_points"):
        verify_points = list(match_setup.get("verify_points") or verify_points)

    return InitCommandPayload(
        command_type="match_init",
        setup_mode="match_init",
        robot_role_id=str(robot_role_id),
        scene_role_id=str(resolved_scene_id),
        role_type="protagonist" if is_protagonist else "supporting",
        init_actions=init_actions,
        init_hands=hands_out,
        supporting_actions=supporting_actions if not is_protagonist else [],
        verify_points=verify_points,
    )


@dataclass
class RobotSessionState:
    session_id: str
    game_id: str
    device_id: str
    scenario_id: str
    robot_role_id: str
    scene_role_id: str
    game_device_id: str
    app_id: str
    role_count: int
    phase: str = "enter_game"
    mock_mode: bool = False
    action_queue: list[dict[str, Any]] = field(default_factory=list)
    action_index: int = 0
    current_step: int = 0
    last_error: str = ""
    init_command: InitCommandPayload | None = None
    execution_steps: list[dict[str, Any]] = field(default_factory=list)
    pending_action_id: str | None = None
    current_hand: list[str] = field(default_factory=list)
    initial_hand_count: int = 0
    test_group_id: str = ""
    updated_at: str = field(default_factory=_utcnow_str)

    def touch(self) -> None:
        self.updated_at = _utcnow_str()

    def to_status(self) -> RobotSessionStatusData:
        total = len(self.action_queue)
        completed = min(self.action_index, total)
        in_flight = (
            1
            if self.pending_action_id and self.action_index < total
            else 0
        )
        progress_step = min(completed + in_flight, total) if total else 0
        return RobotSessionStatusData(
            session_id=self.session_id,
            game_id=self.game_id,
            phase=self.phase,  # type: ignore[arg-type]
            robot_role_id=self.robot_role_id,
            scene_role_id=self.scene_role_id,
            device_id=self.device_id,
            scenario_id=self.scenario_id,
            current_step=progress_step,
            total_steps=total,
            last_error=self.last_error,
            mock_mode=self.mock_mode,
            updated_at=self.updated_at,
            current_hand=sort_card_enums(list(self.current_hand)),
            initial_hand_count=self.initial_hand_count,
        )


class RobotSessionService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _load_scenario(self, scenario_id: str) -> TestScenarioModel:
        scenario = await self.db.get(TestScenarioModel, scenario_id)
        if not scenario:
            raise ValueError("测试场景不存在")
        return scenario

    async def _load_device(self, device_id: str) -> ClientDeviceModel:
        device = await DeviceService(self.db).get_by_device_id(device_id)
        if not device:
            raise ValueError("设备不存在")
        return device

    async def _resolve_game_device_id(
        self,
        device: ClientDeviceModel,
        override: str | None,
    ) -> str:
        if override and override.strip():
            return override.strip()
        extra = device.extra if isinstance(device.extra, dict) else {}
        return str(extra.get("game_device_id") or device.target_id or device.device_id)

    async def _build_play_preview(
        self,
        scenario: TestScenarioModel,
        *,
        test_group_id: str = "",
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        gid = test_group_id.strip()
        if gid:
            group = await TestGroupService(self.db).get_by_id(gid)
            if group:
                cfg = group.settings if isinstance(group.settings, dict) else {}
                active = cfg.get("active_round_deal")
                if isinstance(active, dict) and str(active.get("scenario_id") or "") == str(scenario.id):
                    payload = active.get("make_deal_payload")
                    if isinstance(payload, dict) and payload:
                        full_seq = list(active.get("full_play_sequence") or [])
                        return full_seq, payload

        sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
        app = await AppIdService(self.db).get_by_id(scenario.app_id)
        if app:
            deck_cfg = deck_config_from_app(app)
            role_count = int(app.role_count or 3)
        else:
            from app.schemas.deck_config import AppDeckConfig

            deck_cfg = AppDeckConfig()
            role_count = 3

        room_cfg: dict[str, Any] = {}
        if gid:
            group = await TestGroupService(self.db).get_by_id(gid)
            if group and isinstance(group.settings, dict):
                room_cfg = group.settings

        played = await CardTypePlayedService(self.db).get_played_set(scenario.app_id)
        try:
            preview = build_play_script_preview_from_scenario(
                sj,
                app_id=scenario.app_id,
                played_item_ids=played,
                razz_value=room_cfg.get("razz_value"),
                banker=room_cfg.get("banker"),
                room_id=room_cfg.get("room_id"),
                deck_config=deck_cfg,
                role_count=role_count,
            )
            full_seq = list(preview["play_script"].get("full_play_sequence") or [])
            payload = preview.get("payload") if isinstance(preview.get("payload"), dict) else {}
            return full_seq, payload
        except Exception:
            return list(sj.get("play_sequence") or []), {}

    async def _build_full_play_sequence(self, scenario: TestScenarioModel) -> list[dict[str, Any]]:
        full_seq, _payload = await self._build_play_preview(scenario)
        return full_seq

    async def start_session(
        self,
        *,
        device_id: str,
        scenario_id: str,
        robot_role_id: str,
        game_device_id: str | None = None,
        mock_mode: bool = False,
        skip_connection_check: bool = False,
        test_group_id: str = "",
    ) -> RobotRpcResponse[RobotSessionStartData]:
        device = await self._load_device(device_id)
        scenario = await self._load_scenario(scenario_id)
        app = await AppIdService(self.db).get_by_id(scenario.app_id)
        role_count = int(app.role_count or 3) if app else 3

        try:
            role_int = int(robot_role_id)
        except ValueError:
            return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message="invalid role binding", data=None)
        if role_int < 0 or role_int >= role_count:
            return RobotRpcResponse(
                code=ROBOT_ERR_INVALID_BINDING,
                message=f"robot_role_id 须在 [0, {role_count}) 范围内",
                data=None,
            )

        conn = device_ws_manager.get_runtime_status(device.device_id)
        is_simulated = is_simulated_device(device)
        if is_simulated:
            mock_mode = True
        if not mock_mode and not skip_connection_check and conn != "connected":
            return RobotRpcResponse(code=ROBOT_ERR_DEVICE_OFFLINE, message="device not connected", data=None)

        sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
        app_ms = _as_match_setup_dict(app.match_setup if app else None)
        scene_role_id = _scene_role_id(sj, app_ms)
        gid = _new_session_id()
        gdevice = await self._resolve_game_device_id(device, game_device_id)

        full_seq, deal_payload = await self._build_play_preview(scenario, test_group_id=test_group_id.strip())
        action_queue = build_action_queue_for_role(sj, robot_role_id, full_play_sequence=full_seq)
        action_queue = _filter_queue_after_scenario(action_queue, sj, str(robot_role_id))
        init_cmd = build_init_command_for_role(
            sj,
            scene_role_id=scene_role_id,
            robot_role_id=robot_role_id,
            app_match_setup=app_ms,
        )
        scene_role_id = init_cmd.scene_role_id or scene_role_id
        current_hand = _resolve_current_hand_at_start(
            payload=deal_payload,
            scenario_json=sj,
            robot_role_id=str(robot_role_id),
            init_command=init_cmd,
        )

        state = RobotSessionState(
            session_id=gid,
            game_id=gid,
            device_id=device.device_id,
            scenario_id=scenario.id,
            robot_role_id=str(robot_role_id),
            scene_role_id=scene_role_id,
            game_device_id=gdevice,
            app_id=scenario.app_id,
            role_count=role_count,
            phase="enter_game",
            mock_mode=mock_mode,
            action_queue=action_queue,
            init_command=init_cmd,
            current_hand=current_hand,
            initial_hand_count=len(current_hand),
            test_group_id=test_group_id.strip(),
        )
        _SESSIONS[gid] = state

        return RobotRpcResponse(
            data=RobotSessionStartData(
                session_id=gid,
                game_id=gid,
                device_id=device.device_id,
                scenario_id=scenario.id,
                robot_role_id=str(robot_role_id),
                game_device_id=gdevice,
                phase="enter_game",
                connection_status=conn if not mock_mode else "mock",
            )
        )

    def get_session(self, session_id: str) -> RobotSessionState | None:
        return _SESSIONS.get(session_id)

    def require_session(self, session_id: str) -> RobotSessionState | None:
        return _SESSIONS.get(session_id)

    def get_status(self, session_id: str) -> RobotRpcResponse[RobotSessionStatusData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)
        return RobotRpcResponse(data=state.to_status())

    def report_event(
        self,
        session_id: str,
        *,
        phase: str,
        code: int = 0,
        message: str = "ok",
    ) -> RobotRpcResponse[RobotSessionStatusData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)
        if code != 0:
            state.phase = "failed"
            state.last_error = message
        else:
            state.phase = phase
            state.last_error = ""
        state.touch()
        return RobotRpcResponse(data=state.to_status())

    async def _rebuild_init_command(self, state: RobotSessionState) -> InitCommandPayload | None:
        """按场景 + App match_setup 重新生成本角色初始化 JSON。"""
        try:
            scenario = await self._load_scenario(state.scenario_id)
        except ValueError:
            return state.init_command
        sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
        app = await AppIdService(self.db).get_by_id(scenario.app_id)
        app_ms = _as_match_setup_dict(app.match_setup if app else None)
        return build_init_command_for_role(
            sj,
            scene_role_id=state.scene_role_id,
            robot_role_id=state.robot_role_id,
            app_match_setup=app_ms,
        )

    async def get_init_command(
        self,
        session_id: str,
        *,
        robot_role_id: str,
    ) -> RobotRpcResponse[RobotInitCommandData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)
        if str(robot_role_id) != state.robot_role_id:
            return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message="invalid role binding", data=None)

        init_cmd = await self._rebuild_init_command(state)
        if not init_cmd:
            return RobotRpcResponse(code=ROBOT_ERR_INIT_FAILED, message="init command not ready", data=None)

        state.init_command = init_cmd
        state.scene_role_id = init_cmd.scene_role_id or state.scene_role_id
        state.phase = "init_command"
        state.touch()
        return RobotRpcResponse(
            data=RobotInitCommandData(
                session_id=session_id,
                scenario_id=state.scenario_id,
                scene_role_id=state.scene_role_id,
                robot_role_id=state.robot_role_id,
                init_command=init_command_to_robot(init_cmd),
            )
        )

    def report_perception(
        self,
        session_id: str,
        body: dict[str, Any],
    ) -> RobotRpcResponse[RobotPerceptionData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)

        robot_role_id = str(body.get("robot_role_id") or "")
        if robot_role_id != state.robot_role_id:
            return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message="invalid role binding", data=None)

        extra = body.get("extra") if isinstance(body.get("extra"), dict) else {}
        reversal = body.get("reversal") if isinstance(body.get("reversal"), dict) else {}
        action_type = str(reversal.get("action_type") or "")

        if action_type == "EVENT_GAME_OVER":
            state.phase = "completed"
            state.touch()
            return RobotRpcResponse(
                data=RobotPerceptionData(
                    session_id=session_id,
                    need_action=False,
                    next_phase="completed",
                )
            )

        if action_type == "EVENT_GAME_ERROR":
            state.phase = "failed"
            state.last_error = str(extra.get("error") or reversal.get("action_text") or "game error")
            state.touch()
            return RobotRpcResponse(
                code=ROBOT_ERR_INVALID_PERCEPTION,
                message=state.last_error,
                data=RobotPerceptionData(session_id=session_id, accepted=False, next_phase="failed"),
            )

        current_turn = str(extra.get("current_turn") or state.robot_role_id)
        is_my_turn = bool(extra.get("is_current_turn_role"))
        if not is_my_turn and action_type == "EVENT_GAME_TURN_START":
            is_my_turn = current_turn == state.robot_role_id
        if action_type == "EVENT_GAME_TURN_WAITING":
            is_my_turn = False

        has_pending = state.action_index < len(state.action_queue)
        need_action = is_my_turn and has_pending and action_type in (
            "EVENT_GAME_TURN_START",
            "EVENT_GAME_TABLE_CHANGED",
            "",
        )

        if need_action:
            state.phase = "action_execute"
            next_phase = "action_execute"
        else:
            state.phase = "perception_wait"
            next_phase = "completed" if not has_pending else "perception_wait"

        state.touch()
        return RobotRpcResponse(
            data=RobotPerceptionData(
                session_id=session_id,
                need_action=need_action,
                is_current_turn_role=is_my_turn,
                current_turn=current_turn,
                next_phase=next_phase,  # type: ignore[arg-type]
            )
        )

    def get_next_action(
        self,
        session_id: str,
        *,
        robot_role_id: str,
    ) -> RobotRpcResponse[RobotNextActionData | None]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)
        if str(robot_role_id) != state.robot_role_id:
            return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message="invalid role binding", data=None)

        if state.action_index >= len(state.action_queue):
            return RobotRpcResponse(code=ROBOT_ERR_NO_PENDING_ACTION, message="no_pending_action", data=None)

        action = state.action_queue[state.action_index]
        action_id = f"act_{state.session_id}_step_{action.get('step', state.action_index + 1)}"
        state.pending_action_id = action_id
        state.current_step = int(action.get("step") or state.action_index + 1)
        state.phase = "action_execute"
        action_cards = [str(c) for c in (action.get("cards") or [])]
        missing = [c for c in action_cards if c not in state.current_hand]
        state.touch()

        return RobotRpcResponse(
            data=RobotNextActionData(
                action_id=action_id,
                step=state.current_step,
                scenario_step_ref=ScenarioStepRef(
                    source=str(action.get("source") or "play_sequence"),
                    step=state.current_step,
                ),
                command=str(action.get("command") or "Btn_Pass"),
                cards=list(action.get("cards") or []),
                card_type=action.get("card_type"),
                minor_size=action.get("minor_size"),
                event=ActionEventContext(),
                purpose=str(action.get("purpose") or ""),
                game_device_id=state.game_device_id,
                current_hand=sort_card_enums(list(state.current_hand)),
                action_cards_in_hand=len(missing) == 0,
                missing_cards=missing,
            )
        )

    async def report_action_result(
        self,
        session_id: str,
        action_id: str,
        body: dict[str, Any],
    ) -> RobotRpcResponse[RobotActionResultData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)

        if str(body.get("robot_role_id") or "") != state.robot_role_id:
            return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message="invalid role binding", data=None)

        status = str(body.get("status") or "success")
        if status != "success":
            state.phase = "failed"
            state.last_error = str(body.get("error") or "action failed")
            state.touch()
            return RobotRpcResponse(
                code=ROBOT_ERR_ACTION_FAILED,
                message=state.last_error,
                data=RobotActionResultData(action_id=action_id, recorded=False, session_phase="failed"),
            )

        exec_step = ExecutionStepRecord(
            step=state.current_step,
            before=json.dumps(body.get("before_snapshot") or {}, ensure_ascii=False),
            after=json.dumps(body.get("after_snapshot") or {}, ensure_ascii=False),
            compare_result=str(body.get("compare_result") or "pass"),
        )
        step_record = exec_step.model_dump()
        if isinstance(body.get("robot_raw"), dict):
            step_record["robot_raw"] = body["robot_raw"]
        played_idx = max(0, state.action_index)
        action_meta = state.action_queue[played_idx] if played_idx < len(state.action_queue) else {}
        fallback_cards = list(action_meta.get("cards") or [])
        played_cards = _cards_for_action_result(body, fallback_cards)
        matched_library_items: list[dict[str, Any]] = []
        if played_cards and str(action_meta.get("command") or "") == "Btn_Throw":
            state.current_hand = sort_card_enums(_remove_cards_from_hand(state.current_hand, played_cards))
            card_type = str(action_meta.get("card_type") or "")
            minor_raw = action_meta.get("minor_size")
            minor_size = int(minor_raw) if minor_raw is not None else None
            matched_library_items = card_type_service.match_library_items_for_throw(
                card_type,
                minor_size,
                played_cards,
            )
            if matched_library_items and state.app_id:
                await CardTypePlayedService(self.db).mark_played(
                    state.app_id,
                    [
                        {"card_type": m["type"], "item_id": m["item_id"]}
                        for m in matched_library_items
                    ],
                    scenario_id=state.scenario_id,
                )

        state.execution_steps.append(step_record)
        state.action_index += 1
        state.pending_action_id = None

        if state.action_index >= len(state.action_queue):
            state.phase = "completed"
        else:
            state.phase = "perception_wait"

        state.touch()
        return RobotRpcResponse(
            data=RobotActionResultData(
                action_id=action_id,
                recorded=True,
                session_phase=state.phase,  # type: ignore[arg-type]
                execution_step=exec_step,
                current_hand=sort_card_enums(list(state.current_hand)),
                played_cards=played_cards,
                matched_library_items=matched_library_items,
            )
        )

    def list_pending_for_device(self, device_id: str) -> list[RobotSessionState]:
        return [
            s
            for s in _SESSIONS.values()
            if s.device_id == device_id and s.phase not in ("completed", "failed")
        ]

    async def prepare_next_round(
        self,
        session_id: str,
        *,
        device_id: str = "",
        trigger_make_deal: bool = True,
    ) -> RobotRpcResponse[RobotNextRoundData]:
        """一局结束后：推进测试组到下一场景并创建新的 enter_game 会话。"""
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(
                code=ROBOT_ERR_SESSION_NOT_FOUND,
                message="session not found",
                data=None,
            )

        resolved_device_id = device_id.strip() or state.device_id
        if resolved_device_id != state.device_id:
            return RobotRpcResponse(
                code=ROBOT_ERR_INVALID_BINDING,
                message="device_id mismatch",
                data=None,
            )

        if state.phase not in ("completed", "failed"):
            state.phase = "completed"
            state.touch()

        completed_scenario_id = state.scenario_id
        tg_svc = TestGroupService(self.db)
        group = await tg_svc.find_running_group_for_device(resolved_device_id)
        if not group:
            return RobotRpcResponse(
                data=RobotNextRoundData(
                    has_next=False,
                    previous_session_id=session_id,
                    completed_scenario_id=completed_scenario_id,
                )
            )

        active_deal = (
            (group.settings or {}).get("active_round_deal")
            if isinstance(group.settings, dict)
            else None
        )
        full_seq = list((active_deal or {}).get("full_play_sequence") or [])
        if not full_seq and state.init_command:
            full_seq = list(state.init_command.full_play_sequence or [])
        snap = self.build_play_snapshot(group.id, full_seq) if full_seq else {"step_results": [], "current_step": 0}
        await tg_svc.archive_current_round(
            group.id,
            scenario_id=completed_scenario_id,
            full_seq=full_seq,
            step_results=list(snap.get("step_results") or []),
            current_step=int(snap.get("current_step") or 0),
            status="failed" if state.phase == "failed" else "completed",
        )
        group = await tg_svc.get_by_id(group.id) or group

        next_info = await tg_svc.resolve_next_scenario(group, completed_scenario_id)
        if not next_info:
            return RobotRpcResponse(
                data=RobotNextRoundData(
                    has_next=False,
                    previous_session_id=session_id,
                    completed_scenario_id=completed_scenario_id,
                    test_group_id=group.id,
                    test_group_completed=group.status == "completed",
                )
            )

        next_scenario_id, scenario_title = next_info

        make_deal_brief = RobotMockMakeDealBrief()
        if trigger_make_deal:
            try:
                scenario = await self._load_scenario(next_scenario_id)
                room_cfg = group.settings if isinstance(group.settings, dict) else {}
                make_deal_brief = await self.trigger_make_deal_for_scenario(
                    scenario,
                    room_id=room_cfg.get("room_id"),
                    razz_value=room_cfg.get("razz_value"),
                    banker=room_cfg.get("banker"),
                    test_group_id=group.id,
                )
                if not make_deal_brief.success:
                    return RobotRpcResponse(
                        code=ROBOT_ERR_NEXT_ROUND,
                        message=make_deal_brief.message or "make deal failed for next scenario",
                        data=None,
                    )
            except Exception as exc:
                return RobotRpcResponse(
                    code=ROBOT_ERR_NEXT_ROUND,
                    message=str(exc),
                    data=None,
                )

        start_resp = await self.start_session(
            device_id=resolved_device_id,
            scenario_id=next_scenario_id,
            robot_role_id=state.robot_role_id,
            game_device_id=state.game_device_id,
            mock_mode=state.mock_mode,
            skip_connection_check=True,
            test_group_id=group.id,
        )
        if start_resp.code != 0 or not start_resp.data:
            return RobotRpcResponse(
                code=start_resp.code or ROBOT_ERR_NEXT_ROUND,
                message=start_resp.message or "start next session failed",
                data=None,
            )

        # 续局：Robot 已在桌内，跳过 enter_game/ready_game，直接进入出牌感知阶段
        new_state = self.require_session(start_resp.data.session_id)
        if new_state:
            init_cmd = await self._rebuild_init_command(new_state)
            if init_cmd:
                new_state.init_command = init_cmd
                new_state.scene_role_id = init_cmd.scene_role_id or new_state.scene_role_id
            new_state.phase = "perception_wait"
            new_state.touch()

        return RobotRpcResponse(
            data=RobotNextRoundData(
                has_next=True,
                previous_session_id=session_id,
                next_session_id=start_resp.data.session_id,
                next_scenario_id=next_scenario_id,
                scenario_title=scenario_title,
                completed_scenario_id=completed_scenario_id,
                test_group_id=group.id,
                make_deal=make_deal_brief,
            )
        )

    def _pick_enter_game_session(self, device_id: str) -> RobotSessionState | None:
        items = [s for s in self.list_pending_for_device(device_id) if s.phase == "enter_game"]
        if not items:
            return None
        items.sort(key=lambda s: s.updated_at or "")
        return items[0]

    def get_enter_game_for_device(self, device_id: str) -> RobotRpcResponse[RobotEnterGameData]:
        """Worker 阶段 1：按 device_id 获取 enter_game_hall 所需会话上下文。"""
        state = self._pick_enter_game_session(device_id.strip())
        if not state:
            return RobotRpcResponse(
                code=ROBOT_ERR_SESSION_NOT_FOUND,
                message="no enter_game session for device",
                data=None,
            )
        status = state.to_status()
        return RobotRpcResponse(
            data=RobotEnterGameData(
                game_device_id=state.game_device_id,
                **status.model_dump(),
            )
        )

    def _pick_ready_game_session(self, device_id: str) -> RobotSessionState | None:
        items = [s for s in self.list_pending_for_device(device_id) if s.phase == "init_command"]
        if not items:
            return None
        items.sort(key=lambda s: s.updated_at or "")
        return items[0]

    async def get_ready_game_for_device(
        self,
        device_id: str,
        *,
        include_room_id: bool = False,
    ) -> RobotRpcResponse[RobotReadyGameData]:
        """Worker 阶段 2：按 device_id 获取 ready_game 所需初始化命令 dict。"""
        state = self._pick_ready_game_session(device_id.strip())
        if not state:
            return RobotRpcResponse(
                code=ROBOT_ERR_SESSION_NOT_FOUND,
                message="no init_command session for device",
                data=None,
            )

        init_cmd = await self._rebuild_init_command(state)
        if not init_cmd:
            return RobotRpcResponse(
                code=ROBOT_ERR_INIT_FAILED,
                message="ready game command not ready",
                data=None,
            )

        state.init_command = init_cmd
        state.scene_role_id = init_cmd.scene_role_id or state.scene_role_id
        state.touch()
        robot_cmd = init_command_to_robot(init_cmd)
        room_id: int | None = None
        if include_room_id:
            room_id = await self._resolve_room_id_for_device(device_id.strip())
        return RobotRpcResponse(
            data=RobotReadyGameData(
                session_id=state.session_id,
                RoomID=room_id,
                **robot_cmd.model_dump(),
            )
        )

    def _pick_into_room_session(self, device_id: str) -> RobotSessionState | None:
        """进房排队：enter_game 或 init_command 阶段均可查询。"""
        items = [
            s
            for s in self.list_pending_for_device(device_id)
            if s.phase in ("enter_game", "init_command")
        ]
        if not items:
            return None
        phase_rank = {"enter_game": 0, "init_command": 1}
        items.sort(key=lambda s: (phase_rank.get(s.phase, 9), s.updated_at or ""))
        return items[0]

    @staticmethod
    def init_ready_room_gate(test_group_id: str, role_count: int) -> None:
        """测试组开局时重置进房顺序闸门。"""
        gid = test_group_id.strip()
        if not gid:
            return
        key = _ready_gate_key_for_group(gid)
        rc = max(1, int(role_count or 1))
        _READY_GATES[key] = ReadyRoomGateState(gate_key=key, role_count=rc, current_turn=0)
        logger.info("ready room gate init: %s role_count=%s", key, rc)

    @staticmethod
    def clear_ready_room_gate_for_group(test_group_id: str) -> None:
        gid = test_group_id.strip()
        if not gid:
            return
        key = _ready_gate_key_for_group(gid)
        _READY_GATES.pop(key, None)

    def _ensure_ready_gate(self, state: RobotSessionState) -> ReadyRoomGateState | None:
        gid = (state.test_group_id or "").strip()
        if not gid:
            return None
        key = _ready_gate_key_for_group(gid)
        gate = _READY_GATES.get(key)
        if gate is None:
            gate = ReadyRoomGateState(
                gate_key=key,
                role_count=max(1, int(state.role_count or 1)),
                current_turn=0,
            )
            _READY_GATES[key] = gate
        return gate

    def query_into_room_turn(
        self,
        device_id: str,
        robot_role_id: str,
    ) -> RobotRpcResponse[RobotIntoRoomTurnQueryData]:
        """Worker 轮询：当前角色是否可执行 into_room。"""
        state = self._pick_into_room_session(device_id.strip())
        if not state:
            return RobotRpcResponse(
                code=ROBOT_ERR_SESSION_NOT_FOUND,
                message="no pending session for ready gate",
                data=None,
            )

        try:
            role_int = int(str(robot_role_id).strip())
        except ValueError:
            return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message="invalid robot_role_id", data=None)

        if str(role_int) != str(state.robot_role_id):
            return RobotRpcResponse(
                code=ROBOT_ERR_INVALID_BINDING,
                message=f"robot_role_id mismatch, session expects {state.robot_role_id}",
                data=None,
            )

        gate = self._ensure_ready_gate(state)
        if gate is None:
            return RobotRpcResponse(
                data=RobotIntoRoomTurnQueryData(
                    can_proceed=True,
                    current_turn_role=role_int,
                    robot_role_id=str(role_int),
                    role_count=1,
                    gate_id="",
                    message="solo session, no gate",
                )
            )

        can_proceed = role_int == gate.current_turn
        waiting = max(0, role_int - gate.current_turn) if role_int > gate.current_turn else 0
        msg = "可以进房" if can_proceed else f"等待角色 {gate.current_turn} 先进房"
        return RobotRpcResponse(
            data=RobotIntoRoomTurnQueryData(
                can_proceed=can_proceed,
                current_turn_role=gate.current_turn,
                robot_role_id=str(role_int),
                role_count=gate.role_count,
                gate_id=gate.gate_key,
                message=msg,
                waiting_ahead=waiting,
            )
        )

    def mark_into_room_turn_done(
        self,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
    ) -> RobotRpcResponse[RobotIntoRoomTurnMarkData]:
        """Worker into_room 成功后上报，放行下一顺位角色。"""
        state: RobotSessionState | None = None
        sid = session_id.strip()
        if sid:
            state = self.require_session(sid)
        if not state:
            state = self._pick_into_room_session(device_id.strip())
        if not state:
            return RobotRpcResponse(
                code=ROBOT_ERR_SESSION_NOT_FOUND,
                message="no pending session for ready gate mark",
                data=None,
            )

        if sid and sid != state.session_id:
            return RobotRpcResponse(
                code=ROBOT_ERR_INVALID_BINDING,
                message="session_id mismatch",
                data=None,
            )

        try:
            role_int = int(str(robot_role_id).strip())
        except ValueError:
            return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message="invalid robot_role_id", data=None)

        if str(role_int) != str(state.robot_role_id):
            return RobotRpcResponse(
                code=ROBOT_ERR_INVALID_BINDING,
                message=f"robot_role_id mismatch, session expects {state.robot_role_id}",
                data=None,
            )

        gate = self._ensure_ready_gate(state)
        if gate is None:
            return RobotRpcResponse(
                data=RobotIntoRoomTurnMarkData(
                    marked=True,
                    next_turn_role=-1,
                    role_count=1,
                    message="solo session, no gate",
                )
            )

        if role_int < gate.current_turn:
            return RobotRpcResponse(
                data=RobotIntoRoomTurnMarkData(
                    marked=True,
                    next_turn_role=gate.current_turn,
                    role_count=gate.role_count,
                    message="already marked",
                )
            )

        if role_int != gate.current_turn:
            return RobotRpcResponse(
                code=ROBOT_ERR_INVALID_BINDING,
                message=f"not your turn, waiting for role {gate.current_turn}",
                data=None,
            )

        gate.current_turn += 1
        next_turn = gate.current_turn if gate.current_turn < gate.role_count else -1
        logger.info(
            "ready room gate mark: %s role=%s next_turn=%s",
            gate.gate_key,
            role_int,
            next_turn,
        )
        return RobotRpcResponse(
            data=RobotIntoRoomTurnMarkData(
                marked=True,
                next_turn_role=next_turn,
                role_count=gate.role_count,
                message="ok" if next_turn >= 0 else "all roles entered",
            )
        )

    async def _resolve_room_id_for_device(self, device_id: str) -> int:
        """首局 ready_game：优先测试组 settings.room_id，否则全局默认。"""
        group = await TestGroupService(self.db).find_running_group_for_device(device_id)
        if group:
            cfg = group.settings if isinstance(group.settings, dict) else {}
            rid = cfg.get("room_id")
            if rid is not None:
                return int(rid)
        return int(settings.make_deal_room_id)

    async def mock_start(
        self,
        *,
        scenario_id: str,
        robot_role_id: str,
        device_id: str,
        game_device_id: str,
        test_group_id: str = "",
    ) -> RobotRpcResponse[RobotSessionStartData]:
        if not device_id.strip():
            device_id = "mock-robot-1"
            device = await DeviceService(self.db).get_by_device_id(device_id)
            if not device:
                device = await DeviceService(self.db).simulate_register(count=1, name_prefix="mock-robot")
                device = device[0] if device else None
            if not device:
                return RobotRpcResponse(code=ROBOT_ERR_DEVICE_OFFLINE, message="无法创建 mock 设备", data=None)
            device_id = device.device_id

        return await self.start_session(
            device_id=device_id,
            scenario_id=scenario_id,
            robot_role_id=robot_role_id,
            game_device_id=game_device_id,
            mock_mode=True,
            skip_connection_check=True,
            test_group_id=test_group_id,
        )

    async def _resolve_scenario_id(self, scenario_id: str | None) -> str:
        if scenario_id and scenario_id.strip():
            await self._load_scenario(scenario_id.strip())
            return scenario_id.strip()
        default_id = (settings.robot_mock_default_scenario_id or "").strip()
        if default_id:
            await self._load_scenario(default_id)
            return default_id
        result = await self.db.execute(
            select(TestScenarioModel).order_by(TestScenarioModel.created_at.desc()).limit(1)
        )
        row = result.scalar_one_or_none()
        if not row:
            raise ValueError("未找到测试场景，请指定 scenario_id 或配置 ROBOT_MOCK_DEFAULT_SCENARIO_ID")
        return str(row.id)

    async def _trigger_make_deal_for_scenario(self, scenario: TestScenarioModel) -> RobotMockMakeDealBrief:
        return await self.trigger_make_deal_for_scenario(scenario)

    async def trigger_make_deal_for_scenario(
        self,
        scenario: TestScenarioModel,
        *,
        room_id: int | None = None,
        razz_value: int | None = None,
        banker: int | None = None,
        test_group_id: str = "",
    ) -> RobotMockMakeDealBrief:
        app = await AppIdService(self.db).get_by_id(scenario.app_id)
        deck_cfg = deck_config_from_app(app) if app else AppDeckConfig()
        role_count = int(app.role_count or 3) if app else 3
        sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
        played_svc = CardTypePlayedService(self.db)
        played = await played_svc.get_played_set(scenario.app_id)
        payload, fill_meta = build_make_deal_payload_from_scenario(
            sj,
            app_id=scenario.app_id,
            played_item_ids=played,
            razz_value=razz_value if razz_value is not None else settings.make_deal_razz_value,
            banker=banker if banker is not None else settings.make_deal_banker,
            room_id=room_id if room_id is not None else settings.make_deal_room_id,
            deck_config=deck_cfg,
            role_count=role_count,
        )
        remote = await post_make_deal_start(payload)
        success = bool(remote.get("success"))
        if success:
            await played_svc.mark_played(
                scenario.app_id,
                fill_meta.get("picked_items") or [],
                scenario_id=scenario.id,
            )
            gid = test_group_id.strip()
            if gid:
                await TestGroupService(self.db).capture_active_round_deal(
                    gid,
                    scenario.id,
                    payload=payload,
                    fill_meta=fill_meta,
                    scenario_json=sj,
                    role_count=role_count,
                    played_item_ids=played,
                )
        return RobotMockMakeDealBrief(
            success=success,
            message=str(remote.get("message") or ("ok" if success else "make deal failed")),
        )

    async def _reconnect_device_worker(self, device_id: str) -> bool:
        from app.services.worker_status_handler import schedule_worker_status_callback

        device = await DeviceService(self.db).get_by_device_id(device_id)
        if not device or not device.ws_url:
            return False
        extra = device.extra if isinstance(device.extra, dict) else {}
        game_device_id = str(extra.get("game_device_id") or "")

        existing_pid = device_ws_manager.get_subprocess_pid(device_id)
        if existing_pid is not None:
            logger.info(
                "设备 %s worker 已在运行 pid=%s，跳过 mock 重连",
                device_id,
                existing_pid,
            )
            return True

        await device_ws_manager.disconnect(device_id)
        await asyncio.sleep(0.5)
        return await device_ws_manager.connect(
            device_id,
            device.ws_url,
            target_id=device.target_id or "",
            game_device_id=game_device_id,
            on_status_change=schedule_worker_status_callback,
        )

    async def mock_enter_test_match(
        self,
        *,
        device_id: str,
        scenario_id: str | None = None,
        robot_role_id: str = "0",
        game_device_id: str = "",
        trigger_make_deal: bool = True,
        reconnect_worker: bool = True,
        app_id: str | None = None,
        mock_session_id: str | None = None,
        auto_group: bool = True,
    ) -> RobotRpcResponse[RobotMockEnterTestMatchData]:
        """一键进入 mock 测试局：可选按 sessionID 凑测试组 → 满桌后造牌 + mock 启动 + worker。"""
        from app.business.test_group_orchestrator import (
            DEFAULT_MOCK_GROUP_SESSION_ID,
            MockGroupFullError,
            TestGroupOrchestrator,
        )

        try:
            resolved_scenario_id = await self._resolve_scenario_id(scenario_id)
        except ValueError as exc:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message=str(exc), data=None)

        resolved_device_id = device_id.strip()
        if not resolved_device_id:
            return RobotRpcResponse(code=ROBOT_ERR_DEVICE_OFFLINE, message="device_id required", data=None)

        resolved_game_device_id = game_device_id.strip()
        if not resolved_game_device_id:
            device = await DeviceService(self.db).get_by_device_id(resolved_device_id)
            extra = device.extra if device and isinstance(device.extra, dict) else {}
            resolved_game_device_id = str(extra.get("game_device_id") or "MOCK-DEVICE-001")

        scenario = await self._load_scenario(resolved_scenario_id)
        resolved_app_id = (app_id or "").strip() or str(scenario.app_id or "")

        def _group_brief(group, *, role_id: int, member_count: int, group_ready: bool) -> RobotMockTestGroupBrief:
            cfg = group.settings if isinstance(group.settings, dict) else {}
            return RobotMockTestGroupBrief(
                test_group_id=group.id,
                mock_session_id=str(cfg.get("mock_session_id") or ""),
                role_id=role_id,
                member_count=member_count,
                role_count=group.role_count or 3,
                group_ready=group_ready,
                group_status=group.status or "",
            )

        if auto_group:
            resolved_mock_sid = (mock_session_id or "").strip() or DEFAULT_MOCK_GROUP_SESSION_ID
            orchestrator = TestGroupOrchestrator(self.db)
            try:
                join = await orchestrator.join_mock_session_group(
                    device_id=resolved_device_id,
                    mock_session_id=resolved_mock_sid,
                    app_id=resolved_app_id,
                    scenario_id=resolved_scenario_id,
                    game_device_id=resolved_game_device_id,
                )
            except MockGroupFullError as exc:
                return RobotRpcResponse(
                    code=ROBOT_ERR_GROUP_FULL,
                    message=str(exc),
                    data=None,
                )
            except ValueError as exc:
                return RobotRpcResponse(code=ROBOT_ERR_INVALID_BINDING, message=str(exc), data=None)

            brief = _group_brief(
                join.group,
                role_id=join.role_id,
                member_count=join.member_count,
                group_ready=join.group_ready,
            )

            if not join.group_ready:
                return RobotRpcResponse(
                    data=RobotMockEnterTestMatchData(
                        device_id=resolved_device_id,
                        scenario_id=resolved_scenario_id,
                        robot_role_id=str(join.role_id),
                        game_device_id=resolved_game_device_id,
                        test_group=brief,
                        grouped_only=True,
                    )
                )

            try:
                session_rows, make_deal_brief = await orchestrator.ensure_mock_group_launched(
                    join.group.id,
                    scenario_id=resolved_scenario_id,
                    trigger_make_deal=trigger_make_deal,
                    reconnect_worker=reconnect_worker,
                )
            except ValueError as exc:
                return RobotRpcResponse(code=ROBOT_ERR_INIT_FAILED, message=str(exc), data=None)

            row = next(
                (r for r in session_rows if r.get("device_id") == resolved_device_id),
                None,
            )
            if not row:
                return RobotRpcResponse(
                    code=ROBOT_ERR_SESSION_NOT_FOUND,
                    message="未找到本设备的 mock 会话",
                    data=None,
                )

            session_id = str(row.get("session_id") or "")
            state = self.require_session(session_id)
            phase = state.phase if state else "enter_game"
            worker_reconnected = bool(row.get("worker_reconnected"))
            return RobotRpcResponse(
                data=RobotMockEnterTestMatchData(
                    session_id=session_id,
                    game_id=state.game_id if state else session_id,
                    device_id=resolved_device_id,
                    scenario_id=resolved_scenario_id,
                    robot_role_id=str(join.role_id),
                    game_device_id=resolved_game_device_id,
                    phase=phase,  # type: ignore[arg-type]
                    make_deal=make_deal_brief,
                    worker_reconnected=worker_reconnected,
                    test_group=brief,
                    grouped_only=False,
                )
            )

        start_resp = await self.mock_start(
            scenario_id=resolved_scenario_id,
            robot_role_id=robot_role_id.strip() or "0",
            device_id=resolved_device_id,
            game_device_id=resolved_game_device_id,
        )
        if start_resp.code != 0 or not start_resp.data:
            return RobotRpcResponse(
                code=start_resp.code,
                message=start_resp.message or "mock start failed",
                data=None,
            )

        make_deal_brief = RobotMockMakeDealBrief()
        if trigger_make_deal:
            try:
                make_deal_brief = await self._trigger_make_deal_for_scenario(scenario)
            except Exception as exc:
                make_deal_brief = RobotMockMakeDealBrief(success=False, message=str(exc))

        worker_reconnected = False
        if reconnect_worker:
            worker_reconnected = await self._reconnect_device_worker(resolved_device_id)

        session_id = start_resp.data.session_id
        state = self.require_session(session_id)
        phase = state.phase if state else start_resp.data.phase
        return RobotRpcResponse(
            data=RobotMockEnterTestMatchData(
                session_id=session_id,
                game_id=start_resp.data.game_id,
                device_id=resolved_device_id,
                scenario_id=resolved_scenario_id,
                robot_role_id=start_resp.data.robot_role_id,
                game_device_id=start_resp.data.game_device_id or resolved_game_device_id,
                phase=phase,  # type: ignore[arg-type]
                make_deal=make_deal_brief,
                worker_reconnected=worker_reconnected,
            )
        )

    def mock_enter_game(self, session_id: str) -> RobotRpcResponse[RobotEnterGameData]:
        """Mock：返回 enter_game 上下文并标记进入 init_command（跳过真实 Robot RPC）。"""
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)
        status = state.to_status()
        payload = RobotEnterGameData(
            game_device_id=state.game_device_id,
            **status.model_dump(),
        )
        self.report_event(session_id, phase="init_command", code=0)
        refreshed = self.require_session(session_id)
        if refreshed:
            status = refreshed.to_status()
            payload = RobotEnterGameData(
                game_device_id=refreshed.game_device_id,
                **status.model_dump(),
            )
        return RobotRpcResponse(data=payload)

    async def mock_apply_init(self, session_id: str) -> RobotRpcResponse[RobotInitCommandData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)

        resp = await self.get_init_command(session_id, robot_role_id=state.robot_role_id)
        if resp.code == 0:
            state.phase = "perception_wait"
            state.touch()
        return resp

    def mock_perception_turn(self, session_id: str) -> RobotRpcResponse[RobotPerceptionData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)
        return self.report_perception(
            session_id,
            {
                "robot_role_id": state.robot_role_id,
                "reversal": {
                    "action_type": "EVENT_GAME_TURN_START",
                    "action_text": "",
                    "action_view": "reversal_control",
                },
                "extra": {
                    "is_current_turn_role": True,
                    "current_turn": state.robot_role_id,
                    "robot_role_id": state.robot_role_id,
                },
            },
        )

    async def mock_execute_one(self, session_id: str) -> RobotRpcResponse[RobotMockTickData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)

        perc = self.mock_perception_turn(session_id)
        if perc.code != 0 or not perc.data or not perc.data.need_action:
            completed = state.phase == "completed"
            return RobotRpcResponse(
                data=RobotMockTickData(
                    session_id=session_id,
                    phase=state.phase,  # type: ignore[arg-type]
                    action="perception_only",
                    detail={"perception": perc.data.model_dump() if perc.data else {}},
                    completed=completed,
                )
            )

        nxt = self.get_next_action(session_id, robot_role_id=state.robot_role_id)
        if nxt.code != 0 or not nxt.data:
            return RobotRpcResponse(
                data=RobotMockTickData(
                    session_id=session_id,
                    phase=state.phase,  # type: ignore[arg-type]
                    action="no_action",
                    completed=state.phase == "completed",
                )
            )

        action = nxt.data
        result = await self.report_action_result(
            session_id,
            action.action_id,
            {
                "robot_role_id": state.robot_role_id,
                "status": "success",
                "before_snapshot": {"hands": {}},
                "after_snapshot": {"hands": {}},
                "robot_raw": {
                    "code": 0,
                    "message": "ok",
                    "data": {
                        "executed_command": action.command,
                        "actual_cards": action.cards,
                    },
                },
                "compare_result": "pass",
            },
        )
        completed = state.phase == "completed"
        return RobotRpcResponse(
            data=RobotMockTickData(
                session_id=session_id,
                phase=state.phase,  # type: ignore[arg-type]
                action="execute_action",
                detail={
                    "action": action.model_dump(),
                    "result": result.data.model_dump() if result.data else {},
                },
                completed=completed,
            )
        )

    async def mock_run_until_done(
        self,
        session_id: str,
        *,
        max_ticks: int = 200,
    ) -> RobotRpcResponse[RobotMockRunData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)

        ticks: list[RobotMockTickData] = []
        self.mock_enter_game(session_id)
        await self.mock_apply_init(session_id)

        for _ in range(max_ticks):
            tick_resp = await self.mock_execute_one(session_id)
            if tick_resp.data:
                ticks.append(tick_resp.data)
            if state.phase in ("completed", "failed"):
                break
            if tick_resp.data and tick_resp.data.action == "perception_only" and state.action_index >= len(state.action_queue):
                state.phase = "completed"
                break

        actions_executed = sum(1 for t in ticks if t.action == "execute_action")
        return RobotRpcResponse(
            data=RobotMockRunData(
                session_id=session_id,
                ticks=ticks,
                final_phase=state.phase,  # type: ignore[arg-type]
                actions_executed=actions_executed,
            )
        )

    def clear_session(self, session_id: str) -> bool:
        return _SESSIONS.pop(session_id, None) is not None

    def clear_sessions_for_group(self, test_group_id: str) -> int:
        gid = test_group_id.strip()
        if not gid:
            return 0
        removed = [
            sid for sid, state in _SESSIONS.items() if state.test_group_id == gid
        ]
        for sid in removed:
            _SESSIONS.pop(sid, None)
        RobotSessionService.clear_ready_room_gate_for_group(gid)
        return len(removed)

    @staticmethod
    def list_sessions_for_group(test_group_id: str) -> list[RobotSessionStatusData]:
        gid = test_group_id.strip()
        if not gid:
            return []
        return [s.to_status() for s in _SESSIONS.values() if s.test_group_id == gid]

    @staticmethod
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

    @staticmethod
    def _screenshot_url_from_snapshot(snap: dict[str, Any]) -> str:
        for key in ("screenshot_url", "screenshot", "image_url", "screen_image"):
            val = snap.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
        return ""

    @staticmethod
    def build_play_snapshot(
        test_group_id: str,
        full_play_sequence: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """汇总测试组各会话已执行步骤，对齐 full_play_sequence 生成结果时间线。"""
        gid = test_group_id.strip()
        states = [s for s in _SESSIONS.values() if s.test_group_id == gid]

        completed: dict[int, dict[str, Any]] = {}
        in_progress_step: int | None = None

        for state in states:
            role = str(state.robot_role_id)
            for i in range(state.action_index):
                if i >= len(state.action_queue):
                    continue
                action = state.action_queue[i]
                step_no = int(action.get("step") or 0)
                exec_rec = state.execution_steps[i] if i < len(state.execution_steps) else {}
                before_snap = RobotSessionService._parse_snapshot_field(exec_rec.get("before"))
                after_snap = RobotSessionService._parse_snapshot_field(exec_rec.get("after"))
                robot_raw = exec_rec.get("robot_raw") if isinstance(exec_rec.get("robot_raw"), dict) else {}
                completed[step_no] = {
                    "step": step_no,
                    "actor": role,
                    "command": str(action.get("command") or ""),
                    "cards": [str(c) for c in (action.get("cards") or [])],
                    "card_type": str(action.get("card_type") or ""),
                    "minor_size": action.get("minor_size"),
                    "compare_result": str(exec_rec.get("compare_result") or ""),
                    "status": "done",
                    "device_id": state.device_id,
                    "before_snapshot": before_snap,
                    "after_snapshot": after_snap,
                    "before_screenshot_url": RobotSessionService._screenshot_url_from_snapshot(before_snap),
                    "after_screenshot_url": RobotSessionService._screenshot_url_from_snapshot(after_snap),
                    "result": robot_raw,
                }
            if state.pending_action_id and state.action_index < len(state.action_queue):
                action = state.action_queue[state.action_index]
                in_progress_step = int(action.get("step") or 0)

        sorted_seq = sorted(
            [s for s in full_play_sequence if isinstance(s, dict)],
            key=lambda x: int(x.get("step") or 0),
        )

        step_results: list[dict[str, Any]] = []
        current_step = 0
        for step in sorted_seq:
            step_no = int(step.get("step") or 0)
            actor = str(step.get("actor") or "")
            action = str(step.get("action") or step.get("command") or "")
            cards = [str(c) for c in (step.get("cards") or [])]

            if step_no in completed:
                rec = completed[step_no]
                status = "done"
                compare = str(rec.get("compare_result") or "")
                result_cards = list(rec.get("cards") or cards)
                before_snap = rec.get("before_snapshot") if isinstance(rec.get("before_snapshot"), dict) else {}
                after_snap = rec.get("after_snapshot") if isinstance(rec.get("after_snapshot"), dict) else {}
                before_url = str(rec.get("before_screenshot_url") or "")
                after_url = str(rec.get("after_screenshot_url") or "")
                result_payload = rec.get("result") if isinstance(rec.get("result"), dict) else {}
                device_id = str(rec.get("device_id") or "")
            elif in_progress_step == step_no:
                status = "current"
                compare = ""
                result_cards = cards
                before_snap = {}
                after_snap = {}
                before_url = ""
                after_url = ""
                result_payload = {}
                device_id = ""
            else:
                status = "pending"
                compare = ""
                result_cards = cards
                before_snap = {}
                after_snap = {}
                before_url = ""
                after_url = ""
                result_payload = {}
                device_id = ""

            step_results.append(
                {
                    "step": step_no,
                    "actor": actor,
                    "action": action,
                    "command": action,
                    "cards": result_cards,
                    "card_type": str(step.get("card_type") or ""),
                    "minor_size": step.get("minor_size"),
                    "source": str(step.get("source") or ""),
                    "purpose": str(step.get("purpose") or step.get("note") or ""),
                    "status": status,
                    "compare_result": compare,
                    "device_id": device_id,
                    "before_snapshot": before_snap,
                    "after_snapshot": after_snap,
                    "before_screenshot_url": before_url,
                    "after_screenshot_url": after_url,
                    "result": result_payload,
                }
            )

        for sr in step_results:
            if sr["status"] == "current":
                current_step = int(sr["step"])
                break
        if not current_step:
            for sr in step_results:
                if sr["status"] == "pending":
                    sr["status"] = "current"
                    current_step = int(sr["step"])
                    break
        if not current_step and step_results:
            current_step = int(step_results[-1]["step"])

        return {"current_step": current_step, "step_results": step_results}

    @staticmethod
    def list_all_sessions() -> list[RobotSessionStatusData]:
        return [s.to_status() for s in _SESSIONS.values()]
