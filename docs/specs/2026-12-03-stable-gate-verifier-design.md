---
title: Stable-Gate Verifier
status: approved
date: 2026-12-03
schema: spec/v1
---

# Stable-Gate Verifier Design

_Created 2026-12-03._

## Overview

The ROADMAP v1.0 item "Alpha → stable status" waits for production evidence that the `capture→distill→retrieve→intervene→outcome` loop completes in multiple real sessions. No command on `main` produces that evidence, and the row does not define "multiple".

EC decision `47995ee2` already defines the gate: maturity targets, 30 independent blinded verdict adjudications, and five complete automatic sessions proven by constrained provenance. That work was built on the unmerged branch `feat/roadmap-completion` (units U2 and U3, schema v18). `main` has since shipped a different schema v18–v22, so the branch cannot merge. This spec ports U2 and U3 to `main` as schema v23.

## User Scenarios

### S1: Check whether the project can graduate

A maintainer runs `ec maturity verify-stable --since 2026-12-04T00:00:00Z --evidence-out /tmp/stable-gate.json`. The command prints each failed threshold, writes `stable-gate/v1` JSON, and exits 1. When every threshold passes, it exits 0.

### S2: Automatic rows are provably automatic

SessionEnd infers an application and an outcome from a surfaced decision. Both rows store `provenance = 'session_end'`. A row written through `ec context apply`, `ec decision outcome`, or the MCP tools always stores `manual`, whatever the note text says.

### S3: Adjudicate rule-based verdicts blind

A maintainer runs `ec checkpoint verdict-sample --size 30 --seed 7`. The output lists assessment IDs with their impact and diff summaries, but not their verdicts. The maintainer then runs `ec checkpoint verdict-adjudicate SAMPLE_ID ASSESSMENT_ID neutral --kind human --adjudicator <id> --rubric-version v1` once per item.

### S4: See adjudication progress

`ec checkpoint assess-accuracy` reports the count of independent adjudications and their agreement rate, next to the existing enrichment feedback numbers.

### S5: Read automatic evidence in an after-action report

The after-action report (AAR) of a session lists the IDs of its `session_end` applications and outcomes.

## Scope

### In

- Schema v23: a `provenance` column on `context_applications` and `decision_outcomes`, constrained to `manual`, `session_end`, `backfill`, `system`, default `manual`.
- Schema v23: a `verdict_samples` table that stores each issued sample, and a `verdict_adjudications` table with at most one row per assessment.
- Fixed provenance on each internal write path:
  - SessionEnd inference (`infer_applied_decisions` called from the SessionEnd hook, and the `ignored` outcome inference): `session_end`.
  - `ec session backfill-applied`: `backfill`. It calls the same `infer_applied_decisions`, so the function takes the provenance from its caller; it has no default that a new caller could inherit by mistake.
  - The `replaced` outcome that `ec decision supersede` writes: `system`.
  - Public CLI and MCP writes: `manual`, with no caller option to change it.
- `ec checkpoint verdict-sample` and `ec checkpoint verdict-adjudicate`, the only adjudication write path.
- Adjudication counts in `ec checkpoint assess-accuracy`.
- `session_end` evidence lists in the AAR.
- `ec maturity verify-stable`, with `stable-gate/v1` JSON output. It writes no operational rows (see Interface).
- An ADR for the provenance and adjudication contracts.
- The ROADMAP v1.0 row names the gate and its command. The row stays open.

### Out

- Flipping the README badge or the `pyproject.toml` classifier. The gate does not pass today.
- Any threshold change. The thresholds come from decision `47995ee2`.
- Marking existing rows with a provenance other than `manual`. ADR 0005 on the branch rejects inference from note text.
- Running model adjudication or LLM enrichment. Both send checkpoint content to a model and need separate user authorization. No command in this change calls a model or sends data out. `--kind model` only records a verdict that a model produced outside EC; whoever exports the content to that model needs the authorization.
- The other branch units (rename lineage, repository visibility, decision publication, Signal C).

## Assumptions and Preconditions

| Claim | Command | Observed at | Observed result | Evidence source |
|---|---|---|---|---|
| `main` is at schema v22. | `rg -n '^SCHEMA_VERSION' src/entirecontext/db/schema.py` | `2026-12-03T11:36:22Z` | `SCHEMA_VERSION = 22` | Working tree at `f2f81a8` |
| The branch used schema v18–v20 for this work, so it cannot merge. | `git show feat/roadmap-completion:src/entirecontext/db/schema.py \| rg '^SCHEMA_VERSION'` | `2026-12-03T11:36:22Z` | `SCHEMA_VERSION = 20`; `main` shipped different v18–v22 migrations | Local branch `feat/roadmap-completion` at `2b74bfe` |
| Today, only note text marks an automatic row. | `rg -n 'auto: ' src/entirecontext --glob '*.py'` | `2026-12-03T11:36:22Z` | Five write sites set an `auto:` note; no column records origin | Working tree at `f2f81a8` |
| Few sessions would qualify even with note matching. | Read-only SQL over `.entirecontext/db/local.db`: ended, non-backend sessions with a turn, a checkpoint assessment, a retrieval selection, and an `auto: session_end` application and outcome | `2026-12-03T11:36:22Z` | 3 sessions; the newest `auto: session_end` outcome is from 2026-08-30 | Local database |
| The adjudication pool is dominated by one verdict. | Read-only SQL: rule-based assessments grouped by verdict | `2026-12-03T11:36:22Z` | neutral 1,839, expand 65, narrow 1 | Local database |

## Architecture

The existing tables stay the record of each stage. The verifier derives each stage from rows, not from AAR text or note text.

A session qualifies when it started at or after `--since`, has `ended_at` set, has `backend_call = 0` (schema v22), and has all of these:

| Stage | Evidence |
|---|---|
| capture | at least one turn |
| distill | at least one checkpoint of the session with an assessment |
| retrieve | a retrieval selection of the session whose retrieval event belongs to the same session |
| intervene | a `context_applications` row of the session with `provenance = 'session_end'` that links to that selection |
| outcome | a `decision_outcomes` row of the session with `provenance = 'session_end'` that links to the same selection |

The retrieve, intervene, and outcome rows must form one chain through one `retrieval_selection_id`. Unrelated rows in one session do not qualify it. The evidence lists the chain's row IDs for each qualifying session.

The global thresholds use the existing dashboard formulas, unfiltered by `--since`: maturity ≥ 75, `applied_context_rate` ≥ 0.10, `lesson_reuse_rate` ≥ 0.20. Adjudicated assessments must number at least 30; each assessment counts once, because the table allows one adjudication per assessment. Qualifying sessions must number at least 5. The gate passes only when all five hold.

Sampling draws from rule-based assessments that have no adjudication yet. It is deterministic for a seed and the current pool: it takes one item from each verdict class that has rows, then fills the remaining slots round-robin across classes. `verdict-sample` stores each sample (ID, seed, size, ordered assessment IDs, creation time) in `verdict_samples`. A write accepts only a stored sample ID and an assessment listed in that stored sample. A caller therefore cannot make up a sample, and a sample stays valid when new checkpoints add assessments to the pool.

A write stores the assessment's verdict at write time as `source_verdict`. It rejects: a sample ID that `verdict_samples` does not hold; an assessment not listed in that stored sample; an assessment that is no longer rule-based (enrichment replaced it); an assessment that already has an adjudication; an empty adjudicator ID or rubric version; and a model adjudicator whose ID equals the assessment's `model_name`.

Blinding: the sample output shows assessment IDs, impact summaries, and diff summaries only. No sample output, write output, or error message shows the rule-based verdict.

## Interface

- `ec maturity verify-stable --since ISO --evidence-out PATH [--repo PATH]`. Exit 0 when the gate passes, 1 when it fails. Like every `ec` command, it applies pending schema migrations when it opens the database. After that, it reads only: it inserts, updates, and deletes no rows. The evidence file is its only output.
- `ec checkpoint verdict-sample --size N --seed N`.
- `ec checkpoint verdict-adjudicate SAMPLE_ID ASSESSMENT_ID VERDICT --kind human|model --adjudicator ID --rubric-version V`.
- `ec checkpoint assess-accuracy` gains `independent_adjudications`, `independent_agreement_rate`, and per-verdict counts.
- No new MCP tool. The gate is a maintainer action, not an in-session query.

## Data Model

- `context_applications.provenance TEXT NOT NULL DEFAULT 'manual' CHECK(provenance IN ('manual','session_end','backfill','system'))`.
- `decision_outcomes.provenance`: the same definition.
- `verdict_samples(sample_id, sample_seed, sample_size, assessment_ids, created_at)`, primary key `sample_id`. `assessment_ids` is a JSON array in sample order.
- `verdict_adjudications(sample_id, assessment_id, sample_seed, source_verdict, adjudicated_verdict, adjudicator_kind, adjudicator_id, rubric_version, created_at)`, primary key `assessment_id`, foreign keys to `verdict_samples` and to `assessments` with `ON DELETE CASCADE`, checks on verdicts, kind, and non-blank text fields.
- `stable-gate/v1` JSON: `schema`, `generated_at`, `repo_head`, `since`, `thresholds`, `observed`, `qualifying_sessions` (per session: stage row IDs), `adjudication` (count, agreement rate, per-verdict counts, model adjudicator IDs, rubric versions), `passed`, `failures`.

The migration is additive. Existing rows get `manual`.

## Testing

- `tests/test_migration_v023.py::test_v22_rows_default_to_manual`
- `tests/test_migration_v023.py::test_v23_rejects_unknown_provenance`
- `tests/test_migration_v023.py::test_v23_sample_and_adjudication_constraints`
- `tests/test_e2e_stable_gate.py::test_session_end_rows_record_session_end_provenance`
- `tests/test_e2e_stable_gate.py::test_public_writes_record_manual_provenance`
- `tests/test_e2e_stable_gate.py::test_backfill_and_supersede_record_fixed_provenance`
- `tests/test_e2e_stable_gate.py::test_verifier_rejects_session_with_manual_rows_only`
- `tests/test_e2e_stable_gate.py::test_verifier_rejects_unlinked_application_and_outcome`
- `tests/test_e2e_stable_gate.py::test_verifier_rejects_aar_without_session_end_outcome`
- `tests/test_e2e_stable_gate.py::test_verifier_excludes_backend_call_and_pre_since_sessions`
- `tests/test_e2e_stable_gate.py::test_verifier_passes_with_five_sessions_and_thresholds`
- `tests/test_e2e_stable_gate.py::test_verifier_is_read_only`
- `tests/test_e2e_stable_gate.py::test_sample_covers_rare_verdicts_and_hides_verdicts`
- `tests/test_e2e_stable_gate.py::test_sample_survives_new_assessments`
- `tests/test_e2e_stable_gate.py::test_adjudication_rejects_forged_duplicate_unlisted_enriched_and_dependent_writes`
- `tests/test_e2e_stable_gate.py::test_assess_accuracy_and_aar_report_new_evidence`

The E2E file writes its final `stable-gate/v1` JSON to the test's temporary directory as the repeatable artifact. The existing dashboard tests stay unchanged.

## Risks

- The gate may not pass for a long time. The newest automatic outcome is from 2026-08-30. This is the honest state; the verifier reports it and the row stays open.
- Existing automatic rows read as `manual`. Only sessions after `--since` count, so history cannot pass or fail the gate.
- Neutral dominates the pool. The sample still includes the one narrow and some expand rows; agreement on neutral can hide errors in the rare classes. Per-verdict counts make this visible.
- A new internal write path could forget its provenance and default to `manual`. That fails closed: the row cannot help a session qualify.

## Success Criteria

1. The migration adds both provenance columns and the adjudication table, and existing rows read `manual`.
   - **Measured by**: `uv run pytest -q tests/test_migration_v023.py`.
2. Each internal write path stores its fixed provenance, and public paths store `manual`.
   - **Measured by**: `uv run pytest -q tests/test_e2e_stable_gate.py -k provenance`.
3. The verifier counts a session only with all five stages and `session_end` rows, and leaves the database unchanged.
   - **Measured by**: `uv run pytest -q tests/test_e2e_stable_gate.py -k verifier`.
4. Adjudication writes are blind, unique, identified, rubric-versioned, and independent of the assessment's model.
   - **Measured by**: `uv run pytest -q tests/test_e2e_stable_gate.py -k "sample or adjudication"`.
5. On the real repository database, the verifier fails honestly and lists every unmet threshold.
   - **Measured by**: `ec maturity verify-stable --since 2026-12-03T00:00:00Z --evidence-out /tmp/stable-gate.json` exits 1, and the JSON `failures` list names each threshold below target.
6. The ROADMAP v1.0 row names the five-session gate and the command. The badge and classifier stay alpha.
   - **Measured by**: `rg -n 'verify-stable' ROADMAP.md` matches the row; `rg -n 'Development Status :: 3 - Alpha' pyproject.toml` still matches.
7. The full suite, lint, format, and type checks pass.
   - **Measured by**: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/entirecontext/`.

## Open Decisions

- Resolved 2026-12-03: the five-session window starts at the merge time of this change, so only sessions recorded with provenance count. The ROADMAP v1.0 row records that timestamp as the `--since` value.
- Model adjudication and LLM enrichment stay unauthorized until the user approves each one separately.
