# Deviation: SC5 negative-control rate is 0.5, not 0.25

**Date:** 2026-11-30
**Author:** orchestrating session for the backend-call capture fix
**Authorized by:** pending the maintainer's plan approval; recorded here because the spec is approved

## Original contract

The approved spec `docs/specs/2026-11-30-skip-backend-session-capture-design.md` (commit `e2b412f`) has two values for the same control. Its Testing section, `test_dashboard_excludes_backend_call_sessions`, says the unmarked control gives `applied_context_rate` = 0.5. Success Criterion 5 says the unmarked variant must report `applied_context_rate` = 0.25.

## Observable behavior that deviates

The plan and the test use 0.5, as the Testing section says. SC5 is read as 0.5.

## Why

The Testing fixture was revised during spec review: one marked session gained a `lesson` application, so two of the four sessions with a selection have an application. With all four unmarked, `applied_context_rate` = `sessions_with_application / sessions_with_selection` = 2 / 4 = 0.5 (`core/dashboard.py`). SC5 kept the value 0.25 from the earlier fixture, where only the real session had an application (1 / 4). The fixture, not the formula, changed.

## Evidence

| Claim | Command | Observed |
|---|---|---|
| The spec has both values | `rg -n "applied_context_rate. = 0\.(5|25)" docs/specs/2026-11-30-skip-backend-session-capture-design.md` | Testing line: `= 0.5`; SC5 line: `= 0.25` |
| The formula | `rg -n "applied_context_rate = sessions_with_application" src/entirecontext/core/dashboard.py` | `sessions_with_application / sessions_with_selection` |
| Independent plan review found it | plan review round 1 (Codex, read-only) | `[P2] Plan U4 — unmarked control does not match approved Success Criterion 5` |

## Scope

Only the SC5 negative-control value changes. The fixture, every other expected value, and the marked-case values do not change. SC5's purpose still holds: in the marked case, an implementation that filters only the denominator query counts both applications, so it reports `sessions_with_application` = 2 and `applied_context_rate` = 2.0 instead of 1 and 1.0, and fails.
