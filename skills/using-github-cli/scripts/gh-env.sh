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
# still running. Both paths are %q-quoted, and the primary checkout's when it
# has them, so a session started in a linked worktree keeps the token after
# the worktree is removed; when only the worktree has one, the hook says so.
#
# The file outlives resume and compaction, and other SessionStart hooks write
# it in parallel (cloudsdk-config-env.sh). So the line is appended only when
# the file does not already hold it, never by rewriting the file. A moved
# checkout adds a second line; the dead one unsets, the later one sets.
#
# The one edit in place (D7, #334): value lines an older hook wrote
# (`export GH_TOKEN=<value>`, the cohort's shape before #748) are blanked
# where they stand, each overwritten with `:` and spaces of the same length.
# No byte moves and nothing is truncated, so a parallel hook's append is never
# lost. It runs only when such a line is present, which only a session started
# under the old hook has. Lines are matched in bash and grep, never through
# `awk -v`, which turns %q's backslashes into escapes.
#
# Also: a GH_TOKEN already in this hook's environment is left alone; a .env
# with no GH_TOKEN, an unreadable one, a missing reader and an unset
# CLAUDE_ENV_FILE (anthropics/claude-code#15840) are named, the last with the
# per-call export; gh missing or older than 2.78.0 (cli/cli#11514) is warned
# about, and so is an HTTPS origin with no git credential helper, with the
# line that installs one (#754). Only GH_TOKEN: cross-repo GH_TOKEN_<REPO> stay per call. It never
# prints the token and always exits 0. Its messages go to stdout, which
# Claude Code adds to the session's context.
#
# Test seam: GH_ENV_GH names the gh to check (default gh).
set -euo pipefail
trap 'exit 0' EXIT

usage() {
  cat <<'USAGE'
gh-env.sh — SessionStart hook: GH_TOKEN for each Bash call, read from .env

Usage (registered by install-hook.sh with the arguments in gh-env.install):
  bash .claude/hooks/gh-env.sh

Appends one line to $CLAUDE_ENV_FILE that reads GH_TOKEN from the primary
checkout's .env inside each Bash call, so the token's value never appears on
a command line. Blanks `export GH_TOKEN=<value>` lines an older hook wrote,
overwriting each in place with `:` and spaces; no other line is touched.
Warns when gh is missing or older than 2.78.0, and when origin is HTTPS with
no git credential helper (install-git-credential.sh). Always exits 0.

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
# A value line assigns GH_TOKEN a literal: `[export |declare -x ]GH_TOKEN=<v>`,
# with no `$` or backtick in <v>. This hook's line, and any other line that
# reads the token, has one, so it stays.
VALUE_LINE_RE='^[[:space:]]*((export|declare[[:space:]]+-x)[[:space:]]+)?GH_TOKEN=[^$`]*$'

# is_value_line <line>: the same test, in bash, for one line.
is_value_line() {
  [[ $1 =~ $VALUE_LINE_RE ]]
}

# blank_value_lines <file>: overwrite each value line where it stands with `:`
# and spaces, byte for byte (dd conv=notrunc). Nothing is truncated and no
# byte moves, so a line another hook appends meanwhile, which lands at the
# end, is never lost: no read-then-rewrite window exists. `:` is a command
# that does nothing, so the file still runs however the harness joins it.
# A line that no longer reads as it did is left, and counted. Byte offsets,
# so C locale.
blank_value_lines() {
  local f=$1 LC_ALL=C ln len off=0 cur pad
  BLANKED=0 LEFT=0
  while IFS= read -r ln || [ -n "$ln" ]; do
    len=${#ln}
    if is_value_line "$ln"; then
      cur=$(dd if="$f" bs=1 skip="$off" count="$len" 2>/dev/null) || cur=""
      pad=$(printf '%*s' "$((len - 1))" '')
      if [ "$cur" = "$ln" ] &&
        printf ':%s' "$pad" | dd of="$f" bs=1 seek="$off" conv=notrunc 2>/dev/null; then
        BLANKED=$((BLANKED + 1))
      else
        LEFT=$((LEFT + 1))
      fi
    fi
    off=$((off + len + 1))
  done <"$f"
}

if [ -n "${CLAUDE_ENV_FILE:-}" ] && [ -f "$CLAUDE_ENV_FILE" ] &&
  grep -Eq -- "$VALUE_LINE_RE" "$CLAUDE_ENV_FILE" 2>/dev/null; then
  BLANKED=0 LEFT=0
  blank_value_lines "$CLAUDE_ENV_FILE" || true
  if [ "$BLANKED" -gt 0 ]; then
    say "blanked $BLANKED GH_TOKEN value line(s) an older hook wrote to this session's env file (#748)"
  fi
  if [ "$LEFT" -gt 0 ] || grep -Eq -- "$VALUE_LINE_RE" "$CLAUDE_ENV_FILE" 2>/dev/null; then
    say "this session's env file still holds a GH_TOKEN value line this hook could not blank; start a fresh session (#748)"
  fi
fi

# A GH_TOKEN already in this hook's environment is left alone: no line, no
# token messages. The push check below still runs (CR 4130).
inherited=""
[ -z "${GH_TOKEN:+set}" ] || inherited=1

# --- where the line points --------------------------------------------------------
root=${CLAUDE_PROJECT_DIR:-}
[ -n "$root" ] || root=$(git_clean rev-parse --show-toplevel 2>/dev/null) || root=""
[ -n "$root" ] || root=$PWD
# A linked worktree's common dir is <primary>/.git. Any other shape (a
# submodule's <super>/.git/modules/<name>, a bare repo) has no checkout above
# it to name, so the root is its own primary (CR 4070).
primary=$root
if common=$(git_clean -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null); then
  case $common in */.git) [ ! -d "${common%/.git}" ] || primary=${common%/.git} ;; esac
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
[ -n "$reader" ] || [ -z "$inherited" ] || exit 0
if [ -z "$reader" ]; then
  say "no env-value.sh found (link the using-github-cli skill at $SKILL_REL/..); GH_TOKEN is not exported"
  exit 0
fi

# The URL as git matches a credential section against it (credential.c):
# the path decoded, trailing slashes trimmed, then every byte but
# [A-Za-z0-9._~-] and `/` percent-encoded in upper case. A key spelled any
# other way never matches: git asks for r%40v2.git, not r@v2.git (CR 4133).
# Bytes, through od, so the locale doesn't matter. install-git-credential.sh
# keeps the original; test_git_credential_helper.py holds the two equal.
git_url() {
  local u=$1 rest path out="" i=0 b c
  local -a hex
  rest=${u#*://}
  case $rest in */*) ;; *)
    printf '%s' "$u"
    return
    ;;
  esac
  path=${rest#*/}
  # od prints the bytes as whitespace-separated hex, so splitting is the point.
  # shellcheck disable=SC2207
  hex=($(printf '%s' "$path" | od -An -v -tx1))
  while [ "$i" -lt "${#hex[@]}" ]; do
    b=${hex[i]}
    i=$((i + 1))
    # %XX is byte XX, decoded before it is encoded again.
    if [ "$b" = 25 ] && [ $((i + 2)) -le "${#hex[@]}" ]; then
      printf -v c '%b' "\\x${hex[i]}\\x${hex[i + 1]}"
      case $c in [0-9A-Fa-f][0-9A-Fa-f])
        printf -v b '%02x' "$((16#$c))"
        i=$((i + 2))
        ;;
      esac
    fi
    case $b in
      2d | 2e | 2f | 5f | 7e | 3[0-9] | 4[1-9a-f] | 5[0-9a] | 6[1-9a-f] | 7[0-9a]) printf -v c '%b' "\\x$b" ;;
      *) printf -v c '%%%02X' "$((16#$b))" ;;
    esac
    out+=$c
  done
  while [ "${out%/}" != "$out" ]; do out=${out%/}; done
  printf '%s://%s/%s' "${u%%://*}" "${rest%%/*}" "$out"
}

# git reads no GH_TOKEN: an HTTPS origin with no credential helper can't be
# pushed to, a branch included (#754). Named, never fixed here: installing
# edits .git/config, which is the operator's call.
# Only a github.com origin, which is all the installer accepts (CR 4132).
check_push() {
  local push_url host
  push_url=$(git_clean -C "$root" remote get-url --push origin 2>/dev/null) || push_url=""
  case $push_url in https://*) ;; *) return 0 ;; esac
  host=${push_url#https://}
  host=$(printf '%s' "${host%%/*}" | tr '[:upper:]' '[:lower:]')
  [ "${host%:443}" = github.com ] || return 0
  if [ -z "$(git_clean -C "$root" config --get-urlmatch credential.helper "$(git_url "$push_url")" 2>/dev/null)" ]; then
    say "origin is HTTPS and git has no credential helper for it, so git push will fail; install one: bash $(printf '%q' "$(dirname -- "$reader")/install-git-credential.sh")"
  fi
}
if [ -n "$inherited" ]; then
  check_push
  exit 0
fi

# From a linked worktree, a path inside it dies with it: say so (CR 4066).
if [ "$root" != "$primary" ]; then
  for p in "$reader" "$env_file"; do
    case $p in
      "$root"/*)
        say "the GH_TOKEN line reads $p, inside this linked worktree, so it stops working once the worktree is removed; link the skill and keep .env in the primary checkout, $primary"
        break
        ;;
    esac
  done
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

check_push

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
