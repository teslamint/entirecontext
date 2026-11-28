# 23. Batch Explicit Futures Enrichment

Date: 2026-11-28

## Status

Accepted

## Context

SessionEnd starts an enrichment worker for each repository by default. The explicit backlog command makes one model request per assessment. Concurrent sessions can therefore start many small model requests. PR #289 added per-repository claims but kept the request pattern.

## Decision

Keep the SessionEnd worker enabled by default and add `futures.assess_enrich_on_session_end` to control only that dispatch. Batch explicit backlog enrichment in groups of at most five rows from one canonical project. Accept repeated `--repo` paths, process projects serially, and deduplicate linked worktrees. Keep claim leases, eligibility checks, conditional updates, and per-project failure backoff. Use a request-local slot to match each model result to its input. Defer oversized inputs with a visible count. Leave scheduling to the caller.

## Consequences

Five eligible rows now need one model request instead of five. The command still processes at most ten rows and makes at most two model requests per project per invocation. Missing or malformed replies remain eligible after backoff. A batch failure can delay up to five rows. Long inputs remain pending until their source summary changes or a later policy handles them.
