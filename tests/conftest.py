"""Shared fixtures for E2E tests."""

from __future__ import annotations

import json
import os
import subprocess

import pytest

import tests.conftest_hypothesis  # noqa: F401


def git_commit_env() -> dict[str, str]:
    """Environment for subprocess git commits that must pass ``env=`` explicitly.

    ``env=`` replaces the inherited environment rather than extending it, so a
    hand-built mapping silently drops the variables ``hermetic_git_config`` sets
    and lets host configuration back in. Building on ``os.environ`` keeps the
    isolation, and carries PATH along without a separate lookup.
    """
    return {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@test.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@test.com",
    }


@pytest.fixture(autouse=True)
def hermetic_git_config(monkeypatch):
    """Isolate every git invocation from the host's global and system config.

    Whatever the developer has set globally — commit.gpgsign, signing keys,
    aliases, hook paths — otherwise leaks into the repos these tests build, so a
    test's outcome depends on whose machine it runs on. Individual fixtures used
    to disable commit.gpgsign one at a time; each new call site reintroduced the
    same failure until it was patched too.
    """
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


def pytest_configure(config):
    """Give every Rich console a fixed, wide terminal before any CLI module loads.

    The CLI modules create their consoles at import time, and a Console reads
    ``COLUMNS`` once, in its constructor. The runner's terminal width therefore
    decided where Rich wrapped output, so phrase assertions passed or failed by
    machine. Setting the variable per test is too late. ``LINES`` is set too,
    because Rich returns 80 columns on a dumb terminal unless both are set.
    """
    os.environ["COLUMNS"] = "200"
    os.environ["LINES"] = "50"


@pytest.fixture(autouse=True)
def reset_mcp_runtime_cache(monkeypatch):
    """Reset the module-level repo-path caches in mcp.runtime and core.repo_roots between tests."""
    from entirecontext.core.repo_roots import clear_repo_roots_cache
    from entirecontext.mcp import runtime

    monkeypatch.setattr(runtime, "_cached_repo_path", None)
    monkeypatch.setattr(runtime, "_workspace_roots", {})
    clear_repo_roots_cache()
    yield
    clear_repo_roots_cache()


@pytest.fixture
def git_repo(tmp_path):
    """Create a real git repo in a temp directory."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "test@test.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "commit.gpgsign", "false"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"],
        check=True,
        capture_output=True,
    )
    return repo


def _add_linked_worktree(main, linked):
    subprocess.run(
        ["git", "-C", str(main), "worktree", "add", "-b", "wt", str(linked)],
        check=True,
        capture_output=True,
    )
    assert (linked / ".git").is_file()
    return linked


@pytest.fixture
def linked_worktree(git_repo, tmp_path):
    """A real ``git worktree add`` checkout (branch ``wt``) of ``git_repo``.

    Yields ``(main, linked)``; nothing is initialized.
    """
    linked = _add_linked_worktree(git_repo, tmp_path / "linked")
    return git_repo, linked


@pytest.fixture
def ec_worktree(ec_repo, tmp_path):
    """Linked worktree (branch ``wt``) of an EntireContext-initialized main checkout.

    Yields ``(main, linked)``.
    """
    linked = _add_linked_worktree(ec_repo, tmp_path / "linked")
    return ec_repo, linked


@pytest.fixture
def legacy_worktree_db(linked_worktree):
    """A pre-v21 style ``<linked>/.entirecontext/db/local.db`` with one project/session/decision.

    Built with raw ``sqlite3.connect`` so it bypasses the ``get_db`` linked-worktree guard.
    Yields ``(main, linked, db_path)``.
    """
    import sqlite3

    from entirecontext.db.connection import _configure_connection, _ECConnection
    from entirecontext.db.migration import init_schema

    main, linked = linked_worktree
    db_dir = linked / ".entirecontext" / "db"
    db_dir.mkdir(parents=True)
    db_path = db_dir / "local.db"
    conn = sqlite3.connect(str(db_path), factory=_ECConnection)
    _configure_connection(conn)
    init_schema(conn)
    conn.execute(
        "INSERT INTO projects (id, name, repo_path) VALUES (?, ?, ?)",
        ("legacy-project", linked.name, str(linked)),
    )
    conn.execute(
        "INSERT INTO sessions (id, project_id, session_type, started_at, last_activity_at) "
        "VALUES ('legacy-session', 'legacy-project', 'claude', datetime('now'), datetime('now'))"
    )
    conn.execute("INSERT INTO decisions (id, title) VALUES ('legacy-decision', 'Legacy decision')")
    conn.close()
    return main, linked, db_path


@pytest.fixture
def isolated_global_db(tmp_path, monkeypatch):
    """Isolate global DB to temp dir to avoid polluting user's real DB."""
    global_dir = tmp_path / "global_ec" / "db"
    global_dir.mkdir(parents=True)
    monkeypatch.setattr("entirecontext.db.connection._GLOBAL_DB_DIR", global_dir)
    monkeypatch.setattr("entirecontext.db.connection._GLOBAL_DB_PATH", global_dir / "ec.db")
    return global_dir


@pytest.fixture
def isolated_global_config(tmp_path, monkeypatch):
    """Isolate global config to temp dir."""
    config_path = tmp_path / "global_ec" / "config.toml"
    monkeypatch.setattr("entirecontext.core.config._GLOBAL_CONFIG_PATH", config_path)
    return config_path


@pytest.fixture
def subprocess_isolated_home(tmp_path, monkeypatch, isolated_global_db):
    """HOME env var isolation for subprocesses.

    ``isolated_global_db`` patches module-level ``_GLOBAL_DB_DIR`` —
    in-process Python state only. Subprocesses re-import and resolve
    ``Path.home() / ".entirecontext"`` afresh, hitting the user's real
    ``~/.entirecontext``. Setting HOME redirects subprocess
    ``Path.home()`` to a tmp dir. Layered atop ``isolated_global_db``
    so existing tests are unaffected.
    """
    home = tmp_path / "subprocess_home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture
def ec_repo(git_repo, isolated_global_db):
    """Git repo with EntireContext initialized."""
    from entirecontext.core.project import init_project

    init_project(str(git_repo))
    return git_repo


@pytest.fixture
def ec_db(ec_repo):
    """DB connection to initialized EC repo."""
    from entirecontext.db import get_db

    conn = get_db(str(ec_repo))
    yield conn
    conn.close()


@pytest.fixture
def multi_ec_repos(tmp_path, isolated_global_db):
    """Create two git repos with EntireContext initialized and seeded data."""
    from entirecontext.core.project import init_project
    from entirecontext.db import get_db, check_and_migrate
    from entirecontext.core.session import create_session
    from entirecontext.core.turn import create_turn

    repos = {}
    for name in ("frontend", "backend"):
        repo = tmp_path / name
        repo.mkdir()
        subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.email", "test@test.com"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.name", "Test"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "config", "commit.gpgsign", "false"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"],
            check=True,
            capture_output=True,
        )

        project = init_project(str(repo))
        conn = get_db(str(repo))
        check_and_migrate(conn)

        session = create_session(conn, project["id"], session_id=f"{name}-session-1")
        create_turn(
            conn,
            session["id"],
            turn_number=1,
            user_message=f"implement auth module for {name}",
            assistant_summary=f"Added authentication logic to {name} service",
            turn_status="completed",
        )
        create_turn(
            conn,
            session["id"],
            turn_number=2,
            user_message=f"add tests for {name} api",
            assistant_summary=f"Created test suite for {name} API endpoints",
            turn_status="completed",
        )
        conn.close()
        repos[name] = repo

    return repos


@pytest.fixture
def transcript_file(tmp_path):
    """Factory to create sample Claude Code transcript JSONL files."""

    def _make(messages, name="transcript.jsonl"):
        path = tmp_path / name
        lines = [json.dumps(m) for m in messages]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(path)

    return _make
