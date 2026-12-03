"""Migration to schema v23: provenance on applications and outcomes; blinded verdict adjudication.

Existing rows get ``manual``: note text cannot prove that a row came from an
automatic path, so no history is reclassified.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

_PROVENANCE_COLUMN = (
    "provenance TEXT NOT NULL DEFAULT 'manual' CHECK(provenance IN ('manual', 'session_end', 'backfill', 'system'))"
)

# Literal copies of the v23 DDL in schema.py: a later edit to the fresh schema must not change this migration.
_ADJUDICATION_DDL = (
    """CREATE TABLE IF NOT EXISTS verdict_samples (
    sample_id TEXT PRIMARY KEY,
    sample_seed INTEGER NOT NULL,
    sample_size INTEGER NOT NULL CHECK(sample_size > 0),
    assessment_ids TEXT NOT NULL,
    created_at TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS verdict_adjudications (
    assessment_id TEXT PRIMARY KEY,
    sample_id TEXT NOT NULL,
    sample_seed INTEGER NOT NULL,
    source_verdict TEXT NOT NULL CHECK(source_verdict IN ('expand', 'narrow', 'neutral')),
    adjudicated_verdict TEXT NOT NULL CHECK(adjudicated_verdict IN ('expand', 'narrow', 'neutral')),
    adjudicator_kind TEXT NOT NULL CHECK(adjudicator_kind IN ('human', 'model')),
    adjudicator_id TEXT NOT NULL CHECK(TRIM(adjudicator_id) != ''),
    rubric_version TEXT NOT NULL CHECK(TRIM(rubric_version) != ''),
    created_at TEXT NOT NULL,
    FOREIGN KEY (assessment_id) REFERENCES assessments(id) ON DELETE CASCADE,
    FOREIGN KEY (sample_id) REFERENCES verdict_samples(sample_id) ON DELETE CASCADE
)""",
    "CREATE INDEX IF NOT EXISTS idx_verdict_adjudications_sample ON verdict_adjudications(sample_id)",
)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_provenance(table: str) -> Callable[[sqlite3.Connection], None]:
    def step(conn: sqlite3.Connection) -> None:
        columns = _columns(conn, table)
        if not columns:
            return  # partial schemas (migration-chain test stubs)
        if "provenance" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {_PROVENANCE_COLUMN}")
        conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_provenance ON {table}(provenance)")

    return step


def _create_adjudication_tables(conn: sqlite3.Connection) -> None:
    for statement in _ADJUDICATION_DDL:
        conn.execute(statement)


MIGRATION_STEPS = [
    _add_provenance("context_applications"),
    _add_provenance("decision_outcomes"),
    _create_adjudication_tables,
]
