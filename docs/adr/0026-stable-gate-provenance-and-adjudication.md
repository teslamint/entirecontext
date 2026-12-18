# 26. Stable-Gate Provenance, Blinded Adjudication, and Evidence

Date: 2026-12-03

## Status

Accepted

The promotion rule is refined by [ADR 0028](0028-stable-gate-counts-project-runs-only.md): only a project run counts.

## Context

The ROADMAP v1.0 item "Alpha → stable status" waits for production evidence that the `capture→distill→retrieve→intervene→outcome` loop completes in more than one real session. EC decision `47995ee2` defines that evidence: the maturity targets, 30 independent blinded verdict adjudications, and five complete automatic sessions. The unmerged branch `feat/roadmap-completion` built this as schema v18. `main` shipped a different v18–v22, so that work could not merge.

Before this change, only note text marked an automatic row. Any caller of `ec context apply` or `ec decision outcome` could write the same `auto: session_end ...` note. The governing specification is `docs/specs/2026-12-03-stable-gate-verifier-design.md`.

## Decision

Schema v23 adds a `provenance` column to `context_applications` and `decision_outcomes`. Its values are `manual`, `session_end`, `backfill`, and `system`, and it defaults to `manual`. Public CLI and MCP writes always store `manual`. SessionEnd inference stores `session_end`, `ec session backfill-applied` stores `backfill`, and `ec decision supersede` stores `system`. `infer_applied_decisions` takes its provenance from the caller and has no default. Existing rows become `manual`.

Schema v23 also adds `verdict_samples` and `verdict_adjudications`. `ec checkpoint verdict-sample` stores each sample. `ec checkpoint verdict-adjudicate` is the only write path. It accepts an assessment only when a stored sample lists it, and it allows one adjudication per assessment. It rejects a model adjudicator whose ID equals the assessment's `model_name`. No sample output or error message shows the rule-based verdict.

`ec maturity verify-stable` checks the gate and writes `stable-gate/v1` JSON to a new file; it refuses an existing path. A session counts when it started at or after `--since`, has ended, is not an EC backend call, and has a turn and an assessment. One retrieval selection of the session must also link to a `session_end` application and a `session_end` outcome for the selection's decision. The rate thresholds use the dashboard formulas without a time filter. The command applies pending migrations when it opens an older database. After that, it reads every count in one read transaction and inserts, updates, and deletes no rows.

Rejected options:

- Count rows whose note starts with `auto:`. Any caller can write that note.
- Mark existing rows from their note text. The same reason applies, so history stays `manual`.
- Rebuild the sample from its seed on each adjudication, as the branch did. Every new checkpoint adds an assessment, so open samples became invalid.
- Port the branch migration as v18. That version number is already used on `main`.

## Consequences

The gate fails on the real database today. The newest automatic outcome is from 2026-08-30, and there are no adjudications. Only sessions started at or after the merge time of this change can count, so history cannot pass or fail the gate.

`ec decision supersede` updates only a `replaced` outcome with `system` provenance. A `replaced` outcome written before v23 is `manual`, so the first supersede after the upgrade adds a new `system` row next to it. Later supersedes of the same decision update that one row.

A new internal write path that forgets its provenance stores `manual`. That row cannot help a session qualify, so the error fails closed.

The README badge and the `pyproject.toml` classifier stay alpha until `ec maturity verify-stable` exits 0.

EC decision: `47995ee2`. This ADR replaces the unmerged branch ADR `0005-observability-provenance-and-adjudication.md` on `main`.
