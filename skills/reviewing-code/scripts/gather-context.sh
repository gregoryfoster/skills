#!/usr/bin/env bash
# gather-context.sh
# Prints a structured summary of current repo state for use during code review.
# Detects the git project root automatically; safe to invoke from any directory.
#
# One script for every stack (#536). It detects the stack with its own copy of
# detect-stack.sh, prints a `=== Stack ===` section naming what it found and
# each references/stack-*.md the review loads, then runs each stack's checks
# where its toolchain is, informationally: a failure is a Phase 3 finding,
# never this script's exit.
#
#   uv        ruff check, and an import check through detect-import-targets.sh
#   composer  composer validate at the root and at each tracked themes/*/ or
#             plugins/*/ composer.json, and php -l on changed PHP files
#   any       the repo's own scripts/shellcheck.sh, or a line saying it has none
#
# It runs no test suite (decision 2 of docs/plans/2026-12-16-reviewing-code-
# fold.md): the ship gate owns the full run.
#
# detect-stack.sh and detect-import-targets.sh are byte-equal copies of
# shipping-work's, held so by test_content_invariants.py: a skill may not
# reach into another skill's scripts, and review and ship must agree on the
# stack and the import target.
#
# Usage: bash <SKILL_SCRIPTS>/gather-context.sh [--help]
# Exit codes: 0 = success; 2 = an argument other than --help (#549), or a
# detection that could not run: detect-stack.sh missing or failing, the
# tracked-file listing failing, mktemp failing. A review never falls back to
# the baseline silently.
set -euo pipefail

# This script's own directory, where its helpers are, through the symlink
# chain first (CR 1865, as pre-ship.sh does): a consumer's per-script symlink
# puts this file's link in a directory with no detect-stack.sh beside it,
# while the target has every helper. `cd -P`, not a logical cd: through a
# .claude/skills/<dir-link> prefix a relative link's `..` must cross the
# directory link as the kernel does, not by spelling.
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
SCRIPT_DIR=$(cd -P "$(dirname "$_self")" && pwd -P) || {
  echo "ERROR: could not resolve this script's directory (from $_self)" >&2
  exit 2
}

if [[ "${1:-}" == "--help" ]]; then
  echo "Usage: bash \"$0\""
  echo ""
  echo "Prints git status, staged/unstaged diffs, recent commits, and changed files."
  echo "Automatically resolves the git project root regardless of invocation directory."
  echo ""
  echo "Then a Stack section: what detect-stack.sh found (with no pyproject.toml"
  echo "at the root, also one directory down, as 'nested'), any tracked systemd"
  echo "unit or alembic.ini, .skills/deploy_command if set, and one 'load' line"
  echo "per references/stack-*.md the review reads. Then each stack's checks,"
  echo "informationally: ruff and an import check with uv; composer validate"
  echo "and php -l on changed PHP files with composer; and in any repo its own"
  echo "scripts/shellcheck.sh, or 'shellcheck: not configured'. No test suite"
  echo "runs."
  echo ""
  echo "Changed files run from the merge base with the first of origin/HEAD,"
  echo "origin/main, origin/master, main and master that has one, or with"
  echo "@{upstream} when none does, plus the working tree and untracked files."
  echo "When that merge base is HEAD itself, or there is none, the list is the"
  echo "working tree only, and its header says why. The context-budget block"
  echo "measures from the same base."
  echo ""
  echo "Takes no arguments: a range or base is refused, not ignored. To review"
  echo "another range, run git diff --name-only <range> yourself."
  echo ""
  echo "Exit codes:"
  echo "  0 = success"
  echo "  2 = an argument other than --help, or a detection that could not run"
  echo "      (detect-stack.sh missing or failing, git ls-files failing)"
  exit 0
fi

if [[ $# -gt 0 ]]; then
  echo "gather-context.sh: unexpected argument '$1'; it takes none but --help." >&2
  echo "Changed files already run from the branch's merge base; for another range, run git diff --name-only <range> yourself." >&2
  exit 2
fi

PROJECT_ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
cd "$PROJECT_ROOT"

# --- Review base (#389, #549) ------------------------------------------------
# One merge base, resolved here and read twice: by the changed-files list and
# by the context-budget block's --base. A review whose changes are already
# committed — a batch branch, a PR branch, anything but a dirty tree — diffs
# empty against HEAD. The list was the working tree alone until #549, so a
# fully committed branch showed nothing to review and said nothing; the budget
# block, on HEAD until #389, stayed silent through three review rounds while
# one batch branch added ~150 tokens to AGENTS.md (#169 was the cadence's
# sighting of the same default).
#
# The default branch comes before @{upstream} (#389). On a branch pushed with
# -u the upstream IS HEAD, so trying it first diffed nothing on every PR
# branch; after a further local commit it diffed only the unpushed tail.
# origin/HEAD leads: a local main is often stale, and a branch cut from a
# fresher origin/main would then count other people's commits as its own
# (CR 696). It also covers a clone with no local main. origin/main and
# origin/master follow it, because a checkout made with `git init` + `remote
# add` + `fetch` has no origin/HEAD (CR 698). On main itself, origin/HEAD's
# merge base is the last push, which is the base.
#
# The first ref with any merge base decides, even when that base is HEAD
# itself (CR 1805). Skipping such a ref fell through to staler ones: a branch
# freshly cut from origin/main, its work still uncommitted, took a stale local
# main as its base and listed other people's commits. A base of HEAD means no
# commit lies beyond that ref, and the list is the working tree alone. So
# @{upstream} is read only when no default-branch ref has a merge base, as in
# a repo whose default branch has another name, or a shallow clone.
#
# _cd_why says why the list is the working tree only, for its header and its
# empty line: HEAD is its own merge base (CR 1788), a shallow clone's fetched
# history holds no merge base (CR 1812), or no candidate shares history with
# HEAD at all. In a shallow clone the default branch's merge base can lie
# beyond the fetched history, so reaching @{upstream} there says so: its base
# is the last push, not the branch's fork point.
_cd_base=""
_cd_head=$(git rev-parse HEAD 2>/dev/null) || _cd_head=""
for _ref in origin/HEAD origin/main origin/master main master "@{upstream}"; do
  _cd_base=$(git merge-base HEAD "$_ref" 2>/dev/null) && [ -n "$_cd_base" ] && break
  _cd_base=""
done
[ -n "$_cd_base" ] || _cd_base=HEAD
_cd_ref=HEAD _cd_why="" _cd_fix="; name the review scope explicitly"
if [ "$_cd_base" = HEAD ]; then
  _cd_why="none of origin/HEAD, origin/main, origin/master, main, master or @{upstream} shares history with HEAD here"
elif [ "$_cd_base" = "$_cd_head" ]; then
  _cd_base=HEAD
  _cd_why="HEAD is its own merge base with $_ref, so no commit lies beyond it"
else
  _cd_ref=$_ref
fi
if [ "$_ref" = "@{upstream}" ] &&
  [ "$(git rev-parse --is-shallow-repository 2>/dev/null)" = true ]; then
  if [ "$_cd_base" = HEAD ]; then
    _cd_why="shallow clone: no merge base in fetched history; git fetch --unshallow, or name the range"
    _cd_fix=""
  else
    _cd_ref="@{upstream}; shallow clone: no default-branch merge base in fetched history"
  fi
fi

# --- Stack detection (#536) ---------------------------------------------------
# Before any section prints, so a detection that cannot run stops the script
# rather than leaving a review that silently lost its stack.
TMP=$(mktemp -d) || { echo "ERROR: mktemp failed" >&2; exit 2; }
trap 'rm -rf "$TMP"' EXIT

DETECT="$SCRIPT_DIR/detect-stack.sh"
if [[ ! -f "$DETECT" ]]; then
  echo "ERROR: detect-stack.sh is missing beside this script ($SCRIPT_DIR)." >&2
  echo "       The review cannot tell which references and checks this repo needs." >&2
  exit 2
fi
DETECT_RC=0
bash "$DETECT" --nested >"$TMP/stack" || DETECT_RC=$?
if [[ $DETECT_RC -ne 0 ]]; then
  echo "ERROR: detect-stack.sh failed (exit $DETECT_RC); its error is above." >&2
  exit 2
fi
STACK=()
while IFS= read -r line; do
  [[ -n "$line" ]] && STACK+=("$line")
done <"$TMP/stack"
has() {
  local line
  for line in ${STACK[@]+"${STACK[@]}"}; do
    [[ "$line" == "$1" ]] && return 0
  done
  return 1
}
# Whether a project one directory down was found (#914): any, or one named $1.
# Its lines are `nested<TAB>name<TAB>dir`, and only a repo with no root
# pyproject.toml has them.
has_nested() {
  local line
  for line in ${STACK[@]+"${STACK[@]}"}; do
    [[ "$line" == "nested	${1:+$1	}"* ]] && return 0
  done
  return 1
}

# Tracked systemd units and alembic.ini key two clause sets on what the repo
# has, not on its framework (decision 6): processor runs units with no
# framework. Tracked, and present in the tree, never through a submodule: a
# repo reviews only its own code. GIT_LITERAL_PATHSPECS=0 and
# GIT_ICASE_PATHSPECS=0 for the reasons the composer lister below gives.
TRACKED_RC=0
GIT_LITERAL_PATHSPECS=0 GIT_ICASE_PATHSPECS=0 git ls-files -z -- \
  ':(glob)**/*.service' ':(glob)**/*.timer' ':(glob)**/alembic.ini' \
  >"$TMP/tracked" 2>"$TMP/tracked.err" || TRACKED_RC=$?
if [[ $TRACKED_RC -ne 0 ]]; then
  echo "ERROR: git ls-files for systemd units and alembic.ini failed (exit $TRACKED_RC):" >&2
  cat "$TMP/tracked.err" >&2
  exit 2
fi
UNITS=0 ALEMBIC=0
while IFS= read -r -d '' f; do
  [[ -f "$f" ]] || continue
  case $f in
    alembic.ini | */alembic.ini) ALEMBIC=1 ;;
    *) UNITS=1 ;;
  esac
done <"$TMP/tracked"

# .skills/deploy_command turns stack-service.md's Deploy-artifacts clause.
# Read here, or in the primary checkout, where shipping-work reads it.
KNOB=0
if [[ -e .skills/deploy_command ]]; then
  KNOB=1
else
  PRIMARY_RC=0
  git worktree list --porcelain >"$TMP/worktrees" 2>/dev/null || PRIMARY_RC=$?
  if [[ $PRIMARY_RC -eq 0 ]]; then
    PRIMARY=$(sed -n '1s/^worktree //p' "$TMP/worktrees")
    if [[ -n "$PRIMARY" && -e "$PRIMARY/.skills/deploy_command" ]]; then
      KNOB=1
    fi
  fi
fi

echo "=== Project root ==="
echo "$PROJECT_ROOT"

echo ""
echo "=== Branch ==="
git branch --show-current 2>/dev/null || true

echo ""
echo "=== Git status ==="
git status --short

echo ""
echo "=== Staged diff ==="
git diff --staged --stat 2>/dev/null || true

echo ""
echo "=== Unstaged diff ==="
git diff --stat 2>/dev/null || true

echo ""
echo "=== Recent commits ==="
git log --oneline -10 2>/dev/null || true

# Changed files: since the review base, plus the working tree and untracked
# files, deduplicated (#549). Never silent: an empty list says so and why, and
# a git that failed is reported rather than read as "nothing changed". Unlike
# the sections above, git's stderr is kept: this list's emptiness is a claim.
# core.quotePath=false lists a non-ASCII path as named, where git's default
# C-quotes it and the php -l step's `\.php$` filter then drops it; the `--`
# keeps a file named HEAD from making the base ambiguous (CR 1807).
echo ""
if [ "$_cd_base" = HEAD ]; then
  echo "=== Changed files (working tree vs HEAD only: $_cd_why) ==="
else
  echo "=== Changed files (since merge base ${_cd_base:0:12} ($_cd_ref), plus the working tree) ==="
fi
_cf_rc=0
CHANGED=$(
  rc=0
  git -c core.quotePath=false diff --name-only "$_cd_base" -- || rc=1
  git -c core.quotePath=false diff --name-only --staged "$_cd_base" -- || rc=1
  git -c core.quotePath=false ls-files --others --exclude-standard -- || rc=1
  exit "$rc"
) || _cf_rc=$?
CHANGED=$(printf '%s\n' "$CHANGED" | sort -u | sed '/^$/d')
[ -z "$CHANGED" ] || echo "$CHANGED"
if [ "$_cf_rc" -ne 0 ]; then
  echo "(incomplete: git failed listing changes against $_cd_base; its error is on stderr)"
elif [ -z "$CHANGED" ] && [ "$_cd_base" = HEAD ]; then
  echo "(none: the working tree is clean, and no commit is listed: $_cd_why$_cd_fix)"
elif [ -z "$CHANGED" ]; then
  echo "(none: nothing differs from the merge base, and the working tree is clean)"
fi

# --- Stack: what was found, and what the review loads (#536) ------------------
echo ""
echo "=== Stack ==="
LOAD=()
for line in ${STACK[@]+"${STACK[@]}"}; do
  echo "$line"
done
[[ $UNITS -eq 1 ]] && echo "tracks	systemd-units"
[[ $ALEMBIC -eq 1 ]] && echo "tracks	alembic"
[[ $KNOB -eq 1 ]] && echo "knob	deploy_command"
# The Python clauses key on a Python repo, not on uv (CR 4716): a pip or
# Poetry project still has Pydantic models, datetimes and Alembic revisions.
# The uv checks below run only with uv at the root: a nested project (#914)
# loads its references, and the reviewer runs its checks in its directory.
if has "toolchain	uv" || has "framework	fastapi" || has "framework	click" ||
  has "undetermined	framework" || has_nested || [[ $ALEMBIC -eq 1 ]]; then
  LOAD+=("references/stack-python.md")
fi
[[ $UNITS -eq 1 ]] && LOAD+=("references/stack-service.md")
if has "framework	fastapi" || has_nested fastapi; then
  LOAD+=("references/stack-fastapi.md")
fi
if has "framework	click" || has_nested click; then
  LOAD+=("references/stack-click.md")
fi
has "framework	php" && LOAD+=("references/stack-php.md")
if [[ ${#STACK[@]} -eq 0 && $UNITS -eq 0 && $ALEMBIC -eq 0 ]]; then
  echo "(nothing detected: the review uses SKILL.md alone)"
fi
for ref in ${LOAD[@]+"${LOAD[@]}"}; do
  echo "load	$ref"
done

# --- uv checks (informational) ------------------------------------------------
# Failures here are NOT gather-context errors: they become Phase 3 findings.
# Without uv they are skipped, not the rest of the script: the budget block
# below still runs (CR 1813).
if has "toolchain	uv"; then
  if command -v uv >/dev/null 2>&1; then
    echo ""
    echo "=== ruff check (informational) ==="
    uv run ruff check . 2>&1 || true

    # The resolver is detect-import-targets.sh, byte-equal with the ship
    # gate's, and its exit code is read, not dropped: the old Click variant read
    # it through `done < <(…)`, so a resolver that could not run printed "No
    # import target detected" (#536's harvested note). A target named in
    # .skills/import-targets always runs; one guessed from the [project] name
    # runs only when the tree has it as <name>/ or src/<name>/, as the gate
    # filters it (#537 row 7), since most services package their code as src.
    echo ""
    echo "=== import check (informational) ==="
    IMPORT_RC=0
    if [[ -f "$SCRIPT_DIR/detect-import-targets.sh" ]]; then
      bash "$SCRIPT_DIR/detect-import-targets.sh" >"$TMP/imports" || IMPORT_RC=$?
    else
      IMPORT_RC=127
      echo "detect-import-targets.sh is missing beside this script ($SCRIPT_DIR)." >&2
    fi
    if [[ $IMPORT_RC -ne 0 ]]; then
      echo "(not run: detect-import-targets.sh failed (exit $IMPORT_RC); its error is on stderr)"
    else
      IMPORT_TARGETS=()
      GUESSED_AWAY=()
      while IFS= read -r pkg; do
        [[ -n "$pkg" ]] || continue
        if [[ -e .skills/import-targets || -d "$pkg" || -d "src/$pkg" ]]; then
          IMPORT_TARGETS+=("$pkg")
        else
          GUESSED_AWAY+=("$pkg")
        fi
      done <"$TMP/imports"
      if [[ ${#IMPORT_TARGETS[@]} -gt 0 ]]; then
        for pkg in "${IMPORT_TARGETS[@]}"; do
          echo "--- import $pkg ---"
          uv run python -c "import $pkg" 2>&1 || true
        done
      elif [[ ${#GUESSED_AWAY[@]} -gt 0 ]]; then
        echo "No package named ${GUESSED_AWAY[*]} (from the [project] name) at the root or under src/."
        echo "Skipping. List what to import in .skills/import-targets (e.g. src) to check it."
      else
        echo "No import target detected (no .skills/import-targets and no [project] name in pyproject.toml). Skipping."
      fi
    fi
  else
    echo ""
    echo "uv not installed; skipping ruff and the import check."
  fi
fi

# --- composer checks (informational) -----------------------------------------
#
# Discovery convention: gate-like discovery steps (the `git ls-files` below)
# harden to ERROR/exit 2 on tool failure so a degraded composer-dir list never
# silently narrows the review surface. Reporting-only `git ... 2>/dev/null ||
# true` sites above intentionally degrade-and-continue — a missing diff stat
# is acceptable context, a missing composer dir is not.
if has "toolchain	composer"; then
  # Discover composer dirs: the root's composer.json on the filesystem, then
  # every themes/<name>/ or plugins/<name>/ whose composer.json git tracks
  # (#588, CR 2003). A repo reviews only its own code: a plugin composer
  # installs (gitignored), an untracked theme, a dot-directory and a theme
  # vendored as a submodule are not listed, nor is anything under a symlinked
  # theme directory, which git tracks as one link.
  #
  # THE TWIN: shipping-work's gate lists the same files the same way
  # (detect-stack.sh's `nested`, pre-ship.sh's `nested_dirs`). Skills are
  # self-contained, so this is a copy, and
  # tests/structural/test_composer_reach_parity.py holds the two to the same
  # answers. GIT_LITERAL_PATHSPECS=0 (CR 1861) and GIT_ICASE_PATHSPECS=0
  # (CR 2005): a hook's inherited `--literal-pathspecs` empties a `:(glob)`
  # listing, and `--icase-pathspecs` widens it to Plugins/X/; the explicit glob
  # magic holds against the glob and noglob settings.
  COMPOSER_DIRS=()
  [[ -f composer.json ]] && COMPOSER_DIRS+=(".")

  # Only where there is something to list: a repo with neither directory has
  # nothing nested.
  if [[ -d themes || -d plugins ]]; then
    for parent in themes plugins; do
      LS_RC=0
      GIT_LITERAL_PATHSPECS=0 GIT_ICASE_PATHSPECS=0 git ls-files -z -- ":(glob)$parent/*/composer.json" \
        >"$TMP/ls" 2>"$TMP/ls.err" || LS_RC=$?
      if [[ $LS_RC -ne 0 ]]; then
        echo "ERROR: git ls-files for $parent/*/composer.json failed (exit $LS_RC):" >&2
        cat "$TMP/ls.err" >&2
        exit 2
      fi
      while IFS= read -r -d '' f; do
        # A dot-directory is never a theme (CR 1866).
        case $f in "$parent"/.*) continue ;; esac
        if [[ -f "$f" ]]; then COMPOSER_DIRS+=("${f%/composer.json}"); fi
      done <"$TMP/ls"
    done
  fi

  echo ""
  echo "=== composer validate ==="
  if [[ ${#COMPOSER_DIRS[@]} -eq 0 ]]; then
    echo "No composer.json found. Skipping."
  else
    for dir in "${COMPOSER_DIRS[@]}"; do
      echo "--- $dir ---"
      (cd "$dir" && composer validate --no-check-publish) || echo "FAIL: $dir"
    done
  fi

  echo ""
  echo "=== php -l on changed PHP files ==="
  # Lint only changed PHP files: the changed-files list above, already
  # deduplicated (since the review base, plus the working tree; #549).
  PHP_FILES=$(printf '%s\n' "$CHANGED" | grep -E '\.php$' || true)
  if [[ -z "$PHP_FILES" ]]; then
    echo "No changed PHP files."
  else
    while IFS= read -r file; do
      [[ -z "$file" ]] && continue
      [[ ! -f "$file" ]] && continue
      php -l "$file" || echo "FAIL: $file"
    done <<<"$PHP_FILES"
  fi
fi

# --- shell lint (informational, every stack) (#477) ---------------------------
# The repo's own scripts/shellcheck.sh, with no argument: the whole tree, as its
# CI runs it. That script decides the files and finds the binary, so nothing is
# pinned here. With none, say so: a review that skipped shell lint in silence
# read as one that had done it. The line names the path looked for, because a
# repo may lint its shell inside its own gate instead.
#
# A non-zero exit is findings or a linter that could not run (127 with no uv),
# and the output above the line says which. `-L` too, so a dangling link is a
# failure to report rather than "not configured".
echo ""
echo "=== shellcheck (informational) ==="
if [[ -e scripts/shellcheck.sh || -L scripts/shellcheck.sh ]]; then
  SHELL_RC=0
  bash scripts/shellcheck.sh </dev/null 2>&1 || SHELL_RC=$?
  if [[ $SHELL_RC -eq 0 ]]; then
    echo "shellcheck: passed (scripts/shellcheck.sh)"
  else
    echo "shellcheck: scripts/shellcheck.sh exited $SHELL_RC; its output is above"
  fi
else
  echo "shellcheck: not configured (no scripts/shellcheck.sh)"
fi

# --- Context-budget delta (informational) ------------------------------------
# Delegates to curating-context so the measurement logic lives in one place.
# Silent when that skill isn't vendored here, and never fails this script: a
# context budget is a review signal, not a review gate.
#
# --base is the review base resolved at the top (#389), the one the
# changed-files list runs from.
for _cc in "skills/curating-context/scripts" \
           ".claude/skills/curating-context/scripts" \
           "$HOME/.claude/skills/curating-context/scripts"; do
  if [ -f "$_cc/context-delta.sh" ]; then
    bash "$_cc/context-delta.sh" --base "$_cd_base" || true
    break
  fi
done
