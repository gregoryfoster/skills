#!/usr/bin/env bash
# merge-token-counts.sh — per-row newest-wins merge driver for the per-file
# token calibration, .skills/context-token-counts (#237).
#
# Git invokes this through `merge.context-counts.driver` when both sides of a
# merge or rebase changed the counts file. install-cadence.sh wires all three
# legs: the `merge=context-counts` attribute in .gitattributes, this command in
# the clone's config, and the same definition inside the cadence workflow's
# commit step (config is not versioned, so each clone and each runner needs
# its own — #192).
set -euo pipefail

usage() {
  cat <<'USAGE'
merge-token-counts.sh — per-row newest-wins merge driver for
.skills/context-token-counts (gregoryfoster/skills#237)

Usage (as git invokes it, per the config install-cadence.sh writes):
  merge-token-counts.sh <ancestor> <current> <other> [<path>]

  <ancestor>/<current>/<other> are the temp files git substitutes for
  %O/%A/%B; the merged result is left in <current> and exit 0 reports a
  successful merge, exactly the contract of gitattributes(5). <path> (%P) is
  only for diagnostics.

Why not merge=ours:
  The file is keyed rows — `<bytes> <tokens> <path>` — and `ours` keeps the
  side of whoever RUNS the merge, which is unrelated to which side measured
  more recently. The weekly cadence only ever pushes to the default branch,
  so it was structurally always the side that lost: merging origin/main back
  onto a branch silently reverted the week's fresh measurement, and nothing
  went red because the file is a cache (gregoryfoster/skills#237).

What it does instead, per row:
  - changed on one side only: that side wins, deletions included — ordinary
    three-way, no arbitration needed;
  - changed on both sides: keep the row whose <bytes> matches the file the
    merge produces. The row describing the file that exists is a
    measurement; the other describes a file nobody has;
  - matching neither (the file moved on since both measurements, or is
    gone): keep the current side's row — exactly what `merge=ours` did — and
    the estimators' drift fallback plus the next --exact run absorb it.

  The file the merge produces is known where only the other side changed it:
  then it is the other side's blob (gregoryfoster/skills#767). The other
  side is found from what git exposes while a driver runs: GITHEAD_<oid> for
  a merge or pull, the last pick in rebase-merge/done for a rebase,
  REBASE_HEAD for rebase --apply, the first line of sequencer/todo for a
  cherry-pick or revert of several commits, each checked against the three
  inputs before it is believed.
  Otherwise the file is read from the working tree, which already holds the
  result when the other side left the path alone, and the current side's
  file when both changed it (content-merged: no row can match, so the
  current side's row stays, an anchor the estimators rescale). A
  cherry-pick or revert of ONE commit names no other side, so it always
  reads the tree: such a pick that changed the file keeps the current side's
  row. Git 2.43's
  `-s recursive` and `rebase --apply` have already written the other side's
  file to the tree by then; `ort`, the default, has not.

  The header comes from the current side and rows are re-sorted by path
  under LC_ALL=C, the shape measure-context.sh writes, so a merged file and
  a regenerated one diff clean.

Exit codes:
  0  merged; the result replaced <current>
  1  usage error, or the merge could not be written — git records a
     conflict, which is loud, never a silent revert
USAGE
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
esac

if [ "$#" -lt 3 ]; then
  echo "ERROR expected <ancestor> <current> <other>, got $#" >&2
  usage >&2
  exit 1
fi

ANCESTOR="$1"
CURRENT="$2"
OTHER="$3"
MERGED_PATH="${4:-.skills/context-token-counts}"

for f in "$ANCESTOR" "$CURRENT" "$OTHER"; do
  [ -f "$f" ] || { echo "ERROR $MERGED_PATH: no such merge input: $f" >&2; exit 1; }
done

# Row paths are repo-root-relative, and git runs merge drivers from the top of
# the working tree — but resolve the top explicitly rather than trusting the
# cwd, the same defensiveness every git-adjacent script here carries (#189).
TOP="$(git rev-parse --show-toplevel 2>/dev/null)" || TOP="$PWD"
GD="$(git rev-parse --absolute-git-dir 2>/dev/null)" || GD=""

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Every path either side names. A row must never point outside the tree.
awk '/^[[:space:]]*#/ || NF < 3 { next }
     { p = $3; for (i = 4; i <= NF; i++) p = p " " $i; print p }' \
  "$CURRENT" "$OTHER" | LC_ALL=C sort -u |
while IFS= read -r p; do
  case "$p" in
    /*|../*|*/../*) continue ;;
  esac
  printf '%s\n' "$p"
done >"$TMP/paths"

# --- the other side of this merge (#767) -------------------------------------
#
# The arbiter is the file the merge PRODUCES, and the working tree is not it:
# git's default `ort` merge runs every content merge, drivers included, in
# memory and writes the tree afterwards, so while this runs the tree still
# holds the current side's files. Where only the other side changed a file,
# the result is the other side's blob, and its size is known from git.
#
# Git hands a driver no commit, and none of MERGE_HEAD, CHERRY_PICK_HEAD or
# (for the merge backend) REBASE_HEAD exists yet when it runs. What does
# [measured, git 2.43.0 and 2.54.0]:
#   - a merge or pull, any strategy: GITHEAD_<oid> in the environment, one per
#     merged head; the base is their one merge base;
#   - a rebase (merge backend, also `pull --rebase`): the last line of
#     rebase-merge/done names the commit being picked; the base is its parent;
#   - `rebase --apply`: REBASE_HEAD, with rebase-apply/ present;
#   - a cherry-pick or revert of several commits: the first line of
#     sequencer/todo, `pick <oid>` (base its parent) or `revert <oid>` (the
#     other side is its parent, the base the commit) (skills CR 4267).
# A cherry-pick or revert of one commit exposes nothing, and %S/%X/%Y are
# passed literally before git 2.44, so those keep the working-tree read below.
#
# A candidate is believed only if the counts file at HEAD, at it and at the
# base hashes to the %A, %B and %O git handed over. That refuses an inherited
# GITHEAD, a criss-cross merge's virtual base and anything else that names a
# different merge, and every refusal falls back to the working-tree read.
oid_of() { git rev-parse -q --verify "$1^{commit}" 2>/dev/null || true; }
blob_at() { git rev-parse -q --verify "$1:$MERGED_PATH" 2>/dev/null || echo none; }
hash_of() { git hash-object --no-filters -- "$1" 2>/dev/null || echo unhashable; }

H_CUR="$(hash_of "$CURRENT")"
H_OTH="$(hash_of "$OTHER")"
H_ANC="$(hash_of "$ANCESTOR")"
SIDE_HEAD="$(oid_of HEAD)"
SIDE_OTHER=""
SIDE_BASE=""

# A side without the counts file hands the driver an empty input, which
# hashes to the empty blob: an add/add, where the base has no counts file
# (skills CR 4266).
EMPTY_BLOB="$(git hash-object --no-filters --stdin </dev/null 2>/dev/null || echo unhashable)"
blob_or_empty() {
  local b
  b="$(blob_at "$1")"
  [ "$b" != none ] || b="$EMPTY_BLOB"
  printf '%s\n' "$b"
}

# Takes a candidate other commit and its base; keeps them if they verify.
try_side() {
  local other="$1" base="$2"
  [ -n "$SIDE_HEAD" ] && [ -n "$other" ] && [ -n "$base" ] || return 1
  [ "$(blob_or_empty "$SIDE_HEAD")" = "$H_CUR" ] || return 1
  [ "$(blob_or_empty "$other")" = "$H_OTH" ] || return 1
  [ "$(blob_or_empty "$base")" = "$H_ANC" ] || return 1
  SIDE_OTHER="$other"
  SIDE_BASE="$base"
}

find_side() {
  local heads n other bases cmd a b last
  heads="$(compgen -A export GITHEAD_ || true)"
  n="$(printf '%s' "$heads" | grep -c . || true)"
  if [ "$n" = 1 ]; then
    other="$(oid_of "${heads#GITHEAD_}")"
    if [ -n "$other" ] && [ -n "$SIDE_HEAD" ]; then
      bases="$(git merge-base --all "$SIDE_HEAD" "$other" 2>/dev/null || true)"
      case "$bases" in
        *[!0-9a-f]*|'') ;;   # none, or several (a newline): no single base
        *) try_side "$other" "$bases" && return 0 ;;
      esac
    fi
  fi
  if [ -n "$GD" ] && [ -s "$GD/rebase-merge/done" ]; then
    last="$(tail -n 1 "$GD/rebase-merge/done")"
    read -r cmd a b _ <<<"$last" || true
    case "${a:-}" in -*) a="${b:-}" ;; esac   # fixup -C <oid>
    case "${cmd:-}" in
      pick|p|reword|r|edit|e|fixup|f|squash|s)
        other="$(oid_of "${a:-}")"
        [ -z "$other" ] || { try_side "$other" "$(oid_of "$other^")" && return 0; } ;;
    esac
  fi
  if [ -n "$GD" ] && [ -s "$GD/sequencer/todo" ]; then
    read -r cmd a _ <"$GD/sequencer/todo" || true
    other="$(oid_of "${a:-}")"
    if [ -n "$other" ]; then
      case "${cmd:-}" in
        pick|p)   try_side "$other" "$(oid_of "$other^")" && return 0 ;;
        revert)   try_side "$(oid_of "$other^")" "$other" && return 0 ;;
      esac
    fi
  fi
  if [ -n "$GD" ] && [ -d "$GD/rebase-apply" ]; then
    other="$(oid_of REBASE_HEAD)"
    [ -z "$other" ] || { try_side "$other" "$(oid_of "$other^")" && return 0; }
  fi
  return 1
}
find_side || true

# One line per path: "<oid> <size>" for a blob, "missing" otherwise, so the
# three listings stay aligned with $TMP/paths. Batched: one git per commit.
listing() {
  sed "s|^|$1:|" "$TMP/paths" |
    git cat-file --batch-check='%(objectname) %(objecttype) %(objectsize)' |
    while IFS= read -r line; do
      case "$line" in
        *' missing'|*' ambiguous') echo missing ;;
        *' blob '*) printf '%s %s\n' "${line%% *}" "${line##* }" ;;
        *) printf '%s -1\n' "${line%% *}" ;;   # a tree or a gitlink: no size
      esac
    done
}
if [ -n "$SIDE_OTHER" ] && [ -s "$TMP/paths" ]; then
  listing "$SIDE_BASE" >"$TMP/at.base"
  listing "$SIDE_HEAD" >"$TMP/at.head"
  listing "$SIDE_OTHER" >"$TMP/at.other"
else
  : >"$TMP/at.base"; : >"$TMP/at.head"; : >"$TMP/at.other"
fi

# The size each path will have after the merge, for the arbitration below:
# the other side's blob when only the other side changed it (-1 if it deleted
# it), else the file as it stands in the tree, -1 when it does not exist —
# which is the result itself when the path is unchanged on the other side,
# the current side's file when both changed it (content-merged, so no row
# can match), and today's reading when no other side was found. Computed
# here in shell so the awk below never shells out — quoting a path into a
# `cmd | getline` is the embedded escaping #171 exists to warn about.
while IFS= read -r p; do
  at_b="" at_h="" at_o=""
  if [ -n "$SIDE_OTHER" ]; then
    IFS= read -r at_b <&3 || true
    IFS= read -r at_h <&4 || true
    IFS= read -r at_o <&5 || true
  fi
  if [ -n "$SIDE_OTHER" ] && [ "${at_b%% *}" = "${at_h%% *}" ] \
      && [ "${at_h%% *}" != "${at_o%% *}" ]; then
    case "$at_o" in
      missing) sz="-1" ;;
      *) sz="${at_o##* }" ;;
    esac
  elif [ -f "$TOP/$p" ]; then
    sz="$(wc -c <"$TOP/$p")"
    sz="${sz//[^0-9]/}"           # BSD wc pads with spaces
  else
    sz="-1"
  fi
  printf '%s %s\n' "${sz:--1}" "$p"
done <"$TMP/paths" 3<"$TMP/at.base" 4<"$TMP/at.head" 5<"$TMP/at.other" \
  >"$TMP/sizes"

{
  # The header travels with the current side; a merge must not invent one.
  grep '^[[:space:]]*#' "$CURRENT" \
    || grep '^[[:space:]]*#' "$OTHER" \
    || true
  awk -v anc="$ANCESTOR" -v cur="$CURRENT" -v oth="$OTHER" \
      -v sizes="$TMP/sizes" '
    function trim(s) {
      sub(/^[ \t]+/, "", s); sub(/[ \t\r]+$/, "", s); return s
    }
    # The path is fields 3..NF, not field 3: a markdown file may legitimately
    # have a space in its name, the same rule the writer in measure-context.sh
    # applies when it merges scopes.
    function keyof(line,   n, f, p, i) {
      n = split(line, f, /[ \t]+/)
      if (n < 3) return ""
      p = f[3]
      for (i = 4; i <= n; i++) p = p " " f[i]
      return p
    }
    function bytesof(line,   f) {
      split(line, f, /[ \t]+/)
      return f[1] + 0
    }
    function load(file, row, order,   line, k, n) {
      n = 0
      while ((getline line < file) > 0) {
        line = trim(line)
        if (line == "" || line ~ /^#/) continue
        k = keyof(line)
        if (k == "") continue
        if (!(k in row)) order[++n] = k
        row[k] = line
      }
      close(file)
      return n
    }
    function disksize(p) {
      return (p in dsz) ? dsz[p] : -1
    }
    function emit(k,   a, b, o, d) {
      a = (k in A) ? A[k] : ""
      b = (k in B) ? B[k] : ""
      o = (k in O) ? O[k] : ""
      # Ordinary three-way first: a row only one side touched needs no
      # arbitration, and a deletion is a change like any other.
      if (a == b) { if (a != "") print a; return }
      if (b == o) { if (a != "") print a; return }
      if (a == o) { if (b != "") print b; return }
      # A genuine collision: both sides re-measured. The size the merge
      # leaves (sizes, above) is the arbiter — the row whose bytes match the
      # file that will exist IS the measurement.
      d = disksize(k)
      if (a != "" && bytesof(a) == d) { print a; return }
      if (b != "" && bytesof(b) == d) { print b; return }
      # Matching neither: keep the current side, which is what merge=ours
      # did. The estimators detect the drift and fall back to the ratio, and
      # the next --exact run recomputes the row.
      if (a != "") print a
    }
    BEGIN {
      while ((getline line < sizes) > 0) {
        sz = line; sub(/ .*/, "", sz)
        p = line;  sub(/^[^ ]+ /, "", p)
        dsz[p] = sz + 0
      }
      close(sizes)
      na = load(cur, A, AO)
      nb = load(oth, B, BO)
      load(anc, O, OO)
      for (i = 1; i <= na; i++) { k = AO[i]; seen[k] = 1; emit(k) }
      for (i = 1; i <= nb; i++) {
        k = BO[i]
        if (!(k in seen)) { seen[k] = 1; emit(k) }
      }
      # A row both sides deleted needs no visit, and an ancestor-only key
      # would emit nothing — so the ancestor list is never walked.
    }
  ' </dev/null | LC_ALL=C sort -k3
} >"$TMP/merged"

mv -f "$TMP/merged" "$CURRENT"
