"""Build blinded adjudication packets for one stored stable-gate sample.

Usage: python scripts/experiments/adjudication/build_adjudication_packets.py DB SAMPLE_ID OUT.jsonl
       python scripts/experiments/adjudication/build_adjudication_packets.py DB --simulate SEED OUT.jsonl   (read-only, no sample stored)

Each packet holds the assessment ID, the commit subject without its conventional-commit
type, and the diff summary. It never holds the verdict, the model name, or the commit hash:
`git show` on the hash prints the type prefix that decides the rule-based verdict.

The script refuses a sample that holds an item enrichment has rewritten (model_name is no
longer 'rule-based'): its summary could then carry the rule verdict. Feedback alone does
not count; enrichment always sets model_name, and many rule rows carry feedback such as
"auto:committed" without a rewritten summary.
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

# A conventional-commit type ("fix(x)!: "), or a word the rule reads without a colon
# (core/auto_assess.py: ^feat[\s(:] and ^revert[\s(:]). A revert quotes the reverted subject,
# so a following quote is stripped too and the loop reaches the inner prefix.
_PREFIX = re.compile(
    r"""^[ \t]*(?:[A-Za-z]+(?:\([^)\n]*\))?!?:|(?:feat|revert)(?=[\s(]))(?:\([^)\n]*\))?[ \t"]*""",
    re.IGNORECASE,
)
_NO_COMMIT = "Auto-assessed checkpoint"


def strip_types(text: str) -> str:
    """Strip every type prefix from the start of each line, repeating for nested forms."""
    lines = []
    for line in text.split("\n"):
        previous = None
        while previous != line:
            previous, line = line, _PREFIX.sub("", line, count=1)
        lines.append(line)
    return "\n".join(lines)


def _subject(impact: str | None) -> str:
    if not impact or impact == _NO_COMMIT:
        return ""
    return strip_types(impact)


def main() -> None:
    db, sample, out = sys.argv[1], sys.argv[2], sys.argv[-1]
    # as_uri() escapes "#" and "?" in the path; a raw "file:" string would read them as URI syntax.
    conn = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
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
    rows = []
    for aid in ids:
        row = conn.execute(
            "SELECT impact_summary, diff_summary FROM assessments WHERE id = ? AND model_name = 'rule-based'",
            (aid,),
        ).fetchone()
        if row is None:
            sys.exit(f"assessment {aid} is no longer a rule-based row; draw a new sample")
        rows.append((aid, row))
    with open(out, "x", encoding="utf-8") as handle:
        for aid, row in rows:
            packet = {
                "sample_id": sample_id,
                "assessment_id": aid,
                "subject": _subject(row["impact_summary"]),
                "diff_summary": strip_types(row["diff_summary"] or ""),
            }
            handle.write(json.dumps(packet, ensure_ascii=False) + "\n")
    print(f"{len(ids)} packets -> {out}")


if __name__ == "__main__":
    main()
