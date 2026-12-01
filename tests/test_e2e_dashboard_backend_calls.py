"""The dashboard leaves EC's own backend-call sessions out of session metrics.

Fixture: one real session and three marked backend-call sessions. The unmarked
control holds the same rows with backend_call = 0, so every asserted count
differs between the two cases when a filter is missing.
"""

from __future__ import annotations

import sqlite3

import pytest

from entirecontext.core.dashboard import get_dashboard_stats

REAL = "real-session"
MARKED = ["backend-1", "backend-2", "backend-3"]


def _session(conn: sqlite3.Connection, session_id: str, project_id: str, *, backend_call: int, turns: int) -> None:
    conn.execute(
        "INSERT INTO sessions (id, project_id, session_type, started_at, last_activity_at, ended_at,"
        " total_turns, backend_call) VALUES (?, ?, 'claude', '2026-11-30T00:00:00', '2026-11-30T00:00:01',"
        " '2026-11-30T00:00:02', ?, ?)",
        (session_id, project_id, turns, backend_call),
    )


def _turn(conn: sqlite3.Connection, session_id: str, number: int, *, files: str | None = None) -> None:
    conn.execute(
        "INSERT INTO turns (id, session_id, turn_number, user_message, files_touched, content_hash, timestamp)"
        " VALUES (?, ?, ?, 'msg', ?, 'h', '2026-11-30T00:00:00')",
        (f"{session_id}-t{number}", session_id, number, files),
    )


def _checkpoint(conn: sqlite3.Connection, session_id: str) -> None:
    conn.execute(
        "INSERT INTO checkpoints (id, session_id, git_commit_hash) VALUES (?, ?, 'abc')",
        (f"{session_id}-ckp", session_id),
    )


def _event(conn: sqlite3.Connection, event_id: str, session_id: str | None) -> None:
    conn.execute(
        "INSERT INTO retrieval_events (id, session_id, source, search_type, target, query)"
        " VALUES (?, ?, 'hook', 'fts', 'decision', 'q')",
        (event_id, session_id),
    )


def _selection(conn: sqlite3.Connection, selection_id: str, event_id: str, session_id: str | None) -> None:
    conn.execute(
        "INSERT INTO retrieval_selections (id, retrieval_event_id, session_id, result_type, result_id)"
        " VALUES (?, ?, ?, 'decision', 'd1')",
        (selection_id, event_id, session_id),
    )


def _application(
    conn: sqlite3.Connection, application_id: str, session_id: str | None, selection_id: str | None, source_type: str
) -> None:
    conn.execute(
        "INSERT INTO context_applications (id, session_id, retrieval_selection_id, source_type, source_id,"
        " application_type) VALUES (?, ?, ?, ?, 'src', 'applied')",
        (application_id, session_id, selection_id, source_type),
    )


def _seed(conn: sqlite3.Connection, *, marked: int) -> None:
    project_id = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()[0]
    _session(conn, REAL, project_id, backend_call=0, turns=2)
    _turn(conn, REAL, 1, files='["a.py"]')
    _turn(conn, REAL, 2)
    _checkpoint(conn, REAL)
    _event(conn, "ev-real", REAL)
    _selection(conn, "sel-real", "ev-real", REAL)
    _application(conn, "app-real", REAL, "sel-real", "decision")
    for index, session_id in enumerate(MARKED):
        _session(conn, session_id, project_id, backend_call=marked, turns=1)
        _turn(conn, session_id, 1)
        _checkpoint(conn, session_id)
        _event(conn, f"ev-{session_id}-a", session_id)
        _event(conn, f"ev-{session_id}-b", session_id)
        _selection(conn, f"sel-{session_id}", f"ev-{session_id}-b", session_id)
        if index == 0:
            _application(conn, f"app-{session_id}", session_id, f"sel-{session_id}", "lesson")


@pytest.mark.parametrize("marked", [1, 0], ids=["marked", "unmarked-control"])
def test_dashboard_excludes_backend_call_sessions(ec_db, marked):
    _seed(ec_db, marked=marked)

    stats = get_dashboard_stats(ec_db)
    sessions = stats["sessions"]
    checkpoints = stats["checkpoints"]
    telemetry = stats["telemetry"]
    rates = telemetry["rates"]

    assert checkpoints["total"] == 4  # Non-goal: checkpoint totals keep every row.
    if marked:
        assert (sessions["total"], sessions["active"], sessions["ended"]) == (1, 0, 1)
        assert sessions["excluded_backend_calls"] == 3
        assert [row["id"] for row in sessions["recent"]] == [REAL]
        assert (checkpoints["changed_ended_sessions"], checkpoints["changed_ended_sessions_with_checkpoints"]) == (
            1,
            1,
        )
        assert telemetry["retrieval_events"] == {"total": 1, "sessions_with_retrieval": 1}
        assert telemetry["retrieval_selections"] == {"total": 1, "sessions_with_selection": 1}
        assert telemetry["context_applications"]["total"] == 1
        assert telemetry["context_applications"]["sessions_with_application"] == 1
        assert sessions["avg_turns_per_session"] == 2.0
        assert rates["turns_with_files_rate"] == 0.5
        assert checkpoints["checkpoint_coverage_rate"] == 1.0
        assert rates["retrieval_assisted_session_rate"] == 1.0
        assert rates["search_to_selection_rate"] == 1.0
        assert rates["applied_context_rate"] == 1.0
        assert rates["lesson_reuse_rate"] == 0.0
    else:
        assert sessions["total"] == 4
        assert sessions["excluded_backend_calls"] == 0
        assert checkpoints["changed_ended_sessions"] == 4
        assert telemetry["retrieval_events"]["total"] == 7
        assert telemetry["retrieval_selections"]["sessions_with_selection"] == 4
        assert telemetry["context_applications"]["total"] == 2
        assert telemetry["context_applications"]["sessions_with_application"] == 2
        assert rates["applied_context_rate"] == 0.5
        assert rates["lesson_reuse_rate"] == 0.5
        assert rates["search_to_selection_rate"] == pytest.approx(4 / 7)


def test_dashboard_keeps_rows_without_a_session(ec_db):
    """Telemetry rows with no session are not backend calls; the filter must keep them."""
    _seed(ec_db, marked=1)
    before = get_dashboard_stats(ec_db)["telemetry"]

    _event(ec_db, "ev-orphan", None)
    _selection(ec_db, "sel-orphan", "ev-orphan", None)
    _application(ec_db, "app-orphan", None, None, "decision")
    after = get_dashboard_stats(ec_db)["telemetry"]

    assert after["retrieval_events"]["total"] == before["retrieval_events"]["total"] + 1
    assert after["retrieval_selections"]["total"] == before["retrieval_selections"]["total"] + 1
    assert after["context_applications"]["total"] == before["context_applications"]["total"] + 1
