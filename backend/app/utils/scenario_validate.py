"""测试场景 JSON 通用校验（play_sequence 轮转、必填字段、牌权一致性等）。"""

from __future__ import annotations

from typing import Any

from app.business.scenario_normalize import (
    coerce_play_sequence,
    first_throw_actor,
    resolve_protagonist_id,
    resolve_snippet_end,
)

SCENARIO_REQUIRED_KEYS = (
    "scenario_title",
    "scenario_summary",
    "table_state",
    "play_sequence",
    "backend_payload",
    "robot_script",
    "verify_points",
    "snippet_end",
    "protagonist_robot_id",
)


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
    校验 play_sequence 是否按机器人编号完整轮转。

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


def validate_scenario_output(
    data: dict[str, Any],
    *,
    boundary_tag: dict[str, Any] | None = None,
    role_count: int = 3,
    min_steps: int = 6,
) -> list[str]:
    """
    对 AI 场景 JSON 做强校验，重点防止 play_sequence 轮转断流（跳号、缺角色）。
    返回问题列表；空列表表示通过。
    """
    issues: list[str] = []
    if not isinstance(data, dict):
        return ["根节点不是 JSON 对象"]

    for key in SCENARIO_REQUIRED_KEYS:
        if key not in data:
            issues.append(f"缺少字段: {key}")

    play_seq = coerce_play_sequence(data.get("play_sequence"))
    issues.extend(
        validate_play_sequence_rotation(
            play_seq,
            role_count=role_count,
            min_steps=min_steps,
        )
    )

    for idx, step in enumerate(play_seq):
        step_no = int(step.get("step") or idx + 1)
        if step_no != idx + 1:
            issues.append(
                f"play_sequence 第 {idx + 1} 项 step 应为 {idx + 1}，实际为 {step_no}"
            )
            break

    protagonist_id = resolve_protagonist_id(data, boundary_tag=boundary_tag)
    first_actor = first_throw_actor(play_seq)
    if first_actor and protagonist_id and first_actor != protagonist_id:
        issues.append(
            f"protagonist_robot_id({protagonist_id}) 须等于首个出牌者({first_actor})"
        )

    robot_script = data.get("robot_script") or []
    if not isinstance(robot_script, list) or len(robot_script) < 1:
        issues.append("robot_script 至少 1 条")
    else:
        for row in robot_script:
            if isinstance(row, dict) and str(row.get("robot_id")) != protagonist_id:
                issues.append("robot_script 仅主角步骤，robot_id 须与 protagonist_robot_id 一致")
                break

    has_support_action = any(
        isinstance(s, dict)
        and str(s.get("action") or "") in ("Btn_Pass", "Btn_NoAfford")
        for s in play_seq
    )
    if play_seq and not has_support_action:
        issues.append("play_sequence 须含配角 Btn_Pass 或 Btn_NoAfford 步骤")

    snippet_end = data.get("snippet_end")
    if not isinstance(snippet_end, dict):
        issues.append("snippet_end 应为对象")
    elif play_seq and protagonist_id:
        computed = resolve_snippet_end(
            play_seq, protagonist_id=protagonist_id, role_count=role_count
        )
        lead = str(snippet_end.get("lead_actor") or "")
        if lead and lead != computed.get("lead_actor"):
            issues.append(
                f"snippet_end.lead_actor({lead}) 与剧本推算({computed.get('lead_actor')})不一致"
            )

    init_hands = (data.get("backend_payload") or {}).get("init_hands")
    table_hands = (data.get("table_state") or {}).get("hands")
    if isinstance(init_hands, dict) and isinstance(table_hands, dict):
        for key in ("0", "1", "2"):
            ih = init_hands.get(key)
            th = table_hands.get(key)
            if ih is not None and th is not None and ih != th:
                issues.append(f"init_hands 与 table_state.hands 在编号 {key} 不一致")
                break

    for step in play_seq:
        action = str(step.get("action") or "")
        cards = step.get("cards") or []
        if action in ("Btn_Pass", "Btn_NoAfford") and cards:
            issues.append(f"第 {step.get('step')} 步 {action} 时 cards 须为空")
            break
        if action == "Btn_Throw" and not cards:
            issues.append(f"第 {step.get('step')} 步 Btn_Throw 须含 cards")
            break

    return issues


def assert_scenario_output(
    data: dict[str, Any],
    *,
    boundary_tag: dict[str, Any] | None = None,
    role_count: int = 3,
    min_steps: int = 6,
) -> None:
    issues = validate_scenario_output(
        data,
        boundary_tag=boundary_tag,
        role_count=role_count,
        min_steps=min_steps,
    )
    if issues:
        raise ValueError("场景校验失败: " + "; ".join(issues))
