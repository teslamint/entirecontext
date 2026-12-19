"""Select the human review set for a model-adjudicated sample (rubric v1, step 2).

Usage: python scripts/experiments/adjudication/build_review_set.py DB ANSWERS.jsonl PACKETS.jsonl SEED OUT_REVIEW.jsonl OUT_KEY.json

Selects every item whose model answer differs from the rule-based verdict ("insufficient"
counts as a difference), plus the same number of agreeing items chosen at random, and
shuffles them. OUT_REVIEW holds packets only. OUT_KEY holds the selection record for
the orchestrator; the reviewer must not open it.

Before it writes either file, the script checks that both inputs have unique IDs, the same
ID set, and a valid answer for each item, and that each item is still a rule-based row
(enrichment sets model_name). A truncated model reply or an enriched item stops the script.
"""

import json
import random
import sqlite3
import sys
from pathlib import Path

_ANSWERS = {"expand", "narrow", "neutral", "insufficient"}


def _load(path: str, what: str) -> dict[str, dict]:
    items: dict[str, dict] = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            item = json.loads(line)
            aid = item.get("assessment_id")
            if not aid or aid in items:
                sys.exit(f"{what}: missing or duplicate assessment_id {aid!r}")
            items[aid] = item
    return items


def main() -> None:
    db, answers_path, packets_path, seed, out_review, out_key = sys.argv[1:7]
    # as_uri() escapes "#" and "?" in the path; a raw "file:" string would read them as URI syntax.
    conn = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
    answers = _load(answers_path, "answers")
    by_id = _load(packets_path, "packets")
    if set(answers) != set(by_id):
        missing, extra = sorted(set(by_id) - set(answers)), sorted(set(answers) - set(by_id))
        sys.exit(f"answers and packets differ: no answer for {missing}, no packet for {extra}")
    bad = sorted(aid for aid, item in answers.items() if item.get("answer") not in _ANSWERS)
    if bad:
        sys.exit(f"invalid answer for {bad}")
    rule = {}
    for aid in answers:
        row = conn.execute(
            "SELECT verdict FROM assessments WHERE id = ? AND model_name = 'rule-based'",
            (aid,),
        ).fetchone()
        if row is None:
            sys.exit(f"assessment {aid} is no longer a rule-based row; draw a new sample")
        rule[aid] = row[0]
    differ = [aid for aid in answers if answers[aid]["answer"] != rule[aid]]
    agree = [aid for aid in answers if answers[aid]["answer"] == rule[aid]]
    rng = random.Random(int(seed))
    chosen = differ + rng.sample(agree, min(len(differ), len(agree)))
    rng.shuffle(chosen)
    with open(out_review, "x", encoding="utf-8") as handle:
        for index, aid in enumerate(chosen, 1):
            packet = by_id[aid]
            handle.write(
                json.dumps(
                    {
                        "n": index,
                        "assessment_id": aid,
                        "subject": packet["subject"],
                        "diff_summary": packet["diff_summary"],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    with open(out_key, "x", encoding="utf-8") as handle:
        json.dump(
            {"seed": int(seed), "differ": differ, "agree_selected": [a for a in chosen if a not in differ]}, handle
        )
    print(f"review set: {len(chosen)} items ({len(differ)} differ, {len(chosen) - len(differ)} agree)")


if __name__ == "__main__":
    main()
