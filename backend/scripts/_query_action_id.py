import sqlite3
import json

conn = sqlite3.connect(r"c:\Users\ctwl\Workplace\Python\AgentWebApp\backend\data\agent_web_app.db")
conn.row_factory = sqlite3.Row
cur = conn.cursor()
needle = "cc51dc8e4574443195e26dbe06a68b7c"

for table in [
    "test_group_timeline_step_runtime",
    "test_group_timeline_step_archive",
    "robot_session_execution_step_runtime",
    "test_group_round_runtime",
    "test_group_round_archive",
]:
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
    if not cur.fetchone():
        continue
    cur.execute(f"PRAGMA table_info({table})")
    cols = [r[1] for r in cur.fetchall()]
    for col in cols:
        try:
            cur.execute(f"SELECT * FROM {table} WHERE CAST({col} AS TEXT) LIKE ?", (f"%{needle}%",))
            for row in cur.fetchall():
                print(f"=== {table}.{col} ===")
                print(dict(row))
        except Exception:
            pass

# also search action_id column directly
for table in ["test_group_timeline_step_runtime", "robot_session_execution_step_runtime"]:
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
    if not cur.fetchone():
        continue
    try:
        cur.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT 20")
        rows = cur.fetchall()
        if rows:
            print(f"\n--- last rows in {table} ---")
            for row in rows:
                d = dict(row)
                if "Card_BX" in json.dumps(d) or "BX" in json.dumps(d) or needle in json.dumps(d):
                    print(d)
    except Exception as e:
        print(table, e)

conn.close()
