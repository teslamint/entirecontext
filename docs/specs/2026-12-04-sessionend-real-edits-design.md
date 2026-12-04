---
title: SessionEnd Inference Sees Real Edits
status: approved
date: 2026-12-04
schema: spec/v1
---

# SessionEnd Inference Sees Real Edits Design

_Created 2026-12-04._

## Overview

SessionEnd inference writes a `session_end` application and outcome when a session edits a file of a decision or lesson that EC surfaced. No such row has been written since 2026-08-30, so the stable gate (ADR 0026) cannot reach five qualifying sessions. This design makes omp edits reach inference, and makes inference count only the files a turn actually changed.

## Root Cause

1. **The omp bridge completes the EC turn too early.** `integrations/omp/extension/index.ts:292-301` maps omp `turn_end` to EC `Stop`. omp fires `turn_end` after each model call, not once per prompt. The first model call usually runs only `read` or `bash`. `Stop` then marks the EC turn `completed`. `on_tool_use` (`hooks/turn_capture.py:330-336`) updates only an `in_progress` turn, so every later tool result is dropped. Edits come in later model calls, so none is recorded.
2. **Tool names do not match.** `_MUTATING_TOOLS` (`core/auto_apply.py:16`) is `{"Edit", "Write", "NotebookEdit", "MultiEdit"}`, compared with case. omp reports `edit` and `write`.
3. **Edit paths are in a form inference cannot match.** omp normalizes the hashline `edit` input and adds `path` (one file) or `paths` (several files) to `tool_result.input` (`tool-event-input.ts:70-82`). Those values come from the `[path#TAG]` headers, and most of them are `~/…` or relative (228 of 308 headers in session `01a22768`). `on_tool_use` reads `path` but not `paths`. The result `details` carry absolute paths: `path`, or `perFileResults[].path`.
4. **A read file counts as modified.** `_collect_session_modified_files` (`core/auto_apply.py:55-69`) takes every path in `files_touched` once any mutating tool ran in the turn. A turn that reads file A and edits file B therefore counts A.
5. **Linked-worktree paths keep their prefix.** Paths are relativized only against the session's `workspace_root` (`core/auto_apply.py:429`). An edit under `.worktrees/<name>/` or in a sibling checkout keeps a prefix and cannot match a decision file. All 1,620 `decision_files.file_path` values are repo-relative.

## User Scenarios

### S1: omp session edits a surfaced decision's file
A developer works in omp. EC surfaces decision D, which names `src/x.py`. The agent reads files in its first model call and edits `src/x.py` in a later call. At session end, EC writes one `session_end` context application and one outcome for D, both with provenance `session_end`.

### S2: read A, edit B
In one turn the agent reads `a.py`, a surfaced decision's file, and edits unrelated `b.py`. No `session_end` row is written for the decision that names `a.py`.

### S3: edit in a linked worktree
The session starts in the main checkout. The agent edits `<project>/.worktrees/feat-x/src/x.py`, or the same file in a sibling linked worktree outside the project directory. EC records `src/x.py` and matches it to the decision file `src/x.py`.

### S4: edit after a background job
The agent starts a background job and the run pauses (`agent_end` with `willContinue: true, awaitingAsyncWork: true`). The job result resumes the run, and the agent edits a file. The edit lands on the same EC turn, and that turn completes when the run ends.

### S5: follow-up or steering message during a run
The user queues a message while the agent runs. omp prepares it with `before_agent_start` and no `agent_end` between. The previous EC turn completes, and the new turn records the tools that run after it.

### S6: lesson overlap
A surfaced lesson names `src/x.py` and the session edits it. EC writes one `lesson_applied` application with provenance `session_end`.

### S7: Claude Code and history
Claude Code sends `Edit` with `tool_input.file_path` and gets the same per-file record. Turns recorded before schema v24 keep the exact current rule, so `ec session backfill-applied` gives the same rows on old sessions.

## Scope

### In
- omp bridge: complete the open EC turn before the next prompt and when the last open agent run ends, not on `turn_end`.
- omp bridge: send the absolute changed paths of `edit` and `write` results, and `is_error`.
- Capture: a new column `turns.files_modified` (schema v24) records the repo-relative files that a successful mutating tool changed.
- Inference: use `files_modified` when it is not NULL; otherwise keep the current rule unchanged.
- ADR 0027 for the schema change.

### Out
- Codex sessions. Codex turns are ingested from its notify payload and record no tools (989 turns, 0 with `tools_used`).
- `apply_patch` and the `bash` tool: their input names no file.
- The 1,094 `in_progress` turns left in ended sessions (893 from EC backend calls).
- `_READ_ONLY_TOOLS` in `hooks/decision_hooks.py:34` (PostToolUse surfacing, off by default).
- Lowering the stable-gate thresholds.

## Assumptions and Preconditions

Commands run in the main checkout. `DB` is `file:.entirecontext/db/local.db?mode=ro`. `S` is `~/.omp/agent/sessions/-workspace-entirecontext/2026-11-29T13-04-41-108Z_01a22768-5e94-71d5-a016-aedab3226b01.jsonl`.

| Claim | Command | Observed at | Observed result | Evidence source |
|---|---|---|---|---|
| No turn since 2026-11-25 records a mutating tool name | `sqlite3 "$DB" "SELECT s.session_type, j.value, count(*) FROM turns t JOIN sessions s ON s.id=t.session_id, json_each(t.tools_used) j WHERE s.started_at >= '2026-11-25' GROUP BY 1,2"` | 2026-12-04T02:00Z | Only `bash`, `Bash`, `read`, `eval`, `learn`, `manage_skill`, `grep` and MCP names | main-checkout local.db |
| omp session `01a22768` ran edits that EC never recorded | `jq -r 'select(.type=="message" and .message.role=="toolResult") \| .message.toolName' "$S" \| sort \| uniq -c` and `sqlite3 "$DB" "SELECT count(*) FROM turns t, json_each(t.tools_used) j WHERE t.session_id LIKE '01a22768%' AND j.value IN ('edit','write')"` | 2026-12-04T03:51Z | 258 `edit` and 111 `write` results in the transcript; 0 in the 70 EC turns | `S` and local.db |
| omp `turn_end` fires once per model call | read `@oh-my-pi/pi-agent-core/README.md` lines 77-101 | 2026-12-04T02:10Z | `turn_end` after each model call; one `agent_end` per run | `~/.omp/plugins/node_modules/@oh-my-pi/pi-agent-core/README.md` |
| `agent_end` tells a pause from a final stop | read `agent-session.ts:4871-4874,5406-5412` | 2026-12-04T03:05Z | A pending background wake emits `willContinue: true, awaitingAsyncWork: true`; a final stop has no `willContinue` | `~/workspace/oh-my-pi/packages/coding-agent/src/session/agent-session.ts` (10b9b49); the installed 19.4.2 binary contains the same `awaitingAsyncWork` code |
| Edit results carry absolute paths; failures are flagged | `jq -c 'select(.type=="message" and .message.role=="toolResult" and .message.toolName=="edit") \| [.message.details.path, (.message.details.perFileResults\|length), .message.isError]' "$S" \| sort \| uniq -c` | 2026-12-04T02:12Z | 205 results with `details.path`, 33 with `perFileResults`, 20 with `isError: true` | `S` |
| Most edits in this project's main omp session land in linked worktrees | `jq -r 'select(.type=="message" and .message.role=="toolResult" and .message.toolName=="edit" and (.message.isError\|not)) \| (.message.details.path // (.message.details.perFileResults[]?.path)) // empty' "$S"`, grouped by path prefix | 2026-12-04T03:12Z | `.worktrees/` 252, sibling `entirecontext-*` checkouts 33, main checkout 0, other 1 | `S` |
| SessionEnd usually completes for omp sessions | for each ended non-backend `claude` session since 2026-11-01, test for `.entirecontext/aar-<id>.json` | 2026-12-04T03:00Z | 45 of 50 have the AAR file, which SessionEnd writes after inference (the count grows as live sessions end) | main-checkout `.entirecontext/` |
| A background wake resumes the run with a new `agent_start` and no `before_agent_start` | read `agent-session.ts:2100-2116,8080` and `agent-loop.ts:646,713-718` | 2026-12-04T03:40Z | The wake goes through `agent.prompt()`, which emits `agent_start`; queued-prompt preparation keeps only user-authored messages | `~/workspace/oh-my-pi/packages` (10b9b49) |

## Architecture

```mermaid
flowchart LR
  P[omp before_agent_start] -->|Stop open turn, then UserPromptSubmit| T[turns]
  A[omp tool_result] -->|PostToolUse: tool_name, tool_input with absolute paths, is_error| C[on_tool_use]
  E[omp agent_end, no open run left] -->|Stop| T
  C --> FT[(turns.files_touched)]
  C -->|mutating, not error, inside project| FM[(turns.files_modified, repo-relative)]
  S[SessionEnd] --> I[_collect_session_modified_files]
  FM --> I
  I --> D[decision and lesson overlap]
```

### Bridge (`integrations/omp/extension/index.ts`)

- **Turn completion.** The bridge keeps, per session, whether an EC turn is open and how many agent runs are open. `turn_end` no longer sends `Stop`.
  - `before_agent_start` first applies the duplicate-prompt guard. A retry re-fire returns there and changes nothing. For a new prompt, it sends `Stop` when a turn is open, then `UserPromptSubmit`. This covers S5.
  - A run counts as open from `before_agent_start` when no run is open, or from `agent_start` otherwise. A later `agent_start` of the same run does not add a second one. `agent_end` closes one open run.
  - `agent_end` sends `Stop` only when no run remains open and `willContinue` is not `true`. This covers S4: the wake settles with `willContinue`, resumes with a new `agent_start`, and its final `agent_end` sends `Stop`.
  - omp emits `agent_end` without waiting. A late `agent_end` of run A can arrive after `before_agent_start` or `agent_start` of run B. Because B is already open, that `agent_end` sends nothing.
  - The count never goes below 0. `session_shutdown` clears it.
- **Duplicate-prompt guard.** Unchanged. It still resets on `turn_end`, so a retry re-fire before the first model call collapses, and an identical prompt after a model call is a new turn.
- **Paths.** For `edit`, the bridge sets `tool_input.path` from `details.path`, or `tool_input.edits` to `[{file_path}]` from `details.perFileResults[].path`. For `write`, it uses `details.resolvedPath`; when that is absent, it expands a leading `~` in `input.path` and resolves it against `ctx.cwd`, and skips a value that contains `://`. It sends `is_error: event.isError`. A multi-file edit with `isError: true` records no file, because the result does not say which files changed.

### Capture (`hooks/turn_capture.py`)

- `on_user_prompt` inserts each new turn with `files_modified = '[]'`.
- `on_tool_use` reads paths with the same keys as `decision_hooks._extract_tool_files` (`file_path`, `path`, `notebook_path`, `edits[].file_path`) and keeps `files_touched` as today.
- When the tool name, compared without case, is one of `edit`, `write`, `notebookedit` or `multiedit`, and `is_error` is not `true`, it adds each path to `files_modified`:
  - It resolves the path against the payload `cwd` when relative, then resolves symlinks.
  - It walks up from the file to the first directory that contains `.git` and calls `roots_for_workspace` on it (filesystem only, no Git). That is the nearest checkout, so a nested worktree wins over the main checkout. A removed worktree does not matter, because this runs at edit time.
  - It stores the path relative to that checkout's resolved `workspace_root` only when the checkout's project root equals the session's project root. A path in a nested repository of another project, or outside any checkout, is not stored. (`resolve_repo_roots_fs` is not used here: it skips a nested repository without an EC database and returns the outer project.)

### Inference (`core/auto_apply.py::_collect_session_modified_files`)

- A turn with non-NULL `files_modified` contributes exactly those paths.
- A turn with NULL `files_modified` (recorded before v24) uses the current code unchanged: case-sensitive `_MUTATING_TOOLS` and all of `files_touched`.
- `_detect_overlapping_decisions` and `_detect_overlapping_lessons` both call this function, so S6 needs no other change.
- The outcome type of a linked-worktree edit is `accepted`. Layer 2 (`_classify_diff_pattern`) runs `git diff` in the session's `workspace_root`, which does not contain that change. Classifying worktree edits is out of scope.

## Data Model

Schema v24 adds one nullable column: `turns.files_modified TEXT` (a JSON array of repo-relative paths). Existing rows stay NULL. The migration follows the v23 pattern: one transaction per version, literal DDL, and a forced-failure rollback test. ADR 0027 records the decision.

## Interface

No CLI or MCP change. The `PostToolUse` payload accepts an optional `is_error` boolean. Claude Code does not send it; absence means success. `integrations/omp/README.md` changes its event table and ordering section to match the bridge.

## Effects on Other Readers

- `files_touched` now also holds edit and write paths for omp sessions. Dashboard `with_files`, activation, the knowledge graph and `_session_has_change_signals` read it, so their counts rise from the merge date. Measurements that compare across that date must say so.
- `Stop` runs extraction (`session_lifecycle.on_stop`). One `Stop` per prompt replaces one per model call, so extraction attempts drop. This is intended.

## Testing

- `test_omp_bridge_verify_script` (`tests/test_omp_bridge.py`): runs `integrations/omp/verify.sh` when `bun` is on `PATH`, and skips otherwise. CI has no `bun`, so CI skips it; the PR records a local run. `verify.sh` changes:
  - Scenarios 1-3 end each prompt with a final `agent_end` instead of relying on `turn_end` alone. Scenario 3 also asserts that the turn stays `in_progress` after the retry re-fire, before its `agent_end`.
  - Scenario 6 (late edit): prompt, `turn_end`, an `edit` result with `details.path`, `turn_end`, final `agent_end`. One completed turn has `edit` in `tools_used` and the repo-relative path in `files_modified`.
  - Scenario 7 (background wake): prompt, `agent_end` with `willContinue` and `awaitingAsyncWork`, `agent_start`, an `edit` result, final `agent_end`. The edit is on the first turn.
  - Scenario 8 (follow-up): prompt A, a tool result, prompt B with no `agent_end` between, a tool result, final `agent_end`. Two completed turns, each with its own tool.
  - Scenario 9 (late `agent_end`, two orders): run A ends; prompt B's `before_agent_start` arrives, then A's late `agent_end`, then B's `agent_start`. In the second order, A's `agent_end` arrives after B's `agent_start`. In both, turn B stays `in_progress` until B's own `agent_end`.
- `tests/test_e2e_session_end_edits.py`, through the real hooks and a real Git repository:
  - `test_late_lowercase_edit_writes_session_end_rows` (S1)
  - `test_read_a_edit_b_writes_no_row` (S2)
  - `test_failed_edit_is_not_a_modification`
  - `test_nested_worktree_edit_matches_decision_file` (S3, a real linked worktree under the project; the outcome is `accepted`)
  - `test_foreign_nested_repo_edit_is_not_recorded` (an uninitialized Git repository nested in the project)
  - `test_lesson_overlap_writes_lesson_application` (S6)
  - `test_claude_edit_records_files_modified` (S7, `Edit` with `file_path`)
  - `test_legacy_turn_keeps_current_rule` (S7, a NULL row with lowercase `write` stays excluded)
- `tests/test_migration_v024.py`: `test_v24_adds_files_modified` and `test_v24_rolls_back_when_version_insert_fails`.

## Risks

- **No final `agent_end`** (crash, kill, or a background result that never resumes before shutdown). The last turn stays `in_progress`. SessionEnd still runs inference, because inference does not filter on `turn_status`.
- **Run-count drift.** If an omp error path emits `agent_start` with no matching `agent_end`, the count stays above 0 and `agent_end` stops sending `Stop`. The `Stop` before each new prompt still completes the earlier turns, so only the session's last turn stays `in_progress`. Inference does not depend on it.
- **SessionEnd time.** omp gives `session_shutdown` handlers 2 s, and the bridge kills a hook after 3 s. Inference already runs inline. With edits recorded, lesson overlap runs one `git show` per surfaced lesson with feedback (median 5 per omp session since 2026-11-25, about 11 ms each). SC5 measures a test repository, which is smaller than the live database; the PR also records one SessionEnd timing on a copy of the live database.
- **Event order in other omp versions.** The design depends on `before_agent_start`/`agent_start`/`agent_end` order and `willContinue`. `verify.sh` replays orders that this spec derives from the source. SC6 checks the real order once before merge.

## Success Criteria

| # | Criterion | Measurement |
|---|---|---|
| SC1 | The bridge completes one EC turn per prompt and records later edits, wake edits and follow-ups | `bash integrations/omp/verify.sh` exits 0 with scenarios 1-9 |
| SC2 | S1-S7 hold through the real hooks | `uv run pytest -q tests/test_e2e_session_end_edits.py tests/test_migration_v024.py` passes |
| SC3 | Existing behavior is unchanged | `uv run pytest -q` passes |
| SC4 | A real omp session writes a `session_end` row | Preconditions: merge, fast-forward the main checkout (the omp plugin is a symlink to its `integrations/omp`), `uv tool install --force '.[mcp,semantic]'`, restart omp. Then, within 7 days of the merge: `sqlite3 "$DB" "SELECT count(DISTINCT ca.session_id) FROM context_applications ca JOIN turns t ON t.session_id = ca.session_id WHERE ca.provenance='session_end' AND ca.created_at >= '<merge time>' AND t.files_modified IS NOT NULL AND t.files_modified != '[]'"` returns ≥ 1 |
| SC5 | SessionEnd stays within the bridge budget | In the SC2 S1 test, `ec hook handle --type SessionEnd` finishes in under 2 s |
| SC6 | Real omp 19.4.2 emits the order this design assumes | Before merge: in a disposable `ec init` repository, run `omp --mode rpc` with the branch extension and the capturing `ec` shim from `verify.sh` on PATH. The first prompt makes the agent read a file, edit it, start a background `bash` job, and edit again after the job result. A second prompt is sent while the first runs. Pass when the captured payloads show one `UserPromptSubmit` per prompt, every `edit` `PostToolUse` before the `Stop` of its turn, and no `Stop` between the first edit and the wake edit |

Negative controls: each change below must make the named check fail.
- Restoring `turn_end` → `Stop`: `verify.sh` scenario 6.
- Sending `Stop` on every `agent_end`: scenarios 7 and 9.
- Ignoring `files_modified` in inference: `test_read_a_edit_b_writes_no_row`.
- Comparing tool names with case: `test_late_lowercase_edit_writes_session_end_rows`.
- Ignoring `is_error`: `test_failed_edit_is_not_a_modification`.
- Relativizing against the session `workspace_root` only: `test_nested_worktree_edit_matches_decision_file`.
- Using `resolve_repo_roots_fs` for the containing checkout: `test_foreign_nested_repo_edit_is_not_recorded`.
- Removing the `Stop` before a new prompt: scenario 8 (turn A stays `in_progress`).
- Counting a run only from `agent_start`: scenario 9, first order.

## Open Decisions

1. **Where to record per-file modification.**
   - A (selected): a new column `turns.files_modified` (schema v24). It is exact, and `files_touched` keeps its meaning for its other readers.
   - B: store paths inside `tools_used` as objects. No migration, but every reader that treats `tools_used` as a list of names breaks.
   - C: derive modified files from Git at SessionEnd. No capture change, but uncommitted edits and edits in other worktrees are lost, and the user's own edits count as agent edits.
2. **Rows before v24.** Selected: keep the current rule unchanged for NULL rows, so backfill results do not change. The alternative removes the read-A false positive from history but also removes every earlier inference.
