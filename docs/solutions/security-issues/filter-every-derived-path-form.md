---
module: hooks
date: 2026-12-05
problem_type: security_issue
component: turn-capture
severity: high
symptoms:
  - "An edit through an allowed symlink stores the path of an excluded target file"
  - "An absolute exclusion pattern such as */secrets/* stops a direct edit but not an edit through a symlink"
  - "A symlink into the same path of another linked worktree is not checked against that worktree's pattern"
root_cause: exclusion filter checked one string form while the hook stored other derived forms
resolution_type: code_fix
related_components:
  - capture-exclusions
  - session-end-inference
tags:
  - symlink
  - file-patterns
  - capture-exclusions
  - path-resolution
  - fnmatch
---

# Filter Every Derived Path Form

## Problem

PR #326 records `turns.files_modified` from the path that an edit tool names. The hook also records paths derived from that input: the directory resolved through symlinks, a symlink's target, and the path relative to the checkout that holds it. The capture exclusions (`[capture.exclusions] file_patterns`) were checked only on the raw input. Each derived form was a new way around the filter.

## Symptoms

- An allowed `alias.py` that links to an excluded `secret.env` stored `secret.env`.
- With `file_patterns = ["*/secrets/*"]`, a direct edit of `secrets/key` was dropped, but an edit through `keyalias.py` stored `secrets/key`.
- A symlink `src/x.py` that pointed to `src/x.py` in another linked worktree passed `*/private-wt/*`.

## What Didn't Work

1. **Check the repository-relative form only** (`c8898b1`). `should_skip_file` uses `fnmatch`, and `*` also matches `/`. A pattern written for absolute paths never matches a relative string.
2. **Check both forms, but remove duplicate names first** (`d4e9404`). The link and its target can have the same relative name in two checkouts. Removing the duplicate before the check dropped the target's absolute form.

## Solution

`_modified_paths` in `src/entirecontext/hooks/turn_capture.py` returns one `(absolute, repo_relative)` pair for each file that the edit changed. The caller checks every form of every pair. If any form matches, that input path adds no entry to `files_modified`, not even the allowed link's name. Other paths of the same tool call are still recorded. `files_touched` is checked on the raw input only, so it can still hold the allowed link's name. The caller removes duplicate names only after the check (`5357414`).

```python
paths = _modified_paths(fpath, cwd, repo_path)
if any(should_skip_file(p, config) for pair in paths for p in pair):
    continue
for _, rel in paths:
    if rel not in modified:
        modified.append(rel)
```

The raw input is still checked earlier, before any resolution. Thus three forms are checked: raw, resolved absolute, and repository-relative.

## Why This Works

The filter sees the same strings that the hook stores and compares. A pattern can match any of them, so its author does not need to know which form the hook uses. Dropping the whole edit also removes the link name from `files_modified`. Only the `on_user_prompt` and `on_tool_use` hooks in `hooks/turn_capture.py` write that column. SessionEnd decision inference (`core/auto_apply.py`) reads `files_modified` when it is non-NULL, so such a turn gives no evidence from a change to an excluded file. A turn with NULL `files_modified` falls back to `files_touched`: turns from before v24, turns from `core/turn.py:create_turn` (Codex ingest), and turns from `core/import_aline.py`. `files_touched` is never filtered on derived forms, so it can hold the allowed link's name. Its readers include SessionEnd decision extraction (`core/decision_extraction.py`), the no-change cleanup gate (`hooks/session_lifecycle.py`), search, activation, the knowledge graph, embeddings, the dashboard and the MCP decision-context tool. The `ROADMAP.md` v1.0 row "Apply derived-path exclusions to `files_touched`" tracks that gap.

## Prevention

- Before you add a derived path form, list every form that the code stores or compares. Run each form through every filter.
- Remove duplicates after filters, never before them.
- Test the three pattern styles: relative (`secrets/*`), absolute-style (`*/secrets/*`), and `**` (`**/.env`). Test each one directly and through a symlink.
- An absolute pattern must use the resolved path, for example `/private/var/...` on macOS. The hook cannot recover the unresolved form of a symlink target. `docs/spec.md` states this.
- Add a guard-removal control: remove each half of the check in turn, and confirm that a test fails.

Tests: `test_edit_of_excluded_file_records_nothing` and `test_excluded_target_with_same_relative_name_in_linked_worktree` in `tests/test_e2e_session_end_edits.py`.
