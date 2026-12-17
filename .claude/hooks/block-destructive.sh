#!/usr/bin/env bash
# block-destructive.sh: PreToolUse hook on Bash. Always on (committed in .claude/settings.json).
#
# Reads the Bash command from tool_input.command. If it matches the deny list,
# prints the reason on stderr and exits 2: Claude Code blocks the tool call and
# shows the reason to Claude. Anything else exits 0 and goes through the normal
# permission flow. This hook never approves a command, it only blocks.

set -uo pipefail
. "$(dirname "$0")/_lib.sh"
require_jq
read_input

CMD="$(json_get tool_input.command)"
[ -z "$CMD" ] && exit 0

block() {
  echo "Blocked by .claude/hooks/block-destructive.sh: $1" >&2
  echo "If you really need this, run it yourself in a terminal." >&2
  exit 2
}

# Collapse whitespace so "rm   -rf" and "rm -rf" look the same.
C="$(printf '%s' "$CMD" | tr '\n\t' '  ' | tr -s ' ')"

# rm with recursive + force flags on /, ~, $HOME, ., .., or *
RM_RF='(^|[;&|( ])(sudo )?rm( -[a-zA-Z]+)* -([a-zA-Z]*r[a-zA-Z]*f|[a-zA-Z]*f[a-zA-Z]*r)[a-zA-Z]*( -[a-zA-Z]+)*'
if printf '%s' "$C" | grep -qE "$RM_RF"' +(/|/\*|~|~/|~/\*|\$HOME|\$HOME/|"\$HOME"|\.|\./|\.\.|\.\./|\*)( |;|&|\||$)'; then
  block "rm -rf on the filesystem root, your home folder, or the whole current folder"
fi
if printf '%s' "$C" | grep -qE '(^|[;&|( ])rm( -[a-zA-Z]+)* -r( -[a-zA-Z]+)* -f +(/|~|\.)( |$)'; then
  block "rm -r -f on the filesystem root, your home folder, or the current folder"
fi

# sudo rm of anything
if printf '%s' "$C" | grep -qE '(^|[;&|( ])sudo rm( |$)'; then
  block "sudo rm"
fi

# git push --force / -f / --force-with-lease to main or master, or with no branch named
if printf '%s' "$C" | grep -qE '(^|[;&|( ])git( -C [^ ]+)? push( [^;&|]*)? (--force|--force-with-lease|-f)( |=|$)'; then
  PUSH="$(printf '%s' "$C" | grep -oE 'git( -C [^ ]+)? push[^;&|]*' | head -n 1)"
  if printf '%s' "$PUSH" | grep -qE '(^| |:|\+)(main|master)( |$)'; then
    block "force push to main or master"
  fi
  # strip flags; "git push --force" or "git push -f origin" names no branch
  ARGS="$(printf '%s' "$PUSH" | tr ' ' '\n' | grep -vE '^(git|push|-.*|-C)$' | grep -v '^$' | wc -l | tr -d ' ')"
  if [ "${ARGS:-0}" -le 1 ]; then
    block "force push without naming a branch (it may hit main). Name a feature branch."
  fi
fi

# force refspec (+main) or remote branch delete (:main / --delete main)
if printf '%s' "$C" | grep -qE 'git( -C [^ ]+)? push [^;&|]*( \+| :|\+[^ ]*:)(main|master)( |$)'; then
  block "force push or delete of main or master via refspec"
fi
if printf '%s' "$C" | grep -qE 'git( -C [^ ]+)? push [^;&|]*(--delete|-d) [^;&|]*(main|master)( |$)'; then
  block "deleting the remote main or master branch"
fi

# git reset --hard to a remote branch
if printf '%s' "$C" | grep -qE 'git( -C [^ ]+)? reset --hard (origin|upstream)'; then
  block "git reset --hard to a remote branch"
fi

# Terraform destroy
if printf '%s' "$C" | grep -qE '(^|[;&|( ])terraform( -chdir=[^ ]+)? (destroy|apply( [^;&|]*)? -destroy)'; then
  block "terraform destroy. Destroying infrastructure is a human decision."
fi

# Destructive SQL anywhere in the command (psql -c, mysql -e, sqlite3, here-docs)
if printf '%s' "$C" | grep -qiE 'drop (database|schema|table)( |$)'; then
  block "DROP DATABASE / DROP SCHEMA / DROP TABLE"
fi
if printf '%s' "$C" | grep -qiE 'truncate( table)? [a-z_"`]'; then
  if printf '%s' "$C" | grep -qiE '(psql|mysql|sqlite3|sqlcmd|snowsql|bq |duckdb|-c |-e |<<)'; then
    block "TRUNCATE TABLE"
  fi
fi

# Disk-level destruction
if printf '%s' "$C" | grep -qE '(^|[;&|( ])(sudo )?mkfs'; then
  block "mkfs"
fi
if printf '%s' "$C" | grep -qE '(^|[;&|( ])(sudo )?dd .*of=/dev/'; then
  block "dd writing to a device"
fi
if printf '%s' "$C" | grep -qE 'chmod -R 777 (/|~)( |$)'; then
  block "chmod -R 777 on / or ~"
fi

exit 0
