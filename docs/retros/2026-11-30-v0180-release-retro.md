# Retro: v0.18.0 release

- Date: 2026-11-30
- Source: PRs #285–#304 (release PR #304, merge `857dc30`), tag `v0.18.0`, release workflow run 46403235889
- Spec: none for the release. Signal C (#293) had its own Spec and retro (`docs/retros/2026-11-05-signal-c-prompt-ranking-retro.md`); batched enrichment (#299) follows ADR 0023.
- Plan: none

## Release data

| Metric | Value |
|---|---|
| **Changed non-test lines** | 2,196 (2,067 added + 129 removed, 34 files; `git diff --shortstat v0.17.0 v0.18.0 -- . ':!tests' ':!uv.lock'`) |
| Commits | 24 squash commits on `main`: 14 feature, fix, docs, and release commits; 10 dependency bumps |
| Review rounds (unit / final / standalone) | not recorded per unit; CodeRabbit reviewed #291–#294 and #299–#303, and Codex reviewed the release branch |
| Fix rounds | not recorded |
| Internal findings (fixed / deferred) | not recorded |
| Pull request comments (fixed / deferred) | 11 / 0 CodeRabbit inline threads (#291 1, #292 1, #293 4, #294 2, #299 2, #300 1), all resolved; SonarCloud findings on #300 and #301 accepted as intended (loopback HTTP, `\d`) |
| Count completeness | partial — lower bound since 2026-11-04T14:52:20Z (the `v0.17.0` commit; no run ledger existed) |
| CI failures | 2 pushed heads failed a required check: #289 first commit (`test (3.12)`, `CliRunner` used from threads) and #299 `6b7a60d` (`test (3.12)` and `test (3.13)`, Rich wrapping) |
| Duration (first spec commit → merge) | 26 days (`v0.17.0` tag 2026-11-04 → `v0.18.0` tag 2026-11-30) |
| Units planned / completed | 2 / 2 v0.18.0 roadmap rows (#302, #303) |

Release checks for #304: ruff, format, and mypy clean; 2,278 passed and 3 skipped; `ec decision verify-docs` clean; the wheel ran `ec --help` in a fresh venv; Codex review found nothing. All six release-workflow jobs passed, and PyPI shows 0.18.0.

## Success criteria: measured vs declared

No Spec covers the release as a whole, so this section has no rows. Signal C's criteria were measured in its own retro.

A measurement replaces the missing criteria here. For each change this cycle that closed a carry-forward, the population it was meant to cover was measured in full, not only the incident that started the work. The results go to the Carry-forward table and to findings 1 and 2.

- **#302 (Plan tests must exist):** the population is every Plan with a `## Spec Test Disposition` table. On `main` at `857dc30`, 7 such Plans exist (4 under `docs/plans/`, 3 under `docs/superpowers/plans/`). `validate` passes 5 of them. It rejects `docs/plans/2026-09-06-repository-audit.md`, because `test_semantic_target` is missing; the old validator at `5df0cab~1` passed that Plan. It also rejects `docs/plans/2026-09-08-001-docs-project-decision-policy-plan.md`, as before, because that Plan's Specification names no tests. No CI job or script runs `validate`: `rg validate_plan .github scripts/validate.sh` returns nothing.
- **#303 (successor chains respect `until`):** the population is every decision path that applies `since`/`until` and also resolves a successor. Only `rank_related_decisions` does both. `fts_search_decisions` and `hybrid_search_decisions` take `until` but resolve no successor. `decision_hooks.py:683` and `get_decision` resolve successors but take no window. #303 covers 1 of 1 path.

## Carry-forward from previous retro

| Item | Status | Evidence |
|---|---|---|
| Check that each retained Spec test exists as a test function | Done for the check; enforcement still open | PR #302 (`5df0cab`): the new tests failed on the old validator, and on the tree before #294 the validator reports the missing `test_two_pass_semantic_candidate_surfaces_on_next_prompt`. A run on all 7 governed Plans found one more missing test, but no automated gate runs the check (T1, T3, T9). The enforcement gap is registered below. |
| Successor-chain resolution ignores `until` | Done | PR #303 (`a8eedb8`): `test_chain_collapse_drops_terminal_created_after_until` failed before the fix. The fix covers 1 of 1 path that both filters by time and resolves successors (T2, T9). |

- Reconciliation: registered 2, accounted for 2
- Previous doc shape: violations recorded as findings. Its Findings section is a numbered list with no What happened / Why / How to apply fields and no Cites lines, and findings 2 and 3 cite no T-ID (T3).

## Interview Transcript

- Independence level: heterogeneous
- Rounds used: 5 (max 5)

The facilitator was Codex (`gpt-6-sol`), run with `codex exec -s read-only`. It received an artifact packet and the earlier rounds, not the working conversation. The respondent was Claude Opus 5.5. The verdicts are quoted exactly as the facilitator wrote them, in Korean.

| ID | Round | Phase | Probe | Answer | Evidence | Verdict (verbatim) |
|---|---|---|---|---|---|---|
| T1 | 1→3 | 4 | PR #302의 squash commit 5df0cab와 이전 회귀 테스트 결과를 근거로, retained Spec test의 테스트 함수 존재 여부를 어떻게 검증했고 #294 이전 트리에서는 무엇이 실패했나요? | `_plan_test_exists` splits the id on `::`, keeps the last `.` part of each piece, and requires one file under `tests/` to define every piece. The first answer wrongly said a path prefix scopes the search; there is none, so `file.py::test` fails even when the test exists. On `d4060a1~1`, the validator reports the missing bare-named test. | `scripts/validate_plan.py:320-330`; two new tests failed on the old validator | Round 2: `rejected: 제시한 두 회귀 테스트와 누락 테스트를 잡아낸 결과는 확인되지만, `path::` 접두사가 검색 범위를 제한한다는 설명은 코드와 다릅니다.` Round 3: `accepted. 코드가 `::`로 나눈 각 부분의 마지막 점 뒤 이름을 같은 Python 파일에서 찾으며, 경로 접두사로 검색 범위를 제한하지 않는다는 설명이 맞습니다. #294 이전 트리의 bare test 이름 누락 오류와도 구분했습니다.` |
| T2 | 1 | 4 | PR #303의 squash commit a8eedb8과 실패하던 회귀 테스트를 근거로, successor-chain resolution이 `until`을 무시한 조건과 수정 후의 동작을 설명해 주세요. | The terminal successor was fetched by id only. #303 adds the same temporal SQL and counts `chain_terminal_out_of_window` separately from `chain_terminal_missing`. | `src/entirecontext/core/decisions.py:1464,1512,1517`; the test failed before the fix | accepted |
| T3 | 1 | 4 | `docs/retros/2026-11-05-signal-c-prompt-ranking-retro.md`의 Findings 2·3에는 T-ID가 없고 각 finding에 What happened/Why/How to apply와 Cites도 없습니다. 이 형식이 이번 회고에서 근거를 추적하는 데 어떤 공백을 남겼나요? | Findings 2 and 3 cannot be traced to a facilitator verdict. Neither registered a carry-forward, so reconciliation did not depend on them. | Previous retro lines 64-69 | accepted |
| T4 | 1 | 5 | PR #299에서 oversized row 50개가 fitting row 1개의 처리를 막을 뻔한 경로는 무엇이며, CodeRabbit 지적과 814bf5c의 회귀 테스트는 각각 무엇을 잡아냈나요? | The query took 50 rows and skipped oversized ones in Python, so 50 newer oversized rows hid every fitting row. CodeRabbit found it. `814bf5c` moved the size cap into SQL and added a test with 50 oversized rows and 1 fitting row, which failed on the old code. | `tests/test_e2e_enrich_backlog.py:247`; CodeRabbit comment at `futures_cmds.py:333` | accepted |
| T5 | 1 | 5 | PR #299의 Rich 출력 줄바꿈 실패는 #290이 두 테스트 파일에서 고친 문제와 어떻게 이어지며, 이번에도 첫 푸시의 Python 3.12·3.13 필수 검사가 실패한 이유를 어떤 증거로 설명하나요? | #290 normalized output in two files only, with no shared fix. The new e2e asserts in #299 compared raw output, and the long CI temporary path made Rich wrap "enrichment disabled". | CI run 46101739286; `tests/test_e2e_enrich_backlog.py:36` | accepted |
| T6 | 1 | 5 | `applied_context_rate` 0.42%의 분모 1,926개 중 자체 LLM 호출 세션이 990개이고, 이를 빼면 8/936(0.85%)입니다. 이 측정은 ROADMAP의 적용률 게이트를 어떻게 읽도록 바꾸나요? | The denominator holds EC's own backend sessions, which cannot apply context. That is a capture defect, not a dogfooding gap. T8 supersedes the counts used here. | `core/llm.py:70`; `core/auto_assess.py:259` | accepted |
| T7 | 2→3 | 5 | Rich 출력 검사가 다음 릴리스에서 다시 실패하지 않도록 어떤 변경을 적용할지, #290과 #299의 테스트를 근거로 제시해 주세요. | Pin the console width in `tests/conftest.py`. At `COLUMNS=40`, the full suite gives 35 failed in 15 files. Done when that run gives 0 failed. | `COLUMNS=40 uv run pytest -q`: 35 failed, 2,243 passed | `accepted. 기존 파일별 정규화와 새 테스트의 재발 경로를 짚었고, 공통 출력 폭 설정과 `COLUMNS=40` 전체 검사라는 구체적인 변경·완료 조건을 제시했습니다.` |
| T8 | 2→4, 5 | 5 | 자체 LLM 호출 세션을 적용률 집계에서 어떻게 식별하고 제외할지, 기존 8/1,926 값과 수정 후 8/936 값을 재현하는 검증 조건을 제시해 주세요. | Round 4: an environment marker covers future sessions only; existing rows can be identified by their first-turn prompt. Round 5 (C1) found that the two-prefix set had only 56.6% recall. All six backend prompts identify 1,752 of the 1,929 denominator sessions, and none of the 1,886 matching sessions has more than one turn. The separator signature finds no further EC sessions except 4 test-fixture calls. The corrected rate is 8/177 = 4.5%. | 12:09:07 UTC snapshot query; `core/llm.py:79` | Round 3: `rejected: 새 환경 변수는 앞으로 생성할 세션만 식별합니다. 기존 1,109개 중 분모에 포함된 990개를 어떤 저장 필드와 쿼리로 제외할지 제시하지 않아 8/936 재현 조건이 성립하지 않습니다.` Round 4: `accepted: 읽기 전용 집계에서 8/1,929, 제외 대상 991개, 제외 후 8/938, 적용 세션과의 중복 0개를 확인했고, 대시보드 쿼리와 두 프롬프트 접두어도 일치합니다.` Round 5 (C1): `accepted: 현재 DB는 2,703세션이며, 여섯 접두사에 해당하는 첫 턴 1,886개와 그중 다중 턴 0개를 확인했다. 과거 스냅샷의 분모와 수정 후 비율은 재현하지 못했다.` |
| T9 | 5 | 4 | (Respondent correction C2/C3, submitted after the population check) Does #302's check cover all governed Plans, and does #303 cover every windowed successor path? | C2: 7 Plans have the table. `validate` rejects the repository-audit Plan for `test_semantic_target`, deleted in #267. Nothing runs it automatically. C3: 1 of 1 path is covered. | `git show 2d85ece`; `rg validate_plan .github scripts/validate.sh` returns nothing | C2: `accepted: 검증기는 `test_semantic_target` 누락을 실제로 잡지만, 검색한 자동 실행 경로에서는 호출되지 않는다. 현재 작업 트리에서 표가 있는 Plan은 7개가 아닌 4개다.` C3: `accepted: 기간 조건과 후속 결정 해석을 함께 수행하는 경로는 `rank_related_decisions` 하나이며, 수정 코드가 후속 결정에도 같은 기간 조건을 적용한다.` |

Respondent notes on the verdicts:

- On T9 C2, the facilitator counted 4 Plans because it searched only `docs/plans/`. Three more governed Plans are under `docs/superpowers/plans/`, so the total is 7; `rg -l "^## Spec Test Disposition" docs/plans docs/superpowers/plans` lists all seven.
- On T8 round 5, the facilitator could not reproduce the snapshot denominator, because the live database had grown. The roadmap criterion therefore names the 2026-11-30 snapshot.

## Findings

### What worked well

- **What happened**: CodeRabbit found that the enrichment query could hide every fitting row behind 50 oversized ones. The local suite and the author's own review had missed it. The fix came with a regression test that failed on the old code.
  **Why**: an external reviewer read the query limit and the Python-side filter together. The author had tested only one oversized row.
  **How to apply**: when a query uses `LIMIT` and code filters the rows afterward, test with more filtered rows than the limit.
  **Cites**: T4

- **What happened**: The two v0.18.0 carry-forwards were each proven red before the fix: 2 tests failed for #302, and 1 test failed for #303. #302 was also replayed on the tree from before #294, and it named the test that #293 had lost.
  **Why**: the stash-and-rerun step showed that each new test checks the defect and does not pass trivially.
  **How to apply**: keep the red-before step for each carry-forward fix, and keep the replay on the original incident tree.
  **Cites**: T1, T2

### What to improve

- **What happened**: The retro first measured only the incident sample, not the population. Two published claims were wrong as a result:
  - Two prompt prefixes found 991 self-captured sessions. All six prompts that EC sends find 1,752 (recall 0.566).
  - "The four current governed Plans still pass" sampled 4 of 7 Plans. The full run rejects `repository-audit` for a test deleted in #267.
  The original #302 claim appears in the #302 PR body and in the respondent's T1 answer.
  **Why**: each sample was chosen from the case that started the work (the Signal C test; the assessment prompts in recent sessions), not from the class of inputs that the goal covers.
  **How to apply**: before claiming that a fix or a measurement covers a defect, list the population from code (every prompt constant, every governed file) and report coverage against that list.
  **Cites**: T8, T9

- **What happened**: The Rich-wrapping defect came back. #290 closed the v0.17.0 carry-forward in two files, and #299's first push failed the required checks on both Python versions for the same reason. The suite has 35 more such assertions in 15 files.
  **Why**: each fix was local to the failing file. Nothing pins the console width, so a test passes or fails depending on the terminal and the path length.
  **How to apply**: fix the class in `tests/conftest.py`, and check it with a narrow-width run. Registered below.
  **Cites**: T5, T7

- **What happened**: #302 adds a check that catches a real missing test, but no automated gate runs it. The test deleted in #267 stayed undetected for two months, and the check is still not wired into CI.
  **Why**: `AGENTS.md` step 4 relies on agents to run `validate` by hand. Nothing ran the check over the existing Plans.
  **How to apply**: run `validate` for every governed Plan in CI. Treat a manual-only check as detection, not prevention. Registered below.
  **Cites**: T9

### Process observations

- **What happened**: `applied_context_rate` has been read as a dogfooding problem since v0.13.0. In fact, 1,752 of its 1,929 denominator sessions are EC's own LLM backend calls. Without them, the rate is 4.5%, not 0.4%.
  **Why**: `CLIBackend` runs `claude -p` inside the repository, so the repository's hooks capture each backend call. No row, ADR, or retro mentioned it.
  **How to apply**: before calling a metric gap behavioral, sample the rows behind its denominator. Fix the capture defect before you remeasure the gate. Registered below.
  **Cites**: T6, T8

- **What happened**: Running `uv lock` with the local uv 0.11.29 rewrote `uv.lock` from `revision = 5` to `revision = 3`. The release commit changed only the version line instead.
  **Why**: the local uv is older than the one that last wrote the lock file.
  **How to apply**: in a release commit, diff `uv.lock` and confirm that only the version line changed.
  **Cites**: release commit `857dc30`; the `uv.lock` diff in PR #304

## Carry-forward items registered

| Item | Type | Priority | Tracked at |
|---|---|---|---|
| Stop capturing EC's own LLM backend sessions | architecture | P2 | ROADMAP v0.19.0 |
| Run `validate_plan.py validate` automatically, and fix the Plan it rejects | process | P2 | ROADMAP v0.19.0 |
| Pin console width for CLI tests | process | P3 | ROADMAP v0.19.0 |
| `validate_plan.py` rejects `file.py::test` identifiers | edge-case | P3 | ROADMAP v0.19.0 |

## Lessons

- Measure a fix against the population, not the incident: two prompt prefixes found 57% of the self-captured sessions, and four sampled Plans hid the one that fails.
- A check that only `AGENTS.md` asks for is detection, not prevention: #302 catches a test deleted two months earlier, but nothing runs it.
- Before you call a metric gap behavioral, read the rows in its denominator: 91% of `applied_context_rate`'s denominator is EC talking to itself.

## Compounding

- compound invocation: not attempted — the three lessons are registered as ROADMAP rows with measurable completion conditions, and the population-first rule already exists as a user-level rule (`spec-must-prove-goal-attainment`)
