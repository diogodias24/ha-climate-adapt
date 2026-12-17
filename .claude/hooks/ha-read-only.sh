#!/usr/bin/env bash
# ha-read-only.sh: PreToolUse hook on the Home Assistant MCP tools.
# Known reads go through the normal permission flow. Everything else asks the
# user first, so a new or unknown tool is treated as a change.

set -uo pipefail
. "$(dirname "$0")/_lib.sh"
read_input

TOOL="$(json_get tool_name)"
READS='^(get_.*|list_.*|search.*|find_.*|xray_.*|GetLiveContext|GetDateTime|render_template|describe|health|overview|timeline|why|why_not|explain_ghost|diagnose_automation|automation_runs|automation_reach|database_usage|system_issues|statistics_problems|setup_info|manifest|release_notes|migration_check|check_template|host_info|whoami)$'

if printf '%s' "${TOOL##*__}" | grep -qE "$READS"; then exit 0; fi

REASON="Live Home Assistant is read-only by default and ${TOOL##*__} is not a known read. Allow it?"
jq -n --arg r "$REASON" \
  '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "ask", permissionDecisionReason: $r}}' \
  || { echo "ha-read-only.sh could not run jq" >&2; exit 2; }
