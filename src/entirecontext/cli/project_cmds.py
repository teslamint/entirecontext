"""Project management commands: init, enable, disable, status, config, doctor."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .._build_provenance import BUILD_DIRTY, BUILD_SHA

console = Console()

_AGENT_CHOICES = {"claude", "codex", "both"}

_INJECT_HOOK_COMMAND = 'sh "$HOME/.claude/hooks/ec-inject.sh"'
_GUIDANCE_MARKER = "<!-- EntireContext: managed guidance -->"

_INJECT_SCRIPT = """\
#!/bin/sh
# EntireContext: inject guidance into SessionStart when .entirecontext/ exists at the project root.
# Linked worktrees resolve the main worktree through the git common dir.
set -e
command -v jq >/dev/null 2>&1 || exit 0
payload=$(cat)
cwd=$(printf '%s' "$payload" | jq -r '.cwd // empty')
[ -n "$cwd" ] || cwd="${CLAUDE_PROJECT_DIR:-$PWD}"
top=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null) || exit 0
common=$(cd "$top" 2>/dev/null && cd "$(git rev-parse --git-common-dir 2>/dev/null)" 2>/dev/null && pwd -P || true)
root="$top"
case "$common" in */.git) [ -d "${common%/.git}/.entirecontext" ] && root="${common%/.git}";; esac
[ -d "$root/.entirecontext" ] || exit 0
guidance="$HOME/.claude/hooks/entirecontext-guidance.md"
[ -f "$guidance" ] || exit 0
jq -n --rawfile body "$guidance" \\
  '{hookSpecificOutput:{hookEventName:"SessionStart",additionalContext:$body}}'
"""

_GUIDANCE_CONTENT = """\
<!-- EntireContext: managed guidance -->
## EntireContext - Proactive Memory Reuse

Proactively use EntireContext before answering questions about existing code,
prior decisions, debugging context, historical implementation details,
repeated regressions, or earlier agent work.
Do not wait for the user to explicitly ask for a memory lookup.

Prefer EntireContext first for repository-scoped memory such as decisions,
assessments, lessons, checkpoints, attribution, sessions, and turns.

Scenarios to proactively use EntireContext:
- User asks "why was X implemented this way?" or asks for prior rationale
- User is debugging behavior that may have previous fixes, regressions, or lessons
- User references a function, file, subsystem, checkpoint, session, or decision
  that may already exist in memory
- The task changes behavior, policy, schema, interface, lifecycle, sync, ranking,
  hooks, telemetry, or other long-lived system behavior
- You need prior assessments, lessons, attribution, or related turns before
  proposing non-trivial changes

Preferred retrieval order:
1. Decision-specific lookup (`ec_decision_related`, `ec_decision_list`,
   `ec_decision_get`)
2. Broader repo memory lookup (`ec_related`, `ec_search`,
   `ec_session_context`)
3. Deep inspection (`ec_turn_content`, `ec_checkpoint_list`,
   `ec_attribution`, `ec_lessons`, `ec_assess_trends`)

If no relevant EntireContext records exist, state that explicitly before
proceeding with new reasoning.

### Decision Capture

Proactively **create** decision records during the session, not only at the end.

When to record a decision (`ec_decision_create`):
- You compared alternatives and chose one (record what was rejected and why)
- You changed architecture, module boundaries, data flow, or public interfaces
- You established a convention, policy, or constraint that future work should follow
- A debugging session revealed a root cause that changes how the system should behave

When to record a decision outcome (`ec_decision_outcome`):
- Completed work confirmed, contradicted, refined, or replaced a prior decision
- A decision was applied and the result validated or invalidated its rationale

Capture timing:
- Record **during** the session as decisions happen
- SessionEnd auto-extraction is a fallback, not the primary path
- If you realize a past session made an unrecorded decision, record it retroactively
"""


def _parse_agent_option(agent: str) -> str:
    value = (agent or "claude").strip().lower()
    if value not in _AGENT_CHOICES:
        raise typer.BadParameter("--agent must be one of: claude, codex, both")
    return value


def _resolve_ec_codex_notify_command() -> list[str]:
    if shutil.which("ec"):
        return [str(Path(shutil.which("ec")).resolve()), "hook", "codex-notify"]
    return [sys.executable, "-m", "entirecontext.cli", "hook", "codex-notify"]


def _is_ec_codex_notify_command(command: list[str]) -> bool:
    if len(command) >= 3 and command[-2:] == ["hook", "codex-notify"]:
        return True
    joined = " ".join(command)
    return "entirecontext.cli hook codex-notify" in joined


def _read_toml_file(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, "rb") as f:
        data = tomllib.load(f)
    return data if isinstance(data, dict) else {}


def _write_toml_file(path: Path, data: dict) -> None:
    from ..core.config import _write_toml

    path.parent.mkdir(parents=True, exist_ok=True)
    _write_toml(path, data)


def _codex_state_path(repo_path: str) -> Path:
    return _codex_global_state_path()


def _codex_legacy_state_path(repo_path: str) -> Path:
    return Path(repo_path) / ".entirecontext" / "state" / "codex_notify.json"


def _codex_global_state_path() -> Path:
    return Path.home() / ".entirecontext" / "state" / "codex_notify.json"


def _codex_user_config_path() -> Path:
    return Path.home() / ".codex" / "config.toml"


def _codex_project_config_path(repo_path: str) -> Path:
    return Path(repo_path) / ".codex" / "config.toml"


def _read_global_state() -> dict:
    state_path = _codex_global_state_path()
    if not state_path.exists():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _write_global_state(state: dict) -> None:
    state_path = _codex_global_state_path()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


_UNSET = object()


def _save_codex_upstream(
    repo_path: str,
    command: list[str] | None,
    *,
    global_upstream: list[str] | None | object = _UNSET,
) -> None:
    state = _read_global_state()
    repos = state.setdefault("repos", {})
    entry: dict = {"enabled": True}
    if command:
        entry["upstream_notify"] = command
    repos[repo_path] = entry
    if global_upstream is not _UNSET:
        if global_upstream:
            state["global_upstream"] = global_upstream
        else:
            state.pop("global_upstream", None)
    _write_global_state(state)


def _remove_codex_repo_entry(repo_path: str) -> dict:
    state = _read_global_state()
    state.get("repos", {}).pop(repo_path, None)
    _write_global_state(state)
    return state


def _has_other_active_repos(state: dict, exclude: str) -> bool:
    repos = state.get("repos", {})
    return any(k != exclude for k in repos)


def _validate_upstream(upstream: object) -> list[str] | None:
    if not isinstance(upstream, list) or not upstream:
        return None
    if not all(isinstance(item, str) for item in upstream):
        return None
    return upstream


def _load_codex_upstream(repo_path: str) -> list[str] | None:
    state = _read_global_state()
    repo_entry = state.get("repos", {}).get(repo_path)
    if isinstance(repo_entry, dict):
        result = _validate_upstream(repo_entry.get("upstream_notify"))
        if result:
            return result

    result = _validate_upstream(state.get("global_upstream"))
    if result:
        return result

    result = _validate_upstream(state.get("upstream_notify"))
    if result:
        return result

    legacy_path = _codex_legacy_state_path(repo_path)
    if legacy_path.exists():
        try:
            legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        if isinstance(legacy, dict):
            return _validate_upstream(legacy.get("upstream_notify"))
    return None


def _load_repo_only_upstream(repo_path: str) -> list[str] | None:
    state = _read_global_state()
    repo_entry = state.get("repos", {}).get(repo_path)
    if isinstance(repo_entry, dict):
        return _validate_upstream(repo_entry.get("upstream_notify"))
    return None


def _load_global_upstream() -> list[str] | None:
    state = _read_global_state()
    result = _validate_upstream(state.get("global_upstream"))
    if result:
        return result
    return _validate_upstream(state.get("upstream_notify"))


def _is_valid_notify(notify: object) -> bool:
    return isinstance(notify, list) and bool(notify) and all(isinstance(x, str) for x in notify)


def _enable_codex_notify(repo_path: str) -> None:
    local_config_path = _codex_project_config_path(repo_path)
    user_config_path = _codex_user_config_path()
    local_cfg = _read_toml_file(local_config_path)
    user_cfg = _read_toml_file(user_config_path)
    local_notify = local_cfg.get("notify")
    user_notify = user_cfg.get("notify")

    local_upstream: list[str] | None = None
    user_upstream: list[str] | None = None
    if _is_valid_notify(local_notify) and not _is_ec_codex_notify_command(local_notify):
        local_upstream = local_notify
    if _is_valid_notify(user_notify) and not _is_ec_codex_notify_command(user_notify):
        user_upstream = user_notify

    repo_upstream = local_upstream or user_upstream
    if not repo_upstream and _is_valid_notify(user_notify) and _is_ec_codex_notify_command(user_notify):
        repo_upstream = _load_codex_upstream(repo_path)

    if "notify" in local_cfg:
        local_cfg.pop("notify", None)
        _write_toml_file(local_config_path, local_cfg)

    user_cfg["notify"] = _resolve_ec_codex_notify_command()
    _write_toml_file(user_config_path, user_cfg)
    _save_codex_upstream(
        repo_path, repo_upstream, global_upstream=user_upstream if user_upstream is not None else _UNSET
    )


def _disable_codex_notify(repo_path: str) -> bool:
    local_config_path = _codex_project_config_path(repo_path)
    user_config_path = _codex_user_config_path()
    local_cfg = _read_toml_file(local_config_path)
    user_cfg = _read_toml_file(user_config_path)
    local_notify = local_cfg.get("notify")
    user_notify = user_cfg.get("notify")

    found = False
    if _is_valid_notify(local_notify) and _is_ec_codex_notify_command(local_notify):
        found = True
        local_cfg.pop("notify", None)
        _write_toml_file(local_config_path, local_cfg)

    if not (_is_valid_notify(user_notify) and _is_ec_codex_notify_command(user_notify)):
        if found:
            local_only = _load_repo_only_upstream(repo_path)
            if local_only:
                local_cfg["notify"] = local_only
                _write_toml_file(local_config_path, local_cfg)
            _remove_codex_repo_entry(repo_path)
        return found

    found = True
    local_only = _load_repo_only_upstream(repo_path)
    global_upstream = _load_global_upstream()
    state = _remove_codex_repo_entry(repo_path)

    if local_only:
        local_cfg["notify"] = local_only
        _write_toml_file(local_config_path, local_cfg)

    if _has_other_active_repos(state, repo_path):
        return found

    if global_upstream:
        user_cfg["notify"] = global_upstream
    else:
        user_cfg.pop("notify", None)
    _write_toml_file(user_config_path, user_cfg)
    return found


def _resolve_ec_command(hook_type: str | None = None, quote_path: bool = False) -> str:
    """Build the `ec hook handle` invocation.

    `quote_path` shell-quotes the executable path so an `ec` under a path containing spaces
    still runs. It is safe for the Claude settings command as well as the git hook scripts
    because `_is_ec_command` recognizes the quoted and unquoted forms alike.
    """
    ec_bin = shutil.which("ec")
    if ec_bin:
        executable = str(Path(ec_bin).resolve())
        base = f"{shlex.quote(executable) if quote_path else executable} hook handle"
    else:
        executable = shlex.quote(sys.executable) if quote_path else sys.executable
        base = f"{executable} -m entirecontext.cli hook handle"
    if hook_type:
        base += f" --type {hook_type}"
    return base


def _is_ec_command(cmd: str) -> bool:
    """Recognize an EntireContext hook command however it was written.

    Three forms have to match, because failing to recognize one makes `ec disable` leave the
    hook behind and every reinstall append a duplicate:

    - `/usr/local/bin/ec hook handle` — what older installs wrote, path raw
    - `'/x y/ec' hook handle` — what current installs write, path shell-quoted
    - `C:\\...\\ec.exe hook handle` — the Windows console-script launcher

    Matching is token-based rather than by substring, because `ec hook handle` is a substring
    of another tool's `myec hook handle` and deleting a foreign hook is worse than missing
    one of ours.
    """
    if not cmd:
        return False
    return any(_tokens_are_ec_invocation(t) for t in _tokenizations(cmd))


def _tokenizations(cmd: str) -> list[list[str]]:
    """Split a command both ways, because neither split alone covers both platforms.

    POSIX mode resolves the quotes current installs write, but eats the backslashes in a
    Windows path. Non-POSIX mode keeps the path intact but leaves the quotes attached.
    """
    results = []
    for posix in (True, False):
        try:
            tokens = shlex.split(cmd, posix=posix)
        except ValueError:
            continue
        if tokens:
            results.append(tokens)
    return results


def _tokens_are_ec_invocation(tokens: list[str]) -> bool:
    rest = tokens[1:]
    if _executable_name(tokens[0]) == "ec":
        return rest[:2] == ["hook", "handle"]
    return rest[:4] == ["-m", "entirecontext.cli", "hook", "handle"]


def _executable_name(token: str) -> str:
    """Basename of a command token, without surrounding quotes or a Windows `.exe` suffix.

    Splits on both separators rather than using `Path`, because the flavor that wrote the
    settings file is not necessarily the one reading it.
    """
    name = re.split(r"[\\/]", token.strip("'\""))[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _is_ec_hook(entry: dict) -> bool:
    if _is_ec_command(entry.get("command", "")):
        return True
    return any(_is_ec_command(h.get("command", "")) for h in entry.get("hooks", []))


def _strip_ec_hooks(entries: list) -> list:
    """Remove EntireContext commands, preserving sibling commands in the same entry.

    A matcher entry can hold several nested commands. Dropping the whole entry because one
    of them is ours would delete another tool's hook.
    """
    kept = []
    for entry in entries:
        if _is_ec_command(entry.get("command", "")):
            continue
        inner = entry.get("hooks")
        if isinstance(inner, list):
            remaining = [h for h in inner if not _is_ec_command(h.get("command", ""))]
            if inner and not remaining:
                continue
            if len(remaining) != len(inner):
                entry = {**entry, "hooks": remaining}
        kept.append(entry)
    return kept


def _is_inject_command(command: object) -> bool:
    """Return whether a command is the canonical managed guidance hook."""
    return isinstance(command, str) and command.strip() == _INJECT_HOOK_COMMAND


def _is_ec_inject_hook(entry: dict) -> bool:
    if _is_inject_command(entry.get("command", "")):
        return True
    return any(_is_inject_command(h.get("command", "")) for h in entry.get("hooks", []))


def _strip_ec_inject_hooks(entries: list) -> list | None:
    """Remove the guidance hook entry, preserving sibling commands.

    Returns None when an entry (flat or nested) is not a JSON object, so
    callers can warn and leave the settings file untouched instead of
    crashing with AttributeError on the malformed shape.
    """
    kept = []
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        if _is_inject_command(entry.get("command", "")):
            continue
        inner = entry.get("hooks")
        if isinstance(inner, list):
            if any(not isinstance(h, dict) for h in inner):
                return None
            remaining = [h for h in inner if not _is_inject_command(h.get("command", ""))]
            if inner and not remaining:
                continue
            if len(remaining) != len(inner):
                entry = {**entry, "hooks": remaining}
        kept.append(entry)
    return kept


def _read_json_object(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _install_guidance_files() -> bool:
    hooks_dir = Path.home() / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)

    guidance_path = hooks_dir / "entirecontext-guidance.md"
    if not guidance_path.exists() or _GUIDANCE_MARKER in guidance_path.read_text(encoding="utf-8"):
        guidance_path.write_text(_GUIDANCE_CONTENT, encoding="utf-8")

    inject_path = hooks_dir / "ec-inject.sh"
    should_write = not inject_path.exists()
    if inject_path.exists():
        content = inject_path.read_text(encoding="utf-8")
        if "# EntireContext:" in content:
            should_write = True
    if should_write:
        inject_path.write_text(_INJECT_SCRIPT, encoding="utf-8")
        inject_path.chmod(inject_path.stat().st_mode | stat.S_IEXEC)
    return should_write


def _register_guidance_hook_codex() -> bool:
    codex_hooks_path = Path.home() / ".codex" / "hooks.json"
    codex_hooks_path.parent.mkdir(parents=True, exist_ok=True)
    codex_hooks: dict = {}
    if codex_hooks_path.exists():
        codex_hooks = _read_json_object(codex_hooks_path)
        if codex_hooks is None:
            console.print("[yellow]Warning:[/yellow] ~/.codex/hooks.json is malformed; skipping guidance registration.")
            return False
    hooks_section = codex_hooks.setdefault("hooks", {})
    session_start = hooks_section.get("SessionStart", [])
    stripped = _strip_ec_inject_hooks(session_start)
    if stripped is None:
        console.print(
            "[yellow]Warning:[/yellow] ~/.codex/hooks.json has a malformed SessionStart hook; "
            "skipping guidance registration."
        )
        return False
    stripped.append({"hooks": [{"type": "command", "command": _INJECT_HOOK_COMMAND, "timeout": 5}]})
    hooks_section["SessionStart"] = stripped
    codex_hooks_path.write_text(json.dumps(codex_hooks, indent=2) + "\n", encoding="utf-8")
    return True


def _remove_guidance_injection() -> None:
    user_settings_path = Path.home() / ".claude" / "settings.json"
    if user_settings_path.exists():
        settings = _read_json_object(user_settings_path)
        if settings is None:
            console.print("[yellow]Warning:[/yellow] ~/.claude/settings.json is malformed; skipping guidance removal.")
        else:
            hooks = settings.get("hooks", {})
            session_start = hooks.get("SessionStart", [])
            stripped = _strip_ec_inject_hooks(session_start)
            if stripped is None:
                console.print(
                    "[yellow]Warning:[/yellow] ~/.claude/settings.json has a malformed SessionStart hook; "
                    "skipping guidance removal."
                )
            elif stripped != session_start:
                if stripped:
                    hooks["SessionStart"] = stripped
                elif "SessionStart" in hooks:
                    del hooks["SessionStart"]
                if not hooks and "hooks" in settings:
                    del settings["hooks"]
                user_settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
                console.print("[yellow]Guidance hook removed[/yellow] from ~/.claude/settings.json")

    codex_hooks_path = Path.home() / ".codex" / "hooks.json"
    if codex_hooks_path.exists():
        codex_hooks = _read_json_object(codex_hooks_path)
        if codex_hooks is not None:
            hooks_section = codex_hooks.get("hooks", {})
            session_start = hooks_section.get("SessionStart", [])
            stripped = _strip_ec_inject_hooks(session_start)
            if stripped is None:
                console.print(
                    "[yellow]Warning:[/yellow] ~/.codex/hooks.json has a malformed SessionStart hook; "
                    "skipping guidance removal."
                )
            elif stripped != session_start:
                if stripped:
                    hooks_section["SessionStart"] = stripped
                elif "SessionStart" in hooks_section:
                    del hooks_section["SessionStart"]
                codex_hooks_path.write_text(json.dumps(codex_hooks, indent=2) + "\n", encoding="utf-8")
                console.print("[yellow]Guidance hook removed[/yellow] from ~/.codex/hooks.json")

    hooks_dir = Path.home() / ".claude" / "hooks"
    for name in ("ec-inject.sh", "entirecontext-guidance.md"):
        path = hooks_dir / name
        if path.exists():
            if name == "ec-inject.sh":
                content = path.read_text(encoding="utf-8")
                if "# EntireContext:" not in content:
                    continue
            elif _GUIDANCE_MARKER not in path.read_text(encoding="utf-8"):
                continue
            path.unlink()
            console.print(f"[yellow]Removed[/yellow] ~/.claude/hooks/{name}")


def init(
    no_hooks: bool = typer.Option(False, "--no-hooks", help="Skip hook and MCP installation"),
    no_git_hooks: bool = typer.Option(False, "--no-git-hooks", help="Skip git hook installation"),
    agent: str = typer.Option("claude", "--agent", help="Target agent integration (claude|codex|both)"),
):
    """Initialize EntireContext in current git repo and install agent hooks."""
    from ..core.project import init_project

    if not no_hooks:
        agent = _parse_agent_option(agent)

    try:
        project = init_project()
        if project.get("is_linked_worktree"):
            verb = "Joined existing" if project.get("joined_existing") else "Initialized"
            console.print(f"[green]{verb} logical project[/green] {project['name']} at {project['repo_path']}")
            console.print(f"  Workspace: {project['workspace_root']} (linked worktree)")
        else:
            console.print(f"[green]Initialized EntireContext[/green] in {project['repo_path']}")
        console.print(f"  Project: {project['name']} ({project['id'][:8]}...)")
        _print_legacy_worktree_db_warning(project.get("legacy_worktree_db"))
    except RuntimeError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)

    if no_hooks:
        console.print("  Run [bold]ec enable[/bold] to install Claude Code hooks.")
        return

    try:
        _install_integrations(project.get("workspace_root") or project["repo_path"], agent, no_git_hooks)
    except Exception as exc:
        retry = f"ec enable --agent {agent}"
        if no_git_hooks:
            retry += " --no-git-hooks"
        console.print(f"[yellow]Warning:[/yellow] hook installation failed: {exc}")
        console.print(f"  Run [bold]{retry}[/bold] to retry.")


def _legacy_worktree_db_message(legacy: dict) -> str:
    counts = []
    if legacy.get("session_count") is not None:
        counts.append(f"{legacy['session_count']} sessions")
    if legacy.get("decision_count") is not None:
        counts.append(f"{legacy['decision_count']} decisions")
    detail = f" ({', '.join(counts)})" if counts else ""
    return (
        f"Legacy per-worktree database found at {legacy['path']}{detail}. "
        "It was left untouched and is no longer used; this worktree now shares the logical project's database. "
        "Decisions referenced in docs (docs/adr, docs/specs, docs/plans, ROADMAP.md) can be copied with "
        "'ec decision verify-docs --promote-from <path>'; to merge all sessions, turns and decisions, run "
        "'ec project merge-worktree <worktree>' (dry run) and then add '--apply'."
    )


def _print_legacy_worktree_db_warning(legacy: dict | None) -> None:
    if legacy:
        console.print(f"[yellow]Warning:[/yellow] {_legacy_worktree_db_message(legacy)}")


def _git_capture(repo_path: str, args: list[str]) -> str | None:
    """Run a git command in repo_path. Returns stripped stdout, or None on any failure."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _has_custom_hooks_path(repo_path: str) -> bool:
    """True when core.hooksPath is set, which may point outside this repository.

    Presence, not truthiness: `core.hooksPath = ""` exits 0 with empty output, and treating
    that as unset makes `git rev-parse --git-path hooks` resolve to the repository root.
    """
    return _git_capture(repo_path, ["config", "--get", "core.hooksPath"]) is not None


def _resolve_hooks_dir(repo_path: str, create: bool = False) -> Path | None:
    """Resolve git's effective hooks directory. Returns None when it cannot be determined.

    In a linked worktree `.git` is a file, so `<repo>/.git/hooks` does not exist; git
    resolves the hooks path into the main repository instead. Callers must rule out
    `core.hooksPath` first — see `_has_custom_hooks_path`.
    """
    out = _git_capture(repo_path, ["rev-parse", "--git-path", "hooks"])
    if out is None:
        return None

    hooks_dir = Path(out)
    if not hooks_dir.is_absolute():
        hooks_dir = Path(repo_path) / hooks_dir
    if create:
        try:
            hooks_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
    return hooks_dir if hooks_dir.is_dir() else None


def _is_ec_git_hook(content: str, hook_name: str) -> bool:
    """Return whether a hook file exactly matches the EC-owned script shape."""
    expected_args = {
        "post-commit": ["hook", "handle", "--type", "PostCommit"],
        "pre-push": ["sync", "--if-enabled"],
    }.get(hook_name)
    lines = content.splitlines()
    if (
        expected_args is None
        or len(lines) != 3
        or lines[0] != "#!/bin/sh"
        or not lines[1].startswith("# EntireContext:")
    ):
        return False

    for tokens in _tokenizations(lines[2]):
        executable = _executable_name(tokens[0])
        if executable == "ec":
            args = tokens[1:]
        elif re.fullmatch(r"(?:python(?:\d+(?:\.\d+)*)?|pypy\d*)", executable) is not None:
            if tokens[1:3] != ["-m", "entirecontext.cli"]:
                continue
            args = tokens[3:]
        else:
            continue
        if args == expected_args:
            return True
    return False


def _install_git_hooks(repo_path: str) -> list[str]:
    """Install git hooks (post-commit, pre-push). Returns list of installed hook names."""
    if _has_custom_hooks_path(repo_path):
        console.print("[yellow]Warning:[/yellow] core.hooksPath is set; skipping git hook installation.")
        return []

    hooks_dir = _resolve_hooks_dir(repo_path, create=True)
    if hooks_dir is None:
        console.print("[yellow]Warning:[/yellow] could not resolve the git hooks directory; skipping git hooks.")
        return []

    installed = []
    ec_cmd = _resolve_ec_command(quote_path=True)

    post_commit_script = f"""#!/bin/sh
# EntireContext: create checkpoint on commit if active session
{ec_cmd.replace("hook handle", "hook handle --type PostCommit")}
"""
    pre_push_script = f"""#!/bin/sh
# EntireContext: sync on push if auto_sync_on_push is enabled
{ec_cmd.replace("hook handle", "sync --if-enabled")}
"""

    for name, script in [("post-commit", post_commit_script), ("pre-push", pre_push_script)]:
        hook_path = hooks_dir / name
        if hook_path.exists():
            content = hook_path.read_text(encoding="utf-8")
            if _is_ec_git_hook(content, name):
                hook_path.chmod(hook_path.stat().st_mode | stat.S_IEXEC)
                continue
            console.print(f"[yellow]Warning:[/yellow] {name} hook already exists and is not ours; leaving it alone.")
            continue
        hook_path.write_text(script, encoding="utf-8")
        hook_path.chmod(hook_path.stat().st_mode | stat.S_IEXEC)
        installed.append(name)

    return installed


def _remove_git_hooks(repo_path: str) -> list[str]:
    """Remove EntireContext git hooks. Returns list of removed hook names."""
    if _has_custom_hooks_path(repo_path):
        return []

    hooks_dir = _resolve_hooks_dir(repo_path)
    if hooks_dir is None:
        return []

    removed = []
    for name in ("post-commit", "pre-push"):
        hook_path = hooks_dir / name
        if hook_path.exists():
            content = hook_path.read_text(encoding="utf-8")
            if _is_ec_git_hook(content, name):
                hook_path.unlink()
                removed.append(name)

    return removed


def _is_ec_mcp_server(value: object) -> bool:
    """Return whether an MCP entry has a standard EC form eligible for explicit removal."""
    if not isinstance(value, dict) or set(value) != {"command", "args", "type"}:
        return False
    command = value["command"]
    args = value["args"]
    if not isinstance(command, str) or value["type"] != "stdio" or not isinstance(args, list):
        return False

    executable = _executable_name(command)
    if executable == "ec":
        return args == ["mcp", "serve"]
    return re.fullmatch(r"(?:python(?:\d+(?:\.\d+)*)?|pypy\d*)", executable) is not None and args == [
        "-m",
        "entirecontext.cli",
        "mcp",
        "serve",
    ]


def _remove_mcp_registration() -> bool:
    """Remove only the recognized EntireContext user-level MCP entry."""
    settings_path = Path.home() / ".claude" / "settings.json"
    if not settings_path.exists():
        return False

    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    mcp_servers = settings.get("mcpServers")
    if not isinstance(mcp_servers, dict) or not _is_ec_mcp_server(mcp_servers.get("entirecontext")):
        return False

    del mcp_servers["entirecontext"]
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return True


def _install_integrations(repo_path: str, agent: str, no_git_hooks: bool) -> None:
    """Install agent hooks, git hooks, and the user-level MCP server entry."""
    if agent in {"claude", "both"}:
        settings_path = Path(repo_path) / ".claude" / "settings.local.json"
        settings_path.parent.mkdir(parents=True, exist_ok=True)

        settings: dict = {}
        if settings_path.exists():
            settings = json.loads(settings_path.read_text(encoding="utf-8"))

        hooks = settings.setdefault("hooks", {})
        hook_timeouts = {
            "SessionStart": 5,
            "UserPromptSubmit": 5,
            "Stop": 10,
            "PostToolUse": 3,
            "SessionEnd": 5,
        }
        ec_hooks = {
            name: [
                {
                    "matcher": "",
                    "hooks": [
                        {"type": "command", "command": _resolve_ec_command(name, quote_path=True), "timeout": timeout}
                    ],
                }
            ]
            for name, timeout in hook_timeouts.items()
        }

        for hook_name, hook_configs in ec_hooks.items():
            existing = hooks.get(hook_name, [])
            existing = _strip_ec_hooks(existing)
            existing.extend(hook_configs)
            hooks[hook_name] = existing

        settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        console.print("[green]Hooks installed[/green] in .claude/settings.local.json")

    if not no_git_hooks:
        installed = _install_git_hooks(repo_path)
        if installed:
            console.print(f"[green]Git hooks installed:[/green] {', '.join(installed)}")

    if agent in {"codex", "both"}:
        _enable_codex_notify(repo_path)
        console.print("[green]Codex notify installed[/green] in ~/.codex/config.toml")

    if sys.platform == "win32":
        console.print("[yellow]Warning:[/yellow] Guidance injection hook requires sh; skipping on Windows.")
    else:
        inject_script_owned = _install_guidance_files()
        if not inject_script_owned:
            console.print(
                "[yellow]Warning:[/yellow] ~/.claude/hooks/ec-inject.sh exists and is not ours; "
                "skipping guidance hook registration."
            )

    if agent in {"claude", "both"}:
        user_settings_path = Path.home() / ".claude" / "settings.json"
        user_settings_path.parent.mkdir(parents=True, exist_ok=True)
        user_settings: dict | None = {}
        if user_settings_path.exists():
            user_settings = _read_json_object(user_settings_path)
            if user_settings is None:
                console.print(
                    "[yellow]Warning:[/yellow] ~/.claude/settings.json is malformed; skipping Claude settings update."
                )

        if user_settings is not None:
            user_settings_changed = False
            mcp_servers = user_settings.setdefault("mcpServers", {})
            if "entirecontext" not in mcp_servers:
                ec_bin = shutil.which("ec")
                mcp_servers["entirecontext"] = {
                    "command": str(Path(ec_bin).resolve()) if ec_bin else sys.executable,
                    "args": ["mcp", "serve"] if ec_bin else ["-m", "entirecontext.cli", "mcp", "serve"],
                    "type": "stdio",
                }
                user_settings_changed = True
                console.print("[green]MCP server configured[/green] in ~/.claude/settings.json")

            if sys.platform != "win32" and inject_script_owned:
                user_hooks = user_settings.setdefault("hooks", {})
                session_start = user_hooks.get("SessionStart", [])
                stripped = _strip_ec_inject_hooks(session_start)
                if stripped is None:
                    console.print(
                        "[yellow]Warning:[/yellow] ~/.claude/settings.json has a malformed SessionStart hook; "
                        "skipping guidance hook registration."
                    )
                else:
                    stripped.append({"hooks": [{"type": "command", "command": _INJECT_HOOK_COMMAND, "timeout": 5}]})
                    user_hooks["SessionStart"] = stripped
                    user_settings_changed = True
                    console.print("[green]Guidance hook registered[/green] in ~/.claude/settings.json")

            if user_settings_changed:
                user_settings_path.write_text(json.dumps(user_settings, indent=2) + "\n", encoding="utf-8")

    if (
        sys.platform != "win32"
        and inject_script_owned
        and agent in {"codex", "both"}
        and _register_guidance_hook_codex()
    ):
        console.print("[green]Guidance hook registered[/green] in ~/.codex/hooks.json")


def enable(
    no_git_hooks: bool = typer.Option(False, "--no-git-hooks", help="Skip git hook installation"),
    agent: str = typer.Option("claude", "--agent", help="Target agent integration (claude|codex|both)"),
):
    """Enable auto-capture by installing agent hooks."""
    from ..core.project import find_git_root

    agent = _parse_agent_option(agent)
    repo_path = find_git_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)

    _install_integrations(repo_path, agent, no_git_hooks)


def disable(
    agent: str = typer.Option("claude", "--agent", help="Target agent integration (claude|codex|both)"),
    remove_mcp: bool = typer.Option(False, "--remove-mcp", help="Also remove the standard user-level EC MCP entry"),
    remove_guidance: bool = typer.Option(
        False, "--remove-guidance", help="Also remove the global guidance injection hook and files"
    ),
):
    """Disable auto-capture by removing selected repository and agent integrations."""
    from ..core.project import find_git_root

    agent = _parse_agent_option(agent)
    repo_path = find_git_root()
    if not repo_path:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)

    if agent in {"claude", "both"}:
        local_settings_path = Path(repo_path) / ".claude" / "settings.local.json"
        settings_path = Path(repo_path) / ".claude" / "settings.json"
        changed = False

        for path in [local_settings_path, settings_path]:
            if not path.exists():
                continue
            settings = json.loads(path.read_text(encoding="utf-8"))
            hooks = settings.get("hooks", {})
            path_changed = False
            for hook_name in list(hooks.keys()):
                original = hooks[hook_name]
                filtered = _strip_ec_hooks(original)
                if filtered != original:
                    path_changed = True
                    changed = True
                if filtered:
                    hooks[hook_name] = filtered
                elif original:
                    del hooks[hook_name]
            if path_changed:
                path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")

        if changed:
            console.print("[yellow]Hooks removed[/yellow] from .claude/settings.local.json")
        else:
            console.print("No EntireContext hooks found.")

    removed = _remove_git_hooks(repo_path)
    if removed:
        console.print(f"[yellow]Git hooks removed:[/yellow] {', '.join(removed)}")

    if agent in {"codex", "both"}:
        if _disable_codex_notify(repo_path):
            console.print("[yellow]Codex notify removed[/yellow] from ~/.codex/config.toml")
        else:
            console.print("No Codex notify integration found.")
    if remove_mcp:
        if _remove_mcp_registration():
            console.print("[yellow]MCP server removed[/yellow] from ~/.claude/settings.json")
        else:
            console.print("No standard EntireContext MCP registration found.")
    if remove_guidance:
        _remove_guidance_injection()


def status(
    agent: str = typer.Option("claude", "--agent", help="View status for claude|codex|both"),
):
    """Show EntireContext capture status."""
    from ..core.project import find_project_root
    from ..core.project import get_status

    agent = _parse_agent_option(agent)
    st = get_status()

    if not st.get("initialized"):
        console.print("[yellow]EntireContext is not initialized in this repository.[/yellow]")
        console.print("Run [bold]ec init[/bold] to get started.")
        return

    table = Table(title="EntireContext Status")
    table.add_column("Property", style="bold")
    table.add_column("Value")

    p = st["project"]
    lp = st.get("logical_project") or p
    ws = st.get("workspace") or {}
    table.add_row("Logical project", f"{lp['name']} ({lp['id'][:8]}...)")
    table.add_row("Project root", lp["repo_path"])
    if lp.get("git_common_dir"):
        table.add_row("Git common dir", lp["git_common_dir"])
    if ws.get("root"):
        marker = " (linked worktree)" if ws.get("is_linked") else ""
        table.add_row("Active workspace", f"{ws['root']}{marker}")
        table.add_row("Branch", ws.get("branch") or "(detached)")
    table.add_row("Sessions", str(st["session_count"]))
    if "workspace_session_count" in st:
        table.add_row("Workspace sessions", str(st["workspace_session_count"]))
    table.add_row("Turns", str(st["turn_count"]))
    table.add_row("Checkpoints", str(st["checkpoint_count"]))

    if st["active_session"]:
        s = st["active_session"]
        table.add_row("Active Session", f"{s['id'][:8]}... ({s['total_turns']} turns)")
    else:
        table.add_row("Active Session", "None")

    legacy = st.get("legacy_worktree_db")
    if legacy:
        table.add_row("[yellow]Legacy worktree DB[/yellow]", legacy["path"])

    repo_path = find_project_root()
    if repo_path and agent in {"codex", "both"}:
        from ..db import get_db

        conn = get_db(repo_path)
        try:
            codex_sessions = conn.execute("SELECT COUNT(*) FROM sessions WHERE session_type = 'codex'").fetchone()[0]
            codex_turns = conn.execute(
                """SELECT COUNT(*)
                   FROM turns t JOIN sessions s ON s.id = t.session_id
                   WHERE s.session_type = 'codex'"""
            ).fetchone()[0]
        finally:
            conn.close()
        table.add_row("Codex Sessions", str(codex_sessions))
        table.add_row("Codex Turns", str(codex_turns))

    console.print(table)
    _print_legacy_worktree_db_warning(legacy)


def config(
    key: str | None = typer.Argument(None, help="Config key (dotted notation, e.g. capture.auto_capture)"),
    value: str | None = typer.Argument(None, help="Value to set"),
):
    """Get or set configuration."""
    from ..core.config import get_config_value, load_config, save_config
    from ..core.project import find_project_root

    repo_path = find_project_root()

    if key is None:
        cfg = load_config(repo_path)
        console.print_json(data=cfg)
        return

    if value is None:
        cfg = load_config(repo_path)
        val = get_config_value(cfg, key)
        if val is None:
            console.print(f"[yellow]Key not found:[/yellow] {key}")
        else:
            console.print(f"{key} = {val}")
        return

    save_config(repo_path, key, value)
    console.print(f"[green]Set[/green] {key} = {value}")


def _is_entirecontext_checkout(repo_path: str) -> bool:
    root = Path(repo_path)
    try:
        with (root / "pyproject.toml").open("rb") as file:
            project = tomllib.load(file).get("project")
    except (OSError, tomllib.TOMLDecodeError):
        return False
    return (
        isinstance(project, dict)
        and project.get("name") == "entirecontext"
        and (root / "src" / "entirecontext").is_dir()
    )


def _running_from_checkout_source(repo_path: str) -> bool:
    expected = Path(repo_path) / "src" / "entirecontext" / "cli" / "project_cmds.py"
    return Path(__file__).resolve() == expected.resolve()


def _build_provenance_warning(repo_path: str) -> str | None:
    if not _is_entirecontext_checkout(repo_path) or _running_from_checkout_source(repo_path):
        return None

    from ..core.git_utils import get_current_commit

    checkout_sha = get_current_commit(repo_path)
    reinstall_step = (
        "\"uv tool install --force '.[mcp]'\" from this checkout. "
        "Add any other extras you use, for example '.[mcp,semantic]'."
    )
    reinstall = f"Run {reinstall_step}"
    if checkout_sha is None:
        return (
            "Build provenance unavailable: could not resolve checkout HEAD. "
            "Create or check out a commit before rebuilding the installed ec executable."
        )
    if BUILD_SHA is None:
        return f"Build provenance unavailable for the installed ec executable. {reinstall}"
    if BUILD_DIRTY:
        return (
            f"Build provenance is dirty at {BUILD_SHA[:7]} and cannot prove checkout equivalence. "
            f"Commit or restore tracked changes, then run {reinstall_step}"
        )
    if BUILD_SHA != checkout_sha:
        return (
            f"Build provenance mismatch: installed build {BUILD_SHA[:7]} "
            f"does not match checkout {checkout_sha[:7]}. {reinstall}"
        )
    return None


def _active_python_version() -> tuple[int, int]:
    return sys.version_info[:2]


def _configured_python_version() -> tuple[int, int] | None:
    try:
        config = (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8")
        match = re.search(r"(?m)^version_info\s*=\s*(\d+)\.(\d+)(?:\.\d+)?\s*$", config)
        if match is None:
            return None
        return int(match.group(1)), int(match.group(2))
    except (OSError, UnicodeError, ValueError):
        return None


def _python_interpreter_drift_warning(repo_path: str) -> str | None:
    configured = _configured_python_version()
    active = _active_python_version()
    if configured is None or configured == active:
        return None

    install_target = "'.[mcp]'" if _is_entirecontext_checkout(repo_path) else "'entirecontext[mcp]'"
    return (
        f"Python interpreter drift: virtual environment configured {configured[0]}.{configured[1]}, "
        f"active {active[0]}.{active[1]}. Recreate the tool environment; "
        "'uv tool install --force' can leave the stale interpreter binding in place. "
        'Run "uv tool uninstall entirecontext", then '
        f'"uv tool install --managed-python --python 3.13 {install_target}".'
    )


def doctor(
    agent: str = typer.Option("claude", "--agent", help="Validate claude|codex|both integrations"),
):
    """Diagnose EntireContext issues."""
    from ..core.project import detect_legacy_worktree_db, get_repo_roots

    agent = _parse_agent_option(agent)
    issues: list[str] = []
    warnings: list[str] = []

    roots = get_repo_roots()
    if not roots:
        console.print("[red]Not in a git repository.[/red]")
        raise typer.Exit(1)
    repo_path = roots.workspace_root
    project_root = roots.project_root

    provenance_warning = _build_provenance_warning(repo_path)
    if provenance_warning is not None:
        warnings.append(provenance_warning)

    interpreter_warning = _python_interpreter_drift_warning(repo_path)
    if interpreter_warning is not None:
        warnings.append(interpreter_warning)

    ec_dir = Path(project_root) / ".entirecontext"
    if not ec_dir.exists():
        issues.append("EntireContext not initialized. Run 'ec init'.")
    else:
        db_path = ec_dir / "db" / "local.db"
        if not db_path.exists():
            issues.append("Database missing. Run 'ec init'.")
        else:
            from ..db import SCHEMA_VERSION, get_current_version, get_db

            conn = get_db(project_root)
            try:
                v = get_current_version(conn)
                if v < SCHEMA_VERSION:
                    warnings.append(f"Schema version {v} < {SCHEMA_VERSION}. Migration needed.")

                unsynced = conn.execute(
                    """SELECT COUNT(*) FROM checkpoints
                    WHERE created_at > COALESCE(
                        (SELECT last_export_at FROM sync_metadata WHERE id = 1),
                        '1970-01-01'
                    )"""
                ).fetchone()[0]
                if unsynced > 0:
                    warnings.append(f"{unsynced} checkpoints not synced to shadow branch.")
            finally:
                conn.close()

    if agent in {"claude", "both"}:
        local_settings_path = Path(repo_path) / ".claude" / "settings.local.json"
        settings_path = Path(repo_path) / ".claude" / "settings.json"
        active_settings_path = local_settings_path if local_settings_path.exists() else settings_path
        if not active_settings_path.exists():
            hint = " in this worktree (hooks are installed per checkout)" if roots.is_linked_worktree else ""
            warnings.append(f"No .claude/settings.local.json found. Run 'ec enable'{hint}.")
        else:
            settings = json.loads(active_settings_path.read_text(encoding="utf-8"))
            hooks = settings.get("hooks", {})
            ec_hooks_found = any(
                any(_is_ec_hook(h) for h in hooks.get(k, []))
                for k in ["SessionStart", "UserPromptSubmit", "Stop", "PostToolUse", "SessionEnd"]
            )
            if not ec_hooks_found:
                warnings.append("EntireContext hooks not installed. Run 'ec enable'.")

    codex_cfg_path = _codex_user_config_path()
    try:
        codex_cfg: dict | None = _read_toml_file(codex_cfg_path)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        codex_cfg = None
        warnings.append(f"Cannot read ~/.codex/config.toml: {exc}")
    else:
        servers = codex_cfg.get("mcp_servers")
        ec_server = servers.get("entirecontext") if isinstance(servers, dict) else None
        env_vars = ec_server.get("env_vars") if isinstance(ec_server, dict) else None
        # Codex passes only listed variables to MCP servers; without this one, backend calls record into user sessions.
        if isinstance(ec_server, dict) and not (isinstance(env_vars, list) and "EC_BACKEND_CALL" in env_vars):
            # TOML rejects a second env_vars key, so name the existing list when there is one.
            fix = (
                'Add env_vars = ["EC_BACKEND_CALL"] to [mcp_servers.entirecontext]'
                if env_vars is None
                else 'Add "EC_BACKEND_CALL" to the existing env_vars in [mcp_servers.entirecontext]'
            )
            warnings.append(
                f"Codex MCP server 'entirecontext' does not pass EC_BACKEND_CALL. {fix} in ~/.codex/config.toml."
            )

    if agent in {"codex", "both"}:
        if not codex_cfg_path.exists():
            warnings.append("No ~/.codex/config.toml found. Run 'ec enable --agent codex'.")
        elif codex_cfg is not None:
            notify = codex_cfg.get("notify")
            if not (isinstance(notify, list) and all(isinstance(x, str) for x in notify)):
                warnings.append("Codex notify not configured. Run 'ec enable --agent codex'.")
            elif not _is_ec_codex_notify_command(notify):
                warnings.append("Codex notify does not point to EntireContext hook.")
            else:
                state = _read_global_state()
                repos = state.get("repos", {})
                repo_enrolled = repo_path in repos or project_root in repos
                legacy_state = Path(project_root) / ".entirecontext" / "state" / "codex_notify.json"
                if not repo_enrolled and not legacy_state.exists():
                    warnings.append(
                        "This repo is not enrolled for Codex capture. Run 'ec enable --agent codex' in this repo."
                    )

    if agent in {"claude", "both"}:
        user_settings_path = Path.home() / ".claude" / "settings.json"
        if user_settings_path.exists():
            user_settings = json.loads(user_settings_path.read_text(encoding="utf-8"))
            if "entirecontext" not in user_settings.get("mcpServers", {}):
                warnings.append("MCP server not configured. Run 'ec enable' to add MCP support.")
        else:
            warnings.append("MCP server not configured. Run 'ec enable' to add MCP support.")

    legacy = detect_legacy_worktree_db(roots)
    if legacy:
        warnings.append(_legacy_worktree_db_message(legacy))

    if issues:
        for issue in issues:
            console.print(f"[red]ERROR:[/red] {escape(issue)}")
    if warnings:
        for warning in warnings:
            console.print(f"[yellow]WARN:[/yellow] {escape(warning)}")
    if not issues and not warnings:
        console.print("[green]All checks passed.[/green]")


project_app = typer.Typer(help="Logical project maintenance")


@project_app.command("merge-worktree")
def merge_worktree_cmd(
    path: str = typer.Argument(..., help="Linked worktree path, or its legacy .entirecontext/db/local.db"),
    apply: bool = typer.Option(False, "--apply", help="Write the merge (default: dry run)"),
    json_output: bool = typer.Option(False, "--json", help="Print the report as JSON"),
):
    """Merge a legacy per-worktree database into the logical project's database."""
    from ..core.worktree_merge import WorktreeMergeError, merge_worktree

    try:
        report = merge_worktree(path, apply=apply)
    except WorktreeMergeError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    if json_output:
        typer.echo(json.dumps(report.to_dict(), indent=2))
        return
    _print_merge_report(report)


def _print_merge_report(report) -> None:
    from ..core.worktree_merge import UNLINKED_CONTENT

    mode = "Applied" if report.applied else "Dry run"
    console.print(f"[bold]{mode}:[/bold] {report.source_db} -> {report.project_root}")
    console.print(f"Source schema: v{report.source_version}")
    table = Table(title="Rows")
    table.add_column("Table")
    table.add_column("New", justify="right")
    table.add_column("Identical", justify="right")
    for name in sorted(set(report.inserted) | set(report.identical)):
        table.add_row(name, str(report.inserted.get(name, 0)), str(report.identical.get(name, 0)))
    console.print(table)
    verb = "Inserted" if report.applied else "Would insert"
    console.print(f"{verb} {report.inserted_total} rows")
    if report.content:
        console.print("Content files: " + ", ".join(f"{k}={v}" for k, v in sorted(report.content.items())))
    for issue in report.content_issues:
        note = "; row not merged" if issue["status"] in UNLINKED_CONTENT else ""
        console.print(
            f"[yellow]content {issue['status']}:[/yellow] {issue['content_path']} (turn {issue['turn_id']}{note})"
        )
    for item in report.divergent:
        console.print(
            f"[yellow]divergent[/yellow] {item['table']} {item['key']}: {', '.join(item['columns'])} (kept canonical)"
        )
    for item in report.collisions:
        console.print(f"[yellow]collision[/yellow] {item['table']} {item['key']}: {item['error']} (skipped)")
    if report.skipped_tables:
        console.print("Not merged (per-database state): " + ", ".join(report.skipped_tables))
    if report.applied:
        console.print(f"Source backup: {report.source_backup}")
        console.print(f"Canonical backup: {report.target_backup}")
        console.print(f"Removed {report.repo_index_removed} stale global index row(s)")
        console.print("The source database was left in place; delete it yourself once you have checked the result.")
    else:
        console.print("Nothing was written. Re-run with --apply to merge.")


def register(app: typer.Typer) -> None:
    app.add_typer(project_app, name="project")
    app.command()(init)
    app.command()(enable)
    app.command()(disable)
    app.command()(status)
    app.command()(config)
    app.command()(doctor)
