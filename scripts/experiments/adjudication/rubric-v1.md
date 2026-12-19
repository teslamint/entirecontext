# Verdict adjudication rubric v1

Use this rubric to record an independent verdict for one item in a stable-gate sample (`ec checkpoint verdict-sample`). Record each verdict with `--rubric-version v1`.

## Question

Does the change in this checkpoint increase or reduce the options that the project has in the future?

## Answers

- `expand`: the change increases future options. Examples: a new capability, a new extension point, a refactor that removes coupling, a change that makes a later decision easier to reverse.
- `narrow`: the change reduces future options. Examples: a revert, a removed capability, new tight coupling, an irreversible data or contract choice, a workaround that adds debt.
- `neutral`: the change does neither to a significant degree. Examples: documentation, dependency bumps, test-only changes, formatting, small bug fixes that keep the design.
- `insufficient`: the packet does not give enough evidence to choose one of the three. Use this answer instead of guessing `neutral`.

## Evidence

Judge each item from its packet only. A packet holds the assessment ID, the commit subject with its conventional-commit type removed, and the diff summary (the file stat). It holds no commit hash, verdict, or model name.

Run the model in a directory outside the repository, with no access to the repository or to the EC database. A person who reviews items gets the same packets and does not run `ec checkpoint show`, `ec assess list`, or `git show` for the items, because each of these shows the rule-based verdict or the commit type that decides it.

## Procedure

The scripts in this directory build the files for steps 1 and 2. `build_adjudication_packets.py` writes the packets of a stored sample. `model-prompt-v1.md` is the model prompt. `build_review_set.py` writes the review set and a key file that only the orchestrator opens.

1. A model answers every item in the sample from its packet. The orchestrator stores the answers in a file and records nothing in EC yet.
2. The orchestrator compares each model answer with the rule-based verdict. It selects every item where they differ, and an equal number of items where they agree, chosen at random. It shuffles the selected items into one review set.
3. A person answers every item in the review set from the packets, without the model answers, the rule-based verdicts, or the information about which items differ.
4. The orchestrator records one verdict per item in EC, only after step 3 ends:
   - An item in the review set gets the person's answer, with `--kind human --adjudicator <name>`.
   - Any other item gets the model's answer, with `--kind model --adjudicator <model ID>`.
   - An item whose recorded answer would be `insufficient` is not recorded. The notes list it.
5. When fewer than 30 items are recorded, draw a new sample with a new seed and repeat the procedure for the new items.

The notes for each round give the sample ID, the seed, the model ID, the count of `insufficient` answers, and the person-model agreement on the review set.
