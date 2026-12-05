/* EntireContext plugin for omp (Oh My Pi).
 *
 * Bridges omp lifecycle events to EntireContext capture hooks by invoking
 *   ec hook handle --type <HookType>
 * with a JSON payload on stdin — the same protocol Claude Code uses.
 *
 * Event mapping (right column = key read by src/entirecontext/hooks/*):
 *   session_start      -> SessionStart      session_id, cwd, source
 *   before_agent_start -> Stop + UserPromptSubmit
 *                        A new prompt first completes the turn still open
 *                        (Stop), then submits itself (UserPromptSubmit).
 *                        A duplicate re-fire or a revive sends nothing.
 *   tool_result        -> PostToolUse       session_id, cwd, tool_name,
 *                                           tool_input, is_error
 *   turn_end           -> (nothing)         only releases the duplicate guard
 *   session_shutdown   -> SessionEnd        session_id, cwd; completes the
 *                                           last turn on EC's side.
 *
 * `tool_result` (not `tool_call`) maps to PostToolUse: `tool_call` is
 * pre-execution and carries no result; `tool_result` is the documented
 * post-execution event with `toolName`/`input`/`details`/`isError`. `details`
 * carries the paths omp ACTUALLY touched (an edit's effective destination, a
 * write's resolved target), which beats `input`'s tentative arguments.
 *
 * Turn completion is per PROMPT, not per model call. A turn opens with its
 * UserPromptSubmit and stays 'in_progress' until the NEXT prompt's Stop, or
 * SessionEnd when the session ends quietly. Completing on `turn_end` broke
 * asynchronous wakes: a model call that pauses for background work ends the
 * omp turn, and every tool result after the pause missed its turn. Counting
 * agent runs instead is unreliable, because omp sends `agent_end`
 * fire-and-forget and gives it no run identity, so a late `agent_end` looks
 * the same as a follow-up. Opening a turn here and closing it at the next
 * prompt needs neither signal; see docs/deviations/
 * 2026-12-04-sessionend-real-edits-turn-completion.md.
 *
 * Per-session ordering: EC's turn state machine requires PostToolUse to land
 * on the open turn before the Stop that completes it (turn_capture.py
 * on_tool_use only updates an 'in_progress' turn; on_stop flips it to
 * 'completed'). Every hook call for a session is therefore chained through
 * one FIFO queue instead of fired independently, so the Stop issued for a
 * new prompt finishes before that prompt's UserPromptSubmit starts.
 *
 * Context EC surfaces on stdout is fed back into the session as a `custom`
 * message: SessionStart prints plain text; UserPromptSubmit prints a
 * `{"hookSpecificOutput":{"additionalContext": "..."}}` envelope
 * (handler.py:373-381) that must be parsed, not used as raw content.
 *
 * Types are declared locally on purpose: the plugin must typecheck without the
 * host package (@oh-my-pi/pi-coding-agent) installed.
 */

import type { ChildProcess } from "node:child_process";
import { spawn } from "node:child_process";
import { homedir } from "node:os";
import { isAbsolute, resolve } from "node:path";
import { cwd as processCwd } from "node:process";

const EC_COMMAND = "ec";
/** EC's own hook budget. A slower hook is abandoned rather than stalling a turn. */
const HOOK_TIMEOUT_MS = 3000;
const CUSTOM_TYPE = "com.entirecontext.context";

interface SessionManager {
  getSessionId?(): unknown;
}

interface ExtensionContextLike {
  cwd?: string;
  sessionManager?: SessionManager;
}

interface CustomMessage {
  customType: string;
  content: string;
  display: boolean;
  attribution: "agent" | "user";
}

interface ExtensionHost {
  getSessionName?(): unknown;
  setLabel?(label: string): void;
  sendMessage?(message: CustomMessage, options?: { deliverAs?: string }): unknown;
  on(
    event: string,
    handler: (
      event: unknown,
      ctx: ExtensionContextLike,
    ) => unknown | Promise<unknown>,
  ): void;
  logger?: { warn?(message: string): void };
}

function warn(pi: ExtensionHost, message: string): void {
  if (pi.logger?.warn) {
    pi.logger.warn(`[entirecontext] ${message}`);
    return;
  }
  console.warn(`[entirecontext] ${message}`);
}

function sessionIdOf(pi: ExtensionHost, ctx: ExtensionContextLike): string {
  const fromCtx = ctx.sessionManager?.getSessionId?.();
  if (typeof fromCtx === "string" && fromCtx) return fromCtx;
  const fromPi = pi.getSessionName?.();
  if (typeof fromPi === "string" && fromPi) return fromPi;
  return "";
}

/** The session's own working directory, falling back to the process cwd. */
function cwdOf(ctx: ExtensionContextLike): string {
  return typeof ctx.cwd === "string" && ctx.cwd ? ctx.cwd : processCwd();
}

/** Type guard: narrow an unknown event payload field to a plain record. */
function asRecord(value: unknown): Record<string, unknown> {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return {};
}

/** Reads the first present key across camelCase/snake_case event field variants. */
function pick(event: unknown, ...keys: string[]): unknown {
  const obj = asRecord(event);
  for (const key of keys) {
    if (key in obj) return obj[key];
  }
  return undefined;
}

/** Expand a leading `~` and resolve a relative path against the session cwd. */
function expandTarget(target: string, cwd: string): string {
  const expanded =
    target === "~"
      ? homedir()
      : target.startsWith("~/")
        ? `${homedir()}${target.slice(1)}`
        : target;
  return isAbsolute(expanded) ? expanded : resolve(cwd, expanded);
}

/**
 * The PostToolUse `tool_input` for one result. For `edit` and `write`,
 * `details` knows what omp actually wrote, unlike the tentative `input`;
 * everything else forwards `input` untouched.
 */
function toolInputOf(toolName: string, event: unknown, cwd: string): Record<string, unknown> {
  const input = asRecord(pick(event, "input", "tool_input"));
  const details = asRecord(pick(event, "details"));
  const lowered = toolName.toLowerCase();

  if (lowered === "edit") {
    const {
      path: _pendingPath,
      file_path: _pendingFilePath,
      edits: _pendingEdits,
      ...rest
    } = input;
    const path = pick(details, "path");
    if (typeof path === "string" && path) return { ...rest, path };
    const perFileResults = pick(details, "perFileResults");
    if (Array.isArray(perFileResults) && perFileResults.length > 0) {
      const edits: Array<{ file_path: string }> = [];
      for (const result of perFileResults) {
        // omp's multi-file edit can succeed overall while one section failed;
        // that section's file was not changed.
        if (pick(result, "isError") === true) continue;
        const filePath = pick(result, "path");
        if (typeof filePath === "string" && filePath) edits.push({ file_path: filePath });
      }
      return { ...rest, edits };
    }
    // No details (omp reports no file outcome): keep omp's normalised input,
    // whose `path` comes from the edit's own `[path#TAG]` header.
    return input;
  }

  if (lowered === "write") {
    const { path: _unnormalised, ...rest } = input;
    const resolvedPath = pick(details, "resolvedPath");
    const raw =
      typeof resolvedPath === "string" && resolvedPath
        ? resolvedPath
        : typeof input.path === "string"
          ? input.path
          : "";
    // URLs are not files. Test the raw value: path.resolve collapses `//`, so
    // `local://x` would no longer contain `://` after resolution.
    if (!raw || raw.includes("://")) return rest;
    return { ...rest, path: raw === resolvedPath ? raw : expandTarget(raw, cwd) };
  }

  return input;
}

/**
 * Run one EC hook. Resolves with the hook's raw stdout (possibly empty).
 * Never rejects: a missing `ec`, a crash, or a timeout resolves "".
 */
function runEcHook(
  pi: ExtensionHost,
  type: string,
  data: Record<string, unknown>,
): Promise<string> {
  const { promise, resolve } = Promise.withResolvers<string>();
  let settled = false;
  const finish = (out: string) => {
    if (settled) return;
    settled = true;
    resolve(out);
  };

  const workDir = typeof data.cwd === "string" && data.cwd ? data.cwd : processCwd();

  let child: ChildProcess;
  try {
    child = spawn(EC_COMMAND, ["hook", "handle", "--type", type], {
      cwd: workDir,
      stdio: ["pipe", "pipe", "pipe"],
    });
  } catch (err) {
    warn(pi, `spawn ${type} failed: ${(err as Error).message}`);
    finish("");
    return promise;
  }

  const timer = setTimeout(() => {
    child.kill("SIGKILL");
    finish("");
  }, HOOK_TIMEOUT_MS);
  timer.unref?.();

  let stdout = "";
  // A killed/exited child can emit EPIPE (or other) errors on stdin
  // asynchronously, after the try/catch around `stdin.end()` below has
  // already returned; without a listener that crashes the omp host.
  child.stdin?.on("error", (err: Error) => {
    warn(pi, `writing ${type} payload failed: ${err.message}`);
    clearTimeout(timer);
    finish("");
  });
  child.stdout?.setEncoding("utf8");
  child.stdout?.on("data", (chunk: string) => {
    stdout += chunk;
  });
  // EC writes diagnostics to stderr; keep them out of the TUI.
  child.stderr?.resume();

  child.on("error", (err: Error) => {
    clearTimeout(timer);
    warn(pi, `hook ${type} failed: ${err.message}`);
    finish("");
  });
  child.on("close", () => {
    clearTimeout(timer);
    finish(stdout.trim());
  });

  try {
    child.stdin?.end(JSON.stringify({ hook: type, ...data }));
  } catch (err) {
    warn(pi, `writing ${type} payload failed: ${(err as Error).message}`);
    child.kill("SIGKILL");
    clearTimeout(timer);
    finish("");
  }

  return promise;
}

/** Per-session FIFO so PostToolUse always reaches `ec` before the Stop that completes the turn. */
const sessionQueues = new Map<string, Promise<string>>();

/**
 * Sessions with a turn EC considers 'in_progress': one entered by a prompt
 * whose Stop has not been sent yet. Cleared when SessionEnd drains it.
 */
const openTurns = new Set<string>();

/** Chain one hook call onto its session's queue and return its surfaced stdout. */
function queueHook(
  pi: ExtensionHost,
  sessionId: string,
  type: string,
  data: Record<string, unknown>,
): Promise<string> {
  const prior = sessionQueues.get(sessionId) ?? Promise.resolve("");
  const next = prior.then(() => runEcHook(pi, type, data));
  sessionQueues.set(sessionId, next);
  return next;
}

/** Chain a hook call without making the caller wait on its result. */
function emitQueuedHook(
  pi: ExtensionHost,
  sessionId: string,
  type: string,
  data: Record<string, unknown>,
): void {
  void queueHook(pi, sessionId, type, data);
}

/**
 * UserPromptSubmit prints a hookSpecificOutput envelope
 * (`{"hookSpecificOutput":{"additionalContext": "..."}}`); other hooks print
 * plain text. Returns "" when there is nothing to surface.
 */
function extractAdditionalContext(type: string, raw: string): string {
  if (!raw) return "";
  if (type !== "UserPromptSubmit") return raw;
  try {
    const parsed = JSON.parse(raw) as {
      hookSpecificOutput?: { additionalContext?: unknown };
    };
    const additionalContext = parsed.hookSpecificOutput?.additionalContext;
    return typeof additionalContext === "string" ? additionalContext : "";
  } catch {
    return "";
  }
}

export default function entirecontext(pi: ExtensionHost): void {
  pi.setLabel?.("EntireContext");

  // Guards the `before_agent_start` re-fire case (extensions.md: a source-base
  // retry or resumed delivery can replay the same submission with no rollback
  // of prior side effects) so a retried prompt doesn't create a duplicate turn.
  const lastPromptBySession = new Map<string, string>();

  pi.on("session_start", async (_event, ctx) => {
    const sessionId = sessionIdOf(pi, ctx);
    const surfaced = await queueHook(pi, sessionId, "SessionStart", {
      session_id: sessionId,
      cwd: cwdOf(ctx),
      source: "startup",
      timestamp: new Date().toISOString(),
    });
    if (!surfaced) return;
    try {
      // Session start has no prompt to attach to; land it on the next turn.
      pi.sendMessage?.(
        { customType: CUSTOM_TYPE, content: surfaced, display: true, attribution: "agent" },
        { deliverAs: "nextTurn" },
      );
    } catch (err) {
      warn(pi, `injecting session context failed: ${(err as Error).message}`);
    }
  });

  pi.on("before_agent_start", async (event, ctx) => {
    // omp asks extensions to stay quiet for a revived subagent: there is no
    // new prompt, and submitting an empty one would strand an empty turn.
    if (pick(event, "reason") === "revive") return;

    const sessionId = sessionIdOf(pi, ctx);
    const promptValue = pick(event, "prompt");
    const prompt = typeof promptValue === "string" ? promptValue : "";

    if (lastPromptBySession.get(sessionId) === prompt) return;
    lastPromptBySession.set(sessionId, prompt);

    const cwd = cwdOf(ctx);
    // Complete the previous prompt's turn before this one opens. Queue both
    // hooks back to back: the per-session FIFO runs Stop after every pending
    // PostToolUse and before UserPromptSubmit, and no PostToolUse can slip in
    // between them while Stop runs.
    if (openTurns.has(sessionId)) {
      emitQueuedHook(pi, sessionId, "Stop", {
        session_id: sessionId,
        cwd,
        timestamp: new Date().toISOString(),
      });
    }
    openTurns.add(sessionId);

    const raw = await queueHook(pi, sessionId, "UserPromptSubmit", {
      session_id: sessionId,
      cwd,
      prompt,
      timestamp: new Date().toISOString(),
    });
    const surfaced = extractAdditionalContext("UserPromptSubmit", raw);
    if (!surfaced) return;
    return {
      message: { customType: CUSTOM_TYPE, content: surfaced, display: true, attribution: "agent" },
    };
  });

  pi.on("tool_result", (event, ctx) => {
    const sessionId = sessionIdOf(pi, ctx);
    const toolNameValue = pick(event, "toolName", "tool_name");
    const toolName = typeof toolNameValue === "string" ? toolNameValue : "";
    const cwd = cwdOf(ctx);
    emitQueuedHook(pi, sessionId, "PostToolUse", {
      session_id: sessionId,
      cwd,
      tool_name: toolName,
      tool_input: toolInputOf(toolName, event, cwd),
      // EC records files only for a successful write family call; a failed
      // edit changed nothing, however convincingly its input names a path.
      is_error: pick(event, "isError", "is_error") === true,
      timestamp: new Date().toISOString(),
    });
  });

  pi.on("turn_end", (_event, ctx) => {
    const sessionId = sessionIdOf(pi, ctx);
    // The retry window closes once the turn has run: a byte-identical prompt
    // sent after this point ("continue", "yes") is a genuine new turn.
    //
    // Nothing is sent here. `turn_end` also fires when a model call merely
    // PAUSES for background work, so completing the EC turn here would drop
    // every tool result that arrives after the wake. The turn stays open and
    // the next prompt's Stop completes it.
    lastPromptBySession.delete(sessionId);
  });

  pi.on("session_shutdown", async (_event, ctx) => {
    const sessionId = sessionIdOf(pi, ctx);
    // Awaited (not fire-and-forget): SessionEnd triggers summaries and
    // auto-sync/distill, and is the hook most likely to be cut off by process
    // exit if left unawaited. Draining the queue first also ensures any
    // trailing PostToolUse from this turn is sent before SessionEnd, and lets
    // EC complete the still-open turn on its own side.
    await queueHook(pi, sessionId, "SessionEnd", {
      session_id: sessionId,
      cwd: cwdOf(ctx),
      timestamp: new Date().toISOString(),
    });
    sessionQueues.delete(sessionId);
    lastPromptBySession.delete(sessionId);
    openTurns.delete(sessionId);
  });
}
