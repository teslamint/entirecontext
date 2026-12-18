"""Blinded adjudication of rule-based assessment verdicts (schema v23).

A sample lists rule-based assessments without their verdicts. ``verdict-sample``
stores each sample, and an adjudication is accepted only for an assessment that a
stored sample lists. Each assessment can be adjudicated once.
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .auto_assess import NO_COMMIT_IMPACT
from .context import transaction
from .futures import VALID_VERDICTS

VALID_ADJUDICATOR_KINDS = ("human", "model")
SAMPLE_VERSION = "stable-gate-v1"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pool(conn: sqlite3.Connection) -> dict[str, list[sqlite3.Row]]:
    # A row with no commit subject and no diff summary gives an adjudicator nothing to judge.
    rows = conn.execute(
        """
        SELECT a.id, a.verdict, a.impact_summary, a.diff_summary
        FROM assessments a
        WHERE a.model_name = 'rule-based'
          AND a.verdict IN ('expand', 'narrow', 'neutral')
          AND NOT (a.impact_summary IS ? AND COALESCE(a.diff_summary, '') = '')
          AND NOT EXISTS (SELECT 1 FROM verdict_adjudications v WHERE v.assessment_id = a.id)
        ORDER BY a.created_at ASC, a.id ASC
        """,
        (NO_COMMIT_IMPACT,),
    ).fetchall()
    grouped: dict[str, list[sqlite3.Row]] = {verdict: [] for verdict in VALID_VERDICTS}
    for row in rows:
        grouped[row["verdict"]].append(row)
    return grouped


def _select(grouped: dict[str, list[sqlite3.Row]], *, size: int, seed: int) -> list[sqlite3.Row]:
    rng = random.Random(seed)
    queues = {}
    for verdict in VALID_VERDICTS:
        items = list(grouped[verdict])
        rng.shuffle(items)
        queues[verdict] = items
    # Round-robin: the first pass takes one item of each verdict that has rows,
    # so a rare verdict is never crowded out by a dominant one.
    selected: list[sqlite3.Row] = []
    while len(selected) < size and any(queues.values()):
        for verdict in VALID_VERDICTS:
            if queues[verdict] and len(selected) < size:
                selected.append(queues[verdict].pop(0))
    # The draw above runs class by class, so its order encodes the verdict. Shuffle before anyone sees it.
    rng.shuffle(selected)
    return selected


def create_verdict_sample(conn: sqlite3.Connection, *, size: int, seed: int) -> dict[str, Any]:
    """Draw and store a blinded sample. Items carry no verdict, feedback, or model name."""
    if size <= 0:
        raise ValueError("Sample size must be greater than 0.")
    selected = _select(_pool(conn), size=size, seed=seed)
    if not selected:
        raise ValueError("No rule-based assessments are waiting for adjudication.")
    ids = [row["id"] for row in selected]
    digest = hashlib.sha256(",".join(ids).encode("utf-8")).hexdigest()[:16]
    sample_id = f"{SAMPLE_VERSION}:{seed}:{digest}"
    with transaction(conn):
        conn.execute(
            "INSERT OR IGNORE INTO verdict_samples (sample_id, sample_seed, sample_size, assessment_ids, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (sample_id, seed, len(ids), json.dumps(ids), _now_iso()),
        )
    return {
        "sample_id": sample_id,
        "size": len(ids),
        "seed": seed,
        "items": [
            {"assessment_id": row["id"], "impact_summary": row["impact_summary"], "diff_summary": row["diff_summary"]}
            for row in selected
        ],
    }


def record_verdict_adjudication(
    conn: sqlite3.Connection,
    *,
    sample_id: str,
    assessment_id: str,
    verdict: str,
    kind: str,
    adjudicator_id: str,
    rubric_version: str,
) -> dict[str, Any]:
    """Record one blinded verdict. Error messages never reveal the rule-based verdict."""
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"Invalid verdict '{verdict}'. Must be one of: {', '.join(VALID_VERDICTS)}")
    if kind not in VALID_ADJUDICATOR_KINDS:
        raise ValueError(f"Invalid adjudicator kind '{kind}'. Must be one of: {', '.join(VALID_ADJUDICATOR_KINDS)}")
    if not adjudicator_id.strip():
        raise ValueError("A non-empty adjudicator ID is required.")
    if not rubric_version.strip():
        raise ValueError("A non-empty rubric version is required.")

    sample = conn.execute(
        "SELECT sample_seed, assessment_ids FROM verdict_samples WHERE sample_id = ?", (sample_id,)
    ).fetchone()
    if sample is None:
        raise ValueError(f"Unknown sample ID '{sample_id}'. Create samples with 'ec checkpoint verdict-sample'.")
    if assessment_id not in json.loads(sample["assessment_ids"]):
        raise ValueError(f"Assessment '{assessment_id}' is not part of sample '{sample_id}'.")

    with transaction(conn):
        assessment = conn.execute(
            "SELECT verdict, model_name FROM assessments WHERE id = ?", (assessment_id,)
        ).fetchone()
        if assessment is None or assessment["model_name"] != "rule-based":
            raise ValueError(f"Assessment '{assessment_id}' no longer holds a rule-based verdict.")
        if kind == "model" and adjudicator_id == assessment["model_name"]:
            raise ValueError("A model cannot adjudicate an assessment it produced.")
        if conn.execute("SELECT 1 FROM verdict_adjudications WHERE assessment_id = ?", (assessment_id,)).fetchone():
            raise ValueError(f"Assessment '{assessment_id}' already has an adjudication.")
        now = _now_iso()
        conn.execute(
            """
            INSERT INTO verdict_adjudications (
                assessment_id, sample_id, sample_seed, source_verdict, adjudicated_verdict,
                adjudicator_kind, adjudicator_id, rubric_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assessment_id,
                sample_id,
                sample["sample_seed"],
                assessment["verdict"],
                verdict,
                kind,
                adjudicator_id,
                rubric_version,
                now,
            ),
        )
    return {
        "assessment_id": assessment_id,
        "sample_id": sample_id,
        "adjudicated_verdict": verdict,
        "adjudicator_kind": kind,
        "adjudicator_id": adjudicator_id,
        "rubric_version": rubric_version,
        "created_at": now,
    }


def summarize_adjudications(conn: sqlite3.Connection) -> dict[str, Any]:
    """Counts and agreement of independent adjudications against the rule-based verdict."""
    rows = conn.execute(
        "SELECT source_verdict, adjudicated_verdict, adjudicator_kind, adjudicator_id, rubric_version"
        " FROM verdict_adjudications"
    ).fetchall()
    per_verdict: dict[str, dict[str, int]] = {}
    agree = 0
    for row in rows:
        counts = per_verdict.setdefault(row["source_verdict"], {"agree": 0, "disagree": 0})
        if row["source_verdict"] == row["adjudicated_verdict"]:
            counts["agree"] += 1
            agree += 1
        else:
            counts["disagree"] += 1
    return {
        "independent_adjudications": len(rows),
        "independent_agreement_rate": agree / len(rows) if rows else None,
        "independent_per_verdict": per_verdict,
        "model_adjudicator_ids": sorted({r["adjudicator_id"] for r in rows if r["adjudicator_kind"] == "model"}),
        "rubric_versions": sorted({r["rubric_version"] for r in rows}),
    }
