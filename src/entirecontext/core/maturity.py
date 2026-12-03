"""Stable-gate verifier: checks EC decision 47995ee2's graduation criteria from database rows.

The verifier only reads. A session counts when every loop stage has a row and the
retrieve, intervene, and outcome rows form one chain through one retrieval
selection with ``session_end`` provenance (schema v23).
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .dashboard import get_dashboard_stats
from .verdict_adjudication import summarize_adjudications

SCHEMA = "stable-gate/v1"
STABLE_GATE_THRESHOLDS: dict[str, Any] = {
    "maturity_score": 75,
    "applied_context_rate": 0.10,
    "lesson_reuse_rate": 0.20,
    "independent_adjudications": 30,
    "automatic_sessions": 5,
}

# One row per qualifying session: its lowest complete chain, its turn count, and its assessments.
_QUALIFYING_SQL = """
WITH chains AS (
    SELECT s.id AS session_id,
           rs.id AS selection_id,
           re.id AS retrieval_event_id,
           MIN(ca.id) AS application_id,
           MIN(o.id) AS outcome_id
    FROM sessions s
    JOIN retrieval_selections rs ON rs.session_id = s.id AND rs.result_type = 'decision'
    JOIN retrieval_events re ON re.id = rs.retrieval_event_id AND re.session_id = s.id
    JOIN context_applications ca
      ON ca.retrieval_selection_id = rs.id AND ca.session_id = s.id AND ca.provenance = 'session_end'
     AND ca.source_type = 'decision' AND ca.source_id = rs.result_id
    JOIN decision_outcomes o
      ON o.retrieval_selection_id = rs.id AND o.session_id = s.id AND o.provenance = 'session_end'
     AND o.decision_id = rs.result_id
    WHERE s.ended_at IS NOT NULL
      AND s.backend_call = 0
      AND julianday(s.started_at) >= julianday(:since)
      AND EXISTS (SELECT 1 FROM turns t WHERE t.session_id = s.id)
      AND EXISTS (
          SELECT 1 FROM assessments a JOIN checkpoints c ON c.id = a.checkpoint_id WHERE c.session_id = s.id
      )
    GROUP BY s.id, rs.id, re.id
),
first_chain AS (
    SELECT session_id, MIN(selection_id) AS selection_id FROM chains GROUP BY session_id
)
SELECT c.session_id, c.selection_id, c.retrieval_event_id, c.application_id, c.outcome_id,
       s.started_at,
       (SELECT COUNT(*) FROM turns t WHERE t.session_id = c.session_id) AS turn_count,
       (SELECT json_group_array(a.id) FROM assessments a JOIN checkpoints k ON k.id = a.checkpoint_id
         WHERE k.session_id = c.session_id) AS assessment_ids
FROM chains c
JOIN first_chain f ON f.session_id = c.session_id AND f.selection_id = c.selection_id
JOIN sessions s ON s.id = c.session_id
ORDER BY s.started_at, c.session_id
"""


def _repo_head(repo_path: str | Path | None) -> str | None:
    if repo_path is None:
        return None
    result = subprocess.run(
        ["git", "-C", str(repo_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    return result.stdout.strip() or None if result.returncode == 0 else None


def qualifying_sessions(conn: sqlite3.Connection, *, since: str) -> list[dict[str, Any]]:
    if conn.execute("SELECT julianday(?)", (since,)).fetchone()[0] is None:
        raise ValueError(f"--since must be an ISO 8601 date or timestamp, got '{since}'.")
    sessions = []
    for row in conn.execute(_QUALIFYING_SQL, {"since": since}).fetchall():
        sessions.append(
            {
                "session_id": row["session_id"],
                "started_at": row["started_at"],
                "turn_count": row["turn_count"],
                "assessment_ids": sorted(json.loads(row["assessment_ids"])),
                "chain": {
                    "selection_id": row["selection_id"],
                    "retrieval_event_id": row["retrieval_event_id"],
                    "application_id": row["application_id"],
                    "outcome_id": row["outcome_id"],
                },
            }
        )
    return sessions


def verify_stable(conn: sqlite3.Connection, *, since: str, repo_path: str | Path | None) -> dict[str, Any]:
    """Evaluate every stable-gate threshold. Writes nothing to the database.

    All counts come from one read transaction, so a session that ends while the
    gate runs cannot appear in a numerator without its denominator.
    """
    if conn.in_transaction:
        raise RuntimeError("verify_stable needs its own read transaction; commit or roll back first.")
    conn.execute("BEGIN DEFERRED")
    try:
        sessions = qualifying_sessions(conn, since=since)
        stats = get_dashboard_stats(conn)
        adjudication = summarize_adjudications(conn)
    finally:
        conn.execute("ROLLBACK")
    observed = {
        "maturity_score": stats["maturity_score"],
        "applied_context_rate": stats["telemetry"]["rates"]["applied_context_rate"],
        "lesson_reuse_rate": stats["telemetry"]["rates"]["lesson_reuse_rate"],
        "independent_adjudications": adjudication["independent_adjudications"],
        "automatic_sessions": len(sessions),
    }
    t = STABLE_GATE_THRESHOLDS
    failures = []
    if observed["maturity_score"] < t["maturity_score"]:
        failures.append(f"Maturity score below threshold: {observed['maturity_score']} < {t['maturity_score']}.")
    if observed["applied_context_rate"] < t["applied_context_rate"]:
        failures.append(
            "Applied-context rate below threshold: "
            f"{observed['applied_context_rate']:.3f} < {t['applied_context_rate']:.3f}."
        )
    if observed["lesson_reuse_rate"] < t["lesson_reuse_rate"]:
        failures.append(
            f"Lesson reuse rate below threshold: {observed['lesson_reuse_rate']:.3f} < {t['lesson_reuse_rate']:.3f}."
        )
    if observed["independent_adjudications"] < t["independent_adjudications"]:
        failures.append(
            "Independent adjudications below threshold: "
            f"{observed['independent_adjudications']} < {t['independent_adjudications']}."
        )
    if observed["automatic_sessions"] < t["automatic_sessions"]:
        failures.append(f"Need {t['automatic_sessions']} qualifying sessions; found {observed['automatic_sessions']}.")

    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_head": _repo_head(repo_path),
        "since": since,
        "thresholds": dict(t),
        "observed": observed,
        "qualifying_sessions": sessions,
        "adjudication": {
            "count": adjudication["independent_adjudications"],
            "agreement_rate": adjudication["independent_agreement_rate"],
            "per_verdict": adjudication["independent_per_verdict"],
            "model_adjudicator_ids": adjudication["model_adjudicator_ids"],
            "rubric_versions": adjudication["rubric_versions"],
        },
        "passed": not failures,
        "failures": failures,
    }


def write_stable_evidence(result: dict[str, Any], path: str | Path) -> None:
    """Write the evidence to a new file. An existing path raises FileExistsError and is left untouched."""
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(json.dumps(result, indent=2, sort_keys=True) + "\n")
