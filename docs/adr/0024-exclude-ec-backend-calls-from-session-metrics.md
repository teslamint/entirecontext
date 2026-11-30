# 24. Exclude EC Backend Calls from Session Metrics

Date: 2026-11-30

## Status

Accepted

## Context

`CLIBackend` runs the Claude CLI or the Codex CLI for assessments, decision extraction, and intent summaries. These CLIs run the repository hooks, so EC recorded each call as a one-turn session. On a database snapshot from 2026-11-30, 1,889 of 2,711 sessions were such calls. They were 1,755 of the 1,936 sessions in the `applied_context_rate` denominator, and none applied context. EC decisions `a3dcb0e8` and `683591c1` keep the formula and treat the rate as a usage problem. Those decisions assumed that every row in the denominator was a work session.

The governing specification is `docs/specs/2026-11-30-skip-backend-session-capture-design.md`.

## Decision

`CLIBackend` sets `EC_BACKEND_CALL=1` in the child process environment only. The hook dispatcher exits with code 0 when this variable is set. Codex notify ingestion forwards to the upstream notify command first, then skips. Schema v22 adds `sessions.backend_call` and marks rows recorded before this change. A row is marked when its only turn starts with one of six EC backend prompts and contains the `CLIBackend` separator. Every session-derived dashboard count excludes marked sessions. No row is deleted. The `applied_context_rate` formula does not change.

Rejected options:

- `claude --bare` skips hooks, but it never reads OAuth credentials, and it does not cover Codex.
- A `metadata` JSON key needs no DDL. It makes each dashboard query parse JSON, and one row of invalid JSON makes the query raise.
- Deleting the marked sessions would cascade to 1,848 assessments, 542 of which have feedback.

## Consequences

On the 2026-11-30 snapshot, the `applied_context_rate` denominator falls from 1,936 to 181, and the numerator stays 8 (0.4% to 4.4%). `sessions.total` falls from 2,711 to 822. The maturity score rises from 71 to 76, only because the average turns per session passes 2. The Maturity 75 gate still requires `applied_context_rate ≥ 10%`. The denominator change does not close that gate.

Checkpoint and assessment totals still include rows from backend calls. Session lists, search, and the current-session lookup still show marked rows. A historical one-turn session started by a user with an exact EC backend prompt and separator is also marked. The data cannot tell it apart from a backend call.

EC decision: `88dea1b4`. It refines `a3dcb0e8` and `683591c1`; both carry a `refined` outcome.
