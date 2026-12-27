#!/usr/bin/env bash
# ensuring-accessibility guard asset read-contract.sh v3
# read-contract.sh: print the a11y contract in a repo's docs/ACCESSIBILITY.md
# as TSV (#790). `style` writes the block, `audit` refuses to run without it,
# and detect-surface.sh scopes its counts by it.
#
# The block, between two marker lines outside any code fence:
#
#   <!-- a11y:contract -->
#   - target: WCAG 2.2 AA
#   - surface: jinja
#   - exclude: scripts/dev/
#   - trigger: src/templates/
#   - guard: lint | commit | uv run pytest tests/test_a11y_lint.py
#   - manual: screen-reader | descoped until owner/repo#9 | the delete dialog
#   <!-- /a11y:contract -->
#
# A malformed block is exit 2, never "absent": an audit that read half a
# contract would take the guards it could parse for the whole set.
#
# `guard` mode copies this file, unedited, beside a11y-gate.sh in a repo's
# scripts/a11y/ (release 2 decision 7); check-copies.sh compares the copy by
# the header line above.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash read-contract.sh [--doc PATH] [--help]

Reads the a11y contract block from docs/ACCESSIBILITY.md at the repo root
(or PATH, relative to the root) and prints one tab-separated line per entry,
in document order:

  target   WCAG 2.<0|1|2> <A|AA|AAA>       exactly one
  surface  jinja|blade|html|htmx|cli|none  one or more
  include  <path>                          puts a path back in scope
  exclude  <path>                          takes a path out of scope
  trigger  <path>                          a change here runs the ship guards
  guard    <tier> <runs-at> <command>      a check that holds the rules
  manual   <text>                          a pointer to a manual checklist
  manual   <check> descoped <owner/repo#N> <what>
                                           a manual check put off until that
                                           issue ships

include, exclude and trigger take a path. A path ending in / is a directory prefix; any other is an exact path. Paths
are repo-relative and literal: no spaces, no leading ./, no // and no . or ..
segment, and no glob characters (* ? [).

A guard line is `- guard: <tier> | <runs-at> | <command>`:
  tier     lint|render|browser|interaction|announce|contrast|other
  runs-at  commit|ship|ci|manual
  command  the rest of the line, run from the repo root

A descoped check is `- manual: <check> | descoped until <owner/repo#N> | <what>`,
one line per check. Any other manual line is a pointer.
  check    keyboard|screen-reader|zoom|motion|meaning|contrast|other
  what     what in the repo it covers: the delete dialog, the search results

Lines inside the block are `- key: value` or blank; a code fence inside it is
an error. The markers are `<!-- a11y:contract -->` and
`<!-- /a11y:contract -->`, each on its own line, indented at most three
spaces, outside any ``` or ~~~ fence (a fence closes only on the same
character, at least as long). `surface: none` stands alone. --doc PATH is
repo-relative, with no `..` segment.

Exit codes:
  0  the contract is valid; its entries are on stdout
  2  the block is malformed (the line is named), the doc can't be read, not
     inside a git repository, or a bad argument; nothing on stdout
  3  no doc, or a doc with no block: run the skill's style mode first
EOF
}

DOC_ARG=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --help) usage; exit 0 ;;
    --doc)
      [[ $# -ge 2 && -n $2 ]] || { echo "ERROR: --doc needs a path" >&2; exit 2; }
      DOC_ARG=$2; shift 2 ;;
    *) echo "ERROR: unknown argument '$1' (try --help)" >&2; exit 2 ;;
  esac
done

ROOT_RC=0
ROOT=$(git rev-parse --show-toplevel 2>&1) || ROOT_RC=$?
if [[ $ROOT_RC -ne 0 ]]; then
  echo "ERROR: not inside a git repository: $ROOT" >&2
  exit 2
fi

REL=${DOC_ARG:-docs/ACCESSIBILITY.md}
if [[ $REL == /* || $REL =~ (^|/)\.\.(/|$) ]]; then
  echo "ERROR: --doc '$REL' must be repo-relative, with no '..' segment" >&2
  exit 2
fi
DOC=$ROOT/$REL

if [[ ! -e $DOC && ! -L $DOC ]]; then
  echo "No $REL: there is no a11y contract. Run the skill's style mode first." >&2
  exit 3
fi
if [[ ! -f $DOC ]]; then
  echo "ERROR: $REL exists but is not a readable regular file (a directory, or a broken link)" >&2
  exit 2
fi
if ! exec 3<"$DOC"; then
  echo "ERROR: cannot open $REL" >&2
  exit 2
fi

OPEN='<!-- a11y:contract -->'
CLOSE='<!-- /a11y:contract -->'
TARGET_RE='^WCAG 2\.[012] (A|AA|AAA)$'
ENTRY_RE='^- ([a-z]+):(.*)$'
# A fence line, CommonMark's way: at most three spaces, then three or more of
# one character. A backtick fence's info string may not hold a backtick.
FENCE_RE='^( {0,3})(`{3,}|~{3,})(.*)$'
DESCOPED_RE='^descoped until ([A-Za-z0-9._-]+/[A-Za-z0-9._-]+#[0-9]+)$'
DOTSEG_RE='(^|/)\.{1,2}(/|$)'
BOM=$'\xEF\xBB\xBF'

trim() {
  local s=$1
  s=${s#"${s%%[![:space:]]*}"}
  s=${s%"${s##*[![:space:]]}"}
  printf '%s' "$s"
}

fail() {
  echo "ERROR: $REL line $1: $2" >&2
  exit 2
}

check_path() {  # $1 line number, $2 key, $3 path
  [[ $3 != /* ]] || fail "$1" "$2 '$3' is absolute; paths are repo-relative"
  [[ $3 != *[[:space:]]* ]] || fail "$1" "$2 '$3' has whitespace"
  [[ ! $3 =~ $DOTSEG_RE ]] || fail "$1" "$2 '$3' has a '.' or '..' segment; write the path as git lists it"
  [[ $3 != *//* ]] || fail "$1" "$2 '$3' has an empty segment (//)"
  [[ $3 != *[\*\?\[]* ]] || fail "$1" "$2 '$3' has a glob character; paths are literal (a prefix ends in /)"
}

OUT=""
N=0
IN_FENCE=0
FENCE_CH=""
FENCE_LEN=0
IN_BLOCK=0
SEEN_OPEN=0
OPEN_LINE=0
TARGETS=0
SURFACES=0
NONE=0

while IFS= read -r LINE <&3 || [[ -n $LINE ]]; do
  N=$((N + 1))
  LINE=${LINE%$'\r'}
  [[ $N -ne 1 ]] || LINE=${LINE#"$BOM"}
  if [[ $LINE =~ $FENCE_RE ]]; then
    RUN=${BASH_REMATCH[2]}
    INFO=${BASH_REMATCH[3]}
    if [[ $IN_FENCE -eq 1 ]]; then
      # Closes only on the opening character, at least as long, bare.
      if [[ ${RUN:0:1} == "$FENCE_CH" && ${#RUN} -ge $FENCE_LEN && -z $(trim "$INFO") ]]; then
        IN_FENCE=0
      fi
      continue
    fi
    if [[ ${RUN:0:1} == '~' || $INFO != *'`'* ]]; then
      [[ $IN_BLOCK -eq 0 ]] || fail "$N" "a code fence inside the contract block; keep the block to '- key: value' lines"
      IN_FENCE=1; FENCE_CH=${RUN:0:1}; FENCE_LEN=${#RUN}
      continue
    fi
  fi
  [[ $IN_FENCE -eq 0 ]] || continue
  # Four or more leading spaces is an indented code block, never a marker.
  [[ $IN_BLOCK -eq 1 || $LINE != "    "* ]] || continue
  T=$(trim "$LINE")
  if [[ $T == "$OPEN" ]]; then
    [[ $SEEN_OPEN -eq 0 ]] || fail "$N" "a second contract block; keep exactly one"
    SEEN_OPEN=1; IN_BLOCK=1; OPEN_LINE=$N
    continue
  fi
  if [[ $T == "$CLOSE" ]]; then
    [[ $IN_BLOCK -eq 1 ]] || fail "$N" "a closing marker with no block open"
    IN_BLOCK=0
    continue
  fi
  [[ $IN_BLOCK -eq 1 ]] || continue
  [[ -n $T ]] || continue
  [[ $T =~ $ENTRY_RE ]] || fail "$N" "not a '- key: value' line: $T"
  KEY=${BASH_REMATCH[1]}
  VAL=$(trim "${BASH_REMATCH[2]}")
  [[ -n $VAL ]] || fail "$N" "'$KEY' has no value"
  [[ $VAL != *$'\t'* ]] || fail "$N" "'$KEY' has a tab in its value"
  case $KEY in
    target)
      [[ $VAL =~ $TARGET_RE ]] || fail "$N" "target '$VAL' is not 'WCAG 2.<0|1|2> <A|AA|AAA>'"
      TARGETS=$((TARGETS + 1))
      OUT+="target"$'\t'"$VAL"$'\n' ;;
    surface)
      case $VAL in
        jinja|blade|html|htmx|cli|none) ;;
        *) fail "$N" "surface '$VAL' is not one of jinja, blade, html, htmx, cli, none" ;;
      esac
      SURFACES=$((SURFACES + 1))
      [[ $VAL != none ]] || NONE=1
      OUT+="surface"$'\t'"$VAL"$'\n' ;;
    include|exclude|trigger)
      check_path "$N" "$KEY" "$VAL"
      OUT+="$KEY"$'\t'"$VAL"$'\n' ;;
    guard)
      [[ $VAL == *"|"*"|"* ]] || fail "$N" "a guard is '<tier> | <runs-at> | <command>'"
      TIER=$(trim "${VAL%%|*}")
      REST=${VAL#*|}
      RUNS=$(trim "${REST%%|*}")
      CMD=$(trim "${REST#*|}")
      case $TIER in
        lint|render|browser|interaction|announce|contrast|other) ;;
        *) fail "$N" "guard tier '$TIER' is not one of lint, render, browser, interaction, announce, contrast, other" ;;
      esac
      case $RUNS in
        commit|ship|ci|manual) ;;
        *) fail "$N" "guard runs-at '$RUNS' is not one of commit, ship, ci, manual" ;;
      esac
      [[ -n $CMD ]] || fail "$N" "the guard has no command"
      OUT+="guard"$'\t'"$TIER"$'\t'"$RUNS"$'\t'"$CMD"$'\n' ;;
    manual)
      # A row that means to descope names a check first or says "descope" next.
      # Anything else with a | in it is prose, as every version printed it.
      CHECK=$(trim "${VAL%%|*}")
      REST=$(trim "${VAL#*|}")
      CHECK_RE='^(keyboard|screen-reader|zoom|motion|meaning|contrast|other)$'
      if [[ $VAL != *"|"* || ! ( $CHECK =~ $CHECK_RE || $REST == [Dd]escope* ) ]]; then
        OUT+="manual"$'\t'"$VAL"$'\n'
        continue
      fi
      [[ $VAL == *"|"*"|"* ]] || fail "$N" "a descoped check is '<check> | descoped until <owner/repo#N> | <what>'"
      REST=${VAL#*|}
      UNTIL=$(trim "${REST%%|*}")
      WHAT=$(trim "${REST#*|}")
      [[ $CHECK =~ $CHECK_RE ]] \
        || fail "$N" "check '$CHECK' is not one of keyboard, screen-reader, zoom, motion, meaning, contrast, other"
      [[ $UNTIL =~ $DESCOPED_RE ]] || fail "$N" "'$UNTIL' is not 'descoped until <owner/repo#N>'"
      ISSUE=${BASH_REMATCH[1]}
      [[ -n $WHAT ]] || fail "$N" "the descoped check names nothing it covers"
      OUT+="manual"$'\t'"$CHECK"$'\t'"descoped"$'\t'"$ISSUE"$'\t'"$WHAT"$'\n' ;;
    *)
      fail "$N" "unknown key '$KEY' (target, surface, include, exclude, trigger, guard, manual)" ;;
  esac
done
exec 3<&-

if [[ $SEEN_OPEN -eq 0 ]]; then
  echo "$REL has no a11y contract block. Run the skill's style mode first." >&2
  exit 3
fi
[[ $IN_BLOCK -eq 0 ]] || fail "$OPEN_LINE" "the block opened here is never closed"
[[ $TARGETS -eq 1 ]] || fail "$OPEN_LINE" "the block needs exactly one target line (found $TARGETS)"
[[ $SURFACES -ge 1 ]] || fail "$OPEN_LINE" "the block needs a surface line ('surface: none' when nothing is in scope)"
[[ $NONE -eq 0 || $SURFACES -eq 1 ]] || fail "$OPEN_LINE" "'surface: none' can't stand beside another surface line"

printf '%s' "$OUT"
