"""Tests for run_extraction archaeology seam (injected bundles, session_id=None)."""

import json
from unittest.mock import patch

import pytest

from entirecontext.core.decision_extraction import (
    SignalBundle,
    run_extraction,
)


def test_run_extraction_with_injected_bundles_persists_candidate_with_null_session(ec_db):
    """Confirms the persist path (not just plumbing) works with session_id=None.

    A "[]" mock response never reaches persist_candidate, so this test uses a
    real decision JSON payload to exercise the INSERT with a NULL session_id.
    """
    bundle = SignalBundle(
        source_type="archaeology",
        source_id="commit-abc123",
        session_id=None,
        checkpoint_id=None,
        assessment_id=None,
        text_blocks=["diff --git a/foo.py b/foo.py\nSwitched from X to Y because Z."],
        files=["foo.py"],
    )

    mock_response = json.dumps(
        [
            {
                "title": "Switch from X to Y",
                "rationale": "Z requires it",
                "scope": "foo.py",
                "rejected_alternatives": [{"alternative": "X", "reason": "insufficient"}],
            }
        ]
    )
    with patch(
        "entirecontext.core.decision_extraction.call_extraction_llm",
        return_value=mock_response,
    ):
        outcome = run_extraction(
            ec_db,
            session_id=None,
            repo_path="/tmp/fake",
            bundles=[bundle],
            min_confidence=0.0,
        )

    assert outcome.candidates_inserted == 1
    assert outcome.marked is False

    row = ec_db.execute(
        "SELECT session_id, source_type FROM decision_candidates WHERE source_id = ?",
        ("commit-abc123",),
    ).fetchone()
    assert row is not None
    assert row["session_id"] is None
    assert row["source_type"] == "archaeology"


def test_dropped_draft_records_its_score_and_penalties(ec_db):
    """A draft below min_confidence leaves an operation_events row with its score breakdown."""
    bundle = SignalBundle(
        source_type="archaeology",
        source_id="commit-dropped1",
        session_id=None,
        checkpoint_id=None,
        assessment_id=None,
        text_blocks=["diff --git a/foo.py b/foo.py\nSwitched from X to Y because Z."],
        files=["foo.py"],
    )
    mock_response = json.dumps([{"title": "Switch from X to Y", "rationale": "Z requires it"}])
    with patch(
        "entirecontext.core.decision_extraction.call_extraction_llm",
        return_value=mock_response,
    ):
        outcome = run_extraction(
            ec_db,
            session_id=None,
            repo_path="/tmp/fake",
            bundles=[bundle],
            min_confidence=0.99,
        )

    assert outcome.low_confidence_skipped == 1
    rows = ec_db.execute(
        "SELECT phase, message, metadata FROM operation_events WHERE operation_name = 'decision_candidate_dropped'"
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["phase"] == "archaeology"
    assert rows[0]["message"] == "Switch from X to Y"
    meta = json.loads(rows[0]["metadata"])
    assert meta["source_id"] == "commit-dropped1"
    assert meta["min_confidence"] == 0.99
    assert meta["confidence"] == pytest.approx(meta["breakdown"]["final"], abs=1e-4)
    assert meta["admission_confidence"] == meta["confidence"]
    assert set(meta["breakdown"]["penalties"]) == {"vs_decisions", "vs_candidates"}
