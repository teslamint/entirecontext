# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Schema v23 records where each context application and decision outcome came from: `manual`, `session_end`, `backfill`, or `system`. CLI and MCP writes are always `manual`, whatever the note says. Rows recorded before v23 are `manual`. See ADR 0026.
- `ec maturity verify-stable --since ISO --evidence-out PATH` checks the stable-status gate from database rows: maturity 75, `applied_context_rate` 10%, `lesson_reuse_rate` 20%, 30 independent verdict adjudications, and 5 real sessions that complete the loop with automatic rows. It writes `stable-gate/v1` JSON and exits 1 while any threshold fails.
- `ec maturity verify-stable --db FILE` measures a database copy read-only: it migrates an in-memory copy, needs no `projects` row for the file's path, and leaves the file's contents unchanged. Before, a backup copy in another directory needed a hand-edited `projects` row, and the command migrated the database it opened.
- `ec checkpoint verdict-sample` and `ec checkpoint verdict-adjudicate` record blinded, independent verdicts for rule-based assessments. `ec checkpoint assess-accuracy` reports their count and agreement.

### Fixed

- With `decisions.surface_on_tool_use` on, an edit now surfaces the decisions linked to its file when the agent sends an absolute path, as Claude Code does. Before, only a repo-relative path matched, so the feature found nothing in real agent sessions. A decision linked by an absolute path still matches. An edit surfaces nothing when `capture.exclusions.file_patterns` matches its raw path, its symlink target, or any path it is looked up by, and it then removes the session's `decisions-context-tooluse-<session>.md`, as an edit with no linked decision already did. Before, an excluded edit left the previous edit's file in place.
- `ec checkpoint verdict-sample` no longer draws an assessment that has neither a commit subject nor a diff summary. Before, a 30-item sample from the project database held 9 to 13 such items, which an adjudicator could only guess as `neutral`.
- SessionEnd inference now sees omp edits and counts only the files a turn changed. Before, omp edits were never recorded, so omp sessions wrote no `session_end` application or outcome. Schema v24 adds `turns.files_modified`, filled by successful edit and write tools (any letter case) with repo-relative paths, so a file the agent only read no longer counts as modified, and an edit in a linked worktree matches the decision's file. Turns recorded before v24 keep the old rule. See ADR 0027.
- An omp turn now completes at the next prompt, not at the end of each model call, and SessionEnd completes the last one. A background wake or a tool result that arrives after `turn_end` therefore keeps its turn instead of vanishing, an edit or write reports the path it really wrote (`details.path`, `perFileResults` or `resolvedPath`; a URL target carries no path) and whether it failed, and a revived subagent announcement sends no hook. See `docs/deviations/2026-12-04-sessionend-real-edits-turn-completion.md`. A follow-up prompt sent while an earlier prompt waits on a background job takes that job's later edits onto its own turn; they still count for the session.
- `capture.exclusions.file_patterns` now drops a `turns.files_touched` path when any form of it matches, as it already did for `files_modified`: the raw input, the resolved absolute path, the symlink target, or the repository-relative path. Before, `files_touched` checked only the raw input, so a symlink to an excluded file kept the symlink's name there, and decision extraction, search, activation and the dashboard read it. Rows recorded before this release are not changed. (#335)
- Counts that read `turns.files_touched` (dashboard, activation, knowledge graph) rise for omp sessions from this release, because omp edit and write paths now reach the column. Compare across this release with care. More omp sessions also pass the decision-extraction gate, which needs turns with `files_touched`, so with `auto_extract` on more extraction model calls run.

## [0.20.0] - 2026-12-03

Archaeology yield no longer depends on the run date, dropped extraction drafts are recorded, and a contract test keeps the project manual's schema version current. Dogfooding maturity at release: 76/100 (`applied_context_rate` 4.0%, `lesson_reuse_rate` 22%).

### Added

- `tests/test_contract_sync.py` checks every current-schema mention in `docs/entirecontext-project-manual.md` against `SCHEMA_VERSION`. Before, only the CHANGELOG was checked, and a "Schema v14" row stayed in the manual across schema v15–v22. (#315)
- Decision extraction now records each draft it drops below `min_confidence` as an `operation_events` row (`operation_name = 'decision_candidate_dropped'`, phase = source type). The row holds the title, source, stored score, the score used for the cutoff, the threshold, and the full score breakdown, so a low candidate yield can be explained after the run.

### Fixed

- The duplicate penalty in decision extraction now scales with how alike the titles are. Before, the closest of several FTS matches scored 1.0 whenever their ranks differed, however weak the overlap, so most new drafts took the full penalty in a large decision corpus. The score is now the title-word overlap (Jaccard) with the closest match, and Korean words count. An identical title still takes the full penalty. A reworded duplicate usually takes only part of it, so a well-formed draft that rewords an existing decision can pass the cutoff; title words alone cannot tell such a draft from an unrelated one, so candidate review must catch it.
- An archaeology draft must pass `min_confidence` without the accepted-outcome boost. That boost counts outcomes from the 60 days before the run, so it made the result depend on the run date. The boost still raises the stored score of a draft that passes.
- `ec decision update` changes only the fields you pass. Before, an omitted `--title`, `--rationale` or `--scope` was written as empty, so passing one option failed with `NOT NULL constraint failed: decisions.title`, and passing only `--title` cleared the rationale and scope.

## [0.19.0] - 2026-12-02

EC's own LLM backend calls are no longer captured as sessions, `ec doctor` checks the Codex MCP setting this needs, and Plan validation runs in CI. Dogfooding maturity at release: 76/100 (`applied_context_rate` 4.0%, `lesson_reuse_rate` 22%).

### Added

- `ec doctor` warns when the `[mcp_servers.entirecontext]` entry in `~/.codex/config.toml` does not list `EC_BACKEND_CALL` in `env_vars`. Without it, EC MCP tools that a Codex backend call uses record rows against the user's open session. The check runs for every `--agent` value, because the MCP entry is separate from Codex capture. `ec doctor` also reports a `~/.codex/config.toml` that it cannot read, instead of stopping with a traceback. (#312)

### Fixed

- EC no longer records its own LLM backend calls as sessions. Before, the Claude CLI and Codex CLI calls for assessments, decision extraction, and intent summaries ran this repository's hooks, so each call became a one-turn session. `CLIBackend` now sets `EC_BACKEND_CALL=1` in the child process, and the hooks skip capture when it is set. Codex notify still forwards the event to the upstream notify command. Such a call owns no session. Searches, selections, context applications, and decision outcomes it records through the CLI or an MCP tool are stored with no session, even when the call passes a session ID; `ec checkpoint create` and `ec event link` refuse to run in it. Codex passes the marker to an MCP server only when its entry lists it: add `env_vars = ["EC_BACKEND_CALL"]` to `[mcp_servers.entirecontext]` in `~/.codex/config.toml`. Schema v22 adds `sessions.backend_call` and marks the existing backend-call sessions. A session is marked when its only turn starts with one of the six EC backend prompts and contains the backend prompt separator. No row is deleted.
- `scripts/validate_plan.py validate` accepts a Plan test named as `file.py::test` or `file.py::Class::test`. Before, it searched for a `def` or `class` named `py` and reported the test as missing. Now the file name limits the search to files with that name under `tests/`. (#309)
- The test suite now runs `scripts/validate_plan.py validate` on every Plan that has a Spec Test Disposition table, so CI fails when a governed Plan names a test that no longer exists. `docs/plans/2026-09-06-repository-audit.md` maps `test_semantic_target` to the three tests that replaced it in #267. The docs-only project decision policy Plan is exempt, because its Specification names checks, not tests. (#310)
- A Plan with `plan-check` evidence can now move to `status: done` or `superseded` without a new recording. The Plan hash in the evidence leaves out the plan/v1 lifecycle fields `status`, `completed_by`, `superseded_by`, and `body_seal` in the leading frontmatter. Before, any of these edits failed `validate_plan.py validate` with `Plan hash mismatch`, and a check that asserts the pre-implementation state could not be recorded again. The two existing evidence files with frontmatter Plans were migrated to the new hash. (#311)

## [0.18.0] - 2026-11-30

Batched and local-model enrichment, an opt-in semantic signal for prompt-time decision injection, and Plan-validation and decision-ranking fixes. Dogfooding maturity at release: 71/100 (`applied_context_rate` 0.4%, `lesson_reuse_rate` 21%).

### Added

- Opt-in semantic signal for prompt-time decision injection (`[decisions.semantic] enabled = false` by default). When enabled, a background worker scores decisions against each prompt, and the next prompt in the session uses those scores to add and boost decisions. Requires the `semantic` extra; any failure falls back to the existing ranking. An offline benchmark script (`scripts/experiments/semantic_ranking_benchmark.py`) measures the effect. (#293)
- Opt-in `omlx` backend for futures assessments and enrichment (`--backend omlx --model MODEL_ID`). It sends requests to a local OpenAI-compatible server at `OMLX_BASE_URL` (default `http://127.0.0.1:8000/v1`). It accepts only numeric loopback HTTP with an explicit port, and it sends no proxy requests or redirects. Enrichment requests include a strict JSON schema for the response. Existing defaults do not change. (#300)

### Fixed

- `ec futures enrich-backlog` sends up to five assessments from one repository in one model request, with at most two requests per repository per run. It accepts repeated `--repo` flags. Oversized assessments are reported as deferred and no longer block smaller rows behind them. `futures.assess_enrich_on_session_end = false` stops automatic session-end enrichment workers. (#299)
- Background enrichment no longer lets several workers send the same assessment to the LLM backend. Worker launches take a lock, `ec futures enrich-backlog` claims each row and re-checks it before the call, and failed rows wait for an increasing backoff before the next attempt. (#288)
- The plain `uv run pytest -q` gate passes on macOS again: two CLI tests no longer fail when Rich wraps the long default temporary path. (#290)
- Archaeology now resolves exact file paths from Git C-style quoted patch paths, including escaped quotes, backslashes, control characters, and octal UTF-8 bytes. (#291)
- Decision ranking with `since`/`until` no longer returns a replacement decision created outside that window. When a superseded decision in the window points to a replacement outside it, ranking drops that chain. This applies to MCP, CLI, and TQL callers. (#303)

### Changed

- The `ollama` and `omlx` backends now share one local OpenAI-compatible backend. `ollama` sends requests to `http://127.0.0.1:11434/v1/chat/completions` instead of `http://localhost:11434/api/chat`. It now has the same limits as `omlx`: numeric loopback only, no proxies or redirects, a 120-second timeout, and a 1 MiB response cap. Batch enrichment sends a strict JSON schema to both backends. (#301)
- `scripts/validate_plan.py validate` now fails when a test named as `retained` or `merged` in a Plan's Spec Test Disposition table has no matching `def` or `class` in a Python file under `tests/`. `record` does not check this, because the tests are written after the Plan is approved. (#302)

### Documented

- `ROADMAP.md` states why five items stay open after the 2026-11-05 roadmap pass, with remeasured `applied_context_rate` and archaeology counts. (#292)

## [0.17.0] - 2026-11-04

Git worktrees as one logical project, agent guidance injection, omp capture, full sync export, and install-hint fixes. Dogfooding maturity at release: 71/100 (`applied_context_rate` 0.5%, `lesson_reuse_rate` 21%).

### Added

- **`ec project merge-worktree <path>`** — merges a legacy per-worktree database (`<linked-worktree>/.entirecontext/db/local.db`, schema v20 or v21) into the canonical project database. Without `--apply`, the command runs the merge in a transaction, rolls it back and copies no files. With `--apply`, it first writes SQLite backup-API snapshots of the source and canonical databases to `.entirecontext/backups/`. Then it copies `content/` files with an md5 check and merges all rows in one transaction. If a content file is missing, has a bad md5, conflicts with a canonical file or is outside `.entirecontext/`, the turn keeps its `turns` row but gets no `turn_content` row. The report lists these turns. Merged sessions get the canonical `project_id` and the `workspace_root`, `worktree_git_dir` and `git_branch` of the worktree. The command does not overwrite a row whose id exists with different values. It reports the row as divergent. It reports unique-constraint conflicts as collisions. The FTS triggers update the indexes, and the command runs an FTS integrity check before the commit. After a successful apply, the command removes the stale global `repo_index` row of the worktree. It opens the source database read-only and does not change or delete it.
- **Agent guidance injection** — `ec enable` installs a `SessionStart` hook that injects EntireContext agent guidance when the Git root has `.entirecontext/`. The hook files go to `~/.claude/hooks/`. The hook is registered in `~/.claude/settings.json`, and in `~/.codex/hooks.json` for Codex. `ec disable --remove-guidance` removes only EntireContext-managed guidance and keeps sibling hook commands; plain `ec disable` leaves the global guidance in place. (#252, #249)
- **omp session capture** — `integrations/omp/` adds an omp (Oh My Pi) extension. It maps omp lifecycle events to `ec hook handle --type <HookType>` and exposes `ec mcp serve` to omp. `install.sh` links the plugin, and `verify.sh` replays captured payloads through the real hook entry point. (#253)
- **Token-savings measurement** — the four proactive injection channels record `context_injection` operation events with injected token, character, and item counts. `scripts/experiments/token_savings.py` pairs these events with the ON/OFF experiment blocks and reports net saved tokens per session. (#232, #237)

### Changed

- **Git worktrees share one logical project (schema v21)** — EntireContext now finds the project root with `git rev-parse --git-common-dir`. All linked worktrees of a repository use the `.entirecontext/` directory of the main worktree. This directory contains the DB, the config and the content files. Git operations (diffs, HEAD, rewind, sync transport, blame) run in the active workspace. Schema v21 adds `sessions.workspace_root`, `sessions.worktree_git_dir`, `sessions.git_branch` and `projects.git_common_dir`. It also adds `decision_file_lineage_worktree_state`, which keeps one lineage watermark for each worktree. `ec status` shows the logical project and the active workspace in different rows. The current-session lookup prefers the sessions of the active workspace. `ec status`, `ec init` and `ec doctor` find existing per-worktree databases and show them read-only. These commands do not change, copy or symlink these databases. To merge one, use `ec project merge-worktree`. Run `ec enable` again to regenerate `~/.claude/hooks/ec-inject.sh`. The new script also injects guidance in linked worktrees. Bare-repository worktrees, `--separate-git-dir` checkouts and submodules keep one project for each checkout.
- **Every sync exports all supported records** — a successful sync no longer skips records written during an earlier export. Each sync enumerates all sessions, turns, and checkpoints. The last successful export time is kept only for telemetry and automatic-sync debounce. See [ADR 0020](docs/adr/0020-full-sync-export.md). (#252)

### Fixed

- **uv tool interpreter drift diagnostics** — `ec doctor` now reports mismatched configured and active Python minor versions and provides clean uv-managed environment recreation commands. Installation and recovery guidance now avoids mutable Conda interpreter bindings.
- **`ec futures assess` model default** — the CLI no longer sends `gpt-4o-mini` to every backend when `--model` is omitted. It now uses `futures.default_model`, then the backend fallback, the same as `ec_assess_create`. The `github` backend gets `openai/gpt-4o-mini` and the `ollama` backend gets `llama3`. (#261)
- **Install hints keep the `mcp` extra** — `ec doctor` reinstall and interpreter-drift hints now name `'.[mcp]'` for a source checkout and `'entirecontext[mcp]'` otherwise. The missing-SDK hint of `ec mcp serve` lists the package form and the checkout form, not `<repo path>`. Rich no longer reads `[mcp]` and `[semantic]` in printed hints as markup tags, which removed the extra from the shown command. (#262)
- **Semantic search drops matching results** — filters now run before the result limit, so matching records outside the first candidate window are returned. The requested target is kept in CLI, MCP, and cross-repository searches. (#252)
- **Hook lifecycle errors** — resumed sessions reopen, and a failed optional summary lookup no longer stops the hook. (#252)
- **Guidance setup overwrote user configuration** — guidance install and removal keep user-owned and foreign same-named hooks, reject non-object settings and hook entries, and keep managed guidance across upgrades. A Codex-only setup no longer writes Claude settings. (#249)
- **Sync export filtering damaged records** — secret filtering now also covers session titles and summaries, checkpoint `diff_summary`, and values inside checkpoint JSON fields, in addition to turn messages. Dictionary keys are filtered only in `metadata`, so snapshot paths and identifiers stay intact, and colliding redacted metadata keys are retained. (#252, #249)
- **SessionStart lessons ignored the experiment block** — SessionStart lesson surfacing now honors `experiment_block`, and injected lessons count in the `user_prompt` telemetry item count. (#232)

### Documented

- **ADR 0020** — export all supported records on every sync.
- **ADR 0021** — keep the `mcp` extra optional.

## [0.16.1] - 2026-08-20

Patch release: verify-docs gate edge-case hardening.

### Fixed

- **URI encoding for DB paths with special characters** — `open_source_db_readonly` now percent-encodes `#`, `?`, `%` in file paths before passing to SQLite URI mode, preventing silent `mode=ro` loss.
- **Absolute path rejection in doc scanning** — `scan_doc_decision_refs` raises `ValueError` on absolute `--dir`/`--file` paths instead of silently escaping the repo root via `pathlib` join semantics.
- **Broader exception handling for corrupt source DBs** — `_get_source_schema_version` catches `sqlite3.Error` (not just `OperationalError`); CLI `promote_decisions` path catches `sqlite3.Error` for clean user-facing error messages.
- **MCP SDK migration doc correction** — fixed inaccurate claim about `monkeypatch.setattr` silent patching; default `raising=True` raises `AttributeError`.

## [0.16.0] - 2026-08-20

Hook installation correctness, MCP SDK 2.0, self-archaeology + annotated blame, and decision verify-docs gate. Includes all v0.15.0 features (never tagged separately).

### Added

- **Self-archaeology + decision-annotated blame** — `ec archaeologize` bootstraps the repository's decision history from git log patches. `ec blame` annotates file ranges with linked decisions, supporting mixed linked/unlinked ranges, binary-safe porcelain parsing, SHA-1/SHA-256 headers, and abbreviated-link resolution.
- **Temporal Query Language (TQL)** — `--since`/`--until` filters for search commands. Upper bound enforced in local semantic and cross-repo global search paths.
- **`ec init` installs hooks by default** — `ec init` and `ec enable` now install Claude Code hooks during project setup instead of requiring a separate enable step.
- **Decision verify-docs gate** — `ec decision verify-docs` scans `docs/adr/`, `docs/specs/`, `docs/plans/`, and `ROADMAP.md` for decision UUIDs and verifies each resolves in the local DB. `--promote-from` copies missing records from a worktree DB with two-pass insert for self-referential FK safety. Exit 0 = all resolved.
- **MCP SDK 2.0 migration** — `FastMCP` → `MCPServer` import migration; pin relaxed to `mcp>=2.0.0,<3`.
- **Build-SHA provenance** — wheel and source-distribution builds carry the source checkout Git SHA and tracked-file dirty state. `ec doctor` warns when an installed executable is unavailable, dirty, or stale relative to an EntireContext checkout.
- **Executable Plan contracts** — `scripts/validate_plan.py` compares Specification-named tests with explicit Plan dispositions, classifies shell fences with required rationale, and persists byte-preserved output/status evidence with individual and canonical-record hashes.
- **Decision-file rename lineage (schema v19 and v20)** — `SessionStart` records committed Git renames, incrementally materializes transitive destination paths into `decision_files`, and preserves historical path links. Explicit file unlinking suppresses lineage replay until relink.

### Changed

- **Cross-repo `@overload` typing** — 22 overload stubs across 11 `include_warnings` functions, 4 MCP `cast` calls removed. mypy resolves literal argument types without workarounds.
- **MCP package fully typed** — all 9 `ignore_errors = true` mypy overrides lifted across the `entirecontext.mcp` package. `resolve_repo` replaced with raising `open_repo`.
- **Verdict-balanced lesson selection** — `get_lessons`, CLI, MCP, and distillation reserve a bounded per-verdict floor before global-recency top-up. Configure `futures.lessons_min_per_verdict` (default `5`); `0` restores pure recency.
- **Lesson-selection query index (schema v18)** — ordered partial index for feedback-bearing assessments keeps verdict-floor selection bounded as assessment history grows.
- **Verdict-balanced assessment enrichment** — candidate batches interleave available rule verdicts before global recency with deterministic timestamp/ID ordering.
- **PR enrichment state transitions** — consolidated into `_ProcessingState.action()` and `resolve_pr_completion()` with `_CommitAction` dataclass.

### Fixed

- **`ec mcp serve` silent success on missing SDK** — previously exited 0 when `mcp` package was not installed; now reports the error and exits nonzero.
- **`_strip_ec_hooks` drops pre-existing empty hook groups** — `ec init`/`ec enable`/`ec disable` no longer discard user-owned matcher entries whose hooks list was already empty.
- **`disable` deletes empty group keys when sibling triggers rewrite** — `else: del hooks[hook_name]` removed keys whose value was `[]` when a sibling group triggered the rewrite path.
- **`distill_lessons` duplicate Markdown headings** — assessment ID appended to heading to prevent anchor collision on repeated `impact_summary` values.
- **Blame SHA lookup complexity** — exact SHA queries batched, abbreviated candidates scanned once per width and filtered before Git resolution.
- **Codex repository hooks** — `ec init --agent codex` and `ec enable --agent codex` now install agent-neutral `post-commit` checkpoint and `pre-push` sync hooks by default.
- **Symmetric disable cleanup** — `ec disable` removes EntireContext Git hooks for Claude, Codex, and both-agent modes. `--remove-mcp` removes only a standard EC stdio form.

### Documented

- **ADR 0019** — `py.typed` marker deferred until stable status.
- **ADR 0018** — MCP SDK 2.0 migration decision (supersedes ADR 0017).
- **ADR 0016** — required resolved review conversations on main.

## [0.14.0] - 2026-07-12

Archaeology carry-forward completion: retryable PR-body enrichment, exact path parsing, and production-scale regression proof.

### Added

- **Retryable PR-body enrichment (schema v17)** — separately tracks durable patch extraction and PR-body completion. A tokenless `--pr-bodies` run preserves useful patch results while a later credentialed run extracts only the missing PR rationale.
- **Explicit PR fetch outcomes** — distinguishes found bodies, conclusive empty/no-PR results, and retryable provider/API failures. Circuit-breaker state persists across batches without marking skipped work complete.
- **Archaeology regression proof** — covers streamed record boundaries, subprocess cleanup, lazy iterator consumption, read-only v16 dry-run compatibility, and `--source archaeology` CLI filtering.

### Fixed

- **Paths containing ` b/`** — semantic patch-header parsing preserves exact paths such as `dir b/name` instead of truncating them at a separator-like substring.
- **Live archaeology progress accounting** — mixed processed, deferred, and skipped work now keeps coherent non-negative counters throughout streaming execution.

### Changed

- **Archaeology retry state (schema v17)** — separately tracks durable patch extraction and PR-body enrichment completion so retryable PR lookups do not replay commit evidence.

## [0.13.1] - 2026-07-12

Archaeology hardening: fixes and performance improvements for the Git Archaeology feature shipped in v0.13.0.

### Added

- **Streaming Popen for `_stream_commits()`** — replaces `subprocess.run()` + full stdout buffering with `subprocess.Popen` streaming. Memory usage stays constant regardless of repo size. Stderr drained via daemon thread to prevent pipe deadlock. Generator cleanup via `try/finally` prevents orphaned git processes.
- **Lazy `archaeologize()` consumption** — `archaeologize()` no longer materializes all commits with `list()`. Counts and processes commits incrementally in a single pass.

### Fixed

- **`decision_commits` linkage on archaeology candidate promotion** — `confirm_candidate()` now links the archaeology candidate's `source_id` (commit SHA) to `decision_commits` when `source_type='archaeology'`. Previously skipped because the linkage path required `checkpoint_id`, which archaeology candidates lack. Hex-length validation (40/64 chars) guards against non-SHA values.
- **`--source` CLI help text** — `ec decision candidates list --source` now documents `archaeology` as a valid value. MCP tool description updated to match.

### Changed

- **Merge commit exclusion** — `_stream_commits()` now passes `--no-merges` to `git log`, skipping merge commit messages (e.g., "Merge pull request #NNN") from the extraction pipeline. Merge commit diffs were already suppressed by git's default `--diff-merges=off`.

## [0.13.0] - 2026-07-12

Git Archaeology: retroactive decision extraction from git history. Carry-forward graduation: all 8 v0.11.0 retro items diagnosed and recorded.

Dogfooding maturity: 61/100 (capture=22, distill=17, retrieve=17, intervene=5).

### Added

- **`archaeology_processed` table + `decision_candidates.source_type` expansion (schema v16)** — foundation for Git Archaeology decision extraction. `archaeology_processed` tracks which commits have been scanned for candidates (`commit_sha`, `candidate_count`, `processed_at`). `decision_candidates.source_type` CHECK now accepts `'archaeology'` alongside the existing `session`/`checkpoint`/`assessment` values. Table rebuild migration (FTS5 triggers dropped/recreated), no data loss.
- **`ec archaeologize` command** — retroactive decision extraction from `git log --patch`. Streams commit history through the existing extraction pipeline to produce `source:archaeology` candidates. Supports `--since`, `--until`, `--limit` (default 100), `--pr-bodies` (GitHub API), `--dry-run` (cost estimate), `--batch-size`. Implicit resume via dedup. Addresses the 91% file-link gap and cold-start adoption barrier.
- **`[decisions.archaeology]` config section** — `enabled`, `batch_size`, `pr_body_fetch` settings.
- **`run_extraction` bundles injection** — optional `bundles` parameter allows external callers to bypass `collect_signals` while sharing the full extraction pipeline.

### Changed

- **ROADMAP v0.11.0 section** — retroactively added (was skipped during v0.11.0 release).
- **ROADMAP v0.12.0 section** — carry-forward graduation scope with diagnostic results.
- **Exploration priorities** — Git Archaeology promoted to next candidate based on 91% file-link gap finding. Automated Block Flip marked shipped.

### Documented

- **intervene 13→5 diagnosis (C1)** — rate dilution confirmed (applied_context_rate=7.6%). Formula correct; usage volume is root cause. Won't-fix.
- **Experiment plumbing verification (C3)** — 44 ranking_snapshots, cron active, block=1 (ON). 7/21 validity analysis deferred to v0.13.0.
- **lesson_reuse_rate (C5)** — surfacing active (45 events), zero lesson-typed applications. Usage absence, not infra bug.
- **Decision corpus (C8)** — 122 decisions, 9% with file links, 91% gap limits PDI file-signal effectiveness.
- **PR #185 skipped P2 (C6)** — 4 snapshot edge-case P2s reviewed, all justified skips (experiment too early).
- **Pre-release checklist (C2)** — first live application of unified checklist from docs/RELEASE.md.

## [0.11.0] - 2026-07-07

Hypothesis validation infrastructure: ranking snapshots for retrieval auditing, experiment block config for ON/OFF crossover experiments, and automated block transition tooling.

### Added

- **`ranking_snapshots` table (schema v15)** — records retrieval ranking inputs (files, diff text, commits, scored candidates, effective limit) per `retrieval_events` row to support the hypothesis validation framework. Additive migration — no data rewrite.
- **Experiment block infrastructure** — `[decisions.injection] experiment_block` config key atomically suppresses all 4 proactive decision surfacing channels for ON/OFF crossover experiment. Block transition script (`scripts/experiments/flip_block.py`) with treatment-independent qualifying gate (total_turns >= 5, no checkpoint requirement).
- **Automated block flip (cron)** — `scripts/experiments/flip_block.py` runs every 30 minutes via cron to auto-flip `experiment_block` when qualifying session threshold is reached. Setup docs in `scripts/experiments/README.md`.

### Fixed

- **Audit sampler path normalization** — file paths and content turn selection in experiment audit sampler now handle edge cases correctly.
- **`flip_block.py` lint** — removed extraneous f-prefix from string without placeholders.

## [0.10.0] - 2026-06-29

The autonomous decision-memory loop (`capture→distill→retrieve→intervene→outcome`) now completes without human intervention. This release ships the full loop gate: auto_extract default-on, CLIBackend fix, Stop hook fallback, and retry cap.

### Added

- **Lesson surfacing: SessionStart** — broad-context surfacing with file-overlap ranking from checkpoint `files_snapshot`. Config gate `capture.surface_lessons_on_start` (default true).
- **Lesson surfacing: PDI** — narrow-context injection into `additionalContext`. Decisions take priority; lessons fill remaining token budget. Timeout-isolated (100ms) to never block decision output.
- **Git-evidence outcome inference: Layer 2** — `refined`/`replaced` classification via new-decision gate + diff pattern analysis. Config gate `decisions.infer_outcome_type` (default true).
- **Auto-apply lesson extension** — lesson/assessment file-overlap detection using checkpoint `files_snapshot` at SessionEnd. Drives `lesson_reuse_rate` for maturity 75.
- **`ec compact`** — storage compaction command: consolidate old turns, remove orphans, vacuum DB. Options: `--execute` (apply changes; default is dry-run), `--retention-days` (consolidate turns older than N days), `--limit` (max turns per run).
- **`auto_extract` default true** — decision candidate extraction runs automatically on SessionEnd and Stop hooks.
- **`ec decision reset-extraction-markers`** — clear stale extraction markers on sessions with zero candidates.
- **Extraction empty-draft warning** — `run_extraction` warns when bundles are collected but zero drafts parsed.
- **Stop hook extraction fallback** — `on_stop` triggers `maybe_extract_decisions` for sessions killed without `/exit`.
- **Extraction retry cap** — `extract_max_attempts` config (default 3) prevents unbounded extraction worker spawns when LLM is unavailable. Source-aware gating: Stop respects the cap, SessionEnd bypasses it.
- **Autonomous loop E2E wiring test** — `test_e2e_autonomous_loop.py` proves all five loop stages complete in-process.

### Fixed

- **CLIBackend JSON array unwrap** — `claude --output-format json` returns a JSON array; previous logic only handled dict envelope.
- **Markdown fence stripping** — `parse_llm_response` strips `` ```json `` fences before JSON parsing.
- **Lifecycle delegation resilience** — SessionEnd delegation moved into `finally` block.
- **compact VACUUM WAL** — VACUUM executes outside WAL mode; execute guard prevents concurrent runs.
- **Codex notify fork loop** — prevent infinite fork loop when codex notify hook re-invokes itself.

### Changed

- **Documentation surface refresh** — README/spec aligned with schema v14, CLI groups, 29-tool MCP surface.
- Performance test threshold: 250ms → 300ms.
- `docs/RELEASE.md` (formerly `.omc/RELEASE_RULE.md`): added Codex review pre-release gate.

## [0.9.3] - 2026-06-09

### Added

- **Dev process conventions** (PR #165) — Conventional Commits CI gate (`amannn/action-semantic-pull-request@v5`), ADR directory with template and bootstrap records, measure-first principle in AGENTS.md, mypy strict with grandfather overrides for 79 legacy modules.
- **Retrospective carry-forward rule** — AGENTS.md policy: retro deferrals must be registered in ROADMAP or explicitly closed. Prevents multi-release drift (v0.9.0 finding).
- **ADR-0003: sessions_ended non-monotonic evaluation** — investigated `codex_ingest.py` `ended_at = NULL` reset. Won't-fix: Codex-only, eventually re-closed by next hook invocation (not timer-based).

### Fixed

- **`__version__` sync** — runtime `__version__` in `__init__.py` was stuck at `0.7.1` since v0.7.1; MCP server startup now advertises the correct version.

### Removed

- **`core/hybrid_search.py` and `core/indexing.py` shim modules** (#27) — all callers migrated to import from `core.search` and `core.embedding` directly.

### Changed

- **`auto_extract` default true deferred to v1.0** — measure-first: 2-month dead code path requires live worker verification before enabling by default.

## [0.9.1] - 2026-06-09

### Fixed

- **`applied_context_rate` session-based formula** — numerator/denominator changed from per-selection counts (`context_applications_with_selection / retrieval_selections_total`, structurally capped at ~6.7%) to per-session counts (`sessions_with_application / sessions_with_selection`). Both queries filter `ended_at IS NOT NULL` (v0.8.1 normalization pattern). Maturity intervene dimension now reachable.

### Changed

- Telemetry output adds `sessions_with_selection` and `sessions_with_application` counters for transparency.

## [0.9.0] - 2026-06-09

### Added

- **SessionEnd auto-apply inference** — on SessionEnd, detects file overlap between surfaced decisions (`decision_files`) and session-modified files (`turns.files_touched`), auto-records `context_application` (type `decision_change`) and `accepted` outcome. Runs before ignored inference to prevent double-marking. Config: `decisions.infer_applied_on_session_end` (default true).
- **`ec session backfill-applied`** — retroactive auto-apply inference for historical ended sessions with retrieval events. Options: `--dry-run` (preview), `--apply` (write).
- **Codex stale cleanup on SessionEnd** — `close_stale_sessions()` now also fires during SessionEnd hook, expanding trigger surface beyond codex notify ingestion.
- **Dashboard _rate metric guard test** — asserts all `_rate` metrics in `compute_dashboard()` output stay in [0, 1] range.
- **Duplicate notify regression test** — guards commit 150faab invariant (duplicate codex notify does not refresh `last_activity_at`).

### Fixed

- **`search_to_selection_rate` semantic bug** — formula changed from `total_selections / total_events` (could exceed 1.0 due to 1:N selection relationship) to `DISTINCT events with ≥1 selection / total_events`, a proper [0, 1] fraction. Maturity scoring threshold (≥0.25) and current score unchanged.

### Changed

- **`[decisions] auto_embed`** — default flipped from `false` to `true`. Decisions are now auto-embedded on creation when `entirecontext[semantic]` is installed. Graceful no-op without the optional dependency.

## [0.8.1] - Measurement Accuracy

### Fixed

- **Codex session auto-close** — `close_stale_sessions()` sets `ended_at = last_activity_at` for codex sessions idle > 60min. Called automatically during codex notify ingestion. Uses optimistic concurrency to avoid clobbering resumed sessions.
- **`retrieval_assisted_session_rate` normalization** — both numerator and denominator now filter on `ended_at IS NOT NULL`, consistent with `checkpoint_coverage_rate`. Previously, 383 codex sessions with `ended_at=NULL` inflated the denominator, and retrieval events in active sessions could inflate the numerator.

### Added

- `ec checkpoint assess-accuracy` — verdict accuracy baseline from LLM enrichment feedback (agree/disagree rate per verdict).
- `close_stale_sessions()` in `core/session.py` — reusable auto-close with optimistic concurrency guard.
- Config: `[capture] codex_session_idle_minutes` (default 60).

## [0.8.0] - 2026-06-07

### Added

- **Auto-assess on checkpoint create** — `auto_assess_checkpoint()` creates a rule-based assessment (expand/narrow/neutral from conventional commit parsing) synchronously on every `ec checkpoint create`. SessionEnd backfills missed checkpoints; SessionStart catches up crashed sessions. 3-tier safety net breaks the three-sprint distill=0 streak.
- **After-Action Report (AAR)** — SessionEnd hook emits a structured JSON summary (`.entirecontext/aar-{session_id}.json`) and human-readable stdout: decisions surfaced, PDI retrieve→intervene delta, assessments created. Config: `[capture] emit_aar` (default true).
- **Signal B: working-file inference** — `rank_decisions_for_prompt()` now includes file paths from recent commits (up to 5) alongside uncommitted diff paths, improving decision relevance when the diff is clean but recent commits touch decision-linked files.
- **Decision embedding foundation (Signal C)** — `_build_decision_embed_text()`, `semantic_search_decisions()`, and decision embedding in `generate_embeddings()` (`source_type='decision'`). Auto-embed on `create_decision()` gated by `[decisions] auto_embed` (default false, requires `entirecontext[semantic]`).
- **Git-evidence feedback** — `apply_git_evidence_feedback()` auto-marks rule-based assessments as `feedback="agree"` when commits exist after the checkpoint. Scoped fallback in `ec futures enrich-backlog`.
- **LLM enrichment** — `enrich_assessment()` upgrades rule-based assessments via `CLIBackend` (`claude -p`). Default backend changed from `openai` to `claude`.

### Changed

- **`[futures] default_backend`** — changed from `"openai"` to `"claude"`.
- **`[futures] assess_enrich`** — new config key (default true) enabling LLM enrichment.
- **`[futures] assess_backfill_window_days`** — new config key (default 7).
- **`[decisions] auto_embed`** — new config key (default false).
- **Dashboard** — `enriched_count` and `enriched_rate` added to assessments section.
- **`launch_worker`** — now passes `cwd=repo_path` to `Popen` so detached workers find the git root.
- **`list_checkpoints`** — added `rowid DESC` tiebreaker to ORDER BY for deterministic ordering.

## [0.7.1] - 2026-06-02

v0.7.1 hardens PDI correctness and activates Signal A — the highest-value missing retrieval signal. File paths from the uncommitted diff now feed into decision ranking, activating the +3.0 `file_exact` weight that was previously unused.

### Added

- **Signal A: diff file-path extraction** (#151) — `rank_decisions_for_prompt()` now parses file paths from `git diff --name-status -M -z HEAD` (rename-aware, NUL-delimited). Deleted files included via `--- a/` path; renames contribute both old and new paths. Ranking and optimization run inside the timeout thread for `inject_timeout_ms` compliance.
- **tiktoken accurate token counting** (#151) — eager module-level `cl100k_base` encoding replaces the byte-count heuristic. Promoted to core dependency since PDI is default-ON. Byte-heuristic fallback retained for import-failure edge cases.

### Changed

- **Per-session `capture_disabled` gate** (#141, #143) — PDI ranking thread now checks per-session `capture_disabled` flag before ranking, mirroring `turn_capture` skip semantics. Gate and ranking share one DB connection (fixes CI double-connection failure and halves production connection count per prompt).
- **PDI timeout architecture** (#141) — `ThreadPoolExecutor` replaced with `threading.Thread(daemon=True)` so a timed-out ranking thread never blocks process exit. Git root resolved once per `UserPromptSubmit` (eliminates double subprocess probe on slow filesystems).
- **`optimize_for_context_budget`** (#141) — title truncation (>80 chars) added as second pass after rationale truncation when still over `max_tokens`.

### Fixed

- **codex-notify stdin blocking** — `sys.stdin.read()` ran unconditionally when argv payload existed, blocking forever on the inherited pipe and accumulating ~450 zombie processes per session. Fixed: skip stdin when argv payload present; fallback uses `select()`+`os.read()` loop with 5s idle / 30s hard timeout.

## [0.7.0] - 2026-05-20

v0.7.0 makes EntireContext proactive: the `UserPromptSubmit` hook now injects the top-k most relevant decisions directly into Claude Code's context on every prompt turn. Three debt items are also closed: `ended_at NULL` backfill CLI (B1), `unverified_changes.patch` removal (B3), and `accepted_boost` confidence scoring (B2).

**Breaking change (default-on)**: `[decisions.injection] inject_on_user_prompt = true` is the default. Operators who want to disable injection must set it to `false` in `.entirecontext/config.toml`.

### Added

- **Proactive Decision Injection (PDI)** — `UserPromptSubmit` hook synchronously ranks top-k decisions, trims to token budget, and outputs `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "<md>"}}` to stdout. Claude Code injects the markdown into the next turn as a `<system-reminder>` so relevant decisions surface without any agent query.
- **`[decisions.injection]` config section** — `inject_on_user_prompt` (bool, default true), `top_k` (int, default 5), `max_tokens` (int, default 800), `min_confidence` (float, default 0.4), `inject_timeout_ms` (int, default 250).
- **`rank_decisions_for_prompt()`** in `core/decision_prompt_surfacing.py` — pure ranking function (no side effects) reused by both sync PDI path and async fallback worker.
- **`optimize_for_context_budget()`** — min_confidence cut → top_k slice → cumulative token trim (low-score first) → single-entry rationale truncation.
- **`ec session backfill-ended-at`** — CLI to recover sessions with `ended_at IS NULL` from hook miss (5s timeout/SIGKILL). Options: `--dry-run`/`--apply`, `--max-age-hours` (min 1). Uses optimistic concurrency (`AND last_activity_at = ?`) to skip sessions with new activity between SELECT and UPDATE.
- **PDI performance baseline** (`docs/perf/v0-7-0-pdi-baseline.md`) — 100/500/1000-decision p50/p95 gate measurement. p95@1000 = 61.8ms (gate: 250ms). Default ON.
- **Hook contract research** (`docs/research/v0-7-0-hook-contract-spike.md`) — confirmed `additionalContext` appears verbatim in `<system-reminder>` tagged "UserPromptSubmit hook additional context:".

### Changed

- **`accepted_boost` (B2)** — `apply_outcome_feedback_to_confidence` boosts confidence by `accepted_boost_amount` (default 0.10) when: penalty not applied, `scored_total >= 2`, `accepted / scored_total > accepted_boost_threshold` (default 0.6). Closes ec decision `3a1ccb19`.
- **`_coerce_extraction_nonneg_float`** — now also rejects non-finite values (`inf`, `nan`). `accepted_boost_threshold` uses `_coerce_extraction_nonneg_float` (was `_coerce_extraction_float`; negative threshold made boost unconditionally true).
- **`get_memory_db()`** — adds `check_same_thread=False` so in-memory test connections can be passed to worker threads.

### Removed

- **`unverified_changes.patch`** (B3) — duplicate of already-committed docs files (docs/documentation_in_prs_proposal.md, docs/tiered_review_policy_proposal.md).

## [0.6.1] - 2026-05-20

v0.6.1 hardens the rejected-alternatives data shape for decision memory. Legacy string entries are normalized to structured objects; a new `ec decision alternatives` sub-command group provides audit, normalize, and set operations. Extraction prompts now request structured reasons without inventing them.

### Added

- **Rejected-alternative normalization helpers** — `normalize_alternative`, `normalize_rejected_alternatives`, and `audit_rejected_alternatives` in `core/decisions.py`. Accepts legacy plain strings and already-structured `{"alternative", "reason"}` dicts; idempotent on structured input. Uses `"Unknown from recorded context"` as the canonical placeholder when no reason is present.
- **`ec decision alternatives audit`** — read-only command listing quality issues (legacy strings, missing reasons, malformed entries) per decision without mutating data.
- **`ec decision alternatives normalize`** — converts legacy string entries to structured form; `--dry-run` previews without writing; exits non-zero if malformed entries block normalization.
- **`ec decision alternatives set`** — replaces a decision's `rejected_alternatives` list with a validated structured JSON array; accepts both string and structured items via the shared normalizer.

### Changed

- **Extraction prompts** — all three source-type prompts (`session`, `checkpoint`, `assessment`) now request `{"alternative": str, "reason": str}` objects and explicitly instruct the model not to invent reasons when the source text provides none.
- **`parse_llm_response`** — normalizes each rejected-alternative entry through the shared `normalize_alternative` helper; malformed entries are dropped silently (not a parse failure).

## [0.6.0] - 2026-05-10

v0.6.0 advances the outcome lifecycle core for decision memory. Database schema v14 widens decision outcome vocabulary, supersession now records replacement feedback, and candidate confirmation records the commit that introduced the promoted decision.

### Added

- **Schema v14 outcome lifecycle** — `decision_outcomes.outcome_type` now accepts `refined` and `replaced` in addition to `accepted`, `ignored`, and `contradicted`. CLI and MCP outcome recording accept all five values, and `decision show`/hook output display the full breakdown so audit output matches stored data.
- **Supersede → replaced auto-linkage** — `supersede_decision` records an atomic `replaced` outcome on the old decision when it is superseded. Re-superseding updates only the auto-generated replacement row, preserving user-authored `replaced` notes and preventing duplicate auto rows.
- **Candidate confirmation commit linkage** — confirmed decision candidates now link the promoted decision to the current commit SHA, preserving the git anchor for decisions created from the candidate pipeline.

### Changed

- **Outcome feedback reporting** — `get_file_outcome_stats` reports non-zero `refined` and `replaced` counts so file-level outcome summaries reflect the expanded schema. Extraction confidence penalties still compute their trigger from scored outcomes only (`accepted`, `ignored`, `contradicted`), so neutral `refined`/`replaced` feedback remains visible without diluting contradicted-history demotion.
- **Dependency lock refresh** — refreshed the lockfile for the current development toolchain, including the Typer dependency update and Hypothesis-based confirmation tests.

## [0.5.0] - 2026-04-27

v0.5.0 closes 3x-deferred correctness debt before adding new feature surface — zero new product features, zero schema changes. Still schema v13.

### Changed

- **Autocommit migration (S2b — closes D.5)** — `db/connection.py:_configure_connection` now sets `conn.autocommit = True` so each DML statement self-commits unless an explicit `with transaction(conn):` boundary is open. The `core/context.py:transaction()` helper is rewritten with a per-connection depth counter (`conn._ec_tx_depth`) replacing the LEGACY-mode `conn.in_transaction` nesting detector, which is unreliable under autocommit. Two plan deviations driven by Python sqlite3 reality: (1) `sqlite3.Connection` is a C type with no `__dict__`, so a new `_ECConnection` subclass is threaded as `factory=` through all three connection factories plus the four direct `sqlite3.connect()` callsites in `core/cross_repo.py`; (2) under `conn.autocommit=True`, `conn.commit()`/`rollback()` are no-ops on transactions opened by explicit `BEGIN IMMEDIATE`, so the helper now issues `conn.execute("COMMIT")`/`("ROLLBACK")`. `tests/test_transaction_helper.py` rewritten to behavioral assertions on the depth counter; `tests/test_decisions_core.py`'s 6 `in_transaction` sites updated (4 assertion conversions, 2 manual-`BEGIN IMMEDIATE` sites coordinated with `_ec_tx_depth`-bracketing and `execute("ROLLBACK")`). `core/ast_index.py:index_file_ast` (DELETE + INSERT-loop multi-DML, missed by S2a's audit) is now wrapped in `with transaction(conn):` to preserve atomicity under autocommit, with a regression test in `tests/test_ast_index.py::TestIndexFileAstAtomicity`. The `core/telemetry.py` `record_retrieval_event(commit=...)`/`record_retrieval_selection(commit=...)` parameters introduced in v0.3.0 are removed — under autocommit the deferral they expressed is a semantic lie, and the three production callers (`core/decision_prompt_surfacing.py`, `hooks/decision_hooks.py` ×2) now wrap their telemetry blocks in `with transaction(conn):`. ~58 redundant single-DML `conn.commit()` callsites across `core/` (33), `hooks/` (17), `db/` (3), and `sync/` (5) are removed; three multi-DML hook regions (`hooks/turn_capture.py:on_user_prompt_submit` + `on_stop`, `hooks/session_lifecycle.py:_populate_session_summary`) plus `sync/auto_sync.py:acquire_sync_lock` get explicit `with transaction(conn):` wraps to preserve their atomicity under autocommit. `tests/test_no_internal_commit.py:ALLOWLIST` collapses from 14 entries to empty; future `conn.commit()` calls in `core/` are now ratcheted out by default. The v0.3.0 `commit=False` deferred-commit test is deleted (its contract no longer exists). Tracks ec decision `dcc64267` (D.5 — now closed).
- **Multi-DML atomicity foundation (S2a)** — `link_decision_to_commit` (`core/decisions.py`, completing the link-helper family alongside the 4 siblings landed in S1), `consolidate_turn_content` file-present branch (`core/consolidation.py`), all six `_import_*` phase commits (`core/import_aline.py`), `generate_embeddings` (`core/embedding.py`), and `rebuild_fts_indexes` (`core/search.py`) now wrap their multi-DML regions in `with transaction(conn):` from `core/context.py`. Under current Python 3.12 LEGACY transaction control this is behavior-preserving on the success path. The point is to make the upcoming S2b autocommit flip semantically safe — without these wraps, those regions would lose atomicity under `autocommit=True` (each DML committing independently, partial-write on crash). Side benefit: the Aline import path now rolls back per-phase batches when an exception escapes the per-row swallow (previously the connection was left in an open implicit tx with no commit/rollback). The ratchet at `tests/test_no_internal_commit.py:ALLOWLIST` tightens by three files (`embedding.py`, `search.py`, `import_aline.py`). Single-DML `conn.commit()` sites stay statement-atomic and defer to S2b. Python 3.13 added to the CI test-job matrix at `.github/workflows/ci.yml`; lint job stays 3.12-only. Tracks ec decision `dcc64267`.
- **`confirm_candidate` atomic promotion (S1)** — `core/decision_candidates.confirm_candidate`'s Step 2 promotion (decision creation + provenance links + `promoted_decision_id` back-pointer) is now wrapped in a single `BEGIN IMMEDIATE` transaction via `core/context.py::transaction()`, closing the v0.2.0 gap where a process crash between `create_decision`'s commit and the Step 3 UPDATE left an orphan `decisions` row with no candidate back-pointer. The 4 helpers `create_decision`, `link_decision_to_file`, `link_decision_to_checkpoint`, `link_decision_to_assessment` (`core/decisions.py`) become commit-free internally — they wrap their own DML in `with transaction(conn):` so external callers continue to see auto-commit when invoked outside an outer transaction (the helper's `transaction()` is a no-op when `conn.in_transaction=True`, deferring to the outer owner's commit). Matches the `record_decision_outcome` precedent. `link_decision_to_commit` is unchanged — not called by `confirm_candidate`; deferred to a follow-up if needed. Step 1 atomic claim and Step 2-failure conditional rollback UPDATE retain their own commit boundaries (the claim must persist before promotion to gate concurrency; the rollback runs after the wrapped tx is already torn down). Tracks ec decisions `e59c78eb`, `4c7893b0`.
- **F4 security-model E2E coverage (S3)** — `tests/test_e2e_f4_security_model.py` adds four invariant assertions covering the hook→tmp→subprocess→worker chain, closing the v0.4.0 gap where `tests/test_e2e_feed_the_loop.py` exercised F4's worker in-process via `monkeypatch.setattr("...launch_worker", ...)`. The new test verifies (1) hook-side tmp creation uses `O_EXCL` + `0o600`, (2) the worker re-redacts even when the tmp file is tampered with raw secrets, (3) the worker's `try/finally` removes the tmp on per-repo DB corruption (proving cleanup is from `finally`, not coincidental success-path cleanup), (4) hook-side `O_EXCL` rejects a pre-planted symlink at the tmp path so the target file is never written. Invariants 1 and 4 mock `launch_worker` and exercise the hook in-process; invariants 2 and 3 spawn a real `ec decision surface-prompt` subprocess. New `subprocess_isolated_home` fixture (HOME env redirect) is layered atop existing `isolated_global_db` so subprocesses see an isolated global DB. Tracks ec decision `03ab3e25`.
- **Review-bot post-push noise reduction (S4)** — `.github/workflows/claude-code-review.yml` and `tidy-pilot.yml` now set `concurrency: cancel-in-progress` keyed by PR number, so consecutive `synchronize` events cancel any in-flight review run instead of stacking (addresses the stale-commit race seen on PR #59). The explicit "Skip the already reviewed check entirely" prompt directive in claude-code-review.yml has also been removed, allowing claude-code-action's built-in dedup to suppress trivial re-reviews (e.g., the test-comment garbage on PR #55). `tidy-pilot.yml`'s prompt/script body is unchanged in this PR; same-pattern deeper hardening for the second bot is deferred to a follow-up. Tracks ec decisions `eaa24b32` (D.6 origin) and `e98f85a4` (v0.5.0 implement-not-wontfix commitment).

## [0.4.0] - 2026-04-17

v0.4.0 deepens the decision-memory loop so outcome data flows into both ranking and extraction, and adds UserPromptSubmit as a new retrieval signal channel. No schema change — still v13.

### Added

- **`[decisions.ranking]` config section** (#85) — staleness factors, assessment relation weights, exact-file and git-commit weights, and directory proximity cap are now tunable per repo through the new `[decisions.ranking]` TOML section (defaults unchanged). `rank_related_decisions` accepts a `ranking: RankingWeights` kwarg, and the SessionStart hook and `ec_decision_related` MCP tool load repo config automatically. The `score_breakdown` key set (`file_exact`, `file_proximity`, `assessment`, `diff_relevance`, `git_commit`, `quality`, `staleness_factor`) is now pinned as an additive-only public contract — renames are a breaking change.
- **Outcome recency decay in decision quality score** (#83) — `calculate_decision_quality_score` now accepts an optional `decayed_counts` keyword argument; `rank_related_decisions` feeds it an exponential time-decayed sum per outcome type (`weight = 0.5 ** (age_days / half_life_days)`) so recent feedback dominates historical. Decay lives under `[decisions.quality]` (new namespace, deliberately separate from `[decisions.ranking]`): `recency_half_life_days` (default 30) and `min_volume` (default 2, smooths single-outcome swings toward zero). `half_life<=0` disables decay and falls back to legacy uniform counts. `get_decision_quality_summary` intentionally keeps the legacy 1-arg path so CLI/MCP quality-summary output stays stable.
- **Outcome → extraction confidence penalty** (#84) — candidate extraction now penalizes drafts whose referenced files have a majority-contradicted outcome history in the last N days. New helpers `get_file_outcome_stats` (aggregates across files with SQL-side path normalization matching `_gather_candidates_by_files`) and `apply_outcome_feedback_to_confidence` (applies penalty when `contradicted / total > 0.5`) run inside `run_extraction` between `score_confidence` and the `min_confidence` gate, so bad-history files can push a borderline candidate below the threshold. Config lives in `[decisions.extraction]`: `outcome_feedback_enabled` (default `true`), `outcome_feedback_lookback_days` (default 60), `contradicted_penalty` (default 0.15). The 0.5 ratio gate is intentionally hardcoded — it's the midpoint, not a tunable knob. Breakdown always surfaces `outcome_feedback.{applied, contradicted, accepted, ignored, total, ratio, penalty}` for telemetry/review.
- **UserPromptSubmit async decision surfacing** (#86) — `on_user_prompt` now optionally launches a background worker (`ec decision surface-prompt`) that ranks decisions against the current prompt text plus uncommitted diff and recent commits, writing Markdown to `.entirecontext/decisions-context-prompt-<session>-<turn>.md` (turn-scoped so concurrent prompts don't race). The prompt text is redacted **in-memory** (capture-time `redact_content` + hook-time `filter_secrets` + `redact_for_query`) before any disk write; the tmp file uses `O_EXCL` + mode `0600` to guard against symlink races. The worker re-applies both secret filters as defense-in-depth so a tampered tmp file cannot leak raw secrets into the fallback Markdown. Tmp file is always removed in a `try/finally` regardless of outcome. Config: `[decisions] surface_on_user_prompt` (default `false`), `[decisions] surface_on_user_prompt_limit` (default 3). Telemetry uses `search_type="user_prompt"` so aggregation can distinguish this channel from `session_start` and PostToolUse. Hook passes `--repo-path` explicitly to the worker so detached subprocesses don't rely on ambient cwd.
- **v0.4.0 E2E coverage** (`tests/test_e2e_feed_the_loop.py`) — single-scenario integration test wires F1 decay + F2 extraction penalty + F3 ranking weights + F4 async surfacing against one repo and one decision, including a negative assertion that contradicted decisions are filtered by default and an end-to-end verification that `sk-[A-Za-z0-9]{48}` patterns never reach disk through the hook → tmp → worker → Markdown chain.

## [0.3.0] - 2026-04-17

v0.3.0 closes the decision-memory feedback arc: retrieval records its footprint, extraction quality gets validated before candidates enter the pipeline, and outcome data flows back into ranking. No schema change — still v13.

### Changed

- **BREAKING: `include_contradicted` default flipped to `False`** (#69) — `list_decisions`, `fts_search_decisions`, `hybrid_search_decisions`, `ec_decision_search` MCP tool, and `ec decision search` CLI now exclude contradicted decisions by default. Pass `include_contradicted=True` (or `--include-contradicted` from the CLI) to restore the previous behavior. The `ec_decision_list` MCP tool also gains a new `include_contradicted` parameter (default `False`).

### Added

- **Minimal quality loop** (#73) — `ec_context_apply` with `application_type` of `decision_change` or `code_reuse` now auto-records an "accepted" outcome for the referenced decision. SessionEnd hook can infer "ignored" outcomes for decisions surfaced but never acted upon, with a configurable grace period (`decisions.ignored_inference_min_turn_gap`, default 2) to avoid penalizing decisions surfaced in the final turn. Outcome counts (`accepted`, `ignored`, `contradicted`) are displayed in Markdown output. Config-gated via `decisions.infer_ignored_on_session_end` (default off).
- **Relevance-based SessionStart reactivation** (#72) — SessionStart hook now uses `rank_related_decisions()` with full multi-signal ranking (file paths, uncommitted diff, recent commit SHAs, assessment IDs) instead of the per-file `list_decisions()` loop. Score breakdown is included in Markdown output. Assessment signal lookback is configurable via `decisions.assessment_lookback_hours` (default 48).
- **Retrieval telemetry completeness** (#70) — PostToolUse and SessionStart hooks now record per-decision `retrieval_selections` rows alongside the existing `retrieval_events` row, threading `selection_id` into Markdown fallback files. `record_retrieval_event` and `record_retrieval_selection` in `core/telemetry.py` accept a `commit` parameter (default `True`) so hook callers can defer commits for atomicity.
- **Extraction noise gate and confidence threshold** (#71) — `maybe_extract_decisions` now checks session quality before launching the extraction worker: sessions must have at least 1 checkpoint OR a configurable minimum number of turns with `files_touched` (`decisions.noise_gate_min_turns_with_files`, default 3). Additionally, `run_extraction` filters candidates below `decisions.candidate_min_confidence` (raised from 0.0 to 0.35) before persistence, preventing low-quality session-source candidates with no rationale or alternatives from entering the candidate pipeline.
- **Contract-sync drift guards** — `tests/test_contract_sync.py` asserts `mcp/server.__all__` matches what `register_tools()` actually registers (driven by AST extraction of `server.py`'s module tuple, not a hardcoded copy), that every `ec_*` tool is present in the README `### Available Tools` section bidirectionally (catches stale rows as well as missing rows), that `decision_hooks` fallback filename constants are documented in README, and that the current `SCHEMA_VERSION` is cross-referenced in a CHANGELOG paragraph that also mentions "schema". Replaces `tests/test_mcp_registration.py`, whose hardcoded expected set had silently drifted (its registration loop omitted `tools.decision_candidates` and its expected set omitted the four candidate tools, so it passed via symmetric drift — the exact failure mode the v0.2.0 retrospective finding #2 named).

## [0.2.0] - 2026-04-15

v0.2.0 narrows EntireContext around proactive decision memory for coding agents: past decisions surface automatically from current-change signals, staleness and contradictions no longer dominate retrieval, and new captures can enter via a reviewable candidate pipeline.

Database schema v11 → v13. v0.1.x databases auto-migrate on first `RepoContext` connection via `check_and_migrate`: v12 adds `decisions.auto_promotion_reset_at`, v13 adds the `decision_candidates` table (plus FTS5 mirror and triggers). Both migrations are additive — no data rewrite.

### Added

- **Proactive decision retrieval** (#42) — new `ec_decision_context` MCP tool assembles signals from the current session (recent turns' files, uncommitted git diff, latest checkpoint SHA) and returns ranked decisions in a single call. Each result includes a `selection_id` agents can pass directly to `ec_decision_outcome`/`ec_context_apply`. The tool degrades gracefully when there is no active session, falling back to git-diff-only signals with `signal_summary.active_session=false`.
- **Mid-session surfacing hook** (#42) — new PostToolUse hook `on_post_tool_use_decisions` surfaces decisions linked to just-edited files. Writes Markdown to `.entirecontext/decisions-context-tooluse-<session>.md` (session-qualified so concurrent sessions in the same repo cannot clobber each other) and also prints to stdout. SessionStart writes its own separate file `.entirecontext/decisions-context.md`. Gated by `decisions.surface_on_tool_use` (default off), with per-turn and session-wide deduplication and rate limiting via `decisions.surface_on_tool_use_turn_interval`. Session-start surfacing now populates the shared dedup set so decisions shown at session start are not re-surfaced mid-session.
- **Signal-based decision ranking** (#40) — `rank_related_decisions` replaces the 200-row recency scan with a candidate-first architecture that unions signals from files, assessments, diff FTS, and commit SHAs, scoring with five weighted signals plus a staleness penalty. Results include a `score_breakdown` for observability, and `ec_decision_related` accepts a new `commit_shas` parameter.
- **Candidate decision extraction pipeline** (#41) — new `decision_candidates` table (schema v13) collects drafts from sessions, checkpoints, and assessments, scores them with a reproducible confidence heuristic, dedupes via FTS5 similarity, and exposes a confirmation flow through `ec decision candidates list/show/confirm/reject` and the `ec_decision_candidate_*` MCP tools. Confirmation is atomic via claim-then-promote so concurrent CLI/MCP confirms cannot create duplicate decision rows, and turn-window derivation uses SQLite-normalized timestamps so same-day checkpoint bundles are never silently dropped. Gated by `[decisions] auto_extract` (default off).
- **Decision keyword search** (#45) — new `ec_decision_search` MCP tool, `ec decision search` CLI command, and `fts_search_decisions`/`hybrid_search_decisions` core APIs wire the existing `fts_decisions` FTS5 table into keyword and hybrid-RRF search with cross-repo ranking and search telemetry.
- **New flags on decision search and retrieval** (#39) — FTS and hybrid decision search accept `include_stale`, `include_superseded`, and `include_contradicted`. `get_decision` surfaces an immediate `successor` pointer when the decision is superseded. New CLI command `ec decision chain <id>` walks the supersession chain for debugging.
- **Auto-promotion from outcome feedback** (#39) — `record_decision_outcome` runs inside a `BEGIN IMMEDIATE` transaction and auto-promotes `staleness_status` to `contradicted` when a decision accumulates ≥2 contradicted outcomes that outnumber accepted outcomes. One-way ratchet — recovery requires manual `ec decision stale --status fresh`, which also resets the auto-promotion baseline. Threshold configurable via `[decisions] auto_promotion_contradicted_threshold`.
- **Supersession cycle detection** (#39) — `supersede_decision` walks the target's chain before writing and rejects inputs that would create a multi-hop cycle. `resolve_successor_chain` is also defended by a depth cap.

### Changed

- **Staleness filtering default behavior** (#39) — `rank_related_decisions` now hard-filters superseded and contradicted decisions by default and collapses supersession chains to their terminal successor. Fallback padding respects the same policy, and the session-start hook uses a single batched query applying the same central filter. Pre-v0.2.0 callers that relied on the prior lenient default should opt in to `include_stale`/`include_superseded`/`include_contradicted` as needed.
- **Product positioning and docs** (#38) — README now leads with decision memory as the wedge, reorganizes "How Decision Memory Works" above the capability list, splits Key Capabilities into core (decision memory) and supporting, and promotes decision tools to the top of the MCP tool table. AGENTS.md template extracted into a standalone doc. Lesson retrieval added as a sibling to decision reuse in agent instruction templates.

### Deprecated

- ~~**`include_contradicted` default**~~ — completed in [Unreleased]: default flipped to `False`.

### Fixed

- **MCP input normalization and query errors** (#44) — MCP tool `repos` parameters accept `str | list[str] | None` (scalar strings coerced to single-item lists); `ec_decision_create` coerces scalar `rejected_alternatives`/`supporting_evidence` to lists; FTS5 syntax errors return actionable JSON error payloads instead of opaque failures. The `repos=["*"]` wildcard contract is preserved.

## [0.1.1] - 2026-04-09

### Fixed

- **SQLite ResourceWarnings** — added context manager protocol to `RepoContext`/`GlobalContext`, converted all CLI and hook callers to guaranteed cleanup via `with` statements or `try/finally`

### Changed

- **Release workflow** — publish now gated on lint + test jobs; added install smoke test (`ec --help`) before artifact upload
- **Package metadata** — added PyPI classifiers (Alpha, MIT, Python 3.12/3.13, Typed) and project URLs (Homepage, Repository, Issues, Changelog)
- **Release artifacts** — LICENSE and CHANGELOG.md now explicitly included in sdist via `source-include`

## [0.1.0] - 2026-04-09

Initial release of EntireContext: git-anchored decision memory for coding agents.

### Added

- **Core capture loop** — sessions, turns, tool calls, and checkpoints recorded through Claude Code hooks and anchored to git history
- **Decision model** — first-class decision records with outcome tracking, quality scoring, staleness detection, supersede/unlink, and FTS search
- **Decision hooks** — automatic extraction (`maybe_extract_decisions`), stale check (`maybe_check_stale_decisions`), and session-start context surfacing (`on_session_start_decisions`)
- **Assessments & feedback** — futures assessments, typed relationships, feedback loops, lessons, and trend analysis
- **Search** — regex, FTS5, semantic (sentence-transformers), and hybrid search across sessions and repos
- **AST index** — symbol-level search via tree-sitter integration
- **Knowledge graph** — entity and relationship graph with traversal and visualization
- **Git time-travel** — checkpoints, rewind, blame, and historical inspection
- **MCP server** — 20+ tools for in-session retrieval (search, checkpoints, assessments, graph, trends, decisions, dashboard)
- **Sync** — shadow branch export/import for cross-machine and cross-repo memory sharing
- **CLI** — comprehensive Typer-based CLI (`ec`) with subcommands for all features
- **Dashboard** — project health and activity overview
- **Cross-repo support** — per-repo local DB + global DB for broader learning patterns
- **Hook system** — 5 hook types (SessionStart, UserPromptSubmit, Stop, PostToolUse, SessionEnd) with stdin JSON protocol
- **Config** — TOML deep merge (defaults, global, per-repo) with security filtering and query redaction
- **Async workers** — background task execution for non-blocking hook operations

### Infrastructure

- Python 3.12+, uv build system
- SQLite with WAL mode, schema version 6
- FTS5 virtual tables with auto-sync triggers
- Hybrid storage: SQLite metadata + JSONL content files
- MIT license
