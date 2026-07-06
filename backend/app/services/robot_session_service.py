"""Robot 远程 RPC 会话编排 — 业务逻辑（内存会话 + 场景步骤引擎）。"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.business.card_library_deal import hand_enums_from_deal_payload
from app.business.make_deal_service import build_play_script_preview_from_scenario
from app.business.make_deal_service import build_make_deal_payload_from_scenario, post_make_deal_start
from app.business.card_rank_match import (
    assign_combo_enums_from_hand,
    card_enum_to_rank_token,
    normalize_rank_token,
    sort_card_enums,
)
from app.core.config import settings
from app.core.database import AsyncSessionLocal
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
    RobotNextRoundTurnMarkData,
    RobotNextRoundTurnQueryData,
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
from app.services.test_group_service import TestGroupService, _normalize_group_settings
from app.services.test_group_play_store import TestGroupPlayStore

logger = logging.getLogger(__name__)


async def _archive_completed_round_background(payload: dict[str, Any]) -> None:
    """异步落库已完成轮次，避免阻塞 next-round 响应。"""
    try:
        async with AsyncSessionLocal() as db:
            await TestGroupService(db).archive_completed_round_snapshot(**payload)
    except Exception:
        logger.exception(
            "background archive round failed group=%s scenario=%s",
            payload.get("group_id"),
            payload.get("scenario_id"),
        )

AUTO_COMPARE_SKIPPED = "auto_skipped"
AUTO_COMPARE_NO_AFFORD = "auto_no_afford"
AUTO_REASON_SKIPPED = "timeline_skipped"
AUTO_REASON_NO_AFFORD = "auto_no_afford_skip"


def _log_background_task_error(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.exception("robot session background task failed", exc_info=exc)


def _schedule_background_task(coro) -> None:
    """Fire-and-forget 后台任务（独立 DB 会话，不阻塞 Worker RPC）。"""
    try:
        task = asyncio.get_running_loop().create_task(coro)
        task.add_done_callback(_log_background_task_error)
    except RuntimeError:
        logger.warning("no running event loop; skipping background task %s", coro)


async def _persist_test_group_progress_background(state: RobotSessionState) -> None:
    async with AsyncSessionLocal() as db:
        await RobotSessionService(db)._persist_test_group_progress(state)


async def _persist_step_progress_background(state: RobotSessionState, completed_index: int) -> None:
    async with AsyncSessionLocal() as db:
        await RobotSessionService(db)._persist_step_progress(state, completed_index)


async def _mark_played_background(
    app_id: str,
    items: list[dict[str, Any]],
    scenario_id: str,
) -> None:
    if not app_id or not items:
        return
    async with AsyncSessionLocal() as db:
        await CardTypePlayedService(db).mark_played(app_id, items, scenario_id=scenario_id)


# 进程内会话缓存（文档 §9；生产可换 Redis）
_SESSIONS: dict[str, "RobotSessionState"] = {}


@dataclass
class ReadyRoomGateState:
    """测试组进房 ready_game 顺序闸门（按 role_id 0→1→2… 串行）。"""

    gate_key: str
    role_count: int
    current_turn: int = 0


@dataclass
class NextRoundGateState:
    """测试组续局 start_next_round 顺序闸门（按 role_id 0→1→2… 串行）。"""

    gate_key: str
    role_count: int
    current_turn: int = 0
    deal_ready: bool = False
    transition_from_scenario_id: str = ""


_READY_GATES: dict[str, ReadyRoomGateState] = {}
_NEXT_ROUND_GATES: dict[str, NextRoundGateState] = {}

_NEXT_ROUND_LOCKS: dict[str, asyncio.Lock] = {}


def _ready_gate_key_for_group(test_group_id: str) -> str:
    return f"tg:{test_group_id.strip()}:entry"


def _next_round_gate_key(test_group_id: str) -> str:
    return f"tg:{test_group_id.strip()}:next_round"


def _next_round_lock_key(test_group_id: str) -> str:
    return f"tg:{test_group_id.strip()}:next_round"


def _get_next_round_lock(test_group_id: str) -> asyncio.Lock:
    key = _next_round_lock_key(test_group_id)
    lock = _NEXT_ROUND_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _NEXT_ROUND_LOCKS[key] = lock
    return lock


def _is_session_protagonist(state: "RobotSessionState") -> bool:
    return str(state.robot_role_id) == str(state.scene_role_id or state.robot_role_id)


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
    app_match_setup: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """为指定角色构建待执行动作队列（含完整剧本续出）。"""
    scene_id = _scene_role_id(scenario_json, app_match_setup)
    queue: list[dict[str, Any]] = []
    seen_steps: set[int] = set()

    if str(robot_role_id) == scene_id:
        script_actions = _robot_script_to_actions(scenario_json, robot_role_id)
        queue.extend(script_actions)
        for action in script_actions:
            seen_steps.add(int(action.get("step") or 0))

    steps = full_play_sequence if full_play_sequence is not None else (scenario_json.get("play_sequence") or [])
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


def _remove_cards_from_hand(hand: list[str], cards: list[str]) -> list[str]:
    """从手牌移除已出牌（支持 Card_* 与 Robot 场景编码 3~9/X/J/Q/K/A/2/L/B）。"""
    remaining = list(hand)
    for card in cards:
        key = str(card or "").strip()
        if not key:
            continue
        if key in remaining:
            remaining.remove(key)
            continue
        try:
            rank = (
                card_enum_to_rank_token(key)
                if key.startswith("Card_")
                else normalize_rank_token(key)
            )
        except ValueError:
            rank = None
        if rank is None:
            continue
        idx = next(
            (i for i, c in enumerate(remaining) if card_enum_to_rank_token(c) == rank),
            None,
        )
        if idx is not None:
            remaining.pop(idx)
    return remaining


def _perceived_my_hand_tokens(extra: dict[str, Any]) -> list[str]:
    cc = extra.get("classified_cards")
    if not isinstance(cc, dict):
        return []
    raw = cc.get("my_hand")
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x or "").strip()]


def _hand_pool_for_perception_sync(state: RobotSessionState) -> list[str]:
    pool = list(state.current_hand)
    if state.init_command:
        init = list(state.init_command.init_hands.get(str(state.robot_role_id)) or [])
        seen = set(pool)
        for card in init:
            if card not in seen:
                pool.append(card)
                seen.add(card)
    return pool


def _sync_current_hand_from_perception(state: RobotSessionState, extra: dict[str, Any]) -> bool:
    """TURN_START / TABLE_CHANGED：用感知 my_hand 按 rank 重建 current_hand。"""
    tokens = _perceived_my_hand_tokens(extra)
    if not tokens:
        return False

    pool = _hand_pool_for_perception_sync(state)
    if not pool:
        return False

    picked: list[str] = []
    pool_copy = list(pool)
    for token in tokens:
        try:
            rank = normalize_rank_token(token)
        except ValueError:
            logger.warning(
                "robot session %s hand sync: unknown token %r",
                state.session_id,
                token,
            )
            return False
        idx = next(
            (i for i, c in enumerate(pool_copy) if card_enum_to_rank_token(c) == rank),
            None,
        )
        if idx is None:
            logger.warning(
                "robot session %s hand sync: rank %s not in pool",
                state.session_id,
                rank,
            )
            return False
        picked.append(pool_copy.pop(idx))

    if len(picked) != len(tokens):
        return False

    state.current_hand = sort_card_enums(picked)
    return True


def _missing_throw_cards(action_cards: list[str], hand: list[str]) -> list[str]:
    """出牌组合相对当前手牌缺少的 rank token（空列表表示可出）。"""
    if not action_cards:
        return []
    if assign_combo_enums_from_hand(hand, action_cards):
        return []

    from collections import Counter

    need: Counter[str] = Counter()
    for card in action_cards:
        key = str(card or "").strip()
        if not key:
            continue
        if key.startswith("Card_"):
            need[card_enum_to_rank_token(key)] += 1
        else:
            try:
                need[normalize_rank_token(key)] += 1
            except ValueError:
                need[key] += 1

    have: Counter[str] = Counter(card_enum_to_rank_token(c) for c in hand)
    missing: list[str] = []
    for rank, cnt in need.items():
        deficit = cnt - have.get(rank, 0)
        for _ in range(max(0, deficit)):
            missing.append(rank)
    return missing


def _completed_step_nos(state: RobotSessionState) -> set[int]:
    done = {int(rec.get("step") or 0) for rec in state.execution_steps if int(rec.get("step") or 0)}
    done.update(state.timeline_skipped_steps.keys())
    return done


def _resolve_current_hand_at_start(
    *,
    payload: dict[str, Any],
    robot_role_id: str,
    init_command: InitCommandPayload,
) -> list[str]:
    """组牌后会话起始手牌（造牌 payload 优先，否则回退 init_hands）。"""
    full_hand = _hand_from_deal_payload(payload, robot_role_id)
    if not full_hand:
        full_hand = list(init_command.init_hands.get(str(robot_role_id)) or [])
    return sort_card_enums(full_hand)


def _cards_for_action_result(body: dict[str, Any], fallback: list[str]) -> list[str]:
    robot_raw = body.get("robot_raw") if isinstance(body.get("robot_raw"), dict) else {}
    data = robot_raw.get("data") if isinstance(robot_raw.get("data"), dict) else {}
    actual = data.get("actual_cards")
    if isinstance(actual, list) and actual:
        return [str(c) for c in actual]
    return list(fallback)


def _step_no_from_action_id(action_id: str) -> int | None:
    if "_step_" not in action_id:
        return None
    try:
        return int(action_id.rsplit("_step_", 1)[-1])
    except ValueError:
        return None


def _build_skipped_step_record(action_meta: dict[str, Any]) -> dict[str, Any]:
    """本机队列中未实际执行、由时间轴跳过的步骤记录。"""
    command = str(action_meta.get("command") or "Btn_Pass")
    if command == "Btn_Throw":
        compare = AUTO_COMPARE_NO_AFFORD
        reason = AUTO_REASON_NO_AFFORD
    else:
        compare = AUTO_COMPARE_SKIPPED
        reason = AUTO_REASON_SKIPPED
    step_no = int(action_meta.get("step") or 0)
    return {
        "step": step_no,
        "before": json.dumps({"auto_skipped": True, "reason": reason}, ensure_ascii=False),
        "after": "",
        "compare_result": compare,
        "auto_skipped": True,
        "auto_reason": reason,
        "command": command,
        "cards": [str(c) for c in (action_meta.get("cards") or [])],
    }


def _build_global_timeline_skipped_record(step: dict[str, Any]) -> dict[str, Any]:
    """全局出牌序列中、其他机器人未上抛事件而被跳过的步骤。"""
    command = str(step.get("action") or step.get("command") or "Btn_Pass")
    if command == "Btn_Throw":
        compare = AUTO_COMPARE_NO_AFFORD
        reason = AUTO_REASON_NO_AFFORD
    else:
        compare = AUTO_COMPARE_SKIPPED
        reason = AUTO_REASON_SKIPPED
    step_no = int(step.get("step") or 0)
    return {
        "step": step_no,
        "actor": str(step.get("actor") or ""),
        "command": command,
        "cards": [str(c) for c in (step.get("cards") or [])],
        "card_type": str(step.get("card_type") or ""),
        "minor_size": step.get("minor_size"),
        "source": str(step.get("source") or ""),
        "purpose": str(step.get("purpose") or step.get("note") or ""),
        "before": json.dumps({"auto_skipped": True, "reason": reason, "global_timeline": True}, ensure_ascii=False),
        "after": "",
        "compare_result": compare,
        "auto_skipped": True,
        "auto_reason": reason,
        "global_timeline_skip": True,
    }


def _execution_step_counts_globally(rec: dict[str, Any]) -> bool:
    """本机 execution_steps 记录是否计入全局已完成步骤。"""
    if not rec.get("auto_skipped"):
        return True
    command = str(rec.get("command") or "")
    if command in ("Btn_Throw", "Throw"):
        return False
    return True


def _collect_group_completed_step_nos(test_group_id: str) -> set[int]:
    """汇总测试组内各会话已落库或已标记跳过的全局步骤号。"""
    gid = test_group_id.strip()
    if not gid:
        return set()
    done: set[int] = set()
    for session in _SESSIONS.values():
        if (session.test_group_id or "").strip() != gid:
            continue
        for rec in session.execution_steps:
            if not _execution_step_counts_globally(rec):
                continue
            step_no = int(rec.get("step") or 0)
            if step_no:
                done.add(step_no)
        done.update(session.timeline_skipped_steps.keys())
    return done


def _global_step_command(step: dict[str, Any]) -> str:
    return str(step.get("action") or step.get("command") or "Btn_Pass")


def _is_throw_command(command: str) -> bool:
    return command in ("Btn_Throw", "Throw")


def _is_passive_command(command: str) -> bool:
    return command in ("Btn_Pass", "Btn_NoAfford", "Pass", "NoAfford")


def _actor_for_global_step(full_seq: list[dict[str, Any]], step_no: int) -> str:
    for step in full_seq:
        if int(step.get("step") or 0) == step_no:
            return str(step.get("actor") or "")
    return ""


def _completed_global_steps(state: RobotSessionState) -> set[int]:
    gid = (state.test_group_id or "").strip()
    done = _collect_group_completed_step_nos(gid) if gid else set()
    for rec in state.execution_steps:
        if not _execution_step_counts_globally(rec):
            continue
        sn = int(rec.get("step") or 0)
        if sn:
            done.add(sn)
    done.update(state.timeline_skipped_steps.keys())
    return done


def _another_session_pending_global_step(
    test_group_id: str,
    step_no: int,
    actor: str,
) -> bool:
    """其他机器人 Worker 是否将 step_no 作为本机 action_queue 队首待执行。"""
    gid = test_group_id.strip()
    if not gid or not step_no:
        return False
    want_actor = str(actor)
    for session in _SESSIONS.values():
        if (session.test_group_id or "").strip() != gid:
            continue
        if str(session.robot_role_id) != want_actor:
            continue
        if session.action_index >= len(session.action_queue):
            continue
        head = int(session.action_queue[session.action_index].get("step") or 0)
        if head == step_no:
            return True
    return False


def _global_step_blocker(state: RobotSessionState, target_step: int) -> int | None:
    """
    若 target_step 之前仍有阻塞性未完成步骤，返回最小 step 号。

    - 他人 Throw 未完成：配角全员阻塞；主角在对应 Worker 仍排队执该步时阻塞
    - 配角机器人：任意未完成步骤均阻塞（禁止抢跑）
    - 主角：本角色未完成步、紧邻的他人步骤（last_done+1）阻塞；远端他人 Pass/Throw 由 skip 补记
    """
    full_seq = state.full_play_sequence
    if not full_seq or target_step <= 0:
        return None

    done = _completed_global_steps(state)
    my_role = str(state.robot_role_id)
    scene_role = str(state.scene_role_id or my_role)
    is_protagonist = my_role == scene_role
    last_done = max(done) if done else 0
    gid = (state.test_group_id or "").strip()

    for step in sorted(full_seq, key=lambda x: int(x.get("step") or 0)):
        if not isinstance(step, dict):
            continue
        sn = int(step.get("step") or 0)
        if sn <= 0 or sn >= target_step:
            if sn >= target_step:
                break
            continue
        if sn in done:
            continue

        actor = str(step.get("actor") or "")
        cmd = _global_step_command(step)

        if _is_throw_command(cmd):
            if is_protagonist and actor != my_role:
                if not _another_session_pending_global_step(gid, sn, actor):
                    continue
            return sn

        if not is_protagonist:
            return sn

        if actor == my_role:
            return sn

        if _is_passive_command(cmd) and sn <= last_done + 1:
            return sn

        if _is_passive_command(cmd) and _another_session_pending_global_step(gid, sn, actor):
            return sn

    return None


def _can_global_skip_pass_step(
    state: RobotSessionState,
    step: dict[str, Any],
    *,
    target_step: int,
    completed: set[int],
) -> bool:
    """是否可将该全局步骤作为「他人未上抛 Pass」补记跳过。"""
    if not isinstance(step, dict):
        return False
    sn = int(step.get("step") or 0)
    if sn <= 0 or sn >= target_step or sn in completed:
        return False

    my_role = str(state.robot_role_id)
    if my_role != str(state.scene_role_id or my_role):
        return False
    if _actor_for_global_step(state.full_play_sequence, target_step) != my_role:
        return False

    actor = str(step.get("actor") or "")
    if actor == my_role:
        return False

    cmd = _global_step_command(step)
    if _is_throw_command(cmd) or not _is_passive_command(cmd):
        return False

    gid = (state.test_group_id or "").strip()
    if _another_session_pending_global_step(gid, sn, actor):
        return False

    return True


def _can_global_skip_stale_throw_step(
    state: RobotSessionState,
    step: dict[str, Any],
    *,
    target_step: int,
    completed: set[int],
) -> bool:
    """
    主角推进时，是否可将「他人 Throw 已在局内发生、但未落库」补记为全局跳过。

    对应 Worker 仍将 step 作为队首待执行时不跳过。
    """
    if not isinstance(step, dict):
        return False
    sn = int(step.get("step") or 0)
    if sn <= 0 or sn >= target_step or sn in completed:
        return False

    my_role = str(state.robot_role_id)
    if my_role != str(state.scene_role_id or my_role):
        return False
    if _actor_for_global_step(state.full_play_sequence, target_step) != my_role:
        return False

    actor = str(step.get("actor") or "")
    if actor == my_role:
        return False

    cmd = _global_step_command(step)
    if not _is_throw_command(cmd):
        return False

    gid = (state.test_group_id or "").strip()
    if _another_session_pending_global_step(gid, sn, actor):
        return False

    return True


def _can_skip_passive_before_own_turn_start(
    state: RobotSessionState,
    step: dict[str, Any],
    *,
    target_step: int,
    completed: set[int],
) -> bool:
    """
    EVENT_GAME_TURN_START 且目标步属于本机时，可补记「他人未上抛的 Pass/NoAfford」。

    设备上抛 TURN_START 表示真实对局已轮到本机，此前他人的被动步可视为已在局内完成。
    永不跳过 Throw。
    """
    if not isinstance(step, dict):
        return False
    sn = int(step.get("step") or 0)
    if sn <= 0 or sn >= target_step or sn in completed:
        return False

    my_role = str(state.robot_role_id)
    if _actor_for_global_step(state.full_play_sequence, target_step) != my_role:
        return False

    actor = str(step.get("actor") or "")
    if actor == my_role:
        return False

    cmd = _global_step_command(step)
    if _is_throw_command(cmd) or not _is_passive_command(cmd):
        return False

    return True


def _sync_passive_skips_before_own_turn_start(state: RobotSessionState, target_step: int) -> int:
    """TURN_START 触发：补记目标步之前他人被动步为全局跳过。"""
    if target_step <= 0:
        return 0
    full_seq = state.full_play_sequence
    if not full_seq:
        return 0

    completed = _completed_global_steps(state)
    skipped = 0
    for step in sorted(full_seq, key=lambda x: int(x.get("step") or 0)):
        if not _can_skip_passive_before_own_turn_start(
            state,
            step,
            target_step=target_step,
            completed=completed,
        ):
            continue
        step_no = int(step.get("step") or 0)
        if step_no in state.timeline_skipped_steps:
            continue
        state.timeline_skipped_steps[step_no] = _build_global_timeline_skipped_record(step)
        completed.add(step_no)
        skipped += 1
    return skipped


def _sync_stale_global_throws_before_own_turn_start(state: RobotSessionState, target_step: int) -> int:
    """TURN_START 触发：补记目标步之前他人已在局内完成的 Throw 为全局跳过。"""
    if target_step <= 0:
        return 0
    full_seq = state.full_play_sequence
    if not full_seq:
        return 0

    completed = _completed_global_steps(state)
    skipped = 0
    for step in sorted(full_seq, key=lambda x: int(x.get("step") or 0)):
        if not _can_global_skip_stale_throw_step(
            state,
            step,
            target_step=target_step,
            completed=completed,
        ):
            continue
        step_no = int(step.get("step") or 0)
        if step_no in state.timeline_skipped_steps:
            continue
        state.timeline_skipped_steps[step_no] = _build_global_timeline_skipped_record(step)
        completed.add(step_no)
        skipped += 1
    return skipped


def _can_skip_stuck_global_before_supporting_turn_start(
    state: RobotSessionState,
    step: dict[str, Any],
    *,
    target_step: int,
    completed: set[int],
) -> bool:
    """
    配角真实 TURN_START 且队首为本机步时，可跳过他人尚未落库的前序全局步。

    真实牌桌已轮到本机，说明局内前序他人动作（含主角 Throw）已发生或无需再等落库。
    """
    if not isinstance(step, dict):
        return False
    sn = int(step.get("step") or 0)
    if sn <= 0 or sn >= target_step or sn in completed:
        return False

    my_role = str(state.robot_role_id)
    if my_role == str(state.scene_role_id or my_role):
        return False
    if _actor_for_global_step(state.full_play_sequence, target_step) != my_role:
        return False

    actor = str(step.get("actor") or "")
    if actor == my_role:
        return False

    return True


def _sync_stuck_global_steps_before_supporting_turn_start(
    state: RobotSessionState,
    target_step: int,
) -> int:
    """配角 TURN_START：跳过他人未落库的前序全局步（含主角 Throw），避免被落后 Worker 卡住。"""
    if target_step <= 0:
        return 0
    full_seq = state.full_play_sequence
    if not full_seq:
        return 0

    completed = _completed_global_steps(state)
    skipped = 0
    for step in sorted(full_seq, key=lambda x: int(x.get("step") or 0)):
        if not _can_skip_stuck_global_before_supporting_turn_start(
            state,
            step,
            target_step=target_step,
            completed=completed,
        ):
            continue
        step_no = int(step.get("step") or 0)
        if step_no in state.timeline_skipped_steps:
            continue
        state.timeline_skipped_steps[step_no] = _build_global_timeline_skipped_record(step)
        completed.add(step_no)
        skipped += 1
    return skipped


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
        if not isinstance(cfg_ref, dict):
            cfg_ref = {}
        cfg_ref = dict(cfg_ref)
        # 主角随场景 protagonist_robot_id 变化，不能用 App 配置里写死的编号
        cfg_ref["protagonist_robot_id"] = str(resolved_scene_id)
        cfg_ref["supporting_robot_ids"] = [
            str(i) for i in range(3) if str(i) != str(resolved_scene_id)
        ]
        dispatched = dispatch_match_setup_to_robots(match_setup, cfg_ref)
        init_actions = _normalize_init_steps(dispatched.get(str(robot_role_id)) or [])
        pid = str(resolved_scene_id)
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
    match_log_dir: str = ""
    full_play_sequence: list[dict[str, Any]] = field(default_factory=list)
    timeline_skipped_steps: dict[int, dict[str, Any]] = field(default_factory=dict)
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

    async def _match_log_context_for_group(
        self,
        test_group_id: str,
        scenario_id: str,
        *,
        scenario_title: str = "",
        create_if_missing: bool = True,
    ) -> tuple[str, int, int]:
        """返回 (match_log_dir, scenario_index, deal_round_index)。"""
        from app.core.match_logging import begin_round_log, get_round_log_dir
        from app.services.test_group_service import TestGroupService, _normalize_group_settings

        gid = test_group_id.strip()
        if not gid:
            return "", 0, 0
        group = await TestGroupService(self.db).get_by_id(gid)
        if not group:
            return "", 0, 0
        cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
        scenario_index = int(cfg.get("scenario_round_index") or 0)
        deal_round_index = int(cfg.get("deal_round_index") or 0)
        log_dir = get_round_log_dir(gid, scenario_index, deal_round_index)
        if not log_dir:
            active = cfg.get("active_round_deal")
            if isinstance(active, dict):
                log_dir = str(active.get("match_log_dir") or "").strip()
        if not log_dir and create_if_missing:
            log_dir = begin_round_log(
                test_group_id=gid,
                scenario_id=scenario_id.strip(),
                scenario_index=scenario_index,
                deal_round_index=deal_round_index,
                scenario_title=scenario_title,
            )
        return log_dir, scenario_index, deal_round_index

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
        scenario: TestScenarioModel | None = None,
        full_play_sequence: list[dict[str, Any]] | None = None,
        deal_payload: dict[str, Any] | None = None,
    ) -> RobotRpcResponse[RobotSessionStartData]:
        device = await self._load_device(device_id)
        if scenario is None:
            scenario = await self._load_scenario(scenario_id)
        elif str(scenario.id) != str(scenario_id):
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

        match_log_dir = ""
        if test_group_id.strip():
            match_log_dir, _, _ = await self._match_log_context_for_group(
                test_group_id,
                scenario.id,
                scenario_title=scenario.title or "",
                create_if_missing=False,
            )
        else:
            from app.core.match_logging import begin_session_log_from_session_id

            match_log_dir = begin_session_log_from_session_id(gid)

        if full_play_sequence is not None:
            full_seq = list(full_play_sequence)
            deal_pl = dict(deal_payload) if isinstance(deal_payload, dict) else {}
        else:
            full_seq, deal_pl = await self._build_play_preview(scenario, test_group_id=test_group_id.strip())
        action_queue = build_action_queue_for_role(
            sj,
            robot_role_id,
            full_play_sequence=full_seq,
            app_match_setup=app_ms,
        )
        init_cmd = build_init_command_for_role(
            sj,
            scene_role_id=scene_role_id,
            robot_role_id=robot_role_id,
            app_match_setup=app_ms,
        )
        scene_role_id = init_cmd.scene_role_id or scene_role_id
        current_hand = _resolve_current_hand_at_start(
            payload=deal_pl,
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
            match_log_dir=match_log_dir,
            full_play_sequence=list(full_seq),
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

    async def record_setup_event(
        self,
        session_id: str,
        *,
        method: str,
        code: int = 0,
        message: str = "ok",
        robot_role_id: str = "",
        device_id: str = "",
        screenshot_url: str = "",
    ) -> RobotRpcResponse[RobotSessionStatusData]:
        """Worker 上报 enter_game_hall / into_room / ready_game 等进房 RPC 结果。"""
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)
        gid = state.test_group_id.strip()
        if gid:
            from app.services.test_group_service import SETUP_EVENT_ORDER

            await TestGroupPlayStore(self.db).upsert_setup_event(
                gid,
                method=method,
                actor=(robot_role_id or state.robot_role_id).strip(),
                device_id=(device_id or state.device_id).strip(),
                session_id=session_id,
                code=code,
                message=message,
                screenshot_url=screenshot_url,
                order_no=int(SETUP_EVENT_ORDER.get(str(method or "").strip(), 99)),
            )
        return RobotRpcResponse(data=state.to_status())

    async def _rebuild_init_command(self, state: RobotSessionState) -> InitCommandPayload | None:
        """按当前场景 + App match_setup 重新生成本角色初始化 JSON（主角/配角随场景切换）。"""
        try:
            scenario = await self._load_scenario(state.scenario_id)
        except ValueError:
            return state.init_command
        sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
        app = await AppIdService(self.db).get_by_id(scenario.app_id)
        app_ms = _as_match_setup_dict(app.match_setup if app else None)
        scene_role_id = _scene_role_id(sj, app_ms)
        return build_init_command_for_role(
            sj,
            scene_role_id=scene_role_id,
            robot_role_id=state.robot_role_id,
            app_match_setup=app_ms,
        )

    async def _refresh_session_role_binding(self, state: RobotSessionState) -> None:
        """场景切换后刷新 scene_role_id、init_command、action_queue 与手牌。"""
        try:
            scenario = await self._load_scenario(state.scenario_id)
        except ValueError:
            return
        sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
        app = await AppIdService(self.db).get_by_id(scenario.app_id)
        app_ms = _as_match_setup_dict(app.match_setup if app else None)
        scene_role_id = _scene_role_id(sj, app_ms)
        init_cmd = build_init_command_for_role(
            sj,
            scene_role_id=scene_role_id,
            robot_role_id=state.robot_role_id,
            app_match_setup=app_ms,
        )
        full_seq = list(state.full_play_sequence or [])
        if not full_seq and state.test_group_id.strip():
            full_seq, deal_pl = await self._build_play_preview(
                scenario,
                test_group_id=state.test_group_id.strip(),
            )
            if full_seq:
                state.full_play_sequence = full_seq
            current_hand = _resolve_current_hand_at_start(
                payload=deal_pl,
                robot_role_id=state.robot_role_id,
                init_command=init_cmd,
            )
            if current_hand:
                state.current_hand = current_hand
                state.initial_hand_count = len(current_hand)
        state.scene_role_id = init_cmd.scene_role_id or scene_role_id
        state.init_command = init_cmd
        state.action_queue = build_action_queue_for_role(
            sj,
            state.robot_role_id,
            full_play_sequence=full_seq or state.full_play_sequence,
            app_match_setup=app_ms,
        )
        state.action_index = 0
        state.pending_action_id = None
        state.execution_steps = []
        state.timeline_skipped_steps = {}
        state.last_error = ""
        state.touch()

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

        if action_type in ("EVENT_GAME_TURN_START", "EVENT_GAME_TABLE_CHANGED"):
            if _sync_current_hand_from_perception(state, extra):
                logger.info(
                    "robot session %s synced hand from perception (%d cards)",
                    session_id,
                    len(state.current_hand),
                )

        has_pending = state.action_index < len(state.action_queue)
        need_action = is_my_turn and has_pending and action_type in (
            "EVENT_GAME_TURN_START",
            "EVENT_GAME_TABLE_CHANGED",
            "",
        )

        queue_head_step = 0
        waiting_global_step = 0
        unplayable_step = 0
        missing_cards: list[str] = []
        fail_reason = ""

        if has_pending:
            head = state.action_queue[state.action_index]
            queue_head_step = int(head.get("step") or state.action_index + 1)

        if (
            has_pending
            and action_type == "EVENT_GAME_TURN_START"
            and is_my_turn
            and _actor_for_global_step(state.full_play_sequence, queue_head_step)
            == str(state.robot_role_id)
        ):
            passive_skipped = _sync_passive_skips_before_own_turn_start(state, queue_head_step)
            throw_skipped = _sync_stale_global_throws_before_own_turn_start(state, queue_head_step)
            stuck_skipped = _sync_stuck_global_steps_before_supporting_turn_start(state, queue_head_step)
            if passive_skipped or throw_skipped or stuck_skipped:
                logger.info(
                    "robot session %s TURN_START: auto-skipped %d passive + %d throw + %d stuck step(s) before %s",
                    session_id,
                    passive_skipped,
                    throw_skipped,
                    stuck_skipped,
                    queue_head_step,
                )

        if need_action and has_pending:
            head = state.action_queue[state.action_index]
            head_step = queue_head_step
            head_command = str(head.get("command") or "")
            head_cards = [str(c) for c in (head.get("cards") or [])]

            blocker = self._global_step_blocker_for_state(state, head_step)
            if blocker is not None:
                need_action = False
                waiting_global_step = blocker
                logger.info(
                    "robot session %s perception blocked: waiting global step %s before %s",
                    session_id,
                    blocker,
                    head_step,
                )
            elif head_command == "Btn_Throw" and head_cards:
                missing_cards = _missing_throw_cards(head_cards, state.current_hand)
                if missing_cards:
                    fail_reason = (
                        f"unplayable_throw_step_{head_step}: missing ranks {missing_cards}"
                    )
                    state.last_error = fail_reason
                    need_action = False
                    unplayable_step = head_step
                    logger.error(
                        "robot session %s perception unplayable throw step %s: missing %s",
                        session_id,
                        head_step,
                        missing_cards,
                    )

        if fail_reason:
            state.phase = "perception_wait"
            next_phase = "perception_wait"
        elif need_action:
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
                queue_head_step=queue_head_step,
                waiting_global_step=waiting_global_step,
                unplayable_step=unplayable_step,
                missing_cards=missing_cards,
                fail_reason=fail_reason,
            )
        )

    async def get_next_action(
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

        stale_skipped = await self._advance_past_stale_queue_heads(
            state,
            session_id,
            persist_progress=False,
        )
        if stale_skipped:
            logger.info(
                "robot session %s advanced past %d stale queue item(s) before next-action",
                session_id,
                stale_skipped,
            )

        if state.action_index >= len(state.action_queue):
            return RobotRpcResponse(code=ROBOT_ERR_NO_PENDING_ACTION, message="no_pending_action", data=None)

        action = state.action_queue[state.action_index]
        target_step = int(action.get("step") or state.action_index + 1)

        blocker = self._global_step_blocker_for_state(state, target_step)
        if blocker is not None:
            state.phase = "perception_wait"
            state.touch()
            logger.info(
                "robot session %s next-action blocked: waiting global step %s before %s",
                session_id,
                blocker,
                target_step,
            )
            return RobotRpcResponse(
                code=ROBOT_ERR_NO_PENDING_ACTION,
                message=f"waiting_global_step_{blocker}",
                data=None,
            )

        global_skipped = self._sync_global_timeline_skips(state, target_step)
        if global_skipped:
            logger.info(
                "robot session %s synced %d global skip(s) before next-action step %s",
                session_id,
                global_skipped,
                target_step,
            )

        if state.action_index >= len(state.action_queue):
            return RobotRpcResponse(code=ROBOT_ERR_NO_PENDING_ACTION, message="no_pending_action", data=None)

        action = state.action_queue[state.action_index]
        target_step = int(action.get("step") or state.action_index + 1)
        command = str(action.get("command") or "")
        action_cards = [str(c) for c in (action.get("cards") or [])]
        if command == "Btn_Throw" and action_cards:
            missing = _missing_throw_cards(action_cards, state.current_hand)
            if missing:
                fail_msg = f"unplayable_throw_step_{target_step}: missing ranks {missing}"
                state.last_error = fail_msg
                state.phase = "perception_wait"
                state.touch()
                logger.error(
                    "robot session %s next-action unplayable throw step %s: missing %s",
                    session_id,
                    target_step,
                    missing,
                )
                return RobotRpcResponse(
                    code=ROBOT_ERR_ACTION_FAILED,
                    message=fail_msg,
                    data=None,
                )

        action_id = f"act_{state.session_id}_step_{target_step}"
        state.pending_action_id = action_id
        state.current_step = target_step
        state.phase = "action_execute"
        action_cards = [str(c) for c in (action.get("cards") or [])]
        missing = _missing_throw_cards(action_cards, state.current_hand) if action_cards else []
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

    def _global_step_blocker_for_state(
        self,
        state: RobotSessionState,
        target_step: int,
    ) -> int | None:
        return _global_step_blocker(state, target_step)

    def _sync_global_timeline_skips(self, state: RobotSessionState, target_step: int) -> int:
        """
        将全局出牌序列中、目标步骤之前尚未落库的其他机器人步骤补记为跳过。

        含 Pass/NoAfford 与「Worker 已不再排队执该步」的他人 Throw；仍排队执该步的不跳过。
        """
        if target_step <= 0:
            return 0
        full_seq = state.full_play_sequence
        if not full_seq:
            return 0

        completed = _completed_global_steps(state)

        skipped = 0
        for step in sorted(full_seq, key=lambda x: int(x.get("step") or 0)):
            step_no = int(step.get("step") or 0)
            can_skip = _can_global_skip_pass_step(
                state,
                step,
                target_step=target_step,
                completed=completed,
            ) or _can_global_skip_stale_throw_step(
                state,
                step,
                target_step=target_step,
                completed=completed,
            )
            if not can_skip:
                continue
            if step_no in state.timeline_skipped_steps:
                continue
            state.timeline_skipped_steps[step_no] = _build_global_timeline_skipped_record(step)
            completed.add(step_no)
            skipped += 1
        return skipped

    async def _advance_past_stale_queue_heads(
        self,
        state: RobotSessionState,
        session_id: str,
        *,
        persist_progress: bool = True,
    ) -> int:
        """
        跳步后跳过队首已在 execution_steps 中落库的步骤。

        不可出的 Throw 不再静默跳过（由 perception / next-action 显式失败）。
        """
        completed = _completed_step_nos(state)
        skipped = 0

        while state.action_index < len(state.action_queue):
            action = state.action_queue[state.action_index]
            step_no = int(action.get("step") or 0)

            if step_no and step_no in completed:
                state.action_index += 1
                skipped += 1
                continue
            break

        if skipped and persist_progress and (state.test_group_id or "").strip():
            await self._persist_test_group_progress(state)
        return skipped

    async def _prepare_timeline_before_step(
        self,
        state: RobotSessionState,
        *,
        target_step: int,
        action_id: str,
        persist_progress: bool = True,
    ) -> int:
        """本机队列跳步 + 全局时间轴跳步，并在有变更时落库测试组进度。"""
        own_skipped = self._sync_skipped_actions_before_report(state, action_id)
        global_skipped = self._sync_global_timeline_skips(state, target_step)
        total = own_skipped + global_skipped
        if total > 0 and persist_progress and (state.test_group_id or "").strip():
            await self._persist_test_group_progress(state)
        return total

    def _sync_skipped_actions_before_report(
        self,
        state: RobotSessionState,
        action_id: str,
    ) -> int:
        """
        按步骤时间轴，将当前汇报步骤之前本机队列里尚未执行的步骤全部补记为跳过。

        例如队列 [step=1, step=4]，汇报 step=4 时会先补记 step=1 为 auto_skipped。
        """
        reported_step = _step_no_from_action_id(action_id) or int(state.current_step or 0)
        if not reported_step and state.action_index < len(state.action_queue):
            reported_step = int(state.action_queue[state.action_index].get("step") or 0)

        completed_step_nos = _completed_step_nos(state)
        skipped = 0
        while state.action_index < len(state.action_queue):
            action = state.action_queue[state.action_index]
            step_no = int(action.get("step") or 0)
            if reported_step and step_no >= reported_step:
                break
            if step_no in completed_step_nos:
                state.action_index += 1
                continue
            state.execution_steps.append(_build_skipped_step_record(action))
            if step_no:
                completed_step_nos.add(step_no)
            state.action_index += 1
            skipped += 1

        while len(state.execution_steps) < state.action_index:
            qi = len(state.execution_steps)
            if qi >= len(state.action_queue):
                break
            step_no = int(state.action_queue[qi].get("step") or 0)
            if step_no in completed_step_nos:
                state.execution_steps.append({"step": step_no, "compare_result": "already_recorded"})
                continue
            state.execution_steps.append(_build_skipped_step_record(state.action_queue[qi]))
            if step_no:
                completed_step_nos.add(step_no)
            skipped += 1

        return skipped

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
        action_failed = status != "success"
        error_msg = str(body.get("error") or "action failed") if action_failed else ""

        reported_step = _step_no_from_action_id(action_id) or int(state.current_step or 0)
        if not reported_step and state.action_index < len(state.action_queue):
            reported_step = int(state.action_queue[state.action_index].get("step") or 0)

        skipped = await self._prepare_timeline_before_step(
            state,
            target_step=reported_step,
            action_id=action_id,
            persist_progress=False,
        )
        if skipped:
            logger.info(
                "robot session %s skipped %d step(s) before reporting %s",
                session_id,
                skipped,
                action_id,
            )

        played_idx = state.action_index
        if played_idx >= len(state.action_queue):
            state.pending_action_id = None
            state.phase = "completed"
            state.touch()
            return RobotRpcResponse(
                code=ROBOT_ERR_NO_PENDING_ACTION,
                message="no_pending_action",
                data=RobotActionResultData(action_id=action_id, recorded=False, session_phase="completed"),
            )

        action_meta = state.action_queue[played_idx]
        record_step = int(action_meta.get("step") or state.current_step or played_idx + 1)
        state.current_step = record_step

        compare_result = str(body.get("compare_result") or ("fail" if action_failed else "pass"))
        exec_step = ExecutionStepRecord(
            step=record_step,
            before=json.dumps(body.get("before_snapshot") or {}, ensure_ascii=False),
            after=json.dumps(body.get("after_snapshot") or {}, ensure_ascii=False),
            compare_result=compare_result,
        )
        step_record = exec_step.model_dump()
        if action_failed:
            step_record["error"] = error_msg
        if isinstance(body.get("robot_raw"), dict):
            step_record["robot_raw"] = body["robot_raw"]
        fallback_cards = list(action_meta.get("cards") or [])
        played_cards = _cards_for_action_result(body, fallback_cards)
        matched_library_items: list[dict[str, Any]] = []
        if (
            not action_failed
            and played_cards
            and str(action_meta.get("command") or "") == "Btn_Throw"
        ):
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
                played_items = [
                    {"card_type": m["type"], "item_id": m["item_id"]}
                    for m in matched_library_items
                ]
                _schedule_background_task(
                    _mark_played_background(state.app_id, played_items, state.scenario_id)
                )

        state.execution_steps.append(step_record)
        state.action_index += 1
        state.pending_action_id = None
        state.last_error = error_msg if action_failed else ""

        if state.action_index >= len(state.action_queue):
            state.phase = "completed"
        else:
            state.phase = "perception_wait"

        if action_failed:
            logger.warning(
                "robot session %s action %s failed (recorded, session continues): %s",
                session_id,
                action_id,
                error_msg,
            )

        _schedule_background_task(_persist_step_progress_background(state, state.action_index - 1))
        state.touch()
        return RobotRpcResponse(
            message=error_msg if action_failed else "ok",
            data=RobotActionResultData(
                action_id=action_id,
                recorded=True,
                session_phase=state.phase,  # type: ignore[arg-type]
                execution_step=exec_step,
                current_hand=sort_card_enums(list(state.current_hand)),
                played_cards=played_cards if not action_failed else [],
                matched_library_items=matched_library_items,
            )
        )

    def _build_timeline_row_from_execution(
        self,
        state: RobotSessionState,
        action: dict[str, Any],
        exec_rec: dict[str, Any],
    ) -> dict[str, Any]:
        """将本机单步 execution 转为全局 timeline 行（写入 runtime 表）。"""
        step_no = int(action.get("step") or 0)
        before_snap = self._parse_snapshot_field(exec_rec.get("before"))
        after_snap = self._parse_snapshot_field(exec_rec.get("after"))
        robot_raw = exec_rec.get("robot_raw") if isinstance(exec_rec.get("robot_raw"), dict) else {}
        return {
            "step": step_no,
            "actor": str(state.robot_role_id),
            "command": str(action.get("command") or ""),
            "action": str(action.get("command") or ""),
            "cards": [str(c) for c in (action.get("cards") or [])],
            "card_type": str(action.get("card_type") or ""),
            "minor_size": action.get("minor_size"),
            "source": str(action.get("source") or ""),
            "purpose": str(action.get("purpose") or action.get("note") or ""),
            "status": "skipped" if exec_rec.get("auto_skipped") else "done",
            "compare_result": str(exec_rec.get("compare_result") or ""),
            "auto_skipped": bool(exec_rec.get("auto_skipped")),
            "auto_reason": str(exec_rec.get("auto_reason") or ""),
            "device_id": state.device_id,
            "before_snapshot": before_snap,
            "after_snapshot": after_snap,
            "before_screenshot_url": self._screenshot_url_from_snapshot(before_snap),
            "after_screenshot_url": self._screenshot_url_from_snapshot(after_snap),
            "result": robot_raw,
        }

    async def _persist_step_progress(self, state: RobotSessionState, completed_index: int) -> None:
        """单步出牌后增量写入 runtime 表（避免全量快照 + settings JSON）。"""
        gid = (state.test_group_id or "").strip()
        if not gid or completed_index < 0 or completed_index >= len(state.action_queue):
            return
        tg_svc = TestGroupService(self.db)
        group = await tg_svc.get_by_id(gid)
        if not group or (group.status or "") != "running":
            return

        action = state.action_queue[completed_index]
        exec_rec = (
            state.execution_steps[completed_index]
            if completed_index < len(state.execution_steps)
            else {}
        )
        if not exec_rec:
            return

        store = TestGroupPlayStore(self.db)
        cfg = group.settings if isinstance(group.settings, dict) else {}
        active = cfg.get("active_round_deal") if isinstance(cfg.get("active_round_deal"), dict) else {}
        await store.ensure_round_runtime(
            gid,
            scenario_index=int(cfg.get("scenario_round_index") or active.get("scenario_index") or 0),
            deal_round_index=int(cfg.get("deal_round_index") or active.get("deal_round_index") or 0),
            scenario_id=str(state.scenario_id or active.get("scenario_id") or ""),
        )
        timeline_row = self._build_timeline_row_from_execution(state, action, exec_rec)
        await store.upsert_timeline_step(gid, timeline_row)
        await store.upsert_session_execution_step(
            session_id=state.session_id,
            test_group_id=gid,
            step_no=int(timeline_row.get("step") or 0),
            action_id=str(state.pending_action_id or ""),
            robot_role_id=str(state.robot_role_id),
            payload=dict(exec_rec),
        )
        full_seq = list(state.full_play_sequence or active.get("full_play_sequence") or [])
        in_progress: int | None = None
        if state.pending_action_id and state.action_index < len(state.action_queue):
            in_progress = int(state.action_queue[state.action_index].get("step") or 0) or None
        snap = await store.build_runtime_step_results(
            gid,
            full_seq,
            in_progress_step=in_progress,
        )
        await store.update_current_step(gid, int(snap.get("current_step") or 0))

    async def _persist_test_group_progress(self, state: RobotSessionState) -> None:
        """跳步/批量同步：将内存快照增量写入 runtime 表。"""
        gid = (state.test_group_id or "").strip()
        if not gid:
            return
        tg_svc = TestGroupService(self.db)
        group = await tg_svc.get_by_id(gid)
        if not group or (group.status or "") != "running":
            return
        cfg = group.settings if isinstance(group.settings, dict) else {}
        active = cfg.get("active_round_deal")
        if not isinstance(active, dict):
            return
        full_seq = list(state.full_play_sequence or active.get("full_play_sequence") or [])
        if not full_seq:
            return
        snap = self.build_play_snapshot(gid, full_seq)
        store = TestGroupPlayStore(self.db)
        await store.ensure_round_runtime(
            gid,
            scenario_index=int(cfg.get("scenario_round_index") or active.get("scenario_index") or 0),
            deal_round_index=int(cfg.get("deal_round_index") or active.get("deal_round_index") or 0),
            scenario_id=str(state.scenario_id or active.get("scenario_id") or ""),
        )
        await store.sync_timeline_from_snapshot(gid, snap)

    def list_pending_for_device(self, device_id: str) -> list[RobotSessionState]:
        return [
            s
            for s in _SESSIONS.values()
            if s.device_id == device_id and s.phase not in ("completed", "failed")
        ]

    async def _ensure_peer_next_round_sessions(
        self,
        *,
        group_id: str,
        protagonist_device_id: str,
        completed_scenario_id: str,
        next_scenario_id: str,
        next_scenario: TestScenarioModel | None,
        cached_full_seq: list[dict[str, Any]] | None,
        cached_deal_payload: dict[str, Any] | None,
    ) -> None:
        """主角续局成功后，为测试组内其余成员创建 init_command 续局会话。"""
        tg_svc = TestGroupService(self.db)
        group = await tg_svc.get_by_id(group_id)
        if not group:
            return
        for member in sorted(list(group.members or []), key=lambda m: int(m.role_id or 0)):
            device_id = str(member.device_id or "").strip()
            role_id = str(member.role_id)
            if not device_id or device_id == protagonist_device_id.strip():
                continue
            existing = [
                s
                for s in self.list_pending_for_device(device_id)
                if s.phase == "init_command" and str(s.scenario_id) == str(next_scenario_id)
            ]
            if existing:
                continue
            peer_state: RobotSessionState | None = None
            for s in _SESSIONS.values():
                if (
                    s.device_id == device_id
                    and s.test_group_id == group_id
                    and str(s.scenario_id) == str(completed_scenario_id)
                ):
                    peer_state = s
                    break
            if not peer_state:
                continue
            start_resp = await self.start_session(
                device_id=device_id,
                scenario_id=next_scenario_id,
                robot_role_id=role_id,
                game_device_id=peer_state.game_device_id,
                mock_mode=peer_state.mock_mode,
                skip_connection_check=True,
                test_group_id=group_id,
                scenario=next_scenario,
                full_play_sequence=cached_full_seq,
                deal_payload=cached_deal_payload,
            )
            if start_resp.code != 0 or not start_resp.data:
                logger.warning(
                    "next-round peer session failed group=%s device=%s role=%s: %s",
                    group_id,
                    device_id,
                    role_id,
                    start_resp.message,
                )
                continue
            new_state = self.require_session(start_resp.data.session_id)
            if new_state:
                await self._refresh_session_role_binding(new_state)
                new_state.phase = "init_command"
                new_state.touch()

    async def prepare_next_round(
        self,
        session_id: str,
        *,
        device_id: str = "",
        trigger_make_deal: bool = True,
    ) -> RobotRpcResponse[RobotNextRoundData]:
        """一局结束后：主角推进测试组、造牌；配角等待造牌完成后统一创建续局会话。"""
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
        is_protagonist = _is_session_protagonist(state)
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

        archive_snapshot: dict[str, Any] | None = None
        make_deal_brief = RobotMockMakeDealBrief()
        next_scenario: TestScenarioModel | None = None
        next_scenario_id = ""
        scenario_title = ""

        async def _sync_archive_if_needed() -> None:
            if archive_snapshot:
                await tg_svc.archive_completed_round_snapshot(**archive_snapshot)

        def _build_archive_snapshot(cur_group) -> dict[str, Any]:
            cfg = _normalize_group_settings(cur_group.settings if isinstance(cur_group.settings, dict) else {})
            active_deal = (
                (cur_group.settings or {}).get("active_round_deal")
                if isinstance(cur_group.settings, dict)
                else None
            )
            full_seq = list((active_deal or {}).get("full_play_sequence") or [])
            if not full_seq:
                full_seq = list(state.full_play_sequence or [])
            return {
                "group_id": cur_group.id,
                "scenario_id": completed_scenario_id,
                "scenario_index": int(cfg.get("scenario_round_index") or 0),
                "deal_round_index": int(cfg.get("deal_round_index") or 0),
                "active_deal": dict(active_deal) if isinstance(active_deal, dict) else {},
                "full_seq": full_seq,
                "step_results": None,
                "current_step": 0,
                "status": "failed" if state.phase == "failed" else "completed",
            }

        if is_protagonist:
            async with _get_next_round_lock(group.id):
                group = await tg_svc.get_by_id(group.id) or group
                cfg = _normalize_group_settings(group.settings if isinstance(group.settings, dict) else {})
                round_already_advanced = (
                    str(cfg.get("last_completed_scenario_id") or "").strip() == completed_scenario_id.strip()
                )
                if not round_already_advanced:
                    logger.info(
                        "robot session %s next-round: protagonist advancing test group %s after scenario %s",
                        session_id,
                        group.id,
                        completed_scenario_id,
                    )
                    archive_snapshot = _build_archive_snapshot(group)
                    group = await tg_svc.get_by_id(group.id) or group
                    next_info = await tg_svc.resolve_next_scenario(group, completed_scenario_id)
                else:
                    logger.info(
                        "robot session %s next-round: protagonist reusing advanced test group %s",
                        session_id,
                        group.id,
                    )
                    group = await tg_svc.get_by_id(group.id) or group
                    next_info = tg_svc.peek_active_scenario(group)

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

                if trigger_make_deal and not tg_svc.active_round_deal_matches(group, next_scenario_id):
                    try:
                        next_scenario = await self._load_scenario(next_scenario_id)
                        room_cfg = group.settings if isinstance(group.settings, dict) else {}
                        make_deal_brief = await self.trigger_make_deal_for_scenario(
                            next_scenario,
                            room_id=room_cfg.get("room_id"),
                            razz_value=room_cfg.get("razz_value"),
                            banker=room_cfg.get("banker"),
                            test_group_id=group.id,
                        )
                        if not make_deal_brief.success:
                            await _sync_archive_if_needed()
                            return RobotRpcResponse(
                                code=ROBOT_ERR_NEXT_ROUND,
                                message=make_deal_brief.message or "make deal failed for next scenario",
                                data=None,
                            )
                    except Exception as exc:
                        await _sync_archive_if_needed()
                        return RobotRpcResponse(
                            code=ROBOT_ERR_NEXT_ROUND,
                            message=str(exc),
                            data=None,
                        )
                elif trigger_make_deal:
                    make_deal_brief = RobotMockMakeDealBrief(success=True, message="reused active round deal")
        else:
            logger.info(
                "robot session %s next-round: supporting role %s skipped (protagonist handles deal)",
                session_id,
                state.robot_role_id,
            )
            pending_next = [
                s
                for s in self.list_pending_for_device(resolved_device_id)
                if s.phase == "init_command" and s.test_group_id == group.id
            ]
            if pending_next:
                ps = pending_next[0]
                return RobotRpcResponse(
                    data=RobotNextRoundData(
                        has_next=True,
                        previous_session_id=session_id,
                        next_session_id=ps.session_id,
                        next_scenario_id=ps.scenario_id,
                        completed_scenario_id=completed_scenario_id,
                        test_group_id=group.id,
                        make_deal=RobotMockMakeDealBrief(
                            success=True,
                            message="reused session created by protagonist",
                        ),
                    )
                )
            return RobotRpcResponse(
                data=RobotNextRoundData(
                    has_next=False,
                    previous_session_id=session_id,
                    completed_scenario_id=completed_scenario_id,
                    test_group_id=group.id,
                )
            )

        group = await tg_svc.get_by_id(group.id) or group
        cached_full_seq: list[dict[str, Any]] | None = None
        cached_deal_payload: dict[str, Any] | None = None
        active_round = (
            (group.settings or {}).get("active_round_deal")
            if isinstance(group.settings, dict)
            else None
        )
        if isinstance(active_round, dict) and str(active_round.get("scenario_id") or "") == str(next_scenario_id):
            cached_full_seq = list(active_round.get("full_play_sequence") or [])
            deal_raw = active_round.get("make_deal_payload")
            if isinstance(deal_raw, dict) and deal_raw:
                cached_deal_payload = deal_raw

        start_resp = await self.start_session(
            device_id=resolved_device_id,
            scenario_id=next_scenario_id,
            robot_role_id=state.robot_role_id,
            game_device_id=state.game_device_id,
            mock_mode=state.mock_mode,
            skip_connection_check=True,
            test_group_id=group.id,
            scenario=next_scenario,
            full_play_sequence=cached_full_seq,
            deal_payload=cached_deal_payload,
        )
        if start_resp.code != 0 or not start_resp.data:
            await _sync_archive_if_needed()
            return RobotRpcResponse(
                code=start_resp.code or ROBOT_ERR_NEXT_ROUND,
                message=start_resp.message or "start next session failed",
                data=None,
            )

        if archive_snapshot:
            asyncio.create_task(_archive_completed_round_background(archive_snapshot))

        new_state = self.require_session(start_resp.data.session_id)
        if new_state:
            await self._refresh_session_role_binding(new_state)
            new_state.phase = "init_command"
            new_state.touch()

        await self._ensure_peer_next_round_sessions(
            group_id=group.id,
            protagonist_device_id=resolved_device_id,
            completed_scenario_id=completed_scenario_id,
            next_scenario_id=next_scenario_id,
            next_scenario=next_scenario,
            cached_full_seq=cached_full_seq,
            cached_deal_payload=cached_deal_payload,
        )

        self._open_next_round_gate(
            group.id,
            state.role_count,
            completed_scenario_id=completed_scenario_id,
        )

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

    def _pick_ready_game_session(
        self,
        device_id: str,
        *,
        session_id: str = "",
    ) -> RobotSessionState | None:
        items = [s for s in self.list_pending_for_device(device_id) if s.phase == "init_command"]
        if not items:
            return None
        want_sid = session_id.strip()
        if want_sid:
            matched = [s for s in items if s.session_id == want_sid]
            if matched:
                return matched[0]
        items.sort(key=lambda s: s.updated_at or "", reverse=True)
        return items[0]

    async def get_ready_game_for_device(
        self,
        device_id: str,
        *,
        include_room_id: bool = False,
        session_id: str = "",
    ) -> RobotRpcResponse[RobotReadyGameData]:
        """Worker 阶段 2：按 device_id 获取 ready_game 所需初始化命令 dict。"""
        state = self._pick_ready_game_session(device_id.strip(), session_id=session_id)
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
        try:
            scenario = await self._load_scenario(state.scenario_id)
            sj = scenario.scenario_json if isinstance(scenario.scenario_json, dict) else {}
            app = await AppIdService(self.db).get_by_id(scenario.app_id)
            app_ms = _as_match_setup_dict(app.match_setup if app else None)
            state.action_queue = build_action_queue_for_role(
                sj,
                state.robot_role_id,
                full_play_sequence=state.full_play_sequence,
                app_match_setup=app_ms,
            )
            state.action_index = 0
            state.pending_action_id = None
        except ValueError:
            pass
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

    def _pick_next_round_gate_session(
        self,
        device_id: str,
        session_id: str = "",
    ) -> RobotSessionState | None:
        sid = session_id.strip()
        if sid:
            state = self.require_session(sid)
            if state and state.device_id == device_id.strip():
                return state
        items = [
            s
            for s in _SESSIONS.values()
            if s.device_id == device_id.strip() and s.phase in ("completed", "failed")
        ]
        if not items:
            return None
        items.sort(key=lambda s: s.updated_at or "", reverse=True)
        return items[0]

    def _ensure_next_round_gate(self, state: RobotSessionState) -> NextRoundGateState | None:
        gid = (state.test_group_id or "").strip()
        if not gid:
            return None
        key = _next_round_gate_key(gid)
        gate = _NEXT_ROUND_GATES.get(key)
        rc = max(1, int(state.role_count or 1))
        completed_sid = str(state.scenario_id or "").strip()
        if (
            gate is None
            or gate.transition_from_scenario_id != completed_sid
            or gate.current_turn >= gate.role_count
        ):
            gate = NextRoundGateState(
                gate_key=key,
                role_count=rc,
                current_turn=0,
                deal_ready=False,
                transition_from_scenario_id=completed_sid,
            )
            _NEXT_ROUND_GATES[key] = gate
            logger.info(
                "next round gate armed: %s role_count=%s from_scenario=%s",
                key,
                rc,
                completed_sid,
            )
        return gate

    @staticmethod
    def _open_next_round_gate(
        test_group_id: str,
        role_count: int,
        *,
        completed_scenario_id: str = "",
    ) -> None:
        """主角造牌/续局 session 就绪后，开放 0 号角色进入下一局。"""
        gid = test_group_id.strip()
        if not gid:
            return
        key = _next_round_gate_key(gid)
        rc = max(1, int(role_count or 1))
        completed_sid = str(completed_scenario_id or "").strip()
        gate = _NEXT_ROUND_GATES.get(key)
        if gate is None:
            gate = NextRoundGateState(
                gate_key=key,
                role_count=rc,
                current_turn=0,
                deal_ready=False,
                transition_from_scenario_id=completed_sid,
            )
            _NEXT_ROUND_GATES[key] = gate
        gate.role_count = rc
        gate.deal_ready = True
        gate.current_turn = 0
        if completed_sid:
            gate.transition_from_scenario_id = completed_sid
        logger.info(
            "next round gate open: %s role_count=%s from_scenario=%s",
            key,
            rc,
            completed_sid,
        )

    @staticmethod
    def clear_next_round_gate_for_group(test_group_id: str) -> None:
        gid = test_group_id.strip()
        if not gid:
            return
        _NEXT_ROUND_GATES.pop(_next_round_gate_key(gid), None)

    def query_next_round_turn(
        self,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
    ) -> RobotRpcResponse[RobotNextRoundTurnQueryData]:
        """Worker 轮询：当前角色是否可执行 start_next_round 进入下一局。"""
        state = self._pick_next_round_gate_session(device_id.strip(), session_id)
        if not state:
            return RobotRpcResponse(
                code=ROBOT_ERR_SESSION_NOT_FOUND,
                message="no completed session for next-round gate",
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

        gate = self._ensure_next_round_gate(state)
        if gate is None:
            return RobotRpcResponse(
                data=RobotNextRoundTurnQueryData(
                    can_proceed=True,
                    current_turn_role=role_int,
                    robot_role_id=str(role_int),
                    role_count=1,
                    gate_id="",
                    deal_ready=True,
                    message="solo session, no gate",
                )
            )

        can_proceed = gate.deal_ready and role_int == gate.current_turn
        waiting = max(0, role_int - gate.current_turn) if role_int > gate.current_turn else 0
        if not gate.deal_ready:
            msg = "等待主角造牌与续局 session 就绪"
        elif can_proceed:
            msg = "可以进入下一局"
        else:
            msg = f"等待角色 {gate.current_turn} 先进入下一局"
        return RobotRpcResponse(
            data=RobotNextRoundTurnQueryData(
                can_proceed=can_proceed,
                current_turn_role=gate.current_turn,
                robot_role_id=str(role_int),
                role_count=gate.role_count,
                gate_id=gate.gate_key,
                deal_ready=gate.deal_ready,
                message=msg,
                waiting_ahead=waiting,
            )
        )

    def mark_next_round_turn_done(
        self,
        device_id: str,
        robot_role_id: str,
        session_id: str = "",
    ) -> RobotRpcResponse[RobotNextRoundTurnMarkData]:
        """Worker start_next_round 成功后上报，放行下一顺位角色。"""
        state: RobotSessionState | None = None
        sid = session_id.strip()
        if sid:
            state = self.require_session(sid)
        if not state:
            state = self._pick_next_round_gate_session(device_id.strip())
        if not state:
            return RobotRpcResponse(
                code=ROBOT_ERR_SESSION_NOT_FOUND,
                message="no session for next-round gate mark",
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

        gate = self._ensure_next_round_gate(state)
        if gate is None:
            return RobotRpcResponse(
                data=RobotNextRoundTurnMarkData(
                    marked=True,
                    next_turn_role=-1,
                    role_count=1,
                    message="solo session, no gate",
                )
            )

        if role_int < gate.current_turn:
            return RobotRpcResponse(
                data=RobotNextRoundTurnMarkData(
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
            "next round gate mark: %s role=%s next_turn=%s",
            gate.gate_key,
            role_int,
            next_turn,
        )
        return RobotRpcResponse(
            data=RobotNextRoundTurnMarkData(
                marked=True,
                next_turn_role=next_turn,
                role_count=gate.role_count,
                message="ok" if next_turn >= 0 else "all roles entered next round",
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
        match_log_dir = ""
        scenario_index = 0
        deal_round_index = 0
        gid = test_group_id.strip()
        if gid:
            match_log_dir, scenario_index, deal_round_index = await self._match_log_context_for_group(
                gid,
                scenario.id,
                scenario_title=scenario.title or "",
                create_if_missing=True,
            )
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
        remote = await post_make_deal_start(
            payload,
            context={
                "source": "robot_session.trigger_make_deal",
                "test_scenario_id": scenario.id,
                "scenario_title": scenario.title or "",
                "test_group_id": gid or None,
                "scenario_index": scenario_index if gid else None,
                "deal_round_index": deal_round_index if gid else None,
                "match_log_dir": match_log_dir or None,
                "app_id": scenario.app_id,
                "razz_value": razz_value if razz_value is not None else settings.make_deal_razz_value,
                "banker": banker if banker is not None else settings.make_deal_banker,
                "room_id": room_id if room_id is not None else settings.make_deal_room_id,
                "role_count": role_count,
            },
        )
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

    async def _mock_try_antihost_play(
        self,
        session_id: str,
        state: RobotSessionState,
        perc_data: RobotPerceptionData | None,
    ) -> RobotRpcResponse[RobotMockTickData] | None:
        """mock tick：need_action=false 但本机仍有手牌时，随机出牌模拟防托管。"""
        if not perc_data or not perc_data.is_current_turn_role:
            return None
        if str(perc_data.fail_reason or "").strip():
            return None
        if state.phase == "completed" or state.action_index >= len(state.action_queue):
            return None
        if not state.current_hand:
            return None

        head = state.action_queue[state.action_index]
        step = int(head.get("step") or state.action_index + 1)
        action_id = f"act_{session_id}_step_{step}"
        card = random.choice(list(state.current_hand))
        result = await self.report_action_result(
            session_id,
            action_id,
            {
                "robot_role_id": state.robot_role_id,
                "status": "success",
                "before_snapshot": {"hands": {}},
                "after_snapshot": {"hands": {}},
                "robot_raw": {
                    "code": 0,
                    "message": "ok",
                    "data": {
                        "executed_command": "Btn_Throw",
                        "actual_cards": [card],
                        "antihost_from_perception": True,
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
                action="antihost_fallback",
                detail={
                    "perception": perc_data.model_dump(),
                    "card": card,
                    "result": result.data.model_dump() if result.data else {},
                },
                completed=completed,
            )
        )

    async def mock_execute_one(self, session_id: str) -> RobotRpcResponse[RobotMockTickData]:
        state = self.require_session(session_id)
        if not state:
            return RobotRpcResponse(code=ROBOT_ERR_SESSION_NOT_FOUND, message="session not found", data=None)

        perc = self.mock_perception_turn(session_id)
        if perc.code != 0 or not perc.data or not perc.data.need_action:
            antihost_resp = await self._mock_try_antihost_play(session_id, state, perc.data)
            if antihost_resp is not None:
                return antihost_resp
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

        nxt = await self.get_next_action(session_id, robot_role_id=state.robot_role_id)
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
        RobotSessionService.clear_next_round_gate_for_group(gid)
        return len(removed)

    @staticmethod
    def clear_all_sessions() -> int:
        count = len(_SESSIONS)
        _SESSIONS.clear()
        return count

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
    def get_in_progress_step(test_group_id: str) -> int | None:
        """返回测试组当前正在执行的 timeline 步号（内存会话，轻量查询）。"""
        gid = test_group_id.strip()
        if not gid:
            return None
        for state in _SESSIONS.values():
            if state.test_group_id != gid:
                continue
            if state.pending_action_id and state.action_index < len(state.action_queue):
                step_no = int(state.action_queue[state.action_index].get("step") or 0)
                return step_no or None
        return None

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
            for step_no, skip_rec in state.timeline_skipped_steps.items():
                if step_no in completed:
                    continue
                before_snap = RobotSessionService._parse_snapshot_field(skip_rec.get("before"))
                completed[step_no] = {
                    "step": step_no,
                    "actor": str(skip_rec.get("actor") or ""),
                    "command": str(skip_rec.get("command") or ""),
                    "cards": [str(c) for c in (skip_rec.get("cards") or [])],
                    "card_type": str(skip_rec.get("card_type") or ""),
                    "minor_size": skip_rec.get("minor_size"),
                    "compare_result": str(skip_rec.get("compare_result") or ""),
                    "status": "skipped",
                    "auto_skipped": True,
                    "auto_reason": str(skip_rec.get("auto_reason") or ""),
                    "device_id": state.device_id,
                    "before_snapshot": before_snap,
                    "after_snapshot": {},
                    "before_screenshot_url": "",
                    "after_screenshot_url": "",
                    "result": {},
                }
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
                    "status": "skipped" if exec_rec.get("auto_skipped") else "done",
                    "auto_skipped": bool(exec_rec.get("auto_skipped")),
                    "auto_reason": str(exec_rec.get("auto_reason") or ""),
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
                status = str(rec.get("status") or "done")
                compare = str(rec.get("compare_result") or "")
                result_cards = list(rec.get("cards") or cards)
                before_snap = rec.get("before_snapshot") if isinstance(rec.get("before_snapshot"), dict) else {}
                after_snap = rec.get("after_snapshot") if isinstance(rec.get("after_snapshot"), dict) else {}
                before_url = str(rec.get("before_screenshot_url") or "")
                after_url = str(rec.get("after_screenshot_url") or "")
                result_payload = rec.get("result") if isinstance(rec.get("result"), dict) else {}
                device_id = str(rec.get("device_id") or "")
                auto_skipped = bool(rec.get("auto_skipped"))
                auto_reason = str(rec.get("auto_reason") or "")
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
                auto_skipped = False
                auto_reason = ""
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
                auto_skipped = False
                auto_reason = ""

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
                    "auto_skipped": auto_skipped,
                    "auto_reason": auto_reason,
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
