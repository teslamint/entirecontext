# Deviation: stable-gate behavior changed by review after plan approval

**Date:** 2026-12-03
**Author:** orchestrating session for the stable-gate verifier
**Authorized by:** maintainer, through the release-loop review phase and the PR #323 review loop

## Original contract

The approved spec `docs/specs/2026-12-03-stable-gate-verifier-design.md` and plan `docs/plans/2026-12-03-001-feat-stable-gate-verifier-plan.md` describe `ec maturity verify-stable`, blinded sampling, and fixed provenance. The plan is sealed (`body_seal`), so this addendum records the changes instead of editing it.

## Observable behavior that deviates

1. `ec decision supersede` updates only a `replaced` outcome with `system` provenance. The plan said the `system` value applies to the insert only. A `replaced` row written before v23 is `manual`, so the first supersede after the upgrade adds a second `replaced` row; later supersedes update the `system` row.
2. A verdict sample is shuffled after the draw. Before, items came in verdict-class order, so position revealed the verdict.
3. A qualifying chain also requires the application and the outcome to concern the decision that the selection surfaced.
4. `verify-stable` reads every count in one read transaction.
5. `verify-stable` exits 2 when `--evidence-out` already exists, and it writes the evidence with exclusive creation. Before, an existing path, including the database file, was overwritten.
6. `verify-stable` exits 2 when `--repo` has no EntireContext database. Before, it created an empty database there and reported a failed gate.

## Why

Items 1-3 come from the Codex review of the branch. Item 4 comes from the CodeRabbit review of PR #323. Items 5 and 6 come from a later aggregated review. Each one had a reproducing test before the fix. Item 1 favors the fail-closed reading of ADR 0026: note text cannot prove that a row is automatic, so the system path does not take over a `manual` row.

## Finding outside this change

The spec says the newest automatic SessionEnd outcome is from 2026-08-30. The cause is now known. `core/auto_apply.py` `_collect_session_modified_files` keeps a turn only when `tools_used` contains `Edit`, `Write`, `NotebookEdit`, or `MultiEdit`. Since 2026-08-22, the harnesses in use record edits as `apply_patch`, `write`, or `edit`, or record no edit tool at all.

| Claim | Command | Observed |
|---|---|---|
| No recent session records an exact-name edit tool | read-only SQL over the main checkout database: ended, non-backend sessions started on or after 2026-08-22, with any turn whose `tools_used` holds one of the four names | 0 of 135 |
| Last exact-name `Edit` or `Write` | read-only SQL: `MAX(started_at)` of such turns | 2026-08-21 |

So SessionEnd inference cannot create the `session_end` chain that the five-session threshold needs, and that threshold cannot pass until the tool-name matching changes. This PR does not change it. ROADMAP v1.0 records it as a prerequisite row.

## Scope

The thresholds, the provenance values, the adjudication rules, and the evidence schema do not change.
