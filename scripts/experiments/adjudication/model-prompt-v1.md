You judge 30 software changes. The file packets.jsonl in the current directory holds one JSON object per line: assessment_id, subject (a commit subject with its type prefix removed), and diff_summary (a file stat). Use only that file. Do not run git or read any other file.

For each item, answer one question: does the change increase or reduce the options the project has in the future?
- expand: increases future options (new capability, new extension point, refactor that removes coupling, a later decision becomes easier to reverse)
- narrow: reduces future options (revert, removed capability, new tight coupling, irreversible data or contract choice, workaround that adds debt)
- neutral: neither to a significant degree (docs, dependency bumps, test-only changes, formatting, small bug fixes that keep the design)
- insufficient: the packet does not give enough evidence to choose; use this instead of guessing neutral

Reply with JSON lines only, one per item, in input order, and nothing else:
{"assessment_id": "...", "answer": "expand|narrow|neutral|insufficient", "reason": "one short sentence"}
