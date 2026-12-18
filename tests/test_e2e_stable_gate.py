"""E2E: provenance, blinded adjudication, and the stable-gate verifier (schema v23)."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest
from typer.testing import CliRunner

from entirecontext.cli import app
from entirecontext.core.decisions import create_decision, link_decision_to_file
from entirecontext.core.session import create_session
from entirecontext.core.telemetry import record_retrieval_event, record_retrieval_selection
from entirecontext.core.turn import create_turn
from entirecontext.db.schema import SCHEMA_VERSION


def _write_config(repo: Path, body: str) -> None:
    cfg = repo / ".entirecontext" / "config.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(body, encoding="utf-8")


def _project_id(conn) -> str:
    return conn.execute("SELECT id FROM projects LIMIT 1").fetchone()["id"]


def _surface(conn, session_id: str, turn_id: str, decision_id: str) -> dict:
    event = record_retrieval_event(
        conn,
        source="hook",
        search_type="user_prompt",
        target="decision",
        query="q",
        result_count=1,
        latency_ms=1,
        session_id=session_id,
        turn_id=turn_id,
    )
    return record_retrieval_selection(
        conn, event["id"], result_type="decision", result_id=decision_id, session_id=session_id, turn_id=turn_id
    )


def _session_with_surfaced_decisions(conn, *, turns: int = 4) -> dict:
    """A session where decision A is surfaced and then its file is edited; decision B is surfaced only."""
    session = create_session(conn, _project_id(conn), session_type="claude")
    sid = session["id"]
    turn_ids = [
        create_turn(
            conn,
            sid,
            turn_number=n,
            user_message=f"turn {n}",
            files_touched=json.dumps(["src/db.py"] if n == turns else []),
            tools_used=json.dumps(["Edit"] if n == turns else []),
        )["id"]
        for n in range(1, turns + 1)
    ]
    applied = create_decision(conn, title="Use WAL mode")
    link_decision_to_file(conn, applied["id"], "src/db.py")
    ignored = create_decision(conn, title="Prefer short transactions")
    link_decision_to_file(conn, ignored["id"], "src/other.py")
    applied_sel = _surface(conn, sid, turn_ids[0], applied["id"])
    ignored_sel = _surface(conn, sid, turn_ids[0], ignored["id"])
    conn.execute("UPDATE sessions SET ended_at = datetime('now') WHERE id = ?", (sid,))
    return {
        "session_id": sid,
        "turn_ids": turn_ids,
        "applied": applied["id"],
        "ignored": ignored["id"],
        "applied_selection": applied_sel["id"],
        "ignored_selection": ignored_sel["id"],
    }


def _provenance(conn, table: str, **where) -> list[str]:
    clause = " AND ".join(f"{k} = ?" for k in where)
    return [r[0] for r in conn.execute(f"SELECT provenance FROM {table} WHERE {clause}", tuple(where.values()))]


# ---------------------------------------------------------------------------
# U1: provenance on every write path
# ---------------------------------------------------------------------------


def test_session_end_rows_record_session_end_provenance(ec_repo, ec_db):
    from entirecontext.hooks.session_lifecycle import _maybe_infer_applied_decisions, _maybe_infer_ignored_decisions

    _write_config(
        ec_repo,
        "[decisions]\ninfer_applied_on_session_end = true\ninfer_ignored_on_session_end = true\n"
        "ignored_inference_min_turn_gap = 2\n",
    )
    ctx = _session_with_surfaced_decisions(ec_db)

    # The two SessionEnd steps, in the order on_session_end runs them.
    _maybe_infer_applied_decisions(str(ec_repo), ctx["session_id"])
    _maybe_infer_ignored_decisions(str(ec_repo), ctx["session_id"])

    assert _provenance(ec_db, "context_applications", retrieval_selection_id=ctx["applied_selection"]) == [
        "session_end"
    ]
    applied = ec_db.execute(
        "SELECT outcome_type, provenance FROM decision_outcomes WHERE decision_id = ?", (ctx["applied"],)
    ).fetchall()
    assert [(r["outcome_type"], r["provenance"]) for r in applied] == [("accepted", "session_end")]
    ignored = ec_db.execute(
        "SELECT outcome_type, provenance FROM decision_outcomes WHERE decision_id = ?", (ctx["ignored"],)
    ).fetchall()
    assert [(r["outcome_type"], r["provenance"]) for r in ignored] == [("ignored", "session_end")]


def test_public_writes_record_manual_provenance(ec_repo, ec_db, monkeypatch):
    pytest.importorskip("mcp")
    from entirecontext.mcp.tools.decisions import ec_decision_outcome
    from entirecontext.mcp.tools.session import ec_context_apply

    ctx = _session_with_surfaced_decisions(ec_db)
    forged = "auto: session_end forged"
    monkeypatch.chdir(ec_repo)
    runner = CliRunner()

    result = runner.invoke(
        app, ["context", "apply", "reference", "--selection-id", ctx["applied_selection"], "--note", forged]
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["decision", "outcome", ctx["applied"], "--outcome", "accepted", "--note", forged])
    assert result.exit_code == 0, result.output

    class _NoClose:
        def __init__(self, conn):
            object.__setattr__(self, "_conn", conn)

        def close(self):
            pass

        def __getattr__(self, name):
            return getattr(object.__getattribute__(self, "_conn"), name)

    monkeypatch.setattr("entirecontext.mcp.runtime.get_repo_db", lambda repo_hint=None: (_NoClose(ec_db), str(ec_repo)))
    payload = json.loads(
        asyncio.run(ec_context_apply("decision_change", selection_id=ctx["ignored_selection"], note=forged))
    )
    assert payload["provenance"] == "manual"
    payload = json.loads(asyncio.run(ec_decision_outcome(ctx["ignored"], "refined", note=forged)))
    assert payload["provenance"] == "manual"

    rows = ec_db.execute(
        "SELECT provenance FROM context_applications UNION ALL SELECT provenance FROM decision_outcomes"
    ).fetchall()
    # 2 applications; 2 explicit outcomes plus the accepted outcome ec_context_apply records itself.
    assert len(rows) == 5
    assert {r[0] for r in rows} == {"manual"}


def test_backfill_and_supersede_record_fixed_provenance(ec_repo, ec_db, monkeypatch):
    ctx = _session_with_surfaced_decisions(ec_db)
    replacement = create_decision(ec_db, title="Use WAL mode with checkpoints")
    monkeypatch.chdir(ec_repo)
    runner = CliRunner()

    result = runner.invoke(app, ["session", "backfill-applied", "--apply"])
    assert result.exit_code == 0, result.output
    assert _provenance(ec_db, "context_applications", retrieval_selection_id=ctx["applied_selection"]) == ["backfill"]
    assert _provenance(ec_db, "decision_outcomes", decision_id=ctx["applied"]) == ["backfill"]

    result = runner.invoke(app, ["decision", "supersede", ctx["ignored"], replacement["id"]])
    assert result.exit_code == 0, result.output
    replaced = ec_db.execute(
        "SELECT provenance FROM decision_outcomes WHERE decision_id = ? AND outcome_type = 'replaced'",
        (ctx["ignored"],),
    ).fetchall()
    assert [r[0] for r in replaced] == ["system"]

    # A manual 'replaced' outcome with an auto: note stays manual; supersede adds its own system row.
    forged_target = create_decision(ec_db, title="Target with a forged note")
    result = runner.invoke(
        app, ["decision", "outcome", forged_target["id"], "--outcome", "replaced", "--note", "auto: superseded by x"]
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(app, ["decision", "supersede", forged_target["id"], replacement["id"]])
    assert result.exit_code == 0, result.output
    rows = ec_db.execute(
        "SELECT provenance, note FROM decision_outcomes WHERE decision_id = ? AND outcome_type = 'replaced'"
        " ORDER BY provenance",
        (forged_target["id"],),
    ).fetchall()
    assert [(r["provenance"], r["note"]) for r in rows] == [
        ("manual", "auto: superseded by x"),
        ("system", f"auto: superseded by {replacement['id']}"),
    ]


# ---------------------------------------------------------------------------
# U2: blinded sampling and adjudication
# ---------------------------------------------------------------------------


def _seed_assessments(conn, counts: dict[str, int]) -> dict[str, str]:
    """Rule-based assessments with opaque IDs and summaries free of verdict words. Returns id -> verdict."""
    session = create_session(conn, _project_id(conn), session_type="claude")
    verdicts: dict[str, str] = {}
    for verdict, count in counts.items():
        for _ in range(count):
            aid = str(uuid.uuid4())
            cid = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO checkpoints (id, session_id, git_commit_hash) VALUES (?, ?, 'abc')",
                (cid, session["id"]),
            )
            conn.execute(
                "INSERT INTO assessments (id, checkpoint_id, verdict, impact_summary, diff_summary, model_name)"
                " VALUES (?, ?, ?, ?, 'src/x.py | 1 +', 'rule-based')",
                (aid, cid, verdict, f"commit message {aid[:8]}"),
            )
            verdicts[aid] = verdict
    return verdicts


def test_sample_covers_rare_verdicts_and_hides_verdicts(ec_repo, ec_db, monkeypatch):
    from entirecontext.core.verdict_adjudication import create_verdict_sample

    verdicts = _seed_assessments(ec_db, {"neutral": 20, "expand": 3, "narrow": 1})

    first = create_verdict_sample(ec_db, size=6, seed=7)
    again = create_verdict_sample(ec_db, size=6, seed=7)
    assert first["sample_id"] == again["sample_id"]
    assert ec_db.execute("SELECT COUNT(*) FROM verdict_samples").fetchone()[0] == 1

    picked = [item["assessment_id"] for item in first["items"]]
    assert len(picked) == len(set(picked)) == 6
    assert {verdicts[a] for a in picked} >= {"narrow", "expand"}
    assert all(set(item) == {"assessment_id", "impact_summary", "diff_summary"} for item in first["items"])

    monkeypatch.chdir(ec_repo)
    result = CliRunner().invoke(app, ["checkpoint", "verdict-sample", "--size", "6", "--seed", "7"])
    assert result.exit_code == 0, result.output
    assert first["sample_id"] in result.output
    for word in ("expand", "narrow", "neutral", "rule-based"):
        assert word not in result.output

    # Position must not reveal the verdict: across seeds, the item in each position comes from more than one class.
    by_position: dict[int, set[str]] = {}
    for seed in range(30):
        ec_db.execute("DELETE FROM verdict_samples")
        items = create_verdict_sample(ec_db, size=3, seed=seed)["items"]
        for index, item in enumerate(items):
            by_position.setdefault(index, set()).add(verdicts[item["assessment_id"]])
    assert all(len(classes) > 1 for classes in by_position.values()), by_position


def test_sample_skips_assessments_with_no_evidence(ec_db):
    """An item with no commit subject and no diff summary can only be guessed, so it is never drawn."""
    from entirecontext.core.auto_assess import NO_COMMIT_IMPACT
    from entirecontext.core.verdict_adjudication import create_verdict_sample

    with_evidence = _seed_assessments(ec_db, {"neutral": 2, "expand": 1})
    empty = _seed_assessments(ec_db, {"neutral": 3})
    ec_db.execute(
        f"UPDATE assessments SET impact_summary = ?, diff_summary = NULL WHERE id IN ({','.join('?' * len(empty))})",
        (NO_COMMIT_IMPACT, *empty),
    )
    # An empty diff summary is as empty as a missing one.
    ec_db.execute("UPDATE assessments SET diff_summary = '' WHERE id = ?", (next(iter(empty)),))
    # The placeholder subject alone, or an empty diff alone, still leaves evidence to judge.
    subject_only = _seed_assessments(ec_db, {"neutral": 1})
    ec_db.execute("UPDATE assessments SET diff_summary = '' WHERE id = ?", (*subject_only,))
    diff_only = _seed_assessments(ec_db, {"neutral": 1})
    ec_db.execute("UPDATE assessments SET impact_summary = ? WHERE id = ?", (NO_COMMIT_IMPACT, *diff_only))

    picked = {item["assessment_id"] for item in create_verdict_sample(ec_db, size=20, seed=3)["items"]}
    assert picked == set(with_evidence) | set(subject_only) | set(diff_only)


def test_sample_survives_new_assessments(ec_db):
    from entirecontext.core.verdict_adjudication import create_verdict_sample, record_verdict_adjudication

    _seed_assessments(ec_db, {"neutral": 4, "expand": 1})
    sample = create_verdict_sample(ec_db, size=3, seed=1)
    _seed_assessments(ec_db, {"neutral": 2})

    row = record_verdict_adjudication(
        ec_db,
        sample_id=sample["sample_id"],
        assessment_id=sample["items"][0]["assessment_id"],
        verdict="neutral",
        kind="human",
        adjudicator_id="reviewer-1",
        rubric_version="v1",
    )
    assert row["assessment_id"] == sample["items"][0]["assessment_id"]


def test_adjudication_rejects_forged_duplicate_unlisted_enriched_and_dependent_writes(ec_repo, ec_db, monkeypatch):
    from entirecontext.core.verdict_adjudication import create_verdict_sample, record_verdict_adjudication

    verdicts = _seed_assessments(ec_db, {"neutral": 6, "expand": 2})
    sample = create_verdict_sample(ec_db, size=4, seed=3)
    whole_pool = create_verdict_sample(ec_db, size=len(verdicts), seed=99)  # lists every assessment
    listed = [item["assessment_id"] for item in sample["items"]]
    unlisted = next(a for a in verdicts if a not in listed)
    shared, enriched, dependent = listed[1], listed[2], listed[3]

    def write(**overrides):
        args = {
            "sample_id": sample["sample_id"],
            "assessment_id": listed[0],
            "verdict": "neutral",
            "kind": "human",
            "adjudicator_id": "reviewer-1",
            "rubric_version": "v1",
        }
        args.update(overrides)
        return record_verdict_adjudication(ec_db, **args)

    forged_id = "stable-gate-v1:3:" + "0" * 16
    cases = [
        {"sample_id": forged_id},
        {"assessment_id": unlisted},
        {"adjudicator_id": "   "},
        {"rubric_version": ""},
        {"kind": "robot"},
    ]
    for overrides in cases:
        with pytest.raises(ValueError) as excinfo:
            write(**overrides)
        assert verdicts[listed[0]] not in str(excinfo.value)
    with pytest.raises(ValueError):
        write(verdict="maybe")  # its message lists all three verdicts, so it reveals nothing
    assert ec_db.execute("SELECT COUNT(*) FROM verdict_adjudications").fetchone()[0] == 0

    write()
    with pytest.raises(ValueError):
        write()  # same assessment again
    write(assessment_id=shared)
    with pytest.raises(ValueError):
        # One adjudication per assessment, even through another sample that lists it.
        write(sample_id=whole_pool["sample_id"], assessment_id=shared)

    ec_db.execute("UPDATE assessments SET model_name = 'claude-x' WHERE id = ?", (enriched,))
    with pytest.raises(ValueError):
        write(assessment_id=enriched)

    # A model may not adjudicate an assessment it wrote itself.
    with pytest.raises(ValueError):
        write(assessment_id=dependent, kind="model", adjudicator_id="rule-based")

    count = ec_db.execute("SELECT COUNT(*) FROM verdict_adjudications").fetchone()[0]
    monkeypatch.chdir(ec_repo)
    result = CliRunner().invoke(
        app,
        ["checkpoint", "verdict-adjudicate", forged_id, listed[0], "neutral"]
        + ["--kind", "human", "--adjudicator", "reviewer-1", "--rubric-version", "v1"],
    )
    assert result.exit_code == 1
    assert ec_db.execute("SELECT COUNT(*) FROM verdict_adjudications").fetchone()[0] == count


def test_assess_accuracy_and_aar_report_new_evidence(ec_repo, ec_db, monkeypatch):
    from entirecontext.core.verdict_adjudication import create_verdict_sample, record_verdict_adjudication

    verdicts = _seed_assessments(ec_db, {"neutral": 3, "expand": 1})
    sample = create_verdict_sample(ec_db, size=2, seed=5)
    for item, agree in zip(sample["items"], (True, False)):
        source = verdicts[item["assessment_id"]]
        record_verdict_adjudication(
            ec_db,
            sample_id=sample["sample_id"],
            assessment_id=item["assessment_id"],
            verdict=source if agree else ("expand" if source != "expand" else "neutral"),
            kind="human",
            adjudicator_id="reviewer-1",
            rubric_version="v1",
        )

    monkeypatch.chdir(ec_repo)
    result = CliRunner().invoke(app, ["checkpoint", "assess-accuracy"])
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert "Independent adjudications: 2" in text
    assert "50.0%" in text

    # Second half: the AAR lists session_end evidence and ignores manual rows.
    from entirecontext.core.aar import generate_aar

    complete = _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    manual = _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", provenance="manual")
    aar = generate_aar(ec_db, complete["session_id"])
    assert aar["automatic_application_evidence"] == [{"id": complete["application_id"], "provenance": "session_end"}]
    assert aar["automatic_outcome_evidence"] == [{"id": complete["outcome_id"], "provenance": "session_end"}]
    manual_aar = generate_aar(ec_db, manual["session_id"])
    assert manual_aar["automatic_application_evidence"] == []
    assert manual_aar["automatic_outcome_evidence"] == []


# ---------------------------------------------------------------------------
# U3: the stable-gate verifier
# ---------------------------------------------------------------------------

SINCE = "2026-12-04T00:00:00Z"


def _complete_session(
    conn,
    *,
    started_at: str,
    provenance: str = "session_end",
    outcome_provenance: str | None = None,
    link_outcome: bool = True,
    with_outcome: bool = True,
    ended: bool = True,
    backend_call: int = 0,
) -> dict:
    """One session with every loop stage. Options break one stage at a time."""
    from entirecontext.core.decisions import record_decision_outcome
    from entirecontext.core.telemetry import record_context_application

    session = create_session(conn, _project_id(conn), session_type="claude")
    sid = session["id"]
    turn = create_turn(conn, sid, turn_number=1, user_message="work")
    conn.execute(
        "UPDATE sessions SET started_at = ?, ended_at = ?, backend_call = ? WHERE id = ?",
        (started_at, "2026-12-05T01:00:00Z" if ended else None, backend_call, sid),
    )
    cid = str(uuid.uuid4())
    conn.execute("INSERT INTO checkpoints (id, session_id, git_commit_hash) VALUES (?, ?, 'abc')", (cid, sid))
    conn.execute(
        "INSERT INTO assessments (id, checkpoint_id, verdict, model_name) VALUES (?, ?, 'neutral', 'rule-based')",
        (str(uuid.uuid4()), cid),
    )
    decision = create_decision(conn, title=f"Decision {sid[:8]}")
    selection = _surface(conn, sid, turn["id"], decision["id"])
    application = record_context_application(
        conn,
        application_type="decision_change",
        selection_id=selection["id"],
        session_id=sid,
        turn_id=turn["id"],
        provenance=provenance,
    )
    outcome = None
    if with_outcome:
        other_selection = selection if link_outcome else _surface(conn, sid, turn["id"], decision["id"])
        outcome = record_decision_outcome(
            conn,
            decision["id"],
            "accepted",
            retrieval_selection_id=other_selection["id"],
            session_id=sid,
            turn_id=turn["id"],
            provenance=outcome_provenance or provenance,
        )
    return {
        "session_id": sid,
        "selection_id": selection["id"],
        "application_id": application["id"],
        "outcome_id": outcome["id"] if outcome else None,
    }


def _qualifying_ids(conn) -> set[str]:
    from entirecontext.core.maturity import verify_stable

    result = verify_stable(conn, since=SINCE, repo_path=None)
    return {s["session_id"] for s in result["qualifying_sessions"]}


def test_verifier_rejects_session_with_manual_rows_only(ec_db):
    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", provenance="manual")
    # Each automatic row is required on its own: a manual application or a manual outcome breaks the chain.
    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", provenance="manual", outcome_provenance="session_end")
    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", outcome_provenance="manual")
    assert _qualifying_ids(ec_db) == set()


def test_verifier_rejects_unlinked_application_and_outcome(ec_db):
    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", link_outcome=False)
    # A selection whose retrieval event belongs to another session is not this session's retrieval.
    borrowed = _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    elsewhere = create_session(ec_db, _project_id(ec_db), session_type="claude")
    ec_db.execute(
        "UPDATE retrieval_events SET session_id = ? WHERE id = "
        "(SELECT retrieval_event_id FROM retrieval_selections WHERE id = ?)",
        (elsewhere["id"], borrowed["selection_id"]),
    )
    # The outcome must concern the decision the selection surfaced (a raw insert: record_decision_outcome refuses it).
    swapped = _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", with_outcome=False)
    other = create_decision(ec_db, title="A different decision")
    turn_id = ec_db.execute("SELECT id FROM turns WHERE session_id = ?", (swapped["session_id"],)).fetchone()[0]
    ec_db.execute(
        "INSERT INTO decision_outcomes (id, decision_id, retrieval_selection_id, session_id, turn_id, outcome_type,"
        " provenance) VALUES (?, ?, ?, ?, ?, 'accepted', 'session_end')",
        (str(uuid.uuid4()), other["id"], swapped["selection_id"], swapped["session_id"], turn_id),
    )
    assert _qualifying_ids(ec_db) == set()


def test_verifier_rejects_aar_without_session_end_outcome(ec_repo, ec_db):
    from entirecontext.core.aar import generate_aar

    ctx = _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", with_outcome=False)
    aar = generate_aar(ec_db, ctx["session_id"])
    (ec_repo / ".entirecontext" / f"aar-{ctx['session_id']}.json").write_text(json.dumps(aar), encoding="utf-8")
    assert aar["automatic_application_evidence"]  # the AAR exists and shows an automatic application
    assert _qualifying_ids(ec_db) == set()


def test_verifier_excludes_backend_call_and_pre_since_sessions(ec_db):
    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", backend_call=1)
    _complete_session(ec_db, started_at="2026-12-03T23:59:59+00:00")
    # 23:00 UTC the day before; a plain string comparison would wrongly keep it.
    _complete_session(ec_db, started_at="2026-12-04T08:00:00+09:00")
    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z", ended=False)
    kept = _complete_session(ec_db, started_at="2026-12-04T00:00:01.5Z")
    also_kept = _complete_session(ec_db, started_at="2026-12-04T09:00:00+09:00")  # equal instant counts
    assert _qualifying_ids(ec_db) == {kept["session_id"], also_kept["session_id"]}

    from entirecontext.core.maturity import verify_stable

    with pytest.raises(ValueError):
        verify_stable(ec_db, since="not a date", repo_path=None)


def _passing_stats(monkeypatch):
    stats = {
        "maturity_score": 80,
        "telemetry": {"rates": {"applied_context_rate": 0.10, "lesson_reuse_rate": 0.20}},
    }
    monkeypatch.setattr("entirecontext.core.maturity.get_dashboard_stats", lambda conn: stats)


def _adjudicate_all(conn, count: int) -> None:
    from entirecontext.core.verdict_adjudication import create_verdict_sample, record_verdict_adjudication

    _seed_assessments(conn, {"neutral": count})
    sample = create_verdict_sample(conn, size=count, seed=1)
    for item in sample["items"]:
        record_verdict_adjudication(
            conn,
            sample_id=sample["sample_id"],
            assessment_id=item["assessment_id"],
            verdict="neutral",
            kind="human",
            adjudicator_id="reviewer-1",
            rubric_version="v1",
        )


def test_verifier_passes_with_five_sessions_and_thresholds(ec_repo, ec_db, monkeypatch, tmp_path):
    from entirecontext.core.maturity import verify_stable, write_stable_evidence

    _passing_stats(monkeypatch)
    _adjudicate_all(ec_db, 30)
    sessions = [_complete_session(ec_db, started_at=f"2026-12-0{5 + n}T00:00:00Z") for n in range(5)]

    result = verify_stable(ec_db, since=SINCE, repo_path=str(ec_repo))
    assert result["failures"] == []
    assert result["passed"] is True
    assert result["schema"] == "stable-gate/v1"
    assert result["adjudication"]["count"] == 30
    chain = {s["session_id"]: s["chain"] for s in result["qualifying_sessions"]}
    assert chain[sessions[0]["session_id"]]["application_id"] == sessions[0]["application_id"]
    assert chain[sessions[0]["session_id"]]["outcome_id"] == sessions[0]["outcome_id"]

    evidence = tmp_path / "stable-gate.json"
    write_stable_evidence(result, evidence)
    assert json.loads(evidence.read_text(encoding="utf-8")) == json.loads(json.dumps(result))

    ec_db.execute("UPDATE sessions SET backend_call = 1 WHERE id = ?", (sessions[0]["session_id"],))
    result = verify_stable(ec_db, since=SINCE, repo_path=str(ec_repo))
    assert result["passed"] is False
    assert result["failures"] == ["Need 5 qualifying sessions; found 4."]


def test_verifier_is_read_only(ec_repo, ec_db, tmp_path, monkeypatch):
    from entirecontext.core.maturity import verify_stable

    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    tables = [r[0] for r in ec_db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]

    def snapshot():
        return {t: ec_db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}

    before, changes = snapshot(), ec_db.total_changes
    verify_stable(ec_db, since=SINCE, repo_path=str(ec_repo))
    assert ec_db.total_changes == changes
    assert snapshot() == before

    # The CLI migrates an older database first, then writes only the evidence file.
    ec_db.execute("DROP TABLE verdict_adjudications")
    ec_db.execute("DROP TABLE verdict_samples")
    ec_db.execute("DELETE FROM schema_version WHERE version > 22")
    evidence = tmp_path / "out" / "gate.json"
    evidence.parent.mkdir()
    monkeypatch.chdir(ec_repo)
    result = CliRunner().invoke(app, ["maturity", "verify-stable", "--since", SINCE, "--evidence-out", str(evidence)])
    assert result.exit_code == 1, result.output
    assert "Stable gate passed: False" in result.output
    assert [p.name for p in evidence.parent.iterdir()] == ["gate.json"]
    assert json.loads(evidence.read_text(encoding="utf-8"))["passed"] is False
    assert ec_db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == SCHEMA_VERSION


def test_verifier_reads_one_snapshot(ec_repo, ec_db, monkeypatch):
    """A row another process commits while the gate runs must not reach any later count of the same run."""
    import entirecontext.core.maturity as maturity
    from entirecontext.db import get_db

    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    real_stats = maturity.get_dashboard_stats

    def stats_then_concurrent_write(conn):
        stats = real_stats(conn)
        other = get_db(str(ec_repo))  # another writer, as a SessionEnd hook would be
        try:
            _adjudicate_all(other, 3)
        finally:
            other.close()
        return stats

    monkeypatch.setattr(maturity, "get_dashboard_stats", stats_then_concurrent_write)
    result = maturity.verify_stable(ec_db, since=SINCE, repo_path=str(ec_repo))
    assert result["adjudication"]["count"] == 0  # read in the snapshot taken before the write
    assert ec_db.execute("SELECT COUNT(*) FROM verdict_adjudications").fetchone()[0] == 3  # committed afterwards


def test_verify_stable_refuses_existing_evidence_and_uninitialized_repo(ec_repo, ec_db, tmp_path, monkeypatch):
    monkeypatch.chdir(ec_repo)
    runner = CliRunner()
    db_path = ec_repo / ".entirecontext" / "db" / "local.db"
    before = db_path.read_bytes()[:16]

    # Pointing --evidence-out at an existing file (here the database itself) must not overwrite it.
    for target in (db_path, tmp_path / "existing.json"):
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_text("keep", encoding="utf-8")
        result = runner.invoke(app, ["maturity", "verify-stable", "--since", SINCE, "--evidence-out", str(target)])
        assert result.exit_code == 2, result.output
    assert db_path.read_bytes()[:16] == before == b"SQLite format 3\x00"
    assert (tmp_path / "existing.json").read_text(encoding="utf-8") == "keep"
    assert ec_db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 1

    # A path with no initialized project is an error, not an empty database that fails the gate.
    stray = tmp_path / "not-a-project"
    stray.mkdir()
    result = runner.invoke(
        app,
        [
            "maturity",
            "verify-stable",
            "--repo",
            str(stray),
            "--since",
            SINCE,
            "--evidence-out",
            str(tmp_path / "x.json"),
        ],
    )
    assert result.exit_code == 2, result.output
    assert not (stray / ".entirecontext").exists()
    assert not (tmp_path / "x.json").exists()


def _copy_db(conn, path: Path) -> Path:
    import sqlite3

    target = sqlite3.connect(path)
    try:
        conn.backup(target)
    finally:
        target.close()
    return path


def _sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify_copy(cwd: Path, db: Path, evidence: Path, monkeypatch):
    monkeypatch.chdir(cwd)
    return CliRunner().invoke(
        app, ["maturity", "verify-stable", "--db", str(db), "--since", SINCE, "--evidence-out", str(evidence)]
    )


def test_verify_stable_measures_a_copy_read_only(ec_db, tmp_path, monkeypatch):
    """A copy in another directory is measured without a project row for its path, and its bytes do not change."""
    session = _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    backup = tmp_path / "backup"
    backup.mkdir()
    copy = _copy_db(ec_db, backup / "copy.db")
    before = _sha256(copy)

    evidence = tmp_path / "gate.json"
    result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    assert result.exit_code == 1, result.output
    data = json.loads(evidence.read_text(encoding="utf-8"))
    assert [s["session_id"] for s in data["qualifying_sessions"]] == [session["session_id"]]
    assert data["repo_head"] is None
    assert data["database_file"] == str(copy.resolve())
    # A file measurement must not read like the release gate passing or failing.
    assert "Stable gate passed" not in result.output
    assert "does not count for the stable gate" in result.output
    assert _sha256(copy) == before


def _wal_copy(ec_db, directory: Path, *, keep_wal: bool, empty_wal: bool = False) -> Path:
    """Write a WAL-mode copy of ``ec_db`` into ``directory``.

    With ``keep_wal`` the copy's last commit exists only in its ``-wal`` file, as in a backup of a live database.
    With ``empty_wal`` the copy has an empty ``-wal`` file, as after a TRUNCATE checkpoint.
    """
    import shutil
    import sqlite3

    live = directory.parent / f"live-{directory.name}.db"
    _copy_db(ec_db, live)
    writer = sqlite3.connect(live)
    writer.row_factory = sqlite3.Row
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        if keep_wal:
            writer.execute("PRAGMA wal_autocheckpoint=0")
            _complete_session(writer, started_at="2026-12-06T00:00:00Z")
            writer.commit()
            shutil.copy(live, directory / "copy.db")
            shutil.copy(f"{live}-wal", directory / "copy.db-wal")
    finally:
        writer.close()
    if not keep_wal:
        shutil.copy(live, directory / "copy.db")
    if empty_wal:
        (directory / "copy.db-wal").write_bytes(b"")
    return directory / "copy.db"


@pytest.mark.parametrize(("keep_wal", "empty_wal"), [(False, False), (False, True), (True, False)])
def test_verify_stable_reads_a_wal_copy_in_a_read_only_directory(ec_db, tmp_path, monkeypatch, keep_wal, empty_wal):
    """A WAL copy in a directory without write access is measured with every commit, including -wal ones."""
    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    backup = tmp_path / "backup"
    backup.mkdir()
    copy = _wal_copy(ec_db, backup, keep_wal=keep_wal, empty_wal=empty_wal)
    names = sorted(p.name for p in backup.iterdir())
    before = _sha256(copy)
    evidence = tmp_path / "gate.json"
    backup.chmod(0o555)
    try:
        result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    finally:
        backup.chmod(0o755)
    assert sorted(p.name for p in backup.iterdir()) == names
    assert _sha256(copy) == before
    assert result.exit_code == 1, result.output
    # The second session exists only in the -wal file; reading the main file alone would drop it.
    expected = 2 if keep_wal else 1
    assert json.loads(evidence.read_text(encoding="utf-8"))["observed"]["automatic_sessions"] == expected


def test_verify_stable_refuses_a_copy_whose_wal_appears_while_it_is_copied(ec_db, tmp_path, monkeypatch):
    """The private copy takes no lock, so a -wal file published after the main file is copied makes it refuse."""
    import shutil

    from entirecontext.db import connection

    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    backup = tmp_path / "backup"
    backup.mkdir()
    copy = _wal_copy(ec_db, backup, keep_wal=False)
    real = shutil.copyfile

    def copy_then_publish_wal(src, dst):
        real(src, dst)
        if str(src) == str(copy):
            backup.chmod(0o755)
            Path(f"{copy}-wal").write_bytes(b"\0" * 4096)
            backup.chmod(0o555)

    monkeypatch.setattr(connection.shutil, "copyfile", copy_then_publish_wal)
    evidence = tmp_path / "gate.json"
    backup.chmod(0o555)
    try:
        result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    finally:
        backup.chmod(0o755)
    assert result.exit_code == 2, result.output
    assert "changed while it was copied" in " ".join(result.output.split())
    assert not evidence.exists()


def test_verify_stable_refuses_a_copy_whose_wal_disappears_while_it_is_copied(ec_db, tmp_path, monkeypatch):
    """A -wal file removed between discovery and its copy is a changed source (exit 2), not a crash."""
    import shutil

    from entirecontext.db import connection

    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    backup = tmp_path / "backup"
    backup.mkdir()
    copy = _wal_copy(ec_db, backup, keep_wal=True)
    real = shutil.copyfile

    def copy_then_remove_wal(src, dst):
        real(src, dst)
        if str(src) == str(copy):
            backup.chmod(0o755)
            Path(f"{copy}-wal").unlink()
            backup.chmod(0o555)

    monkeypatch.setattr(connection.shutil, "copyfile", copy_then_remove_wal)
    evidence = tmp_path / "gate.json"
    backup.chmod(0o555)
    try:
        result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    finally:
        backup.chmod(0o755)
    assert result.exit_code == 2, result.output
    assert "changed while it was copied" in " ".join(result.output.split())
    assert not evidence.exists()


@pytest.mark.parametrize("target", ["unreadable", "directory"])
def test_verify_stable_refuses_a_db_path_it_cannot_read(ec_db, tmp_path, monkeypatch, target):
    """An unreadable file or a directory exits 2 like other input refusals, never 1 like a threshold failure."""
    path = tmp_path / "in"
    if target == "directory":
        path.mkdir()
    else:
        _copy_db(ec_db, path)
        path.chmod(0o000)
    evidence = tmp_path / "gate.json"
    try:
        result = _verify_copy(tmp_path, path, evidence, monkeypatch)
    finally:
        path.chmod(0o755)
    assert result.exit_code == 2, result.output
    assert "Cannot read" in result.output
    assert not evidence.exists()


def test_verify_stable_evidence_names_the_file_that_was_read(ec_db, tmp_path, monkeypatch):
    """--db through a symlink records the target read at snapshot time, even if the link moves afterwards."""
    from entirecontext.core import maturity

    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    first = _copy_db(ec_db, tmp_path / "first.db")
    second = _copy_db(ec_db, tmp_path / "second.db")
    link = tmp_path / "latest.db"
    link.symlink_to(first)
    real = maturity.verify_stable

    def rotate_then_verify(conn, **kwargs):
        link.unlink()
        link.symlink_to(second)
        return real(conn, **kwargs)

    monkeypatch.setattr(maturity, "verify_stable", rotate_then_verify)
    evidence = tmp_path / "gate.json"
    result = _verify_copy(tmp_path, link, evidence, monkeypatch)
    assert result.exit_code == 1, result.output
    assert json.loads(evidence.read_text(encoding="utf-8"))["database_file"] == str(first.resolve())


def test_verify_stable_refuses_a_locked_copy_instead_of_waiting(ec_db, tmp_path, monkeypatch):
    """A copy that another process holds an exclusive lock on exits 2 after the busy timeout."""
    import subprocess
    import sys

    from entirecontext.db import connection

    copy = _copy_db(ec_db, tmp_path / "copy.db")
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sqlite3, sys, time\n"
            "c = sqlite3.connect(sys.argv[1]); c.execute('PRAGMA journal_mode=DELETE')\n"
            "c.execute('BEGIN EXCLUSIVE'); c.execute('CREATE TABLE scratch (x)')\n"
            "print('locked', flush=True); time.sleep(60)\n",
            str(copy),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "locked"
        monkeypatch.setattr(connection, "_SNAPSHOT_BUSY_TIMEOUT", 0.2)
        evidence = tmp_path / "gate.json"
        result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    finally:
        holder.kill()
        holder.wait()
    assert result.exit_code == 2, result.output
    assert "locked" in result.output
    assert not evidence.exists()


@pytest.mark.parametrize("read_only_dir", [False, True])
def test_verify_stable_recovers_a_hot_rollback_journal_on_a_private_copy(ec_db, tmp_path, monkeypatch, read_only_dir):
    """A writer that stopped mid-transaction leaves a hot -journal; it is rolled back on a copy, not on the source."""
    import subprocess
    import sys

    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    backup = tmp_path / "backup"
    backup.mkdir()
    copy = _copy_db(ec_db, backup / "copy.db")
    # A small cache spills uncommitted pages into the main file; os._exit skips the rollback.
    writer = (
        "import os, sqlite3, sys\n"
        "c = sqlite3.connect(sys.argv[1]); c.execute('PRAGMA journal_mode=DELETE')\n"
        "c.execute('CREATE TABLE scratch (tag INTEGER, x BLOB)')\n"
        "c.executemany('INSERT INTO scratch VALUES (0, zeroblob(4000))', [()] * 300); c.commit()\n"
        "c.execute('PRAGMA cache_size=2'); c.execute('BEGIN'); c.execute('UPDATE scratch SET tag = 1')\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", writer, str(copy)], check=True)
    journal = Path(f"{copy}-journal")
    assert journal.stat().st_size > 0
    before = (_sha256(copy), _sha256(journal))
    names = sorted(p.name for p in backup.iterdir())

    evidence = tmp_path / "gate.json"
    if read_only_dir:
        backup.chmod(0o555)
    try:
        result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    finally:
        backup.chmod(0o755)
    assert result.exit_code == 1, result.output
    assert json.loads(evidence.read_text(encoding="utf-8"))["observed"]["automatic_sessions"] == 1
    assert (_sha256(copy), _sha256(journal)) == before
    assert sorted(p.name for p in backup.iterdir()) == names
    # The uncommitted update is rolled back on the private copy; without the journal, spilled pages show tag 1.
    from entirecontext.db import get_db_snapshot

    if read_only_dir:
        backup.chmod(0o555)
    try:
        snapshot = get_db_snapshot(copy)
    finally:
        backup.chmod(0o755)
    try:
        assert snapshot.execute("SELECT sum(tag) FROM scratch").fetchone()[0] == 0
    finally:
        snapshot.close()


def test_verify_stable_db_pass_exits_zero_but_is_not_the_gate(ec_db, tmp_path, monkeypatch):
    """A file that meets every threshold exits 0, prints no gate verdict, and names itself in the evidence."""
    for day in range(5):
        _complete_session(ec_db, started_at=f"2026-12-0{day + 5}T00:00:00Z")
    _adjudicate_all(ec_db, 30)
    _passing_stats(monkeypatch)
    copy = _copy_db(ec_db, tmp_path / "copy.db")

    evidence = tmp_path / "gate.json"
    result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    assert result.exit_code == 0, result.output
    assert "Thresholds met: True" in result.output
    assert "Stable gate passed" not in result.output
    data = json.loads(evidence.read_text(encoding="utf-8"))
    assert (data["passed"], data["repo_head"], data["database_file"]) == (True, None, str(copy.resolve()))


def test_verify_stable_migrates_an_older_copy_in_memory_only(ec_db, tmp_path, monkeypatch):
    import sqlite3

    _complete_session(ec_db, started_at="2026-12-05T00:00:00Z")
    copy = _copy_db(ec_db, tmp_path / "old.db")
    old = sqlite3.connect(copy)
    old.execute("DROP TABLE verdict_adjudications")
    old.execute("DROP TABLE verdict_samples")
    # A fresh database records only the current version; mark the copy as v22.
    old.execute("DELETE FROM schema_version")
    old.execute("INSERT INTO schema_version (version, description) VALUES (22, 'v22')")
    old.commit()
    old.close()
    before = _sha256(copy)

    evidence = tmp_path / "gate.json"
    result = _verify_copy(tmp_path, copy, evidence, monkeypatch)
    assert result.exit_code == 1, result.output
    assert json.loads(evidence.read_text(encoding="utf-8"))["observed"]["automatic_sessions"] == 1
    assert _sha256(copy) == before


@pytest.mark.parametrize("content", [None, b"not a database", b""])
def test_verify_stable_refuses_a_db_path_that_is_not_an_ec_database(ec_repo, tmp_path, monkeypatch, content):
    db = tmp_path / "x.db"
    if content is not None:
        db.write_bytes(content)
    evidence = tmp_path / "gate.json"
    result = _verify_copy(tmp_path, db, evidence, monkeypatch)
    assert result.exit_code == 2, result.output
    assert not evidence.exists()
    if content is None:
        assert not db.exists()
    else:
        assert db.read_bytes() == content


@pytest.mark.parametrize("extra", [["--db", ""], ["--db", "x.db", "--repo", "."]])
def test_verify_stable_db_refusals_never_open_the_project_database(ec_db, tmp_path, monkeypatch, extra):
    """An empty --db, or --db with --repo, is refused; the project's database is not measured or migrated."""
    ec_repo = Path(ec_db.execute("SELECT repo_path FROM projects").fetchone()[0])
    _copy_db(ec_db, ec_repo / "x.db")
    monkeypatch.chdir(ec_repo)
    evidence = tmp_path / "gate.json"
    result = CliRunner().invoke(
        app, ["maturity", "verify-stable", *extra, "--since", SINCE, "--evidence-out", str(evidence)]
    )
    assert result.exit_code == 2, result.output
    assert not evidence.exists()
