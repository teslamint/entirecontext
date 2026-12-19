"""Build blinded adjudication packets for one stored stable-gate sample.

Usage: python scripts/experiments/adjudication/build_adjudication_packets.py DB SAMPLE_ID OUT.jsonl
       python scripts/experiments/adjudication/build_adjudication_packets.py DB --simulate SEED OUT.jsonl   (read-only, no sample stored)

Each packet holds the assessment ID, the commit subject without its conventional-commit
type, and the diff summary. It never holds the verdict, the model name, or the commit hash:
`git show` on the hash prints the type prefix that decides the rule-based verdict.
"""

import json
import re
import sqlite3
import sys

_TYPE_PREFIX = re.compile(r"^\s*[A-Za-z]+(\([^)]*\))?!?:\s*")
# A diff summary can also hold commit subjects (one per line); strip their type too.
_LINE_PREFIX = re.compile(r"^[ \t]*[A-Za-z]+(\([^)]*\))?!?:[ \t]*", re.MULTILINE)
_NO_COMMIT = "Auto-assessed checkpoint"


def _subject(impact: str | None) -> str:
    if not impact or impact == _NO_COMMIT:
        return ""
    return _TYPE_PREFIX.sub("", impact, count=1)


def main() -> None:
    db, sample, out = sys.argv[1], sys.argv[2], sys.argv[-1]
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    if sample == "--simulate":
        from entirecontext.core.verdict_adjudication import _pool, _select

        ids = [row["id"] for row in _select(_pool(conn), size=30, seed=int(sys.argv[3]))]
        sample_id = None
    else:
        row = conn.execute("SELECT assessment_ids FROM verdict_samples WHERE sample_id = ?", (sample,)).fetchone()
        if row is None:
            sys.exit(f"unknown sample {sample}")
        ids, sample_id = json.loads(row["assessment_ids"]), sample
    with open(out, "x", encoding="utf-8") as handle:
        for aid in ids:
            row = conn.execute(
                "SELECT impact_summary, diff_summary FROM assessments WHERE id = ?",
                (aid,),
            ).fetchone()
            packet = {
                "sample_id": sample_id,
                "assessment_id": aid,
                "subject": _subject(row["impact_summary"]),
                "diff_summary": _LINE_PREFIX.sub("", row["diff_summary"] or ""),
            }
            handle.write(json.dumps(packet, ensure_ascii=False) + "\n")
    print(f"{len(ids)} packets -> {out}")


if __name__ == "__main__":
    main()
