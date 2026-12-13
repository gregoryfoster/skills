#!/usr/bin/env bash
# env-value.sh — print one value from a .env file, read as data (#334).
#
# The GH_TOKEN hook's line (gh-env.sh) runs this inside every Bash call, so the
# value is computed in the call's shell and never sits on a command line (#748).
# An agent runs it per call for anything else, a cross-repo GH_TOKEN_<REPO>
# included, rather than sourcing the file: sourcing executes it.
#
# The grammar is the one managing-skills' two parsers use (doctor.sh's
# env_value, the refresh hook's _env_value; tests/structural/test_env_value.py
# holds this to doctor's): blank lines and # comments skipped, a leading
# `export ` dropped, the key trimmed, one layer of matching quotes dropped,
# the last assignment winning. Nothing is expanded. A line's trailing CR is
# dropped first, so a CRLF .env gives the token itself, not one that gh sends
# with a CR and GitHub refuses (401): here from CR 4068, in theirs and in
# shipping-work's load_env recipe from #756.
set -euo pipefail

usage() {
  cat <<'USAGE'
env-value.sh — print one value from a .env file, parsed as data, never sourced

Usage:
  bash env-value.sh <KEY> [FILE]

  KEY    A variable name ([A-Za-z_][A-Za-z0-9_]*), matched exactly.
  FILE   The .env file. Default: ./.env, or from a linked worktree (which has
         none) the primary checkout's .env.

Prints the value with no trailing newline. Prints nothing on stderr unless
the usage is wrong.

Exit codes:
  0  printed
  1  the key is absent, or its value is empty
  2  the file is missing or unreadable, or bad usage

Example (a cross-repo token for one call):
  GH_TOKEN="$(bash skills/using-github-cli/scripts/env-value.sh GH_TOKEN_NOTIFIER)" \
    gh issue list --repo CannObserv/notifier
USAGE
}

case ${1:-} in
  -h | --help)
    usage
    exit 0
    ;;
esac
if [ $# -lt 1 ] || [ $# -gt 2 ] || ! [[ $1 =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
  echo "env-value.sh: usage: env-value.sh <KEY> [FILE] (--help for more)" >&2
  exit 2
fi
want=$1

if [ $# -eq 2 ]; then
  file=$2
else
  file=.env
  if ! [ -r "$file" ]; then
    # A linked worktree has no .env (it is git-ignored): the primary's, as
    # pre-ship.sh's ENV_FILE recipe finds it.
    common=$(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE \
      git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || common=""
    # Only a <primary>/.git names a checkout; a submodule's does not (CR 4070).
    case $common in */.git) file="${common%/.git}/.env" ;; esac
  fi
fi
if ! { [ -f "$file" ] && [ -r "$file" ]; }; then
  exit 2
fi

found=""
while IFS= read -r line || [ -n "$line" ]; do
  line=${line%$'\r'}
  line=${line#"${line%%[![:space:]]*}"}
  case $line in '' | \#*) continue ;; esac
  line=${line#export }
  case $line in *=*) ;; *) continue ;; esac
  key=${line%%=*} val=${line#*=}
  key=${key%"${key##*[![:space:]]}"}
  [ "$key" = "$want" ] || continue
  case $val in
    \"*\") val=${val#\"} val=${val%\"} ;;
    \'*\') val=${val#\'} val=${val%\'} ;;
  esac
  found=$val
done <"$file" 2>/dev/null || exit 2

[ -n "$found" ] || exit 1
printf '%s' "$found"
