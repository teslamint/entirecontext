"""Compare marking strategies on a copy of the EC database.

Run: uv run python docs/specs/evidence/2026-11-30-filter-cost.py .entirecontext/db/local.db
Copies the database to a temporary file; the source is never written.
Prints counts and timings only.
"""

import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

from entirecontext.db.migrations.v022 import _SEPARATOR, BACKEND_PROMPT_PREFIXES

# The marking predicate of migration v22 (it selects the same sessions as the census
# `marked` table). Built from constants; every value is a bound parameter.
MARKED_SELECT = (
    "SELECT t.session_id FROM turns t WHERE t.turn_number = 1"
    " AND NOT EXISTS (SELECT 1 FROM turns t2 WHERE t2.session_id = t.session_id AND t2.turn_number > 1)"
    " AND instr(t.user_message, ?) > 0 AND ("
    + " OR ".join("instr(t.user_message, ?) = 1" for _ in BACKEND_PROMPT_PREFIXES)
    + ")"
)
MARKED_PARAMS = (_SEPARATOR, *BACKEND_PROMPT_PREFIXES)

DENOMINATOR = (
    "SELECT COUNT(DISTINCT rs.session_id) FROM retrieval_selections rs"
    " JOIN sessions s ON s.id = rs.session_id WHERE s.ended_at IS NOT NULL"
)


def timed(conn, sql, params=(), runs=10):
    start = time.perf_counter()
    for _ in range(runs):
        value = conn.execute(sql, params).fetchone()[0]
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
    value, ms = timed(conn, f"SELECT COUNT(*) FROM ({MARKED_SELECT})", MARKED_PARAMS, runs=5)
    print(f"predicate scan rows={value} ms={ms:.1f}")
    # A v22 database already has the column; reset it so the marking step is measured.
    if "backend_call" not in {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}:
        conn.execute("ALTER TABLE sessions ADD COLUMN backend_call INTEGER NOT NULL DEFAULT 0")
    conn.execute("UPDATE sessions SET backend_call = 0")
    start = time.perf_counter()
    conn.execute(f"UPDATE sessions SET backend_call = 1 WHERE id IN ({MARKED_SELECT})", MARKED_PARAMS)
    print(f"one-time column mark ms={(time.perf_counter() - start) * 1000:.1f}")
    start = time.perf_counter()
    conn.execute(
        "UPDATE sessions SET metadata = json_set(COALESCE(metadata, '{}'), '$.backend_call', 1)"
        f" WHERE id IN ({MARKED_SELECT})",
        MARKED_PARAMS,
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
