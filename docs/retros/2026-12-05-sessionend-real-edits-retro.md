# Retro: SessionEnd inference sees real edits

- Date: 2026-12-05
- Source: PR #326
- Spec: docs/specs/2026-12-04-sessionend-real-edits-design.md
- Plan: docs/plans/2026-12-04-001-fix-sessionend-real-edits-plan.md

## Release data

| Metric | Value |
|---|---|
| **Changed non-test lines** | 1667 (1509 added + 158 removed; `b5b3b7a..c11fe28`, without `tests/`) |
| Commits | 27 (squash-merged as `38cd28e`) |
| Review rounds (unit / final / standalone) | 14 (7 / 2 / 5) |
| Fix rounds | 10 (6 in the ledger counter at merge + 4 later fix commits; 5 `fix:` events recorded) |
| Internal findings (fixed / deferred) | 20 / 0 |
| Pull request comments (fixed / deferred) | 3 / 0 |
| Count completeness | exact |
| CI failures | 0 |
| Duration (first spec commit → merge) | 0.9 days (`ea14da3` 2026-12-04T03:55:26Z → 2026-12-05T01:01:37Z) |
| Units planned / completed | 4 / 4 |

At merge, the run ledger still showed 2 standalone passes, 6 fix rounds, 18 fixed findings and `merged: false`. The review rounds and fixed findings above are the counts of its recorded review events and finding dispositions, corrected at the start of this retro (T4). Fix rounds are not an event count: the ledger records 5 `fix:` events, its counter said 6, and the 4 fix commits after `110bfc6` (`c8898b1`, `d4e9404`, `5357414`, `c11fe28`) have no event. 10 adds those 4 commits to the counter; no one-to-one mapping to events exists.

Probe audit (`probe-gate.py audit --all`): U1, U2 and U3 `pass`; U4 `late`, because probe P2 was recorded at 2026-12-04T08:52:02Z, late for U4 (T5).

`applied_context_rate` (the Plan's drift check on the v0.13.0 target of ≥ 10%): 8 / 211 = 3.8%, measured at 2026-12-05T04:09:36Z with `get_dashboard_stats` on a copy of the project database. No `session_end` row has been written since the merge (SC4), so this change has not moved the rate yet. The earlier 8/200 = 4.0% fell because the denominator grew.

## Success criteria: measured vs declared

Measured on `main` at `38cd28e` during this retro.

| # | Declared criterion | Measurement (command / rubric) | Measured result | Verdict |
|---|---|---|---|---|
| SC1 | The bridge completes one EC turn per prompt and records later edits, wake edits and follow-ups | `bash integrations/omp/verify.sh` exits 0 with scenarios 1-9 | verified: `ALL PASS`, exit 0 | Met |
| SC2 | S1-S7 hold through the real hooks | `uv run pytest -q tests/test_e2e_session_end_edits.py tests/test_migration_v024.py` | verified: 23 passed | Met |
| SC3 | Existing behavior is unchanged | `uv run pytest -q` | verified: 2377 passed, 3 skipped | Met |
| SC4 | A real omp session writes a `session_end` row | Full rule (`docs/deviations/2026-12-04-sessionend-real-edits-turn-completion.md`): a session with an omp transcript, a decision selection, application and outcome with `session_end` provenance joined as `core/maturity.py:_QUALIFYING_SQL` joins them, and a `files_modified` file linked to that decision. Preliminary check: the declared `sqlite3` count, which can also count a lesson-only application | verified: 0 at 2026-12-05T01:2xZ; `ec` was reinstalled from `38cd28e` at about 01:05Z, and no omp session has restarted since | Not met — the 7-day window is open until 2026-12-12T01:01:37Z (T8) |
| SC5 | SessionEnd stays within the bridge budget | In the S1 test, `ec hook handle --type SessionEnd` finishes in under 2 s | verified: `test_late_lowercase_edit_writes_session_end_rows` passed (it asserts < 2.0 s); 3 direct runs on a fresh repository took 0.281-0.288 s | Met |
| SC6 | Real omp 19.4.2 emits the order this design assumes | The declared `omp --mode rpc` procedure, before merge | unverified: not re-run in the retro, because it needs a live model run. Probe P1 attempt 2 (`evidence/U4/probe-P1-2.md`) matched on `bfd5e3d`; after that, the bridge changed in only one commit (`5805bf4`, 3 added lines that filter failed `perFileResults`) | Met — on the pre-merge evidence the criterion declares (T9) |

## Carry-forward from previous retro

| Item | Status | Evidence |
|---|---|---|
| SessionEnd inference sees real edits | In progress | PR #326 merged as `38cd28e`; `ROADMAP.md` v1.0 row stays `- [ ]` until its 7-day live condition holds; SC4 = 0 (T7) |

- Reconciliation: registered 1, accounted for 1
- Previous doc shape: conformant

## Interview Transcript

- Independence level: heterogeneous
- Rounds used: 2 (max 5)

Facilitator: `codex exec -s read-only`, given artifacts only (spec, plan, run ledger, previous retro, review results, release data, fresh measurements, the respondent's draft findings). Round outputs are published under the run's `reviews/facilitator/`: round 1 sha256 `8251cf49fac85871…`, round 2 `735b057376c80edd…`. The respondent was Claude Opus 5.5. The facilitator answered in Korean; verdicts are recorded verbatim.

| ID | Round | Phase | Probe | Answer | Evidence | Verdict (verbatim) |
|---|---|---|---|---|---|---|
| T1 | 1→2 | 5 | 최종 검토 이후 결함을 찾은 검토의 수와 순서가 기록과 맞는가? | After `final:branch:2` was clean on `bfd5e3d`, 6 reviews found defects: CodeRabbit on `bfd5e3d` (2), an advisory on `5805bf4`, standalone 1 on `da9b29b`, an advisory on `110bfc6`, standalone 3 on `c8898b1`, CodeRabbit on `d4e9404`. 5 were in the path helper. Standalone 2, 4 and 5 were clean. | Ledger events and Log; PR #326 reviews | Round 1: rejected: standalone 5는 결함을 찾은 검토가 아니라 clean 판정이었다. Round 2: accepted |
| T2 | 1 | 5 | 승인된 ship gate 이후 발견한 제외 규칙 누출에 어떻게 대응했는가? | The leak came from the fix in `110bfc6`. It was found after the ship answer (12:47:17Z) and before the merge ran. The merge was stopped, the gate cleared, and a new gate was issued on `c11fe28`. | Ledger Log "merge NOT run"; third deviation addendum | accepted |
| T3 | 1→2 | 5 | 범위를 좁힌 ship 단계 수정의 실패 테스트와 음성 대조 주장이 기록으로 입증되는가? | Each of the 6 code fixes after `bfd5e3d` has a red-first test and a guard-removal control in the ledger Log. `c11fe28` is docs-only. | Ledger Log lines for `5805bf4`, `da9b29b`, `110bfc6`, `c8898b1`, `d4e9404`, `5357414` | Round 1: rejected: 제시된 기록은 일부 수정의 검증만 입증하며 모든 수정을 입증하지 않는다. Round 2: accepted |
| T4 | 1 | 5 | 병합 시점의 집계값과 이벤트 기록은 어떻게 어긋났는가? | `review_counts` and `merged` were not updated during ship; nothing checks them against `review_events`. | Ledger Log retro correction line | accepted |
| T5 | 1 | 5 | U4의 P2 probe는 제때 기록됐는가? | No: the audit reports `late`. | `probe-gate.py audit`; `evidence/U4/probe-P2-2.md` | accepted |
| T6 | 1→2 | 5 | 제외 규칙이 세 수정에서 바뀌었다는 관찰이 기록과 맞는가? | The rule changed in `c8898b1`, `d4e9404` and `5357414`, each fixing the gap the next review found. The whole-edit rule was first written in `d4e9404`. | Commit messages | Round 1: rejected: 수정 순서는 확인되지만 피할 수 있었는지는 반사실적 추정이다. Round 2: accepted |
| T7 | 1→2 | 4 | 이전 회고의 이월 항목은 현재 어떤 상태인가? | In progress: merged, but the ROADMAP row's live condition has not occurred. | `ROADMAP.md` v1.0 row; SC4 = 0 | Round 1: rejected: ROADMAP 항목은 미완료이며, 완료 조건인 실제 omp 세션의 연결된 기록도 아직 없다. Round 2: accepted |
| T8 | 1→2 | 4 | 회고 시점의 SC4 판정은 무엇인가? | Not met; the window is open until 2026-12-12T01:01:37Z. | SC4 query | Round 1: rejected: 현재는 Not met이다. 조회 결과가 0건이며 7일 기한은 아직 열려 있다. Round 2: accepted |
| T9 | 1→2 | 4 | 새 이월 항목을 이 저장소에 등록해야 하는가? | No. The counter drift belongs to the compound-loop plugin. SC6 has pre-merge evidence, and the bridge changed only in `5805bf4` after it. | `git diff bfd5e3d..c11fe28 -- integrations/omp/extension/index.ts` | Round 1: rejected: 새 항목의 필요성과 등록 위치를 뒷받침하는 답변이 없다. 기존 SC4 항목은 ROADMAP에 남아 있다. Round 2: accepted: 집계값 불일치는 compound-loop 도구의 문제이므로 이 저장소에는 등록하지 않는다. SC6은 기존 증거가 있어 새 항목이 필요하지 않다. |

## Findings

### What worked well
- **What happened**: After the ship approval for `110bfc6`, an advisory found that recording a symlink's target bypassed the capture exclusions. The merge was not run; the gate was cleared and asked again for `c11fe28`.
  **Why**: The approval was tied to one head (`--match-head-commit`), so a later fix commit could not ride on it.
  **How to apply**: Treat a fix commit after a ship answer as a new head: clear the gate, review, run CodeRabbit and CI again, and ask again.
  **Cites**: T2
- **What happened**: Every code fix after `bfd5e3d` started with a failing test and was checked by removing its guard and seeing the test fail.
  **Why**: The controls proved each test watched the guard it was written for; two of them caught partial fixes.
  **How to apply**: Keep the guard-removal control for path and filter guards.
  **Cites**: T3

### What to improve
- **What happened**: Six reviews after a clean final review found defects; five were in the one path helper (symlink target, foreign target, `..` after a symlinked folder, exclusion bypass in three forms).
  **Why**: Each fix added a derived path form, and the next review found a check that did not cover it.
  **How to apply**: When a hook derives paths from input, list every form it stores or compares (raw, resolved absolute, repository-relative, link and target) and test each against every filter before review.
  **Cites**: T1, T6
- **What happened**: The exclusion rule changed in three commits within about 30 minutes before it covered every form that `files_modified` stores. `files_touched` still checks only the raw input, so an allowed symlink's name to an excluded file stays there, and SessionEnd decision extraction reads it (CodeRabbit on PR #332).
  **Why**: The rule was written down only in the second of the three commits.
  **How to apply**: State a filter rule in the spec sentence before the fix commit, not after a review rejects the first version.
  **Cites**: T6

### Process observations
- **What happened**: The run ledger's counters and `merged` flag were stale at merge (2 standalone passes recorded, 5 events).
  **Why**: The counters are edited by hand and nothing checks them against the event list.
  **How to apply**: Recount from `review_events` before rendering release data. The tool gap belongs to the compound-loop plugin and is not registered here.
  **Cites**: T4, T9
- **What happened**: Probe P2 was recorded after U4 had moved on, so the audit marks it `late`.
  **Why**: The probe needed a migrated copy of the live database and ran after the unit's other checks.
  **How to apply**: Run the live-data probe before the unit's review is requested.
  **Cites**: T5

## Carry-forward items registered

| Item | Type | Priority | Tracked at |
|---|---|---|---|
| Capture exclusions do not cover a symlink's name in `files_touched` | edge-case | P3 | `ROADMAP.md` v1.0 row "Apply derived-path exclusions to `files_touched`" |

The previous item stays tracked by its open `ROADMAP.md` v1.0 row (T7); the counter drift is a plugin issue (T9). The row above came from CodeRabbit's review of this retro PR, after the interview ended.

## Lessons

- A filter must see every form of a path that the code stores; each new derived form (a symlink target, a resolved folder) is a new way around it.
- An approval names a head. A fix found after the answer needs a new answer, even when the fix is small.

## Compounding

- compound invocation: `Documentation complete — docs/solutions/security-issues/filter-every-derived-path-form.md`
