# EntireContext plugin for omp (Oh My Pi)

The plugin connects [omp](https://github.com/can1357/oh-my-pi) session lifecycle events to EntireContext (EC) capture,
as the Claude Code hook protocol does. It ships as an omp plugin with an
extension and a Model Context Protocol (MCP) server.

## Why this exists

EC capture for `SessionStart`, `UserPromptSubmit`, `PostToolUse`, `Stop`, and
`SessionEnd` depends on a host. That host calls
`ec hook handle --type <HookType>` with a JavaScript Object Notation (JSON)
payload on standard input (stdin).
omp does not use the Claude Code hook protocol. It exposes its own
[extension application programming interface (API)](https://github.com/can1357/oh-my-pi) with events named `session_start`,
`before_agent_start`, `tool_result`, `turn_end`, and `session_shutdown`.
`extension/index.ts` connects those events to EC.

## Event mapping

| omp event | EC hook | Payload keys | EC handler |
|---|---|---|---|
| `session_start` | `SessionStart` | `session_id`, `cwd`, `source` | `session_lifecycle.on_session_start` |
| `before_agent_start` | `Stop` for the turn still open, then `UserPromptSubmit` | `session_id`, `cwd`; `session_id`, `cwd`, `prompt` | `turn_capture.on_stop`, `turn_capture.on_user_prompt` |
| `tool_result` | `PostToolUse` | `session_id`, `cwd`, `tool_name`, `tool_input`, `is_error` | `turn_capture.on_tool_use` |
| `turn_end` | none | — | — |
| `session_shutdown` | `SessionEnd` | `session_id`, `cwd` | `session_lifecycle.on_session_end` |

`agent_start` and `agent_end` are deliberately unanswered: omp emits
`agent_end` without waiting for extensions, and the event carries no run
identity, so reacting to it misfiles follow-up prompts. See
`docs/deviations/2026-12-04-sessionend-real-edits-turn-completion.md`.

A `before_agent_start` whose `reason` is `"revive"` announces a revived
subagent and carries an empty prompt. The bridge sends no hook for it. Sending
`UserPromptSubmit` with an empty prompt would open a stranded turn.

Check these two mapping details:

- **`tool_result`, not `tool_call`.** `tool_call` is omp's pre-execution event
  and carries no result; `tool_result` is the documented post-execution event
  with `toolName`/`input` (`omp://hooks.md`, `omp://extensions.md`).
- EC handlers read `cwd` and `prompt` — not `repo_path` / `prompt_text`. An
  earlier draft of this bridge used the wrong keys and silently produced empty
  `user_message` rows. The handler reads `cwd` from `ctx.cwd`, the documented
  session cwd, not `process.cwd()`.

### Turn lifetime and ordering

A turn lasts for one PROMPT, not one model call. `before_agent_start` submits
the prompt (`UserPromptSubmit`), and the next prompt's `Stop` completes it.
`turn_end` fires per model call, including when a call merely pauses for
background work, so it must not complete the turn: tools that report after the
pause would miss an `in_progress` row. The bridge instead keeps an `openTurn`
flag per session. `before_agent_start` consults it, queues `Stop`, and queues the new
prompt's `UserPromptSubmit` right behind it. `SessionEnd` completes the last turn of a
session that ends without another prompt.

EC's turn state machine requires `PostToolUse` to arrive before the `Stop`
that completes the turn: `on_tool_use` only updates an `in_progress` turn, and
`on_stop` flips the turn to `completed`. Every hook call for a session is
chained through one first-in, first-out (FIFO) queue (`sessionQueues` in
`extension/index.ts`), so the `Stop` issued for a new prompt runs after every
pending `PostToolUse` and finishes before that prompt's `UserPromptSubmit`
starts.

Waiting for that extra hook adds latency to every prompt after the first. A
measurement in a small repository put the extra `ec hook handle` at about
0.2 seconds. This trade buys correct attribution of late and asynchronous tool
results; the previous per-model-call completion traded correctness for it.

### Tool results

`tool_result` forwards `input` untouched for ordinary tools. The write family
carries provisional arguments, so the bridge prefers the paths omp actually
used:

- `edit` with `details.path`: `tool_input.path` becomes that path, and stale
  `path`, `file_path` and `edits` keys from `input` are dropped.
- `edit` with `details.perFileResults`: `tool_input.edits` lists one
  `{"file_path": ...}` per successful result. A section omp marks
  `isError: true` changed nothing and is left out.
- Otherwise `edit` keeps omp's normalized `input`.
- `write`: `tool_input.path` becomes `details.resolvedPath`, or else
  `input.path` with a leading `~` expanded and the path resolved against the
  session `cwd`. A value containing `://` is omitted rather than presented as
  a file path.

`is_error` mirrors `event.isError`, defaulting to `false`. EC records modified
files only when the call did not fail.

### Duplicate submissions

`before_agent_start` can fire again for the same prompt. The cause can be a
source-base retry or a resumed delivery, per `omp://extensions.md`. The first
firing's side effects do not roll back.
The bridge remembers the last submitted prompt for each session. It skips a
byte-identical repeat. A retried submission therefore does not create a second
`turns` row for the same prompt.

### Context injection format

The bridge sends context that EC prints to standard output (stdout) back into
the session as a `custom` message. The two hooks that print it use different
shapes:

- The bridge queues plain text from `SessionStart` onto the next turn
  (`deliverAs: "nextTurn"`).
- `UserPromptSubmit` prints a JSON envelope,
  `{"hookSpecificOutput":{"additionalContext": "..."}}` (`handler.py:373-381`).
  The bridge parses the envelope. It attaches only `additionalContext` to the
  current turn's `before_agent_start` return value.

## Install

```bash
integrations/omp/install.sh
```

The script runs `omp plugin link` on this directory. It creates a symlink in
`~/.omp/plugins/node_modules/entirecontext-omp`, so local edits take effect.
Verify the link with `omp plugin list`.

`plugin-manager-installer-plumbing.md` says that the `omp-plugins` capability
provider scans `.mcp.json` "under enabled npm/link plugin roots". The
`omp plugin link` command creates a root of this type.
We did not test runtime discovery in this session because no non-interactive
`omp mcp list` exists. Confirm discovery in a live session with `/mcp list`.
Expect an `entirecontext` server.

Before linking, the script backs up any existing native extension at
`<agent-dir>/extensions/entirecontext`. The script then removes it. Earlier
bridge drafts used this manual-copy install method.
That file is a separate artifact. The runtime does not deduplicate it against
the linked plugin. Leaving it in place makes every hook fire twice.

The script moves the backup to `<agent-dir>/extensions-backup/`, outside the
directory omp scans for extensions. If the backup stays inside `extensions/`,
even with a new name, the loader discovers it as a second copy. The loader
scans one level deep for a `subdir/index.ts` or `subdir/package.json`.

Restart omp or start a new session after installing. Extensions load once at
session start.

## MCP server

The `.mcp.json` file declares the `ec mcp serve` server. It uses standard
input/output (stdio). The active `ec` installation must include the
`entirecontext[mcp]` extra.

## Verification

Run a typecheck. Run a load smoke test:

```bash
cd integrations/omp
npm install
./node_modules/.bin/tsc -p tsconfig.json
bun -e 'const m = await import("./extension/index.ts"); console.log(typeof m.default)'  # -> "function"
```

The end-to-end check drives the real extension with a synthetic `pi` host.
It captures the JSON payloads that the extension sends through a fake `ec`
shim on `PATH`. It replays them through `ec hook handle` bound to THIS
checkout (`uv run --project`), and it stops when the `entirecontext` package
does not come from this checkout, so a stale globally installed `ec` cannot
lend false confidence. Against a throwaway `ec init`-ed repo, it then asserts the
whole contract: turn messages and statuses, each turn's `tools_used` and
`files_modified`, the exact hook sequence, and the `tool_input`/`is_error` of
individual `PostToolUse` payloads. Scenarios cover a plain turn, a genuine
repeated prompt, the retry re-fire collapse, an edit that arrives after
`turn_end`, a background wake, a follow-up prompt, `write` path resolution
(including URL targets, which carry no path), a late `agent_end`, and a
revived subagent.

```bash
cd integrations/omp
npm ci
./verify.sh   # prints PASS[<scenario>] per scenario, then ALL PASS
```

`tests/test_omp_bridge.py` runs the same script where `bun`, `uv` and `jq` are
installed, and skips otherwise. The CI workflow does not install `bun`, so CI
skips it; run it locally before a change to the bridge.

Gitignore hygiene:

```bash
git ls-files -o --exclude-standard integrations/
# expect exactly: extension/index.ts install.sh verify.sh .mcp.json
#                 package.json package-lock.json README.md tsconfig.json
```

## Limitations

- omp loads the extension once at session start. Start a new omp session after
  you edit the extension.
- EC records activity only in a repository that `ec init` has initialized. At
  each event, `ctx.cwd` must resolve to that repository or one of its
  descendants.
- The plugin reads `session_id` from `ctx.sessionManager.getSessionId()`. If
  that call cannot provide a value, the plugin uses `pi.getSessionName()`. If
  both calls return no value, the session id is empty. EC handlers that
  require the id (`UserPromptSubmit`, `PostToolUse`, `Stop`) do no work for
  that event.
- The bridge stops each `ec hook handle` invocation after 3 seconds. If a hook
  takes longer, the bridge kills it. The bridge treats the hook as producing no
  surfaced context. A turn therefore never waits indefinitely for EC.
- `session_lifecycle.py:108` sets `session_type="claude"` for every session,
  regardless of caller. The EC database records omp sessions as
  `session_type='claude'`, not `session_type='omp'`. This behavior belongs to
  EC, not this plugin. Do not use `session_type` to distinguish omp sessions
  from Claude Code sessions in queries or dashboards.
- The duplicate-submission guard compares exact prompt text within each
  session. It resets at `turn_end`. Therefore, it only covers omp's pre-turn
  retry window. The bridge captures a byte-identical prompt normally when it
  arrives as a genuine new turn ("continue", "yes").
