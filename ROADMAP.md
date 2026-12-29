# EntireContext Roadmap

_Updated 2026-11-05._

## Product Thesis

EntireContext should become the system that helps coding agents accumulate engineering judgment over time.

The goal is not to store more agent history. The goal is to make past decisions, lessons, and feedback reappear at the exact moment they can improve the next code change.

In short:

`capture -> distill -> retrieve -> intervene`

## What We Are Optimizing For

1. Better decisions in repeated coding workflows
2. Less context loss across sessions, repos, and agents
3. Reuse of past lessons before mistakes repeat
4. Strong git grounding for trust, auditability, and rewindability

## Current Position

The project already has broad infrastructure in place:

- capture hooks for sessions, turns, checkpoints, and tool activity
- git-aware rewind, attribution, and checkpoint history
- hybrid retrieval across search, AST, graph, dashboard, and MCP tooling
- futures assessments, feedback loops, lessons, and trend reporting
- sync, filtering, export, and consolidation for operating the memory layer

That foundation is useful, but it is broader than the product wedge. The next phase should narrow EntireContext around **decision memory for coding agents**, not expand it horizontally as a generic memory platform.

**Target users (through v1.0):** individual developers (1) + agent frameworks via MCP (3). Team-scoped features are deferred to v1.x+.

With v0.4.0 the loop now feeds itself — outcomes flow into ranking and extraction, and UserPromptSubmit opens a new signal channel. v0.5.0 hardened the loop by closing 3x-deferred correctness debt before adding new feature surface. v0.6.0 widened the outcome vocabulary (`refined`/`replaced`) and v0.6.1 normalized the rejected-alternative data shape. v0.7.0 made retrieval default behavior — Proactive Decision Injection now surfaces decisions at the top of every conversation turn without explicit search, raising `retrieval_assisted_session_rate` from 0.049 to 0.125. v0.7.1 hardened PDI with per-session capture_disabled gating, tiktoken-accurate token counting, and Signal A (diff file-path extraction). v0.8.0 broke the three-sprint distill=0 streak with auto-assess on checkpoint create, added Signal B (working-file inference from recent commits), and laid Signal C embedding foundation — raising maturity from 32 to 61. v0.8.1 corrected measurement infrastructure (codex session auto-close, rate normalization, verdict accuracy baseline). v0.9.0 automates the weakest dimension (intervene=5) with SessionEnd auto-apply inference, backfill tooling, and Signal C activation. v0.10.0 adds dual-channel lesson surfacing (SessionStart + PDI) to activate `lesson_reuse_rate`, and Layer 2 git-evidence outcome inference (refined/replaced) to close the v1.0 autonomous-loop gate. v0.11.0 adds hypothesis validation infrastructure — ranking snapshots for retrieval auditing and experiment block config for ON/OFF crossover experiments.

v0.13.0–v0.14.0 added git archaeology for the decision corpus. v0.16.0 (2026-08-20) shipped the never-tagged v0.15.0 scope (self-archaeology, decision-annotated blame, TQL) together with hook installation correctness and the MCP SDK 2.0 migration. v0.17.0 (2026-11-04) made linked Git worktrees share one logical project (schema v21) and added omp session capture. v0.18.0 (2026-11-30) batched enrichment, added local OpenAI-compatible backends and an opt-in semantic injection signal, and closed the Signal C retro carry-forwards. v0.19.0 (2026-12-02) stopped capturing EC's own LLM backend calls as sessions (schema v22), which removed them from the `applied_context_rate` denominator. Maturity rose from 71 to 76. v0.20.0 (2026-12-03) made archaeology yield independent of the run date and added a contract test for schema mentions in the project manual. The one remaining Closed Loop score gate is tracked under v0.13.0 **applied_context_rate ≥ 10%** (now 4.0%).

## v0.2.0 (Shipped 2026-04-15)

- [x] **Define a first-class decision model**
- [x] **Make retrieval proactive, not just query-based** (#42)
- [x] **Staleness and contradiction handling** (#39)
- [x] **Sync merge/retry 정책 정비** (P2, spec §10 #4)

## v0.3.0 — Close the Loop (Shipped 2026-04-17)

Theme: close the decision-memory feedback arc — retrieval records its footprint, extraction quality gets validated, outcome data flows back into ranking.

- [x] **E1. `include_contradicted` default flip** (#69)
  - Breaking change committed in v0.2.0 deprecation notice
  - Flip `True→False` in `fts_search_decisions`, `hybrid_search_decisions`, `list_decisions`, `ec_decision_search`

- [x] **E2. Retrieval telemetry completeness** (#70)
  - SessionStart hook: add `record_retrieval_event` + `record_retrieval_selection`
  - PostToolUse hook: add `record_retrieval_selection`
  - Include `selection_id` in fallback Markdown for downstream outcome recording

- [x] **E3. Extraction validation & noise gate** (#71)
  - Session noise gate: ≥1 checkpoint OR ≥3 turns with files_touched
  - Confidence recalibration, dedup audit
  - Enable `auto_extract=true` safely

- [x] **E4. Relevance-based reactivation** (#72)
  - Upgrade SessionStart from file-list lookup to full `rank_related_decisions` ranker
  - Signal assembly: uncommitted diff, recent commit files, checkpoint SHA

- [x] **E5. Minimal quality loop** (#73)
  - `ec_context_apply` → auto-record "accepted" outcome
  - SessionEnd: infer "ignored" for surfaced-but-unacted decisions (config-gated)
  - Surface `quality_score` in retrieval output

## v0.4.0 — Feed the Loop (Shipped 2026-04-17)

Theme: deepen the decision-memory loop so outcome data flows into both ranking and extraction, and add UserPromptSubmit as a new retrieval signal channel.

Plan reference: `~/.claude/plans/v0-4-0-streamed-pond.md`.

- [x] **F1. Outcome recency decay** (#83 merged)
  - Time-decayed contribution in `calculate_decision_quality_score`
  - New config `[decisions.quality] recency_half_life_days` (default 30)
  - Single-outcome smoothing (`min_volume`) to avoid ranking swings

- [x] **F2. Outcome → extraction feedback (penalty only)** (#84 merged)
  - `run_extraction` penalises candidate confidence when the candidate's files have historical contradicted outcomes
  - Ratio gate to limit false positives; accepted-boost deferred to v0.5 to avoid self-reinforcing loops
  - New config `[decisions.extraction] outcome_feedback_*`

- [x] **F3. Ranking weight config** (#85 merged)
  - `[decisions.ranking]` section replaces hardcoded `_STALENESS_FACTORS`, `_ASSESSMENT_RELATION_WEIGHTS`, and file/commit signal weights
  - Defaults unchanged; `score_breakdown` keys stable (additive only)

- [x] **F4. UserPromptSubmit async decision surfacing** (#86 merged)
  - Prompt text redacted in-memory before any tmp write, then `launch_worker` for ranking
  - Worker assembles prompt + diff + recent commits signals and writes `.entirecontext/decisions-context-prompt-<session>-<turn>.md`
  - Gated by `[decisions] surface_on_user_prompt` (default off)

- [x] **E2E coverage** (`tests/test_e2e_feed_the_loop.py`)
  - Single scenario wires F1 decay + F2 penalty + F3 ranking config + F4 surfacing against one repo and one decision
  - Verifies contradicted-default filter (negative assertion), O_EXCL 0600 tmp mode, turn-scoped filename, and end-to-end redaction of `sk-[A-Za-z0-9]{48}` patterns through hook → tmp → worker → Markdown

Scope note: outcome type enum extension (`refined`/`replaced`) was originally scoped here as F5 but is deferred to the v0.6 breaking track so the enum change + schema v14 + automatic recording paths land together in one release. Held out of v0.5.0 to keep the "Stabilize the Loop" theme free of schema bumps.

## v0.5.0 — Stabilize the Loop (Shipped 2026-04-27)

Theme: close the 3x-deferred correctness debt before adding new feature surface — zero new product features, zero schema changes.

Holding hardening separate from the same-day v0.3.0 → v0.4.0 release pattern (no soak window) so unfixed atomicity and transaction-control debt does not compound under more product weight.

- [x] **S1. `confirm_candidate` atomicity** (D.4)
  - `src/entirecontext/core/decision_candidates.py:92-224` currently uses CAS-claim + per-helper internal commits because `create_decision`/`link_decision_to_*` each commit independently. A crash between step 2 and step 3 leaves the candidate in `confirmed` state with `promoted_decision_id IS NULL`.
  - Resolve via single outer transaction (refactor helpers to commit-free) OR add a recovery detector that re-promotes orphaned `confirmed` rows on next access.
  - References: ec decisions `e59c78eb` (original D.4), `4c7893b0` (promotion to v0.5.0 primary).

- [x] **S2. `LEGACY_TRANSACTION_CONTROL` migration** (D.5)
  - `src/entirecontext/core/context.py:18` and `tests/test_transaction_helper.py:4` rely on Python 3.12's legacy transaction mode. Re-verify under Python 3.13+ autocommit semantics before claiming cross-version support.
  - Decide: migrate to autocommit (preferred) or pin to Python 3.12 with explicit support note.
  - References: ec decision `dcc64267`.

- [x] **S3. F4 subprocess-path E2E**
  - `tests/test_e2e_feed_the_loop.py:213` runs the prompt surfacing worker in-process (direct function call), so F4's security model — `O_EXCL` + `0600` tmp file (`turn_capture.py:90`), detached subprocess isolation (`turn_capture.py:76`), worker-side defense-in-depth re-redaction (`decision_prompt_surfacing.py:184`) — is not exercised end-to-end.
  - Add a new integration test (separate file or named subtest) that launches the actual subprocess, plants a raw secret in the tmp file, and asserts: (a) tmp created with `O_EXCL` + `0600`, (b) worker re-applies redaction even when tmp contains raw secrets, (c) tmp removed in success and failure paths, (d) symlink at tmp path is rejected.
  - References: ec decision `03ab3e25`.

- [x] **S4. Review-bot noise reduction** (D.6)
  - `.github/workflows/claude-code-review.yml` and `.github/workflows/tidy-pilot.yml` produce sticky comments on every `synchronize` event regardless of substance (claude[bot] = 71% of inline comments in v0.2.0 audit; PR #59 stale-commit race + PR #55 test-comment garbage as concrete noise instances).
  - Apply at minimum: `concurrency: cancel-in-progress` on review workflow + remove the explicit "Skip the already reviewed check entirely" directive (`.github/workflows/claude-code-review.yml:40-43`). Tighter `paths` filter and post-push cooldown are stretch.
  - Validation: open a no-op PR after the change and verify only one review run completes.
  - References: ec decision `eaa24b32`.

Scope note: F5 (outcome type enum extension `refined`/`replaced` + schema v14 migration) is intentionally held out of v0.5.0 and deferred to v0.6.0's breaking track. Mixing schema bumps into a hardening release would re-introduce the exact "feature on top of correctness debt" risk that v0.5.0 is designed to close (per ec decision `4c7893b0`). v0.5.0 ships zero schema changes — still v13.

E2E coverage note: v0.5.0 does not need a single integrated E2E like v0.4.0's `test_e2e_feed_the_loop.py` because S1–S4 each have their own focused integration test. S3 in particular IS the missing E2E for v0.4.0's F4.

## v0.6.0 — Outcome Semantics (Shipped 2026-05-10)

Theme: strengthen the decision outcome lifecycle — agents can distinguish guidance that was accepted, ignored, contradicted, refined, or replaced. Narrow scope: outcome recording and ranking behavior only. No extraction confidence changes, no storage rework beyond the minimum for outcome semantics.

Plan reference: `docs/brainstorms/v0-6-0-roadmap-plan.md`.

- [x] **F5. Outcome type enum expansion** (deferred from v0.4.0)
  - Add `refined` and `replaced` outcome types to `decision_outcomes.outcome_type`
  - Schema v14 migration: rebuild constrained table safely, preserve existing rows, recreate indexes, test v13→v14 migration and rollback behavior
  - Define and document the outcome truth table: quality score signal, staleness auto-promotion, successor-chain mutation, extraction confidence effect for all five types (`accepted`, `ignored`, `contradicted`, `refined`, `replaced`)

- [x] **F5a. Recording paths for expanded outcome vocabulary**
  - Manual outcome recording accepts all five outcome values through CLI and MCP
  - Existing `ec_context_apply` accepted recording remains unchanged
  - SessionEnd ignored inference remains limited to `ignored`
  - `ec decision supersede` now writes a `replaced` outcome row in the same transaction as staleness/successor updates
  - Candidate confirmation does not infer `refined` or `replaced`

- [x] **F5b. Accepted ranking verification**
  - Existing quality-score path (`accepted × 1.0`) provides the accepted ranking boost — no weight delta needed
  - `refined`/`replaced` carry weight 0 (display/audit only) — verified by regression tests
  - Accepted boost stays out of extraction confidence in v0.6.0 (extraction boost deferred to v0.7.0)

- [x] **F5c. Tests and documentation**
  - Tests proving extraction confidence is unchanged by `refined`/`replaced` outcomes
  - README outcome vocabulary section updated with all 5 values
  - CHANGELOG v0.6.0 entry includes schema v14 breaking note and compatibility subsection

## v0.6.1 — Rejected-Alternative Quality (Shipped 2026-05-20)

Theme: clean up the rejected-alternatives data shape without mutating existing records or inventing rationale.

- [x] Rejected alternative normalization helpers in `core/decisions.py` accepting legacy strings and structured objects
- [x] `ec decision alternatives audit` — list reasonless, malformed, mixed, or legacy alternatives without mutating data
- [x] `ec decision alternatives normalize` — convert legacy strings to structured objects; use `"Unknown from recorded context"` for missing reasons
- [x] `ec decision alternatives set` or equivalent manual update command for explicit structured replacements
- [x] Tighten extraction prompts to request rejected-alternative reasons only when source text contains enough evidence; parser and candidate-confirmation paths share the same normalizer
- [x] Tests: legacy string compatibility, malformed JSON detection, mixed arrays, empty alternatives, empty reasons, audit categories, normalization idempotency, manual set behavior

## v0.7.0 — Proactive Decision Injection + Debt Clearance (Shipped 2026-05-20)

Theme: make retrieval default behavior, close three deferred debt items.

- [x] **PDI: `rank_decisions_for_prompt()`** — pure ranking function extracted from async worker, reusable by both sync and async paths
- [x] **PDI: `optimize_for_context_budget()`** — min_confidence cut → top_k slice → token trim → rationale truncation
- [x] **PDI: `UserPromptSubmit` hook stdout JSON** — `additionalContext` injection with `inject_timeout_ms` hard cap (default 250ms, `shutdown(wait=False)`)
- [x] **PDI: `[decisions.injection]` config section** — `inject_on_user_prompt=true` default (p95@1000=61.8ms < 250ms gate)
- [x] **B1: `ec session backfill-ended-at`** — recover `ended_at IS NULL` rows with optimistic concurrency and 1h safety gate
- [x] **B2: `accepted_boost`** — `accepted_boost_amount`/`accepted_boost_threshold` in `ExtractionWeights`; finishes ec decision `3a1ccb19`
- [x] **B3: Remove `unverified_changes.patch`** — duplicate of already-committed docs files

## v0.7.1 — PDI Hardening + Signal A (Shipped 2026-06-02)

Theme: close correctness gaps in PDI, establish measurement baseline, and activate the highest-value missing retrieval signal.

- [x] **Per-session `capture_disabled` check in PDI** — implemented in PR #143; per-session disable flag gates PDI ranking on the same DB connection used for ranking
- [x] **tiktoken accurate token counting** — eager module-level `cl100k_base` encoding (core dependency); `disallowed_special=()` for safe special-token handling; byte-heuristic fallback retained for import-failure edge cases
- [x] **Signal A: diff file-path extraction** — `git diff --name-status -M -z HEAD` for rename-aware, NUL-delimited file path collection; deleted files included via `--- a/` path; `surrogateescape` for non-UTF-8 filenames; ranking + optimization inside timeout thread for `inject_timeout_ms` compliance
- [x] **PDI effect measurement** — `retrieval_assisted_session_rate` already computed in `dashboard.py`; establish n≥30 session baseline across v0.7.1 window before interpreting the 0.049→0.125 lift as confirmed

## v0.8.0 — Closed Loop (Distill Automation + Signal B/C) (Shipped 2026-06-07)

Theme: break the three-sprint distill=0 streak through structural automation, and deepen retrieval signal coverage informed by v0.7.1 hit-rate measurement.

The `capture→distill→retrieve→intervene` loop has stalled at `distill=0` for v0.6.0, v0.6.1, and v0.7.0. Checkpoint coverage is 100%; assessment coverage is 0% all three sprints. Will-based rules cannot enforce this gap — only automatic triggering can.

### Distill Automation

- [x] **Auto-assess on checkpoint create** (primary trigger) — `ec checkpoint create` automatically triggers `auto_assess_checkpoint()` (rule-based assessment) before the command returns; no session ends with a checkpoint and zero assessments. PR #157.
- [x] **SessionEnd safety net + AAR** — SessionEnd hook backfills un-assessed checkpoints (safety net via `_maybe_backfill_assessments`), SessionStart catches up crashed sessions (`_maybe_catchup_assessments`), then emits a structured AAR (After-Action Report): decisions surfaced, PDI retrieve→intervene delta, assessments created. AAR written to `.entirecontext/aar-{session_id}.json` and printed to stdout. Config: `[capture] emit_aar` (default true).
- Carried forward: **Maturity ≥75 (Closed Loop)** → the remaining score gate is tracked once under v0.13.0 **applied_context_rate ≥ 10%**.

### Signal Assembly

- [x] **Signal B: working-file inference** — `_get_recent_commit_file_paths()` extracts file paths from recent commits via `git log --name-only`; merged into `rank_decisions_for_prompt()` alongside Signal A (uncommitted diff) paths. Decisions linked to recently-committed files now surface even when the working tree is clean.
- [x] **Signal C: semantic similarity** — v0.8.0 ships the foundation: `_build_decision_embed_text()`, `semantic_search_decisions()`, and decision embedding in `generate_embeddings()` (source_type='decision'). Auto-embed on `create_decision()` gated by `[decisions] auto_embed` (default false, requires `entirecontext[semantic]`). Full 2-pass async architecture (background ranking feeding next prompt's PDI, SessionStart pre-warm) deferred to v0.9.0. The v0.9.0 scope never registered it; carried forward to **Later** as **Signal C prompt-time ranking** (registered 2026-11-04). Completed by the Later row **Signal C prompt-time ranking** (2026-11-05).

## v0.8.1 — Measurement Accuracy (Shipped 2026-06-07)

Theme: fix measurement infrastructure so maturity scores reflect reality. No new features — only corrections that enable trustworthy attribution for subsequent feature releases.

Follows the v0.8.0 retro lesson: "측정 인프라가 측정 대상보다 먼저 정확해야 한다."

- [x] **Codex session auto-close** — `close_stale_sessions()` sets `ended_at = last_activity_at` for codex sessions idle > N minutes (default 60, config: `[capture] codex_session_idle_minutes`). Called automatically during codex notify ingestion with optimistic concurrency guard.
- [x] **Maturity calculation normalization** — `retrieval_assisted_session_rate` numerator and denominator both filter on `ended_at IS NOT NULL`, consistent with `checkpoint_coverage_rate`. Previously, 383 codex sessions with `ended_at=NULL` inflated the denominator without contributing ended-session semantics, and retrieval events in active sessions could inflate the numerator.
- [x] **Verdict accuracy baseline** — `ec checkpoint assess-accuracy` reports agree/disagree rate from LLM enrichment feedback. Current data: 10 enriched (all agree), 8 rule-based pending. v0.9.0 verdict tuning should gate on n≥30.

## v0.9.0 — Intervene Automation (Shipped 2026-06-09)

Theme: automate the weakest maturity dimension (intervene=5), activate deferred signal depth, and fix measurement gaps — all measured against v0.8.1's corrected baseline.

- [x] **SessionEnd auto-apply inference** — on SessionEnd, check intersection of surfaced decision-linked files and session-modified files; auto-record `context_application` + `accepted` outcome for matches. Inverse of `_maybe_infer_ignored_decisions`. Config: `decisions.infer_applied_on_session_end` (default true).
- [x] **Auto-apply backfill** — `ec session backfill-applied` retroactively infers applied decisions for historical sessions. Options: `--dry-run` / `--apply`.
- [x] **search_to_selection_rate DISTINCT fix** — formula changed from `total_selections / total_events` to `DISTINCT events with ≥1 selection / total_events`. Now a proper [0,1] fraction.
- [x] **Signal C default ON** — `[decisions] auto_embed` flipped to `true` by default. Graceful no-op without `entirecontext[semantic]`.
- [x] **Codex stale cleanup trigger expansion** — `close_stale_sessions()` now also triggered on SessionEnd, not just codex notify ingestion.
- [x] **Duplicate notify regression test** — guards 150faab auto-close accuracy invariant.
- [x] **Rule-based verdict mapping tuning** — evaluated after verdict-balanced enrichment reached n=63 with 98.4% agreement: `neutral` 59 agree / 1 disagree, `expand` 3 / 0, and no eligible `narrow` row in the seven-day backlog. No mapping change was warranted: the sole disagreement covered refactor/fix/docs commits with no `feat` or `revert` prefix, so the rule's `neutral` result matched the documented commit-prefix contract. Deterministic per-verdict selection now prevents neutral volume from hiding available minority-verdict evidence; ADR-0014.

## v0.9.1 — Measurement Calibration (Shipped 2026-06-09)

Theme: fix measurement formulas so maturity scores reflect actual loop completion, and establish the retro carry-forward process.

- [x] **`applied_context_rate` session-based formula** — numerator/denominator changed from per-selection counts to per-session counts. Old formula structurally capped at ~6.7%; new formula `sessions_with_application / sessions_with_selection` reaches threshold naturally. ec decision `b09d1aed`.

## v0.9.2 — Process & Measurement Housekeeping (Process-only, not tagged)

Theme: codify deferred process rules, evaluate measurement edge cases, add dev process conventions.

- [x] **Retro carry-forward → ROADMAP registration rule** — v0.9.0 retro finding: deferred items were not transferred to ROADMAP, causing 4-release drift. Rule added to AGENTS.md: retro completion must register carry-forwards in ROADMAP or mark explicit won't-fix.
- [x] **`reopen → sessions_ended` non-monotonic evaluation** — evaluated: `codex_ingest.py:335` resets `ended_at = NULL` on new turn arrival for existing codex sessions, causing `sessions_ended` decrease. Impact: minor (codex sessions only, eventually re-closed by next hook invocation — not timer-based). Resolution: won't-fix, documented as known limitation. See ADR-0003.
- [x] **Dev process conventions** (PR #165) — Conventional Commits CI gate, ADR directory, measure-first principle, mypy strict with grandfather overrides.
- Deferred: **`auto_extract` default true** → v1.0 (measure-first: 2-month dead code path requires live verification before default-on). ec decision `309d472a`.

## v0.9.3 — Cleanup & Version Sync (Shipped 2026-06-09)

Theme: remove legacy shims, fix version drift, correct ADR-0003 trigger documentation.

- [x] **Remove `hybrid_search.py` and `indexing.py` shim modules** (#27) — all callers migrated to `core.search` and `core.embedding` direct imports.
- [x] **`__version__` sync** — runtime version in `__init__.py` was stuck at `0.7.1` since v0.7.1; now synced to release version.
- [x] **ADR-0003 correction** — "self-healing via idle timeout" was inaccurate; corrected to event-driven re-closure.

## v0.10.0 — Lesson Surfacing + Git-Evidence Outcome Inference (Shipped 2026-06-29)

Close retro carry-forward debt, activate lesson-reuse path for maturity 75, add layered outcome inference.

- [x] **Carry-forward** — perf threshold 250→300ms, Codex shift-left review gate in docs/RELEASE.md
- [x] **Lesson surfacing: SessionStart** — dual-channel surfacing: broad-context lessons from checkpoint `files_snapshot` overlap at session start
- [x] **Lesson surfacing: PDI** — narrow-context lesson injection into `additionalContext`; decisions priority, lessons fill remaining token budget; timeout-isolated (100ms)
- [x] **Auto-apply lesson extension** — lesson/assessment file-overlap detection at SessionEnd using checkpoint `files_snapshot`; drives `lesson_reuse_rate` for intervene score
- [x] **Git-evidence outcome inference: Layer 2** — `refined`/`replaced` classification via new-decision gate + diff pattern; `infer_outcome_type` config (default true)
- Carried forward: **Maturity ≥ 75** → lesson reuse passed its threshold; the remaining gate is tracked once under v0.13.0 **applied_context_rate ≥ 10%**.
- Out-of-band: ghost release cleanup (1a), `auto_extract` production verification (1e)

## v0.11.0 — Hypothesis Validation Infrastructure (Shipped 2026-07-07)

Theme: build measurement infrastructure to answer "does decision surfacing actually help?" — ranking snapshots for retrieval auditing and experiment block config for ON/OFF crossover experiments.

- [x] **`ranking_snapshots` table (schema v15)** — records retrieval ranking inputs per `retrieval_events` row for hypothesis validation. Additive migration.
- [x] **Experiment block config** — `[decisions.injection] experiment_block` atomically suppresses all 4 proactive surfacing channels for ON/OFF crossover experiment.
- [x] **Automated block flip** — `scripts/experiments/flip_block.py` runs every 30 min via cron, auto-flips when qualifying session threshold reached. Treatment-independent gate (total_turns >= 5).
- [x] **Audit sampler fixes** — path normalization and content turn selection edge cases.

## v0.12.0 — Carry-Forward Graduation (Process-only, not tagged)

Theme: graduate all 8 v0.11.0 retro carry-forward items. Diagnosis-first approach — all items pre-diagnosed, results recorded. Zero code changes.

- [x] **C1. intervene 13→5 diagnosis** — rate dilution confirmed (applied_context_rate=5/66=7.6%, threshold 10%). Won't-fix: formula correct, denominator inflated by lesson surfacing + PDI growth outpacing context_apply usage. Intervene improvement requires dogfooding volume.
- [x] **C2. Pre-release checklist** — first live application of `docs/RELEASE.md` unified checklist. All 5 phases followed.
- [x] **C3. Experiment data verification** — plumbing pass: 44 ranking_snapshots, cron active (56 log entries), block=1 (ON), 2/5 qualifying sessions. 7/21 validity analysis → v0.13.0 carry-forward.
- [x] **C4. ROADMAP sections** — v0.11.0 retroactive + v0.12.0 upfront sections added.
- [x] **C5. lesson_reuse_rate** — surfacing active (45 lesson_surfacing retrieval events), zero lesson-typed context_applications. Verdict: usage absence, not infra bug. No code change.
- [x] **C6. PR #185 skipped P2 validation** — 4 snapshot edge-case P2s reviewed (#3524582056 mixed SessionStart linkage, #3524625342/#3524676787 zero-result snapshot preservation, #3524705407 unauditable samples). All justified: experiment too early (2/5 qualifying) for edge-case data to matter. Revisit when experiment produces analysis-ready data.
- [x] **C7. Exploration priority evaluation** — Git Archaeology promoted to next candidate (addresses 91% file-link gap). Automated Block Flip marked shipped. All items evaluated against corpus=122/9% file-linked, maturity=61, experiment=early.
- [x] **C8. Decision corpus assessment** — 122 decisions, 11 with file links (9%), outcomes: accepted=58 contradicted=3 ignored=1 refined=3. 91% without file links limits PDI file-signal effectiveness. Git Archaeology → C7 priority.

Carry-forward to v0.13.0:
- 7/21 experiment validity analysis
- File-link coverage gap (91% decisions without file links)
- Intervene improvement via dogfooding volume

## v0.13.0 — Git Archaeology + Intervene Graduation (Shipped 2026-07-12)

Theme: close the 91% file-link gap via retroactive git archaeology, push intervene past the 10% applied_context_rate threshold, and analyze experiment data.

### Intervene graduation
- [ ] **applied_context_rate ≥ 10%** — 4.0% (8/200) at the v0.20.0 release (2026-12-03). Schema v22 excludes EC's own LLM backend calls: on the 2026-11-30 13:42 UTC snapshot the rate was 4.4% (8/181) without them and 0.4% (8/1,936) with them counted. The `maturity_score` rose from 71 to 76 on that snapshot only because average turns per session passed 2. That does not close the Maturity 75 gate: this row stays its single tracked condition (ADR 0024). Closure needs genuine applications — dogfooding discipline, no synthetic backfill.
- [x] **lesson_reuse_rate progress** — reached 21% (21/102 context applications) after recording past lessons that materially guided current work, up from the v0.13.0 baseline of 2% (1/40). The stated steady-upward-trend target is met; the 20% intervene threshold is also crossed.

### Experiment analysis
- [x] **7/21 experiment validity analysis** — VERDICT: insufficient data for hypothesis testing. Block 1 (ON) started 7/5, 6 days elapsed, only 2/5 qualifying sessions reached. Zero crossover (no flip to OFF ever occurred). 64 ranking_snapshots accumulated, cron active (625 log entries), infra healthy. Root cause: low session frequency post-v0.11.0 (63 total qualifying sessions, but only 2 since experiment start). Options: (a) lower N from 5→3, (b) wait for natural session accumulation, (c) pause experiment and revisit when session volume recovers. Carry-forward: experiment remains active but deprioritized — focus shifts to Git Archaeology which has immediate impact.

### Git Archaeology
- [x] **`ec archaeologize` command** — `git log --patch` + merged PR bodies through existing extraction pipeline; `source:archaeology` bootstrapped decision corpus. Addresses 91% file-link gap and cold-start adoption barrier. Plan reference: `docs/brainstorms/retroactive-git-archaeology.md`.

Carry-forward conditions:
- Experiment analysis may carry forward if qualifying session count insufficient
- Git Archaeology may split into design (v0.13.0) + implementation (v0.14.0) if scope warrants

## v0.13.1 — Archaeology Hardening (Shipped 2026-07-12)

Theme: harden `ec archaeologize` for production-scale repos and close linkage gaps surfaced during dogfooding.

- [x] **`decision_commits` linkage on archaeology candidate promotion** — `confirm_candidate()` now links archaeology candidate `source_id` (commit SHA) to `decision_commits` on promotion
- [x] **Streaming Popen for large repos** — `_stream_commits()` uses `subprocess.Popen` streaming instead of `subprocess.run()` buffering; memory stays constant regardless of repo size
- [x] **Merge commit exclusion** — `--no-merges` flag added to skip merge boilerplate messages from extraction pipeline
- [x] **CLI/MCP `--source` help text update** — documents `archaeology` as a valid value

Carry-forward to v0.14.0:
- [x] Tokenless `--pr-bodies` re-run support (P3)
- [x] `dir b/name` path parsing (P4)

## v0.14.0 — Archaeology Carry-Forward Completion (Shipped 2026-07-12)

Theme: close every concrete v0.13.1 archaeology carry-forward and lock production-scale behavior with regression evidence.

- [x] **Retryable PR-body enrichment (schema v17)** — patch completion and PR-body completion are tracked independently; tokenless partial work can be enriched later without replaying commit evidence.
- [x] **Exact patch path parsing** — paths containing separator-like ` b/` text, deletes, renames, binary changes, spaces, and octal-quoted UTF-8 paths retain correct file linkage.
- [x] **Streaming lifecycle proof** — record boundaries, clean exit, early generator close, and lazy consumption are covered by deterministic tests.
- [x] **Source-filter and compatibility proof** — `--source archaeology`, read-only v16 dry-runs, circuit recovery, and live counter conservation are covered.

Carry-forward after v0.14.0:
- [x] **Maturity 75 dogfooding carry-forward** — remeasured at maturity 71, `applied_context_rate=1%` (8/1,159), and `lesson_reuse_rate=21%` (21/102). Lesson reuse crossed its threshold; the still-open applied-context work is tracked once under v0.13.0 **applied_context_rate ≥ 10%**. _(measurement carry-forward registered)_
- [x] **Consolidate PR enrichment state transitions** — centralized into `_ProcessingState.action()` and `resolve_pr_completion()` methods with `_CommitAction` dataclass. _(architecture, P3; completed by PR #204)_
- [x] **General Git C-style path escapes** — exact patch paths now decode escaped quotes, backslashes, control characters, and octal UTF-8 bytes. _(edge case, P4; covered by decoder and Git-backed regression tests)_

## v0.15.0 — Self-Archaeology + Decision-Annotated Blame (Feature merged 2026-07-20; shipped in v0.16.0, 2026-08-20)

v0.15.0 was never tagged. Its feature scope shipped in the v0.16.0 release (2026-08-20), as `CHANGELOG.md` records.

Theme: bootstrap the repository's own decision history, promote archaeology candidates safely in batches, and answer why a line exists from `ec blame`.

- [x] **Full feature-branch history archaeologized** — 334/334 eligible non-merge commits processed before merge; 138 archaeology candidates promoted.
- [x] **Decision linkage coverage** — commit-linked decisions increased 0→138 and file-linked coverage increased 8.6%→56.0%.
- [x] **Batch candidate confirmation** — source-filtered thresholding, dry-run distribution, finite-value validation, atomic per-candidate promotion, and once-per-batch embedding.
- [x] **Decision-annotated blame** — mixed linked/unlinked ranges, binary-safe porcelain parsing, SHA-1/SHA-256 headers, abbreviated-link resolution, migration-before-query, and canonical annotation deduplication.
- [x] **Release-loop migration cleanup** — repository-local skill implementation removed after migration to `compound-loop`; historical specs and runtime evidence retained.

Carry-forward after v0.15.0:
- [x] **Bound abbreviated-SHA blame lookup complexity** — exact SHA queries are batched, abbreviated candidates are scanned once per width and filtered before Git resolution, and the 1,200-SHA regression passes. _(completed by `5a24ebf`, PR #199)_
- [x] **Post-squash archaeology convergence** — squash commit `11fb9ad` is now in `archaeology_processed` (`processed_at` 2026-08-10), but reachable-history convergence is not complete: on 2026-11-05 (remeasured 06:22 UTC), 333 of 464 reachable non-merge commits are processed (131 pending), and the unprocessed commits are dated 2026-08-11 or later. Closing it needs an `ec archaeologize` run, which makes paid LLM calls; the 2026-11-05 roadmap pass left it for an explicit cost decision. Close this row when `ec archaeologize --dry-run --until origin/main --limit N` shows 0 pending commits, where N is at least `git rev-list --no-merges --count origin/main` and the scanned count equals that number, or when a new retro replaces that criterion. The default `--limit 100` scans only the most recent commits. Closed 2026-12-02 after the user approved the cost: two `ec archaeologize --until origin/main --limit 600` runs at `origin/main` `6944ff6` processed the 157 pending commits (estimate ~392,500–471,000 tokens). `--dry-run --until origin/main --limit 600` then gave 490 scanned, 490 processed, 0 pending, and `git rev-list --no-merges --count origin/main` gave 490. Caveat: the 157 commits yielded only 1 candidate (July: 138 from 334); see the v0.20.0 row below. _(process/measurement, P3)_
- [x] **TQL `--until` for semantic search** — upper bound enforced in local semantic path. _(feature gap, P3; completed by commits `7b74b84..1bdfe5c`)_
- [x] **TQL `--until` for global search** — upper bound propagated through cross-repo search. _(feature gap, P3; completed by commits `a5ad64d..1bdfe5c`)_
- Carried forward: **Maturity 75 dogfooding** → tracked once under v0.13.0 **applied_context_rate ≥ 10%**.
- [x] **Consolidate PR enrichment state transitions** — centralized into `_ProcessingState.action()` and `resolve_pr_completion()` methods with `_CommitAction` dataclass. _(architecture, P3; completed by PR #204)_
- Carried forward: **General Git C-style path escapes** → tracked once under the v0.14.0 carry-forward list.

## v0.16.0 — Hook Installation Correctness (Shipped 2026-08-20)

Carry-forward from PR #205 (`ec init` installs hooks). Moving installation into `ec init` made
`_install_git_hooks()` and `_is_ec_hook()` reachable by every new user's first command, which
surfaced correctness defects in both. The two Claude-hook items were fixed inside PR #205 after
all; the rest remain open. Four further items were added by the 2026-08-12 retrospective
(`docs/retros/2026-08-12-init-installs-hooks-retro.md`), including one PR #205 review comment
that raced the merge and was never processed. The `@overload` item at the end is unrelated to
hooks — it is typing debt surfaced by PR #215 and given a target version here so it does not
sit unscheduled.

- [x] **Claude hook group loses sibling commands** — `_is_ec_hook()` matches a matcher entry when *any* nested command is ours, and `enable`/`init` filter out the whole entry before re-adding. A matcher entry holding both an EntireContext command and another tool's command loses the sibling on reinstall. Fixed in PR #205: `_strip_ec_hooks()` removes only the matching inner command and drops the outer entry only when it becomes empty. Surfaced by PR #205 review (`3756069221`). _(data loss, P1)_
- [x] **Claude hook commands are unquoted** — `_resolve_ec_command(quote_path=False)` writes a raw executable path into `.claude/settings.local.json`, so an `ec` under a path containing spaces produces a command the shell splits wrongly and no capture hook runs. PR #205 quoted the git hook scripts only, because `_is_ec_hook()` recognizes settings commands by substring and quoting would break idempotency and `ec disable` for existing installs. Fixed in PR #205: the settings command is quoted, and `_is_ec_command()` matches the raw string and the shlex-normalized string so existing unquoted installs stay recognizable to `ec disable`. Surfaced by PR #205 review (`3756069214`). _(correctness, P2)_
- [x] **`--agent codex` installs no git hooks** — fixed by moving the single `_install_git_hooks()` call out of the `claude|both` branch and into the shared integration path. `post-commit` checkpointing and `pre-push` sync now install by default for `claude`, `codex`, and `both`; Claude settings and Codex notify remain agent-specific, and `--no-git-hooks` remains the opt-out. `tests/test_project_cmds.py`: 77 passed. Governed by `docs/specs/2026-08-16-codex-git-hook-installation-design.md` and EC decision `f3dde400-139f-485b-ba39-9c4f5ff11fd3`. _(correctness, P2)_
- [x] **`ec disable` MCP/Codex cleanup symmetry** — every agent mode now removes the agent-neutral EntireContext Git hooks from the current repository; Claude hooks and Codex notify remain agent-specific. The global MCP entry is preserved by default because another repo, agent, or identical manual configuration may use it; explicit `--remove-mcp` removes only a standard EC stdio form while preserving sibling, top-level, and nonstandard configuration. Governed by `docs/specs/2026-08-16-symmetric-disable-lifecycle-design.md`, ADR 0012, and EC decision `30f75661-044d-49e3-a434-b3ca93989be1`; focused lifecycle tests report 7 passed. _(consistency, P3)_
- [x] **Spec directory policy** — `docs/specs/` is the sole active Specification path, matching current practice. Existing Specifications were not moved, and historical archive paths remain preserved. Resolved the prior `docs/superpowers/specs/` policy drift surfaced by PR #205 review (`3755985909`). _(process, P2)_
- [x] **`_strip_ec_hooks` drops pre-existing empty hook groups** — when Claude settings hold an unrelated matcher entry whose `hooks` list is already `[]`, `_strip_ec_hooks()` discards the whole entry even though no EntireContext command was removed, so `ec init`/`ec enable`/`ec disable` rewrite the settings without that user-owned matcher. It cannot distinguish "became empty from our filtering" from "was already empty" (`project_cmds.py:348-350`). Reproduced on merged `main` during the 2026-08-12 retro. Fixed in PR #218: `if not remaining` → `if inner and not remaining`. Regression test and disable-path integration test added. Surfaced by PR #205 review (`3756532937`), posted 20 s before the merge and never processed. _(data loss, P2)_
- [x] **`disable` deletes empty group keys when sibling group triggers rewrite** — `project_cmds.py:607-610`: `else: del hooks[hook_name]` removed keys whose value was `[]` when a sibling group triggered `path_changed = True`. Fixed: `else:` → `elif original:`. Depends on PR #218 for complete coverage. Surfaced by PR #218 code review. _(data loss, P2)_
- [x] **Close the review-thread merge race** — PR #205 merged from a review snapshot taken 6 minutes earlier, so a P2 comment posted 20 s before merge was never processed. Closed on 2026-08-17 by enabling GitHub's server-side `required_conversation_resolution` rule and `enforce_admins` for `main`; the existing required status checks and all other protection settings were preserved. The rule now blocks administrator and non-administrator PR merges until every current review conversation is resolved, so the weaker client-side pre-merge re-query was not added. See [ADR 0016](docs/adr/0016-require-resolved-review-conversations.md). Surfaced by the 2026-08-12 retro (T4, T10). _(process, P2)_
- [x] **Plan-vs-spec test enumeration check** — `scripts/validate_plan.py` now extracts every test identifier from a Specification's `## Testing` section and requires exactly one retained, merged, or dropped row in the Plan's Spec Test Disposition table; merged and dropped rows require rationale. Twelve focused tests cover clean acceptance and every declared disposition, classification, exact-byte, ownership, path/symlink/FIFO, duplicate-key, whole-record, fail-closed, and side-effect-free-validation mutation. Governed by `docs/specs/2026-08-17-planning-contract-enforcement-design.md`, ADR 0013, and EC decision `eb3bc2e9-fe02-44db-9a1f-29cea6ef05a0`. Surfaced by the 2026-08-12 retro (T11). _(process, P3)_
- [x] **Build-SHA provenance stamp** — Hatchling stamps wheel and source-distribution artifacts with the checkout Git SHA and tracked-file dirty state, preserving the stamp when a wheel is rebuilt from an unpacked sdist. When an installed `ec doctor` runs inside an EntireContext checkout, it warns on unavailable, dirty, or mismatched provenance and directs the operator to `uv tool install --force .`; direct source execution and consumer repositories are excluded. Verified by artifact, sdist-rebuild, doctor-boundary, module, and checkout-local smoke tests. Governed by `docs/specs/2026-08-16-build-sha-provenance-design.md`, ADR 0011, and EC decision `edfd67be-253f-46a9-93ce-3b41f37e222e`. Surfaced by the 2026-08-12 retro (T8, T14, T15). _(architecture, P3)_
- [x] **Add `@overload` to the `include_warnings` cross-repo functions** — eleven functions in `src/entirecontext/core/cross_repo.py` return `X | tuple[X, list[WarningEntry]]` depending on the `include_warnings` argument, a shape mypy cannot resolve from a literal argument. Four MCP call sites work around it with `cast` (`tools/search.py`, `tools/session.py` ×2, `tools/checkpoint.py`); every future caller will need the same. Fix by declaring `@overload` variants keyed on `Literal[True]` / `Literal[False]`, then removing the casts. Surfaced while lifting the MCP mypy overrides in PR #215. _(type-safety debt, P3)_ Completed in this cycle: 22 overload stubs across the eleven functions, all four casts removed, mypy enforced at zero.
- [x] **Pre-execute plan verification commands at authoring time** — every governed Plan shell fence is now classified as `plan-check` or rationale-bearing `implementation-only`, and verification commands cannot hide inline; checks must begin with `set -euo pipefail`. The repository tool executes exact LF-delimited check blocks through `record`, preserves combined output bytes, and persists Plan/check-owned status/timestamp plus individual and canonical-record hashes through anchored nonblocking/no-follow operations. `validate` rejects missing, stale, tampered, escaping, symlinked, non-regular, unowned, duplicate-key, masked-failure, and status-mismatch cases without execution. Governed by `docs/specs/2026-08-17-planning-contract-enforcement-design.md`, ADR 0013, and EC decision `eb3bc2e9-fe02-44db-9a1f-29cea6ef05a0`. Surfaced by the 2026-08-12 cross-repo-overload retro (T5). _(process, P3)_
- [x] **Decide whether to ship `py.typed`** — deferred until stable status. No external typed consumers exist, alpha semver permits typing surface changes, and the overload contract (ADR 0008) should remain internal-only while evolving. See ADR 0019. Revisit when the package reaches `Development Status :: 5 - Production/Stable`. Surfaced by the 2026-08-12 cross-repo-overload retro (T6); revisit condition recorded in ADR 0008 and ADR 0019. _(architecture, P4)_
- [x] **Persist feature-worktree decisions before loop archival** — `ec decision verify-docs` scans `docs/adr/`, `docs/specs/`, `docs/plans/`, and `ROADMAP.md` for decision UUIDs and verifies each resolves in the local DB. `--promote-from <db-path>` copies missing decisions from a worktree DB before removal. Exit code 0 = all resolved; nonzero = misses remain. Added to Pre-Tag Verification in `docs/RELEASE.md`. EC decision `75a52552-22d9-4751-89c6-ad6cbf622897`. _(decision traceability, P2)_

## v0.17.0 — Worktree Projects + Capture Reach (Shipped 2026-11-04)

v0.16.1 (2026-08-20) was a patch release for `verify-docs` edge cases. v0.17.0 ships the work merged on `main` after it. Maturity at release: 71 (`applied_context_rate` 0.5%, `lesson_reuse_rate` 21%); the injection ON/OFF experiment is in block 3 (ON) with 2/5 qualifying sessions.

- [x] **Git worktrees share one logical project (schema v21)** — linked worktrees use the main worktree's `.entirecontext/`; `ec project merge-worktree` merges legacy per-worktree databases. _(PRs #264, #266)_
- [x] **omp session capture** — an omp extension plugin forwards omp lifecycle events to EntireContext hooks. _(PR #253)_
- [x] **Record-omission and audit fixes** — search, hook, sync export, and hook-lifecycle fixes. _(PRs #249, #252)_
- [x] **uv tool interpreter drift diagnostics** — `ec doctor` reports Python minor-version drift in the tool environment. _(#243, PR #244)_
- [x] **`ec futures assess` model default** — the CLI uses `futures.default_model`, then the backend fallback. _(#261, PR #279)_
- [x] **Install hints keep the `mcp` extra** — every printed install and reinstall hint names the extra; [ADR 0021](docs/adr/0021-keep-mcp-extra-optional.md) keeps `mcp` optional. _(#262, #263, PR #280)_
- [x] **Token-savings experiment** — scripts measure LLM token savings from context injection; SessionStart lesson surfacing now honors `experiment_block`, and injected lessons count in `user_prompt` telemetry. _(PRs #232, #237)_

Retro carry-forward review (2026-08-21 retro):
- [x] **Branch-protection-aware release flow in `docs/RELEASE.md`** — the release commit merges through a PR before the tag.
- [x] **`_FakeMCP` test helper rename** — renamed to `_FakeMCPServer` in `tests/test_contract_sync.py`.
- Carried forward: **Reach maturity 75** → tracked under v0.13.0 **applied_context_rate ≥ 10%**.
- Carried forward: **Decide whether to ship `py.typed`** → deferred by ADR 0019 until stable status (v0.16.0 row).

Carry-forward after v0.17.0 ([retro](docs/retros/2026-11-05-v0170-release-retro.md)):
- [x] **Make Rich-output path assertions independent of wrapping** — `test_init_from_linked_joins_main_project` and `test_worktree_merge::test_absolute_content_path_outside_entirecontext_is_not_linked` now compare whitespace-normalized output, and the init test uses a 400-column console so Rich does not clip the path. Both pass on macOS without `--basetemp`. _(test reliability, P3; completed)_

## v0.18.0 — Local Backends + Signal C Carry-Forwards (Shipped 2026-11-30)

Maturity at release: 71 (`applied_context_rate` 0.4%, 8/2,094 ended sessions; `lesson_reuse_rate` 21%). The injection ON/OFF experiment is in block 3 (ON) with 3/5 qualifying sessions. The two rows below are the carry-forwards of the [Signal C retro](docs/retros/2026-11-05-signal-c-prompt-ranking-retro.md).

- [x] **Check that each retained Spec test exists** — `scripts/validate_plan.py validate` now fails when a `retained` or `merged` Plan test has no matching definition under `tests/`. Replayed on the tree before #294, it reports the missing `test_two_pass_semantic_candidate_surfaces_on_next_prompt`. (#302)

- [x] **Successor-chain resolution ignores `until`** — chain collapse now fetches the terminal successor with the same `since`/`until` filter as the candidates, and drops the chain when the terminal falls outside the window (`chain_terminal_out_of_window`). (#303)

## v0.19.0 — Backend-Call Capture + Plan Contract Fixes (Shipped 2026-12-02)

Maturity at release: 76 (`applied_context_rate` 4.0%, 8/199 ended sessions; `lesson_reuse_rate` 22%). The rate rose from 0.4% because EC's own backend calls no longer count as sessions; the numerator is unchanged at 8. The injection ON/OFF experiment is still in block 3 (ON) with 3/5 qualifying sessions. The rows below are the carry-forwards of the [v0.18.0 release retro](docs/retros/2026-11-30-v0180-release-retro.md) and the [backend-call capture retro](docs/retros/2026-12-01-skip-backend-session-capture-retro.md).

- [x] **Stop capturing EC's own LLM backend sessions** — `CLIBackend` sets `EC_BACKEND_CALL=1` in its child process; `ec hook handle` and Codex notify ingest skip capture when it is set (done-when 1). Schema v22 adds `sessions.backend_call` and marks 1,889 of 2,711 sessions on the 2026-11-30 13:42 UTC snapshot: only-turn sessions with one of the six EC backend prompts plus the `CLIBackend` separator; a test proves a multi-turn session stays unmarked; none deleted (2). The dashboard excludes marked sessions from session-derived counts (3). The `applied_context_rate` denominator fell from 1,936 to 181 on that snapshot, inside the at-most-181 bound, with the numerator unchanged at 8 (4). Decision record: ADR 0024 and an EC decision. Spec `docs/specs/2026-11-30-skip-backend-session-capture-design.md`. _(capture correctness, P2)_

- [x] **Pin console width for CLI tests** — at `COLUMNS=40`, 35 tests in 15 files fail (2026-11-30), because they assert on Rich output that wraps. #290 (two files) and #299 (one file) each added a file-local fix, and the defect came back in #299's first CI run. Done when `tests/conftest.py` pins a wide console for `CliRunner` and `COLUMNS=40 uv run pytest -q` reports 0 failed. `tests/conftest.py` now sets `COLUMNS=200` and `LINES=50` in `pytest_configure`, before any CLI module creates its console. On 2026-12-01, `COLUMNS=40 uv run pytest -q` went from 33 failed to 0 failed, and `TERM=dumb` with `COLUMNS=40` also gives 0 failed. _(test reliability, P3)_

- [x] **`validate_plan.py` rejects `file.py::test` identifiers** — `_plan_test_exists` (`scripts/validate_plan.py:320`) looks for a `def` or `class` for every `::` part, so `test_x.py::test_y` reduces to `py` and fails even when the test exists. `TEST_ID_PATTERN` accepts the form. No current Spec uses it. Done when a path part limits the search to that file, with a test for each identifier form. A leading `.py` part now limits the search to files with that name; `tests/test_validate_plan.py` covers `test`, `Class::test`, `file.py::test`, `file.py::Class::test`, and a test that exists only in another file (#309). _(edge-case, P3)_

- [x] **Run `validate_plan.py validate` automatically, and fix the Plan it rejects** — #302 made `validate` fail when a `retained` or `merged` Plan test does not exist, but no CI job or script runs it; only `AGENTS.md` step 4 asks for it. Run on all seven Plans that have a Spec Test Disposition table, it rejects `docs/plans/2026-09-06-repository-audit.md`: `test_semantic_target` was deleted in #267 (2026-09-26) and replaced by `test_semantic_target_cli`, `test_semantic_target_mcp`, and `test_semantic_target_cross_repo`. `docs/plans/2026-09-08-001-docs-project-decision-policy-plan.md` also fails, because its Specification's Testing section names no tests. Done when CI validates every governed Plan against its Specification, and every governed Plan passes or is explicitly exempted with a reason. `tests/test_validate_plan.py` now finds every Plan with the table (eight on 2026-12-02, not seven: `docs/plans/2026-09-06-full-sync-export.md` was missed) and validates it in the CI `test` jobs. The repository-audit Plan maps the deleted test to its three replacements as `merged`, with re-recorded evidence; the docs-policy Plan is exempt in `EXEMPT_PLANS` (#310). _(process, P2)_

- [x] **Plans with `plan-check` evidence cannot reach `status: done`** — the evidence hashes the whole Plan text, so the retro's frontmatter flip of `docs/plans/2026-11-30-001-fix-skip-backend-session-capture-plan.md` fails `validate_plan.py validate` with `Plan hash mismatch`. The check cannot be re-recorded, because it asserts the pre-implementation state. Done when the Plan hash excludes the `status` and `completed_by` frontmatter fields, with a test, and that Plan is `done`. From the [backend-call capture retro](docs/retros/2026-12-01-skip-backend-session-capture-retro.md). The Plan hash now leaves out the four plan/v1 lifecycle fields (`status`, `completed_by`, `superseded_by`, `body_seal`) in the leading frontmatter only; the two affected evidence files were migrated, and that Plan is `done` with `completed_by` set to the #306 merge commit (ADR 0025, #311). _(process, P3)_

- [x] **`ec doctor` checks the Codex MCP `env_vars` entry** — Codex passes `EC_BACKEND_CALL` to the `entirecontext` MCP server only when `[mcp_servers.entirecontext]` in `~/.codex/config.toml` lists it in `env_vars` (#306). EC does not write or check that entry. Done when `ec doctor` warns when a Codex `entirecontext` entry lacks it, with a test. From the [backend-call capture retro](docs/retros/2026-12-01-skip-backend-session-capture-retro.md). `ec doctor` now warns for an `entirecontext` entry without `EC_BACKEND_CALL` in `env_vars`, for every `--agent` value, and reports an unreadable `~/.codex/config.toml`; `tests/test_project_cmds.py` covers both. _(edge-case, P3)_

## v0.20.0 — Archaeology Yield + Manual Schema Contract (Shipped 2026-12-03)

Maturity at release: 76 (`applied_context_rate` 4.0%, 8/200 sessions with a selection; `lesson_reuse_rate` 22%). The injection ON/OFF experiment is still in block 3 (ON) with 3/5 qualifying sessions. The rows below are the carry-forwards of the [v0.19.0 release retro](docs/retros/2026-12-02-v0190-release-retro.md).

- [x] **Contract test for schema-version mentions in the project manual** — the manual's data-model row said "Schema v14" from 2026-07-06 until the v0.19.0 release, across schema v15–v22. The release bump, a grep, and a Codex release review missed it; CodeRabbit found it on #313. `tests/test_contract_sync.py` checks `SCHEMA_VERSION` only against the CHANGELOG. Done when a contract test checks every current-schema mention in `docs/entirecontext-project-manual.md` against `SCHEMA_VERSION`, fails if any such mention is stale, and passes with the current manual; historical migration references stay valid. `test_schema_version_in_manual` now checks the four current mentions (lines 82, 436, 961, 966) and fails on any other version; `test_manual_schema_mentions_skip_migration_references` shows that migration file names and "migration vNN" do not match. _(process, P3)_

- [x] **Archaeology yield depends on a 60-day outcome boost** — archaeology drafts start at 0.25 and gain at most 0.40, and `min_confidence` is 0.35. The stored `confidence_breakdown` of the 138 July candidates shows 124 with both full dedup penalties (0.25 vs decisions, 0.15 vs pending candidates). They passed only through the +0.10 accepted-outcome boost, which needs accepted outcomes on the draft's files within 60 days, and ended at exactly 0.35. The 2026-12-02 run's 157 commits gave 1 candidate (0.65 − 0.25, no boost). Not measured: the per-draft scores of that run, which `ec archaeologize` does not store for dropped drafts. A separate scoring-only probe of #311 and #312 gave 5 drafts at 0.15–0.25, each with both full penalties and without the outcome step. `dedup()` gives a top score of 1.0 only when the FTS ranks differ (equal ranks give 0.5). Done when the run stores or reports each dropped draft's score and penalty, a decision states whether archaeology yield may depend on recent outcomes, and the 157 commits are re-extracted under that rule. Done 2026-12-03: decision `0ec99bc0`, refined by `ea13eb89`, says admission must not depend on the boost. Extraction records each dropped draft in `operation_events` (`decision_candidate_dropped`), with its stored score and the score used for the cutoff. The dedup score is title-word Jaccard against the closest FTS hit, Korean words included, and archaeology admission uses the exact score before the boost (#317). On a copy of the 2026-12-03 database, 40 of 40 existing decision titles still take the full penalty against themselves. Limit: 11 July drafts that were real rewordings of an existing decision (labelled by hand) take 0.06–0.18 against it, so a full-score draft (0.65) that rewords a decision passes, and candidate review must reject it. The 157 commits were re-extracted after their `archaeology_processed` rows were deleted (`ec archaeologize --since 'bf790bc^' --until 6944ff6 --limit 200`). All 157 parsed. They gave 230 new candidates from 88 commits (scores 0.354–0.628, none raised by the boost) and 15 dropped drafts (0.208–0.345). The other 69 commits (44 chore, 16 docs, 9 test, fix or style) added no candidates and no dropped drafts. The 230 include rewordings of earlier candidates, for example `75a343e4` of `e952a8d4`. _(correctness, P2; from the archaeology convergence run)_

## v1.0 — Loop Completes Autonomously

Qualitative gate: the `capture→distill→retrieve→intervene→outcome` loop completes without human intervention and is repeatably observable across sessions.

The last manual bottleneck is **outcome attribution**. Current automation: SessionEnd infers `ignored` for surfaced-but-unacted decisions (config-gated, fully automatic); `ec decision supersede` auto-writes a `replaced` outcome (trigger is manual, recording is automatic); `ec_context_apply` auto-records `accepted` (trigger is manual — the agent or user must call it). Note: `contradicted` staleness auto-promotion exists but is not an outcome path — it changes `staleness_status` after someone manually records a `contradicted` outcome. The gap: no path automatically detects that an agent _followed_ a surfaced decision — `accepted` requires the agent to explicitly call `ec_context_apply`, and `refined` has no automatic path at all.

- [x] **`auto_extract` default true** — CLIBackend unwrap bug fixed (JSON array response), markdown fence stripping added, stale markers cleared, production verification confirmed candidates produced (1 candidate from 3 bundles).
- [x] **Git-evidence-based outcome inference** — shipped in v0.10.0: Layer 1 (file-overlap → accepted) + Layer 2 (new-decision gate + diff pattern → refined/replaced). `contradicted` auto-inference deferred (semantic judgment).
- [x] **Autonomous loop E2E wiring test** — `test_e2e_autonomous_loop.py` proves all five stages complete in-process; Stop hook fallback ensures extraction triggers on sessions without SessionEnd.
- [x] **SessionEnd inference sees real edits** — Cause: the omp bridge sent `Stop` on every model call, so the EC turn closed before the agent edited anything and later tool results were dropped; omp also reports `edit`/`write` in lowercase, and `_collect_session_modified_files` counted every touched file once any edit tool ran. Fixed in schema v24 (ADR 0027): `turns.files_modified` records the repo-relative files that a successful edit or write changed, resolved against the nearest checkout of the same project, and inference reads it; turns from before v24 keep the old rule. The read-A/edit-B negative case is `test_read_a_edit_b_writes_no_row`. The bridge closes an EC turn only before the next prompt, and SessionEnd completes the last one (`docs/deviations/2026-12-04-sessionend-real-edits-turn-completion.md`). A follow-up prompt sent while an earlier prompt waits on a background job takes that job's later edits onto its own turn; they still count for the session (`docs/deviations/2026-12-04-sessionend-real-edits-follow-up-during-wake.md`). Counts that read `files_touched` (dashboard, activation, knowledge graph) rise from the merge date, because omp edit and write paths now reach it. Done when, within 7 days of the merge, one real omp session (its transcript exists) has a decision selection whose `session_end` application and outcome are joined to it as `core/maturity.py` joins them, and a file in that session's `turns.files_modified` is linked to the decision. A session left by omp `/new` or fork gets no SessionEnd and cannot count. Done: omp session `01a2463d` (2026-12-05 12:45 to 2026-12-07 02:48 UTC, transcript kept) has 6 `session_end` applications on its decision selections, with 4 outcomes joined. For 4 of the 6 decisions, a path in that session's `turns.files_modified` matches a `decision_files` path (`src/entirecontext/db/connection.py`, `db/__init__.py`, `hooks/turn_capture.py`), checked on 2026-12-18 with a `json_each` join. _(found during PR #323; `docs/deviations/2026-12-03-stable-gate-review-fixes.md`)_
- [x] **Apply derived-path exclusions to `files_touched`** — PR #326 drops an edit from `files_modified` when any derived form of its path (symlink target, resolved folder, repo-relative name) matches `capture.exclusions.file_patterns`. `files_touched` still checks only the raw input, so an allowed symlink to an excluded file keeps the link's name there, and SessionEnd decision extraction (`core/decision_extraction.py`) reads it. Decide whether to filter at capture or in extraction, and account for the other `files_touched` readers (search, activation, dashboard). Found by CodeRabbit on the PR #326 retro PR #332. Fixed at capture: `on_tool_use` checks every derived form before it writes `files_touched`, so no reader sees the excluded name, and no reader changes. Rows recorded before the fix are not rewritten. `tests/test_e2e_session_end_edits.py` covers read and edit tools, three pattern forms, and a symlink target outside every checkout.
- [ ] **Alpha → stable status** — flip README badge and pyproject classifier once production observability confirms loop completion across multiple real sessions. The gate is EC decision `47995ee2`, checked on the project (not with `--db FILE`, which measures a file only; ADR 0028) by `ec maturity verify-stable --since 2026-12-03T23:08:09Z` (ADR 0026; the `--since` value is the PR #323 merge time, so only sessions recorded with provenance count): maturity ≥ 75, `applied_context_rate` ≥ 10%, `lesson_reuse_rate` ≥ 20%, 30 independent verdict adjudications, and 5 real sessions in which one retrieval selection links to a `session_end` application and outcome. At the PR #323 retro it exits 1: `applied_context_rate` 4.0%, 0 adjudications, 0 qualifying sessions (maturity 76 and `lesson_reuse_rate` 22% pass). The session threshold also needs the row above. The hooks ran the installed `ec` 0.20.0 until it was reinstalled from `main` at about 2026-12-03T23:17Z (the installed `schema.py` modification time). Automatic rows that the old `ec` wrote in that interval are `manual` and cannot qualify. A session that started in that interval can still qualify if its SessionEnd ran after the reinstall.

## Hardening Backlog

Structural debt outside the "decision memory depth" wedge. The three items previously listed here (`confirm_candidate` atomicity, `LEGACY_TRANSACTION_CONTROL`, review-bot noise) have been absorbed into v0.5.0 — see S1, S2, S4 above. New items go here as they are surfaced.

All PR #205 carry-forwards are registered under v0.16.0 above.


- [x] **Lift the `entirecontext.mcp.*` mypy overrides** — all nine MCP modules sat under `ignore_errors = true`, hiding 127 errors across 2,261 lines. Removed in three stages: annotate `runtime.py` (127 → 106), replace the `resolve_repo` tuple-plus-error-payload shape with a raising `open_repo` (106 → 48, since 60 errors traced to the unnarrowable `Connection | None`), then annotate the remaining modules (48 → 0). `mypy src/entirecontext/` now enforces the whole package in CI. ADR 0002's override list is nine entries shorter. Surfaced by review on PR #212.

- [x] **Migrate MCP server to SDK 2.0** — `FastMCP` → `MCPServer` import migration completed; pin relaxed to `mcp>=2.0.0,<3`. _(dependency, P3; carry-forward from PR #228, ADR 0017 → superseded by ADR 0018)_

- [x] **`distill_lessons` emits duplicate Markdown headings** — every `LESSONS.md` heading came from `impact_summary` alone, so repeated summaries (`Auto-assessed checkpoint` ×7, identical `chore(deps)` bumps) collided and all but the first anchor became unreachable. Fixed by appending the short assessment ID to the heading; `test_distill_lessons_headings_are_unique_per_assessment` guards it. No markdownlint config or CI step was added — the unit test is the enforcement point. Surfaced by CodeRabbit review on PR #206.

- [x] **`get_lessons` flat recency window evicts every expand/narrow lesson** — `src/entirecontext/core/futures.py:142-148` selects `WHERE feedback IS NOT NULL ORDER BY created_at DESC LIMIT ?` with no verdict stratification, so a run of routine neutral assessments evicts the option-shaping lessons the document exists to carry. Measured on the 2026-08-13 regeneration: 50 entries → Expand 1 of 22 surviving, Neutral 49; narrow is absent from the corpus entirely (0 rows), so its missing section is corpus truth rather than eviction. The refresh is self-reinforcing: each assessment *of* the regenerated artifact adds another neutral row that evicts one more expand lesson (assessments `ddcf264d`, `bbd6b204`, `b1302519`, `2a7c4bcd` all report the same collapse). Fixed by reserving a bounded floor *per verdict*, capped at half the total cap, then filling the remaining slots by global recency; `distill_lessons`' section order and empty-section skip are unchanged. Config key `futures.lessons_min_per_verdict` (default 5); 0 restores pure recency. Regenerated 2026-08-15: Expand section 1 -> 5 entries, selection now expand 5 / neutral 45. Surfaced by the repository's own `ec futures distill` dogfooding output, not by review. _(correctness, P2)_

- [x] **Measure the stable gate on a database copy without manual edits** — `ec maturity verify-stable --repo` finds a project only when a `projects` row names that exact path, and it migrates the database it opens. So a backup copy in another directory exits 2 unless its project row is retargeted first (`UPDATE projects SET repo_path = '<copy path>' WHERE name = 'entirecontext'`, verified on 2026-12-03: exit 1 with the expected failures, live database untouched), and running it on the live checkout migrates that database. Done when a documented flag or command measures a copy read-only without editing it. Done: `ec maturity verify-stable --db FILE` opens the file read-only and migrates an in-memory copy. _(edge-case, P3; carry-forward from PR #323 retro)_

- [x] **v23 migration rolls back on a failed version insert** — `test_v23_rolls_back_when_version_insert_fails` forces the `schema_version` insert to abort and checks that neither provenance column nor either adjudication table remains. Removing the per-version transaction in `apply_migrations` makes it fail. _(carry-forward from PR #323 review, resolved in the PR that registered it)_

## Later

- [x] **Sharpen product messaging around decision memory** — the PyPI summary, `ec --help`, the package docstring and `CLAUDE.md` said "time-travel searchable agent memory" after README moved to decision memory. Done when the five lines that describe the product (README, `pyproject.toml`, `CLAUDE.md`, the package docstring, `ec --help`) use one tagline and a test fails if one drifts, and the README Quick Start shows the decision loop in commands that run as written. Done: all five say "Git-anchored decision memory for coding agents", checked by `test_product_description_matches_readme` in `tests/test_contract_sync.py`. Quick Start steps 4–5 record a decision, link it to a file, and get it back by file and by keyword. Step 7 turns on `decisions.surface_on_tool_use` and reads the file the `PostToolUse` hook writes after an edit of the linked file. Writing new copy was out of scope.

- [ ] **Team-scoped decisions** — still open after the 2026-11-05 roadmap pass: visibility scope needs a schema change and a public data contract, so it needs its own spec and ADR.
  - Same decision model as personal, with repo-wide or org-wide visibility
  - EC handles surfacing only; enforcement is out of scope (CI/linter/review bot territory)
  - Capture recurring team preferences and architectural constraints as decisions, not policies

- [x] **Signal C prompt-time ranking** — carry-forward from v0.8.0 Signal C. `[decisions] auto_embed` defaults to true since v0.9.0, so decision creation through the CLI and MCP tries to write a decision embedding; the attempt needs the optional `semantic` extra and ignores errors. `semantic_search_decisions()` (`core/embedding.py`) has no caller in `src/`, and `core/decision_prompt_surfacing.py` ranks without semantic similarity. Connect the signal to prompt-time ranking (the deferred 2-pass async design: background ranking feeding the next prompt, SessionStart pre-warm), or close it as won't-fix and stop the unused embedding work. Measure the retrieval hit-rate change before semantic ranking becomes a default. _(carry-forward, P3)_ Done 2026-11-05: opt-in two-pass signal (`[decisions.semantic] enabled = false` by default, [ADR 0022](docs/adr/0022-opt-in-two-pass-semantic-decision-ranking.md)). The [offline benchmark](docs/perf/2026-11-05-signal-c-benchmark.md) measured hit@5 0.184 → 0.405 on 185 prompts that do not name their labeled files. SessionStart pre-warm was left out of scope (spec non-goal): one exclusive worker processes a burst of prompts after a single model load. A default change needs a separate decision.

- [x] **Decision file rename tracking** — schema v19 persists committed Git rename lineage and a per-repository synchronization watermark; schema v20 persists explicit per-decision path suppressions. `SessionStart` scans only newly reachable commits after the first history scan, materializes destination links transitively into `decision_files`, and leaves historical links intact. A successful file unlink survives replay until an explicit relink, so exact lookup, ranking, outcomes, and stale checks retain their existing contracts without reversing user intent.

## Done Foundations

- [x] Capture hooks, checkpoints, rewind, and attribution
- [x] Hybrid search, AST search, graph/dashboard tooling, and MCP exposure
- [x] Futures assessments, typed relationships, feedback, lessons, and trend analysis
- [x] Async workers, filtering, export, consolidation, and cross-repo support
- [x] Sync merge/retry policy and shadow-branch conflict handling (spec §6.3, v0.2.0)

## Exploration

Most items below were evaluated in the 2026-04-27 ideation session ([docs/ideation/2026-04-27-product-roadmap-ideation.md](docs/ideation/2026-04-27-product-roadmap-ideation.md)) and promoted to concrete candidates. Items marked "moved from v0.6.0" were initially proposed for the breaking track but fall outside the outcome-lifecycle scope defined in `docs/brainstorms/v0-6-0-roadmap-plan.md`. Items added after that session cite their own provenance inline.

_v0.12.0 priority evaluation (2026-07-07, historical):_ corpus=122 decisions (9% with file links), maturity=61 (intervene=5, usage-driven), experiment=plumbing only (2/5 qualifying). **Next candidate: Git Archaeology** — directly addresses the 91% file-link gap that limits PDI signal coverage. Git Archaeology shipped in v0.13.0.

- **~~Temporal Query Language (TQL)~~** — ✅ **Merged 2026-07-13 (PR #193); released in v0.16.0 (2026-08-20).** `--since`/`--until` filters (git refs + ISO dates) on `ec search`, `ec decision search`, `ec decision list` CLI commands and `ec_search`, `ec_decision_search`, `ec_decision_list`, `ec_decision_related` MCP tools. `core/tql.py` provides `resolve_temporal_ref` (git ref → UTC) and `apply_temporal_filters` (datetime()-normalized WHERE injection). Decisions filter on `created_at` (point-in-time existence semantics).

- ~~**`ec blame` — Decision-Annotated Git Blame**~~ — ✅ **Shipped in v0.15.0 (released with v0.16.0, 2026-08-20).** `ec blame <file> [line]` traverses `decision_commits` → `decision_checkpoints` → decision records to answer "why does this code exist?" with rationale and rejected alternatives. Plan reference: `docs/brainstorms/ec-blame-decision-annotated.md`.

- ~~**Retroactive Git Archaeology (`ec archaeologize`)**~~ — ✅ **Shipped in v0.13.0 (2026-07-12)**; self-archaeology of this repository followed in v0.15.0. `git log --patch` + merged PR bodies run through the existing extraction pipeline to bootstrap a `source:archaeology` decision corpus. Plan reference: `docs/brainstorms/retroactive-git-archaeology.md`.

- **Alive Session Memory (Rolling WAL Capture)** — `PostToolUse` writes turn content to append-only JSONL shard immediately; `core/async_worker.py` background thread consolidates on a 30-second rolling window. Makes EC crash-safe for long-running CI and agentic tasks. _(Confidence 83%, Medium complexity)_ Plan reference: `docs/brainstorms/alive-session-memory.md`. _Priority: Medium — valuable for capture dimension but doesn't address file-link or intervene bottlenecks._

- **Pre-Compaction Session Snapshot (`PreCompact` hook)** — add a sixth Claude Code hook (`PreCompact`) that captures a compact working-state snapshot (in-flight files from recent turns + uncommitted diff paths + latest checkpoint SHA + open decision intent) just before context compaction, then replays it through the existing SessionStart reactivation path so the post-compaction agent does not lose its place. Unlike a generic transcript dump, the snapshot is anchored to git state and persists as durable memory, not just resume scratch. Pairs with — and may subsume part of — Alive Session Memory: rolling WAL handles crash-safety, `PreCompact` handles the compaction boundary specifically. _(Confidence 80%, Medium complexity)_ Inspired by the [context-mode](https://github.com/mksglu/context-mode) review (2026-06-05). Plan reference: TBD. _Priority: Low — overlaps Alive Session Memory; sequence together._

- ~~**Agent Learning Report (After-Action Digest)**~~ — absorbed into v0.8.0 as AAR (SessionEnd safety net + structured digest).

- **Decision Conflict Flagging** — on new decision write, `fts_decisions` keyword-overlap check surfaces flagged pairs as `decision_candidates` for human review via `ec review` queue. Does NOT auto-generate `contradicted` outcomes — keyword co-occurrence ≠ semantic contradiction; auto-write would corrupt F2 penalty scoring. _(Confidence 78%, Medium complexity; moved from v0.6.0 — out of scope for outcome lifecycle track)_ Plan reference: `docs/brainstorms/decision-conflict-flagging.md`. _Priority: Low — corpus too thin (122) for useful conflict detection._

- **Retrieval Quality Micro-Ranking** — sharpen decision/turn retrieval relevance (not breadth) with three composable techniques layered onto the existing `hybrid_search` path: (a) **fuzzy query correction** — Levenshtein-bounded term repair before re-search so `kuberntes` still finds `kubernetes`; (b) **proximity reranking** — boost results where multi-term query tokens appear adjacent over those where they are scattered; (c) **smart snippets** — extract context around the FTS5 match offset instead of head-truncating. Directly reinforces the stated "retrieval quality before breadth" priority (see Non-Goals). _(Confidence 82%, Medium complexity)_ Inspired by the [context-mode](https://github.com/mksglu/context-mode) review (2026-06-05). Plan reference: TBD. _Priority: Medium — useful for retrieval precision but file-link gap is bigger bottleneck._

- **Decision packs by area** — reusable memory bundles for domains like sync, testing, or search (original exploration item; Decision Keystone Detection is a prerequisite for intelligent pack assembly) _Priority: Low — prerequisite (Decision Keystone Detection) not built._

- **Human-in-the-loop correction UX** — fast review of extracted decisions and stale lessons via `ec review` interactive HITL queue (original exploration item) _Priority: Medium — useful for corpus quality improvement._

- ~~**Hypothesis Validation: Automated Block Flip**~~ — shipped in v0.11.0. Plan reference: `docs/brainstorms/hypothesis-validation-framework.md`.

## Non-Goals

- Becoming a generic knowledge management system
- Expanding dashboard or graph breadth before retrieval quality improves
- Storing more raw transcripts without better distillation
- Adding platform surface area that does not reinforce the decision-memory loop
- **Policy enforcement / governance / ACL** — EC surfaces decisions, it does not enforce them. This holds at team and company scale. Enforcement belongs to CI, linters, and review bots
- **Agent behavior analysis / monitoring platform** — EC records outcomes via git evidence (outcome _attribution_), it does not judge agent behavior
- **Code generation or change suggestion** — EC surfaces past decisions for context, it does not prescribe what to do
- **Agent-to-agent communication / coordination layer** — EC is single-agent memory with optional cross-repo visibility, not a message bus

## References

- [Agent Memory Landscape Research](docs/research/agent-memory-landscape.md)
