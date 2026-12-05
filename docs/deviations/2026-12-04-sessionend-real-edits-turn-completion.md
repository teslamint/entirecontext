# Deviation: SessionEnd Real Edits — Turn Completion Rule

**Date:** 2026-12-04
**Author:** orchestrating session for `sessionend-real-edits`
**Authorized by:** maintainer, first-hand at the release-loop plan-approval gate, 2026-12-04T05:48:09Z

## Original contract

The approved spec `docs/specs/2026-12-04-sessionend-real-edits-design.md` (approved at `c9a44d9`) says, under Architecture → Bridge → Turn completion:

- The bridge counts open agent runs. A run opens at `before_agent_start` when no run is open, or at `agent_start` otherwise, and `agent_end` closes one.
- `agent_end` sends `Stop` when no run remains open and `willContinue` is not `true`.
- A late `agent_end` from run A that arrives after run B opens sends nothing.

Its Testing section adds `verify.sh` scenario 9, with two orders of a late `agent_end`. Its negative controls include "Counting a run only from `agent_start`: scenario 9, first order".

## Discovered contradiction

The plan review replayed the event sequences against the spec rule. Order 1 is `before_agent_start(A)`, `agent_start`, `before_agent_start(B)`, then A's late `agent_end`, `agent_start(B)`, and `agent_end(B)`:

- At `before_agent_start(B)`, run A is still counted, so B does not open a run.
- A's late `agent_end` brings the count to 0 and sends `Stop`. That completes turn B before B's tools run, and every later tool of B is dropped.

The plan's variant fails order 2 for the same reason.

The cause is the same in both. With one run open, a follow-up inside run A (spec S5) and a direct prompt B that arrives before A's late `agent_end` look the same at `before_agent_start(B)`. No counting rule can tell them apart.

The order can happen. omp sends the extension `agent_end` notification without waiting for it (`agent-session.ts:5401`). The runner runs each extension's handlers in sequence (`runner.ts:1664-1676`). Other installed extensions also handle `agent_end`, so this bridge's handler can run late.

## Necessity

`Stop` cannot depend on `agent_end` without a reliable way to tell which run ended:

- omp gives `agent_end` no run identity.
- `ctx.isIdle()` might help, but whether it is false while B's prompt is being prepared is unknown.

The rule below needs neither. It still meets every user scenario of the spec.

## Observable behavior

1. **Bridge.** The bridge sends `Stop` only in `before_agent_start` for a new prompt, after the duplicate-prompt guard and before `UserPromptSubmit`, and only when a turn is open. It sends no `Stop` on `turn_end`, `agent_start`, `agent_end`, or `session_shutdown`, and it has no run counter. The duplicate-prompt guard still resets on `turn_end`. A `before_agent_start` with `reason: "revive"` (a revived subagent; empty prompt) sends nothing, as omp's extension guide asks; today it sends an empty `UserPromptSubmit`.
2. **Capture.** `on_session_end` sets `turn_status = 'completed'` on the session's `in_progress` turns. It changes nothing else in them. So an omp session's last turn completes at SessionEnd without a second hook call inside omp's 2 s `session_shutdown` budget. Claude Code turns whose `Stop` never fired (for example after an interrupt; 200 such turns are in the live database) are also completed from now on. Their tools and files are unchanged.
3. **Scenarios.**
   - S4 (background wake): the edit lands on the open turn, because nothing closes it before the next prompt.
   - S5 (follow-up): the follow-up's `before_agent_start` completes the earlier turn.
   - A late `agent_end` has no effect in any order.
   - An async result that arrives after prompt B resumes through `agent.prompt` with no `before_agent_start`, so its tools land on turn B. Inference reads modified files per session, and turn B's later number only widens the window after the surfaced turn.
4. **Turn status during a session.** An omp turn stays `in_progress` from its prompt until the next prompt or SessionEnd. Today it completes after the first model call. Only PostToolUse decision surfacing reads `in_progress` (`decision_hooks.py:601`, off by default), and with this rule it sees the current prompt's turn for longer, which is correct.
5. **Extraction on `Stop`.** `session_lifecycle.on_stop` runs extraction. It now runs once per prompt, when the next prompt arrives, not once per model call. SessionEnd still makes its own final attempt.
6. **Prompt latency.** `Stop` now runs on the awaited `before_agent_start` path, ahead of `UserPromptSubmit`, so each prompt after the first waits for one more hook process (0.18 s measured in a small repository). Today `Stop` runs without waiting, on `turn_end`.
7. **Source version.** The omp source read for this addendum is commit `10b9b49` (2026-10-21). The installed omp 19.4.2 is newer; its binary contains the `reason: "revive"` path, which the source does not have. Probe P1 checks the event order on the installed version.

## Safety and consent boundaries

No new outward action. Every change is local: the omp extension's hook calls and one `UPDATE` in the SessionEnd handler.

## Verification changes

- `verify.sh`:
  - Scenario 1: prompt, tool, `turn_end`, shutdown. One turn, `completed` (by SessionEnd).
  - Scenario 2: the repeat prompt sends `Stop` first; two turns, both `completed`.
  - Scenario 3: retry re-fire, then `turn_end`, then no shutdown. One turn, still `in_progress`.
  - Scenario 6: late edit after `turn_end`.
  - Scenario 7: `agent_end` with `willContinue`, `agent_start`, edit, `agent_end`, shutdown. The edit is on turn 1, and no `Stop` was captured before shutdown.
  - Scenario 8: follow-up; two turns, each with its own tool.
  - Scenario 9 (one order): prompt A, `agent_end`, prompt B, A's late `agent_end`, an edit, shutdown. The edit is on turn B.
  - Scenario 10: prompt A, a tool, `before_agent_start` with `reason: "revive"` and an empty prompt, shutdown. One turn, and no `Stop` or second `UserPromptSubmit` was captured.
- New E2E test `test_session_end_completes_open_turns`: a turn left `in_progress` becomes `completed` at SessionEnd, and its `tools_used` and `files_modified` are unchanged.
- Negative controls, replacing the spec's bridge controls:
  - Sending `Stop` on `turn_end`: scenario 6 fails.
  - Sending `Stop` on any `agent_end`: scenarios 7 and 9 fail.
  - Removing the `Stop` before a new prompt: scenario 8 fails (turn A has B's tool).
  - Sending `Stop` before the duplicate guard: scenario 3 fails.
  - Removing the SessionEnd completion: scenario 1 and `test_session_end_completes_open_turns` fail.
  - The spec's "Counting a run only from `agent_start`" control no longer applies; it is dropped.
- SC5 is measured on the `ec hook handle --type SessionEnd` subprocess, as the spec says. The plan also times one SessionEnd on a copy of the live database (probe P2).
- SC4 counts a session only when all of these hold:
  - an omp transcript file exists for its session ID;
  - it has a decision selection, application, and outcome with `session_end` provenance, joined the way `core/maturity.py:_QUALIFYING_SQL` joins them;
  - a file in its `files_modified` is linked to that decision.

  A lesson application alone does not count.
- SC6 (real omp order) checks:
  - one `UserPromptSubmit` per prompt;
  - no `Stop` between the first edit and the wake edit;
  - the second prompt's `UserPromptSubmit` follows a `Stop`.

## Traceability

- Finding: plan review P0-1 by the reviewer subagent (same model) on plan draft `719e4b7`, and the matching external advisory.
- Affected: spec sections Architecture → Bridge, Risks (run-count drift no longer applies), Testing (`verify.sh` scenarios 3, 7, 9), Success Criteria SC4, SC5 and SC6, and the negative controls.
- Implementing units: plan U2 (SessionEnd completion) and U3 (bridge).
