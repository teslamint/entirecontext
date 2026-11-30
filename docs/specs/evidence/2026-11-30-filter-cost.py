"""Compare marking strategies on a copy of the EC database.

Run: uv run python docs/specs/evidence/2026-11-30-filter-cost.py .entirecontext/db/local.db
Copies the database to a temporary file; the source is never written.
Prints counts and timings only.
"""

import re
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

census = Path(__file__).with_name("2026-11-30-backend-session-census.sql").read_text()
marked_select = re.search(r"CREATE TEMP TABLE marked AS\n(.*?);\n", census, re.S).group(1)

DENOMINATOR = (
    "SELECT COUNT(DISTINCT rs.session_id) FROM retrieval_selections rs"
    " JOIN sessions s ON s.id = rs.session_id WHERE s.ended_at IS NOT NULL"
)


def timed(conn, sql, runs=10):
    start = time.perf_counter()
    for _ in range(runs):
        value = conn.execute(sql).fetchone()[0]
    return value, (time.perf_counter() - start) / runs * 1000


with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "copy.db"
    shutil.copyfile(sys.argv[1], copy)
    conn = sqlite3.connect(copy)
    print("sqlite", sqlite3.sqlite_version)
    try:
        conn.execute("SELECT json_extract('not json', '$.a')")
        print("json_extract on invalid JSON: returns")
    except sqlite3.OperationalError as exc:
        print("json_extract on invalid JSON: raises", exc)
    print(
        "invalid metadata rows",
        conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE metadata IS NOT NULL AND NOT json_valid(metadata)"
        ).fetchone()[0],
    )
    value, ms = timed(conn, f"SELECT COUNT(*) FROM ({marked_select})", runs=5)
    print(f"predicate scan rows={value} ms={ms:.1f}")
    conn.execute("ALTER TABLE sessions ADD COLUMN backend_call INTEGER NOT NULL DEFAULT 0")
    start = time.perf_counter()
    conn.execute(f"UPDATE sessions SET backend_call = 1 WHERE id IN ({marked_select})")
    print(f"one-time column mark ms={(time.perf_counter() - start) * 1000:.1f}")
    start = time.perf_counter()
    conn.execute(
        "UPDATE sessions SET metadata = json_set(COALESCE(metadata, '{}'), '$.backend_call', 1)"
        f" WHERE id IN ({marked_select})"
    )
    print(f"one-time json mark ms={(time.perf_counter() - start) * 1000:.1f}")
    for label, sql in [
        ("no filter", DENOMINATOR),
        ("column filter", DENOMINATOR + " AND s.backend_call = 0"),
        ("json filter", DENOMINATOR + " AND json_extract(COALESCE(s.metadata, '{}'), '$.backend_call') IS NULL"),
    ]:
        value, ms = timed(conn, sql)
        print(f"{label} denominator={value} ms={ms:.2f}")
    conn.close()
