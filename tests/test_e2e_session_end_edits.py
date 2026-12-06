"""E2E: SessionEnd inference sees the files each turn really changed (schema v24).

These tests drive the real hook handlers (``on_session_start``, ``on_user_prompt``,
``on_tool_use`` and ``on_session_end``) against a real Git repository, and assert the
``session_end`` rows inference writes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from entirecontext.core.checkpoint import create_checkpoint
from entirecontext.core.decisions import create_decision, link_decision_to_file
from entirecontext.core.futures import add_feedback, create_assessment
from entirecontext.core.session import create_session
from entirecontext.core.telemetry import record_retrieval_event, record_retrieval_selection
from entirecontext.core.turn import create_turn
from entirecontext.db import get_db
from entirecontext.hooks.session_lifecycle import on_session_end, on_session_start
from entirecontext.hooks.turn_capture import on_tool_use, on_user_prompt

CONFIG = """\
[decisions]
auto_extract = false
infer_applied_on_session_end = true

[futures]
assess_enrich_on_session_end = false
"""


def _prime_repo(repo: Path, files: dict[str, str]) -> None:
    """Write the quiet config, then commit ``files`` (repo-relative text)."""
    config = repo / ".entirecontext" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(CONFIG, encoding="utf-8")

    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    _git(repo, "add", "--", *sorted(files))
    _git(repo, "commit", "-m", "seed files")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _project_id(conn) -> str:
    return conn.execute("SELECT id FROM projects LIMIT 1").fetchone()["id"]


def _start_session(repo: Path, prompt: str = "Carry the surfaced decision through") -> str:
    sid = f"u2-{uuid.uuid4()}"
    cwd = str(repo)
    on_session_start({"session_id": sid, "cwd": cwd, "source": "startup"})
    on_user_prompt({"session_id": sid, "cwd": cwd, "prompt": prompt})
    return sid


def _turn(conn, session_id: str):
    return conn.execute(
        "SELECT * FROM turns WHERE session_id = ? ORDER BY turn_number DESC LIMIT 1",
        (session_id,),
    ).fetchone()


def _surface(conn, session_id: str, turn_id: str, result_type: str, result_id: str) -> dict:
    event = record_retrieval_event(
        conn,
        source="hook",
        search_type="user_prompt",
        target=result_type,
        query="carry through",
        result_count=1,
        latency_ms=1,
        session_id=session_id,
        turn_id=turn_id,
    )
    return record_retrieval_selection(
        conn,
        event["id"],
        result_type=result_type,
        result_id=result_id,
        session_id=session_id,
        turn_id=turn_id,
    )


def _decision_pointing_at(repo: Path, session_id: str, rel_path: str) -> dict:
    """Surface a decision that names ``rel_path`` on the session's current turn."""
    conn = get_db(str(repo))
    try:
        turn = _turn(conn, session_id)
        decision = create_decision(conn, title=f"Honor {rel_path}")
        link_decision_to_file(conn, decision["id"], rel_path)
        selection = _surface(conn, session_id, turn["id"], "decision", decision["id"])
        return {"turn_id": turn["id"], "decision_id": decision["id"], "selection_id": selection["id"]}
    finally:
        conn.close()


def _tool(repo: Path, session_id: str, name: str, tool_input: dict, **extra) -> None:
    payload = {"session_id": session_id, "cwd": str(repo), "tool_name": name, "tool_input": tool_input, **extra}
    on_tool_use(payload)


def _files_modified(conn, session_id: str) -> list[str]:
    raw = _turn(conn, session_id)["files_modified"]
    assert raw is not None
    return json.loads(raw)


def _application_rows(conn, selection_id: str) -> list[tuple[str, str]]:
    return [
        (row["application_type"], row["provenance"])
        for row in conn.execute(
            "SELECT application_type, provenance FROM context_applications WHERE retrieval_selection_id = ?",
            (selection_id,),
        ).fetchall()
    ]


def _outcome_rows(conn, decision_id: str) -> list[tuple[str, str]]:
    return [
        (row["outcome_type"], row["provenance"])
        for row in conn.execute(
            "SELECT outcome_type, provenance FROM decision_outcomes WHERE decision_id = ?",
            (decision_id,),
        ).fetchall()
    ]


def test_late_lowercase_edit_writes_session_end_rows(ec_repo, tmp_path):
    """S1 + SC5: a lowercase omp ``edit`` reaches SessionEnd inference within budget."""
    _prime_repo(ec_repo, {"src/x.py": "print('x')\n", "src/unrelated.py": "pass\n"})
    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/x.py")

    _tool(ec_repo, sid, "read", {"path": str(ec_repo / "src" / "x.py")})
    _tool(ec_repo, sid, "edit", {"path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
        assert _turn(conn, sid)["turn_status"] == "in_progress"
    finally:
        conn.close()

    # SC5: the real SessionEnd entry point must finish well inside the 2 s bridge budget.
    home = tmp_path / "session_end_home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home)}
    payload = json.dumps({"session_id": sid, "cwd": str(ec_repo), "hook_type": "SessionEnd"})
    started = time.perf_counter()
    result = subprocess.run(
        [sys.executable, "-m", "entirecontext.cli", "hook", "handle", "--type", "SessionEnd"],
        input=payload,
        text=True,
        capture_output=True,
        cwd=str(ec_repo),
        env=env,
        timeout=30,
    )
    elapsed = time.perf_counter() - started
    assert result.returncode == 0, (result.stdout[-2000:], result.stderr[-2000:])
    assert elapsed < 2.0, f"SessionEnd took {elapsed:.3f}s"

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
        assert _application_rows(conn, pointed["selection_id"]) == [("decision_change", "session_end")]
        assert _outcome_rows(conn, pointed["decision_id"]) == [("accepted", "session_end")]
    finally:
        conn.close()


def test_read_a_edit_b_writes_no_row(ec_repo):
    """S2: reading a decision's file is not modifying it."""
    _prime_repo(ec_repo, {"src/a.py": "a\n", "src/b.py": "b\n"})
    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/a.py")

    _tool(ec_repo, sid, "read", {"file_path": str(ec_repo / "src" / "a.py")})
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "src" / "b.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/b.py"]
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _application_rows(conn, pointed["selection_id"]) == []
        assert _outcome_rows(conn, pointed["decision_id"]) == []
    finally:
        conn.close()


def test_failed_edit_is_not_a_modification(ec_repo):
    """A tool result flagged ``is_error`` changed nothing."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/x.py")

    _tool(ec_repo, sid, "edit", {"path": str(ec_repo / "src" / "x.py")}, is_error=True)

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == []
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _application_rows(conn, pointed["selection_id"]) == []
        assert _outcome_rows(conn, pointed["decision_id"]) == []
    finally:
        conn.close()


def test_nested_worktree_edit_matches_decision_file(ec_repo):
    """S3: a linked worktree edit is stored relative to the worktree root."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    worktree = ec_repo / ".worktrees" / "wt"
    _git(ec_repo, "worktree", "add", "-b", "wt", str(worktree))
    assert (worktree / ".git").is_file()

    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/x.py")

    _tool(ec_repo, sid, "edit", {"path": str(worktree / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _application_rows(conn, pointed["selection_id"]) == [("decision_change", "session_end")]
        assert _outcome_rows(conn, pointed["decision_id"]) == [("accepted", "session_end")]
    finally:
        conn.close()


def test_foreign_nested_repo_edit_is_not_recorded(ec_repo):
    """S3: a nested checkout of another project is not this project's modification."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    foreign = ec_repo / "vendor" / "other"
    (foreign / "src").mkdir(parents=True)
    (foreign / "src" / "x.py").write_text("foreign\n", encoding="utf-8")
    _git_init(foreign)

    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/x.py")

    _tool(ec_repo, sid, "edit", {"path": str(foreign / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == []
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _application_rows(conn, pointed["selection_id"]) == []
        assert _outcome_rows(conn, pointed["decision_id"]) == []
    finally:
        conn.close()


def _git_init(path: Path) -> None:
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)


def test_lesson_overlap_writes_lesson_application(ec_repo):
    """S6: a surfaced, agreed assessment whose commit touched the edited file applies."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    commit = _git(ec_repo, "rev-parse", "HEAD").stdout.strip()

    sid = _start_session(ec_repo)
    conn = get_db(str(ec_repo))
    try:
        turn = _turn(conn, sid)
        checkpoint = create_checkpoint(conn, session_id=sid, git_commit_hash=commit, diff_summary="src/x.py | 1 +\n")
        assessment = create_assessment(
            conn,
            checkpoint_id=checkpoint["id"],
            verdict="neutral",
            impact_summary="Keep src/x.py disciplined",
            model_name="rule-based",
        )
        add_feedback(conn, assessment["id"], "agree", "worked well")
        selection = _surface(conn, sid, turn["id"], "assessment", assessment["id"])
    finally:
        conn.close()

    _tool(ec_repo, sid, "edit", {"path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _application_rows(conn, selection["id"]) == [("lesson_applied", "session_end")]
    finally:
        conn.close()


def test_claude_edit_records_files_modified(ec_repo):
    """S7: Claude Code's ``Edit`` payload records the same per-file truth."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/x.py")

    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _application_rows(conn, pointed["selection_id"]) == [("decision_change", "session_end")]
        assert _outcome_rows(conn, pointed["decision_id"]) == [("accepted", "session_end")]
    finally:
        conn.close()


@pytest.mark.parametrize(("tools_used", "expected_rows"), [(["write"], 0), (["Write"], 1)])
def test_legacy_turn_keeps_current_rule(ec_repo, tools_used, expected_rows):
    """S7: a NULL ``files_modified`` row keeps the exact pre-v24 rule (case-sensitive tools)."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})

    conn = get_db(str(ec_repo))
    try:
        session = create_session(conn, _project_id(conn), session_type="claude")
        turn = create_turn(
            conn,
            session["id"],
            turn_number=1,
            user_message="historical turn",
            files_touched=json.dumps(["src/x.py"]),
            tools_used=json.dumps(tools_used),
        )
        decision = create_decision(conn, title="Historical decision")
        link_decision_to_file(conn, decision["id"], "src/x.py")
        selection = _surface(conn, session["id"], turn["id"], "decision", decision["id"])
        sid = session["id"]
        assert conn.execute("SELECT files_modified FROM turns WHERE id = ?", (turn["id"],)).fetchone()[0] is None
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        # SessionEnd completes the turn but never invents modified files for it.
        assert conn.execute("SELECT files_modified FROM turns WHERE session_id = ?", (sid,)).fetchone()[0] is None
        assert len(_application_rows(conn, selection["id"])) == expected_rows
        assert len(_outcome_rows(conn, decision["id"])) == expected_rows
    finally:
        conn.close()


def test_session_end_completes_open_turns(ec_repo):
    """The deviation addendum: SessionEnd completes in-progress turns and changes nothing else."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    sid = _start_session(ec_repo)
    _tool(ec_repo, sid, "edit", {"path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        before = _turn(conn, sid)
        assert before["turn_status"] == "in_progress"
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        after = _turn(conn, sid)
        assert after["turn_status"] == "completed"
        assert after["tools_used"] == before["tools_used"]
        assert after["files_modified"] == before["files_modified"] == json.dumps(["src/x.py"])
        assert after["files_touched"] == before["files_touched"]
    finally:
        conn.close()


def test_files_touched_keeps_its_key_set(ec_repo):
    """``files_touched`` still takes only ``file_path`` and ``path``; wider keys feed ``files_modified`` only."""
    _prime_repo(ec_repo, {"src/a.py": "a\n", "src/b.py": "b\n", "nb/x.ipynb": "{}\n"})
    sid = _start_session(ec_repo)

    _tool(ec_repo, sid, "NotebookEdit", {"notebook_path": str(ec_repo / "nb" / "x.ipynb")})
    _tool(
        ec_repo,
        sid,
        "edit",
        {"edits": [{"file_path": str(ec_repo / "src" / "a.py")}, {"file_path": str(ec_repo / "src" / "b.py")}]},
    )

    conn = get_db(str(ec_repo))
    try:
        assert json.loads(_turn(conn, sid)["files_touched"]) == []
        assert _files_modified(conn, sid) == ["nb/x.ipynb", "src/a.py", "src/b.py"]
    finally:
        conn.close()


def test_turn_open_across_upgrade_keeps_legacy_rule(ec_repo):
    """A turn opened before v24 (NULL ``files_modified``) stays NULL, so its earlier edits still count."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/x.py")

    conn = get_db(str(ec_repo))
    try:
        conn.execute(
            "UPDATE turns SET files_modified = NULL, tools_used = ?, files_touched = ? WHERE session_id = ?",
            (json.dumps(["Edit"]), json.dumps(["src/x.py"]), sid),
        )
        conn.commit()
    finally:
        conn.close()

    _tool(ec_repo, sid, "Read", {"file_path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _turn(conn, sid)["files_modified"] is None
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _outcome_rows(conn, pointed["decision_id"]) == [("accepted", "session_end")]
    finally:
        conn.close()


def test_sibling_worktree_edit_matches_decision_file(ec_repo, tmp_path):
    """S3: a linked worktree outside the project directory still maps to the repo-relative path."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    sibling = tmp_path / "sibling-wt"
    _git(ec_repo, "worktree", "add", "-b", "sib", str(sibling))

    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "src/x.py")

    _tool(ec_repo, sid, "edit", {"path": str(sibling / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _outcome_rows(conn, pointed["decision_id"]) == [("accepted", "session_end")]
    finally:
        conn.close()


def test_symlinked_file_edit_records_link_and_target(ec_repo):
    """An edit through a file symlink changes the target, which Git reports; a decision may name either path."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    (ec_repo / "alias.py").symlink_to(ec_repo / "src" / "x.py")
    _git(ec_repo, "add", "alias.py")
    _git(ec_repo, "commit", "-m", "alias")

    sid = _start_session(ec_repo)
    on_link = _decision_pointing_at(ec_repo, sid, "alias.py")
    on_target = _decision_pointing_at(ec_repo, sid, "src/x.py")

    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "alias.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["alias.py", "src/x.py"]
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _outcome_rows(conn, on_link["decision_id"]) == [("accepted", "session_end")]
        assert _outcome_rows(conn, on_target["decision_id"]) == [("accepted", "session_end")]
    finally:
        conn.close()


def test_symlink_into_foreign_repo_is_not_recorded(ec_repo, tmp_path):
    """A symlink inside the repo whose target lives in another repository is not this project's edit."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    foreign = tmp_path / "foreign"
    (foreign / "src").mkdir(parents=True)
    (foreign / "src" / "y.py").write_text("y\n", encoding="utf-8")
    _git_init(foreign)
    outside = tmp_path / "outside.txt"
    outside.write_text("o\n", encoding="utf-8")
    (ec_repo / "foreign_alias.py").symlink_to(foreign / "src" / "y.py")
    (ec_repo / "outside_alias.txt").symlink_to(outside)

    sid = _start_session(ec_repo)
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "foreign_alias.py")})
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "outside_alias.txt")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == []
    finally:
        conn.close()


def test_dotdot_after_symlinked_dir_follows_the_link(ec_repo, tmp_path):
    """``..`` after a symlinked directory resolves from the link's target, as the filesystem does."""
    _prime_repo(ec_repo, {"src/x.py": "x\n", "pkg/sub/z.py": "z\n", "pkg/x.py": "px\n"})
    (ec_repo / "src" / "sublink").symlink_to(ec_repo / "pkg" / "sub")

    sid = _start_session(ec_repo)
    # src/sublink/../x.py is pkg/x.py on disk; normalizing first would wrongly give src/x.py.
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "src" / "sublink") + "/../x.py"})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["pkg/x.py"]
    finally:
        conn.close()


@pytest.mark.parametrize(
    "patterns", ['["*.env", "*/secrets/*"]', '["**/.env", "*/secrets/*"]', '[".env", "secrets/*"]']
)
def test_edit_of_excluded_file_records_nothing(ec_repo, patterns):
    """An edit that changed an excluded file records no path, through a symlink or directly, whatever the pattern form."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    (ec_repo / ".entirecontext" / "config.toml").write_text(
        CONFIG + f"\n[capture.exclusions]\nenabled = true\nfile_patterns = {patterns}\n", encoding="utf-8"
    )
    (ec_repo / ".env").write_text("TOKEN=x\n", encoding="utf-8")
    (ec_repo / "secrets").mkdir()
    (ec_repo / "secrets" / "key").write_text("k\n", encoding="utf-8")
    (ec_repo / "alias.py").symlink_to(ec_repo / ".env")
    (ec_repo / "keyalias.py").symlink_to(ec_repo / "secrets" / "key")

    sid = _start_session(ec_repo)
    pointed = _decision_pointing_at(ec_repo, sid, "alias.py")
    for name in ("alias.py", "keyalias.py", ".env", "secrets/key"):
        _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / name)})
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
    finally:
        conn.close()

    on_session_end({"session_id": sid, "cwd": str(ec_repo)})

    conn = get_db(str(ec_repo))
    try:
        assert _outcome_rows(conn, pointed["decision_id"]) == []
    finally:
        conn.close()


def test_excluded_target_with_same_relative_name_in_linked_worktree(ec_repo, tmp_path):
    """A symlink to the same relative path in another linked worktree is still checked against exclusions."""
    _prime_repo(ec_repo, {"src/x.py": "x\n", "src/ok.py": "ok\n"})
    private = tmp_path / "private-wt"
    _git(ec_repo, "worktree", "add", "-b", "private", str(private))
    (ec_repo / ".entirecontext" / "config.toml").write_text(
        CONFIG + '\n[capture.exclusions]\nenabled = true\nfile_patterns = ["*/private-wt/*"]\n', encoding="utf-8"
    )
    (ec_repo / "src" / "x.py").unlink()
    (ec_repo / "src" / "x.py").symlink_to(private / "src" / "x.py")

    sid = _start_session(ec_repo)
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "src" / "x.py")})
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "src" / "ok.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/ok.py"]
    finally:
        conn.close()


def _files_touched(conn, session_id: str) -> list[str]:
    raw = _turn(conn, session_id)["files_touched"]
    return json.loads(raw) if raw else []


@pytest.mark.parametrize(
    "patterns", ['["*.env", "*/secrets/*"]', '["**/.env", "*/secrets/*"]', '[".env", "secrets/*"]']
)
def test_files_touched_drops_path_whose_derived_form_is_excluded(ec_repo, patterns):
    """files_touched checks the same derived forms as files_modified, for read and edit tools alike."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    (ec_repo / ".entirecontext" / "config.toml").write_text(
        CONFIG + f"\n[capture.exclusions]\nenabled = true\nfile_patterns = {patterns}\n", encoding="utf-8"
    )
    (ec_repo / ".env").write_text("TOKEN=x\n", encoding="utf-8")
    (ec_repo / "secrets").mkdir()
    (ec_repo / "secrets" / "key").write_text("k\n", encoding="utf-8")
    (ec_repo / "alias.py").symlink_to(ec_repo / ".env")
    (ec_repo / "keyalias.py").symlink_to(ec_repo / "secrets" / "key")

    sid = _start_session(ec_repo)
    for name in ("alias.py", "keyalias.py", ".env", "secrets/key"):
        _tool(ec_repo, sid, "Read", {"file_path": str(ec_repo / name)})
        _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / name)})
    _tool(ec_repo, sid, "Read", {"path": "keyalias.py"})
    _tool(ec_repo, sid, "Read", {"file_path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_touched(conn, sid) == [str(ec_repo / "src" / "x.py")]
    finally:
        conn.close()


def test_files_touched_drops_symlink_to_excluded_file_outside_project(ec_repo, tmp_path):
    """A symlink whose target lies outside every checkout is still checked in its resolved form."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    (ec_repo / ".entirecontext" / "config.toml").write_text(
        CONFIG + '\n[capture.exclusions]\nenabled = true\nfile_patterns = ["*/vault/*"]\n', encoding="utf-8"
    )
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "token.txt").write_text("t\n", encoding="utf-8")
    (ec_repo / "notes.txt").symlink_to(vault / "token.txt")

    sid = _start_session(ec_repo)
    _tool(ec_repo, sid, "Read", {"file_path": str(ec_repo / "notes.txt")})
    _tool(ec_repo, sid, "Read", {"file_path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_touched(conn, sid) == [str(ec_repo / "src" / "x.py")]
    finally:
        conn.close()


def test_files_touched_drops_excluded_link_whose_target_is_outside_project(ec_repo, tmp_path):
    """The link's repo-relative name is checked even when its target lies outside every checkout."""
    _prime_repo(ec_repo, {"src/x.py": "x\n"})
    (ec_repo / ".entirecontext" / "config.toml").write_text(
        CONFIG + '\n[capture.exclusions]\nenabled = true\nfile_patterns = ["secrets/*"]\n', encoding="utf-8"
    )
    outside = tmp_path / "key.txt"
    outside.write_text("k\n", encoding="utf-8")
    (ec_repo / "secrets").mkdir()
    (ec_repo / "secrets" / "link").symlink_to(outside)

    sid = _start_session(ec_repo)
    _tool(ec_repo, sid, "Read", {"file_path": str(ec_repo / "secrets" / "link")})
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "secrets" / "link")})
    _tool(ec_repo, sid, "Read", {"file_path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_touched(conn, sid) == [str(ec_repo / "src" / "x.py")]
    finally:
        conn.close()


def test_files_modified_rechecks_pairs_resolved_after_the_input_check(ec_repo, monkeypatch):
    """A link retargeted after the input check still records no excluded path."""
    from entirecontext.hooks import turn_capture

    _prime_repo(ec_repo, {"src/x.py": "x\n", "secrets/key.py": "k\n"})
    (ec_repo / ".entirecontext" / "config.toml").write_text(
        CONFIG + '\n[capture.exclusions]\nenabled = true\nfile_patterns = ["secrets/*"]\n', encoding="utf-8"
    )
    (ec_repo / "alias.py").symlink_to(ec_repo / "secrets" / "key.py")
    # Simulates a retarget between the input check and the files_modified resolution.
    monkeypatch.setattr(turn_capture, "_path_excluded", lambda *a, **k: False)

    sid = _start_session(ec_repo)
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "alias.py")})
    _tool(ec_repo, sid, "Edit", {"file_path": str(ec_repo / "src" / "x.py")})

    conn = get_db(str(ec_repo))
    try:
        assert _files_modified(conn, sid) == ["src/x.py"]
    finally:
        conn.close()
