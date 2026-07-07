"""测试场景 JSON 通用校验（play_sequence 轮转、必填字段、牌权一致性等）。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.business.card_rank_match import card_enum_to_rank_token
from app.business.scenario_normalize import (
    coerce_play_sequence,
    first_throw_actor,
    resolve_protagonist_id,
    resolve_snippet_end,
)
from app.schemas.deck_config import normalize_deck_config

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


def _rank_display(rank: str) -> str:
    if rank == "BL":
        return "小王"
    if rank == "RB":
        return "大王"
    return rank


def _expected_rank_limit(rank: str, deck_count: int) -> int:
    """一副牌：小王/大王各 1 张（共 2 王），其余点数各 4 张。"""
    if rank in ("BL", "RB"):
        return deck_count
    return 4 * deck_count


def _resolve_init_hands(data: dict[str, Any]) -> dict[str, Any]:
    backend = data.get("backend_payload") or {}
    init_hands = backend.get("init_hands")
    if isinstance(init_hands, dict):
        return init_hands
    table_hands = (data.get("table_state") or {}).get("hands")
    return table_hands if isinstance(table_hands, dict) else {}


def _scenario_role_keys(init_hands: dict[str, Any], role_count: int) -> list[str]:
    rc = max(2, min(9, int(role_count)))
    keys = [str(i) for i in range(rc)]
    for raw_key in init_hands:
        role = str(raw_key).strip().removeprefix("Chair")
        if role.isdigit() and role not in keys:
            keys.append(role)
    return keys


def collect_scenario_rank_counts(
    data: dict[str, Any],
    *,
    role_count: int = 3,
) -> tuple[Counter[str], list[str]]:
    """
    汇总场景涉及的各点数张数（按 rank，忽略花色）。

    每个角色取 init_hands 与 play_sequence 出牌需求的较大值，避免 init 未写全时漏计。
    """
    issues: list[str] = []
    counts: Counter[str] = Counter()
    init_hands = _resolve_init_hands(data)
    play_seq = coerce_play_sequence(data.get("play_sequence"))

    backend = data.get("backend_payload") or {}
    bottom = backend.get("bottom_cards") or backend.get("bottom") or []
    if isinstance(bottom, list):
        for card in bottom:
            token = str(card or "").strip()
            if not token.startswith("Card_"):
                continue
            try:
                counts[card_enum_to_rank_token(token)] += 1
            except ValueError:
                issues.append(f"底牌含无法识别的牌枚举: {token!r}")

    for role in _scenario_role_keys(init_hands, role_count):
        hand = init_hands.get(role) or init_hands.get(f"Chair{role}") or []
        hand_c: Counter[str] = Counter()
        if isinstance(hand, list):
            for card in hand:
                token = str(card or "").strip()
                if not token.startswith("Card_"):
                    continue
                try:
                    hand_c[card_enum_to_rank_token(token)] += 1
                except ValueError:
                    issues.append(f"init_hands[{role}] 含无法识别的牌枚举: {token!r}")

        throw_c: Counter[str] = Counter()
        for step in play_seq:
            if str(step.get("actor") or "") != role:
                continue
            if str(step.get("action") or "") != "Btn_Throw":
                continue
            cards = step.get("cards") or []
            if not isinstance(cards, list):
                continue
            for card in cards:
                token = str(card or "").strip()
                if not token.startswith("Card_"):
                    continue
                try:
                    throw_c[card_enum_to_rank_token(token)] += 1
                except ValueError:
                    issues.append(f"play_sequence 角色 {role} 出牌含无法识别的牌枚举: {token!r}")

        for rank in set(hand_c) | set(throw_c):
            counts[rank] += max(hand_c.get(rank, 0), throw_c.get(rank, 0))

    return counts, issues


def validate_scenario_card_counts(
    data: dict[str, Any],
    *,
    deck_count: int = 1,
    role_count: int = 3,
) -> list[str]:
    """
    按牌副数校验场景牌量：每副 2 王（小王/大王各 1）+ 其余点数各 4 张。
    """
    dc = max(1, min(2, int(deck_count)))
    counts, parse_issues = collect_scenario_rank_counts(data, role_count=role_count)
    issues = list(parse_issues)

    for rank, cnt in sorted(counts.items(), key=lambda x: (_rank_display(x[0]), x[0])):
        limit = _expected_rank_limit(rank, dc)
        if cnt > limit:
            issues.append(
                f"牌面 {_rank_display(rank)} 共 {cnt} 张，超过 {dc} 副牌上限 {limit} 张"
            )

    total_cards = sum(counts.values())
    max_total = dc * 54
    if total_cards > max_total:
        issues.append(f"场景涉及牌共 {total_cards} 张，超过 {dc} 副牌共 {max_total} 张")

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
    deck_config: dict[str, Any] | None = None,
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

    deck_cfg = normalize_deck_config(deck_config)
    issues.extend(
        validate_scenario_card_counts(
            data,
            deck_count=deck_cfg.deck_count,
            role_count=role_count,
        )
    )

    return issues


def assert_scenario_output(
    data: dict[str, Any],
    *,
    boundary_tag: dict[str, Any] | None = None,
    role_count: int = 3,
    min_steps: int = 6,
    deck_config: dict[str, Any] | None = None,
) -> None:
    issues = validate_scenario_output(
        data,
        boundary_tag=boundary_tag,
        role_count=role_count,
        min_steps=min_steps,
        deck_config=deck_config,
    )
    if issues:
        raise ValueError("场景校验失败: " + "; ".join(issues))
