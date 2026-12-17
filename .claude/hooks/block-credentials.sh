#!/usr/bin/env bash
# block-credentials.sh: PreToolUse hook on Bash. Always on (committed in .claude/settings.json).
#
# When the command is a `git commit`, scans what would be committed (the staged
# diff, plus tracked changes when -a/--all is used) for credentials. A hit prints
# the reason on stderr and exits 2: Claude Code blocks the commit and shows the
# reason to Claude. Secrets are never printed in full (first 4 characters only).
#
# Blocks:
#   - credential-shaped files (.env, *.pem, id_rsa, credentials.json ...)
#   - added lines with AWS/GitHub/Slack/Google/Anthropic/OpenAI keys or private key blocks
#   - key = "literal" for password/secret/token/api_key (any file)
#   - key: literal / KEY=literal, unquoted, in config files only (yaml, env, toml, ini,
#     Dockerfile, compose ...). Code files are skipped: `password = new_password` is not a secret.
#   - URLs with a user name and password in them
#
# Placeholders are judged on the secret VALUE only, never the whole line:
# `changeme`, `example`, `xxxx`, `<token>`, `${VAR}` / `$(cmd)` at the start of the value.
# Escape hatch for a known false positive: `allow-secret` in a comment on that line.
#
# Limit: this only runs when Claude commits through its Bash tool. Commits from your own
# terminal or IDE are not covered; use a git pre-commit hook for that.

set -uo pipefail
. "$(dirname "$0")/_lib.sh"
read_input

CMD="$(json_get tool_input.command)"
[ -z "$CMD" ] && exit 0
C="$(printf '%s' "$CMD" | tr '\n\t' '  ' | tr -s ' ')"

# Only `git commit` (also `git -C dir commit`).
printf '%s' "$C" | grep -qE '(^|[;&|( ])git( [^;&|]*)? commit( |$)' || exit 0
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

# `git commit -a` / `--all` also commits unstaged changes to tracked files.
ALL=0
printf '%s' "$C" | grep -qE ' (-[a-zA-Z]*a[a-zA-Z]*|--all)( |$)' && ALL=1

# quotePath=false: names with spaces or non-ASCII characters stay readable for the regexes.
G=(git -c core.quotePath=false)
FILES="$("${G[@]}" diff --cached --name-only --diff-filter=ACMR 2>/dev/null)"
DIFF="$("${G[@]}" diff --cached -U0 --no-color --diff-filter=ACMR 2>/dev/null)"
if [ "$ALL" = 1 ]; then
  FILES="$FILES"$'\n'"$("${G[@]}" diff --name-only --diff-filter=ACMR 2>/dev/null)"
  DIFF="$DIFF"$'\n'"$("${G[@]}" diff -U0 --no-color --diff-filter=ACMR 2>/dev/null)"
fi

FOUND=""
add() { FOUND="${FOUND}  - $1"$'\n'; }
mask() { printf '%s' "${1:0:4}****"; }
TAB=$'\t'

# 1. Credential-shaped file names (templates like .env.example are fine).
BAD_NAMES="$(printf '%s\n' "$FILES" | grep -E '(^|/)(\.env(\.[^/]+)?|id_rsa|id_ed25519|id_ecdsa|[^/]+\.(pem|p12|pfx|key)|credentials\.json|\.netrc)$' \
  | grep -vE '\.(example|sample|template|dist)$' || true)"
while IFS= read -r f; do
  [ -n "$f" ] && add "$f: credential file, do not commit it"
done <<< "$BAD_NAMES"

# 2. Credential-shaped content on added lines, as "file<TAB>line".
ADDED="$(printf '%s\n' "$DIFF" | awk '/^\+\+\+ /{f=substr($0,7);next} /^\+/{print f "\t" substr($0,2)}')"

# Secret VALUES that are clearly not real. `example` is a substring on purpose: AWS's
# documented key ends in EXAMPLE. `${`/`$(` only count at the start of the value.
PLACEHOLDER='example|placeholder|changeme|xxxx|\*\*\*\*|^<[a-z_ -]+>$|^\$[{(]|^your[_-]'

# scan <label> <regex> <sed that turns a match into the secret value, or ""> [file-name regex]
# Every match on a line is checked, so a placeholder cannot hide a real secret next to it.
scan() {
  local label="$1" re="$2" valsed="$3" ffilter="${4:-}" src="$ADDED" hits file line tok val
  if [ -n "$ffilter" ]; then
    src="$(printf '%s\n' "$ADDED" | grep -E -- "^[^$TAB]*($ffilter)$TAB" || true)"
  fi
  [ -z "$src" ] && return 0
  hits="$(printf '%s\n' "$src" | grep -iE -- "$re" || true)"
  [ -z "$hits" ] && return 0
  while IFS=$'\t' read -r file line; do
    [ -z "$file" ] && continue
    printf '%s' "$line" | grep -q 'allow-secret' && continue
    while IFS= read -r tok; do
      [ -z "$tok" ] && continue
      val="$tok"
      [ -n "$valsed" ] && val="$(printf '%s' "$tok" | sed -E "$valsed")"
      printf '%s' "$val" | grep -qiE "$PLACEHOLDER" && continue
      add "$file: $label ($(mask "$val"))"
    done < <(printf '%s' "$line" | grep -ioE -- "$re")
  done <<< "$hits"
}

if [ -n "$ADDED" ]; then
  KEY='(passw(or)?d|secret|api[_-]?key|access[_-]?key|auth[_-]?token|token)'
  Q="[\"']"
  CONFIG_FILES='\.(ya?ml|toml|ini|cfg|conf|properties|tfvars|env)|\.env[^/]*|Dockerfile[^/]*|docker-compose[^/]*'

  scan 'AWS access key id'      '(AKIA|ASIA)[0-9A-Z]{16}' ''
  scan 'private key block'      '-----BEGIN ([A-Z]+ )?PRIVATE KEY' ''
  scan 'GitHub token'           'gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,}' ''
  scan 'Slack token'            'xox[abprs]-[A-Za-z0-9-]{10,}' ''
  scan 'Anthropic/OpenAI key'   'sk-(ant-)?[A-Za-z0-9_-]{32,}' ''
  scan 'Google API key'         'AIza[0-9A-Za-z_-]{35}' ''
  scan 'hardcoded credential'   "${KEY}${Q}?[[:space:]]*[:=][[:space:]]*${Q}[^\"' ]{8,}${Q}" \
       "s/.*[\"']([^\"' ]+)[\"']\$/\\1/"
  scan 'unquoted credential'    "${KEY}[[:space:]]*[:=][[:space:]]*[A-Za-z0-9/+=_!@#%^&*-]{8,}([[:space:],;]|\$)" \
       's/^.*[:=][[:space:]]*//; s/[[:space:],;]$//' "$CONFIG_FILES"
  scan 'credentials in URL'     '[a-z][a-z0-9+.-]*://[^/[:space:]:@]+:[^/[:space:]@]{4,}@' \
       's#^[^:]*://[^:]*:([^@]*)@$#\1#'
fi

if [ -n "$FOUND" ]; then
  {
    echo "Blocked by .claude/hooks/block-credentials.sh: this commit would include credentials."
    printf '%s' "$FOUND"
    echo "Remove them (use env vars or a secret manager) and unstage the file."
    echo "Known false positive? Add 'allow-secret' in a comment on that line."
  } >&2
  exit 2
fi
exit 0
