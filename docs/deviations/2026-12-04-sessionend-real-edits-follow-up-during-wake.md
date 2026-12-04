# Deviation: SessionEnd Real Edits — Follow-Up During a Background Wait

**Date:** 2026-12-04
**Author:** orchestrating session for `sessionend-real-edits`
**Authorized by:** maintainer, first-hand at the release-loop probe-contradiction decision, 2026-12-04T07:38:42Z

## Original contract

The approved plan `docs/plans/2026-12-04-001-fix-sessionend-real-edits-plan.md` (sealed at `cbd2a37`), probe P1 step 5, passes only when "no Stop falls between the first and the second edit". The first addendum `docs/deviations/2026-12-04-sessionend-real-edits-turn-completion.md` repeats this condition under Verification changes, SC6.

The first addendum's Observable behavior item 3 already states the case below: "An async result that arrives after prompt B resumes through `agent.prompt` with no `before_agent_start`, so its tools land on turn B."

## Discovered contradiction

Probe P1 ran the branch extension in real omp 19.4.3. Attempt 1 (`evidence/U4/probe-P1-1.md`) recorded the wake-and-follow-up run; the wake-only run was observed in the same session and is logged in the release-loop record, and attempt 2 (`evidence/U4/probe-P1-2.md`) captures both:

- **Wake only.** Prompt A started a background shell job and ended its turn. The job's result woke the run, and the agent edited again. Both edits stayed on turn A, and no `Stop` was sent.
- **Wake and follow-up.** Follow-up prompt B was sent while A was paused on the job. omp ran B during the pause, so the bridge sent `Stop` and B's `UserPromptSubmit`. A's later wake edit landed on turn B. The P1 checker condition above failed.

The checker assumed that omp would not start a new prompt during the pause. It does.

## Necessity

To keep the wake edit on turn A, the bridge must know which prompt a tool call belongs to. omp gives an extension no run or prompt identity on `tool_result`, so the bridge cannot tell A's wake edit from B's edits. That is the same limit that removed the run counter in the first addendum.

## Observable behavior

1. No code changes. The bridge rule of the first addendum stands.
2. When a new prompt arrives while an earlier prompt waits on background work, tools that run after the new prompt are recorded on the new prompt's turn, including the earlier prompt's wake edits.
3. Every edit is still recorded in the same session's `files_modified`. SessionEnd inference reads modified files per session, so the `session_end` application and outcome are still written. Only the turn number of the late edit differs. The overlap rule compares that turn number with the turn on which the decision was surfaced; a later turn number can only widen that window.

## Safety and consent boundaries

None. No outward action, and no change to code or data.

## Verification changes

- SC6 and probe P1 step 5 now check, on the wake-only run:
  - each user prompt has exactly one `UserPromptSubmit`;
  - at least two edit `PostToolUse` captures exist, the second after the background job's result;
  - no `Stop` falls between the first and the second edit;
  - no wait tool runs between the two edits, which proves a real background wake.
- They also check, on the wake-and-follow-up run:
  - the follow-up's `UserPromptSubmit` directly follows a `Stop`;
  - the wake edit is recorded after that `UserPromptSubmit`, and so on turn B, as item 2 says.
- Probe P1 attempt 2 records both runs.
- Plan step 5 also asks for the time from each `Stop` spawn to the next `UserPromptSubmit` spawn. The P1 captures show about 60 ms, but they time the fake `ec` shim, not EC; the real cost is the `Stop` hook process, about 0.2 s (first addendum, item 6).

## Traceability

- Finding: probe P1 attempt 1, outcome `contradiction`, at branch head `d6c8f6e`; the user chose to accept the behavior on 2026-12-04T07:38:42Z.
- Affected: plan U4 probe P1 step 5, spec SC6, and the first addendum's SC6 list.
- Implementing unit: U4 (probe P1 attempt 2).
