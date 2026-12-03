"""Schema v23: provenance on applications and outcomes; verdict samples and adjudications."""

from __future__ import annotations

import re
import sqlite3

import pytest

from entirecontext.core.provenance import VALID_PROVENANCE, validate_provenance
from entirecontext.db.connection import get_memory_db
from entirecontext.db.migration import apply_migrations, get_current_version, init_schema


@pytest.fixture
def v22_db():
    """A v22 database: the current schema without the v23 columns, tables, and version row."""
    conn = get_memory_db()
    init_schema(conn)
    conn.execute("DROP TABLE verdict_adjudications")
    conn.execute("DROP TABLE verdict_samples")
    conn.execute("DROP INDEX IF EXISTS idx_context_applications_provenance")
    conn.execute("DROP INDEX IF EXISTS idx_decision_outcomes_provenance")
    conn.execute("ALTER TABLE context_applications DROP COLUMN provenance")
    conn.execute("ALTER TABLE decision_outcomes DROP COLUMN provenance")
    conn.execute("DELETE FROM schema_version WHERE version > 22")
    conn.execute("INSERT OR IGNORE INTO schema_version (version, description) VALUES (22, 'v22')")
    conn.execute("INSERT INTO decisions (id, title) VALUES ('d1', 'Decision')")
    conn.execute(
        "INSERT INTO context_applications (id, source_type, source_id, application_type)"
        " VALUES ('a1', 'decision', 'd1', 'reference')"
    )
    conn.execute("INSERT INTO decision_outcomes (id, decision_id, outcome_type) VALUES ('o1', 'd1', 'accepted')")
    yield conn
    conn.close()


@pytest.fixture
def v23_db():
    conn = get_memory_db()
    init_schema(conn)
    conn.execute("INSERT INTO projects (id, name, repo_path) VALUES ('p1', 'repo', '/repo')")
    conn.execute(
        "INSERT INTO sessions (id, project_id, session_type, started_at, last_activity_at)"
        " VALUES ('s1', 'p1', 'claude', '2026-12-03', '2026-12-03')"
    )
    conn.execute("INSERT INTO checkpoints (id, session_id, git_commit_hash) VALUES ('c1', 's1', 'abc')")
    for aid in ("as1", "as2"):
        conn.execute(
            "INSERT INTO assessments (id, checkpoint_id, verdict, impact_summary, model_name)"
            " VALUES (?, 'c1', 'neutral', 'summary', 'rule-based')",
            (aid,),
        )
    conn.execute(
        "INSERT INTO verdict_samples (sample_id, sample_seed, sample_size, assessment_ids, created_at)"
        " VALUES ('smp', 1, 2, '[\"as1\", \"as2\"]', '2026-12-03')"
    )
    yield conn
    conn.close()


def _adjudicate(conn, assessment_id="as1", *, sample_id="smp", kind="human", adjudicator="me", rubric="v1"):
    conn.execute(
        "INSERT INTO verdict_adjudications (assessment_id, sample_id, sample_seed, source_verdict,"
        " adjudicated_verdict, adjudicator_kind, adjudicator_id, rubric_version, created_at)"
        " VALUES (?, ?, 1, 'neutral', 'neutral', ?, ?, ?, '2026-12-03')",
        (assessment_id, sample_id, kind, adjudicator, rubric),
    )


def test_v22_rows_default_to_manual(v22_db):
    apply_migrations(v22_db, 22, 23)

    assert get_current_version(v22_db) == 23
    assert v22_db.execute("SELECT provenance FROM context_applications WHERE id = 'a1'").fetchone()[0] == "manual"
    assert v22_db.execute("SELECT provenance FROM decision_outcomes WHERE id = 'o1'").fetchone()[0] == "manual"
    tables = {r[0] for r in v22_db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"verdict_samples", "verdict_adjudications"} <= tables


def test_v23_rejects_unknown_provenance(v22_db):
    apply_migrations(v22_db, 22, 23)

    with pytest.raises(sqlite3.IntegrityError):
        v22_db.execute(
            "INSERT INTO context_applications (id, source_type, source_id, application_type, provenance)"
            " VALUES ('a2', 'decision', 'd1', 'reference', 'hook')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        v22_db.execute(
            "INSERT INTO decision_outcomes (id, decision_id, outcome_type, provenance)"
            " VALUES ('o2', 'd1', 'accepted', 'hook')"
        )
    with pytest.raises(ValueError):
        validate_provenance("hook")
    for table in ("context_applications", "decision_outcomes"):
        ddl = v22_db.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
        check = re.search(r"CHECK\s*\(\s*provenance IN \(([^)]*)\)", ddl)
        assert check is not None, ddl
        assert set(re.findall(r"'([a-z_]+)'", check.group(1))) == set(VALID_PROVENANCE)


def test_v23_rolls_back_when_version_insert_fails(v22_db):
    v22_db.execute(
        """CREATE TRIGGER fail_v23_schema_version
        BEFORE INSERT ON schema_version
        WHEN NEW.version = 23
        BEGIN
            SELECT RAISE(ABORT, 'forced v23 failure');
        END"""
    )

    with pytest.raises(sqlite3.IntegrityError, match="forced v23 failure"):
        apply_migrations(v22_db, 22, 23)

    for table in ("context_applications", "decision_outcomes"):
        assert "provenance" not in {r[1] for r in v22_db.execute(f"PRAGMA table_info({table})")}
    tables = {r[0] for r in v22_db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not {"verdict_samples", "verdict_adjudications"} & tables
    assert get_current_version(v22_db) == 22


def test_v23_sample_and_adjudication_constraints(v23_db, v22_db):
    _adjudicate(v23_db)
    with pytest.raises(sqlite3.IntegrityError):
        _adjudicate(v23_db)  # one adjudication per assessment, whatever the sample
    for bad in (
        {"assessment_id": "as2", "adjudicator": "  "},
        {"assessment_id": "as2", "rubric": ""},
        {"assessment_id": "as2", "kind": "robot"},
        {"assessment_id": "as2", "sample_id": "missing"},
    ):
        with pytest.raises(sqlite3.IntegrityError):
            _adjudicate(v23_db, **bad)

    v23_db.execute("DELETE FROM assessments WHERE id = 'as1'")
    assert v23_db.execute("SELECT COUNT(*) FROM verdict_adjudications").fetchone()[0] == 0

    # Replay on an already-migrated database changes nothing.
    apply_migrations(v22_db, 22, 23)
    before = v22_db.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    v22_db.execute("DELETE FROM schema_version WHERE version = 23")
    apply_migrations(v22_db, 22, 23)
    assert v22_db.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == before
    assert get_current_version(v22_db) == 23


def _shape(conn, table: str):
    columns = [tuple(r)[1:] for r in conn.execute(f"PRAGMA table_info({table})")]
    indexes = sorted(r[1] for r in conn.execute(f"PRAGMA index_list({table})"))
    keys = sorted(tuple(r)[2:5] for r in conn.execute(f"PRAGMA foreign_key_list({table})"))
    return sorted(columns), indexes, keys


def _checks(conn, table: str) -> list[str]:
    ddl = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()[0]
    return sorted(" ".join(m.split()) for m in re.findall(r"CHECK\s*\((?:[^()]|\([^()]*\))*\)", ddl))


def test_fresh_schema_matches_migrated_v23(v22_db):
    apply_migrations(v22_db, 22, 23)
    fresh = get_memory_db()
    try:
        init_schema(fresh)
        for table in ("context_applications", "decision_outcomes", "verdict_samples", "verdict_adjudications"):
            assert _shape(fresh, table) == _shape(v22_db, table), table
            # PRAGMAs do not report CHECK constraints; compare them from the stored DDL.
            assert _checks(fresh, table) == _checks(v22_db, table), table
    finally:
        fresh.close()
