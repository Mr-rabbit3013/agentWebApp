"""One-off: dig rs_20260629_053825 session / scenario step 3."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "backend" / "data" / "agent_web_app.db"
LOGS = ROOT / "logs"


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    scenario_id = "bd47863c7fc0"
    r = conn.execute(
        "SELECT id, title, scenario_json FROM test_scenarios WHERE id=?",
        (scenario_id,),
    ).fetchone()
    if r:
        sj = json.loads(r["scenario_json"]) if r["scenario_json"] else {}
        fps = sj.get("full_play_sequence") or sj.get("play_sequence") or []
        print(f"=== scenario {scenario_id}: {r['title']} ===")
        for s in fps[:20]:
            if isinstance(s, dict):
                cards = s.get("cards") or []
                preview = cards[:6] if isinstance(cards, list) else cards
                print(
                    f"  step {s.get('step')}: actor={s.get('actor')} "
                    f"action={s.get('action') or s.get('command')} cards={preview}"
                )
        backend = sj.get("backend_payload") or {}
        ih = backend.get("init_hands") or (sj.get("table_state") or {}).get("hands") or {}
        print("init_hands keys:", list(ih.keys()) if isinstance(ih, dict) else ih)

    print("\n=== test groups with active_round_deal / recent ===")
    groups = conn.execute(
        """
        SELECT id, name, status, settings, test_scenario_id, created_at
        FROM test_groups
        ORDER BY created_at DESC LIMIT 10
        """
    ).fetchall()
    for g in groups:
        settings = json.loads(g["settings"]) if g["settings"] else {}
        active = settings.get("active_round_deal") or {}
        step_results = active.get("step_results") or []
        fps = active.get("full_play_sequence") or []
        members = conn.execute(
            "SELECT role_id, device_id, status FROM test_group_members WHERE group_id=? ORDER BY role_id",
            (g["id"],),
        ).fetchall()
        print(f"\ngroup {g['id']} status={g['status']} scenario={g['test_scenario_id']}")
        for m in members:
            print(f"  member role={m['role_id']} device={m['device_id']} status={m['status']}")
        if step_results or fps:
            print(f"  step_results count={len(step_results)} current_step={active.get('current_step')}")
            for sr in step_results[:12]:
                if isinstance(sr, dict):
                    print(
                        f"    recorded step {sr.get('step')}: "
                        f"compare={sr.get('compare_result')} role_hint={sr.get('actor', sr.get('role_id', ''))}"
                    )
            if fps and not step_results:
                print("  (full_play_sequence in settings but no step_results yet)")

    conn.close()

    print("\n=== log files matching 053825 ===")
    if LOGS.exists():
        for p in sorted(LOGS.rglob("*053825*")):
            print(p.relative_to(ROOT), p.stat().st_size)


if __name__ == "__main__":
    main()
