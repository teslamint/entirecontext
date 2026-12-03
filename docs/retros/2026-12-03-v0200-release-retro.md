# Retro: v0.20.0 release

- Date: 2026-12-03
- Source: PRs #314–#320 (release PR #320, merge `5cd37fb`), tag `v0.20.0`
- Spec: none for the release
- Plan: none

## Release data

| Metric | Value |
|---|---|
| **Changed non-test lines** | 306 (229 added + 77 removed, 8 files; `git diff --shortstat v0.19.0 v0.20.0 -- . ':!tests' ':!uv.lock'`) |
| Test lines | 276 (243 added + 33 removed, 4 files) |
| Commits | 7 squash commits on `main`: 3 fix or test commits (#315, #317, #319), 2 roadmap docs (#316, #318), 1 retro (#314), 1 release (#320) |
| Review rounds | CodeRabbit: 11 requests over #315–#320; 2 formal reviews with a finding (#315, #317); the other requests ended with "No actionable comments". Codex reviewed the release diff: no findings |
| Fix rounds | #315 2 commits after the first, #317 4 commits after the first |
| Pull request findings (fixed / deferred) | 2 / 0 (#315 1, #317 1); 0 open review threads |
| CI failures | 0 required-check failures (lint, test, type-check) on every PR commit in #315–#320 |
| Duration | 1 day (`v0.19.0` tag 2026-12-02 → `v0.20.0` tag 2026-12-03) |
| Units planned / completed | 2 / 2 v0.20.0 roadmap rows (#315; #317 with #318) |

Release checks for #320: full suite 2,331 passed and 3 skipped; ruff, format and mypy clean; `uv lock --check`; `ec decision verify-docs` resolved 37 references to 21 decisions. All six release-workflow jobs passed, and PyPI shows 0.20.0.

Measurements at release: maturity 76 (v0.19.0: 76); `applied_context_rate` 4.0%, 8/200 (v0.19.0: 8/199); `lesson_reuse_rate` 22% (22%); experiment block 3 (ON) at 3/5 qualifying sessions, unchanged since 2026-09-17. One more session reached a selection, and none recorded an application.

## Success criteria: measured vs declared

No Spec covers the release as a whole, so this section has no rows.

## Carry-forward from previous retro

| Item | Status | Evidence |
|---|---|---|
| Contract test for schema-version mentions in the project manual | Done | PR #315 (`6944ff6`); `test_schema_version_in_manual` in `tests/test_contract_sync.py` (T1) |

- Reconciliation: registered 1, accounted for 1
- The archaeology yield row was added to v0.20.0 after that retro and closed by #317 and #318 (T1).

## Interview Transcript

- Independence level: heterogeneous
- Rounds used: 2 (max 5)

Facilitator: `codex exec -s read-only`, artifacts only (release data, GitHub review and CI counts, measurements, draft findings). Round outputs: round 1 sha256 `8c1727e8866d6de9…`, round 2 `133dcb1d7f801f55…`. The respondent was Claude Opus 5.5. Verdicts were given in Korean; they are translated here.

| ID | Round | Probe | Answer | Evidence | Verdict |
|---|---|---|---|---|---|
| T1 | 1 | Are both v0.20.0 rows closed, and does the test exist? | Yes: #315; #317 and #318. | `ROADMAP.md` v0.20.0; `tests/test_contract_sync.py` | accepted — both rows are `[x]` in the v0.20.0 ROADMAP section, and the manual schema test exists. |
| T2 | 1→2 | Did CodeRabbit find exactly 2 defects, each fixed by a later commit? | #315: a stale mention after a line break passed; fixed in `d20afde`. #317: a rounded score could admit a draft below the cutoff; fixed in `ac5f8a6` and `0ae165c`. | GitHub reviews on `406680e` and `76ae71e`; commit history | Round 1: rejected — the count cannot be checked from git alone; the commits do address both findings. Round 2: accepted — the API records support one formal review each on #315 and #317 and none elsewhere; open threads and required CI failures are 0. The ~0.34995 example is a possible case, not an observed one. |
| T3 | 1 | Did #317 replace its first approach twice? | Yes: min-max dedup → absolute title similarity → full penalty for reworded duplicates → proportional penalty. | #317 commit subjects | accepted — five commits, in that order. |
| T4 | 1→2 | Did a local `uv lock` downgrade `uv.lock`, and was it kept out of the release commit? | `revision = 5` became `revision = 3`; it was restored and only the version line committed. | `git diff uv.lock` in the release worktree; `d5f990e` | Round 1: rejected — the local run is not visible in git; the committed file has `revision = 5` and only the version line changed. Round 2: accepted. That the local uv is older than the one that last wrote the lock stays an inference. |
| T5 | 1 | Does #319 ship with a regression test? | Yes. | `test_decision_update_keeps_omitted_fields` | accepted |
| T6 | 1→2 | Measurements at release | Maturity 76, 8/200 = 4.0%, 22%, block 3 at 3/5. | `get_dashboard_stats`, `analyze_blocks.py` | Round 1: rejected — not verifiable from repo; the ROADMAP row lacked the 8/200 denominator. Round 2: accepted. 4% is not evidence that application behavior improved. |
| T7 | 1 | Does the `uv.lock` downgrade need a ROADMAP row? | No: the committed file is correct, and the step is a process note. | `AGENTS.md` carry-forward rule | accepted — no work is deferred, so recording the judgement and the prevention step is enough. |

Respondent note on T6: this retro's commit adds the 8/200 denominator to the v0.20.0 ROADMAP row. The released CHANGELOG section is not changed; its 4.0% is correct.

## Findings

### What worked well

- **What happened**: CodeRabbit found 2 defects that local tests passed. In #315, a stale schema mention after a Markdown line break passed, because the scan split lines first. In #317, a score rounded to four decimals could admit a draft below the cutoff. Each fix landed before merge.
  **Why**: the reviewer built inputs at the boundary (a wrapped line, a score within 0.0001 of the cutoff) that the author's tests did not.
  **How to apply**: for a text scan, test a match split across a line break. For a threshold, compare the unrounded value and test a value just below the cutoff.
  **Cites**: T2

### What to improve

- **What happened**: #317 went through four approaches in five commits before it was clean. The first scaled the dedup penalty by min-max over the FTS matches, which gave 1.0 to the closest match however weak it was.
  **Why**: the scoring change was designed before measuring the scores the old formula produced on the real corpus.
  **How to apply**: when changing a score formula, first print the old and new scores for a sample of real inputs, then pick the formula.
  **Cites**: T3

### Process observations

- **What happened**: during the release bump, `uv lock` with the local uv 0.11.29 rewrote `uv.lock` `revision = 5` to `revision = 3`. The diff was checked before commit, the line was restored, and only the version line was committed.
  **Why**: an older uv writes its own lock format revision. [INFERENCE: the lock was last written by a newer uv.]
  **How to apply**: in a release bump, read `git diff uv.lock` before staging; change only the `entirecontext` version line, or update uv first. Won't-fix as a ROADMAP row: the committed file is correct and no work is deferred.
  **Cites**: T4, T7

## Carry-forward items registered

None. The one process observation is closed as won't-fix above (T7).

## Lessons

- Boundary inputs found both defects this cycle: a match across a line break and a score just under a rounded cutoff.
- Read every generated-file diff in a release bump; a tool version difference can change format lines that tests do not check.

## Compounding

- compound invocation: not attempted — the lessons are short and the `uv.lock` step is now in agent memory
