"""Schema v22: mark sessions that are EC's own LLM backend calls."""

from __future__ import annotations

import sqlite3

import pytest

from entirecontext.db.connection import get_memory_db
from entirecontext.db.migration import apply_migrations, get_current_version, init_schema
from entirecontext.db.schema import SCHEMA_VERSION

PREFIXES = [
    "You are a futures analyst grounded in Kent Beck",
    "You are reviewing a coding session for architectural",
    "You are reviewing a checkpoint's code change summary",
    "You are reviewing an assessment of a code change",
    "You are reviewing a git commit patch for architectural",
    "Summarize the user's intent and goals from this coding session",
]
SEPARATOR = "\n\n---\n\n"


def _message(prefix: str, *, separator: bool = True) -> str:
    return f"{prefix} text{SEPARATOR if separator else ' '}body"


@pytest.fixture
def v21_db():
    """A v21 database: the current schema without the v22 column and version row."""
    conn = get_memory_db()
    init_schema(conn)
    conn.execute("ALTER TABLE sessions DROP COLUMN backend_call")
    conn.execute("DELETE FROM schema_version WHERE version > 21")
    conn.execute("INSERT OR IGNORE INTO schema_version (version, description) VALUES (21, 'v21')")
    conn.execute("INSERT INTO projects (id, name, repo_path) VALUES ('p1', 'repo', '/repo')")
    yield conn
    conn.close()


def _add_session(conn: sqlite3.Connection, session_id: str, messages: list[str]) -> None:
    conn.execute(
        "INSERT INTO sessions (id, project_id, session_type, started_at, last_activity_at, total_turns)"
        " VALUES (?, 'p1', 'claude', '2026-11-30', '2026-11-30', ?)",
        (session_id, len(messages)),
    )
    for number, message in enumerate(messages, start=1):
        conn.execute(
            "INSERT INTO turns (id, session_id, turn_number, user_message, content_hash, timestamp)"
            " VALUES (?, ?, ?, ?, 'h', '2026-11-30')",
            (f"{session_id}-t{number}", session_id, number, message),
        )


def _seed(conn: sqlite3.Connection) -> set[str]:
    expected = set()
    for index, prefix in enumerate(PREFIXES):
        _add_session(conn, f"backend-{index}", [_message(prefix)])
        expected.add(f"backend-{index}")
    _add_session(conn, "multi-turn", [_message(PREFIXES[0]), "follow-up"])
    _add_session(conn, "no-separator", [_message(PREFIXES[1], separator=False)])
    _add_session(conn, "other-prefix", [_message("You are reviewing an implementation plan")])
    _add_session(conn, "lower-case", [_message(PREFIXES[0].lower())])
    return expected


def _marked(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT id FROM sessions WHERE backend_call = 1")}


def _columns(conn: sqlite3.Connection) -> dict[str, tuple]:
    return {row[1]: (row[2].upper(), row[3], row[4]) for row in conn.execute("PRAGMA table_info(sessions)")}


def test_migration_v022_marks_only_single_turn_backend_sessions(v21_db):
    expected = _seed(v21_db)

    apply_migrations(v21_db, 21, 22)

    assert get_current_version(v21_db) == 22
    assert _marked(v21_db) == expected
    assert v21_db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == len(expected) + 4


def test_v22_replay_is_idempotent(v21_db):
    expected = _seed(v21_db)
    apply_migrations(v21_db, 21, 22)
    v21_db.execute("DELETE FROM schema_version WHERE version = 22")

    apply_migrations(v21_db, 21, 22)

    assert get_current_version(v21_db) == 22
    assert _marked(v21_db) == expected


def test_v22_rolls_back_when_version_insert_fails(v21_db):
    _seed(v21_db)
    v21_db.execute(
        """CREATE TRIGGER fail_v22_schema_version
        BEFORE INSERT ON schema_version
        WHEN NEW.version = 22
        BEGIN
            SELECT RAISE(ABORT, 'forced v22 failure');
        END"""
    )

    with pytest.raises(sqlite3.IntegrityError, match="forced v22 failure"):
        apply_migrations(v21_db, 21, 22)

    assert "backend_call" not in _columns(v21_db)
    assert get_current_version(v21_db) == 21


def test_fresh_schema_matches_migrated_v22(v21_db):
    apply_migrations(v21_db, 21, 22)
    fresh = get_memory_db()
    try:
        init_schema(fresh)
        assert _columns(fresh)["backend_call"] == ("INTEGER", 1, "0")
        assert _columns(fresh)["backend_call"] == _columns(v21_db)["backend_call"]
        assert get_current_version(fresh) == SCHEMA_VERSION == 22
    finally:
        fresh.close()
