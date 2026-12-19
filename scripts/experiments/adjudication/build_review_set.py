"""Select the human review set for a model-adjudicated sample (rubric v1, step 2).

Usage: python scripts/experiments/adjudication/build_review_set.py DB ANSWERS.jsonl PACKETS.jsonl SEED OUT_REVIEW.jsonl OUT_KEY.json

Selects every item whose model answer differs from the rule-based verdict ("insufficient"
counts as a difference), plus the same number of agreeing items chosen at random, and
shuffles them. OUT_REVIEW holds packets only. OUT_KEY holds the selection record for
the orchestrator; the reviewer must not open it.
"""

import json
import random
import sqlite3
import sys


def main() -> None:
    db, answers_path, packets_path, seed, out_review, out_key = sys.argv[1:7]
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    answers = {json.loads(line)["assessment_id"]: json.loads(line) for line in open(answers_path, encoding="utf-8")}
    packets = [json.loads(line) for line in open(packets_path, encoding="utf-8")]
    rule = {aid: conn.execute("SELECT verdict FROM assessments WHERE id = ?", (aid,)).fetchone()[0] for aid in answers}
    differ = [aid for aid in answers if answers[aid]["answer"] != rule[aid]]
    agree = [aid for aid in answers if answers[aid]["answer"] == rule[aid]]
    rng = random.Random(int(seed))
    chosen = differ + rng.sample(agree, min(len(differ), len(agree)))
    rng.shuffle(chosen)
    by_id = {p["assessment_id"]: p for p in packets}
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
