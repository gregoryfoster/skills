#!/usr/bin/env bash
# verify-facts.sh — mechanically check the falsifiable claims in a policy file.
#
# Emits TSV on stdout: verdict<TAB>class<TAB>location<TAB>claim<TAB>evidence
# Verdicts: TRUE (a command confirmed it), FALSE (a command refuted it),
# UNVERIFIABLE (no mechanical check applies — an agent must judge it).
#
# Only FALSE claims are eligible for deletion. UNVERIFIABLE is never a licence
# to delete: it means this script could not decide, not that the claim is wrong.
#
# FALSE is deliberately narrow. A policy file legitimately names paths that do
# not exist locally — illustrative templates (`references/`), naming conventions
# (`lowercase-kebab.md`), and downstream consumer paths (`skills-vendor/…`) — so
# a missing path is UNVERIFIABLE, not FALSE. Only a broken markdown link and a
# missing target in a runner manifest that does exist earn FALSE. Precision here
# is load-bearing: a FALSE list padded with prose teaches the reader to skim it,
# and this skill deletes on FALSE.
set -euo pipefail

usage() {
  cat <<'USAGE'
verify-facts.sh — mechanically verify falsifiable claims in a policy file

Usage:
  verify-facts.sh [options]

Options:
  --file PATH      Policy file to verify. Default: AGENTS.md, else CLAUDE.md.
  --also PATH      Additional file to verify (repeatable) — e.g. a live doc.
  --issues         Resolve GitHub issue references (#N, owner/repo#N) via
                   gh's REST API, which answers at every gh version.
                   Off by default: it costs one API call per reference.
                   With no gh, no token, a refused one or a spent rate
                   limit, it warns once and marks each reference
                   "not checked".
  --repo SLUG      owner/repo for bare #N references. Default: gh's inference.
                   A short <word>#N resolves as #N only when <word> is this
                   repo's name (or PR, GH, issue); naming another repo it has
                   no owner, so it is UNVERIFIABLE: write owner/<word>#N.
  -h, --help       Show this help and exit 0.

Claim classes checked:
  path      Backticked token that looks like a repo path -> does it exist?
  link      Relative markdown link target -> does it exist?
  command   `make X` / `npm run X` / `uv run X` / `just X` -> is the target
            defined in Makefile / package.json / pyproject.toml / justfile?
            A directory prefix moves the manifest: `cd frontend && npm run
            build` and `make -C frontend dist` resolve against frontend/.
            A `cd` into a directory that is not here is FALSE; a directory
            with no manifest is UNVERIFIABLE.
  unit      `foo.service` -> is that unit named anywhere in the repo?
  issue     #N / owner/repo#N -> open or closed (with --issues); a
            reference gh can't answer is UNVERIFIABLE, and its row says why

Everything else — behavioural rules, rationale, conventions, architecture
prose — is UNVERIFIABLE by this script and belongs to the agent's judgement.
See references/fact-verification.md for how to adjudicate those.

Exit codes:
  0  verification ran (findings on stdout; FALSE rows are not a failure)
  1  usage error, or no policy file found
  2  infrastructure failure
USAGE
}

POLICY=""
# An array, not a space-joined string: a --also path containing a space would
# word-split into two nonexistent files and be silently skipped with a WARN.
EXTRA=()
CHECK_ISSUES=0
REPO=""

while [ $# -gt 0 ]; do
  case "$1" in
    --file) POLICY="${2:?--file needs a path}"; shift 2 ;;
    --also) EXTRA+=("${2:?--also needs a path}"); shift 2 ;;
    --issues) CHECK_ISSUES=1; shift ;;
    --repo) REPO="${2:?--repo needs owner/repo}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1" >&2; usage >&2; exit 1 ;;
  esac
done

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT" || { echo "ERROR cannot cd to $ROOT" >&2; exit 2; }

if [ -z "$POLICY" ]; then
  for cand in AGENTS.md CLAUDE.md; do
    [ -f "$cand" ] && { POLICY="$cand"; break; }
  done
fi
if [ -z "$POLICY" ] || [ ! -f "$POLICY" ]; then
  echo "ERROR no policy file found (looked for AGENTS.md, CLAUDE.md under $ROOT)" >&2
  exit 1
fi

TMP="$(mktemp -d)" || { echo "ERROR mktemp failed" >&2; exit 2; }
trap 'rm -rf "$TMP"' EXIT

# Each field with any tab, CR or newline folded to a space, so a row is always
# the five fields the header promises (#462): a tab inside a claim split its
# row into six, and a consumer holding rows to five refused the whole file.
# check_commands already made its claims TSV-safe; this holds every class.
emit() {
  local out="" field
  for field in "$1" "$2" "$3" "$4" "$5"; do
    field="${field//$'\t'/ }"
    field="${field//$'\r'/ }"
    field="${field//$'\n'/ }"
    out="${out:+$out$'\t'}$field"
  done
  printf '%s\n' "$out"
}

# --- path claims ----------------------------------------------------------
# A backticked token is a path claim when it contains a slash or ends in a known
# source extension. Tokens with shell metacharacters, whitespace of any kind
# (a tab or a CR as well as a space, #462), or placeholder brackets are prose,
# not paths.
check_paths() {
  local f="$1" line tok
  # The backticks are regex literals — this greps Markdown code spans out of a
  # doc — so single quotes are correct and expansion is not wanted.
  # shellcheck disable=SC2016
  grep -oE '`[^`]+`' "$f" 2>/dev/null | sed -e 's/^`//' -e 's/`$//' | sort -u \
    | grep -vE '[[:space:]<>*$|(){}]' \
    | grep -E '/|\.(py|js|ts|tsx|php|go|rb|sh|json|toml|yaml|yml|md|service|timer|sql)$' \
    >"$TMP/paths" || true
  while IFS= read -r tok; do
    [ -n "$tok" ] || continue
    # Strip a trailing slash and a leading ./ so `src/core/` matches the dir.
    local p="${tok#./}"; p="${p%/}"
    case "$p" in
      /*|~*|http*) emit UNVERIFIABLE path "$f" "$tok" "absolute or remote — outside the repo"; continue ;;
    esac
    if [ -e "$p" ]; then
      emit TRUE path "$f" "$tok" "exists"
    elif git ls-files --error-unmatch "$p" >/dev/null 2>&1; then
      emit TRUE path "$f" "$tok" "tracked by git"
    elif [ -n "$(git ls-files -- "*$p" 2>/dev/null | head -1)" ]; then
      emit UNVERIFIABLE path "$f" "$tok" "not at this path; a suffix match exists — likely moved"
    else
      emit UNVERIFIABLE path "$f" "$tok" "absent here — illustrative, downstream, or stale; confirm before removing"
    fi
  done <"$TMP/paths"
}

# --- link claims ----------------------------------------------------------
check_links() {
  local f="$1" raw dir tgt
  dir="$(dirname "$f")"; [ "$dir" = "." ] && dir=""
  grep -oE '\]\([^)]+\)' "$f" 2>/dev/null \
    | sed -e 's/^](//' -e 's/)$//' -e 's/#.*$//' \
    | grep -vE '^(https?:|mailto:|//|$)' \
    | grep -vE '[<>*]|, ' | sort -u >"$TMP/links" || true
  while IFS= read -r raw; do
    [ -n "$raw" ] || continue
    case "$raw" in
      /*) tgt="${raw#/}" ;;
      *) tgt="${dir:+$dir/}$raw" ;;
    esac
    # Collapse a single leading ../ pair produced by dir-relative joining.
    while case "$tgt" in *?/../*) true ;; *) false ;; esac; do
      tgt="$(printf '%s' "$tgt" | sed -e 's|[^/][^/]*/\.\./||')"
    done
    if [ -e "$tgt" ]; then
      emit TRUE link "$f" "$raw" "resolves to $tgt"
    else
      emit FALSE link "$f" "$raw" "resolves to $tgt, which does not exist"
    fi
  done <"$TMP/links"
}

# --- command claims -------------------------------------------------------
# A documented command that no longer exists is the highest-cost stale fact in a
# policy file: an agent runs it, it fails, and the whole file loses authority.
#
# A documented command also carries where it runs. `cd frontend && npm run build`
# is the ordinary shape of a monorepo's frontend build, and the manifest that
# decides it is frontend/package.json — resolving it against the root one turns a
# correct claim into FALSE, the single verdict this skill deletes on. So peel the
# directory-scoping prefixes off and resolve the manifest where the command says
# it runs.

# Join a directory segment onto an accumulated prefix; an absolute segment wins.
join_dir() {
  case "$2" in
    /*) printf '%s' "$2" ;;
    *) if [ -n "$1" ]; then printf '%s/%s' "$1" "$2"; else printf '%s' "$2"; fi ;;
  esac
}

check_commands() {
  local f="$1" line runner target found dir base where i n
  local -a toks
  # Scan only code context — inline backticks and fenced blocks. Scanning prose
  # matches English ("make it possible", "just once") and produces confident
  # nonsense; a documented command lives in code formatting or it isn't one.
  #
  # Fences by CommonMark's rule, ported from measure-context.sh's link walk
  # (#468): a run of 3+ backticks or tildes indented under 4 spaces opens one,
  # unless a backtick opener's info string holds a backtick (then the line is a
  # code span, e.g. ```json```); it closes only on a run of its own character
  # at least as long, with nothing after it. A naive toggle let a quoted ```
  # line close a ```` block and read the rest of the file inside out. The
  # indent rule is CommonMark's, as measure-context.sh's is; the gate walks'
  # fence_toggle takes any indent, for a fence inside a list item.
  LC_ALL=C awk '
    {
      line = $0
      sub(/\r$/, "", line)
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
        if (!fence && !(fchar == "`" && index(info, "`") > 0)) {
          fence = 1; ffchar = fchar; frun = run; next
        }
        if (fence && fchar == ffchar && run >= frun && info ~ /^[ \t]*$/) {
          fence = 0; next
        }
      }
      if (fence) { print line; next }
      while (match(line, /`[^`]+`/)) {
        print substr(line, RSTART + 1, RLENGTH - 2)
        line = substr(line, RSTART + RLENGTH)
      }
    }
  ' "$f" >"$TMP/code" 2>/dev/null || : >"$TMP/code"
  # Capture any leading `cd <dir> &&` chain (optionally inside a subshell) and a
  # directory-scoping flag between the runner and its target, so the parser below
  # can see where the command runs. sed then normalises whitespace and pads `&&`,
  # which both keeps the emitted claim TSV-safe (a literal tab would split a row)
  # and lets the parser split on single spaces.
  grep -oE '(\()?((cd|pushd)[[:space:]]+[^[:space:]&|;()]+[[:space:]]*&&[[:space:]]*)*\b(make|just|npm run|pnpm run|yarn|uv run|poetry run|composer)[[:space:]]+((-C|--directory|--prefix)([[:space:]]+|=)[^[:space:]&|;()]+[[:space:]]+)?[a-zA-Z0-9:_-]+' "$TMP/code" 2>/dev/null \
    | sed -e 's/^(//' -e 's/&&/ \&\& /g' -e 's/[[:space:]][[:space:]]*/ /g' \
          -e 's/^ //' -e 's/ $//' \
    | sort -u >"$TMP/cmds" || true
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    toks=()
    IFS=' ' read -r -a toks <<<"$line"
    n="${#toks[@]}"
    i=0
    dir=""
    # Peel `cd <dir> &&` / `pushd <dir> &&`, including a chain of them.
    while [ "$i" -lt "$n" ]; do
      case "${toks[$i]}" in
        cd|pushd) ;;
        *) break ;;
      esac
      # Needs `<dir> && <runner> <target>` still to come, or it is not a prefix.
      if [ $((i + 3)) -ge "$n" ] || [ "${toks[$((i + 2))]}" != "&&" ]; then break; fi
      dir="$(join_dir "$dir" "${toks[$((i + 1))]}")"
      i=$((i + 3))
    done
    # Two-word runners (`npm run`, `uv run`) consume a second token.
    runner="${toks[$i]:-}"
    case "$runner" in
      npm|pnpm|uv|poetry) runner="$runner ${toks[$((i + 1))]:-}"; i=$((i + 2)) ;;
      *) i=$((i + 1)) ;;
    esac
    # A directory-scoping flag moves the authoritative manifest exactly as `cd`
    # does — `make -C frontend dist` is decided by frontend/Makefile. Deferred:
    # `npm --prefix <dir> run x` puts the flag before `run`, so the extraction
    # never matches it at all; that is a silent miss, not a false FALSE, and
    # widening the runner pattern to cover it is a larger change than this fix.
    case "${toks[$i]:-}" in
      -C|--directory|--prefix)
        if [ -n "${toks[$((i + 1))]:-}" ]; then
          dir="$(join_dir "$dir" "${toks[$((i + 1))]}")"
          i=$((i + 2))
        fi ;;
      --directory=*|--prefix=*)
        dir="$(join_dir "$dir" "${toks[$i]#*=}")"; i=$((i + 1)) ;;
    esac
    target="${toks[$i]:-}"
    case "$target" in
      ""|-*)
        # `make -C frontend` scopes a directory and names no target. Reporting
        # FALSE for a target called `-C` is the same false FALSE in miniature.
        emit UNVERIFIABLE command "$f" "$line" "no target named — a bare runner or a flag"
        continue ;;
    esac
    base=""
    where="this repo"
    if [ -n "$dir" ]; then
      dir="${dir#./}"; dir="${dir%/}"
      [ "$dir" = "." ] && dir=""
    fi
    if [ -n "$dir" ]; then
      case "$dir" in
        /*|~*|*'$'*|*'<'*|*'>'*|*'*'*)
          emit UNVERIFIABLE command "$f" "$line" "runs in '$dir' — outside this checkout or a placeholder; no manifest to resolve against"
          continue ;;
      esac
      if [ ! -d "$dir" ]; then
        # The checkout refutes this one: the directory the command changes into
        # is not here, so the command cannot run as documented. Blame the
        # directory, not the runner — that is the half the operator must fix.
        emit FALSE command "$f" "$line" "no directory '$dir' in this repo — the command cannot run as written"
        continue
      fi
      base="$dir/"
      where="$dir"
    fi
    # Built-in subcommands are not manifest entries. `composer install` and
    # `yarn add` are always valid and would otherwise report FALSE forever.
    case "$runner $target" in
      "composer install"|"composer update"|"composer require"|"composer remove"\
      |"composer validate"|"composer outdated"|"composer show"|"composer audit"\
      |"composer dump-autoload"|"composer run-script"|"composer create-project"\
      |"yarn install"|"yarn add"|"yarn remove"|"yarn upgrade"|"yarn why")
        emit TRUE command "$f" "$line" "built-in subcommand"
        continue ;;
    esac
    found=""
    case "$runner" in
      make)
        [ -f "${base}Makefile" ] && grep -qE "^${target}[[:space:]]*:" "${base}Makefile" && found="${base}Makefile" ;;
      just)
        [ -f "${base}justfile" ] && grep -qE "^${target}([[:space:]]|:)" "${base}justfile" && found="${base}justfile" ;;
      "npm run"|"pnpm run"|yarn)
        [ -f "${base}package.json" ] && grep -qE "\"$target\"[[:space:]]*:" "${base}package.json" && found="${base}package.json" ;;
      composer)
        [ -f "${base}composer.json" ] && grep -qE "\"$target\"[[:space:]]*:" "${base}composer.json" && found="${base}composer.json" ;;
      "uv run"|"poetry run")
        # A console script, a module, or an installed tool — several legitimate
        # shapes, so confirm presence rather than claim absence.
        if grep -rqE "(^|[\"'[:space:]])${target}[\"'[:space:]]*=" "${base}pyproject.toml" 2>/dev/null; then
          found="${base}pyproject.toml"
        elif [ -x "${base}.venv/bin/$target" ]; then
          found="${base}.venv/bin/$target"
        fi ;;
    esac
    if [ -n "$found" ]; then
      emit TRUE command "$f" "$line" "defined in $found"
      continue
    fi
    # FALSE only when the manifest that would define the target actually exists.
    # No Makefile at all means the command belongs to a different repo or a
    # different era — stale, but not refuted. A directory that exists but holds
    # no manifest is the same case, one level down.
    case "$runner" in
      make)
        if [ -f "${base}Makefile" ]; then
          emit FALSE command "$f" "$line" "no '$target' target in ${base}Makefile"
        else
          emit UNVERIFIABLE command "$f" "$line" "no Makefile in $where — may document another surface"
        fi ;;
      just)
        if [ -f "${base}justfile" ]; then
          emit FALSE command "$f" "$line" "no '$target' recipe in ${base}justfile"
        else
          emit UNVERIFIABLE command "$f" "$line" "no justfile in $where"
        fi ;;
      "npm run"|"pnpm run"|yarn)
        if [ -f "${base}package.json" ]; then
          emit FALSE command "$f" "$line" "no '$target' script in ${base}package.json"
        else
          emit UNVERIFIABLE command "$f" "$line" "no package.json in $where"
        fi ;;
      composer)
        if [ -f "${base}composer.json" ]; then
          emit FALSE command "$f" "$line" "no '$target' script in ${base}composer.json"
        else
          emit UNVERIFIABLE command "$f" "$line" "no composer.json in $where"
        fi ;;
      *)
        emit UNVERIFIABLE command "$f" "$line" "no declaration found; may be a module or installed tool — run it" ;;
    esac
  done <"$TMP/cmds"
}

# --- systemd unit claims --------------------------------------------------
check_units() {
  local f="$1" unit
  grep -oE '\b[a-zA-Z0-9_.-]+\.(service|timer)\b' "$f" 2>/dev/null | sort -u >"$TMP/units" || true
  while IFS= read -r unit; do
    [ -n "$unit" ] || continue
    if [ -n "$(git grep -l -F "$unit" -- . ':!'"$f" 2>/dev/null | head -1)" ]; then
      emit TRUE unit "$f" "$unit" "referenced elsewhere in the repo"
    else
      emit UNVERIFIABLE unit "$f" "$unit" "named only here — verify against the host, not the repo"
    fi
  done <"$TMP/units"
}

# --- GitHub issue claims --------------------------------------------------
# The repo a short `<word>#N` would have to name to be this repo's #N: --repo,
# else gh's own inference. Resolved once, lazily, and only when a short
# reference turns up, since it costs a gh call. Empty when neither answers.
# Sets CURRENT_REPO rather than printing it: called as "$(…)", the cache would
# live in a subshell and every short reference would ask gh again (CR 844).
CURRENT_REPO=""
CURRENT_KNOWN=0
resolve_current_repo() {
  if [ "$CURRENT_KNOWN" -eq 0 ]; then
    CURRENT_KNOWN=1
    if [ -n "$REPO" ]; then
      CURRENT_REPO="$REPO"
    elif [ -n "$GH_STOPPED" ]; then
      CURRENT_REPO=""
    elif CURRENT_REPO="$(gh repo view --json nameWithOwner --jq .nameWithOwner 2>"$TMP/gh-err")"; then
      :
    else
      gh_failed $?
      CURRENT_REPO=""
    fi
  fi
}

# Why gh couldn't answer, from its exit code and the stderr in $TMP/gh-err
# [measured, gh 2.105.0, 2026-12-12]. A failure that would repeat for every
# reference (no token, a bad one, a spent rate limit) stops gh (gh_stop) and
# is printed once (#755): before, each one became UNVERIFIABLE with nothing
# saying why. Anything else is about this reference: GH_WHY says what.
# Sets variables, so it is never called as "$(…)" (CR 844's trap). $2 names
# the repo asked; $3 is set when the reference was a bare #N, the only shape
# that can be another repo's number written without its owner (CR 4137).
GH_STOPPED=""
GH_WHY=""
GH_WARNED=""
gh_failed() {
  local rc="$1" where="${2:-this repo}" bare="${3:-}" err
  err="$(tr '\n' ' ' <"$TMP/gh-err" 2>/dev/null)" || err=""
  GH_WHY=""
  case "$rc:$err" in
    4:* | *"(HTTP 401)"* | *"gh auth login"*) gh_stop "gh is not authenticated: no GH_TOKEN, or one GitHub refused (see using-github-cli)" ;;
    *"rate limit"* | *"(HTTP 429)"*) gh_stop "GitHub's API rate limit is spent; re-run once it resets" ;;
    *"(HTTP 404)"*)
      GH_WHY="no issue or PR by that number in $where that this token can see"
      if [ -n "$bare" ]; then
        GH_WHY="$GH_WHY (missing, private, or another repo's number written bare)"
      else
        GH_WHY="$GH_WHY (missing or private)"
      fi ;;
    *"(HTTP 410)"*) GH_WHY="deleted (HTTP 410)" ;;
    *"expand placeholder"*) GH_WHY="neither --repo nor gh names this repo; pass --repo" ;;
    *) GH_WHY="gh failed (exit $rc): ${err:-no message}" ;;
  esac
}
# gh can answer nothing more this run: every reference from here is "not
# checked: <why>", and why is printed once, however many files are read.
gh_stop() {
  GH_STOPPED="$1"
  if [ -z "$GH_WARNED" ]; then
    GH_WARNED=1
    echo "WARN --issues: $GH_STOPPED; issue references are not checked" >&2
  fi
}
# One reference's row once gh has stopped: the wording lives here alone.
emit_not_checked() {
  emit UNVERIFIABLE issue "$1" "$2" "not checked: $GH_STOPPED"
}
# gh api's own placeholder: the repo gh infers, as `gh issue view` without --repo.
INFERRED='{owner}/{repo}'

check_issues() {
  local f="$1" ref slug num state word name rc where bare
  [ "$CHECK_ISSUES" -eq 1 ] || return 0
  # No gh is the same "can't answer anything" as no token (CR 4136): every
  # reference still gets its row, so the TSV can't pass for one with none.
  if [ -z "$GH_STOPPED" ] && ! command -v gh >/dev/null 2>&1; then
    gh_stop "gh is not installed (see using-github-cli)"
  fi
  # Three shapes: owner/repo#N, a bare #N, and a short <word>#N (#461). The
  # reference grammar is _sentences.REF's, spelled identically (#438); the
  # owner group in it needs a slash, so `watcher#368` matched it as a bare
  # #368 and was resolved against THIS repo — a confident TRUE about the
  # wrong issue. The leading word run, outside that grammar, captures the
  # <word> a bare match follows, as _sentences reads it from the text before.
  grep -oE '[A-Za-z0-9_.-]*(\b[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#[0-9]+' "$f" >"$TMP/issue-tokens" 2>/dev/null \
    || : >"$TMP/issue-tokens"
  : >"$TMP/issues"
  while IFS= read -r ref; do
    case "$ref" in
      */*|'#'*) printf '%s\n' "$ref" >>"$TMP/issues"; continue ;;
    esac
    num="${ref##*#}"
    # Read as _sentences._short_repo reads it (CR 434), so the two readers of
    # one reference agree: emphasis and dots trimmed, and a word with no
    # letter, or one naming this repo's own item (PR#12, GH#12), is #N.
    word="${ref%#*}"
    word="$(printf '%s' "$word" | sed -e 's/^[_.-]*//' -e 's/[_.-]*$//')"
    case "$(printf '%s' "$word" | tr '[:upper:]' '[:lower:]')" in
      *[a-z]*) ;;
      *) printf '#%s\n' "$num" >>"$TMP/issues"; continue ;;
    esac
    case "$(printf '%s' "$word" | tr '[:upper:]' '[:lower:]')" in
      pr|gh|issue|issues|bug|pull) printf '#%s\n' "$num" >>"$TMP/issues"; continue ;;
    esac
    resolve_current_repo
    name="${CURRENT_REPO##*/}"
    if [ -n "$name" ] && [ "$(printf '%s' "$word" | tr '[:upper:]' '[:lower:]')" = \
         "$(printf '%s' "$name" | tr '[:upper:]' '[:lower:]')" ]; then
      # This repo's own #N, written short: resolved, and keyed, as a bare #N.
      printf '#%s\n' "$num" >>"$TMP/issues"
    elif [ -n "$name" ]; then
      printf 'SHORT\t%s#%s\n' "$word" "$num" >>"$TMP/issues"
    else
      printf 'NOREPO\t%s#%s\n' "$word" "$num" >>"$TMP/issues"
    fi
  done <"$TMP/issue-tokens"
  sort -u "$TMP/issues" -o "$TMP/issues"
  while IFS= read -r ref; do
    [ -n "$ref" ] || continue
    case "$ref" in
      SHORT$'\t'*)
        ref="${ref#*$'\t'}"
        emit UNVERIFIABLE issue "$f" "$ref" "short cross-repo reference $ref: no owner, so it can't be resolved; write owner/$ref"
        continue ;;
      NOREPO$'\t'*)
        ref="${ref#*$'\t'}"
        if [ -n "$GH_STOPPED" ]; then
          emit_not_checked "$f" "$ref"
          continue
        fi
        emit UNVERIFIABLE issue "$f" "$ref" "short reference $ref: neither --repo nor gh names this repo, so whether it is this repo's #${ref##*#} or another's can't be told; pass --repo, or write owner/$ref"
        continue ;;
    esac
    num="${ref##*#}"
    slug="${ref%#*}"
    [ -z "$slug" ] && slug="$REPO"
    if [ -n "$GH_STOPPED" ]; then
      emit_not_checked "$f" "$ref"
      continue
    fi
    # REST, not `gh issue view`: below gh v2.78.0 that asks for the removed
    # projectCards field and fails on every issue (cli/cli#11514), while this
    # answers alike at every version (#755). It answers a PR's number too.
    [ -n "$slug" ] || slug="$INFERRED"
    # Not `if !`: under it, $? is the negation, and gh_failed needs gh's code.
    if state="$(gh api "repos/$slug/issues/$num" --jq .state 2>"$TMP/gh-err")"; then
      :
    else
      rc=$? where="$slug" bare=""
      [ "$slug" != "$INFERRED" ] || where="this repo"
      case "$ref" in '#'*) bare=1 ;; esac
      gh_failed "$rc" "$where" "$bare"
      if [ -n "$GH_STOPPED" ]; then
        emit_not_checked "$f" "$ref"
      else
        emit UNVERIFIABLE issue "$f" "$ref" "$GH_WHY"
      fi
      continue
    fi
    case "$state" in
      open) emit TRUE issue "$f" "$ref" "open" ;;
      closed) emit TRUE issue "$f" "$ref" "closed — check whether the prose still describes it as pending" ;;
      *) emit UNVERIFIABLE issue "$f" "$ref" "gh answered an unknown state: ${state:-nothing}" ;;
    esac
  done <"$TMP/issues"
}

# ${EXTRA[@]+...} guards the empty-array case, which `set -u` treats as unbound
# on bash 3.2 (still the system bash on macOS).
for f in "$POLICY" ${EXTRA[@]+"${EXTRA[@]}"}; do
  [ -f "$f" ] || { echo "WARN skipping $f — not a file" >&2; continue; }
  check_paths "$f"
  check_links "$f"
  check_commands "$f"
  check_units "$f"
  check_issues "$f"
done
