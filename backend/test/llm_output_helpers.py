# -*- coding: utf-8 -*-
"""LLM 输出校验与落盘辅助。"""
from __future__ import annotations

import json
import queue
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.business.scenario_normalize import first_throw_actor, resolve_snippet_end
from app.utils.scenario_validate import validate_play_sequence_rotation
from app.services.llm_service import LLMConfig, LLMService

OUTPUT_ROOT = Path(__file__).resolve().parent / "output" / "llm"


def create_llm_service(
    *,
    request_timeout: int = 0,
    max_tokens: int = 0,
) -> LLMService:
    return LLMService(
        LLMConfig(
            request_timeout=request_timeout or settings.llm_request_timeout,
            max_tokens=max_tokens or settings.llm_max_tokens,
        )
    )


def invoke_prompt(
    system_prompt: str,
    user_prompt: str,
    label: str = "output",
    *,
    request_timeout: int = 0,
    max_tokens: int = 0,
) -> tuple[str, float]:
    """非流式调用 LLM，返回 (完整文本, 耗时秒)。"""
    timeout = request_timeout or settings.llm_request_timeout
    svc = create_llm_service(request_timeout=timeout, max_tokens=max_tokens)
    q: queue.Queue = queue.Queue()

    print(
        f"[LLM] 开始调用 {label} | model={settings.llm_model} "
        f"| timeout={timeout}s | system={len(system_prompt)}字 user={len(user_prompt)}字"
    )
    start = time.perf_counter()
    svc._complete_one_prompt(system_prompt, user_prompt, q, label)
    got_label, content = q.get(timeout=timeout + 120)
    elapsed = time.perf_counter() - start

    if got_label == "error":
        print(f"[LLM] {label} 失败，耗时 {elapsed:.1f}s")
        raise RuntimeError(content)

    text = content or ""
    print(
        f"[LLM] {label} 完成，耗时 {elapsed:.1f}s，输出 {len(text)} 字符"
    )
    return text, elapsed


def strip_markdown_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\n?", "", t)
        t = re.sub(r"\n?```\s*$", "", t)
    return t.strip()


def validate_test_case_csv(text: str, expected_direction: str) -> dict[str, Any]:
    """校验测试用例生成输出（CSV）。"""
    raw = text.strip()
    issues: list[str] = []
    cleaned = strip_markdown_fence(raw)

    if "```" in raw:
        issues.append("输出含 Markdown 代码块标记")

    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    if not lines:
        issues.append("输出为空")
        return {"ok": False, "issues": issues, "row_count": 0, "header": ""}

    header = lines[0]
    header_keys = ["序号", "测试类别", "用例方向", "牌型类型", "type值"]
    for key in header_keys:
        if key not in header:
            issues.append(f"表头缺少字段: {key}")

    if expected_direction and expected_direction not in cleaned:
        issues.append(f"未包含用例方向「{expected_direction}」")

    data_rows = [ln for ln in lines[1:] if re.match(r"^\d+,", ln)]
    if len(data_rows) < 3:
        issues.append(f"数据行过少（{len(data_rows)} 行，期望至少 3 行）")

    type_values = {"single", "couple", "triple", "bomb", "rocket", "single_series", "couple_series", "triple_series", "four"}
    hit_types = {tv for tv in type_values if tv in cleaned}
    if not hit_types:
        issues.append("未出现任何 type 值（single/couple/...）")

    return {
        "ok": not issues,
        "issues": issues,
        "row_count": len(data_rows),
        "header": header,
        "type_hits": sorted(hit_types),
        "text": cleaned,
    }


def _collect_card_tokens(obj: Any, found: list[str]) -> None:
    if isinstance(obj, str) and obj.startswith("Card_"):
        found.append(obj)
    elif isinstance(obj, list):
        for item in obj:
            _collect_card_tokens(item, found)
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_card_tokens(v, found)


def _collect_btn_tokens(obj: Any, found: list[str]) -> None:
    if isinstance(obj, str) and obj.startswith("Btn_"):
        found.append(obj)
    elif isinstance(obj, list):
        for item in obj:
            _collect_btn_tokens(item, found)
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_btn_tokens(v, found)


def validate_scenario_planner_json(text: str) -> dict[str, Any]:
    """校验场景 Planner 输出（边界标签列表 JSON）。"""
    issues: list[str] = []
    cleaned = strip_markdown_fence(text)

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return {"ok": False, "issues": [f"JSON 解析失败: {exc}"], "data": None, "text": cleaned}

    if not isinstance(data, dict):
        issues.append("根节点不是 JSON 对象")

    tags = data.get("boundary_tags") or []
    if not isinstance(tags, list):
        issues.append("boundary_tags 不是数组")
    elif len(tags) < 8:
        issues.append(f"boundary_tags 仅 {len(tags)} 条，建议至少 8 条")

    for i, t in enumerate(tags if isinstance(tags, list) else []):
        if not isinstance(t, dict):
            issues.append(f"boundary_tags[{i}] 不是对象")
            continue
        if not t.get("tag_id"):
            issues.append(f"boundary_tags[{i}] 缺少 tag_id")
        if not t.get("label"):
            issues.append(f"boundary_tags[{i}] 缺少 label")
        pid = str(t.get("protagonist_robot_id") or "")
        if pid and pid not in ("0", "1", "2"):
            issues.append(f"boundary_tags[{i}] protagonist_robot_id 应为 0|1|2")

    return {
        "ok": not issues,
        "issues": issues,
        "data": data,
        "tag_count": len(tags) if isinstance(tags, list) else 0,
        "text": cleaned,
    }


def validate_scenario_json(text: str) -> dict[str, Any]:
    """校验测试场景生成输出（JSON）。"""
    issues: list[str] = []
    cleaned = strip_markdown_fence(text)

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return {"ok": False, "issues": [f"JSON 解析失败: {exc}"], "data": None, "text": cleaned}

    if not isinstance(data, dict):
        issues.append("根节点不是 JSON 对象")

    required_keys = [
        "scenario_title",
        "scenario_summary",
        "table_state",
        "play_sequence",
        "backend_payload",
        "robot_script",
        "verify_points",
        "snippet_end",
    ]
    for key in required_keys:
        if key not in data:
            issues.append(f"缺少字段: {key}")

    play_seq = data.get("play_sequence") or []
    if not isinstance(play_seq, list) or len(play_seq) < 6:
        issues.append("play_sequence 至少 6 步（多轮多手牌对战）")

    actors_in_seq = {
        str(s.get("actor"))
        for s in play_seq
        if isinstance(s, dict) and str(s.get("actor") or "") in ("0", "1", "2")
    }
    if isinstance(play_seq, list) and play_seq and len(actors_in_seq) < 2:
        issues.append("play_sequence 须含多个编号（0/1/2）的动作，不可仅主角")
    if isinstance(play_seq, list) and play_seq:
        issues.extend(validate_play_sequence_rotation(play_seq))
        has_pass_or_noafford = any(
            isinstance(s, dict)
            and str(s.get("action") or "") in ("Btn_Pass", "Btn_NoAfford")
            for s in play_seq
        )
        if not has_pass_or_noafford and len(play_seq) >= 6:
            issues.append("play_sequence 宜含配角 Btn_Pass 或 Btn_NoAfford 步骤")

    if "test_robot_id" in data:
        issues.append('请使用 protagonist_robot_id 替代已废弃的 test_robot_id')

    protagonist_id = str(data.get("protagonist_robot_id") or data.get("test_robot_id") or "")
    if protagonist_id and protagonist_id not in ("0", "1", "2"):
        issues.append('protagonist_robot_id 应为 "0" | "1" | "2"')

    robot_script = data.get("robot_script") or []
    if not isinstance(robot_script, list) or len(robot_script) < 1:
        issues.append("robot_script 至少 1 条")

    for row in robot_script if isinstance(robot_script, list) else []:
        if isinstance(row, dict) and protagonist_id and str(row.get("robot_id")) != protagonist_id:
            issues.append("robot_script.robot_id 须与 protagonist_robot_id 一致")
            break

    first_actor = first_throw_actor(play_seq if isinstance(play_seq, list) else [])
    if first_actor and protagonist_id and first_actor != protagonist_id:
        issues.append(
            f"protagonist_robot_id({protagonist_id}) 须等于 play_sequence 首个出牌者({first_actor})"
        )

    snippet_end = data.get("snippet_end")
    if not isinstance(snippet_end, dict):
        issues.append("snippet_end 应为对象")
    elif isinstance(play_seq, list) and play_seq and protagonist_id:
        computed = resolve_snippet_end(play_seq, protagonist_id=protagonist_id)
        lead = str(snippet_end.get("lead_actor") or "")
        if lead and lead != computed.get("lead_actor"):
            issues.append(
                f"snippet_end.lead_actor({lead}) 与剧本推算({computed.get('lead_actor')})不一致"
            )

    test_intent = str(data.get("test_intent") or "")
    if test_intent and test_intent not in ("positive", "negative"):
        issues.append('test_intent 应为 "positive" | "negative"')

    for step in play_seq if isinstance(play_seq, list) else []:
        if not isinstance(step, dict):
            continue
        er = step.get("expected_result")
        if er is not None and str(er) not in ("success", "failure", "blocked"):
            issues.append(f"step {step.get('step')} expected_result 应为 success|failure|blocked")
            break

    cards: list[str] = []
    btns: list[str] = []
    _collect_card_tokens(data, cards)
    _collect_btn_tokens(data, btns)

    if not cards:
        issues.append("未使用 Card_* 枚举")
    if not btns:
        issues.append("未使用 Btn_* 枚举")

    raw_cards_fields = json.dumps(data.get("table_state", {})) + json.dumps(play_seq) + json.dumps(robot_script)
    if re.search(r'"cards"\s*:\s*"[0-9A-Za-z_,]+"', raw_cards_fields):
        issues.append("cards 疑似为逗号字符串而非数组")

    init_hands = (data.get("backend_payload") or {}).get("init_hands")
    if init_hands and not isinstance(init_hands, dict):
        issues.append("backend_payload.init_hands 应为对象")
    elif isinstance(init_hands, dict) and init_hands:
        robot_keys = {str(k) for k in init_hands}
        legacy_keys = {"landlord", "farmer_up", "farmer_down"}
        if robot_keys & legacy_keys:
            issues.append("init_hands 应使用机器人编号 key（0/1/2），勿用 landlord/farmer_up/farmer_down")
        elif not robot_keys <= {"0", "1", "2"}:
            issues.append('init_hands 的 key 只能为 "0" | "1" | "2"')

    table_state = data.get("table_state") or {}
    if isinstance(table_state, dict):
        hands = table_state.get("hands")
        if hands is not None:
            if not isinstance(hands, dict):
                issues.append("table_state.hands 应为对象")
            else:
                hand_keys = {str(k) for k in hands}
                if {"landlord", "farmer_up", "farmer_down"} & hand_keys:
                    issues.append("table_state.hands 应使用机器人编号 key（0/1/2）")
                elif hand_keys and not hand_keys <= {"0", "1", "2"}:
                    issues.append('table_state.hands 的 key 只能为 "0" | "1" | "2"')

        for step in play_seq if isinstance(play_seq, list) else []:
            if not isinstance(step, dict):
                continue
            actor = step.get("actor")
            if actor is not None and str(actor) not in ("0", "1", "2"):
                if str(actor) in ("landlord", "farmer_up", "farmer_down", "robot", "opponent"):
                    issues.append(f'play_sequence actor 应使用 "0"|"1"|"2"，勿用 {actor}')
                break

    return {
        "ok": not issues,
        "issues": issues,
        "data": data,
        "card_count": len(cards),
        "btn_count": len(btns),
        "play_steps": len(play_seq) if isinstance(play_seq, list) else 0,
        "text": cleaned,
    }


def _validate_action_sequence(name: str, seq: Any, issues: list[str]) -> int:
    if not isinstance(seq, list) or len(seq) < 1:
        issues.append(f"{name} 至少 1 步")
        return 0
    for i, step in enumerate(seq):
        if not isinstance(step, dict):
            issues.append(f"{name}[{i}] 不是对象")
            continue
        if not step.get("command"):
            issues.append(f"{name}[{i}] 缺少 command")
        cmd = str(step.get("command") or "")
        if cmd and not cmd.startswith("Btn_"):
            issues.append(f"{name}[{i}] command 须为 Btn_* 枚举")
        if "robot_id" in step or "actor" in step:
            issues.append(f"{name}[{i}] 不应包含 robot_id/actor，编号由调用方派发")
            break
    return len(seq)


def validate_match_setup_json(text: str) -> dict[str, Any]:
    """校验对局前置初始化输出（P4b JSON）：仅 protagonist_actions + supporting_actions。"""
    issues: list[str] = []
    cleaned = strip_markdown_fence(text)

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return {"ok": False, "issues": [f"JSON 解析失败: {exc}"], "data": None, "text": cleaned}

    if not isinstance(data, dict):
        issues.append("根节点不是 JSON 对象")

    for key in (
        "setup_title",
        "setup_summary",
        "setup_mode",
        "config_ref",
        "protagonist_actions",
        "supporting_actions",
        "verify_points",
    ):
        if key not in data:
            issues.append(f"缺少字段: {key}")

    if data.get("setup_mode") != "match_init":
        issues.append('setup_mode 应为 "match_init"')

    deprecated = ("protagonist_setup", "supporting_setups", "setup_timeline", "test_robot_id")
    for key in deprecated:
        if key in data:
            issues.append(f"不应包含已废弃字段: {key}")

    protagonist_actions = data.get("protagonist_actions")
    supporting_actions = data.get("supporting_actions")
    pro_steps = _validate_action_sequence("protagonist_actions", protagonist_actions, issues)
    sup_steps = _validate_action_sequence("supporting_actions", supporting_actions, issues)

    config_ref = data.get("config_ref") or {}
    if not isinstance(config_ref, dict):
        issues.append("config_ref 应为对象")
    elif not config_ref.get("protagonist_robot_id"):
        issues.append("config_ref 缺少 protagonist_robot_id")

    cards: list[str] = []
    btns: list[str] = []
    _collect_card_tokens(data, cards)
    _collect_btn_tokens(data, btns)
    if not btns:
        issues.append("未使用 Btn_* 枚举")

    return {
        "ok": not issues,
        "issues": issues,
        "data": data,
        "setup_title": data.get("setup_title", "") if isinstance(data, dict) else "",
        "protagonist_action_steps": pro_steps,
        "supporting_action_steps": sup_steps,
        "btn_count": len(btns),
        "card_count": len(cards),
        "text": cleaned,
    }


def validate_play_script_json(text: str) -> dict[str, Any]:
    """校验完整牌局剧本输出（P5 JSON）。"""
    issues: list[str] = []
    cleaned = strip_markdown_fence(text)

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return {"ok": False, "issues": [f"JSON 解析失败: {exc}"], "data": None, "text": cleaned}

    if not isinstance(data, dict):
        issues.append("根节点不是 JSON 对象")

    for key in ("script_title", "robot_role", "card_groups", "backend_batch_payload", "coverage_matrix"):
        if key not in data:
            issues.append(f"缺少字段: {key}")

    groups = data.get("card_groups") or []
    if not isinstance(groups, list) or len(groups) < 2:
        issues.append("card_groups 至少 2 个牌组")

    group_ids: list[str] = []
    total_steps = 0
    robot_cmd_count = 0

    for i, grp in enumerate(groups if isinstance(groups, list) else []):
        gid = grp.get("group_id") or f"G{i+1}"
        group_ids.append(gid)
        init = grp.get("init_hands") or {}
        if not isinstance(init, dict):
            issues.append(f"{gid}: init_hands 应为对象")
            continue
        for role in ("landlord", "farmer_up", "farmer_down"):
            hands = init.get(role)
            if not isinstance(hands, list) or not hands:
                issues.append(f"{gid}: {role} 手牌为空或非数组")
            elif not all(isinstance(c, str) and c.startswith("Card_") for c in hands):
                issues.append(f"{gid}: {role} 手牌须为 Card_* 枚举")

        play_script = grp.get("play_script") or []
        if not isinstance(play_script, list) or len(play_script) < 4:
            issues.append(f"{gid}: play_script 至少 4 步")
        else:
            total_steps += len(play_script)
            roles_seen = {s.get("role") for s in play_script if isinstance(s, dict)}
            if len(roles_seen) < 2:
                issues.append(f"{gid}: play_script 应涉及至少 2 个角色")

        robot_cmds = grp.get("robot_commands") or []
        if not isinstance(robot_cmds, list) or len(robot_cmds) < 1:
            issues.append(f"{gid}: robot_commands 至少 1 条")
        else:
            robot_cmd_count += len(robot_cmds)

    cards: list[str] = []
    btns: list[str] = []
    _collect_card_tokens(data, cards)
    _collect_btn_tokens(data, btns)
    if not cards:
        issues.append("未使用 Card_* 枚举")
    if not btns:
        issues.append("未使用 Btn_* 枚举")

    coverage = data.get("coverage_matrix") or []
    if not isinstance(coverage, list) or len(coverage) < 1:
        issues.append("coverage_matrix 至少 1 条")

    return {
        "ok": not issues,
        "issues": issues,
        "data": data,
        "group_count": len(groups) if isinstance(groups, list) else 0,
        "group_ids": group_ids,
        "total_play_steps": total_steps,
        "robot_cmd_count": robot_cmd_count,
        "card_count": len(cards),
        "btn_count": len(btns),
        "coverage_count": len(coverage) if isinstance(coverage, list) else 0,
        "text": cleaned,
    }


def save_llm_output(
    category: str,
    case_id: str,
    raw_output: str,
    report: dict[str, Any],
) -> Path:
    """保存模型原始输出与校验报告。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = OUTPUT_ROOT / category / case_id
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_path = out_dir / f"{ts}_output.txt"
    raw_path.write_text(raw_output, encoding="utf-8")

    report_path = out_dir / f"{ts}_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )

    latest = out_dir / "latest_output.txt"
    latest.write_text(raw_output, encoding="utf-8")
    return raw_path
