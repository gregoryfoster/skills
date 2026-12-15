#!/usr/bin/env bash
# measure-context.sh — baseline metrics for a repo's agent-context surface.
#
# Emits one JSON object on stdout describing the policy file (AGENTS.md), its
# per-section token census, the reference-doc tree, and the link graph between
# them. Diagnostics go to stderr. Exit 2 on infrastructure failure so a caller
# can never mistake a broken measurement for a clean one.
set -euo pipefail

usage() {
  cat <<'USAGE'
measure-context.sh — measure a repo's agent-context surface

Usage:
  measure-context.sh [options]

Options:
  --file PATH        Policy file to measure. Default: AGENTS.md, else CLAUDE.md.
  --docs-dir DIR     Reference-doc root. Default: CONTEXT_DOCS_DIR, then
                     .skills/context-docs-dir, then docs. The write guard and
                     context-delta.sh read the same knob, so setting it once
                     keeps all three looking at the same tree.
  --budget N         Token budget for the policy file. Overrides CONTEXT_BUDGET
                     and .skills/context-budget; default 6000. The knob file is
                     what install-guard.sh --budget writes, and what the write
                     guard and the review delta read, so all three agree.
  --doc-budget N     Token budget per reference doc. Same chain via
                     CONTEXT_DOC_BUDGET and .skills/context-doc-budget;
                     default 10000.
  --proximity-pct N  Percentage of a budget at which a file is reported as
                     APPROACHING it rather than under it — `near_budget` on
                     every row below, and the middle tier the weekly cadence,
                     the write guard and the review delta all report. Same
                     chain via CONTEXT_PROXIMITY_PCT and
                     .skills/context-proximity-pct; default 90. Must be 1-100:
                     above 100 the band is empty and the tier silently turns
                     itself off, at 0 every file is in it.
  --archival NAMES   Space-separated <docs-dir> subdirectory names treated as an
                     archive rather than live context: excluded from the doc
                     inventory, and not traversed for links. Default:
                     CTX_ARCHIVAL, the variable the write guard, check-seams.sh
                     and stale-issue-prose.sh read, so one setting moves them
                     all (empty or unset: the default); then
                     "plans specs research audits archive". Pass "" to measure
                     everything. Plans and audits are dated snapshots — a stale
                     path inside one is a correct historical record, so counting
                     them as orphans or dead links buries the live signal.
  --gate             Exit 4 when the policy file is over budget, after the full
                     measurement has printed — a red gate that discards its
                     numbers leaves the committer diagnosing blind. This is the
                     fitness-function reading (gregoryfoster/skills#88): the
                     budget resolves through the same chain as everything else,
                     and the default offline estimate needs no credential, so it
                     can sit on a pre-commit hook. Without this flag the script
                     stays a measurement and exits 0 whatever the verdict.
  --exact            Count tokens via the Anthropic count_tokens endpoint
                     instead of the calibrated offline estimate. The endpoint is FREE — it
                     is rate-limited per usage tier but consumes no tokens and
                     is billed nothing, with limits independent of message
                     creation. Requires python3 plus a credential, tried in
                     order: ANTHROPIC_API_KEY in the environment, then
                     ANTHROPIC_API_KEY parsed out of a repo-root secrets file
                     (see --env-file / --no-env-file), then an `ant auth login`
                     profile — last, because count_tokens rejects JWT auth
                     today. Falls back to the estimate with a WARN on any
                     failure. Honours ANTHROPIC_BASE_URL, the SDK's own knob,
                     for a gateway or proxy deployment.
  --check-credential Preflight only: resolve a credential through the same three
                     sources, spend one free count_tokens call on a
                     one-character body to ask the endpoint whether it ACCEPTS
                     that credential for --model, say which source answered
                     (never the value), and exit without measuring anything.
                     0 = the endpoint accepted it; 3 = nothing resolved, or what
                     resolved was refused (the endpoint's own words are quoted);
                     2 = the endpoint could not be reached, which is a verdict
                     on the network and not on the credential. Run this BEFORE
                     starting a curation: the credential is otherwise first
                     checked mid-Phase-1, which interactively is a stall at the
                     worst moment and autonomously is eight phases of work
                     toward a ledger row that exit-4s at the end.
  --model ID         Model for --exact token counting, and the model
                     --check-credential probes with — entitlement is per model,
                     so the preflight answers for the one the run will use.
                     Default: claude-opus-5
  --no-env-file      Never read a credential from a secrets file — the repo
                     root's, or in a linked worktree the primary checkout's.
                     Use when the key must come only from the environment.
  --env-file NAMES   Space-separated secrets-file names to search, relative to
                     the repo root. Default: ".env env" (bare `env` is the name
                     this cohort used before 2026-08-05). Only ANTHROPIC_API_KEY
                     is read, by parsing — never by sourcing. The root is
                     `git rev-parse --show-toplevel`, which in a linked worktree
                     is the worktree, not the main checkout, so the DEFAULT
                     names are then tried in the primary checkout too, and a
                     WARN names every path tried (gregoryfoster/skills#525).
                     Names passed here mean those files only; one may climb out
                     of the root (../../.env). An absolute path is refused,
                     since it can never match, and the error names the relative
                     spelling that reaches the same file. When no credential
                     resolves, or only an `ant auth` profile does, the WARN
                     names each file passed here that was missing or held no
                     usable key (gregoryfoster/skills#296). An empty value is
                     refused; --no-env-file searches no file.
  --no-write         Touch nothing. Suppresses the side effects an --exact run
                     otherwise has: writing the observed bytes-per-token ratio to
                     .skills/context-token-ratio, and the per-file calibration
                     (<bytes> <tokens> <path>) to .skills/context-token-counts.
                     Required when measuring a repo you are only surveying —
                     cohort remediation is filed as issues, never written across
                     repos.
  --calibrate        Persist the calibration from a SCOPED --exact run — one
                     that passed --file or --docs-dir. Without it a scoped run
                     reads both calibration files and writes neither
                     (gregoryfoster/skills#263): the ratio is repo-wide, so
                     fitting it to one corner re-prices every file the run never
                     looked at; and a per-file row anchors that file's offline
                     estimate to its own count, which changes what any gate
                     reading the estimate measures. Both are decisions, and this
                     flag is how they are made. A whole-surface --exact run (no
                     --file, no --docs-dir) persists both without it, and says
                     so. Refused with --no-write, and without --exact. A run in
                     which any count fell back persists nothing and exits 2; so
                     does one whose write fails.
  --anchor           Persist the per-file anchors from an --exact run and never
                     the ratio: every file counted exactly gets its row in
                     .skills/context-token-counts, merged as for --calibrate,
                     and .skills/context-token-ratio is left as it stands,
                     scoped run or not. Anchoring every SKILL.md of a skill
                     library is one run per skill, and --calibrate there would
                     refit the repo-wide ratio to each skill in turn, leaving it
                     at whichever ran last (gregoryfoster/skills#294). Refused
                     with --no-write, with --calibrate, and without --exact.
                     Exits 2 as --calibrate does when a count fell back or a
                     write failed, so a loop of runs can `|| break` on it.
  -h, --help         Show this help and exit 0.

Output (stdout, JSON):
  policy    { path, lines, bytes, tokens, tokens_exact, tokens_source,
              bytes_per_token, budget, over_budget, near_budget }
  skill     { name, version, commit }  which skill version measured this, so a
              ledger row can be attributed to a skill change
  sections  [ { title, lines, bytes, tokens, share } ]  `##`, descending by size
              A section's bytes INCLUDE its subsections, so share is
              share-of-file and the rows sum to the policy total.
  subsections [ { title, parent, lines, bytes, tokens, share } ]  `###`, ditto
              The unit most demotions actually act on: a large `##` section is
              usually kept-plus-demoted rather than moved whole.
  docs      [ { path, lines, bytes, tokens, tokens_exact, tokens_source,
                linked, budget, over_budget, near_budget } ]
              live only, and never the policy file: one under --docs-dir, or
              reached there through a symlink, is measured once, as `policy`
              (gregoryfoster/skills#277).
              `tokens_exact` is PER ROW: one transient count_tokens
              failure no longer disowns the rows that were counted exactly.
              policy.tokens_exact stays run-wide — true only when every count in
              the run was exact — because the ledger compares whole runs.
              `tokens_source` says which estimator produced the number: "exact"
              from count_tokens, "file" from that file's own cached measurement
              in .skills/context-token-counts, "repo" from the repo-wide ratio.
              A number quoted without it is a number nobody downstream can weigh
              — which is how gregoryfoster/skills#145's over-estimate reached a
              plan document, an issue comment and several status reports.
              `budget` is on the row rather than once at the top level so a row
              is self-describing, the way `policy` already was: a consumer
              warning about one doc has the number it must quote without having
              to know which of two budgets applies to it.
              `over_budget` and `near_budget` are DISJOINT — under, near, over —
              so a breach is never also reported as approaching one, and a
              consumer may branch on them in either order. The band runs from
              --proximity-pct of the budget up to it (gregoryfoster/skills#273).
  links     { refs, dead, dead_anchors, orphans, unindexed }
              `orphans` are live docs no chain of links reaches from the policy
              file. `unindexed` are live docs a chain reaches but the policy
              file itself never links — reached only through another doc, so
              not orphans, and rarely found by an agent routing by the policy
              file's words (gregoryfoster/skills#274). The two are disjoint.
              `dead` is a link whose FILE does not exist. `dead_anchors` is a
              link whose file exists and whose #fragment names no heading or
              `<a id>`/`<a name>` in it — reported as its own class so `dead`
              keeps its meaning for existing consumers and a repo adopting the
              check can stage the cleanup. Archival subtrees are scanned as
              SOURCES of anchors even though they are excluded from the doc
              inventory: a dated plan pointing into a live doc is navigation
              and goes stale the same way.
  totals    { tokens_policy, tokens_docs, tokens_live, files_docs, archival_skipped }

  tokens_live is the number that matters: the policy file plus every live
  reference doc reachable from it. That is the ceiling on what one session can
  pull into context from this repo's own guidance.

Exit codes:
  0  measurement completed (with or without budget violations), or
     --check-credential got a credential accepted by count_tokens
  1  usage error, or no policy file found
  2  infrastructure failure (unreadable file, awk/find failure, or
     --check-credential could not reach the endpoint at all — no python3 to
     address it with, or an ANTHROPIC_BASE_URL that cannot be parsed; none of
     these is a verdict on a credential), or --anchor/--calibrate persisted
     nothing because a count fell back to the estimate, or could not write what
     it was asked to persist — after the full measurement has printed, and
     after --gate's verdict, which wins
  3  --check-credential only: no credential that count_tokens will accept —
     none resolved, or the one that did was refused
  4  --gate only: the policy file is over budget
USAGE
}

POLICY=""
DOCS_DIR=""
# Resolved AFTER the library loads, through the same override -> env -> knob
# file -> default chain the write guard and the review delta use. These hold
# only the flag.
BUDGET_OVERRIDE=""
DOC_BUDGET_OVERRIDE=""
PROXIMITY_OVERRIDE=""
ARCHIVAL="plans specs research audits archive"
# Whether --archival was passed: without it, CTX_ARCHIVAL decides (#465).
ARCHIVAL_SET=0
GATE=0
EXACT=0
CHECK_CRED=0
NO_WRITE=0
CALIBRATE=0
ANCHOR=0
NO_ENV_FILE=0
ENV_FILES=".env env"
# Whether --env-file was passed, not whether ENV_FILES differs from the default:
# only a name the caller chose is worth itemising when it misses (#296).
ENV_FILE_EXPLICIT=0
MODEL="claude-opus-5"

# An option that legitimately accepts an EMPTY value cannot use ${2:?...} to
# check arity, and a bare `shift 2` at the end of the argv fails under `set -e`
# with no message at all. Check the count explicitly. --env-file uses it for
# arity only: an empty value is refused below, by a message naming the flag
# that does what it looks like it asks for.
need_arg() {
  [ "$1" -ge 2 ] || { echo "ERROR $2 needs a value${3:+ ($3)}" >&2; exit 1; }
}

while [ $# -gt 0 ]; do
  case "$1" in
    --file) POLICY="${2:?--file needs a path}"; shift 2 ;;
    --docs-dir) DOCS_DIR="${2:?--docs-dir needs a path}"; shift 2 ;;
    --budget) BUDGET_OVERRIDE="${2:?--budget needs a number}"; shift 2 ;;
    --doc-budget) DOC_BUDGET_OVERRIDE="${2:?--doc-budget needs a number}"; shift 2 ;;
    --proximity-pct) PROXIMITY_OVERRIDE="${2:?--proximity-pct needs a number}"; shift 2 ;;
    --archival) need_arg "$#" --archival 'pass "" to measure everything'
                ARCHIVAL="$2"; ARCHIVAL_SET=1; shift 2 ;;
    --gate) GATE=1; shift ;;
    --exact) EXACT=1; shift ;;
    --check-credential) CHECK_CRED=1; shift ;;
    --no-write) NO_WRITE=1; shift ;;
    --calibrate) CALIBRATE=1; shift ;;
    --anchor) ANCHOR=1; shift ;;
    --no-env-file) NO_ENV_FILE=1; shift ;;
    --env-file) need_arg "$#" --env-file 'space-separated names, relative to the repo root'
                ENV_FILES="$2"; ENV_FILE_EXPLICIT=1; shift 2 ;;
    --model) MODEL="${2:?--model needs an id}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1" >&2; usage >&2; exit 1 ;;
  esac
done

# Digits only, checked HERE rather than left to the resolver. ctx_read_num_knob
# returns the fallback for anything it cannot parse, which is right for a knob
# FILE — a repo should not fail to measure because someone left a comment in one
# — and wrong for a FLAG, where a typo is the likely cause and silence means the
# run measures against 6000 and records that. Before #126 a malformed --budget
# at least produced `[: 4,000: integer expression expected` on stderr; losing
# that would be a step in the direction this change exists to reverse.
for _pair in "--budget=$BUDGET_OVERRIDE" "--doc-budget=$DOC_BUDGET_OVERRIDE" \
             "--proximity-pct=$PROXIMITY_OVERRIDE"; do
  _flag="${_pair%%=*}"; _val="${_pair#*=}"
  case "$_val" in
    '') ;;
    *[!0-9]*)
      echo "ERROR $_flag must be a non-negative integer (got '$_val')" >&2
      exit 1 ;;
  esac
done
# `--env-file ""` split to no names, and the library's lookup, given none,
# searched its defaults — so it silently meant `.env env`, while the messages
# said "secrets file ()" and itemised nothing though two files were searched
# (#296 CR 24). An empty --env-file was never documented, and the likelier
# intent, "no secrets file", is --no-env-file's. Refused, whatever the mode, so
# the preflight and the run agree about the argv.
if [ "$ENV_FILE_EXPLICIT" -eq 1 ]; then
  case "$ENV_FILES" in
    *[![:space:]]*) ;;
    *) echo "ERROR --env-file needs at least one name; to search no secrets file, pass --no-env-file" >&2
       exit 1 ;;
  esac
fi
# The same FLAG-versus-FILE rule one level up. A percentage is the one knob here
# with a meaningful range, and both ends fail silently: above 100 the band is
# empty and the tier turns itself off, at 0 every file is in it. The library
# degrades a knob FILE outside that range to the default with a WARN, because a
# repo should not fail to measure over an annotation; a flag is a typo and is
# refused, so the run never measures against a tier nobody asked for (#126).
# Four digits or more is caught by the PATTERN, ahead of the comparison: `[`
# evaluates as a 64-bit integer, so past that range it does not compare but
# fails — bash's own "integer expression expected", twice, and then the `if`
# falls through to the else branch and the run continues against a percentage
# it just declined to check. A flag out of range exited 0 (CR 1).
case "$PROXIMITY_OVERRIDE" in
  '') ;;
  [0-9][0-9][0-9][0-9]*)
    echo "ERROR --proximity-pct must be 1-100 (got '$PROXIMITY_OVERRIDE')" >&2
    exit 1 ;;
  *) if [ "$PROXIMITY_OVERRIDE" -lt 1 ] || [ "$PROXIMITY_OVERRIDE" -gt 100 ]; then
       echo "ERROR --proximity-pct must be 1-100 (got '$PROXIMITY_OVERRIDE')" >&2
       exit 1
     fi ;;
esac

# A run is SCOPED when a FLAG narrowed its surface. The knobs (CONTEXT_DOCS_DIR,
# .skills/context-docs-dir) configure what the repo's surface IS and do not
# scope a run over it, so a knob-configured whole-surface run still calibrates.
#
# What a scoped run may persist (#263). Curating one skill ran --exact --file
# over that skill and rewrote BOTH repo-wide calibration files: the ratio went
# 2.68 -> 2.63 — the one file's rate, applied by every offline estimate in the
# repo, which put two untouched skills over their budgets — and the file gained
# an anchor row, which quietly changed what the self-budget gate measures for
# it. Phase 7's `git add -A` then shipped both inside a commit about one file.
# Neither is wrong to do; both are wrong to do by accident. So a scoped run
# reads the calibration and writes it only on --calibrate.
#
# And the two writes are separate decisions (#294). An anchor re-prices the one
# file it names; the ratio re-prices every file in the repo. Anchoring every
# SKILL.md in a skill library is one scoped run per skill, and with --calibrate
# each would refit the ratio to its own corner, leaving it at whichever skill
# ran last. --anchor persists the anchors and never the ratio.
SCOPED=0
if [ -n "$POLICY" ] || [ -n "$DOCS_DIR" ]; then SCOPED=1; fi
PERSIST_ANCHORS=0
PERSIST_RATIO=0
if [ "$NO_WRITE" -eq 0 ]; then
  if [ "$SCOPED" -eq 0 ] || [ "$CALIBRATE" -eq 1 ] || [ "$ANCHOR" -eq 1 ]; then
    PERSIST_ANCHORS=1
  fi
  if [ "$ANCHOR" -eq 0 ] && { [ "$SCOPED" -eq 0 ] || [ "$CALIBRATE" -eq 1 ]; }; then
    PERSIST_RATIO=1
  fi
fi

# --- shared library -------------------------------------------------------
# Resolve through a symlink chain first: this script may be reached through a
# symlinked vendor tree, and ${BASH_SOURCE[0]}'s dirname would then hold no
# library. Unlike the hook, a missing library here is fatal — a measurement that
# silently fell back to different constants is worse than no measurement.
#
# BEFORE the cd to the repo root, deliberately: a relative invocation from a
# subdirectory (bash ../skills/.../measure-context.sh) leaves ${BASH_SOURCE[0]}
# relative to the ORIGINAL cwd, and resolving it after the cd looked for the
# library in the wrong tree and blamed the library for it.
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

# Repo root, so the measurement is stable regardless of cwd. The silent
# fallback to cwd covers running outside a git repo at all.
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT" || { echo "ERROR cannot cd to $ROOT" >&2; exit 2; }

# The primary checkout, when this is a linked worktree: a gitignored .env lives
# only there, so the default lookup falls back to it after the root (#525), as
# #497's recipe does in shipping-work*. --git-common-dir names the primary's
# .git from any worktree; empty in the primary itself, outside a repo, and in a
# bare repo's worktrees, whose common dir is no checkout.
PRIMARY=""
_common="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || _common=""
case "$_common" in
  */.git)
    if [ ! "${_common%/.git}" -ef "$ROOT" ]; then PRIMARY="${_common%/.git}"; fi ;;
esac

# --- --env-file names are relative to the root (#296) ----------------------
# ctx_api_key_from_env_file joins each name to the root as "$root/$f", so an
# absolute name expands to <root>//Users/... and is skipped exactly as a missing
# file is. The run fell back to the offline estimate, and its WARN listed three
# credential sources without saying that the one file the caller named could
# never have been read. So an absolute name is a usage error, refused here: once
# the root is known, and before the preflight and the measurement part ways, so
# --check-credential and --exact give one answer about the same argv — the
# property #271 established for the request itself.
#
# The root is why an absolute path is the natural first attempt. In a linked
# worktree `git rev-parse --show-toplevel` is the WORKTREE, so a key kept in the
# main checkout's .env matches no name at the root, and the spelling that does
# match climbs out of it — ../../.env or ../../../.env, depending on the layout.
# The error computes that spelling rather than leave it to a guess.

# rel_from_root <physical-root> <physical-path>: the path as a name joined to
# the root — one `../` per root component the path does not share, then the
# rest. Parameter expansion only; GNU `realpath --relative-to` is not on macOS.
rel_from_root() {
  local from="$1" to="$2" up=""
  while :; do
    case "$to" in "$from"/*) break ;; esac
    from="${from%/*}"
    up="../$up"
    # Out of components: "" + "/" prefixes every absolute path, so stop here.
    [ -n "$from" ] || break
  done
  printf '%s%s' "$up" "${to#"$from"/}"
}

_abs_seen=0
_root_phys="$(pwd -P)"

refuse_abs_header() {
  [ "$_abs_seen" -eq 0 ] || return 0
  echo "ERROR --env-file takes names relative to the repo root, joined to it rather than" >&2
  echo "      opened as paths, so an absolute one can never be read: it would be skipped" >&2
  echo "      exactly as a missing file is, with nothing to say why." >&2
  echo "      The repo root is \`git rev-parse --show-toplevel\`, which in a linked" >&2
  echo "      worktree is the worktree rather than the main checkout. Here it is:" >&2
  echo "        $ROOT" >&2
  _abs_seen=1
}

# refuse_abs <absolute-name>: one line naming the relative spelling that reaches
# it, or why none does.
refuse_abs() {
  local name="$1" dir rel=""
  refuse_abs_header
  # Physical on both sides: the kernel resolves the `..` in "$ROOT/../.env"
  # against the real directory, so the arithmetic must too. Then -ef confirms
  # the name reaches THIS file before it is offered, so the suggestion is a
  # checked answer rather than a computed guess.
  dir="$(cd "$(dirname "$name")" 2>/dev/null && pwd -P)" || dir=""
  # `${dir%/}` so a file directly under / is "/.env", not "//.env".
  if [ -n "$dir" ]; then
    rel="$(rel_from_root "$_root_phys" "${dir%/}/${name##*/}")"
  fi
  if [ -z "$rel" ] || [ ! -f "$ROOT/$rel" ] || [ ! "$ROOT/$rel" -ef "$name" ]; then
    echo "      $name -> no such file, so no name reaches it either" >&2
    return 0
  fi
  # The value is split on whitespace, so a spelling that holds some is not one
  # name either, and offering it would be offering the next refusal.
  case "$rel" in
    *[[:space:]]*)
      echo "      $name -> its relative spelling, $rel, holds a space, and --env-file" >&2
      echo "      splits on spaces, so no name reaches it: export ANTHROPIC_API_KEY instead" >&2 ;;
    *) echo "      $name -> pass it as: --env-file $rel" >&2 ;;
  esac
}

# A space in an absolute path used to be split like any other: "/Users/me/My
# Repo/.env" was refused as "/Users/me/My -> no such file", which is false, and
# the file the caller named went unmentioned (#296 CR 23). So the WHOLE value is
# tried first, as the one path it may be; only if it is not an existing file is
# it split, and then the refusal says that it was.
case "$ENV_FILES" in
  /*[[:space:]]*) if [ -f "$ENV_FILES" ]; then refuse_abs "$ENV_FILES"; fi ;;
esac
if [ "$_abs_seen" -eq 0 ]; then
  # Unquoted, as at the lookup: the value is a space-separated list of names.
  for _name in $ENV_FILES; do
    case "$_name" in /*) refuse_abs "$_name" ;; esac
  done
  if [ "$_abs_seen" -eq 1 ]; then
    case "$ENV_FILES" in
      *[[:space:]]*)
        echo "      (--env-file splits its value on spaces into names, and the names above" >&2
        echo "      are what it read: a path holding a space is not one name.)" >&2 ;;
    esac
  fi
fi
[ "$_abs_seen" -eq 0 ] || exit 1

# The other half of #296: a name that is well-formed and simply missed. Which of
# the names --env-file passed were absent, and which were present but held no
# usable ANTHROPIC_API_KEY — the part of "no credential found" a caller can act
# on, whether the cause is a typo, the wrong directory, or a worktree root.
# Only for an explicit --env-file: the default names are the documented
# convention and the generic line already says ".env". Silent under
# --no-env-file, which stops the files being searched at all. <prefix> carries
# the caller's indentation, so the line sits inside the message it extends.
#
# Not only when nothing resolved. An `ant` profile resolves last and always, so
# with one installed a mistyped name was never itemised and the run surfaced as
# a JWT complaint about a credential the caller never chose (#296 CR 25). The
# oauth branches call this too, with <suffix> saying what answered instead.
env_file_misses() {
  local f out=""
  if [ "$NO_ENV_FILE" -eq 1 ]; then
    return 0
  fi
  if [ "$ENV_FILE_EXPLICIT" -eq 0 ]; then
    env_file_tried "$@"
    return 0
  fi
  for f in $ENV_FILES; do
    if [ -f "$ROOT/$f" ]; then
      out="${out:+$out; }$f holds no usable ANTHROPIC_API_KEY"
    else
      out="${out:+$out; }$f not found"
    fi
  done
  [ -n "$out" ] || return 0
  printf '%s--env-file names are searched under the repo root, %s: %s%s\n' \
    "$1" "$ROOT" "$out" "${2:-}" >&2
}
OAUTH_INSTEAD="; none was used, so the \`ant auth\` profile answered instead"

# The default names, in a linked worktree only: every path the lookup tried,
# the primary checkout's included, and where --env-file comes in (#525). In the
# primary itself the convention needs no roll-call: the generic line says .env.
# Paths only, never a value.
env_file_tried() {
  local f out=""
  [ -n "$PRIMARY" ] || return 0
  for f in $ENV_FILES; do out="${out:+$out, }$ROOT/$f"; done
  for f in $ENV_FILES; do out="${out:+$out, }$PRIMARY/$f"; done
  printf '%sno usable ANTHROPIC_API_KEY in this linked worktree or its primary checkout: tried %s%s\n' \
    "$1" "$out" "${2:-}" >&2
  printf '%sa file elsewhere: --env-file NAMES, relative to %s\n' "$1" "$ROOT" >&2
}

# The budgets, through the SAME chain as context-budget-guard.sh and
# context-delta.sh: flag, then CONTEXT_BUDGET, then .skills/context-budget, then
# the default. This script used to hardcode 6000 and read the flag only, so the
# two continuous surfaces honoured a repo's configured budget and the WEEKLY
# MEASUREMENT did not — and it is this script that puts `budget` and
# `over_budget` on the ledger row, which score-cohort.sh divides by and #118
# proposes as the adherence metric. install-guard.sh --budget writes that knob,
# so the supported way to configure a budget was the one that produced the
# disagreement (#126).
BUDGET="$(ctx_read_num_knob "$BUDGET_OVERRIDE" "${CONTEXT_BUDGET-}" \
  "$ROOT/.skills/context-budget" 6000)"
DOC_BUDGET="$(ctx_read_num_knob "$DOC_BUDGET_OVERRIDE" "${CONTEXT_DOC_BUDGET-}" \
  "$ROOT/.skills/context-doc-budget" 10000)"
# The third tier, through the same chain, for the same reason: the cadence's
# drift report, the write guard and the review delta must all call a file at 99%
# of budget the same thing (#273).
PROXIMITY_PCT="$(ctx_proximity_pct "$ROOT" "$PROXIMITY_OVERRIDE")"

# --- one credential, one request ------------------------------------------
# The preflight and the measurement resolve the same credential through these
# two definitions and send the same request from them. While they were separate
# the preflight tested PRESENCE and the run tested ACCEPTANCE, so a key that
# authenticated but could not spend — lapsed credit balance, exhausted quota,
# an entitlement that does not cover --model — passed Phase 0 green and the run
# exit-4d eight phases later on a row it could no longer record (#271).

# Resolve a credential and export it in the form its transport needs. Sets
# CRED_SOURCE (a short id the caller switches on) and CRED_DESC (the phrase a
# message can quote). Prints nothing, and never handles the value beyond
# exporting it. Returns 1 when nothing resolves.
#
# The order is load-bearing, and it is not the obvious one. An API key is first.
# A repo-root secrets file is SECOND, ahead of `ant auth`, because the OAuth path
# is currently non-functional against this endpoint: it authenticates fine and
# then count_tokens answers HTTP 401 "jwt auth is not yet supported on
# count_tokens", so trying it first meant that on a machine with the `ant` CLI
# installed the broken credential won and a perfectly good key in .env was never
# reached. It is kept, last, because the endpoint may support JWT later.
#
# Only the FIRST source that resolves is used, and there is no falling through
# to the next when it is refused. The preflight therefore probes exactly the
# credential the measurement would use, rather than the best one available.
ctx_resolve_credential() {
  CRED_SOURCE=""
  CRED_DESC=""
  if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    export ANTHROPIC_API_KEY
    CRED_SOURCE="env"
    CRED_DESC="ANTHROPIC_API_KEY from the environment"
    return 0
  fi
  if [ "$NO_ENV_FILE" -eq 0 ]; then
    # Unquoted $ENV_FILES is deliberate: it is a space-separated list of names,
    # passed as one argument each.
    # shellcheck disable=SC2086
    if ANTHROPIC_API_KEY="$(ctx_api_key_from_env_file "$ROOT" $ENV_FILES)" \
      && [ -n "$ANTHROPIC_API_KEY" ]; then
      export ANTHROPIC_API_KEY
      CRED_SOURCE="env-file"
      CRED_DESC="ANTHROPIC_API_KEY from a repo-root secrets file ($ENV_FILES)"
      return 0
    fi
    # The default names only: an explicit --env-file names files under the
    # root and means them (#525). One name at a time, so the file is named.
    if [ "$ENV_FILE_EXPLICIT" -eq 0 ] && [ -n "$PRIMARY" ]; then
      local _name
      for _name in $ENV_FILES; do
        if ANTHROPIC_API_KEY="$(ctx_api_key_from_env_file "$PRIMARY" "$_name")" \
          && [ -n "$ANTHROPIC_API_KEY" ]; then
          export ANTHROPIC_API_KEY
          CRED_SOURCE="env-file"
          CRED_DESC="ANTHROPIC_API_KEY from the primary checkout's secrets file ($PRIMARY/$_name)"
          return 0
        fi
      done
    fi
    # A failed lookup leaves the name set to the empty string. The request
    # builder treats empty as absent, so nothing breaks today — but an exported
    # empty credential is a trap for the next reader of this environment, and
    # unsetting keeps "resolved" and "present" the same thing here too.
    unset ANTHROPIC_API_KEY
  fi
  if command -v ant >/dev/null 2>&1 \
    && ANTHROPIC_OAUTH_TOKEN="$(ant auth print-credentials --access-token 2>/dev/null)" \
    && [ -n "$ANTHROPIC_OAUTH_TOKEN" ]; then
    export ANTHROPIC_OAUTH_TOKEN
    CRED_SOURCE="oauth"
    CRED_DESC="the \`ant auth\` profile"
    return 0
  fi
  return 1
}

# Write the count_tokens request to <path>. ONE definition: the preflight probe
# and every per-file count must send byte-identical requests — same headers,
# same auth, same host — or the preflight answers for a request the run never
# makes, which is the whole of #271.
#
# Exit status is part of its contract, because the two failures need different
# responses: 1 = the endpoint answered and refused, 2 = the endpoint was never
# reached (or answered unintelligibly). count_tokens() treats both as one
# per-file fallback; --check-credential does not.
ctx_write_count_py() {
  cat >"$1" <<'PY'
import json, os, sys, urllib.error, urllib.parse, urllib.request

# The SDK's own knob, honoured so a gateway deployment counts against the
# endpoint it actually has — and so the preflight can be exercised against a
# stub, which is the only way to test "the API said no" without a bad key.
BASE = (os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com").rstrip("/")


def where():
    """The endpoint, named safely — empty when it is the API's own.

    PARSED, not trimmed. ANTHROPIC_BASE_URL may carry credentials in its
    userinfo, and this script's discipline is that it never prints one; only
    scheme, host and port survive, so a token in the URL cannot reach a log,
    and an "@" later in the path or query cannot mis-split the authority the
    way a string trim would.

    One definition, because three callers need the same answer: the two error
    paths below, which is how a --exact WARN names the host it could not reach,
    and --endpoint, which is how the preflight names it on success.
    """
    if not os.environ.get("ANTHROPIC_BASE_URL"):
        return ""
    parts = urllib.parse.urlsplit(BASE)
    host = parts.hostname or ""
    if not host:
        return ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return f"{parts.scheme}://{host}"


def note_endpoint():
    """A SEPARATE stderr line, never folded into the message.

    Putting the host inside "HTTP 400: <message>" would break the preflight's
    split at the first colon — a URL carries one of its own — and appending it
    to the message would put it inside the quotation attributed to the
    endpoint, which is the misattribution CR 7 removed.
    """
    shown = where()
    if shown:
        print(f"endpoint: {shown}", file=sys.stderr)


def base_problem():
    """Why BASE cannot be addressed, or "" when it can.

    Checked BEFORE anything is sent, because urllib.request.Request() raises
    ValueError for a URL with no scheme, that raise sat outside the try below,
    and the traceback escaping with status 1 was read by the caller as a
    REFUSAL — so `ANTHROPIC_BASE_URL=gateway.example.com`, the likeliest way to
    mistype this knob, reported a perfectly good credential as one the endpoint
    rejected, and quoted 900 characters of traceback as the endpoint's words.

    Names the variable, never its value: it may carry credentials in its
    userinfo, which is what where() exists to strip.
    """
    if not os.environ.get("ANTHROPIC_BASE_URL"):
        return ""
    parts = urllib.parse.urlsplit(BASE)
    if parts.scheme not in ("http", "https"):
        return "ANTHROPIC_BASE_URL has no http:// or https:// scheme"
    if not parts.hostname:
        return "ANTHROPIC_BASE_URL names no host"
    return ""


if len(sys.argv) > 1 and sys.argv[1] == "--endpoint":
    print(where())
    sys.exit(0)

# Exit 2, the caller's infrastructure code: a knob that cannot be parsed is not
# a verdict on a credential, and saying so costs one check before any request.
problem = base_problem()
if problem:
    print(f"count_tokens cannot be addressed: {problem}", file=sys.stderr)
    sys.exit(2)

path, model = sys.argv[1], sys.argv[2]
body = json.dumps({
    "model": model,
    "messages": [
        {"role": "user", "content": open(path, encoding="utf-8", errors="replace").read()}
    ],
}).encode()
headers = {
    "anthropic-version": "2023-06-01",
    "content-type": "application/json",
}
if os.environ.get("ANTHROPIC_API_KEY"):
    headers["x-api-key"] = os.environ["ANTHROPIC_API_KEY"]
else:
    # An OAuth profile token authenticates on Authorization: Bearer and needs the
    # oauth beta header; /v1/messages* rejects it without one.
    headers["authorization"] = "Bearer " + os.environ["ANTHROPIC_OAUTH_TOKEN"]
    headers["anthropic-beta"] = "oauth-2025-04-20"

try:
    req = urllib.request.Request(
        BASE + "/v1/messages/count_tokens",
        data=body,
        headers=headers,
    )
except ValueError:
    # Defence in depth behind base_problem(): whatever urllib refuses to parse
    # is infrastructure, not a refusal. The exception text quotes the full URL,
    # so it is deliberately NOT printed — that is where a userinfo token would
    # be.
    print(
        "count_tokens cannot be addressed: ANTHROPIC_BASE_URL is not a usable URL",
        file=sys.stderr,
    )
    sys.exit(2)
try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        tokens = json.load(resp)["input_tokens"]
except urllib.error.HTTPError as exc:
    # The response body carries the actionable reason (bad model id, expired
    # key, exhausted credit); the status line alone does not. Prefer the API's
    # own error.message — "Your credit balance is too low to access the
    # Anthropic API" is a sentence an operator can act on, and nothing this
    # script could infer from a 400 comes close.
    raw = exc.read().decode("utf-8", "replace")
    try:
        detail = json.loads(raw)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = raw
    print(f"HTTP {exc.code}: {detail[:300]}".replace("\n", " "), file=sys.stderr)
    note_endpoint()
    sys.exit(1)
except (urllib.error.URLError, OSError) as exc:
    print(f"count_tokens unreachable: {exc}", file=sys.stderr)
    note_endpoint()
    sys.exit(2)
except (KeyError, ValueError, TypeError) as exc:
    print(f"count_tokens answered without a token count: {exc}", file=sys.stderr)
    note_endpoint()
    sys.exit(2)
print(tokens)
PY
}

# --check-credential: answer "will --exact succeed?" BEFORE a run commits to
# eight phases of work — by ASKING, because the endpoint is the only thing that
# knows. Presence is not acceptance, and the failure this preflight exists to
# prevent is not a property of the credential's shape but of the account behind
# it at that moment, so no list of known-bad cases can enumerate it (#271). One
# count_tokens call on a one-character body: free, and the same request the run
# will make, for the same --model. The question stays whether the LEDGER ROW
# will be exact, not whether something authenticated. Prints the source that
# answered and the endpoint's own words on refusal, never the value.
if [ "$CHECK_CRED" -eq 1 ]; then
  # Exit 2, not 3: a missing interpreter is neither an absent credential nor a
  # refused one, and 3 sends the reader to the one thing that is not wrong. It
  # is the same distinction the unreachable branch below draws — the endpoint
  # cannot be reached, and here it cannot even be addressed.
  if ! command -v python3 >/dev/null 2>&1; then
    echo "ERROR python3 is missing, so --exact cannot call the endpoint at all." >&2
    echo "      Nothing here is a verdict on a credential: install python3." >&2
    exit 2
  fi
  if ! ctx_resolve_credential; then
    echo "no: no credential found. Set ANTHROPIC_API_KEY, or put it in a repo-root" >&2
    echo "    .env — resolve this BEFORE starting the run; in autonomous mode, abort." >&2
    env_file_misses "    "
    exit 3
  fi
  _probe="$(mktemp -d)" || { echo "ERROR mktemp failed" >&2; exit 2; }
  trap 'rm -rf "$_probe"' EXIT
  ctx_write_count_py "$_probe/count.py"
  printf 'x' >"$_probe/probe.txt"
  _rc=0
  python3 "$_probe/count.py" "$_probe/probe.txt" "$MODEL" >/dev/null 2>"$_probe/err" || _rc=$?
  # Newlines flattened so a multi-line body stays one quotable sentence; the
  # trailing space that leaves would otherwise sit between the message and the
  # period a reader expects.
  # The request builder reports the host on its own `endpoint:` line, so drop
  # that line here: this block names the host itself, and printing it twice in
  # one verdict reads as two different hosts.
  #
  # `sed '/…/d'`, never `grep -v`: on the SUCCESS path this file is empty, grep
  # matches nothing and exits 1, and under `set -euo pipefail` that killed the
  # whole preflight with status 1 and no output at all. sed's status does not
  # encode whether anything matched.
  _why="$(sed '/^endpoint: /d' "$_probe/err" | tr '\n' ' ' | sed 's/ *$//')"
  # Name the host whenever it is not the API's own. ANTHROPIC_BASE_URL redirects
  # where the credential is SENT, so a stale one turns into "invalid x-api-key"
  # from a proxy — a credential verdict about a host the reader did not know was
  # in play. Silent on the default, so the ordinary line stays short.
  #
  # Asked of the request builder rather than read from the environment: the
  # variable may carry credentials in its userinfo, and echoing it verbatim put
  # a secret in every log this line reaches. `where()` there is the one place
  # that redaction lives, and an `if` rather than `[ … ] && …` so the statement
  # cannot become a block's exit status if it is ever moved (docs/STYLE.md).
  _at=""
  # Stderr not discarded: a --endpoint that breaks should say why. The `||`
  # keeps it non-fatal, which is all the redirect was buying.
  _shown="$(python3 "$_probe/count.py" --endpoint)" || _shown=""
  if [ -n "$_shown" ]; then
    _at=" at $_shown"
  fi
  if [ "$_rc" -eq 0 ]; then
    # Accepted is still not chosen (#296 CR 55): once count_tokens takes JWT, a
    # profile answering in place of a named file reaches this line, and --help
    # promises the names whenever only the profile resolves. Stderr, a WARN as
    # the measurement's is, so stdout stays the one verdict line.
    if [ "$CRED_SOURCE" = oauth ]; then env_file_misses "WARN " "$OAUTH_INSTEAD"; fi
    echo "ok: $CRED_DESC, accepted by count_tokens for $MODEL$_at"
    exit 0
  fi
  if [ "$_rc" -eq 1 ]; then
    # Split the status this script rendered from the words the endpoint chose.
    # "The endpoint said: HTTP 400: ..." attributed the prefix to the endpoint,
    # and the whole argument for quoting error.message is that its wording is
    # what to trust. `#*:` takes the SHORTEST match, so a message containing a
    # colon survives intact; an unrecognised shape falls through with _said as
    # the entire line, which loses precision rather than content.
    #
    # Matching on ":" and trimming, rather than on ": ", is what handles an
    # EMPTY error.message. `HTTP 401:` with nothing after it failed the ": "
    # pattern, so the whole line fell through and was quoted as the endpoint's
    # words — the misattribution above, rebuilt for one input inside its own
    # fix. An endpoint that said nothing is now reported as having said nothing.
    _code=""
    _said="$_why"
    case "$_why" in
      "HTTP "*":"*)
        _code="${_why%%:*}"
        _said="${_why#*:}"
        _said="${_said# }"
        if [ -z "$_said" ]; then
          _said="(no message in the response body)"
        fi
        ;;
    esac
    echo "no: $CRED_DESC resolved, and count_tokens$_at REFUSED it for $MODEL${_code:+ ($_code)}." >&2
    echo "    The endpoint said: $_said" >&2
    echo "    Resolve this BEFORE starting the run; in autonomous mode, abort." >&2
    echo "    Every later phase would otherwise do its work and record-telemetry.sh" >&2
    echo "    would refuse the row at the end." >&2
    if [ "$CRED_SOURCE" = oauth ]; then env_file_misses "    " "$OAUTH_INSTEAD"; fi
    exit 3
  fi
  echo "ERROR could not reach count_tokens$_at to test $CRED_DESC: $_why" >&2
  echo "      That is a verdict on the network or the configuration, not on the" >&2
  echo "      credential — an offline runner, and a base URL that cannot be" >&2
  echo "      addressed, both reach this line with a perfectly good key, so it" >&2
  echo "      exits 2 (infrastructure) rather than 3 (fix your credential)." >&2
  if [ "$CRED_SOURCE" = oauth ]; then env_file_misses "      " "$OAUTH_INSTEAD"; fi
  exit 2
fi

# After the preflight, deliberately: --check-credential measures nothing, so a
# flag that only matters to a measurement must not make it refuse to answer.
# --calibrate asks to write, so it contradicts --no-write; and it persists a
# MEASUREMENT, so without --exact there is nothing to persist — the offline
# estimate is derived from the very files it would write.
if [ "$CALIBRATE" -eq 1 ] && [ "$NO_WRITE" -eq 1 ]; then
  echo "ERROR --calibrate and --no-write contradict each other" >&2; exit 1
fi
if [ "$CALIBRATE" -eq 1 ] && [ "$EXACT" -eq 0 ]; then
  echo "ERROR --calibrate needs --exact: an estimate cannot calibrate the estimator" >&2; exit 1
fi
# --anchor on the same terms, plus one: it is --calibrate minus the ratio, so
# asking for both is asking for the ratio and for leaving it alone.
if [ "$ANCHOR" -eq 1 ] && [ "$NO_WRITE" -eq 1 ]; then
  echo "ERROR --anchor and --no-write contradict each other" >&2; exit 1
fi
if [ "$ANCHOR" -eq 1 ] && [ "$CALIBRATE" -eq 1 ]; then
  echo "ERROR --anchor persists the anchors alone, --calibrate the anchors and the ratio; pass one" >&2; exit 1
fi
if [ "$ANCHOR" -eq 1 ] && [ "$EXACT" -eq 0 ]; then
  echo "ERROR --anchor needs --exact: an estimate cannot anchor the estimator" >&2; exit 1
fi

# Which version of the skill is producing this measurement — carried into the
# ledger row so a later A/B can group by it.
SKILL_META="$(ctx_skill_version "$_libdir")" || SKILL_META=""
SKILL_VERSION="${SKILL_META%%"$CTX_TAB"*}"
SKILL_COMMIT="${SKILL_META#*"$CTX_TAB"}"

# Reference-doc root: --docs-dir, then CONTEXT_DOCS_DIR, then the .skills knob,
# then docs. The write guard and context-delta.sh read the same knob, so setting
# it once points all three at one tree.
DOCS_DIR="$(ctx_docs_dir "$ROOT" "$DOCS_DIR")"
# --archival, else CTX_ARCHIVAL, else the default: the flag-then-env order
# --docs-dir and CONTEXT_DOCS_DIR follow above (#465). An empty CTX_ARCHIVAL is
# the default here as in the library's `${CTX_ARCHIVAL:-…}`, so Phase 1 and the
# continuous surfaces read one setting one way; only the FLAG's "" measures
# everything. Without this, CTX_ARCHIVAL=history moved every surface but the
# one measuring the budget.
if [ "$ARCHIVAL_SET" -eq 0 ]; then
  ARCHIVAL="${CTX_ARCHIVAL:-$ARCHIVAL}"
fi
# --archival feeds the library's matcher, which both continuous surfaces use too.
# Read by ctx_is_archival in _context-lib.sh, which shellcheck cannot see across
# `source` — dropping this assignment silently pins the matcher to the library
# default and makes --archival a no-op.
# shellcheck disable=SC2034
CTX_ARCHIVAL="$ARCHIVAL"

if [ -z "$POLICY" ]; then
  for cand in AGENTS.md CLAUDE.md; do
    [ -f "$cand" ] && { POLICY="$cand"; break; }
  done
fi
# The trim the docs dir already gets in ctx_read_str_knob, so the policy is one
# path wherever this run compares or records it: the walk matches it against
# `norm`'s output, which never carries a leading `./`, and it names the ledger
# row's `file` and the policy's calibration row, which the write guard looks up
# by the bare path. `--file ./docs/AGENTS.md` kept the prefix in all of them
# (#277). The inventory's skip compares identity and needs none of this.
POLICY="${POLICY#./}"
if [ -z "$POLICY" ] || [ ! -f "$POLICY" ]; then
  echo "ERROR no policy file found (looked for AGENTS.md, CLAUDE.md under $ROOT)" >&2
  exit 1
fi

TMP="$(mktemp -d)" || { echo "ERROR mktemp failed" >&2; exit 2; }
trap 'rm -rf "$TMP"' EXIT
TAB="$(printf '\t')"
# Files every link extraction can APPEND to but that may legitimately stay
# empty. json_list reads with `<"$f"`, which aborts under set -e on a file no
# failure ever created — so the clean run, not the broken one, would be the
# one that crashed.
: >"$TMP/unchecked"

# --- token counting -------------------------------------------------------
# Default is the calibrated offline estimate, not a measurement. --exact calls
# messages/count_tokens, the only accurate tokenizer for Claude models (tiktoken
# is OpenAI's and undercounts Claude text by 15-20%, more on code).
# Counting is free, so --exact costs nothing but a credential. An unset API key
# does NOT mean there are no credentials — ctx_resolve_credential above tries
# three sources, in an order whose reasoning lives with it, and this branch only
# says out loud which one answered.
EXACT_OK=0
if [ "$EXACT" -eq 1 ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo "WARN --exact requires python3; using offline estimate" >&2
  elif ctx_resolve_credential; then
    EXACT_OK=1
    case "$CRED_SOURCE" in
      env-file)
        # The source that makes an interactive run match a scheduled one: a
        # Claude Code session exports no key and usually has no `ant` CLI, so
        # without this the interactive path writes an estimate row into a ledger
        # of exact rows and every delta afterwards is null.
        echo "INFO --exact read $CRED_DESC; pass --no-env-file to refuse" >&2 ;;
      oauth)
        # Announced rather than presented as a working choice: OAuth tokens go
        # on `Authorization: Bearer` with the oauth beta header, and the endpoint
        # rejects JWT auth today.
        echo "WARN --exact falling back to the \`ant auth\` profile; count_tokens does not" >&2
        echo "     yet accept JWT auth, so this will very likely 401 and degrade to the" >&2
        echo "     offline estimate. Set ANTHROPIC_API_KEY or put it in .env instead." >&2
        env_file_misses "WARN " "$OAUTH_INSTEAD" ;;
    esac
  else
    echo "WARN --exact needs ANTHROPIC_API_KEY, the key in a repo-root .env, or an \`ant auth login\` profile; using offline estimate" >&2
    env_file_misses "WARN "
    echo "WARN the resulting row records tokens_exact=false, which suppresses every delta against an exact row" >&2
  fi
fi

if [ "$EXACT_OK" -eq 1 ]; then
  ctx_write_count_py "$TMP/count.py"
fi

# Offline token estimate, used unless --exact supplies a real count. The ratio
# and its calibration live in the library so the guard and context-delta.sh
# cannot disagree with this script about it.
# Read by ctx_est_from_bytes in _context-lib.sh (and by the repo-ratio fallback
# in ctx_est_tokens_for), which shellcheck cannot see across `source` — dropping
# this assignment silently discards the repo's measured calibration and prices
# every estimate at CTX_BPT_DEFAULT_X100 instead.
# shellcheck disable=SC2034
CTX_BPT_X100="$(ctx_bytes_per_token_x100 "$ROOT")"
# Report a broken calibration artifact once, here, rather than once per
# file priced (CR finding 26). Advisory: never changes the exit code.
ctx_validate_counts "$ROOT"

est_tokens() {
  # "<tokens>\t<source>" — a file's own last exact measurement first, the
  # repo-wide ratio second. The same order the write guard and context-delta.sh
  # use, so an estimate-only run and the hook report the same number for the
  # same file rather than two numbers a reader has to reconcile (#145).
  #
  # The read is checked, and the failure is fatal, because this one failed
  # SILENTLY (#184). The bare `$(wc -c <"$1")` it replaces sat in argument
  # position, which errexit does not check: an unreadable file did not abort
  # anything, it handed ctx_est_tokens_for an empty byte count, which coerces a
  # non-numeric count to 0. Measured against a doc with the two upstream guards
  # removed, the run exited 0 and emitted a complete JSON object carrying
  # `"tokens": 0` beside `"bytes": 777`, and `tokens_docs: 0` in the totals.
  # A fabricated zero in the artifact that drives budget decisions and telemetry
  # appends is the one outcome this script's exit-2 contract exists to prevent,
  # and it is strictly worse than the loud death #157 fixed.
  #
  # Not reachable end to end today, and guarded anyway — the same call this
  # file's `unchecked` append already makes. Every path in reads the same file
  # moments earlier (the policy through the checked read below, a doc through
  # #157's inventory guard), so any condition that fails here has already
  # failed upstream. That is a fact about the order of three reads, not about
  # this one, and a read whose correctness rests on another read's placement is
  # one refactor away from being wrong quietly.
  #
  # `2>` before `<"$1"`: bash applies redirections left to right and the input
  # redirect is the one that fails, so set up later its diagnosis would land on
  # the terminal rather than in the file quoted below.
  local rc=0 bytes
  bytes=$(LC_ALL=C wc -c 2>"$TMP/estread.err" <"$1") || rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "ERROR could not read $1 while pricing it (wc exit $rc):" \
      "$(tr -d '\n' <"$TMP/estread.err")" >&2
    exit 2
  fi
  ctx_est_tokens_for "$ROOT" "$1" "$bytes"
}

count_tokens() {
  # count_tokens <file> -> token count on stdout. Falls back to the estimate on any
  # per-file failure, so one bad response degrades a number rather than the run.
  local f="$1" est_out est out rc=0
  # `|| exit $?` rather than a bare assignment, because errexit cannot carry
  # est_tokens' refusal out of here (#184). Command substitution runs with
  # errexit UNSET — bash only offers `shopt -s inherit_errexit` to change that,
  # and it does not exist before bash 4.4, which this cohort cannot assume (the
  # development platform ships 3.2). So est_tokens exiting 2 inside `$( )` sets
  # this assignment's status and nothing else: without the explicit propagation
  # the run continued with an EMPTY token count, reached `[ "$P_TOKENS" -le 0 ]`
  # with nothing in it, and printed `[: : integer expression expected` before
  # dying somewhere unrelated. Verified both ways before this line was written.
  #
  # This is not the API-failure path the note above describes, and must not be
  # routed into it: the estimate IS the fallback, so a file that cannot be read
  # has nothing left to fall back to.
  est_out="$(est_tokens "$f")" || exit $?
  est="${est_out%%"$CTX_TAB"*}"
  # Which estimator produced the fallback, recorded for the caller the same way
  # and for the same reason as the exactness marker below.
  printf '%s' "${est_out#*"$CTX_TAB"}" >"$TMP/last_est_source"
  # Clear the PER-CALL marker before counting, so last_count_exact answers for
  # this file and not for whichever file failed earlier in the run (#123).
  rm -f "$TMP/last_fell_back" 2>/dev/null || true
  if [ "$EXACT_OK" -ne 1 ]; then printf '%s' "$est"; return 0; fi
  out="$(python3 "$TMP/count.py" "$f" "$MODEL" 2>"$TMP/ct.err")" || rc=$?
  if [ "$rc" -ne 0 ] || ! printf '%s' "$out" | grep -qE '^[0-9]+$'; then
    # `tr '\n' ' '`, not `tr -d`: the request builder reports a redirected host
    # on its own `endpoint:` line, and deleting the newline would run it into
    # the message. This is the WARN a scheduled run actually meets when a
    # gateway URL goes stale, so the host belongs in it.
    echo "WARN exact count failed for $f ($(tr '\n' ' ' <"$TMP/ct.err" | sed 's/ *$//')); using estimate" >&2
    # Record the fallback for the caller. A marker FILE, not a variable: this
    # function is invoked in a command substitution, so its subshell cannot set
    # anything in the parent. Holding a credential is not the same as having
    # counted — without this, an accepted-but-rejected credential (see the `ant`
    # note above) reported tokens_exact=true over numbers that were entirely
    # estimates, which is the one lie the whole comparability chain cannot survive.
    : >"$TMP/count_fell_back"
    : >"$TMP/last_fell_back"
    printf '%s' "$est"
  else
    printf '%s' "$out"
  fi
}

last_count_exact() {
  # true/false for the count_tokens call that JUST returned. Read it immediately
  # after the call, before the next one clears the marker.
  #
  # The run-wide flag on `policy` answers "is this whole measurement comparable
  # with an exact ledger row?", which is the right question for the ledger and the
  # wrong one for a per-doc consumer: a downstream budget gate reading a run-wide
  # false has to suppress all 29 rows, including the 28 counted exactly (#123).
  if [ "$EXACT_OK" -eq 1 ] && [ ! -f "$TMP/last_fell_back" ]; then
    printf 'true'
  else
    printf 'false'
  fi
}

last_token_source() {
  # Where the number that JUST came back came from: "exact" from count_tokens,
  # "file" from that file's own cached measurement, "repo" from the repo-wide
  # ratio. Read it immediately after the call, as for last_count_exact.
  #
  # #145 is a case study in the cost of leaving this out. A guard estimate that
  # over-reported four docs was quoted into a plan document, an issue comment and
  # several status reports before anyone re-derived it; nothing the tool emitted
  # said which of two figures, up to 23% apart, had produced the number. An
  # estimate that cannot say where it came from is an estimate readers either
  # over-trust or learn to ignore, and both are how the advisory decays.
  if [ "$EXACT_OK" -eq 1 ] && [ ! -f "$TMP/last_fell_back" ]; then
    printf 'exact'
  else
    cat "$TMP/last_est_source" 2>/dev/null || printf 'repo'
  fi
}

jesc() {
  # Minimal JSON string escaping for the values this script emits (repo-relative
  # paths and markdown headings): backslash, double quote, tab.
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' -e "s/$TAB/\\\\t/g"
}

# --- policy file ----------------------------------------------------------
# The same checked read the doc inventory does further down, for the same reason
# and one stage earlier (#184). A policy file that exists but cannot be read —
# permissions, a broken symlink, a file replaced between the resolution above
# and this line — went through two bare redirects: `<script>: line NNN:
# AGENTS.md: Permission denied` on stderr, empty stdout, and exit 1. This
# script's header promises exit 2 on infrastructure failure precisely so a
# caller cannot mistake a broken measurement for a clean one, so 1 broke the
# promise as well as leaving the failure undiagnosed.
#
# One `wc -l -c` rather than two calls, so an unreadable file is one failure to
# diagnose rather than two — and under `set -e` the second call never ran
# anyway, which is why the old failure named line 475 and never 476.
#
# `2>` comes BEFORE `<"$POLICY"`, because bash applies redirections left to
# right and the input redirect is the one that fails: set up later, its
# diagnosis lands on the terminal instead of in the file this reads back.
P_RC=0
P_WC=$(LC_ALL=C wc -l -c 2>"$TMP/policyread.err" <"$POLICY") || P_RC=$?
if [ "$P_RC" -ne 0 ]; then
  echo "ERROR could not read $POLICY, the policy file being measured (wc exit $P_RC):" \
    "$(tr -d '\n' <"$TMP/policyread.err")" >&2
  exit 2
fi
read -r P_LINES P_BYTES <<<"$P_WC"
P_TOKENS=$(count_tokens "$POLICY")
P_SOURCE="$(last_token_source)"
# An empty policy file yields zero tokens, which the bytes-per-token ratio below
# divides by. Refuse it here, before a single byte of JSON is emitted: falling
# through printed a bare "{" to stdout and exited 1, so a caller piping into
# record-telemetry.sh saw "stdin is not measure-context.sh JSON" and never the
# real cause. Exit 2 — this is an infrastructure failure, not a usage error.
# Checked before the clamp below so the message reports the true byte count.
if [ "$P_TOKENS" -le 0 ]; then
  echo "ERROR $POLICY has no measurable content ($P_BYTES bytes, $P_TOKENS tokens)" >&2
  exit 2
fi
[ "$P_BYTES" -gt 0 ] || P_BYTES=1

# --- section census -------------------------------------------------------
# Two levels, because the section is not reliably the unit of demotion. Measured
# on this repo's first real run, three of four demotions were A+B splits: the `##`
# section stayed and its `###` subsections moved. A `##`-only census hides the
# unit the decision is actually made on, and leaves the run estimating the split
# by eye.
#
# `##` rows keep their full byte total INCLUDING their subsections, so `share`
# still means share-of-file and the rows still sum to wc -c. `###` rows are
# reported separately, each naming its parent.
#
# `/^### /` cannot match `#### x` (### then #, not a space), so deeper headings
# fall through to the body of their enclosing `###` — which is correct: they are
# not independently demotable.
#
# LC_ALL=C makes awk's length() byte-based rather than character-based, so the
# per-section bytes sum to wc -c.
AWK_RC=0
LC_ALL=C awk -v tab="$TAB" '
  function flush2() { if (h2 != "") printf "2%s%d%s%d%s%s%s\n", tab, l2, tab, b2, tab, h2, tab }
  function flush3() { if (h3 != "") printf "3%s%d%s%d%s%s%s%s\n", tab, l3, tab, b3, tab, h3, tab, h2 }
  /^## / {
    flush3(); flush2()
    h2 = substr($0, 4); l2 = 1; b2 = length($0) + 1
    h3 = ""; l3 = 0; b3 = 0
    next
  }
  /^### / {
    flush3()
    # Same lazy (preamble) init as the body rule, and it must run BEFORE the
    # increment below. A `### ` heading preceding both the first `## ` and the
    # first body line otherwise added its bytes to an unnamed h2, which the body
    # rule then reset to 0 — losing them, and breaking the sum-to-wc-c invariant
    # this census advertises (measured: 71 bytes of file, 49 in the rows).
    if (h2 == "") { h2 = "(preamble)"; l2 = 0; b2 = 0 }
    h3 = substr($0, 5); l3 = 1; b3 = length($0) + 1
    l2++; b2 += length($0) + 1
    next
  }
  {
    if (h2 == "") { h2 = "(preamble)"; l2 = 0; b2 = 0 }
    l2++; b2 += length($0) + 1
    if (h3 != "") { l3++; b3 += length($0) + 1 }
  }
  END { flush3(); flush2() }
' "$POLICY" >"$TMP/census.tsv" || AWK_RC=$?
if [ "$AWK_RC" -ne 0 ]; then
  echo "ERROR section census failed (awk exit $AWK_RC)" >&2
  exit 2
fi
awk -F"$TAB" -v OFS="$TAB" '$1 == 2 { print $2, $3, $4 }' "$TMP/census.tsv" >"$TMP/sections.tsv"
awk -F"$TAB" -v OFS="$TAB" '$1 == 3 { print $2, $3, $4, $5 }' "$TMP/census.tsv" >"$TMP/subsections.tsv"

# --- link graph -----------------------------------------------------------
# Reachability from the policy file over relative markdown links, computed
# transitively: the cohort convention is AGENTS.md -> docs/SKILLS.md -> deeper
# docs, so a direct-links-only check reports every second-hop doc as an orphan.
norm() {
  # norm <dir> <target> -> repo-relative path with . and .. resolved.
  local dir="$1" tgt="$2" combined out part oldifs
  case "$tgt" in
    /*) combined="${tgt#/}" ;;
    *) combined="${dir:+$dir/}$tgt" ;;
  esac
  out=""
  oldifs="$IFS"
  IFS='/'
  for part in $combined; do
    case "$part" in
      ""|.) ;;
      ..) case "$out" in */*) out="${out%/*}" ;; *) out="" ;; esac ;;
      *) out="${out:+$out/}$part" ;;
    esac
  done
  IFS="$oldifs"
  printf '%s' "$out"
}

extract_links() {
  # Relative markdown link targets, absolute URLs dropped and the #fragment KEPT.
  # The fragment used to be stripped here, which made `[l](docs/FOO.md#heading)`
  # a check that docs/FOO.md exists and nothing more — blind to exactly the edit
  # this skill encourages, since splitting an over-budget doc moves headings out
  # of a file while leaving the file in place (#120, #124). Callers split the
  # target on the first `#` and apply the prose guard to each half; see is_prose.
  #
  # A link is `[label](target)` — or `![alt](target)` — sitting OUTSIDE code.
  # Both halves of that sentence are load-bearing, and this used to match a bare
  # `](…)` anywhere in the file (#147):
  #
  # - Without the label, a `](…)` fragment quoted in prose is extracted as a
  #   link. A skill about curating documents is full of prose about links, and
  #   this skill's own SKILL.md reported four dead links from the two lines that
  #   explain how a demotion re-aims one — so it could never satisfy the Phase 6
  #   assertion it itself makes.
  # - Without the masking, a link inside a fence or a code span is extracted. It
  #   never renders as a link, so no reader can click it and it cannot be dead in
  #   any sense they experience. That is the same rule, and the same reasoning,
  #   as this repo's own tests/structural/test_relative_links.py (#143); the two
  #   cannot share code, because that gate reads this repo and this function
  #   reads a consuming one.
  #
  # Deliberately not modelled, matching that gate: indented (four-space) code
  # blocks, which are not reliably distinguishable from a paragraph continuing
  # inside a list — and a list continuation is where most of these links live;
  # reference-style definitions (`[ref]: target`); angle-bracket destinations
  # (`[l](<a b.md>)`), which the prose guard drops anyway; and targets holding a
  # parenthesis (`[l](a_(b).md)`), which are skipped entirely rather than
  # truncated at the first `)` the way the grep this replaced truncated them —
  # both are wrong, and reporting no link beats reporting a wrong one. A target
  # containing whitespace is not matched at all, which is what keeps a
  # CommonMark title (`[l](t "Title")`) from being glued onto the path.
  #
  # DOES nest one level: `[![alt](img.png)](target.md)`, an image inside a link
  # label — the only nesting CommonMark permits, and the standard badge idiom in
  # a README. Both targets are emitted. The first cut of #147 matched the inner
  # image and skipped past the outer link entirely, which the grep it replaced
  # had caught; that made the gate blind to a dead badge target (CR finding 21).
  local rc=0
  LC_ALL=C awk '
    # Blank the CONTENTS of a code span, keeping its backticks and its length.
    # The contents, not the span: dropping a span outright takes the brackets of
    # a label like [ `name` ](path) with it, and loses a link that renders
    # perfectly well, in the most common link shape this cohort writes.
    function mask(s,   out, i, n, from, run, k, m, stop, body) {
      out = ""; i = 1; n = length(s)
      while (i <= n) {
        if (substr(s, i, 1) != "`") { out = out substr(s, i, 1); i++; continue }
        from = i
        while (i <= n && substr(s, i, 1) == "`") i++
        run = i - from
        # The closing run must be the SAME length, per CommonMark: that is what
        # lets a lone backtick be written as a literal inside a longer span.
        stop = 0; k = i
        while (k <= n) {
          if (substr(s, k, 1) != "`") { k++; continue }
          m = k
          while (m <= n && substr(s, m, 1) == "`") m++
          if (m - k == run) { stop = k; break }
          k = m
        }
        if (stop == 0) {
          # Unpaired: literal backticks, and the scan continues past them. The
          # paragraph boundary below is what keeps this from mattering much.
          out = out substr(s, from, run)
          continue
        }
        body = substr(s, from + run, stop - from - run)
        gsub(/[^\n]/, "x", body)
        out = out substr(s, from, run) body substr(s, stop, run)
        i = stop + run
      }
      return out
    }

    function emit(line,   m, i, c, n, depth, start, lbl, t) {
      while (match(line, /!?\[([^][]|!?\[[^]]*\]\([^()]*\))*\]\([ \t]*[^()\t ]+([ \t]+"[^"]*")?[ \t]*\)/)) {
        m = substr(line, RSTART, RLENGTH)
        line = substr(line, RSTART + RLENGTH)
        # Find the closing `]` that belongs to THIS label, by bracket depth.
        # index(m, "](") was right only while a label could not contain one;
        # with an image nested inside, the first `](` belongs to the image, so
        # using it yields that image target twice and drops the outer one.
        start = (substr(m, 1, 1) == "!") ? 2 : 1
        n = length(m); depth = 0
        for (i = start; i <= n; i++) {
          c = substr(m, i, 1)
          if (c == "[") depth++
          else if (c == "]") { depth--; if (depth == 0) break }
        }
        lbl = substr(m, start + 1, i - start - 1)
        if (lbl ~ /\]\(/) emit(lbl)   # the nested image, before its container
        t = substr(m, i + 2)
        sub(/^[ \t]+/, "", t)     # padding: [l](  target )
        sub(/[ \t].*$/, "", t)    # a CommonMark title: [l](target "Title")
        sub(/\)$/, "", t)         # and the closing paren, if nothing else took it
        if (t == "" || t ~ /^https?:/ || t ~ /^mailto:/ || t ~ /^\/\//) continue
        print t
      }
    }

    function hold(l) { if (para == "") para = l; else para = para "\n" l }
    function flush(   i, n, parts) {
      if (para == "") return
      n = split(mask(para), parts, "\n")
      for (i = 1; i <= n; i++) emit(parts[i])
      para = ""
    }

    # Buffered a paragraph at a time, because a code span may wrap onto the next
    # line but never across a blank one. Without that boundary a single stray
    # backtick pairs with the next one hundreds of lines away and masks every
    # link in between — turning the check off in exactly the files most likely
    # to have drifted. A link itself is still matched within one line, as it has
    # been since this function existed.
    {
      line = $0
      sub(/\r$/, "", line)        # CRLF: a lone \r otherwise closes no fence
      stripped = line
      sub(/^ +/, "", stripped)
      indent = length(line) - length(stripped)
      fchar = substr(stripped, 1, 1)
      run = 0
      if (indent < 4 && (fchar == "`" || fchar == "~")) {
        while (substr(stripped, run + 1, 1) == fchar) run++
        if (run < 3) run = 0
      }
      if (run > 0) {
        info = substr(stripped, run + 1)
        if (!fence) {
          # The info string of an OPENING backtick fence may not contain a
          # backtick. That is what separates a fence carrying a language tag
          # from a line holding nothing but a long code span.
          if (fchar == "`" && index(info, "`") > 0) { hold(line); next }
          flush(); fence = 1; ffchar = fchar; frun = run; next
        }
        # A ``` example inside a ~~~ block does not close it, nor does a shorter
        # run, nor one carrying an info string.
        if (fchar == ffchar && run >= frun && info ~ /^[ \t]*$/) fence = 0
        next
      }
      if (fence) next
      if (stripped == "") { flush(); next }
      hold(line)
    }

    END { flush() }
  ' "$1" 2>/dev/null || rc=$?
  # Not fatal — one unreadable file should not sink a whole measurement — but not
  # silent either. The grep this replaced failed silently, and a link extractor
  # that quietly returns nothing is indistinguishable from a clean run.
  #
  # The WARN alone was not enough, because it goes to stderr and the verdict
  # goes to stdout: a file that could not be read contributes no links, so it
  # contributes no DEAD links, and `links.dead` reports the repo clean on a file
  # nothing looked at (CR finding 22). Phase 6 and the telemetry rows consume the
  # JSON, not the transcript. So record the path as well, and let `links.unchecked`
  # carry it — an empty list is the only honest way to read `dead: []`.
  #
  # Not yet reachable end-to-end, and deliberately shipped anyway: the only
  # condition that makes awk fail here is an unreadable file, the traversal only
  # follows links into the docs dir, and every such file is also read by the doc
  # inventory further down — which dies on it with a raw redirect error (#157)
  # before this JSON is ever printed. Verified to the boundary: the WARN and this
  # append both fire, then the run is killed. So #157 currently suppresses the
  # observability fix for its own failure mode, which is a reason to raise it
  # rather than to defer this half.
  if [ "$rc" -ne 0 ]; then
    echo "WARN could not extract links from $1 (awk exit $rc); its links are unchecked" >&2
    printf '%s\n' "$1" >>"$TMP/unchecked"
  fi
}

is_prose() {
  # True for a target — or a fragment — containing <>, *, or a comma-space: prose
  # that happens to sit in bracket-paren form, `[label](references/<name>.md)`
  # documenting a naming convention, or a parenthesised list. Reporting these
  # trains the reader to ignore the list, so a prose PATH drops the whole link
  # (as it always has) and a prose FRAGMENT drops only itself, leaving the path
  # around it resolved as before.
  case "$1" in
    *'<'*|*'>'*|*'*'*|*', '*) return 0 ;;
  esac
  return 1
}

slugs_of() {
  # slugs_of <markdown file> <cache index> -> one GitHub heading slug per line,
  # document order. The index names this call's stderr capture, so the caller
  # quotes the cause for the file it actually asked about; see the foot of the
  # function.
  #
  # GitHub's rules: lowercase, drop everything outside [a-z0-9 _-], each space
  # becomes a hyphen, and a repeat of an earlier slug in the SAME FILE gets -1,
  # -2, ... Per file, not per pre-split document: a split that moves the third
  # `### PHP layers` into a file of its own makes it `php-layers` again, so a
  # suffix computed over the original document validates against slugs that do
  # not exist (#120).
  #
  # Spaces are substituted one for one rather than collapsed, because a dropped
  # character leaves its spaces behind: `Tranche 5h3 — 2026-06-15` slugs to
  # `tranche-5h3--2026-06-15`, double hyphen and all.
  #
  # Headings inside fenced code blocks do not count. A `# comment` in a bash
  # fence otherwise manufactures an anchor that masks a real miss, and this
  # cohort's docs are dense with bash fences.
  #
  # Explicit anchors count too (#624): the id or name of every `<a ...>` tag,
  # quoted either way or unquoted. GitHub renders both as `user-content-<value>`,
  # as it does a heading's id, and resolves #<value> to them [measured, `gh api
  # markdown`, 2026-11-16; document mode keeps the value's case, gfm lowercases
  # it]. Each is emitted as written but lowercased, because anchor_missing
  # compares lowercased fragments. It is not slugged and it doesn't take a -1/-2
  # slot, since the counter is for generated heading slugs. Another element's
  # `id` is prefixed the same way but isn't modelled.
  #
  # What GitHub renders as no anchor mints none (CR 2365): a code span (a
  # backtick run closed by a run of the same length) is masked first, an HTML
  # comment is cut, including one spanning lines, and attributes are read only
  # at attribute boundaries, so an `id=` inside another attribute's value is
  # text. A heading slugs on its rendered text (CR 2367), so its tags are cut
  # before slugging; a code span's content is kept, tags and all.
  #
  # Not modelled, each a dead_anchors entry to judge rather than a silent pass
  # (which is why the miss class is reported separately from `dead`): setext
  # headings (`Title` over `=====`); a code span or a tag spanning lines; and an
  # anchor on a list item's indented continuation line, which is skipped as an
  # indented code block, the same rule headings follow.
  LC_ALL=C awk -v q="'" '
    function mask(s,   out, n, tick, rest, r2, scanned, found, content, after) {
      # A code span becomes SO <n> SC, its content kept in span[n].
      nspan = 0; out = ""
      while (match(s, /`+/)) {
        out = out substr(s, 1, RSTART - 1)
        n = RLENGTH; tick = substr(s, RSTART, n); rest = substr(s, RSTART + n)
        found = 0; scanned = ""; r2 = rest
        while (match(r2, /`+/)) {
          if (RLENGTH == n) {
            found = 1
            content = scanned substr(r2, 1, RSTART - 1)
            after = substr(r2, RSTART + RLENGTH)
            break
          }
          scanned = scanned substr(r2, 1, RSTART + RLENGTH - 1)
          r2 = substr(r2, RSTART + RLENGTH)
        }
        if (found) {
          # CommonMark trims one space from each end when both are there.
          if (content ~ /^ .* $/ && content ~ /[^ ]/)
            content = substr(content, 2, length(content) - 2)
          span[++nspan] = content; out = out SO nspan SC; s = after
        } else { out = out tick; s = rest }
      }
      return out s
    }
    function unmask(s,   k, pre) {
      while (match(s, ph_re)) {
        k = substr(s, RSTART + 1, RLENGTH - 2) + 0
        pre = substr(s, 1, RSTART - 1)
        s = pre span[k] substr(s, RSTART + RLENGTH)
      }
      return s
    }
    function uncomment(s,   out, i, j, block) {
      # A comment opening the line is an HTML block, which only `-->` ends; one
      # inside a paragraph also ends at a blank line (incomment 2).
      out = ""; block = (substr(s, 1, 4) == "<!--")
      while ((i = index(s, "<!--")) > 0) {
        out = out substr(s, 1, i - 1)
        s = substr(s, i + 4)
        j = index(s, "-->")
        if (!j) { incomment = block ? 1 : 2; return out }
        s = substr(s, j + 3)
      }
      return out s
    }
    function anchors(s,   t, name, val, c, e, has) {
      # Only a tag CommonMark reads as raw HTML is one; then its attributes are
      # read one at a time from its start.
      while (match(s, a_re)) {
        t = substr(s, RSTART + 2, RLENGTH - 2)
        s = substr(s, RSTART + RLENGTH)
        while (1) {
          sub(sep_re, "", t)
          if (!match(t, name_re)) break
          name = tolower(substr(t, 1, RLENGTH)); t = substr(t, RLENGTH + 1)
          has = 0; val = ""
          if (match(t, /^[ ]*=[ ]*/)) {
            t = substr(t, RLENGTH + 1)
            c = substr(t, 1, 1)
            if (c == "\"" || c == q) {
              e = index(substr(t, 2), c)
              val = substr(t, 2, e - 1); t = substr(t, e + 2); has = 1
            } else if (match(t, unq_re)) {
              val = substr(t, 1, RLENGTH); t = substr(t, RLENGTH + 1); has = 1
            }
          }
          if (has && (name == "id" || name == "name") && val != "") print tolower(val)
        }
      }
    }
    BEGIN {
      SO = sprintf("%c", 1); SC = sprintf("%c", 2)
      ph_re = SO "[0-9]+" SC
      # CommonMark raw HTML: `<x attr=...>` or `</x>`. `<relative path, if>`
      # is text, because a comma cannot be in an attribute name.
      unq = "[^ \"" q "=<>`]+"
      attr = "[ ]+[A-Za-z_:][A-Za-z0-9_.:-]*([ ]*=[ ]*(" unq "|" q "[^" q "]*" q "|\"[^\"]*\"))?"
      a_re = "<[Aa](" attr ")*[ ]*/?>"
      tag_re = "<[A-Za-z][A-Za-z0-9-]*(" attr ")*[ ]*/?>|</[A-Za-z][A-Za-z0-9-]*[ ]*>"
      sep_re = "^[ ]+"
      name_re = "^[A-Za-z_:][A-Za-z0-9_.:-]*"
      unq_re = "^" unq
    }
    {
      line = $0
      gsub(/\t/, "    ", line)   # a tab is up to four columns of indent
      cont = 0
      if (incomment == 2 && line ~ /^ *$/) incomment = 0
      if (incomment) {
        j = index(line, "-->")
        if (!j) next
        # The rest of the closing line is still raw HTML, never a heading.
        line = substr(line, j + 3); incomment = 0; cont = 1
      }
      if (!cont) {
        indented = line
        sub(/^ +/, "", line)
        # Four or more columns of indent is an indented code block, so neither a
        # heading nor a fence — same reason fenced content is skipped below.
        if (length(indented) - length(line) > 3) next
        if (line ~ /^(```|~~~)/) {
          ch = substr(line, 1, 1)
          run = 3
          while (substr(line, run + 1, 1) == ch) run++
          # The closing fence must repeat the opening character at a run at least
          # as long (CommonMark), so a ``` example inside a ~~~ block does not
          # end the block — and a ```bash example nested inside a ````markdown
          # block does not either (#232). Same rule as the extract_links tracker
          # above (ffchar/frun), which #223 followed instead of this one.
          if (!fence) { fence = 1; fchar = ch; frun = run }
          else if (ch == fchar && run >= frun) { fence = 0 }
          next
        }
        if (fence) next
      }
      line = uncomment(mask(line))
      prose = line
      gsub(ph_re, " ", prose)
      anchors(prose)
      if (cont || line !~ /^#+ /) next
      sub(/^#+ +/, "", line)
      sub(/ +#+ *$/, "", line)   # closed ATX: `## Heading ##`
      sub(/ +$/, "", line)
      gsub(/\]\([^)]*\)/, "]", line)  # a link in a heading slugs on its text
      gsub(tag_re, "", line)
      line = tolower(unmask(line))
      gsub(/[^a-z0-9 _-]/, "", line)
      gsub(/ /, "-", line)
      if (line == "") next
      seen[line]++
      if (seen[line] > 1) print line "-" (seen[line] - 1)
      else print line
    }
  ' "$1" 2>"$TMP/slugread.$2.err"
  # awk's stderr is captured rather than left to escape, matching extract_links'
  # `2>/dev/null` (#184). Left bare, an unreadable file produced awk's own two
  # lines — `awk: can't open file docs/D.md` and ` source line number 21` —
  # standing immediately in front of the clean WARN anchor_missing prints for
  # exactly that condition, which is the noise #147 and #157 were both about.
  #
  # Captured, not discarded, because awk's sentence is the truest description of
  # the cause and anchor_missing quotes it. The exit status is still awk's, so
  # the caller's `||` branch fires as before.
  #
  # Named per index, matching the `slugs.$2` it sits beside, rather than one
  # shared path reused down the scan. Nothing reaches the caller's `||` branch
  # today without awk having run and truncated the file first — but that rests
  # on this function being a single awk with nothing before it, and a stale
  # capture would be quoted as THIS file's cause. #181's CR round 4 fixed the
  # same class the same way (a shared `$SETTINGS.tmp` that any run could clobber
  # → a `$$` suffix); an invariant that costs a suffix is not worth keeping.
}

anchor_missing() {
  # anchor_missing <target .md file> <fragment> -> 0 when the fragment names no
  # heading in the target. Slug sets are computed once per target and cached: a
  # policy file linking twenty anchors into one doc would otherwise re-read it
  # twenty times.
  local f="$1" frag="$2" idx
  idx="$(grep -Fxn -- "$f" "$TMP/slugfiles" 2>/dev/null | head -1 | cut -d: -f1)" || idx=""
  if [ -z "$idx" ]; then
    printf '%s\n' "$f" >>"$TMP/slugfiles"
    idx="$(LC_ALL=C wc -l <"$TMP/slugfiles" | tr -d ' ')"
    slugs_of "$f" "$idx" >"$TMP/slugs.$idx" \
      || echo "WARN could not read headings from $f ($(tr -d '\n' <"$TMP/slugread.$idx.err"));" \
              "its anchors will read as missing" >&2
  fi
  # Compared lowercased. GitHub only ever mints lowercase ids, and an author who
  # typed #Some-Heading meant the heading that exists — reporting that as a miss
  # would be the noise this class exists to avoid.
  frag="$(printf '%s' "$frag" | tr '[:upper:]' '[:lower:]')"
  grep -Fxq -- "$frag" "$TMP/slugs.$idx" && return 1
  # `#user-content-x` names the rendered element itself: GitHub leaves such an
  # href as written and gives every heading and explicit anchor that prefix, so
  # the browser resolves it without GitHub's page script [gh api markdown,
  # 2026-11-16] (CR 2366). Tried after the fragment as written, which a heading
  # titled `User content x` mints.
  case "$frag" in
    user-content-?*) grep -Fxq -- "${frag#user-content-}" "$TMP/slugs.$idx" && return 1 ;;
  esac
  return 0
}

record_anchor() {
  # record_anchor <source> <target> <fragment> — note a fragment that names no
  # heading. Only for an existing .md target: a missing FILE is one defect, not
  # two, and it is already on the dead list.
  local src="$1" tgt="$2" frag="$3"
  case "$tgt" in *.md) ;; *) return 0 ;; esac
  [ -f "$tgt" ] || return 0
  if anchor_missing "$tgt" "$frag"; then
    printf '%s -> %s#%s\n' "$src" "$tgt" "$frag" >>"$TMP/dead_anchors"
  fi
}

scan_anchors_only() {
  # scan_anchors_only <file> — record this file's anchor misses and nothing else.
  #
  # For archival subtrees, which are excluded from the doc inventory and never
  # traversed: a dated plan pointing into a live doc is navigation and goes stale
  # the same way, so it is worth scanning as a SOURCE. Its dead PATHS stay
  # unreported — a stale path inside a dated snapshot is a correct historical
  # record, and reporting those is what buries the live signal (#120).
  local src="$1" srcdir raw rawpath rawfrag tgt
  srcdir="$(dirname "$src")"
  [ "$srcdir" = "." ] && srcdir=""
  extract_links "$src" >"$TMP/links.arch"
  while IFS= read -r raw; do
    [ -n "$raw" ] || continue
    case "$raw" in *'#'*) rawfrag="${raw#*'#'}" ;; *) continue ;; esac
    rawpath="${raw%%'#'*}"
    [ -n "$rawfrag" ] || continue
    if is_prose "$rawpath" || is_prose "$rawfrag"; then continue; fi
    if [ -z "$rawpath" ]; then
      tgt="$src"
    else
      tgt="$(norm "$srcdir" "$rawpath")"
    fi
    [ -n "$tgt" ] || continue
    record_anchor "$src" "$tgt" "$rawfrag"
  done <"$TMP/links.arch"
}

in_scope() {
  # The curated surface: the policy file, plus live reference docs under
  # DOCS_DIR. Only these are traversed and only their links are reported as
  # dead. A root CHANGELOG.md or README.md is reachable but not curated — its
  # links to since-moved source files are a historical record, and reporting
  # them buries the rot that actually needs fixing.
  local p="$1"
  [ "$p" = "$POLICY" ] && return 0
  case "$p" in
    "$DOCS_DIR"/*) ctx_is_archival "$p" && return 1; return 0 ;;
  esac
  return 1
}

: >"$TMP/reachable"
: >"$TMP/refs"
: >"$TMP/dead"
: >"$TMP/dead_anchors"
: >"$TMP/slugfiles"
QUEUE=("$POLICY")
qi=0
while [ "$qi" -lt "${#QUEUE[@]}" ]; do
  cur="${QUEUE[$qi]}"
  qi=$(( qi + 1 ))
  grep -Fxq "$cur" "$TMP/reachable" && continue
  printf '%s\n' "$cur" >>"$TMP/reachable"
  curdir="$(dirname "$cur")"
  [ "$curdir" = "." ] && curdir=""
  extract_links "$cur" >"$TMP/links.raw"
  while IFS= read -r raw; do
    [ -n "$raw" ] || continue
    rawpath="${raw%%'#'*}"
    rawfrag=""
    case "$raw" in *'#'*) rawfrag="${raw#*'#'}" ;; esac
    if is_prose "$rawpath"; then continue; fi
    if is_prose "$rawfrag"; then rawfrag=""; fi
    if [ -z "$rawpath" ]; then
      # A same-file anchor, [jump](#setup). It adds no file to the graph, so it
      # is neither a ref nor traversed — but a heading rename inside one long
      # file breaks it exactly as a cross-file rename does.
      if [ -n "$rawfrag" ]; then record_anchor "$cur" "$cur" "$rawfrag"; fi
      continue
    fi
    tgt="$(norm "$curdir" "$rawpath")"
    [ -n "$tgt" ] || continue
    if [ "$cur" = "$POLICY" ]; then printf '%s\n' "$tgt" >>"$TMP/refs"; fi
    if [ ! -e "$tgt" ]; then
      printf '%s -> %s\n' "$cur" "$tgt" >>"$TMP/dead"
      continue
    fi
    if [ -n "$rawfrag" ]; then record_anchor "$cur" "$tgt" "$rawfrag"; fi
    # Out-of-scope targets (archival docs, root-level history files) are recorded
    # as reachable — so they never count as orphans — but are not traversed.
    if in_scope "$tgt"; then
      case "$tgt" in
        *.md) if [ -f "$tgt" ]; then QUEUE+=("$tgt"); fi ;;
      esac
    else
      printf '%s\n' "$tgt" >>"$TMP/reachable"
    fi
  done <"$TMP/links.raw"
done

# --- reference docs -------------------------------------------------------
: >"$TMP/docs.tsv"
if [ -d "$DOCS_DIR" ]; then
  FIND_RC=0
  find "$DOCS_DIR" -type f -name '*.md' >"$TMP/docfiles" 2>"$TMP/find.err" || FIND_RC=$?
  if [ "$FIND_RC" -ne 0 ]; then
    echo "ERROR find over $DOCS_DIR failed (exit $FIND_RC): $(cat "$TMP/find.err")" >&2
    exit 2
  fi
  [ -s "$TMP/find.err" ] && echo "WARN find over $DOCS_DIR: $(cat "$TMP/find.err")" >&2
  ARCHIVAL_SKIPPED=0
  while IFS= read -r d; do
    [ -n "$d" ] || continue
    # The policy file is measured once, as `policy`, but the find lists it too
    # when it sits under DOCS_DIR — by path, or as the target of a symlinked
    # root AGENTS.md, which a flagless run reaches. Inventoried, it was a
    # reference doc of itself: counted twice, or reported an orphan of itself
    # (#277). `-ef` compares identity, so no spelling or symlink slips past.
    # Ahead of the archival test, so a policy file under an archival subtree is
    # neither tallied as skipped archive nor rescanned for anchors: the walk
    # above started from it.
    [ "$d" -ef "$POLICY" ] && continue
    if ctx_is_archival "$d"; then
      ARCHIVAL_SKIPPED=$(( ARCHIVAL_SKIPPED + 1 ))
      # Out of the inventory, still a source of anchors — see scan_anchors_only.
      scan_anchors_only "$d"
      continue
    fi
    # A file the inventory FOUND but cannot READ — permissions, a symlink that
    # broke, a file deleted between the find and this line. Fatal, and not a
    # skip-and-WARN: this output drives budget decisions and telemetry appends,
    # so it sits in the non-reporting bucket of docs/STYLE.md's gate-discipline
    # rule, and a measurement that cannot see part of the tree must not report a
    # number as if it could (#157).
    #
    # The bare redirects this replaces failed in bash's own words — `<script>:
    # line NNN: docs/D.md: Permission denied` — and exited 1, a code a caller
    # reads as a usage error, naming neither the stage nor the fact that a doc
    # was lost. That text is still the truest description of the cause, so it is
    # captured and quoted rather than discarded, the way find.err and ct.err
    # already are.
    #
    # Two subtleties. `2>` comes BEFORE `<"$d"`, because bash applies
    # redirections left to right and the input redirect is the one that fails:
    # set up later, its diagnosis would land on the terminal rather than in the
    # file this reads back. And the two counts are one `wc -l -c` rather than two
    # calls, so an unreadable file is one failure to diagnose rather than two.
    DOC_RC=0
    DOC_WC=$(LC_ALL=C wc -l -c 2>"$TMP/docread.err" <"$d") || DOC_RC=$?
    if [ "$DOC_RC" -ne 0 ]; then
      echo "ERROR could not read $d during the doc inventory (wc exit $DOC_RC):" \
        "$(tr -d '\n' <"$TMP/docread.err")" >&2
      exit 2
    fi
    read -r dl db <<<"$DOC_WC"
    dt=$(count_tokens "$d")
    dexact="$(last_count_exact)"
    dsource="$(last_token_source)"
    linked=false
    grep -Fxq "$d" "$TMP/reachable" && linked=true
    printf '%s%s%s%s%s%s%s%s%s%s%s%s%s\n' "$dl" "$TAB" "$db" "$TAB" "$dt" "$TAB" \
      "$dexact" "$TAB" "$linked" "$TAB" "$d" "$TAB" "$dsource" >>"$TMP/docs.tsv"
  done <"$TMP/docfiles"
else
  ARCHIVAL_SKIPPED=0
  echo "WARN no $DOCS_DIR directory — reference-doc metrics will be empty" >&2
fi
if [ "$ARCHIVAL_SKIPPED" -gt 0 ]; then
  echo "INFO skipped $ARCHIVAL_SKIPPED archival doc(s) under: $ARCHIVAL" >&2
fi

# --- emit -----------------------------------------------------------------
json_list() {
  # json_list <file> — one value per line -> JSON array of strings.
  local f="$1" line n=0
  printf '['
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    [ "$n" -eq 0 ] || printf ', '
    n=1
    printf '"%s"' "$(jesc "$line")"
  done <"$f"
  printf ']'
}

over_policy=false
[ "$P_TOKENS" -gt "$BUDGET" ] && over_policy=true
# The middle tier. Computed here rather than left to each consumer so that the
# weekly report, the write guard and the review delta cannot disagree about
# which files are approaching their budgets — the same rule the budgets
# themselves follow (#126), one tier up (#273).
near_policy=false
ctx_near_budget "$P_TOKENS" "$BUDGET" "$PROXIMITY_PCT" && near_policy=true
# tokens_exact reports whether the numbers ARE exact, not whether a credential was
# found. If any count_tokens call fell back, the file's total is a blend at best
# and an estimate at worst, and a blend must not be compared against a true exact
# row — so the whole run is reported as an estimate.
exact_flag=false
COUNT_FELL_BACK=0
[ -f "$TMP/count_fell_back" ] && COUNT_FELL_BACK=1
if [ "$EXACT_OK" -eq 1 ] && [ "$COUNT_FELL_BACK" -eq 0 ]; then
  exact_flag=true
elif [ "$EXACT_OK" -eq 1 ]; then
  echo "WARN a credential was accepted but at least one count_tokens call failed;" >&2
  echo "     reporting tokens_exact=false, because a partially-estimated total is" >&2
  echo "     not comparable with an exact one. See the WARN lines above for the cause." >&2
fi

sort -t"$TAB" -k2,2nr "$TMP/sections.tsv" >"$TMP/sections.sorted"
sort -t"$TAB" -k2,2nr "$TMP/subsections.tsv" >"$TMP/subsections.sorted"
sort -t"$TAB" -k3,3nr "$TMP/docs.tsv" >"$TMP/docs.sorted"
awk -F"$TAB" '$5 == "false" { print $6 }' "$TMP/docs.tsv" | sort >"$TMP/orphans"
sort -u "$TMP/refs" >"$TMP/refs.sorted"
# Reached, but only through another doc: the policy file never names it. Not an
# orphan — `orphans` is reachability, and that is what the docs_orphaned gate
# needs — but an agent routes by the policy file's words, not the link graph,
# and a routing probe found such a doc 1 time in 24 where a line of its own was
# found 13 (#274). Disjoint from `orphans` by construction: linked=true only.
# FILENAME rather than NR == FNR, which misreads an empty first file. The
# policy file, reached and never linked by itself, would read as unindexed; it
# needs no term here because the inventory never holds it (#277).
awk -F"$TAB" 'FILENAME == ARGV[1] { ref[$0] = 1; next }
  $5 == "true" && !($6 in ref) { print $6 }' \
  "$TMP/refs.sorted" "$TMP/docs.tsv" | sort >"$TMP/unindexed"
sort -u "$TMP/dead" >"$TMP/dead.sorted"
sort -u "$TMP/dead_anchors" >"$TMP/dead_anchors.sorted"

printf '{\n'
# Observed bytes-per-token, and — on a genuinely exact run — persist it so the
# offline estimators (the write guard, context-delta.sh) stop guessing for this
# repo. Gated on exact_flag rather than on EXACT_OK: deriving a calibration from
# an estimate re-derives the divisor it was computed with, so a credential that
# authenticated and then failed every count produced exactly 2.70 — a
# self-confirming fake measurement, comfortably inside the plausibility band,
# which would then be trusted by every later offline estimate in the repo.
RATIO_X100=$(( P_BYTES * 100 / P_TOKENS ))

# The ratio this run REPORTS (policy.bytes_per_token) and the ratio it PERSISTS
# are deliberately different numbers, because they answer different questions.
#
# RATIO_X100 above describes the policy file, and stays policy-only: the section
# and subsection token figures below divide by it so the parts sum to the whole,
# which is the contradiction their own comment records fixing. Reporting a
# surface-wide figure as `policy.bytes_per_token` would also just be false.
#
# What gets persisted is read back by the write guard and context-delta.sh and
# applied to EVERY file on the surface, so fitting it to one file — the most
# prose-heavy one — biased every doc priced by it. Markdown does not tokenize at
# one rate: on this repo the per-file ratio spans 2.04 to 3.03, and the doc class
# nearest its budget (dense in tables, inline code and links) is the one the
# policy-fitted figure over-reports hardest. That produced a `385 tokens over`
# warning on a file 848 tokens UNDER budget, and a maintainer opened an issue and
# deferred work on it (#172). A guard that cries wolf on the class nearest budget
# is the failure mode SKILL.md already names: a warning routinely ignored stops
# being a signal.
#
# Only rows this run counted EXACTLY are aggregated. Folding an estimated doc
# into the calibration would re-derive the divisor it was computed with — the
# same self-confirming measurement the exact_flag gate below exists to refuse.
#
# Orphaned docs are included even though tokens_live excludes them: the guard
# prices any file under the docs dir, linked or not, so the calibration should
# describe what is actually priced rather than what is reachable.
SURFACE_BYTES="$P_BYTES"
SURFACE_TOKENS="$P_TOKENS"
while IFS="$TAB" read -r dl db dt dexact dlinked dpath dsource; do
  [ -n "${dl:-}" ] || continue
  [ "$dexact" = "true" ] || continue
  SURFACE_BYTES=$(( SURFACE_BYTES + db ))
  SURFACE_TOKENS=$(( SURFACE_TOKENS + dt ))
done <"$TMP/docs.tsv"
if [ "$SURFACE_TOKENS" -gt 0 ]; then
  SURFACE_RATIO_X100=$(( SURFACE_BYTES * 100 / SURFACE_TOKENS ))
else
  SURFACE_RATIO_X100="$RATIO_X100"
fi

# Persist only a plausible ratio. Real markdown measures 2.0-4.0 bytes/token; a
# value outside 1.5-6.0 means the surface is degenerate or unrepresentative (a
# generated table, a wall of single-character lines), and freezing it would skew
# every later offline estimate. The reader has a matching floor, but writing
# nonsense and relying on the reader to reject it is worse than not writing it.
if [ "$SURFACE_RATIO_X100" -lt "$CTX_RATIO_MIN_X100" ] || [ "$SURFACE_RATIO_X100" -gt "$CTX_RATIO_MAX_X100" ]; then
  if [ "$exact_flag" = true ]; then
    echo "WARN observed ratio $(( SURFACE_RATIO_X100 / 100 )).$(printf '%02d' $(( SURFACE_RATIO_X100 % 100 ))) bytes/token is outside the plausible 1.50-6.00 band; not persisting it" >&2
  fi
  RATIO_PERSISTABLE=0
else
  RATIO_PERSISTABLE=1
fi

SURFACE_RATIO_FMT="$(( SURFACE_RATIO_X100 / 100 )).$(printf '%02d' $(( SURFACE_RATIO_X100 % 100 )))"
POLICY_RATIO_FMT="$(( RATIO_X100 / 100 )).$(printf '%02d' $(( RATIO_X100 % 100 )))"
RATIO_FILE="$ROOT/.skills/context-token-ratio"

# The flag that ASKED for a write, if one did, and each file it asked for that a
# write then failed to reach (#294 CR 54). A failed printf or mv used to be a
# WARN and exit 0, so the refresh loop's `|| break` carried on past a skill
# whose anchor is not on disk. A flagless whole-surface run writes too, but
# nothing asked it to, so its failure stays the WARN it was.
PERSIST_FLAG=""
if [ "$ANCHOR" -eq 1 ]; then PERSIST_FLAG="--anchor"; fi
if [ "$CALIBRATE" -eq 1 ]; then PERSIST_FLAG="--calibrate"; fi
PERSIST_UNWRITTEN=""
persist_write_failed() {
  if [ -n "$PERSIST_FLAG" ]; then
    PERSIST_UNWRITTEN="${PERSIST_UNWRITTEN:+$PERSIST_UNWRITTEN and }$1"
  fi
}

# The figure every offline estimate in the repo currently prices from, quoted
# beside whatever this run does about it: a write names what it replaced, and a
# scoped refusal names what it left standing (#263).
PREV_RATIO="(none)"
[ -f "$RATIO_FILE" ] && PREV_RATIO="$(tr -d '[:space:]' <"$RATIO_FILE" 2>/dev/null || echo unreadable)"
if [ "$exact_flag" = true ] && [ "$SURFACE_TOKENS" -gt 0 ] && [ "$PERSIST_RATIO" -eq 1 ] && [ "$RATIO_PERSISTABLE" -eq 1 ]; then
  mkdir -p "$ROOT/.skills" 2>/dev/null || true
  if printf '%s\n' "$SURFACE_RATIO_FMT" >"$RATIO_FILE" 2>/dev/null; then
    # Said out loud because this is the write that re-prices every offline
    # estimate in the repo, and a commit that sweeps it up should be able to say
    # so — Phase 7's `git add -A` shipped a 2.68 -> 2.63 re-pricing inside a
    # commit about one file before anything printed this line.
    echo "INFO wrote .skills/context-token-ratio: $SURFACE_RATIO_FMT (was $PREV_RATIO); every offline estimate in this repo now prices from it" >&2
  else
    echo "WARN could not write .skills/context-token-ratio" >&2
    persist_write_failed ".skills/context-token-ratio"
  fi
elif [ "$exact_flag" = true ] && [ "$NO_WRITE" -eq 1 ] && [ "$RATIO_PERSISTABLE" -eq 1 ]; then
  echo "INFO --no-write: not persisting the observed surface ratio ($SURFACE_RATIO_FMT, policy-only was $POLICY_RATIO_FMT)" >&2
elif [ "$exact_flag" = true ] && [ "$PERSIST_RATIO" -eq 0 ] && [ "$RATIO_PERSISTABLE" -eq 1 ]; then
  # A write this run declined — scoped without --calibrate, or --anchor on any
  # scope — since --no-write is the branch above.
  #
  # What the repo prices from is the point of the line, and it is least obvious
  # exactly when there is no usable figure to quote — so say that, not "(none)".
  DEFAULT_RATIO_FMT="$(( CTX_BPT_DEFAULT_X100 / 100 )).$(printf '%02d' $(( CTX_BPT_DEFAULT_X100 % 100 )))"
  case "$PREV_RATIO" in
    '(none)') standing="no .skills/context-token-ratio exists, so offline estimates keep pricing at the $DEFAULT_RATIO_FMT library default" ;;
    ''|unreadable) standing=".skills/context-token-ratio is empty or unreadable, so offline estimates keep pricing at the $DEFAULT_RATIO_FMT library default" ;;
    *) standing=".skills/context-token-ratio stays $PREV_RATIO, the repo-wide figure" ;;
  esac
  if [ "$ANCHOR" -eq 1 ]; then
    echo "INFO --anchor: measured $SURFACE_RATIO_FMT bytes/token over the files this run counted; $standing" >&2
  else
    echo "INFO scoped run (--file/--docs-dir): measured $SURFACE_RATIO_FMT bytes/token over this corner; $standing" >&2
  fi
fi

# --- per-file calibration (#145) ------------------------------------------
# The ratio above is derived from ONE file — the policy file — and then divides
# every other file in the repo. Across this repo's own 56-file surface the
# per-file ratio spans 2.04 to 3.03 against a 2.65 global, so the estimate is
# wrong by -23% to +14% depending on which file it is pointed at. This run
# already knows every number needed to fix that for the files it just counted,
# so it writes them down: two integers per file, which the estimators divide
# once in full precision rather than twice through a rounded ratio.
#
# Gated on exact_flag as the ratio is, and for the same reason: a calibration
# derived from an estimate re-records the divisor it was computed with, which is
# a self-confirming measurement that then outranks the global for every later
# run. The scope gate is its own, PERSIST_ANCHORS, which --anchor opens without
# opening the ratio's (#294).
emit_count_row() {
  # <bytes> <tokens> <path> -> one persistable row, or a refusal on stderr.
  local b="$1" t="$2" p="$3" r
  printf '%s\n' "$p" >>"$TMP/counts.measured"
  { [ "$b" -gt 0 ] && [ "$t" -gt 0 ]; } || return 0
  r=$(( b * 100 / t ))
  # The same band the global ratio is held to, from the same constant. A file
  # outside it is degenerate or unrepresentative, and freezing its ratio would
  # skew every later estimate OF THAT FILE — worse than the global, not better,
  # which would make the calibration a liability rather than a correction.
  if [ "$r" -lt "$CTX_RATIO_MIN_X100" ] || [ "$r" -gt "$CTX_RATIO_MAX_X100" ]; then
    echo "WARN $p measures $(( r / 100 )).$(printf '%02d' $(( r % 100 ))) bytes/token, outside the plausible band; not persisting its calibration" >&2
    return 0
  fi
  printf '%s %s %s\n' "$b" "$t" "$p" >>"$TMP/counts.new"
}

COUNTS_FILE="$ROOT/.skills/$CTX_COUNTS_BASENAME"
# How many files this run counted exactly — the rows it would anchor.
COUNTED=$(( 1 + $(awk 'NF { n++ } END { print n + 0 }' "$TMP/docs.tsv") ))
if [ "$exact_flag" = true ] && [ "$PERSIST_ANCHORS" -eq 1 ]; then
  : >"$TMP/counts.new"
  : >"$TMP/counts.measured"
  emit_count_row "$P_BYTES" "$P_TOKENS" "$POLICY"
  while IFS="$TAB" read -r dl db dt dexact dlinked dpath dsource; do
    [ -n "${dl:-}" ] || continue
    emit_count_row "$db" "$dt" "$dpath"
  done <"$TMP/docs.tsv"

  if [ -s "$TMP/counts.new" ] || [ -f "$COUNTS_FILE" ]; then
    # MERGED, not rewritten. `--file`/`--docs-dir` measure one corner of a repo
    # — the self-budget gate measures eighteen corners, one skill at a time — so
    # a run that rewrote the whole artifact from its own scope would delete the
    # calibration for every file it never looked at, and the narrowest caller
    # would win.
    #
    # Dropped by MEASURED path rather than by persisted row: a file that has
    # since become degenerate is refused above, and its stale row has to go with
    # it. Kept, it would outlive the measurement that justified it.
    {
      printf '# <bytes> <tokens> <path> — per-file token calibration (gregoryfoster/skills#145)\n'
      printf '# Written by measure-context.sh --exact; regenerate rather than hand-edit.\n'
      printf '# The offline estimators prefer a file'"'"'s own last exact measurement to the\n'
      printf '# repo-wide figure in .skills/context-token-ratio, falling back to it for a\n'
      printf '# file never counted exactly or since drifted far from the size recorded here.\n'
      {
        cat "$TMP/counts.new"
        if [ -f "$COUNTS_FILE" ]; then
          # The path is the rest of the line, not the third field: a markdown
          # file may legitimately have a space in its name, and splitting on the
          # third field alone would silently truncate it to its first word and
          # then keep a duplicate row for the real path on every later merge.
          awk 'NR == FNR { drop[$0] = 1; next }
               /^[[:space:]]*#/ || NF < 3 { next }
               { p = $3; for (i = 4; i <= NF; i++) p = p " " $i
                 if (!(p in drop)) print $1, $2, p }' \
            "$TMP/counts.measured" "$COUNTS_FILE"
        fi
      } | LC_ALL=C sort -k3
    } >"$TMP/counts.out"
    mkdir -p "$ROOT/.skills" 2>/dev/null || true
    if mv -f "$TMP/counts.out" "$COUNTS_FILE" 2>/dev/null; then
      # An anchor row changes how its file is priced offline from here on, so
      # the count of files this run anchored is worth one line (#263).
      echo "INFO wrote .skills/$CTX_COUNTS_BASENAME: $(wc -l <"$TMP/counts.new" | tr -d ' ') of $COUNTED counted file(s) anchored; rows outside this run's scope kept" >&2
    else
      echo "WARN could not write $COUNTS_FILE" >&2
      persist_write_failed ".skills/$CTX_COUNTS_BASENAME"
    fi
  fi
elif [ "$exact_flag" = true ] && [ "$NO_WRITE" -eq 1 ]; then
  echo "INFO --no-write: not persisting the per-file calibration" >&2
elif [ "$exact_flag" = true ] && [ "$SCOPED" -eq 1 ]; then
  echo "INFO scoped run: not anchoring the $COUNTED counted file(s) in .skills/$CTX_COUNTS_BASENAME; an anchor prices a file's offline estimate from its own count. Pass --calibrate to persist the ratio and the anchors from this corner (gregoryfoster/skills#263), or --anchor for the anchors alone (gregoryfoster/skills#294)" >&2
fi

# A write that was ASKED for and did not happen (#294 CR 22). --anchor and
# --calibrate persist nothing when any count fell back, correctly — but this
# used to exit 0 and say nothing, so the documented refresh loop's `|| break`
# never fired on the likeliest failure, a rate limit part-way through, and
# moved on with this skill unanchored. A write that was attempted and failed
# is the same miss by a second road, recorded above (#294 CR 54). Said here;
# the exit waits for the measurement and the gate below, so a red run still
# prints both.
PERSIST_REFUSED=""
persist_why=""
persist_next=""
if [ -n "$PERSIST_FLAG" ] && [ "$exact_flag" != true ]; then
  PERSIST_REFUSED="$PERSIST_FLAG"
  persist_why="persisted nothing: not every count reached count_tokens (see the WARN lines above), and an estimate cannot anchor the estimator"
  persist_next="re-run once count_tokens answers"
elif [ -n "$PERSIST_UNWRITTEN" ]; then
  # "Not all of", since one write can land and the other fail: --calibrate
  # writes the ratio into its existing file and moves the counts into .skills/,
  # so a read-only directory holding a writable ratio file takes the first and
  # refuses the second, under an INFO saying the ratio was written (CR 69).
  PERSIST_REFUSED="$PERSIST_FLAG"
  persist_why="could not write $PERSIST_UNWRITTEN (see the WARN lines above), so not all of what it was asked to persist is on disk"
  persist_next="re-run once the path is writable"
fi
if [ -n "$PERSIST_REFUSED" ]; then
  # The code named is the code returned (#294 CR 53): a red --gate below exits
  # 4, and this line said "Exit 2" above it. Both inputs are settled by now.
  persist_exit="Exit 2"
  if [ "$GATE" -eq 1 ] && [ "$over_policy" = true ]; then
    persist_exit="Exit 4, not 2: --gate's verdict below outranks this refusal"
  fi
  echo "ERROR $PERSIST_REFUSED $persist_why. $persist_exit; $persist_next" >&2
fi

printf '  "policy": {"path": "%s", "lines": %s, "bytes": %s, "tokens": %s, "tokens_exact": %s, "tokens_source": "%s", "bytes_per_token": %d.%02d, "budget": %s, "over_budget": %s, "near_budget": %s},\n' \
  "$(jesc "$POLICY")" "$P_LINES" "$P_BYTES" "$P_TOKENS" "$exact_flag" \
  "$(jesc "$P_SOURCE")" \
  $(( RATIO_X100 / 100 )) $(( RATIO_X100 % 100 )) "$BUDGET" "$over_policy" \
  "$near_policy"

printf '  "skill": {"name": "curating-context", "version": "%s", "commit": "%s"},\n' \
  "$(jesc "$SKILL_VERSION")" "$(jesc "$SKILL_COMMIT")"

printf '  "sections": [\n'
first=1
while IFS="$TAB" read -r sl sb st; do
  [ -n "${sl:-}" ] || continue
  [ "$first" -eq 1 ] || printf ',\n'
  first=0
  # Section tokens are derived from THIS run's observed ratio, so they sum to the
  # policy total above. Using bytes/4 here made the parts contradict the whole by
  # ~60% on an exact run; using the persisted ratio would use the previous run's.
  printf '    {"title": "%s", "lines": %s, "bytes": %s, "tokens": %s, "share": %s}' \
    "$(jesc "$st")" "$sl" "$sb" "$(( sb * 100 / RATIO_X100 ))" "$(( sb * 100 / P_BYTES ))"
done <"$TMP/sections.sorted"
[ "$first" -eq 1 ] || printf '\n'
printf '  ],\n'

printf '  "subsections": [\n'
first=1
while IFS="$TAB" read -r sl sb st sp; do
  [ -n "${sl:-}" ] || continue
  [ "$first" -eq 1 ] || printf ',\n'
  first=0
  # `share` is of the whole file, same denominator as sections, so a subsection
  # and its parent are directly comparable — which is the comparison a demotion
  # decision actually needs.
  printf '    {"title": "%s", "parent": "%s", "lines": %s, "bytes": %s, "tokens": %s, "share": %s}' \
    "$(jesc "$st")" "$(jesc "$sp")" "$sl" "$sb" "$(( sb * 100 / RATIO_X100 ))" "$(( sb * 100 / P_BYTES ))"
done <"$TMP/subsections.sorted"
[ "$first" -eq 1 ] || printf '\n'
printf '  ],\n'

printf '  "docs": [\n'
first=1
docs_tokens=0
while IFS="$TAB" read -r dl db dt dexact dlinked dpath dsource; do
  [ -n "${dl:-}" ] || continue
  docs_tokens=$(( docs_tokens + dt ))
  dover=false
  [ "$dt" -gt "$DOC_BUDGET" ] && dover=true
  # A doc row carries its own budget and its own middle tier, so a consumer
  # reporting on one doc has everything it must quote. The weekly cadence read
  # `policy` and nothing else while these rows already knew they were over — a
  # hole rather than a delay, since the write guard sees only the writes its
  # PostToolUse matcher intercepts and a `sed -i` escapes it entirely (#273).
  dnear=false
  ctx_near_budget "$dt" "$DOC_BUDGET" "$PROXIMITY_PCT" && dnear=true
  [ "$first" -eq 1 ] || printf ',\n'
  first=0
  printf '    {"path": "%s", "lines": %s, "bytes": %s, "tokens": %s, "tokens_exact": %s, "tokens_source": "%s", "linked": %s, "budget": %s, "over_budget": %s, "near_budget": %s}' \
    "$(jesc "$dpath")" "$dl" "$db" "$dt" "$dexact" "$(jesc "$dsource")" \
    "$dlinked" "$DOC_BUDGET" "$dover" "$dnear"
done <"$TMP/docs.sorted"
[ "$first" -eq 1 ] || printf '\n'
printf '  ],\n'

printf '  "links": {"refs": '
json_list "$TMP/refs.sorted"
printf ', "dead": '
json_list "$TMP/dead.sorted"
printf ', "dead_anchors": '
json_list "$TMP/dead_anchors.sorted"
printf ', "orphans": '
json_list "$TMP/orphans"
printf ', "unindexed": '
json_list "$TMP/unindexed"
# Files whose link extraction failed. Non-empty means `dead` above is a verdict
# on a SUBSET of the tree — read the two together or not at all (CR finding 22).
printf ', "unchecked": '
json_list "$TMP/unchecked"
printf '},\n'

# tokens_live = policy + every live (non-archival) doc reachable from it. This
# is the ceiling on what one session can pull in from the repo's own guidance.
live_tokens="$P_TOKENS"
while IFS="$TAB" read -r dl db dt dexact dlinked dpath dsource; do
  [ -n "${dl:-}" ] || continue
  [ "$dlinked" = "true" ] && live_tokens=$(( live_tokens + dt ))
done <"$TMP/docs.tsv"

printf '  "totals": {"tokens_policy": %s, "tokens_docs": %s, "tokens_live": %s, "files_docs": %s, "archival_skipped": %s}\n' \
  "$P_TOKENS" "$docs_tokens" "$live_tokens" "$(LC_ALL=C wc -l <"$TMP/docs.tsv" | tr -d ' ')" "$ARCHIVAL_SKIPPED"
printf '}\n'

# --- gate (#88) ------------------------------------------------------------
# LAST, after the complete JSON: the gate is the same measurement with a
# verdict, so a red run still hands the committer the section census it needs
# to act. One rule only — the POLICY file's budget — because a fitness function
# encodes one named rule; the per-doc budgets stay advisory here (this repo
# gates them in test_policy_surface_budget.py, and a cohort repo adopting the
# gate should not inherit a second rule it never asked for). The verdict names
# its reading (#145): an estimate within ~2% of the ceiling deserves an --exact
# run before anyone edits the file down to fit.
if [ "$GATE" -eq 1 ] && [ "$over_policy" = true ]; then
  echo "GATE $POLICY is over budget: $P_TOKENS tokens ($P_SOURCE reading) against $BUDGET." >&2
  echo "     The fix is a demotion, not a rewrite — move a section to a reference doc" >&2
  echo "     and leave one pointer (curating-context Phase 3 class B)." >&2
  exit 4
fi
if [ -n "$PERSIST_REFUSED" ]; then
  exit 2
fi
