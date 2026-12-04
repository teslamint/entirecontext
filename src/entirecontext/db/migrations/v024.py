"""Migration to schema v24: per-turn modified files.

Existing turns keep NULL, so SessionEnd inference applies the pre-v24 rule to them.
"""

from __future__ import annotations

import sqlite3


def _add_files_modified(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(turns)")}
    if not columns:
        return  # partial schemas (migration-chain test stubs)
    if "files_modified" not in columns:
        conn.execute("ALTER TABLE turns ADD COLUMN files_modified TEXT")


MIGRATION_STEPS = [_add_files_modified]
