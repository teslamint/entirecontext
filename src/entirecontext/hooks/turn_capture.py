"""Turn capture logic — records user prompts, assistant responses, tool usage."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..core.repo_roots import RepoRoots, roots_for_workspace
from .session_lifecycle import _find_git_root, _workspace_kwargs

_GIT_ROOT_UNSET = object()  # sentinel: caller did not pre-resolve the git root

# Compared case-insensitively: omp reports ``edit`` and ``write``, Claude Code
# reports ``Edit`` and ``Write``.
_MODIFIED_FILE_TOOLS = frozenset({"edit", "write", "notebookedit", "multiedit"})
_TRACKED_INPUT_KEYS = ("file_path", "path", "notebook_path")


def _project_checkout(resolved: str, project_root: str) -> str | None:
    """Return the root of the nearest checkout holding ``resolved``, when it belongs to ``project_root``."""
    container = os.path.dirname(resolved)
    while not os.path.exists(os.path.join(container, ".git")):
        parent = os.path.dirname(container)
        if parent == container:
            return None
        container = parent
    roots = roots_for_workspace(container)
    if os.path.realpath(roots.project_root) != os.path.realpath(project_root):
        return None
    return os.path.realpath(roots.workspace_root)


def _modified_paths(path: str, cwd: str, project_root: str) -> list[tuple[str, str]]:
    """Return ``(absolute, repo_relative)`` for each file an edit of ``path`` changed in ``project_root``.

    ``path`` may be relative (joined to ``cwd``) or absolute. Its directory is
    resolved like the filesystem does (symlinked directories and ``..`` alike, so
    ``/var`` and ``/private/var`` agree). The nearest ancestor holding a ``.git``
    entry decides the checkout, so an edit inside a nested worktree relativizes
    to the worktree root and the same file yields one repo-relative path in every
    checkout. An edit through a file symlink changes the symlink's target, which
    is the path Git reports; a decision may name either, so both are returned.
    The target must lie in a checkout of the same project. A path outside any
    checkout, or inside another project, returns ``[]``.
    """
    raw = path if os.path.isabs(path) else os.path.join(cwd or "", path)
    candidate = os.path.join(os.path.realpath(os.path.dirname(raw)), os.path.basename(raw))

    workspace = _project_checkout(candidate, project_root)
    if workspace is None:
        return []
    pairs = [(candidate, workspace)]
    target = os.path.realpath(candidate)
    if target != candidate:
        target_workspace = _project_checkout(target, project_root)
        if target_workspace is None:
            return []
        pairs.append((target, target_workspace))
    out: list[tuple[str, str]] = []
    for resolved, root in pairs:
        try:
            rel = os.path.relpath(resolved, root).replace(os.sep, "/")
        except ValueError:
            return []
        # Keep every pair: two checkouts can share a relative name, and each absolute form needs the exclusion check.
        out.append((resolved, rel))
    return out


def _path_excluded(path: str, cwd: str, project_root: str, config: dict[str, Any]) -> bool:
    """Return whether any form of ``path`` matches ``capture.exclusions.file_patterns``.

    The forms are the raw input, the absolute path with its directory resolved,
    the symlink target, and the repo-relative path of each of those two that lies
    in a checkout of the project. The link and the target are checked on their
    own, so a link whose target is outside every checkout still has its
    repo-relative name checked. ``files_touched`` and ``files_modified`` both drop
    a path that matches in any form.
    """
    from ..core.content_filter import should_skip_file

    if should_skip_file(path, config):
        return True
    if not config.get("capture", {}).get("exclusions", {}).get("enabled", False):
        return False
    raw = path if os.path.isabs(path) else os.path.join(cwd or "", path)
    candidate = os.path.join(os.path.realpath(os.path.dirname(raw)), os.path.basename(raw))
    forms = {candidate, os.path.realpath(candidate)}
    for resolved in tuple(forms):
        workspace = _project_checkout(resolved, project_root)
        if workspace is not None:
            try:
                forms.add(os.path.relpath(resolved, workspace).replace(os.sep, "/"))
            except ValueError:
                pass
    return any(should_skip_file(p, config) for p in forms)


def _resolve_roots(cwd: str) -> RepoRoots | None:
    workspace_root = _find_git_root(cwd)
    if not workspace_root:
        return None
    return roots_for_workspace(workspace_root)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _content_hash(user_message: str, assistant_summary: str) -> str:
    """MD5 hex digest of user_message + assistant_summary."""
    text = f"{user_message or ''}{assistant_summary or ''}"
    return hashlib.md5(text.encode()).hexdigest()


def _get_next_turn_number(conn, session_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(turn_number), 0) + 1 FROM turns WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return row[0]


def _save_content_file(repo_path: str, session_id: str, turn_id: str, content: str) -> tuple[str, int]:
    """Save turn content to external file. Returns (relative_path, size)."""
    content_dir = Path(repo_path) / ".entirecontext" / "content" / session_id
    content_dir.mkdir(parents=True, exist_ok=True)
    file_path = content_dir / f"{turn_id}.jsonl"
    file_path.write_text(content, encoding="utf-8")
    rel_path = f"content/{session_id}/{turn_id}.jsonl"
    return rel_path, len(content.encode("utf-8"))


def _sanitize_id_for_path(value: str) -> str:
    """Strip filesystem-unsafe characters from an identifier.

    Used on session and turn ids that feed into tmp-file names and the
    ``pid_name`` slot consumed by ``launch_worker``. Matches the defensive
    sanitization in ``decision_hooks._post_tool_fallback_name``.
    """
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value or "unknown")


def _maybe_launch_prompt_surfacing_worker(
    repo_path: str,
    session_id: str,
    turn_id: str,
    redacted_prompt: str,
    config: dict[str, Any],
    *,
    workspace_root: str | None = None,
) -> None:
    """Write the redacted prompt to a 0600 tmp file and launch the surfacing worker.

    Called from ``on_user_prompt`` only when
    ``[decisions] surface_on_user_prompt = true``. The tmp file's
    ``O_EXCL`` flag prevents symlink/race attacks: if the path exists
    (even as a symlink into a restricted location), ``os.open`` raises
    ``FileExistsError`` and we skip the launch rather than clobber or
    follow the link. Never raises — any failure is swallowed so the
    surrounding turn insert is not disrupted.
    """
    tmp_path: Path | None = None
    try:
        from ..core.async_worker import launch_worker
        from ..core.content_filter import redact_for_query
        from ..core.security import filter_secrets

        # Defense-in-depth: the prompt arriving here is already filtered by
        # the capture-time ``redact_content`` call upstream in on_user_prompt,
        # but this is the last chance before the text touches disk. Apply
        # the security module's hard secret patterns (always on) and the
        # configurable query-time redaction patterns.
        safe = filter_secrets(redacted_prompt)
        safe = redact_for_query(safe, config)

        safe_session = _sanitize_id_for_path(session_id)
        safe_turn = _sanitize_id_for_path(turn_id)
        tmp_dir = Path(repo_path) / ".entirecontext" / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"prompt-{safe_session}-{safe_turn}.txt"

        # O_EXCL guards against the file already existing (symlink/race
        # attack surface). Mode 0600 applied at creation so the payload
        # never lives on disk with broader perms.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        fd = os.open(str(tmp_path), flags, 0o600)
        try:
            os.write(fd, safe.encode("utf-8"))
        finally:
            os.close(fd)

        # pid_name is bounded so race-prone concurrent prompts don't
        # collide on the same PID file. launch_worker writes to
        # .entirecontext/<pid_name>.pid.
        pid_name = f"prompt-{safe_session}-{safe_turn}"[:100]
        cmd = [
            "ec",
            "decision",
            "surface-prompt",
            "--repo-path",
            repo_path,
            "--session",
            session_id,
            "--turn",
            turn_id,
            "--prompt-file",
            str(tmp_path),
        ]
        worker_kwargs = _workspace_kwargs(repo_path, workspace_root, "cwd")
        if worker_kwargs:
            cmd += ["--workspace-path", worker_kwargs["cwd"]]
        launch_worker(repo_path, cmd, pid_name=pid_name, **worker_kwargs)
    except Exception:
        # Surfacing must never disrupt the turn insert. Best-effort tmp
        # cleanup on exception — the worker's finally block is the primary
        # cleanup path but it never runs if launch failed.
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def on_user_prompt(data: dict[str, Any], *, _resolved_repo_path: object = _GIT_ROOT_UNSET) -> None:
    """Handle UserPromptSubmit — record turn start with user message.

    Pass ``_resolved_repo_path`` (the checkout toplevel) to skip the git-root
    subprocess probe when the caller has already done the lookup (avoids a
    double probe in handler.py). It is mapped to the canonical project root.
    """
    session_id = data.get("session_id")
    cwd = data.get("cwd", ".")
    prompt = data.get("prompt", "")

    if not session_id:
        return

    if _resolved_repo_path is _GIT_ROOT_UNSET:
        roots = _resolve_roots(cwd)
    else:
        roots = roots_for_workspace(_resolved_repo_path) if _resolved_repo_path else None  # type: ignore[arg-type]
    if not roots:
        return
    repo_path = roots.project_root

    from ..core.config import load_config
    from ..core.content_filter import redact_content, should_skip_turn

    config = load_config(repo_path)

    if not config.get("capture", {}).get("auto_capture", True):
        return

    if should_skip_turn(prompt, config):
        return

    prompt = redact_content(prompt, config)

    from ..db import get_db
    import json as _json

    conn = get_db(repo_path)
    try:
        session_row = conn.execute("SELECT metadata FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if session_row and session_row["metadata"]:
            try:
                meta = _json.loads(session_row["metadata"])
                if meta.get("capture_disabled"):
                    return
            except (ValueError, TypeError):
                pass
        now = _now_iso()
        turn_id = str(uuid4())
        turn_number = _get_next_turn_number(conn, session_id)

        from ..core.context import transaction

        with transaction(conn):
            conn.execute(
                """INSERT INTO turns
                (id, session_id, turn_number, user_message, content_hash, timestamp, turn_status, files_modified)
                VALUES (?, ?, ?, ?, ?, ?, ?, '[]')""",
                (turn_id, session_id, turn_number, prompt, _content_hash(prompt, ""), now, "in_progress"),
            )
            conn.execute(
                "UPDATE sessions SET last_activity_at = ?, total_turns = total_turns + 1, updated_at = ? WHERE id = ?",
                (now, now, session_id),
            )

        # F4: optional async decision surfacing against the prompt text.
        # Kept strictly after the wrapped commit so the turn row is durable
        # before the worker launches, and guarded inside the helper so a
        # launch failure cannot roll back the turn insert.
        from ..core.config import is_experiment_off

        if not is_experiment_off(config.get("decisions", {})) and config.get("decisions", {}).get(
            "surface_on_user_prompt", False
        ):
            _maybe_launch_prompt_surfacing_worker(
                repo_path, session_id, turn_id, prompt, config, workspace_root=roots.workspace_root
            )
    finally:
        conn.close()


def on_stop(data: dict[str, Any]) -> None:
    """Handle Stop — record turn end, extract summary from transcript."""
    session_id = data.get("session_id")
    cwd = data.get("cwd", ".")
    transcript_path = data.get("transcript_path")

    if not session_id:
        return

    roots = _resolve_roots(cwd)
    if not roots:
        return
    repo_path = roots.project_root

    from ..db import get_db

    conn = get_db(repo_path)
    try:
        now = _now_iso()

        row = conn.execute(
            "SELECT id, user_message FROM turns WHERE session_id = ? AND turn_status = 'in_progress' ORDER BY turn_number DESC LIMIT 1",
            (session_id,),
        ).fetchone()

        if not row:
            return

        turn_id = row["id"]
        user_message = row["user_message"] or ""

        summary = ""
        content = ""
        if transcript_path:
            from .transcript_parser import extract_last_response, extract_transcript_content

            summary = extract_last_response(transcript_path)
            content = extract_transcript_content(transcript_path)

        from ..core.config import load_config
        from ..core.content_filter import redact_content

        config = load_config(repo_path)
        summary = redact_content(summary, config)
        if content:
            content = redact_content(content, config)

        c_hash = _content_hash(user_message, summary)

        rel_path: str | None = None
        size: int = 0
        file_hash: str = ""
        if content:
            rel_path, size = _save_content_file(repo_path, session_id, turn_id, content)
            file_hash = hashlib.md5(content.encode()).hexdigest()

        from ..core.context import transaction

        with transaction(conn):
            conn.execute(
                "UPDATE turns SET assistant_summary = ?, content_hash = ?, turn_status = 'completed' WHERE id = ?",
                (summary, c_hash, turn_id),
            )

            if rel_path is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO turn_content (turn_id, content_path, content_size, content_hash) VALUES (?, ?, ?, ?)",
                    (turn_id, rel_path, size, file_hash),
                )

            conn.execute(
                "UPDATE sessions SET last_activity_at = ?, updated_at = ? WHERE id = ?",
                (now, now, session_id),
            )
    finally:
        conn.close()
        try:
            from .session_lifecycle import on_stop as _on_stop_lifecycle

            _on_stop_lifecycle(data)
        except Exception:
            pass


def on_tool_use(data: dict[str, Any]) -> None:
    """Handle PostToolUse — track tool usage on current turn."""
    session_id = data.get("session_id")
    cwd = data.get("cwd", ".")
    tool_name = data.get("tool_name", "")
    tool_input = data.get("tool_input", {})

    if not session_id or not tool_name:
        return

    roots = _resolve_roots(cwd)
    if not roots:
        return
    repo_path = roots.project_root

    from ..db import get_db
    import json

    conn = get_db(repo_path)
    try:
        row = conn.execute(
            "SELECT id, tools_used, files_touched, files_modified FROM turns"
            " WHERE session_id = ? AND turn_status = 'in_progress' ORDER BY turn_number DESC LIMIT 1",
            (session_id,),
        ).fetchone()

        if not row:
            return

        turn_id = row["id"]
        tools = json.loads(row["tools_used"]) if row["tools_used"] else []
        files = json.loads(row["files_touched"]) if row["files_touched"] else []
        # NULL marks a turn this hook did not open (pre-v24, or another writer);
        # it keeps the legacy inference rule, so leave it NULL.
        modified_raw = row["files_modified"]
        modified = json.loads(modified_raw) if modified_raw else []
        if not isinstance(modified, list):
            modified = []

        from ..core.config import load_config
        from ..core.content_filter import should_skip_tool

        config = load_config(repo_path)

        if should_skip_tool(tool_name, config):
            return

        if tool_name not in tools:
            tools.append(tool_name)

        input_paths: list[str] = []
        if isinstance(tool_input, dict):
            edits = tool_input.get("edits")
            edit_paths = [e.get("file_path") for e in edits if isinstance(e, dict)] if isinstance(edits, list) else []
            for key in _TRACKED_INPUT_KEYS:
                fpath = tool_input.get(key)
                if not isinstance(fpath, str) or not fpath or _path_excluded(fpath, cwd, repo_path, config):
                    continue
                # files_touched keeps its pre-v24 key set: file_path and path only.
                if key != "notebook_path" and fpath not in files:
                    files.append(fpath)
                input_paths.append(fpath)
            for fpath in edit_paths:
                if isinstance(fpath, str) and fpath and not _path_excluded(fpath, cwd, repo_path, config):
                    input_paths.append(fpath)

        if (
            modified_raw is not None
            and data.get("is_error") is not True
            and tool_name.casefold() in _MODIFIED_FILE_TOOLS
        ):
            from ..core.content_filter import should_skip_file

            for fpath in input_paths:
                paths = _modified_paths(fpath, cwd, repo_path)
                # Check again what is recorded: a symlink can be retargeted after _path_excluded accepted it.
                if any(should_skip_file(p, config) for pair in paths for p in pair):
                    continue
                for _, rel in paths:
                    if rel not in modified:
                        modified.append(rel)

        conn.execute(
            "UPDATE turns SET tools_used = ?, files_touched = ?, files_modified = ? WHERE id = ?",
            (json.dumps(tools), json.dumps(files), None if modified_raw is None else json.dumps(modified), turn_id),
        )
    finally:
        conn.close()
