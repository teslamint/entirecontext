---
schema: plan/v1
title: SessionEnd Inference Sees Real Edits
type: fix
status: done
completed_by: 38cd28e7eef58a4bcd01d64cf704f1934321b7cf
body_seal: eaf25376866bbe340f71216d26126e1b77f1a846d37551b3e10f28cd7001be54
date: 2026-12-04
execution: code
origin: docs/specs/2026-12-04-sessionend-real-edits-design.md
---

# SessionEnd Inference Sees Real Edits Plan

## Goal

Make omp edits reach SessionEnd inference, and make inference count only the files a turn changed. After this plan, a real omp session that edits a surfaced decision's file writes a `session_end` application and outcome.

## Assumption Recheck

All commands ran in the main checkout against its database (read-only) and the omp transcript of session `01a22768`, observed 2026-12-04T04:21:54Z, with the branch at `ea14da3`. The commands are the spec's retained commands; R7 and R8 read the cited source lines.

| Approved claim | Command | Fresh evidence | Outcome |
|---|---|---|---|
| No turn since 2026-11-25 records a mutating tool name | R1 | Only `Bash`, `bash`, `eval`, `grep`, `learn`, `manage_skill`, `read` and MCP names | match |
| omp session `01a22768` ran edits that EC never recorded | R2 | 262 `edit` and 111 `write` results; 0 in the session's 70 EC turns | match (+4 edits since the spec: the session is live) |
| omp `turn_end` fires once per model call | R3 | README lines 77-101 show `turn_end` after each model call | match |
| `agent_end` tells a pause from a final stop | R4 | `agent-session.ts:4871-4874` emits `awaitingAsyncWork` | match |
| Edit results carry absolute paths; failures are flagged | R5 | 209 with `details.path`, 33 with `perFileResults`, 20 with `isError: true` | match (+4) |
| Most edits in the session land in linked worktrees | R6 | `.worktrees/` 256, sibling 33, main 0, other 1 | match (+4) |
| SessionEnd usually completes for omp sessions | R7 | 46 of 51 ended sessions have the AAR file | match (the spec said the count grows) |
| A background wake resumes with a new `agent_start` and no `before_agent_start` | R8 | `agent-session.ts:2100-2116` calls `agent.prompt`; `agent-loop.ts:646` pushes `agent_start` | match |

```bash implementation-only reason=assumption-recheck-commands
DB="file:$HOME/workspace/entirecontext/.entirecontext/db/local.db?mode=ro"
S="$HOME/.omp/agent/sessions/-workspace-entirecontext/2026-11-29T13-04-41-108Z_01a22768-5e94-71d5-a016-aedab3226b01.jsonl"
# R1
sqlite3 "$DB" "SELECT s.session_type, j.value, count(*) FROM turns t JOIN sessions s ON s.id=t.session_id, json_each(t.tools_used) j WHERE s.started_at >= '2026-11-25' GROUP BY 1,2"
# R2
jq -r 'select(.type=="message" and .message.role=="toolResult") | .message.toolName' "$S" | sort | uniq -c
sqlite3 "$DB" "SELECT count(*) FROM turns t, json_each(t.tools_used) j WHERE t.session_id LIKE '01a22768%' AND j.value IN ('edit','write')"
# R3
sed -n 77,101p "$HOME/.omp/plugins/node_modules/@oh-my-pi/pi-agent-core/README.md"
# R4
sed -n 4871,4874p "$HOME/workspace/oh-my-pi/packages/coding-agent/src/session/agent-session.ts"
# R5
jq -c 'select(.type=="message" and .message.role=="toolResult" and .message.toolName=="edit") | [(.message.details.path!=null), ((.message.details.perFileResults|length)>0), .message.isError]' "$S" | sort | uniq -c
# R6
jq -r 'select(.type=="message" and .message.role=="toolResult" and .message.toolName=="edit" and (.message.isError|not)) | (.message.details.path // (.message.details.perFileResults[]?.path)) // empty' "$S"
# R7: for each ended non-backend claude session since 2026-11-01, test for .entirecontext/aar-<id>.json
# R8
sed -n 2100,2116p "$HOME/workspace/oh-my-pi/packages/coding-agent/src/session/agent-session.ts"
sed -n 646p "$HOME/workspace/oh-my-pi/packages/agent/src/agent-loop.ts"
```

## Architecture notes

- Governing records: spec `docs/specs/2026-12-04-sessionend-real-edits-design.md` (approved 2026-12-04T04:18:46Z) and its deviation addendum `docs/deviations/2026-12-04-sessionend-real-edits-turn-completion.md`, which replaces the spec's bridge turn-completion rule. EC decision `47995ee2` (stable gate) waits on this row. ADR 0026 defines provenance. ADR 0027 (this plan, U1) records the new column.
- Known Pattern: `db/migrations/v022.py` and `v023.py` add a column with a callable step that checks `PRAGMA table_info` first. `tests/test_migration_v023.py` builds the previous-version database from the fresh schema by dropping the new objects. `get_migrations()` in `db/migrations/__init__.py` loops `range(2, N)`.
- Known Pattern: `decision_hooks._extract_tool_files` reads `file_path`, `path`, `notebook_path` and `edits[].file_path`. Capture reuses the same key set. It cannot call that function, because the function normalizes paths with `_normalize_path` and applies `should_skip_file`, and capture needs absolute paths first.
- Known Pattern: `core/repo_roots.py::_git_dirs_for_checkout` and `roots_for_workspace` map a checkout to its project root using only the filesystem. Capture walks up to the first `.git` entry itself and calls `roots_for_workspace` on it. It avoids `resolve_repo_roots_fs` here, because that function skips a nested repository without an EC database (spec, Capture).
- `files_modified` holds repo-relative POSIX paths. It is relative to the containing checkout, so the same file in the main checkout and in a worktree has the same value. `decision_files.file_path` is repo-relative (1,620 of 1,620).
- `on_user_prompt` writes `files_modified = '[]'` for every new turn. A turn with `'[]'` contributes nothing, even if `tools_used` lists `Edit`. NULL appears only on rows recorded before v24.
- Turn completion follows the deviation addendum. The bridge keeps one per-session flag, `openTurn`. `before_agent_start` applies the duplicate-prompt guard first; for a new prompt it sends `Stop` when `openTurn` is true, then `UserPromptSubmit`, and sets `openTurn`. No other event sends `Stop`; `turn_end` only resets the duplicate guard; `session_shutdown` sends `SessionEnd` and deletes the flag. `on_session_end` completes the session's `in_progress` turns. No counting rule can tell a follow-up inside run A from a direct prompt B that arrives before A's late `agent_end` (addendum, "Discovered contradiction").
- `is_error` is read with `data.get("is_error") is True`, so Claude Code payloads (no key) count as success.
- The `ec` shim in the omp verify script already numbers captures in emission order. New scenarios reuse `make_fake_ec` and the replay loop.

## File structure

| File | Action | Responsibility |
|---|---|---|
| `src/entirecontext/db/migrations/v024.py` | Create | Add `turns.files_modified`. |
| `src/entirecontext/db/migrations/__init__.py` | Modify | Range to 25. |
| `src/entirecontext/db/schema.py` | Modify | `SCHEMA_VERSION = 24`; column in the fresh DDL. |
| `tests/test_migration_v024.py` | Create | Migration tests (U1). |
| `docs/adr/0027-per-turn-modified-files.md` | Create | ADR for the column and the legacy rule. |
| `src/entirecontext/hooks/turn_capture.py` | Modify | `files_modified` on turn insert and in `on_tool_use`. |
| `src/entirecontext/core/auto_apply.py` | Modify | `_collect_session_modified_files` reads `files_modified`. |
| `tests/test_e2e_session_end_edits.py` | Create | E2E tests (U2). |
| `integrations/omp/extension/index.ts` | Modify | Turn completion, paths, `is_error`. |
| integrations/omp/verify.sh | Modify | Scenarios 1-3 updated; scenarios 6-9 added. |
| `integrations/omp/README.md` | Modify | Event table and ordering section. |
| `tests/test_omp_bridge.py` | Create | Runs the omp verify script when `bun` exists (U3). |
| `docs/spec.md` | Modify | `turns.files_modified`; `is_error` in the PostToolUse payload. |
| `docs/entirecontext-project-manual.md` | Modify | Schema mentions 23 → 24 (`tests/test_contract_sync.py` checks them). |
| `CHANGELOG.md` | Modify | `[Unreleased]` entry naming schema v24. |
| `ROADMAP.md` | Modify | The v1.0 row records the fix and stays open until SC4. |

## Scenario coverage map

| Scenario | Unit chain | Scenario evidence |
|---|---|---|
| S1 omp session edits a surfaced decision's file | U1 → U2 → U3 → U4 | `test_late_lowercase_edit_writes_session_end_rows`; verify-script scenario 6; SC6 real run |
| S2 read A, edit B | U1 → U2 | `test_read_a_edit_b_writes_no_row` |
| S3 edit in a linked worktree | U1 → U2 | `test_nested_worktree_edit_matches_decision_file`; `test_foreign_nested_repo_edit_is_not_recorded` |
| S4 edit after a background job | U3 → U4 | verify-script scenario 7; SC6 real run |
| S5 follow-up or steering message during a run | U3 → U4 | verify-script scenarios 8 and 9; SC6 real run |
| S6 lesson overlap | U1 → U2 | `test_lesson_overlap_writes_lesson_application` |
| S7 Claude Code and history | U1 → U2 | `test_claude_edit_records_files_modified`, `test_legacy_turn_keeps_current_rule` |

## Implementation Units

## U1: Schema v24 and ADR 0027

Execution note: test-first

Files:
  Create: `src/entirecontext/db/migrations/v024.py`, `tests/test_migration_v024.py`, `docs/adr/0027-per-turn-modified-files.md`
  Modify: `src/entirecontext/db/migrations/__init__.py`, `src/entirecontext/db/schema.py`, `docs/entirecontext-project-manual.md`, `CHANGELOG.md`
  Test: `tests/test_migration_v024.py`, `tests/test_contract_sync.py`

Interfaces:
  Consumes: `apply_migrations(conn, current, target)`, `get_current_version(conn)`, `init_schema(conn)`, `get_memory_db()` from `entirecontext.db`.
  Produces: column `turns.files_modified TEXT` (nullable, no default); `SCHEMA_VERSION = 24`; `MIGRATION_STEPS` in `v024.py` with one step that adds the column when `PRAGMA table_info(turns)` lacks it and returns when the table does not exist.

Test scenarios:
  happy: `test_v24_adds_files_modified`. A v23 database (fresh schema, column dropped, version rows above 23 deleted) holds one turn; after `apply_migrations(conn, 23, 24)` the column exists, the turn's value is NULL, and the version is 24. Replaying the migration changes nothing.
  error: `test_v24_rolls_back_when_version_insert_fails`. A trigger aborts the `schema_version` insert for 24; `apply_migrations` raises `sqlite3.IntegrityError`, the column is absent, and the version stays 23.
  edge: covered by the replay assertion in the happy test.
  integration: n/a — leaf unit.

Steps:
  1. Write `tests/test_migration_v024.py` with the two tests, copying the fixture shape of `tests/test_migration_v023.py` (`v22_db` → `v23_db`, one `ALTER TABLE turns DROP COLUMN files_modified`).
  2. Run it; confirm both fail because the column and `v024` do not exist.
  3. Create `db/migrations/v024.py` with the one step. Change `range(2, 24)` to `range(2, 25)`. Set `SCHEMA_VERSION = 24` and add `files_modified TEXT,` after `tools_used TEXT,` in the `turns` DDL in `db/schema.py`.
  4. Change the four current-schema mentions of 23 in `docs/entirecontext-project-manual.md` to 24. Add an `[Unreleased]` `### Fixed` entry in `CHANGELOG.md` that names schema v24 and the user-visible fix: omp edits now reach SessionEnd inference, and a read-only file no longer counts as modified.
  5. Write ADR 0027 (Context, Decision, Consequences; rejected options B and C from the spec's Open Decision 1; the NULL legacy rule from Open Decision 2; footer EC decision `47995ee2`). Add its row to `docs/adr/README.md` when that file has an index table.
  6. Run the U1 checks below; all pass.
  7. Commit: `feat(db): record per-turn modified files in schema v24`.

```bash implementation-only reason=u1-checks
uv run pytest -q tests/test_migration_v024.py tests/test_migration_v023.py tests/test_migration_v022.py tests/test_contract_sync.py --basetemp=/tmp/ecse1
```

Acceptance: the U1 checks pass; `rg -n 'SCHEMA_VERSION = 24' src/entirecontext/db/schema.py` prints one line.

## U2: Capture modified files and use them in inference

Execution note: test-first

Files:
  Modify: `src/entirecontext/hooks/turn_capture.py`, `src/entirecontext/core/auto_apply.py`, `docs/spec.md`
  Create: `tests/test_e2e_session_end_edits.py`
  Test: `tests/test_e2e_session_end_edits.py`, `tests/test_auto_apply.py`, `tests/test_lesson_auto_apply.py`, `tests/test_outcome_inference.py`, `tests/test_auto_apply_backfill.py`, `tests/test_hooks.py`, `tests/test_e2e_stable_gate.py`

Interfaces:
  Consumes: `on_user_prompt(data)`, `on_tool_use(data)` from `entirecontext.hooks.turn_capture`; `on_session_end(data)` from `entirecontext.hooks.session_lifecycle`; `roots_for_workspace(path) -> RepoRoots` from `entirecontext.core.repo_roots`; `_collect_session_modified_files(conn, session_id, repo_path=None) -> dict[str, set[int]]`.
  Produces: `on_tool_use` accepts `is_error: bool` in its payload. New private helper in `turn_capture.py`: `_modified_relpath(path: str, cwd: str, project_root: str) -> str | None` returns the path relative to its containing checkout when that checkout's `project_root` equals `project_root`, else `None`. `_collect_session_modified_files` keeps its signature and return type. `on_session_end` sets `turn_status = 'completed'` on the session's `in_progress` turns and changes no other column.

Test scenarios (each drives `on_user_prompt` → `on_tool_use` → `on_session_end` with `[decisions] infer_applied_on_session_end = true` on `ec_repo`, and a decision or lesson surfaced through `record_retrieval_event`/`record_retrieval_selection` on the first turn):
  integration: `test_late_lowercase_edit_writes_session_end_rows` (Covers S1). Tools `read` then `edit` with `tool_input.path` absolute to `src/x.py`. One `context_applications` row and one `accepted` outcome for the decision, both `session_end`; the turn's `files_modified` is `["src/x.py"]`.
  integration: `test_read_a_edit_b_writes_no_row` (Covers S2). `read` of `a.py` and `edit` of `b.py` in one turn; the decision names `a.py`; no application and no outcome.
  error: `test_failed_edit_is_not_a_modification`. `edit` of `src/x.py` with `is_error: true`; `files_modified` stays `[]`, and no row is written.
  integration: `test_nested_worktree_edit_matches_decision_file` (Covers S3). A real linked worktree at `ec_repo/.worktrees/wt`, created with Git's worktree command; `edit` of `.worktrees/wt/src/x.py`; `files_modified` is `["src/x.py"]`; the outcome is `accepted`.
  edge: `test_foreign_nested_repo_edit_is_not_recorded` (Covers S3). a new Git repository at `ec_repo/vendor/other`; `edit` of `vendor/other/src/x.py`; `files_modified` stays `[]`.
  integration: `test_lesson_overlap_writes_lesson_application` (Covers S6). A surfaced assessment with feedback whose checkpoint commit touches `src/x.py`; an `edit` of `src/x.py` writes one `lesson_applied` application with `session_end`.
  happy: `test_claude_edit_records_files_modified` (Covers S7). Tool `Edit` with `tool_input.file_path`; `files_modified` is `["src/x.py"]` and the outcome is written.
  edge: `test_legacy_turn_keeps_current_rule` (Covers S7). A turn inserted with `files_modified` NULL, `tools_used = ["write"]` and `files_touched = ["src/x.py"]` writes no row; the same turn with `tools_used = ["Write"]` writes one, as before v24.
  happy: `test_session_end_completes_open_turns` (addendum). A turn left `in_progress` with an edit is `completed` after `on_session_end`, and its `tools_used` and `files_modified` are unchanged.
  integration: SC5. `test_late_lowercase_edit_writes_session_end_rows` runs SessionEnd as a subprocess, the EC CLI module with arguments hook, handle, --type and SessionEnd, under `sys.executable` with `HOME` set to a temporary directory, and asserts that it exits 0 in under 2 s.

Steps:
  1. Write the nine tests in `tests/test_e2e_session_end_edits.py`. Use the `_surface` pattern from `tests/test_e2e_stable_gate.py` and real files committed in `ec_repo`.
  2. Run them; confirm they fail: no `files_modified` writes, the legacy rule still applies to new turns, and SessionEnd leaves `in_progress` turns open.
  3. In `on_user_prompt`, add `files_modified` with `'[]'` to the `INSERT`. In `on_tool_use`, select `files_modified`; collect paths from `file_path`, `path`, `notebook_path` and `edits[].file_path`; keep the `files_touched` update unchanged; when `tool_name.casefold()` is in `{"edit", "write", "notebookedit", "multiedit"}` and `data.get("is_error") is not True`, map each path with `_modified_relpath` and append new non-`None` values; write both columns in the one `UPDATE`. In `on_session_end`, in the same connection block that sets `ended_at`, run one `UPDATE turns SET turn_status = 'completed' WHERE session_id = ? AND turn_status = 'in_progress'`.
  4. Write `_modified_relpath`: join a relative path to `cwd`; `os.path.realpath`; walk up from the file's parent to the first directory with a `.git` entry; return `None` when none is found; pass that directory to `roots_for_workspace`; return `None` when its `project_root` differs from `os.path.realpath(project_root)`; return the POSIX path relative to `os.path.realpath(roots.workspace_root)`.
  5. In `_collect_session_modified_files`, select `files_modified`. When it is not NULL, add its paths (normalized with `_normalize_file_path`) and skip the legacy branch. When it is NULL, run the current code unchanged. Change the SQL filter so a row with non-empty `files_modified` is included even when `files_touched` is empty.
  6. Add `turns.files_modified`, the optional `is_error` field, and SessionEnd completing open turns to `docs/spec.md`.
  7. Run the U2 checks; all pass. Update `tests/test_e2e_session.py:45` only if it asserts `in_progress` after SessionEnd.
  8. Negative controls, one at a time, each followed by an unchanged-diff guard (the numeric Git diff of the mutated file must be non-empty, else the run is invalid), the named test, and a restore checked with a byte comparison against a backup:
     - in inference, ignore `files_modified`: `test_read_a_edit_b_writes_no_row` fails;
     - compare tool names with case: `test_late_lowercase_edit_writes_session_end_rows` fails;
     - ignore `is_error`: `test_failed_edit_is_not_a_modification` fails;
     - relativize against the session `workspace_root`: `test_nested_worktree_edit_matches_decision_file` fails;
     - use `resolve_repo_roots_fs` for the containing checkout: `test_foreign_nested_repo_edit_is_not_recorded` fails;
     - remove the SessionEnd completion: `test_session_end_completes_open_turns` fails.
  9. Commit: `fix(capture): count only files a turn changed in SessionEnd inference`.

```bash implementation-only reason=u2-checks
uv run pytest -q tests/test_e2e_session_end_edits.py tests/test_auto_apply.py tests/test_lesson_auto_apply.py tests/test_outcome_inference.py tests/test_auto_apply_backfill.py tests/test_hooks.py tests/test_e2e_stable_gate.py tests/test_e2e_autonomous_loop.py --basetemp=/tmp/ecse2
```

Acceptance: the U2 checks pass, and each negative control in step 8 failed its named test.

## U3: omp bridge turn completion and edit paths

Execution note: test-first

Files:
  Modify: `integrations/omp/extension/index.ts`, integrations/omp/verify.sh, `integrations/omp/README.md`
  Create: `tests/test_omp_bridge.py`
  Test: integrations/omp/verify.sh through `tests/test_omp_bridge.py`

Interfaces:
  Consumes: omp events `session_start`, `before_agent_start {prompt, reason?}`, `tool_result {toolName, input, details, isError}`, `turn_end`, `agent_end {willContinue?, awaitingAsyncWork?}` (used only by test scenarios), `session_shutdown`; the EC hook handler with a JSON payload on stdin.
  Produces: hook payloads. `PostToolUse` gains `is_error: boolean`; for `edit` its `tool_input` gains `path` (one file) or `edits: [{file_path}]` (several) from `details`; for `write` its `tool_input.path` is `details.resolvedPath`, or the `~`-expanded `input.path` resolved against `ctx.cwd`, and is omitted when it contains `://`. `Stop` is sent only from `before_agent_start` for a new prompt while a turn is open.

Test scenarios:
  integration: `test_omp_bridge_verify_script` runs the omp verify script with a 120 s timeout and asserts exit 0; `pytest.skip` when `shutil.which("bun")` is `None`. Scenarios in the verify script:
    - 1: prompt, tool, `turn_end`, shutdown; one turn, `completed`.
    - 2: the identical prompt twice with `turn_end` between; two turns, both `completed`.
    - 3: retry re-fire, `turn_end`, no shutdown; one turn, still `in_progress` (the driver omits shutdown, so the final state shows it).
    - 6 late edit (Covers S1): prompt, `turn_end`, `edit` result with `details.path`, a failed `edit` (`isError: true`) of a second file, `turn_end`, shutdown; `edit` is in `tools_used`, and `files_modified` holds only the first path.
    - 7 background wake (Covers S4): prompt, `agent_end {willContinue: true, awaitingAsyncWork: true}`, `agent_start`, `edit` result, `agent_end`, shutdown; the edit is on turn 1, and no `Stop` is among the captures.
    - 8 follow-up (Covers S5): prompt A, `bash` result, prompt B, `read` result, `agent_end`, shutdown; turn A lists only `bash`, turn B only `read`.
    - 9 late `agent_end` (Covers S5): prompt A, `agent_end`, prompt B, A's late `agent_end`, `edit` result, shutdown; the edit is on turn B.
    - 10 revive: prompt A, a tool, `before_agent_start {prompt: "", reason: "revive"}`, shutdown; one turn, and the captures hold no `Stop` and one `UserPromptSubmit`.
  edge: scenario 6's failed edit.
  error: scenario 4 (no `ec` on PATH) still exits cleanly.

Steps:
  1. Add scenarios 6-10 and change scenarios 1-3 as listed. Each assertion script also reads `files_modified`. Write `tests/test_omp_bridge.py`. Install the omp dev dependencies from its lock file in `integrations/omp` with npm.
  2. Run the verify script (first line of the U3 checks); confirm scenarios 3, 6, 7, 8, 9 and 10 fail on the current bridge (it sends `Stop` on `turn_end` and a `UserPromptSubmit` on revive).
  3. In `index.ts`: add the per-session `openTurn` map; return early from `before_agent_start` when `reason` is `"revive"`; remove `Stop` from `turn_end`; in `before_agent_start`, after the duplicate check, send `Stop` when `openTurn` is true, then `UserPromptSubmit`, then set `openTurn`; build `tool_input` paths and `is_error` in the `tool_result` handler; delete the flag in `session_shutdown`. Keep the duplicate-prompt reset on `turn_end`.
  4. Update the README event table (`before_agent_start` → `Stop` for the open turn, then `UserPromptSubmit`; revive sends nothing; `turn_end` resets the duplicate guard only; SessionEnd completes the last turn) and the ordering section, including the extra hook wait per prompt that the addendum's item 6 describes.
  5. Run the U3 checks; all pass.
  6. Negative controls, with the same guard as U2 step 8: send `Stop` on `turn_end` (scenario 6 fails); send `Stop` on every `agent_end` (scenarios 7 and 9 fail); remove the `Stop` before a new prompt (scenario 8 fails); send `Stop` before the duplicate check (scenario 3 fails); remove the revive early return (scenario 10 fails).
  7. Commit with the subject: fix(omp): complete EC turns per prompt, not per model call.

```bash implementation-only reason=u3-checks
bash integrations/omp/verify.sh
uv run pytest -q tests/test_omp_bridge.py --basetemp=/tmp/ecse3
(cd integrations/omp && ./node_modules/.bin/tsc --noEmit -p .)
```

Acceptance: the verify script exits 0 with scenarios 1-9; `tsc` reports no errors; each step-6 control failed its scenario.

## U4: Real omp order check, records, and the repository gate

Execution note: skip-test-first

Files:
  Modify: `ROADMAP.md`, `CHANGELOG.md`
  Test: none (procedures and repository gate)

Interfaces:
  Consumes: the U3 extension and the verify script's capture shim; installed omp 19.4.2; the user's omp credentials in `~/.omp/agent`.
  Produces: probe evidence for P1 and P2 under `.release-loop/runs/sessionend-real-edits/evidence/U4/`; the PR body quotes both results, because that directory is gitignored.

Test scenarios:
  integration: SC6 real run (Covers S1, S4, S5), probe P1; SC5 on a live-database copy, probe P2.
  happy: n/a (probe only).
  edge: n/a.
  error: n/a.

Steps:
  1. Run probe P1. A failure is a contradiction with the addendum: stop, record it under `docs/deviations/`, and return to the user.
  2. Run probe P2.
  3. Rewrite the ROADMAP v1.0 row "SessionEnd inference sees real edits": the cause and fix, that it stays open until SC4 holds, and that counts read from `files_touched` (dashboard, activation, knowledge graph) rise from the merge date. Add the same counting note to the `CHANGELOG.md` entry.
  4. Run the repository gate. Commit: `docs(roadmap): record the SessionEnd edit-capture fix`.

```bash implementation-only reason=repository-gate
uv run pytest -q --basetemp=/tmp/ecse
uv run ruff check .
uv run ruff format --check .
uv run mypy src/entirecontext/
```

Acceptance: probes P1 and P2 pass; the repository gate passes.

Probes:
  P1:
    command: procedure
    steps:
      1. Create a disposable Git repository with a committed `a.txt`, initialize EC in it, and put a fake `ec` from the verify script's `make_fake_ec` on PATH.
      2. Start omp in RPC mode in that directory with the normal agent directory (for credentials), `--no-session`, `--no-extensions`, and the branch's `integrations/omp/extension/index.ts` loaded with the extension flag.
      3. Send a prompt that reads `a.txt`, edits it, starts a 3-second background shell job, and edits `a.txt` again after the job result.
      4. While it runs, send a second prompt as an RPC prompt with streaming behavior followUp; after both finish, stop omp.
      5. Run a checker over the captures that prints SC6-PASS only when all of these hold: each user prompt has exactly one UserPromptSubmit; at least two edit PostToolUse captures exist, the second after the background job's result; no Stop falls between the first and the second edit; and the second prompt's UserPromptSubmit directly follows a Stop. Record the time from each Stop spawn to the following UserPromptSubmit spawn.
    expected: stdout contains SC6-PASS
    fallback: none
    evidence: .release-loop/runs/sessionend-real-edits/evidence/U4/probe-P1-<attempt>.md
  P2:
    command: procedure
    steps:
      1. Copy the main checkout's database with the SQLite backup command into a disposable Git repository. In the copy, retarget the project row and every `sessions.workspace_root` to the copy's resolved path. Write a copy `config.toml` that keeps `[decisions] infer_applied_on_session_end` on and turns off `checkpoint_on_session_end`, `auto_distill`, `intent_summary`, `auto_extract`, `auto_sync`, `auto_embed` and `assess_enrich_on_session_end`, so SessionEnd neither calls a model nor writes outside the copy. Set HOME to a temporary directory.
      2. In that copy, pick the most recent ended omp session that has decision selections, and mark it not ended.
      3. Time the branch's EC hook handler for SessionEnd on that session as a subprocess. Print SC5-PASS when it exits 0 in under 2 s, the copy's database gained the expected rows only, and the main checkout's `git status` and database modification time are unchanged.
    expected: stdout contains SC5-PASS
    fallback: none
    evidence: .release-loop/runs/sessionend-real-edits/evidence/U4/probe-P2-<attempt>.md

## Spec Test Disposition

| Spec test | Disposition | Plan test(s) | Rationale |
|---|---|---|---|
| `test_omp_bridge_verify_script` | retained | `test_omp_bridge_verify_script` | U3 |
| `test_late_lowercase_edit_writes_session_end_rows` | retained | `test_late_lowercase_edit_writes_session_end_rows` | U2 |
| `test_read_a_edit_b_writes_no_row` | retained | `test_read_a_edit_b_writes_no_row` | U2 |
| `test_failed_edit_is_not_a_modification` | retained | `test_failed_edit_is_not_a_modification` | U2 |
| `test_nested_worktree_edit_matches_decision_file` | retained | `test_nested_worktree_edit_matches_decision_file` | U2 |
| `test_foreign_nested_repo_edit_is_not_recorded` | retained | `test_foreign_nested_repo_edit_is_not_recorded` | U2 |
| `test_lesson_overlap_writes_lesson_application` | retained | `test_lesson_overlap_writes_lesson_application` | U2 |
| `test_claude_edit_records_files_modified` | retained | `test_claude_edit_records_files_modified` | U2 |
| `test_legacy_turn_keeps_current_rule` | retained | `test_legacy_turn_keeps_current_rule` | U2 |
| `test_v24_adds_files_modified` | retained | `test_v24_adds_files_modified` | U1 |
| `test_v24_rolls_back_when_version_insert_fails` | retained | `test_v24_rolls_back_when_version_insert_fails` | U1 |

## Verification procedure

- Each unit: its tests fail before the change and pass after.
- `tests/test_validate_plan.py::test_governed_plan_satisfies_its_contract` runs `validate` on this plan. It fails until U3 creates `tests/test_omp_bridge.py`, because that is the last plan test to appear. The U1 and U2 checks do not run it; the U4 repository gate does, after U3.
- SC5 excludes SessionEnd steps this change does not touch. With the live config, `intent_summary` makes a model call, and earlier SessionEnd runs lasted 2.6 s to 9.8 s before this change (AAR file time minus `ended_at`). P2 times SessionEnd with those steps off.
- Pre-implementation baseline, recorded before U1: the schema is v23, no source file names `files_modified`, and the bridge sends `Stop` on `turn_end`. The validator checks this recorded evidence and does not rerun it.

```bash plan-check id=baseline-schema-v23 expected-status=0 evidence=docs/plans/evidence/2026-12-04-001-fix-sessionend-real-edits-plan-bd2dfae886bb/baseline-schema-v23.json
set -euo pipefail
grep -q '^SCHEMA_VERSION = 23$' src/entirecontext/db/schema.py
test -z "$(git grep -l 'files_modified' -- src integrations || true)"
grep -A6 'pi.on("turn_end"' integrations/omp/extension/index.ts | grep -q '"Stop"'
```

- After U4: SC1, SC2, SC3, SC5 and SC6 hold. SC4 is measured in the retro, with the addendum's stricter rule.

## Mutation/failure-state matrix

No stateful ceremony in the deliverable; no mutation/failure-state matrix required.

The v24 migration changes persisted state on upgrade, but `apply_migrations` runs it in one transaction, it is idempotent on replay (`test_v24_adds_files_modified`), and it publishes nothing outside the local database. Capture writes local rows only. Probes P1 and P2 run in disposable directories with a temporary HOME for EC; P1 reads the user's omp credentials and writes no omp session.

## Carry-forward trigger audit

Audited `ROADMAP.md` on this branch at `ea14da3` (origin/main `b5b3b7a`): 6 open checkbox rows.

| Open row | Trigger class | Observation | Disposition |
|---|---|---|---|
| applied_context_rate ≥ 10% (v0.13.0) | drift-based | The rate reads `context_applications`; this plan adds `session_end` rows, which can raise it | Not fired; the retro reports the rate |
| SessionEnd inference sees real edits (v1.0) | edit-based (`core/auto_apply.py`, capture path) | This plan implements it | Folded in: U4 step 2 rewrites the row; it closes after SC4 |
| Alpha → stable status (v1.0) | event-based | The session threshold waits on this plan | Not fired; no change to the gate |
| Measure the stable gate on a database copy without manual edits | edit-based (the verify-stable repository option) | Not touched | Not fired |
| Sharpen product messaging around decision memory | unclassifiable | Not touched | Not fired |
| Team-scoped decisions | event-based | Not touched | Not fired |

Attestation: every open row above was compared with the File structure table.

## Deferred to Follow-Up Work

- Codex capture of tools and edits: spec Out.
- `apply_patch` and `bash` file attribution: spec Out.
- Outcome classification for linked-worktree edits (`_classify_diff_pattern` runs in the session's `workspace_root`): spec Out.
- Case-insensitive `_READ_ONLY_TOOLS` in PostToolUse surfacing: spec Out.
- SC4: measured in the retro, within 7 days of the merge, with the addendum's rule (identified omp session, decision chain joined as in `core/maturity.py`, edited file linked to the decision). The ROADMAP row closes only then.

## Open unknowns

Planning-time: none.
Implementation-time: the exact capture-file layout the P1 checker reads, decided when the checker is written.
