"""Decision-related hook functions — stale detection, extraction, context surfacing."""

from __future__ import annotations

import re
import sqlite3
import subprocess
from typing import Any

from ..core.async_worker import launch_worker_exclusive, worker_status
from ..core.git_utils import get_recent_commit_shas as _get_recent_commit_shas
from ..core.git_utils import get_uncommitted_diff as _get_uncommitted_diff
from ..core.repo_roots import RepoRoots, resolve_repo_roots_fs, roots_for_workspace
from .session_lifecycle import _find_git_root, _record_hook_warning, _workspace_kwargs

# Two distinct files so SessionStart and PostToolUse never clobber each
# other. Agents read both; PR #56 review round 3 flagged that a shared
# path lets PostToolUse cleanup destroy SessionStart context.
#
# PostToolUse further suffixes its fallback with the session id so two
# concurrent sessions in the same repo can't clobber each other (PR #56
# review round 4). SessionStart stays on a single path for backwards
# compatibility — agents that only run one session at a time still see
# the long-standing name.
_SESSION_START_FALLBACK_NAME = "decisions-context.md"
_POST_TOOL_FALLBACK_BASE = "decisions-context-tooluse"

# Tools that open/view a file without editing it. Firing mid-session
# decision surfacing on these would consume the per-turn dedup marker
# before the user's real Edit runs — the typical agent flow is Read-then-
# Edit within the same turn, and the subsequent Edit would then produce
# no Markdown block at all. PostToolUse short-circuits for these tool
# names before touching the DB or any dedup state.
_READ_ONLY_TOOLS = frozenset({"Read", "NotebookRead"})


def _post_tool_fallback_name(session_id: str) -> str:
    """Return the session-scoped filename for the PostToolUse fallback.

    Session ids are UUIDs in normal operation, but we sanitize defensively
    in case a caller passes something unusual — strip anything outside the
    ``[A-Za-z0-9_-]`` set so the result is always a safe filename.
    """
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in session_id or "unknown")
    return f"{_POST_TOOL_FALLBACK_BASE}-{safe}.md"


def _load_decisions_config(repo_path: str) -> dict:
    from ..core.config import load_config

    config = load_config(repo_path)
    return config.get("decisions", {})


def _resolve_git_roots(cwd: str) -> RepoRoots | None:
    workspace_root = _find_git_root(cwd)
    if not workspace_root:
        return None
    return roots_for_workspace(workspace_root)


def maybe_sync_decision_file_lineage(data: dict[str, Any]) -> Any | None:
    """Synchronize committed rename lineage at SessionStart. Never raises.

    The DB is the canonical project's; Git history is read in the active
    workspace so each worktree advances its own watermark.
    """
    cwd = data.get("cwd", ".")
    roots = resolve_repo_roots_fs(cwd) or _resolve_git_roots(cwd)
    if not roots:
        return None
    repo_path = roots.project_root

    try:
        from ..core.decision_file_lineage import sync_decision_file_lineage
        from ..db import get_db

        conn = get_db(repo_path)
        try:
            return sync_decision_file_lineage(conn, roots.workspace_root)
        finally:
            conn.close()
    except Exception as exc:
        _record_hook_warning(repo_path, "decision_file_lineage_sync", exc)
        return None


def maybe_check_stale_decisions(repo_path: str, *, workspace_root: str | None = None) -> None:
    """Auto-detect stale decisions on SessionEnd. Never raises."""
    try:
        config = _load_decisions_config(repo_path)
        if not config.get("auto_stale_check", False):
            return

        from ..core.decisions import check_staleness, list_decisions, update_decision_staleness
        from ..db import get_db

        conn = get_db(repo_path)
        try:
            decisions = list_decisions(conn, staleness_status="fresh", limit=50)
            for d in decisions:
                result = check_staleness(conn, d["id"], workspace_root or repo_path)
                if result["stale"]:
                    update_decision_staleness(conn, d["id"], "stale")
        finally:
            conn.close()
    except Exception as exc:
        _record_hook_warning(repo_path, "auto_stale_check", exc)


def _get_recently_changed_files(repo_path: str) -> list[str]:
    """Get files changed in recent commits. Falls back to git log if both fail, records warning."""
    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", "HEAD~5..HEAD"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return [f for f in result.stdout.strip().split("\n") if f]
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    try:
        result = subprocess.run(
            ["git", "log", "--name-only", "--pretty=format:", "-5"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return list({f for f in result.stdout.strip().split("\n") if f})
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    _record_hook_warning(repo_path, "get_recently_changed_files", RuntimeError("both git diff and git log failed"))
    return []


def _format_decision_entry(d: dict, stale: bool = False) -> str:
    id_prefix = d["id"][:8]
    title = d.get("title", "")
    status = "STALE" if stale else d.get("staleness_status", "fresh")
    rationale = d.get("rationale", "") or ""
    rationale_short = rationale[:120] + "..." if len(rationale) > 120 else rationale
    files = ", ".join(d.get("files", [])[:3])
    parts = [f"- [{id_prefix}] {title}"]
    parts.append(f"  Status: {status}")
    if files:
        parts.append(f"  Files: {files}")
    if rationale_short:
        parts.append(f"  Rationale: {rationale_short}")
    if d.get("score") is not None and d.get("score_breakdown"):
        sb = d["score_breakdown"]
        parts.append(
            f"  Score: {d['score']:.1f}"
            f" (file={sb.get('file_exact', 0)}+{sb.get('file_proximity', 0)},"
            f" diff={sb.get('diff_relevance', 0)}, quality={sb.get('quality', 0)})"
        )
    quality = d.get("quality_summary") or {}
    counts = quality.get("counts") or {}
    if any(counts.get(k, 0) > 0 for k in ("accepted", "ignored", "contradicted", "refined", "replaced")):
        outcome_parts = []
        for k in ("accepted", "ignored", "contradicted", "refined", "replaced"):
            v = counts.get(k, 0)
            if v > 0:
                outcome_parts.append(f"{v} {k}")
        parts.append(f"  Outcomes: {', '.join(outcome_parts)}")
    if d.get("selection_id"):
        parts.append(f"  Selection: {d['selection_id']}")
    return "\n".join(parts)


def on_session_start_decisions(data: dict[str, Any]) -> str | None:
    """Surface related and stale decisions at session start. Never raises."""
    try:
        cwd = data.get("cwd", ".")
        roots = _resolve_git_roots(cwd)
        if not roots:
            return None
        repo_path = roots.project_root
        workspace_root = roots.workspace_root

        config = _load_decisions_config(repo_path)
        from ..core.config import is_experiment_off

        if is_experiment_off(config):
            _cleanup_session_start_fallback(repo_path)
            return None
        if not config.get("show_related_on_start", False):
            return None

        from ..core.config import load_config
        from ..core.decisions import (
            _load_quality_weights,
            _load_ranking_weights,
            _normalize_path,
            backpatch_snapshot_event,
            get_decision,
            list_decisions,
            rank_related_decisions,
        )
        from ..db import get_db

        # load_config is called separately from _load_decisions_config above;
        # consolidating the two reads requires refactoring how tests monkeypatch
        # _load_decisions_config by name.
        full_config = load_config(repo_path)

        conn = get_db(repo_path)
        try:
            sections = []
            seen_ids: set[str] = set()
            display_limit = 5

            # 1. Assemble signals and rank decisions via the full multi-signal ranker.
            changed_files = _get_recently_changed_files(workspace_root)
            diff_text = _get_uncommitted_diff(workspace_root)
            commit_shas = _get_recent_commit_shas(workspace_root, limit=5)

            assessment_ids: list[str] = []
            try:
                from ..core.futures import list_assessments
                from datetime import datetime, timedelta, timezone

                lookback_hours = config.get("assessment_lookback_hours", 48)
                since = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).isoformat()
                recent_assessments = list_assessments(conn, limit=20, since=since)
                assessment_ids = [a["id"] for a in recent_assessments]
            except Exception:
                pass

            normalized_files = [_normalize_path(f) for f in changed_files if _normalize_path(f)]

            ranking_weights = _load_ranking_weights(full_config)
            quality_weights = _load_quality_weights(full_config)

            capture_snapshots = config.get("capture_ranking_snapshots", False)

            file_related: list[dict] = []
            snapshot_id: str | None = None
            if normalized_files or diff_text or commit_shas or assessment_ids:
                ranked, rank_stats = rank_related_decisions(
                    conn,
                    file_paths=normalized_files,
                    diff_text=diff_text,
                    commit_shas=commit_shas,
                    assessment_ids=assessment_ids,
                    limit=display_limit,
                    include_contradicted=False,
                    ranking=ranking_weights,
                    quality=quality_weights,
                    _return_stats=True,
                    _capture_snapshots=capture_snapshots,
                    _capture_config=full_config,
                )
                snapshot_id = rank_stats.get("snapshot_id")
                for d in ranked:
                    if d["id"] not in seen_ids:
                        full = get_decision(conn, d["id"])
                        if full:
                            full["score"] = d.get("score")
                            full["score_breakdown"] = d.get("score_breakdown")
                            file_related.append(full)
                            seen_ids.add(d["id"])

            # 2. Stale decisions — explicit status filter; separate from default policy.
            stale = list_decisions(conn, staleness_status="stale", limit=10)
            stale_new = [d for d in stale if d["id"] not in seen_ids]
            remaining = display_limit - len(seen_ids)
            stale_full: list[dict] = []
            if stale_new and remaining > 0:
                for d in stale_new[:remaining]:
                    full = get_decision(conn, d["id"]) or d
                    stale_full.append(full)
                    seen_ids.add(d["id"])

            # 3. Retrieval telemetry: stamp selection_ids before formatting.
            all_surfaced = file_related + stale_full
            if all_surfaced or snapshot_id:
                try:
                    from ..core.context import transaction
                    from ..core.telemetry import record_retrieval_event, record_retrieval_selection

                    surfacing_session_id_tel = data.get("session_id")
                    with transaction(conn):
                        event = record_retrieval_event(
                            conn,
                            source="hook",
                            search_type="session_start",
                            target="decision",
                            query=",".join(changed_files) if changed_files else "",
                            result_count=len(all_surfaced),
                            latency_ms=0,
                            session_id=surfacing_session_id_tel,
                            file_filter=",".join(changed_files) if changed_files else None,
                        )
                        if snapshot_id:
                            if stale_full:
                                snapshot_event = record_retrieval_event(
                                    conn,
                                    source="hook",
                                    search_type="session_start_ranked",
                                    target="decision",
                                    query=",".join(changed_files) if changed_files else "",
                                    result_count=len(file_related),
                                    latency_ms=0,
                                    session_id=surfacing_session_id_tel,
                                    file_filter=",".join(changed_files) if changed_files else None,
                                )
                                backpatch_snapshot_event(
                                    conn,
                                    snapshot_id=snapshot_id,
                                    retrieval_event_id=snapshot_event["id"],
                                )
                            else:
                                backpatch_snapshot_event(
                                    conn,
                                    snapshot_id=snapshot_id,
                                    retrieval_event_id=event["id"],
                                )
                        for idx, d in enumerate(all_surfaced, start=1):
                            sel = record_retrieval_selection(
                                conn,
                                event["id"],
                                result_type="decision",
                                result_id=d["id"],
                                rank=idx,
                            )
                            d["selection_id"] = sel["id"]
                        if snapshot_id and stale_full and file_related:
                            for ridx, d in enumerate(file_related, start=1):
                                record_retrieval_selection(
                                    conn,
                                    snapshot_event["id"],
                                    result_type="decision",
                                    result_id=d["id"],
                                    rank=ridx,
                                )
                except Exception:
                    for d in all_surfaced:
                        d.pop("selection_id", None)

            # 4. Format sections (after telemetry so selection_ids are present).
            if file_related:
                entries = [_format_decision_entry(d) for d in file_related[:display_limit]]
                sections.append(
                    "## Related Decisions\n\n"
                    "The following decisions are linked to recently changed files:\n\n" + "\n\n".join(entries)
                )
            if stale_full:
                stale_entries = [_format_decision_entry(d, stale=True) for d in stale_full]
                sections.append(
                    "## Stale Decisions (action needed)\n\n"
                    + "\n\n".join(stale_entries)
                    + "\n\nConsider updating stale decisions or marking them as superseded."
                )

            # Write fallback file for agents that don't capture stdout
            from pathlib import Path

            fallback_path = Path(repo_path) / ".entirecontext" / _SESSION_START_FALLBACK_NAME
            if sections:
                output = "\n\n".join(sections)
                fallback_path.parent.mkdir(parents=True, exist_ok=True)
                fallback_path.write_text(output, encoding="utf-8")
                # Token-savings telemetry: size of the payload actually injected.
                try:
                    from ..core.context import transaction
                    from ..core.telemetry import record_injection_event

                    with transaction(conn):
                        record_injection_event(
                            conn,
                            channel="session_start_decisions",
                            payload=output,
                            item_count=len(all_surfaced),
                            session_id=data.get("session_id"),
                        )
                except Exception:
                    pass
                # Cross-channel dedup: record surfaced IDs on the session row so
                # PostToolUse can't re-surface the same decision later in the
                # same session (issue #42 cross-channel dedup).
                surfacing_session_id = data.get("session_id")
                if surfacing_session_id and seen_ids:
                    try:
                        prior = _load_session_metadata(conn, surfacing_session_id)
                        prior_set = set(prior.get("surfaced_decisions") or [])
                        merged = sorted(prior_set | set(seen_ids))
                        _write_session_metadata_patch(
                            conn,
                            surfacing_session_id,
                            {"$.surfaced_decisions": merged},
                        )
                    except Exception:
                        pass
                return output
            else:
                # Clean up stale fallback file
                if fallback_path.exists():
                    try:
                        fallback_path.unlink()
                    except OSError:
                        pass
                return None
        finally:
            conn.close()
    except Exception as exc:
        try:
            roots = _resolve_git_roots(data.get("cwd", "."))
            if roots:
                _record_hook_warning(roots.project_root, "session_start_decisions", exc)
        except Exception:
            pass
        return None


def _gather_exact_file_matches(conn: sqlite3.Connection, normalized_files: list[str]) -> set[str]:
    """Return decision IDs that have an EXACT file link to one of the inputs.

    Unlike ``_gather_candidates_by_files`` (which the full ranker uses),
    this helper deliberately skips ancestor/proximity matches so the
    PostToolUse hook surfaces decisions linked directly to the edited file
    rather than sibling decisions under the same directory. Proximity is
    the full ranker's job; the hook is the fast exact-match path.
    """
    if not normalized_files:
        return set()
    placeholders = ",".join("?" for _ in normalized_files)
    rows = conn.execute(
        f"SELECT DISTINCT decision_id FROM decision_files "  # noqa: S608
        f"WHERE REPLACE("
        f"  CASE WHEN file_path LIKE './%' THEN SUBSTR(file_path, 3) ELSE file_path END, "
        f"  '\\', '/') IN ({placeholders})",
        normalized_files,
    ).fetchall()
    return {r["decision_id"] for r in rows}


def _find_ec_repo_root(start: str) -> str | None:
    """Return the canonical project root for ``start`` without running Git.

    Delegates to ``resolve_repo_roots_fs``, which walks up to the checkout's
    ``.git`` entry, maps a linked worktree to its main worktree, and requires
    the canonical ``.entirecontext/db/local.db`` to exist. ``PostToolUse``
    requires this pure filesystem path; ``SessionStart`` falls back to
    ``_find_git_root`` only before a repository database exists.
    """
    roots = resolve_repo_roots_fs(start)
    return roots.project_root if roots else None


def _lookup_keys(value: str, config: dict, cwd: str, project_root: str) -> list[str]:
    """Return the ``decision_files`` lookup keys for one edited path, or ``[]`` when any form is excluded.

    An absolute path, which Claude Code always sends, adds its path relative to
    the checkout that holds it (and, for a symlink, its target's), so it matches
    the repo-relative paths in ``decision_files``. The raw path stays a key, so a
    link stored with an absolute path still matches. The path is resolved once,
    and a match on the raw input, on any resolved form, or on any lookup key
    drops the edit. The keys are final: callers must not normalize them again.
    """
    import os

    from ..core.content_filter import should_skip_file
    from ..core.decisions import _normalize_path
    from .turn_capture import _modified_paths, _path_excluded

    # A pattern can match the raw input but not its key (``./secrets/*`` against ``./secrets/x``).
    if should_skip_file(value, config):
        return []
    names = [value]
    if os.path.isabs(value):
        pairs = _modified_paths(value, cwd, project_root)
        # Check the forms that are matched, not a second resolution a symlink retarget could change.
        if any(should_skip_file(p, config) for pair in pairs for p in pair):
            return []
        # No pairs (outside the project, or a link to outside it), but the raw name is still a key:
        # check every form, including the link's own repo-relative name.
        if not pairs and _path_excluded(value, cwd, project_root, config):
            return []
        names += [rel for _, rel in pairs]
    keys = [key for key in (_normalize_path(name) for name in names) if key]
    # Checks the keys, not the names: normalization can make an excluded key (``a\b`` becomes ``a/b``).
    if any(should_skip_file(key, config) for key in keys):
        return []
    return keys


def _tool_input_paths(tool_input: Any) -> list[str]:
    """Return the non-empty path strings in a PostToolUse tool_input payload."""
    if not isinstance(tool_input, dict):
        return []

    values = [tool_input[key] for key in ("file_path", "path", "notebook_path") if key in tool_input]
    edits = tool_input.get("edits")
    if isinstance(edits, list):
        values += [edit.get("file_path") for edit in edits if isinstance(edit, dict)]

    return [value for value in values if isinstance(value, str) and value]


def _extract_tool_files(paths: list[str], config: dict, cwd: str, project_root: str) -> list[str]:
    """Return the lookup keys for ``paths`` (from ``_tool_input_paths``), deduplicated in order.

    Handles the single-file case (`file_path`, `path`, `notebook_path`) and
    the MultiEdit case (`edits[].file_path`). Each path yields the keys from
    ``_lookup_keys``.
    """
    collected: list[str] = []
    for value in paths:
        for key in _lookup_keys(value, config, cwd, project_root):
            if key not in collected:
                collected.append(key)
    return collected


def _load_session_metadata(conn: sqlite3.Connection, session_id: str) -> dict:
    """Load sessions.metadata JSON; return empty dict on NULL/parse failure."""
    import json as _json

    row = conn.execute("SELECT metadata FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not row or not row["metadata"]:
        return {}
    try:
        parsed = _json.loads(row["metadata"])
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _write_session_metadata_patch(conn: sqlite3.Connection, session_id: str, patch: dict) -> None:
    """Merge patch into sessions.metadata via json_set + COALESCE null-safe pattern.

    We intentionally write one key at a time using json_set so we don't lose
    unrelated keys in a concurrent update. patch is ``{json_path: python_value}``.
    """
    import json as _json

    if not patch:
        return
    for json_path, value in patch.items():
        conn.execute(
            "UPDATE sessions SET metadata = json_set(COALESCE(metadata, '{}'), ?, json(?)) WHERE id = ?",
            (json_path, _json.dumps(value), session_id),
        )


def on_post_tool_use_decisions(data: dict[str, Any]) -> str | None:
    """Surface decisions linked to just-edited files mid-session.

    Fires on PostToolUse. Must stay within the 3-second hook budget; uses a
    lightweight direct path (``_gather_exact_file_matches`` — exact-match
    only, deliberately narrower than the full ranker's
    ``_gather_candidates_by_files`` which also returns ancestor/proximity
    hits) and avoids ``_find_git_root``.

    Primary delivery is the file fallback
    ``.entirecontext/decisions-context-tooluse-<session_id>.md`` — the
    session-qualified suffix keeps concurrent sessions in the same repo
    from clobbering each other, and the file is also distinct from the
    SessionStart fallback so the two writers never collide. Stdout is
    a secondary, non-guaranteed convenience channel.
    """
    try:
        cwd = data.get("cwd") or "."
        session_id = data.get("session_id")
        tool_name = data.get("tool_name", "")
        tool_input = data.get("tool_input", {})

        if not session_id or not tool_name:
            return None

        # Read-only tools must never fire mid-session surfacing: the typical
        # agent flow is Read-then-Edit within one turn, and letting the Read
        # consume the per-turn dedup marker would suppress the real Edit's
        # Markdown block. Short-circuit before any DB open or state mutation.
        if tool_name in _READ_ONLY_TOOLS:
            return None

        # Resolve the repo root by walking up from cwd looking for
        # `.entirecontext/db/local.db`. Using `cwd` directly would make nested
        # subdirectory invocations silently miss `<repo>/.entirecontext/config.toml`
        # (PR #56 Codex review P1). Pure filesystem walk — no `_find_git_root`
        # subprocess which would blow the 3-second hook budget.
        repo_path = _find_ec_repo_root(cwd)
        if repo_path is None:
            return None

        from ..core.config import load_config
        from ..core.content_filter import should_skip_tool
        from ..core.decisions import resolve_successor_chain
        from ..db import get_db

        conn = get_db(repo_path)
        try:
            config = load_config(repo_path)
            from ..core.config import is_experiment_off

            if is_experiment_off(config.get("decisions", {})):
                return None
            if not config.get("capture", {}).get("auto_capture", True):
                return None
            decisions_cfg = config.get("decisions", {})
            if not decisions_cfg.get("surface_on_tool_use", False):
                return None
            if should_skip_tool(tool_name, config):
                return None

            paths = _tool_input_paths(tool_input)
            if not paths:
                return None
            # Empty when every path is excluded: that edit then matches nothing below, after the per-turn
            # gates, and clears the previous edit's context like any other edit with no linked decision.
            files = _extract_tool_files(paths, config, cwd, repo_path)

            # Fast exit: no decisions at all.
            row = conn.execute("SELECT 1 FROM decisions LIMIT 1").fetchone()
            if not row:
                return None

            # Find the in-progress turn for this session.
            turn_row = conn.execute(
                "SELECT id, turn_number FROM turns "
                "WHERE session_id = ? AND turn_status = 'in_progress' "
                "ORDER BY turn_number DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            if not turn_row:
                return None
            turn_id = turn_row["id"]
            turn_number = turn_row["turn_number"] or 0

            # Load session metadata for dedup and per-turn markers.
            meta = _load_session_metadata(conn, session_id)
            post_tool_turns = meta.get("post_tool_surfaced_turns") or {}
            if not isinstance(post_tool_turns, dict):
                post_tool_turns = {}
            if turn_id in post_tool_turns:
                # Already surfaced for this user turn — one event per turn.
                return None

            interval = max(int(decisions_cfg.get("surface_on_tool_use_turn_interval", 1) or 1), 1)
            if turn_number % interval != 0:
                return None

            surfaced_session_wide = set(meta.get("surfaced_decisions") or [])
            if not isinstance(surfaced_session_wide, set):
                surfaced_session_wide = set(surfaced_session_wide)

            # fallback_root is the repo root recovered above; write the
            # rolling Markdown there so nested-cwd invocations still land at
            # `<repo>/.entirecontext/decisions-context-tooluse-<session_id>.md`.
            fallback_root = repo_path

            # Exact-match only (PR #56 Codex review P2): sibling/proximity
            # candidates belong to the full ranker, not this 3-result hook
            # path. Ordering by proximity without scoring would let same-
            # directory siblings outrank direct hits when the limit is small.
            # Already normalized and exclusion-checked; normalizing again could yield a key the filter never saw.
            candidate_ids = _gather_exact_file_matches(conn, files)
            if not candidate_ids:
                _cleanup_post_tool_fallback(fallback_root, session_id)
                return None

            # Fetch candidates INCLUDING superseded rows (PR #56 Codex review P1):
            # we need to walk each superseded decision to its terminal successor
            # before applying the limit, rather than dropping the chain outright.
            # Contradicted rows are still hard-excluded.
            #
            # NOTE: do NOT subtract `surfaced_session_wide` from candidate_ids
            # here. A superseded ancestor may be in that set (SessionStart
            # already showed it), but we still need to resolve its chain to
            # expose the fresh successor. Dedup is applied per-entry inside
            # the loop below, after chain resolution.
            limit = max(int(decisions_cfg.get("surface_on_tool_use_limit", 3) or 3), 1)
            placeholders = ",".join("?" for _ in candidate_ids)
            raw_rows = conn.execute(
                f"SELECT id, title, rationale, staleness_status, updated_at, superseded_by_id "  # noqa: S608
                f"FROM decisions "
                f"WHERE id IN ({placeholders}) "
                f"  AND staleness_status != 'contradicted' "
                f"ORDER BY "
                f"  CASE staleness_status WHEN 'fresh' THEN 0 WHEN 'stale' THEN 1 WHEN 'superseded' THEN 2 ELSE 3 END, "
                f"  updated_at DESC",
                tuple(candidate_ids),
            ).fetchall()

            if not raw_rows:
                _cleanup_post_tool_fallback(fallback_root, session_id)
                return None

            # Chain-collapse: substitute superseded rows with their terminal
            # successor so migration states (old linked, new not yet linked)
            # still surface the live decision. Terminal must be fresh/stale
            # and must not already be in the session-wide dedup set.
            decisions_out: list[dict] = []
            emitted: set[str] = set()
            for r in raw_rows:
                if len(decisions_out) >= limit:
                    break
                status = r["staleness_status"] or "fresh"
                if status == "superseded":
                    if not r["superseded_by_id"]:
                        continue
                    try:
                        terminal_id, terminal_status = resolve_successor_chain(conn, r["id"])
                    except Exception:
                        continue
                    if terminal_id == r["id"] or terminal_status in ("superseded", "contradicted"):
                        continue
                    if terminal_id in emitted or terminal_id in surfaced_session_wide:
                        continue
                    term_row = conn.execute(
                        "SELECT id, title, rationale, staleness_status, updated_at FROM decisions WHERE id = ?",
                        (terminal_id,),
                    ).fetchone()
                    if not term_row:
                        continue
                    decisions_out.append(
                        {
                            "id": term_row["id"],
                            "title": term_row["title"],
                            "rationale": term_row["rationale"],
                            "staleness_status": term_row["staleness_status"],
                            "updated_at": term_row["updated_at"],
                            "files": [],
                        }
                    )
                    emitted.add(term_row["id"])
                    continue
                # Non-superseded path: enforce session-wide dedup here, after
                # the (now-skipped) superseded branch. This keeps the chain
                # discovery path reachable for superseded ancestors whose IDs
                # are in surfaced_session_wide, while still suppressing repeat
                # surfacing of already-shown fresh/stale rows.
                if r["id"] in emitted or r["id"] in surfaced_session_wide:
                    continue
                decisions_out.append(
                    {
                        "id": r["id"],
                        "title": r["title"],
                        "rationale": r["rationale"],
                        "staleness_status": status,
                        "updated_at": r["updated_at"],
                        "files": [],
                    }
                )
                emitted.add(r["id"])

            if not decisions_out:
                _cleanup_post_tool_fallback(fallback_root, session_id)
                return None

            # Persist the dedup state + telemetry event atomically (PR #56
            # review round 4). If any of these writes raise, we must NOT
            # leave the fallback file on disk — otherwise the next tool
            # call in the same turn sees stale metadata and re-surfaces
            # the same decisions, violating the documented per-turn guarantee.
            #
            # Telemetry stamps selection_ids on decisions_out BEFORE formatting
            # so _format_decision_entry can include the Selection: line.
            new_ids = [d["id"] for d in decisions_out]
            new_session_wide = sorted(surfaced_session_wide | set(new_ids))
            post_tool_turns[turn_id] = new_ids
            try:
                from ..core.context import transaction
                from ..core.telemetry import record_retrieval_event, record_retrieval_selection

                with transaction(conn):
                    _write_session_metadata_patch(
                        conn,
                        session_id,
                        {
                            "$.surfaced_decisions": new_session_wide,
                            "$.post_tool_surfaced_turns": post_tool_turns,
                        },
                    )
                    event = record_retrieval_event(
                        conn,
                        source="hook",
                        search_type="post_tool_use",
                        target="decision",
                        query=",".join(files),
                        result_count=len(decisions_out),
                        latency_ms=0,
                        session_id=session_id,
                        turn_id=turn_id,
                        file_filter=",".join(files),
                    )
                    for idx, d in enumerate(decisions_out, start=1):
                        sel = record_retrieval_selection(
                            conn,
                            event["id"],
                            result_type="decision",
                            result_id=d["id"],
                            rank=idx,
                        )
                        d["selection_id"] = sel["id"]
            except Exception:
                # Keep dedup state and the fallback file in sync: if the
                # dedup write failed, remove the fallback so the next call
                # re-surfaces cleanly instead of reading a file that no
                # metadata record anchors.
                _cleanup_post_tool_fallback(fallback_root, session_id)
                return None

            # Format entries AFTER telemetry so selection_ids appear in output.
            entries = [_format_decision_entry(d) for d in decisions_out]
            header = "## Related Decisions (current edit)\n\nThe file(s) you just edited are linked to the following prior decisions:\n\n"
            body = header + "\n\n".join(entries)

            # Token-savings telemetry: size of the payload actually injected.
            try:
                from ..core.context import transaction as _transaction
                from ..core.telemetry import record_injection_event

                with _transaction(conn):
                    record_injection_event(
                        conn,
                        channel="post_tool_use",
                        payload=body,
                        item_count=len(decisions_out),
                        session_id=session_id,
                        turn_id=turn_id,
                    )
            except Exception:
                pass

            # Write the PostToolUse-specific fallback file.
            from pathlib import Path as _Path

            fallback_path = _Path(fallback_root) / ".entirecontext" / _post_tool_fallback_name(session_id)
            try:
                fallback_path.parent.mkdir(parents=True, exist_ok=True)
                fallback_path.write_text(body, encoding="utf-8")
            except OSError:
                pass  # never block tool execution

            return body
        finally:
            conn.close()
    except Exception as exc:
        try:
            _record_hook_warning(data.get("cwd", "."), "post_tool_use_decisions", exc)
        except Exception:
            pass
        return None


def _cleanup_session_start_fallback(root: str) -> None:
    """Delete the SessionStart-written ``decisions-context.md`` if it exists.

    Used only by ``on_session_start_decisions``. The PR #55 cleanup-on-empty
    semantics apply to the SessionStart writer's own file — never to the
    PostToolUse file (see ``_cleanup_post_tool_fallback``).
    """
    from pathlib import Path as _Path

    try:
        path = _Path(root) / ".entirecontext" / _SESSION_START_FALLBACK_NAME
        if path.exists():
            path.unlink()
    except OSError:
        pass


def _cleanup_post_tool_fallback(root: str, session_id: str) -> None:
    """Delete the session-scoped PostToolUse fallback file if it exists.

    Takes the session id so each session only touches its own file —
    concurrent sessions in the same repo cannot clobber one another
    (PR #56 review round 4). The SessionStart file is also untouched,
    preserving the round-3 writer-separation fix.
    """
    from pathlib import Path as _Path

    try:
        path = _Path(root) / ".entirecontext" / _post_tool_fallback_name(session_id)
        if path.exists():
            path.unlink()
    except OSError:
        pass


# Backwards-compatible alias — external callers that may have imported the
# old name still work. Points at the SessionStart cleanup, which is the
# pre-split semantics everyone expected.
_cleanup_fallback_file = _cleanup_session_start_fallback


def _session_has_extraction_marker(conn, session_id: str) -> bool:
    row = conn.execute("SELECT metadata FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not row or not row["metadata"]:
        return False
    try:
        import json

        meta = json.loads(row["metadata"])
        if not isinstance(meta, dict):
            return False
        # v13 marker is authoritative; v12 marker shim means sessions already
        # processed by the old pipeline are not re-extracted.
        if meta.get("candidates_extracted", False) is True:
            return True
        if meta.get("decisions_extracted", False) is True:
            return True
        return False
    except (ValueError, TypeError):
        return False


def _summaries_match_keywords(summaries: list[str], keywords: list[str]) -> bool:
    if not keywords:
        return False
    pattern = re.compile("|".join(re.escape(k) for k in keywords), re.IGNORECASE)
    return any(pattern.search(s) for s in summaries)


def _session_passes_noise_gate(conn, session_id: str, min_turns: int = 3) -> bool:
    """Return True when the session has enough signal to justify extraction.

    Requires at least 1 checkpoint OR at least min_turns turns with non-empty files_touched.
    """
    has_checkpoint = (
        conn.execute(
            "SELECT 1 FROM checkpoints WHERE session_id = ? LIMIT 1",
            (session_id,),
        ).fetchone()
        is not None
    )
    if has_checkpoint:
        return True

    turns_with_files = conn.execute(
        "SELECT COUNT(*) FROM turns WHERE session_id = ? "
        "AND files_touched IS NOT NULL AND TRIM(files_touched) NOT IN ('', '[]')",
        (session_id,),
    ).fetchone()[0]
    return turns_with_files >= min_turns


def _session_has_checkpoint_signal(conn, session_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM checkpoints "
        "WHERE session_id = ? AND diff_summary IS NOT NULL AND TRIM(diff_summary) != '' "
        "LIMIT 1",
        (session_id,),
    ).fetchone()
    return row is not None


def _session_has_assessment_signal(conn, session_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM assessments a JOIN checkpoints c ON a.checkpoint_id = c.id "
        "WHERE c.session_id = ? AND a.verdict IN ('expand', 'narrow') "
        "LIMIT 1",
        (session_id,),
    ).fetchone()
    return row is not None


def maybe_extract_decisions(
    repo_path: str, session_id: str, *, source: str = "session_end", workspace_root: str | None = None
) -> None:
    """Launch background candidate extraction if any of the three source gates fire. Never raises.

    Args:
        source: "stop" applies extract_max_attempts cap; "session_end" bypasses it.

    The cap prevents retry storms when LLM is unavailable: each Stop event
    would otherwise spawn a new worker (parsed_ok stays False, marker never
    set). SessionEnd is uncapped because it fires at most once per session.
    """
    try:
        config = _load_decisions_config(repo_path)
        if not config.get("auto_extract", False):
            return

        from ..db import get_db

        conn = get_db(repo_path)
        try:
            if _session_has_extraction_marker(conn, session_id):
                return

            if source == "stop":
                max_attempts = config.get("extract_max_attempts", 3)
                meta = _load_session_metadata(conn, session_id)
                attempts = meta.get("extraction_attempts", 0)
                if not isinstance(attempts, int):
                    attempts = 0
                if attempts >= max_attempts:
                    return

            min_turns = config.get("noise_gate_min_turns_with_files", 3)
            if not _session_passes_noise_gate(conn, session_id, min_turns=min_turns):
                return

            # Respect `config.decisions.extract_sources` so users who disable
            # a source type do not see spurious worker launches. Without this,
            # a user with `extract_sources = ['session']` would still spawn a
            # worker on non-empty checkpoint diff_summary or expand/narrow
            # assessment verdicts, just to have the worker no-op inside
            # `collect_signals`.
            raw_sources = config.get("extract_sources")
            if isinstance(raw_sources, list) and raw_sources:
                sources = {str(s) for s in raw_sources}
            else:
                sources = {"session", "checkpoint", "assessment"}

            session_signal = False
            if "session" in sources:
                keywords = config.get("extract_keywords", [])
                rows = conn.execute(
                    "SELECT assistant_summary FROM turns "
                    "WHERE session_id = ? AND assistant_summary IS NOT NULL "
                    "ORDER BY turn_number ASC",
                    (session_id,),
                ).fetchall()
                summaries = [r["assistant_summary"] for r in rows if r["assistant_summary"]]
                session_signal = bool(summaries) and _summaries_match_keywords(summaries, keywords)

            checkpoint_signal = "checkpoint" in sources and _session_has_checkpoint_signal(conn, session_id)
            assessment_signal = "assessment" in sources and _session_has_assessment_signal(conn, session_id)

            if not (session_signal or checkpoint_signal or assessment_signal):
                return

            if worker_status(repo_path, pid_name="worker-decision").get("running"):
                return

            import sys

            pid = launch_worker_exclusive(
                repo_path,
                [
                    sys.executable,
                    "-m",
                    "entirecontext.cli",
                    "decision",
                    "extract-candidates",
                    "--session",
                    session_id,
                ],
                pid_name="worker-decision",
                **_workspace_kwargs(repo_path, workspace_root, "cwd"),
            )
            # Count only launches that happened: losing the launch lock to another hook is not an attempt.
            if pid is not None and source == "stop":
                from ..core.context import transaction

                with transaction(conn):
                    _write_session_metadata_patch(
                        conn,
                        session_id,
                        {"$.extraction_attempts": attempts + 1},
                    )
        finally:
            conn.close()
    except Exception as exc:
        _record_hook_warning(repo_path, "auto_extract_decisions", exc)
