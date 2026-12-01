---
schema: plan/v1
title: Skip Capture of EC's Own LLM Backend Calls
type: fix
status: done
completed_by: 11932f40e41a18dd47438b71e47d6f97c1225cfa
date: 2026-11-30
execution: code
origin: docs/specs/2026-11-30-skip-backend-session-capture-design.md
body_seal: d04f669d5219776ec9df4873626001d99e8ac9f68cdf1786a7043c6fd9d24557
---

# Skip Capture of EC's Own LLM Backend Calls Plan

## Goal

Stop EC's hooks from recording EC's own Claude CLI and Codex CLI backend calls, mark the existing rows, and remove marked sessions from the dashboard's session-derived metrics. No row is deleted.

## Assumption Recheck

All commands ran from the main checkout (`~/workspace/entirecontext`) against its database (schema v21), with the worktree at `e2b412f`, observed 2026-11-30T13:42:05Z to 13:43:58Z. New sessions were captured between the spec run and this run, so counts drift upward by a few rows. Commands R1-R5 are in the fence after the table.

| Approved claim | Command | Fresh evidence | Outcome |
|---|---|---|---|
| Environment variable reaches the Claude CLI hooks | R1 | claude 2.1.332: exit 0, marker in 2 hook lines | match |
| Environment variable reaches the Codex CLI notify | R1 | codex-cli 0.172.0: exit 0, marker in 1 notify line | match |
| Predicate marks 1,887 of 2,704 (1,879 claude, 8 codex) | R2 | 1,889 of 2,711 (1,881 claude, 8 codex) | match (+2 new backend calls) |
| Broad match 1,891; 4 without separator; 0 separator rows unmarked; none multi-turn | R2 | 1,893 / 1,889 with separator / 4 without / 0 multi-turn; `broad_with_sep_not_marked` 0 | match |
| Denominator 1,931 → 178; numerator 8, none marked | R2 | 1,936 → 181; numerator 8; `numerator_in_marked` 0 | match (SC4 bound "at most 181" holds exactly) |
| Dependent rows | R2 | retrieval_events 3,138/4,028; checkpoints 1,849/2,487; assessments 1,848/2,421; context_applications 9/109 | match |
| Feedback split 807 / 540 / 570 / 267 | R2 | 811 / 542 / 573 / 269 | match |
| Lesson-reuse inputs after exclusion 100 / 22 | R2 | 100 / 22 | match |
| 66 marked sessions never ended | R2 | 66 | match |
| Hooks installed only at project level | R3 | only `.claude/settings.local.json` | match |
| Claude CLI bare mode never reads OAuth | R4 | help text "OAuth and keychain are never read" present | match |
| `json_extract` raises on invalid JSON; 0 invalid rows | R5 | raises `malformed JSON`; 0 invalid rows | match |
| Column filter cheaper than JSON filter | R5 | column 9.32 ms, JSON 12.47 ms (+34%; spec run +43%) on a loaded machine; both return 181 | match (ordering holds; absolute times vary with load) |

```bash implementation-only reason=assumption-recheck-commands
# R1
bash docs/specs/evidence/2026-11-30-env-inheritance-probe.sh
# R2
sqlite3 -readonly .entirecontext/db/local.db < docs/specs/evidence/2026-11-30-backend-session-census.sql
# R3
rg -l "ec hook handle" .claude/settings.json .claude/settings.local.json ~/.claude/settings.json
# R4
claude --help
# R5
uv run python docs/specs/evidence/2026-11-30-filter-cost.py .entirecontext/db/local.db
```

Contradictions would require a committed addendum under `docs/deviations/` before finalization; none were found.

SC4 database: a fixed copy taken at 2026-11-30T13:42:22Z with the fence below (SHA-256 prefix `6aa74760fc9017e8`, schema v21, ignored by git). On it, the census gives `denominator_now` 1,936, `denominator_after` 181, `numerator_now` 8. U5 measures SC4 on this file so the bound cannot drift.

```bash implementation-only reason=sc4-snapshot
sqlite3 -readonly .entirecontext/db/local.db ".backup '.release-loop/runs/skip-backend-session-capture/evidence/sc4-snapshot.db'"
```

## Architecture notes

- Governing records: spec `docs/specs/2026-11-30-skip-backend-session-capture-design.md` (approved `e2b412f`). EC decisions `a3dcb0e8` and `683591c1` keep the `applied_context_rate` formula; this plan changes only which rows count as sessions, so it refines them. U6 records that outcome.
- Known Pattern: `hooks/codex_ingest.py:_run_upstream_notify` already uses an environment guard (`EC_CODEX_NOTIFY_RUNNING`) and builds a child environment with `{**os.environ, KEY: "1"}`. `CLIBackend.complete()` copies that construction. It never writes `os.environ`.
- Known Pattern: `db/migrations/v021.py` uses callable steps that check `PRAGMA table_info` before `ALTER TABLE ADD COLUMN`, and `tests/test_migration_v021.py` covers rejection, replay, a forced version-insert rollback, and fresh-schema parity. v22 copies that shape.
- `apply_migrations` wraps each version's steps and the `schema_version` insert in one transaction, so the marking `UPDATE` rolls back with the column if the version insert fails.
- The migration predicate is the census predicate from `docs/specs/evidence/2026-11-30-backend-session-census.sql` lines 8-18, with the six prefixes held as literals in `v022.py`. A later edit to a production prompt does not re-mark history.
- `handle_hook()` (`hooks/handler.py:23`) is the single dispatcher for every hook-handle CLI call. Its only production caller is `cli/hook_cmds.py:38`. The marker check goes before `read_stdin_json()` so no stdin is consumed and no handler runs.
- `ingest_codex_notify_event()` keeps its `_run_upstream_notify` call before the marker check, so other notify consumers still see the event (spec S3).
- `get_dashboard_stats()` (`core/dashboard.py:19`) has these session-derived queries: sessions totals, recent sessions, turns totals, retrieval events total, retrieval sessions, retrieval selections total, sessions with selection, events with selection, context applications, sessions with application, changed ended sessions, and changed ended sessions with checkpoints. Each gets a `backend_call = 0` condition through its `sessions` join. Tables without a session join (`retrieval_events`, `retrieval_selections`, `context_applications`) filter with `session_id IS NULL OR session_id NOT IN (SELECT id FROM sessions WHERE backend_call = 1)`, so rows with no session stay counted. Checkpoint and assessment totals are not filtered (spec Non-goals).
- Callers of `get_dashboard_stats`: `cli/dashboard_cmds.py:34` and `mcp/tools/misc.py:35`. Both pass the returned dict through. The new key `sessions.excluded_backend_calls` appears in both outputs with no caller change; the CLI prints it on the Sessions line.

## File structure

| File | Action | Responsibility |
|---|---|---|
| `src/entirecontext/core/llm.py` | Modify | `CLIBackend.complete()` passes the marker in the child environment. |
| `src/entirecontext/hooks/handler.py` | Modify | `handle_hook()` returns 0 when the marker is set. |
| `src/entirecontext/hooks/codex_ingest.py` | Modify | Skip ingestion after the upstream forward when the marker is set. |
| `tests/test_e2e_backend_call_capture.py` | Create | Marker, hook, and codex tests (U1, U2). |
| `src/entirecontext/db/migrations/v022.py` | Create | Add `sessions.backend_call`; mark existing rows. |
| `src/entirecontext/db/migrations/__init__.py` | Modify | Range to 23. |
| `src/entirecontext/db/schema.py` | Modify | `SCHEMA_VERSION = 22`; column in the fresh `sessions` DDL. |
| `tests/test_migration_v022.py` | Create | Marking, replay, rollback, parity (U3). |
| `src/entirecontext/core/dashboard.py` | Modify | Exclude marked sessions; report the excluded count. |
| `src/entirecontext/cli/dashboard_cmds.py` | Modify | Print the excluded count on the Sessions line. |
| `tests/test_e2e_dashboard_backend_calls.py` | Create | Dashboard exclusion E2E (U4). |
| `docs/adr/0024-exclude-ec-backend-calls-from-session-metrics.md` | Create | ADR for the metric redefinition. |
| `docs/spec.md` | Modify | Document `EC_BACKEND_CALL`, `sessions.backend_call`, and the dashboard exclusion. |
| `CHANGELOG.md` | Modify | `[Unreleased]` entry naming schema v22 (`tests/test_contract_sync.py` requires it). |
| `ROADMAP.md` | Modify | Close the v0.19.0 row; update the `applied_context_rate` row with the post-migration value. |

## Scenario coverage map

| Scenario | Unit chain | Scenario evidence |
|---|---|---|
| S1 Maintainer reads the dashboard | U3 → U4 → U5 | `test_dashboard_excludes_backend_call_sessions`; SC4 measurement on the pinned snapshot (U5) |
| S2 SessionEnd runs enrichment | U1 → U2 | `test_cli_backend_marks_child_environment` plus `test_hooks_skip_capture_for_backend_call` |
| S3 Codex backend | U1 → U2 | `test_codex_notify_skips_ingest_but_forwards_upstream` |
| S4 Existing database upgrade | U3 → U5 | `test_migration_v022_marks_only_single_turn_backend_sessions`; U5 migration of the pinned snapshot marks 1,889 rows and deletes none |
| S5 User's own reviewer session | U2 → U3 | unmarked control in `test_hooks_skip_capture_for_backend_call`; no-separator row in `test_migration_v022_marks_only_single_turn_backend_sessions` |

## Implementation Units

## U1: Marker in the backend child environment

Execution note: test-first

Files:
  Modify: `src/entirecontext/core/llm.py`
  Test: `tests/test_e2e_backend_call_capture.py`

Interfaces:
  Consumes: `CLIBackend(command: str = "codex", model: str | None = None)`, `CLIBackend.complete(system: str, user: str) -> str`.
  Produces: module constant `BACKEND_CALL_ENV = "EC_BACKEND_CALL"` in `core/llm.py`; `CLIBackend.complete` passes `env={**os.environ, BACKEND_CALL_ENV: "1"}` to `subprocess.run`.

Test scenarios:
  happy: `test_cli_backend_marks_child_environment`. A fake `claude` script in `tmp_path` is first on `PATH`. It writes its environment to a file and prints `{"result": "ok"}`. `CLIBackend("claude").complete("s", "u")` returns `"ok"`, and the file contains `EC_BACKEND_CALL=1`.
  edge: the same test asserts `"EC_BACKEND_CALL" not in os.environ` after the call.
  error: the same fake script exiting 1 still raises `RuntimeError`, and the environment file still contains the marker (the marker does not depend on success).
  integration: Covers S2 together with U2.

Steps:
  1. Write `tests/test_e2e_backend_call_capture.py::test_cli_backend_marks_child_environment` with the three assertions above. Use `monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")` and `monkeypatch.delenv("EC_BACKEND_CALL", raising=False)`.
  2. Run the U1 red check in the fence below; confirm it fails because the environment file has no marker.
  3. In `core/llm.py`, add `BACKEND_CALL_ENV = "EC_BACKEND_CALL"` and pass `env={**os.environ, BACKEND_CALL_ENV: "1"}` in the `subprocess.run` call of `CLIBackend.complete`.
  4. Rerun the U1 checks in the fence below; both pass.
  5. Commit U1 together with U2 (subject in U2 step 6).

```bash implementation-only reason=u1-checks
uv run pytest -q tests/test_e2e_backend_call_capture.py -k test_cli_backend_marks_child_environment
uv run pytest -q tests/test_llm.py
```

Acceptance: the U1 test passes. Negative control: with the `env=` argument removed, the test fails on the marker assertion; with a global `os.environ` write instead, it fails on the parent-environment assertion.

## U2: Hooks and codex ingest skip marked calls

Execution note: test-first

Files:
  Modify: `src/entirecontext/hooks/handler.py`, `src/entirecontext/hooks/codex_ingest.py`
  Test: `tests/test_e2e_backend_call_capture.py`

Interfaces:
  Consumes: `handle_hook(hook_type: str | None = None, *, data: dict[str, Any] | None = None) -> int`; `ingest_codex_notify_event(payload: dict[str, Any], *, payload_text: str = "") -> None`; `BACKEND_CALL_ENV` from `core/llm.py`.
  Produces: `handle_hook` returns 0 and does nothing when `os.environ.get(BACKEND_CALL_ENV)` is non-empty. `ingest_codex_notify_event` returns right after `_run_upstream_notify(state_root, payload_text)` when the marker is set.

Test scenarios:
  happy: `test_hooks_skip_capture_for_backend_call`, parametrized over `SessionStart`, `UserPromptSubmit`, `Stop`, `PostToolUse`, `SessionEnd`, `PostCommit`. Fixture `ec_repo`; payload `{"session_id": "s-1", "cwd": str(ec_repo), "prompt": "hello", "tool_name": "Edit", "tool_input": {"file_path": "a.py"}}`. With `monkeypatch.setenv("EC_BACKEND_CALL", "1")`, the result is 0 and the row count of every table listed by `SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%_fts%'` is unchanged.
  edge: the same test's unmarked control. Without the variable, `SessionStart` then `UserPromptSubmit` with the same payload create exactly one `sessions` row and one `turns` row. A `handle_hook` that always returns 0 fails this control.
  error: `test_codex_notify_skips_ingest_but_forwards_upstream`. Write a Codex rollout file and upstream state as `tests/test_codex_ingest.py::test_ingest_codex_notify_event_creates_session_and_turn` and `::test_run_upstream_notify_sets_reentrance_guard_in_child_env` do. The upstream command is a POSIX shell one-liner that appends the line "called" to `<tmp>/upstream.log`. With the marker: `upstream.log` has one line and `sessions` has 0 rows. Without it (control): one session and one turn.
  integration: Covers S2 and S3; the unmarked control also walks S5 for new sessions.

Steps:
  1. Write both tests in `tests/test_e2e_backend_call_capture.py`.
  2. Run the U2 red check in the fence below; confirm the marked cases fail because rows are created.
  3. In `hooks/handler.py`, at the top of `handle_hook` before `read_stdin_json()`, return 0 when the marker is set. Import `BACKEND_CALL_ENV` from `..core.llm` and `os`.
  4. In `hooks/codex_ingest.py`, after `_run_upstream_notify(state_root, payload_text)`, return when the marker is set.
  5. Run the U2 regression check in the fence below; all pass.
  6. Commit U1 and U2 together with the subject "fix(hooks): stop capturing EC's own backend calls".

```bash implementation-only reason=u2-checks
uv run pytest -q tests/test_e2e_backend_call_capture.py
uv run pytest -q tests/test_e2e_backend_call_capture.py tests/test_handler.py tests/test_codex_ingest.py tests/test_hook_cmds.py
```

Acceptance: the two tests pass. Negative controls: removing the `handle_hook` check fails every marked case; moving the codex check above `_run_upstream_notify` fails the `upstream.log` assertion.

## U3: Migration v22 marks existing backend-call sessions

Execution note: test-first

Files:
  Create: `src/entirecontext/db/migrations/v022.py`
  Modify: `src/entirecontext/db/migrations/__init__.py` (`range(2, 23)`), `src/entirecontext/db/schema.py` (`SCHEMA_VERSION = 22`; add `backend_call INTEGER NOT NULL DEFAULT 0` after `git_branch TEXT` in `TABLES["sessions"]`)
  Test: `tests/test_migration_v022.py`

Interfaces:
  Consumes: `apply_migrations(conn, from_version, to_version)`, `init_schema(conn)`, `get_current_version(conn)` from `entirecontext.db.migration`; `get_memory_db()` from `entirecontext.db.connection`.
  Produces: `v022.MIGRATION_STEPS = [_add_backend_call_column, _mark_backend_call_sessions]`; module constant `BACKEND_PROMPT_PREFIXES: tuple[str, ...]` with the six literal prefixes below; `sessions.backend_call INTEGER NOT NULL DEFAULT 0`.

The six prefixes, copied from the census SQL, in order:

```text
You are a futures analyst grounded in Kent Beck
You are reviewing a coding session for architectural
You are reviewing a checkpoint's code change summary
You are reviewing an assessment of a code change
You are reviewing a git commit patch for architectural
Summarize the user's intent and goals from this coding session
```

Marking rule: set `backend_call = 1` where the session has a turn 1, has no turn with `turn_number > 1`, turn 1's `user_message` contains `char(10)||char(10)||'---'||char(10)||char(10)`, and it starts with one prefix. Match a prefix with `substr(user_message, 1, length(?)) = ?`, not `LIKE`, so `_` and `%` in a prefix are literal and matching is case-sensitive.

Test scenarios:
  happy: `test_migration_v022_marks_only_single_turn_backend_sessions`. A v21 database built with `init_schema` on a fresh connection and then downgraded to version 21 (drop the column with `ALTER TABLE sessions DROP COLUMN backend_call`, delete the v22 `schema_version` row). Rows: six single-turn sessions, one per prefix, each first message = prefix + " text\n\n---\n\nbody". Expected after `apply_migrations(conn, 21, 22)`: exactly those six have `backend_call = 1`.
  edge: in the same fixture, three sessions stay 0: a prefix session with a second turn, a prefix session without the separator, and a separator session whose first message starts with "You are reviewing an implementation plan". A seventh control row is the first prefix in lower case and stays 0.
  error: `test_v22_rolls_back_when_version_insert_fails`. A trigger aborts the version-22 insert. Expected: `sqlite3.IntegrityError`, no `backend_call` column, version still 21.
  integration: `test_v22_replay_is_idempotent` (reset the version row to 21 and apply again: no error, same six marked) and `test_fresh_schema_matches_migrated_v22` (column type, `NOT NULL`, and default equal between `init_schema` and migrated databases). Covers S4 and S5.

Steps:
  1. Write the four tests in `tests/test_migration_v022.py`, following `tests/test_migration_v021.py`.
  2. Run the U3 red check in the fence below; confirm failure on the missing module.
  3. Create `v022.py`: `_add_backend_call_column` adds the column only when `PRAGMA table_info(sessions)` lacks it; `_mark_backend_call_sessions` runs one `UPDATE sessions SET backend_call = 1 WHERE id IN (...)` with the rule above and the prefixes as bound parameters.
  4. Update `__init__.py` and `schema.py`.
  5. Run the U3 regression check in the fence below; all pass.
  6. Commit with the subject "feat(db): mark EC backend-call sessions in schema v22".

```bash implementation-only reason=u3-checks
uv run pytest -q tests/test_migration_v022.py
uv run pytest -q tests/test_migration_v022.py tests/test_migration_v021.py tests/test_db_schema.py
```

Acceptance: the four tests pass. Negative controls: a predicate without the turn-count condition marks the multi-turn row; one without the separator marks the no-separator row; `LIKE` matching marks the lower-case row. Each fails the edge assertion.

## U4: Dashboard excludes marked sessions

Execution note: test-first

Files:
  Modify: `src/entirecontext/core/dashboard.py`, `src/entirecontext/cli/dashboard_cmds.py`
  Test: `tests/test_e2e_dashboard_backend_calls.py`

Interfaces:
  Consumes: `get_dashboard_stats(conn, since: str | None = None, limit: int = 10) -> dict`; `sessions.backend_call` from U3.
  Produces: every session-derived count excludes `backend_call = 1` sessions; new key `stats["sessions"]["excluded_backend_calls"]: int` counts marked sessions, using the same `since` filter as `sessions.total`.

Test scenarios:
  happy: `test_dashboard_excludes_backend_call_sessions` with the spec fixture. One ended real session: two turns (one with `files_touched='["a.py"]'`), one checkpoint, one retrieval event with one selection and one `decision` application on it. Three ended marked single-turn sessions: each with a checkpoint, one retrieval event without a selection, and a second event with one selection. One of them also has a `lesson` application on its selection. Expected: `sessions.total` 1, `active` 0, `ended` 1, `excluded_backend_calls` 3, `sessions.recent` IDs equal the real session only; `changed_ended_sessions` 1 and `changed_ended_sessions_with_checkpoints` 1; `retrieval_events.total` 1, `sessions_with_retrieval` 1, `retrieval_selections.total` 1, `sessions_with_selection` 1, `context_applications.total` 1, `sessions_with_application` 1; rates `avg_turns_per_session` 2.0, `turns_with_files_rate` 0.5, `checkpoint_coverage_rate` 1.0, `retrieval_assisted_session_rate` 1.0, `search_to_selection_rate` 1.0, `applied_context_rate` 1.0, `lesson_reuse_rate` 0.0.
  edge: the unmarked control (same rows, `backend_call = 0`): `sessions.total` 4, `changed_ended_sessions` 4, `retrieval_events.total` 7, `sessions_with_selection` 4, `context_applications.total` 2, `sessions_with_application` 2, `applied_context_rate` 0.5, `lesson_reuse_rate` 0.5, `search_to_selection_rate` 4/7. The spec's SC5 states 0.25 for this control; `docs/deviations/2026-11-30-backend-call-sc5-control-rate.md` records why 0.5 is correct for this fixture.
  error: a retrieval event and a context application with `session_id IS NULL` stay counted in both cases (the filter must not drop session-less rows). Assert `retrieval_events.total` and `context_applications.total` each rise by 1 when such rows are added to the marked fixture.
  integration: Covers S1. Also assert `checkpoints.total` = 4 in both cases (Non-goal: totals keep all rows).

Steps:
  1. Write the test with the fixture built through direct SQL on `ec_db` (insert sessions with `backend_call`, turns, checkpoints, `retrieval_events`, `retrieval_selections`, `context_applications`). Parametrize marked versus unmarked.
  2. Run the U4 red check in the fence below; confirm the marked case fails on `sessions.total`.
  3. Add the conditions listed in Architecture notes to each session-derived query in `get_dashboard_stats`, including the `since` variants. Add the `excluded_backend_calls` query and key.
  4. In `cli/dashboard_cmds.py`, append "excluded backend calls: N" to the Sessions line when N is non-zero.
  5. Run the U4 regression check in the fence below. Change a `tests/test_dashboard.py` assertion only where the new key changes an exact-dict comparison.
  6. Commit with the subject "fix(dashboard): exclude EC backend-call sessions from session metrics".

```bash implementation-only reason=u4-checks
uv run pytest -q tests/test_e2e_dashboard_backend_calls.py
uv run pytest -q tests/test_e2e_dashboard_backend_calls.py tests/test_dashboard.py
```

Acceptance: the test passes in both parametrizations. Negative control: removing the filter from any one session-derived query changes at least one asserted value (the round-5 spec review verified this per query).

## U5: Measure SC4 on the pinned snapshot

Execution note: skip-test-first (measurement only; no production code)

Files:
  Modify: none (writes only under the ignored run directory)
  Test: none

Interfaces:
  Consumes: `check_and_migrate(conn)` from `entirecontext.db`, `get_dashboard_stats(conn)` from `entirecontext.core.dashboard`.
  Produces: `.release-loop/runs/skip-backend-session-capture/evidence/U5/sc4.txt`.

Test scenarios:
  happy: on a copy of the pinned snapshot, `sessions_with_selection` ≤ 181 and `sessions_with_application` = 8 after migration.
  edge: the same measurement with the main checkout's code at `1ffe4aa` (no filter, no migration) reports 1,936 and 8.
  error: if the migrated copy reports 0 applications, the exclusion dropped real sessions; stop and return to U4.
  integration: Covers S1 and S4.

Steps:
  1. Run the U5 measurement in the fence below from the worktree, then the baseline half from the main checkout.
  2. Save both outputs, the commands, and a UTC timestamp to `evidence/U5/sc4.txt`.

```bash implementation-only reason=u5-sc4-measurement
set -euo pipefail
run_dir=.release-loop/runs/skip-backend-session-capture/evidence
mkdir -p "$run_dir/U5"
cp "$run_dir/sc4-snapshot.db" /tmp/ec-sc4-after.db
cp "$run_dir/sc4-snapshot.db" /tmp/ec-sc4-before.db
measure='import sqlite3, sys
from entirecontext.core.dashboard import get_dashboard_stats
from entirecontext.db.connection import _ECConnection, _configure_connection
conn = sqlite3.connect(sys.argv[1], factory=_ECConnection); _configure_connection(conn)
if sys.argv[2] == "migrate":
    from entirecontext.db import check_and_migrate
    check_and_migrate(conn)
s = get_dashboard_stats(conn); t = s["telemetry"]
print(sys.argv[2], t["retrieval_selections"]["sessions_with_selection"], t["context_applications"]["sessions_with_application"],
      s["sessions"]["total"], s["sessions"].get("excluded_backend_calls"), conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0])'
{ date -u +%Y-%m-%dT%H:%M:%SZ
  uv run python -c "$measure" /tmp/ec-sc4-after.db migrate
  (cd ~/workspace/entirecontext && uv run python -c "$measure" /tmp/ec-sc4-before.db baseline)
} | tee "$run_dir/U5/sc4.txt"
```

Acceptance: after migration `sessions_with_selection` ≤ 181, `sessions_with_application` = 8, `excluded_backend_calls` = 1,889, and the row count of `sessions` = 2,711 (no row deleted). Baseline: 1,936 and 8.

## U6: Records and documentation

Execution note: skip-test-first (documentation)

Files:
  Create: `docs/adr/0024-exclude-ec-backend-calls-from-session-metrics.md`
  Modify: `docs/spec.md`, `CHANGELOG.md`, `ROADMAP.md`
  Test: `tests/test_contract_sync.py` (existing)

Interfaces:
  Consumes: U5 numbers.
  Produces: ADR 0024; EC decision record; `[Unreleased]` CHANGELOG entry naming `v22`.

Test scenarios:
  happy: the contract-sync test passes with `SCHEMA_VERSION = 22`.
  edge: decision document verification passes.
  error: not applicable: documentation only, no code path.
  integration: not applicable: leaf unit.

Steps:
  1. Write ADR 0024 (Context, Decision, Consequences) with the U5 numbers and the decision that the Maturity 75 gate still requires `applied_context_rate ≥ 10%`.
  2. Create the EC decision with the `ec_decision_create` MCP tool, linking `core/llm.py`, `hooks/handler.py`, `core/dashboard.py`, `db/migrations/v022.py`. Record outcome `refined` on `a3dcb0e8` and `683591c1`.
  3. In `docs/spec.md`, document `EC_BACKEND_CALL`, `sessions.backend_call`, and the dashboard exclusion, in ASD-STE100 style.
  4. In `CHANGELOG.md` `[Unreleased]` → Fixed, add one entry naming schema v22, the marker, and the before/after rate, with the PR number once known.
  5. In `ROADMAP.md`, mark the v0.19.0 row `[x]` with the U5 numbers, and update the `applied_context_rate ≥ 10%` row to the post-migration value.
  6. Run the U6 checks in the fence below.
  7. Commit with the subject "docs: record backend-call exclusion (ADR 0024, schema v22)".

```bash implementation-only reason=u6-checks
uv run pytest -q tests/test_contract_sync.py
uv run ec decision verify-docs
git diff --check
```

Acceptance: all three checks pass.

## Spec Test Disposition

| Spec test | Disposition | Plan test(s) | Rationale |
|---|---|---|---|
| `test_cli_backend_marks_child_environment` | retained | `test_cli_backend_marks_child_environment` | U1 |
| `test_hooks_skip_capture_for_backend_call` | retained | `test_hooks_skip_capture_for_backend_call` | U2 |
| `test_codex_notify_skips_ingest_but_forwards_upstream` | retained | `test_codex_notify_skips_ingest_but_forwards_upstream` | U2 |
| `test_migration_v022_marks_only_single_turn_backend_sessions` | retained | `test_migration_v022_marks_only_single_turn_backend_sessions` | U3 |
| `test_dashboard_excludes_backend_call_sessions` | retained | `test_dashboard_excludes_backend_call_sessions` | U4 |

## Verification procedure

- Each unit: its tests fail before the change and pass after; apply the negative controls named in each unit's Acceptance once.
- Pre-implementation baseline, recorded before U1: no file under `src/` mentions `EC_BACKEND_CALL`, and `SCHEMA_VERSION` is 21. The validator checks this recorded evidence in its validate mode and does not rerun it, so the evidence stays valid after U1-U3 change both facts.

```bash plan-check id=baseline-no-backend-marker expected-status=0 evidence=docs/plans/evidence/2026-11-30-001-fix-skip-backend-session-capture-plan-be69be454ccc/baseline-no-backend-marker.json
set -euo pipefail
test -z "$(git grep -l 'EC_BACKEND_CALL' -- src || true)"
grep -q '^SCHEMA_VERSION = 21$' src/entirecontext/db/schema.py
```

- After U6: run the repository gate.

```bash implementation-only reason=repository-gate
UV_NO_BUILD_ISOLATION=1 uv run pytest -q --basetemp=/tmp/ecbc
uv run ruff check .
uv run ruff format --check .
uv run mypy src/entirecontext/
```

- Smoke before merge: in a temporary repository with a temporary `HOME`, send one SessionStart payload through the hook-handle CLI with the marker set, and confirm `sessions` stays empty.

```bash implementation-only reason=pre-merge-smoke
set -euo pipefail
smoke=$(mktemp -d)
export HOME="$smoke/home"; mkdir -p "$HOME"
git -C "$smoke" init -q repo
(cd "$smoke/repo" && uv run --project ~/workspace/entirecontext/.worktrees/skip-backend-session-capture ec init >/dev/null)
echo "{\"session_id\":\"smoke-1\",\"cwd\":\"$smoke/repo\"}" | EC_BACKEND_CALL=1 uv run --project ~/workspace/entirecontext/.worktrees/skip-backend-session-capture ec hook handle --type SessionStart
sqlite3 "$smoke/repo/.entirecontext/db/local.db" "SELECT COUNT(*) FROM sessions"
rm -rf "$smoke"
```

## Mutation/failure-state matrix

No stateful ceremony in the deliverable; no mutation/failure-state matrix required.

The schema migration changes persisted state on upgrade, but it runs inside `apply_migrations`'s single transaction, is idempotent on replay, and U3 tests forced failure (a version-insert abort rolls back the column and the marks). It publishes nothing outside the local database.

## Carry-forward trigger audit

Audited `ROADMAP.md` on this branch at `e2b412f` (origin/main `1ffe4aa`): 9 open checkbox rows.

| Open row | Trigger class | Observation | Disposition |
|---|---|---|---|
| Stop capturing EC's own LLM backend sessions (v0.19.0) | event-based | This plan implements it | Folded in: U1-U6; closed in U6 step 5 |
| applied_context_rate ≥ 10% | drift-based | Value changes from 0.4% to 4.5% after U3 and U4 | Fired: U6 step 5 updates the row's measured value; the row stays open |
| Pin console width for CLI tests | edit-based (`tests/conftest.py`) | Not in File structure | Not fired. New tests compare dashboard values, not Rich output |
| Plan validator rejects `file.py::test` identifiers | edit-based (`scripts/validate_plan.py`) | Not edited; this plan's Spec tests use bare names | Not fired |
| Run the Plan validator automatically | event-based | This plan runs the validator manually per AGENTS.md | Not fired |
| Post-squash archaeology convergence | drift-based | Out of scope | Not fired |
| Alpha → stable status | edit-based (README badge, classifier) | Not edited | Not fired |
| Sharpen product messaging; Team-scoped decisions | unclassifiable; event-based | Not touched | Not fired |

Attestation: every open row above was compared with the File structure table.

## Deferred to Follow-Up Work

- Exporting `backend_call` through sync (spec Non-goals).
- Closing the 66 open marked sessions (spec Residual Risks).
- Hiding marked sessions from the session list command, search, and `get_current_session` (spec Non-goals).

## Open unknowns

Planning-time: none.
Implementation-time: the exact SQL shape of each dashboard filter for the `since` variants; whether `tests/test_dashboard.py` has an exact-dict assertion that the new key changes.
