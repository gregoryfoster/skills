#!/usr/bin/env bash
# context-delta.sh — report the context-budget impact of the current diff.
#
# Designed to be called from a reviewing-* skill's gather-context.sh so the token
# cost of a branch is visible at review time, when the tradeoff is still cheap to
# negotiate. Prints nothing when the diff touches no context-surface file, so it
# never adds noise to an ordinary code review.
#
# Informational only. Exits 0 on every path but one — a context budget is not a
# review gate, and a review that failed on one would be a gate wearing a report's
# clothes. The gate belongs in enforcing-architecture. The one exception is exit
# 2, "delta unknown": git could not list the changed files, so there was nothing
# to measure, and a quiet exit 0 would read as "no change" (#570).
set -euo pipefail

usage() {
  cat <<'USAGE'
context-delta.sh — context-budget impact of the current diff

Usage:
  context-delta.sh [options]

Options:
  --base REF     Compare against REF instead of HEAD.
  --budget N     Policy-file budget. Default: CONTEXT_BUDGET, then
                 .skills/context-budget, then 6000.
  --doc-budget N Per-reference-doc budget. Default: CONTEXT_DOC_BUDGET, then
                 .skills/context-doc-budget, then 10000.
  --proximity-pct N
                 Percentage of a budget at which a row reads NEAR rather than
                 ok. Default: CONTEXT_PROXIMITY_PCT, then
                 .skills/context-proximity-pct, then 90. Must be 1-100.
  --quiet        Print only when something is over budget, near it, or growing.
  -h, --help     Show this help and exit 0.

Scope — the agent-context surface:
  - AGENTS.md / CLAUDE.md at the repo root (cost paid on every invocation). A
    symlinked CLAUDE.md is followed to its target and reported once.
  - <docs-dir>/**/*.md, excluding archival subtrees (plans, specs, research,
    audits, archive) at any depth. The root is CONTEXT_DOCS_DIR, then
    .skills/context-docs-dir, then docs.
  - Any other doc the policy file links, such as deploy/README.md, unless it is
    a changelog, archival, or inside a submodule.

Why this differs from the write-guard hook: the hook sees one edit at a time and
cannot tell a 400-token addition that replaced 600 tokens elsewhere from a
straight 400-token gain. This sees the whole branch.

Tokens are estimated offline at ~2.7 bytes/token (see the note by
BYTES_PER_TOKEN_X100), the same estimate the write guard uses. Enough to decide
whether a section belongs in docs/; run measure-context.sh --exact for an
authoritative count, which also recalibrates the ratio for this repo.

Exit codes:
  0  measured, or nothing on the surface changed. Never a budget verdict: an
     OVER row still exits 0.
  2  delta unknown: git failed listing the changed files (a bad --base, or a
     shallow clone without it). stdout says so where the table would be, and
     git's own error is on stderr. Not "no change" (#570).
USAGE
}

BASE="HEAD"
BUDGET_OVERRIDE=""
DOC_BUDGET_OVERRIDE=""
PROXIMITY_OVERRIDE=""
QUIET=0

while [ $# -gt 0 ]; do
  case "$1" in
    --base) BASE="${2:?--base needs a ref}"; shift 2 ;;
    --budget) BUDGET_OVERRIDE="${2:?--budget needs a number}"; shift 2 ;;
    --doc-budget) DOC_BUDGET_OVERRIDE="${2:?--doc-budget needs a number}"; shift 2 ;;
    --proximity-pct) PROXIMITY_OVERRIDE="${2:?--proximity-pct needs a number}"; shift 2 ;;
    --quiet) QUIET=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "context-delta: ignoring unknown argument: $1" >&2; shift ;;
  esac
done

# Informational contract: never fail a review because this could not run. TMP is
# created immediately so a single trap covers cleanup and the exit-0 guarantee —
# installing 'exit 0' here and replacing it with the combined handler after
# mktemp would leave a window in which a failure exits non-zero, and this script
# is called from four gather-context.sh files that must not fail.
#
# RC is the one deliberate exception (2, delta unknown; #570), set only after
# git has said why. Any other failure still exits 0 through the trap.
RC=0
TMP="$(mktemp -d 2>/dev/null)" || { trap 'exit 0' EXIT; exit 0; }
trap 'rm -rf "$TMP"; exit "$RC"' EXIT

# --- shared library -------------------------------------------------------
# Resolve through a symlink chain: this script may be reached through a symlinked
# vendor tree, and ${BASH_SOURCE[0]}'s dirname would then hold no library.
# Before the cd, deliberately: a relative invocation from a subdirectory leaves
# ${BASH_SOURCE[0]} relative to the ORIGINAL cwd, and resolving it after the cd
# looked for the library in the wrong tree and blamed the library for it.
_self="${BASH_SOURCE[0]}"
_n=0
while [ -L "$_self" ] && [ "$_n" -lt 10 ]; do
  _t="$(readlink "$_self" 2>/dev/null)" || break
  case "$_t" in
    /*) _self="$_t" ;;
    *) _self="$(dirname "$_self")/$_t" ;;
  esac
  _n=$(( _n + 1 ))
done
_libdir="$(cd "$(dirname "$_self")" 2>/dev/null && pwd -P)" || _libdir=""
if [ -z "$_libdir" ] || [ ! -f "$_libdir/_context-lib.sh" ]; then
  echo "context-delta: _context-lib.sh not found next to $_self; skipping" >&2
  exit 0
fi
# shellcheck source=_context-lib.sh
. "$_libdir/_context-lib.sh"

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0
ROOT="$(cd "$ROOT" 2>/dev/null && pwd -P)" || exit 0
cd "$ROOT" 2>/dev/null || exit 0

BUDGET="$(ctx_read_num_knob "$BUDGET_OVERRIDE" "${CONTEXT_BUDGET-}" "$ROOT/.skills/context-budget" 6000)"
DOC_BUDGET="$(ctx_read_num_knob "$DOC_BUDGET_OVERRIDE" "${CONTEXT_DOC_BUDGET-}" "$ROOT/.skills/context-doc-budget" 10000)"
# The proximity band, from the same library the guard and the weekly report read,
# so a file at 99% of budget is called the same thing at edit time, at review
# time and on the clock (#273). An out-of-range value degrades with a WARN there;
# this script never fails a review over one.
PROXIMITY_PCT="$(ctx_proximity_pct "$ROOT" "$PROXIMITY_OVERRIDE")"

# Offline by design, same estimate the write guard uses — enough to decide
# whether a section belongs in docs/. measure-context.sh --exact is the
# authoritative count, and also recalibrates the ratio for this repo.
# Read by ctx_est_from_bytes in _context-lib.sh (and by the repo-ratio fallback
# in ctx_est_tokens_for), which shellcheck cannot see across `source` — dropping
# this assignment silently discards the repo's measured calibration and prices
# every estimate at CTX_BPT_DEFAULT_X100 instead.
# shellcheck disable=SC2034
CTX_BPT_X100="$(ctx_bytes_per_token_x100 "$ROOT")"
# Report a broken calibration artifact once, here, rather than once per
# file priced (CR finding 26). Advisory: never changes the exit code.
ctx_validate_counts "$ROOT"
DOCS_DIR="$(ctx_docs_dir "$ROOT")"

# Changed files vs BASE, staged and unstaged, plus untracked. Deleted paths are
# included on purpose: removing a doc changes the surface too. Untracked files
# matter as much as modified ones here — a brand-new docs/API.md is the single
# most common way a branch adds to the surface, and `git diff` never lists it.
#
# The shape gather-context.sh took as CR 1807 (#570), plus -z: a C-quoted path
# matches no docs/*.md pattern and drops out silently, and core.quotePath=false
# stops git quoting only bytes above 0x80 — a `"`, `\`, tab or newline in a name
# is quoted regardless (CR 2364). So every list is NUL-delimited, and so is
# every record after it, down to the table. The `--` keeps a file named HEAD,
# or named like the base branch, from making the base ambiguous. And a git that
# fails is reported, not read as an empty list, because an empty list prints
# nothing — the same output as a branch that touched no context file.
#
# An unborn HEAD is not a failure: with no commit, every file is new, so the
# base is the empty tree (ctx_prev_bytes then finds nothing at HEAD, prev 0).
DIFF_BASE="$BASE"
if [ "$BASE" = HEAD ] && ! git rev-parse --verify -q HEAD >/dev/null 2>&1 \
  && git symbolic-ref -q HEAD >/dev/null 2>&1; then
  DIFF_BASE="$(git hash-object -t tree /dev/null)"
fi
: >"$TMP/changed.raw"
LIST_FAILED=""
list_changed() {
  # list_changed <label> <git args...>. Every command still runs, but only the
  # first failure is named, so stderr leads with the command that broke.
  local label="$1" rc=0
  shift
  git -c core.quotePath=false "$@" >>"$TMP/changed.raw" 2>"$TMP/git.err" || rc=$?
  if [ "$rc" -ne 0 ] && [ -z "$LIST_FAILED" ]; then
    LIST_FAILED="$label"
    {
      echo "context-delta: '$label' failed (exit $rc):"
      sed 's/^/  /' "$TMP/git.err"
    } >&2
  fi
}
list_changed "git diff --name-only $BASE" diff --name-only -z "$DIFF_BASE" --
list_changed "git diff --name-only --staged $BASE" diff --name-only --staged -z "$DIFF_BASE" --
list_changed "git ls-files --others" ls-files --others --exclude-standard -z --
if [ -n "$LIST_FAILED" ]; then
  echo ""
  echo "=== Context budget (informational — not a gate) ==="
  echo "delta unknown: '$LIST_FAILED' failed, so no changed file could be"
  echo "listed against $BASE. This is not \"no change\"; git's error is on stderr."
  RC=2
  exit
fi
sort -z -u "$TMP/changed.raw" >"$TMP/changed"

# The docs the policy file links from outside the docs dir (#895). A deleted one
# is looked up in the base's policy file, since the branch that deletes a doc
# usually drops its link as well.
LINKED=""
LINKED_BASE=""
POLICY="$(ctx_root_policy "$ROOT")"
if [ -n "$POLICY" ]; then
  LINKED="$(ctx_linked_docs "$ROOT" "$POLICY" "$DOCS_DIR")" || LINKED=""
  if git show "$BASE:$POLICY" >"$TMP/policy.base" 2>/dev/null; then
    LINKED_BASE="$(ctx_link_targets "$TMP/policy.base" "$DOCS_DIR")" || LINKED_BASE=""
  fi
fi

# Classify and follow symlinks first, then dedupe: a branch touching both
# AGENTS.md and a CLAUDE.md that points at it must produce one row, not two.
: >"$TMP/surface"
while IFS= read -r -d '' f; do
  [ -n "$f" ] || continue
  kind=""
  case "$f" in
    AGENTS.md|CLAUDE.md) kind="policy" ;;
    "$DOCS_DIR"/*.md) ctx_is_archival "$f" || kind="doc" ;;
    *.md)
      if [ ! -e "$f" ]; then
        if ctx_has_line "$f" <<<"$LINKED_BASE"; then kind="doc"; fi
      elif ctx_has_line "$(ctx_resolve_rel "$ROOT" "$f")" <<<"$LINKED"; then
        kind="doc"
      fi ;;
  esac
  [ -n "$kind" ] || continue
  if [ -L "$f" ]; then
    t="$(ctx_resolve_rel "$ROOT" "$f")"
    [ -n "$t" ] || continue
    f="$t"
  fi
  printf '%s\t%s\0' "$kind" "$f" >>"$TMP/surface"
done <"$TMP/changed"
sort -z -u "$TMP/surface" >"$TMP/surface.u"

# The path is the LAST field of every record from here on, so a tab inside it
# lands in the final variable `read` assigns rather than splitting the record.
: >"$TMP/rows"
while IFS="$CTX_TAB" read -r -d '' kind f; do
  [ -n "$f" ] || continue
  nb=""
  [ ! -f "$f" ] || nb="$(LC_ALL=C wc -c <"$f" 2>/dev/null || echo 0)"
  pb="$(ctx_prev_bytes "$BASE" "$f")" || pb=""
  # Field 1 only; see the TAB note in context-budget-guard.sh for why the
  # delimiter is spelled out instead of typed literally.
  pb="${pb%%"$CTX_TAB"*}"
  # Per file where the repo has been measured exactly, per repo otherwise, and
  # never one of each on the two sides of a delta — ctx_est_pair, the same call
  # the write guard makes, so the review delta and the hook cannot report two
  # different numbers for one file (#145).
  est="$(ctx_est_pair "$ROOT" "$f" "$nb" "$pb")"
  now="${est%%"$CTX_TAB"*}"
  est="${est#*"$CTX_TAB"}"
  prev="${est%%"$CTX_TAB"*}"

  if [ "$kind" = "policy" ]; then b="$BUDGET"; else b="$DOC_BUDGET"; fi
  printf '%s\t%s\t%s\t%s\t%s\0' "$kind" "$now" "$prev" "$b" "$f" >>"$TMP/rows"
done <"$TMP/surface.u"

[ -s "$TMP/rows" ] || exit 0

# In --quiet mode, say nothing unless something is over budget, near it, or
# growing. Near counts even when the branch did not grow the file: a doc parked
# at 99% is worth one line in a review that has already opened it, and the
# alternative — hearing about it first at the edit that crosses — is the silence
# this tier exists to end (#273).
if [ "$QUIET" -eq 1 ]; then
  worth_saying=0
  while IFS="$CTX_TAB" read -r -d '' kind now prev b f; do
    if [ "$now" -gt "$b" ] || [ "$now" -gt "$prev" ] \
      || ctx_near_budget "$now" "$b" "$PROXIMITY_PCT"; then worth_saying=1; break; fi
  done <"$TMP/rows"
  [ "$worth_saying" -eq 1 ] || exit 0
fi

echo ""
echo "=== Context budget (informational — not a gate) ==="
printf '%-34s %9s %9s %9s  %s\n' "file" "tokens" "delta" "budget" "status"

flagged=0
NL='
'
while IFS="$CTX_TAB" read -r -d '' kind now prev b f; do
  delta=$(( now - prev ))
  if [ "$now" -eq 0 ]; then
    status="deleted (freed $prev)"
  elif [ "$now" -gt "$b" ]; then
    status="OVER by $(( now - b ))"
    flagged=1
  elif ctx_near_budget "$now" "$b" "$PROXIMITY_PCT"; then
    # The headroom figure was always printed here; what was missing is that
    # nothing said 1 was different from 4000. Both read "ok" (#273).
    status="NEAR ($(( b - now )) headroom)"
  else
    status="ok ($(( b - now )) headroom)"
  fi
  # printf %+d needs a signed integer; 0 renders as +0, which reads fine.
  # A newline or tab in the name is shown escaped, so the row stays one line.
  shown="${f//$NL/\\n}"
  shown="${shown//$CTX_TAB/\\t}"
  printf '%-34s %9s %+9d %9s  %s\n' "$shown" "$now" "$delta" "$b" "$status"
done <"$TMP/rows"

if [ "$flagged" -eq 1 ]; then
  cat <<'NOTE'

An over-budget policy file is paid on every invocation. If this branch added to
it, consider whether the addition belongs in a docs/ reference doc linked from
the Detail Docs index — the curating-context skill does that classification.
NOTE
fi

echo ""
echo "(offline estimate. For an authoritative count and a full section census,"
echo " run curating-context's measure-context.sh --exact.)"
