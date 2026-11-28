"""Futures assessment operations — Tidy First philosophy."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .resolve import resolve_assessment_id as _resolve_assessment_id

VALID_VERDICTS = ("expand", "narrow", "neutral")
VALID_FEEDBACKS = ("agree", "disagree")
VALID_RELATIONSHIP_TYPES = ("causes", "fixes", "contradicts")
DEFAULT_LESSONS_MIN_PER_VERDICT = 5

ASSESS_RUBRIC = """You are a futures analyst grounded in Kent Beck's "Tidy First?" philosophy.
You evaluate code changes through the lens of software design options:
- **expand**: the change increases future options (good structure, reversibility, new capabilities)
- **narrow**: the change reduces future options (tight coupling, irreversible decisions, tech debt)
- **neutral**: the change neither significantly expands nor narrows future options

Analyze the given diff against the project roadmap and provide your assessment."""

ASSESS_SYSTEM_PROMPT = (
    ASSESS_RUBRIC
    + """
Respond with a JSON object (no markdown fences) with these fields:
- verdict: "expand" | "narrow" | "neutral"
- impact_summary: one-sentence summary of the change's impact on future options
- roadmap_alignment: how this change aligns with the roadmap
- tidy_suggestion: actionable suggestion (what to tidy, what to keep, what to reconsider)"""
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_assessment(
    conn,
    checkpoint_id: str | None = None,
    verdict: str = "neutral",
    impact_summary: str | None = None,
    roadmap_alignment: str | None = None,
    tidy_suggestion: str | None = None,
    diff_summary: str | None = None,
    model_name: str | None = None,
) -> dict:
    """Create a new futures assessment."""
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"Invalid verdict '{verdict}'. Must be one of: {VALID_VERDICTS}")

    assessment_id = str(uuid4())
    now = _now_iso()

    conn.execute(
        """INSERT INTO assessments (id, checkpoint_id, verdict, impact_summary, roadmap_alignment, tidy_suggestion, diff_summary, model_name, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            assessment_id,
            checkpoint_id,
            verdict,
            impact_summary,
            roadmap_alignment,
            tidy_suggestion,
            diff_summary,
            model_name,
            now,
        ),
    )
    return {
        "id": assessment_id,
        "checkpoint_id": checkpoint_id,
        "verdict": verdict,
        "impact_summary": impact_summary,
        "roadmap_alignment": roadmap_alignment,
        "tidy_suggestion": tidy_suggestion,
        "diff_summary": diff_summary,
        "model_name": model_name,
        "created_at": now,
    }


def get_assessment(conn, assessment_id: str) -> dict | None:
    """Get an assessment by ID (supports prefix match)."""
    row = conn.execute("SELECT * FROM assessments WHERE id = ?", (assessment_id,)).fetchone()
    if row is None:
        row = conn.execute("SELECT * FROM assessments WHERE id LIKE ?", (f"{assessment_id}%",)).fetchone()
    return dict(row) if row else None


def list_assessments(
    conn,
    verdict: str | None = None,
    limit: int = 20,
    since: str | None = None,
) -> list[dict]:
    """List assessments with optional verdict and date filters.

    Args:
        conn: DB connection.
        verdict: Filter by verdict string (expand/narrow/neutral).
        limit: Maximum rows to return (applied after all filters).
        since: ISO date/datetime string; only assessments with created_at >= since are returned.
    """
    query = "SELECT * FROM assessments"
    params: list[Any] = []
    conditions: list[str] = []

    if verdict:
        if verdict not in VALID_VERDICTS:
            raise ValueError(f"Invalid verdict '{verdict}'. Must be one of: {VALID_VERDICTS}")
        conditions.append("verdict = ?")
        params.append(verdict)

    if since:
        conditions.append("created_at >= ?")
        params.append(since)

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def add_feedback(conn, assessment_id: str, feedback: str, feedback_reason: str | None = None) -> None:
    """Add feedback to an assessment."""
    if feedback not in VALID_FEEDBACKS:
        raise ValueError(f"Invalid feedback '{feedback}'. Must be one of: {VALID_FEEDBACKS}")

    existing = get_assessment(conn, assessment_id)
    if existing is None:
        raise ValueError(f"Assessment '{assessment_id}' not found")

    # Use the full ID from the resolved assessment (supports prefix match)
    full_id = existing["id"]
    conn.execute(
        "UPDATE assessments SET feedback = ?, feedback_reason = ? WHERE id = ?",
        (feedback, feedback_reason, full_id),
    )


def _allocate_verdict_floors(limit: int, min_per_verdict: int) -> dict[str, int]:
    """Reserve slots per verdict without letting floors dominate the budget.

    Slots are handed out one verdict at a time in VALID_VERDICTS order, and
    the total is capped at half the limit so recency keeps the majority of
    the result. min_per_verdict <= 0 disables floors entirely.
    """
    floors = {verdict: 0 for verdict in VALID_VERDICTS}
    if limit <= 0 or min_per_verdict <= 0:
        return floors
    remaining = min(limit // 2, min_per_verdict * len(VALID_VERDICTS))
    for _ in range(min_per_verdict):
        for verdict in VALID_VERDICTS:
            if remaining == 0:
                return floors
            floors[verdict] += 1
            remaining -= 1
    return floors


def get_lessons(
    conn,
    limit: int = 50,
    *,
    min_per_verdict: int = DEFAULT_LESSONS_MIN_PER_VERDICT,
    since: str | None = None,
) -> list[dict]:
    """Get assessments that have feedback — these are lessons learned.

    Selection first limits candidates to ``since`` when provided, then reserves
    a bounded per-verdict floor before filling the rest by recency, so a run of
    one verdict cannot evict every lesson of another. ``limit`` remains a total
    cap on the rows returned.
    """
    if limit <= 0:
        return []

    since_clause = " AND created_at >= ?" if since is not None else ""
    floors = _allocate_verdict_floors(limit, min_per_verdict)
    candidate_ctes = [
        f"""verdict_{index} AS (
            SELECT * FROM assessments
            WHERE feedback IS NOT NULL AND verdict = ?{since_clause}
            ORDER BY created_at DESC, id DESC
            LIMIT ?
        )"""
        for index, _verdict in enumerate(VALID_VERDICTS)
    ]
    candidate_selects = [f"SELECT * FROM verdict_{index}" for index, _verdict in enumerate(VALID_VERDICTS)]
    parameters = tuple(
        value
        for verdict in VALID_VERDICTS
        for value in ((verdict, since, limit) if since is not None else (verdict, limit))
    )
    rows = conn.execute(
        f"WITH {', '.join(candidate_ctes)} {' UNION ALL '.join(candidate_selects)}",
        parameters,
    ).fetchall()

    def _recency_key(item: dict) -> tuple[str, str]:
        return (item.get("created_at") or "", item.get("id") or "")

    candidates_by_verdict: dict[str, list[dict]] = {verdict: [] for verdict in VALID_VERDICTS}
    for row in rows:
        item = dict(row)
        candidates_by_verdict[item["verdict"]].append(item)
    for candidates in candidates_by_verdict.values():
        candidates.sort(key=_recency_key, reverse=True)

    reserved: list[dict] = []
    overflow: list[dict] = []
    for verdict in VALID_VERDICTS:
        candidates = candidates_by_verdict[verdict]
        floor = floors[verdict]
        reserved.extend(candidates[:floor])
        overflow.extend(candidates[floor:])

    overflow.sort(key=_recency_key, reverse=True)
    selected = reserved + overflow[: max(0, limit - len(reserved))]
    selected.sort(key=_recency_key, reverse=True)
    return selected


def distill_lessons(assessments: list[dict]) -> str:
    """Format assessment+feedback list into LESSONS.md text. No LLM needed."""
    if not assessments:
        return "# Lessons Learned\n\nNo lessons recorded yet.\n"

    lines = ["# Lessons Learned", "", f"_Generated from {len(assessments)} assessed changes._", ""]

    by_verdict: dict[str, list[dict]] = {"expand": [], "narrow": [], "neutral": []}
    for a in assessments:
        by_verdict.setdefault(a["verdict"], []).append(a)

    verdict_labels = {
        "expand": "\U0001f7e2 Expand (increases future options)",
        "narrow": "\U0001f534 Narrow (reduces future options)",
        "neutral": "\U0001f7e1 Neutral",
    }

    for verdict, label in verdict_labels.items():
        items = by_verdict.get(verdict, [])
        if not items:
            continue
        lines.append(f"## {label}")
        lines.append("")
        for a in items:
            feedback_icon = "\u2705" if a.get("feedback") == "agree" else "\u274c"
            lines.append(f"### {feedback_icon} {a.get('impact_summary', 'No summary')} ({a['id'][:8]})")
            lines.append("")
            if a.get("roadmap_alignment"):
                lines.append(f"**Roadmap alignment:** {a['roadmap_alignment']}")
                lines.append("")
            if a.get("tidy_suggestion"):
                lines.append(f"**Suggestion:** {a['tidy_suggestion']}")
                lines.append("")
            if a.get("feedback_reason"):
                lines.append(f"**Feedback:** {a['feedback']} — {a['feedback_reason']}")
                lines.append("")
            lines.append(f"_Assessment: {a['id'][:8]} | {a.get('created_at', '')}_")
            lines.append("")

    return "\n".join(lines) + "\n"


def auto_distill_lessons(repo_path: str | Path, workspace_root: str | Path | None = None) -> bool:
    """Auto-distill lessons to file if futures.auto_distill is enabled. Returns True if file was written.

    Config and lessons come from the canonical project at ``repo_path``. The
    output is a checkout file, so it is written under ``workspace_root`` (the
    active checkout; a linked worktree writes its own copy) and falls back
    to ``repo_path``.
    """
    from .config import load_config
    from ..db import get_db

    config = load_config(repo_path)
    if not config.get("futures", {}).get("auto_distill", False):
        return False

    conn = get_db(str(repo_path))
    try:
        lessons = get_lessons(
            conn,
            min_per_verdict=config.get("futures", {}).get("lessons_min_per_verdict", DEFAULT_LESSONS_MIN_PER_VERDICT),
        )
    finally:
        conn.close()

    text = distill_lessons(lessons)
    output_name = config.get("futures", {}).get("lessons_output", "LESSONS.md")
    output_path = Path(workspace_root or repo_path) / output_name
    output_path.write_text(text, encoding="utf-8")
    return True


def add_assessment_relationship(
    conn,
    source_id: str,
    target_id: str,
    relationship_type: str,
    note: str | None = None,
) -> dict:
    """Link two assessments with a typed relationship.

    Supports prefix IDs. Valid types: causes, fixes, contradicts.
    Raises ValueError for invalid inputs or duplicate relationships.
    """
    if relationship_type not in VALID_RELATIONSHIP_TYPES:
        raise ValueError(f"Invalid relationship_type '{relationship_type}'. Must be one of: {VALID_RELATIONSHIP_TYPES}")

    full_source_id = _resolve_assessment_id(conn, source_id)
    if full_source_id is None:
        raise ValueError(f"Source assessment '{source_id}' not found")

    full_target_id = _resolve_assessment_id(conn, target_id)
    if full_target_id is None:
        raise ValueError(f"Target assessment '{target_id}' not found")

    if full_source_id == full_target_id:
        raise ValueError("An assessment cannot relate to itself")

    existing = conn.execute(
        "SELECT id FROM assessment_relationships WHERE source_id = ? AND target_id = ? AND relationship_type = ?",
        (full_source_id, full_target_id, relationship_type),
    ).fetchone()
    if existing:
        raise ValueError(
            f"Relationship '{relationship_type}' from '{full_source_id[:8]}' to '{full_target_id[:8]}' already exists"
        )

    rel_id = str(uuid4())
    now = _now_iso()
    conn.execute(
        "INSERT INTO assessment_relationships (id, source_id, target_id, relationship_type, note, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (rel_id, full_source_id, full_target_id, relationship_type, note, now),
    )
    return {
        "id": rel_id,
        "source_id": full_source_id,
        "target_id": full_target_id,
        "relationship_type": relationship_type,
        "note": note,
        "created_at": now,
    }


def get_assessment_relationships(
    conn,
    assessment_id: str,
    direction: str = "both",
) -> list[dict]:
    """Get typed relationships for an assessment.

    direction: "outgoing" (source), "incoming" (target), or "both" (default).
    Supports prefix IDs. Returns enriched dicts with counterpart's impact_summary.
    """
    full_id = _resolve_assessment_id(conn, assessment_id)
    if full_id is None:
        return []

    results: list[dict] = []

    if direction in ("outgoing", "both"):
        rows = conn.execute(
            """SELECT r.*, a.impact_summary AS target_impact_summary
               FROM assessment_relationships r
               LEFT JOIN assessments a ON a.id = r.target_id
               WHERE r.source_id = ?
               ORDER BY r.created_at DESC""",
            (full_id,),
        ).fetchall()
        for row in rows:
            r = dict(row)
            r["direction"] = "outgoing"
            results.append(r)

    if direction in ("incoming", "both"):
        rows = conn.execute(
            """SELECT r.*, a.impact_summary AS source_impact_summary
               FROM assessment_relationships r
               LEFT JOIN assessments a ON a.id = r.source_id
               WHERE r.target_id = ?
               ORDER BY r.created_at DESC""",
            (full_id,),
        ).fetchall()
        for row in rows:
            r = dict(row)
            r["direction"] = "incoming"
            results.append(r)

    return results


def remove_assessment_relationship(
    conn,
    source_id: str,
    target_id: str,
    relationship_type: str,
) -> bool:
    """Remove a typed relationship between two assessments.

    Supports prefix IDs. Returns True if a row was deleted, False if not found.
    """
    full_source_id = _resolve_assessment_id(conn, source_id)
    full_target_id = _resolve_assessment_id(conn, target_id)

    if full_source_id is None or full_target_id is None:
        return False

    cursor = conn.execute(
        "DELETE FROM assessment_relationships WHERE source_id = ? AND target_id = ? AND relationship_type = ?",
        (full_source_id, full_target_id, relationship_type),
    )
    return cursor.rowcount > 0
