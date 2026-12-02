# Retro: v0.19.0 release

- Date: 2026-12-02
- Source: PRs #305–#313 (release PR #313, merge `c4b07bb`), tag `v0.19.0`, release workflow run 46823549198
- Spec: none for the release. #306 had its own Spec and retro (`docs/retros/2026-12-01-skip-backend-session-capture-retro.md`).
- Plan: none

## Release data

| Metric | Value |
|---|---|
| **Changed non-test lines** | 1,519 (1,455 added + 64 removed, 37 files; `git diff --shortstat v0.18.0 v0.19.0 -- . ':!tests' ':!uv.lock'`) |
| Commits | 9 squash commits on `main`: 7 fix, test, feature, and release commits; 2 retro docs; no dependency bumps |
| Review rounds (unit / final / standalone) | not recorded per unit; CodeRabbit reviewed #311 (2 requests), #312 (3), and #313 (2); Codex reviewed the release branch |
| Fix rounds | 4 (#311 1, #312 2, #313 1) |
| Internal findings (fixed / deferred) | 1 / 0 (Codex release review: manual §6.1 said schema 21) |
| Pull request comments (fixed / deferred) | 4 / 0 CodeRabbit findings (#311 1, #312 2, #313 1); one #312 thread resolved without reply |
| Count completeness | partial — lower bound since 2026-11-30 (the `v0.18.0` tag; no run ledger existed) |
| CI failures | 0 on every pushed head of #306–#313 (`gh run list --branch <head>`, conclusion `failure`) |
| Duration (first spec commit → merge) | 2 days (`v0.18.0` tag 2026-11-30 → `v0.19.0` tag 2026-12-02) |
| Units planned / completed | 6 / 6 v0.19.0 roadmap rows (#306, #308–#312) |

Release checks for #313: full suite 2,321 passed and 3 skipped; ruff, format, and mypy clean; `uv lock --check`; `tests/test_contract_sync.py` 4 passed; `ec decision verify-docs` clean; the wheel imports as 0.19.0 in a fresh venv. All six release-workflow jobs passed, and PyPI shows 0.19.0 (wheel and sdist).

Measurements at release: maturity 76 (v0.18.0: 71); `applied_context_rate` 4.0%, 8/199 (v0.18.0: 0.4%, 8/2,094); `lesson_reuse_rate` 22% (21%); experiment block 3 (ON) at 3/5 qualifying sessions, unchanged. The rate moved because #306 removed EC's own backend calls from the denominator. The numerator did not move.

## Success criteria: measured vs declared

No Spec covers the release as a whole, so this section has no rows. #306's criteria were measured in its own retro.

## Carry-forward from previous retro

| Item | Status | Evidence |
|---|---|---|
| Plans with `plan-check` evidence cannot reach `status: done` | Done | PR #311 (`d1840b9`). Fresh: `validate_plan.py validate` on the backend-call capture Plan reports `plan contract valid`, with `status: done` and `completed_by: 11932f4…` (T1) |
| `ec doctor` does not check the Codex `env_vars` entry for the backend-call marker | Done | PR #312 (`9908c94`). Fresh: a temporary HOME with an `entirecontext` entry and no `env_vars` makes `ec doctor` print the `EC_BACKEND_CALL` warning (T2) |

- Reconciliation: registered 2, accounted for 2
- Previous doc shape: conformant. It has an Interview Transcript with level `heterogeneous` and 2 rounds, and each of its 6 findings has a What happened field and a Cites line.

The four carry-forwards of the v0.18.0 release retro were also closed in this cycle (#306, #308, #309, #310). Fresh: `COLUMNS=40` on the two CLI test files gives 175 passed, and the governed-Plan tests give 8 passed.

## Interview Transcript

- Independence level: heterogeneous
- Rounds used: 2 (max 5)

Facilitator: `codex exec -s read-only`, artifacts only (release data, measurements, carry-forward checks, draft findings). Round outputs: round 1 sha256 `17095e0523b34cba…`, round 2 `8379e808c25560e7…`. The respondent was Claude Opus 5.5.

| ID | Round | Phase | Probe | Answer | Evidence | Verdict (verbatim) |
|---|---|---|---|---|---|---|
| T1 | 1 | 4 | Can the completed Plan pass its recorded contract check with `status: done`? | Yes. The lifecycle fields are left out of the Plan hash. | Fresh `validate` run | accepted — The Plan has `status: done`, and a fresh `validate_plan.py validate` run reports “plan contract valid.” |
| T2 | 1 | 4 | Does `ec doctor` warn when the Codex MCP entry lacks `env_vars`? | Yes, for every `--agent` value. | Temporary-HOME run | accepted — The packet reports a fresh check with a temporary HOME that produced the `EC_BACKEND_CALL` warning. I did not repeat that check. |
| T3 | 1 | 5 | When did the manual’s “Schema v14” row become stale, and does a test check manual schema mentions? | Added in `5ae9748` (2026-06-22); schema v15 landed in `2e3daa0` (2026-07-06). Only `test_schema_version_in_changelog` checks a schema mention, and only in the CHANGELOG. | `git log -S'Schema v14'`; `tests/test_contract_sync.py:172` | accepted — A scoped `git log -S'Schema v14'` confirms its introduction on 2026-06-22 and removal in the v0.19.0 release commit. Schema v15 landed on 2026-07-06. The test search found a schema-to-CHANGELOG check, but no check of manual schema mentions. The proposed carry-forward is the right targeted fix. **Done when:** a contract test checks every *current-schema* mention in the manual against `SCHEMA_VERSION`, fails if any such mention is stale, and passes with the current manual. Historical migration references must remain valid. |
| T4 | 1 | 5 | Which four review findings had reproduced failures before their fixes? | #311 blank frontmatter line; #312 non-UTF-8 config and duplicate-key hint; #313 Schema v14. The packet said each fix came with a test that failed first; that is true for 3 of 4 (see the note below). | `c1ce688`, `7e4bc18`, `10ed201`, `bd00e0e` | accepted — The packet identifies one finding in #311, two in #312, and one in #313, and reports a failing-first test for each. The stronger claim that local suites could never catch them is not established. |
| T5 | 1→2 | 5 | What timestamps show review requests, rate-limit waits, and the claimed empty wait job, and how much cycle time did each consume? | After each fix push, the next request waited 48–61 min for the hourly limit; each review took about 3 min. #312 was open 2 h 08 min, about 112 min of it waiting. | PR comment and commit timestamps on #311–#313 | Round 1: `rejected: unevidenced — The packet gives approximate intervals but no request or job timestamps. It does not establish that the hourly limit dominated cycle time.` Round 2: `accepted — The supplied timestamps support the revised claim that review waits delayed #312 and #313. The empty wait job remains unverified.` |
| T6 | 1→2 | 5 | Do the original #312 tests omit malformed UTF-8 and an existing `env_vars` key, and do the new tests reproduce both failures? | Non-UTF-8 bytes were not covered. The existing-key row was covered, but its assertion expected the defective hint, so it passed. | `git show 6797f51:tests/test_project_cmds.py` lines 1213–1247 | Round 1: `accepted — The packet identifies both concrete failure cases and reports failing-first fixes. The claim about omissions in the author’s test table still needs that table as evidence.` Round 2: `accepted — The original tests missed invalid UTF-8 and asserted the defective hint for an existing `env_vars` key.` |
| T7 | 2 | 4 | Is the F1 carry-forward registered? | Registered as a ROADMAP v0.20.0 row in this retro's commit. | `ROADMAP.md` v0.20.0 | `rejected: The respondent proposed a ROADMAP entry, but the current ROADMAP has no such entry.` |
| T8 | 2 | 4 | Is a won't-fix right for the review wait? | The hourly limit is an external constraint. The mitigations are batching fixes before a request and sizing wait jobs past the request time. | T5 timestamps | `accepted — The external review limit and the stated mitigation support leaving it off the ROADMAP.` |

Respondent note on T7: the facilitator checked `main` before this commit. The row is added in the same commit as this document, as the Phase 6 rule requires, so the rejection describes the pre-commit state.

Respondent correction on T4: the packet given to the facilitator was wrong about #313. `bd00e0e` changed one line of the manual and added no test, so only 3 of the 4 fixes (`c1ce688`, `7e4bc18`, `10ed201`) came with a test that failed first. The T4 verdict above is kept verbatim; it accepted the packet's claim. The missing #313 test is the carry-forward registered below.

## Findings

### What worked well

- **What happened**: CodeRabbit found 4 defects that the local suite and the author's review passed: a blank frontmatter line that the Plan hash ignored (#311), a non-UTF-8 Codex config that crashed the default `ec doctor` (#312), a hint that led to a duplicate TOML key (#312), and a five-month-old "Schema v14" in the manual (#313). The 3 code fixes each came with a test that failed first. The #313 fix was a one-line document edit with no test.
  **Why**: the reviewer read inputs the author's tests did not enumerate, and docs that the release grep did not match.
  **How to apply**: keep one external review per pushed fix, and keep a failing-first test for each finding, including documentation facts that a test can check.
  **Cites**: T4

### What to improve

- **What happened**: The manual's data-model row said "Schema v14" from 2026-07-06 until this release, across schema v15 to v22. The release bump, the respondent's grep, and the Codex release review all missed it. Only CodeRabbit found it.
  **Why**: no test checks the manual's schema mentions. `test_schema_version_in_changelog` checks only the CHANGELOG, and each release edits the manual by hand with targeted string bumps. The grep `schema v[0-9]` was case-sensitive.
  **How to apply**: test that every current-schema mention in the manual equals `SCHEMA_VERSION`. Registered below.
  **Cites**: T3

- **What happened**: The first #312 tests covered 5 valid configs and one TOML syntax error, but no bytes that are not valid UTF-8. The existing-key row asserted the defective hint, so the test passed while the output was wrong.
  **Why**: widening a read to every `--agent` value widened its inputs to every file a user can have, and `tomllib` raises `UnicodeDecodeError` for bad bytes, not `TOMLDecodeError`. The assertion copied the implementation's message instead of the behavior the user needed.
  **How to apply**: when a change reads a user-owned file on a new path, test invalid encoding as well as invalid syntax. For a hint, assert that following it produces a valid result.
  **Cites**: T6

### Process observations

- **What happened**: After each fix push, the next CodeRabbit request waited 48–61 minutes for the hourly limit, and each review took about 3 minutes. #312 was open 2 h 08 min, about 112 minutes of it waiting.
  **Why**: this repository has fewer than 10 stars, so CodeRabbit reviews only on request, at most about once an hour.
  **How to apply**: batch fixes before a request, and schedule each wait job to run past the request time plus the review time. Won't-fix as a ROADMAP row: the limit is external.
  **Cites**: T5, T8

## Carry-forward items registered

| Item | Type | Priority | Tracked at |
|---|---|---|---|
| Contract test for schema-version mentions in the project manual | process | P3 | ROADMAP v0.20.0 |

## Lessons

- A version string with no test drifts: the manual's schema row was wrong for eight schema versions, and three human-style checks missed it.
- A test that asserts the implementation's own message can pin a bug: #312's existing-key row passed while it told users to write invalid TOML.

## Compounding

- compound invocation: not attempted — the actionable lesson is registered as a ROADMAP row with a done-when condition; the review-wait mitigation is already in agent memory
