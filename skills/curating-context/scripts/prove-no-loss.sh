#!/usr/bin/env bash
# prove-no-loss.sh — assert that nothing was silently dropped by a curation run.
#
# Every non-blank line of the file under --file as it was at <base> — the policy
# file by default, a reference doc when proving a split — must still be present
# verbatim, either inline or in a destination file. Lines that are not are
# reported, and each needs a named warrant in .skills/context-loss-ok before the
# run ships. Some of those warrants are for edits this skill MANDATES, which is
# why the file exists at all: see "Warranted losses" in --help.
#
# This exists because the obvious check is not strong enough. "Grep a distinctive
# phrase from each moved block" passes when a block was moved AND reworded — the
# phrase is present, the line is not — and a paraphrase during a move is an
# unreviewable content change wearing a refactor's clothes. That failure was found
# on the first real run of this skill, by a line-level check, one line out of 226.
set -euo pipefail

usage() {
  cat <<'USAGE'
prove-no-loss.sh — verify a curation relocated content instead of dropping it

Usage:
  prove-no-loss.sh [options]

Options:
  --base REF       Revision holding the pre-curation policy file. Default: HEAD.
                   Use the branch point when the curation spans several commits.
  --file PATH      The file whose base-revision lines must still exist.
                   Default: AGENTS.md, else CLAUDE.md.

                   Not only the policy file. Point it at a REFERENCE DOC and it
                   is the right tool for a doc split: `--file docs/API.md`
                   proves every line of the doc as it was at --base still exists
                   somewhere under --docs-dir, which is the check a split needs
                   and the policy file cannot give (the split moves nothing out
                   of AGENTS.md, so a policy-file run passes while saying
                   nothing about the split). It must exist at --base as a
                   regular file, and need NOT still exist now: a split deletes
                   its source by construction, and with no file to read the
                   inline set is simply empty, so every line has to turn up in a
                   destination. Autodetection still requires a real file — a
                   repo with no policy file is a usage error.
  --docs-dir DIR   Reference-doc root searched for relocated content. Default:
                   CONTEXT_DOCS_DIR, then .skills/context-docs-dir, then docs.

                   Searched RECURSIVELY, so a destination nested below the root
                   counts: with the default root, `docs/api/conventions.md` is
                   found for content out of `docs/API.md`. That depth is also
                   normalised away on the link side — a split moves content one
                   level deeper than a demotion does, and before #119 every
                   link-carrying line in such a split reported LOST. --file and
                   --docs-dir are independent: --file names what must survive,
                   --docs-dir where it is allowed to have gone, and pointing
                   --file at a doc INSIDE --docs-dir is the normal case for a
                   split, not a conflict. Archival subtrees are never valid
                   destinations, whatever the root.
  --also PATH      Additional destination to search (repeatable) — use when a
                   block was demoted somewhere other than the docs tree, e.g.
                   a skill's references/ directory.
  --ack-file PATH  Warrant file for lines this run had to rewrite rather than
                   move. Default: .skills/context-loss-ok.
  --claims         Also check the file's ATOMS — backticked spans, `#NNN` issue
                   references, link targets, bare URLs — base against now. Line
                   matching cannot see a class-C tightening (Phase 3 rewrites a
                   section in place, and a paragraph is one line, so a faithful
                   rewrite is 100% "lost"); atom matching can, because the atoms
                   are what a rewrite must carry across. REQUIRED by the
                   `tighten` warrant: see "Warranted losses".
  --claims-ack-file PATH
                   Warrant file for atoms a tightening legitimately dropped.
                   Default: .skills/context-claims-ok. Same grammar and warrants
                   as --ack-file minus `tighten` and `index`, and ATOM is
                   matched WHOLE, not as a substring.
  --show-relocated Also list which destination each moved line landed in.
  --candidates FILE
                   Also write, as JSONL, every base line a `tighten` entry
                   accounted for. Needs --claims, without which `tighten` is
                   refused and the file could only be empty. One object per
                   line, each copy of a repeated line its own:
                     file          the --file the report names
                     line          its line number at --base, 1-based
                     text          the line, as the report prints it
                     warrant       the entry that accounted for it, as written
                     heading       the nearest heading above it at --base, or
                                   null
                     section_line  where that block starts
                     section       the heading's block as text: its lines up
                                   to the next heading of any level
                     successor     the section the rewrite left, or null:
                                   {file, line, heading, how, text}, with
                                   text up to the next heading at the same
                                   level or above (a `#` title's: its own
                                   block). One per block. `how` is `heading`
                                   (the same heading, normalised as a line
                                   is: in --file, the n-th of that name for
                                   the n-th at --base; else the destination
                                   whose section shares the most words)
                                   or `words` (no such heading, so the block
                                   sharing the most word 3-grams with the
                                   block's tightened lines, --file first)
                   OUTPUT ONLY. The report, the trailer, the exit codes and
                   both warrant files are what they are without it, so the
                   advisory pass that reads it (tightened-rules.sh,
                   documented in references/keep-cut-rubric.md) can't move
                   the verdict (gregoryfoster/skills#442). Written on exit 0
                   and 3, after every refusal: a record exists only once its
                   entry is trusted. A failed write, or records that can't
                   be built, exit 2. A file already at FILE is removed
                   first, so after exit 1 or 2 there is none.
  -h, --help       Show this help and exit 0.

Warranted losses (.skills/context-loss-ok):
  Some edits legitimately leave a base line present nowhere, and whole-line
  matching — the thing that makes this check strong — cannot tell them from a
  drop. Two shapes came out of the cohort and both are compulsory rather than
  chosen:

    a pointer retargeted because THIS change moved what it points at. The split
    that invalidates it is the same run that fixes it, so the corrected line is
    a different line.
    a heading Phase 6.5 forces you to rename — `#\d{2,}` in a permanent anchor
    slug is a class 3b seam, and heading TEXT is not normalised here.

  Neither has an honest verdict without this file: `ok` contradicts exit 3,
  `failed` tells score-cohort.sh content was dropped when none was, and
  `skipped` is false. So each such line gets a judged entry:

    WARRANT :: CONTENT        e.g.  retarget :: Full rules live in docs/STYLE.md §32

  Optionally scoped to one target, since this file is per-repo while --file is
  per-target and an entry judged for one target otherwise reports "matched
  nothing" on a run against another:

    PATH :: WARRANT :: CONTENT
                              e.g.  docs/API.md :: retarget :: the shape lives in

  PATH is a substring of the run's --file, the way .skills/context-seams-ok
  pins an entry to one file. An entry scoped elsewhere is neither consulted nor
  called stale here — the report says how many sat this run out. The form is
  told apart by whether the first field names a warrant, so CONTENT may itself
  contain a `::`.

  A run's entries can be stamped as a GROUP, so they stop reading "matched
  nothing" once that run merges (#579):

    # @run base=<sha> file=<target>     either key, or both
    ...entries...
    # @run end                          back to unstamped entries

  A group runs to the next `# @run` line. base= (7+ hex) is consulted when
  --base is that commit or an ancestor of it, so the run spans the one that
  judged the group. When the stamp is an ancestor of --base, that run is
  behind this one, and a line its entries reach is a new loss; when it is
  neither, it is another branch's run. Either way its entries are HISTORICAL:
  listed on their own, never consulted, never stale. file= scopes the whole
  group the way PATH scopes an entry. When a line is unaccounted for, the
  report prints the header for this run. A malformed header is warned about,
  read as a comment, and closes the group above it; an unstamped entry reads
  as it always did. .skills/context-claims-ok and
  .skills/context-seams-ok take the same header.

  WARRANT names WHY, from a closed set — an unrecognised one is refused rather
  than ignored, because a mute allowlist is not a judgement:

    retarget   the pointer's target moved in this same change
    rename     Phase 6.5 or check-seams required the new heading text
    duplicate  the content is verbatim elsewhere in the surface already
    disproven  a command refuted the claim (see verify-facts.sh)
    default    the tool now does this by default, so the instruction is noise
    tighten    Phase 3 class C rewrote the line in place — same claims, fewer
               words. REQUIRES --claims, and a run that charges one a line
               is refused without it (#250, #338).
    index      Phase 5 extended an index line in place to link a doc it did
               not link at --base, or reworded its description after lines
               moved into the doc it links. CHECKED here, and refused when
               the evidence does not hold (#282, #338): see "The index
               warrant".

  `tighten` is the one warrant a run can always claim about its own edit, so
  alone it would be self-certifying — and the breadth guard below cannot
  restrain it, because class C's defining defect is a section written as ONE
  paragraph. One entry, one line, a whole section waved through: on the run that
  found this, five entries would have covered the entire body of a 9,826-token
  document. The other warrants do not have this problem. Two are COMPULSORY,
  forced by the skill itself; three point at evidence outside the entry (a
  duplicate elsewhere, a command's verdict, a tool's default); `index` is
  verified by this script. So `tighten` is gated on a check the rewrite cannot
  perform on itself: --claims must pass, meaning every atom of the base line
  turns up somewhere or carries its own judged entry. Line matching proves the
  MOVES; atom matching proves the REWRITES.

The index warrant:
  Phase 5 gives every unindexed or orphaned doc an index entry, and a repo that
  lists several docs on one line gets it by extending that line in place — the
  old line is then present nowhere, and nothing moved, nothing was tightened,
  nothing is verbatim elsewhere. Its evidence is mechanical, so the entry is
  CHECKED rather than trusted. It holds when one line of --file as it is now:

    keeps every word and every atom of the lost line — extended, with nothing
    removed. Words are counted, not placed, so a list can take its new
    separator (`A and B` -> `A, B and C`); the cost is that a reordering
    passes too; and
    adds, among atoms, only links to docs --file did not link at --base (a doc
    under --docs-dir, or named by --also), with their own labels — at least one.

  Plain words may come with the link: a one-line description routes as well as
  a full line (#274). A new backticked span, issue reference or other link is a
  new claim, not an index repair.

  Or, the second shape (#338): a description reworded because content moved
  into the doc it links. Both lines are index lines (list items opening with
  a link). It holds when a line absent at --base links every doc the lost line
  linked, one of them received content in this run (relocated lines of 40+
  characters it did not hold at --base), and the line drops no atom, adds no
  link, and adds only atoms found in that content. Its words may change; an
  anchor on a kept link is the same link; each new line vouches for one.

  A link to a doc in ANOTHER repo is a URL, which names no file here, so
  neither shape covers it (#433): put it on its own line, nested under the
  line it relates to when that helps. A new line loses nothing and needs no
  warrant; on a file at its budget, pay for it in the same change.

  A failed check is refused (exit 1) with its reason, and a warranted row prints
  the docs it indexes or rewords. Not accepted in --claims-ack-file: an atom
  has no line to extend.

  An entry that matched nothing is reported, and "re-judge and prune" is sound
  advice for only some of them (#251). Two facts settle whether this run is
  entitled to judge it, and either alone is enough: a PATH that matched says the
  entry IS about this target, and so does CONTENT matching a line of this target
  at --base (under 8 characters, a whole line; `fi` inside `file` is not one).
  With neither, the run cannot tell a re-worded line from an entry
  judged against another surface, and says so instead of guessing — an unscoped
  entry pinning an AGENTS.md line reported stale on every reference-doc run in
  one repo, and pruning on that advice would have discarded a live warrant.

  CONTENT is a substring of the reported line. Matched on content, never on
  line number, so an entry expires the moment its line changes — which is
  exactly when it needs re-judging. An entry can only ever reach a line that is
  ALREADY unaccounted for, so it can neither hide a relocation nor invent one.

  An acknowledgement covers ONE judged line. An entry matching more than one is
  REFUSED — one broad line that zeroes the count is the gaming vector this file
  introduces, and a warning about it is not enough: warnings ride in stdout,
  where the exit code, the ledger row and the cohort gate do not read them.
  Split a broad entry into one per line.

  A line under 8 characters is warranted by naming ALL of it (#283). Deleted
  code is full of them — `}`, `fi`, `done`, a ```js opener — and no fragment of
  one identifies it, but its whole text does. So CONTENT under 8 characters is
  matched by EQUALITY with a whole line, surrounding whitespace aside, never as
  a substring: `disproven :: }` warrants every lost `}` and never reaches
  `return {}`. The claim file's ATOM works the same way, which is why it needs
  no floor. One that is part of a line this run lost and left unwarranted is
  REFUSED as a fragment: it reaches nothing, and the line it was written for is
  still a loss. Any other short entry that is no whole --base line matches
  nothing and is reported the way any entry whose line has gone is — including
  one whose own line an earlier curation deleted while its text lives on inside
  a longer line, as `fi` does inside `file`.

  One line is one TEXT, not one occurrence (#278). A deleted code sample
  repeats its lines — three constructor examples sharing
  `self.metadata = metadata` — and every copy is the same judgement, so one
  entry covers them all and the report counts them beside it (`1 hit(s) x3`).
  `loss_warranted:` still counts every copy, so it reconciles with what --base
  lost. Only identical text folds, surrounding whitespace aside: two links
  equal only once a move's re-aiming is erased are two lines, and one entry
  matching both is refused. A second entry for a copy is reported redundant.

  A line two entries reach is charged to the LONGER, whatever their order in
  the file; equal lengths fall back to file order (#347). An entry an earlier
  run judged usually pins a prefix of its line, so it still reaches the line
  after a later run rewrites it, and first-match let it shadow the later run's
  own entry. Longest-wins settles the common case, where the later entry names
  more of the line, but not every case, so each such line is reported with
  every entry that reaches it. An uncharged entry the charged one contains is
  redundant: prune it. One it does not contain is SHADOWED, a second
  judgement of the same line, and the run does not say which to keep.

  Comments are `#` at LINE START only. Stripping an inline one would silently
  broaden the entry — `Fixed in #412` becomes `Fixed in`.

What counts as "present":
  A line matches an entire line of the current policy file or of a destination —
  not a fragment of one — after normalising the two differences a move
  legitimately forces:

    heading level   `### Foo` in a policy file becomes `## Foo` at the top of its
                    own document.
    link depth      a block that changes directory re-aims its relative links,
                    so `](tests/x.py)`, `](../tests/x.py)` and
                    `](../../tests/x.py)` are one line at three depths. Erased
                    in BOTH directions and at ANY depth — a demotion into docs/
                    gains a level, a split into docs/api/ gains two, and a
                    promotion back to the root loses them. The target after the
                    `../` is not touched, so a REPOINTED link is still a
                    difference and still reports (#119).

                    A demotion also re-aims in the opposite shape, by REMOVING
                    the docs root from a link that already pointed inside it:
                    `](docs/OTHER.md)` in AGENTS.md is `](OTHER.md)` in
                    docs/STYLE.md. That leading prefix — and only that one,
                    only at the start of the target — is erased too (#137).
                    `](lib/x.md)` -> `](x.md)` is a repoint and still reports.

  A leading YAML frontmatter block is not compared at all, on either side. Phase
  7 MANDATES bumping SKILL.md's `version`, so a line-based check reported the
  run that followed the skill's own instructions as losing `version: "1.6"` —
  and the warrant vocabulary is closed, with no warrant meaning "this field is
  required to change" (#136). Frontmatter is metadata, not the prose and
  pointers this check protects. The report says how many lines it skipped. A
  file opening with a `---` thematic rule is not frontmatter: the block counts
  only when it is closed and everything inside it reads as YAML.

  Nothing else is normalised. Reflowed prose, changed wording, appended clauses,
  and dropped lines all fail, which is the point. Whole-line matching is what
  makes that true: substring matching passed a dropped `1. Commit and push`
  because it appeared inside "Step 9: 1. Commit and push when ready." elsewhere.

  The report goes to stdout in full, including the LOST list, so it stays in
  order through a pipe. Its last three lines are machine-readable:

    duplicated: <D>       lines left in BOTH the policy file and a destination
    loss_warranted: <M>   unaccounted lines with a judged entry
    lost: <N>             unaccounted lines with none

  <M> goes on the ledger row via `record-telemetry.sh --no-loss-warrants M`,
  which is what keeps "nothing was unaccounted for" and "eight lines were
  judged and waved through" distinguishable in the cohort's data.

  With --claims, two more:

    claims_dropped: <N>    atoms present at base and nowhere now, unwarranted
    claims_warranted: <M>  dropped atoms carrying a judged entry

  Both go on the ledger row via `record-telemetry.sh --claims-dropped N
  --claims-warranted M`. Without them a run that passed this check writes the
  same row as one that never ran it, so nothing downstream can tell a VERIFIED
  class-C tightening from an unverified one (#253) — the `tighten` warrant is
  refused without --claims, but the ledger cannot see warrants by kind.

The claim check (--claims):
  Whole-line matching is blind to a rewrite in place, and Phase 3 PRESCRIBES
  one. A `##` section holding a single 4,000-token paragraph is one line, so
  reflowing it into subsections reports 100% lost however faithful the rewrite
  is — the gate's strength is exactly what makes it blind here. `tighten`
  therefore needs a second check that a rewrite CANNOT satisfy by construction,
  and the atoms are it: the tokens a faithful rewrite has to carry across.

    backticked span   `uv sync --frozen`, `docs/API.md`, `POST /v1/ingest`
    issue reference   `#412`, `owner/repo#569`
    link target       the path inside `](...)`, normalised for depth and root
                      exactly as a whole line is
    bare URL          http(s), trailing punctuation trimmed

  Extracted from the base revision and from every destination, compared as
  SETS, and reported when an atom exists at base and nowhere now.

  Fenced code blocks are skipped at BASE and read in DESTINATIONS. Skipping them
  at base keeps a deleted code block from being reported twice, once as LOST and
  once as an atom. Reading them in destinations is what makes tightening prose
  INTO a fenced command block — an ordinary class-C move — stop reporting every
  atom of it as dropped. The asymmetry only ever reduces what is reported, so it
  cannot invent a loss.

  This is not a formality. On the run that motivated it, the check surfaced 19
  dropped atoms of which 12 were real over-compression that would otherwise have
  shipped — including a `wp#569` that was the load-bearing justification for an
  entire API being write-only.

  An atom a tightening legitimately drops gets a judged entry in
  .skills/context-claims-ok, same grammar and same warrants MINUS `tighten`
  (warranting an atom with the warrant the atom check exists to gate would be
  circular) and `index` (whose evidence is a line). The differences from
  --ack-file follow from atoms being tokens rather than prose:

    ATOM is matched WHOLE, against the dropped set — never as a substring. So
    there is no minimum length (`#41` identifies itself exactly) and no
    over-broad refusal (a set element matches at most one thing).

  <D> is a NOTE, not a failure, and never changes the exit code. Presence
  anywhere satisfies this check, so a block COPIED rather than moved is
  invisible to it — six shipped that way on one cohort run, one line reaching
  three occurrences. Judge each: a lead-in that is load-bearing in both places
  is a real state, distinct from forgetting to delete the original. Only lines
  of 40+ characters are compared, or fences, rules and shared headings would
  bury the real hits.

Exit codes:
  0  every line accounted for, or warranted
  1  usage error, no policy file found, a malformed acknowledgement entry, a
     `tighten` warrant without --claims, an `index` warrant its evidence does
     not bear out, or --claims-ack-file or --candidates without --claims
  2  infrastructure failure (base revision unreadable, python3 missing,
     --candidates unwritable or failed)
  3  one or more lines — or, under --claims, atoms — unaccounted for and
     unwarranted; the run must justify or restore them
USAGE
}

BASE="HEAD"
POLICY=""
DOCS_DIR=""
ACK_FILE=".skills/context-loss-ok"
CLAIMS_ACK_FILE=".skills/context-claims-ok"
CLAIMS_ACK_SET=0
CLAIMS=0
SHOW_RELOCATED=0
CANDIDATES=""
EXTRA=()

while [ $# -gt 0 ]; do
  case "$1" in
    --base) BASE="${2:?--base needs a revision}"; shift 2 ;;
    --file) POLICY="${2:?--file needs a path}"; shift 2 ;;
    --docs-dir) DOCS_DIR="${2:?--docs-dir needs a path}"; shift 2 ;;
    --also) EXTRA+=("${2:?--also needs a path}"); shift 2 ;;
    --ack-file) ACK_FILE="${2:?--ack-file needs a path}"; shift 2 ;;
    --claims-ack-file)
      CLAIMS_ACK_FILE="${2:?--claims-ack-file needs a path}"
      CLAIMS_ACK_SET=1; shift 2 ;;
    --claims) CLAIMS=1; shift ;;
    --show-relocated) SHOW_RELOCATED=1; shift ;;
    --candidates) CANDIDATES="${2:?--candidates needs a path}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1" >&2; usage >&2; exit 1 ;;
  esac
done

# Cleared before anything can refuse, so the file exists only if this run
# wrote it: the pass reads it as this curation's, and an earlier run's records
# left beside an exit 1 or 2 would be judged as if they were.
if [ -n "$CANDIDATES" ] && [ -e "$CANDIDATES" ]; then
  rm -f -- "$CANDIDATES" || { echo "ERROR can't clear --candidates $CANDIDATES" >&2; exit 2; }
fi

# Naming the warrant file without turning the check on is a usage error, not a
# no-op: the file would go unread, its malformed entries unrefused, and the run
# would report a clean claim column it never computed. Silence is the wrong
# answer twice over here — this script refuses a typo'd warrant rather than
# ignoring it, and a flag that quietly does nothing is the same mute failure.
if [ "$CLAIMS_ACK_SET" -eq 1 ] && [ "$CLAIMS" -eq 0 ]; then
  echo "ERROR --claims-ack-file needs --claims; without it the file is never read" >&2
  exit 1
fi
# The same rule for the output: without --claims a `tighten` entry is refused,
# so --candidates would only ever write an empty file that reads as "nothing
# was tightened".
if [ -n "$CANDIDATES" ] && [ "$CLAIMS" -eq 0 ]; then
  echo "ERROR --candidates needs --claims; a \`tighten\` entry is refused without it" >&2
  exit 1
fi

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

# Named from where the caller stands, so resolved before the cd below.
case "$CANDIDATES" in
  "" | /*) ;;
  *) CANDIDATES="$PWD/$CANDIDATES" ;;
esac

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "ERROR not inside a git repository" >&2; exit 2; }
cd "$ROOT" || { echo "ERROR cannot cd to $ROOT" >&2; exit 2; }

DOCS_DIR="$(ctx_docs_dir "$ROOT" "$DOCS_DIR")"

# A file named with --file need not still EXIST. Autodetection does — a repo
# with no policy file is a usage error — but a doc split deletes its source by
# construction (`docs/API.md` -> `docs/api/*.md`), and requiring the working-tree
# file made --file unusable for exactly the case it is the right tool for: the
# explicit argument fell through to the message below and reported "no policy
# file found (looked for AGENTS.md, CLAUDE.md)" for a path the caller had named.
# Nothing is weakened by allowing it: existence AT --base is still required, two
# checks down, and with no file now the inline set is empty, so every line has to
# turn up in a destination.
if [ -z "$POLICY" ]; then
  for cand in AGENTS.md CLAUDE.md; do
    [ -f "$cand" ] && { POLICY="$cand"; break; }
  done
  if [ -z "$POLICY" ]; then
    echo "ERROR no policy file found (looked for AGENTS.md, CLAUDE.md under $ROOT)" >&2
    exit 1
  fi
fi

TMP="$(mktemp -d)" || { echo "ERROR mktemp failed" >&2; exit 2; }
trap 'rm -rf "$TMP"' EXIT

# The pre-curation policy file. A symlink blob would give the link target rather
# than content, the same trap ctx_prev_bytes closes for the guard.
MODE="$(git ls-tree "$BASE" -- "$POLICY" 2>/dev/null | awk '{print $1; exit}')" || MODE=""
case "$MODE" in
  100644|100755) ;;
  '') echo "ERROR $POLICY does not exist at $BASE — nothing to compare against" >&2; exit 2 ;;
  *) echo "ERROR $BASE:$POLICY is mode $MODE, not a regular file" >&2; exit 2 ;;
esac
git show "$BASE:$POLICY" >"$TMP/before" 2>/dev/null || {
  echo "ERROR cannot read $BASE:$POLICY" >&2; exit 2; }
# The base as a full commit, for `# @run base=` groups in the ack files (#579):
# a group is consulted only on a run whose base its stamp names. Read once here,
# where the revision is known to resolve, rather than in the reader.
BASE_SHA="$(git rev-parse --verify --quiet "$BASE^{commit}" 2>/dev/null)" || BASE_SHA=""

# Destinations: the policy file itself (content that stayed), every live
# reference doc, and anything named with --also.
: >"$TMP/dests"
if [ -f "$POLICY" ]; then
  printf '%s\n' "$POLICY" >>"$TMP/dests"
else
  # Said out loud, because "0 still inline" out of 40 is indistinguishable in
  # the report from a file that was emptied in place, and the two want
  # different review.
  echo "note: $POLICY no longer exists — every line must be in a destination."
fi
if [ -d "$DOCS_DIR" ]; then
  # Gate-like: this find populates the destination list, and a partial failure
  # silently shrinks it — lines that WERE relocated then report as LOST and the
  # run is blocked citing the wrong cause. Tempfile plus explicit exit-code
  # capture, the FIND_RC pattern from measure-context.sh and docs/STYLE.md,
  # because a process substitution's exit code is invisible to the parent shell.
  FIND_RC=0
  find "$DOCS_DIR" -type f -name '*.md' >"$TMP/docfiles" 2>"$TMP/find.err" || FIND_RC=$?
  if [ "$FIND_RC" -ne 0 ]; then
    echo "ERROR find over $DOCS_DIR failed (exit $FIND_RC): $(cat "$TMP/find.err")" >&2
    exit 2
  fi
  [ -s "$TMP/find.err" ] && echo "WARN find over $DOCS_DIR: $(cat "$TMP/find.err")" >&2
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    ctx_is_archival "$d" && continue
    printf '%s\n' "$d" >>"$TMP/dests"
  done <"$TMP/docfiles"
fi
for e in ${EXTRA[@]+"${EXTRA[@]}"}; do
  if [ -f "$e" ]; then printf '%s\n' "$e" >>"$TMP/dests"
  else echo "WARN --also $e is not a file; ignoring" >&2; fi
done
sort -u "$TMP/dests" >"$TMP/dests.u"

RC=0
python3 - "$TMP/before" "$POLICY" "$TMP/dests.u" "$SHOW_RELOCATED" "$ACK_FILE" \
  "$DOCS_DIR" "$CLAIMS" "$CLAIMS_ACK_FILE" "$CANDIDATES" "$BASE_SHA" <<'PY' || RC=$?
import json
import os
import re
import subprocess
import sys
from collections import Counter

(before_path, policy, dests_path, show, ack_path, docs_dir, claims_on,
 claims_ack_path, candidates_out, base_sha) = sys.argv[1:11]
base_sha = base_sha.lower()
# The target as a `file=` names it: `--file ./AGENTS.md` and `AGENTS.md` are
# one target, and the header this script prints must be one check-seams.sh
# reads the same way (CR 2378).
run_target = os.path.normpath(policy)
claims_on = claims_on == "1"

# Why an unaccounted line was legitimate. A CLOSED set on purpose: the point of
# this file is to record a judgement, and free text would make it a mute
# allowlist — the same file minus the only part a reviewer can check. The first
# two are compulsory edits the skill itself forces (#111); the next three were
# already the warrants the LOST message names in prose, and had nowhere to live.
# `tighten` is the sixth and the only one that is not self-limiting, which is why
# it is the only one carrying a precondition: see REQUIRES_CLAIMS (#250).
# `index` is the seventh, and the first this script CHECKS rather than records:
# its evidence is mechanical, so it is verified line by line (#282) — see
# CHECKED and index_evidence().
WARRANTS = ("retarget", "rename", "duplicate", "disproven", "default", "tighten",
            "index")

# Warrants that name an edit the run cannot certify for itself, and what each
# needs before it counts. `tighten` is claimed ABOUT the author's own rewrite —
# unlike `retarget`/`rename`, which the skill compels, and unlike
# `duplicate`/`disproven`/`default`, which point at evidence outside the entry.
# The atom check is that outside evidence, so the warrant is refused without it.
REQUIRES_CLAIMS = ("tighten",)

# Warrants whose evidence is checked here, against the lost line and the file
# as it is now, rather than trusted to the entry. A failed check is a refusal.
CHECKED = ("index",)

# The claim file's vocabulary is the loss file's minus `tighten`: warranting a
# dropped atom with the very warrant the atom check exists to gate would close
# the loop the gate is there to open. Minus `index` too: its evidence is a LINE
# extended in place, and an atom has no line to extend, so in the claim file it
# would be the one entry nothing could check.
CLAIM_WARRANTS = tuple(w for w in WARRANTS if w not in REQUIRES_CLAIMS + CHECKED)

# Below this, a line shared by the policy file and a destination is structure,
# not duplicated content: fences, `---`, `## Detail Docs`, one-word bullets.
# Without a floor the copied-not-moved note is hundreds of lines of noise, and a
# note nobody reads finds nothing — which is how six real copies shipped.
DUP_MIN_CHARS = 40

# The same reasoning applied to an acknowledgement's CONTENT, which is matched as
# a substring. Kept low deliberately: the real breadth guard is the over-broad
# refusal further down, which counts what an entry ACTUALLY matched rather than
# guessing from its length. This floor only rules out the degenerate case a hit
# count cannot catch — an entry so short that matching one line today is luck.
#
# It guards SUBSTRING matching, and that is all it guards (#283). `ly l`
# matching one line is luck; `}` matching the line `}` is not — a line under
# the floor is still identified exactly by its whole text. So below the floor
# an entry is matched by equality (`reaches()`); without that, a deleted code
# block could never reach `ok` once it took a closer or a fence opener with it,
# however carefully every line it deleted had been judged — #278's problem, at
# the short end. One that is part of a line this run lost and left unwarranted
# is refused, after charging (the fragment refusal).
WARRANT_MIN_CHARS = 8

# Two groups — the hashes and the title — as check-counts.sh has it, so the two
# copies are one definition (#275). Only the title is read here; the level is
# erased by normalise() on purpose, since a `###` promoted to its own doc's `##`
# is the same heading.
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
# Every leading `../` on a link target, not just the first. `.replace("](../",
# "](")` erased exactly one level: str.replace scans the ORIGINAL string and
# resumes past each replacement, so `](../../plugins/x)` matched at index 0 and
# kept its second level. A doc split (`docs/API.md` -> `docs/api/part.md`) moves
# content one level deeper than a demotion does, and every link-carrying line
# then reported LOST — 172 of them on the run that found this, all false. A
# report that wrong is worse than no check, because a reader who learns to
# ignore it will ignore a real loss in it.
LINK_DEPTH = re.compile(r"\]\((?:\.\./)+")
# The mirror direction, and the one #119 could not see. A DEMOTION does not add
# `../`; it REMOVES a directory prefix, because the target it points at is
# already inside the directory the content moved into: `](docs/OTHER.md)` in a
# root policy file becomes `](OTHER.md)` once the bullet lives in docs/STYLE.md.
# That is the operation this skill recommends most often, and every link-carrying
# bullet it moved reported LOST — one run needed 12 `retarget` warrants for
# nothing else (#137).
#
# Erased for ONE prefix only: the reference-doc root this run was given. That is
# the directory content is relocated INTO, so it is the only prefix a sanctioned
# move can remove; `](lib/x.md)` -> `](x.md)` is a repoint and still reports. The
# residual cost is named rather than hidden — `](docs/X.md)` and `](X.md)` now
# compare equal, so a link repointed between those two exact paths is invisible
# here, and a demotion into a SUBdirectory of the root still reports, because
# only the root itself is erased. Every relaxation of whole-line matching is paid
# out of the strength of the only gate that can see content loss, and this is the
# smallest coin that buys the demotion case.
#
# The prefix a link actually carries is the docs root seen FROM THE FILE THE LINK
# IS WRITTEN IN, which is not the repo-relative --docs-dir string unless the
# policy file sits at the repo root. Built from the repo-relative string alone,
# this fix could not fire for any skill curating its own surface: the run passes
# `--docs-dir skills/x/references`, SKILL.md writes `](references/X.md)`, the
# pattern was `](skills/x/references/`, and the substitution was a no-op on the
# 21 links that needed it. So two prefixes are erasable, not one — the root as
# the policy file sees it, and as the repo root sees it, because content moves
# between exactly those two vantage points. They are the SAME string in the
# canonical shape (`AGENTS.md` + `docs`), so nothing widens there. Leading `../`
# is dropped from either because LINK_DEPTH has already erased it by then.
def _erasable_prefixes(docs, pol):
    seen = []
    for cand in (docs, os.path.relpath(docs, os.path.dirname(pol) or ".")):
        cand = os.path.normpath(cand).strip("/")
        while cand.startswith("../"):
            cand = cand[3:]
        if cand and cand not in ("..", ".") and cand not in seen:
            seen.append(cand)
    return sorted(seen, key=len, reverse=True)


_roots = _erasable_prefixes(docs_dir, policy)
LINK_ROOT = (re.compile(r"\]\((?:"
                        + "|".join(re.escape(r) for r in _roots) + r")/")
             if _roots else None)

# A frontmatter key, loosely: `name:`, `  version: "1.7"`, or a `- ` list item.
# Loose on purpose — the point is not to validate YAML but to tell a metadata
# block from a document that opens with a thematic rule.
YAML_ISH = re.compile(r"^(?:\s+\S|-\s|[\w.$-]+\s*:)")

def strip_frontmatter(lines):
    """Drop a leading YAML frontmatter block. Returns (lines, how many dropped).

    Phase 7 REQUIRES bumping SKILL.md's frontmatter `version` whenever a change
    would alter what a run does, and Phase 6 then reported the old
    `version: "1.6"` as a line that existed at --base and exists nowhere now.
    The run that follows the skill's own instructions could not pass the skill's
    own gate, and the warrant file cannot absorb it: #111 shipped a CLOSED
    vocabulary and none of the five warrants means "this field is required to
    change" (#136).

    Frontmatter is metadata the run is TOLD to change, not the prose and
    pointers this check exists to protect, so it is not compared at all — on
    either side, or a body line could be "relocated" into a destination's
    metadata block and pass.

    A document may legitimately open with a `---` thematic rule, and swallowing
    everything up to the next one would hide real content. So a block counts
    only when it is closed AND everything in it reads as YAML.
    """
    if not lines or lines[0].strip() != "---":
        return lines, 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            body = [x for x in lines[1:i] if x.strip()]
            if body and all(YAML_ISH.match(x) for x in body):
                return lines[i + 1:], i + 1
            return lines, 0
    return lines, 0

def delink(line):
    """Erase the link re-aiming a move forces, in both directions.

    Factored out because a link TARGET is one of the atoms --claims compares,
    and an atom normalised differently from the line it sits on would report a
    demoted link as a dropped claim on every run that moved one — the #119/#137
    false-LOST storm, reproduced one layer down.
    """
    line = LINK_DEPTH.sub("](", line)
    if LINK_ROOT is not None:
        line = LINK_ROOT.sub("](", line)
    return line


# --- atoms (--claims) -----------------------------------------------------
# The tokens a faithful rewrite must carry across. Deliberately narrow, for the
# reason verify-facts.sh gives about its own FALSE verdict: a claim list padded
# with prose teaches its reader to skim, and this one is the sole evidence
# behind the `tighten` warrant. Every atom here is checkable and its loss is
# real; nothing here is a judgement call about wording, which is exactly the
# thing whole-line matching already refuses to arbitrate.
# Capturing, so the walk below can close a fence only on the marker that opened
# it: a `~~~` inside a ``` block — a gate's own output, a doc showing example
# markdown — is content, and toggling on either kind flipped the state and keyed
# the rest of the file by the fenced rules. One line, keyed differently in two
# files, is the disagreement #275 is about; this definition is pinned identical
# across the three scripts that carry it by test_heredoc_twins.py.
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


# Single-backtick spans only. A span cannot contain a backtick or span a line,
# so this leaves ``code with ` inside`` alone rather than mis-splitting it.
CODE_SPAN = re.compile(r"`([^`\n]+)`")
# `#412` and `owner/repo#569`. Two digits minimum, matching the seam
# convention, and the digits must abut the `#` — so `## Heading` and `# 2026
# plan` are not issue references.
ISSUE_REF = re.compile(r"(?<![\w#])((?:[\w.-]+/[\w.-]+)?#\d{2,})")
LINK_TARGET = re.compile(r"\]\(([^)\s]+)")
BARE_URL = re.compile(r"(?<![(\w])(https?://[^\s)>\]]+)")
# Sentence punctuation a URL collects at the end of a prose line and does not own.
URL_TRAILING = ".,;:!?'\""


def atoms_of(lines, skip_fenced=True):
    """Every atom in `lines`, as a set, with the line each first appeared on.

    Returns (set, {atom: line}) — the map is for the report, so a dropped atom
    can be shown in the context it was dropped from rather than alone.

    Fenced blocks are skipped on the BASE side and read on the DESTINATION side,
    and the asymmetry is the point. Skipping them at base stops a deleted code
    block being reported twice — once as LOST, once as a dropped atom, the
    second adding nothing. Skipping them in a destination reported a claim as
    dropped when it was plainly present: `Run `uv sync --frozen` first.`
    tightened into a fenced bash block is an ordinary class-C move, and every
    atom of it came back DROPPED. A false failure in a safety gate is worse than
    no gate, because a reader who learns to ignore this report will ignore a
    real loss in it — the lesson #119 already paid for.

    Reading fences only on the destination side can only ever REDUCE what is
    reported, so it cannot manufacture a drop. What it can do is call an atom
    present because it turns up in some unrelated code sample; that is the
    presence-anywhere standard whole-line matching already applies, not a new
    weakness.
    """
    found, origin, opener = set(), {}, None
    for raw in lines:
        opener, marker = fence_toggle(raw, opener)
        if marker:
            continue
        # A marker of the OTHER kind inside a fence falls through as content.
        if opener is not None:
            if skip_fenced:
                continue
            # Inside a fence the WHOLE LINE is the code. There are no backticks
            # delimiting a span — that is what the fence replaced — so reading
            # fenced lines and running the span regex over them finds nothing,
            # which is how the first attempt at this asymmetry still reported
            # `uv sync --frozen` as dropped. The line itself is the atom.
            code = raw.strip()
            if code:
                found.add(code)
                origin.setdefault(code, code)
            continue
        line = delink(raw.strip())
        if not line:
            continue
        hits = [m.group(1).strip() for m in CODE_SPAN.finditer(line)]
        hits += [m.group(1) for m in ISSUE_REF.finditer(line)]
        hits += [m.group(1) for m in LINK_TARGET.finditer(line)]
        hits += [m.group(1).rstrip(URL_TRAILING) for m in BARE_URL.finditer(line)]
        for a in hits:
            if not a:
                continue
            found.add(a)
            origin.setdefault(a, raw.strip())
    return found, origin


def normalise(raw):
    """One line -> its comparable form, or "" when it carries no content.

    Exactly two differences a move legitimately forces are erased:

      link depth    a block moving between directories re-aims its relative
                    links, so `](tests/x.py)`, `](../tests/x.py)` and
                    `](../../tests/x.py)` are the same line at three depths, and
                    a link INTO the docs root loses that prefix when the block
                    lands inside it. Depth is erased in both directions and at
                    any amount; the target after it is not, so a repointed link
                    is still a difference.
      heading level a `###` subsection promoted to its own document's `##`.

    Heading text is tagged rather than merely stripped of its hashes. Stripping
    alone would let a `# comment` inside a fenced block collide with the prose
    line `comment`, which is a false match in the direction that hides loss.
    """
    line = raw.strip()
    if not line:
        return ""
    line = delink(line)
    m = HEADING.match(line)
    return "H:" + m.group(2).strip() if m else line

try:
    before = open(before_path, encoding="utf-8", errors="replace").read().splitlines()
    before, front_skipped = strip_frontmatter(before)
    dest_paths = [p for p in open(dests_path, encoding="utf-8").read().splitlines() if p]
    # A SET of whole lines per destination, not the raw text. Substring matching
    # against the text was the original implementation and it was far weaker than
    # it looked: a dropped line counted as "relocated verbatim" whenever it
    # happened to appear as a fragment inside unrelated prose. Measured on a
    # five-line deletion, four of the five passed — `1. Commit and push` matched
    # inside "Step 9: 1. Commit and push when ready.", and a bare ``` matched
    # almost anything. Short and common lines were effectively unchecked, and a
    # policy file is mostly those.
    dests = {}
    # Atoms are pooled across ALL destinations rather than kept per file. An
    # atom is evidence that a claim survived the rewrite SOMEWHERE, which is the
    # same standard whole-line matching already applies; asking it to survive in
    # a particular file would fail every tightening that also demoted.
    dest_atoms = set()
    # The target's own lines as they are now, raw, which only the `index`
    # warrant reads: its evidence is one line of this file, not a set (#282).
    current = []
    for path in dest_paths:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
        lines, _ = strip_frontmatter(lines)
        dests[path] = {n for n in (normalise(l) for l in lines) if n}
        if path == policy:
            current = lines
        if claims_on:
            dest_atoms |= atoms_of(lines, skip_fenced=False)[0]
    base_atoms, atom_origin = atoms_of(before) if claims_on else (set(), {})
except OSError as exc:
    print(f"ERROR {exc}", file=sys.stderr)
    sys.exit(2)

# Every base line as the report prints it — the text a lost line carries, and so
# the text a whole-line entry must equal (#283).
base_lines = [r.strip() for r in before if r.strip()]


def applies_here(scope):
    """Is an entry with this PATH scope about the target this run reads?

    One definition for every place that asks, loss file and claim file alike:
    an unscoped entry reaches every target, a scoped one only a --file its PATH
    is a substring of (#139)."""
    return scope is None or scope in policy


def reaches(content, line):
    """Does an entry's CONTENT reach this lost line?

    As a substring from WARRANT_MIN_CHARS up, and by equality below it (#283).
    Below the floor no fragment identifies a line, but a whole text does, so a
    short entry may reach only a line that is exactly its text: `}` reaches
    every lost `}` — copies of one line, one judgement (#278) — and never
    `return {}`. Whether a short entry that reaches nothing is refused is the
    fragment refusal's question, after charging; this one is only what an
    entry can reach."""
    if len(content) < WARRANT_MIN_CHARS:
        return content == line
    return content in line

# Acknowledgement entries, refused rather than ignored when malformed. A typo'd
# warrant that merely failed to match would report as an ordinary loss and send
# the run hunting for content that is fine; refusing also errs toward NOT
# passing, which is the only safe direction for a file that can turn exit 3
# into exit 0.
#
# Two forms, told apart by whether the FIRST field names a warrant — never by
# counting separators, which would truncate any entry whose judged line contains
# a `::`:
#
#   WARRANT :: CONTENT           every target
#   PATH :: WARRANT :: CONTENT   only runs whose --file contains PATH
#
# The scoped form exists because this file is per-repo while --file is
# per-target, so an entry judged against AGENTS.md reported "matched nothing" on
# the next run against a SKILL.md — the stale-entry warning, which is the thing
# that makes expiry trustworthy, firing on entries that were simply about
# another target (#139). PATH is matched as a substring of the target, the same
# way .skills/context-seams-ok pins an entry to one file. Scoping only ever
# NARROWS what an entry can reach.
# A RUN GROUP (#579). An entry records a judgement about one run's diff, and
# nothing tied it to that run: once the run merged, every later sweep reported
# it "matched nothing", because the line it warranted is gone — which is what
# the run did. One repo pruned 7 such entries by hand, and a "0 matched-nothing
# on main" ratchet could not hold after any run that wrote one. Worse, an
# unpruned entry is still CONSULTED: a later run losing a line its CONTENT
# reaches is warranted by a judgement that was never about it.
#
#   # @run base=<sha> file=<target>     either key, or both
#   ...entries...
#   # @run end                          back to unstamped
#
# A group runs to the next `# @run` line. `base=` (7+ hex) is consulted on a
# run whose --base is that commit or an ancestor of it — see stamp_kind() —
# and on any other run the group is HISTORICAL: not consulted, counted on its
# own line, never stale.
# `file=` is a PATH scope for every entry in the group, an entry's own PATH
# still applying too. A comment, so every reader that predates it — an older
# vendored copy of this script, check-counts.sh, the eval miner — reads the
# entries as unstamped, which is exactly today's reading. A line that looks
# like a header and is not one is WARNED about and read as the comment it
# always was: refusing it would turn a legal ledger into an error. The same
# grammar is read by check-seams.sh; the two readers are twins.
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


def parse_ack(path, warrants, unit):
    """Read an acknowledgement file. Returns (entries, malformed, historical).

    `historical` holds the entries of a `# @run base=` group stamped for
    another base, as (warrant, content, scope, stamp): never consulted.

    Shared by the loss file and the claim file, because two files with the same
    grammar and two parsers is how they drift: the scoped form (#139) would have
    had to be found and fixed twice. What differs between them is passed in —
    the vocabulary and the noun for the error messages — and nothing else does.

    No length is malformed here (#283). A loss-file entry under the floor
    matches whole lines only, so it cannot hit one by luck, and the one short
    shape that IS refused — part of a line this run lost and left unwarranted —
    is a fact about the run, not the entry, so it waits for the charging below.

    A MISSING file is not an error: most repos will never have one, and the
    default path must not turn every clean run into an infrastructure failure.
    A file that exists and then fails mid-read is a different thing and is left
    to propagate. The version this was factored out of swallowed both, which
    silently truncated the warrant list at the bad line — and a warrant list
    that is quietly shorter than the file says is precisely what this file
    cannot be allowed to be.
    """
    entries, malformed, historical = [], [], []
    group = None
    try:
        fh = open(path, encoding="utf-8")
    except OSError:
        return entries, malformed, historical
    with fh:
        for lineno, raw in enumerate(fh, 1):
            raw = raw.rstrip("\n")
            if not raw.strip():
                continue
            if raw.lstrip().startswith("#"):
                m = RUN_HEADER.match(raw.strip())
                if m:
                    kind, val = parse_run_header(m.group(1), m.group(2))
                    if kind == "bad":
                        # Closed, not carried: a header that was meant to end
                        # or replace the group above must not leave its stamp
                        # on the entries below it (CR 2376).
                        print(f"WARN {path}:{lineno}: not a `# @run` group "
                              f"header ({val}) — read as a plain comment, and "
                              "the group above it is closed: entries below "
                              "are unstamped until the next header",
                              file=sys.stderr)
                        group = None
                    else:
                        group = val
                continue
            head, sep, tail = raw.partition("::")
            scope, warrant, content = None, head.strip(), tail.strip()
            if sep and warrant not in warrants and "::" in tail:
                second, _, rest = tail.partition("::")
                scope, warrant, content = warrant, second.strip(), rest.strip()
            if not sep:
                why = f"no `::` — an entry is `WARRANT :: {unit}`"
            elif scope is not None and not scope:
                why = ("empty PATH — an entry scoped to nothing matches every "
                       "target; drop the PATH half instead")
            elif warrant not in warrants:
                # Name the form it was read as. A three-field entry whose
                # warrant is typo'd is otherwise reported against a field the
                # author thought was a path.
                form = f" (read as `PATH :: WARRANT :: {unit}`)" if scope else ""
                why = (f"unknown warrant '{warrant}'{form} — one of: "
                       + ", ".join(warrants))
            elif not content:
                why = (f"empty {unit} — an entry with no {unit.lower()} matches "
                       "everything")
            else:
                # A group's target first: a group judged for another file sits
                # out under that file's name, which is the more useful thing to
                # say on a run against this one. Its own PATH, when it has one
                # and the group's target applies, still narrows it.
                if group and group["file"] and group["file"] not in run_target:
                    scope = group["file"]
                elif group and group["base"] and stamp_kind(
                        group["base"]) != "current":
                    historical.append((warrant, content, scope, group["base"],
                                       stamp_kind(group["base"])))
                    continue
                # A group whose target applies scopes an entry that has no
                # PATH of its own (CR 2382): it IS about this target, so an
                # entry matching nothing is stale, never "ambiguous — add a
                # PATH scope" for a scope the header already gives.
                if group and group["file"] and scope is None:
                    scope = group["file"]
                entries.append((warrant, content, scope))
                continue
            malformed.append((lineno, raw.strip()[:100], why))
    return entries, malformed, historical


def refuse_malformed(path, malformed):
    if not malformed:
        return
    print(f"ERROR {path} has {len(malformed)} malformed entry(ies):",
          file=sys.stderr)
    for lineno, text, why in malformed:
        print(f"  line {lineno}: {why}", file=sys.stderr)
        print(f"    {text}", file=sys.stderr)
    sys.exit(1)


entries, malformed, historical = parse_ack(ack_path, WARRANTS, "CONTENT")
refuse_malformed(ack_path, malformed)

# An atom is matched WHOLE against a set, so neither refusal the loss file runs
# after charging applies: a set element cannot be over-broad, and `#41`
# identifies itself at three characters, so no atom is a fragment of another.
claim_entries, claim_malformed, claim_historical = parse_ack(
    claims_ack_path, CLAIM_WARRANTS, "ATOM") if claims_on else ([], [], [])
refuse_malformed(claims_ack_path, claim_malformed)

inline = dests.get(policy, set())
others = [p for p in dest_paths if p != policy]
kept, relocated, lost, duplicated = 0, {}, [], []

for raw in before:
    line = normalise(raw)
    if not line:
        continue
    if line in inline:
        kept += 1
        # Still inline AND in a destination: copied rather than moved. This
        # check is satisfied by presence ANYWHERE, so without this it sees
        # nothing — and check-seams and links.dead do not look at all.
        if len(line) >= DUP_MIN_CHARS:
            also = [p for p in others if line in dests[p]]
            if also:
                duplicated.append((raw.strip(), also))
        continue
    where = next((p for p in others if line in dests[p]), None)
    if where:
        relocated.setdefault(where, []).append(raw.strip())
    else:
        lost.append(raw.strip())

# A warrant only ever reaches a line that is ALREADY unaccounted for, so it can
# neither mask a relocation nor manufacture one. The LONGEST entry that reaches
# a line is charged with the hit, which is what makes an entry's blast radius
# visible below; file order breaks only a tie. First-match let an earlier run's
# prefix entry shadow the specific one a later rewrite of the same line wrote
# below it, and then called that one redundant (#347).
#
# A scoped entry sits out a run against another target entirely: it cannot
# warrant a line here, and it is not accused of having gone stale here either,
# which is the whole point of the form.
in_scope, out_of_scope = [], []
for i, entry in enumerate(entries):
    if applies_here(entry[2]):
        in_scope.append(i)
    else:
        out_of_scope.append(entry)

warranted, unwarranted = [], []
charged = [[] for _ in entries]
reached_by = {}
for line in lost:
    # max() keeps the first of equal keys, so a tie falls back to file order.
    reaching = [i for i in in_scope if reaches(entries[i][1], line)]
    if not reaching:
        unwarranted.append(line)
        continue
    idx = max(reaching, key=lambda i: len(entries[i][1]))
    warranted.append((entries[idx][0], line))
    charged[idx].append(line)
    reached_by[line] = (idx, reaching)

# A warrant that cannot certify itself is refused when its evidence was not
# gathered, rather than downgraded to a warning — warnings ride in stdout, where
# the exit code and the ledger row do not read them, which is the lesson the
# over-broad refusal below already paid for. Checked against the entries this
# run CHARGED: a `tighten` that warrants nothing here — judged for another
# target, or outranked by a longer entry — is not this run's claim to make, and
# demanding --claims for it made an unscoped one left by a policy-file run
# refuse every per-doc run that tightened nothing (#338).
ungated = sorted({entries[i][0] for i in in_scope
                  if charged[i] and entries[i][0] in REQUIRES_CLAIMS}
                 ) if not claims_on else []
if ungated:
    print(f"ERROR {ack_path} uses {', '.join(ungated)} without --claims.",
          file=sys.stderr)
    print("  A rewrite in place is the one edit a run can always claim about "
          "itself, so\n  the warrant is gated on evidence the rewrite cannot "
          "produce: re-run with\n  --claims, which checks that every atom of "
          "the rewritten lines survived.", file=sys.stderr)
    sys.exit(1)

# A short entry that is part of a line this run lost, and left unwarranted, is
# REFUSED (#283). Below the floor an entry matches whole lines only, so `ly l`
# beside a lost `only line` reaches nothing, while whoever wrote it believes
# that line judged. It is the one shape where an entry's failure to match is
# the run's failure to pass, so it is named as the entry's fault rather than
# left to read as an ordinary loss.
#
# Only there — not wherever the text occurs at --base, which is where this
# refusal first looked. Short texts occur everywhere, `fi` inside `file` and
# `)` in most prose, so that refused an entry's own expiry: a curation that
# warranted `disproven :: fi` deleted that `fi`, the next run's --base still
# held `file`, and every run from then on exited 1 on an entry this file
# promises only to report (#139, #251). An entry equal to a --base line is not
# a fragment at all, and one that is part only of lines kept, moved or
# warranted has no loss riding on it; both land in the report below. Checked
# after charging, which a fragment cannot change: it matches nothing.
whole = set(base_lines)
fragments = []
for i in in_scope:
    warrant, content, _ = entries[i]
    if len(content) >= WARRANT_MIN_CHARS or content in whole:
        continue
    part_of = next((line for line in unwarranted if content in line), None)
    if part_of is not None:
        fragments.append((warrant, content, part_of))
if fragments:
    print(f"ERROR {ack_path} has {len(fragments)} entry(ies) too short to "
          "identify the lost line each is part of:", file=sys.stderr)
    for warrant, content, line in fragments:
        print(f"  {warrant} :: {content}", file=sys.stderr)
        print(f"    is {len(content)} characters and only part of "
              f"`{line[:70]}` — under {WARRANT_MIN_CHARS} an entry must be a "
              "whole line, which it\n    then matches exactly; at least "
              f"{WARRANT_MIN_CHARS} characters are needed to identify one line "
              "by a fragment", file=sys.stderr)
    print("  Name the lost line whole. If an entry's own line is gone, prune it; "
          "if it was\n  judged for another target, scope it: "
          "PATH :: WARRANT :: CONTENT", file=sys.stderr)
    sys.exit(1)

# An entry that covers more than one line is REFUSED, not warned about. Breadth
# is the whole attack surface here: `retarget :: e` matched every dropped line
# in a repo and turned exit 3 into exit 0 with `lost: 0`, while the warning that
# said so rode along in stdout where no gate reads it. This file is the only
# thing that can convert a content-loss failure into a pass, so it gets the same
# treatment malformed syntax already gets — refusal, which errs toward NOT
# passing. An acknowledgement is ONE judged line; two lines are two judgements.
#
# Counted in LINES, though, not in occurrences (#278). `lost` has a row per
# base-line occurrence, and a deleted code sample repeats its lines — three
# constructor examples sharing `self.metadata = metadata` — so every entry
# naming a repeated line was charged each copy and refused, and a run that had
# judged every line it deleted still could not reach `ok`. Copies of one line
# are one judgement. They are copies when their TEXT is identical, as the report
# prints it, and not when only their normalised forms are: normalise() equates
# `](docs/X.md)` with `](X.md)` because a move forces that difference, but in
# one base file they are two links to two targets, and folding them would let
# one entry wave both through.
broad = [(w, c, sorted(set(h)), len(h)) for (w, c, _), h in zip(entries, charged)
         if len(set(h)) > 1]
if broad:
    print(f"ERROR {ack_path} has {len(broad)} over-broad entry(ies) — an "
          "acknowledgement covers ONE judged line:", file=sys.stderr)
    for warrant, content, lines, hits in broad:
        copies = f" ({hits} with copies)" if hits > len(lines) else ""
        print(f"  {len(lines)} lines matched{copies}: {warrant} :: "
              f"{content[:70]}", file=sys.stderr)
        print("    split it into one entry per line — the copies of a line need "
              "only one —\n    or narrow the content so it identifies a single "
              "line", file=sys.stderr)
        # Narrowing cannot help when one matched line is part of another:
        # every substring of `return f()` is in `return f() or {}` too, and
        # deleted code nests lines that way. A line is charged to the LONGEST
        # entry reaching it, so an entry naming the longer line whole is the
        # remedy, wherever it sits, and advice that cannot be followed is no
        # advice.
        nested = next(((a, b) for a in lines for b in lines
                       if a != b and a in b), None)
        if nested:
            print(f"    `{nested[0][:60]}` is part of a longer lost line, so "
                  "no narrowing separates them:\n    add an entry naming "
                  f"`{nested[1][:60]}` whole — a line is charged to\n"
                  "    the longest entry that reaches it", file=sys.stderr)
    sys.exit(1)

# --- the index warrant (#282) ---------------------------------------------
# Phase 5 gives every doc in links.unindexed (and every orphan) an index entry,
# and where a repo groups several docs on one line that means extending the
# line in place. The old line is then present nowhere, and no warrant before
# this one was honest about it: nothing moved, so not `retarget`; the same
# claims plus one in MORE words, so not `tighten`; not verbatim anywhere, so not
# `duplicate`. CannObserv/archiver's run had to record `no_loss: null` for an
# index repair its own routing probe had just measured at 0/24 -> 22/24 — #250's
# problem again: the skill prescribing an edit its own gate cannot score.
#
# What the edit leaves behind is mechanical, so the warrant is CHECKED here,
# not trusted. It holds when one line of --file as it is now
#
#   keeps every word and every atom of the lost line — extended, with nothing
#     removed. Counted, not placed: `A and B` becoming `A, B and C` moves the
#     `and`, and a test of order would refuse the most ordinary way a list
#     grows. The cost, named rather than hidden, is that a reordering passes
#     as well — `A before B` read back as `B before A`, with a link. Words,
#     not only atoms: a prose line carries no atom, and an atoms-only test
#     would let any lost prose line be "extended into" any index line that
#     gained a link; and
#   adds, among atoms, only links to docs --file did not link at --base, with
#     their own labels — at least one. Plain words may come with them, since a
#     one-line description routes as well as a full line (#274); a new span,
#     issue reference or other link is a new claim, and is not an index repair.
#
# "Did not link at --base" is links.unindexed plus links.orphans when --file is
# the policy file, and the same question asked of --file when it is not. It is
# read with a pattern of this script's own rather than measure-context.sh's
# extractor (the two cannot share code, and a second parser is how two gates
# come to disagree), so the ways the two differ have to fall on one side: this
# reading may count a doc as linked when measure-context.sh would not, never
# the reverse — fewer docs eligible, never more. It catches a `](…)` inside
# code or with no label, which only errs that way. It must also allow what
# measure-context.sh allows, and that is why BASE_LINK is not LINK_TARGET:
# measure-context.sh accepts a padded destination, `[l](  docs/X.md )`, and the
# atom pattern, which starts at the first character after `](`, missed it — a
# doc already indexed was then eligible, and `index` certified re-linking it.
# LINK_TARGET stays as it is; an atom's shape is another question.
# Eligible docs are the destinations this run searched: --docs-dir's live docs
# and anything named with --also, which is where an index points.
#
# The second shape (#338 point 2): a demotion moves content into a doc an index
# line already links, and the line then under-describes it. Rewording it fails
# the first shape (words changed), and neither `retarget` (the link did not
# move) nor `tighten` (more claims, not fewer words) is true of it. Its evidence
# is mechanical too: `relocated` already says which docs received lines. Both
# lines are INDEX lines, list items opening with their link, so a prose rule
# that links the doc cannot borrow the reword. The holder is a line this run
# WROTE (absent at --base, so an untouched line that happens to link the doc
# cannot vouch for a deleted one), and it vouches for ONE lost line. It links
# every doc the lost line linked (an anchor added or changed is the same
# link), one of them a receiver, dropping no atom and adding no link; any other
# atom it adds must be one the move carried into that doc, so the description
# may name what now lives there without making a new claim. A doc RECEIVED a
# move only through a relocated line of at least DUP_MIN_CHARS that the doc did
# not hold at --base: a dropped `---`, a fence or a twin the doc already had is
# no content moving into it (CR 3464, CR 3465).
#
# Neither shape admits a URL (#433). The refusal names the shape that needs no
# warrant at all: the cross-repo link on its own line.
BASE_LINK = re.compile(r"\]\(\s*([^)\s]+)")
WORD = re.compile(r"\w+|[^\w\s]")


def words(line):
    return Counter(WORD.findall(delink(line.strip())))


def link_path(target):
    """A link target as written in --file -> the repo path it names, or None.

    Relative to --file's directory, fragment dropped; a leading `/` is the
    repo root, as measure-context.sh's norm() has it. A URL or a bare
    `#anchor` names no file here."""
    path = target.split("#", 1)[0]
    if not path or re.match(r"^[a-z][a-z0-9+.-]*:", path, re.I):
        return None
    if path.startswith("/"):
        joined = path.lstrip("/")
    else:
        joined = os.path.join(os.path.dirname(policy), path)
    return os.path.normpath(os.path.relpath(os.path.normpath(joined)))


linked_at_base = {link_path(t) for raw in before
                  for t in BASE_LINK.findall(raw)} - {None}
unindexed_docs = {os.path.normpath(os.path.relpath(p)) for p in others} - linked_at_base


# A URL names no file here, so no link to a doc in another repo is ever
# eligible, in either shape (#433). The refusal says what to do instead.
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
OWN_LINE = ("it adds a link to a doc in another repo, which `index` never "
            "covers: put that link on its own line, nested under the line it "
            "relates to — a new line loses nothing and needs no warrant (#433)")
# Not `base_lines`: that name holds the raw lines the matched-nothing report
# reads, and shadowing it changed that report (CR 3466).
base_norm = {normalise(raw) for raw in before} - {""}
# A list item that opens with its link, the label bold or backticked or bare.
INDEX_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\*\*|`)?\[")
# Holders the reword shape has spent: each vouches for one lost line (CR 3464).
reword_spent = set()


def at_base(path):
    """The doc's lines at --base, normalised; empty for a doc this run made."""
    if not base_sha:
        return set()
    spec = f"{base_sha}:./{path}"
    if subprocess.run(["git", "cat-file", "-e", spec],
                      capture_output=True).returncode != 0:
        return set()
    r = subprocess.run(["git", "show", spec], capture_output=True, text=True,
                       errors="replace")
    if r.returncode != 0:
        print(f"ERROR git show {spec}: {r.stderr.strip()}", file=sys.stderr)
        sys.exit(2)
    lines, _ = strip_frontmatter(r.stdout.splitlines())
    return {n for n in (normalise(x) for x in lines) if n}


# Keyed as link_path() writes a path, so a link and a destination compare. Only
# lines that are content, and content the doc did not already hold, count.
relocated_into = {}
for _p, _v in relocated.items():
    _had = None
    for _raw in _v:
        _n = normalise(_raw)
        if len(_n) < DUP_MIN_CHARS:
            continue
        if _had is None:
            _had = at_base(_p)
        if _n not in _had:
            relocated_into.setdefault(
                os.path.normpath(os.path.relpath(_p)), []).append(_raw)


def linked_docs(line):
    return {link_path(t) for t in LINK_TARGET.findall(line)} - {None}


def link_atoms(line):
    """The link atoms of a line, as atoms_of() writes them: targets and URLs."""
    bare = delink(line.strip())
    return set(LINK_TARGET.findall(bare)) | {
        m.rstrip(URL_TRAILING) for m in BARE_URL.findall(bare)}


def adds_url(line, old_atoms):
    """Whether LINE, written by this run, adds a link with a scheme."""
    if normalise(line) in base_norm:
        return False
    added = (atoms_of([line])[0] - old_atoms) & link_atoms(line)
    return any(SCHEME.match(a) for a in added)


def extension_evidence(lost_line, old_words, old_atoms):
    """The first shape (#282): (docs, why, adds_url)."""
    holders = [c for c in current if c.strip()
               and not old_words - words(c) and old_atoms <= atoms_of([c])[0]]
    if not holders:
        return None, (f"no line of {policy} now keeps every word and atom of "
                      "it — an index line extended in place loses nothing"), False
    why, url = None, False
    for line in holders:
        added = atoms_of([line])[0] - old_atoms
        url = url or adds_url(line, old_atoms)
        docs, labels = set(), set()
        for target in LINK_TARGET.findall(line):
            path = link_path(target)
            if path in unindexed_docs:
                docs.add(path)
                # The forms a link and its own label take among the atoms:
                # the target as atoms_of() normalises it, as written, as a
                # repo path, and the bare filename a backticked label uses.
                labels |= {delink("](" + target)[2:], target.split("#", 1)[0],
                           path, os.path.basename(path)}
        stray = sorted(a for a in added if a not in labels)
        if not docs:
            why = why or (f"the line that keeps it adds no link to a doc "
                          f"{policy} did not link at --base")
        elif stray:
            # Each in backticks: an atom is a token, and `make register`
            # unquoted reads as two words of the sentence around it.
            quoted = ", ".join(f"`{a}`" for a in stray)
            why = why or (f"the line that keeps it also adds "
                          f"{quoted[:100]} — an index extension adds "
                          "links to unindexed docs, and nothing else a claim "
                          "check could weigh")
        else:
            return sorted(docs), None, False
    return None, why, url


def reword_evidence(lost_line, old_atoms):
    """The second shape (#338 point 2): (docs, why, adds_url)."""
    linked = linked_docs(lost_line)
    if not linked or not INDEX_ITEM.match(lost_line):
        return None, ("it is no list item opening with a link to a doc here, "
                      "and only an index line can be reworded"), False
    holders = [i for i, c in enumerate(current) if c.strip()
               and INDEX_ITEM.match(c) and normalise(c) not in base_norm
               and linked <= linked_docs(c)]
    # Asked before the move is: a URL is refused the same way either way.
    url = any(adds_url(current[i], old_atoms) for i in holders)
    received = sorted(p for p in linked if p in relocated_into)
    if not received:
        return None, (f"{', '.join(sorted(linked))} received no relocated "
                      "line in this run"), url
    free = [i for i in holders if i not in reword_spent]
    if not free:
        why = (f"no index line this run wrote links {', '.join(sorted(linked))}"
               " — a reworded description is a new line")
        if holders:
            why = (f"the index line this run wrote for {', '.join(sorted(linked))}"
                   " already rewords another lost line, and each vouches for one")
        return None, why, url
    moved = atoms_of([x for p in received for x in relocated_into[p]])[0]

    def unanchored(atoms, links):
        # An anchor added or changed on a kept link is the same link (CR 3470).
        return {a.split("#", 1)[0] if a in links and not SCHEME.match(a) else a
                for a in atoms}

    old_links = link_atoms(lost_line)
    old = unanchored(old_atoms, old_links)
    why = None
    for i in free:
        line = current[i]
        links = link_atoms(line)
        new = unanchored(atoms_of([line])[0], links)
        bare_links = unanchored(links, links)
        dropped = sorted(old - new)
        added_links = sorted(a for a in new - old if a in bare_links)
        stray = sorted(a for a in new - old - moved if a not in bare_links)
        if dropped:
            quoted = ", ".join(f"`{a}`" for a in dropped)
            why = why or f"the reworded line drops {quoted[:100]}"
        elif added_links:
            why = why or (f"the reworded line adds a link, `{added_links[0]}` —"
                          " a reworded description links what the old one did")
        elif stray:
            quoted = ", ".join(f"`{a}`" for a in stray)
            why = why or (f"the reworded line adds {quoted[:100]}, which no line "
                          f"relocated into {', '.join(received)} carries")
        else:
            reword_spent.add(i)
            return received, None, False
    return None, why, url


def index_evidence(lost_line):
    """Check one `index`-warranted line. Returns ((shape, docs), why): what the
    line now does and the docs it does it for, and None; or None and the
    reason neither shape holds."""
    # Asked of the file, not of `current`: a --file emptied in place has no
    # line either, and "no longer exists" would send its reader looking for a
    # deletion. It falls through to the reason below, which is true of it.
    if not os.path.exists(policy):
        return None, (f"{policy} no longer exists, so no line of it was "
                      "extended in place")
    old_words = words(lost_line)
    old_atoms = atoms_of([lost_line])[0]
    docs, ext_why, ext_url = extension_evidence(lost_line, old_words, old_atoms)
    if docs:
        return ("indexes", docs), None
    docs, rw_why, rw_url = reword_evidence(lost_line, old_atoms)
    if docs:
        return ("rewords", docs), None
    if ext_url or rw_url:
        return None, OWN_LINE
    return None, f"{ext_why};\n    nor is it a reworded description: {rw_why}"


# Refused when the evidence fails, never downgraded to an ordinary loss: an
# entry its own evidence contradicts is a malformed claim, and the file that
# can turn exit 3 into exit 0 must not keep one (the rule `tighten` and the
# over-broad refusal already follow).
index_docs, index_refused = {}, []
for warrant, line in warranted:
    if warrant not in CHECKED or line in index_docs:
        continue
    docs, why = index_evidence(line)
    if docs is None:
        index_refused.append((line, why))
    index_docs[line] = docs
if index_refused:
    print(f"ERROR {ack_path}: {len(index_refused)} `index` entry(ies) not borne "
          f"out by {policy} as it is now:", file=sys.stderr)
    for line, why in index_refused:
        print(f"  {line[:100]}", file=sys.stderr)
        print(f"    {why}", file=sys.stderr)
    print("  `index` holds for a line extended in place to link a doc it did "
          "not link at --base,\n  or a description reworded after lines moved "
          "into the doc it links. Anything\n  else wants its own warrant, or "
          "the line restored.", file=sys.stderr)
    sys.exit(1)

# --- --candidates (#442) --------------------------------------------------
# The base lines a `tighten` entry accounted for, each with the section it sat
# in and the section the rewrite left, for the advisory pass that asks whether
# each rewritten sentence still states its rule. Written here, after the last
# refusal, because a record exists only once the entry behind it is trusted;
# nothing below reads it, so the report is the same with the flag or without.


def heads_of(lines):
    """(index, level, normalised line) of each heading outside a fence."""
    found, opener = [], None
    for i, raw in enumerate(lines):
        opener, marker = fence_toggle(raw, opener)
        if marker or opener is not None:
            continue
        m = HEADING.match(raw.strip())
        if m:
            found.append((i, len(m.group(1)), normalise(raw)))
    return found


def section_at(lines, heads, start, nested=True):
    """The section opened by the heading at index START (None: the preamble),
    as (start, text): up to the next heading at the same level or above, or,
    with nested=False, up to the next heading of any level. A `#` title's
    section is its own block either way: a document's title owns its
    preamble, not the document, and the whole file is no successor."""
    if start is None:
        end = heads[0][0] if heads else len(lines)
        return 0, "\n".join(lines[:end])
    level = next(h[1] for h in heads if h[0] == start)
    deeper = nested and level > 1
    end = next((h[0] for h in heads
                if h[0] > start and (h[1] <= level or not deeper)), len(lines))
    return start, "\n".join(lines[start:end])


def title_of(lines, start):
    return None if start is None else HEADING.match(lines[start].strip()).group(2)


def candidate_records():
    tightened = {}
    for (warrant, content, scope), hits in zip(entries, charged):
        if warrant == "tighten":
            written = f"{scope} :: " if scope is not None else ""
            for line in hits:
                tightened.setdefault(line, f"{written}{warrant} :: {content}")
    if not tightened:
        return []
    # Where the rewrite may have left a section: --file as it is now, then each
    # destination, read again here so the gate's own pass above is untouched.
    # Frontmatter is dropped as the gate drops it, and counted back into `line`.
    targets = []
    for path in dest_paths:
        raw = open(path, encoding="utf-8", errors="replace").read().splitlines()
        lines, skipped = strip_frontmatter(raw)
        targets.append((path, lines, skipped, heads_of(lines)))
    targets.sort(key=lambda t: t[0] != policy)
    base_heads = heads_of(before)

    def blocks(lines, heads):
        """(heading index or None, lines) for each heading's own block: up to
        the next heading of any level, so the top-level section holding the
        whole file doesn't outscore the block a rewrite actually left."""
        starts = [None] + [h[0] for h in heads]
        return [(a, lines[(a or 0):b])
                for a, b in zip(starts, starts[1:] + [len(lines)])]

    def shingles(lines):
        words = re.findall(r"\w+", " ".join(delink(l) for l in lines).lower())
        return {" ".join(words[i:i + 3]) for i in range(len(words) - 2)}

    def successor(base_start):
        own = next(lines for a, lines in blocks(before, base_heads)
                   if a == base_start)
        want = shingles([l for l in own if l.strip() in tightened])
        if base_start is not None:
            name = normalise(before[base_start])
            hits = [(t, h[0]) for t in targets for h in t[3] if h[2] == name]
            mine = [hit for hit in hits if hit[0][0] == policy]
            if mine:
                # The n-th heading of that name at --base is the n-th now, so
                # two `### Example` blocks don't both map to the first.
                nth = sum(1 for h in base_heads
                          if h[2] == name and h[0] < base_start)
                hit = mine[min(nth, len(mine) - 1)]
            elif hits:
                # Only elsewhere: of the destinations holding that name, the
                # one whose section shares most words with the tightened
                # lines, so an `## Overview` that left goes to its own doc
                # rather than to whichever destination is listed first.
                hit = max(hits, key=lambda h: len(want & shingles(
                    section_at(h[0][1], h[0][3], h[1])[1].splitlines())))
            if hits:
                (path, lines, skipped, heads), at = hit
                at, text = section_at(lines, heads, at)
                return {"file": path, "line": at + skipped + 1,
                        "heading": title_of(lines, at), "how": "heading",
                        "text": text}
        # No heading of that name: a `rename` beside the `tighten`, or a
        # tightening that merged sections. The rewrite went to the block
        # sharing the most word 3-grams with what the tightening rewrote: the
        # base block's `tighten`-warranted lines, not all of it, because a
        # line relocated verbatim is accounted for already and can pull the
        # whole block towards where it went. One answer per base block, so a
        # sentence's wrapped lines can't each pick a different section.
        # Words, not atoms: a prose line often has none, and an issue ref the
        # whole file repeats sent a renamed heading's lines to the wrong one.
        # --file is searched before any destination, because a tightening is
        # a rewrite in place.
        best = None
        for tier in ([t for t in targets if t[0] == policy],
                     [t for t in targets if t[0] != policy]):
            score = 0
            for path, lines, skipped, heads in tier:
                for a, block in blocks(lines, heads):
                    n = len(want & shingles(block))
                    if n > score:
                        best, score = (path, lines, skipped, heads, a), n
            if best is not None:
                break
        if best is None:
            return None
        path, lines, skipped, heads, a = best
        at, text = section_at(lines, heads, a)
        return {"file": path, "line": at + skipped + 1,
                "heading": title_of(lines, a), "how": "words", "text": text}

    records, cache = [], {}
    for i, raw in enumerate(before):
        line = raw.strip()
        if line not in tightened:
            continue
        above = [h[0] for h in base_heads if h[0] <= i]
        start = above[-1] if above else None
        if start not in cache:
            cache[start] = (section_at(before, base_heads, start, nested=False),
                            successor(start))
        (at, text), after = cache[start]
        records.append({
            "file": policy, "line": i + front_skipped + 1, "text": line,
            "warrant": tightened[line], "heading": title_of(before, start),
            "section_line": at + front_skipped + 1, "section": text,
            "successor": after,
        })
    return records


if candidates_out:
    # Whatever goes wrong here is the flag's, not the verdict's: exit 2, which
    # says re-run, and never a traceback's exit 1, which reads as a malformed
    # warrant file. Built in full before the file is opened, so a failure
    # leaves no half-written records behind.
    try:
        body = "".join(json.dumps(rec, ensure_ascii=False) + "\n"
                       for rec in candidate_records())
    except Exception as exc:
        print(f"ERROR --candidates failed: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        sys.exit(2)
    try:
        with open(candidates_out, "w", encoding="utf-8") as fh:
            fh.write(body)
    except OSError as e:
        print(f"ERROR can't write --candidates {candidates_out}: {e.strerror}",
              file=sys.stderr)
        sys.exit(2)

# --- the claim check ------------------------------------------------------
# Set difference, not line matching: an atom that exists at --base and in no
# destination is a claim the rewrite dropped. Sorted so the report is stable
# across runs — a gate whose output reorders is one nobody can diff.
dropped_atoms = sorted(base_atoms - dest_atoms) if claims_on else []

# Scoping and charging work exactly as they do for lines, so an entry judged
# against one target does not report stale on another (#139) and no entry can
# quietly become a blanket. The match is WHOLE rather than substring: `#41`
# must not warrant `#412`, and a dropped path must not be waved through by an
# entry naming its parent directory.
claim_in_scope = [i for i, e in enumerate(claim_entries) if applies_here(e[2])]
claim_out_of_scope = [e for e in claim_entries if not applies_here(e[2])]
claims_warranted, claims_unwarranted = [], []
claim_charged = [[] for _ in claim_entries]
for atom in dropped_atoms:
    idx = next((i for i in claim_in_scope if claim_entries[i][1] == atom), None)
    if idx is None:
        claims_unwarranted.append(atom)
    else:
        claims_warranted.append((claim_entries[idx][0], atom))
        claim_charged[idx].append(atom)

# One stream for the whole report. Split across stdout and stderr it interleaved
# through a pipe, and the failure list printed above the counts explaining it.
out = sys.stdout
total = kept + sum(len(v) for v in relocated.values()) + len(lost)
# Named, not "policy file": --file takes a reference doc when proving a split,
# and a report headed "policy file" for docs/API.md reads as the wrong run.
print(f"{policy} at base: {total} non-blank lines", file=out)
# Named, because "not compared" is a claim a report owes its reader — this is
# the one place the check deliberately looks away.
if front_skipped:
    print(f"  frontmatter not compared:   {front_skipped} "
          "(metadata; Phase 7 mandates the version bump)", file=out)
print(f"  still inline:               {kept}", file=out)
for path in sorted(relocated):
    print(f"  relocated verbatim -> {path}: {len(relocated[path])}", file=out)
    if show == "1":
        for line in relocated[path]:
            print(f"      {line[:120]}", file=out)
print(f"  UNACCOUNTED FOR:            {len(lost)}", file=out)
if entries or warranted:
    print(f"    warranted:                {len(warranted)}", file=out)
    print(f"    unwarranted:              {len(unwarranted)}", file=out)

if duplicated:
    print(f"\n{len(duplicated)} line(s) left in BOTH the policy file and a "
          "destination — copied, not moved.\nJudge each: a lead-in that is "
          "load-bearing in both places is a real state, but\nnothing else "
          "requires the second copy. Not a failure, and not checked by any "
          "gate.", file=out)
    for line, where in duplicated:
        print(f"  ALSO IN {', '.join(where)}", file=out)
        print(f"          {line[:120]}", file=out)

if warranted:
    print(f"\n{len(warranted)} warranted loss(es) (judged in {ack_path}):",
          file=out)
    # One row per line, its copies counted at the end: twenty rows for eight
    # judgements bury the eight (#278). The count still totals the header.
    folded = Counter(warranted)
    width = max(len(w) for w, _ in folded)
    for (warrant, line), n in folded.items():
        copies = f"  x{n}" if n > 1 else ""
        print(f"  WARRANTED {warrant:<{width}}  {line[:120]}{copies}", file=out)
        # With what the check found, as a claim entry carries its line: the
        # doc it indexes is the whole of the evidence, and the reader should
        # not have to re-derive it to review the row.
        if warrant in CHECKED:
            shape, docs = index_docs[line]
            print(f"            {'':<{width}}  {shape}: {', '.join(docs)}",
                  file=out)
    # Per-entry accountability, the part of check-seams.sh's ack report the
    # cohort named as what proved no entry had quietly become a blanket. An
    # acknowledgement is ONE judged line — a broader one was refused above —
    # so what is left to show is its copies: `1 hit(s) x4` is one judgement
    # that waved four lines through, and must say four.
    print("\n  by entry:", file=out)
    for (warrant, content, _), hits in zip(entries, charged):
        if not hits:
            continue
        copies = f" x{len(hits)}" if len(hits) > 1 else ""
        print(f"    {len(set(hits))} hit(s){copies}: {warrant} :: "
              f"{content[:70]}", file=out)
    # Shadowing, said out loud (#347). Longest-wins picks the more specific of
    # two entries, but whether it picked the one judged for THIS run's edit is
    # a question only the operator can answer: an older entry pinning a longer
    # prefix of the line still wins. So every lost line two different entries
    # reach is printed with all of them. Identical CONTENT is not a collision —
    # it is the redundant copy reported below.
    collisions = [(line, idx, reaching) for line, (idx, reaching)
                  in reached_by.items()
                  if len({entries[i][1] for i in reaching}) > 1]
    if collisions:
        print(f"\n  {len(collisions)} lost line(s) reached by more than one "
              "entry —\n  each charged to the longest (file order breaks a tie):",
              file=out)
        for line, idx, reaching in collisions:
            print(f"    {line[:120]}", file=out)
            print(f"      charged: {entries[idx][0]} :: "
                  f"{entries[idx][1][:70]}", file=out)
            for i in reaching:
                if entries[i][1] != entries[idx][1]:
                    print(f"      also:    {entries[i][0]} :: "
                          f"{entries[i][1][:70]}", file=out)

# An entry that matched nothing was called stale outright, and "prune it" is
# only sound advice for some of them (#251). Two facts decide which:
#
#   Is the entry ABOUT this target? A PATH that matched says yes outright.
#   Unscoped says nothing — the file is per-repo while --file is per-target.
#   Was its CONTENT in this target at --base, as `reaches()` matches it — so
#   under the floor as a whole line, since `fi` inside `file` names nothing? If
#   so the entry is certainly about this target, whatever its scope, and its
#   line is now accounted for.
#
# Either fact alone settles it as STALE, which is the expiry this file promises
# and the case worth pruning. Neither holding leaves a question this run cannot
# answer, and the report must say so rather than pick:
#
#   the line was re-worded, so the entry no longer matches it — re-judge, OR
#   the entry was judged against another surface entirely and this run is no
#   evidence about it whatsoever.
#
# Pruning on the second reading discards a live warrant: an unscoped entry
# pinning an AGENTS.md line reported "matched nothing" on every reference-doc
# run in one cohort repo, and following that advice would have thrown away a
# warrant the next AGENTS.md curation still needs. #139 established that expiry
# is trustworthy only while every warning means something — so the honest move
# is to name the ambiguity, not to resolve it by guessing. A near-match test
# would resolve it, and is refused deliberately: "close enough to be the same
# line" is exactly the judgement whole-line matching exists to not make.
#
# A third case is neither. An entry that matches a LOST line and was charged
# nothing matched only lines a longer entry took — a second entry for a copy
# the first already covers, the one-per-occurrence file #278 tried, or a
# narrower entry inside a broader one. "Accounted for now" would be false of it:
# its line is lost, and warranted. When the entry charged with each such line
# CONTAINS it, it adds nothing and is redundant. When one does not, the two are
# different judgements of one line — the issue's own case (#347), where an
# earlier run's longer prefix outranks this run's retarget — and calling the
# shorter one redundant told the operator to delete this run's judgement. It is
# shadowed, and the run cannot say which of the two to keep.
stale, ambiguous, redundant, shadowed = [], [], [], []
for i in in_scope:
    if charged[i]:
        continue
    warrant, content, scope = entries[i]
    taken = [entries[idx][1] for line, (idx, reaching) in reached_by.items()
             if i in reaching]
    if taken:
        nested = all(content in other for other in taken)
        (redundant if nested else shadowed).append(entries[i])
        continue
    settled = scope is not None or any(reaches(content, b) for b in base_lines)
    (stale if settled else ambiguous).append(entries[i])

if redundant:
    print(f"\n  {len(redundant)} entry(ies) redundant — every line each matches "
          "is warranted by a longer\n  or earlier entry that contains it, and one "
          "entry covers all of a line's copies;\n  prune:", file=out)
    for warrant, content, _ in redundant:
        print(f"    {warrant} :: {content[:70]}", file=out)

if shadowed:
    print(f"\n  {len(shadowed)} entry(ies) shadowed — each reaches a lost line "
          "charged to a longer or\n  earlier entry that does not contain it, so the two may "
          "judge different edits\n  of that line (listed above). Keep the one "
          "that judged this run's edit and\n  re-judge the other; do not prune "
          "on this run alone:", file=out)
    for warrant, content, _ in shadowed:
        print(f"    {warrant} :: {content[:70]}", file=out)

if stale:
    print(f"\n  {len(stale)} entry(ies) matched nothing — the line each "
          f"acknowledged is a line of\n  {policy}, and is accounted for now, "
          "which is when an entry needs\n  re-judging; re-judge and prune:",
          file=out)
    for warrant, content, _ in stale:
        print(f"    {warrant} :: {content[:70]}", file=out)

if ambiguous:
    print(f"\n  {len(ambiguous)} entry(ies) matched nothing AND match no line "
          f"of\n  {policy} at --base, so this run cannot tell which "
          "of two things happened:\n  the line was re-worded (re-judge and "
          "prune), or the entry was judged for\n  another surface (add a PATH "
          "scope). Do not prune on this run alone:", file=out)
    for warrant, content, _ in ambiguous:
        print(f"    {warrant} :: {content[:70]}", file=out)

HISTORICAL_KINDS = (
    ("past", "an ancestor of this one", "that run is behind this base. "
     "Prune a group once its run is on main:"),
    ("unrelated", "neither an ancestor nor a descendant of this one, or not "
     "in this repo", "another branch's run, or this one before a rebase. "
     "Re-stamp it only if this run continues that one:"),
)


def report_historical(rows, noun, indent="  "):
    """A `# @run base=` group stamped for another base (#579): another run's
    judgements, never consulted here, and never called stale — the line each
    warranted is gone because that run is what removed it."""
    for kind, how, advice in HISTORICAL_KINDS:
        sel = [r for r in rows if r[4] == kind]
        if not sel:
            continue
        stamps = ", ".join(sorted({r[3] for r in sel}))
        print(f"\n{indent}{len(sel)} {noun}(ies) stamped for another base, "
              f"{how} ({stamps}) —\n{indent}historical: not consulted here, "
              f"and not stale. {advice}", file=out)
        for warrant, content, scope, _, _ in sel:
            where = f"{scope} :: " if scope else ""
            print(f"{indent}  {where}{warrant} :: {content[:60]}", file=out)


# Said out loud rather than silently skipped. An entry this run never consulted
# is not evidence of anything about this run, but a file whose entries quietly
# stop applying is one nobody can audit.
report_historical(historical, "entry")
if out_of_scope:
    print(f"\n  {len(out_of_scope)} entry(ies) scoped to another target — not "
          f"consulted for {policy}:", file=out)
    for warrant, content, scope in out_of_scope:
        print(f"    {scope} :: {warrant} :: {content[:60]}", file=out)

if claims_on:
    print("\nclaims — backticked spans, issue refs, link targets, URLs:",
          file=out)
    print(f"  atoms at base:              {len(base_atoms)}", file=out)
    print(f"  DROPPED:                    {len(dropped_atoms)}", file=out)
    if claim_entries or claims_warranted:
        print(f"    warranted:                {len(claims_warranted)}", file=out)
        print(f"    unwarranted:              {len(claims_unwarranted)}",
              file=out)
    if claims_warranted:
        width = max(len(w) for w, _ in claims_warranted)
        for warrant, atom in claims_warranted:
            # With the line it came from. An atom alone is unreviewable — `#569`
            # says nothing about whether dropping it was right, and the sentence
            # it sat in is the whole of the evidence.
            print(f"  WARRANTED {warrant:<{width}}  {atom}", file=out)
            print(f"            {'':<{width}}  in: "
                  f"{atom_origin.get(atom, '')[:100]}", file=out)
    # The same two-fact partition the loss file uses (#251), on the same
    # reasoning and with a cheaper test: `base_atoms` is already computed, so
    # "was this atom ever in this target" is a set lookup rather than a scan.
    # Shipping the fix for lines and the defect for atoms in one change is
    # exactly the drift a shared rule is supposed to prevent.
    # And the same third case: matched WHOLE, an uncharged entry whose atom was
    # dropped can only be a repeat of an earlier entry naming that atom.
    claim_stale, claim_ambiguous, claim_redundant = [], [], []
    for i in claim_in_scope:
        if claim_charged[i]:
            continue
        if claim_entries[i][1] in dropped_atoms:
            claim_redundant.append(claim_entries[i])
            continue
        settled = claim_entries[i][2] is not None or claim_entries[i][1] in base_atoms
        (claim_stale if settled else claim_ambiguous).append(claim_entries[i])
    if claim_redundant:
        print(f"\n  {len(claim_redundant)} claim entry(ies) redundant — an "
              "earlier entry already warrants\n  the same atom; prune:", file=out)
        for warrant, content, _ in claim_redundant:
            print(f"    {warrant} :: {content[:70]}", file=out)
    if claim_stale:
        print(f"\n  {len(claim_stale)} claim entry(ies) matched nothing — the "
              "atom each acknowledged is\n  an atom of this target and is "
              "present again; re-judge and prune:", file=out)
        for warrant, content, _ in claim_stale:
            print(f"    {warrant} :: {content[:70]}", file=out)
    if claim_ambiguous:
        print(f"\n  {len(claim_ambiguous)} claim entry(ies) matched nothing AND "
              f"pin an atom that is not in\n  {policy} at --base, so this run "
              "cannot tell whether the atom came back or\n  the entry was "
              "judged for another surface (add a PATH scope). Do not prune\n  "
              "on this run alone:", file=out)
        for warrant, content, _ in claim_ambiguous:
            print(f"    {warrant} :: {content[:70]}", file=out)
    if claim_out_of_scope:
        print(f"\n  {len(claim_out_of_scope)} claim entry(ies) scoped to another "
              f"target — not consulted for {policy}:", file=out)
        for warrant, content, scope in claim_out_of_scope:
            print(f"    {scope} :: {warrant} :: {content[:60]}", file=out)
    report_historical(claim_historical, "claim entry")

if claims_unwarranted:
    print(
        f"\nEach atom below is in {policy} at --base and in no destination.\n"
        "A tightening must carry its claims across — restore each, or add a "
        f"judged\nentry to {claims_ack_path} saying why the claim is gone.\n",
        file=out,
    )
    for atom in claims_unwarranted:
        print(f"  DROPPED  {atom}", file=out)
        print(f"           in: {atom_origin.get(atom, '')[:120]}", file=out)

if unwarranted:
    # Folded like the warranted list, and said so when it matters: a LOST row
    # per copy reads as that many entries to write (#278).
    folded = Counter(unwarranted)
    print(
        f"\nEach line below is missing from {policy} AND from every "
        "destination.\nA curation may only drop a line with a named warrant — "
        f"add a judged entry to\n{ack_path} (see --help) or restore the line "
        "verbatim.",
        file=out,
    )
    if len(folded) < len(unwarranted):
        print("A line --base held more than once is listed once, with its "
              "copies (xN) — one\nentry covers them all.", file=out)
    print(file=out)
    for line, n in folded.items():
        copies = f"  x{n}" if n > 1 else ""
        print(f"  LOST  {line[:160]}{copies}", file=out)
elif claims_unwarranted:
    # Deliberately no OK line. Every line being accounted for is TRUE here and
    # printing it would still read as a pass twenty lines above exit 3 — the
    # shape the validation gate had to fix in itself, where a WARN at the top
    # and a rejection below left the reader believing the top.
    pass
elif warranted:
    print(f"\nOK — {len(warranted)} line(s) warranted, none unexplained.",
          file=out)
else:
    print("\nOK — every line is either still inline or relocated verbatim.",
          file=out)

# Why a stamped warrant stopped counting, by what the stamp is to this base.
# PAST is the hazard the stamp exists for: a later run losing a line an older
# run's entry reaches. Advising a re-stamp there would wave the loss through
# on that older judgement, so it gets its own warrant instead (CR 2374). Only
# an UNRELATED stamp can be this run's own group from before a rebase.
_failed = ((historical if unwarranted else [])
           + (claim_historical if claims_unwarranted else []))
if any(r[4] == "past" for r in _failed):
    print("\nEntries stamped at an ancestor of this base were not consulted: "
          "the run that judged\nthem is behind this one, so a line one of "
          "them reaches is a new loss here and\nneeds its own warrant.",
          file=out)
if any(r[4] == "unrelated" for r in _failed):
    print("\nEntries stamped for an unrelated base were not consulted. If "
          "this run continues\nthat one — a rebase rewrote its branch point "
          "— re-stamp the group: base=" + (base_sha[:12] or "<this base>")
          + ".", file=out)
# The header for this run's own entries, so stamping costs nothing to work out.
if base_sha and (lost or (claims_on and dropped_atoms)):
    print(f"\nStamp this run's new entries with:\n  # @run base={base_sha[:12]} "
          f"file={run_target}", file=out)

print(f"\nduplicated: {len(duplicated)}", file=out)
print(f"loss_warranted: {len(warranted)}", file=out)
print(f"lost: {len(unwarranted)}", file=out)
# Emitted only under --claims. A `claims_dropped: 0` from a run that never
# looked would read as a clean bill of health, and this trailer is what the
# ledger row is copied from.
if claims_on:
    print(f"claims_warranted: {len(claims_warranted)}", file=out)
    print(f"claims_dropped: {len(claims_unwarranted)}", file=out)
out.flush()
if unwarranted or claims_unwarranted:
    sys.exit(3)

PY

exit "$RC"
