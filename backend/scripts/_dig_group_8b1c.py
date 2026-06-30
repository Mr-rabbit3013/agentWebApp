"""Dig test group 8b1c236b7606 step_results and role queues."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "backend" / "data" / "agent_web_app.db"
GROUP = "8b1c236b7606"


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    g = conn.execute("SELECT * FROM test_groups WHERE id=?", (GROUP,)).fetchone()
    if not g:
        print("group not found")
        return
    settings = json.loads(g["settings"]) if g["settings"] else {}
    active = settings.get("active_round_deal") or {}
    print("group status:", g["status"])
    print("current_step:", active.get("current_step"))
    print("scenario_round_index:", settings.get("scenario_round_index"))
    print("deal_round_index:", settings.get("deal_round_index"))

    fps = active.get("full_play_sequence") or []
    print("\n--- full_play_sequence (first 9) ---")
    for s in fps[:9]:
        if isinstance(s, dict):
            print(
                f"  step {s.get('step')}: actor={s.get('actor')} "
                f"action={s.get('action') or s.get('command')}"
            )

    srs = active.get("step_results") or []
    print(f"\n--- step_results ({len(srs)} entries) ---")
    for sr in srs[:15]:
        if isinstance(sr, dict):
            print(json.dumps(sr, ensure_ascii=False)[:200])

    setup = active.get("setup_events") or []
    print(f"\n--- setup_events ({len(setup)}) ---")
    for e in setup[-10:]:
        print(json.dumps(e, ensure_ascii=False)[:180])

    conn.close()


if __name__ == "__main__":
    main()
