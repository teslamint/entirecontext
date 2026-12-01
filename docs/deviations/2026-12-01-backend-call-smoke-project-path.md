# Deviation: pre-merge smoke resolves the project path before it replaces HOME

**Date:** 2026-12-01
**Author:** orchestrating session for the backend-call capture fix
**Authorized by:** maintainer, through the PR #306 review loop

## Original contract

The approved plan `docs/plans/2026-11-30-001-fix-skip-backend-session-capture-plan.md` has a `pre-merge-smoke` block. It sets `HOME` to a temporary directory, then runs `uv run --project ~/workspace/entirecontext/.worktrees/skip-backend-session-capture`.

## Observable behavior that deviates

After the `HOME` export, `~` resolves inside the temporary home, which has no checkout. The block as written cannot reach `ec init`. The smoke ran with the same absolute worktree path, saved in a variable before the export, so it does not depend on the directory it starts from.

## Why

CodeRabbit found this on PR #306. The plan is sealed: its `plan-check` evidence hashes the plan text, and that check asserts the pre-implementation state (`SCHEMA_VERSION = 21`). Editing the plan would need a new record that cannot pass. This addendum records the corrected command instead.

## Evidence

| Claim | Command | Observed |
|---|---|---|
| Corrected smoke, marked | `project="$HOME/workspace/entirecontext/.worktrees/skip-backend-session-capture"` before `export HOME=...`, then `--project "$project"`; started from `/tmp`; SessionStart with `EC_BACKEND_CALL=1` | `sessions` count 0 |
| Corrected smoke, control | same, without the marker | `sessions` count 1 |

## Scope

Only the smoke command's project path changes. The smoke's steps and expected counts do not change.
