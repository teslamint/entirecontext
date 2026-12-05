# 27. Per-Turn Modified Files

Date: 2026-12-04

## Status

Accepted

## Context

SessionEnd inference writes a `session_end` application and outcome when a session edits a file of a surfaced decision or lesson. It took the files from `turns.files_touched`, which holds every path any tool read or wrote in a turn. It counted a turn only when `tools_used` had `Edit`, `Write`, `NotebookEdit` or `MultiEdit`, compared with case.

Two errors followed:

- A turn that read file A and edited file B counted A as modified.
- omp reports `edit` and `write` in lowercase, and the omp bridge completed each EC turn after the first model call. So no omp edit reached inference.

No `session_end` row has been written since 2026-08-30. The stable gate in ADR 0026 needs five sessions with one. The governing specification is `docs/specs/2026-12-04-sessionend-real-edits-design.md`, with the deviation addendum `docs/deviations/2026-12-04-sessionend-real-edits-turn-completion.md`.

## Decision

Schema v24 adds one nullable column, `turns.files_modified`. It is a JSON array of repo-relative paths that a successful edit or write changed in that turn.

- The PostToolUse hook fills it. A tool counts when its name, compared without case, is `edit`, `write`, `notebookedit` or `multiedit`, and the payload's `is_error` is not `true`. Each path is stored relative to the nearest Git checkout that contains it, only when that checkout belongs to the session's project.
- Each new turn starts with `[]`.
- SessionEnd inference uses `files_modified` when it is not NULL.
- Turns recorded before v24 have NULL and keep the old rule exactly, so `ec session backfill-applied` gives the same rows for old sessions.

Rejected options:

- Store paths inside `tools_used` as objects. No migration is needed, but every reader that treats `tools_used` as a list of names breaks.
- Derive modified files from Git at SessionEnd. Uncommitted edits and edits in other worktrees are lost, and the user's own edits count as agent edits.
- Apply the new rule to old rows too. It removes the read-file false positive from history but also removes every earlier inference.

## Consequences

An edit in a linked worktree matches a decision file by its repo-relative path. Its outcome type is `accepted`, because diff classification runs in the session's own checkout.

`files_touched` keeps its meaning for its other readers.

A new tool that edits files must report its paths in `tool_input` (`file_path`, `path`, `notebook_path` or `edits[].file_path`) and use a name in the set above. Otherwise its edits do not count.

EC decision: `47995ee2`.
