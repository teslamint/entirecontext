"""EC's own LLM backend calls must not be captured as sessions.

`CLIBackend` runs the Claude or Codex CLI, and those CLIs run EC's hooks. The
backend marks its child environment, and every capture entry point skips a
marked process.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from entirecontext.core.decisions import create_decision, record_decision_outcome
from entirecontext.core.llm import CLIBackend
from entirecontext.core.session import get_current_session
from entirecontext.core.telemetry import (
    record_context_application,
    record_retrieval_event,
    record_retrieval_selection,
)
from entirecontext.db import get_db
from entirecontext.hooks.codex_ingest import _save_state, ingest_codex_notify_event
from entirecontext.hooks.handler import handle_hook

MARKER = "EC_BACKEND_CALL"
HOOK_TYPES = ["SessionStart", "UserPromptSubmit", "Stop", "PostToolUse", "SessionEnd", "PostCommit"]


def _fake_cli(tmp_path: Path, *, exit_code: int = 0) -> Path:
    env_file = tmp_path / "child-env.txt"
    script = tmp_path / "bin" / "claude"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        f'#!/bin/sh\nenv > "{env_file}"\nprintf \'%s\' \'{{"result": "ok"}}\'\nexit {exit_code}\n',
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return env_file


def test_cli_backend_marks_child_environment(tmp_path, monkeypatch):
    monkeypatch.delenv(MARKER, raising=False)
    env_file = _fake_cli(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")

    assert CLIBackend("claude").complete("system", "user") == "ok"

    assert f"{MARKER}=1" in env_file.read_text(encoding="utf-8").splitlines()
    assert MARKER not in os.environ

    failing = tmp_path / "failing"
    failing_env = _fake_cli(failing, exit_code=1)
    monkeypatch.setenv("PATH", f"{failing / 'bin'}{os.pathsep}{os.environ['PATH']}")
    backend = CLIBackend("claude")
    with pytest.raises(RuntimeError):
        backend.complete("system", "user")
    assert f"{MARKER}=1" in failing_env.read_text(encoding="utf-8").splitlines()


def _row_counts(repo: Path) -> dict[str, int]:
    conn = get_db(str(repo))
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%_fts%'"
            )
        ]
        return {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}  # noqa: S608
    finally:
        conn.close()


def _payload(repo: Path) -> dict:
    return {
        "session_id": "s-backend-1",
        "cwd": str(repo),
        "source": "startup",
        "prompt": "hello",
        "tool_name": "Edit",
        "tool_input": {"file_path": "a.py"},
    }


@pytest.fixture
def quiet_workers(monkeypatch):
    """Hooks may start background workers; record launches instead of spawning processes."""
    launches: list[list[str]] = []

    def _fake_launch(repo_path, cmd, pid_name="worker", *, cwd=None):
        launches.append(cmd)
        return 0

    monkeypatch.setattr("entirecontext.core.async_worker.launch_worker", _fake_launch)
    return launches


@pytest.mark.parametrize("hook_type", HOOK_TYPES)
def test_hooks_skip_capture_for_backend_call(ec_repo, isolated_global_config, quiet_workers, monkeypatch, hook_type):
    before = _row_counts(ec_repo)
    monkeypatch.setenv(MARKER, "1")

    assert handle_hook(hook_type, data=_payload(ec_repo)) == 0

    assert _row_counts(ec_repo) == before
    assert quiet_workers == []


def test_hooks_capture_without_backend_marker(ec_repo, isolated_global_config, quiet_workers, monkeypatch):
    """Control: the same payload without the marker is captured."""
    monkeypatch.delenv(MARKER, raising=False)

    assert handle_hook("SessionStart", data=_payload(ec_repo)) == 0
    assert handle_hook("UserPromptSubmit", data=_payload(ec_repo)) == 0

    counts = _row_counts(ec_repo)
    assert counts["sessions"] == 1
    assert counts["turns"] == 1


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked-control"])
def test_backend_call_telemetry_is_not_attributed_to_open_session(
    ec_repo, isolated_global_config, quiet_workers, monkeypatch, marked
):
    """A backend child that runs `ec search` or an EC MCP tool has no session of its own.

    Its telemetry must not attach to the user's open session, or it would count toward
    that session's selections and applications.
    """
    from entirecontext.mcp import runtime

    monkeypatch.delenv(MARKER, raising=False)
    handle_hook("SessionStart", data=_payload(ec_repo))
    handle_hook("UserPromptSubmit", data=_payload(ec_repo))
    if marked:
        monkeypatch.setenv(MARKER, "1")

    conn = get_db(str(ec_repo))
    try:
        event_id = runtime.record_search_event(
            conn,
            query="q",
            search_type="fts",
            target="decision",
            result_count=0,
            latency_ms=1,
            workspace_root=str(ec_repo),
        )
        event_session = conn.execute("SELECT session_id FROM retrieval_events WHERE id = ?", (event_id,)).fetchone()[0]

        # A selection the user made earlier carries the user's session. A backend child
        # that applies it must not inherit that session.
        monkeypatch.delenv(MARKER, raising=False)
        decision = create_decision(conn, title="Use SQLite", rationale="r")
        user_event = runtime.record_search_event(
            conn,
            query="q",
            search_type="fts",
            target="decision",
            result_count=1,
            latency_ms=1,
            workspace_root=str(ec_repo),
        )
        selection_id = runtime.record_selection(
            conn, retrieval_event_id=user_event, result_type="decision", result_id=decision["id"]
        )
        if marked:
            monkeypatch.setenv(MARKER, "1")
        session_id, turn_id = runtime.detect_current_context(conn, str(ec_repo))
        application = record_context_application(
            conn, application_type="reference", selection_id=selection_id, session_id=session_id, turn_id=turn_id
        )
        application_session = conn.execute(
            "SELECT session_id FROM context_applications WHERE id = ?", (application["id"],)
        ).fetchone()[0]

        # A decision outcome tied to the user's selection, recorded from the same process.
        outcome = record_decision_outcome(
            conn,
            decision["id"],
            "accepted",
            retrieval_selection_id=selection_id,
            session_id=session_id,
            turn_id=turn_id,
        )
        outcome_session = conn.execute(
            "SELECT session_id FROM decision_outcomes WHERE id = ?", (outcome["id"],)
        ).fetchone()[0]

        # `ec context select` on the user's search event, from the same process.
        child_selection = record_retrieval_selection(conn, user_event, "decision", decision["id"])
        selection_session = conn.execute(
            "SELECT session_id FROM retrieval_selections WHERE id = ?", (child_selection["id"],)
        ).fetchone()[0]

        # `ec checkpoint create` without --session resolves the session the same way.
        current = get_current_session(conn, workspace_root=str(ec_repo))

        # The model can also learn the user's IDs and pass them explicitly.
        user_turn = conn.execute("SELECT id FROM turns WHERE session_id = 's-backend-1'").fetchone()[0]
        explicit = {"session_id": "s-backend-1", "turn_id": user_turn}
        explicit_event = record_retrieval_event(
            conn,
            source="mcp",
            search_type="fts",
            target="decision",
            query="q",
            result_count=0,
            latency_ms=1,
            **explicit,
        )
        explicit_application = record_context_application(
            conn, application_type="reference", source_type="decision", source_id=decision["id"], **explicit
        )
        explicit_outcome = record_decision_outcome(conn, decision["id"], "accepted", **explicit)
        explicit_sessions = [
            conn.execute(f"SELECT session_id FROM {table} WHERE id = ?", (row["id"],)).fetchone()[0]  # noqa: S608
            for table, row in (
                ("retrieval_events", explicit_event),
                ("context_applications", explicit_application),
                ("decision_outcomes", explicit_outcome),
            )
        ]
    finally:
        conn.close()

    expected = None if marked else "s-backend-1"
    assert event_session == expected
    assert application_session == expected
    assert outcome_session == expected
    assert selection_session == expected
    assert child_selection["session_id"] == expected
    assert (current["id"] if current else None) == expected
    assert explicit_sessions == [expected] * 3


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked-control"])
@pytest.mark.parametrize("command", ["checkpoint", "event"])
def test_backend_call_cannot_attach_cli_rows_to_a_named_session(
    ec_repo, isolated_global_config, quiet_workers, monkeypatch, marked, command
):
    """`ec checkpoint create --session S` and `ec event link E S` refuse inside a backend call."""
    from typer.testing import CliRunner

    from entirecontext.cli import app
    from entirecontext.core.event import create_event

    monkeypatch.delenv(MARKER, raising=False)
    handle_hook("SessionStart", data=_payload(ec_repo))
    conn = get_db(str(ec_repo))
    try:
        event_id = create_event(conn, title="release")["id"]
    finally:
        conn.close()
    if marked:
        monkeypatch.setenv(MARKER, "1")
    monkeypatch.chdir(ec_repo)

    args = (
        ["checkpoint", "create", "--session", "s-backend-1", "-m", "m"]
        if command == "checkpoint"
        else ["event", "link", event_id, "s-backend-1"]
    )
    result = CliRunner().invoke(app, args)

    table = "checkpoints" if command == "checkpoint" else "event_sessions"
    rows = _row_counts(ec_repo)[table]
    if marked:
        assert result.exit_code == 1
        assert rows == 0
    else:
        assert result.exit_code == 0, result.output
        assert rows == 1


def _write_codex_rollout(codex_home: Path, *, session_id: str, cwd: str) -> None:
    session_dir = codex_home / "sessions" / "2026" / "11" / "30"
    session_dir.mkdir(parents=True, exist_ok=True)
    records = [
        {"timestamp": "2026-11-30T00:00:00Z", "type": "session_meta", "payload": {"id": session_id, "cwd": cwd}},
        {
            "timestamp": "2026-11-30T00:00:01Z",
            "type": "response_item",
            "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hello"}]},
        },
        {
            "timestamp": "2026-11-30T00:00:02Z",
            "type": "response_item",
            "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "world"}]},
        },
    ]
    path = session_dir / f"rollout-2026-11-30T00-00-00-{session_id}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked-control"])
def test_codex_notify_skips_ingest_but_forwards_upstream(ec_repo, tmp_path, monkeypatch, marked):
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("EC_CODEX_NOTIFY_RUNNING", raising=False)
    upstream_log = tmp_path / "upstream.log"
    _save_state(str(ec_repo), {"upstream_notify": ["sh", "-c", f'echo called >> "{upstream_log}"']})
    codex_home = tmp_path / "codex-home"
    session_id = "s-codex-backend"
    _write_codex_rollout(codex_home, session_id=session_id, cwd=str(ec_repo))
    if marked:
        monkeypatch.setenv(MARKER, "1")
    else:
        monkeypatch.delenv(MARKER, raising=False)

    ingest_codex_notify_event(
        {"thread_id": session_id, "cwd": str(ec_repo), "codex_home": str(codex_home)},
        payload_text="",
    )

    assert upstream_log.read_text(encoding="utf-8").splitlines() == ["called"]
    counts = _row_counts(ec_repo)
    if marked:
        assert counts["sessions"] == 0
        assert counts["turns"] == 0
    else:
        assert counts["sessions"] == 1
        assert counts["turns"] == 1
