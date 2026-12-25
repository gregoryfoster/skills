#!/usr/bin/env bash
# check-copies.sh: are a repo's copies of the guard assets still the skill's?
# (#790 release 2 decision 9). `guard` copies its assets unedited, each with
# a header line naming it and its version; `audit` runs this to report a copy
# that went stale or was edited, so it never rots silently.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash check-copies.sh [--help]

Finds every tracked file in the current repo whose first five lines carry

  ensuring-accessibility guard asset <name> v<N>

and compares it with the skill's own file of that name (assets/guard/<name>,
or scripts/<name> for read-contract.sh). Prints one tab-separated line each:

  copy  <path>  <name>  v<copy>  v<skill>  <state>

  current   same version, same bytes
  modified  same version, different bytes: edited in the repo
  stale     an older version: re-run the skill's guard mode
  newer     a newer version than this skill: the skill is behind
  unknown   a name this skill does not ship (v<skill> is v?)

Only files git tracks are compared. On stderr it also names each copy git
doesn't track yet, which is every copy straight after the skill's guard mode
writes them: `git add -N` makes them comparable. A repo with no copy at all
prints no line, and says so on stderr. Files git ignores aren't searched.

Exit codes:
  0  the comparison ran (whatever the states)
  2  not inside a git repository, the skill's files can't be found, or a
     bad argument
EOF
}

case ${1:-} in
  "") ;;
  --help) usage; exit 0 ;;
  *) echo "ERROR: unknown argument '$1' (try --help)" >&2; exit 2 ;;
esac

die() { echo "ERROR: $*" >&2; exit 2; }

# This script's own directory, through the symlink chain, as detect-surface.sh
# resolves it: a per-script link leaves no assets/ beside the link.
_self=${BASH_SOURCE[0]}
_n=0
while [[ -L $_self && $_n -lt 10 ]]; do
  _t=$(readlink "$_self") || break
  case $_t in
    /*) _self=$_t ;;
    *) _self=$(dirname "$_self")/$_t ;;
  esac
  _n=$((_n + 1))
done
SCRIPT_DIR=$(cd -P "$(dirname "$_self")" && pwd -P) \
  || die "could not resolve this script's directory (from $_self)"
ASSETS=$SCRIPT_DIR/../assets/guard
[[ -d $ASSETS ]] || die "the skill's assets/guard/ is missing beside $SCRIPT_DIR"

ROOT_RC=0
ROOT=$(git rev-parse --show-toplevel 2>&1) || ROOT_RC=$?
[[ $ROOT_RC -eq 0 ]] || die "not inside a git repository: $ROOT"

HEADER_RE='ensuring-accessibility guard asset ([^[:space:]]+) v([0-9]+)[[:space:]]*$'

header() {  # $1 file; prints "<name> <version>" or nothing
  local line n=0
  while IFS= read -r line || [[ -n $line ]]; do
    n=$((n + 1))
    if [[ $line =~ $HEADER_RE ]]; then
      printf '%s %s\n' "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"
      return 0
    fi
    [[ $n -lt 5 ]] || break
  done <"$1"
}

TMP=$(mktemp -d) || die "cannot make a temp directory"
trap 'rm -rf "$TMP"' EXIT
# Only files that hold the line anywhere are read further: one git grep over
# the tracked tree, rather than a read of every file. Exit 1 is "no match".
# `submodule.recurse=true` would take it into submodules, which are other
# repos' code, and makes git refuse `--untracked`: so neither search recurses.
HEADER_ERE='ensuring-accessibility guard asset [^[:space:]]+ v[0-9]+'
GREP_RC=0
git -C "$ROOT" grep -lzI --no-recurse-submodules -E "$HEADER_ERE" \
  >"$TMP/files" || GREP_RC=$?
[[ $GREP_RC -le 1 ]] || die "git grep failed in $ROOT (exit $GREP_RC)"
# The same search with untracked files let in; what it adds is what a run right
# after `guard` would otherwise pass over in silence (#887).
GREP_RC=0
git -C "$ROOT" grep -lzI --no-recurse-submodules --untracked -E "$HEADER_ERE" \
  >"$TMP/all" || GREP_RC=$?
[[ $GREP_RC -le 1 ]] || die "git grep --untracked failed in $ROOT (exit $GREP_RC)"

OUT=""
COPIES=0
TRACKED=//  # every tracked match, between "//", which no path contains
while IFS= read -r -d '' REL; do
  TRACKED+=$REL//
  F=$ROOT/$REL
  [[ -f $F && ! -L $F ]] || continue
  H=$(header "$F") || die "cannot read $REL"
  [[ -n $H ]] || continue
  COPIES=$((COPIES + 1))
  NAME=${H% *}
  V=${H#* }
  if [[ -f $ASSETS/$NAME ]]; then
    SRC=$ASSETS/$NAME
  elif [[ $NAME == read-contract.sh ]]; then
    SRC=$SCRIPT_DIR/read-contract.sh
  else
    OUT+="copy"$'\t'"$REL"$'\t'"$NAME"$'\t'"v$V"$'\t'"v?"$'\t'"unknown"$'\n'
    continue
  fi
  SH=$(header "$SRC") || die "cannot read the skill's $NAME"
  [[ -n $SH ]] || die "the skill's $NAME carries no header line"
  SV=${SH#* }
  if [[ $V -lt $SV ]]; then
    STATE=stale
  elif [[ $V -gt $SV ]]; then
    STATE=newer
  elif cmp -s "$F" "$SRC"; then
    STATE=current
  else
    STATE=modified
  fi
  OUT+="copy"$'\t'"$REL"$'\t'"$NAME"$'\t'"v$V"$'\t'"v$SV"$'\t'"$STATE"$'\n'
done <"$TMP/files"

printf '%s' "$OUT"

UNTRACKED=0
while IFS= read -r -d '' REL; do
  [[ $TRACKED != *"//$REL//"* ]] || continue
  F=$ROOT/$REL
  [[ -f $F && ! -L $F ]] || continue
  H=$(header "$F") || die "cannot read $REL"
  [[ -n $H ]] || continue
  UNTRACKED=$((UNTRACKED + 1))
  echo "NOTE: untracked copy, not compared: $REL" >&2
done <"$TMP/all"
if [[ $UNTRACKED -gt 0 ]]; then
  echo "NOTE: to compare it, run \`git add -N <path>\`, then this again" >&2
elif [[ $COPIES -eq 0 ]]; then
  echo "NOTE: no copy of a guard asset here, tracked or untracked" >&2
fi
