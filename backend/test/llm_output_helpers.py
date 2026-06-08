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
from app.core.prompts import CSV_HEADER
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
    ]
    for key in required_keys:
        if key not in data:
            issues.append(f"缺少字段: {key}")

    play_seq = data.get("play_sequence") or []
    if not isinstance(play_seq, list) or len(play_seq) < 2:
        issues.append("play_sequence 至少 2 步")

    robot_script = data.get("robot_script") or []
    if not isinstance(robot_script, list) or len(robot_script) < 1:
        issues.append("robot_script 至少 1 条")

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

    return {
        "ok": not issues,
        "issues": issues,
        "data": data,
        "card_count": len(cards),
        "btn_count": len(btns),
        "play_steps": len(play_seq) if isinstance(play_seq, list) else 0,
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
