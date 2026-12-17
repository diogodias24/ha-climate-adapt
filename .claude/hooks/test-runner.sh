#!/usr/bin/env bash
# test-runner.sh: Stop hook. Advisory, never blocks.
# Runs the suite while a work session is open (plans/.active-session, written by
# /start-session) and a Python file changed since the last run.

set -uo pipefail
. "$(dirname "$0")/_lib.sh"
read_input

[ "$(json_get stop_hook_active)" = "true" ] && exit 0
[ -s plans/.active-session ] || exit 0
[ -x .venv/bin/pytest ] || exit 0

MARK=plans/.last-test-run
if [ -f "$MARK" ] && [ -z "$(find custom_components tests -name '*.py' -newer "$MARK" | head -n 1)" ]; then
  exit 0
fi
touch "$MARK"

if OUT="$(.venv/bin/pytest tests/ -q 2>&1)"; then
  notify_user "[test-runner] $(printf '%s' "$OUT" | tail -n 1)"
else
  notify_user "[test-runner] FAILED
$(printf '%s' "$OUT" | tail -n 15)"
fi
exit 0
