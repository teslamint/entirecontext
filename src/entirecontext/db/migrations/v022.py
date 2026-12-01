"""Migration to schema v22: mark sessions that are EC's own LLM backend calls.

`CLIBackend` runs the Claude or Codex CLI, and those CLIs ran this repository's
hooks, so each assessment, extraction, and intent-summary call was recorded as
a one-turn session. New calls carry `EC_BACKEND_CALL` and are not captured.
This migration marks the rows recorded before that fix. It deletes nothing.
"""

from __future__ import annotations

import sqlite3

# Opening words of the six system prompts EC sent through CLIBackend, as of
# schema v22. Literal copies: a later prompt edit must not re-mark history.
BACKEND_PROMPT_PREFIXES: tuple[str, ...] = (
    "You are a futures analyst grounded in Kent Beck",
    "You are reviewing a coding session for architectural",
    "You are reviewing a checkpoint's code change summary",
    "You are reviewing an assessment of a code change",
    "You are reviewing a git commit patch for architectural",
    "Summarize the user's intent and goals from this coding session",
)

# CLIBackend.complete() joins the system prompt and the input with this separator.
_SEPARATOR = "\n\n---\n\n"


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _add_backend_call_column(conn: sqlite3.Connection) -> None:
    columns = _columns(conn, "sessions")
    if columns and "backend_call" not in columns:
        conn.execute("ALTER TABLE sessions ADD COLUMN backend_call INTEGER NOT NULL DEFAULT 0")


def _mark_backend_call_sessions(conn: sqlite3.Connection) -> None:
    # Partial schemas (migration-chain test stubs) have nothing to mark.
    if "backend_call" not in _columns(conn, "sessions") or not {
        "session_id",
        "turn_number",
        "user_message",
    } <= _columns(conn, "turns"):
        return
    # substr() equality instead of LIKE: case-sensitive, and '_' or '%' in a prefix stay literal.
    prefix_match = " OR ".join("substr(t.user_message, 1, length(?)) = ?" for _ in BACKEND_PROMPT_PREFIXES)
    params: list[str] = [_SEPARATOR]
    for prefix in BACKEND_PROMPT_PREFIXES:
        params.extend([prefix, prefix])
    conn.execute(
        "UPDATE sessions SET backend_call = 1 WHERE id IN ("
        " SELECT t.session_id FROM turns t"
        " WHERE t.turn_number = 1"
        " AND NOT EXISTS (SELECT 1 FROM turns t2 WHERE t2.session_id = t.session_id AND t2.turn_number > 1)"
        " AND instr(t.user_message, ?) > 0"
        f" AND ({prefix_match}))",  # noqa: S608 - placeholders only; values are bound
        params,
    )


MIGRATION_STEPS = [
    _add_backend_call_column,
    _mark_backend_call_sessions,
]
