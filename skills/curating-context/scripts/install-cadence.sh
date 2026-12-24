#!/usr/bin/env bash
# install-cadence.sh — wire the weekly context measurement into a repo as a
# scheduled GitHub Actions workflow.
#
# The thing on the clock is a MEASUREMENT, not a curation. It records one
# `baseline` telemetry row so regrowth, budget adherence and seam accrual
# accumulate as a per-repo series; curation needs judgement and stays
# agent-triggered, prompted by what these rows show. Rationale, and the template
# this renders with its annotations: references/cadence.md (#118).
#
# Idempotent: a re-run rewrites the workflow in place and reports whether
# anything changed. It never commits — but it does set TWO repo-local git
# config values, `merge.ours.driver` and `merge.context-counts.driver`,
# because config is the only place a merge driver can live: neither is a git
# built-in, config is not versioned, and an attribute naming an undefined
# driver is inert (#192, #237).
set -euo pipefail

usage() {
  cat <<'USAGE'
install-cadence.sh — install the weekly context-measurement workflow

Usage:
  install-cadence.sh [options]

Options:
  --cron EXPR      Five-field cron for the schedule. Default: a re-run keeps
                   the installed schedule, as it keeps the checkout pin, and
                   says so when that differs from the derived slot
                   (gregoryfoster/skills#664). A first install takes a weekly
                   slot derived from the repo name, so the cohort spreads
                   across the window
                   instead of firing at once. `--cron derived` moves an
                   installed workflow back to that slot.
  --file PATH      Workflow path. Default: .github/workflows/context-cadence.yml
  --ledger PATH    Ledger the cadence records into, relative to the repo root.
                   Default: .skills/context-metrics.jsonl. Threaded through
                   every place that must agree — the union-merge attribute, the
                   workflow's `git add` and error message, the recorder, the
                   seam sweep and the delta check — because a cadence that
                   measures correctly and stages the wrong path records nothing.
  --check          Report what is installed; change nothing. Eight guarantees
                   are reported independently — the workflow, the driver setup
                   inside it, the drift report's coverage, the delta check, the
                   ledger's union merge, the calibration files' merge
                   attributes, the `ours` driver the ratio attribute needs to
                   exist at all, and the newest-wins driver behind the counts
                   attribute — because each is its own way to lose a row or a
                   warning, and one combined "ok" would have read green through
                   all of gregoryfoster/skills#173, gregoryfoster/skills#192,
                   gregoryfoster/skills#237, gregoryfoster/skills#273 and
                   gregoryfoster/skills#325.
                   A ninth line, the checkout pin, says what a re-render
                   would write over the installed actions/checkout line
                   (gregoryfoster/skills#373); it is not a guarantee and
                   never sets the exit.
                   A tenth, re-render, compares the whole installed workflow
                   with what a re-render keeping its schedule and ledger
                   would write (gregoryfoster/skills#647): `none`, or
                   `behind` and how many lines.
                   It never sets the exit either: a newer template is not a
                   broken install.
                   Exit 0 all present, 3 any missing, or a merge mode it
                   reports UNUSABLE or STALE.
  --uninstall      Remove the workflow file AND every merge attribute it
                   installed, leaving .gitattributes as it found it (the file
                   itself goes only if nothing else was in it). The recorded
                   rows stay — they are the series — and so do both merge
                   drivers: a defined driver with no attribute pointing at it
                   never runs, and other merge rules may depend on them.
  --print          Write the rendered workflow to stdout and exit; touch
                   nothing. Renders what a plain re-run would write, so it
                   keeps the installed schedule too. Still needs to be inside
                   a git repo: a schedule it doesn't keep is derived from the
                   repo identity.
  --merge-mode M   Render for M, `pr` or `direct`, instead of the mode the
                   primary checkout's .skills/merge_mode reads
                   (gregoryfoster/skills#674). For the branch that changes
                   the knob, so it carries its own re-render: install,
                   --print and --check alike. The knob
                   is still read, and named on stderr (in --check, on the
                   merge mode line) when it disagrees.
  -h, --help       Show this help and exit 0.

Merge mode (gregoryfoster/skills#560):
  The primary checkout's .skills/merge_mode (gregoryfoster/skills#342) picks
  what renders. Absent or `direct`: the workflow below, exactly as before.
  `pr`: the same workflow plus `pull-requests: write`, a step that reads the
  committed knob at run time, one that merges the open PR's rows in before
  the measurement, and a push to context/weekly-measurement that opens or
  updates one PR instead of pushing to the default branch; then a second
  job, holding only `actions: write`, approves the pull_request runs GitHub
  holds on that push, so a required check runs with no human step
  (gregoryfoster/skills#803). Present but
  unusable refuses (exit 5) before anything is written. --check reports a
  knob the installed workflow does not match. --merge-mode overrides the
  knob for the render and for that comparison, and is never refused for an
  unusable knob: the flag names the mode, so nothing is read from it.
  Design: references/cadence.md.

What it does:
  Ensures .gitattributes carries `<ledger> merge=union`.
  The ledger is append-only, so a scheduled append racing a human commit lands
  on the same last line and cannot auto-merge; without the union driver the
  push is rejected, the retry's rebase conflicts, and the week's row is lost.
  It must be committed BEFORE the first concurrent run — git resolves using the
  attributes in the tree being replayed onto.

  Sets two merge drivers in this clone's git config. The ratio file carries
  `merge=ours` (`merge.ours.driver true` — regenerate on collision, never
  reconcile), and the counts file carries `merge=context-counts`
  (`merge.context-counts.driver` running merge-token-counts.sh — per row,
  newest wins: on a collision each path keeps the row whose bytes match the
  file in the tree, so the cadence's fresh measurement survives whichever
  side of the merge it lands on, gregoryfoster/skills#237). Neither driver
  is a git built-in, so the attributes alone are inert. Config is not
  versioned, so this is per clone and does not travel with the commit — run
  this (or the two config one-liners) once in every checkout, and use
  --check to confirm.

  Renders .github/workflows/context-cadence.yml, which weekly:
    1. checks out with submodules (the skill is reached through a symlink into
       skills-vendor/, which dangles without them),
    2. preflights the credential FIRST,
    3. sweeps seams, measures once with --exact, records a `baseline` row,
    4. commits that one JSONL line to the default branch (with merge_mode
       `pr`, to one standing PR instead),
    5. emits ::warning:: when the POLICY FILE OR ANY LIVE REFERENCE DOC is over
       budget, when seams accrued, or when a rot-prone count went unjudged, and
       ::notice:: for each file approaching its budget
       (gregoryfoster/skills#273).

  It never runs on pull_request and never blocks a merge. Turning the budget
  into a merge gate is a different job (gregoryfoster/skills#88), with its
  own sequencing rule.

REQUIRED, or the job records nothing at all:
  ANTHROPIC_API_KEY must exist as a repository secret. Without it --exact
  degrades to an offline estimate and record-telemetry.sh REFUSES the append
  (exit 4) against a ledger of exact rows. The failure is silence, not a bad
  number, which is why the workflow preflights the credential in its first step.

    gh secret set ANTHROPIC_API_KEY --repo <owner>/<repo>

It does not commit. Review the diff and commit with your normal gate.

Exit codes:
  0  installed, uninstalled, unchanged, or printed
  1  usage error, or not in a git repo
  2  could not rewrite .gitattributes — nothing was changed
  3  --check only: a workflow, merge attribute or merge driver is missing,
     or .skills/merge_mode is unusable, or says pr under a direct render
  4  could not set a merge driver — its calibration attribute is inert
  5  install or --print only: .skills/merge_mode is present but unusable —
     nothing was changed (--check reports it as 3; --uninstall ignores it)
USAGE
}

CRON=""
CRON_ARG=""   # --cron as given, `derived` included; --check passes it on
WF_PATH=".github/workflows/context-cadence.yml"
LEDGER=".skills/context-metrics.jsonl"
LEDGER_SET=0
MODE="install"
MERGE_MODE_ARG=""   # --merge-mode, when given: pr | direct (gregoryfoster/skills#674)

while [ $# -gt 0 ]; do
  case "$1" in
    --cron) CRON_ARG="${2:?--cron needs a cron expression}"; shift 2 ;;
    --file) WF_PATH="${2:?--file needs a path}"; shift 2 ;;
    --ledger) LEDGER="${2:?--ledger needs a path}"; LEDGER_SET=1; shift 2 ;;
    --check) MODE="check"; shift ;;
    --uninstall) MODE="uninstall"; shift ;;
    --print) MODE="print"; shift ;;
    --merge-mode)
      # Checked here, not left to the render: a typo must not fall through
      # to the knob's mode, which is the render the flag exists to replace.
      [ $# -ge 2 ] || { echo "ERROR --merge-mode needs a mode, pr or direct" >&2; usage >&2; exit 1; }
      case "$2" in
        pr | direct) MERGE_MODE_ARG="$2" ;;
        *) echo "ERROR --merge-mode takes pr or direct, not '$2'" >&2; usage >&2; exit 1 ;;
      esac
      shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1" >&2; usage >&2; exit 1 ;;
  esac
done

# --uninstall renders nothing, so a mode for it is a mistake, not a no-op
# (CR 2570).
if [ -n "$MERGE_MODE_ARG" ] && [ "$MODE" = uninstall ]; then
  echo "ERROR --merge-mode names what renders, and --uninstall renders nothing" >&2
  usage >&2
  exit 1
fi

# `derived` is the one word --cron takes: it asks for the derived slot over an
# installed schedule a plain re-run would keep (#664).
[ "$CRON_ARG" = derived ] || CRON="$CRON_ARG"

# Five whitespace-separated fields. Deliberately shallow — the point is to catch
# a prose string or a six-field spec, not to reimplement cron. Used on --cron
# and on the installed schedule a re-run keeps (#664).
cron_fields() {
  # `set -f` is load-bearing, not decoration. Word splitting is what counts the
  # fields, but the same unquoted expansion also globs — and a cron expression
  # is mostly `*`. Run from any directory with visible files, `0 15 * * 1`
  # expanded to one field per file and every valid schedule was refused with a
  # nonsense count. Found by the shellcheck gate's SC2086 (#90).
  set -f
  # Deliberate word split; globbing is off for exactly these two lines.
  # shellcheck disable=SC2086
  set -- $1
  set +f
  echo "$#"
}
if [ -n "$CRON" ]; then
  n="$(cron_fields "$CRON")"
  [ "$n" -eq 5 ] || {
    echo "ERROR --cron needs five fields (got $n): '$CRON'" >&2
    echo "      e.g. --cron '0 15 * * 1' (or --cron derived)" >&2
    exit 1; }
fi

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "ERROR not inside a git repository" >&2; exit 1; }
WF="$ROOT/$WF_PATH"

# What the INSTALLED workflow measures, which is not necessarily what this
# invocation was told. Deriving the ledger from the flag alone meant every mode
# silently assumed the caller repeated --ledger: --check on a repo installed with
# a custom ledger reported the attribute MISSING and said to re-run, and doing so
# appended a SECOND attribute for the default path and rewrote the workflow back
# to the default. Following the tool's own advice broke a correct install.
INSTALLED_LEDGER=""
if [ -f "$WF" ]; then
  INSTALLED_LEDGER="$(sed -n 's/^ *git add -- "\(.*\)"$/\1/p' "$WF" | head -1)"
fi
# An explicit --ledger always wins — that is how you deliberately change it.
# Otherwise describe the repo rather than the invocation.
if [ "$LEDGER_SET" -eq 0 ] && [ -n "$INSTALLED_LEDGER" ]; then
  LEDGER="$INSTALLED_LEDGER"
fi

# Stagger the cohort. Every repo on one cron produces simultaneous
# count_tokens bursts and one commit per repo in the same minute; worse, they all
# land in GitHub's most contended slot (the top of the hour), where scheduled
# runs are delayed most. Derive an offset from the repo name so the spread needs
# no per-repo decision and is stable across re-runs of this installer.
# Computed even when a schedule is given or kept, so a kept one that differs
# can be named beside it, and --check can name what replaces an unreadable
# one (#664, CR 2368).
DERIVED_CRON=""
{
  # The ORIGIN basename, not the checkout directory. #102 fixed this same latent
  # bug in record-telemetry.sh, where a worktree path recorded
  # `feat-161-curating-context` as the repo; here it would only make two repos
  # draw the same slot, but the precedence should not differ between scripts.
  ORIGIN="$(git remote get-url origin 2>/dev/null)" || ORIGIN=""
  if [ -n "$ORIGIN" ]; then
    NAME="${ORIGIN%/}"; NAME="${NAME##*[/:]}"; NAME="${NAME%.git}"
  else
    NAME="$(basename "$ROOT")"
  fi
  # cksum is POSIX and stable across platforms, unlike $RANDOM or md5/md5sum.
  H="$(printf '%s' "$NAME" | cksum | cut -d' ' -f1)"
  MIN=$(( H % 60 ))
  HOUR=$(( 13 + (H / 60) % 6 ))   # 13:00-18:00 UTC — inside a working day
  DOW=$(( 1 + (H / 360) % 5 ))    # Mon-Fri; weekends delay hardest
  DERIVED_CRON="$MIN $HOUR * * $DOW"
}

# The schedule is read back too (#664). A re-run used to derive a slot from
# the repo name and write it over the installed one, a custom --cron included,
# while --check's re-render kept the installed one and so said `none` for a
# re-run that changed the file. Now --cron wins, `--cron derived` asks for the
# derived slot, and otherwise an installed schedule is kept. That keeps a slot
# derived under an older formula or an older repo name too, which is the safe
# direction: a re-render should not move a working schedule. A cron line this
# can't read as five fields falls back to the derived slot, said on stderr.
# quote_cron <value>: the value in single quotes, once. A value that still
# carries a quote of its own (an unmatched one) is shown as it stands, so a
# message never reads ''0 9 * * 3' (CR 2368).
quote_cron() {
  case "$1" in
    *"'"*|*'"'*) printf '%s' "$1" ;;
    *) printf "'%s'" "$1" ;;
  esac
}
CRON_SRC="derived"   # flag | kept | unread | derived
INSTALLED_CRON=""
if [ -n "$CRON" ]; then
  CRON_SRC="flag"
elif [ -z "$CRON_ARG" ] && [ -f "$WF" ]; then
  # A trailing YAML comment comes off before the quotes (CR 2368): with
  # `'0 9 * * 3'  # set by ops` the quotes weren't at the line's end, so the
  # value kept them, read as unreadable, and the derived slot replaced it.
  # Only whitespace then `#`: cron itself has no ` #`.
  INSTALLED_CRON="$(grep -m1 -E '^ *- cron:' "$WF" |
    sed -E "s/^ *- cron:[[:space:]]*//; s/[[:space:]]+#.*\$//; s/[[:space:]]*\$//; s/^'(.*)'\$/\\1/; s/^\"(.*)\"\$/\\1/" || true)"
  if [ -n "$INSTALLED_CRON" ]; then
    if [ "$(cron_fields "$INSTALLED_CRON")" -eq 5 ]; then
      CRON="$INSTALLED_CRON"
      CRON_SRC="kept"
    else
      CRON_SRC="unread"
    fi
  fi
fi

# The checkout pin is read back from the installed workflow too (#373). The
# template's pin is a floor for a fresh install, not a value to impose:
# Dependabot moves an installed copy of the line, and writing the template's
# back over it was a silent downgrade that read as part of the regeneration.
#
# The template's line is a SHA pin with its version in a comment (#675). The
# job holds contents: write and ANTHROPIC_API_KEY (pull-requests: write under
# `pr`), and a tag can be moved by whoever controls it. The SHA is measured,
# never copied: `git ls-remote https://github.com/actions/checkout
# refs/tags/v<version>` (a lightweight tag, so no ^{} line). This repo's
# Dependabot moves its installed context-cadence.yml, never these two lines;
# test_cadence_checkout_pin.py holds them to that file, so the push that
# lands the bump moves them too.
#
# Installed, kept verbatim: a SHA pin, whatever its comment says (--check
# names one below the template's version, or one claiming the template's
# version over another commit), and a `@vX[.Y[.Z]]` tag above the template's
# version, since the pin would be a downgrade. A tag at or below it is
# replaced by the pin: `@v7` floats, and pinning it is the point. That can
# step back: `@v7` runs the newest v7 release, which may be past the
# template's pin until Dependabot or the next skills bump moves it. The
# trade is taken, and both --check and the install report say so (CR 2566).
# Anything
# else (no installed file, a branch, a form this can't read) renders the
# template's line, and --check says which it was.
TEMPLATE_CHECKOUT_SHA=3d3c42e5aac5ba805825da76410c181273ba90b1
TEMPLATE_CHECKOUT_VERSION=7.0.1
TEMPLATE_CHECKOUT_MAJOR=${TEMPLATE_CHECKOUT_VERSION%%.*}
TEMPLATE_CHECKOUT_LINE="      - uses: actions/checkout@$TEMPLATE_CHECKOUT_SHA # v$TEMPLATE_CHECKOUT_VERSION"
# How messages name it: the version a reader knows, and enough SHA to match.
TEMPLATE_CHECKOUT_SHOWN="v$TEMPLATE_CHECKOUT_VERSION (${TEMPLATE_CHECKOUT_SHA:0:12})"
CHECKOUT_LINE="$TEMPLATE_CHECKOUT_LINE"
CHECKOUT_PIN="none"   # none | template | sha | newer | tag | older | unread
INSTALLED_CHECKOUT_REF=""
CHECKOUT_SHA_BELOW=""
CHECKOUT_SHA_OTHER=""
CHECKOUT_TAG_FLOATS=""

# version_cmp A B [prefix]: prints -1, 0 or 1 for two dotted numeric
# versions, a missing part read as 0, so `7` is 7.0.0 and below 7.0.1. With
# `prefix`, only as many parts as A has are compared, so `7` equals 7.0.1:
# a comment says no more than it gives (CR 2569).
version_cmp() {
  local -a a b
  local i n x y
  IFS=. read -r -a a <<<"$1"
  IFS=. read -r -a b <<<"$2"
  n=${#a[@]}
  [ "${3:-}" = prefix ] || (( ${#b[@]} <= n )) || n=${#b[@]}
  for (( i = 0; i < n; i++ )); do
    x=$((10#${a[i]:-0}))
    y=$((10#${b[i]:-0}))
    if (( x < y )); then echo -1; return 0; fi
    if (( x > y )); then echo 1; return 0; fi
  done
  echo 0
}

if [ -f "$WF" ]; then
  installed_checkout="$(grep -m1 -E '^ *- uses: actions/checkout@' "$WF" || true)"
  if [ -n "$installed_checkout" ]; then
    INSTALLED_CHECKOUT_REF="${installed_checkout#*actions/checkout@}"
    INSTALLED_CHECKOUT_REF="${INSTALLED_CHECKOUT_REF%%[[:space:]]*}"
    if [ "$installed_checkout" = "$TEMPLATE_CHECKOUT_LINE" ]; then
      CHECKOUT_PIN="template"
    elif [[ "$INSTALLED_CHECKOUT_REF" =~ ^[0-9a-fA-F]{40}$ ]]; then
      # Either case of hex names the same commit, and is kept as written.
      CHECKOUT_PIN="sha"
      installed_sha=$(printf '%s' "$INSTALLED_CHECKOUT_REF" | tr 'A-F' 'a-f')
      # Kept whatever it pins, but --check names a comment below the
      # template's version (verbatim must not quietly mean "below v4"), and
      # one that claims the template's exact version over another commit.
      # A comment is compared only as far as it goes (`# v7` is not below
      # 7.0.1), and the template's own commit is never below itself.
      if [ "$installed_sha" != "$TEMPLATE_CHECKOUT_SHA" ] \
        && [[ "$installed_checkout" =~ \#[[:space:]]*v([0-9]+(\.[0-9]+)*) ]]; then
        if [ "$(version_cmp "${BASH_REMATCH[1]}" "$TEMPLATE_CHECKOUT_VERSION" prefix)" = -1 ]; then
          CHECKOUT_SHA_BELOW="v${BASH_REMATCH[1]}"
        elif [ "${BASH_REMATCH[1]}" = "$TEMPLATE_CHECKOUT_VERSION" ]; then
          CHECKOUT_SHA_OTHER="v${BASH_REMATCH[1]}"
        fi
      fi
    elif [[ "$INSTALLED_CHECKOUT_REF" =~ ^v(([0-9]+)(\.[0-9]+)*)$ ]]; then
      installed_major=${BASH_REMATCH[2]}
      if [ "$(version_cmp "${BASH_REMATCH[1]}" "$TEMPLATE_CHECKOUT_VERSION")" = 1 ]; then
        CHECKOUT_PIN="newer"
      elif (( 10#$installed_major < TEMPLATE_CHECKOUT_MAJOR )); then
        CHECKOUT_PIN="older"
      else
        CHECKOUT_PIN="tag"
        # A tag short of x.y.z follows the newest release under it, which may
        # already be past the template's pin (CR 2566). Pinned anyway, said.
        [[ "${BASH_REMATCH[1]}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || CHECKOUT_TAG_FLOATS=1
      fi
    else
      CHECKOUT_PIN="unread"
    fi
    case "$CHECKOUT_PIN" in
      sha|newer) CHECKOUT_LINE="$installed_checkout" ;;
    esac
  fi
fi

# .skills/merge_mode (#342) picks which workflow renders (#560): `pr` adds the
# PR path, `direct` or absent renders today's bytes. Read with merge-mode.sh's
# grammar and from the same place, the primary checkout, resolved as that
# script resolves it: an untracked knob does not exist in a linked
# worktree. Inline, not a call to that script: it ships in shipping-work and
# using-git-worktrees, and a consumer need not vendor either.
# tests/structural/test_cadence_merge_mode.py holds this reader, and the
# workflow's own, to merge-mode.sh's answers.
#
# Present but unusable is never `direct`: --print and an install refuse (exit
# 5) before writing anything, and --check reports it.
KNOB_MODE="absent"   # absent | direct | pr | unusable
KNOB_ERR=""
KNOB_PRIMARY=""
# >>> resolve_primary: one body in nine readers (#612), held byte-identical
# by tests/structural/test_primary_checkout_copies.py. Change every copy.
#
# resolve_primary <dir>: the primary checkout of the repository at <dir>,
# where its untracked .skills/ knobs live. Prints nothing.
#   0: RP_TREE is the primary's work tree. For a bare primary RP_BARE is 1
#      and RP_TREE is <dir>'s own top level, empty when <dir> has none.
#   1: RP_ERR says what failed and what to run; RP_REASON is git's own
#      stderr, whole, which a caller that refuses aloud prints above it.
# Git is asked without an inherited GIT_DIR, GIT_WORK_TREE or GIT_COMMON_DIR:
# git exports GIT_DIR to every hook, and each of them beats -C (CR 1895).
#   1. From the primary itself (its git dir is the common dir), its own top
#      level, asked first: a --separate-git-dir store whose path ends in
#      /.git is listed as the directory above it, a work tree to git.
#   2. Else the first `git worktree list --porcelain` block. Its `bare` line
#      counts once git confirms it (the shared core.bare, read from here, as
#      a store git refuses for its owner still has; else the entry's own
#      answer): below git 2.25 a --separate-git-dir store is listed bare too.
#      Where that store is this checkout's git dir, this is the primary.
#   3. Any other entry is asked for its work tree (a submodule's through
#      core.worktree). That failing is a refusal, never a fallback (CR 1858).
# An empty top level is none: inside a git dir git 2.17 prints nothing, at
# exit 0, where later git refuses.
resolve_primary() {
  local dir=$1 dirs wt block entry gd ver
  local -a g=(env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git -C "$dir")
  RP_TREE="" RP_BARE=0 RP_ERR="" RP_REASON=""
  dirs=$("${g[@]}" rev-parse --path-format=absolute --git-dir --git-common-dir 2>/dev/null) || dirs=""
  if [ -n "$dirs" ] && [ "${dirs%%$'\n'*}" = "${dirs#*$'\n'}" ] &&
    RP_TREE=$("${g[@]}" rev-parse --show-toplevel 2>/dev/null) && [ -n "$RP_TREE" ]; then
    return 0
  fi
  RP_TREE=""
  if ! wt=$("${g[@]}" worktree list --porcelain 2>/dev/null); then
    RP_REASON=$("${g[@]}" worktree list --porcelain 2>&1 >/dev/null) || true
    RP_REASON=${RP_REASON:-git printed no reason}
    RP_ERR="git worktree list failed in '$dir', so the primary checkout is unknown"
    return 1
  fi
  block=${wt%%$'\n\n'*}
  entry=${block%%$'\n'*}
  entry=${entry#worktree }
  case $'\n'"$block"$'\n' in
    *$'\n'bare$'\n'*)
      if [ "$("${g[@]}" config --bool core.bare 2>/dev/null)" = true ] ||
        [ "$("${g[@]}" -C "$entry" rev-parse --is-bare-repository 2>/dev/null)" = true ]; then
        RP_BARE=1
        RP_TREE=$("${g[@]}" rev-parse --show-toplevel 2>/dev/null) || RP_TREE=""
        return 0
      fi
      gd=$("${g[@]}" rev-parse --git-dir 2>/dev/null) &&
        gd=$(CDPATH='' cd -- "$dir" && CDPATH='' cd -- "$gd" && pwd -P) || gd=""
      if [ -n "$gd" ] && [ "$gd" = "$(CDPATH='' cd -- "$entry" 2>/dev/null && pwd -P)" ] &&
        RP_TREE=$("${g[@]}" rev-parse --show-toplevel 2>/dev/null) && [ -n "$RP_TREE" ]; then
        return 0
      fi
      RP_TREE=""
      ;;
  esac
  if RP_TREE=$("${g[@]}" -C "$entry" rev-parse --show-toplevel 2>/dev/null) && [ -n "$RP_TREE" ]; then
    return 0
  fi
  RP_TREE=""
  RP_REASON=$("${g[@]}" -C "$entry" rev-parse --show-toplevel 2>&1 >/dev/null) || true
  RP_REASON=${RP_REASON:-git printed no reason}
  RP_ERR="could not resolve the primary checkout's work tree from $entry"
  if [ "$("${g[@]}" -C "$entry" rev-parse --is-inside-git-dir 2>/dev/null)" = true ]; then
    RP_ERR="$RP_ERR; it is a git dir with no work tree, as a primary whose .git is a file makes it (git init --separate-git-dir), and"
    if [ "${dirs%%$'\n'*}" = --path-format=absolute ]; then
      ver=$(git --version 2>/dev/null) || ver=""
      ver=${ver#git version }
      RP_ERR="$RP_ERR git ${ver:-(unknown version)} predates 2.31, which this layout needs to tell its primary from a linked worktree: upgrade git (from a linked worktree, then run from the primary checkout)"
    else
      RP_ERR="$RP_ERR only that primary knows its work tree, so run this from the primary checkout"
    fi
  fi
  return 1
}
# <<< resolve_primary
read_merge_mode() {
  local knob remedy line word="" count=0 words
  remedy="write one word, 'pr' or 'direct', or delete the file for the default ('direct')"
  # The primary, resolved by the block above from $ROOT (#612), which
  # merge-mode.sh shares. A bare primary's knob can only be this
  # checkout's: its top, never $ROOT itself (CR 1902), since with GIT_DIR
  # inherited git took the cwd for the top. Failing is unusable, never a
  # fallback to another checkout.
  if ! resolve_primary "$ROOT"; then
    [ -z "$RP_REASON" ] || printf '%s\n' "$RP_REASON" >&2
    KNOB_MODE="unusable"; KNOB_ERR="$RP_ERR (git's reason is above)"; return 0
  fi
  KNOB_PRIMARY=$RP_TREE
  if [ "$RP_BARE" = 1 ] && [ -z "$KNOB_PRIMARY" ]; then
    KNOB_MODE="unusable"
    KNOB_ERR="the primary is bare and this is not a work tree, so there is no checkout to read .skills/merge_mode from"
    return 0
  fi
  knob="$KNOB_PRIMARY/.skills/merge_mode"
  if [ ! -e "$knob" ] && [ ! -L "$knob" ]; then
    return 0
  fi
  KNOB_MODE="unusable"
  { [ -f "$knob" ] && [ -r "$knob" ]; } || {
    KNOB_ERR="$knob is present but not a readable file: $remedy"; return 0; }
  if ! exec 3<"$knob"; then
    KNOB_ERR="could not open $knob: $remedy"; return 0
  fi
  while IFS= read -r line <&3 || [ -n "$line" ]; do
    line=${line%$'\r'}
    read -r -a words <<<"$line"
    [ "${#words[@]}" -gt 0 ] || continue
    case ${words[0]} in \#*) continue ;; esac
    count=$((count + ${#words[@]}))
    word=${words[0]}
  done
  exec 3<&-
  if [ "$count" -eq 0 ]; then
    KNOB_ERR="$knob names no mode: $remedy"
  elif [ "$count" -ne 1 ]; then
    KNOB_ERR="$knob has $count words; it takes one: $remedy"
  else
    case $word in
      pr | direct) KNOB_MODE="$word" ;;
      *) KNOB_ERR="$knob says '$word', which is not a merge mode: $remedy" ;;
    esac
  fi
}
read_merge_mode
RENDER_MODE="direct"
[ "$KNOB_MODE" != "pr" ] || RENDER_MODE="pr"
# --merge-mode (#674): the branch that flips the knob, in a linked worktree,
# reads the primary's knob, the old mode, and rendered that unchanged; its
# re-render had to wait for a second PR. The flag names the mode instead.
# The primary stays the only knob this reads (#612): the flag replaces what
# renders, never where the knob is read from, and the knob is still reported
# beside it. KNOB_READS words the knob for those reports.
case "$KNOB_MODE" in
  absent) KNOB_READS="absent (direct)" ;;
  unusable) KNOB_READS="unusable: $KNOB_ERR" ;;
  *) KNOB_READS="$KNOB_MODE" ;;
esac
# What the job does with the knob under the flag, said wherever the two
# disagree: in the stderr note and under --check's merge mode line. Only the
# pr render reads the knob at run time; the direct render has no step that
# does (CR 2570). It never says to commit: on the knob-flip branch the knob
# may be committed already, and this reads the primary, not the branch.
flag_knob_note() {
  if [ "$MERGE_MODE_ARG" = pr ]; then
    echo "The job reads .skills/merge_mode as committed on the branch it runs"
    echo "on, never this flag, so it must say pr there. --check without the"
    echo "flag agrees once the default branch's knob does (gregoryfoster/skills#674)."
  else
    echo "The direct render reads no knob at run time: it pushes to the"
    echo "default branch whatever .skills/merge_mode says. --check without the"
    echo "flag agrees once the default branch's knob is absent or says direct"
    echo "(gregoryfoster/skills#674)."
  fi
}
KNOB_AGREES=1
if [ -n "$MERGE_MODE_ARG" ]; then
  RENDER_MODE="$MERGE_MODE_ARG"
  case "$KNOB_MODE:$MERGE_MODE_ARG" in
    absent:direct | direct:direct | pr:pr) ;;
    *) KNOB_AGREES=0 ;;
  esac
fi

# Which shape is installed, read back like the ledger and the pin: the pr
# render is the only one with this step.
INSTALLED_MODE="none"   # none | direct | pr
if [ -f "$WF" ]; then
  INSTALLED_MODE="direct"
  if grep -qF -- '- name: Read the merge mode' "$WF"; then
    INSTALLED_MODE="pr"
  fi
fi

# Whether the knob is committed AS IT READS: the job reads the checked-out
# file, so an untracked `pr` renders the PR path and then runs it as
# `direct`. In the index is not enough (CR 1810): `direct` committed with the
# working file edited to `pr`, or `pr` staged and in no commit, renders pr
# and runs direct too. ls-files catches the untracked file, which diff
# against HEAD does not show; the diff catches the rest.
knob_tracked() {
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git -C "$KNOB_PRIMARY" ls-files --error-unmatch \
    -- .skills/merge_mode >/dev/null 2>&1 \
    && env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git -C "$KNOB_PRIMARY" diff --quiet HEAD \
      -- .skills/merge_mode >/dev/null 2>&1
}

# ONE definition, above the mode dispatch, because --check reads this and
# ensure_attr writes it. They lived forty lines apart with the string typed
# twice, so the reader and the writer could drift — and a --check reporting
# "yes" against a line the installer no longer writes is worse than no check.
ATTR_FILE="$ROOT/.gitattributes"
ATTR_LINE="$LEDGER merge=union"

# The two calibration files the same --exact run rewrites (#145). The workflow
# stages all THREE paths, so protecting only the ledger left the other two to
# conflict on exactly the race the ledger was protected against (#173).
#
# Union is the wrong answer for both: it produces two values for one key, and
# the estimators would silently read whichever they hit first — worse than a
# conflict, because nothing reports it. Beyond that the two files part ways:
#
# The RATIO is one repo-wide scalar, a pure function of the tree at
# measurement time with nothing for a per-row merge to key on, so on a
# collision the right answer is always "recompute", never "reconcile" —
# merge=ours keeps whatever is already on the branch and the next --exact run
# recomputes it. A week of stale ratio is self-correcting and shallow: it only
# prices files never counted exactly.
#
# The COUNTS file is keyed rows (<bytes> <tokens> <path>), and merge=ours was
# the wrong shape there (#237): `ours` keeps the side of whoever RUNS the
# merge, which is unrelated to which side measured more recently, and the
# cadence bot only ever pushes to the default branch — so it was structurally
# always the side that lost, and its fresh measurement was silently reverted.
# The context-counts driver merges per row instead: one-sided edits merge
# three-way, and a genuine collision keeps the row whose bytes match the file
# in the tree.
RATIO_PATH=".skills/context-token-ratio"
COUNTS_PATH=".skills/context-token-counts"
ATTR_RATIO="$RATIO_PATH merge=ours"
COUNTS_DRIVER_NAME="context-counts"
ATTR_COUNTS="$COUNTS_PATH merge=$COUNTS_DRIVER_NAME"
# What pre-#237 installs carry; ensure_attr migrates it and --check names it.
ATTR_COUNTS_STALE="$COUNTS_PATH merge=ours"

# The attributes above name drivers; these are the drivers. `union` and
# `binary` are built in, `ours` and `context-counts` are NOT — an entry naming
# a driver with no definition in config makes git fall back to the 3-way merge
# and conflict exactly as if the attribute were absent, markers and all. #173
# set the ours driver correctly but INSIDE the workflow job, on a throwaway
# runner; git config is not versioned, so every developer clone was
# unprotected while --check reported the guarantee as satisfied off the
# .gitattributes grep alone (#192).
#
# Independent things, so independent reports and independent repairs: the
# attributes live in the tree and travel with a clone, the drivers live in
# config and never do.
#
# `true` is the whole ours driver. It succeeds without writing, which leaves
# the copy already on the branch in place and drops the replayed one — exactly
# the regenerate-on-collision semantics the ratio wants.
DRIVER_KEY="merge.ours.driver"
DRIVER_VALUE="true"
DRIVER_FIX="git config $DRIVER_KEY $DRIVER_VALUE"

# The newest-wins driver is a script, resolved relative to this installer so
# it lands wherever the vendored skill's scripts/ sits in the consumer repo.
# Stored repo-relative when it is inside the repo — git runs merge drivers
# from the top of the working tree, and a relative path survives the checkout
# moving — absolute otherwise (a test fixture pointing at the source tree).
MERGE_SCRIPT_NAME="merge-token-counts.sh"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MERGE_SCRIPT="$SCRIPT_DIR/$MERGE_SCRIPT_NAME"
case "$MERGE_SCRIPT" in
  "$ROOT"/*) MERGE_SCRIPT_CFG="${MERGE_SCRIPT#"$ROOT"/}" ;;
  *)         MERGE_SCRIPT_CFG="$MERGE_SCRIPT" ;;
esac
COUNTS_DRIVER_KEY="merge.$COUNTS_DRIVER_NAME.driver"
COUNTS_DRIVER_VALUE="bash '$MERGE_SCRIPT_CFG' %O %A %B %P"
COUNTS_DRIVER_FIX="git config $COUNTS_DRIVER_KEY \"$COUNTS_DRIVER_VALUE\""

ATTR_NOTE_1="# Append-only telemetry: concurrent appends must union-merge, or a"
ATTR_NOTE_2="# scheduled measurement racing a human commit conflicts and is lost."
ATTR_NOTE_3="# Calibration is regenerated, never reconciled: on a collision keep"
ATTR_NOTE_4="# the branch's copy and let the next --exact run recompute it."
ATTR_NOTE_5="# The per-file calibration merges per row (gregoryfoster/skills#237): on a"
ATTR_NOTE_6="# collision each path keeps the row whose bytes match the file in the tree."
# The pair every install wrote before #745, whose bare #237 an adopter reads
# as its own issue. Matched, never written: a re-install rewrites it in place
# (migrate_notes) and an uninstall strips it (notes_for).
ATTR_NOTE_5_OLD="# The per-file calibration merges per row (#237): on a collision each"
ATTR_NOTE_6_OLD="# path keeps the row whose bytes match the file in the tree."

# strip_attr's failure path removes this itself; the trap covers the signal case
# it cannot, so a killed run never strands a temp file beside .gitattributes for
# `git add -A` to collect (CR finding 16).
trap 'rm -f "$ATTR_FILE.tmp"' EXIT

# Remove only the attribute LINE for a given prefix, comments untouched. The
# migration path needs exactly this: swapping the counts attribute must not
# take the heading that still introduces the ratio line beside it (#237).
strip_line() {
  [ -f "$ATTR_FILE" ] || return 0
  awk -v want="$1" '
    { line = $0; sub(/^[ \t]+/, "", line) }
    line !~ /^#/ && index(line, want) == 1 { next }
    { print }
  ' "$ATTR_FILE" >"$ATTR_FILE.tmp" || {
    # `awk … >tmp && mv` with an unconditional "removed …" after it is the shape
    # that let install-refresh.sh report a change it had not made: under set -e
    # the failure of the FIRST element of an && list is exempt, so the log ran
    # anyway and the temp file was orphaned (CR findings 11, 13). Far less
    # likely to fire here than a jq parse error on operator-edited JSON, but it
    # is the same idiom and would tell the same lie.
    rm -f "$ATTR_FILE.tmp"
    echo "ERROR could not rewrite .gitattributes — nothing was changed" >&2
    exit 2; }
  mv -f "$ATTR_FILE.tmp" "$ATTR_FILE"
}

# The heading pair a given attribute line sits under, empty for lines that do
# not own one — the pre-#237 counts line shares the ratio's heading, which must
# survive as long as the ratio line does (CR 2026-08-27 finding 3).
notes_for() {
  case "$1" in
    *" merge=union")  printf '%s\n%s' "$ATTR_NOTE_1" "$ATTR_NOTE_2" ;;
    "$ATTR_RATIO")    printf '%s\n%s' "$ATTR_NOTE_3" "$ATTR_NOTE_4" ;;
    "$ATTR_COUNTS")   printf '%s\n%s\n%s\n%s' "$ATTR_NOTE_5" "$ATTR_NOTE_6" \
                        "$ATTR_NOTE_5_OLD" "$ATTR_NOTE_6_OLD" ;;
  esac
}

# Remove OUR block for a given attribute: the line itself plus the heading pair
# that introduces IT — not every comment this installer writes, which orphaned
# the surviving attributes' headings on the superseded-ledger path. Factored
# rather than inlined twice — a superseded ledger and an uninstall want the
# same operation, and hand-rolling this awk a second time is the duplication
# the last three rounds kept finding.
strip_attr() {
  [ -f "$ATTR_FILE" ] || return 0
  # Through the environment, not -v: BSD awk rejects a -v value containing a
  # literal newline ("newline in string"), and the note pair is one per line.
  STRIP_NOTES="$(notes_for "$1")" awk '
    BEGIN {
      n = split(ENVIRON["STRIP_NOTES"], N, "\n")
      for (i = 1; i <= n; i++) if (N[i] != "") drop[N[i]] = 1
    }
    { line = $0; sub(/^[ \t]+/, "", line); sub(/\r$/, "", line) }
    line in drop { next }
    { print }
  ' "$ATTR_FILE" >"$ATTR_FILE.tmp" || {
    rm -f "$ATTR_FILE.tmp"
    echo "ERROR could not rewrite .gitattributes — nothing was changed" >&2
    exit 2; }
  mv -f "$ATTR_FILE.tmp" "$ATTR_FILE"
  strip_line "$1"
  # If nothing but blank lines is left, the file was ours to begin with.
  if [ ! -s "$ATTR_FILE" ] || ! grep -q '[^[:space:]]' "$ATTR_FILE"; then
    rm -f "$ATTR_FILE"
  fi
}

# Anchored, and comment lines are skipped. A substring grep reported a
# COMMENTED-OUT attribute as present — and commenting it out is exactly how
# somebody disables it, so the check asserted a guarantee that was switched off
# and the failure landed later as a row lost to a race.
has_attr() {
  [ -f "$ATTR_FILE" ] || return 1
  awk -v want="$1" '
    { line = $0; sub(/^[ \t]+/, "", line) }
    line ~ /^#/ { next }
    index(line, want) == 1 { found = 1; exit }
    END { exit !found }
  ' "$ATTR_FILE"
}

# `env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE` is
# load-bearing, and it is the only reason this is a function rather than two
# inline `git config` calls.
#
# This is the first thing in this script that WRITES anything outside the
# working tree, so it is the first that can escape the repo it was pointed at.
# An inherited GIT_DIR beats -C: git resolves the config file from GIT_DIR and
# ignores the directory entirely. Git exports GIT_DIR to every hook process, and
# from a LINKED WORKTREE it is absolute — so a run under a pre-commit hook, or
# any test harness that forgets to scrub the environment, reads and writes the
# SHARED .git/config of the main checkout while `--check` reports on some other
# directory's .gitattributes. Observed doing exactly that: the structural suite
# set merge.ours.driver in this repo's real config from a temp-directory
# fixture. Stripping them makes -C authoritative, and a directory that is not
# a repo then fails loudly instead of writing somewhere else (#189, #192). An
# inherited GIT_COMMON_DIR moves the shared config the same way (#612), and a
# hook's GIT_INDEX_FILE answers knob_tracked from the wrong index (#740).
git_config() {
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git -C "$ROOT" config "$@"
}

# Whatever the named driver currently resolves to in this repo, empty if
# nothing does.
#
# `--get` searches system, global and local, and any of the three protects the
# repo — a cohort that sets a driver in ~/.gitconfig is correct, and telling
# it to re-run would be a false alarm to match the false assurance #192 is
# about. Empty is treated as missing: `git config merge.ours.driver ""` exits 0
# and defines a key with no command, which git then fails the merge on.
driver_value() {
  git_config --get "$1" 2>/dev/null || true
}

# The script the configured newest-wins command names, resolved the way git
# will resolve it: relative paths against the worktree top. Empty when the
# value does not carry a recognisable quoted path — a deliberately customised
# driver is not this script's to second-guess.
counts_driver_script() {
  local value="$1" path
  case "$value" in
    *"'"*"'"*) ;;
    *) return 0 ;;
  esac
  path="${value#*\'}"
  path="${path%%\'*}"
  case "$path" in
    /*) printf '%s' "$path" ;;
    ?*) printf '%s' "$ROOT/$path" ;;
  esac
}

# Every path the rendered workflow stages, paired with the attribute that keeps
# a concurrent commit from destroying it. Iterated rather than checked one by
# one, so adding a staged path to the template and forgetting its attribute is
# a diff in ONE list instead of a silent gap between two places — which is
# exactly how the calibration files went unprotected for #145's whole life.
ATTR_ALL="$ATTR_LINE
$ATTR_RATIO
$ATTR_COUNTS"

has_all_attrs() {
  local line
  while IFS= read -r line; do
    has_attr "$line" || return 1
  done <<EOF
$ATTR_ALL
EOF
  return 0
}

if [ "$MODE" = "check" ]; then
  # Reported independently. The two are separate failure modes — a workflow with
  # no merge attribute loses a row to the first race, and an attribute with no
  # workflow measures nothing — and gating the second report on the first hid
  # whichever one you were not looking for.
  rc=0
  if [ -f "$WF" ]; then
    echo "workflow:           $WF_PATH"
    sed -n 's/^ *- cron: *\(.*\)$/  schedule:         \1/p' "$WF"
    # A re-run replaces a schedule it can't read with the derived slot, and
    # `re-render: behind` alone doesn't say so (CR 2368). Informational, like
    # re-render: it never sets the exit code.
    if [ "$CRON_SRC" = unread ]; then
      echo "  schedule unread:  $(quote_cron "$INSTALLED_CRON") isn't five fields, so a re-run"
      echo "                    replaces it with the derived '$DERIVED_CRON'. Keep a"
      echo "                    schedule with --cron '<five fields>'."
    fi
    # The workflow is the THIRD place the drivers must exist — the runner is
    # a fresh clone, so nothing set here or in any developer checkout reaches
    # it. A workflow rendered before #237 rebases without the newest-wins
    # driver and conflicts on the counts file.
    if grep -qF "$COUNTS_DRIVER_KEY" "$WF"; then
      echo "workflow drivers:   yes (defined inside the commit step)"
    else
      echo "workflow drivers:   STALE — the installed workflow predates the"
      echo "                    per-row counts merge (gregoryfoster/skills#237); its rebase would"
      echo "                    conflict on $COUNTS_PATH."
      echo "                    Re-run install-cadence.sh to re-render it."
      rc=3
    fi
    # The report is the other half a re-render carries, and a workflow can be
    # current on the drivers and stale on this — so it gets its own line, for
    # the reason every line here does. A pre-#273 step reads ["policy"] alone:
    # a reference doc over its budget is measured, judged, and never mentioned,
    # and nothing warns any file approaching one. Silence is what that looks
    # like from the Actions tab, which is why it needs saying here.
    if grep -qF 'near_budget' "$WF"; then
      echo "drift report:       yes (every live doc, and the approach tier)"
    else
      echo "drift report:       STALE — the installed workflow reports the policy"
      echo "                    file only, and only once it is already over"
      echo "                    budget (gregoryfoster/skills#273). Re-run install-cadence.sh."
      rc=3
    fi
    # Same shape, third half (#325): a ledger a merge interleaved reads clean
    # in every other line here, and in the Actions tab.
    if grep -qF -- '--repair --dry-run' "$WF"; then
      echo "delta check:        yes (a row a merge put out of place is warned)"
    else
      echo "delta check:        STALE — the installed workflow never checks the"
      echo "                    ledger's recorded deltas, so a row a merge left"
      echo "                    describing the wrong predecessor goes unreported"
      echo "                    (gregoryfoster/skills#325). Re-run install-cadence.sh."
      rc=3
    fi
    # Not a guarantee, so never rc=3: it says what a re-render would write over
    # the installed pin, which is the one thing a re-render used to change
    # without a word (#373).
    case "$CHECKOUT_PIN" in
      template) echo "checkout pin:       yes (the template's SHA pin, $TEMPLATE_CHECKOUT_SHOWN)" ;;
      sha)
        echo "checkout pin:       kept (SHA-pinned; a re-render keeps the line verbatim)"
        if [ -n "$CHECKOUT_SHA_BELOW" ]; then
          echo "                    Its comment says $CHECKOUT_SHA_BELOW, below the template's"
          echo "                    v$TEMPLATE_CHECKOUT_VERSION: move the pin by hand, or let Dependabot."
        fi
        if [ -n "$CHECKOUT_SHA_OTHER" ]; then
          echo "                    Its comment says $CHECKOUT_SHA_OTHER, the template's version, but"
          echo "                    its SHA is not the template's ${TEMPLATE_CHECKOUT_SHA:0:12}: check"
          echo "                    which commit it pins."
        fi ;;
      newer)
        echo "checkout pin:       kept (@$INSTALLED_CHECKOUT_REF is above the template's"
        echo "                    $TEMPLATE_CHECKOUT_SHOWN; a re-render keeps it). It is"
        echo "                    a tag, which can move: pin its SHA with a # v comment." ;;
      tag)
        echo "checkout pin:       tag (@$INSTALLED_CHECKOUT_REF can move; a re-render pins it"
        echo "                    to the template's SHA, $TEMPLATE_CHECKOUT_SHOWN) (gregoryfoster/skills#675)"
        if [ -n "$CHECKOUT_TAG_FLOATS" ]; then
          echo "                    @$INSTALLED_CHECKOUT_REF runs its newest release, so the pin"
          echo "                    may be older than what it runs now, until Dependabot"
          echo "                    or the next skills bump moves it."
        fi ;;
      older)
        echo "checkout pin:       behind (@$INSTALLED_CHECKOUT_REF; a re-render raises it"
        echo "                    to the template's SHA pin, $TEMPLATE_CHECKOUT_SHOWN)" ;;
      unread)
        echo "checkout pin:       DOWNGRADE — @$INSTALLED_CHECKOUT_REF is neither a SHA pin"
        echo "                    nor @vN, so a re-render writes the template's"
        echo "                    $TEMPLATE_CHECKOUT_SHOWN over it. Restore the line after"
        echo "                    re-rendering, or pin it in a form this reads." ;;
      none)
        echo "checkout pin:       none (no actions/checkout line installed; a re-render"
        echo "                    writes the template's SHA pin, $TEMPLATE_CHECKOUT_SHOWN)" ;;
    esac
    # The whole file, not one line (#647). Every line above checks one known
    # half, so a template change none of them names (the pin was the case
    # found) read as current. This renders what a re-render would write, with
    # the installed schedule and ledger kept as --print keeps them, and
    # compares. Never rc=3: consumers' CI may call --check, and a newer
    # template is not a broken install. `re-render: behind` is the form the
    # refresh hook and shipping-work's doc-check.sh read; keep the label.
    # --print's stderr is left to reach ours: it says why a render failed.
    # A plain --print keeps the installed schedule as a plain re-run does
    # (#664), so the only --cron passed on is one this --check was given.
    rr_args=(--print --file "$WF_PATH")
    [ "$LEDGER_SET" -eq 0 ] || rr_args+=(--ledger "$LEDGER")
    rr_cron="$CRON_ARG"
    [ -z "$rr_cron" ] || rr_args+=(--cron "$rr_cron")
    [ -z "$MERGE_MODE_ARG" ] || rr_args+=(--merge-mode "$MERGE_MODE_ARG")
    rr_rc=0
    # INSTALL_CADENCE_QUIET_FLAG: the merge mode line below says what the
    # --print's disagreement note would, so the note isn't printed twice.
    rr_out="$(INSTALL_CADENCE_QUIET_FLAG=1 bash "${BASH_SOURCE[0]}" "${rr_args[@]}")" || rr_rc=$?
    if [ "$rr_rc" -ne 0 ]; then
      echo "re-render:          unknown — install-cadence.sh --print exited $rr_rc,"
      echo "                    so what a re-render writes can't be compared."
    elif printf '%s\n' "$rr_out" | cmp -s - "$WF"; then
      echo "re-render:          none (a re-render writes the installed file back)"
    else
      # Lines it writes or drops, whichever is more: a pin moved is one line.
      rr_n="$(diff <(printf '%s\n' "$rr_out") "$WF" |
        awk '/^</ { a++ } /^>/ { b++ } END { print (a > b ? a : b) + 0 }' || true)"
      # The command writes what this compared with. A plain re-run keeps the
      # installed schedule (#664), so it needs --cron only when this --check
      # was given one; CR 2299's `--cron '<installed>'` is no longer needed.
      rr_q="'"
      rr_cmd="install-cadence.sh"
      case "$rr_cron" in
        '') ;;
        derived) rr_cmd="$rr_cmd --cron derived" ;;
        *) rr_cmd="$rr_cmd --cron $rr_q$rr_cron$rr_q" ;;
      esac
      [ -z "$MERGE_MODE_ARG" ] || rr_cmd="$rr_cmd --merge-mode $MERGE_MODE_ARG"
      echo "re-render:          behind — a re-render rewrites $rr_n line(s) of the"
      echo "                    installed workflow. Run $rr_cmd"
      echo "                    and review the diff before committing it."
    fi
  else
    echo "workflow:           MISSING ($WF_PATH)"
    rc=3
  fi
  # Printed only when there is something to say, so a repo with the knob
  # absent or `direct` reads exactly the report it always did (#560).
  # With --merge-mode (#674) the installed workflow is judged against the
  # flag, as the render was, and the knob the primary reads is named under
  # it: on the knob-flip branch they differ, and that is the point.
  # No installed workflow is MISSING above, and there is no render to judge
  # against the flag (CR 2570); an unusable knob is still said, as without it.
  # The knob counts toward the exit only under pr: the pr render's read step
  # refuses an unusable one, and nothing the direct render runs reads it.
  if [ -n "$MERGE_MODE_ARG" ]; then
    if [ "$INSTALLED_MODE" = none ]; then
      if [ "$KNOB_MODE" = unusable ]; then
        echo "merge mode:         UNUSABLE — $KNOB_ERR"
        [ "$MERGE_MODE_ARG" != pr ] || rc=3
      fi
    else
      case "$MERGE_MODE_ARG:$INSTALLED_MODE" in
        pr:direct)
          echo "merge mode:         STALE — --merge-mode pr, but the installed workflow"
          echo "                    pushes to the default branch, which a PR-only"
          echo "                    ruleset refuses. Re-run install-cadence.sh --merge-mode pr."
          rc=3 ;;
        pr:*)
          echo "merge mode:         pr, as --merge-mode pr gave it (one standing PR from"
          echo "                    context/weekly-measurement)" ;;
        direct:pr)
          echo "merge mode:         direct, as --merge-mode direct gave it, under a"
          echo "                    workflow rendered for pr. Re-run install-cadence.sh"
          echo "                    --merge-mode direct to drop pull-requests: write and"
          echo "                    the start-checks job." ;;
        *)
          echo "merge mode:         direct, as --merge-mode direct gave it" ;;
      esac
      echo "                    The primary checkout's .skills/merge_mode reads $KNOB_READS."
      if [ "$KNOB_AGREES" = 0 ]; then
        flag_knob_note | sed 's/^/                    /'
      fi
      if [ "$KNOB_MODE" = unusable ] && [ "$MERGE_MODE_ARG" = pr ]; then
        rc=3
      fi
    fi
  else
  case "$KNOB_MODE:$INSTALLED_MODE" in
    unusable:*)
      echo "merge mode:         UNUSABLE — $KNOB_ERR"
      rc=3 ;;
    pr:direct)
      echo "merge mode:         STALE — .skills/merge_mode says pr, but the installed"
      echo "                    workflow pushes to the default branch, which a"
      echo "                    PR-only ruleset refuses. Re-run install-cadence.sh."
      rc=3 ;;
    pr:*)
      echo "merge mode:         pr (one standing PR from context/weekly-measurement)"
      if ! knob_tracked; then
        echo "                    .skills/merge_mode is not committed as it reads,"
        echo "                    and the job reads the committed file: until it"
        echo "                    is, runs push to the default branch."
      fi ;;
    *:pr)
      echo "merge mode:         direct, under a workflow rendered for pr: runs follow"
      echo "                    the committed knob and push to the default branch."
      echo "                    Re-run install-cadence.sh to drop pull-requests: write"
      echo "                    and the start-checks job."
      ;;
  esac
  fi
  if has_attr "$ATTR_LINE"; then
    echo "ledger union merge: yes ($ATTR_LINE)"
  else
    echo "ledger union merge: MISSING — concurrent appends will conflict and the"
    echo "                    row is lost. Re-run install-cadence.sh to add it."
    rc=3
  fi
  # Reported as its own line, not folded into the one above. The workflow
  # stages three paths and each is a separate way to lose the row; a single
  # "attributes: ok" would have read green through the whole of #173.
  if has_attr "$ATTR_RATIO" && has_attr "$ATTR_COUNTS"; then
    echo "calibration merge:  yes (ratio regenerates, counts merge per row)"
  else
    echo "calibration merge:  MISSING — the workflow also stages"
    echo "                    $RATIO_PATH and $COUNTS_PATH,"
    echo "                    which conflict on the same race the ledger is"
    echo "                    protected against. Re-run install-cadence.sh."
    if has_attr "$ATTR_COUNTS_STALE"; then
      echo "                    ($COUNTS_PATH still carries the \`merge=ours\`"
      echo "                    line from before gregoryfoster/skills#237, which"
      echo "                    silently reverts the cadence's measurements;"
      echo "                    re-running migrates it.)"
    fi
    rc=3
  fi
  # The mechanism behind the attribute above, checked separately BECAUSE it is
  # a separate thing to lose. The attribute is committed and travels with a
  # clone; the driver is config and never does, so a fresh clone of a correctly
  # installed repo has one and not the other — and reporting them together is
  # what told the second cadence pilot the collision case was handled when it
  # was not (#192).
  driver="$(driver_value "$DRIVER_KEY")"
  if [ -n "$driver" ]; then
    echo "ours merge driver:  yes ($DRIVER_KEY=$driver)"
  else
    echo "ours merge driver:  MISSING — \`ours\` is not a driver git defines"
    echo "                    for you, so the ratio attribute above is inert"
    echo "                    and conflicts as if absent. Config is not"
    echo "                    versioned: fix per clone."
    # Don't send a worktree run at the installer — ensure_driver refuses there
    # by design, so "re-run install-cadence.sh" would be a loop (#199 CR round
    # 2, finding 11). Name the checkout that can actually take the write.
    if [ -f "$ROOT/.git" ]; then
      echo "                    This is a linked worktree, whose --local writes"
      echo "                    the main checkout's shared config — set it THERE,"
      echo "                    not here, and not by re-running this installer:"
    else
      echo "                    Here, or by re-running install-cadence.sh:"
    fi
    echo "                      $DRIVER_FIX"
    rc=3
  fi
  # The counts driver, on its own line for the same reason: it is a separate
  # key protecting a separate file, and it has one failure mode the ours
  # driver cannot have — a defined command whose script is not there (a
  # vendored skill behind an uninitialised submodule), which git treats
  # exactly like no driver at all.
  counts_driver="$(driver_value "$COUNTS_DRIVER_KEY")"
  if [ -z "$counts_driver" ]; then
    echo "newest-wins driver: MISSING — the counts attribute above names the"
    echo "                    \`$COUNTS_DRIVER_NAME\` driver, which git does not"
    echo "                    define, so it is inert and conflicts as if"
    echo "                    absent. Config is not versioned: fix per clone."
    if [ -f "$ROOT/.git" ]; then
      echo "                    Set it in the MAIN checkout, not this worktree:"
    else
      echo "                    Here, or by re-running install-cadence.sh:"
    fi
    echo "                      $COUNTS_DRIVER_FIX"
    rc=3
  else
    counts_script="$(counts_driver_script "$counts_driver")"
    if [ -n "$counts_script" ] && [ ! -f "$counts_script" ]; then
      echo "newest-wins driver: BROKEN — $COUNTS_DRIVER_KEY is set, but the"
      echo "                    script it names does not exist:"
      echo "                      $counts_script"
      echo "                    (dangling vendored symlink? run \`git submodule"
      echo "                    update --init --recursive\`, or point the driver"
      echo "                    at the real script:)"
      echo "                      $COUNTS_DRIVER_FIX"
      rc=3
    else
      echo "newest-wins driver: yes ($COUNTS_DRIVER_KEY=$counts_driver)"
    fi
  fi
  exit "$rc"
fi

if [ "$MODE" = "uninstall" ]; then
  if [ -f "$WF" ]; then
    rm -f "$WF"
    echo "uninstalled: removed $WF_PATH"
  else
    echo "nothing to remove: no $WF_PATH"
  fi
  # Every attribute this installer EVER wrote, not just the current set — an
  # uninstall that leaves the pre-#237 counts line behind is the same
  # half-state --check exists to catch.
  while IFS= read -r attr; do
    if has_attr "$attr"; then
      strip_attr "$attr"
      echo "removed the .gitattributes entry: $attr"
    fi
  done <<EOF
$ATTR_ALL
$ATTR_COUNTS_STALE
EOF
  # The attributes come out; the drivers deliberately do not. `ours` is
  # generic — any other `merge=ours` rule in the repo depends on it, and
  # unsetting it here would break attributes this script never wrote. The
  # newest-wins driver is this skill's own, but with nothing pointing at it a
  # defined driver simply never runs, and unsetting config is one more
  # worktree-shaped write (#189) this script has no need to make. Said out
  # loud rather than left silent: the installer changed config, so the
  # uninstall has to account for it either way.
  if [ -n "$(driver_value "$DRIVER_KEY")" ]; then
    echo "note: left $DRIVER_KEY set — it is generic, and other merge=ours"
    echo "      rules in this repo may depend on it. Unset it by hand if not."
  fi
  if [ -n "$(driver_value "$COUNTS_DRIVER_KEY")" ]; then
    echo "note: left $COUNTS_DRIVER_KEY set — with no attribute naming it, a"
    echo "      defined driver never runs. Unset it by hand if you want it gone."
  fi
  echo "note: the recorded rows were left in place — they are the series."
  exit 0
fi

# The derived slot (DERIVED_CRON) is computed above, beside the installed
# schedule it is compared with (#664).
[ -n "$CRON" ] || CRON="$DERIVED_CRON"

# The ledger is append-only, so two appends land on the SAME last line and git
# cannot auto-merge them: a human commit during the measurement makes the push a
# non-fast-forward, and the retry's rebase then halts on a conflict, leaving
# markers in the ledger and the week's row lost. Verified against a real remote.
#
# `merge=union` is the fix, and it must be COMMITTED BEFORE the first concurrent
# run — git resolves the merge using the attributes in the tree being replayed
# onto, so an attribute added after the fact does not rescue the conflict that
# motivated it.

# One attribute plus the two comment lines that introduce it, appended only
# when absent. The heading is guarded on its own first line rather than on the
# attribute: emitting it whenever the attribute was missing left a second copy
# above a lone repaired line, on exactly the partial-repair path this exists
# for (CR finding 4).
append_attr() {
  local attr="$1" note_a="$2" note_b="$3"
  has_attr "$attr" && return 0
  if [ ! -f "$ATTR_FILE" ] || ! grep -qF "$note_a" "$ATTR_FILE"; then
    printf '\n%s\n%s\n' "$note_a" "$note_b" >>"$ATTR_FILE"
  fi
  printf '%s\n' "$attr" >>"$ATTR_FILE"
  echo "wrote .gitattributes: $attr"
}

# An install before #745 wrote the counts note with a bare #237. ensure_attr
# stops at "unchanged" once the three attributes are present, and append_attr
# adds a note only beside a missing attribute, so without this a re-install
# would never reach the old note. Rewritten line for line, where it stands.
migrate_notes() {
  [ -f "$ATTR_FILE" ] || return 0
  local rc=0
  O5="$ATTR_NOTE_5_OLD" O6="$ATTR_NOTE_6_OLD" \
  N5="$ATTR_NOTE_5" N6="$ATTR_NOTE_6" awk '
    # A CRLF checkout matches too, and keeps its ending (skills CR 4269).
    { line = $0; sub(/^[ \t]+/, "", line); cr = sub(/\r$/, "", line) ? "\r" : "" }
    line == ENVIRON["O5"] { print ENVIRON["N5"] cr; n++; next }
    line == ENVIRON["O6"] { print ENVIRON["N6"] cr; n++; next }
    { print }
    END { exit (n ? 0 : 3) }
  ' "$ATTR_FILE" >"$ATTR_FILE.tmp" || rc=$?
  case "$rc" in
    0) mv -f "$ATTR_FILE.tmp" "$ATTR_FILE"
       NOTES_MIGRATED=1
       echo "rewrote .gitattributes: the counts note now cites gregoryfoster/skills#237 (gregoryfoster/skills#745)" ;;
    3) rm -f "$ATTR_FILE.tmp" ;;
    *) rm -f "$ATTR_FILE.tmp"
       echo "ERROR could not rewrite .gitattributes — nothing was changed" >&2
       exit 2 ;;
  esac
}

ensure_attr() {
  # A deliberate ledger change supersedes the old attribute. Leaving it makes
  # .gitattributes accumulate one dead line per reconfiguration and makes
  # --check's output ambiguous about which one is live.
  if [ -n "$INSTALLED_LEDGER" ] && [ "$INSTALLED_LEDGER" != "$LEDGER" ]; then
    stale="$INSTALLED_LEDGER merge=union"
    if [ -f "$ATTR_FILE" ] && grep -qF "$stale" "$ATTR_FILE"; then
      strip_attr "$stale"
      echo "removed superseded .gitattributes line: $stale"
    fi
  fi
  # The pre-#237 counts attribute is superseded the same way — merge=ours on a
  # keyed-row file silently reverts the cadence's fresh measurements. Only the
  # LINE comes out: the heading beside it still introduces the ratio entry.
  # That population is every repo installed between #173 and #237, including
  # the ones whose --check read green.
  if has_attr "$ATTR_COUNTS_STALE"; then
    strip_line "$ATTR_COUNTS_STALE"
    echo "removed superseded .gitattributes line: $ATTR_COUNTS_STALE (gregoryfoster/skills#237)"
  fi
  NOTES_MIGRATED=""
  migrate_notes
  if has_all_attrs; then
    # Not "unchanged" after a rewrite: that is the one line an adopter has to
    # commit, and an agent skimming for `unchanged:` would skip it (skills CR
    # 4268).
    if [ -n "$NOTES_MIGRATED" ]; then
      echo "attributes already present: .gitattributes protects all three staged paths; commit its rewritten note"
    else
      echo "unchanged: .gitattributes already protects all three staged paths"
    fi
    return 0
  fi
  # Append rather than overwrite: the file routinely carries linguist and
  # line-ending rules that are none of this script's business.
  if [ -s "$ATTR_FILE" ] && [ "$(tail -c 1 "$ATTR_FILE" | wc -l)" -eq 0 ]; then
    printf '\n' >>"$ATTR_FILE"
  fi
  # Each block appended only if absent, so a repo that installed before the
  # calibration attributes existed (#173) — or before the counts file left
  # merge=ours (#237) — gains exactly what it is missing rather than a
  # duplicated ledger line beside it.
  append_attr "$ATTR_LINE"   "$ATTR_NOTE_1" "$ATTR_NOTE_2"
  append_attr "$ATTR_RATIO"  "$ATTR_NOTE_3" "$ATTR_NOTE_4"
  append_attr "$ATTR_COUNTS" "$ATTR_NOTE_5" "$ATTR_NOTE_6"
}

# The second half of the calibration guarantee, and the half that cannot be
# committed. ensure_attr puts `merge=ours` in the tree; without this the entry
# is a name for a driver that does not exist and git conflicts as if it were
# absent. #173 set it inside the workflow job, which protected the runner and
# nobody else (#192).
#
# --local, and only when nothing already answers. A repo that resolves `ours`
# through ~/.gitconfig is protected, and writing a local override of somebody's
# deliberate global would be this script exceeding its brief.
# DRIVER_STATE is what ensure_driver DID, and the closing NEXT block reads it
# rather than assuming. Every early return below is a path on which nothing was
# written, and a closing paragraph that says "the setting above" on those paths
# is a tool claiming a change it did not make — the failure this whole backlog
# exists to remove (#199 CR round 2, finding 8).
DRIVER_STATE="unset"

ensure_driver() {
  local ours counts
  ours="$(driver_value "$DRIVER_KEY")"
  counts="$(driver_value "$COUNTS_DRIVER_KEY")"
  if [ -n "$ours" ] && [ -n "$counts" ]; then
    echo "unchanged: $DRIVER_KEY and $COUNTS_DRIVER_KEY are already set"
    DRIVER_STATE="already"
    return 0
  fi
  # Scrubbing GIT_DIR made -C authoritative about WHICH repo. It says nothing
  # about which checkout of that repo, and `--local` from a LINKED WORKTREE
  # writes the shared .git/config of the main checkout — that is what `--local`
  # means without extensions.worktreeConfig, which is unset here and in every
  # consumer that has not deliberately turned it on.
  #
  # So the one remaining way for this write to surprise someone is an agent
  # running the installer inside its own worktree and silently editing the
  # orchestrator's config. That is #189's class exactly, and it cost a batch
  # salvage in #199 — the same batch this guard was written in. Refuse rather
  # than warn: the value is repo-wide, so the operator loses nothing by setting
  # it from the checkout that owns the config, and a warning printed into an
  # agent's scrollback is not read by anyone.
  #
  # A linked worktree has .git as a FILE pointing at the real git dir; the main
  # checkout has it as a directory. Cheapest reliable discriminator there is.
  if [ -f "$ROOT/.git" ]; then
    echo "note: $ROOT is a linked worktree, whose \`git config --local\` writes" >&2
    echo "      the SHARED config of the main checkout. Refusing to set the" >&2
    echo "      merge drivers from here (gregoryfoster/skills#189). The attributes are installed;" >&2
    echo "      run these once in the main checkout:" >&2
    echo "        $DRIVER_FIX" >&2
    echo "        $COUNTS_DRIVER_FIX" >&2
    DRIVER_STATE="worktree"
    return 0
  fi
  # Loud, not tolerant. A config write failing (unwritable .git/config, a repo
  # opened read-only) leaves exactly the state this issue is about — attributes
  # present, driver absent, everything looking installed — and swallowing it
  # would rebuild the false assurance one layer down.
  if [ -z "$ours" ]; then
    git_config --local "$DRIVER_KEY" "$DRIVER_VALUE" || {
      echo "ERROR could not set $DRIVER_KEY in $ROOT — the ratio attribute" >&2
      echo "      this installer just wrote is INERT until it is set:" >&2
      echo "        $DRIVER_FIX" >&2
      exit 4; }
    echo "set git config: $DRIVER_KEY=$DRIVER_VALUE (this clone only)"
  fi
  if [ -z "$counts" ]; then
    git_config --local "$COUNTS_DRIVER_KEY" "$COUNTS_DRIVER_VALUE" || {
      echo "ERROR could not set $COUNTS_DRIVER_KEY in $ROOT — the counts" >&2
      echo "      attribute this installer just wrote is INERT until it is" >&2
      echo "      set:" >&2
      echo "        $COUNTS_DRIVER_FIX" >&2
      exit 4; }
    echo "set git config: $COUNTS_DRIVER_KEY=$COUNTS_DRIVER_VALUE (this clone only)"
  fi
  DRIVER_STATE="set"
}

render_direct() {
  cat <<YAML
name: context-cadence

# Weekly measurement of the agent-context surface (gregoryfoster/skills#118).
# Records one \`baseline\` telemetry row so regrowth, budget adherence and seam
# accrual accumulate as a per-repo series.
#
# It does NOT curate. Curation needs judgement — classify each section, verify
# each claim, decide what relocates where — and that stays agent-triggered,
# prompted by what these rows show. Rationale:
# curating-context/references/cadence.md — and this file annotated step by step:
# curating-context/references/cadence/workflow.md
#
# Generated by install-cadence.sh. Re-run it rather than editing by hand.
#
# REQUIRES the ANTHROPIC_API_KEY repository secret. Without it --exact degrades
# to an offline estimate and record-telemetry.sh refuses the append, so the job
# records NOTHING, silently, every week. The credential is preflighted first.

on:
  schedule:
    - cron: '$CRON'
  workflow_dispatch:

# contents: write because the job appends one JSONL line and pushes it. That is
# append-only telemetry, not code.
permissions:
  contents: write

concurrency:
  group: context-cadence
  cancel-in-progress: false

jobs:
  measure:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    # NOT continue-on-error. A red run here means "this repo is not measuring",
    # which is true and worth seeing — the credential preflight exists to make
    # that failure loud, and continue-on-error would restore the silence at the
    # one level a human actually looks at. Drift is reported as ::warning::
    # below and never fails the job, so red always means the mechanism broke,
    # never that the surface grew.
    steps:
      # submodules: recursive is load-bearing — the skill is vendored under
      # skills-vendor/ and reached through a symlink, which dangles without it.
      # fetch-depth: 0 because the push path rebases when a human commit lands
      # during the measurement, and rebasing on a depth-1 clone lacks the history
      # to replay onto.
      # Never below @v5: v4 targets Node 20, which runners force onto Node 24
      # with a deprecation warning on every run (gregoryfoster/skills#163). A
      # SHA pin, because this job holds the key and write access, and a tag can
      # be moved (gregoryfoster/skills#675). The template's pin is a floor: a
      # re-render keeps an installed SHA pin, or a tag above the template's, so
      # a Dependabot bump survives (gregoryfoster/skills#373).
$CHECKOUT_LINE
        with:
          submodules: recursive
          fetch-depth: 0

      - name: Heal vendored symlinks
        run: '[ ! -x .skills/doctor.sh ] || bash .skills/doctor.sh'

      # One path per script, each probed on its own and exported under its own
      # name: measure-context.sh as MEASURE_CONTEXT_SH, and so on. Never one
      # directory for all of them — a project scripts/ holding only
      # measure-context.sh sent every other script to a directory that lacked it
      # (gregoryfoster/skills#301). A script found nowhere fails this step, by
      # name.
      - name: Resolve the skill scripts
        run: |
          N=curating-context
          for S in measure-context.sh check-seams.sh check-counts.sh record-telemetry.sh merge-token-counts.sh; do SD=
            for d in scripts ".claude/skills/\$N/scripts" "skills/\$N/scripts"; do
              [ -f "\$d/\$S" ] && { SD="\$d"; break; }
            done
            V=\$(printf %s "\$S" | tr 'a-z.-' 'A-Z__')
            echo "\$V=\${SD:?\$S not found in scripts/, .claude/skills/\$N/scripts/, or skills/\$N/scripts/}/\$S" >>"\$GITHUB_ENV"
          done

      # FIRST, not last: without a credential every later step does its work and
      # the append is refused at the end. This asks the endpoint whether it
      # accepts the secret, so a key that authenticates but cannot spend reddens
      # here rather than at the last step (gregoryfoster/skills#271).
      - name: Preflight the credential
        env:
          ANTHROPIC_API_KEY: \${{ secrets.ANTHROPIC_API_KEY }}
        run: bash "\$MEASURE_CONTEXT_SH" --check-credential

      # Exits 3 when there are new seams, which is a finding rather than a
      # failure here — the count goes on the row either way.
      #
      # --base-ledger, NOT --base HEAD. On a clean checkout the policy file at
      # HEAD and the one in the working tree are the same content, so the diff
      # is empty and the one class that needs a base — moved-title — was zero in
      # every scheduled run, in every repo, forever (gregoryfoster/skills#169).
      # The ledger's newest repo_commit is the previous measurement, so the
      # sweep spans the interval since it. With no such row the report SAYS the
      # interval is empty rather than presenting a standing count as a week's
      # accrual.
      - name: Sweep the seams and the counts
        run: |
          # Files of its own (gregoryfoster/skills#526): a fixed /tmp path is
          # shared with every other run on the machine, which can truncate it
          # between two reads.
          SEAMS_OUT=\$(mktemp) COUNTS_OUT=\$(mktemp)
          trap 'rm -f "\$SEAMS_OUT" "\$COUNTS_OUT"' EXIT
          bash "\$CHECK_SEAMS_SH" --base-ledger "$LEDGER" >"\$SEAMS_OUT" 2>&1 || true
          tail -20 "\$SEAMS_OUT"
          SEAMS=\$(sed -n 's/^seams: \([0-9]*\)\$/\1/p' "\$SEAMS_OUT" | tail -1)
          SEAMS_ACKED=\$(sed -n 's/^seams_acked: \([0-9]*\)\$/\1/p' "\$SEAMS_OUT" | tail -1)
          # Same step, same shape (gregoryfoster/skills#258): without it the
          # scheduled row carries a null counts field forever and the class is
          # recorded only by hand-run curations — gregoryfoster/skills#169's
          # shape, one field over.
          bash "\$CHECK_COUNTS_SH" >"\$COUNTS_OUT" 2>&1 || true
          tail -20 "\$COUNTS_OUT"
          COUNTS=\$(sed -n 's/^counts: \([0-9]*\)\$/\1/p' "\$COUNTS_OUT" | tail -1)
          COUNTS_ACKED=\$(sed -n 's/^counts_acked: \([0-9]*\)\$/\1/p' "\$COUNTS_OUT" | tail -1)
          # An empty count is a lost count, not a zero
          # (gregoryfoster/skills#526): fail before GITHUB_ENV rather than
          # record the row with the field missing.
          for kv in "SEAMS=\$SEAMS" "SEAMS_ACKED=\$SEAMS_ACKED" "COUNTS=\$COUNTS" "COUNTS_ACKED=\$COUNTS_ACKED"; do
            [ -n "\${kv#*=}" ] || { echo "::error::no \${kv%%=*} count in the sweep's output"; exit 1; }
          done
          printf '%s\n' "SEAMS=\$SEAMS" "SEAMS_ACKED=\$SEAMS_ACKED" "COUNTS=\$COUNTS" "COUNTS_ACKED=\$COUNTS_ACKED" >>"\$GITHUB_ENV"

      # Measured ONCE — the drift report below reads this file rather than
      # re-running --exact, which would disagree with the row just recorded.
      - name: Measure and record
        env:
          ANTHROPIC_API_KEY: \${{ secrets.ANTHROPIC_API_KEY }}
        run: |
          bash "\$MEASURE_CONTEXT_SH" --exact >/tmp/ctx.json
          bash "\$RECORD_TELEMETRY_SH" --baseline=scheduled \\
              --ledger "$LEDGER" \\
              \${SEAMS:+--seams "\$SEAMS"} \${SEAMS_ACKED:+--seams-acked "\$SEAMS_ACKED"} \\
              \${COUNTS:+--counts "\$COUNTS"} \${COUNTS_ACKED:+--counts-acked "\$COUNTS_ACKED"} \\
              --print-trend </tmp/ctx.json

      - name: Commit the row
        run: |
          git config user.name  "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          # Neither merge driver is a git built-in and the runner is a fresh
          # clone, so without these two lines the .gitattributes entries are
          # inert and the calibration files conflict as if unprotected
          # (gregoryfoster/skills#192). \`true\` keeps the branch's ratio; the
          # next --exact recomputes (gregoryfoster/skills#173).
          git config merge.ours.driver true
          # The counts file merges per row (gregoryfoster/skills#237): a
          # collision keeps, per path, the row whose bytes match the file in the
          # tree.
          git config $COUNTS_DRIVER_KEY "bash \\"\$MERGE_TOKEN_COUNTS_SH\\" %O %A %B %P"
          # Staged separately, and the row is NOT tolerant of failure. One
          # \`git add\` over both paths stages NOTHING when either is missing —
          # it exits 128 on the unmatched pathspec — so \`|| true\` turned a
          # missing ratio file into "no new row" and discarded the measurement
          # silently, which is the failure this whole job exists to prevent.
          git add -- "$LEDGER"
          if [ -f .skills/context-token-ratio ]; then
            git add -- .skills/context-token-ratio
          fi
          # The per-file calibration the same --exact run refreshes
          # (gregoryfoster/skills#145). Unstaged it would be recomputed and
          # discarded every week, and the estimators between runs would stay on
          # the repo-wide ratio forever — a feature that writes a file nobody
          # ever commits is a feature that does not exist.
          if [ -f .skills/context-token-counts ]; then
            git add -- .skills/context-token-counts
          fi
          if git diff --cached --quiet; then
            echo "no new row — nothing to commit"
            exit 0
          fi
          git commit -m "chore: weekly context measurement"
          # A human push landing during the measurement makes this a
          # non-fast-forward. The ledger is append-only JSONL, so rebasing is
          # safe by construction; without it the week's row is simply lost.
          # GITHUB_REF_NAME is authoritative; git branch --show-current is
          # empty on a detached HEAD and \`git push origin ""\` fails opaquely.
          BRANCH="\${GITHUB_REF_NAME:-\$(git branch --show-current)}"
          # --- push ---
          for attempt in 1 2 3; do
            git push origin "HEAD:\$BRANCH" && exit 0
            echo "push rejected (attempt \$attempt) — rebasing onto origin/\$BRANCH"
            # A failing rebase is fatal and must SAY so. As a bare command under
            # bash -e it killed the step before this loop could retry or reach
            # the error line below, making "3 attempts" really one.
            git pull --rebase --autostash origin "\$BRANCH" || {
              echo "::error::rebase onto origin/\$BRANCH failed — the row was not pushed."
              # Name the file that actually conflicted rather than asserting it
              # was the ledger. Blaming a ledger attribute that is present and
              # correct sent the reader to the one file that was protected,
              # while the calibration files were the unprotected ones
              # (gregoryfoster/skills#173).
              #
              # \\\\\` — escaped for BOTH layers. A single \\\` renders a live
              # backtick into the workflow, where bash runs the attribute line
              # as a command and the substitution eats the very filename this
              # message exists to name (gregoryfoster/skills#171). The seams
              # ::warning:: below has always had this right; this line did not.
              git diff --name-only --diff-filter=U | sed 's/^/::error::  conflicted: /'
              echo "::error::Re-run install-cadence.sh, then confirm with --check that"
              echo "::error::every staged path carries a merge attribute:"
              echo "::error::  \\\`$ATTR_LINE\\\`"
              echo "::error::  \\\`$ATTR_RATIO\\\`"
              echo "::error::  \\\`$ATTR_COUNTS\\\`"
              exit 1
            }
          done
          echo "::error::could not push the measurement row after 3 attempts"
          exit 1

      # always(), so a failed push does not swallow the warnings. Those are the
      # only output a human reads, and losing them on exactly the runs that went
      # wrong inverts the intent.
      - name: Report drift
        if: always()
        run: |
          # always() makes this reachable when the measurement never ran — the
          # missing-credential case, which is exactly the failure this design
          # exists to make legible. A FileNotFoundError stacked on top of the
          # real preflight error helps nobody.
          if [ ! -f /tmp/ctx.json ]; then
            echo "no measurement was taken — see the failing step above"
            exit 0
          fi
          python3 - /tmp/ctx.json <<'PY'
          import json, sys

          d = json.load(open(sys.argv[1]))
          # Every live doc, not the policy file alone. Both tiers, and why the
          # second is quieter: cadence.md (gregoryfoster/skills#273).
          rows = [r for r in [d["policy"], *(d.get("docs") or [])]
                  if isinstance(r, dict) and r.get("budget")
                  and isinstance(r.get("tokens"), int)]


          def num(r):
              # A precise count is a claim an ESTIMATED row cannot make; the
              # number is marked, not the row dropped
              # (gregoryfoster/skills#123).
              s = r.get("tokens_source")
              if s == "exact":
                  return str(r["tokens"]), ""
              return "~%s" % r["tokens"], f" — an estimate ({s or 'source unstated'}), not a count"


          # Breaches first, then approaches, at different levels on purpose.
          for r in rows:
              if r.get("over_budget"):
                  n, est = num(r)
                  print(f"::warning::{r['path']} is {n} tokens against a {r['budget']} "
                        f"budget{est}. Run \`curate context\` in this repo.")
          for r in rows:
              if r.get("near_budget"):
                  n, est = num(r)
                  print(f"::notice::{r['path']} is approaching its budget: {n} tokens of "
                        f"{r['budget']}, {r['budget'] - r['tokens']} left{est}. Not over — "
                        f"the cheap moment to decide where the next section goes.")
          # Older scripts than this workflow; every key read below the filter
          # is filtered on, so no row can raise past it.
          skipped = 1 + len(d.get("docs") or []) - len(rows)
          if skipped:
              print(f"::warning::{skipped} measured row(s) carry no budget or token count, "
                    f"so their budget position went unreported — the measuring scripts are "
                    f"older than this workflow. Re-run install-cadence.sh.")
          PY
          if [ "\${COUNTS:-0}" -gt 0 ]; then
            echo "::warning::\$COUNTS unjudged count(s) or over-long index line(s). Run \\\`curate context\\\`."
          fi
          if [ "\${SEAMS:-0}" -gt 0 ]; then
            echo "::warning::\$SEAMS unacknowledged cross-reference seam(s). Run \\\`curate context\\\`."
          fi

      # The ledger merges with merge=union, so a curation branch that merged or
      # rebased this branch in while it was open can land a row between two
      # others — cleanly, with nothing to signal it — and the later row's deltas
      # then describe a row that is no longer before it
      # (gregoryfoster/skills#325). Three of the first cohort's thirteen ledgers
      # had one. --dry-run only: this job appends and never rewrites, so the
      # repair is a commit for whoever reads the warning. Its stdout is empty on
      # a clean ledger. always(), like the drift report, so a failed push does
      # not hide it.
      - name: Check the recorded deltas
        if: always()
        run: |
          if [ -z "\${RECORD_TELEMETRY_SH:-}" ]; then
            echo "the skill scripts were not resolved — see the failing step above"
            exit 0
          fi
          # --repair reads origin/HEAD, which checkout does not set. Tolerated:
          # without it --repair says so itself, and still checks the deltas.
          git remote set-head origin --auto >/dev/null 2>&1 || true
          bash "\$RECORD_TELEMETRY_SH" --repair --dry-run --ledger "$LEDGER" >/tmp/deltas.jsonl
          if [ -s /tmp/deltas.jsonl ]; then
            echo "::warning::\$(wc -l </tmp/deltas.jsonl | tr -d ' ') correction(s) to $LEDGER — recorded deltas that disagree with the row now before them, usually after a curation branch merged or rebased this one in. On a branch, run \\\`record-telemetry.sh --repair\\\` and commit it on its own."
            cat /tmp/deltas.jsonl
          fi
YAML
}

# --- merge_mode pr (#560) ---------------------------------------------------
#
# A repo whose .skills/merge_mode says `pr` gets the workflow above plus five
# insertions, and nothing in it removed or rewritten. `direct` or absent gets
# render_direct's bytes untouched: the decision on #560 is "today's behaviour,
# byte for byte", and this split keeps it by construction rather than by care.
# Widening the token for every consumer instead would have put
# `pull-requests: write` into every direct repo's workflow.
#
# Quoted heredocs, so nothing below is escaped for this script: what is
# written is what runs. Each is spliced in after one anchor line of the
# direct render, and add_pr_mode refuses a render that misses an anchor.

# What GitHub does with the runs of a PR this job opens, what the job does
# about it, and how a human starts them if that fails: the PR body says it and
# the pr note below folds it, so the two can't drift (#751). Measured on three
# cohort repos: the runs are created and held, not absent, and an unapproved
# one ends red. Measured on a scratch repo (#803): the job's own approval
# starts them. Spliced into `--body "…"` on the runner, so it carries no
# quote, `$`, backtick or backslash.
HELD_RUNS="A PR opened with GITHUB_TOKEN gets its pull_request runs, but GitHub holds them for a maintainer's approval (action_required, no jobs). Unapproved, they expire as failure when the PR closes, whether it merges or is closed to reopen. This workflow approves the held runs on each commit it pushes here, so they run as on any PR; a refused approval fails the workflow's run. A green start-checks job doesn't prove that checks started: it also passes when no held run appears within a minute, so read the PR's own checks. If a check still waits for approval, a human starts it: approve the held runs, push to the branch (merge the default branch in), or close and reopen the PR."

pr_permissions() {
  cat <<'YAML'
  # pull-requests: write because .skills/merge_mode said `pr` when this was
  # rendered (gregoryfoster/skills#560): the row goes to one standing PR, not
  # the default branch.
  pull-requests: write
YAML
}

pr_read_step() {
  cat <<'YAML'

      # .skills/merge_mode (gregoryfoster/skills#342), read from this checkout
      # with merge-mode.sh's grammar: one word, blank lines and whole-line `#`
      # comments ignored. Inline because a consumer need not vendor
      # shipping-work, which ships that script. Absent is `direct`. Present but
      # unusable fails HERE, before the credential is spent, and is never read
      # as `direct` (gregoryfoster/skills#560).
      - name: Read the merge mode
        run: |
          K=.skills/merge_mode
          R="write one word, 'pr' or 'direct', or delete the file for the default ('direct')"
          M=direct
          if [ -e "$K" ] || [ -L "$K" ]; then
            { [ -f "$K" ] && [ -r "$K" ]; } || { echo "::error::$K is present but not a readable file: $R"; exit 2; }
            M='' N=0
            while IFS= read -r L || [ -n "$L" ]; do
              L=${L%$'\r'}
              read -r -a W <<<"$L"
              [ "${#W[@]}" -gt 0 ] || continue
              case ${W[0]} in \#*) continue ;; esac
              N=$((N + ${#W[@]})) M=${W[0]}
            done <"$K"
            [ "$N" -gt 0 ] || { echo "::error::$K names no mode: $R"; exit 2; }
            [ "$N" -eq 1 ] || { echo "::error::$K has $N words; it takes one: $R"; exit 2; }
            case $M in
              pr | direct) ;;
              *) echo "::error::$K says '$M', which is not a merge mode: $R"; exit 2 ;;
            esac
          fi
          echo "merge mode: $M"
          echo "MERGE_MODE=$M" >>"$GITHUB_ENV"

      # merge_mode pr (gregoryfoster/skills#683): the PR path merges the
      # measurement branch into the branch the run is on and pushes the result
      # to that branch, and a dispatch can name any branch. Run on feature/x,
      # the row's parents carried feature/x's commits into the open measurement
      # PR into the default branch, unreviewed, under a bot's title. So a pr run
      # stops here, before the credential is spent, unless it is on the default
      # branch. That is read from origin, not the event, so a schedule and a
      # dispatch read it alike, and unread is a refusal. It binds this file as
      # rendered: a branch that edits its own workflow is past it, as anyone
      # with write access already is. `direct` is not held: its row lands on the
      # dispatched branch itself, reviewed in that branch's own PR. The full
      # GITHUB_REF, not GITHUB_REF_NAME (skills CR 2565): a dispatch on a tag
      # named like the default branch has the same short name. Without it (a run
      # outside Actions) the checked-out branch answers.
      - name: Hold the run to the default branch
        run: |
          [ "${MERGE_MODE:-}" = pr ] || { echo "merge mode ${MERGE_MODE:-unset}: the row goes to the branch the run is on"; exit 0; }
          HEAD_REF=$(git ls-remote --symref origin HEAD) || HEAD_REF=''
          DEFAULT=$(awk '$1 == "ref:" && $3 == "HEAD" { sub("^refs/heads/", "", $2); print $2; exit }' <<<"$HEAD_REF")
          if [ -z "$DEFAULT" ]; then
            echo "::error::could not read origin's default branch, so whether this run is on it is unknown — nothing was measured."
            exit 1
          fi
          if [ -n "${GITHUB_REF:-}" ]; then
            ON=$GITHUB_REF WANT=refs/heads/$DEFAULT
          else
            ON=$(git branch --show-current) WANT=$DEFAULT
          fi
          if [ "$ON" != "$WANT" ]; then
            echo "::error::this run is on ${ON:-a detached HEAD}, not the default branch $DEFAULT. In pr mode a run merges the measurement branch into the branch it is on and pushes the result, so that branch's commits would reach the measurement PR into $DEFAULT unreviewed (gregoryfoster/skills#683). Nothing was measured: dispatch the workflow on $DEFAULT."
            exit 1
          fi
          echo "on $DEFAULT, the default branch"
YAML
}

# Which measurement PR the branch belongs to (#683): written once here and
# rendered into the take-in step and the commit step, indented to each. Both
# decide, because a PR can merge between them; two copies could drift into
# choosing different PRs. The caller sets BRANCH and LOST (what a failure
# costs). Blank lines stay unindented: trailing spaces in a YAML block.
pr_discover() {
  sed "/./s/^/$1/" <<'SH'
# >>> which measurement PR (gregoryfoster/skills#683)
# Every PR from the branch, any state, and only this repo's: --head matches
# a branch name, a fork's included. gh failing is not "none". KEEP when the
# branch carries rows no finished PR took: an open PR's, or a run's whose PR
# was never opened. An open PR always wins: one closed and another opened
# from the same head leaves a finished PR at the tip of an open one's rows.
PR_BRANCH=context/weekly-measurement
PRS=$(gh pr list --head "$PR_BRANCH" --base "$BRANCH" --state all --json number,state,headRefOid,isCrossRepository --jq '.[] | select(.isCrossRepository | not) | "\(.number) \(.state) \(.headRefOid)"') || {
  echo "::error::gh pr list failed, so which measurement PR is open is unknown — $LOST."
  exit 1; }
REMOTE=$(git ls-remote origin "refs/heads/$PR_BRANCH") || {
  echo "::error::could not read $PR_BRANCH from origin — $LOST."
  exit 1; }
TIP=${REMOTE%%[[:space:]]*}
OPEN='' ENDED='' KEEP=''
while read -r N S OID; do
  [ -n "$N" ] || continue
  if [ "$S" = OPEN ]; then
    OPEN=${OPEN:-$N}
  elif [ -n "$TIP" ] && [ "$OID" = "$TIP" ]; then
    ENDED=$N
  fi
done <<<"$PRS"
if [ -n "$TIP" ] && { [ -n "$OPEN" ] || [ -z "$ENDED" ]; }; then
  KEEP=1
fi
# <<< which measurement PR
SH
}

# The start-checks job (#803), appended to a pr render after the measure job.
# Measured on a scratch repo with a required check: a workflow_dispatch run of
# the CI on the branch never satisfied it, whoever dispatched it, while the
# workflow approving its own push's held run with GITHUB_TOKEN (201) ran the
# real pull_request run, and the PR read CLEAN and merged, for a new PR and
# for a later push to it; so did this job's script, rendered. Held runs
# appeared 7-8 s after each push. A held run can't be cancelled (it is
# already completed), and needn't be: an approved one ends green.
#
# Its own job, with actions: write and nothing else (skills CR 5066): that
# token can approve any held run, a fork's included, and dispatch workflows,
# which run with their own secrets. In the measure job it would sit in the
# checkout's git config beside the key and every vendored script.
pr_start_checks_job() {
  cat <<'YAML'

  # merge_mode pr (gregoryfoster/skills#803): GitHub holds the pull_request
  # runs of a push made with GITHUB_TOKEN for a maintainer's approval, and only
  # a pull_request run satisfies a required check: a workflow_dispatch run of
  # the same CI on the branch never did. So this job approves the runs held on
  # the commit the measure job pushed. No checkout and no secret: its token's
  # one permission may approve and start runs, so nothing else runs beside it.
  start-checks:
    needs: measure
    # A step after the push can fail the measure job, and an if: with no status
    # function would then skip this one: the PR would stay held behind a red run
    # that doesn't mention it (gregoryfoster/skills#865). pushed is written only
    # once the row is on the PR.
    if: ${{ !cancelled() && needs.measure.outputs.pushed != '' }}
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      actions: write
    steps:
      # GitHub creates the held runs seconds after the push, one per
      # pull_request workflow, so the listing is polled for a whole minute and
      # each new one approved. Only that push's runs, from this repo: required
      # checks read the head, so a run held on an older commit is stale, and a
      # fork's is not this job's to start. A listing that fails is tried again
      # next poll; an approval refused twice fails the run, since the PR stays
      # blocked until a human acts, unless the run was started meanwhile.
      - name: Start the measurement PR's checks
        env:
          GH_TOKEN: ${{ github.token }}
          PUSHED: ${{ needs.measure.outputs.pushed }}
        run: |
          PR_BRANCH=context/weekly-measurement
          HELP="if a check on the PR waits for approval, approve the held runs, push to $PR_BRANCH, or close and reopen the PR"
          [ -n "${GITHUB_REPOSITORY:-}" ] || {
            echo "::error::GITHUB_REPOSITORY is unset, so the runs held on ${PUSHED:0:12} could not be listed. The row is on $PR_BRANCH; $HELP."
            exit 1; }
          RUNS="repos/$GITHUB_REPOSITORY/actions/runs"
          DONE='' LISTED=''
          for _ in 1 2 3 4 5 6 7 8 9 10 11 12; do
            sleep 5
            HELD=$(gh api "$RUNS?head_sha=$PUSHED&event=pull_request&status=action_required&per_page=100" \
              --jq ".workflow_runs[] | select(.head_repository.full_name == \"$GITHUB_REPOSITORY\") | .id") || {
              echo "::warning::could not list the runs held on ${PUSHED:0:12}; trying again."
              continue; }
            LISTED=1
            for ID in $HELD; do
              case " $DONE " in *" $ID "*) continue ;; esac
              if gh api -X POST "$RUNS/$ID/approve" >/dev/null; then
                echo "approved held run $ID"
              else
                sleep 2
                STATE=$(gh api "$RUNS/$ID" --jq '.conclusion // .status') || STATE=''
                if [ -n "$STATE" ] && [ "$STATE" != action_required ]; then
                  echo "held run $ID is $STATE now: it was started meanwhile"
                elif gh api -X POST "$RUNS/$ID/approve" >/dev/null; then
                  echo "approved held run $ID, at the second try"
                else
                  echo "::error::approving held run $ID on ${PUSHED:0:12} was refused twice (gh's error is above); this job needs actions: write. The row is on $PR_BRANCH; $HELP."
                  exit 1
                fi
              fi
              DONE="$DONE $ID"
            done
          done
          if [ -z "$LISTED" ]; then
            echo "::error::no listing of the runs held on ${PUSHED:0:12} succeeded in a minute, so none was approved. The row is on $PR_BRANCH; $HELP."
            exit 1
          fi
          if [ -z "$DONE" ]; then
            echo "::notice::no pull_request run was held on ${PUSHED:0:12} within a minute: this repo may run none on $PR_BRANCH. If one shows up later, $HELP."
          fi
YAML
}

pr_take_step() {
  cat <<'YAML'

      # merge_mode pr (gregoryfoster/skills#560): the checkout is the default
      # branch, whose ledger lacks the rows still on context/weekly-measurement.
      # Measured there, a row took its deltas, and the seam sweep its
      # --base-ledger interval, from the last MERGED row: the delta check warned
      # on every run while the PR stayed open, and the merge landed those
      # deltas. So when the push below would keep the branch, it is merged in
      # before the sweep. --no-commit: HEAD stays the default branch's tip, so
      # the row's repo_commit is a commit that branch keeps, and the commit step
      # records the merge with the row. Which PR is decided as the push decides
      # it, and the push decides again: a PR can merge mid-run. What was taken
      # in goes to the commit step as TAKEN and TAKEN_PR
      # (gregoryfoster/skills#683).
      - name: Take in the measurement PR's rows
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          [ "${MERGE_MODE:-}" = pr ] || { echo "merge mode ${MERGE_MODE:-unset}: no PR's rows to take in"; exit 0; }
          BRANCH="${GITHUB_REF_NAME:-$(git branch --show-current)}"
          LOST="nothing was measured"
YAML
  pr_discover "          "
  cat <<'YAML'
          if [ -n "$KEEP" ]; then
            # The commit step sets these too; the merge needs them now.
            git config user.name  "github-actions[bot]"
            git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
            git config merge.ours.driver true
            git config merge.context-counts.driver "bash \"$MERGE_TOKEN_COUNTS_SH\" %O %A %B %P"
            { git fetch -q origin "+refs/heads/$PR_BRANCH:refs/remotes/origin/$PR_BRANCH" \
              && git merge -q --no-commit --no-ff "$TIP"; } || {
              echo "::error::could not merge $PR_BRANCH in — nothing was measured."
              git diff --name-only --diff-filter=U | sed 's/^/::error::  conflicted: /'
              exit 1; }
            { echo "TAKEN=$TIP"; echo "TAKEN_PR=$OPEN"; } >>"$GITHUB_ENV"
            echo "measuring after the rows on $PR_BRANCH${OPEN:+ (PR #$OPEN)}"
          else
            echo "no rows on $PR_BRANCH to take in: the row is measured after $BRANCH's"
          fi
YAML
}

pr_commit_env() {
  cat <<'YAML'
        id: commit
        env:
          GH_TOKEN: ${{ github.token }}
YAML
}

# The commit the push path pushed, for the start-checks job (#803). Empty when
# the run pushed nothing to the PR (merge mode direct at run time), which
# skips that job.
pr_outputs() {
  cat <<'YAML'
    outputs:
      pushed: ${{ steps.commit.outputs.pushed }}
YAML
}

pr_push_block() {
  cat <<'YAML'
          # merge_mode pr (gregoryfoster/skills#560): the row goes to ONE
          # standing PR from context/weekly-measurement, never straight to
          # $BRANCH, which a PR-only ruleset refuses. Annotated in
          # curating-context's references/cadence/pr-mode.md. `direct` falls
          # through to the loop below.
          case "${MERGE_MODE:-}" in
            direct) ;;
            pr)
              LOST="the row was not pushed"
              ROW=$(git rev-parse HEAD)
YAML
  pr_discover "              "
  cat <<'YAML'
              # An OPEN the branch wasn't kept for is stale (skills CR 2575): gh
              # pr list runs before ls-remote, and a PR merged with its branch
              # deleted between the two left OPEN set and no branch. Deleting a
              # PR's head branch closes it, so the restart path opens a PR
              # rather than reporting "updated" on one that ended.
              [ -n "$KEEP" ] || OPEN=''
              # The take-in step merged a tip in (TAKEN) because the branch was
              # to be kept. Not kept now, its PR merged or closed mid-run
              # (gregoryfoster/skills#683), and ROW has that tip as a parent:
              # restarted at ROW, the branch reopens those rows in a new PR
              # whose merge base is the old default tip, showing its merged rows
              # again. Rebuilding the row on the new tip means replaying the
              # calibration files' merge too, so the row is refused instead, and
              # a fresh run measures after them. Not GitHub's "Re-run jobs"
              # (skills CR 2564): it reuses GITHUB_SHA, so checkout gives it the
              # commit from before the merge again. Unless the PR merged with a
              # merge commit (skills CR 2567): then the tip is in $BRANCH's
              # history, so a PR from the row can't show its rows again, and the
              # restart below is right. A fetch that fails can't say so, and
              # refuses. The row is merged INTO $BRANCH's new tip first
              # (skills CR 2571, skills CR 2574): the row's other parent is this
              # run's checkout, which the taken-in tip lacks whenever $BRANCH
              # moved between runs, and two merge bases put the merged rows back
              # in the PR's diff. Into, not from: as on the keep-the-branch
              # path, merge=union then writes $BRANCH's rows first, so one that
              # landed mid-run stays before this one. With HEAD on $BRANCH,
              # merge=ours keeps $BRANCH's ratio file, a trade that path already
              # accepts: the next --exact recomputes it
              # (gregoryfoster/skills#173).
              if [ -n "${TAKEN:-}" ] && [ -z "$KEEP" ]; then
                ENDED_WHAT=${TAKEN_PR:+PR #$TAKEN_PR}
                if git fetch -q origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH" \
                  && git merge-base --is-ancestor "$TAKEN" "origin/$BRANCH"; then
                  echo "${ENDED_WHAT:-$PR_BRANCH} merged into $BRANCH during this run, its rows with it: the branch restarts at this row"
                  { git checkout -q --detach "origin/$BRANCH" \
                    && git merge -q --no-edit -m "chore: weekly context measurement" "$ROW"; } || {
                    echo "::error::merging the row into $BRANCH's new tip failed — the row was not pushed."
                    git diff --name-only --diff-filter=U | sed 's/^/::error::  conflicted: /'
                    exit 1; }
                else
                  echo "::error::${ENDED_WHAT:-$PR_BRANCH} ended during this run (merged, closed or deleted), after its rows were taken in at ${TAKEN:0:12}. Pushed now, this row would reopen them in a new PR. The row was not pushed: dispatch the workflow again (gh workflow run context-cadence.yml) or let the next scheduled run measure after them, not Re-run jobs, which reuses this run's commit, from before the merge."
                  exit 1
                fi
              fi
              if [ -n "$KEEP" ]; then
                # The branch carries rows no finished PR took: an open PR's, or
                # a run's whose PR was never opened. Merge the row INTO it, so
                # those rows stay first and in order and $BRANCH comes in with
                # the row: the PR never conflicts with the branch it targets.
                # The take-in step merged this tip in before the measurement,
                # so unless the branch moved since, this is a fast-forward.
                { git fetch -q origin "+refs/heads/$PR_BRANCH:refs/remotes/origin/$PR_BRANCH" \
                  && git checkout -q --detach "$TIP"; } || {
                  echo "::error::could not check out $PR_BRANCH — the row was not pushed."
                  exit 1; }
                git merge -q --no-edit -m "chore: weekly context measurement" "$ROW" || {
                  echo "::error::merging the row into $PR_BRANCH failed — the row was not pushed."
                  git diff --name-only --diff-filter=U | sed 's/^/::error::  conflicted: /'
                  exit 1; }
              fi
              # Otherwise the branch restarts at $BRANCH plus this row: it is
              # absent, or no PR is open and its tip was a finished PR's head,
              # merged (its rows are on $BRANCH; a squash would carry them
              # twice) or closed.
              #
              # The lease is the tip read above; empty means "must not exist".
              # A refusal is reported once and never retried: it is a rule or a
              # concurrent push, and rebasing answers neither.
              PUSH_OUT=$(mktemp)
              if ! git push --force-with-lease="refs/heads/$PR_BRANCH:$TIP" origin "HEAD:refs/heads/$PR_BRANCH" >"$PUSH_OUT" 2>&1; then
                cat "$PUSH_OUT"
                echo "::error::push to $PR_BRANCH refused — the row was not pushed."
                if grep -qE 'GH013|protected branch' "$PUSH_OUT"; then
                  echo "::error::A ruleset or branch protection covers $PR_BRANCH too. Exempt it: this job only opens a PR from it."
                fi
                exit 1
              fi
              cat "$PUSH_OUT"
              if [ -n "$OPEN" ]; then
                echo "updated PR #$OPEN with this run's row"
              else
                # GitHub holds this PR's pull_request runs for a maintainer's
                # approval (gregoryfoster/skills#751): the body says what this
                # job does about it, below, and how a human starts them.
                CREATE_ERR=$(mktemp)
                if ! gh pr create --base "$BRANCH" --head "$PR_BRANCH" \
                  --title "chore: weekly context measurement" \
YAML
  printf '                  --body "%s" \\\n' \
    "Opened by the context-cadence workflow, because .skills/merge_mode is pr. Each run appends its row to this branch while this PR is open. $HELD_RUNS"
  cat <<'YAML'
                  2>"$CREATE_ERR"; then
                  cat "$CREATE_ERR"
                  echo "::error::the row is on $PR_BRANCH, but no PR was opened for it. The next run keeps it and tries again."
                  if grep -q 'not permitted to create or approve pull requests' "$CREATE_ERR"; then
                    echo "::error::Turn on Settings > Actions > General > Workflow permissions > \"Allow GitHub Actions to create and approve pull requests\" (an organization can hold it off at its own level), then re-run this workflow."
                  fi
                  exit 1
                fi
              fi
              # The start-checks job approves the runs GitHub holds on this
              # push (gregoryfoster/skills#803), in a job of its own, so the
              # token that may approve and dispatch runs never meets the
              # checkout, the vendored scripts or the key.
              echo "pushed=$(git rev-parse HEAD)" >>"$GITHUB_OUTPUT"
              exit 0
              ;;
            *)
              echo "::error::no merge mode (MERGE_MODE='${MERGE_MODE:-}'): the Read the merge mode step did not run — the row was not pushed."
              exit 1
              ;;
          esac
YAML
}

# Splices the six fragments above into the direct render, each after its
# anchor line. Every anchor must be met exactly once: a template edit that
# moved one would otherwise render a pr workflow missing a piece, silently.
add_pr_mode() {
  local line met=""
  while IFS= read -r line || [ -n "$line" ]; do
    printf '%s\n' "$line"
    case "$line" in
      "  contents: write") pr_permissions; met="$met p" ;;
      "    timeout-minutes: 10") pr_outputs; met="$met o" ;;
      "        run: '[ ! -x .skills/doctor.sh ] || bash .skills/doctor.sh'") pr_read_step; met="$met r" ;;
      "        run: bash \"\$MEASURE_CONTEXT_SH\" --check-credential") pr_take_step; met="$met t" ;;
      "      - name: Commit the row") pr_commit_env; met="$met e" ;;
      "          # --- push ---") pr_push_block; met="$met b" ;;
    esac
  done
  [ "$met" = " p o r t e b" ] || {
    echo "ERROR the pr render met its anchors as '$met', not ' p o r t e b': the template moved under it" >&2
    return 1; }
  pr_start_checks_job
}

render() {
  if [ "$RENDER_MODE" != pr ]; then
    render_direct
    return
  fi
  local out
  out="$(render_direct | add_pr_mode)" || return 1
  printf '%s\n' "$out"
}

# --merge-mode the knob disagrees with renders, and says so (#674): on the
# knob-flip branch the disagreement is the expected case, not an error. An
# unusable knob is not refused under the flag: the refusal below exists so an
# unreadable knob is never read as `direct`, and with the flag nothing is
# read from it. It is still named, with what the job does with it (CR 2570).
# stderr, so --print's stdout stays the workflow.
if [ -n "$MERGE_MODE_ARG" ] && [ "$KNOB_AGREES" = 0 ] && [ -z "${INSTALL_CADENCE_QUIET_FLAG:-}" ]; then
  {
    echo "note: rendering for --merge-mode $MERGE_MODE_ARG; the primary checkout's"
    echo "      .skills/merge_mode reads $KNOB_READS."
    flag_knob_note | sed 's/^/      /'
  } >&2
fi

# An unusable knob renders nothing and writes nothing. Here, after --check and
# --uninstall, which never render: neither needs the knob to do its job.
if [ "$KNOB_MODE" = "unusable" ] && [ -z "$MERGE_MODE_ARG" ]; then
  echo "ERROR $KNOB_ERR" >&2
  echo "      Nothing was rendered or written (gregoryfoster/skills#560)." >&2
  exit 5
fi

if [ "$MODE" = "print" ]; then
  render
  exit 0
fi

# Rendered once up front: a failing render must not leave the redirect below
# holding a truncated workflow.
render >/dev/null
mkdir -p "$(dirname "$WF")"
if [ -f "$WF" ] && render | cmp -s - "$WF"; then
  echo "unchanged: $WF_PATH is already current (schedule: $CRON)"
else
  EXISTED=no
  [ -f "$WF" ] && EXISTED=yes
  render >"$WF"
  if [ "$EXISTED" = yes ]; then
    echo "updated: $WF_PATH (schedule: $CRON)"
  else
    echo "installed: $WF_PATH (schedule: $CRON)"
  fi
fi
# Said only when it changes something a reader would want to know: a kept
# schedule equal to today's derived slot is the ordinary case (#664).
case "$CRON_SRC" in
  kept)
    if [ "$CRON" != "$DERIVED_CRON" ]; then
      echo "kept: schedule '$CRON', the installed one; the derived slot is" \
           "'$DERIVED_CRON' (--cron derived moves to it) (gregoryfoster/skills#664)"
    fi ;;
  unread)
    echo "replaced: schedule $(quote_cron "$INSTALLED_CRON") (not five fields) with the derived" \
         "'$CRON' — restore it with --cron if it was deliberate (gregoryfoster/skills#664)" >&2 ;;
esac
case "$CHECKOUT_PIN" in
  sha|newer) echo "kept: actions/checkout@$INSTALLED_CHECKOUT_REF, the installed pin (gregoryfoster/skills#373)" ;;
  tag|older)
    echo "pinned: actions/checkout@$INSTALLED_CHECKOUT_REF to the template's SHA," \
         "$TEMPLATE_CHECKOUT_SHOWN: a tag can be moved (gregoryfoster/skills#675)"
    if [ -n "$CHECKOUT_TAG_FLOATS" ]; then
      echo "        @$INSTALLED_CHECKOUT_REF ran its newest release, so the pin may be older" \
           "than what it runs now, until Dependabot or the next skills bump moves it"
    fi ;;
  unread)    echo "replaced: actions/checkout@$INSTALLED_CHECKOUT_REF with the template's" \
                  "$TEMPLATE_CHECKOUT_SHOWN — restore it if it was deliberate (gregoryfoster/skills#373)" >&2 ;;
esac
# NOT inside the else. The installer's contract is two artifacts, and an early
# exit on "the workflow is current" skipped this entirely — so every repo that
# adopted before the merge attribute existed re-ran the installer, was told
# "unchanged", and stayed one race away from losing a row. That is exactly the
# population --check tells to re-run.
ensure_attr
# Also NOT inside the else, for the same reason and one more: this is the only
# artifact of the three that a `git pull` can never deliver, so every clone of
# an already-installed repo arrives needing it.
ensure_driver

# The closing text describes what happened, not what usually happens. Written
# unconditionally it told a worktree run that the setting "above" was made and
# is clone-local, on the one path where ensure_driver deliberately wrote
# nothing (#199 CR round 2, finding 8).
case "$DRIVER_STATE" in
  set|already)
    DRIVER_NOTE="The merge drivers above CANNOT be committed — git config is not
versioned. They are set in this clone only, so every other checkout of this
repo needs them once, or the calibration attributes are inert:
  $DRIVER_FIX
  $COUNTS_DRIVER_FIX" ;;
  worktree)
    DRIVER_NOTE="The merge drivers were NOT set — this is a linked worktree, and
its \`git config --local\` writes the main checkout's shared config. Until they
are set there, the calibration attributes this installer wrote are inert:
  (in the main checkout)  $DRIVER_FIX
  (in the main checkout)  $COUNTS_DRIVER_FIX" ;;
  *)
    DRIVER_NOTE="The merge drivers were NOT set, so the calibration attributes
this installer wrote are inert until they are:
  $DRIVER_FIX
  $COUNTS_DRIVER_FIX" ;;
esac

PR_NOTE=""
if [ "$RENDER_MODE" = "pr" ]; then
  PR_NOTE="
pr mode (.skills/merge_mode): each run pushes context/weekly-measurement and
opens or updates one PR instead of pushing to the default branch. GitHub must
let it open that PR, or the job fails with the row left on the branch:
  Settings > Actions > General > Workflow permissions >
  \"Allow GitHub Actions to create and approve pull requests\"
$(printf '%s\n' "$HELD_RUNS" | fold -s -w 76 | sed 's/ *$//')"
  if [ "$KNOB_MODE" = pr ] && ! knob_tracked; then
    PR_NOTE="$PR_NOTE
The job reads the COMMITTED knob, and .skills/merge_mode is not committed as
it reads: commit .skills/merge_mode with the workflow, or the runs push to
the default branch."
  fi
  # The blank line before "Then run it once by hand" that DRIVER_NOTE gets.
  PR_NOTE="$PR_NOTE
"
fi

cat <<NEXT

The secret is REQUIRED — without it this job records nothing, silently:
  gh secret set ANTHROPIC_API_KEY

Not committed — review and commit with your normal gate. BOTH files: the
.gitattributes union merge has to be in history before the first concurrent
run, or the race it prevents is already lost when it lands.
  git add $WF_PATH .gitattributes
  git commit -m "chore: schedule the weekly context measurement"

$DRIVER_NOTE
$PR_NOTE
Then run it once by hand before trusting the schedule:
  gh workflow run context-cadence.yml
NEXT
