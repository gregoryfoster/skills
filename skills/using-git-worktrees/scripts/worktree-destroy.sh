#!/usr/bin/env bash
# worktree-destroy.sh
# Destroys the worktree for <branch>. Refuses if the branch is NOT merged
# into the base ref AND --descoped <reason> was not supplied (Iron Law).
#
# Usage: bash "<worktree-destroy.sh>" <branch> [--base <ref>] [--descoped <reason>] [--force] [--unlock] [--dry-run] [--help]
# Flags are position-independent: `--force <branch>` and `<branch> --force` are equivalent.
set -euo pipefail

usage() {
  echo "Usage: bash \"$0\" <branch> [--base <ref>] [--descoped <reason>] [--force] [--unlock] [--dry-run]"
  echo ""
  echo "Destroys the worktree for <branch>. Iron Law: refuses if the branch has"
  echo "NOT been merged into the base ref unless --descoped <reason> is supplied."
  echo ""
  echo "Flags may appear before or after <branch>; both orders are equivalent."
  echo "'--force <branch>' and '<branch> --force' do the same thing."
  echo ""
  echo "Worktree lookup:"
  echo "  The branch is looked up in git's worktree registry, so any layout works"
  echo "  ('.worktrees/', '.claude/worktrees/', anywhere else) regardless of how"
  echo "  the directory leaf is named. Only when the branch has no registered"
  echo "  worktree does it fall back to worktree-create.sh's '<root>/<slug>'"
  echo "  scheme, so a mistyped branch still reports a concrete path."
  echo ""
  echo "Side effects:"
  echo "  - If <worktree>/.port exists, kills any process bound to that port"
  echo "    via 'lsof -ti tcp:<port>' (portable to macOS + Linux)."
  echo "  - Kills any process whose argv references the worktree path"
  echo "    (pgrep -f), catching dev-server stragglers that lost their port."
  echo "  - Removes the worktree directory (git worktree remove)."
  echo "  - Runs git worktree prune to clean stale metadata."
  echo ""
  echo "Merge verification:"
  echo "  Refuses if the branch is not an ancestor of the base ref."
  echo "  Default base resolution: .skills/default_branch -> origin's HEAD -> 'main'."
  echo "  The knob is read from the primary checkout, as merge_mode is, so an"
  echo "  untracked one works when this runs from inside a linked worktree."
  echo "  Prefers origin/<base> over local <base> (authoritative remote state)."
  echo ""
  echo "  --base <ref> overrides the default resolution and verifies merge into"
  echo "  the explicit ref instead. The ref is used as-given (no origin/<ref>"
  echo "  preference), so callers can target a local-only integration branch"
  echo "  such as 'batch/<x>' in a multi-agent orchestration. The Iron Law still"
  echo "  applies — the branch must be an ancestor of the supplied ref."
  echo ""
  echo "  Precedence: --descoped takes precedence over --base. If both are"
  echo "  supplied, the merge check is skipped entirely and --base is ignored."
  echo ""
  echo "Merge mode (.skills/merge_mode, read from the primary checkout):"
  echo "  Absent or 'direct': the check above and nothing else. No network."
  echo "  'pr': 'git fetch origin' runs first, so origin/<base> is current. A"
  echo "  failed fetch warns and checks the refs last fetched: a stale ref can"
  echo "  miss a merge, never invent one. When ancestry fails, a squash or"
  echo "  rebase merge is accepted on gh's word: 'gh pr list --head <branch>"
  echo "  --base <base> --state merged' must list a PR whose head is the branch"
  echo "  tip or descends from it, so a branch reused after its PR merged is"
  echo "  not read as merged. gh missing, unauthenticated or failing is exit 2:"
  echo "  the verdict was not reached, which is never 'merged'. --base <ref>"
  echo "  stays ancestry-only, since no PR targets a ref given as-is. A present"
  echo "  but unusable merge_mode is exit 2."
  echo ""
  echo "  --force propagates to 'git worktree remove --force'. Required when the"
  echo "  worktree contains checked-out submodules (git refuses to remove those"
  echo "  without --force). Note: --force ALSO bypasses git's dirty-working-tree"
  echo "  check, so any uncommitted changes in the worktree are discarded. The"
  echo "  Iron Law's merge gate is unaffected — --force only changes removal"
  echo "  mechanics, not merge verification."
  echo ""
  echo "  --unlock releases a 'git worktree lock' before removing. Most destroys"
  echo "  never need it: the Claude Code Agent tool locks each worktree it"
  echo "  provisions but releases the lock when the agent exits, and teardown"
  echo "  runs after that. A lock still present at teardown means the agent is"
  echo "  STILL RUNNING, or died without releasing — so read the reported reason"
  echo "  before reaching for this. --force is NOT the remedy: it is a single -f"
  echo "  and git demands '-f -f' to remove a locked worktree. --unlock is"
  echo "  deliberately narrow — it releases the lock and nothing else, so"
  echo "  uncommitted work still blocks removal."
  echo ""
  echo "  --dry-run reports what would happen — resolved path, base ref, merge"
  echo "  verdict, lock state, the port kill, and the removal command — and"
  echo "  exits WITHOUT side effects. The port line is there because that step"
  echo "  is the only one reaching outside the worktree directory."
  echo "  It exits with the code the real run would: 1 on an Iron Law violation,"
  echo "  2 on a lock with no --unlock. A preview that always succeeds predicts"
  echo "  nothing. Safe to point at a live worktree, including one in use."
  echo "  In pr mode it fetches too, which moves remote-tracking refs only, and"
  echo "  names the merged PR it accepted."
  echo ""
  echo "Does NOT delete the branch ref. Use 'git branch -d <branch>' afterward"
  echo "if you also want to drop the local ref."
  echo ""
  echo "Exit codes:"
  echo "  0  Worktree removed (or --dry-run reported a removable worktree)"
  echo "  1  Iron Law violation (unmerged work without --descoped)"
  echo "  2  Tooling/infra failure (not a git repo, missing arg, worktree not"
  echo "     found, worktree locked without --unlock, target is the worktree this"
  echo "     command runs from, git list/unlock/remove failed, merge_mode"
  echo "     unusable, the primary checkout unresolved for .skills/default_branch,"
  echo "     the worktree root unresolved for a branch with no registered"
  echo "     worktree; in pr mode, gh missing or failing when it is needed)"
}

# One line, not the whole block. The full usage dump is 69 lines here, and it
# printed to stderr directly underneath the ERROR line — so the one line
# carrying the actual diagnosis scrolled off the top, and a `| tail` on the
# output showed nothing but boilerplate. That is how the misdiagnosis in #262
# was lost in the first place. `--help` still prints everything.
usage_hint() {
  echo "Usage: bash \"$0\" <branch> [--base <ref>] [--descoped <reason>] [--force] [--unlock] [--dry-run]"
  echo "  (run with --help for the full description)"
}

# Scan every argument for --help before anything runs — the convention
# worktree-list.sh already states in its own preamble, and which this script
# did not follow: --help was recognised only as $1, so `destroy <branch>
# --help` reported it as an unknown flag (#262).
for arg in "$@"; do
  if [[ "$arg" == "--help" ]]; then
    usage
    exit 0
  fi
done

# <branch> is the first NON-FLAG argument, wherever it falls, rather than a
# blind positional $1. The blind read is what made this script mis-diagnose its
# sibling's habit: `destroy --force <branch>` accepted '--force' AS the branch
# name with no shape check, shifted past it, and handed the real branch to the
# '*)' arm below — so the error named the one token that was correct, and the
# worktree stayed in place. That habit is routine, not exotic: `git worktree
# remove` demands --force for any worktree containing submodules.
DESCOPED=0
DESCOPE_REASON=""
BASE_OVERRIDE=""
FORCE=0
UNLOCK=0
DRY_RUN=0
BRANCH=""
BRANCH_SET=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --descoped)
      DESCOPED=1
      DESCOPE_REASON="${2:-}"
      if [[ -z "$DESCOPE_REASON" ]]; then
        echo "ERROR: --descoped requires a <reason> argument" >&2
        usage_hint >&2
        exit 2
      fi
      # shift 2 consumes the reason HERE, so a reason that happens to look like
      # a branch name can never be captured as <branch> by the '*)' arm.
      shift 2
      ;;
    --base)
      BASE_OVERRIDE="${2:-}"
      if [[ -z "$BASE_OVERRIDE" ]]; then
        echo "ERROR: --base requires a <ref> argument" >&2
        usage_hint >&2
        exit 2
      fi
      shift 2
      ;;
    --force)
      FORCE=1
      shift
      ;;
    --unlock)
      UNLOCK=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -*)
      echo "ERROR: unknown flag '$1'" >&2
      usage_hint >&2
      exit 2
      ;;
    *)
      # A second non-flag argument is an ERROR that says what it is. The old
      # '*)' arm called it an "unknown flag", which is its own misdiagnosis: a
      # bare word is not a flag.
      if [[ $BRANCH_SET -eq 1 ]]; then
        echo "ERROR: unexpected argument '$1' (<branch> is already '$BRANCH')" >&2
        usage_hint >&2
        exit 2
      fi
      BRANCH="$1"
      BRANCH_SET=1
      shift
      ;;
  esac
done

if [[ -z "$BRANCH" ]]; then
  echo "ERROR: <branch> argument required" >&2
  usage_hint >&2
  exit 2
fi

PROJECT_ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || {
  echo "ERROR: not inside a git repository" >&2
  exit 2
}
cd "$PROJECT_ROOT"

# here_git <args>: git for resolving the primary, without an inherited
# GIT_DIR, GIT_WORK_TREE or GIT_INDEX_FILE (#605, set R's CR 1895, 1903, #740). Git exports GIT_DIR
# to every hook, and it beats -C: asked for a submodule's work tree, git
# named the entry itself, and the primary's knob read as absent. merge-mode.sh
# holds the same rule. Each call answers for the checkout this runs in
# (docs/STYLE.md, #189).
here_git() {
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git "$@"
}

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

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Locate the worktree by BRANCH, via git's own registry, rather than by
# reconstructing worktree-create.sh's '<root>/<slug>' path. That scheme only
# describes worktrees this skill created. Externally provisioned ones put the
# branch and the directory leaf under different names — the Claude Code Agent
# tool's isolation mode checks out 'worktree-agent-<id>' at
# '.claude/worktrees/agent-<id>/' — so no WORKTREE_ROOT override can reach
# them: the root is wrong AND the leaf is wrong. The registry knows both.
# The constructed path stays as the fallback, so a mistyped branch with no
# registered worktree still reports a concrete path to look at.
#
# Parsing notes — each guards a case the obvious one-liner gets wrong:
#   - RS="" reads one worktree block per record. git emits 'locked' AFTER
#     'branch', so a line-at-a-time scan that prints on the branch match has
#     not seen the lock yet.
#   - substr($i, 10) takes the path as the entire remainder of the line.
#     Splitting on whitespace ($2) truncates any path containing a space.
#   - -v want= passes the branch as DATA. Interpolating it into the awk
#     program text is an injection: git permits '"' in refnames, which closes
#     awk's string literal and makes the program a syntax error.
#   - A detached-HEAD worktree emits 'detached' and no 'branch' line, and a
#     bare one emits 'bare', so neither can ever match.
#   - Gate discipline: this output decides which directory gets removed, so a
#     failing 'git worktree list' must be an error, not an empty result that
#     silently falls back to the constructed path. pipefail makes the
#     substitution fail, and the '||' turns it into exit 2.
WT_RECORD=$(git worktree list --porcelain | awk -v want="branch refs/heads/$BRANCH" '
  BEGIN { RS = ""; FS = "\n" }
  {
    path = ""; matched = 0; lock = ""
    for (i = 1; i <= NF; i++) {
      if (substr($i, 1, 9) == "worktree ") path = substr($i, 10)
      else if ($i == want) matched = 1
      else if ($i == "locked") lock = "(no reason recorded)"
      else if (substr($i, 1, 7) == "locked ") lock = substr($i, 8)
    }
    if (matched) { printf "%s\n%s\n", lock, path; exit }
  }
') || {
  echo "ERROR: failed to enumerate worktrees (git worktree list --porcelain)" >&2
  exit 2
}

# Line 1 is the lock reason (empty if unlocked), line 2 the path. Both are
# empty when the branch has no registered worktree.
LOCK_REASON="${WT_RECORD%%$'\n'*}"
WORKTREE_PATH="${WT_RECORD#*$'\n'}"
WORKTREE_PATH="${WORKTREE_PATH%$'\n'}"

REGISTERED=1
if [[ -z "$WORKTREE_PATH" ]]; then
  REGISTERED=0
  LOCK_REASON=""
  # The root is resolved only here, for the constructed path (CR 1989). A
  # registered worktree needs no root, and the resolver refuses some
  # layouts (#585, #605: a primary git refuses, or a linked worktree of a
  # --separate-git-dir primary), which refused every destroy there.
  ROOT=$(bash "$SCRIPT_DIR/resolve-worktree-root.sh") || {
    echo "ERROR: '$BRANCH' has no registered worktree, and the worktree root its constructed path needs could not be resolved (the resolver's reason is above)" >&2
    exit 2
  }
  WORKTREE_PATH="$ROOT/${BRANCH//\//-}"
fi

if [[ ! -d "$WORKTREE_PATH" ]]; then
  echo "ERROR: no worktree at '$WORKTREE_PATH'" >&2
  exit 2
fi

# Self-destruction guard. Resolving by branch is what makes this reachable:
# before, a harness worktree could not be addressed at all, so an agent could
# not target its own.
#
# Compare RESOLVED paths, not the raw strings. `git rev-parse --show-toplevel`
# resolves symlinks; the registry stores whatever path the worktree was created
# with, and those differ whenever a link sits above the worktree — on macOS the
# /tmp -> /private/tmp link does it to anything created under /tmp, which is
# where the tests build theirs. A false-negative here fails OPEN on the one case
# this guard exists to catch, so it gets the same treatment the orchestration
# skill already prescribes for comparing `git rev-parse` outputs (CR finding 24).
# Fall back to the raw value if realpath is unavailable: a guard that degrades to
# the previous behaviour beats one that aborts the destroy.
SELF_ROOT=$(realpath "$PROJECT_ROOT" 2>/dev/null || printf '%s' "$PROJECT_ROOT")
TARGET_ROOT=$(realpath "$WORKTREE_PATH" 2>/dev/null || printf '%s' "$WORKTREE_PATH")
if [[ "$SELF_ROOT" == "$TARGET_ROOT" ]]; then
  echo "ERROR: refusing to destroy '$WORKTREE_PATH' — it is the worktree this command is running from" >&2
  # Named as resolve_primary names it (#614): the first row of `git worktree
  # list` is the store in a bare or --separate-git-dir layout.
  if resolve_primary . && [[ "$RP_BARE" == 0 ]] && ! [[ "$RP_TREE" -ef "$PROJECT_ROOT" ]]; then
    echo "cd to the main checkout first: cd $RP_TREE" >&2
  else
    echo "cd to another checkout first: using-git-worktrees' references/main-checkout.md says how to find the main one" >&2
  fi
  exit 2
fi

# pr mode's second evidence (#342), asked only once ancestry has failed: a PR
# from <branch> into <base>, merged, whose head is the branch tip or descends
# from it. Sets MERGED_PR and MERGED_HEAD, or PR_NOTE saying why not.
#
# `gh pr list --head` matches by branch NAME, so a merged PR alone is not
# evidence: a branch reused after its PR merged would read as merged with its
# new commits unmerged. Hence the head check. A head the tip is behind (a
# reviewer's commit pushed to the PR) counts when that object is here.
#
# gh's answer decides whether a worktree is deleted, so it is a gate
# producer: gh missing, or exiting non-zero (unauthenticated is exit 4), is
# exit 2 with gh's own stderr left on the terminal. Never exit 1: that says
# "merge it first", wrong advice for a branch that may be squash-merged.
pr_merge_evidence() {
  local prs gh_rc pr_num pr_head cat_rc anc_rc others=""
  if ! command -v gh >/dev/null 2>&1; then
    echo "ERROR: '$BRANCH' is not an ancestor of '$BASE_REF', and merge_mode is pr, but gh is not installed: a squash or rebase merge cannot be checked" >&2
    echo "Install gh and run 'gh auth login', then re-run; or pass --descoped <reason>." >&2
    exit 2
  fi
  TIP=$(git rev-parse --verify "$BRANCH^{commit}") || {
    echo "ERROR: could not resolve the tip of '$BRANCH'" >&2
    exit 2
  }
  gh_rc=0
  prs=$(gh pr list --head "$BRANCH" --base "$BASE" --state merged --limit 100 \
    --json number,headRefOid --jq '.[] | "\(.number) \(.headRefOid)"') || gh_rc=$?
  if [[ $gh_rc -ne 0 ]]; then
    echo "ERROR: gh pr list failed (exit $gh_rc; gh's reason is above), so whether '$BRANCH' was merged as a PR is unknown" >&2
    echo "Fix gh (gh auth status), then re-run; or pass --descoped <reason>." >&2
    exit 2
  fi
  while read -r pr_num pr_head; do
    [[ -n "$pr_num" ]] || continue
    if [[ "$pr_head" == "$TIP" ]]; then
      MERGED_PR=$pr_num MERGED_HEAD=$pr_head
      return 0
    fi
    # Exit 1 is "no such object here", an answer; anything else is git failing.
    cat_rc=0
    git cat-file -e "$pr_head" || cat_rc=$?
    if [[ $cat_rc -eq 0 ]]; then
      anc_rc=0
      git merge-base --is-ancestor "$TIP" "$pr_head" || anc_rc=$?
      if [[ $anc_rc -eq 0 ]]; then
        MERGED_PR=$pr_num MERGED_HEAD=$pr_head
        return 0
      elif [[ $anc_rc -ne 1 ]]; then
        echo "ERROR: git merge-base failed (exit $anc_rc) comparing '$BRANCH' with PR #$pr_num's head" >&2
        exit 2
      fi
    elif [[ $cat_rc -ne 1 ]]; then
      echo "ERROR: git cat-file failed (exit $cat_rc) on PR #$pr_num's head '$pr_head'" >&2
      exit 2
    fi
    others="$others"$'\n'"  PR #$pr_num merged with head $pr_head, which does not contain the tip"
  done <<<"$prs"
  PR_NOTE="merge_mode is pr, and no merged PR into '$BASE' has this branch's tip ($TIP) as its head$others"
}

# Iron Law: verify the branch has been merged into the base ref.
# "Verified merge" = the branch tip is an ancestor of the base ref. Pushing
# alone is NOT enough — a pushed-but-unmerged branch would still lose work on
# destroy.
#
# Base resolution:
#   - If --base <ref> was supplied, use it verbatim (no origin/<ref> preference
#     — the caller is being explicit, possibly targeting a local-only branch
#     like 'batch/<x>' from a multi-agent orchestration).
#   - Otherwise resolve the project default:
#     1. .skills/default_branch (single-line file, in the primary checkout)
#     2. git symbolic-ref refs/remotes/origin/HEAD (whatever origin's HEAD points to)
#     3. "main" fallback
#     Then prefer origin/<base> over local <base> for authoritative remote state.
#
# Merge mode (#342): `.skills/merge_mode`, read by the sibling merge-mode.sh
# from the primary checkout. Absent or `direct` changes nothing here — no
# fetch, no gh, the same words. In `pr` mode, work lands through a PR merged
# on GitHub, so two things change:
#   * `git fetch origin` first: origin/<base> moves only on GitHub there, and
#     an ancestry check against the last-fetched ref misses every merge since.
#     A failed fetch warns (git's own stderr is shown) and the check reads what
#     it has: a stale ref can miss a merge, never invent one.
#   * A squash or rebase merge writes new commits, so ancestry fails for a
#     branch that IS merged. Then a merged PR is the evidence — see
#     pr_merge_evidence above. Only with the default base: `--base <ref>`
#     names a ref as-is (a local `batch/<x>`), which no PR targets.
# Read only when the merge check runs: --descoped skips both.
BASE_REF=""
MERGE_MODE=direct
MERGED_PR=""
MERGED_HEAD=""
TIP=""
if [[ $DESCOPED -eq 0 ]]; then
  MERGE_MODE=$(bash "$SCRIPT_DIR/merge-mode.sh") || {
    echo "ERROR: could not read the merge mode (merge-mode.sh's reason is above)" >&2
    exit 2
  }
  if [[ "$MERGE_MODE" == "pr" ]]; then
    FETCH_RC=0
    git fetch --quiet origin || FETCH_RC=$?
    if [[ $FETCH_RC -ne 0 ]]; then
      echo "WARN: git fetch origin failed (exit $FETCH_RC; git's reason is above), so the merge check reads the refs last fetched" >&2
    fi
  fi

  if [[ -n "$BASE_OVERRIDE" ]]; then
    if git rev-parse --verify --quiet "$BASE_OVERRIDE" >/dev/null; then
      BASE_REF="$BASE_OVERRIDE"
    else
      echo "ERROR: --base ref '$BASE_OVERRIDE' does not exist" >&2
      exit 2
    fi
  else
    # The knob is read from the PRIMARY checkout, as merge-mode.sh reads
    # .skills/merge_mode (#559), resolved by the same block above (#612). It
    # is untracked, so it does not exist in a linked worktree: an
    # orchestrator destroying from its own orchestrate/<topic> worktree read
    # nothing here and checked the merge against origin/HEAD or main
    # instead. A bare primary has no work tree, so the knob is this
    # checkout's. PROJECT_ROOT stays the current checkout, which the
    # self-destruction guard needs. merge-mode.sh runs first and refuses
    # every layout this would (CR 2029); this refusal stands for a
    # merge-mode.sh that answered anyway (a project's own scripts/ copy).
    if ! resolve_primary .; then
      [ -z "$RP_REASON" ] || printf '%s\n' "$RP_REASON" >&2
      echo "ERROR: $RP_ERR, so its .skills/default_branch cannot be read" >&2
      exit 2
    fi
    PRIMARY=$RP_TREE
    [[ "$RP_BARE" == 0 ]] || PRIMARY=$PROJECT_ROOT
    BASE=""
    if [[ -f "$PRIMARY/.skills/default_branch" ]]; then
      BASE=$(head -n1 "$PRIMARY/.skills/default_branch" | tr -d '[:space:]')
    fi
    if [[ -z "$BASE" ]]; then
      BASE=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's@^origin/@@' || true)
    fi
    # A bare clone keeps no origin/HEAD; its own HEAD is the remote's
    # default as `clone --bare` kept it (#615). Only a branch that exists:
    # `git init --bare` names one it never made (CR 2264).
    if [[ -z "$BASE" && "$RP_BARE" == 1 ]]; then
      BASE=$(git --git-dir="$(git rev-parse --git-common-dir)" symbolic-ref --quiet --short HEAD 2>/dev/null || true)
      if [[ -n "$BASE" ]] && ! git rev-parse --verify --quiet "refs/heads/$BASE" >/dev/null &&
        ! git rev-parse --verify --quiet "refs/remotes/origin/$BASE" >/dev/null; then
        BASE=""
      fi
    fi
    if [[ -z "$BASE" ]]; then
      BASE="main"
    fi

    # Resolve the base ref. Prefer origin/<base> (authoritative — what the team
    # has merged), fall back to local <base> if no remote tracking exists.
    if git rev-parse --verify --quiet "origin/$BASE" >/dev/null; then
      BASE_REF="origin/$BASE"
    elif git rev-parse --verify --quiet "$BASE" >/dev/null; then
      BASE_REF="$BASE"
    fi

    if [[ -z "$BASE_REF" ]]; then
      echo "ERROR: could not resolve base branch '$BASE' (neither origin/$BASE nor local $BASE exists)" >&2
      echo "Set .skills/default_branch in $PRIMARY (the primary checkout, or this one when the primary is bare) to your project's base branch name, pass --base <ref>, or pass --descoped <reason>." >&2
      exit 2
    fi
  fi

  if ! git rev-parse --verify --quiet "$BRANCH" >/dev/null; then
    echo "ERROR: branch '$BRANCH' does not exist locally — cannot verify merge status" >&2
    exit 2
  fi

  if ! git merge-base --is-ancestor "$BRANCH" "$BASE_REF"; then
    PR_NOTE=""
    if [[ "$MERGE_MODE" == "pr" ]]; then
      if [[ -n "$BASE_OVERRIDE" ]]; then
        PR_NOTE="merge_mode is pr, but --base checks ancestry only: no PR targets a ref given as-is"
      else
        pr_merge_evidence
      fi
    fi
    if [[ -z "$MERGED_PR" ]]; then
      UNMERGED=$(git rev-list --count "$BASE_REF..$BRANCH" 2>/dev/null || echo "?")
      echo "ERROR: branch '$BRANCH' is not merged into '$BASE_REF' ($UNMERGED commit(s) ahead)" >&2
      [[ -z "$PR_NOTE" ]] || printf '%s\n' "$PR_NOTE" >&2
      echo "Merge it first, or pass --descoped <reason> to acknowledge the descope." >&2
      exit 1
    fi
  fi
else
  echo "Descoped: $DESCOPE_REASON"
fi
if [[ -n "$MERGED_PR" && $DRY_RUN -eq 0 ]]; then
  echo "Merged as PR #$MERGED_PR into '$BASE' (head $MERGED_HEAD): a squash or rebase merge leaves no ancestry to check"
fi

# --- Dry run ---------------------------------------------------------------
# Everything above this line is read-only; everything below kills processes and
# removes directories. Reporting here — after the Iron Law has run for real —
# is what lets --dry-run exit 1 on an unmerged branch instead of claiming a
# destroy would succeed. A preview that cannot fail is not a preview.
if [[ $DRY_RUN -eq 1 ]]; then
  DRY_RC=0
  REMOVE_PREVIEW="git worktree remove"
  [[ $FORCE -eq 1 ]] && REMOVE_PREVIEW="$REMOVE_PREVIEW --force"
  echo "DRY RUN — no changes made."
  echo "  branch:    $BRANCH"
  echo "  worktree:  $WORKTREE_PATH"
  if [[ $REGISTERED -eq 1 ]]; then
    echo "  resolved:  git worktree registry (by branch)"
  else
    echo "  resolved:  constructed path — branch has NO registered worktree"
  fi
  if [[ $DESCOPED -eq 1 ]]; then
    echo "  merge:     skipped — descoped: $DESCOPE_REASON"
  elif [[ -n "$MERGED_PR" ]]; then
    echo "  merge:     verified — merged PR #$MERGED_PR into '$BASE' (head $MERGED_HEAD) contains the tip $TIP"
  else
    echo "  merge:     verified — '$BRANCH' is an ancestor of '$BASE_REF'"
  fi
  if [[ -n "$LOCK_REASON" ]]; then
    if [[ $UNLOCK -eq 1 ]]; then
      echo "  locked:    $LOCK_REASON  → would be released by --unlock"
    else
      echo "  locked:    $LOCK_REASON  → WOULD FAIL; re-run with --unlock"
      # Mirror the lock gate's exit code so the preview predicts the real run.
      DRY_RC=2
    fi
  else
    echo "  locked:    no"
  fi
  # Preview the process kill too. It is the only step that reaches OUTSIDE the
  # worktree directory, so omitting it understated what the operator was about
  # to authorise — a preview that lists only the removal reads as "one rmdir"
  # (CR finding 23). Reported, never acted on: this whole branch is read-only.
  if [[ -f "$WORKTREE_PATH/.port" ]]; then
    DRY_PORT=$(cat "$WORKTREE_PATH/.port" 2>/dev/null || true)
    if [[ -n "$DRY_PORT" ]]; then
      DRY_PIDS=""
      if command -v lsof >/dev/null 2>&1; then
        DRY_PIDS=$(lsof -ti ":$DRY_PORT" 2>/dev/null || true)
      fi
      if [[ -n "$DRY_PIDS" ]]; then
        echo "  port:      $DRY_PORT — would kill $(echo "$DRY_PIDS" | tr '\n' ' ')"
      elif command -v lsof >/dev/null 2>&1; then
        echo "  port:      $DRY_PORT — nothing bound"
      else
        echo "  port:      $DRY_PORT — lsof not installed; port would NOT be freed"
      fi
    else
      echo "  port:      .port present but empty — nothing to free"
    fi
  else
    echo "  port:      none recorded"
  fi
  echo "  removal:   $REMOVE_PREVIEW \"$WORKTREE_PATH\""
  exit "$DRY_RC"
fi

# --- Lock gate -------------------------------------------------------------
# git refuses to remove a locked worktree, and --force does NOT override it:
# --force is a single -f, and git demands '-f -f' for a lock. So --force is
# both insufficient here and too broad — it would also discard uncommitted
# work. --unlock is the narrow instrument: it releases the lock and changes
# nothing else, leaving git's dirty-tree refusal intact.
#
# This gate rarely fires. The Claude Code Agent tool locks each worktree it
# provisions and releases the lock when the agent exits, and teardown runs
# after the agent completes — so at destroy time the lock is normally already
# gone. A lock that IS still held therefore carries information: the owner is
# still running, or it died without releasing. Report the reason rather than
# unlocking silently, so the operator can tell those two apart.
if [[ -n "$LOCK_REASON" ]]; then
  if [[ $UNLOCK -eq 0 ]]; then
    echo "ERROR: worktree '$WORKTREE_PATH' is locked: $LOCK_REASON" >&2
    echo "A held lock means the owner is still running, or exited without releasing." >&2
    echo "Check the reason above before overriding — destroying a worktree out from" >&2
    echo "under a live agent loses its uncommitted work. Once satisfied it is stale," >&2
    echo "re-run with --unlock. (--force does not override a lock.)" >&2
    exit 2
  fi
  echo "Releasing lock ($LOCK_REASON)..."
  if ! UNLOCK_ERR=$(git worktree unlock "$WORKTREE_PATH" 2>&1 >/dev/null); then
    echo "ERROR: git worktree unlock failed:" >&2
    echo "$UNLOCK_ERR" >&2
    exit 2
  fi
fi

# Free the port if the worktree recorded one. Use lsof (portable: macOS + Linux)
# rather than fuser (Linux-only). Silently no-op if lsof isn't installed and
# warn explicitly so the operator knows the port wasn't actually freed.
PORT_FILE="$WORKTREE_PATH/.port"
if [[ -f "$PORT_FILE" ]]; then
  PORT=$(head -n1 "$PORT_FILE" | tr -d '[:space:]')
  if [[ "$PORT" =~ ^[0-9]+$ ]]; then
    echo "Freeing port $PORT..."
    if command -v lsof >/dev/null 2>&1; then
      PIDS=$(lsof -ti "tcp:$PORT" 2>/dev/null || true)
      if [[ -n "$PIDS" ]]; then
        echo "$PIDS" | xargs kill -9 2>/dev/null || true
      fi
    else
      echo "WARN: lsof not installed; could not free port $PORT" >&2
    fi
  else
    echo "WARN: $PORT_FILE did not contain a numeric port; skipping port cleanup" >&2
  fi
fi

# Path-based kill: catches processes that lost their port binding (e.g.,
# uvicorn parents whose workers crashed or were reparented to init). Every
# process spawned from inside the worktree carries the worktree's absolute
# path in its argv (typically via .venv/bin/<interpreter>), so pgrep -f on
# $WORKTREE_PATH is a more authoritative primitive than the .port file.
# TERM first, then KILL stragglers after a 1s grace.
#
# Escape regex metacharacters in $WORKTREE_PATH before handing to pgrep -f,
# which treats its argument as an extended regex. Path slashes and dots are
# regex-meaningful; a worktree slug containing other meta characters could
# otherwise produce surprising matches.
ESC_WT_PATH=$(printf '%s\n' "$WORKTREE_PATH" | sed 's/[][\\.*^$/()+?{|}]/\\&/g')

PIDS=$(pgrep -f "$ESC_WT_PATH" 2>/dev/null || true)
if [[ -n "$PIDS" ]]; then
  echo "Killing processes referencing $WORKTREE_PATH..."
  echo "$PIDS" | xargs kill 2>/dev/null || true
  sleep 1
  STRAGGLERS=$(pgrep -f "$ESC_WT_PATH" 2>/dev/null || true)
  if [[ -n "$STRAGGLERS" ]]; then
    echo "$STRAGGLERS" | xargs kill -9 2>/dev/null || true
  fi
fi

# Removal: pass --force only when explicitly requested. --force bypasses BOTH
# git's submodule-presence refusal AND its dirty-working-tree refusal, so we
# keep it opt-in rather than auto-detecting submodules — silent auto-force
# would also silently discard uncommitted changes in the worktree.
#
# Capture stderr so we can (a) hint at --force when git's refusal looks like
# the submodule case, and (b) surface git's non-fatal warnings on success
# (which the prior fire-and-forget invocation passed straight to the terminal
# — preserve that visibility under the captured-stderr pattern). The Iron
# Law's merge gate has already cleared (passed or explicitly descoped) by
# this point; the hint is purely about removal mechanics.
REMOVE_ARGS=()
[[ $FORCE -eq 1 ]] && REMOVE_ARGS+=(--force)
# ${arr[@]+"${arr[@]}"} is the bash-3.2-safe expansion for "maybe-empty array
# under set -u" — macOS still ships bash 3.2, where a plain "${arr[@]}" on an
# empty array trips nounset.
if ! REMOVE_ERR=$(git worktree remove ${REMOVE_ARGS[@]+"${REMOVE_ARGS[@]}"} "$WORKTREE_PATH" 2>&1 >/dev/null); then
  echo "ERROR: git worktree remove failed:" >&2
  echo "$REMOVE_ERR" >&2
  if [[ $FORCE -eq 0 && "$REMOVE_ERR" == *submodule* ]]; then
    echo "" >&2
    echo "Hint: the worktree contains submodules. Re-run with --force to bypass." >&2
    echo "      (--force also bypasses git's dirty-tree check; verify the worktree is clean first.)" >&2
  fi
  exit 2
fi
[[ -n "$REMOVE_ERR" ]] && printf '%s\n' "$REMOVE_ERR" | sed 's/^/WARN: /' >&2
git worktree prune || exit 2

# Post-removal sweep: warn (do not fail) if anything still references the path.
# Informational only — surfaces leaks the operator can investigate.
STRAGGLERS=$(pgrep -f "$ESC_WT_PATH" 2>/dev/null || true)
if [[ -n "$STRAGGLERS" ]]; then
  echo "WARN: processes still reference $WORKTREE_PATH after destroy:" >&2
  # ps -p accepts a comma-separated PID list on both BSD (macOS) and GNU,
  # whereas space-separated/multiple-flag forms diverge across the two.
  PID_LIST=$(echo "$STRAGGLERS" | tr '\n' ',' | sed 's/,$//')
  # Redirection order: `>&2` first reroutes ps's stdout to stderr (so the
  # operator sees the process table as part of the WARN message). `2>/dev/null`
  # then silences ps's OWN stderr (e.g., complaints about an already-dead PID).
  ps -p "$PID_LIST" >&2 2>/dev/null || true
fi

echo "Worktree removed: $WORKTREE_PATH"
