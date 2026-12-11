#!/usr/bin/env bash
# gh-env.sh — SessionStart: GH_TOKEN for the session's Bash calls, never its value.
#
# Claude Code inlines the text of $CLAUDE_ENV_FILE into every Bash call's
# `bash -c` command line, and any local user can read a command line:
# /proc/<pid>/cmdline is 0444, and `ps` shows it (#748). So this hook writes a
# line that READS the token inside each call, from the primary checkout's .env,
# parsed as data by env-value.sh:
#
#   export GH_TOKEN="$(bash <reader> GH_TOKEN <.env> 2>/dev/null)"; [ -n "$GH_TOKEN" ] || unset GH_TOKEN
#
# The command line then holds two paths. The value lives only in the call's
# environment (/proc/<pid>/environ is 0400), a rotated token reaches the next
# call, and a read that fails leaves GH_TOKEN unset, quietly, with the call
# still running. Both paths are the primary checkout's and %q-quoted, so a
# session started in a linked worktree keeps the token after it is removed.
#
# The file outlives resume and compaction, and other SessionStart hooks write
# it in parallel (cloudsdk-config-env.sh). So the line is appended only when
# the file does not already hold it, never by rewriting the file. A moved
# checkout adds a second line; the dead one unsets, the later one sets.
#
# The one rewrite (D7, #334): value lines an older hook wrote
# (`export GH_TOKEN=<value>`, the cohort's shape before #748) are removed in
# place: same inode, the other lines in order. It runs only when such a line
# is present, which only a session started under the old hook has, and gives
# up with a warning when the file changes between reading and writing.
# Lines are matched by their prefix in bash, never through `awk -v`, which
# turns %q's backslashes into escapes.
#
# Also: a GH_TOKEN already in this hook's environment is left alone; a .env
# with no GH_TOKEN, an unreadable one, a missing reader and an unset
# CLAUDE_ENV_FILE (anthropics/claude-code#15840) are named, the last with the
# per-call export; gh missing or older than 2.78.0 (cli/cli#11514) is warned
# about. Only GH_TOKEN: cross-repo GH_TOKEN_<REPO> stay per call. It never
# prints the token and always exits 0. Its messages go to stdout, which
# Claude Code adds to the session's context.
#
# Test seams: GH_ENV_GH names the gh to check (default gh).
# GH_ENV_BEFORE_WRITE, when set, is run by bash between D7's read and its
# write, to stand in for a parallel hook.
set -euo pipefail
trap 'exit 0' EXIT

usage() {
  cat <<'USAGE'
gh-env.sh — SessionStart hook: GH_TOKEN for each Bash call, read from .env

Usage (registered by install-hook.sh with the arguments in gh-env.install):
  bash .claude/hooks/gh-env.sh

Appends one line to $CLAUDE_ENV_FILE that reads GH_TOKEN from the primary
checkout's .env inside each Bash call, so the token's value never appears on
a command line. Removes `export GH_TOKEN=<value>` lines an older hook wrote.
Warns when gh is missing or older than 2.78.0. Always exits 0.

Environment:
  CLAUDE_PROJECT_DIR   The project root (default: git's top level, or .).
  CLAUDE_ENV_FILE      The session's env file, set by Claude Code.
  GH_ENV_GH            The gh to check (default: gh).
USAGE
}
case ${1:-} in
  -h | --help)
    usage
    exit 0
    ;;
esac

FLOOR=2.78.0
SKILL_REL=skills/using-github-cli/scripts
# Literal on purpose: the command to type, not its value.
# shellcheck disable=SC2016
MANUAL='export GH_TOKEN="$(bash skills/using-github-cli/scripts/env-value.sh GH_TOKEN)"'
say() { printf 'gh-env: %s\n' "$*"; }
git_clean() { env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git "$@"; }

# --- gh's version -------------------------------------------------------------
# older <a> <b>: a is an older dotted version than b, compared field by field.
older() {
  local IFS=. i x y
  # Splitting on IFS=. is the point.
  # shellcheck disable=SC2206
  local -a a=($1) b=($2)
  for i in 0 1 2; do
    x=${a[i]:-0} y=${b[i]:-0}
    x=${x%%[!0-9]*} y=${y%%[!0-9]*}
    x=$((10#${x:-0})) y=$((10#${y:-0}))
    [ "$x" -eq "$y" ] || { [ "$x" -lt "$y" ]; return; }
  done
  return 1
}
gh_bin=${GH_ENV_GH:-gh}
if ! command -v -- "$gh_bin" >/dev/null 2>&1; then
  say "gh not found on PATH; install gh >= $FLOOR from GitHub's apt repository (skills/using-github-cli)"
else
  have=$("$gh_bin" --version 2>/dev/null | sed -n '1s/^gh version \([0-9][0-9.]*\).*/\1/p') || have=""
  if [ -n "$have" ] && older "$have" "$FLOOR"; then
    say "gh $have is older than $FLOOR (cli/cli#11514): gh issue/pr view can fail; use gh api (skills/using-github-cli)"
  fi
fi

# --- D7: value lines an older hook wrote ----------------------------------------
# A value line starts `export GH_TOKEN=` and is not this hook's `"$(` reference.
if [ -n "${CLAUDE_ENV_FILE:-}" ] && [ -f "$CLAUDE_ENV_FILE" ]; then
  before=$(cat -- "$CLAUDE_ENV_FILE" && printf x) || before=x
  before=${before%x}
  kept="" removed=0 rest=$before
  while [ -n "$rest" ]; do
    case $rest in
      *$'\n'*) ln=${rest%%$'\n'*} rest=${rest#*$'\n'} nl=$'\n' ;;
      *) ln=$rest rest="" nl="" ;;
    esac
    # Literal on purpose: this hook's reference line.
    # shellcheck disable=SC2016
    case $ln in
      'export GH_TOKEN="$('*) ;;
      'export GH_TOKEN='*)
        removed=$((removed + 1))
        continue
        ;;
    esac
    kept+=$ln$nl
  done
  if [ "$removed" -gt 0 ]; then
    if [ -n "${GH_ENV_BEFORE_WRITE:-}" ]; then
      bash -c "$GH_ENV_BEFORE_WRITE" || true
    fi
    now=$(cat -- "$CLAUDE_ENV_FILE" && printf x) || now=x
    if [ "${now%x}" != "$before" ]; then
      say "this session's env file holds $removed GH_TOKEN value line(s) from an older hook, and it changed while being read, so they were left; start a fresh session (#748)"
    elif { printf '%s' "$kept" >"$CLAUDE_ENV_FILE"; } 2>/dev/null; then
      say "removed $removed GH_TOKEN value line(s) an older hook wrote to this session's env file (#748)"
    else
      say "could not rewrite this session's env file to remove $removed GH_TOKEN value line(s); start a fresh session (#748)"
    fi
  fi
fi

if [ -n "${GH_TOKEN:+set}" ]; then
  exit 0
fi

# --- where the line points --------------------------------------------------------
root=${CLAUDE_PROJECT_DIR:-}
[ -n "$root" ] || root=$(git_clean rev-parse --show-toplevel 2>/dev/null) || root=""
[ -n "$root" ] || root=$PWD
primary=$root
if common=$(git_clean -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) &&
  [ -d "$(dirname "$common")" ]; then
  primary=$(dirname "$common")
fi
env_file=$primary/.env
if ! [ -e "$env_file" ] && [ -e "$root/.env" ]; then
  env_file=$root/.env
fi

# The hook's own directory, through one symlink (.claude/hooks/ -> the vendor).
self=${BASH_SOURCE[0]}
if [ -L "$self" ]; then
  target=$(readlink -- "$self")
  case $target in /*) self=$target ;; *) self=$(dirname -- "$self")/$target ;; esac
fi
self_dir=$(CDPATH='' cd -- "$(dirname -- "$self")" 2>/dev/null && pwd -P) || self_dir=""

reader=""
# The skill as the project links it (skills/, .claude/skills/), the primary's
# first; else beside the hook's own target.
for cand in "$primary/$SKILL_REL/env-value.sh" "$primary/.claude/$SKILL_REL/env-value.sh" \
  "$root/$SKILL_REL/env-value.sh" "${self_dir:+$self_dir/env-value.sh}"; do
  if [ -n "$cand" ] && [ -f "$cand" ]; then
    reader=$cand
    break
  fi
done
if [ -z "$reader" ]; then
  say "no env-value.sh found (link the using-github-cli skill at $SKILL_REL/..); GH_TOKEN is not exported"
  exit 0
fi

# Read here only to see that it is there: the value is never kept.
rc=0
bash "$reader" GH_TOKEN "$env_file" >/dev/null 2>&1 || rc=$?
if [ "$rc" -eq 1 ]; then
  say "no GH_TOKEN in $env_file; gh calls will be unauthenticated"
  exit 0
elif [ "$rc" -ne 0 ]; then
  say "could not read $env_file (env-value.sh exited $rc); gh calls will be unauthenticated"
  exit 0
fi

if [ -z "${CLAUDE_ENV_FILE:-}" ]; then
  say "CLAUDE_ENV_FILE is unset, so GH_TOKEN is not exported; per call: $MANUAL"
  exit 0
fi

# Literal on purpose: expanded in each Bash call, not here.
# shellcheck disable=SC2016
line=$(printf 'export GH_TOKEN="$(bash %q GH_TOKEN %q 2>/dev/null)"; [ -n "$GH_TOKEN" ] || unset GH_TOKEN' "$reader" "$env_file")
if [ -f "$CLAUDE_ENV_FILE" ] && grep -qxF -e "$line" -- "$CLAUDE_ENV_FILE"; then
  exit 0
fi
# A file whose last line has no newline (another hook's) gets one first.
sep=""
if [ -s "$CLAUDE_ENV_FILE" ] && [ -n "$(tail -c1 -- "$CLAUDE_ENV_FILE")" ]; then
  sep=$'\n'
fi
if ! { printf '%s%s\n' "$sep" "$line" >>"$CLAUDE_ENV_FILE"; } 2>/dev/null; then
  say "could not write CLAUDE_ENV_FILE; per call: $MANUAL"
fi
