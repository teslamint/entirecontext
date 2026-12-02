"""Candidate decision extraction pipeline.

Pulls candidate decisions out of sessions, checkpoints, and assessments;
scores them with a structural heuristic; dedups against existing decisions
and pending candidates; persists into decision_candidates.

Production hook/worker path uses run_extraction() directly. The CLI shim
at cli.decisions_cmds._extract_from_session_impl uses a separate loop so
test monkeypatches on that module's _get_llm_response stay effective.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from entirecontext.core.decisions import _normalize_path


class DecisionExtractionError(Exception):
    """Expected failure mode in the extraction pipeline.

    Raised for backend unavailable, rate limit, JSON parse failure, missing
    config. Callers downgrade to a telemetry warning and exit cleanly so the
    SessionEnd hook never crashes. Unexpected exceptions bypass this class
    and are recorded as error-level telemetry.
    """


_CODE_STOPWORDS_TITLE: frozenset[str] = frozenset(
    {
        "and",
        "or",
        "the",
        "for",
        "from",
        "with",
        "this",
        "that",
        "not",
        "use",
        "using",
        "new",
        "old",
        "via",
        "via",
    }
)


_VALID_SOURCE_TYPES = frozenset({"session", "checkpoint", "assessment", "archaeology"})

_BASE_CONFIDENCE_WEIGHTS: dict[str, float] = {
    "assessment": 0.55,
    "checkpoint": 0.40,
    "session": 0.30,
    "archaeology": 0.25,
}

_DEFAULT_EXTRACT_KEYWORDS: list[str] = [
    "결정",
    "선택",
    "방식으로",
    "decided",
    "chose",
    "approach",
    "instead of",
]

_MAX_CANDIDATES_PER_BUNDLE = 5
_MAX_PROMPT_CHARS = 8000


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class SignalBundle:
    source_type: str
    source_id: str
    session_id: str | None
    checkpoint_id: str | None
    assessment_id: str | None
    text_blocks: list[str]
    files: list[str]


@dataclass
class CandidateDraft:
    title: str
    rationale: str | None
    scope: str | None
    rejected_alternatives: list[Any]
    supporting_evidence: list[Any]
    source_type: str
    source_id: str
    session_id: str | None
    checkpoint_id: str | None
    assessment_id: str | None
    files: list[str]


@dataclass
class DedupResult:
    dedup_key: str
    score_vs_decisions: float = 0.0
    score_vs_candidates: float = 0.0
    similar_decision_id: str | None = None
    similar_candidate_id: str | None = None


@dataclass
class PersistResult:
    candidate_id: str | None
    inserted: bool
    reason: str = ""


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------


def _load_decisions_config(repo_path: str) -> dict:
    try:
        from .config import load_config

        cfg = load_config(repo_path)
        if isinstance(cfg, dict):
            return cfg.get("decisions", {}) or {}
    except Exception:
        pass
    return {}


def _load_security_patterns(repo_path: str) -> list[str] | None:
    try:
        from .config import load_config

        cfg = load_config(repo_path)
        sec = cfg.get("security", {}) if isinstance(cfg, dict) else {}
        patterns = sec.get("patterns")
        if isinstance(patterns, list):
            return patterns
    except Exception:
        pass
    return None


def _extract_keywords(config: dict) -> list[str]:
    raw = config.get("extract_keywords")
    if isinstance(raw, list) and raw:
        return [str(k) for k in raw]
    return list(_DEFAULT_EXTRACT_KEYWORDS)


def _extract_sources(config: dict) -> list[str]:
    raw = config.get("extract_sources")
    if isinstance(raw, list) and raw:
        return [str(s) for s in raw if s in _VALID_SOURCE_TYPES]
    return ["session", "checkpoint", "assessment"]


def _dedup_similarity_threshold(config: dict) -> float:
    raw = config.get("candidate_dedup_similarity_threshold", 0.5)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.5


def _should_redact_secrets(config: dict) -> bool:
    raw = config.get("candidate_redact_secrets", True)
    return bool(raw)


# ---------------------------------------------------------------------------
# Normalization & tokenization
# ---------------------------------------------------------------------------


def normalize_title_for_dedup(title: str) -> str:
    if not title:
        return ""
    lowered = title.lower()
    stripped = re.sub(r"[^\w\s]", " ", lowered, flags=re.UNICODE)
    collapsed = re.sub(r"\s+", " ", stripped).strip()
    return collapsed


def compute_dedup_key(title: str) -> str:
    normalized = normalize_title_for_dedup(title)
    if not normalized:
        return hashlib.sha256(b"").hexdigest()[:12]
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def _title_tokens(title: str) -> set[str]:
    if not title:
        return set()
    parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\b)|[a-z]+", title)
    words = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", title)
    tokens = {
        t
        for t in {tok.lower() for tok in parts + words}
        if len(t) >= 3 and t not in _CODE_STOPWORDS_TITLE and not re.fullmatch(r"[0-9a-f]+", t)
    }
    # Hangul words (two syllables or more), so Korean titles that share one identifier are not equal.
    tokens.update(t for t in re.findall(r"[\uac00-\ud7a3]+", title) if len(t) >= 2)
    return tokens


def _tokenize_title_for_fts(title: str, max_tokens: int = 10) -> str | None:
    tokens = sorted(_title_tokens(title))[:max_tokens]
    if not tokens:
        return None
    return " OR ".join(f'"{tok}"' if tok.upper() in ("AND", "OR", "NOT", "NEAR") else tok for tok in tokens)


# ---------------------------------------------------------------------------
# Session extraction marker (with v12 shim)
# ---------------------------------------------------------------------------


def is_session_extracted(conn, session_id: str) -> bool:
    row = conn.execute("SELECT metadata FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not row or not row["metadata"]:
        return False
    try:
        meta = json.loads(row["metadata"])
    except (ValueError, TypeError):
        return False
    if not isinstance(meta, dict):
        return False
    # v13 marker is authoritative; v12 marker shim means old sessions are
    # treated as already-extracted so we never re-run extraction on rows
    # written by the pre-candidates pipeline.
    if meta.get("candidates_extracted") is True:
        return True
    if meta.get("decisions_extracted") is True:
        return True
    return False


def mark_session_extracted(conn, session_id: str) -> None:
    conn.execute(
        "UPDATE sessions SET metadata = json_set(COALESCE(metadata, '{}'), "
        "'$.candidates_extracted', json('true')) WHERE id = ?",
        (session_id,),
    )


def clear_stale_extraction_markers(conn) -> int:
    """Clear candidates_extracted markers on sessions with zero candidates.

    Returns count of markers cleared.
    """
    from .context import transaction

    rows = conn.execute("SELECT id, metadata FROM sessions WHERE metadata IS NOT NULL").fetchall()

    cleared = 0
    with transaction(conn):
        for row in rows:
            meta_raw = row["metadata"]
            if not meta_raw:
                continue
            try:
                meta = json.loads(meta_raw) if isinstance(meta_raw, str) else meta_raw
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(meta, dict) or not meta.get("candidates_extracted"):
                continue

            candidate_count = conn.execute(
                "SELECT COUNT(*) FROM decision_candidates WHERE session_id = ?",
                (row["id"],),
            ).fetchone()[0]

            if candidate_count == 0:
                meta.pop("candidates_extracted", None)
                conn.execute(
                    "UPDATE sessions SET metadata = ? WHERE id = ?",
                    (json.dumps(meta), row["id"]),
                )
                cleared += 1

    return cleared


# ---------------------------------------------------------------------------
# Turn window derivation (used by checkpoint + assessment sources)
# ---------------------------------------------------------------------------


def _previous_checkpoint_created_at(conn, session_id: str, current_created_at: str) -> str | None:
    # datetime() wrapping normalizes both the ISO-8601 format that Python
    # writes via create_turn/_now_iso() and the space-separated form that
    # sqlite emits for the checkpoints.created_at DEFAULT datetime('now').
    # Without this, lexicographic comparison between 'T' (0x54) and ' '
    # (0x20) makes same-second turn/checkpoint rows compare incorrectly.
    row = conn.execute(
        "SELECT created_at FROM checkpoints "
        "WHERE session_id = ? AND datetime(created_at) < datetime(?) "
        "ORDER BY datetime(created_at) DESC, rowid DESC LIMIT 1",
        (session_id, current_created_at),
    ).fetchone()
    if row is None:
        return None
    return row["created_at"]


def _turn_window_rows(conn, session_id: str, checkpoint_created_at: str, prev_created_at: str | None) -> list[Any]:
    # Both turns.timestamp (ISO-8601 with T separator) and
    # checkpoints.created_at (sqlite space-separated) must be canonicalized
    # via datetime() so the range predicate works across the format
    # boundary. See _previous_checkpoint_created_at for context.
    if prev_created_at is None:
        return list(
            conn.execute(
                "SELECT assistant_summary, files_touched FROM turns "
                "WHERE session_id = ? AND datetime(timestamp) <= datetime(?) "
                "ORDER BY turn_number ASC",
                (session_id, checkpoint_created_at),
            ).fetchall()
        )
    return list(
        conn.execute(
            "SELECT assistant_summary, files_touched FROM turns "
            "WHERE session_id = ? AND datetime(timestamp) <= datetime(?) "
            "  AND datetime(timestamp) > datetime(?) "
            "ORDER BY turn_number ASC",
            (session_id, checkpoint_created_at, prev_created_at),
        ).fetchall()
    )


def _files_union_from_rows(rows: list[Any]) -> list[str]:
    all_files: set[str] = set()
    for r in rows:
        raw = r["files_touched"] if "files_touched" in r.keys() else None
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, list):
            for path in parsed:
                if isinstance(path, str) and path:
                    all_files.add(path)
    return sorted(all_files)


def _summaries_from_rows(rows: list[Any]) -> list[str]:
    out: list[str] = []
    for r in rows:
        summary = r["assistant_summary"] if "assistant_summary" in r.keys() else None
        if summary:
            out.append(str(summary))
    return out


# ---------------------------------------------------------------------------
# Signal collection
# ---------------------------------------------------------------------------


def _collect_session_bundle(conn, session_id: str, config: dict) -> SignalBundle | None:
    keywords = _extract_keywords(config)
    if not keywords:
        return None
    rows = conn.execute(
        "SELECT assistant_summary, files_touched FROM turns "
        "WHERE session_id = ? AND assistant_summary IS NOT NULL "
        "ORDER BY turn_number ASC",
        (session_id,),
    ).fetchall()
    if not rows:
        return None

    pattern = re.compile("|".join(re.escape(k) for k in keywords), re.IGNORECASE)
    matching_rows = [r for r in rows if pattern.search(r["assistant_summary"] or "")]
    if not matching_rows:
        return None

    summaries = [r["assistant_summary"] for r in matching_rows if r["assistant_summary"]]

    matching_file_sets: list[set[str]] = []
    for r in matching_rows:
        if not r["files_touched"]:
            continue
        try:
            parsed = json.loads(r["files_touched"])
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, list):
            matching_file_sets.append({p for p in parsed if isinstance(p, str) and p})

    files: list[str] = []
    if matching_file_sets:
        intersection = set.intersection(*matching_file_sets) if len(matching_file_sets) > 1 else matching_file_sets[0]
        files = sorted(intersection)

    return SignalBundle(
        source_type="session",
        source_id=session_id,
        session_id=session_id,
        checkpoint_id=None,
        assessment_id=None,
        text_blocks=summaries,
        files=files,
    )


def _collect_checkpoint_bundles(conn, session_id: str) -> list[SignalBundle]:
    checkpoints = conn.execute(
        "SELECT id, created_at, diff_summary FROM checkpoints WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
        (session_id,),
    ).fetchall()
    bundles: list[SignalBundle] = []
    for cp in checkpoints:
        diff_summary = cp["diff_summary"]
        if not diff_summary or not str(diff_summary).strip():
            continue
        prev_created_at = _previous_checkpoint_created_at(conn, session_id, cp["created_at"])
        rows = _turn_window_rows(conn, session_id, cp["created_at"], prev_created_at)
        files = _files_union_from_rows(rows)
        if len(files) < 2:
            continue
        window_summaries = _summaries_from_rows(rows)
        text_blocks = [str(diff_summary)] + window_summaries
        bundles.append(
            SignalBundle(
                source_type="checkpoint",
                source_id=cp["id"],
                session_id=session_id,
                checkpoint_id=cp["id"],
                assessment_id=None,
                text_blocks=text_blocks,
                files=files,
            )
        )
    return bundles


def _collect_assessment_bundles(conn, session_id: str) -> list[SignalBundle]:
    rows = conn.execute(
        "SELECT a.id AS assessment_id, a.checkpoint_id, a.verdict, a.impact_summary, "
        "a.roadmap_alignment, a.tidy_suggestion, a.diff_summary, c.created_at AS cp_created_at "
        "FROM assessments a JOIN checkpoints c ON a.checkpoint_id = c.id "
        "WHERE c.session_id = ? AND a.verdict IN ('expand', 'narrow') "
        "ORDER BY a.created_at ASC",
        (session_id,),
    ).fetchall()
    bundles: list[SignalBundle] = []
    for r in rows:
        text_blocks: list[str] = []
        for field_name in ("impact_summary", "roadmap_alignment", "tidy_suggestion", "diff_summary"):
            value = r[field_name]
            if value:
                text_blocks.append(f"{field_name}: {value}")
        if not text_blocks:
            continue

        prev_created_at = _previous_checkpoint_created_at(conn, session_id, r["cp_created_at"])
        window_rows = _turn_window_rows(conn, session_id, r["cp_created_at"], prev_created_at)
        files = _files_union_from_rows(window_rows)

        bundles.append(
            SignalBundle(
                source_type="assessment",
                source_id=r["assessment_id"],
                session_id=session_id,
                checkpoint_id=r["checkpoint_id"],
                assessment_id=r["assessment_id"],
                text_blocks=text_blocks,
                files=files,
            )
        )
    return bundles


def collect_signals(conn, session_id: str, repo_path: str) -> list[SignalBundle]:
    config = _load_decisions_config(repo_path)
    sources = _extract_sources(config)
    bundles: list[SignalBundle] = []

    if "session" in sources:
        session_bundle = _collect_session_bundle(conn, session_id, config)
        if session_bundle is not None:
            bundles.append(session_bundle)

    if "checkpoint" in sources:
        bundles.extend(_collect_checkpoint_bundles(conn, session_id))

    if "assessment" in sources:
        bundles.extend(_collect_assessment_bundles(conn, session_id))

    return bundles


# ---------------------------------------------------------------------------
# Prompt assembly + redaction + LLM call
# ---------------------------------------------------------------------------


_SYSTEM_PROMPT_BY_SOURCE: dict[str, str] = {
    "session": (
        "You are reviewing a coding session for architectural or technical decisions. "
        "Return a JSON array: "
        '[{"title": str, "rationale": str, "scope": str, '
        '"rejected_alternatives": [{"alternative": str, "reason": str}]}] '
        "Only include actual decisions (choosing one approach over another), "
        "not tasks, plans, or status updates. Return [] if no decisions were made. "
        "For each rejected alternative, provide the reason it was not chosen — "
        "only if the reason is explicit in the source text. "
        'If no reason is stated, omit the "reason" key entirely (do not invent one).'
    ),
    "checkpoint": (
        "You are reviewing a checkpoint's code change summary and the surrounding "
        "turn summaries. Extract architectural or technical decisions that the "
        "change embodies (e.g. choosing one library over another, switching a "
        "data model, picking an error handling strategy). "
        "Return a JSON array: "
        '[{"title": str, "rationale": str, "scope": str, '
        '"rejected_alternatives": [{"alternative": str, "reason": str}]}]. '
        "Return [] if the change is a routine refactor, bug fix, or cleanup. "
        "For each rejected alternative, provide the reason it was not chosen — "
        "only if the reason is explicit in the source text. "
        'If no reason is stated, omit the "reason" key entirely (do not invent one).'
    ),
    "assessment": (
        "You are reviewing an assessment of a code change (verdict, impact summary, "
        "roadmap alignment, tidy suggestion). Extract decisions this assessment "
        "records — typically an expansion or narrowing of project scope with a "
        "specific rationale. "
        "Return a JSON array: "
        '[{"title": str, "rationale": str, "scope": str, '
        '"rejected_alternatives": [{"alternative": str, "reason": str}]}]. '
        "Return [] if the assessment is a neutral observation. "
        "For each rejected alternative, provide the reason it was not chosen — "
        "only if the reason is explicit in the source text. "
        'If no reason is stated, omit the "reason" key entirely (do not invent one).'
    ),
    "archaeology": (
        "You are reviewing a git commit patch for architectural or technical decisions. "
        "The patch shows what was changed and the commit message explains why. "
        "Extract decisions where the developer chose one approach over another. "
        "Return a JSON array: "
        '[{"title": str, "rationale": str, "scope": str, '
        '"rejected_alternatives": [{"alternative": str, "reason": str}]}]. '
        "Return [] if the commit is a routine refactor, dependency bump, formatting, "
        "or test-only change with no architectural choice. "
        "For each rejected alternative, provide the reason it was not chosen — "
        "only if the reason is explicit in the commit message or code comments. "
        'If no reason is stated, omit the "reason" key entirely (do not invent one).'
    ),
}


def assemble_prompt(bundle: SignalBundle) -> str:
    combined = "\n\n".join(block for block in bundle.text_blocks if block)
    if len(combined) > _MAX_PROMPT_CHARS:
        combined = combined[:_MAX_PROMPT_CHARS]
    return combined


def get_system_prompt(source_type: str) -> str:
    return _SYSTEM_PROMPT_BY_SOURCE.get(source_type, _SYSTEM_PROMPT_BY_SOURCE["session"])


def apply_redaction(text: str, repo_path: str) -> str:
    if not text:
        return text
    config = _load_decisions_config(repo_path)
    if not _should_redact_secrets(config):
        return text
    try:
        from .security import filter_secrets

        patterns = _load_security_patterns(repo_path)
        return filter_secrets(text, patterns)
    except Exception:
        return text


def call_extraction_llm(user_text: str, repo_path: str, source_type: str = "session") -> str:
    try:
        from .config import load_config
        from .llm import get_backend
    except Exception as exc:
        raise DecisionExtractionError(f"llm backend unavailable: {exc}") from exc

    try:
        cfg = load_config(repo_path)
        futures_cfg = cfg.get("futures", {}) if isinstance(cfg, dict) else {}
        backend_name = futures_cfg.get("default_backend", "openai")
        model = futures_cfg.get("default_model", None)
        backend = get_backend(backend_name, model=model)
    except Exception as exc:
        raise DecisionExtractionError(f"llm backend init failed: {exc}") from exc

    system = get_system_prompt(source_type)
    try:
        return backend.complete(system, user_text)
    except Exception as exc:
        raise DecisionExtractionError(f"llm call failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def parse_llm_response(raw: str, bundle: SignalBundle) -> list[CandidateDraft]:
    if raw is None:
        raise DecisionExtractionError("llm returned None")
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.split("\n")
        if lines[-1].strip() == "```":
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(stripped)
    except (ValueError, TypeError) as exc:
        raise DecisionExtractionError(f"llm output is not valid JSON: {exc}") from exc
    if not isinstance(parsed, list):
        return []

    drafts: list[CandidateDraft] = []
    for item in parsed[:_MAX_CANDIDATES_PER_BUNDLE]:
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        rationale = item.get("rationale")
        scope = item.get("scope")
        raw_rejected = item.get("rejected_alternatives") or []
        if not isinstance(raw_rejected, list):
            raw_rejected = []
        from .decisions import normalize_alternative

        rejected: list[dict[str, str]] = []
        for alt_item in raw_rejected:
            try:
                rejected.append(normalize_alternative(alt_item))
            except (ValueError, TypeError):
                pass
        drafts.append(
            CandidateDraft(
                title=title.strip(),
                rationale=rationale if isinstance(rationale, str) else None,
                scope=scope if isinstance(scope, str) else None,
                rejected_alternatives=rejected,
                supporting_evidence=[{"type": bundle.source_type, "id": bundle.source_id}],
                source_type=bundle.source_type,
                source_id=bundle.source_id,
                session_id=bundle.session_id,
                checkpoint_id=bundle.checkpoint_id,
                assessment_id=bundle.assessment_id,
                files=list(bundle.files),
            )
        )
    return drafts


# ---------------------------------------------------------------------------
# Dedup
# ---------------------------------------------------------------------------


# Title-word Jaccard at or above this value counts as a full duplicate. On the
# July 2026 archaeology pairs, clear paraphrases scored 0.67-0.73 and unrelated
# nearest titles mostly 0.0-0.2; a title alone cannot separate the 0.3-0.5 band.
_DEDUP_FULL_SIMILARITY = 0.5


def _closest_title(title_tokens: set[str], rows: list[Any]) -> tuple[float, Any]:
    """Return the dedup score of the closest FTS hit and its rowid.

    The score is title-word Jaccard scaled so ``_DEDUP_FULL_SIMILARITY`` and
    above give 1.0. It is absolute: it does not depend on how many other rows
    matched, so a weak overlap stays weak in a large corpus. Ties keep the
    earlier (better bm25) row.
    """
    best_score, best_rowid = 0.0, None
    for row in rows:
        other = _title_tokens(row["title"])
        union = title_tokens | other
        score = len(title_tokens & other) / len(union) if union else 0.0
        if best_rowid is None or score > best_score:
            best_score, best_rowid = score, row["rowid"]
    return min(1.0, best_score / _DEDUP_FULL_SIMILARITY), best_rowid


def dedup(conn, draft: CandidateDraft) -> DedupResult:
    dedup_key = compute_dedup_key(draft.title)
    result = DedupResult(dedup_key=dedup_key)

    fts_query = _tokenize_title_for_fts(draft.title)
    if not fts_query:
        return result
    title_tokens = _title_tokens(draft.title)

    # vs. decisions
    try:
        decisions_rows = conn.execute(
            "SELECT d.rowid AS rowid, d.id AS id, d.title AS title FROM fts_decisions f "
            "JOIN decisions d ON d.rowid = f.rowid "
            "WHERE fts_decisions MATCH ? ORDER BY f.rank LIMIT 10",
            (fts_query,),
        ).fetchall()
    except Exception:
        decisions_rows = []
    if decisions_rows:
        score, rowid = _closest_title(title_tokens, decisions_rows)
        result.score_vs_decisions = score
        result.similar_decision_id = next(r["id"] for r in decisions_rows if r["rowid"] == rowid)

    # vs. pending candidates
    try:
        cand_rows = conn.execute(
            "SELECT dc.rowid AS rowid, dc.id AS id, dc.title AS title FROM fts_decision_candidates fdc "
            "JOIN decision_candidates dc ON dc.rowid = fdc.rowid "
            "WHERE fts_decision_candidates MATCH ? AND dc.review_status = 'pending' "
            "ORDER BY fdc.rank LIMIT 10",
            (fts_query,),
        ).fetchall()
    except Exception:
        cand_rows = []
    if cand_rows:
        score, rowid = _closest_title(title_tokens, cand_rows)
        result.score_vs_candidates = score
        result.similar_candidate_id = next(r["id"] for r in cand_rows if r["rowid"] == rowid)

    return result


# ---------------------------------------------------------------------------
# Confidence scoring
# ---------------------------------------------------------------------------


def score_confidence(draft: CandidateDraft, dedup_result: DedupResult) -> tuple[float, dict[str, Any]]:
    base = _BASE_CONFIDENCE_WEIGHTS.get(draft.source_type, 0.30)

    has_rationale = bool(draft.rationale and len(draft.rationale.strip()) >= 30)
    has_alts = bool(draft.rejected_alternatives and len(draft.rejected_alternatives) >= 1)
    file_scope_bonus = 0.0
    if draft.files and 1 <= len(draft.files) <= 5:
        file_scope_bonus = 0.10

    components_bonus = 0.0
    if has_rationale:
        components_bonus += 0.15
    if has_alts:
        components_bonus += 0.15
    components_bonus += file_scope_bonus

    initial = base + components_bonus
    penalty_vs_decisions = 0.25 * dedup_result.score_vs_decisions
    penalty_vs_candidates = 0.15 * dedup_result.score_vs_candidates
    penalty = penalty_vs_decisions + penalty_vs_candidates

    final = max(0.0, min(1.0, initial - penalty))

    breakdown: dict[str, Any] = {
        "base": {"source_type": draft.source_type, "weight": base},
        "components": {
            "has_rationale": has_rationale,
            "has_alts": has_alts,
            "file_scope_bonus": file_scope_bonus,
        },
        "initial": round(initial, 4),
        "penalties": {
            "vs_decisions": round(penalty_vs_decisions, 4),
            "vs_candidates": round(penalty_vs_candidates, 4),
        },
        "final": round(final, 4),
    }
    if dedup_result.similar_decision_id:
        breakdown["similar_decision_id"] = dedup_result.similar_decision_id
    if dedup_result.similar_candidate_id:
        breakdown["similar_candidate_id"] = dedup_result.similar_candidate_id

    return final, breakdown


# ---------------------------------------------------------------------------
# Outcome → extraction feedback (F2)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExtractionWeights:
    """Extraction feedback parameters loaded from ``[decisions.extraction]``.

    The ratio gate (0.5) is intentionally hardcoded: it is the midpoint where
    'more contradicted than not' becomes a signal, and exposing it as config
    invites bikeshedding without unlocking meaningful behavior. Magnitude of
    the penalty and the lookback horizon are the knobs worth tuning.
    """

    outcome_feedback_enabled: bool = True
    outcome_feedback_lookback_days: int = 60
    contradicted_penalty: float = 0.15
    accepted_boost_amount: float = 0.10
    accepted_boost_threshold: float = 0.6


_DEFAULT_EXTRACTION_WEIGHTS = ExtractionWeights()

_OUTCOME_FEEDBACK_RATIO_THRESHOLD = 0.5


def _coerce_extraction_bool(section: dict, key: str, default: bool) -> bool:
    raw = section.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        lowered = raw.strip().lower()
        if lowered in ("true", "yes", "1", "on"):
            return True
        if lowered in ("false", "no", "0", "off"):
            return False
    raise ValueError(f"decisions.extraction.{key} must be a boolean, got {raw!r}")


def _coerce_extraction_int(section: dict, key: str, default: int) -> int:
    raw = section.get(key)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"decisions.extraction.{key} must be an integer, got {raw!r}") from exc


def _coerce_extraction_float(section: dict, key: str, default: float) -> float:
    raw = section.get(key)
    if raw is None:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"decisions.extraction.{key} must be a number, got {raw!r}") from exc


def _coerce_extraction_nonneg_float(section: dict, key: str, default: float) -> float:
    """Variant of :func:`_coerce_extraction_float` that rejects negatives and non-finite values.

    ``contradicted_penalty`` must be >= 0 because ``apply_outcome_feedback_to_confidence``
    subtracts it directly: a negative value would convert the penalty into a
    boost when contradicted outcomes dominate, inverting the 'penalty-only'
    contract of this feature.

    Non-finite values (``inf``, ``nan``) are also rejected: ``inf`` would flatten
    boosted rankings by clamping to 1.0, while ``nan`` silently disables boosting.
    """
    value = _coerce_extraction_float(section, key, default)
    if not math.isfinite(value) or value < 0.0:
        raise ValueError(f"decisions.extraction.{key} must be a finite non-negative number, got {value!r}")
    return value


def _load_extraction_weights(config: dict | None) -> ExtractionWeights:
    """Build :class:`ExtractionWeights` from ``[decisions.extraction]``.

    Always returns a fresh instance so callers cannot mutate the module-level
    ``_DEFAULT_EXTRACTION_WEIGHTS`` singleton.
    """
    if not config:
        return ExtractionWeights()
    section = (config.get("decisions") or {}).get("extraction") or {}
    if not section:
        return ExtractionWeights()
    return ExtractionWeights(
        outcome_feedback_enabled=_coerce_extraction_bool(
            section, "outcome_feedback_enabled", _DEFAULT_EXTRACTION_WEIGHTS.outcome_feedback_enabled
        ),
        outcome_feedback_lookback_days=_coerce_extraction_int(
            section,
            "outcome_feedback_lookback_days",
            _DEFAULT_EXTRACTION_WEIGHTS.outcome_feedback_lookback_days,
        ),
        contradicted_penalty=_coerce_extraction_nonneg_float(
            section, "contradicted_penalty", _DEFAULT_EXTRACTION_WEIGHTS.contradicted_penalty
        ),
        accepted_boost_amount=_coerce_extraction_nonneg_float(
            section, "accepted_boost_amount", _DEFAULT_EXTRACTION_WEIGHTS.accepted_boost_amount
        ),
        accepted_boost_threshold=_coerce_extraction_nonneg_float(
            section, "accepted_boost_threshold", _DEFAULT_EXTRACTION_WEIGHTS.accepted_boost_threshold
        ),
    )


def get_file_outcome_stats(
    conn,
    file_paths: list[str],
    lookback_days: int,
) -> dict[str, int]:
    """Aggregate outcome counts across decisions that touch the given files.

    Uses SQL-side path normalization matching ``_gather_candidates_by_files``
    so stored entries like ``"./src/foo.py"`` or ``"src\\foo.py"`` match
    normalized inputs. Paths are deduplicated at the decision level (same
    decision linked to multiple files in ``file_paths`` counts once per
    outcome).

    Returns ``{"accepted": N, "ignored": N, "contradicted": N, "refined": N, "replaced": N, "total": N}``
    (zeros when nothing matches). ``lookback_days <= 0`` short-circuits to
    zeros so callers can disable the feedback path via config without a
    separate branch.
    """
    zero: dict[str, int] = {"accepted": 0, "ignored": 0, "contradicted": 0, "refined": 0, "replaced": 0, "total": 0}
    if not file_paths or lookback_days <= 0:
        return zero

    normalized = [_normalize_path(p) for p in file_paths]
    placeholders = ",".join("?" for _ in normalized)
    rows = conn.execute(
        "SELECT o.outcome_type, COUNT(DISTINCT o.id) AS n"
        " FROM decision_outcomes o"
        " JOIN ("
        "   SELECT DISTINCT decision_id FROM decision_files"
        f"   WHERE REPLACE(CASE WHEN file_path LIKE './%' THEN SUBSTR(file_path, 3)"  # noqa: S608
        f"                 ELSE file_path END, '\\', '/') IN ({placeholders})"
        " ) df ON df.decision_id = o.decision_id"
        " WHERE datetime(o.created_at) >= datetime('now', ?)"
        " GROUP BY o.outcome_type",
        [*normalized, f"-{int(lookback_days)} days"],
    ).fetchall()

    stats = dict(zero)
    for row in rows:
        ot = row["outcome_type"]
        n = int(row["n"] or 0)
        if ot in stats and ot != "total":
            stats[ot] = n
            stats["total"] += n
    return stats


def apply_outcome_feedback_to_confidence(
    confidence: float,
    breakdown: dict[str, Any],
    stats: dict[str, int],
    *,
    penalty: float = 0.15,
    boost: float = 0.10,
    boost_threshold: float = 0.6,
) -> tuple[float, dict[str, Any]]:
    """Apply outcome-history feedback (penalty or boost) to extraction confidence.

    Penalty path: if ``contradicted / scored_total > 0.5``, subtract ``penalty``.
    Boost path (symmetric, mutually exclusive with penalty): if penalty was NOT
    applied, ``scored_total >= 2``, and ``accepted / scored_total > boost_threshold``,
    add ``boost`` to confidence. Both paths clamp the final to ``[0.0, 1.0]``.

    ``scored_total`` counts accepted, ignored, and contradicted only; refined/replaced
    are neutral and do not affect either ratio.

    The returned breakdown always includes an ``outcome_feedback`` section so
    callers can render a consistent shape without branching on presence.
    """
    total = int(stats.get("total", 0))
    contradicted = int(stats.get("contradicted", 0))
    accepted = int(stats.get("accepted", 0))
    ignored = int(stats.get("ignored", 0))
    refined = int(stats.get("refined", 0))
    replaced = int(stats.get("replaced", 0))
    scored_total = accepted + ignored + contradicted

    ratio = (contradicted / scored_total) if scored_total > 0 else 0.0
    applied = ratio > _OUTCOME_FEEDBACK_RATIO_THRESHOLD
    penalty_amount = penalty if applied else 0.0

    accept_ratio = (accepted / scored_total) if scored_total > 0 else 0.0
    boost_applied = not applied and scored_total >= 2 and boost > 0.0 and accept_ratio > boost_threshold
    boost_amount = boost if boost_applied else 0.0

    final = max(0.0, min(1.0, confidence - penalty_amount + boost_amount))

    feedback = {
        "applied": applied,
        "contradicted": contradicted,
        "accepted": accepted,
        "ignored": ignored,
        "refined": refined,
        "replaced": replaced,
        "total": total,
        "scored_total": scored_total,
        "ratio": round(ratio, 4),
        "ratio_threshold": _OUTCOME_FEEDBACK_RATIO_THRESHOLD,
        "penalty": round(penalty_amount, 4),
        "boost_applied": boost_applied,
        "boost": round(boost_amount, 4),
    }
    new_breakdown = dict(breakdown)
    new_breakdown["outcome_feedback"] = feedback
    if applied or boost_applied:
        new_breakdown["final_before_outcome_feedback"] = round(confidence, 4)
        new_breakdown["final"] = round(final, 4)
    return final, new_breakdown


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def persist_candidate(
    conn,
    draft: CandidateDraft,
    confidence: float,
    breakdown: dict[str, Any],
    dedup_result: DedupResult,
) -> PersistResult:
    candidate_id = str(uuid4())
    now = _now_iso()
    try:
        conn.execute(
            """
            INSERT INTO decision_candidates (
                id, title, rationale, scope, rejected_alternatives, supporting_evidence,
                source_type, source_id, session_id, checkpoint_id, assessment_id,
                files, confidence, confidence_breakdown, review_status, dedup_key,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
            """,
            (
                candidate_id,
                draft.title,
                draft.rationale,
                draft.scope,
                json.dumps(list(draft.rejected_alternatives)),
                json.dumps(list(draft.supporting_evidence)),
                draft.source_type,
                draft.source_id,
                draft.session_id,
                draft.checkpoint_id,
                draft.assessment_id,
                json.dumps(list(draft.files)),
                confidence,
                json.dumps(breakdown),
                dedup_result.dedup_key,
                now,
                now,
            ),
        )
        return PersistResult(candidate_id=candidate_id, inserted=True)
    except Exception as exc:
        # Unique-index violation on (source_type, source_id, dedup_key) is
        # expected idempotency — same source producing same normalized title.
        conn.rollback()
        msg = str(exc).lower()
        if "unique" in msg or "constraint" in msg:
            return PersistResult(candidate_id=None, inserted=False, reason="duplicate")
        return PersistResult(candidate_id=None, inserted=False, reason=f"error: {exc}")


# ---------------------------------------------------------------------------
# Orchestration (production hook/worker path)
# ---------------------------------------------------------------------------


@dataclass
class ExtractionOutcome:
    bundles_collected: int = 0
    drafts_parsed: int = 0
    candidates_inserted: int = 0
    duplicates_skipped: int = 0
    low_confidence_skipped: int = 0
    parsed_ok: bool = False
    marked: bool = False
    warnings: list[str] = field(default_factory=list)


def _record_dropped_draft(
    conn,
    draft: CandidateDraft,
    score: float,
    admission_score: float,
    breakdown: dict[str, Any],
    min_confidence: float,
) -> None:
    """Keep the score of a draft below ``min_confidence`` so yield can be measured.

    Telemetry is best effort: a failed insert must not stop extraction.
    """
    try:
        from .telemetry import record_operation_event

        record_operation_event(
            conn,
            source="extraction",
            operation_name="decision_candidate_dropped",
            phase=draft.source_type,
            status="ok",
            session_id=draft.session_id,
            message=draft.title,
            metadata={
                "source_id": draft.source_id,
                "confidence": round(score, 4),
                "admission_confidence": round(admission_score, 4),
                "min_confidence": min_confidence,
                "breakdown": breakdown,
            },
        )
    except Exception:
        return


def run_extraction(
    conn,
    session_id: str | None,
    repo_path: str,
    *,
    bundles: list[SignalBundle] | None = None,
    min_confidence: float = 0.35,
    extraction_weights: ExtractionWeights | None = None,
) -> ExtractionOutcome:
    outcome = ExtractionOutcome()

    if session_id is not None and is_session_extracted(conn, session_id):
        return outcome

    if bundles is None:
        if session_id is None:
            return outcome
        bundles = collect_signals(conn, session_id, repo_path)

    outcome.bundles_collected = len(bundles)
    if not bundles:
        return outcome

    if extraction_weights is None:
        from entirecontext.core.config import load_config

        # Guard against malformed TOML: the extraction pipeline degrades
        # gracefully on expected failures (LLM unavailable, parse errors),
        # so a config read that crashes here must not abort the whole run.
        # Fall back to defaults + a warning so the session still gets its
        # candidates and the operator still sees the misconfiguration.
        try:
            extraction_weights = _load_extraction_weights(load_config(repo_path))
        except Exception as exc:
            outcome.warnings.append(f"extraction_weights_load:{exc}")
            extraction_weights = ExtractionWeights()

    for bundle in bundles:
        prompt_text = assemble_prompt(bundle)
        if not prompt_text.strip():
            continue
        redacted = apply_redaction(prompt_text, repo_path)
        try:
            raw = call_extraction_llm(redacted, repo_path, source_type=bundle.source_type)
        except DecisionExtractionError as exc:
            outcome.warnings.append(f"llm_call:{bundle.source_type}:{exc}")
            continue
        try:
            drafts = parse_llm_response(raw, bundle)
        except DecisionExtractionError as exc:
            outcome.warnings.append(f"parse:{bundle.source_type}:{exc}")
            continue
        outcome.parsed_ok = True
        outcome.drafts_parsed += len(drafts)
        for draft in drafts:
            dedup_result = dedup(conn, draft)
            score, breakdown = score_confidence(draft, dedup_result)
            if extraction_weights.outcome_feedback_enabled and draft.files:
                stats = get_file_outcome_stats(
                    conn,
                    list(draft.files),
                    extraction_weights.outcome_feedback_lookback_days,
                )
                score, breakdown = apply_outcome_feedback_to_confidence(
                    score,
                    breakdown,
                    stats,
                    penalty=extraction_weights.contradicted_penalty,
                    boost=extraction_weights.accepted_boost_amount,
                    boost_threshold=extraction_weights.accepted_boost_threshold,
                )
            # Decision 0ec99bc0: archaeology admission must not depend on the run-date
            # accepted-outcome boost; the boost still raises the stored score.
            # The boost and the contradicted penalty are exclusive, so a boosted
            # draft's pre-feedback score is its score without the boost.
            admission_score = score
            if draft.source_type == "archaeology" and breakdown.get("outcome_feedback", {}).get("boost_applied"):
                admission_score = breakdown["final_before_outcome_feedback"]
            if admission_score < min_confidence:
                outcome.low_confidence_skipped += 1
                _record_dropped_draft(conn, draft, score, admission_score, breakdown, min_confidence)
                continue
            persist_result = persist_candidate(conn, draft, score, breakdown, dedup_result)
            if persist_result.inserted:
                outcome.candidates_inserted += 1
            elif persist_result.reason == "duplicate":
                outcome.duplicates_skipped += 1

    if outcome.bundles_collected > 0 and outcome.drafts_parsed == 0:
        outcome.warnings.append(f"no_drafts: {outcome.bundles_collected} bundles collected but 0 drafts parsed")

    if outcome.parsed_ok and session_id is not None:
        mark_session_extracted(conn, session_id)
        outcome.marked = True

    return outcome
