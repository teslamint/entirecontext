#!/usr/bin/env bash
# End-to-end contract check for the EntireContext omp plugin.
#
# Each scenario drives the real extension with a synthetic `pi` host,
# capturing the exact JSON payloads it sends to `ec` via a fake `ec` shim on
# PATH, then replays those payloads through the real `ec hook handle`
# against a throwaway `ec init`-ed repository and asserts on the resulting
# `turns` rows — proving the bridge, not just the shim, delivers real data.
#
# Turn completion is per prompt, not per model call; expectations live as
# declarative JSON specs beside each drive and are graded by one comparator.
#
# Scenarios:
#   main                  a prompt, a tool result, turn_end, shutdown. turn_end
#                         sends nothing and SessionEnd completes the turn.
#   dedup-genuine-repeat  a byte-identical prompt after turn_end is a genuine
#                         new turn: two completed turns, with a Stop for the
#                         first prompted by the second before_agent_start.
#   dedup-retry-collapse  the same prompt re-fired with no turn_end between
#                         collapses to a single turn that stays in_progress
#                         (the driver omits shutdown on purpose).
#   late-edit             an edit reporting after turn_end still belongs to
#                         the open turn; details.path displaces input paths;
#                         a failed edit adds no modified file.
#   bg-wake               agent_end (willContinue, awaitingAsyncWork) and
#                         agent_start provoke nothing: no Stop, and the waking
#                         edit lands on the same turn.
#   follow-up             a follow-up prompt closes the earlier turn; each turn
#                         lists only its own tools.
#   late-agent-end        a stale agent_end from the earlier run arrives after
#                         the next prompt; it changes nothing.
#   revive                before_agent_start with reason "revive" sends no
#                         hook at all.
#   no-ec-on-PATH         when `ec` is absent, spawn fails asynchronously
#                         (ENOENT) and the stdin write can race the dead pipe;
#                         the stdin 'error' listener must absorb it so the host
#                         exits cleanly instead of crashing.
#   install-fresh-agent-dir  install.sh must complete on a fresh
#                         PI_CODING_AGENT_DIR without an extensions subdir
#                         (a bare `find` would abort under set -euo pipefail).
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The global `ec` on PATH may be an older install. Bind replay to this
# checkout's environment once, up front: `uv run` syncs the project, and the
# resulting console script runs every hook without paying uv startup per call.
PROJECT_DIR="$(cd "$SRC_DIR/../.." && pwd)"
EC_BIN="$(uv run --project "$PROJECT_DIR" python -c 'import os, sys; print(os.path.join(sys.prefix, "bin", "ec"))')"
EC_PYTHON="$(uv run --project "$PROJECT_DIR" python -c 'import sys; print(sys.executable)')"
if [[ ! -x "$EC_BIN" ]]; then
  echo "FAIL[setup]: no ec console script at $EC_BIN" >&2
  exit 1
fi
EC_ORIGIN="$("$EC_PYTHON" -c 'import entirecontext, os; print(os.path.realpath(entirecontext.__file__))')"
if [[ "$EC_ORIGIN" != "$(cd "$PROJECT_DIR" && pwd -P)/src/entirecontext/"* ]]; then
  echo "FAIL[setup]: entirecontext resolves to $EC_ORIGIN, not this checkout" >&2
  exit 1
fi
# `ec init` and each replayed hook write the global database and agent config
# under $HOME. Give them a throwaway HOME so a pytest run of this script never
# registers temp repos in the developer's ~/.entirecontext or ~/.claude.
EC_HOME="$(mktemp -d)"
trap 'rm -rf "$EC_HOME"' EXIT

# Captures are journalled in emission order: the shim appends
# "<hook>\t<file>" to journal.txt, so replay and assertions never infer order
# from randomised file names. No locking needed: the extension serialises hook
# spawns per session, so the shim never runs concurrently with itself.
make_fake_ec() {
  local fakebin="$1" capture_dir="$2"
  : > "$capture_dir/journal.txt"
  cat > "$fakebin/ec" <<EOF
#!/usr/bin/env bash
capture_dir="$capture_dir"
f=\$(mktemp "\$capture_dir/payload-XXXXXXXX")
cat > "\$f"
hook=\$(jq -r .hook "\$f" 2>/dev/null)
printf '%s\t%s\n' "\$hook" "\$(basename "\$f")" >> "\$capture_dir/journal.txt"
case "\$hook" in
  UserPromptSubmit) echo '{"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"note"}}' ;;
  SessionStart) echo "plain note" ;;
  *) echo "" ;;
esac
EOF
  chmod +x "$fakebin/ec"
}

# Runs one scenario: drives $drive_script against a throwaway repo, replays the
# journalled captures in emission order through this checkout's `ec`, and grades
# the resulting rows plus payloads against the JSON scenario spec (§ comparator
# below). Expectations live beside each drive, never as loose counts.
run_scenario() {
  local name="$1" drive_script="$2" spec="$3"
  local work capture_dir fakebin repo session_id result captures count

  work=$(mktemp -d)
  capture_dir="$work/captures"
  fakebin="$work/fakebin"
  repo="$work/repo"
  mkdir -p "$capture_dir" "$fakebin" "$repo"

  make_fake_ec "$fakebin" "$capture_dir"
  printf '%s' "$drive_script" > "$work/drive.mjs"

  (cd "$repo" && git init -q && git config user.email t@example.com && git config user.name Test && git commit --allow-empty -q -m init)
  (cd "$repo" && HOME="$EC_HOME" "$EC_BIN" init >/dev/null 2>&1)

  session_id="verify-$name-$(date +%s)-$$"
  PATH="$fakebin:$PATH" bun "$work/drive.mjs" "$SRC_DIR" "$repo" "$session_id"

  captures=""
  while IFS=$'\t' read -r hook file; do
    [[ -n "$hook" ]] || continue
    captures="${captures:+$captures,}$hook"
    # Replay through THIS worktree's code, not whichever `ec` sits on PATH.
    HOME="$EC_HOME" "$EC_BIN" hook handle --type "$hook" < "$capture_dir/$file" >/dev/null
  done < "$capture_dir/journal.txt"
  count=$(wc -l < "$capture_dir/journal.txt" | tr -d ' ')

  result=$("$EC_PYTHON" -c "
import sqlite3, json
conn = sqlite3.connect('$repo/.entirecontext/db/local.db')
conn.row_factory = sqlite3.Row
rows = conn.execute('SELECT user_message, tools_used, files_modified, turn_status FROM turns WHERE session_id = ? ORDER BY turn_number', ('$session_id',)).fetchall()
print(json.dumps([dict(r) for r in rows]))
")

  echo "[$name] captures=$count($captures)"
  python3 - "$name" "$result" "$capture_dir" "$spec" <<'PY'
import json
import os
import sys


name, raw_rows, capture_dir, raw_spec = sys.argv[1:]
issues = []


def complain(message):
    issues.append(str(message))


def expect(label, got, want):
    if got != want:
        complain("%s: expected %r, got %r" % (label, want, got))


def column_as_list(value):
    if value is None or value == "":
        return []
    try:
        return json.loads(value)
    except ValueError:
        return "<<invalid JSON: %r>>" % (value,)


spec = json.loads(raw_spec)
rows = json.loads(raw_rows)

journalled = []
with open(os.path.join(capture_dir, "journal.txt")) as handle:
    for line in handle:
        line = line.rstrip("\n")
        if not line:
            continue
        hook, _, filename = line.partition("\t")
        if not filename:
            complain("malformed journal line %r" % line)
            continue
        journalled.append((hook, filename))

expect("hook order", [hook for hook, _ in journalled], spec.get("hooks"))

wanted_turns = spec.get("turns", [])
if len(rows) != len(wanted_turns):
    complain("turn count: expected %d, got %d rows: %r"
             % (len(wanted_turns), len(rows), rows))
else:
    for index, (row, want) in enumerate(zip(rows, wanted_turns)):
        label = "turn %d" % index
        expect(label + " user_message", row.get("user_message"), want.get("message"))
        expect(label + " tools_used", column_as_list(row.get("tools_used")),
               want.get("tools", []))
        expect(label + " files_modified", column_as_list(row.get("files_modified")),
               want.get("files", []))
        expect(label + " turn_status", row.get("turn_status"), want.get("status"))

posted = []
for hook, filename in journalled:
    if hook != "PostToolUse":
        continue
    try:
        with open(os.path.join(capture_dir, filename)) as handle:
            posted.append(json.load(handle))
    except (OSError, ValueError) as exc:
        complain("cannot read PostToolUse payload %s: %s" % (filename, exc))

wanted_posts = spec.get("posts")
if wanted_posts is not None and len(posted) != len(wanted_posts):
    complain("PostToolUse payload count: expected %d, got %d: %r"
             % (len(wanted_posts), len(posted), posted))
elif wanted_posts:
    for index, (payload, want) in enumerate(zip(posted, wanted_posts)):
        label = "PostToolUse %d" % index
        if "path" in want:
            expect(label + " tool_input.path",
                   (payload.get("tool_input") or {}).get("path"), want["path"])
        if "is_error" in want:
            expect(label + " is_error", payload.get("is_error"), want["is_error"])

if issues:
    print("FAIL[%s]:" % name)
    for issue in issues:
        print("  - " + issue)
    raise SystemExit(True)
print("PASS[%s]" % name)
PY

  rm -rf "$work"
}

DRIVE_PRELUDE='const [srcDir, cwd, sessionId] = process.argv.slice(2);
const mod = await import(`${srcDir}/extension/index.ts?t=${Date.now()}`);
const handlers = {};
const pi = {
  setLabel: () => {},
  getSessionName: () => sessionId,
  sendMessage: () => {},
  on: (event, handler) => { handlers[event] = handler; },
  logger: { warn: (m) => console.error(m) },
};
mod.default(pi);
const ctx = { cwd, sessionManager: { getSessionId: () => sessionId } };
// Events without a registered handler are inert (the bridge listens only to
// what it needs); firing them must never blow up the driver.
const fire = (name, event = {}) => {
  const handler = handlers[name];
  return handler ? handler(event, ctx) : undefined;
};
await handlers.session_start({}, ctx);
'

MAIN_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "verify harness prompt" });
fire("tool_result", { toolName: "bash", input: { command: "echo hi" } });
fire("turn_end");
await handlers.session_shutdown({}, ctx);
'
MAIN_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "PostToolUse", "SessionEnd"],
  "turns": [
    {"message": "verify harness prompt", "tools": ["bash"], "files": [],
     "status": "completed"}
  ]
}'

DEDUP_REPEAT_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "same prompt" });
fire("turn_end");
await fire("before_agent_start", { prompt: "same prompt" });
fire("turn_end");
await handlers.session_shutdown({}, ctx);
'
DEDUP_REPEAT_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "Stop", "UserPromptSubmit",
            "SessionEnd"],
  "turns": [
    {"message": "same prompt", "tools": [], "files": [], "status": "completed"},
    {"message": "same prompt", "tools": [], "files": [], "status": "completed"}
  ]
}'

DEDUP_RETRY_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "same prompt" });
await fire("before_agent_start", { prompt: "same prompt" });
fire("turn_end");
'
DEDUP_RETRY_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit"],
  "turns": [
    {"message": "same prompt", "tools": [], "files": [], "status": "in_progress"}
  ]
}'

LATE_EDIT_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "late edit turn" });
fire("turn_end");
fire("tool_result", {
  toolName: "edit",
  input: { file_path: "tentative-input.ts" },
  details: { path: "effective-target.ts" },
});
fire("tool_result", {
  toolName: "edit",
  input: { file_path: "failed-target.ts" },
  details: { path: "failed-effective.ts" },
  isError: true,
});
fire("tool_result", {
  toolName: "edit",
  input: { input: "[multi-a.ts#AAAA]\n[multi-b.ts#BBBB]" },
  details: { perFileResults: [
    { path: "multi-ok.ts", diff: "+x" },
    { path: "multi-failed.ts", diff: "", isError: true, errorText: "anchor mismatch" },
  ] },
});
fire("turn_end");
await handlers.session_shutdown({}, ctx);
'
LATE_EDIT_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUse",
            "PostToolUse", "SessionEnd"],
  "turns": [
    {"message": "late edit turn", "tools": ["edit"],
     "files": ["effective-target.ts", "multi-ok.ts"], "status": "completed"}
  ],
  "posts": [
    {"path": "effective-target.ts", "is_error": false},
    {"path": "failed-effective.ts", "is_error": true},
    {"is_error": false}
  ]
}'

BG_WAKE_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "wake turn" });
fire("agent_end", { willContinue: true, awaitingAsyncWork: true });
fire("agent_start");
fire("tool_result", {
  toolName: "edit",
  input: { file_path: "tentative-input.ts" },
  details: { path: "waking-edit.ts" },
});
fire("agent_end", {});
await handlers.session_shutdown({}, ctx);
'
BG_WAKE_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "PostToolUse", "SessionEnd"],
  "turns": [
    {"message": "wake turn", "tools": ["edit"], "files": ["waking-edit.ts"],
     "status": "completed"}
  ]
}'

FOLLOW_UP_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "follow up A" });
fire("tool_result", { toolName: "bash", input: { command: "echo a" } });
await fire("before_agent_start", { prompt: "follow up B" });
fire("tool_result", { toolName: "read", input: { file_path: "b.txt" } });
fire("agent_end", {});
await handlers.session_shutdown({}, ctx);
'
FOLLOW_UP_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "PostToolUse", "Stop",
            "UserPromptSubmit", "PostToolUse", "SessionEnd"],
  "turns": [
    {"message": "follow up A", "tools": ["bash"], "files": [],
     "status": "completed"},
    {"message": "follow up B", "tools": ["read"], "files": [],
     "status": "completed"}
  ]
}'

WRITE_PATHS_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "write paths" });
fire("tool_result", { toolName: "write", input: { path: "rel.txt" }, details: { resolvedPath: `${cwd}/resolved.txt` } });
fire("tool_result", { toolName: "write", input: { path: "sub/relative.txt" } });
fire("tool_result", { toolName: "write", input: { path: "local://notes.md" } });
fire("tool_result", { toolName: "write", input: { path: "rel.txt" }, details: { resolvedPath: "xd://ask" } });
await handlers.session_shutdown({}, ctx);
'
WRITE_PATHS_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUse",
            "PostToolUse", "PostToolUse", "SessionEnd"],
  "turns": [
    {"message": "write paths", "tools": ["write"],
     "files": ["resolved.txt", "sub/relative.txt"], "status": "completed"}
  ],
  "posts": [
    {"is_error": false},
    {"is_error": false},
    {"path": null, "is_error": false},
    {"path": null, "is_error": false}
  ]
}'

LATE_AGENT_END_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "late end A" });
fire("agent_end", {});
await fire("before_agent_start", { prompt: "late end B" });
fire("agent_end", {});
fire("tool_result", {
  toolName: "edit",
  details: { path: "later-turn-edit.ts" },
});
await handlers.session_shutdown({}, ctx);
'
LATE_AGENT_END_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "Stop", "UserPromptSubmit",
            "PostToolUse", "SessionEnd"],
  "turns": [
    {"message": "late end A", "tools": [], "files": [], "status": "completed"},
    {"message": "late end B", "tools": ["edit"],
     "files": ["later-turn-edit.ts"], "status": "completed"}
  ]
}'

REVIVE_DRIVE="$DRIVE_PRELUDE"'
await fire("before_agent_start", { prompt: "revive host prompt" });
fire("tool_result", { toolName: "bash", input: { command: "echo alive" } });
await fire("before_agent_start", { prompt: "", reason: "revive" });
await handlers.session_shutdown({}, ctx);
'
REVIVE_EXPECT='{
  "hooks": ["SessionStart", "UserPromptSubmit", "PostToolUse", "SessionEnd"],
  "turns": [
    {"message": "revive host prompt", "tools": ["bash"], "files": [],
     "status": "completed"}
  ]
}'

run_scenario main "$MAIN_DRIVE" "$MAIN_EXPECT"
run_scenario dedup-genuine-repeat "$DEDUP_REPEAT_DRIVE" "$DEDUP_REPEAT_EXPECT"
run_scenario dedup-retry-collapse "$DEDUP_RETRY_DRIVE" "$DEDUP_RETRY_EXPECT"
run_scenario late-edit "$LATE_EDIT_DRIVE" "$LATE_EDIT_EXPECT"
run_scenario bg-wake "$BG_WAKE_DRIVE" "$BG_WAKE_EXPECT"
run_scenario follow-up "$FOLLOW_UP_DRIVE" "$FOLLOW_UP_EXPECT"
run_scenario write-paths "$WRITE_PATHS_DRIVE" "$WRITE_PATHS_EXPECT"
run_scenario late-agent-end "$LATE_AGENT_END_DRIVE" "$LATE_AGENT_END_EXPECT"
run_scenario revive "$REVIVE_DRIVE" "$REVIVE_EXPECT"

# Scenario 4: `ec` dies instantly. `child.stdin.end()` racing the dead pipe
# emits EPIPE on the stdin stream; without the 'error' listener the Node host
# crashes with an unhandled 'error' event. Crash-mode evidence: 5/5 under
# plain node; bun does not propagate stdin 'error' to an uncaughtException in
# 10/10 probes (100KB payload, closed fd, delayed write), so this scenario
# asserts the survival contract but cannot fail deterministically pre-fix
# under bun.
NO_EC_DIR=$(mktemp -d)
mkdir -p "$NO_EC_DIR/bin"
printf '#!/usr/bin/env bash\nexit 0\n' > "$NO_EC_DIR/bin/ec"
chmod +x "$NO_EC_DIR/bin/ec"
NO_EC_DRIVE="$DRIVE_PRELUDE"'
const big = "x".repeat(100 * 1024); // exceeds pipe buffer: write must hit the dead pipe
await handlers.before_agent_start({ prompt: "ec dies instantly", tool_input: { data: big } }, ctx);
handlers.tool_result({ toolName: "bash", input: { command: "echo hi", data: big } }, ctx);
handlers.turn_end({}, ctx);
await handlers.session_shutdown({}, ctx);
'
printf '%s' "$NO_EC_DRIVE" > "$NO_EC_DIR/drive.mjs"
PATH="$NO_EC_DIR/bin:$(dirname "$(command -v bun)")" bun "$NO_EC_DIR/drive.mjs" "$SRC_DIR" /tmp "noec-$(date +%s)-$$" \
  2>"$NO_EC_DIR/stderr.log"
driver_status=$?
if [[ "$driver_status" != "0" ]]; then
  echo "FAIL[no-ec-on-PATH]: driver exited $driver_status (host crash?)" >&2
  tail -5 "$NO_EC_DIR/stderr.log" >&2
  rm -rf "$NO_EC_DIR"
  exit 1
fi
echo "PASS[no-ec-on-PATH]"
rm -rf "$NO_EC_DIR"

# Scenario 5: install.sh on a fresh agent dir with no extensions/ subdirectory.
INSTALL_DIR=$(mktemp -d)
AGENT_DIR="$INSTALL_DIR/agent"
mkdir -p "$AGENT_DIR" "$INSTALL_DIR/bin"
cat > "$INSTALL_DIR/bin/omp" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "$INSTALL_DIR/bin/omp"
if ! PATH="$INSTALL_DIR/bin:$PATH" PI_CODING_AGENT_DIR="$AGENT_DIR" \
    "$SRC_DIR/install.sh" >/dev/null 2>&1; then
  echo "FAIL[install-fresh-agent-dir]: install.sh aborted on fresh agent dir" >&2
  rm -rf "$INSTALL_DIR"
  exit 1
fi
echo "PASS[install-fresh-agent-dir]"
rm -rf "$INSTALL_DIR"

echo "ALL PASS"
