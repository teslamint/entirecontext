---
title: Skip Capture of EC's Own LLM Backend Calls
status: approved
date: 2026-11-30
schema: spec/v1
---

# Skip Capture of EC's Own LLM Backend Calls Design

_Created 2026-11-30._

## Overview

EC calls `claude -p` and `codex exec` for assessments, decision extraction, and intent summaries. These CLIs run EC's own hooks, so each call is recorded as a session. Such sessions cannot apply context, yet they fill the `applied_context_rate` denominator. This spec stops new captures, marks the existing rows, and removes marked sessions from the dashboard's session-based metrics.

Governing records: ROADMAP v0.19.0 row "Stop capturing EC's own LLM backend sessions" (P2), from the [v0.18.0 retro](../retros/2026-11-30-v0180-release-retro.md). The change redefines a published metric, so implementation adds an ADR and an EC decision record. Two fresh EC decisions treat the low rate as a usage problem, not a formula problem: `a3dcb0e8` ("Won't-fix: intervene rate dilution") and `683591c1` ("Graduate intervene metrics through dogfooding discipline"). This spec does not change the formula. It removes rows that are not real sessions, so it refines those decisions and does not contradict them.

## User Scenarios

### S1: Maintainer reads the dashboard

A maintainer runs `ec dashboard`. Today `applied_context_rate` is 0.4% (8/1,931). After the migration, the same database shows 8/178 = 4.5%. The output also reports how many backend-call sessions it excluded.

### S2: SessionEnd runs enrichment

A user ends a session. `_maybe_backfill_assessments` starts an enrichment worker, which calls `claude -p`. The child CLI starts EC's hooks with `EC_BACKEND_CALL=1` in its environment. Each hook exits with code 0 and writes nothing. No session, turn, retrieval event, checkpoint, or assessment is created for that call.

### S3: Codex backend

A user sets `futures.default_backend = "codex"`. The `codex exec` child runs its notify chain, which reaches `ec hook codex-notify`. EC forwards the payload to the stored upstream notify command as before, then skips ingestion.

### S4: Existing database upgrade

The first EC command after upgrade runs migration v22. It marks 1,887 of 2,704 sessions on the 2026-11-30 snapshot. It deletes no row and changes no other column.

### S5: User's own reviewer session

A user starts Codex with a prompt that begins "You are reviewing an implementation plan...". The prompt has no `\n\n---\n\n` separator, so the migration does not mark it. New sessions like this have no environment marker, so hooks capture them as usual.

## Scope

### In

- `CLIBackend.complete()` sets `EC_BACKEND_CALL=1` in the child process environment.
- `handle_hook()` returns 0 before dispatch when `EC_BACKEND_CALL` is set. This covers every hook type.
- `ingest_codex_notify_event()` returns after the upstream forward when `EC_BACKEND_CALL` is set.
- Migration v22 adds `sessions.backend_call INTEGER NOT NULL DEFAULT 0` and marks existing rows. The fresh schema gets the same column.
- `get_dashboard_stats()` excludes marked sessions, and the rows keyed to them, from every session-derived count. It reports the excluded count.

### Out

See Non-goals.

## Assumptions and Preconditions

Evidence artifacts: [`evidence/2026-11-30-backend-session-census.sql`](evidence/2026-11-30-backend-session-census.sql) (read-only, prints counts only), [`evidence/2026-11-30-env-inheritance-probe.sh`](evidence/2026-11-30-env-inheritance-probe.sh) (one small model call per CLI), and [`evidence/2026-11-30-filter-cost.py`](evidence/2026-11-30-filter-cost.py) (works on a temporary copy). The database is the maintainer's local `.entirecontext/db/local.db`, schema v21. Census rows below come from the 13:03:57Z run.

| Claim | Command | Observed at | Observed result | Evidence source |
|---|---|---|---|---|
| An environment variable set on `claude -p` reaches the hooks it runs | `bash docs/specs/evidence/2026-11-30-env-inheritance-probe.sh` | `2026-11-30T12:57:08Z` | claude 2.1.332: exit 0, the marker appears in 2 hook invocations (SessionStart, UserPromptSubmit) | probe script output |
| The same holds for `codex exec` notify | same command | `2026-11-30T12:57:08Z` | codex-cli 0.172.0: exit 0, the marker appears in 1 notify invocation | probe script output |
| The marking predicate selects 1,887 of 2,704 sessions (1,879 claude, 8 codex) | `sqlite3 -readonly .entirecontext/db/local.db < docs/specs/evidence/2026-11-30-backend-session-census.sql` | `2026-11-30T13:03:57Z` | `marked` = 1887, `marked_by_type` = claude 1879, codex 8 | census output |
| The predicate's precision and recall versus a broad prefix match | same command | `2026-11-30T12:56:42Z` | broad prefix match: 1,891 sessions. 1,887 have the separator, and none of those has more than one turn. 4 lack the separator. `broad_with_sep_not_marked` = 0 | census output |
| The denominator falls from 1,931 to 178, and no marked session is in the numerator | same command | `2026-11-30T13:03:57Z` | `denominator_now` 1931, `denominator_after` 178, `numerator_in_marked` 0, `numerator_now` 8 | census output |
| Marked sessions feed other tables | same command | `2026-11-30T12:56:42Z` | retrieval_events 3,136 of 4,021; checkpoints 1,846 of 2,481 (1,814 with an empty diff); assessments on those checkpoints 1,845 of 2,415; context_applications 9 of 109 | census output |
| Assessment feedback split by marked origin | same command | `2026-11-30T13:03:57Z` | `assessments_feedback_split` = 2415 total, 807 with feedback, 540 of those on marked checkpoints; 570 assessments and 267 with feedback outside marked checkpoints | census output |
| Lesson-reuse inputs after exclusion | same command | `2026-11-30T13:03:57Z` | `context_applications_after` = 100 applications, 22 lesson or assessment (now 109 and 23) | census output |
| 66 marked sessions never ended | same command | `2026-11-30T13:03:57Z` | `marked_still_active` = 66 | census output |
| EC's Claude hooks in this repository are installed at project level | `rg -l "ec hook handle" .claude/settings.json .claude/settings.local.json ~/.claude/settings.json` | `2026-11-30T13:04:20Z` | only `.claude/settings.local.json` matches | working tree |
| `claude --bare` skips hooks but never reads OAuth credentials | `claude --help` | `2026-11-30T13:04:20Z` | claude 2.1.332 help for `--bare` contains "OAuth and keychain are never read" | CLI help text |
| `json_extract` on invalid metadata raises in the Python SQLite build | `uv run python docs/specs/evidence/2026-11-30-filter-cost.py .entirecontext/db/local.db` | `2026-11-30T13:03:23Z` | SQLite 3.50.4: raises `malformed JSON`. Invalid metadata rows today: 0 | cost script output |
| Query cost: column filter versus metadata filter | same command | `2026-11-30T13:03:23Z` | denominator query, mean of 10: no filter 3.60 ms, column filter 3.56 ms, JSON filter 5.10 ms; both filters return 178. Predicate scan 12.3 ms. One-time marking: column 19.5 ms, JSON 21.9 ms | cost script output |

## Trade-offs

| Option | Metric it improves | Metric it degrades | Measured cost |
|---|---|---|---|
| Selected: environment marker in `CLIBackend`, checked in `handle_hook` and codex ingest | New backend calls captured: from every call to 0 | none measured; the hook still starts a process per event | 2 hook invocations (claude) and 1 notify invocation (codex) carried the marker in the probe |
| Rejected: `claude --bare` | Skips hooks with no EC change | Breaks auth for OAuth users | help text: OAuth never read. Fixes 0 of 8 codex sessions |
| Rejected: run the backend with a temporary `cwd` | Project-level hooks do not fire | User-level hooks still fire. The model loses repository access in assessment calls | [INFERENCE] not measured; assessment input would change |
| Selected: new `sessions.backend_call` column | No JSON parsing per query; 3.56 ms denominator query | One DDL migration and a fresh-schema change | 19.5 ms one-time UPDATE on 2,704 rows |
| Rejected: `metadata` JSON key | No DDL | Every dashboard query parses JSON, and one invalid metadata row makes the dashboard raise | 5.10 ms per denominator query (+43%); 0 invalid rows today, but no constraint prevents them |
| Rejected: compute the predicate in each dashboard query | No migration | Couples the dashboard to prompt text and repeats the scan | 12.3 ms per predicate scan, repeated by every session-derived query |
| Rejected: delete marked sessions | Smallest database | Deletes 1,845 assessments (540 with feedback) through checkpoints; not reversible | 1,846 checkpoints and 1,845 assessments lost |
| Selected: exclude session-keyed rows only | Removes non-sessions from the session metrics | Checkpoint and assessment totals still include 1,845 backend-derived rows | `assessments.total` stays 2,415 |
| Rejected: also exclude checkpoints and assessments of marked sessions | Distill metrics drop backend-derived assessments | Hides 540 of 807 assessments with feedback from Distill metrics | `feedback_rate` would move 807/2,415 = 0.334 → 267/570 = 0.468 |

## Architecture

```mermaid
flowchart LR
  W[enrichment / extraction / summary worker] --> B[CLIBackend.complete]
  B -- env EC_BACKEND_CALL=1 --> C[claude -p / codex exec]
  C --> H[ec hook handle]
  C --> N[ec hook codex-notify]
  H -- marker set --> X[return 0, no write]
  N -- marker set --> U[forward to upstream notify] --> Y[skip ingest]
```

- `core/llm.py`: `CLIBackend.complete()` passes `env={**os.environ, "EC_BACKEND_CALL": "1"}` to `subprocess.run`. HTTP backends start no CLI, so they need no change.
- `hooks/handler.py`: `handle_hook()` checks the marker first and returns 0. Hook types: SessionStart, UserPromptSubmit, Stop, PostToolUse, SessionEnd, PostCommit.
- `hooks/codex_ingest.py`: `ingest_codex_notify_event()` returns after `_run_upstream_notify`, so other notify consumers still receive the event.
- `db/migrations/v022.py` and `db/schema.py`: add the column and mark rows with the census predicate (first turn has one of six exact prompt prefixes and the `\n\n---\n\n` separator, and the session has no turn 2). The step is idempotent: it adds the column only when it is absent.
- `core/dashboard.py`: add `backend_call = 0` to every query that counts sessions, turns, or rows keyed by session (`retrieval_events`, `retrieval_selections`, `context_applications` through their session). Add `sessions.excluded_backend_calls`.

The six prefixes are the opening words of `ASSESS_RUBRIC` (`core/futures.py`), the four `_SYSTEM_PROMPT_BY_SOURCE` entries (`core/decision_extraction.py`), and the intent-summary system prompt (`hooks/session_lifecycle.py`). The migration holds literal copies. A later prompt edit does not change the marks of historical rows, and new calls carry the marker.

## Interface

- Environment variable `EC_BACKEND_CALL`. EC sets it; users do not. Any non-empty value means "backend call".
- `ec dashboard` and the `ec_dashboard` MCP tool: session-based values drop as projected below, and `sessions.excluded_backend_calls` appears.
- No configuration key is added.

Projected dashboard values on the 2026-11-30 snapshot, derived from census counts [INFERENCE until SC4 runs]:

| Value | Now | After |
|---|---|---|
| `sessions.total` | 2,704 | 817 |
| `applied_context_rate` | 8/1,931 = 0.4% | 8/178 = 4.5% |
| `avg_turns_per_session` | 1.58 | 2,387/817 = 2.92 |
| `turns_with_files_rate` | 0.145 | 564/2,387 = 0.236 (still below the 0.25 score threshold) |
| `checkpoint_coverage_rate` | 0.975 | 235/286 = 0.82 |
| `retrieval_assisted_session_rate` | 0.753 | 236/796 = 0.30 |
| `search_to_selection_rate` | 0.963 | 740/885 = 0.84 |
| `lesson_reuse_rate` | 23/109 = 0.211 | 22/100 = 0.22 (still above the 0.2 threshold) |
| `maturity_score` | 71 | 76: capture 17 → 22 (+5 for `avg_turns_per_session` ≥ 2); distill 17, retrieve 25, and intervene 12 do not change |

## Testing

- `test_cli_backend_marks_child_environment`: a fake `claude` executable on `PATH` records its environment. Expected: `EC_BACKEND_CALL=1` in the child, and the parent environment unchanged. Negative control: the same fake run without `CLIBackend` shows no marker.
- `test_hooks_skip_capture_for_backend_call` (E2E, parametrized over the six hook types): with the marker set, `handle_hook` returns 0, and the row count of every table in the repository database is unchanged. This covers `sessions`, `turns`, `retrieval_events`, `retrieval_selections`, `context_applications`, `checkpoints`, and `assessments`. Negative control: SessionStart plus UserPromptSubmit without the marker create one session and one turn.
- `test_codex_notify_skips_ingest_but_forwards_upstream`: with the marker, the upstream command runs and no session is created. Negative control: without the marker, the session and turn are created.
- `test_migration_v022_marks_only_single_turn_backend_sessions`: a v21 database with one single-turn session per prefix (6, all marked), one prefix session with a second turn, one prefix session without the separator, and one separator session with another prefix. Expected: exactly the 6 marked. Replaying the migration changes nothing. A fresh schema has the same column definition.
- `test_dashboard_excludes_backend_call_sessions` (E2E): one ended real session with two turns (one with files touched), one checkpoint, one retrieval event, one selection, and one `decision` application on that selection. Three ended marked single-turn sessions each have a checkpoint, a retrieval event without a selection, and a selection on a second event. One of them also has a `lesson` application on its selection. Expected session counts: `sessions.total` = 1, `active` = 0, `ended` = 1, `excluded_backend_calls` = 3, and `sessions.recent` lists only the real session. Expected checkpoint coverage inputs: `changed_ended_sessions` = 1 and `changed_ended_sessions_with_checkpoints` = 1. Expected telemetry counts: `retrieval_events.total` = 1, `sessions_with_retrieval` = 1, `retrieval_selections.total` = 1, `sessions_with_selection` = 1, `context_applications.total` = 1, `sessions_with_application` = 1. Expected rates: `avg_turns_per_session` = 2.0, `turns_with_files_rate` = 0.5, `checkpoint_coverage_rate` = 1.0, `retrieval_assisted_session_rate` = 1.0, `search_to_selection_rate` = 1.0, `applied_context_rate` = 1.0, `lesson_reuse_rate` = 0.0. Negative control: the same rows unmarked give `sessions.total` = 4, `changed_ended_sessions` = 4, `retrieval_events.total` = 7, `sessions_with_selection` = 4, `context_applications.total` = 2, `sessions_with_application` = 2, `applied_context_rate` = 0.5, `lesson_reuse_rate` = 0.5, and `search_to_selection_rate` = 4/7. The test asserts each count, not only the rates, so a filter missing from any one session-derived query changes at least one asserted value. `checkpoints.total` and the assessment totals keep all rows (Non-goals).

## Non-goals

- Sessions created by sync import keep `backend_call = 0`. The marker is not exported. Auto sync is off in this repository, and the last import time is empty.
- Session list, search, `get_current_session`, and session context still show marked rows.
- Checkpoint and assessment totals keep backend-derived rows (see Trade-offs).
- Backend calls made outside `CLIBackend` are not marked.
- New sessions are marked only by the environment marker. A new user session is never marked, whatever its prompt.
- No row is deleted.

## Residual Risks

- 4 sessions with a backend-like prefix but no separator stay unmarked. They are user-launched Codex reviews, which is correct, but a future prompt variant without the separator would also stay unmarked. Measured miss today: 0 of 1,887.
- The migration predicate cannot see who started a session. A historical single-turn user session whose first prompt starts with one of the six exact EC system prompts followed by `\n\n---\n\n` is marked. No such session can be told apart in the data, so its count is unknown. The bound: all 1,887 marked rows have exactly one turn, and 0 of them are in the `applied_context_rate` numerator (`numerator_in_marked` = 0).
- The 66 marked sessions with `ended_at IS NULL` stay open. `get_current_session` can return one only when no newer real session exists in that workspace.
- `maturity_score` rises from 71 to 76 because the session denominator shrinks, not because more context was applied. A reader can mistake this for the Maturity 75 gate closing. Mitigation: the ROADMAP keeps `applied_context_rate ≥ 10%` as the single tracked row for that gate, and the decision record states this.
- A user who sets `EC_BACKEND_CALL` in their own shell disables capture for that shell. The name and its documentation make the purpose clear.

## Success Criteria

1. New backend calls create no rows.
   - **Measured by**: `uv run pytest -q tests/test_e2e_backend_call_capture.py`. Negative controls: the unmarked SessionStart/UserPromptSubmit case must create a session, and the unmarked codex case must ingest. A `handle_hook` that always returns 0 fails the first control.
2. The child process gets the marker.
   - **Measured by**: `uv run pytest -q -k test_cli_backend_marks_child_environment`. Negative control: the parent environment must stay unmarked, so setting `os.environ` globally fails.
3. The migration marks exactly the backend-call rows.
   - **Measured by**: `uv run pytest -q -k test_migration_v022_marks_only_single_turn_backend_sessions`. Negative controls: the multi-turn, no-separator, and other-prefix rows must stay unmarked, so a predicate that marks every prefix match fails.
4. On a copy of the 2026-11-30 database, the denominator falls from 1,931 to at most 181.
   - **Measured by**: `cp .entirecontext/db/local.db /tmp/ec-sc4.db`, then `uv run python -c` with `check_and_migrate` and `get_dashboard_stats` on that copy. Expected: `sessions_with_selection` ≤ 181 and `sessions_with_application` = 8. Negative control: the same call before migration reports 1,931; an exclusion that drops all sessions reports 0 applications and fails.
5. The dashboard excludes marked sessions.
   - **Measured by**: `uv run pytest -q -k test_dashboard_excludes_backend_call_sessions`. Negative control: the unmarked variant must report `applied_context_rate` = 0.25 and `search_to_selection_rate` = 4/7, so an implementation that filters only the denominator query fails.
6. The repository gate passes.
   - **Measured by**: `UV_NO_BUILD_ISOLATION=1 uv run pytest -q --basetemp=/tmp/ecbc`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/entirecontext/`.

## Open Decisions

1. **Maturity score jump.** The score moves from 71 to 76 only from the denominator change. Recommendation: accept it, and record in the decision that the Maturity 75 gate still requires `applied_context_rate ≥ 10%`.

## Deferred to Implementation

- Test file layout beyond the names above.
- ADR number (expected 0024) and decision-record wording.
- Whether `ec dashboard` prints `excluded_backend_calls` in its table or only in JSON output.

This spec does not reopen on new census numbers. SC4 reruns the measurement once on a database copy.
