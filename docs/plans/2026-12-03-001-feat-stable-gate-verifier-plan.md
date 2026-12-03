---
schema: plan/v1
title: Stable-Gate Verifier
type: feat
status: done
completed_by: a15a1a1fe4e39461f09496873365e4bed6e5bd1a
body_seal: 748b6dd140e64ee75f04e30c0a53ebea99e7e86b22b83b7392384b24027a1b54
date: 2026-12-03
execution: code
origin: docs/specs/2026-12-03-stable-gate-verifier-design.md
---

# Stable-Gate Verifier Plan

## Goal

Add schema v23 provenance and blinded adjudication, and a `maturity verify-stable` CLI command that checks the stable gate of EC decision `47995ee2` from database rows. The gate is expected to fail on the real database today; the ROADMAP v1.0 row stays open.

## Assumption Recheck

All commands ran in the worktree `.worktrees/stable-gate-verifier` at `dcd46cf` against the main checkout's database, observed 2026-12-03T14:31:44Z.

| Approved claim | Command | Fresh evidence | Outcome |
|---|---|---|---|
| `main` is at schema v22 | R1 | `SCHEMA_VERSION = 22` | match |
| The branch is at schema v20 and cannot merge | R2 | `SCHEMA_VERSION = 20` | match |
| Only note text marks an automatic row | R3 | 6 matches in 4 files: `auto_apply.py` 2, `decisions.py` 2, `session_lifecycle.py` 1, `mcp/tools/session.py` 1; no provenance column | match (the spec said five write sites; the sixth match is the `replaced` lookup `LIKE 'auto:%'` in `decisions.py`, not a write) |
| 3 sessions qualify with note matching; newest automatic outcome 2026-08-30 | R4 | 3; `2026-08-30T04:12:35.382300+00:00` | match |
| Pool: neutral 1,839, expand 65, narrow 1 | R4 | neutral 1,842, expand 65, narrow 1 | match (+3 new checkpoints) |

```bash implementation-only reason=assumption-recheck-commands
# R1
rg -n '^SCHEMA_VERSION' src/entirecontext/db/schema.py
# R2
git show feat/roadmap-completion:src/entirecontext/db/schema.py | rg '^SCHEMA_VERSION'
# R3
rg -c 'auto: ' src/entirecontext --glob '*.py'
# R4 (read-only, main checkout database)
D="file:$HOME/workspace/entirecontext/.entirecontext/db/local.db?mode=ro"
sqlite3 "$D" "SELECT count(*) FROM sessions s WHERE s.ended_at IS NOT NULL AND s.backend_call=0 AND EXISTS(SELECT 1 FROM turns t WHERE t.session_id=s.id) AND EXISTS(SELECT 1 FROM assessments a JOIN checkpoints c ON c.id=a.checkpoint_id WHERE c.session_id=s.id) AND EXISTS(SELECT 1 FROM retrieval_selections r WHERE r.session_id=s.id) AND EXISTS(SELECT 1 FROM context_applications ca WHERE ca.session_id=s.id AND ca.note LIKE 'auto: session_end%') AND EXISTS(SELECT 1 FROM decision_outcomes o WHERE o.session_id=s.id AND o.note LIKE 'auto: session_end%'); SELECT max(created_at) FROM decision_outcomes WHERE note LIKE 'auto: session_end%'; SELECT verdict, count(*) FROM assessments WHERE model_name='rule-based' GROUP BY verdict;"
```

## Architecture notes

- Governing records: spec `docs/specs/2026-12-03-stable-gate-verifier-design.md` (approved `87aeb02`; `dcd46cf` changed only the test-identifier format so `scripts/validate_plan.py` can read it). EC decision `47995ee2` sets the thresholds. Branch `feat/roadmap-completion` commits `3992708`, `e33ce37`, `d0bae18` are the source to port; their v18 migration becomes v23 here.
- Known Pattern: `db/migrations/v022.py` uses callable steps that check `PRAGMA table_info` before `ALTER TABLE ADD COLUMN`; `tests/test_migration_v022.py` builds a v21 database by dropping the new column and the version row from a fresh schema. v23 and its test copy that shape. `apply_migrations` runs each version's steps and the version insert in one transaction.
- Known Pattern: CLI subcommand groups register through `register(app)` in each `cli/*_cmds.py`, listed in `_MODULES` in `cli/__init__.py`. Commands open the database with `get_db(project_root)` then `check_and_migrate(conn)`.
- Provenance values live in one module, `core/provenance.py` (`Provenance = Literal["manual", "session_end", "backfill", "system"]`, `validate_provenance`). The SQL `CHECK` lists the same four literals; a test compares the two.
- Write sites and their provenance (every `INSERT` into `context_applications` or `decision_outcomes` on `main`):
  - `core/telemetry.py:record_context_application` and `core/decisions.py:record_decision_outcome` gain a keyword `provenance: Provenance = "manual"`.
  - `core/auto_apply.py:infer_applied_decisions` gains a required keyword `provenance: Provenance` (no default) and passes it to all three writer calls.
  - `hooks/session_lifecycle.py:_maybe_infer_applied_decisions` passes `session_end`; the `ignored` inference at `hooks/session_lifecycle.py:436` passes `session_end`.
  - `cli/session_cmds.py:session_backfill_applied` passes `backfill`.
  - `core/decisions.py:supersede_decision` raw `INSERT` writes `system`.
  - Public paths keep the default `manual` and expose no option: `cli/context_cmds.py`, `cli/decisions_cmds.py`, `mcp/tools/session.py` (both calls), `mcp/tools/decisions.py`.
- Test callers of `infer_applied_decisions` (`tests/test_auto_apply.py`, `tests/test_e2e_autonomous_loop.py`, `tests/test_lesson_auto_apply.py`, `tests/test_outcome_inference.py`) must pass `provenance=`; 28 call sites across `src/` and `tests/`.
- `core/worktree_merge.py` copies rows by the source table's columns; a pre-v23 source has no `provenance` column, so merged rows take the target default `manual`. No change needed.
- Session time filter: `sessions.started_at` mixes `...Z` and `...+00:00` forms, so the verifier compares with `julianday(started_at) >= julianday(?)` and rejects a `--since` value that `julianday` cannot parse.
- Blinding: `impact_summary` of a rule-based assessment is the first commit message or `Auto-assessed checkpoint`; it does not contain the verdict. The sample output omits `verdict`, `feedback`, `feedback_reason`, `model_name`, and `roadmap_alignment`.
- The verifier calls `get_dashboard_stats(conn)` without `since` for the three rate thresholds, as the spec requires.

## File structure

| File | Action | Responsibility |
|---|---|---|
| `src/entirecontext/core/provenance.py` | Create | `Provenance` literal type and `validate_provenance`. |
| `src/entirecontext/db/migrations/v023.py` | Create | Provenance columns; `verdict_samples` and `verdict_adjudications` tables. |
| `src/entirecontext/db/migrations/__init__.py` | Modify | Range to 24. |
| `src/entirecontext/db/schema.py` | Modify | `SCHEMA_VERSION = 23`; columns and tables in the fresh DDL. |
| `src/entirecontext/core/telemetry.py` | Modify | `provenance` keyword on `record_context_application`. |
| `src/entirecontext/core/decisions.py` | Modify | `provenance` keyword on `record_decision_outcome`; `system` in `supersede_decision`. |
| `src/entirecontext/core/auto_apply.py` | Modify | Required `provenance` keyword on `infer_applied_decisions`. |
| `src/entirecontext/hooks/session_lifecycle.py` | Modify | Pass `session_end` at both SessionEnd write paths. |
| `src/entirecontext/cli/session_cmds.py` | Modify | Pass `backfill`. |
| `tests/test_auto_apply.py`, `tests/test_e2e_autonomous_loop.py`, `tests/test_lesson_auto_apply.py`, `tests/test_outcome_inference.py` | Modify | Pass `provenance=` to `infer_applied_decisions`. |
| `tests/test_migration_v023.py` | Create | Migration tests (U1). |
| `src/entirecontext/core/verdict_adjudication.py` | Create | Sampling, stored samples, adjudication writes. |
| `src/entirecontext/core/auto_assess.py` | Modify | Adjudication fields in `compute_verdict_accuracy`. |
| `src/entirecontext/cli/checkpoint_cmds.py` | Modify | `verdict-sample`, `verdict-adjudicate`; adjudication lines in `assess-accuracy`. |
| `src/entirecontext/core/maturity.py` | Create | `verify_stable`, `write_stable_evidence`. |
| `src/entirecontext/cli/maturity_cmds.py` | Create | The `maturity verify-stable` command. |
| `src/entirecontext/cli/__init__.py` | Modify | Register `maturity_cmds`. |
| `src/entirecontext/core/aar.py` | Modify | `automatic_application_evidence`, `automatic_outcome_evidence`. |
| `tests/test_e2e_stable_gate.py` | Create | E2E tests (U1-U3). |
| `docs/adr/0026-stable-gate-provenance-and-adjudication.md` | Create | ADR for the provenance, adjudication, and evidence contracts. |
| `docs/spec.md` | Modify | New commands, columns, tables. |
| `docs/entirecontext-project-manual.md` | Modify | Schema mentions 22 → 23 (`tests/test_contract_sync.py` checks them). |
| `CHANGELOG.md` | Modify | `[Unreleased]` entry naming schema v23. |
| `ROADMAP.md` | Modify | v1.0 row names the gate, the command, and the `--since` value. |

## Scenario coverage map

| Scenario | Unit chain | Scenario evidence |
|---|---|---|
| S1 Check whether the project can graduate | U1 → U2 → U3 → U4 | `test_verifier_passes_with_five_sessions_and_thresholds`; U4 real-database run exits 1 with failures |
| S2 Automatic rows are provably automatic | U1 | `test_session_end_rows_record_session_end_provenance`, `test_public_writes_record_manual_provenance`, `test_backfill_and_supersede_record_fixed_provenance` |
| S3 Adjudicate rule-based verdicts blind | U1 → U2 | `test_sample_covers_rare_verdicts_and_hides_verdicts`, `test_adjudication_rejects_forged_duplicate_unlisted_enriched_and_dependent_writes` |
| S4 See adjudication progress | U2 | `test_assess_accuracy_and_aar_report_new_evidence` |
| S5 Automatic evidence in the AAR | U1 → U3 | `test_assess_accuracy_and_aar_report_new_evidence` |

## Implementation Units

## U1: Schema v23 and fixed provenance on every write path

Execution note: test-first

Files:
  Create: `src/entirecontext/core/provenance.py`, `src/entirecontext/db/migrations/v023.py`
  Modify: `src/entirecontext/db/migrations/__init__.py`, `src/entirecontext/db/schema.py`, `src/entirecontext/core/telemetry.py`, `src/entirecontext/core/decisions.py`, `src/entirecontext/core/auto_apply.py`, `src/entirecontext/hooks/session_lifecycle.py`, `src/entirecontext/cli/session_cmds.py`, and the four test files that use `infer_applied_decisions`
  Test: `tests/test_migration_v023.py`, `tests/test_e2e_stable_gate.py`

Interfaces:
  Consumes: `record_context_application(conn, *, application_type, selection_id=None, source_type=None, source_id=None, note=None, session_id=None, turn_id=None) -> dict`; `record_decision_outcome(conn, decision_id, outcome_type, *, retrieval_selection_id=None, note=None, session_id=None, turn_id=None) -> dict`; `infer_applied_decisions(conn, session_id, *, dry_run=False, repo_path=None, workspace_root=None) -> dict`.
  Produces: `core/provenance.py`: `Provenance = Literal["manual", "session_end", "backfill", "system"]`, `VALID_PROVENANCE: tuple[str, ...]`, `validate_provenance(value: str) -> Provenance` (raises `ValueError`). Both writers take `provenance: Provenance = "manual"` and return it in their dict. `infer_applied_decisions(..., provenance: Provenance)` with no default. Columns `context_applications.provenance` and `decision_outcomes.provenance`: `TEXT NOT NULL DEFAULT 'manual' CHECK(provenance IN ('manual','session_end','backfill','system'))`. Tables `verdict_samples(sample_id TEXT PRIMARY KEY, sample_seed INTEGER NOT NULL, sample_size INTEGER NOT NULL CHECK(sample_size > 0), assessment_ids TEXT NOT NULL, created_at TEXT NOT NULL)` and `verdict_adjudications(assessment_id TEXT PRIMARY KEY REFERENCES assessments(id) ON DELETE CASCADE, sample_id TEXT NOT NULL REFERENCES verdict_samples(sample_id) ON DELETE CASCADE, sample_seed INTEGER NOT NULL, source_verdict TEXT NOT NULL CHECK(source_verdict IN ('expand','narrow','neutral')), adjudicated_verdict TEXT NOT NULL CHECK(adjudicated_verdict IN ('expand','narrow','neutral')), adjudicator_kind TEXT NOT NULL CHECK(adjudicator_kind IN ('human','model')), adjudicator_id TEXT NOT NULL CHECK(TRIM(adjudicator_id) != ''), rubric_version TEXT NOT NULL CHECK(TRIM(rubric_version) != ''), created_at TEXT NOT NULL)`.

Test scenarios:
  happy: `test_v22_rows_default_to_manual`. A v22 database (fresh schema with both columns and both tables dropped, version rows above 22 deleted) holds one application and one outcome; after `apply_migrations(conn, 22)` both read `manual` and the version is 23.
  error: `test_v23_rejects_unknown_provenance`. Inserting `provenance='hook'` into either table raises `sqlite3.IntegrityError`; `validate_provenance("hook")` raises `ValueError`; the set in the `CHECK` text equals `VALID_PROVENANCE`.
  edge: `test_v23_sample_and_adjudication_constraints`. A second adjudication for the same assessment, a blank adjudicator ID, an unknown kind, and an adjudication naming a missing sample each raise `IntegrityError`; deleting the assessment deletes its adjudication. Replaying the migration on a v23 database changes nothing.
  integration: `test_session_end_rows_record_session_end_provenance` (Covers S2). In `ec_repo`, a decision is linked to `src/db.py`, a session has a hook retrieval event and a selection for it, a later turn touches `src/db.py`, and the SessionEnd handler runs with `infer_applied_on_session_end = true` and `infer_ignored_on_session_end = true`; the application and the `accepted` outcome read `session_end`, and an `ignored` outcome for a second surfaced decision reads `session_end`.
  integration: `test_public_writes_record_manual_provenance` (Covers S2). The `context apply` and `decision outcome` CLI commands through `CliRunner`, and the MCP `ec_context_apply` and `ec_decision_outcome` tool functions, each with a note `auto: session_end forged`, store `manual`.
  integration: `test_backfill_and_supersede_record_fixed_provenance` (Covers S2). The `session backfill-applied` command writes `backfill` rows; the `decision supersede` command writes a `replaced` outcome with `system`.

Steps:
  1. Write `tests/test_migration_v023.py` with the three tests above, copying the fixture shape of `tests/test_migration_v022.py`.
  2. Write the three provenance tests in `tests/test_e2e_stable_gate.py`. Run the U1 checks; confirm they fail because the column does not exist.
  3. Create `core/provenance.py` and `db/migrations/v023.py` (steps: add each column if missing; `CREATE TABLE IF NOT EXISTS` both tables and an index on `verdict_adjudications(sample_id)`). Set `SCHEMA_VERSION = 23`, add the columns and tables to the fresh DDL in `db/schema.py`, and change the range in `migrations/__init__.py` to `range(2, 24)`.
  4. Add the `provenance` keyword to both writers (validate, insert, return). Make `infer_applied_decisions` require it and pass it to all three writer calls. Pass `session_end` at both SessionEnd paths, `backfill` in `session_backfill_applied`, and write `system` in the `supersede_decision` insert. Add `provenance="session_end"` to the existing test calls of `infer_applied_decisions`.
  5. Run the U1 checks; all pass. Run the existing test files of the modified modules: `tests/test_auto_apply.py tests/test_lesson_auto_apply.py tests/test_outcome_inference.py tests/test_e2e_autonomous_loop.py tests/test_decisions_core.py tests/test_telemetry.py tests/test_session_lifecycle.py tests/test_session_cmds.py tests/test_mcp.py tests/test_migration_v022.py`.
  6. Commit: `feat(telemetry): record where each application and outcome came from`.

```bash implementation-only reason=u1-checks
uv run pytest -q tests/test_migration_v023.py tests/test_e2e_stable_gate.py -k "provenance or v22 or v23" --basetemp=/tmp/ecsg1
```

Acceptance: the U1 checks and the listed existing test files pass; `rg -n 'INSERT INTO (context_applications|decision_outcomes)' src/entirecontext --glob '!**/migrations/**'` lists only the three insert sites, each with a `provenance` column.

## U2: Blinded sampling and adjudication

Execution note: test-first

Files:
  Create: `src/entirecontext/core/verdict_adjudication.py`
  Modify: `src/entirecontext/core/auto_assess.py`, `src/entirecontext/cli/checkpoint_cmds.py`
  Test: `tests/test_e2e_stable_gate.py`

Interfaces:
  Consumes: the U1 tables; `VALID_VERDICTS` from `core/futures.py`; `transaction` from `core/context.py`.
  Produces: `create_verdict_sample(conn, *, size: int, seed: int) -> dict` returning `{"sample_id", "size", "seed", "items": [{"assessment_id", "impact_summary", "diff_summary"}]}` and inserting one `verdict_samples` row; `record_verdict_adjudication(conn, *, sample_id, assessment_id, verdict, kind, adjudicator_id, rubric_version) -> dict`; `compute_verdict_accuracy` adds `independent_adjudications: int`, `independent_agreement_rate: float | None`, `independent_per_verdict: dict[str, dict[str, int]]`, `model_adjudicator_ids: list[str]`, `rubric_versions: list[str]`, and returns them also when no enriched rows exist. CLI: the `checkpoint verdict-sample` command with `--size N --seed N` (prints the sample ID, then one block per item); the `checkpoint verdict-adjudicate` command with arguments `SAMPLE_ID ASSESSMENT_ID VERDICT` and options `--kind human|model`, `--adjudicator ID`, `--rubric-version V`.

Sample rules: the pool is rule-based assessments with a verdict in `VALID_VERDICTS` and no adjudication, ordered by `created_at, id`. A `random.Random(seed)` shuffles each verdict class; the first pass takes one item from each non-empty class in `VALID_VERDICTS` order, then round-robin fills to `size`. The sample ID is `stable-gate-v1:<seed>:<first 16 hex of the SHA-256 of the comma-joined IDs>`. Creating the same sample twice keeps one row (`INSERT OR IGNORE`). An empty pool or `size <= 0` raises `ValueError` without a row.

Test scenarios:
  happy: `test_sample_covers_rare_verdicts_and_hides_verdicts` (Covers S3). With 20 neutral, 3 expand, and 1 narrow rule-based assessments, `--size 6` includes the narrow and at least one expand; the same seed and pool give the same ID; the CLI output does not contain the words `expand`, `narrow`, or `neutral` (fixture summaries avoid those words), and each JSON item has exactly three keys.
  edge: `test_sample_survives_new_assessments`. After a sample is created, two new rule-based assessments are added; an adjudication for an item of the old sample still succeeds.
  error: `test_adjudication_rejects_forged_duplicate_unlisted_enriched_and_dependent_writes`. Each of these raises `ValueError`, writes no row, and does not include the stored verdict in its message: a well-formed ID that is not stored; an assessment not in the stored sample; a second adjudication of the same assessment from a different sample; an assessment enriched after sampling (`model_name` no longer `rule-based`); a blank adjudicator; `--kind model` with an adjudicator ID equal to the assessment's `model_name`. The CLI exits 1 for one of them.
  integration: `test_assess_accuracy_and_aar_report_new_evidence`, first half (Covers S4). After two adjudications (one agree, one disagree), the `checkpoint assess-accuracy` command prints `Independent adjudications: 2` and `50.0%`.

Steps:
  1. Write the three U2 tests and the first half of the accuracy test. Run the U2 checks; confirm they fail on the missing module.
  2. Implement `core/verdict_adjudication.py` per the rules above, writing the sample row and each adjudication inside `transaction(conn)`.
  3. Extend `compute_verdict_accuracy` and the `assess-accuracy` output; add the two CLI commands with `check_and_migrate` after `get_db`.
  4. Run the U2 checks and `tests/test_auto_assess.py tests/test_checkpoint_cmds.py`; all pass.
  5. Commit: `feat(checkpoint): adjudicate rule-based verdicts blind`.

```bash implementation-only reason=u2-checks
uv run pytest -q tests/test_e2e_stable_gate.py -k "sample or adjudication or assess_accuracy" tests/test_auto_assess.py tests/test_checkpoint_cmds.py --basetemp=/tmp/ecsg2
```

Acceptance: the U2 checks pass; a forged sample ID is rejected before any read of the assessment's verdict.

## U3: Stable-gate verifier and AAR evidence

Execution note: test-first

Files:
  Create: `src/entirecontext/core/maturity.py`, `src/entirecontext/cli/maturity_cmds.py`
  Modify: `src/entirecontext/cli/__init__.py`, `src/entirecontext/core/aar.py`
  Test: `tests/test_e2e_stable_gate.py`

Interfaces:
  Consumes: `get_dashboard_stats(conn)`; U1 and U2 tables.
  Produces: `STABLE_GATE_THRESHOLDS = {"maturity_score": 75, "applied_context_rate": 0.10, "lesson_reuse_rate": 0.20, "independent_adjudications": 30, "automatic_sessions": 5}`; `verify_stable(conn, *, since: str, repo_path: str | Path) -> dict` returning the `stable-gate/v1` object (`schema`, `generated_at`, `repo_head`, `since`, `thresholds`, `observed`, `qualifying_sessions`, `adjudication`, `passed`, `failures`); `write_stable_evidence(result, path) -> None` (sorted keys, indent 2, trailing newline). `generate_aar` adds `automatic_application_evidence` and `automatic_outcome_evidence`: lists of `{"id", "provenance"}` for the session's `session_end` rows. CLI: the `maturity verify-stable` command with options `--since ISO`, `--evidence-out PATH`, and optional `--repo PATH`; exit 0 on pass and 1 on fail, one `- <failure>` line each.

Qualifying query, per session: `ended_at IS NOT NULL`, `backend_call = 0`, `julianday(started_at) >= julianday(:since)`; at least one turn; at least one assessment joined through a checkpoint of the session; and one `retrieval_selections` row `rs` of the session whose `retrieval_events` row has the same session, with a `context_applications` row of the session where `retrieval_selection_id = rs.id AND provenance = 'session_end'` and a `decision_outcomes` row of the session with the same two conditions. The evidence records, per session, the turn count, the assessment IDs, and the chain `{selection_id, retrieval_event_id, application_id, outcome_id}` (lowest IDs when several chains exist). A `--since` that `julianday` cannot parse raises `ValueError` before any session query.

Test scenarios:
  error: `test_verifier_rejects_session_with_manual_rows_only`. A session with every stage but `manual` application and outcome rows does not qualify.
  error: `test_verifier_rejects_unlinked_application_and_outcome`. A `session_end` application on selection A and a `session_end` outcome on selection B in one session do not qualify it.
  error: `test_verifier_rejects_aar_without_session_end_outcome`. A session whose AAR file exists and lists a `session_end` application but has no `session_end` outcome does not qualify.
  edge: `test_verifier_excludes_backend_call_and_pre_since_sessions`. An otherwise complete session with `backend_call = 1`, one started a second before `--since` in `+00:00` form, and one still open are excluded; a complete session with a `Z`-form `started_at` after `--since` qualifies.
  happy: `test_verifier_passes_with_five_sessions_and_thresholds` (Covers S1). With `get_dashboard_stats` monkeypatched to return maturity 80 and both rates at their thresholds, 30 adjudications, and five complete sessions, `passed` is true and `failures` is empty; removing one session gives exactly one failure, `Need 5 qualifying sessions; found 4.`. The test writes the passing evidence to `tmp_path / "stable-gate.json"` as the repeatable artifact and reloads it.
  edge: `test_verifier_is_read_only`. `conn.total_changes` and a row-count snapshot of every table are equal before and after `verify_stable`; the CLI on an unmigrated v22 database migrates it, then writes only the evidence file.
  integration: `test_assess_accuracy_and_aar_report_new_evidence`, second half (Covers S5). `generate_aar` for a complete session lists the `session_end` application and outcome IDs, and lists nothing for `manual` rows.

Steps:
  1. Write the U3 tests and the second half of the accuracy test. Run the U3 checks; confirm they fail on the missing module.
  2. Implement `core/maturity.py` with the query above and five failure messages: `Maturity score below threshold: X < 75.`, `Applied-context rate below threshold: X < 0.100.`, `Lesson reuse rate below threshold: X < 0.200.`, `Independent adjudications below threshold: X < 30.`, `Need 5 qualifying sessions; found X.`. `repo_head` is the output of Git's `rev-parse HEAD` in `repo_path`, or `null` when that fails.
  3. Add `cli/maturity_cmds.py` with `register(app)` adding the `maturity` group, and list it in `_MODULES`. `--repo` defaults to `find_project_root()`.
  4. Add the two AAR lists.
  5. Run the U3 checks and `tests/test_aar.py tests/test_dashboard.py`; all pass.
  6. Commit: `feat(maturity): verify the stable gate from database rows`.

```bash implementation-only reason=u3-checks
uv run pytest -q tests/test_e2e_stable_gate.py tests/test_aar.py tests/test_dashboard.py --basetemp=/tmp/ecsg3
```

Acceptance: the U3 checks pass; the help text of the `maturity verify-stable` command lists the three options.

## U4: Records, documentation, and the real-database run

Execution note: skip-test-first

Files:
  Create: `docs/adr/0026-stable-gate-provenance-and-adjudication.md`
  Modify: `docs/spec.md`, `docs/entirecontext-project-manual.md`, `CHANGELOG.md`, `ROADMAP.md`
  Test: `tests/test_contract_sync.py` (existing)

Interfaces:
  Consumes: U1-U3 behavior.
  Produces: documentation only.

Test scenarios:
  happy: `tests/test_contract_sync.py` passes with schema 23 in the manual and the CHANGELOG.
  edge: n/a — documentation unit.
  error: the real-database run exits 1 (gate failed), not 2 (usage error).
  integration: Covers S1 with the real database.

Steps:
  1. Write ADR 0026 (Context, Decision, Rejected Alternatives, Consequences), naming EC decision `47995ee2` and the unmerged branch ADR it replaces on `main`.
  2. Add the commands, columns, and tables to `docs/spec.md` §3.1, §4.1, and §7.1. Change the four schema mentions in the manual from 22 to 23.
  3. Add a `[Unreleased]` → Added entry naming schema v23, the `maturity verify-stable` command, and the two new `checkpoint` commands.
  4. Edit the ROADMAP v1.0 "Alpha → stable status" row: replace "no session count defines 'multiple real sessions' yet" with the gate (five sessions, 30 adjudications, the three rates), the command, and "`--since` is the merge time of this PR". The badge and classifier stay alpha.
  5. Run the real-database check in the fence below against a backup copy of the main checkout's database. Record the exit status and the failure list in the PR description.
  6. Run the contract test in the U4 checks fence. Commit: `docs(maturity): record the stable-gate contract`.

```bash implementation-only reason=u4-real-database-run
set -euo pipefail
copy=$(mktemp -d)
git -C "$copy" init -q repo
git -C "$copy/repo" -c commit.gpgsign=false commit -q --allow-empty -m init
mkdir -p "$copy/repo/.entirecontext/db"
sqlite3 ~/workspace/entirecontext/.entirecontext/db/local.db ".backup '$copy/repo/.entirecontext/db/local.db'"
set +e
uv run ec maturity verify-stable --repo "$copy/repo" --since 2026-12-03T00:00:00Z --evidence-out /tmp/stable-gate.json
echo "exit $?"
set -e
rm -rf "$copy"
```

```bash implementation-only reason=u4-checks
uv run pytest -q tests/test_contract_sync.py --basetemp=/tmp/ecsg4
rg -n 'Development Status :: 3 - Alpha' pyproject.toml
```

Acceptance: the U4 checks pass and the classifier line still matches; the real-database run prints `Stable gate passed: False` and exits 1.

## Spec Test Disposition

| Spec test | Disposition | Plan test(s) | Rationale |
|---|---|---|---|
| `test_migration_v023.py::test_v22_rows_default_to_manual` | retained | `test_migration_v023.py::test_v22_rows_default_to_manual` | U1 |
| `test_migration_v023.py::test_v23_rejects_unknown_provenance` | retained | `test_migration_v023.py::test_v23_rejects_unknown_provenance` | U1 |
| `test_migration_v023.py::test_v23_sample_and_adjudication_constraints` | retained | `test_migration_v023.py::test_v23_sample_and_adjudication_constraints` | U1 |
| `test_e2e_stable_gate.py::test_session_end_rows_record_session_end_provenance` | retained | `test_e2e_stable_gate.py::test_session_end_rows_record_session_end_provenance` | U1 |
| `test_e2e_stable_gate.py::test_public_writes_record_manual_provenance` | retained | `test_e2e_stable_gate.py::test_public_writes_record_manual_provenance` | U1 |
| `test_e2e_stable_gate.py::test_backfill_and_supersede_record_fixed_provenance` | retained | `test_e2e_stable_gate.py::test_backfill_and_supersede_record_fixed_provenance` | U1 |
| `test_e2e_stable_gate.py::test_verifier_rejects_session_with_manual_rows_only` | retained | `test_e2e_stable_gate.py::test_verifier_rejects_session_with_manual_rows_only` | U3 |
| `test_e2e_stable_gate.py::test_verifier_rejects_unlinked_application_and_outcome` | retained | `test_e2e_stable_gate.py::test_verifier_rejects_unlinked_application_and_outcome` | U3 |
| `test_e2e_stable_gate.py::test_verifier_rejects_aar_without_session_end_outcome` | retained | `test_e2e_stable_gate.py::test_verifier_rejects_aar_without_session_end_outcome` | U3 |
| `test_e2e_stable_gate.py::test_verifier_excludes_backend_call_and_pre_since_sessions` | retained | `test_e2e_stable_gate.py::test_verifier_excludes_backend_call_and_pre_since_sessions` | U3 |
| `test_e2e_stable_gate.py::test_verifier_passes_with_five_sessions_and_thresholds` | retained | `test_e2e_stable_gate.py::test_verifier_passes_with_five_sessions_and_thresholds` | U3 |
| `test_e2e_stable_gate.py::test_verifier_is_read_only` | retained | `test_e2e_stable_gate.py::test_verifier_is_read_only` | U3 |
| `test_e2e_stable_gate.py::test_sample_covers_rare_verdicts_and_hides_verdicts` | retained | `test_e2e_stable_gate.py::test_sample_covers_rare_verdicts_and_hides_verdicts` | U2 |
| `test_e2e_stable_gate.py::test_sample_survives_new_assessments` | retained | `test_e2e_stable_gate.py::test_sample_survives_new_assessments` | U2 |
| `test_e2e_stable_gate.py::test_adjudication_rejects_forged_duplicate_unlisted_enriched_and_dependent_writes` | retained | `test_e2e_stable_gate.py::test_adjudication_rejects_forged_duplicate_unlisted_enriched_and_dependent_writes` | U2 |
| `test_e2e_stable_gate.py::test_assess_accuracy_and_aar_report_new_evidence` | retained | `test_e2e_stable_gate.py::test_assess_accuracy_and_aar_report_new_evidence` | U2 and U3 |

## Verification procedure

- Each unit: its tests fail before the change and pass after.
- Pre-implementation baseline, recorded before U1: `SCHEMA_VERSION` is 22 and no source file defines a `provenance` column or an adjudication table. The validator checks this recorded evidence and does not rerun it.

```bash plan-check id=baseline-schema-v22 expected-status=0 evidence=docs/plans/evidence/2026-12-03-001-feat-stable-gate-verifier-plan-b2e349c90d3c/baseline-schema-v22.json
set -euo pipefail
grep -q '^SCHEMA_VERSION = 22$' src/entirecontext/db/schema.py
test -z "$(git grep -l -e 'provenance TEXT' -e 'verdict_adjudications' -- src || true)"
```

- After U4: run the repository gate.

```bash implementation-only reason=repository-gate
uv run pytest -q --basetemp=/tmp/ecsg
uv run ruff check .
uv run ruff format --check .
uv run mypy src/entirecontext/
```

## Mutation/failure-state matrix

No stateful ceremony in the deliverable; no mutation/failure-state matrix required.

The v23 migration changes persisted state on upgrade, but `apply_migrations` runs it in one transaction, it is idempotent on replay (`test_v23_sample_and_adjudication_constraints`), and it publishes nothing outside the local database. The verifier writes only its evidence file. The adjudication commands write local rows inside `transaction(conn)`.

## Carry-forward trigger audit

Audited `ROADMAP.md` on this branch at `dcd46cf` (origin/main `f2f81a8`): 4 open checkbox rows.

| Open row | Trigger class | Observation | Disposition |
|---|---|---|---|
| applied_context_rate ≥ 10% (v0.13.0) | drift-based | The verifier reads the rate; this plan does not change it | Not fired |
| Alpha → stable status (v1.0) | edit-based (README badge, classifier) and event-based | This plan implements the gate the row waits for | Folded in: U4 step 4 rewrites the row; the row stays open |
| Sharpen product messaging around decision memory | unclassifiable | Not touched | Not fired |
| Team-scoped decisions | event-based | Not touched | Not fired |

Attestation: every open row above was compared with the File structure table.

## Deferred to Follow-Up Work

- Porting the other `feat/roadmap-completion` units (rename lineage, repository visibility, decision publication, Signal C): spec Out.
- Model adjudication runs and LLM enrichment runs: each needs separate user authorization.
- Deciding what to do with the unmerged branch itself: the user's call after this merges.

## Open unknowns

Planning-time: none.
Implementation-time: whether `tests/test_mcp.py` or `tests/test_session_cmds.py` assert exact dict keys that the new `provenance` field changes; the exact Rich layout of the sample output.
