#!/usr/bin/env bash
# _lib.sh: shared helpers for the hooks. Sourced, never run directly. Needs jq.

cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

HOOK_INPUT=""
read_input() {
  if [ ! -t 0 ]; then HOOK_INPUT="$(cat)"; fi
}

# require_jq   for hooks that block: without jq they cannot read the command, so stop it
require_jq() {
  command -v jq >/dev/null && return 0
  echo "Blocked by .claude/hooks/${0##*/}: jq is not installed, so the command cannot be checked." >&2
  echo "Install jq from your own terminal (for example: brew install jq)." >&2
  exit 2
}

# json_get <dotted.path>   e.g. json_get tool_input.command
json_get() {
  printf '%s' "$HOOK_INPUT" | jq -r --arg p "$1" 'getpath($p | split(".")) // empty | tostring' 2>/dev/null
}

# post_context <text>   tell Claude something after a tool ran
post_context() {
  jq -n --arg t "$1" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $t}}'
}

# notify_user <text>   show a message without blocking
notify_user() {
  jq -n --arg t "$1" '{systemMessage: $t}'
}
