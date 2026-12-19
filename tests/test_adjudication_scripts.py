"""Tests for the blinded adjudication scripts in scripts/experiments/adjudication."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from entirecontext.core.auto_assess import NO_COMMIT_IMPACT
from entirecontext.core.session import create_session
from entirecontext.core.verdict_adjudication import create_verdict_sample

_DIR = Path(__file__).resolve().parent.parent / "scripts" / "experiments" / "adjudication"
_PREFIX = re.compile(r"^\s*(feat|revert|fix|docs|chore)(\([^)]*\))?!?:", re.IGNORECASE | re.MULTILINE)


def _run(*args: str) -> str:
    result = subprocess.run([sys.executable, *args], capture_output=True, text=True, check=True)
    return result.stdout


def _seed(conn, rows) -> list[str]:
    project = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()["id"]
    sid = create_session(conn, project, session_type="claude")["id"]
    ids = []
    for index, (verdict, impact, diff) in enumerate(rows):
        cid, aid = f"c{index}", f"a{index:02d}"
        conn.execute(
            "INSERT INTO checkpoints (id, session_id, git_commit_hash) VALUES (?, ?, ?)",
            (cid, sid, f"{index:040x}"),
        )
        conn.execute(
            "INSERT INTO assessments (id, checkpoint_id, verdict, impact_summary, diff_summary, model_name) "
            "VALUES (?, ?, ?, ?, ?, 'rule-based')",
            (aid, cid, verdict, impact, diff),
        )
        ids.append(aid)
    conn.commit()
    return ids


def test_packets_hide_commit_type_hash_and_verdict(ec_db, ec_repo, tmp_path):
    rows = [("expand", f"feat(core): add thing {i}", f"src/a{i}.py | 3 +++") for i in range(4)]
    rows += [("narrow", "revert: drop thing", "fix: inner subject line\nsrc/b.py | 2 --")]
    rows += [("neutral", NO_COMMIT_IMPACT, "docs: refresh documentation surface")]
    _seed(ec_db, rows)
    sample = create_verdict_sample(ec_db, size=6, seed=1)
    out = tmp_path / "packets.jsonl"
    db = ec_repo / ".entirecontext" / "db" / "local.db"

    _run(str(_DIR / "build_adjudication_packets.py"), str(db), sample["sample_id"], str(out))

    packets = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(packets) == 6
    for packet in packets:
        assert set(packet) == {"sample_id", "assessment_id", "subject", "diff_summary"}
        assert not _PREFIX.search(packet["subject"]) and not _PREFIX.search(packet["diff_summary"])
        assert not re.search(r"\b[0-9a-f]{40}\b", json.dumps(packet))
    assert {p["subject"] for p in packets} >= {"drop thing", ""}


def test_review_set_takes_every_disagreement_and_hides_answers(ec_db, ec_repo, tmp_path):
    ids = _seed(ec_db, [("neutral", f"chore: bump {i}", f"pkg{i} | 1 +") for i in range(8)])
    db = ec_repo / ".entirecontext" / "db" / "local.db"
    answers = tmp_path / "answers.jsonl"
    packets = tmp_path / "packets.jsonl"
    differ = {ids[0]: "expand", ids[1]: "insufficient"}
    answers.write_text(
        "".join(json.dumps({"assessment_id": a, "answer": differ.get(a, "neutral")}) + "\n" for a in ids),
        encoding="utf-8",
    )
    packets.write_text(
        "".join(json.dumps({"assessment_id": a, "subject": "s", "diff_summary": "d"}) + "\n" for a in ids),
        encoding="utf-8",
    )
    review, key = tmp_path / "review.jsonl", tmp_path / "key.json"

    _run(str(_DIR / "build_review_set.py"), str(db), str(answers), str(packets), "5", str(review), str(key))

    items = [json.loads(line) for line in review.read_text(encoding="utf-8").splitlines()]
    chosen = {item["assessment_id"] for item in items}
    assert len(items) == 4 and chosen >= set(differ)
    assert all(set(item) == {"n", "assessment_id", "subject", "diff_summary"} for item in items)
    record = json.loads(key.read_text(encoding="utf-8"))
    assert set(record["differ"]) == set(differ) and len(record["agree_selected"]) == 2
