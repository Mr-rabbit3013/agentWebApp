"""场景 JSON 规范化：主角=先领出者、地主/底牌、片段结束牌权等。"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from app.business.scenario_play_script import resolve_lead_actor_after_play_sequence

SNIPPET_CLOSURE_TYPES = (
    "hold_after_beat",
    "cannot_beat",
    "pass_after_beat",
    "pass_chain",
    "new_round_lead",
)

_NEGATIVE_INTENT_KEYWORDS = (
    "失败",
    "错误",
    "非法",
    "无效",
    "不能出",
    "无法出",
    "拒绝",
    "blocked",
    "failure",
    "invalid",
)


def first_throw_actor(play_sequence: list[dict[str, Any]]) -> str | None:
    """play_sequence 中第一个成功出牌（Btn_Throw 且 cards 非空）的 actor。"""
    for step in play_sequence:
        if not isinstance(step, dict):
            continue
        cards = step.get("cards") or []
        if step.get("action") == "Btn_Throw" and isinstance(cards, list) and cards:
            actor = str(step.get("actor", ""))
            if actor.isdigit():
                return actor
    return None


def last_throw_actor(play_sequence: list[dict[str, Any]]) -> str | None:
    last: str | None = None
    for step in play_sequence:
        if not isinstance(step, dict):
            continue
        cards = step.get("cards") or []
        if step.get("action") == "Btn_Throw" and isinstance(cards, list) and cards:
            actor = str(step.get("actor", ""))
            if actor.isdigit():
                last = actor
    return last


def infer_test_intent(test_case: dict[str, Any] | None) -> str:
    """根据用例期望/说明推断正向或反向（错误出牌）测试意图。"""
    if not test_case:
        return "positive"
    blob = " ".join(
        str(test_case.get(k) or "")
        for k in ("expected", "prompt", "title", "direction", "category")
    ).lower()
    if any(kw in blob for kw in _NEGATIVE_INTENT_KEYWORDS):
        return "negative"
    if re.search(r"反向|错误出牌|不应|不该", blob):
        return "negative"
    return "positive"


def resolve_snippet_end(
    play_sequence: list[dict[str, Any]],
    *,
    protagonist_id: str,
    role_count: int = 3,
) -> dict[str, Any]:
    """
    片段结束时的牌权状态。

    - lead_actor：最后一步结束后谁持牌权（下一轮领出）
    - closure_type：结束形态（压牌持权 / 要不起 / Pass 链等）
    - protagonist_blocked_at_end：主角末步是否为要不起或 Pass 且未能夺回牌权
    """
    seq = [s for s in play_sequence if isinstance(s, dict)]
    lead_actor = resolve_lead_actor_after_play_sequence(seq, role_count=role_count)
    throw_actor = last_throw_actor(seq) or ""
    last_step = seq[-1] if seq else {}
    last_action = str(last_step.get("action") or "")
    last_actor = str(last_step.get("actor") or "")

    closure_type = "hold_after_beat"
    if last_action == "Btn_NoAfford":
        closure_type = "cannot_beat"
    elif last_action == "Btn_Pass":
        closure_type = "pass_after_beat" if lead_actor == throw_actor else "pass_chain"
    elif last_action == "Btn_Throw" and last_actor == lead_actor:
        closure_type = "hold_after_beat"

    # 新轮领出：末步为 Throw 且领出者与上一轮最后压制者不同，且中间有 Pass 清空
    if last_action == "Btn_Throw" and throw_actor and lead_actor == last_actor:
        pass_since_throw = False
        seen_throw = False
        for step in reversed(seq):
            act = str(step.get("action") or "")
            actor = str(step.get("actor") or "")
            if act == "Btn_Throw" and step.get("cards"):
                if seen_throw and actor != throw_actor:
                    if pass_since_throw:
                        closure_type = "new_round_lead"
                    break
                seen_throw = True
                pass_since_throw = False
            elif act == "Btn_Pass" and seen_throw:
                pass_since_throw = True

    protagonist = str(protagonist_id)
    protagonist_blocked = (
        last_actor == protagonist
        and last_action in ("Btn_NoAfford", "Btn_Pass")
        and lead_actor != protagonist
    )

    if protagonist_blocked:
        note = (
            f"{protagonist}号主角末步"
            f"{'要不起' if last_action == 'Btn_NoAfford' else '不出'}，"
            f"片段结束牌权在{lead_actor}号"
        )
    elif closure_type == "cannot_beat":
        note = f"{last_actor}号要不起，片段结束牌权在{lead_actor}号"
    elif closure_type == "new_round_lead":
        note = f"{lead_actor}号新轮领出结束片段"
    else:
        note = f"片段结束牌权在{lead_actor}号"

    return {
        "lead_actor": lead_actor,
        "last_throw_actor": throw_actor,
        "closure_type": closure_type,
        "protagonist_blocked_at_end": protagonist_blocked,
        "note": note,
    }


def _normalize_play_step(step: dict[str, Any], *, default_step: int) -> dict[str, Any]:
    row = copy.deepcopy(step)
    row.setdefault("step", default_step)
    actor = str(row.get("actor") or row.get("role") or "").strip()
    if actor.isdigit():
        row["actor"] = actor
    action = str(row.get("action") or row.get("command") or "").strip()
    if action:
        row["action"] = action
    return row


def coerce_play_sequence(raw: Any) -> list[dict[str, Any]]:
    """将 play_sequence 规范为步骤 dict 列表，避免非数组类型被清空。"""
    if isinstance(raw, str):
        text = raw.strip()
        if text:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                raw = parsed
            elif isinstance(parsed, dict):
                raw = parsed

    if isinstance(raw, dict):
        if isinstance(raw.get("steps"), list):
            raw = raw["steps"]
        else:
            ordered: list[dict[str, Any]] = []
            for key in sorted(raw.keys(), key=lambda k: int(k) if str(k).isdigit() else 0):
                val = raw[key]
                if isinstance(val, dict):
                    ordered.append(val)
            if ordered:
                raw = ordered
            else:
                return []

    if not isinstance(raw, list):
        return []

    out: list[dict[str, Any]] = []
    for i, step in enumerate(raw):
        if isinstance(step, dict):
            out.append(_normalize_play_step(step, default_step=i + 1))
    return out


def play_sequence_actors(play_sequence: list[dict[str, Any]]) -> set[str]:
    return {
        str(step.get("actor"))
        for step in play_sequence
        if isinstance(step, dict) and str(step.get("actor") or "") in ("0", "1", "2")
    }


def expected_rotation_actor(step_index: int, start_actor: int, role_count: int) -> str:
    """step_index 为 0-based；首步 start_actor 后按牌桌轮转。"""
    return str((int(start_actor) + int(step_index)) % max(2, min(9, int(role_count))))


def validate_play_sequence_rotation(
    play_sequence: list[dict[str, Any]],
    *,
    role_count: int = 3,
    min_steps: int = 6,
) -> list[str]:
    """
    校验 AI 场景 play_sequence 是否按机器人编号完整轮转。

    规则（三人局示例 0→1→2→0）：
    - 第 1 步 actor 记为起点（通常 = protagonist 先领出）
    - 第 i 步（0-based）须为 (起点 + i) % role_count
    - 0..role_count-1 每个编号至少出现一次
    """
    issues: list[str] = []
    rc = max(2, min(9, int(role_count)))
    valid_roles = {str(i) for i in range(rc)}

    seq = [s for s in play_sequence if isinstance(s, dict)]
    if len(seq) < min_steps:
        issues.append(f"play_sequence 至少 {min_steps} 步（当前 {len(seq)} 步）")

    if not seq:
        issues.append("play_sequence 为空")
        return issues

    first_actor = str(seq[0].get("actor") or "").strip()
    if first_actor not in valid_roles:
        issues.append(f"第 1 步 actor 无效（{first_actor!r}），须为 0..{rc - 1}")
        return issues

    start = int(first_actor)
    seen_roles: set[str] = set()
    for idx, step in enumerate(seq):
        actor = str(step.get("actor") or "").strip()
        if actor not in valid_roles:
            issues.append(f"第 {idx + 1} 步 actor 无效（{actor!r}）")
            continue
        seen_roles.add(actor)
        expected = expected_rotation_actor(idx, start, rc)
        if actor != expected:
            issues.append(
                f"第 {idx + 1} 步 actor 应为 {expected}（轮转起点 {start}），实际为 {actor}"
            )

    if seen_roles != valid_roles:
        missing = sorted(valid_roles - seen_roles)
        issues.append(f"play_sequence 须覆盖全部 {rc} 个机器人编号，缺少: {', '.join(missing)}")

    return issues


def assert_play_sequence_rotation(
    play_sequence: list[dict[str, Any]],
    *,
    role_count: int = 3,
    min_steps: int = 6,
) -> None:
    issues = validate_play_sequence_rotation(
        play_sequence,
        role_count=role_count,
        min_steps=min_steps,
    )
    if issues:
        raise ValueError("play_sequence 轮转校验失败: " + "; ".join(issues))


def strip_llm_note_keys(data: dict[str, Any]) -> None:
    """移除 LLM 输出中的 _note 类提示字段，不影响 play_sequence。"""
    for key in list(data.keys()):
        if isinstance(key, str) and key.startswith("_"):
            data.pop(key, None)


def resolve_protagonist_id(
    scenario_json: dict[str, Any],
    *,
    boundary_tag: dict[str, Any] | None = None,
) -> str:
    """
    主角 = 先领出者（play_sequence 首个 Btn_Throw 的 actor）。
    规划阶段 boundary_tag.protagonist_robot_id 须与之一致；缺省时以首出为准。
    """
    play_seq = coerce_play_sequence(scenario_json.get("play_sequence"))
    first_actor = first_throw_actor(play_seq)

    tag = boundary_tag or scenario_json.get("boundary_tag") or {}
    if isinstance(tag, dict):
        planned = str(tag.get("protagonist_robot_id") or "").strip()
        if planned.isdigit():
            if first_actor and planned != first_actor:
                return first_actor
            return planned

    if first_actor:
        return first_actor

    legacy = str(
        scenario_json.get("protagonist_robot_id")
        or scenario_json.get("test_robot_id")
        or "0"
    )
    return legacy if legacy.isdigit() else "0"


def normalize_scenario_json(
    scenario_json: dict[str, Any],
    *,
    boundary_tag: dict[str, Any] | None = None,
    test_case: dict[str, Any] | None = None,
    role_count: int = 3,
) -> dict[str, Any]:
    """补齐/校正 protagonist、snippet_end、Banker、test_intent 等字段；原样保留完整 play_sequence。"""
    data = copy.deepcopy(scenario_json)
    strip_llm_note_keys(data)
    play_seq = coerce_play_sequence(data.get("play_sequence"))
    data["play_sequence"] = play_seq

    protagonist = resolve_protagonist_id(data, boundary_tag=boundary_tag)
    data["protagonist_robot_id"] = protagonist

    tag = data.get("boundary_tag")
    if isinstance(tag, dict):
        tag["protagonist_robot_id"] = protagonist
        data["boundary_tag"] = tag
    elif boundary_tag and isinstance(boundary_tag, dict):
        merged = {**boundary_tag, "protagonist_robot_id": protagonist}
        data["boundary_tag"] = merged

    snippet_end = data.get("snippet_end")
    if not isinstance(snippet_end, dict):
        data["snippet_end"] = resolve_snippet_end(
            play_seq, protagonist_id=protagonist, role_count=role_count
        )
    else:
        computed = resolve_snippet_end(
            play_seq, protagonist_id=protagonist, role_count=role_count
        )
        for key, val in computed.items():
            snippet_end.setdefault(key, val)
        data["snippet_end"] = snippet_end

    if not data.get("test_intent"):
        data["test_intent"] = infer_test_intent(test_case)

    backend = data.get("backend_payload")
    if not isinstance(backend, dict):
        backend = {}
        data["backend_payload"] = backend
    backend.setdefault("Banker", int(protagonist))
    if protagonist.isdigit():
        first_actor = first_throw_actor(play_seq)
        if first_actor:
            backend["deal_note"] = str(
                backend.get("deal_note")
                or "片段最小发牌：仅含剧本必要牌；主角（先领出/地主）拿底牌"
            )

    table_state = data.get("table_state")
    if isinstance(table_state, dict):
        first_actor = first_throw_actor(play_seq)
        if first_actor:
            table_state["current_turn"] = first_actor

    return data
