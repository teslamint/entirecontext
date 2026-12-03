# Retro: stable-gate verifier (PR #323)

- Date: 2026-12-03
- Source: PR #323 (merge `a15a1a1`, 2026-12-03T23:08:09Z)
- Spec: docs/specs/2026-12-03-stable-gate-verifier-design.md
- Plan: docs/plans/2026-12-03-001-feat-stable-gate-verifier-plan.md

## Release data

| Metric | Value |
|---|---|
| **Changed non-test lines** | 1,340 (1,315 added + 25 removed, 26 files; `git diff --shortstat f2f81a8 a15a1a1 -- . ':!tests' ':!uv.lock'`) |
| Commits | 13 on the branch (`f2f81a8..004289b`), squashed into 1 on `main` |
| Review rounds (unit / final / standalone) | 2 (0 / 0 / 2) |
| Fix rounds | 1 |
| Internal findings (fixed / deferred) | 4 / 0 |
| Pull request comments (fixed / deferred) | 3 / 0 (CodeRabbit on `d3d151b`; 0 review threads) |
| Count completeness | exact |
| CI failures | 0 (`gh run list --branch feat/stable-gate-verifier`, conclusion `failure`) |
| Duration (first spec commit → merge) | 0 days (`7d01382` 2026-12-03T11:50:15Z → merge 23:08:09Z) |
| Units planned / completed | 4 / 4 |

Test lines: 844 (820 added + 24 removed, 7 files). Findings that a later aggregated model review raised (3, all fixed in `6f2af5d`) are counted in neither row above; see T2.

## Success criteria: measured vs declared

All commands ran on `main` at `a15a1a1` during this retro.

| # | Declared criterion | Measurement (command / rubric) | Measured result | Verdict |
|---|---|---|---|---|
| 1 | Migration adds both provenance columns and the adjudication table; existing rows read `manual` | `uv run pytest -q tests/test_migration_v023.py` | verified: 4 passed | Met |
| 2 | Each internal write path stores its fixed provenance; public paths store `manual` | `uv run pytest -q tests/test_e2e_stable_gate.py -k provenance` | verified: 3 passed | Met |
| 3 | Verifier counts a session only with all five stages and `session_end` rows, and leaves the database unchanged | `uv run pytest -q tests/test_e2e_stable_gate.py -k verifier` | verified: 7 passed | Met |
| 4 | Adjudication writes are blind, unique, identified, rubric-versioned, independent | `uv run pytest -q tests/test_e2e_stable_gate.py -k "sample or adjudication"` | verified: 3 passed | Met |
| 5 | On the real database the verifier fails honestly and lists every unmet threshold | `uv run --project .worktrees/stable-gate-verifier ec maturity verify-stable --since 2026-12-03T23:08:09Z --evidence-out /tmp/stable-gate-retro.json`, run in the main checkout | verified: exit 1; failures: applied-context 0.040 < 0.100, adjudications 0 < 30, qualifying sessions 0 < 5; maturity 76 and lesson reuse 0.22 pass. This run migrated the main checkout's live database from schema 22 to 23 (`schema_version` row 23 at 2026-12-03 23:15:55); `context_applications`/`decision_outcomes` row counts were 109/145 before and after, and 0 rows have non-`manual` provenance | Met |
| 6 | ROADMAP v1.0 row names the gate and the command; badge and classifier stay alpha | `rg -n 'verify-stable' ROADMAP.md`; `rg -n 'Development Status :: 3 - Alpha' pyproject.toml` | verified: 1 match; classifier line 12 | Met |
| 7 | Full suite, lint, format, and type checks pass | `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/entirecontext/` | verified: 2351 passed, 3 skipped; ruff clean; 316 files formatted; mypy no issues in 140 files | Met |

The success criteria measure the deliverable, not the stable status itself. The gate fails, as SC5 expects; T3 records why one threshold cannot pass yet.

Changes this retro made to the local environment:

- **Live database migrated.** The SC5 run opened `~/workspace/entirecontext/.entirecontext/db/local.db` at schema 22 and migrated it to 23, as every `ec` command does on an older database. The migration adds columns and tables and deletes nothing. It was not a planned step. The first SC5 attempt ran on a backup copy instead, but exited 2: the copy sat in a new temporary repository, and the project row stores the original repository path, so the new `--repo` guard found no project for the copy's path.
- **Global `ec` reinstalled.** The installed `ec` was 0.20.0 (schema 22). It still opens a schema 23 database: `check_and_migrate` acts only when the database version is lower than the code's, and 0.20.0's inserts do not name the new `provenance` column, so they get the `manual` default. Every SessionEnd row it wrote would therefore be `manual`, and no session could count toward the gate. It was reinstalled from `main` at `a15a1a1` with `uv tool install --force '.[mcp,semantic]'`. The installed package now has `SCHEMA_VERSION = 23` and the `maturity verify-stable` command.

## Carry-forward from previous retro

| Item | Status | Evidence |
|---|---|---|

- Reconciliation: registered 0, accounted for 0
- Previous doc shape: violations recorded as findings

The previous retro (`docs/retros/2026-12-03-v0200-release-retro.md`) has a `Carry-forward items registered` section with no data rows. Its transcript table has no Phase column (T6).

## Interview Transcript

- Independence level: heterogeneous
- Rounds used: 2 (max 5)

Facilitator: `codex exec -s read-only`, given artifacts only (spec, plan, ADR, deviation, ROADMAP, branch range, release data, fresh measurements).

| ID | Round | Phase | Probe | Answer | Evidence | Verdict (verbatim) |
|---|---|---|---|---|---|---|
| T1 | 1 | 5 | Did review after plan approval change observable behavior, and was each change recorded? | Six changes, all in the deviation addendum; the sealed plan body was not edited. | `docs/deviations/2026-12-03-stable-gate-review-fixes.md`; plan `body_seal` | accepted - P1: 승인 뒤 바뀐 동작 6개가 deviation 문서에 기록돼 있고, 봉인된 계획 본문을 수정했다는 증거는 없습니다. |
| T2 | 1 | 5 | Which review channel found which defect? | Codex round 1: 4 (sample order reveals verdict, chain decision mismatch, supersede reuses manual row, missing parity test). CodeRabbit: 3 (torn reads, spec schema 22, read-only claim). Aggregated model review: evidence-out overwrite of `local.db`, `--repo` creates an empty DB, parity test ignores CHECK. | `d3d151b`, `6f2af5d` | accepted - P2: `d3d151b`의 수정 4개와 `6f2af5d`의 수정 3개 및 후속 수정이 답변의 검토 경로와 일치합니다. |
| T3 | 1 | 5 | Was the spec's assumption "newest automatic outcome 2026-08-30" explained before approval? | No. The cause was found during PR review: SessionEnd counts only four exact edit-tool names, 0 of 135 sessions recorded one, and recent sessions record no edit tool. | deviation addendum; ROADMAP v1.0 | accepted - P3: 명세에는 날짜만 있고 원인은 없습니다. deviation 문서와 ROADMAP v1.0이 135개 세션의 도구 기록 문제를 설명합니다. |
| T4 | 1→2 | 5 | Did a mutation check give a false "survived" result? | Yes. With the first `sd -F` patterns, `git diff --numstat` on the target was empty, so the run tested unmutated code. With exact patterns, the file changed and a test failed (verifier: 1 failed; parity: 1 failed). | re-run on `a15a1a1`, output captured verbatim for round 2 | Round 1: rejected: 변이 명령과 실행 결과를 확인할 기록이 없어, 패턴이 아무것도 바꾸지 않았거나 재실행에서 테스트가 실패했다는 주장을 검증할 수 없습니다 - P4. Round 2: accepted - P4: 첫 패턴은 파일을 바꾸지 않아 원래 코드를 시험했습니다. 정확한 패턴으로 바꾸자 두 테스트가 각각 실패했으므로 첫 “survived” 판정은 잘못됐습니다. |
| T5 | 1→2 | 4 | Is the missing-edit-events problem registered as a carry-forward item? | Yes: this retro's registration table has the row (edge-case, P1), tracked at the existing ROADMAP v1.0 row. | this document, `Carry-forward items registered`; `ROADMAP.md` v1.0 | Round 1: rejected: ROADMAP에 해당 항목은 있지만 `edge-case`, `P1` 분류는 기록돼 있지 않고, 이 읽기 전용 회고에서 등록한 결과도 없습니다 - P5. Round 2: accepted - P5: 회고의 이월 항목 표에 유형·우선순위·추적 위치가 적혀 있고, 가리킨 ROADMAP v1.0 항목도 존재합니다. |
| T6 | 1 | 4 | Does the previous retro's transcript table follow the template shape? | No Phase column; findings cite, and the independence level is valid. | `docs/retros/2026-12-03-v0200-release-retro.md` lines 46-54 | accepted - P6: 이전 회고의 표에는 `Phase` 열이 없습니다. 독립성 수준은 적혀 있고 각 finding에 `Cites` 줄이 있습니다. |

## Findings

### What worked well
- **What happened**: Three independent review channels found three disjoint sets of defects. Codex found 4 (one P1 that broke blinding), CodeRabbit found 3, and a later model review found 3 more, including a data-loss path where `--evidence-out` could overwrite `local.db`.
  **Why**: Each channel read different material: Codex read the diff with invariant-attack prompts, CodeRabbit read the PR, and the aggregated review read the session's commands.
  **How to apply**: For a change that adds a write path or a gate, run at least two heterogeneous reviewers and give one of them an explicit "cheapest artifact that passes every check but breaks the guarantee" prompt.
  **Cites**: T2

### What to improve
- **What happened**: The spec recorded that no automatic outcome had been written since 2026-08-30 but did not ask why. During PR review, the cause turned out to make one gate threshold unreachable with the current capture path.
  **Why**: The assumption table recorded the observation as context for "the gate fails today", so nobody treated it as a defect to explain.
  **How to apply**: When a spec's live assumption shows that a metric has been flat for months, trace the cause before approval; a flat metric that the feature depends on is a blocker, not a footnote.
  **Cites**: T3
- **What happened**: Two mutation checks first used `sd -F` patterns that matched nothing, so the "mutated" code was unchanged and one looked like a surviving mutation.
  **Why**: `sd` exits 0 when nothing matches, and the run did not check that the target file changed.
  **How to apply**: Check `git diff --numstat -- <file>` after each mutation and treat an empty result as an invalid run.
  **Cites**: T4

### Process observations
- **What happened**: Review after plan approval changed six observable behaviors. The plan is sealed, so a deviation addendum recorded them instead of an edit.
  **Why**: Review found defects that the plan's tests did not cover, and fixing them changed behavior the plan described.
  **How to apply**: Write the deviation addendum in the same commit as the first post-approval behavior fix, not at the end of the PR.
  **Cites**: T1
- **What happened**: The retro's SC5 measurement migrated the live database to schema 23. The hooks still ran the installed 0.20.0, which writes `manual` provenance, so the global `ec` was reinstalled from `main`. The plan's backup-copy procedure could not run, because a copy in a different repository path has no matching project row.
  **Why**: The verifier's own `--repo` guard (added in review) matches projects by repository path, and the measurement then fell back to the live checkout.
  **How to apply**: Measure an unmerged schema change on a backup copy placed at a path the project row accepts, or state in the plan that the merge migrates the live database and reinstall `ec` in the same step.
  **Cites**: Phase 3 SC5
- **What happened**: The previous retro's transcript table has no Phase column.
  **Why**: It was written from an older table shape.
  **How to apply**: Copy the transcript header from `schemas/retro-template.md` when starting each retro.
  **Cites**: T6

## Carry-forward items registered

| Item | Type | Priority | Tracked at |
|---|---|---|---|
| SessionEnd inference sees real edits | edge-case | P1 | ROADMAP.md v1.0 row "SessionEnd inference sees real edits" |

## Lessons

- A metric that has not moved for three months is evidence about the pipeline, not about usage: the stable gate's session threshold was unreachable because no edit event reached the database.
- `sd -F` with a pattern that matches nothing exits 0, so a mutation test must prove the mutation happened before it counts a survivor.

## Compounding

- compound invocation: not attempted — no reusable lesson this cycle beyond the `sd` mutation check, which is stored in agent memory instead of `docs/solutions/`
