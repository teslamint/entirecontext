#!/usr/bin/env bash
# Probe: does an environment variable set on `claude -p` / `codex exec` reach
# the hooks those CLIs run? Makes one small model call per CLI.
# Run: bash docs/specs/evidence/2026-11-30-env-inheritance-probe.sh
set -u
work=$(mktemp -d)
repo="$work/repo"
mkdir -p "$repo/.claude" && cd "$repo" && git init -q
cat > .claude/settings.json <<EOF
{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"env | grep '^EC_PROBE' >> $work/claude-env; true"}]}],
"UserPromptSubmit":[{"hooks":[{"type":"command","command":"env | grep '^EC_PROBE' >> $work/claude-env; true"}]}]}}
EOF
echo "claude $(claude --version 2>/dev/null | head -1); codex $(codex --version 2>/dev/null | head -1)"
EC_PROBE_MARK=1 timeout 120 claude -p "Reply with the word ok." --model haiku --output-format json >/dev/null 2>&1
echo "claude exit=$? hook lines with marker: $(grep -c '^EC_PROBE_MARK=1$' "$work/claude-env" 2>/dev/null || echo 0)"
echo "Reply with the word ok." | EC_PROBE_MARK=1 timeout 180 codex exec --skip-git-repo-check \
  -c "notify=[\"sh\",\"-c\",\"env | grep ^EC_PROBE >> $work/codex-env\"]" - >/dev/null 2>&1
echo "codex exit=$? notify lines with marker: $(grep -c '^EC_PROBE_MARK=1$' "$work/codex-env" 2>/dev/null || echo 0)"
rm -rf "$work"
