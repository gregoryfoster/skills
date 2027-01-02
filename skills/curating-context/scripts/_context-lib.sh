#!/usr/bin/env bash
# _context-lib.sh — measurement primitives shared by curating-context's scripts.
#
# Sourced, not run. It exists because measure-context.sh, context-budget-guard.sh
# and context-delta.sh must agree, to the token, on five things: the
# bytes-per-token ratio, which subtrees are archival, where reference docs live,
# which docs outside that tree the policy file's links bring in, and how a
# symlinked policy file is compared against git. When those lived as
# copies they drifted — the bytes/4 correction had to land in three places and a
# fourth copy was missed, which made a section census contradict its own file
# total by 38%. The skill's rubric calls verbatim duplication warrant #1 for
# deletion; this is that warrant applied to the skill's own scripts.
#
# Callers source it via the bootstrap documented in references/write-guard-hook.md,
# which resolves the symlink chain first: the guard is installed as a symlink into
# .claude/hooks/, so ${BASH_SOURCE[0]}'s dirname holds no library.
set -euo pipefail

# Namespaced, unlike every other script's plain `usage`. Sourcing this file into
# a caller that defines its own `usage` would otherwise silently replace it, and
# the caller's --help would print the library's help instead of its own. That is
# only invisible because all callers happen to parse arguments before sourcing;
# the first one to call usage() afterwards — an unknown-argument branch, say —
# would get the wrong text with nothing to indicate why.
ctx_lib_usage() {
  cat <<'USAGE'
_context-lib.sh — shared measurement primitives for curating-context

This file is a library. Source it; do not run it:

  . "<dir>/_context-lib.sh"

Provides:
  ctx_read_num_knob <override> <env> <file> <default>
      Numeric knob lookup: override, then env var, then a single-line file,
      then the default. The file's first whitespace-delimited token must be a
      bare integer ("6000 # tokens" is fine, "v2 6000" is not); anything else
      warns on stderr and uses the default.

  ctx_read_str_knob <override> <env> <file> <default>
      String knob lookup, same precedence. Strips a leading ./ and a trailing
      slash; rejects an absolute path, an empty value and a value containing
      whitespace in favour of the default, warning on stderr when the file was
      the source.

  ctx_docs_dir <root> [override]
      Reference-doc root: override, then CONTEXT_DOCS_DIR, then
      <root>/.skills/context-docs-dir, then "docs".

  ctx_proximity_pct <root> [override]
      The percentage of a budget at which a file is reported as APPROACHING it:
      override, then CONTEXT_PROXIMITY_PCT, then
      <root>/.skills/context-proximity-pct, then 90. A value outside 1-100
      warns on stderr and uses the default.

  ctx_near_budget <tokens> <budget> <pct>
      True when <tokens> is at or past <pct>% of <budget> and NOT over it. The
      three states are exhaustive and disjoint: under, near, over. Every surface
      that reports a budget asks this, so one file at 99% cannot be a warning in
      one of them and silence in another.

  ctx_doc_margin <root> [override]
      Tokens `measure-context.sh --gate-docs` adds to a reference doc's offline
      estimate: override, then CONTEXT_DOC_MARGIN, then
      <root>/.skills/context-doc-margin, then 50. 0 is no margin. A value of
      more than six digits warns on stderr and uses the default.

  ctx_counted_at <root> <repo-relative-path> <bytes> <tokens>
      True when <root>/.skills/context-token-counts records exactly <tokens> for
      that file at exactly <bytes>: the estimate is then the exact count.

  ctx_bytes_per_token_x100 <root>
      Bytes per token times 100. Default 270; a plausible ratio in
      <root>/.skills/context-token-ratio wins. Assign the result to
      CTX_BPT_X100 before calling ctx_est_from_bytes.

  ctx_est_from_bytes <bytes>
      Offline token estimate, using CTX_BPT_X100.

  ctx_validate_counts <root>
      Report structurally broken rows in <root>/.skills/context-token-counts to
      stderr, once. Advisory — always returns 0. Call it after ROOT resolves and
      before the first estimate; ctx_est_tokens_for skips such rows silently, so
      without this call a broken artifact degrades the estimate without saying so.

  ctx_est_tokens_for <root> <repo-relative-path> <bytes>
      Offline token estimate for ONE named file: "<tokens>\t<source>", source
      being "file" when <root>/.skills/context-token-counts holds a usable
      anchor for that path and "repo" when the global ratio was used. Split on
      $CTX_TAB. Assign CTX_BPT_X100 before calling, as for ctx_est_from_bytes —
      the fallback path uses it.

  ctx_est_pair <root> <repo-relative-path> <now-bytes> <prev-bytes>
      Both sides of a now-vs-then comparison, priced by one method:
      "<now>\t<prev>\t<source>". Either byte count may be empty, giving 0 for
      that side. When the two sides would resolve to different sources, BOTH
      fall back to the repo ratio, so the difference is never taken between two
      incomparable numbers.

  ctx_is_archival <path>
      True when any path component names an archival subtree. Reads
      CTX_ARCHIVAL, which defaults to CTX_ARCHIVAL_DEFAULT.

  ctx_resolve_rel <root> <repo-relative-path>
      Follow a symlink chain to its real repo-relative path. Empty when the
      chain leaves the repo.

  ctx_extract_links <file>
      Relative markdown link targets, one per line, #fragment kept. A link
      inside code is not one. Returns awk's exit code.

  ctx_linked_docs <root> <policy> <docs-dir>
      The docs outside <docs-dir> that the root policy file links and the
      per-doc budget covers, as real paths, one per line. Leaves out a
      changelog, an archival file, and a file inside a submodule however it is
      reached. measure-context.sh, the write guard and context-delta.sh all ask
      this, so they price the same files (gregoryfoster/skills#895).

  ctx_link_targets <file> <docs-dir>
      The same links judged by name alone, so a deleted target is listed too.

  ctx_root_policy <root>
      AGENTS.md, else CLAUDE.md; empty when the root has neither.

  ctx_skill_version <libdir>
      Print "<version>\t<short-commit>" for the skill owning <libdir>, read from
      the sibling SKILL.md frontmatter and the skill repo's git HEAD. Either
      field may be empty.

  ctx_api_key_from_env_file <root> [names...]
      Print ANTHROPIC_API_KEY read from the first secrets file found at <root>
      (default names: .env, then env). Empty when absent. PARSED, never
      sourced, and only this one variable is extracted.

  ctx_prev_bytes <ref> <repo-relative-path>
      "<bytes>" for the committed version at <ref>, or "<TAB><reason>" when
      there is no comparable one — notably when the blob is a symlink, whose
      content is a path rather than the file. Split on the tab: field 1 is the
      count, field 2 the reason a caller can log. Split on $CTX_TAB.

  ctx_read_roster <cohort-file>
      Parse the cohort roster. Emits one line per entry, fields separated by
      $CTX_US: "<kind><US><entry><US><wave><US><pair>", kind being repo or
      local. wave and pair may be empty. Unknown annotations warn and are
      ignored, as does a repeated entry — emitted once, never twice.
      Read it with: IFS="$CTX_US" read -r kind entry wave pair

  ctx_fetch_ledger <kind> <entry> <ledger-path> <branch> <outfile>
      Write one repo's ledger to <outfile>. Returns 0 fetched, 3 no ledger,
      4 unreadable (with a WARN on stderr). Callers needing `repo` entries must
      check for gh themselves; this reports its absence as unreadable.

Exit codes:
  0  always (this help)
USAGE
}

# Only honour --help when executed directly. When sourced, $0 and $1 belong to
# the CALLER, so an unguarded check would exit the caller whenever its own first
# argument happened to be --help.
case "${0##*/}" in
  _context-lib.sh)
    case "${1-}" in
      -h|--help) ctx_lib_usage; exit 0 ;;
    esac
    ;;
esac

# Dated snapshots, not live context: a since-moved path inside a plan is a
# correct historical record, so counting these as orphans or dead links buries
# the live signal. Matched at any depth, because vendored skill trees nest them
# (docs/superpowers/plans/) and a depth-1 test reports every one as a live orphan.
# The delimiter ctx_prev_bytes emits, published so callers split on a named value
# rather than a literal tab typed into a parameter expansion — invisible in review,
# and silently destroyed by any tab-to-space conversion.
#
# Read only by callers, never within this file, which is what SC2034 reports.
# shellcheck disable=SC2034
CTX_TAB="$(printf '\t')"

# The roster's field separator, and deliberately NOT a tab. A roster field may be
# legitimately empty (an unassigned wave), and `IFS=$'\t' read` collapses runs of
# tabs into one delimiter because tab is IFS whitespace — so "repo<T>x<T><T>3"
# would land the pair value in the wave variable and silently mis-assign a repo to
# the wrong arm of the experiment. A unit separator is not IFS whitespace, so
# empty fields survive the read exactly as written.
# shellcheck disable=SC2034
CTX_US="$(printf '\037')"

CTX_ARCHIVAL_DEFAULT="plans specs research audits archive"
CTX_ARCHIVAL="${CTX_ARCHIVAL:-$CTX_ARCHIVAL_DEFAULT}"

# Bytes per token, times 100 so bash's integer-only arithmetic can carry it.
# 270 is measured: across 16 markdown files in this cohort (policy files,
# reference docs, READMEs) the real ratio sits between 2.40 and 2.69, tightly
# enough that one constant serves. The conventional bytes/4 heuristic
# under-reports this content by ~60% — it is calibrated for flowing prose, not
# for markdown dense with paths, flags, code fences and tables — and a budget
# checked against it is 60% too lenient.
CTX_BPT_DEFAULT_X100=270
CTX_BPT_X100="${CTX_BPT_X100:-$CTX_BPT_DEFAULT_X100}"

# The band a bytes-per-token figure has to fall in to be believed at all. Real
# markdown measures 2.0-4.0; outside 1.5-6.0 the file is degenerate or
# unrepresentative (a generated table, a wall of single-character lines) and the
# figure describes that accident rather than the content. Held here rather than
# in measure-context.sh because the writer and BOTH readers — the global ratio
# and the per-file anchor — have to mean the same thing by "plausible"; the
# floor and the ceiling used to be two literals in two files, which is precisely
# the drift this library exists to prevent.
CTX_RATIO_MIN_X100=150
CTX_RATIO_MAX_X100=600

# Per-file calibration, written by measure-context.sh --exact (#145).
#
# One global ratio describes exactly one file well: the one it is derived from,
# which is the policy file. Measured across this repo's own 56-file surface the
# per-file ratio runs 2.04 to 3.03 against a 2.65 global, so the estimate it
# yields is wrong by -23% to +14% — in BOTH directions, and "code-heavy" does
# not predict which. Under-reporting is the direction that matters: an over-flag
# wastes attention, an under-flag lets a file sit over budget in silence.
CTX_COUNTS_BASENAME="context-token-counts"

# How far a file may drift from the size it was measured at before its anchor
# stops describing it. The anchor prices the WHOLE file at its own ratio, so the
# error is the drift times the gap between the old content's ratio and the new
# content's. At 25%, with this repo's observed extremes (2.04 and 3.03 against a
# 2.65 global), the worst case is -5.6%/+2.6% even if every added byte tokenizes
# at the opposite end of the range — better than the global estimator manages on
# its BEST files. At 100% the same worst case reaches -13%, which is global-tier,
# so the anchor has stopped earning its keep well before then.
CTX_DRIFT_PCT=25

# The fraction of a budget at which a file stops being comfortable and becomes a
# deadline. Below this it is reported as under budget and nothing is said; from
# here to the budget it is reported as approaching one; past the budget it is a
# breach.
#
# Without this tier a budget is a cliff rather than a gradient: 9999/10000 was
# exactly as silent as 3000/10000, so the first signal a repo ever got was a file
# already over — at which point the fix is made under time pressure by whoever
# happens to be holding the branch. That is what #273 was filed on, on two files
# at once (3 and 1 token of headroom, both silent).
#
# 90 rather than 95: at a 10000 doc budget the band is 1000 tokens wide, which is
# roughly one section — enough warning that the next demotion can be planned
# rather than rushed. It is a knob because the right width depends on how fast a
# repo's surface grows, and a repo that finds the band noisy should be able to
# narrow it rather than learn to ignore it.
CTX_PROXIMITY_DEFAULT_PCT=90

# What --gate-docs adds to an estimate before comparing it with the budget (#967).
# The estimate can run low, so a doc just over budget can read as just under.
# Priced over 3,956 recorded changes in 16 repos, 209 of them over budget: no
# margin missed 45 and 50 missed 5. 100 missed 2, and refused half as many good
# files again as 50 did.
CTX_DOC_MARGIN_DEFAULT=50

ctx_read_num_knob() {
  local override="${1-}" envval="${2-}" file="${3-}" fallback="${4-}" v=""
  if [ -n "$override" ]; then v="$override"
  elif [ -n "$envval" ]; then v="$envval"
  elif [ -n "$file" ] && [ -f "$file" ]; then
    # PARSED, not stripped. `tr -dc '0-9'` deleted every non-digit and
    # concatenated what was left, so a file this could not understand produced
    # a DIFFERENT number rather than none: `v2 6000` became 26000 and
    # `6000 or 8000` became 60008000. A budget four times the intended one
    # reports `over_budget: false`, and the ledger row then records compliance
    # that was never achieved — for every future week, since nothing says so.
    #
    # Tolerance was right; deletion was the wrong way to get it. The first
    # whitespace-delimited token keeps every benign case a knob file deserves —
    # a trailing newline, a leading space, `6000 # tokens`, and `6000 or 8000`,
    # whose trailing words are indistinguishable from an annotation — while
    # `v2 6000` and `4,000` are simply not a bare integer, and now say so (#132).
    v="$(head -1 "$file" 2>/dev/null | tr -d '\r' | awk '{print $1; exit}')" || v=""
    case "$v" in
      ''|*[!0-9]*)
        # And it says so. A malformed knob FILE degrades to the default — a
        # repo should not fail to measure because somebody annotated one — but
        # silently is how a wrong budget survives. The mirror of the FLAG rule
        # in measure-context.sh, where a malformed --budget is a typo and is
        # refused outright (#126).
        printf 'WARN %s: not a bare integer ("%s") — using %s\n' \
          "$file" "$v" "$fallback" >&2
        v="" ;;
    esac
  fi
  case "$v" in
    ''|*[!0-9]*) printf '%s' "$fallback" ;;
    *) printf '%s' "$v" ;;
  esac
}

ctx_read_str_knob() {
  local override="${1-}" envval="${2-}" file="${3-}" fallback="${4-}" v=""
  if [ -n "$override" ]; then v="$override"
  elif [ -n "$envval" ]; then v="$envval"
  elif [ -n "$file" ] && [ -f "$file" ]; then
    # The milder half of the same mistake: `tr -d '[:space:]'` turned "my docs"
    # into "mydocs" and "docs # ref" into "docs#ref" — directories that do not
    # exist, so the two continuous surfaces classify nothing and say nothing.
    # Trim the ends, then REJECT anything still holding whitespace rather than
    # guess which half was meant; taking the first token would silently point
    # the whole surface at "my". An absolute path is refused here too, so the
    # rejection the docstring already promised is now audible.
    v="$(head -1 "$file" 2>/dev/null | tr -d '\r')" || v=""
    v="${v#"${v%%[![:space:]]*}"}"
    v="${v%"${v##*[![:space:]]}"}"
    case "${v#./}" in
      ''|*[[:space:]]*|/*)
        printf 'WARN %s: not a single relative path ("%s") — using %s\n' \
          "$file" "$v" "$fallback" >&2
        v="" ;;
    esac
  fi
  [ -n "$v" ] || v="$fallback"
  v="${v#./}"; v="${v%/}"
  case "$v" in
    ''|/*) printf '%s' "$fallback" ;;
    *) printf '%s' "$v" ;;
  esac
}

ctx_docs_dir() {
  # The knob is what keeps the weekly run and both continuous surfaces — which
  # have no flags — looking at one tree. Without it a repo keeping references
  # elsewhere gets a correct measurement and two surfaces that silently classify
  # nothing.
  local root="$1" override="${2-}"
  ctx_read_str_knob "$override" "${CONTEXT_DOCS_DIR-}" \
    "$root/.skills/context-docs-dir" docs
}

ctx_proximity_pct() {
  # Range-checked here rather than left to ctx_read_num_knob, which validates
  # the GRAMMAR (a bare integer) and cannot know what the number means. Both
  # ends matter and they fail in opposite directions: above 100 the band is
  # empty — no token count can be both at or past the threshold and at or under
  # the budget — so the tier silently turns itself off, which is the exact
  # failure #273 exists to remove; at 0 every file on the surface is "near" and
  # the tier is noise nobody reads. Either way the run says which value it
  # declined rather than behaving as though nobody configured anything.
  local root="$1" override="${2-}" v raw
  v="$(ctx_read_num_knob "$override" "${CONTEXT_PROXIMITY_PCT-}" \
    "$root/.skills/context-proximity-pct" "$CTX_PROXIMITY_DEFAULT_PCT")"
  # Kept for the message. A warning that quotes "" instead of the value someone
  # actually wrote sends them looking for an empty file.
  raw="$v"
  # Four digits or more is rejected as GRAMMAR, before any arithmetic. A
  # percentage never has them, and `[` evaluates its operands as 64-bit
  # integers: past that range it does not compare, it fails — printing bash's
  # own "integer expression expected" twice, taking the else branch, and
  # leaving the unusable value in place with the warning below unreached. The
  # check written to stop the tier turning itself off was the way to turn it
  # off (CR 1).
  case "$v" in [0-9][0-9][0-9][0-9]*) v="" ;; esac
  if [ -z "$v" ] || [ "$v" -lt 1 ] || [ "$v" -gt 100 ]; then
    printf 'WARN proximity percentage "%s" is outside the 1-100 band (CONTEXT_PROXIMITY_PCT, %s) — using %s\n' \
      "$raw" "$root/.skills/context-proximity-pct" "$CTX_PROXIMITY_DEFAULT_PCT" >&2
    v="$CTX_PROXIMITY_DEFAULT_PCT"
  fi
  printf '%s' "$v"
}

ctx_doc_margin() {
  # Length-checked before any arithmetic: past 64 bits the sum in the gate wraps
  # negative, and a negative sum is under every budget. `10#` because a leading
  # zero would otherwise read as octal, making 050 a margin of 40.
  local root="$1" override="${2-}" v
  v="$(ctx_read_num_knob "$override" "${CONTEXT_DOC_MARGIN-}" \
    "$root/.skills/context-doc-margin" "$CTX_DOC_MARGIN_DEFAULT")"
  if [ "${#v}" -gt 6 ]; then
    printf 'WARN doc margin "%s" is more than six digits (CONTEXT_DOC_MARGIN, %s) — using %s\n' \
      "$v" "$root/.skills/context-doc-margin" "$CTX_DOC_MARGIN_DEFAULT" >&2
    v="$CTX_DOC_MARGIN_DEFAULT"
  fi
  printf '%s' "$(( 10#$v ))"
}

ctx_near_budget() {
  # The middle tier, as a predicate rather than as three inequalities copied
  # into three surfaces. Disjoint from over-budget by construction: a file past
  # its budget is a breach and is never also reported as approaching one, so a
  # caller can branch on the two in either order and get the same answer.
  #
  # Integer floor on the threshold, which rounds the band OUTWARD (90% of 6001
  # is 5400, not 5401). The one direction worth erring in: a token early is an
  # advisory, a token late is the silence this tier exists to end.
  local tokens="$1" budget="$2" pct="$3"
  # A predicate, so it answers rather than aborting. `[ x -gt 0 ]` on a value
  # that is not an integer is a fatal error under `set -e`, and this is called
  # from inside measure-context.sh's JSON emission — a caller that died there
  # would leave a half-written object on stdout, which is the shape the empty
  # policy file used to produce and the reason that path exits 2 instead.
  case "$tokens$budget$pct" in ''|*[!0-9]*) return 1 ;; esac
  [ "$budget" -gt 0 ] || return 1
  [ "$tokens" -le "$budget" ] || return 1
  [ "$tokens" -ge $(( budget * pct / 100 )) ] || return 1
  return 0
}

ctx_bytes_per_token_x100() {
  # measure-context.sh --exact writes the repo's observed ratio to
  # .skills/context-token-ratio; when present and plausible it wins.
  #
  # Parsed the same way as the budget knobs and for the same reason (#132):
  # `tr -dc '0-9.'` read "v2 3.5" as 23.5 bytes per token, which clears the
  # plausibility floor below and under-counts every file measured against it by
  # eight times. This one divides every byte count in all three surfaces, so a
  # mutated value is not merely a wrong number — it is a wrong number that looks
  # like a calibration.
  local root="$1" file r w f out=""
  file="$root/.skills/context-token-ratio"
  if [ -f "$file" ]; then
    r="$(head -1 "$file" 2>/dev/null | tr -d '\r' | awk '{print $1; exit}')" || r=""
    case "$r" in
      ''|*[!0-9.]*|.*|*.*.*) ;;
      # The literal 1 prefix on the fractional part stops a leading zero being
      # read as octal ("08" would abort under set -e); the -100 removes it again.
      # 10# does the same job for the whole part, which the old strip could not
      # reach because a leading zero there was rare enough to go unnoticed.
      *.*) w="${r%%.*}"; f="${r#*.}00"
           out=$(( 10#${w:-0} * 100 + 1${f:0:2} - 100 )) ;;
      *) out=$(( 10#$r * 100 )) ;;
    esac
    # One warning for both ways of being unusable — unparseable, or parsed and
    # under one byte per token. Either way the constant wins, and the run says
    # which value it declined rather than reporting a ratio nobody configured.
    if [ -z "$out" ] || [ "$out" -lt 100 ]; then
      printf 'WARN %s: not a plausible bytes-per-token ratio ("%s") — using %s\n' \
        "$file" "$r" "$CTX_BPT_DEFAULT_X100" >&2
      out=""
    fi
  fi
  printf '%s' "${out:-$CTX_BPT_DEFAULT_X100}"
}

ctx_est_from_bytes() {
  echo $(( $1 * 100 / CTX_BPT_X100 ))
}

ctx_validate_counts() {
  # Report structurally broken rows in .skills/context-token-counts, ONCE.
  # Advisory: always returns 0, because a broken calibration artifact degrades
  # the estimate to the repo ratio rather than invalidating the run.
  #
  # Separate from ctx_est_tokens_for because the two answer different questions.
  # "Is this row usable for the file I am pricing?" is asked once per file and
  # must stay quiet. "Is this artifact intact?" is asked once per run and must
  # not. Folding the second into the first is what made one bad row emit one
  # warning per file looked up (CR finding 26); and the state that would let the
  # hot path warn only once cannot live in a shell variable, because callers
  # invoke it inside a command substitution whose subshell cannot write back.
  #
  # Call this after resolving ROOT and before the first estimate.
  local root="$1"
  local file b t p n=0
  file="$root/.skills/$CTX_COUNTS_BASENAME"
  [ -f "$file" ] || return 0
  # Guarded on `b` — see ctx_est_tokens_for; a truncated final row is precisely
  # what this function exists to catch, so it must not be the row that escapes.
  while read -r b t p || [ -n "${b:-}" ]; do
    case "${b:-}" in ''|'#'*) continue ;; esac
    p="${p%$'\r'}"
    case "$b$t" in
      ''|*[!0-9]*)
        printf 'WARN %s: "%s %s %s" is not "<bytes> <tokens> <path>" — the row is ignored\n' \
          "$file" "$b" "$t" "$p" >&2
        n=$(( n + 1 ))
        continue ;;
    esac
    if [ -z "${p:-}" ]; then
      printf 'WARN %s: "%s %s" names no path — the row is ignored\n' \
        "$file" "$b" "$t" >&2
      n=$(( n + 1 ))
      continue
    fi
    # A zero on either side belongs here rather than with the value complaints
    # below it in ctx_est_tokens_for. An implausible RATIO is a real measurement
    # of a degenerate file, and is worth saying at the moment that file is
    # priced. A zero is not a measurement at all — it can never price anything,
    # for any file, so it is a fact about the artifact.
    if [ "$b" -le 0 ] || [ "$t" -le 0 ]; then
      printf 'WARN %s: %s has a zero or negative byte or token count — the row is ignored\n' \
        "$file" "$p" >&2
      n=$(( n + 1 ))
    fi
  done <"$file"
  [ "$n" -eq 0 ] || printf 'WARN %s: %s unusable row(s); those files fall back to the repo ratio. Regenerate with measure-context.sh --exact\n' \
    "$file" "$n" >&2
  return 0
}

ctx_est_tokens_for() {
  # Estimate ONE file's tokens, preferring its own last exact measurement over
  # the repo-wide ratio. Emits "<tokens><TAB><source>".
  #
  # Two integers per row rather than a ratio, and the estimate is
  # `tokens * bytes_now / bytes_then` rather than `bytes_now / ratio`. The
  # division by the anchor happens once, in full precision, instead of twice
  # through a two-decimal figure: at the measured size the result is the exact
  # count itself, with no rounding step at all. Storing 2.656 as "2.65" and
  # dividing back costs 13 tokens on this repo's AGENTS.md before anyone has
  # edited anything, and that error is systematic rather than noise.
  #
  # The source is returned, not inferred, because a caller that reports a number
  # should be able to say where it came from — #145 is a case study in an
  # unattributed estimate being copied into a plan, an issue comment and several
  # status reports before anyone checked it. Both halves come back on stdout for
  # the reason ctx_prev_bytes documents: the caller reads this in a command
  # substitution, whose subshell cannot set a variable in the caller's shell.
  local root="$1" rel="$2" bytes="$3"
  local file b t p lo hi
  # `wc -c` pads on BSD/macOS; see ctx_est_pair for what a padded count costs.
  bytes="${bytes//[[:space:]]/}"
  case "$bytes" in ''|*[!0-9]*) bytes=0 ;; esac
  file="$root/.skills/$CTX_COUNTS_BASENAME"
  if [ -f "$file" ]; then
    # Guarded on `b`, not `p`. A final line with no trailing newline leaves
    # `read` non-zero with the fields it did parse still set, and `p` is exactly
    # the field a truncated row is missing — so guarding on `p` dropped
    # "20000 8000" silently, which is the row shape a truncated write leaves and
    # the one ctx_validate_counts exists to report (CR finding 27). `b` is set
    # for any non-empty final line however few fields it has.
    while read -r b t p || [ -n "${b:-}" ]; do
      case "${b:-}" in ''|'#'*) continue ;; esac
      # A CR survives the field split — it is not IFS whitespace — and would
      # make every path in a CRLF checkout miss its lookup silently, which looks
      # exactly like "this repo has no calibration". Stripped the same way the
      # knob readers strip theirs.
      p="${p%$'\r'}"
      # Parsed then validated, never stripped (#132). This value divides every
      # byte count of the file it names, so a row the library cannot understand
      # must produce NO number rather than a different one.
      #
      # Silent here, by design. A malformed row is a fact about the ARTIFACT,
      # not about the file being priced, so reporting it belongs to
      # ctx_validate_counts — which each caller runs once. Warning from this
      # function instead meant one bad row produced one warning per file looked
      # up: four on a three-doc repo, thirty on a thirty-doc one, all identical.
      # That is the advisory fatigue #145 was filed about, reproduced by the fix
      # for it (CR finding 26).
      case "$b$t" in ''|*[!0-9]*) continue ;; esac
      [ -n "${p:-}" ] || continue
      # First row wins. The writer sorts and de-duplicates so this should not
      # arise, but the artifact's header invites regeneration over hand-editing,
      # which concedes that hand-edits happen (CR finding 29).
      #
      # Value complaints below ARE scoped to the file being asked about: an odd
      # measurement is a fact about one file, so it is worth saying at the moment
      # that file is priced.
      [ "$p" = "$rel" ] || continue
      if [ "$b" -le 0 ] || [ "$t" -le 0 ]; then
        printf 'WARN %s: %s has a zero byte or token count — using the repo ratio\n' \
          "$file" "$rel" >&2
        continue
      fi
      if [ $(( b * 100 / t )) -lt "$CTX_RATIO_MIN_X100" ] \
        || [ $(( b * 100 / t )) -gt "$CTX_RATIO_MAX_X100" ]; then
        printf 'WARN %s: %s measures %s.%02d bytes/token, outside the plausible %s.%02d-%s.%02d band — using the repo ratio\n' \
          "$file" "$rel" $(( b * 100 / t / 100 )) $(( b * 100 / t % 100 )) \
          $(( CTX_RATIO_MIN_X100 / 100 )) $(( CTX_RATIO_MIN_X100 % 100 )) \
          $(( CTX_RATIO_MAX_X100 / 100 )) $(( CTX_RATIO_MAX_X100 % 100 )) >&2
        continue
      fi
      # Past the drift band the anchor is not wrong so much as unevidenced, and
      # the global ratio at least describes the repo. Silent, unlike the cases
      # above: a file growing is normal, and a warning on every edit is the
      # advisory-fatigue this whole issue is about.
      lo=$(( b * (100 - CTX_DRIFT_PCT) / 100 ))
      hi=$(( b * (100 + CTX_DRIFT_PCT) / 100 ))
      if [ "$bytes" -lt "$lo" ] || [ "$bytes" -gt "$hi" ]; then
        continue
      fi
      printf '%s\t%s' $(( t * bytes / b )) file
      return 0
    done <"$file"
  fi
  printf '%s\t%s' "$(ctx_est_from_bytes "$bytes")" repo
}

ctx_counted_at() {
  # Matched on the tokens too, not the size alone: with duplicate rows for one
  # path, a row the estimator passed over must not vouch for its number.
  local root="$1" rel="$2" bytes="$3" tokens="$4" b t p
  local file="$root/.skills/$CTX_COUNTS_BASENAME"
  [ -f "$file" ] || return 1
  while read -r b t p || [ -n "${b:-}" ]; do
    if [ "${p%$'\r'}" = "$rel" ] && [ "$b" = "$bytes" ] && [ "$t" = "$tokens" ]; then
      return 0
    fi
  done <"$file"
  return 1
}

ctx_est_pair() {
  # Both sides of a "now vs then" comparison, priced by ONE method. Emits
  # "<now><TAB><prev><TAB><source>"; either byte count may be empty or
  # non-numeric, which yields 0 for that side and lets the other decide.
  #
  # The two sides can genuinely resolve differently: a file's committed size may
  # sit outside its anchor's drift band while the working copy sits inside it.
  # Differencing a calibrated number against a global one reports the gap
  # between two methods as if it were growth someone wrote — on a file 10% off
  # the global that is a phantom several hundred tokens wide, and it appears in
  # the one sentence the guard puts in front of a human. So when the sides
  # disagree, both drop to the repo ratio: a slightly worse pair of numbers
  # beats a difference between two incomparable ones.
  #
  # This is the rule record-telemetry.sh already applies to the ledger, where a
  # row whose method differs from the previous one is refused rather than
  # silently differenced. It lives here because the guard and context-delta.sh
  # both need it, and two copies of a rule about agreement is the drift this
  # library exists to prevent.
  local root="$1" rel="$2" nb="$3" pb="$4"
  local now=0 prev=0 nsrc="" psrc="" out
  # Callers hand this straight from `wc -c`, which pads with leading spaces on
  # BSD/macOS. Arithmetic and `[` both tolerate that; the digit test below does
  # not, and rejecting a padded count would silently zero the side it came from
  # — a guard that reported every file as 0 tokens and therefore never spoke.
  nb="${nb//[[:space:]]/}"
  pb="${pb//[[:space:]]/}"
  case "$nb" in ''|*[!0-9]*) nb="" ;; esac
  case "$pb" in ''|*[!0-9]*) pb="" ;; esac
  if [ -n "$nb" ]; then
    out="$(ctx_est_tokens_for "$root" "$rel" "$nb")"
    now="${out%%"$CTX_TAB"*}"
    nsrc="${out#*"$CTX_TAB"}"
  fi
  if [ -n "$pb" ]; then
    out="$(ctx_est_tokens_for "$root" "$rel" "$pb")"
    prev="${out%%"$CTX_TAB"*}"
    psrc="${out#*"$CTX_TAB"}"
  fi
  if [ -n "$nsrc" ] && [ -n "$psrc" ] && [ "$nsrc" != "$psrc" ]; then
    now="$(ctx_est_from_bytes "$nb")"
    prev="$(ctx_est_from_bytes "$pb")"
    nsrc=repo
  fi
  printf '%s\t%s\t%s' "$now" "$prev" "${nsrc:-$psrc}"
}

ctx_is_archival() {
  local p="$1" name
  for name in $CTX_ARCHIVAL; do
    [ -n "$name" ] || continue
    case "/$p/" in
      */"$name"/*) return 0 ;;
    esac
  done
  return 1
}

ctx_resolve_rel() {
  # The cohort norm is CLAUDE.md -> ./AGENTS.md in every member repo, and Claude
  # Code's `#` memory shortcut writes by the CLAUDE.md name. `wc -c` follows the
  # link but `git show HEAD:CLAUDE.md` does not — it returns the link target
  # STRING, eleven bytes. Comparing live content against that pins the previous
  # size near zero, makes every edit look like growth, and turns a measured
  # reduction into a reported gain. Resolve before measuring.
  local root="$1" p="$2" t d abs n=0
  while [ -L "$p" ] && [ "$n" -lt 10 ]; do
    t="$(readlink "$p" 2>/dev/null)" || break
    case "$t" in
      /*) p="$t" ;;
      *) d="$(dirname "$p")"; p="${d%/}/$t" ;;
    esac
    n=$(( n + 1 ))
  done
  d="$(cd "$(dirname "$p")" 2>/dev/null && pwd -P)" || return 0
  abs="$d/$(basename "$p")"
  case "$abs" in
    "$root"/*) printf '%s' "${abs#"$root"/}" ;;
  esac
}

# --- links -----------------------------------------------------------------
# The link grammar moved here from measure-context.sh with #895: which docs the
# policy file links decides what the write guard and the review delta price, so
# all three have to read a link the same way.

ctx_norm_link() {
  # ctx_norm_link <dir> <target> -> repo-relative path with . and .. resolved.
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

ctx_is_prose() {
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

ctx_extract_links() {
  # Relative markdown link targets, absolute URLs dropped and the #fragment KEPT.
  # The fragment used to be stripped here, which made `[l](docs/FOO.md#heading)`
  # a check that docs/FOO.md exists and nothing more — blind to exactly the edit
  # this skill encourages, since splitting an over-budget doc moves headings out
  # of a file while leaving the file in place (#120, #124). Callers split the
  # target on the first `#` and apply the prose guard to each half: ctx_is_prose.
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
  # Returns awk's exit code; the caller says what an unread file means.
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
  ' "$1" 2>/dev/null
}

ctx_link_targets() {
  # The markdown files <file> links that the per-doc budget could apply to, one
  # normalized path per line, by NAME alone: a target need not exist. <file> is
  # the root policy file or a copy of it, so targets resolve from the root.
  local docs="$2" raw tgt
  # A docs dir of `.` already inventories the whole repo.
  if [ "$docs" = . ]; then return 0; fi
  ctx_extract_links "$1" | while IFS= read -r raw; do
    raw="${raw%%'#'*}"
    # `..` from the root leaves the repo, and ctx_norm_link would fold it back in.
    case "$raw" in ../*) continue ;; *.md) ;; *) continue ;; esac
    if ctx_is_prose "$raw"; then continue; fi
    tgt="$(ctx_norm_link "" "$raw")"
    if ctx_budget_exempt "$tgt" "$docs"; then continue; fi
    printf '%s\n' "$tgt"
  done
}

ctx_budget_exempt() {
  # True for a path a policy-file link does not bring under the per-doc budget:
  # one under the docs dir, which the inventory prices already; an archival
  # snapshot; or a changelog, which grows by design and is read from the top. And
  # a root policy file: the guard and the delta hold that to the policy budget.
  case "$1" in AGENTS.md|CLAUDE.md|"$2"/*) return 0 ;; esac
  case "${1##*/}" in
    [Cc][Hh][Aa][Nn][Gg][Ee][Ll][Oo][Gg]*) return 0 ;;
  esac
  ctx_is_archival "$1"
}

ctx_linked_docs() {
  # The live docs outside the docs dir that the root policy file links, as real
  # repo-relative paths, sorted and unique: the ones priced like any reference
  # doc (#895). Direct links only, and none of these is walked for its own.
  #
  # Resolved before it is judged, because a consuming repo reaches its vendored
  # skills through a symlink: `skills/x/references/y.md` is a file in a
  # submodule, and a repo can't split a doc it only vendors. A submodule is
  # recognised by the `.git` at its root, below this one.
  local root docs="$3" policy="$2" tgt rel dir
  root="$(cd "$1" && pwd -P)" || return 1
  ctx_link_targets "$root/$policy" "$docs" | while IFS= read -r tgt; do
    if [ ! -f "$root/$tgt" ] || [ "$root/$tgt" -ef "$root/$policy" ]; then continue; fi
    rel="$(ctx_resolve_rel "$root" "$root/$tgt")"
    if [ -z "$rel" ] || ctx_budget_exempt "$rel" "$docs"; then continue; fi
    dir="$rel"
    while :; do
      case "$dir" in */*) dir="${dir%/*}" ;; *) dir=""; break ;; esac
      if [ -e "$root/$dir/.git" ]; then break; fi
    done
    if [ -n "$dir" ]; then continue; fi
    printf '%s\n' "$rel"
  done | LC_ALL=C sort -u
}

ctx_root_policy() {
  # The policy file a run with no --file measures: AGENTS.md, else CLAUDE.md.
  local cand
  for cand in AGENTS.md CLAUDE.md; do
    if [ -f "$1/$cand" ]; then printf '%s' "$cand"; return 0; fi
  done
}

ctx_has_line() {
  # True when stdin holds <text> as one whole line. A loop rather than
  # `grep -Fx`, which reads a newline in the text as two patterns.
  local line
  while IFS= read -r line; do
    if [ "$line" = "$1" ]; then return 0; fi
  done
  return 1
}

ctx_skill_version() {
  # Which version of the skill produced a measurement. Without this the ledger
  # records what a repo did but not what made it do that, so no skill change can
  # ever be attributed to an outcome — which is the precondition for gating
  # changes on the cohort rather than on judgement.
  #
  # Two values, because each covers the other's gap. The declared `version` is
  # human-comparable and is what an A/B across the cohort groups by; it is only as
  # good as the discipline of bumping it. The short commit is automatic and exact,
  # so an unbumped version is still debuggable after the fact.
  # Separate statements: under `set -u`, a later assignment in the same `local`
  # cannot read an earlier one from the same statement.
  local libdir="$1"
  local skill version="" commit=""
  skill="$libdir/../SKILL.md"
  if [ -f "$skill" ]; then
    # Frontmatter only: stop at the closing delimiter so a `version:` mentioned in
    # the body cannot be mistaken for the declaration.
    version="$(LC_ALL=C awk '
      NR == 1 && $0 == "---" { infm = 1; next }
      infm && $0 == "---" { exit }
      infm && /^[[:space:]]*version:[[:space:]]*/ {
        sub(/^[[:space:]]*version:[[:space:]]*/, "")
        gsub(/^"|"$|^'"'"'|'"'"'$/, "")
        print; exit
      }
    ' "$skill" 2>/dev/null)" || version=""
  fi
  commit="$(git -C "$libdir" rev-parse --short HEAD 2>/dev/null)" || commit=""
  printf '%s\t%s' "$version" "$commit"
}

ctx_api_key_from_env_file() {
  # An interactive Claude Code session has no ANTHROPIC_API_KEY exported and, in
  # practice, no `ant` CLI either — so without this an interactive run silently
  # falls back to the offline estimate and writes a row that cannot be compared
  # against the scheduled run's exact rows. The cohort keeps the key in `.env` at
  # the repo root (bare `env` before 2026-08-05).
  #
  # PARSED, not sourced, and only ANTHROPIC_API_KEY is extracted. Sourcing a
  # secrets file executes whatever it contains, which is not a thing a
  # measurement script should ever do to obtain a token count.
  local root="$1"; shift
  local names="${*:-.env env}" f line val
  for f in $names; do
    [ -f "$root/$f" ] || continue
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line#export }"
      case "$line" in
        ANTHROPIC_API_KEY=*) ;;
        *) continue ;;
      esac
      val="${line#ANTHROPIC_API_KEY=}"
      val="${val%$'\r'}"
      case "$val" in
        \"*\") val="${val#\"}"; val="${val%\"}" ;;
        \'*\') val="${val#\'}"; val="${val%\'}" ;;
      esac
      # A value with whitespace or a shell metacharacter is not a usable key and
      # is far more likely to be a placeholder or a mangled line.
      case "$val" in
        ''|*[[:space:]]*|*'$'*|*'`'*) continue ;;
      esac
      printf '%s' "$val"
      return 0
    done <"$root/$f"
  done
}

ctx_prev_bytes() {
  # Emits "<bytes><TAB><reason>", either side possibly empty. Both values come
  # back on stdout rather than one through a global: a caller reads this in a
  # command substitution, whose subshell cannot set a variable in the caller's
  # shell, so a global would have forced a second invocation — two `git ls-tree`
  # calls on a path the hook runs for every edit, with a window for the two to
  # disagree if the index moved between them.
  #
  # A 120000-mode blob is a symlink, whose content is the target path rather
  # than the file — the mirror of the case ctx_resolve_rel handles, reached when
  # a path was a symlink at the ref and is a real file now. Report no comparable
  # version rather than eleven bytes of content.
  local ref="$1" rel="$2" mode bytes="" note=""
  mode="$(git ls-tree "$ref" -- "$rel" 2>/dev/null | awk '{print $1; exit}')" || mode=""
  case "$mode" in
    100644|100755)
      bytes="$(git show "$ref:$rel" 2>/dev/null | LC_ALL=C wc -c 2>/dev/null | tr -d ' ')" || bytes="" ;;
    '') ;;
    *) note="$ref:$rel is mode $mode, not a regular file; treating as uncommitted" ;;
  esac
  printf '%s\t%s' "$bytes" "$note"
}

ctx_read_roster() {
  # The roster is read by two scripts with different jobs — cohort-report.sh
  # rolls every member up, score-cohort.sh compares two arms of it — and they
  # must agree on which repo is in which arm. A second parser would be a second
  # opinion about the experiment's own assignment.
  #
  # Annotations are whitespace-separated key:value fields after the entry:
  #
  #   CannObserv/usa-wa   wave:a pair:1
  #
  # Unknown keys warn rather than fail, so an older copy of this library reading
  # a newer roster degrades to ignoring the field instead of refusing the file.
  # A repeated entry is warned about and processed once. Merged silently it
  # halved an experiment without saying so: a roster declaring four entries and
  # two pairs produced a report with one pair, no note, and a verdict of ADOPT —
  # the same "quietly shrinks its own sample" failure that out-of-arm reporting
  # was added to prevent, reached through a different input error. In the roll-up
  # the same duplication inflated `runs` to 4 for a two-row ledger.
  #
  # bash 3.2 has no associative arrays, so the seen-set is a US-delimited string;
  # the entry is quoted inside the pattern, which keeps glob characters literal.
  local file="$1" line entry rest field key val wave pair kind
  local seen="$CTX_US"
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%%#*}"
    line="${line#"${line%%[![:space:]]*}"}"
    line="${line%"${line##*[![:space:]]}"}"
    [ -n "$line" ] || continue
    entry="${line%%[[:space:]]*}"
    rest="${line#"$entry"}"
    case "$seen" in
      *"$CTX_US$entry$CTX_US"*)
        printf 'WARN %s: listed more than once in the roster; the repeat is ignored\n' \
          "$entry" >&2
        continue ;;
    esac
    seen="$seen$entry$CTX_US"
    wave=""
    pair=""
    for field in $rest; do
      key="${field%%:*}"
      val="${field#*:}"
      case "$key" in
        wave) wave="$(printf '%s' "$val" | tr '[:upper:]' '[:lower:]')" ;;
        pair) pair="$val" ;;
        *) printf 'WARN %s: unknown roster annotation "%s" (ignored)\n' \
             "$entry" "$field" >&2 ;;
      esac
    done
    case "$entry" in
      /*|.*|~*) kind=local ;;
      *) kind=repo ;;
    esac
    printf '%s%s%s%s%s%s%s\n' \
      "$kind" "$CTX_US" "$entry" "$CTX_US" "$wave" "$CTX_US" "$pair"
  done <"$file"
}

ctx_fetch_ledger() {
  # `gh api` prints nothing AND exits non-zero on 404, so an empty-output test
  # alone cannot tell "this repo has not adopted the skill" from "the request
  # failed". Those two must stay distinguishable: the first is the expected state
  # before adoption, the second is an error that would otherwise silently shrink
  # the sample an A/B is computed over.
  local kind="$1" entry="$2" ledger="$3" branch="$4" out="$5"
  local ref="" rc=0 err=""
  : >"$out" || return 4
  if [ "$kind" = local ]; then
    [ -f "$entry/$ledger" ] || return 3
    cat "$entry/$ledger" >"$out" || return 4
    [ -s "$out" ] || return 3
    return 0
  fi
  [ -n "$branch" ] && ref="?ref=$branch"
  err="$(gh api "repos/$entry/contents/$ledger$ref" \
           -H "Accept: application/vnd.github.raw" 2>&1 >"$out")" || rc=$?
  if [ "$rc" -ne 0 ]; then
    case "$err" in
      *404*) return 3 ;;
    esac
    printf 'WARN %s: gh api failed (exit %s): %s\n' "$entry" "$rc" \
      "$(printf '%s' "$err" | tr -d '\n')" >&2
    return 4
  fi
  [ -s "$out" ] || return 3
  return 0
}
