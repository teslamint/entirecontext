"""Schema v24: per-turn modified files."""

from __future__ import annotations

import sqlite3

import pytest

from entirecontext.db.connection import get_memory_db
from entirecontext.db.migration import apply_migrations, get_current_version, init_schema
from entirecontext.db.schema import SCHEMA_VERSION


def _turn_columns(conn) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(turns)")}


def _files_modified_definition(conn) -> tuple:
    """(type, notnull, default) of `turns.files_modified`; position differs by design."""
    row = next(r for r in conn.execute("PRAGMA table_info(turns)") if r[1] == "files_modified")
    return (row[2], row[3], row[4])


@pytest.fixture
def v23_db():
    """A v23 database: the current schema without `turns.files_modified` and the v24 version row."""
    conn = get_memory_db()
    init_schema(conn)
    conn.execute("ALTER TABLE turns DROP COLUMN files_modified")
    conn.execute("DELETE FROM schema_version WHERE version > 23")
    conn.execute("INSERT OR IGNORE INTO schema_version (version, description) VALUES (23, 'v23')")
    conn.execute("INSERT INTO projects (id, name, repo_path) VALUES ('p1', 'repo', '/repo')")
    conn.execute(
        "INSERT INTO sessions (id, project_id, session_type, started_at, last_activity_at)"
        " VALUES ('s1', 'p1', 'claude', '2026-12-04', '2026-12-04')"
    )
    conn.execute(
        "INSERT INTO turns (id, session_id, turn_number, content_hash, timestamp, tools_used, files_touched)"
        " VALUES ('t1', 's1', 1, 'h', '2026-12-04', '[\"Edit\"]', '[\"src/x.py\"]')"
    )
    yield conn
    conn.close()


def test_v24_adds_files_modified(v23_db):
    apply_migrations(v23_db, 23, 24)

    assert get_current_version(v23_db) == 24
    assert "files_modified" in _turn_columns(v23_db)
    # Existing turns keep NULL: inference applies the pre-v24 rule to them.
    assert v23_db.execute("SELECT files_modified FROM turns WHERE id = 't1'").fetchone()[0] is None

    # Replay after an interrupted upgrade (column added, version row missing) succeeds.
    v23_db.execute("DELETE FROM schema_version WHERE version = 24")
    apply_migrations(v23_db, 23, 24)
    assert get_current_version(v23_db) == 24
    assert v23_db.execute("SELECT count(*) FROM turns").fetchone()[0] == 1


def test_v24_rolls_back_when_version_insert_fails(v23_db):
    v23_db.execute(
        """CREATE TRIGGER fail_v24_schema_version
        BEFORE INSERT ON schema_version
        WHEN NEW.version = 24
        BEGIN
            SELECT RAISE(ABORT, 'forced v24 failure');
        END"""
    )

    with pytest.raises(sqlite3.IntegrityError, match="forced v24 failure"):
        apply_migrations(v23_db, 23, 24)

    assert "files_modified" not in _turn_columns(v23_db)
    assert get_current_version(v23_db) == 23


def test_fresh_schema_matches_migrated_v24(v23_db):
    apply_migrations(v23_db, 23, 24)
    fresh = get_memory_db()
    try:
        init_schema(fresh)
        assert _files_modified_definition(fresh) == ("TEXT", 0, None)
        assert _files_modified_definition(fresh) == _files_modified_definition(v23_db)
        assert get_current_version(fresh) == SCHEMA_VERSION
    finally:
        fresh.close()
