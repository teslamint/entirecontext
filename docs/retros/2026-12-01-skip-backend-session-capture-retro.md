# Retro: Stop capturing EC's own LLM backend sessions

- Date: 2026-12-01
- Source: PR #306 (squash merge `11932f4`)
- Spec: `docs/specs/2026-11-30-skip-backend-session-capture-design.md`
- Plan: `docs/plans/2026-11-30-001-fix-skip-backend-session-capture-plan.md`

## Release data

| Metric | Value |
|---|---|
| **Changed non-test lines** | 1,122 (1,083 added + 39 removed, 25 files; `git diff --shortstat 1ffe4aa 6f2cf86 -- . ':!tests' ':!uv.lock'`) |
| Commits | 19 on the branch, squashed to 1 |
| Review rounds (unit / final / standalone) | not rendered: the ledger `review_counts` stayed at 0 and `current_commit_range.head` is `7e8b912`, not the merged head `6f2cf86` (finding 4). Log record: Codex 5 spec, 2 plan, and 6 code rounds; CodeRabbit 2 reviews |
| Fix rounds | not rendered (same cause) |
| Internal findings (fixed / deferred) | not rendered (same cause) |
| Pull request comments (fixed / deferred) | 5 / 0 CodeRabbit findings (4 on `c4b7b95`, 1 on `236d62a`); SonarCloud 9: 5 fixed, 4 style findings on the census SQL kept |
| Count completeness | not rendered: `stale-commit-range` (ledger head `7e8b912`, merged head `6f2cf86`) |
| CI failures | 0 (required checks passed on `c4b7b95`, `236d62a`, `6f2cf86`) |
| Duration (first spec commit → merge) | 0.6 days (2026-11-30T13:15Z → 2026-12-01T03:38Z) |
| Units planned / completed | 6 / 6 (U1–U6) |

## Success criteria: measured vs declared

Measured on 2026-12-01 in the worktree at `6f2cf86`, whose tree equals `main` `11932f4`.

| # | Declared criterion | Measurement (command / rubric) | Measured result | Verdict |
|---|---|---|---|---|
| 1 | New backend calls create no rows | `uv run pytest -q tests/test_e2e_backend_call_capture.py` | verified: 16 passed | Met |
| 2 | The child process gets the marker | `uv run pytest -q -k test_cli_backend_marks_child_environment` | verified: 1 passed | Met — for the hook path. The marker did not reach MCP servers that Codex starts until `env_vars` was set (T4) |
| 3 | The migration marks exactly the backend-call rows | `uv run pytest -q -k test_migration_v022_marks_only_single_turn_backend_sessions` | verified: 1 passed | Met |
| 4 | Denominator falls from 1,931 to at most 181 on a copy of the 2026-11-30 database | migrate + `get_dashboard_stats` on a copy of the pinned snapshot (sha256 `6aa74760fc9017e8…`), opened with the EC connection factory; baseline from a detached `1ffe4aa` worktree | verified: after 181 selection sessions, 8 applications, 1,889 of 2,711 sessions marked; baseline 1,936 and 8 | Met — 181 ≤ 181. The declared start value 1,931 is from the 12:09 census; the pinned 13:42 snapshot starts at 1,936 (T6) |
| 5 | The dashboard excludes marked sessions | `uv run pytest -q -k test_dashboard_excludes_backend_call_sessions` | verified: 2 passed | Met |
| 6 | The repository gate passes | `UV_NO_BUILD_ISOLATION=1 uv run pytest -q --basetemp=/tmp/ecbc`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src/entirecontext/` | verified: 2,301 passed, 3 skipped; ruff clean; 309 files formatted; mypy clean (135 files) | Met |

## Carry-forward from previous retro

| Item | Status | Evidence |
|---|---|---|
| Stop capturing EC's own LLM backend sessions | Done | PR #306, `11932f4`; ROADMAP v0.19.0 row checked; SC4 above (T1) |
| Run `validate_plan.py validate` automatically, and fix the Plan it rejects | Not started | ROADMAP v0.19.0 row still open; no CI change on `main` (T2) |
| Pin console width for CLI tests | Not started | ROADMAP v0.19.0 row still open; `tests/conftest.py` unchanged (T2) |
| `validate_plan.py` rejects `file.py::test` identifiers | Not started | ROADMAP v0.19.0 row still open; `_plan_test_exists` unchanged (T2) |

- Reconciliation: registered 4, accounted for 4
- Previous doc shape: conformant

## Interview Transcript

- Independence level: heterogeneous
- Rounds used: 2 (max 5)

Facilitator: `codex exec -s read-only`, artifacts only. Round outputs: round 1 sha256 `53b865253483ca1a…`, round 2 `a976f7dc3a7f00ff…`.

| ID | Round | Phase | Probe | Answer | Evidence | Verdict (verbatim) |
|---|---|---|---|---|---|---|
| T1 | 1 | 4 | Which commit proves carry-forward 1 Done? | PR #306 merge `11932f4`; ROADMAP row checked; SC4 1,936 → 181 | `11932f4`, ROADMAP.md v0.19.0 | accepted |
| T2 | 1 | 4 | Carry-forwards 2–4: status? | Not started; no commit touches the CI workflow, `tests/conftest.py` width, or `_plan_test_exists`; out of the plan's scope | ROADMAP.md v0.19.0 open rows | accepted |
| T3 | 1 | 5 | What took longer than planned? | Code review. Codex r1–r4 each found one more write path that attached a backend child's row to a user session (`58ef2cd`, `7dc33d9`, `13e860a`, `7e8b912`), because each prompt asked for a defect. r5 asked for an exhaustive write-path table (23 rows) and found the whole explicit-ID class at once; the user chose to close it (`c4b7b95`) | ledger Log 16:05–16:42Z | accepted |
| T4 | 1→2 | 5 | What almost went wrong? | The spec's MCP claim held for Claude only. A fake MCP server saw `marker=absent` under `codex exec`, `present` under `claude -p` and with `env_vars`. Fixed by docs and `~/.codex/config.toml` `env_vars` (`5f4378b`), checked on the real entry. The suite replaces the CLI with a fake script, so it never runs a real Codex MCP child | ledger 01:19:26Z; `tests/test_e2e_backend_call_capture.py` | accepted (round 1: rejected: 실제 Codex 진입점에서 표식이 빠진 사실과 수정은 기록에 있습니다. 다만 허용된 자료만으로는 저장소의 어떤 테스트도 이를 잡을 수 없었다는 단정을 확인할 수 없습니다.) |
| T5 | 1 | 5 | What almost went wrong, process? | The smoke ran `export HOME=$(mktemp -d)` in the persistent agent shell; later commands wrote 12 KB under a deleted temp HOME before it was restored. The sealed plan's smoke used `~` after the HOME change and could not run as written | `docs/deviations/2026-12-01-backend-call-smoke-project-path.md`, `6f2cf86` | accepted |
| T6 | 1 | 3→5 | Why does SC4 say 1,931 when the baseline is 1,936? | The spec number came from the 12:09 census; the pinned 13:42 snapshot had 5 more sessions. The ≤ 181 target governs and is met exactly | ledger 13:55:44Z, `evidence/U5/sc4.txt` | accepted |
| T7 | 1 | 2 | Why can the retro not render review counts? | `review_counts` were never updated and `current_commit_range` stopped at `7e8b912`; the Log is the only record | `progress.md` frontmatter | accepted |

## Findings

### What worked well
- **What happened**: The population-first census set a target the code met to the row. The migration marked 1,889 of 2,711 sessions, and the denominator fell from 1,936 to exactly the 181 bound, with the numerator unchanged at 8.
  **Why**: The spec measured all six backend prompts on a pinned snapshot before design, as the v0.18.0 retro lesson asked.
  **How to apply**: Pin the measured snapshot and its sha256 in the run evidence, so the retro reruns the same number.
  **Cites**: SC4, T6

### What to improve
- **What happened**: Four Codex code-review rounds each found one more session write path; the fifth, asked for an exhaustive table, found the rest of the class.
  **Why**: A "find a defect" prompt returns the first defect. The defect was a class: every write path that takes a session from somewhere.
  **How to apply**: When a fix closes one instance of a write-path or entry-point class, ask the reviewer for the full table of that class in round 1.
  **Cites**: T3
- **What happened**: The marker did not reach MCP servers started by Codex, and no test could show it.
  **Why**: The tests replace the CLI with a fake, so environment propagation into a real CLI's MCP children is outside the suite.
  **How to apply**: For a claim about what a third-party CLI passes to its children, run a probe against the real CLI before the spec claims it.
  **Cites**: T4, SC2
- **What happened**: The approved Plan cannot flip to `status: done`. Its `plan-check` evidence hashes the whole Plan text, so the frontmatter change fails `validate_plan.py validate` with `Plan hash mismatch for baseline-no-backend-marker`. Re-recording is not possible, because the check asserts the pre-implementation `SCHEMA_VERSION = 21`.
  **Why**: The Plan hash covers frontmatter as well as the body; the terminal-state contract changes frontmatter.
  **How to apply**: The Plan stays `approved` in this retro. Registered below.
  **Cites**: Phase 2 data (validator output on 2026-12-01)

### Process observations
- **What happened**: The run ledger never recorded `review_counts`, and its commit range stopped at `7e8b912`, so this retro cannot render review metrics.
  **Why**: Review rounds were logged as Log text only.
  **How to apply**: Update `review_counts` and `current_commit_range` in the same edit as each review Log line.
  **Cites**: T7
- **What happened**: A HOME-changing smoke in the persistent agent shell left HOME on a deleted temp directory.
  **Why**: The shell state persists between agent commands.
  **How to apply**: Run any `export HOME=...` smoke inside `( ... )`, as the `6f2cf86` rerun did.
  **Cites**: T5

## Carry-forward items registered

| Item | Type | Priority | Tracked at |
|---|---|---|---|
| Plans with `plan-check` evidence cannot reach `status: done` | process | P3 | ROADMAP v0.19.0 |
| `ec doctor` does not check the Codex `env_vars` entry for the backend-call marker | edge-case | P3 | ROADMAP v0.19.0 |

## Lessons

- Ask the reviewer for the whole class, not a defect: four rounds found one session write path each; one table request found the rest.
- A fake CLI tests your side of the boundary only: the marker reached Claude's MCP child and not Codex's, and only a real-CLI probe showed it.
- A seal over the whole Plan also seals its status: the terminal `done` flip fails the evidence hash.

## Compounding

- compound invocation: not attempted — the lessons are registered as ROADMAP rows or already exist as user-level review guidance
