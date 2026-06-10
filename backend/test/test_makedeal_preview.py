#!/usr/bin/env python3
"""
Mock 组牌预览测试：场景必要牌 + 牌库未出组合 → 凑满整副牌。

用法（在 backend 目录）:
  .venv\\Scripts\\python.exe test/test_makedeal_preview.py
  .venv\\Scripts\\python.exe test/test_makedeal_preview.py --report test/output/20260610_172845_report.json
  .venv\\Scripts\\python.exe test/test_makedeal_preview.py --runs 3 --played-random
  .venv\\Scripts\\python.exe test/test_makedeal_preview.py --deck-count 2 --hand-size 25 --bottom-size 8 --role-count 4

输出：test/output/makedeal_preview_<timestamp>.json
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.business.card_library_deal import (  # noqa: E402
    build_full_deal_from_scenario,
    make_deal_id_to_label,
)
from app.business.make_deal_service import build_play_script_preview_from_scenario  # noqa: E402
from app.core.automation_enums import card_enum_to_make_deal_id  # noqa: E402
from app.schemas.deck_config import AppDeckConfig  # noqa: E402
from app.services.card_type_service import card_type_service  # noqa: E402

DEFAULT_REPORT = BACKEND_ROOT / "test" / "output" / "20260610_172845_report.json"
OUTPUT_DIR = BACKEND_ROOT / "test" / "output"


def load_scenario_from_report(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw.get("data"), dict):
        return raw["data"]
    if isinstance(raw, dict) and raw.get("scenario_title"):
        return raw
    raise ValueError(f"无法从 {path} 解析场景 JSON")


def required_ids_from_scenario(scenario: dict) -> dict[str, set[int]]:
    backend = scenario.get("backend_payload") or {}
    hands = backend.get("init_hands") or (scenario.get("table_state") or {}).get("hands") or {}
    out: dict[str, set[int]] = {}
    if not isinstance(hands, dict):
        return out
    for role, cards in hands.items():
        enums = [str(c) for c in (cards or [])]
        out[str(role)] = {card_enum_to_make_deal_id(c) for c in enums}
    return out


def decode_chair_pipe(pipe: str, required: set[int]) -> list[dict]:
    ids = [int(x) for x in pipe.split("|") if x.strip()]
    rows: list[dict] = []
    for cid in ids:
        rows.append(
            {
                "id": cid,
                "label": make_deal_id_to_label(cid),
                "required": cid in required,
            }
        )
    return rows


def build_preview_document(
    scenario: dict,
    *,
    run_index: int,
    deck_config: AppDeckConfig,
    role_count: int,
    played_item_ids: set[tuple[str, int]],
) -> dict:
    payload, fill_meta = build_full_deal_from_scenario(
        scenario,
        app_id="test_preview",
        played_item_ids=played_item_ids,
        deck_config=deck_config,
        role_count=role_count,
    )
    required_by_role = required_ids_from_scenario(scenario)
    hands_readable: dict[str, list[dict]] = {}
    for key, pipe in payload.items():
        if not key.startswith("Chair"):
            continue
        role = key.replace("Chair", "")
        hands_readable[role] = decode_chair_pipe(pipe, required_by_role.get(role, set()))

    bottom_ids = [int(x) for x in str(payload.get("Bottom", "")).split("|") if x.strip()]
    return {
        "run_index": run_index,
        "scenario_title": scenario.get("scenario_title", ""),
        "deck_config": deck_config.model_dump(),
        "role_count": role_count,
        "init_hands_required": {
            k: list(v) for k, v in (required_by_role.items())
        },
        "init_hands_enums": (
            (scenario.get("backend_payload") or {}).get("init_hands")
            or (scenario.get("table_state") or {}).get("hands")
            or {}
        ),
        "played_item_ids": [{"card_type": t, "item_id": i} for t, i in sorted(played_item_ids)],
        "fill_meta": fill_meta,
        "payload": payload,
        "hands_readable": hands_readable,
        "bottom_readable": [
            {"id": cid, "label": make_deal_id_to_label(cid)} for cid in bottom_ids
        ],
        "total_card_count": len(set(str(payload.get("Total", "")).split("|")) - {""}),
    }


def random_played_set(card_types: list[str], *, max_items: int = 5) -> set[tuple[str, int]]:
    played: set[tuple[str, int]] = set()
    for ct in card_types:
        items = card_type_service.list_items_by_type(ct, minor_size=0)
        if not items:
            continue
        n = random.randint(0, min(max_items, len(items)))
        for item in random.sample(items, n):
            played.add((ct, int(item.get("id", 0))))
    return played


def _console_text(text: str) -> str:
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    return text.encode(enc, errors="replace").decode(enc)


def _format_card_line(index: int, card: dict) -> str:
    tag = "必要" if card.get("required") else "补牌"
    return f"  {index:02d}. id={card['id']:3d}  {card['label']}  [{tag}]"


def print_run_summary(
    doc: dict,
    *,
    scenario: dict | None = None,
    played_item_ids: set[tuple[str, int]] | None = None,
    deck_config: AppDeckConfig | None = None,
    role_count: int = 3,
) -> None:
    print(_console_text(f"\n{'=' * 72}"))
    print(_console_text(f"Run #{doc['run_index']} | {doc['scenario_title']}"))
    print(_console_text(f"{'=' * 72}"))
    dc = doc["deck_config"]
    print(_console_text(
        f"牌副: {dc['deck_count']} 副 | 每人 {dc['hand_size']} 张 | 底牌 {dc['bottom_size']} 张 | "
        f"整副 {doc['total_card_count']} 张"
    ))

    print(_console_text("\n--- 场景必要牌 init_hands ---"))
    for role, enums in sorted((doc.get("init_hands_enums") or {}).items(), key=lambda x: x[0]):
        print(f"  [{role}] {enums}")

    print(_console_text("\n--- 牌库选用 picked_items ---"))
    for item in doc["fill_meta"].get("picked_items") or []:
        print(
            f"  role={item.get('role')} type={item.get('card_type')} "
            f"item_id={item.get('item_id')} cards={item.get('cards')!r}"
        )

    print(_console_text("\n--- 各角色完整手牌 ---"))
    for role in sorted(doc["hands_readable"].keys(), key=lambda x: int(x) if x.isdigit() else x):
        cards = doc["hands_readable"][role]
        req_n = sum(1 for c in cards if c.get("required"))
        print(_console_text(f"\nChair{role} 共 {len(cards)} 张（必要 {req_n} + 补牌 {len(cards) - req_n}）"))
        for i, card in enumerate(cards, start=1):
            print(_console_text(_format_card_line(i, card)))
        pipe = doc.get("payload", {}).get(f"Chair{role}", "")
        print(f"  payload: Chair{role}={pipe}")

    print(_console_text("\n--- 底牌 Bottom ---"))
    bottom = doc.get("bottom_readable") or []
    for i, card in enumerate(bottom, start=1):
        print(_console_text(f"  {i:02d}. id={card['id']:3d}  {card['label']}"))
    print(f"  payload: Bottom={doc.get('payload', {}).get('Bottom', '')}")

    total_ids = [x for x in str(doc.get("payload", {}).get("Total", "")).split("|") if x.strip()]
    print(_console_text(f"\n--- 整副牌 Total（{len(total_ids)} 张）---"))
    for i, cid in enumerate(total_ids, start=1):
        label = make_deal_id_to_label(int(cid))
        print(_console_text(f"  {i:03d}. id={int(cid):3d}  {label}"))
    print(f"  payload: Total={'|'.join(total_ids)}")
    print(_console_text(f"\n{'=' * 72}\n"))

    if scenario is not None and deck_config is not None:
        script = build_play_script_preview_from_scenario(
            scenario,
            app_id="test_preview",
            played_item_ids=played_item_ids or set(),
            deck_config=deck_config,
            role_count=role_count,
        )["play_script"]
        print(_console_text("--- 完整场景剧本 full_play_sequence ---"))
        print(_console_text(
            f"牌权角色: {script.get('lead_actor')} | 场景 {len(script.get('scenario_steps') or [])} 步 "
            f"+ 续出 {len(script.get('extension_steps') or [])} 步"
        ))
        if script.get("lead_library_item"):
            li = script["lead_library_item"]
            print(f"  牌库续出: {li.get('cards')} -> {li.get('combo_enums')}")
        for step in script.get("full_play_sequence") or []:
            cards = step.get("cards") or []
            src = step.get("source") or ""
            print(_console_text(
                f"  step{step.get('step'):2d} actor={step.get('actor')} {step.get('action')} "
                f"cards={cards} type={step.get('card_type')} [{src}] {step.get('purpose') or ''}"
            ))
        print(_console_text(f"\n{'=' * 72}\n"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Mock 组牌预览测试")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT, help="场景 JSON 报告路径")
    parser.add_argument("--runs", type=int, default=2, help="生成次数（不同 played 组合）")
    parser.add_argument("--played-random", action="store_true", help="随机标记部分牌库为已出")
    parser.add_argument("--deck-count", type=int, choices=[1, 2], default=1)
    parser.add_argument("--hand-size", type=int, default=17)
    parser.add_argument("--bottom-size", type=int, default=3)
    parser.add_argument("--role-count", type=int, default=3)
    parser.add_argument("--out", type=Path, default=None, help="输出 JSON 路径")
    args = parser.parse_args()

    if not args.report.is_file():
        print(f"报告不存在: {args.report}", file=sys.stderr)
        return 1

    deck_cfg = AppDeckConfig(
        deck_count=args.deck_count,
        hand_size=args.hand_size,
        bottom_size=args.bottom_size,
    )
    deck_cfg.validate_for_roles(args.role_count)

    scenario = load_scenario_from_report(args.report)
    card_types = ["single", "couple", "triple", "rocket"]
    runs: list[dict] = []

    for i in range(max(1, args.runs)):
        if args.played_random:
            played = random_played_set(card_types, max_items=8)
        elif i == 0:
            played = set()
        else:
            # 第二次起跳过部分单张牌库，观察选用变化
            played = {( "single", j) for j in range(i * 3)}

        doc = build_preview_document(
            scenario,
            run_index=i + 1,
            deck_config=deck_cfg,
            role_count=args.role_count,
            played_item_ids=played,
        )
        runs.append(doc)
        print_run_summary(doc, scenario=scenario, played_item_ids=played, deck_config=deck_cfg, role_count=args.role_count)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = args.out or (OUTPUT_DIR / f"makedeal_preview_{ts}.json")
    out_path.write_text(
        json.dumps(
            {
                "source_report": str(args.report),
                "scenario_title": scenario.get("scenario_title"),
                "runs": runs,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(_console_text(f"\n已写入: {out_path}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
