#!/usr/bin/env bash
# check-python.sh: PostToolUse hook on Edit|Write. Advisory, never blocks.
# Runs ruff on the edited file, and mypy on the integration when it changed.
# No --fix: ruff would delete an import added one edit before its first use.

set -uo pipefail
. "$(dirname "$0")/_lib.sh"
read_input

FILE="$(json_get tool_input.file_path)"
REL="${FILE#"$PWD"/}"
case "$REL" in
  custom_components/*.py|tests/*.py) ;;
  *) exit 0 ;;
esac
[ -f "$REL" ] || exit 0

if [ ! -x .venv/bin/ruff ]; then
  post_context "[check-python] skipped: no .venv. See Commands in CLAUDE.md."
  exit 0
fi

OUT="$(.venv/bin/ruff check --output-format concise "$REL" 2>&1)" && OUT=""
case "$REL" in
  custom_components/*)
    TYPES="$(.venv/bin/mypy custom_components/ 2>&1)" || OUT="$OUT"$'\n'"$TYPES"
    ;;
esac

[ -n "$OUT" ] && post_context "[check-python] after editing $REL:
$(printf '%s' "$OUT" | head -n 40)"
exit 0
