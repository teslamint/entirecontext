"""CLI-level enrichment retry and overlap checks using a fixture repository."""

from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier, Event, Lock, Thread, current_thread
from types import SimpleNamespace
from unittest.mock import patch

from typer.testing import CliRunner

from entirecontext.cli import app
from entirecontext.core import auto_assess
from entirecontext.cli.futures_cmds import futures_enrich_backlog
from entirecontext.core.checkpoint import create_checkpoint
from entirecontext.core.futures import create_assessment
from entirecontext.core.project import get_repo_roots
from tests.test_auto_assess import _create_test_session, _get_head


def _rows(ec_repo, ec_db, count):
    session = _create_test_session(ec_db)
    ids = []
    for _ in range(count):
        cp = create_checkpoint(ec_db, session, _get_head(ec_repo))
        ids.append(create_assessment(ec_db, checkpoint_id=cp["id"], verdict="neutral", model_name="rule-based")["id"])
    ec_db.commit()
    return ids


def _invoke(ec_repo):
    roots = get_repo_roots(str(ec_repo))
    with patch("entirecontext.core.project.get_repo_roots", return_value=roots):
        return CliRunner().invoke(app, ["futures", "enrich-backlog"])


def _text(output):
    """Rich wraps console lines at terminal width; compare phrases on collapsed whitespace."""
    return " ".join(output.split())


def _valid_response(prompt):
    return json.dumps(
        {
            "results": [
                {
                    "slot": item["slot"],
                    "verdict": "neutral",
                    "impact_summary": "ok",
                    "roadmap_alignment": "aligned",
                    "tidy_suggestion": "keep",
                }
                for item in json.loads(prompt)["inputs"]
            ]
        }
    )


def test_five_rows_one_request_reordered(ec_repo, ec_db, monkeypatch):
    ids = _rows(ec_repo, ec_db, 5)
    calls = []

    class Backend:
        def complete(self, system, prompt):
            payload = json.loads(prompt)
            calls.append(payload)
            return json.dumps(
                {
                    "results": [
                        {
                            "slot": item["slot"],
                            "verdict": "neutral",
                            "impact_summary": "ok",
                            "roadmap_alignment": "aligned",
                            "tidy_suggestion": "keep",
                        }
                        for item in reversed(payload["inputs"])
                    ]
                }
            )

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    result = _invoke(ec_repo)
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert len(calls[0]["inputs"]) == 5
    assert ec_db.execute("SELECT COUNT(*) FROM assessments WHERE model_name = 'claude-cli'").fetchone()[0] == 5
    assert set(ids) == {r["id"] for r in ec_db.execute("SELECT id FROM assessments WHERE model_name = 'claude-cli'")}


def test_partial_and_duplicate_slots_only_apply_unambiguous_results(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 3)

    class Backend:
        def complete(self, system, prompt):
            slots = [item["slot"] for item in json.loads(prompt)["inputs"]]
            good = {"verdict": "neutral", "impact_summary": "ok", "roadmap_alignment": "yes", "tidy_suggestion": "keep"}
            return json.dumps(
                {
                    "results": [
                        {"slot": slots[0], **good},
                        {"slot": slots[1], **good},
                        {"slot": slots[1], **good},
                        {"slot": "unknown", **good},
                    ]
                }
            )

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    result = _invoke(ec_repo)
    assert result.exit_code == 0, result.output
    assert ec_db.execute("SELECT COUNT(*) FROM assessments WHERE model_name = 'claude-cli'").fetchone()[0] == 1
    assert ec_db.execute("SELECT COUNT(*) FROM assessments WHERE model_name = 'rule-based'").fetchone()[0] == 2


def test_invalid_fields_and_human_feedback_are_preserved(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 2)
    first_id = auto_assess.get_enrichment_candidates(ec_db)[0]["id"]

    class Backend:
        def complete(self, _, prompt):
            slots = [item["slot"] for item in json.loads(prompt)["inputs"]]
            ec_db.execute("UPDATE assessments SET feedback = 'disagree' WHERE id = ?", (first_id,))
            return json.dumps(
                {
                    "results": [
                        {
                            "slot": slots[0],
                            "verdict": "neutral",
                            "impact_summary": "ok",
                            "roadmap_alignment": "yes",
                            "tidy_suggestion": "keep",
                        },
                        {
                            "slot": slots[1],
                            "verdict": "neutral",
                            "impact_summary": 7,
                            "roadmap_alignment": "yes",
                            "tidy_suggestion": "keep",
                        },
                    ]
                }
            )

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    result = _invoke(ec_repo)
    assert result.exit_code == 0, result.output
    assert ec_db.execute("SELECT COUNT(*) FROM assessments WHERE model_name = 'claude-cli'").fetchone()[0] == 0
    assert ec_db.execute("SELECT feedback FROM assessments WHERE id = ?", (first_id,)).fetchone()[0] == "disagree"


def test_repeatable_repo_is_serial_and_deduplicates_worktree(ec_worktree, ec_db, tmp_path, monkeypatch):
    from entirecontext.core.project import init_project
    from entirecontext.db import get_db

    main, linked = ec_worktree
    _rows(main, ec_db, 1)
    other = tmp_path / "other"
    other.mkdir()
    import subprocess

    subprocess.run(["git", "init", str(other)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(other), "commit", "--allow-empty", "-m", "init"],
        check=True,
        capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@test.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@test.com",
        },
    )
    init_project(str(other))
    other_db = get_db(str(other))
    try:
        _rows(other, other_db, 1)
    finally:
        other_db.close()
    paths = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd[0] != "claude":
            return real_run(cmd, *args, **kwargs)
        _, prompt = cmd[2].split("\n\n---\n\n", 1)
        payload = json.loads(prompt)
        paths.append((payload["repository_path"], kwargs["cwd"]))
        return subprocess.CompletedProcess(cmd, 0, stdout=_valid_response(prompt))

    monkeypatch.setattr("entirecontext.core.llm.subprocess.run", run)
    result = CliRunner().invoke(
        app, ["futures", "enrich-backlog", "--repo", str(linked), "--repo", str(main), "--repo", str(other)]
    )
    assert result.exit_code == 0, result.output
    assert paths == [(str(main), str(linked)), (str(other), str(other))]


def test_explicit_repo_respects_disabled_enrich_without_model_call(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 1)
    pending = create_checkpoint(ec_db, _create_test_session(ec_db), _get_head(ec_repo))
    from entirecontext.core.config import load_config as original_load
    from copy import deepcopy

    def disabled(path):
        config = deepcopy(original_load(path))
        config["futures"]["assess_enrich"] = False
        return config

    monkeypatch.setattr("entirecontext.core.config.load_config", disabled)
    monkeypatch.setattr(
        "entirecontext.core.llm.get_backend", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("model call"))
    )
    result = CliRunner().invoke(app, ["futures", "enrich-backlog", "--repo", str(ec_repo)])
    assert result.exit_code == 0, result.output
    assert "enrichment disabled" in _text(result.output)
    assert ec_db.execute("SELECT model_name FROM assessments LIMIT 1").fetchone()[0] == "rule-based"
    assert (
        ec_db.execute("SELECT model_name FROM assessments WHERE checkpoint_id = ?", (pending["id"],)).fetchone()[0]
        == "rule-based"
    )


def test_invalid_repo_rejected_before_processing(ec_repo, ec_db, tmp_path, monkeypatch):
    _rows(ec_repo, ec_db, 1)
    monkeypatch.setattr(
        "entirecontext.core.llm.get_backend", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("model call"))
    )
    result = CliRunner().invoke(
        app, ["futures", "enrich-backlog", "--repo", str(ec_repo), "--repo", str(tmp_path / "missing")]
    )
    assert result.exit_code == 1
    assert ec_db.execute("SELECT model_name FROM assessments LIMIT 1").fetchone()[0] == "rule-based"


def test_oversized_input_is_deferred_and_reported(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 1)
    ec_db.execute("UPDATE checkpoints SET diff_summary = ?", ("x" * 3001,))
    monkeypatch.setattr(
        "entirecontext.core.llm.get_backend", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("model call"))
    )
    result = _invoke(ec_repo)
    assert result.exit_code == 0, result.output
    assert "Deferred oversized: 1" in _text(result.output)
    assert ec_db.execute("SELECT model_name FROM assessments LIMIT 1").fetchone()[0] == "rule-based"


def test_fitting_row_after_fifty_oversized_rows_is_enriched(ec_repo, ec_db, monkeypatch):
    ids = _rows(ec_repo, ec_db, 51)
    fitting = ids[0]  # created first, so it ranks after the 50 newer oversized rows
    ec_db.execute(
        "UPDATE checkpoints SET diff_summary = ? WHERE id IN (SELECT checkpoint_id FROM assessments WHERE id != ?)",
        ("x" * 3001, fitting),
    )
    ec_db.commit()
    calls = []

    class Backend:
        def complete(self, system, prompt):
            calls.append(json.loads(prompt))
            return _valid_response(prompt)

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    result = _invoke(ec_repo)
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert len(calls[0]["inputs"]) == 1
    assert "Deferred oversized: 50" in _text(result.output)
    assert ec_db.execute("SELECT model_name FROM assessments WHERE id = ?", (fitting,)).fetchone()[0] != "rule-based"


def test_failure_stop_backoff_and_retry(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 2)
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        return SimpleNamespace(complete=lambda *_: (_ for _ in ()).throw(RuntimeError("auth")))

    monkeypatch.setattr("entirecontext.core.llm.get_backend", fail)
    monkeypatch.setattr("entirecontext.core.enrichment_claims.time.time", lambda: 1000)
    first = _invoke(ec_repo)
    assert first.exit_code == 0, first.output
    assert len(calls) == 1
    second = _invoke(ec_repo)
    assert second.exit_code == 0, second.output
    assert len(calls) == 1
    monkeypatch.setattr("entirecontext.core.enrichment_claims.time.time", lambda: 1900)
    third = _invoke(ec_repo)
    assert third.exit_code == 0, third.output
    assert len(calls) > 1


def test_success_once_and_overlap(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 2)
    calls = []
    guard = Lock()
    barrier = Barrier(2)

    class Backend:
        def complete(self, _, prompt):
            with guard:
                calls.append(1)
            return _valid_response(prompt)

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    roots = get_repo_roots(str(ec_repo))
    monkeypatch.setattr("entirecontext.core.project.get_repo_roots", lambda *a, **kw: roots)

    def run():
        # Direct call: CliRunner swaps process-global state and is not thread-safe.
        barrier.wait(timeout=10)
        futures_enrich_backlog()

    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in [pool.submit(run) for _ in range(2)]:
            future.result(timeout=60)
    assert len(calls) == 1
    assert _invoke(ec_repo).exit_code == 0
    assert len(calls) == 1


def test_two_consecutive_failures_stop_without_touching_later_rows(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 11)
    calls = []

    class Backend:
        def complete(self, *_):
            calls.append(1)
            raise RuntimeError("auth")

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    monkeypatch.setattr("entirecontext.core.enrichment_claims.time.time", lambda: 1000)
    assert _invoke(ec_repo).exit_code == 0
    assert len(calls) == 2
    # The eleventh row was never attempted, so it is the only one ready right away.
    assert _invoke(ec_repo).exit_code == 0
    assert len(calls) == 3
    third = _invoke(ec_repo)
    assert len(calls) == 3
    assert "No assessments ready to enrich" in _text(third.output)


def test_lease_cannot_expire_on_rows_waiting_in_a_slow_batch(ec_repo, ec_db, monkeypatch):
    """A second invocation cannot take rows while the first batch owns their leases."""
    _rows(ec_repo, ec_db, 3)
    clock = [1000.0]
    calls = []
    roots = get_repo_roots(str(ec_repo))
    monkeypatch.setattr("entirecontext.core.project.get_repo_roots", lambda *a, **kw: roots)
    monkeypatch.setattr("entirecontext.core.enrichment_claims.time.time", lambda: clock[0])

    class Backend:
        def complete(self, _, prompt):
            calls.append(1)
            clock[0] += 1000  # well under the 1800 s lease per call; 3000 s for the batch
            if len(calls) == 1:
                # A second run starts while the first is still waiting on its third row.
                futures_enrich_backlog()
            return _valid_response(prompt)

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    futures_enrich_backlog()
    assert len(calls) == 1


def test_one_run_makes_at_most_two_batch_calls(ec_repo, ec_db, monkeypatch):
    _rows(ec_repo, ec_db, 12)
    calls = []

    class Backend:
        def complete(self, _, prompt):
            calls.append(1)
            return _valid_response(prompt)

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    assert _invoke(ec_repo).exit_code == 0
    assert len(calls) == 2


def test_stale_candidate_snapshot_is_revalidated_after_claim(ec_repo, ec_db, monkeypatch):
    """Worker B snapshots candidates, worker A finishes the row and clears its lease, then B claims it."""
    _rows(ec_repo, ec_db, 1)
    calls = []
    guard = Lock()
    snapshots_taken = Barrier(2)
    a_finished = Event()

    class Backend:
        def complete(self, _, prompt):
            with guard:
                calls.append(current_thread().name)
            return _valid_response(prompt)

    monkeypatch.setattr("entirecontext.core.llm.get_backend", lambda *a, **kw: Backend())
    original = auto_assess.get_enrichment_candidates

    def snapshot_then_sync(*args, **kwargs):
        rows = original(*args, **kwargs)
        snapshots_taken.wait(timeout=10)
        if current_thread().name == "worker-B":
            assert a_finished.wait(timeout=30)
        return rows

    monkeypatch.setattr(auto_assess, "get_enrichment_candidates", snapshot_then_sync)
    errors = {}
    roots = get_repo_roots(str(ec_repo))
    monkeypatch.setattr("entirecontext.core.project.get_repo_roots", lambda *a, **kw: roots)

    def run(name):
        # Direct call: CliRunner swaps sys.stdout globally and is not thread-safe.
        try:
            futures_enrich_backlog()
        except BaseException as exc:  # noqa: BLE001 - surfaced via the assertion below
            errors[name] = exc
        finally:
            if name == "worker-A":
                a_finished.set()

    threads = [Thread(target=run, args=(name,), name=name) for name in ("worker-A", "worker-B")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == {}
    assert calls == ["worker-A"]
