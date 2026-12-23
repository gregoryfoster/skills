#!/usr/bin/env bash
# check-seams.sh — find the cross-reference seams a curation run leaves behind.
#
# prove-no-loss.sh proves moved content ARRIVED. Nothing before this proved the
# rest of the surface still DESCRIBES where it went. On the first cohort adoption
# (observo, their #412) a clean run — 0 dead links, 0 orphans, no-loss ok —
# shipped ten review findings, every one created by the curation itself: a doc
# whose header said its own contents lived in AGENTS.md, prose sending readers to
# a section that had moved into the very file they were reading, and duplicate
# command blocks appended next to the canonical ones. All were invisible to
# links.dead, because a resolvable link to the wrong content is not dead.
#
# A seam is REPORTED, not auto-fixed: a reference to the policy file is often
# legitimate. The count still matters — it goes onto the ledger row (--seams on
# record-telemetry.sh) so a skill change that claims to reduce this class is
# visible to the validation gate that judges it.
set -euo pipefail

usage() {
  cat <<'USAGE'
check-seams.sh — Phase 6.5: sweep the live surface for stale cross-references

Usage:
  check-seams.sh [options]

Options:
  --base REF       Revision holding the pre-curation policy file. Default: HEAD.
                   Use the branch point when the curation spans several commits.
  --base-ledger PATH
                   Take the base from the newest row in the telemetry ledger
                   PATH that carries a `repo_commit`, so the sweep spans the
                   interval since the last recorded measurement. This is what
                   the scheduled cadence passes, and it exists because `--base
                   HEAD` on a clean checkout compares the policy file against
                   itself: the diff is empty, so the moved-title class — the
                   only one that needs a base — was structurally zero in every
                   scheduled run, forever (#169).
                   Mutually exclusive with --base; naming a revision by hand is
                   how you override this deliberately.
                   NO PREDECESSOR is defined rather than fallen into: with no
                   ledger, no rows, or no row carrying a `repo_commit`, the base
                   is HEAD, the report SAYS the interval is empty, and the
                   base-dependent classes contribute nothing that run. A commit
                   that is not in this repo's history — a rewrite, a shallow
                   clone — falls back the same way with a WARN naming it.
  --file PATH      The file whose departed section titles are swept for, and
                   whose name the back-reference classes look for. Default:
                   AGENTS.md, else CLAUDE.md.

                   Not only the policy file. Point it at a REFERENCE DOC and it
                   is the right tool for a doc split, exactly as it is on
                   prove-no-loss.sh: `--file docs/API.md` sweeps for the titles
                   that left THAT doc, which is the check a split needs and the
                   policy file cannot give — a doc-to-doc split moves nothing
                   out of AGENTS.md, so the moved-title class is structurally
                   empty in a policy-file run and the sweep reports 0 while six
                   headings changed home (#191). Run it once per doc split, in
                   ADDITION to the policy-file run, and sum the counts.
                   It must exist at --base as a regular file, and need NOT
                   still exist now: a split may delete its source, and with no
                   file to read nothing is left inline, so every base title
                   counts as moved. Autodetection still requires a live file —
                   a repo with no policy file is a usage error.
  --docs-dir DIR   Reference-doc root. Default: CONTEXT_DOCS_DIR, then
                   .skills/context-docs-dir, then docs.
  --no-source      Skip the source classes below. For a repo whose tracked
                   source legitimately names the policy file everywhere — a
                   tooling repo, say — where the sweep is all noise. The report
                   says when the sweep ran with this on, so a clean exit never
                   silently means "not looked at". A group entry (below) keeps
                   the moved-title class and the rest of the tree swept.
  --ack-file PATH  Acknowledgement file. Default: .skills/context-seams-ok.
                   One entry per line, two forms:
                     CONTENT            substring of "<class> <path> <line>"
                     PATH :: CONTENT    both halves matched independently — use
                                        this to pin an entry to one file, since
                                        path-then-content as one substring only
                                        works when the content starts its line
                   A matched hit is reported under acknowledged, excluded from
                   the count, and does not trip exit 3. Lines STARTING with #
                   are comments;
                   a # anywhere else is part of the pattern, because
                   provenance-heading hits contain issue numbers and stripping
                   inline comments silently broadened exactly those entries.
                   Substrings match content rather than line numbers, so edits
                   elsewhere in a file do not invalidate an entry — and an
                   entry stops matching the moment the line it acknowledged
                   changes, which is exactly when it should be re-judged.
                   One entry per judged line: the report charges each hit to
                   the first pattern that matched and WARNs on any pattern
                   covering more than 3 hits or more than one file.

                   One exception, for source that is ABOUT policy files — a
                   test suite whose fixtures name AGENTS.md hundreds of times
                   (#321). A GROUP entry acknowledges every source-back-reference
                   under a path prefix, for one swept file, and never expires:
                     @mentions SWEPT-FILE PATH-PREFIX :: REASON
                   PATH-PREFIX matches whole path segments: `tests` never
                   reaches `tests-data/`. It covers no other class, and it DECLINES a line that also
                   names content that moved — a title that left SWEPT-FILE, or
                   a surviving section a body line left — so that line is
                   reported for judgement as usual. The report prints each
                   group's hit count and reason; a line-scoped entry is tried
                   first. The reason is required; a malformed entry exits 1.

                   Entries may be stamped as a group, with the grammar
                   prove-no-loss.sh reads (#579):
                     # @run base=<sha> file=<target>   either key, or both
                     # @run end                        back to unstamped
                   file= consults the group only on a sweep of that target;
                   base= only on a sweep from that commit or an ancestor of
                   it, which spans the run that judged it — on any other, the
                   group is HISTORICAL: listed, not consulted, never stale.
                   A malformed header is warned about and closes the group.
                   @mentions lines are untouched. An unused entry whose class
                   did not run this sweep — moved-title with nothing moved, a
                   source class with the source sweep shut — is DORMANT, not
                   stale. The class is known from a plain entry that starts
                   with it, or a PATH :: entry whose PATH is neither markdown
                   nor under the docs root, and is part of no doc's path or
                   the policy file's (`RUNBOOK ::` can hit docs/RUNBOOK.md).

                   This file is shared by every --file target, and a sweep
                   reads one. So an unused entry is said to have matched
                   NOTHING, and to be pruned, only when its text has gone from
                   every live file it can reach, or the file has gone, or was
                   archived. One naming files the sweep did not read is counted
                   as NOT COVERED. One whose text is still in a file it read was
                   judged for another target, and is listed to check there
                   first. A DUPLICATE of an earlier entry, and one REDUNDANT
                   because it covers only journal lines (below), are listed as
                   that (#836).
  -h, --help       Show this help and exit 0.

What it reports, in four classes:

  back-references  Every mention of THIS run's policy filename — whatever
                   --file named, or both AGENTS.md and CLAUDE.md when
                   autodetecting — inside a live reference doc. A doc that says
                   "see AGENTS.md for X" is wrong the moment X moves, and the run
                   that moved X is the run reading this report. Each hit needs a
                   human decision; a mention is not automatically wrong.

  moved-title refs Prose or link references, anywhere in the live surface, to
                   the title of a section that LEFT the policy file since
                   --base. These are the highest-confidence seams: something
                   still points at a home that no longer exists. A title of two
                   or more space-separated words (and 8+ characters) is matched
                   anywhere; a generic one — People, Organizations, or a
                   hyphenated name like co-broker — only on a line that
                   points somewhere, meaning a §, a markdown link, or a .md
                   filename, because otherwise it matches every ordinary use of
                   the word. The report names the titles swept that way.

  heading defects  Within each live doc: duplicate normalised headings (the
                   destination already covered the topic and the demotion
                   appended a second copy), and headings carrying provenance —
                   "from AGENTS.md" or an issue number — which ages into noise
                   and bakes the run into permanent anchor slugs.

  source refs      The same two reference shapes — the policy filename, and a
                   moved title — in tracked source OUTSIDE the docs tree, as
                   their own classes (source-back-reference, source-moved-title)
                   so they do not drown the doc classes. Docstrings ship inside
                   wheels: a consumer reading one in site-packages is pointed at
                   a policy file they do not have. One adoption run left 16 such
                   references across 13 files and this sweep reported none of
                   them while fixing one it stumbled on — worse than missing all
                   of them, since the clean exit reads as "swept". Seven of the
                   sixteen named the section title and not the filename, so a
                   filename grep alone finds nine — which is why the moved-title
                   set is swept here too, and why it had to be tightened first.
                   Do NOT fix a hit by repointing it at a bare docs/ path:
                   that has no valid resolution from an installed wheel and can
                   silently resolve to a different repo's file in a sibling
                   checkout. Qualify it — `<distribution> docs/<FILE>.md`.

                   Swept only when CONTENT left the policy file since --base,
                   because that is what makes a source mention stale; a script
                   that reads the policy file names it legitimately, and sweeping
                   unconditionally buries the class in hundreds of those. Two
                   things count as content leaving: a section title that is gone,
                   and a body line that is gone from the policy file and present
                   under --docs-dir — counted at 24+ characters, 8+ inside a
                   fence, so a coincidence between two short lines cannot open
                   the sweep. The second is a DEMOTION out of a section
                   that survives — the commonest shape there is, and invisible to
                   a title check, which skipped 157 source files while reporting
                   that nothing had left (#272). It turns on the filename half
                   only: a title that never moved has nothing pointing at a home
                   that no longer exists. The report states its coverage either
                   way, and names which of the two triggered it. Tracked
                   files only (git ls-files, so the repo's ignore rules apply),
                   skipping *.md, the docs tree, .skills, archival subtrees, and
                   anything binary or over 500 KB.

Sections whose titles still exist in the policy file are not reported as moved.

A DATED JOURNAL is not counted for two of these. In a doc under
process-log/<4-digit year>/, back-references and provenance headings are left
out of both counts, and the report says how many: an entry records what a file
said that day, so neither can go stale (#838). Moved-title and duplicate-heading
hits there are still reported. A journal kept at any other path is swept like
any live doc, as is the root index, process-log.md.

WHAT THE BASE CHANGES, and what it does not: back-references and the heading
defects are read off the live surface and are a STANDING count, the same under
any base. moved-title, and the source classes, are scoped to what left the
policy file since --base — an INTERVAL count. `seams` is the sum, so it is
never purely an accrual, and widening the base widens only half of it.

The report goes to stdout in full. The last four lines are machine-readable:

  seam_interval: empty | <REF>..worktree
  seam_base: <REF>
  seams_acked: <M>
  seams: <N>

The two counts are what `record-telemetry.sh --seams N --seams-acked M` records
after the hits have been resolved or judged legitimate (re-run to confirm them).
`seam_base` is the revision they were measured from — not recorded, because the
row already carries `repo_commit` and the previous row's is where this one
started. `seam_interval` says whether that base spans anything: `empty` is a
first run, a ledger with no `repo_commit`, or the rewrite fallback, and in all
three the base-dependent classes contributed nothing. `seam_base: HEAD` alone
cannot tell those apart from a deliberate `--base HEAD`.

The counts are matched by anchored PREFIX (`^seams:`, `^seams_acked:`), not by
offset from the end — the cadence template's three copies all use `sed -n
's/^seams: \([0-9]*\)$/\1/p' | tail -1`. Keep the prefixes stable; adding a line
above them is safe.

A hit judged LEGITIMATE goes in the acknowledgement file, not in the bin: a
reference to the policy file is often correct navigation, and deleting it to
zero the count is the same mistake as optimising tokens_live — the metric
improves while the surface gets worse. The number to watch across runs is the
DELTA, not the absolute; a stable acknowledged set with 0 new hits is the
healthy steady state.

Known noise: renaming a section flags prose that still uses the old title —
which is real rename fallout worth seeing — and can flag nothing else, because
a successor heading that merely contains the old title is skipped.

Exit codes:
  0  no unacknowledged seams
  1  usage error, a malformed @mentions entry, or no policy file found
  2  infrastructure failure (base revision unreadable, python3 missing)
  3  one or more NEW seams to review — judge each: fix what lies, acknowledge
     what is legitimate, re-run
USAGE
}

BASE="HEAD"
BASE_SET=0
BASE_LEDGER=""
POLICY=""
DOCS_DIR=""
ACK_FILE=".skills/context-seams-ok"
SWEEP_SOURCE=1

while [ $# -gt 0 ]; do
  case "$1" in
    --base) BASE="${2:?--base needs a revision}"; BASE_SET=1; shift 2 ;;
    --base-ledger) BASE_LEDGER="${2:?--base-ledger needs a path}"; shift 2 ;;
    --file) POLICY="${2:?--file needs a path}"; shift 2 ;;
    --docs-dir) DOCS_DIR="${2:?--docs-dir needs a path}"; shift 2 ;;
    --no-source) SWEEP_SOURCE=0; shift ;;
    --ack-file) ACK_FILE="${2:?--ack-file needs a path}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1" >&2; usage >&2; exit 1 ;;
  esac
done

# Refused rather than ranked. A precedence rule here would be invisible at the
# call site: whichever of the two lost, the sweep would still print a report and
# a count, and the reader would have no way to tell which interval it covered.
if [ -n "$BASE_LEDGER" ] && [ "$BASE_SET" -eq 1 ]; then
  echo "ERROR --base and --base-ledger are mutually exclusive: one names the" >&2
  echo "      interval start, the other reads it from the ledger. Pick one." >&2
  exit 1
fi

# What `seam_base` alone cannot say. Set after parsing, so it reflects the base
# the caller actually chose. Without --base-ledger the caller named the revision
# and the interval is whatever they meant by it; only the ledger path can report
# `empty` on their behalf, and it overrides this below.
SEAM_INTERVAL="$BASE..worktree"

command -v python3 >/dev/null 2>&1 || { echo "ERROR python3 is required" >&2; exit 2; }

# --- shared library -------------------------------------------------------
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
# C-runs-when-A-is-true is the intent: both tests must hold, and either one
# failing means the same thing — no library, no measurement, exit 2.
# shellcheck disable=SC2015
[ -n "$_libdir" ] && [ -f "$_libdir/_context-lib.sh" ] || {
  echo "ERROR _context-lib.sh not found next to $_self" >&2; exit 2; }
# shellcheck source=_context-lib.sh
. "$_libdir/_context-lib.sh"

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "ERROR not inside a git repository" >&2; exit 2; }
cd "$ROOT" || { echo "ERROR cannot cd to $ROOT" >&2; exit 2; }

# --- the interval this sweep spans ----------------------------------------
# Paths are resolved from the repo root, like every other path option here.
#
# The ledger records one repo_commit per measurement, so the newest one is the
# state of the tree the last row described — the start of the interval this run
# closes. Read newest-wins over the whole file rather than matched to `file`:
# the commit is a property of the REPO, and "since this repo was last measured"
# is the interval, whichever policy file that measurement named.
if [ -n "$BASE_LEDGER" ]; then
  LAST_COMMIT=""
  if [ -f "$BASE_LEDGER" ]; then
    LAST_COMMIT="$(python3 - "$BASE_LEDGER" <<'PY'
import json
import sys

found = ""
# A malformed line is skipped, never fatal: the ledger is append-only and a
# half-written row from an interrupted run must not blind every future sweep.
with open(sys.argv[1], encoding="utf-8", errors="replace") as fh:
    for line in fh:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            commit = row.get("repo_commit")
            if isinstance(commit, str) and commit.strip():
                found = commit.strip()
print(found)
PY
)" || LAST_COMMIT=""
  fi
  # Set alongside BASE and printed as its own machine-readable line: `empty`
  # or `<base>..worktree`. `seam_base: HEAD` alone cannot distinguish a
  # deliberate --base HEAD from a first run from the rewrite fallback, and the
  # interval a count covers is the one thing a reader of a row of counts needs.
  SEAM_INTERVAL="empty"
  BASE_WARN=""
  if [ ! -f "$BASE_LEDGER" ]; then
    # Distinct from "a ledger with no repo_commit anywhere". A missing ledger in
    # a repo that should have one is a setup error to fix today; a ledger whose
    # rows predate the field is the expected one-week transition that fixes
    # itself. Collapsing them costs the operator the difference.
    BASE="HEAD"
    BASE_NOTE="note: no ledger at $BASE_LEDGER, so this run has no predecessor. The interval is EMPTY: moved-title and the source classes cannot contribute, and the count below is the standing surface only. If this repo is supposed to be recording telemetry, that absence is the finding."
  elif [ -z "$LAST_COMMIT" ]; then
    # Defined, not fallen into. HEAD is the same revision the working tree is
    # on, so the interval is EMPTY — which is the truth about a first run, and
    # the report has to say it rather than present a standing count as a week's
    # accrual. The row this sweep feeds carries its repo_commit, so the next
    # run has a real interval.
    BASE="HEAD"
    BASE_NOTE="note: no row in $BASE_LEDGER carries a repo_commit, so this run has no predecessor. The interval is EMPTY: moved-title and the source classes cannot contribute, and the count below is the standing surface only. The row this run feeds records its commit, so the next sweep spans a real interval."
  elif git rev-parse --verify --quiet "$LAST_COMMIT^{commit}" >/dev/null 2>&1; then
    BASE="$LAST_COMMIT"
    SEAM_INTERVAL="$LAST_COMMIT..worktree"
    BASE_NOTE="note: sweeping the interval since the last recorded measurement ($LAST_COMMIT, from $BASE_LEDGER)."
  else
    # Loudly, because the silent version is permanent: a rewritten history
    # zeroes the base-dependent classes every week thereafter and the count
    # keeps looking healthy.
    #
    # To STDERR, unlike the two `note:` cases. Every other diagnostic in this
    # script goes there, and this is the one condition worth a monitor: a
    # consumer that greps stderr for WARN would otherwise never see the failure
    # that keeps reporting healthy-looking counts forever.
    BASE="HEAD"
    BASE_WARN="WARN the last recorded measurement names commit $LAST_COMMIT, which is not in this repo's history — a rewrite, or a shallow clone. Falling back to HEAD, so the interval is EMPTY this run and moved-title cannot contribute."
    BASE_NOTE="note: the interval is EMPTY this run — see the WARN on stderr."
  fi
  # An `if`, not `[ -n … ] && printf`. Under `set -e` an AND-list whose first
  # element fails is the shape #181 is a sweep for, and a gate script is the
  # last place to rely on remembering which half errexit exempts.
  if [ -n "$BASE_WARN" ]; then
    printf '%s\n' "$BASE_WARN" >&2
  fi
  printf '%s\n' "$BASE_NOTE"
fi

# Autodetection needs a LIVE file — a repo with no policy file is a usage error,
# and guessing at a name that is not there would sweep for the titles of nothing.
# A file named EXPLICITLY need not still exist: a doc split deletes its source by
# construction, and that is the run this option is most needed on. Requiring it
# live made `--file docs/RUNBOOKS.md` on the very split it was meant to sweep
# exit 1 with "no policy file found" — so the documented way to catch a doc-to-doc
# split could not be run on half the splits that produce one (#191). What must
# exist is the file at --base, which the `git show` below is already the check
# for, with an error naming the revision.
if [ -z "$POLICY" ]; then
  for f in AGENTS.md CLAUDE.md; do
    [ -f "$f" ] && { POLICY="$f"; break; }
  done
  [ -n "$POLICY" ] || {
    echo "ERROR no policy file found (looked for AGENTS.md, CLAUDE.md)" >&2; exit 1; }
fi

DOCS_DIR="$(ctx_docs_dir "$ROOT" "$DOCS_DIR")"

TMP="$(mktemp -d)" || { echo "ERROR mktemp failed" >&2; exit 2; }
trap 'rm -rf "$TMP"' EXIT

# The policy file as it was before the run. Resolve a symlinked policy path the
# same way every other script does — `git show BASE:CLAUDE.md` returns the link
# target string, not the file.
REL="$(ctx_resolve_rel "$ROOT" "$POLICY")"
[ -n "$REL" ] || REL="$POLICY"
if ! git show "$BASE:$REL" >"$TMP/base_policy" 2>"$TMP/git.err"; then
  echo "ERROR cannot read $REL at $BASE: $(tr -d '\n' <"$TMP/git.err")" >&2
  exit 2
fi
# The base this sweep actually used — explicit, ledger-derived, or the HEAD
# fallback — as a full commit, for `# @run base=` groups in the ack file (#579).
BASE_SHA="$(git rev-parse --verify --quiet "$BASE^{commit}" 2>/dev/null)" || BASE_SHA=""

# Said out loud, the way prove-no-loss.sh says it. "every title moved" is the
# truth about a split that deleted its source, and it is indistinguishable in
# the report from a file that was emptied in place — the two want different
# review, and only this line tells them apart.
if [ ! -f "$REL" ]; then
  echo "note: $REL no longer exists — every section title it had at $BASE counts as moved."
fi

# Live docs: every .md under the docs root, minus archival subtrees. The gate
# scripts use find | sort into a file rather than process substitution — the
# gate-script discipline this repo's STYLE.md requires.
: >"$TMP/docs"
if [ -d "$DOCS_DIR" ]; then
  FIND_RC=0
  find "$DOCS_DIR" -type f -name '*.md' 2>/dev/null | LC_ALL=C sort >"$TMP/docs.all" || FIND_RC=$?
  [ "$FIND_RC" -eq 0 ] || { echo "ERROR find failed under $DOCS_DIR" >&2; exit 2; }
  while IFS= read -r f; do
    ctx_is_archival "$f" || printf '%s\n' "$f" >>"$TMP/docs"
  done <"$TMP/docs.all"
fi

# Tracked source outside the docs tree: the surface the sweep never looked at.
# git ls-files rather than find — it is limited to tracked files and inherits
# the repo's ignore rules for free, so a build tree or a vendored dependency
# cannot flood the report. Markdown is excluded everywhere: the docs classes
# already own the docs tree, and a README naming the policy file is navigation
# rather than a shipped docstring. .skills is excluded because it holds this
# sweep's own acknowledgement file and the telemetry ledger, both of which quote
# the policy filename by design.
: >"$TMP/src"
if [ "$SWEEP_SOURCE" -eq 1 ]; then
  LS_RC=0
  git ls-files -z -- ':!*.md' ':!*.markdown' ':!.skills' ":!$DOCS_DIR" \
    >"$TMP/src.all" 2>"$TMP/ls.err" || LS_RC=$?
  [ "$LS_RC" -eq 0 ] || {
    echo "ERROR git ls-files failed: $(tr -d '\n' <"$TMP/ls.err")" >&2; exit 2; }
  while IFS= read -r -d '' f; do
    [ -n "$f" ] || continue
    ctx_is_archival "$f" || printf '%s\n' "$f" >>"$TMP/src"
  done <"$TMP/src.all"
fi

RC=0
python3 - "$TMP/base_policy" "$REL" "$TMP/docs" "$ACK_FILE" "$TMP/src" \
  "$SWEEP_SOURCE" "$BASE" "$SEAM_INTERVAL" "$DOCS_DIR" "$BASE_SHA" \
  "$CTX_ARCHIVAL" <<'PY' || RC=$?
import os
import re
import subprocess
import sys

(base_policy_path, policy_rel, docs_list, ack_file, src_list,
 sweep_source, base_ref, seam_interval, docs_dir, base_sha,
 archival) = sys.argv[1:12]
base_sha = base_sha.lower()
# The swept file as a `file=` names it, normalised as prove-no-loss.sh
# normalises its own (CR 2378).
run_target = os.path.normpath(policy_rel)

with open(base_policy_path, encoding="utf-8", errors="replace") as fh:
    base_lines = fh.read().splitlines()
# May be gone: --file naming a doc that a split deleted is the case this class
# is most needed on. Nothing stayed inline, so every base title counts as moved
# — which is what the shell already said out loud above.
try:
    with open(policy_rel, encoding="utf-8", errors="replace") as fh:
        now_lines = fh.read().splitlines()
except OSError:
    now_lines = []

docs = [d for d in open(docs_list, encoding="utf-8").read().splitlines() if d]
src = [s for s in open(src_list, encoding="utf-8").read().splitlines() if s]

HEADING = re.compile(r"^(#{2,6})\s+(.*?)\s*$")


def headings(lines):
    return [(m.group(1), m.group(2)) for m in map(HEADING.match, lines) if m]


def norm_title(t):
    """Backticks and trailing punctuation are formatting, not identity."""
    return re.sub(r"[`*_]", "", t).strip().rstrip(".:").lower()


base_titles = {norm_title(t): t for _, t in headings(base_lines)}
now_titles = {norm_title(t) for _, t in headings(now_lines)}
# Titles that LEFT the policy file since base, in two tiers.
#
# A title is swept BARE — matched anywhere in the surface — only when it is
# specific enough to be a pointer rather than a noun: two or more words, and at
# least 8 characters. The character floor alone was the whole filter, and it
# shipped a flood: a doc split into per-resource docs titled People,
# Organizations, Jurisdictions produced 205 moved-title hits, every one a
# verified false positive (an admin breadcrumb, a scope-table row, prose using
# the plural noun), against 55 provenance-heading hits and zero real
# references. `Organizations` is thirteen characters, so raising the floor
# would have changed nothing. Descriptive titles on the same programme produced
# zero false positives, which is why bare matching survives for them — and why
# it must: a source docstring citing "WordPress conventions" and nothing else
# is a seam nothing else can see.
#
# Every OTHER moved title is still swept, but only on a line that POINTS
# somewhere — a §, a markdown link, or a .md filename. A title that moved
# matters where something refers readers to it, and "see docs/X.md § People" is
# exactly the reference this class exists to catch. The three measured false
# positives carry none of those markers.
WORDS = re.compile(r"[0-9a-z]+")
POINTER = re.compile(r"§|\]\(|\.md\b", re.IGNORECASE)
WORD_CHAR = re.compile(r"\w")


def title_pat(orig):
    """A title matched as a WHOLE word, not as a bare substring.

    The pattern was `re.escape(orig)` under IGNORECASE and nothing else, so a
    short generic title matched inside longer words: on the run that filed
    #191, `Fix` claimed `prefix`, `suffix`, `Prefix` and `IMF-fixdate` — nine
    of thirteen moved-title hits were that, against four real ones. The
    generic tier's pointer requirement does not help, because the lines those
    words sit on are exactly the lines that cite a doc.

    Anchored per EDGE rather than with a blanket `\\b`, because `orig` is raw
    heading text and may begin or end with punctuation — a backticked name, a
    flag like `--base`. Against those, `\\b` asserts the OPPOSITE of what is
    wanted (that the neighbour IS a word character) and the title stops
    matching anything at all. A guard is added only where the title's own edge
    is a word character, which is where `\\b` would have been correct.
    """
    pat = re.escape(orig)
    if orig[:1] and WORD_CHAR.match(orig[0]):
        pat = r"(?<!\w)" + pat
    if orig[-1:] and WORD_CHAR.match(orig[-1]):
        pat = pat + r"(?!\w)"
    return re.compile(pat, re.IGNORECASE)


# `if v` drops the EMPTY title. A heading written `## ` with nothing after it
# yields orig == "", whose pattern — `re.escape("")` before, title_pat("") now —
# matches every line in the surface. It lands in the generic tier, so it needs a
# pointer on the line, and then flags every pointer line there is: a report
# nobody can read, from a heading that names nothing and so can have no seam.
# Pre-existing; the tightening in title_pat() is what made it worth saying out
# loud, since that function now promises the pattern is bounded.
moved = {k: v for k, v in base_titles.items() if k not in now_titles and v}


def is_specific(k):
    """The bare tier: two or more words and 8+ characters. ONE definition,
    shared by class 2 and a group's decline, so the two cannot disagree.

    A word is a whitespace-separated token carrying a letter or digit. Counting
    `[0-9a-z]+` runs made `co-broker` two words: a per-host split on
    provisioner swept every host name bare, 263 hits on 200 lines and not one a
    pointer (#568). A hyphenated or slug-like title is one name, so it takes
    the pointer tier. Requiring the letter or digit keeps a lone `—` from
    counting, so no title is promoted that the old count held back."""
    return len(k) >= 8 and sum(1 for w in k.split() if WORDS.search(w)) >= 2


sweepable = {k: v for k, v in moved.items() if is_specific(k)}
generic = {k: v for k, v in moved.items() if k not in sweepable}

# The name this run is sweeping FOR, taken from the target rather than assumed.
# The tuple used to be hardcoded, so `--file skills/x/SKILL.md` still hunted for
# the literal strings below: run against a skill *about* curating AGENTS.md it
# returned 296 hits, every one subject matter and not one a reference to the
# swept file. That is worse than an unswept class, because the only ack entry
# that silences noise at that scale is a blanket pattern in the repo's real seam
# ledger (#138).
#
# Both default names are kept when the target IS one of them, which is every
# autodetected run: the cohort norm is `CLAUDE.md -> ./AGENTS.md`, so a doc
# naming either name back-references the one policy file, and dropping the
# sibling would lose half the class it was written for.
#
# Scoped by WHERE the mention is, because a basename is only unambiguous inside
# the tree that owns it. This repo carries twenty SKILL.md files, so deriving
# the name and stopping there merely traded 296 AGENTS.md hits for 95 SKILL.md
# ones — in other skills' scripts and in tests, none of them about the swept
# file. A bare name resolves to the target from inside the target's own
# directory; from outside it takes a path. A policy file at the repo root owns
# the whole tree, which is every autodetected run, so nothing narrows there.
DEFAULT_POLICY_NAMES = ("AGENTS.md", "CLAUDE.md")
_policy_dir = os.path.dirname(policy_rel)
_policy_name = os.path.basename(policy_rel)
LOCAL_POLICY_NAMES = (DEFAULT_POLICY_NAMES
                      if _policy_name in DEFAULT_POLICY_NAMES
                      else (_policy_name,))
OUTER_POLICY_NAMES = (policy_rel,) if _policy_dir else LOCAL_POLICY_NAMES


def names_policy_file(path, line):
    """Does `line`, read in `path`, name the file this run is sweeping?"""
    local = (not _policy_dir or path == policy_rel
             or path.startswith(_policy_dir + "/"))
    names = LOCAL_POLICY_NAMES if local else OUTER_POLICY_NAMES
    return any(n in line for n in names)


seams = []


def doc_lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read().splitlines()
    except OSError:
        return []


# --- did CONTENT leave the policy file, heading or no heading? -------------
# `moved` answers "did a section TITLE leave", and the source sweep below read
# it as "did content leave". The two come apart on the most ordinary curation
# shape there is: a demotion OUT of a section that survives. Phase 3's class B
# moves a block to docs/<TOPIC>.md and nothing in the rubric says the heading
# goes with it — for a Project Overview or a Bus Conventions it usually must
# NOT, because part of the section is class A. On the run that filed #272 a flow
# diagram and the paragraph above it left `## Project Overview`, the heading
# stayed with the identity line, and the report said "nothing left the policy
# file since --base" while skipping 157 tracked source files on the strength of
# it. A docstring reading "the command -> fact flow is in AGENTS.md § Project
# Overview" is stale the moment that diagram lands in docs/ARCHITECTURE.md, and
# this sweep never looked.
#
# So the gate is RELOCATION, the predicate prove-no-loss.sh already implements:
# a body line present at --base, absent from the policy file now, and present
# under the docs root. Deliberately coarser than that script's, because the
# answer wanted here is one boolean rather than a per-line verdict. A fence
# MARKER is never evidence, because a bare ``` matches almost anything.
#
# A heading is skipped OUTSIDE a fence and nowhere else, which is the asymmetry
# prove-no-loss.sh draws and for the same reason: inside a fence the whole line
# is the code, and a `#` there is a shell comment. Reading one as a heading made
# this predicate blind to the commonest demotion target there is — a command
# block — because its comment line was discarded and its commands fell under the
# prose floor: `## Dev setup` keeping its heading while its ```bash block moved
# to docs/SETUP.md reported "not swept", which is #272 surviving in the shape
# Phase 3 moves most often (CR 1).
#
# The floor is what keeps the coarseness honest in the other direction. A short
# line reappearing in a doc by coincidence would turn the sweep on for nothing,
# and an unconditional source sweep is the outcome the gate exists to avoid:
# this repo alone would report ~180 legitimate mentions. A TIGHTENED line whose
# old wording still stands in a doc does trip it — content did leave the policy
# file, so the sweep running is the defensible call.
#
# Fenced lines get the LOWER floor, because a command is identifying at a length
# no prose fragment is: `uv sync --frozen` is sixteen characters and names one
# thing, where sixteen characters of a sentence name nothing. 8 is borrowed from
# prove-no-loss.sh's WARRANT_MIN_CHARS, which draws the same line for the same
# reason — short enough that matching one line today is luck.
#
# 24 is a JUDGEMENT, and what measurement there is says so rather than the
# reverse. Replayed over this repo's own history at floors 0, 8, 16, 24 and 40,
# every floor returns the same ANSWER: 0 relocations across four intervals that
# curated nothing (HEAD~5, HEAD~10, HEAD~30, 4e6904b~1) and 82-88 across the real
# curation at 88d3a98, where even floor 0 raised no coincidence. So no value in
# that range is distinguishable on the data available, and the number is stated
# as a direction instead of a threshold: above it a prose line carries a whole
# claim, below it sit the fragments a prune deletes outright and the short
# commands two files may legitimately share. Wrong high, the sweep stays shut on
# a real demotion; wrong low, it opens on a coincidence and a tooling repo
# answers with ~500 hits. Only the first failure is silent — which is why the
# fenced floor is the lower one, and why this one is not lower still (CR 3).
#
# Frontmatter is NOT stripped, where prove-no-loss.sh strips it on both sides
# (#136: Phase 7 requires bumping `version`, whose old value then exists
# nowhere). Safe here and only here, because this predicate asks whether a line
# reached the DOCS TREE and a metadata key has no referent there to reach: a
# changed `version:` lands in no reference doc, so it can neither open the sweep
# nor keep it shut. Said out loud because two implementations of one predicate
# are how the next reader fixes the wrong one (CR 8).
RELOC_MIN_CHARS = 24
RELOC_MIN_CHARS_FENCED = 8
# A fence CLOSES on the marker that opened it. Matching either interchangeably
# means a `~~~` inside a ``` block — a gate's own output, a doc showing example
# markdown — flips the state, and the rest of the file is then keyed by the
# fenced rules: headings compared, prose at the lower floor. The same line would
# be keyed differently in two files, which is the one thing a shared walker
# exists to prevent. This was a divergence from the siblings when #272 CR 13
# made it (no false trigger could be produced from the old toggle — the
# destination side applies its own floor and absorbed the case built for it);
# #275 brought prove-no-loss.sh and check-counts.sh to the same close, and the
# constant is pinned identical across the three by test_heredoc_twins.py.
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")


def fence_toggle(line, opener):
    """(the fence opener after LINE, or None outside one; whether LINE is a marker).

    CommonMark's close, as `_sentences.py` reads it (#441): a fence ends only
    on a run of its own character at least as long as the one that opened it,
    with nothing after the run. A ```` fence quoting ``` lines stays open, and
    a backtick run whose info string holds a backtick ("```json``` blocks")
    is an inline span, not a fence that swallows the prose after it.
    """
    m = FENCE.match(line)
    if not m:
        return opener, False
    run, rest = m.group(1), m.group(2)
    if opener is None:
        if run[0] == "`" and "`" in rest:
            return None, False
        return run, True
    if run[0] == opener[0] and len(run) >= len(opener) and not rest.strip():
        return None, True
    return opener, False


LINK_DEPTH = re.compile(r"\]\((?:\.\./)+")
# Any ATX heading, where the module's HEADING deliberately starts at `##` — a
# document title is not a section. Here the range has to be the full one: an H1
# is not body text either, and letting one through would compare a title against
# a destination's title on the one axis this predicate is not about.
ANY_HEADING = re.compile(r"^#{1,6}\s")


# Both directions a move re-aims a link, the pair prove-no-loss.sh carries for
# the same predicate. `../` alone was not enough, and the half that was missing
# is the one a DEMOTION needs: it removes a directory prefix rather than adding
# one, because the target is already inside the directory the content moved into
# — `](docs/KNOBS.md)` in a root policy file becomes `](KNOBS.md)` once the
# bullet lives in docs/INDEX.md. So a demoted LINK LIST was invisible here, every
# line differing by exactly that prefix, which is the shape #137 measured as the
# commonest one (12 `retarget` warrants on one run and nothing else) — and a
# Detail Docs list is what a curation demotes when it runs out of budget (CR 2).
#
# Two prefixes are erasable, not one, for the reason that script gives: the docs
# root as the policy file sees it and as the repo root does, because content
# moves between exactly those two vantage points and a skill curating its own
# surface writes `](references/X.md)` against a `--docs-dir skills/x/references`.
# They are the same string in the canonical shape, so nothing widens there.
#
# The same prefix is erased in the link TEXT, not only in the target, because a
# link whose text spells the path — `- [docs/KNOBS.md](docs/KNOBS.md)` — has it
# rewritten on BOTH sides by a demotion. Erasing one half was the CR 2 residual,
# accepted on the reasoning that other lines in the block would carry the
# relocation; this repo's own Detail Docs convention falsifies that, since every
# line of the list has that shape and the whole block is invisible (CR 11).
# Narrower than it looks: only the docs root is erasable, so `[the knob
# inventory]` and `[lib/KNOBS.md]` are both untouched, and two different link
# TEXTS pointing at one target still differ.
def _erasable_prefixes(docs, pol):
    seen = []
    for cand in (docs, os.path.relpath(docs, os.path.dirname(pol) or ".")):
        cand = os.path.normpath(cand).strip("/")
        while cand.startswith("../"):
            cand = cand[3:]
        if cand and cand not in ("..", ".") and cand not in seen:
            seen.append(cand)
    return sorted(seen, key=len, reverse=True)


_reloc_roots = _erasable_prefixes(docs_dir, policy_rel) if docs_dir else []
_roots_alt = "|".join(re.escape(r) for r in _reloc_roots)
LINK_ROOT = re.compile(r"\]\((?:" + _roots_alt + r")/") if _reloc_roots else None
LINK_TEXT_ROOT = (re.compile(r"\[(?:" + _roots_alt + r")/")
                  if _reloc_roots else None)


def body_keys(lines, sections=None):
    """Comparable form -> first raw line, for every line that is evidence of a
    move. Fence state is tracked across the walk, so the caller cannot ask for
    one line's key without it and get the heading rule wrong. SECTIONS, when
    given, is filled with each key's enclosing section title."""
    out, opener, title = {}, None, None
    for raw in lines:
        s = raw.strip()
        opener, marker = fence_toggle(s, opener)
        if marker:
            continue
        # A marker of the OTHER kind inside a fence falls through to here, where
        # it is keyed as the fenced content it is.
        fenced = opener is not None
        if not fenced:
            h = HEADING.match(raw)
            if h:
                title = h.group(2)
        if not s or (not fenced and ANY_HEADING.match(s)):
            continue
        k = LINK_DEPTH.sub("](", s)
        if LINK_ROOT is not None:
            k = LINK_ROOT.sub("](", k)
            k = LINK_TEXT_ROOT.sub("[", k)
        floor = RELOC_MIN_CHARS_FENCED if fenced else RELOC_MIN_CHARS
        if len(k) >= floor:
            out.setdefault(k, s)
            if sections is not None:
                sections.setdefault(k, title)
    return out


def relocated_lines(sections=None):
    """Base body lines that left the policy file for the live docs tree.

    One entry per DISTINCT normalised line, so the count is of lines the
    predicate can tell apart rather than of raw lines moved — two identical
    bullets leaving together are one entry, and the report says "body line(s)"
    on that basis. SECTIONS, when given, is left holding each relocated line's
    base section title, keyed as body_keys() keys it.
    """
    left = body_keys(base_lines, sections)
    for k in body_keys(now_lines):
        left.pop(k, None)
    dest = set()
    if left:
        for d in docs:
            dest |= body_keys(doc_lines(d)).keys()
    if sections is not None:
        for k in list(sections):
            if k not in left or k not in dest:
                del sections[k]
    return [v for k, v in left.items() if k in dest]


# Computed only when it can change what happens. A moved title already turns the
# sweep on, and --no-source turns it off; reading every doc a second time to
# refine a note nobody can act on is a cost a gate script should not pay.
# The sections they left come free with the walk, for a group's decline below.
left_from = {}
relocated = ([] if moved or sweep_source != "1"
             else relocated_lines(left_from))


# -- class 1: back-references — the policy file named inside a reference doc.
for d in docs:
    for i, line in enumerate(doc_lines(d), 1):
        if names_policy_file(d, line):
            seams.append(("back-reference", f"{d}:{i}", line.strip()[:120],
                          line.strip()))

# -- class 2: references to a title that left the policy file. Searched in the
#    docs AND in the policy file itself — "now lives in docs/X.md" pointing at
#    a section the same run renamed is a seam too. The moved title's own new
#    heading is not a seam, so heading lines matching the title exactly are
#    skipped.
for k, orig in moved.items():
    pat = title_pat(orig)
    bare = k in sweepable
    for path in [policy_rel] + docs:
        for i, line in enumerate(doc_lines(path), 1):
            if not pat.search(line):
                continue
            if not bare and not POINTER.search(line):
                # A generic title on a line that points nowhere is the word,
                # not a reference to the section.
                continue
            m = HEADING.match(line)
            if m and k in norm_title(m.group(2)):
                # The relocated section's own heading — or, after a RENAME, the
                # successor heading that still contains the old title. Flagging
                # the successor put a guaranteed-noise hit beside every real
                # rename-fallout hit; the prose references still catch the
                # fallout itself.
                continue
            seams.append(("moved-title", f"{path}:{i}",
                          f"references '{orig}' — {line.strip()[:100]}",
                          line.strip()))

# -- class 3a: duplicate headings inside one destination.
for d in docs:
    seen = {}
    for i, line in enumerate(doc_lines(d), 1):
        m = HEADING.match(line)
        if not m:
            continue
        k = norm_title(m.group(2))
        if k in seen:
            seams.append(("duplicate-heading", f"{d}:{i}",
                          f"'{m.group(2)}' also at line {seen[k]} — did the "
                          "destination already cover this?", line.strip()))
        else:
            seen[k] = i

# -- class 3b: provenance baked into a heading. Slugs are permanent; the run
#    that produced them is not interesting a month later.
prov = re.compile(r"(from\s+(AGENTS|CLAUDE)\.md|#\d{2,})", re.IGNORECASE)
for path in [policy_rel] + docs:
    for i, line in enumerate(doc_lines(path), 1):
        m = HEADING.match(line)
        if m and prov.search(m.group(2)):
            seams.append(("provenance-heading", f"{path}:{i}", m.group(2)[:100],
                          line.strip()))

# -- class 4: the same two shapes in tracked SOURCE, as their own classes and
#    reported last, so they cannot drown the doc classes.
#
#    Nothing outside the docs tree was ever read, so a curation could relocate a
#    contract and leave every production caller's docstring pointing at the old
#    home — 16 of them across 13 files on one adoption run, under a clean exit.
#    These ship inside wheels, where the reader has no policy file at all.
#
#    Only when something LEFT the policy file. A source file naming it is usually
#    correct (a script that reads it must name it), and an unconditional sweep
#    buries the class: the skill's own repo would report ~180. `moved` was read as
#    that signal on its own, which skipped every source file whenever a demotion
#    left the section's heading behind — the ordinary case, and the one #272
#    measured at 157 files skipped. `relocated` is the other half: content gone
#    from the policy file and present under the docs root. Either one is staleness.
#
#    One hit per line, filename first: a docstring citing both the file and the
#    section is one judgement, not two.
MAX_SOURCE_BYTES = 500 * 1024


def source_lines(path):
    """Text only. git ls-files lists every tracked blob, including images and
    fixtures; decoding those is noise at best and slow at worst."""
    try:
        if os.path.getsize(path) > MAX_SOURCE_BYTES:
            return []
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return []
    if b"\0" in data:
        return []
    return data.decode("utf-8", "replace").splitlines()


if src and (moved or relocated):
    # The SAME anchoring as the docs class above, via the same helper. These
    # were two independent copies of `re.escape(orig)` under IGNORECASE, and
    # anchoring only the docs one would have relocated the `Fix`-matches-`prefix`
    # noise into source-moved-title rather than removed it (#191).
    title_pats = [(k, orig, title_pat(orig)) for k, orig in moved.items()]
    for s in src:
        for i, line in enumerate(source_lines(s), 1):
            if names_policy_file(s, line):
                seams.append(("source-back-reference", f"{s}:{i}",
                              line.strip()[:120], line.strip()))
                continue
            for k, orig, pat in title_pats:
                if not pat.search(line):
                    continue
                if k not in sweepable and not POINTER.search(line):
                    continue
                seams.append(("source-moved-title", f"{s}:{i}",
                              f"references '{orig}' — {line.strip()[:100]}",
                              line.strip()))
                break

# --- a dated journal (#838) -------------------------------------------------
# An entry under process-log/<year>/ records what a file said on a day, and its
# heading carries issue numbers by design. Neither can go stale, yet each new
# entry added hits to acknowledge: 28 of one skill's 32 unjudged hits were
# journal lines, and a new hit in a live reference hid behind them.
#
# So the two STANDING classes that only describe are left out there, before the
# acknowledgements are read, and the report says how many. moved-title stays: a
# link to a section that moved is broken wherever it sits. duplicate-heading
# stays: it asks whether a block was appended twice.
#
# Not the CTX_ARCHIVAL list, which would drop the journal from the budget and
# link checks too. And only this path: a journal of another shape is swept as
# before, because guessing at one would hide live docs. The root index,
# process-log.md, is live: it says where each promoted rule is now.
JOURNAL = re.compile(r"(?:^|/)process-log/[0-9]{4}/")
JOURNAL_CLASSES = ("back-reference", "provenance-heading")


def in_journal(seam):
    path = seam[1].rsplit(":", 1)[0]
    return seam[0] in JOURNAL_CLASSES and JOURNAL.search(path) is not None


journal = [s for s in seams if in_journal(s)]
seams = [s for s in seams if not in_journal(s)]


# A GROUP acknowledgement: one judged entry for every filename mention under a
# path, for a repo whose tracked source is ABOUT policy files (#321). This
# repo's own suite names AGENTS.md ~700 times as fixtures and code paths, so any
# demotion out of it opened ~700 hits, each needing a line-scoped entry that
# expires whenever the busiest test file changes. A group does not expire, so it
# is held to what makes that safe:
#
#   - it covers source-back-reference ONLY — never a doc class, and never
#     source-moved-title, the class that names content;
#   - it names the swept file it was judged for, so it cannot reach a --file
#     run against another target that shares this ack file;
#   - it carries its reason, and the report prints it with the count;
#   - it DECLINES a line that also names content that moved: a title that left
#     the swept file, or the title of a surviving section a body line left.
#     A filename hit stops at the filename (one hit per line), so without
#     this a test citing "AGENTS.md § <a title that moved>" would be silenced
#     by the very entry that exists to say tests only mention the file.
#
# What it cannot see is a line that describes moved content without naming its
# section — the limit class 2 already has. So group only where the lines are
# about policy files in general, not about this repo's own one.
GROUP_KEY = "@mentions"
GROUP_FORM = f"{GROUP_KEY} <swept-file> <path-prefix> :: <reason>"


def parse_group(raw, n):
    head, sep, reason = raw.partition(" :: ")
    fields = head.split()
    if not sep or not reason.strip() or len(fields) != 3:
        print(f"ERROR {ack_file}:{n}: a group entry takes the form "
              f"'{GROUP_FORM}', reason required: {raw[:80]}", file=sys.stderr)
        sys.exit(1)
    # A prefix ends on a path segment: `skills` must not reach `skills-vendor/`,
    # because an entry that never expires may cover no more than it names.
    return {"swept": fields[1], "prefix": fields[2].rstrip("/"),
            "reason": reason.strip(), "raw": raw}


def under(path, prefix):
    return path == prefix or path.startswith(prefix + "/")


# Acknowledged hits: judged legitimate on an earlier run and recorded in the
# ack file, one substring per line. Matched on content, not line numbers, so an
# entry survives unrelated edits and expires the moment its line changes —
# which is exactly when it should be re-judged. This is what makes a stable set
# of legitimate references a CLEAN exit instead of a permanent alarm: the
# alternative steady state is exit 3 every week, and a metric that can only be
# zeroed by deleting legitimate references invites exactly that deletion.
# Comments only at LINE START. Stripping an inline `#` silently turned an
# entry containing one — exactly what acknowledging a provenance-heading hit
# requires, since that class matches on #\d{2,} — into a BROADER pattern than
# the author wrote. "Fixed in #412" became "Fixed in", which still matched the
# judged hit and every future "Fixed in ..." hit nobody judged.
#
# A RUN GROUP (#579) stamps the entries after it with the run that judged them:
#
#   # @run base=<sha> file=<target>     either key, or both
#   # @run end                          back to unstamped
#
# An ack records a judgement about one run's hits, and nothing tied it to that
# run: a doc-split ack matched only on a `--file` sweep of that split, and an
# interval-class ack read "matched nothing" on every sweep after its run merged
# (#579 pruned 18 such acks by hand). `file=` holds the group to sweeps of that
# target — the scope a seam ack's own `PATH ::` cannot give, since that PATH is
# the HIT's file. `base=` holds it to sweeps from that commit or an ancestor of
# it (stamp_kind()); on any other the group is HISTORICAL: not consulted,
# counted on its own line, never stale.
# `@mentions` lines are untouched — they name their swept file and never expire.
# A comment to every older reader, so an unstamped reading is today's reading;
# a malformed header is WARNED about and read as the comment it always was. The
# twin of prove-no-loss.sh's reader: same grammar, same consequences.
RUN_HEADER = re.compile(r"^#\s*(@run)\b(.*)$", re.IGNORECASE)
RUN_BASE = re.compile(r"[0-9a-fA-F]{7,40}")


def parse_run_header(word, rest):
    """`# @run` arguments -> ("end", None), ("group", {base, file}), or
    ("bad", why). A trailing `# ...` is a comment on the header (CR 2376)."""
    if word != "@run":
        return "bad", f"`{word}` must be written `@run`"
    toks = re.sub(r"\s#.*$", "", rest).split()
    if toks == ["end"]:
        return "end", None
    if not toks:
        return "bad", "no keys; give base=<sha>, file=<target>, or both"
    group = {"base": None, "file": None}
    for t in toks:
        k, eq, v = t.partition("=")
        if not eq or k not in group or not v:
            return "bad", f"`{t}` is not base=<sha> or file=<target>"
        if group[k] is not None:
            return "bad", f"{k}= given twice"
        if k == "base" and not RUN_BASE.fullmatch(v):
            return "bad", f"base={v} is not 7 to 40 hex digits"
        group[k] = v.lower() if k == "base" else os.path.normpath(v)
    return "group", group


# How a stamp relates to this run's base (CR 2373). A prefix test was the
# first version, and it re-reported every judged line on a sweep from an OLDER
# base that spans the run: a weekly sweep whose last ledger row predates it,
# or a re-verification from further back.
#
#   current    the base is the stamp or an ancestor of it: the sweep spans
#              the run that judged the group, so its judgements apply
#   past       the stamp is a proper ancestor of the base: that run is behind
#              this one, and a line its entries reach now is a NEW loss
#   unrelated  neither, or the stamp names nothing here: another branch's
#              run, or this one before a rebase rewrote its branch point
_STAMP_KINDS = {}


def _git_rc(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if r.returncode > 1:
        print(f"WARN git {' '.join(args)}: {r.stderr.strip()}", file=sys.stderr)
    return r.returncode, r.stdout.strip()


def stamp_kind(stamp):
    if stamp in _STAMP_KINDS:
        return _STAMP_KINDS[stamp]
    if not base_sha:
        if not _STAMP_KINDS:
            # CR 2380: a tree, not a commit, has no history to place a stamp in.
            print("WARN this run's base is not a commit, so no `# @run base=` "
                  "group can apply: each reads as unrelated", file=sys.stderr)
        kind = "unrelated"
    elif base_sha.startswith(stamp):
        kind = "current"
    else:
        rc, full = _git_rc("rev-parse", "--verify", "--quiet",
                           stamp + "^{commit}")
        if rc != 0 or not full:
            kind = "unrelated"
        elif _git_rc("merge-base", "--is-ancestor", base_sha, full)[0] == 0:
            kind = "current"
        elif _git_rc("merge-base", "--is-ancestor", full, base_sha)[0] == 0:
            kind = "past"
        else:
            kind = "unrelated"
    _STAMP_KINDS[stamp] = kind
    return kind


patterns, groups = [], []
historical, scoped_out = [], []
run = None
try:
    with open(ack_file, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            raw = raw.strip()
            if not raw:
                continue
            if raw.startswith("#"):
                m = RUN_HEADER.match(raw)
                if m:
                    kind, val = parse_run_header(m.group(1), m.group(2))
                    if kind == "bad":
                        # Closed, not carried (CR 2376), as prove-no-loss.sh.
                        print(f"WARN {ack_file}:{n}: not a `# @run` group "
                              f"header ({val}) — read as a plain comment, and "
                              "the group above it is closed: entries below "
                              "are unstamped until the next header",
                              file=sys.stderr)
                        run = None
                    else:
                        run = val
                continue
            if raw.startswith(GROUP_KEY + " ") or raw == GROUP_KEY:
                groups.append(parse_group(raw, n))
            elif run and run["file"] and run["file"] not in run_target:
                scoped_out.append((raw, run["file"]))
            elif run and run["base"] and stamp_kind(run["base"]) != "current":
                historical.append((raw, run["base"], stamp_kind(run["base"])))
            else:
                patterns.append(raw)
except OSError:
    pass

# Matching is against the FULL source line, not the truncated display — a
# pattern pasted from the actual doc line must work, not only one copied from
# the report. First matching pattern is charged with the hit, so a pattern's
# blast radius is visible below.
#
# Two forms. "PATH :: CONTENT" matches the two halves independently — needed
# because path-then-content as ONE substring only works when the content starts
# its line, and a heading hit's line starts with "## ". A plain entry is a
# substring of "<class> <path> <full line>".
def matches(p, cls, path, full):
    if " :: " in p:
        p_path, p_content = p.split(" :: ", 1)
        return p_path in path and p_content in full
    return p in f"{cls} {path} {full}"


# Which classes this sweep RAN (#579). An ack for a class that did not run could
# not have matched, so reporting it "matched nothing" told the operator to prune
# a live judgement: #208's nine source acks read stale on every sweep that
# relocated nothing. The standing classes always run.
CLASSES = ("back-reference", "moved-title", "duplicate-heading",
           "provenance-heading", "source-back-reference", "source-moved-title")
SOURCE_CLASSES = {"source-back-reference", "source-moved-title"}
source_opened = bool(src and (moved or relocated))
if sweep_source != "1":
    _source_off = "the source classes did not run: --no-source"
elif not src:
    _source_off = ("the source classes did not run: no tracked source outside "
                   "the docs tree")
else:
    _source_off = (f"the source classes did not run: nothing left {policy_rel} "
                   "since --base")
_no_move = f"moved-title did not run: no section title left {policy_rel} since --base"
NOT_RUN = {}
if not moved:
    NOT_RUN["moved-title"] = _no_move
    NOT_RUN["source-moved-title"] = _source_off if not source_opened else _no_move
if not source_opened:
    NOT_RUN["source-back-reference"] = _source_off
    NOT_RUN["source-moved-title"] = _source_off


def _is_source_path(p_path):
    """A `PATH ::` that only a source class can hit: not markdown, not the
    docs tree. Anything else keeps today's reading."""
    if p_path.endswith((".md", ".markdown")) or p_path == policy_rel:
        return False
    # A seam ack's PATH is a SUBSTRING of the hit's path, so `RUNBOOK` reaches
    # docs/RUNBOOK.md: a PATH that any doc or the policy file contains can be a
    # doc hit, and keeps today's reading (CR 2375).
    if p_path in policy_rel or any(p_path in d for d in docs):
        return False
    root = docs_dir.rstrip("/")
    return not (root and (p_path == root or p_path.startswith(root + "/")))


def dormant_why(p):
    """Why an unused entry could not have matched this sweep, or None."""
    if " :: " in p:
        if not _is_source_path(p.split(" :: ", 1)[0]):
            return None
        classes = SOURCE_CLASSES
    else:
        first = p.split(None, 1)[0] if p.strip() else ""
        if first not in CLASSES:
            return None
        classes = {first}
    if all(c in NOT_RUN for c in classes):
        return "; ".join(sorted({NOT_RUN[c] for c in classes}))
    return None


# Every other unused entry was called stale outright, "the line has changed or
# gone; prune", and for most that was false (#836). The ack file is shared by
# every --file target while a sweep reads one, so an AGENTS.md sweep of this
# repo advised pruning 120 live entries. So the advice to prune is held to what
# it claims, that the text has gone from every live file the entry can reach:
#
#   uncovered  its PATH names no file this sweep read, or only a file it did
#              not read holds the text. PATH is a substring, so `docs/OPS.md`
#              reaches a package's docs/OPS.md too, and that one lacking the
#              text settles nothing (CR 5516).
#   standing   a file this sweep read still holds the text. It was judged for
#              another target over the same docs — a doc split's own --file
#              sweep — so PATH alone cannot clear it.
#   duplicate  an earlier entry took the hit it matches.
#   redundant  it matches only journal lines this sweep left out (#838).
#   stale      none of those: the text has gone, or its file has.
#
# LIVE is what keeps an entry expiring. No sweep reads a deleted doc, an
# archival one, or a symlink's own name (hits carry the resolved path), so an
# entry that reaches only those would read uncovered on every run (CR 5520).
#
# A plain entry names its file only by convention, `<class> <path> <line>`, so
# it is judged by its text, with and without that prefix (CR 5519).
swept_files = {policy_rel, *docs}
if source_opened:
    swept_files |= set(src)
_ARCHIVAL = set(archival.split())
_TEXT, _LIVE = {}, []


def is_live(path):
    return (os.path.isfile(path) and not os.path.islink(path)
            and not path.startswith(".skills/")
            and _ARCHIVAL.isdisjoint(path.split("/")))


def live_files():
    """Every file some sweep could read, listed once and only when asked for."""
    if not _LIVE:
        r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others",
                            "--exclude-standard"], capture_output=True)
        if r.returncode != 0:
            print("ERROR git ls-files failed: "
                  + r.stderr.decode("utf-8", "replace").strip(),
                  file=sys.stderr)
            sys.exit(2)
        names = r.stdout.decode("utf-8", "surrogateescape").split("\0")
        _LIVE.append(swept_files | {n for n in names if n and is_live(n)})
    return _LIVE[0]


def holds(path, text):
    if path not in _TEXT:
        # source_lines() skips binaries and oversized blobs.
        lines = doc_lines(path) if path.endswith(".md") else source_lines(path)
        _TEXT[path] = [line.strip() for line in lines]
    return any(text in line for line in _TEXT[path])


def readings(p):
    """(PATH, CONTENT) pairs an entry may mean. A plain one may be bare text,
    or open with a class, a path, or both."""
    if " :: " in p:
        return [tuple(p.split(" :: ", 1))]
    found, rest = [("", p)], p
    first, _, tail = rest.partition(" ")
    if first in CLASSES:
        rest = tail
        found.append(("", rest))
    first, _, tail = rest.partition(" ")
    if tail and ("/" in first or first.endswith(".md")):
        found.append((first, tail))
    return [(path, text) for path, text in found if text]


def matches_any(p, hits):
    return any(matches(p, cls, loc.rsplit(":", 1)[0], full)
               for cls, loc, _, full in hits)


def unused_kind(p):
    if matches_any(p, seams):
        return "duplicate"
    left_out = matches_any(p, journal)
    pairs = readings(p)

    def stands(files):
        # Its journal copy is the one left out, so look for the text elsewhere.
        return any(path in f and holds(f, text) for path, text in pairs
                   for f in files if not (left_out and JOURNAL.search(f)))

    if stands(swept_files):
        return "standing"
    if left_out:
        return "uncovered" if stands(live_files()) else "redundant"
    if " :: " in p:
        path = pairs[0][0]
        if not any(path in f for f in swept_files):
            # is_live() on the PATH itself covers a doc inside a submodule,
            # which git lists as one entry.
            return ("uncovered" if is_live(path)
                    or any(path in f for f in live_files()) else "stale")
    return "uncovered" if stands(live_files()) else "stale"


groups = [g for g in groups if g["swept"] == policy_rel]
# What a group must decline: every title a line could use to name content that
# moved. The moved titles, on the tier rule class 2 uses, and the sections a
# body line left while the heading stayed — the #272 demotion shape.
moved_names = []
if groups and src and (moved or relocated):
    if moved:
        # Skipped above when a title moved; a demotion can still leave another
        # section standing with less in it.
        relocated_lines(left_from)
    shrunk = {norm_title(t): t for t in left_from.values()
              if t and norm_title(t) in now_titles}
    for k, orig in list(moved.items()) + list(shrunk.items()):
        why = "a section content left" if k in shrunk else "a title that moved"
        moved_names.append((f"'{orig}', {why}", title_pat(orig), is_specific(k)))


def names_moved(line):
    # The policy filename is itself a `.md` pointer, and every line a group
    # sees carries it — so the generic tier asks for a pointer beside it.
    rest = line
    for n in LOCAL_POLICY_NAMES + OUTER_POLICY_NAMES:
        rest = rest.replace(n, "")
    for said, pat, bare in moved_names:
        if pat.search(line) and (bare or POINTER.search(rest)):
            return said
    return None


new, acked = [], []
matched_by = {p: [] for p in patterns}
grouped = {g["raw"]: [] for g in groups}
declined = 0
for cls, loc, detail, full in seams:
    path = loc.rsplit(":", 1)[0]
    hit_pattern = next((p for p in patterns if matches(p, cls, path, full)), None)
    if hit_pattern is not None:
        acked.append((cls, loc))
        matched_by[hit_pattern].append(loc)
        continue
    g = next((g for g in groups if cls == "source-back-reference"
              and under(path, g["prefix"])), None)
    if g is not None:
        named = names_moved(full)
        if named is None:
            grouped[g["raw"]].append(loc)
            continue
        declined += 1
        detail = (f"names {named} — {GROUP_KEY} {g['prefix']}/ does not "
                  f"cover it: {detail}")
    new.append((cls, loc, detail))
n_grouped = sum(len(v) for v in grouped.values())

if generic:
    # Say which titles got the weaker sweep. A heuristic that silently narrows
    # itself to stop a flood is indistinguishable, from the report, from one
    # that found nothing.
    named = ", ".join(sorted(generic.values()))
    print(f"note: {len(generic)} moved title(s) are too generic to sweep bare "
          f"({named[:120]}) — one word, or under 8 characters. They were "
          "matched only on lines that point somewhere: a §, a markdown link, "
          "or a .md filename.")
# What was and was not looked at outside the docs tree. Without this the exit
# code is the only signal, and a clean one reads as "swept" — which is how 16
# stale docstrings shipped under a report that had never opened a .py file.
if sweep_source != "1":
    print("note: source not swept (--no-source) — mentions of the policy file "
          "in tracked source outside the docs tree were not looked at.")
elif moved:
    print(f"note: swept {len(src)} tracked source file(s) outside the docs "
          f"tree for the policy filename and {len(moved)} moved title(s).")
elif relocated:
    # The #272 run, reported honestly. There is no moved title to sweep for —
    # nothing can reference a title that never left — but the FILENAME class is
    # live, and it is the one that catches "see AGENTS.md § Project Overview"
    # for a diagram that now lives in docs/ARCHITECTURE.md.
    # One example line, for the reason the `generic` note names its titles: a
    # claim a reader cannot check reads exactly like the over-claim this branch
    # replaced. It is also the only place the collected text is used, so the
    # predicate keeping it is not dead weight.
    print(f"note: swept {len(src)} tracked source file(s) outside the docs "
          "tree for the policy filename. No section title left the policy "
          f"file, but {len(relocated)} body line(s) did — a demotion out of a "
          f"section that survived, e.g. {relocated[0][:60]!r} — so there is no "
          "moved title to sweep for.")
else:
    # Both halves of the claim, because the old single sentence — "nothing left
    # the policy file" — was the thing that talked a run out of checking by
    # hand on a curation that had relocated a diagram (#272).
    print(f"note: {len(src)} tracked source file(s) not swept — no section "
          "title left the policy file since --base, and no body line of "
          f"{RELOC_MIN_CHARS}+ characters ({RELOC_MIN_CHARS_FENCED}+ inside a "
          "fence) relocated into the docs tree, so a mention there is not "
          "fallout from this run.")
if new:
    print(f"{len(new)} seam(s) to review — each needs a decision, not "
          "necessarily a fix:\n")
    width = max(len(c) for c, _, _ in new)
    for cls, loc, detail in new:
        print(f"  {cls:<{width}}  {loc}")
        print(f"  {'':<{width}}  {detail}")
    print("\nA back-reference hit is wrong only if the content it points at "
          "moved. Judge each:")
    print(f"fix what lies, add what is legitimate to {ack_file}, then re-run — "
          "the count")
    print("below goes on the ledger row via --seams.")
else:
    print("OK — no unacknowledged cross-reference seams.")
if journal:
    by_class = ", ".join(
        f"{sum(1 for j in journal if j[0] == c)} {c}" for c in JOURNAL_CLASSES
        if any(j[0] == c for j in journal))
    print(f"\n{len(journal)} journal hit(s) not counted ({by_class}) — a dated "
          "entry under\nprocess-log/<year>/ records what a file said that day, "
          "so neither class can go stale there.")
if n_grouped or declined:
    # Counted, not listed: the judgement is the entry, and listing hundreds of
    # fixture lines would bury the one thing to read — the reason.
    print(f"\n{n_grouped} filename mention(s) acknowledged by group "
          f"({GROUP_KEY} in {ack_file}):")
    for g in groups:
        locs = grouped[g["raw"]]
        files = {l.rsplit(":", 1)[0] for l in locs}
        print(f"  {len(locs)} hit(s) in {len(files)} file(s) under "
              f"{g['prefix']}/ — {g['reason'][:90]}")
    if declined:
        print(f"  {declined} declined: the line also names content that "
              "moved, so it is listed above for judgement.")
if acked:
    print(f"\n{len(acked)} acknowledged seam(s) skipped (judged legitimate in "
          f"{ack_file}):")
    for cls, loc in acked:
        print(f"  {cls}  {loc}")
    # Per-pattern accountability. An acknowledgement is one judged line, so a
    # pattern matching many hits — or hits across files — is doing the job of
    # judgement without the judging. That is the metric-gaming vector moved
    # into this file: one blanket line zeroes the count with no diff in the
    # docs, and without this report it would be indistinguishable from careful
    # entries.
    print("\n  by pattern:")
    for p, locs in matched_by.items():
        if not locs:
            continue
        print(f"    {len(locs)} hit(s): {p[:70]}")
        files = {l.rsplit(":", 1)[0] for l in locs}
        if len(locs) > 3 or len(files) > 1:
            print(f"    WARN this pattern is broad ({len(locs)} hits across "
                  f"{len(files)} file(s)) — an acknowledgement should cover ONE "
                  "judged line; split it or re-judge")
# Entries this sweep used for nothing. Outside the block above, because a sweep
# that acknowledged nothing of its own still has something to say about the file
# it read: inside it, a target with no acks hid every stale entry it had (#836).
unused = [p for p in patterns if not matched_by[p]]
dormant = [(p, dormant_why(p)) for p in unused if dormant_why(p)]
stale, standing, uncovered, redundant, duplicate = [], [], [], [], []
for p in unused:
    if not dormant_why(p):
        {"stale": stale, "standing": standing,
         "uncovered": uncovered, "redundant": redundant,
         "duplicate": duplicate}[unused_kind(p)].append(p)
if stale:
    print(f"\n{len(stale)} entry(ies) matched nothing — the line each "
          "acknowledged has changed or gone; re-judge and prune:")
    for p in stale:
        print(f"  {p[:160]}")
if redundant:
    # "Unless": a moved title in a journal is still counted, by the sweep of
    # the target or interval it left, and may share a line with a left-out hit.
    print(f"\n{len(redundant)} entry(ies) redundant — each covers only journal "
          "lines left out above; prune,\nunless it was judged for a moved "
          "title, on another target's sweep or from an earlier base:")
    for p in redundant:
        print(f"  {p[:160]}")
if duplicate:
    print(f"\n{len(duplicate)} entry(ies) duplicate — an earlier entry took "
          "every hit each matches here. Keep one of\nthe two, but keep both if "
          "a `# @run` header holds the earlier one to this sweep:")
    for p in duplicate:
        print(f"  {p[:160]}")
if standing:
    print(f"\n{len(standing)} entry(ies) matched no hit, but the text each "
          "names is still in a file this sweep read —\njudged for another "
          "--file target, or for a moved title or duplicate heading now "
          "settled.\nDo not prune on this run alone: sweep the entry's own "
          "target first.")
    for p in standing:
        print(f"  {p[:160]}")
if uncovered:
    # Counted, not listed: there is nothing to do about them here, and this
    # repo's AGENTS.md sweep would print 120 lines of it.
    print(f"\n{len(uncovered)} entry(ies) not covered by this sweep — the "
          "files they name are ones it did not read,\nso it says nothing about "
          "them.")
if dormant:
    print(f"\n{len(dormant)} entry(ies) dormant — the class each can "
          "match did not run on this sweep,\nso matching nothing says "
          "nothing about them; keep them:")
    for p, why in dormant:
        print(f"  {p[:70]}")
        print(f"    ({why})")
# A run group that sat this sweep out (#579).
if scoped_out:
    print(f"\n{len(scoped_out)} entry(ies) scoped to another target by "
          f"`# @run file=` — not consulted for {policy_rel}:")
    for p, target in scoped_out:
        print(f"  {target} :: {p[:60]}")
# Split by what the stamp is to this base (CR 2373): a PAST group's run is
# behind this sweep, an UNRELATED one is another branch's or this run's own
# from before a rebase — and only that one is ever worth re-stamping.
for kind, how, advice in (
        ("past", "an ancestor of this one", "that run is behind this base. "
         "Prune a group once its run is on main:"),
        ("unrelated", "neither an ancestor nor a descendant of this one, or "
         "not in this repo", "another branch's run, or this one before a "
         "rebase. Re-stamp it only if this sweep continues that one:")):
    sel = [(p, b) for p, b, k in historical if k == kind]
    if not sel:
        continue
    stamps = ", ".join(sorted({b for _, b in sel}))
    print(f"\n{len(sel)} entry(ies) stamped for another base, {how} "
          f"({stamps}) —\nhistorical: not consulted here, and not stale. "
          f"{advice}")
    for p, _ in sel:
        print(f"  {p[:70]}")

# ABOVE the two counts, which stay the last two lines. The three readers in the
# cadence template match `^seams:` / `^seams_acked:` anchored, then `tail -1` —
# they are pattern-based, not positional, so what must stay stable is the line
# PREFIX, not the offset from the end. Inserting above them is safe for that
# reason, not by luck.
#
# `seam_interval` exists because `seam_base` cannot carry it: HEAD is what a
# deliberate --base HEAD, a first run, and the rewrite fallback all report, and
# only the first of those covers a real interval. `seams` mixes a standing half
# with an interval half, so a row of counts is uninterpretable without it.
print(f"\nseam_interval: {seam_interval}")
print(f"seam_base: {base_ref}")
print(f"seams_acked: {len(acked) + n_grouped}")
print(f"seams: {len(new)}")
sys.exit(3 if new else 0)
PY

exit "$RC"
