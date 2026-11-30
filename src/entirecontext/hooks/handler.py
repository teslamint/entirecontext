"""Main hook handler — reads stdin JSON and dispatches to appropriate handler."""

from __future__ import annotations

import json
import os
import sys
from typing import Any

from ..core.context import RepoContext


def read_stdin_json() -> dict[str, Any]:
    """Read and parse JSON from stdin (Claude Code hook protocol)."""
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return {}
        return json.loads(raw)
    except (json.JSONDecodeError, OSError):
        return {}


def handle_hook(hook_type: str | None = None, *, data: dict[str, Any] | None = None) -> int:
    """Main entry point: read stdin JSON, dispatch to handler.

    Returns exit code: 0=success, 2=block.
    """
    from ..core.llm import BACKEND_CALL_ENV

    # EC's own backend calls (claude -p, codex exec) run these hooks too; never capture them.
    if os.environ.get(BACKEND_CALL_ENV):
        return 0

    if data is None:
        data = read_stdin_json()

    if hook_type is None:
        hook_type = data.get("hook_type", "")

    handlers = {
        "SessionStart": _handle_session_start,
        "UserPromptSubmit": _handle_user_prompt,
        "Stop": _handle_stop,
        "PostToolUse": _handle_tool_use,
        "SessionEnd": _handle_session_end,
        "PostCommit": _handle_post_commit,
    }

    handler = handlers.get(hook_type)
    if handler is None:
        return 0

    try:
        return handler(data)
    except Exception as e:
        cwd = data.get("cwd", ".") if data else "."
        context = RepoContext.from_cwd(cwd)
        if context is not None:
            with context:
                from ..core.telemetry import record_operation_event

                session_id, turn_id = None, None
                if context.current_session_id:
                    session_id = context.current_session_id
                record_operation_event(
                    context.conn,
                    source="hook",
                    operation_name="handle_hook",
                    phase=hook_type or "unknown",
                    status="warning",
                    error_class=type(e).__name__,
                    message=str(e),
                    session_id=session_id,
                    turn_id=turn_id,
                )
        print(f"EntireContext hook error ({hook_type}): {e}", file=sys.stderr)
        return 0


def _handle_session_start(data: dict[str, Any]) -> int:
    from .session_lifecycle import on_session_start

    on_session_start(data)

    try:
        from .decision_hooks import maybe_sync_decision_file_lineage

        maybe_sync_decision_file_lineage(data)
    except Exception:
        pass

    try:
        from .decision_hooks import on_session_start_decisions

        result = on_session_start_decisions(data)
        if result:
            print(result)
    except Exception:
        pass

    try:
        _surface_lessons_on_start(data)
    except Exception:
        pass

    return 0


def _cleanup_lesson_fallback(repo_path: str) -> None:
    """Remove stale lesson fallback file from a previous session."""
    from pathlib import Path

    fallback = Path(repo_path) / ".entirecontext" / "lessons-context.md"
    if fallback.exists():
        fallback.unlink(missing_ok=True)


def _surface_lessons_on_start(data: dict[str, Any]) -> None:
    """Surface relevant lessons at SessionStart. Never raises to caller."""
    from ..core.config import is_experiment_off, load_config
    from ..core.project import get_repo_roots

    cwd = data.get("cwd", ".")
    roots = get_repo_roots(cwd)
    if not roots:
        return
    repo_path = roots.project_root
    workspace_root = roots.workspace_root

    config = load_config(repo_path)
    if is_experiment_off(config.get("decisions", {})):
        _cleanup_lesson_fallback(repo_path)
        return
    if not config.get("capture", {}).get("surface_lessons_on_start", True):
        _cleanup_lesson_fallback(repo_path)
        return

    session_id = data.get("session_id")

    if data.get("source") == "resume":
        _cleanup_lesson_fallback(repo_path)
        return

    from ..core.decision_prompt_surfacing import (
        _get_recent_commit_file_paths,
        _get_uncommitted_file_paths,
    )
    from ..core.lesson_surfacing import (
        format_lesson_entry,
        rank_lessons_for_prompt,
    )
    from ..db import get_db

    file_paths = _get_uncommitted_file_paths(workspace_root)
    commit_file_paths = _get_recent_commit_file_paths(workspace_root, limit=5)
    seen = set(file_paths)
    for p in commit_file_paths:
        if p not in seen:
            seen.add(p)
            file_paths.append(p)

    # Include untracked files so newly created files match relevant lessons
    try:
        import subprocess as _sp

        untracked = _sp.run(
            ["git", "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard"],
            cwd=workspace_root,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if untracked.returncode == 0:
            for p in untracked.stdout.strip().splitlines():
                p = p.strip()
                if p and p not in seen:
                    seen.add(p)
                    file_paths.append(p)
    except Exception:
        pass

    conn = get_db(repo_path)
    try:
        lessons = rank_lessons_for_prompt(conn, file_paths=file_paths, limit=5, repo_path=workspace_root)
        if not lessons:
            _cleanup_lesson_fallback(repo_path)
            return

        from ..core.context import transaction
        from ..core.telemetry import record_retrieval_event, record_retrieval_selection

        with transaction(conn):
            event = record_retrieval_event(
                conn,
                source="hook",
                search_type="lesson_surfacing",
                target="assessment",
                query=",".join(file_paths[:10]) if file_paths else "",
                result_count=len(lessons),
                latency_ms=0,
                session_id=session_id,
                file_filter=",".join(file_paths[:10]) if file_paths else None,
            )
            for idx, lesson in enumerate(lessons, start=1):
                sel = record_retrieval_selection(
                    conn,
                    event["id"],
                    result_type="assessment",
                    result_id=lesson["id"],
                    rank=idx,
                    session_id=session_id,
                )
                lesson["selection_id"] = sel["id"]

        entries = [format_lesson_entry(lesson, i + 1) for i, lesson in enumerate(lessons)]
        output = "## Relevant Lessons\n\n" + "\n\n".join(entries)
        print(output)

        # Token-savings telemetry: size of the payload actually injected.
        try:
            from ..core.telemetry import record_injection_event

            with transaction(conn):
                record_injection_event(
                    conn,
                    channel="session_start_lessons",
                    payload=output,
                    item_count=len(lessons),
                    session_id=session_id,
                )
        except Exception:
            pass

        # Write fallback file for agents that don't capture stdout
        from pathlib import Path

        fallback_path = Path(repo_path) / ".entirecontext" / "lessons-context.md"
        fallback_path.parent.mkdir(parents=True, exist_ok=True)
        fallback_path.write_text(output, encoding="utf-8")
    finally:
        conn.close()


def _maybe_launch_semantic_worker(
    data: dict[str, Any], config: dict[str, Any], repo_path: str, workspace_root: str
) -> None:
    from ..core.async_worker import launch_worker_exclusive
    from ..core.config import is_experiment_off
    from ..core.content_filter import should_skip_turn
    from ..core.semantic_scores import write_pending_prompt
    from ..db import get_db

    session_id = data.get("session_id")
    prompt = data.get("prompt", "")
    decisions = config.get("decisions", {})
    if not session_id or not workspace_root:
        return
    if not config.get("capture", {}).get("auto_capture", True) or is_experiment_off(decisions):
        return
    if not decisions.get("injection", {}).get("inject_on_user_prompt", True):
        return
    if not decisions.get("semantic", {}).get("enabled", False) or should_skip_turn(prompt, config):
        return
    conn = get_db(repo_path)
    try:
        row = conn.execute("SELECT metadata FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row and row[0]:
            try:
                if json.loads(row[0]).get("capture_disabled"):
                    return
            except (ValueError, TypeError, AttributeError):
                pass  # same tolerance as the ranking thread's capture_disabled check
    finally:
        conn.close()
    write_pending_prompt(repo_path, session_id, prompt, config)
    launch_worker_exclusive(
        repo_path,
        [sys.executable, "-m", "entirecontext.cli", "decision", "semantic-worker", "--repo-path", repo_path],
        pid_name="worker-semantic",
    )


def _handle_user_prompt(data: dict[str, Any]) -> int:
    import threading

    from ..core.project import find_git_root
    from ..core.repo_roots import roots_for_workspace
    from .turn_capture import on_user_prompt

    cwd = data.get("cwd", ".")
    # Resolve git root once — pass to on_user_prompt to avoid a second probe.
    workspace_root = find_git_root(cwd)

    on_user_prompt(data, _resolved_repo_path=workspace_root)

    session_id = data.get("session_id")
    if not session_id or not workspace_root:
        return 0
    repo_path = roots_for_workspace(workspace_root).project_root

    prompt_text = data.get("prompt", "")

    config: dict[str, Any] = {}
    try:
        from ..core.config import is_experiment_off, load_config

        config = load_config(repo_path)

        if not config.get("capture", {}).get("auto_capture", True):
            return 0

        if is_experiment_off(config.get("decisions", {})):
            return 0

        inject_cfg = config.get("decisions", {}).get("injection", {})
        if not inject_cfg.get("inject_on_user_prompt", True):
            return 0

        from ..db import get_db

        timeout_s = int(inject_cfg.get("inject_timeout_ms", 250)) / 1000

        top_k = int(inject_cfg.get("top_k", 5))
        max_tokens = int(inject_cfg.get("max_tokens", 800))
        min_confidence = float(inject_cfg.get("min_confidence", 0.4))

        capture_snapshots = config.get("decisions", {}).get("capture_ranking_snapshots", False)

        def _rank_and_trim_in_thread() -> tuple[list[dict] | None, str | None]:
            from ..core.decision_prompt_surfacing import optimize_for_context_budget, rank_decisions_for_prompt
            from ..db import check_and_migrate

            conn = get_db(repo_path)
            try:
                check_and_migrate(conn)
                session_row = conn.execute("SELECT metadata FROM sessions WHERE id = ?", (session_id,)).fetchone()
                if session_row and session_row[0]:
                    try:
                        meta = json.loads(session_row[0])
                        if meta.get("capture_disabled"):
                            return None, None
                    except (ValueError, TypeError):
                        pass
                semantic_scores = None
                if config.get("decisions", {}).get("semantic", {}).get("enabled", False):
                    from ..core.semantic_scores import read_fresh_scores

                    semantic_cfg = config["decisions"]["semantic"]
                    try:
                        semantic_scores = read_fresh_scores(
                            repo_path,
                            session_id,
                            model=str(semantic_cfg.get("model", "all-MiniLM-L6-v2")),
                            max_age_seconds=int(semantic_cfg.get("max_age_seconds", 900)),
                        )
                    except (TypeError, ValueError):
                        semantic_scores = None  # invalid settings must not block baseline injection
                surfaced, _, snap_id = rank_decisions_for_prompt(
                    conn,
                    repo_path=workspace_root,
                    prompt_text=prompt_text,
                    config=config,
                    capture_snapshots=capture_snapshots,
                    semantic_scores=semantic_scores,
                )
                trimmed = optimize_for_context_budget(
                    surfaced, top_k=top_k, max_tokens=max_tokens, min_confidence=min_confidence
                )
                return trimmed, snap_id
            finally:
                conn.close()

        _result: list[Any] = []
        _exc: list[BaseException] = []

        def _rank_wrapper() -> None:
            try:
                _result.append(_rank_and_trim_in_thread())
            except Exception as e:
                _exc.append(e)

        import time

        _t_start = time.monotonic()
        t = threading.Thread(target=_rank_wrapper, daemon=True)
        t.start()
        t.join(timeout=timeout_s)
        if t.is_alive():
            return 0
        decision_elapsed = time.monotonic() - _t_start

        if _exc:
            raise _exc[0]

        if not _result or _result[0] is None:
            return 0

        trimmed, _pdi_snapshot_id = _result[0]
        if trimmed is None:
            return 0

        # Build decision section (may be empty if no decisions matched)
        md = ""
        if trimmed:
            from ..core.decision_prompt_surfacing import _format_decision_entry

            entries = [_format_decision_entry(d, i + 1) for i, d in enumerate(trimmed)]
            md = "## Related Decisions\n\n" + "\n\n".join(entries)

        # Best-effort lesson surfacing — spend only the remaining time
        # budget so total PDI latency stays within inject_timeout_ms.
        lesson_timeout = max(0.01, timeout_s - decision_elapsed)
        injected_lesson_count = 0
        try:
            remaining_tokens = max_tokens - _estimate_tokens(md)
            _lesson_result: list[tuple[str, list[dict]] | None] = []

            def _lesson_wrapper() -> None:
                try:
                    _lesson_result.append(
                        _rank_and_format_lessons_for_pdi(
                            repo_path, session_id, config, remaining_tokens, workspace_root=workspace_root
                        )
                    )
                except Exception:
                    _lesson_result.append(None)

            lt = threading.Thread(target=_lesson_wrapper, daemon=True)
            lt.start()
            lt.join(timeout=lesson_timeout)
            if not lt.is_alive() and _lesson_result and _lesson_result[0]:
                lesson_md, surviving_lessons = _lesson_result[0]
                md = (md + "\n\n" + lesson_md) if md else lesson_md
                injected_lesson_count = len(surviving_lessons)
                _record_pdi_lesson_telemetry(repo_path, session_id, surviving_lessons)
        except Exception:
            pass

        if md:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "UserPromptSubmit",
                            "additionalContext": md,
                        }
                    }
                )
            )

            # Token-savings telemetry: size of the payload actually injected.
            try:
                from ..core.context import transaction
                from ..core.telemetry import record_injection_event

                inj_conn = get_db(repo_path)
                try:
                    with transaction(inj_conn):
                        record_injection_event(
                            inj_conn,
                            channel="user_prompt",
                            payload=md,
                            item_count=(len(trimmed) if trimmed else 0) + injected_lesson_count,
                            session_id=session_id,
                        )
                finally:
                    inj_conn.close()
            except Exception:
                pass

        if capture_snapshots and _pdi_snapshot_id:
            try:
                from ..core.context import transaction
                from ..core.decisions import backpatch_snapshot_event
                from ..core.telemetry import record_retrieval_event, record_retrieval_selection

                pdi_conn = get_db(repo_path)
                try:
                    with transaction(pdi_conn):
                        evt = record_retrieval_event(
                            pdi_conn,
                            source="hook",
                            search_type="user_prompt",
                            target="decision",
                            query="",
                            result_count=len(trimmed) if trimmed else 0,
                            latency_ms=0,
                            session_id=session_id,
                        )
                        backpatch_snapshot_event(pdi_conn, snapshot_id=_pdi_snapshot_id, retrieval_event_id=evt["id"])
                        if trimmed:
                            for d in trimmed:
                                record_retrieval_selection(
                                    pdi_conn,
                                    evt["id"],
                                    result_type="decision",
                                    result_id=d["id"],
                                    rank=d.get("rank", 0),
                                )
                finally:
                    pdi_conn.close()
            except Exception:
                try:
                    cleanup_conn = get_db(repo_path)
                    try:
                        cleanup_conn.execute("DELETE FROM ranking_snapshots WHERE id = ?", (_pdi_snapshot_id,))
                        cleanup_conn.commit()
                    finally:
                        cleanup_conn.close()
                except Exception:
                    pass
    except Exception as e:
        print(f"EntireContext PDI error: {e}", file=sys.stderr)
    finally:
        try:
            _maybe_launch_semantic_worker(data, config, repo_path, workspace_root)
        except Exception as exc:
            from .session_lifecycle import _record_hook_warning

            _record_hook_warning(repo_path, "semantic_worker_launch", RuntimeError(type(exc).__name__))

    return 0


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 chars per token."""
    return len(text) // 4


def _rank_and_format_lessons_for_pdi(
    repo_path: str,
    session_id: str | None,
    config: dict,
    remaining_tokens: int,
    *,
    workspace_root: str | None = None,
) -> tuple[str, list[dict]] | None:
    """Rank, trim, and format lessons for PDI. No telemetry writes.

    ``repo_path`` is the canonical project root (DB); Git probes run in
    ``workspace_root`` when given.

    Returns (markdown, surviving_lessons) or None. Telemetry is recorded
    by the caller only when the result is actually used — this prevents
    phantom selections when the thread is abandoned by timeout.
    """
    if remaining_tokens < 100:
        return None
    workspace_root = workspace_root or repo_path

    from ..core.decision_prompt_surfacing import (
        _get_recent_commit_file_paths,
        _get_uncommitted_file_paths,
    )
    from ..core.lesson_surfacing import format_lesson_entry, rank_lessons_for_prompt
    from ..db import get_db

    file_paths = _get_uncommitted_file_paths(workspace_root)
    commit_file_paths = _get_recent_commit_file_paths(workspace_root, limit=5)
    seen = set(file_paths)
    for p in commit_file_paths:
        if p not in seen:
            seen.add(p)
            file_paths.append(p)

    # Include untracked files so newly created files match relevant lessons
    try:
        import subprocess as _sp

        untracked = _sp.run(
            ["git", "-c", "core.quotePath=false", "ls-files", "--others", "--exclude-standard"],
            cwd=workspace_root,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if untracked.returncode == 0:
            for p in untracked.stdout.strip().splitlines():
                p = p.strip()
                if p and p not in seen:
                    seen.add(p)
                    file_paths.append(p)
    except Exception:
        pass

    conn = get_db(repo_path)
    try:
        lessons = rank_lessons_for_prompt(conn, file_paths=file_paths, limit=3, repo_path=workspace_root)
        if not lessons:
            return None

        entries = [format_lesson_entry(lesson, i + 1) for i, lesson in enumerate(lessons)]
        result = "## Relevant Lessons\n\n" + "\n\n".join(entries)

        if _estimate_tokens(result) > remaining_tokens:
            while entries and _estimate_tokens("## Relevant Lessons\n\n" + "\n\n".join(entries)) > remaining_tokens:
                entries.pop()
                lessons.pop()
            if not entries:
                return None
            result = "## Relevant Lessons\n\n" + "\n\n".join(entries)

        return result, lessons
    finally:
        conn.close()


def _record_pdi_lesson_telemetry(repo_path: str, session_id: str | None, lessons: list[dict]) -> None:
    """Record telemetry for PDI lessons that were actually shown to the user."""
    from ..core.context import transaction
    from ..core.telemetry import record_retrieval_event, record_retrieval_selection
    from ..db import get_db

    conn = get_db(repo_path)
    try:
        current_turn_id = None
        if session_id:
            turn_row = conn.execute(
                "SELECT id FROM turns WHERE session_id = ? ORDER BY turn_number DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            if turn_row:
                current_turn_id = turn_row["id"]

        with transaction(conn):
            event = record_retrieval_event(
                conn,
                source="hook",
                search_type="lesson_surfacing",
                target="assessment",
                query="",
                result_count=len(lessons),
                latency_ms=0,
                session_id=session_id,
            )
            for idx, lesson in enumerate(lessons, start=1):
                record_retrieval_selection(
                    conn,
                    event["id"],
                    result_type="assessment",
                    result_id=lesson["id"],
                    rank=idx,
                    session_id=session_id,
                    turn_id=current_turn_id,
                )
    finally:
        conn.close()


def _handle_stop(data: dict[str, Any]) -> int:
    from .turn_capture import on_stop

    on_stop(data)
    return 0


def _handle_tool_use(data: dict[str, Any]) -> int:
    from .turn_capture import on_tool_use

    on_tool_use(data)

    try:
        from .decision_hooks import on_post_tool_use_decisions

        result = on_post_tool_use_decisions(data)
        if result:
            print(result)
    except Exception:
        pass
    return 0


def _handle_session_end(data: dict[str, Any]) -> int:
    from .session_lifecycle import on_session_end

    on_session_end(data)
    return 0


def _handle_post_commit(data: dict[str, Any]) -> int:
    from .session_lifecycle import on_post_commit

    on_post_commit(data)
    return 0
