#!/usr/bin/env bash
# resolve-worktree-root.sh
# Prints the resolved worktree root for the current repo on stdout.
# Resolution order: WORKTREE_ROOT env var → .skills/worktree_root file → <repo>/.worktrees/
#
# Usage: bash "<resolve-worktree-root.sh>" [--project-root] [--help]
set -euo pipefail

usage() {
  echo "Usage: bash \"$0\" [--project-root]"
  echo ""
  echo "Prints the resolved worktree root for the current repo on stdout."
  echo ""
  echo "--project-root prints <repo-root> instead, the checkout that holds"
  echo "the .skills/ knobs, ignoring WORKTREE_ROOT. worktree-create.sh reads"
  echo ".skills/worktree_venv there when the primary is bare."
  echo ""
  echo "Resolution order (first match wins):"
  echo "  1. WORKTREE_ROOT env var"
  echo "  2. .skills/worktree_root file under the repo root (single-line path;"
  echo "     a relative one resolves against <repo-root>; \`~\` is not expanded)"
  echo "  3. <repo-root>/.worktrees/ (fallback)"
  echo ""
  echo "<repo-root> is the PRIMARY checkout, not whichever worktree you are"
  echo "standing in — so worktrees created from inside a worktree are siblings."
  echo ""
  echo "A relative WORKTREE_ROOT is printed as given: it resolves against the"
  echo "directory of whoever reads it (worktree-create.sh and"
  echo "worktree-destroy.sh read it from the current checkout's top level)."
  echo ""
  echo "A primary git refuses (\"dubious ownership\", a broken .git) is exit 2,"
  echo "never this checkout. A bare primary has no checkout: a <dir>/.bare store"
  echo "with a <dir>/.git gitfile naming it makes <dir> the repo root, and any"
  echo "other makes this checkout it. A primary whose .git is a file (git init"
  echo "--separate-git-dir) is known only from inside it (git >= 2.31): from"
  echo "its linked worktrees, exit 2, and below 2.31 from the primary too."
  echo ""
  echo "Exit codes:"
  echo "  0  Resolution succeeded"
  echo "  2  Not inside a git repository, git failed, the primary checkout"
  echo "     could not be resolved, or an unknown argument (the reason is on"
  echo "     stderr)"
}

# Every argument is read (CR 2035): --help or -h anywhere wins, and an
# unknown one is exit 2, as merge-mode.sh does. Read as $1 alone, a stray
# word before --project-root printed the worktree root instead, at exit 0.
PRINT=root
WANT_HELP=0
UNKNOWN=""
for arg in "$@"; do
  case $arg in
    --help | -h) WANT_HELP=1 ;;
    --project-root) PRINT=project ;;
    *) [[ -n "$UNKNOWN" ]] || UNKNOWN=$arg ;;
  esac
done
if [[ $WANT_HELP -eq 1 ]]; then
  usage
  exit 0
fi
if [[ -n "$UNKNOWN" ]]; then
  echo "ERROR: unknown argument: $UNKNOWN (see --help)" >&2
  exit 2
fi

# here_git <args> — git without an inherited GIT_DIR, GIT_WORK_TREE or
# GIT_INDEX_FILE (#605, set R's CR 1895, #740). Git exports GIT_DIR to every hook, and it beats both cwd
# and -C: `git -C "$CANDIDATE"` below answered for this checkout instead, and
# in a submodule that put the root inside .git. Every call here answers for
# the checkout this runs in (docs/STYLE.md, #189).
here_git() {
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git "$@"
}

PROJECT_ROOT=$(here_git rev-parse --show-toplevel) || {
  echo "ERROR: not inside a git repository, or git refused it (git's reason is above)" >&2
  exit 2
}

if [[ -n "${WORKTREE_ROOT:-}" && $PRINT == root ]]; then
  echo "$WORKTREE_ROOT"
  exit 0
fi

# Everything below needs the PROJECT root, so it runs only once the env var has
# had its say — an explicit WORKTREE_ROOT answers without two extra git calls.
#
# --show-toplevel answers with the CURRENT checkout, so run from inside a
# linked worktree it returns the worktree — and the fallback root below became
# <worktree>/.worktrees, one level deeper per generation. It also relocates the
# .skills/worktree_root lookup to a checkout where that untracked knob does not
# exist, so a configured root was silently ignored rather than merely nested.
#
# --git-common-dir is the SHARED .git from either vantage point, and its parent
# is the primary checkout. A script that must talk about "the project" cannot
# ask the current checkout.
#
# Two traps, both load-bearing:
#   * The path is relative to $PWD in the primary checkout ('.git', '../../.git'
#     from a subdirectory) and absolute in a linked worktree. Absolutize before
#     taking the parent, and absolutize both sides before comparing them.
#   * Inside a submodule the common dir is <super>/.git/modules/<name>, whose
#     parent is not a work tree at all — taking it would put worktrees inside
#     .git. The submodule's own --show-toplevel is already right, so the
#     candidate is accepted only if it is a checkout sharing this common dir.
#
# One shape that guard does NOT rescue, left unhandled deliberately (#203): in
# a linked worktree of a submodule the common dir is that same
# <super>/.git/modules/<name>, so the candidate is rejected and the fallback to
# --show-toplevel names the LINKED worktree — the root nests, exactly as it did
# before this fix. Recovering the submodule's primary work tree means walking
# <super>/.git/modules/<name>/worktrees/<id>/gitdir back to the registering
# checkout: real parsing for a combination nobody in the cohort runs. The
# nesting is pinned by tests/structural/test_worktree_root_contract.py
# (TestSubmoduleWorktreeBoundary), so changing the guard is a decision.
#
# A rejected candidate falls back to --show-toplevel only in the layouts where
# that is the answer (#585, #605). Anything else is exit 2, never a fallback:
# git refusing the primary ("dubious ownership") had read as "not a checkout",
# and the primary's knob went unread from every linked worktree.
#   1. This checkout is the main worktree (its git dir is the common dir): a
#      submodule's own checkout, or a primary whose .git is a pointer file
#      (`git init --separate-git-dir`), whose common dir's parent is no
#      checkout. Set R's test (CR 1892), which needs git 2.31: below that a
#      submodule's checkout still lands in 3, and that primary is exit 2
#      saying git is too old (CR 1990).
#   2. A bare primary (a `bare` line in the first `git worktree list` block,
#      which git confirms is bare: #612) has no checkout, so the current one
#      is the project (set T, CR 1839).
#   3. The candidate is inside a git dir: a submodule's linked worktree, #203.
# Anything else is exit 2. Where the ask about the candidate failed and the
# candidate has a .git of its own, the primary is there and git refused it:
# that is asked before 2, since a `.bare` store is bare too, and git is asked
# again for its reason. Anywhere else this is a linked worktree of a primary
# git knows no path to (a --separate-git-dir or symlinked .git), or git
# refused the candidate, which hides a submodule's linked worktree too: the
# message carries git's reason and says to run from the primary.
if ! COMMON_DIR=$(here_git rev-parse --git-common-dir) ||
  ! COMMON_DIR=$(cd "$COMMON_DIR" && pwd -P); then
  echo "ERROR: could not resolve this checkout's git common dir (the reason is above)" >&2
  exit 2
fi
CANDIDATE=$(dirname "$COMMON_DIR")
# `git -C "$CANDIDATE"` answers relative to CANDIDATE, not to our $PWD. Asked
# in silence: in layouts 1–3 the candidate is no checkout, and git saying so
# is not a failure. Where it is one, git is asked again for its reason.
CANDIDATE_FAILED=0
if ! CANDIDATE_COMMON=$(here_git -C "$CANDIDATE" rev-parse --git-common-dir 2>/dev/null) ||
  ! CANDIDATE_COMMON=$(cd "$CANDIDATE" && cd "$CANDIDATE_COMMON" 2>/dev/null && pwd -P); then
  CANDIDATE_COMMON=""
  CANDIDATE_FAILED=1
fi
# 1. The main worktree (its git dir is the common dir) is the primary, asked
# first (#612): a --separate-git-dir store whose path ends in /.git has the
# store's parent for its candidate, which git takes for a work tree.
DIRS=$(here_git rev-parse --path-format=absolute --git-dir --git-common-dir 2>/dev/null) || DIRS=""
if [[ -n "$DIRS" && "${DIRS%%$'\n'*}" == "${DIRS#*$'\n'}" ]]; then
  : # 1. the main worktree
elif [[ "$CANDIDATE_COMMON" == "$COMMON_DIR" ]]; then
  PROJECT_ROOT="$CANDIDATE"
else
  # candidate_reason: git's reason for the silent ask about the candidate,
  # on stderr. Discovery finding no repository at all is dropped (CR 1996):
  # it says only that the candidate is no checkout, which for a
  # --separate-git-dir store's parent is the layout, not a failure. Asked
  # under LC_ALL=C so a translated git's line is matched too, and only the
  # discovery form (CR 2034): `not a git repository: <path>`, a gitfile git
  # rejects, is a reason. Succeeds only when it printed one (R4-5), so a
  # caller can say what failed when git did not.
  candidate_reason() {
    local err
    err=$(LC_ALL=C here_git -C "$CANDIDATE" rev-parse --git-common-dir 2>&1 >/dev/null) || true
    case $err in
      "fatal: not a git repository (or any of the parent directories)"* | "") return 1 ;;
      *) printf '%s\n' "$err" >&2 ;;
    esac
  }
  WT_LIST=$(here_git worktree list --porcelain) || {
    echo "ERROR: failed to enumerate worktrees (git worktree list --porcelain)" >&2
    exit 2
  }
  PRIMARY_BLOCK=${WT_LIST%%$'\n\n'*}
  PRIMARY_ENTRY=${PRIMARY_BLOCK%%$'\n'*}
  PRIMARY_ENTRY=${PRIMARY_ENTRY#worktree }
  # A `bare` line counts once git confirms it (#612): the shared core.bare,
  # read from here, as a store git refuses for its owner still has, else the
  # entry's own answer. Below git 2.25 a --separate-git-dir store is listed
  # bare too; where that store is this checkout's git dir, this is the primary.
  listed_bare() {
    local gd
    [[ $'\n'"$PRIMARY_BLOCK"$'\n' == *$'\n'bare$'\n'* ]] || return 1
    [[ "$(here_git config --bool core.bare 2>/dev/null)" == true ]] && return 0
    [[ "$(here_git -C "$PRIMARY_ENTRY" rev-parse --is-bare-repository 2>/dev/null)" == true ]] && return 0
    gd=$(here_git rev-parse --git-dir 2>/dev/null) && gd=$(cd "$gd" && pwd -P) || return 1
    [[ "$gd" == "$(cd "$PRIMARY_ENTRY" 2>/dev/null && pwd -P)" ]]
  }
  if [[ $CANDIDATE_FAILED -eq 1 &&
    (-L "$CANDIDATE/.git" || -f "$CANDIDATE/.git" || "$CANDIDATE/.git" -ef "$COMMON_DIR") ]]; then
    # The candidate has a .git that can be this repository's, and git would
    # not answer for it: the primary is there, or meant to be, and git
    # refused it. Asked before the bare case, since a `.bare` store with a
    # `<dir>/.git` gitfile is bare too and its knob is <dir>'s (CR 1988). One
    # rule, not one case per way a .git can break (CR 2033): dubious
    # ownership, a gitfile that is unreadable, CRLF, mistyped, empty, or
    # names a missing store, or a dangling link. Git says which. A .git
    # directory that is not the common dir is another repository's (R4-1):
    # beside a plain repo.git, git refusing it says nothing about this one.
    if candidate_reason; then
      echo "ERROR: could not resolve the primary checkout '$CANDIDATE' (git's reason is above)" >&2
    else
      echo "ERROR: could not resolve the primary checkout '$CANDIDATE': git will not open '$CANDIDATE/.git' and gives no reason (an empty directory, or a dangling link?)" >&2
    fi
    exit 2
  elif listed_bare; then
    : # 2. a bare primary
  elif [[ "$(here_git -C "$CANDIDATE" rev-parse --is-inside-git-dir 2>/dev/null)" == true ]]; then
    : # 3. a submodule's linked worktree (#203)
  elif [[ "${DIRS%%$'\n'*}" == --path-format=absolute ]]; then
    # Below 2.31 rev-parse echoes the option back at exit 0 (CR 1990), so
    # case 1 cannot be told: run from the primary it is no answer either.
    # Git's reason first (CR 1994): a superproject git refuses lands here
    # too, and upgrading git does not help that.
    candidate_reason || true
    GIT_VERSION=$(here_git --version 2>/dev/null) || GIT_VERSION="git version (unknown)"
    echo "ERROR: could not resolve the primary checkout: git ${GIT_VERSION#git version } predates 2.31, which this layout needs to tell its primary from a linked worktree: upgrade git (from a linked worktree, then run from the primary checkout), or set WORKTREE_ROOT" >&2
    exit 2
  else
    # Git's reason for the silent ask above, when it has one (CR 1991): a
    # superproject git refuses lands here too, as no submodule at all.
    candidate_reason || true
    echo "ERROR: could not resolve the primary checkout (git's reason, if any, is above): this repository's common dir '$COMMON_DIR' is no checkout's .git (as with \`git init --separate-git-dir\` or a symlinked \`.git\`), and only the primary knows its work tree, so run this from the primary checkout" >&2
    exit 2
  fi
fi

if [[ $PRINT == project ]]; then
  printf '%s\n' "$PROJECT_ROOT"
  exit 0
fi

CONFIG_FILE="$PROJECT_ROOT/.skills/worktree_root"
if [[ -f "$CONFIG_FILE" ]]; then
  # Read first non-blank, non-comment line. Trim leading/trailing whitespace.
  # `|| true` keeps pipefail from aborting when the file is empty or all
  # comments — that case must fall through to the default, not crash.
  CONFIGURED=$(grep -v '^[[:space:]]*#' "$CONFIG_FILE" | grep -v '^[[:space:]]*$' | head -n1 | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' || true)
  if [[ -n "$CONFIGURED" ]]; then
    # A relative path is the PRIMARY checkout's (#562, #567). Echoed as given,
    # it resolved against the caller's directory: from a subdirectory it named
    # a path under that subdirectory, and worktree-create.sh, which reads it
    # from the current checkout's top level, nested every worktree created
    # from a linked worktree inside that worktree. The knob lives in the
    # primary checkout, so that is the only directory it can mean.
    case $CONFIGURED in
      /*) ;;
      *) CONFIGURED="$PROJECT_ROOT/${CONFIGURED#./}" ;;
    esac
    echo "$CONFIGURED"
    exit 0
  fi
fi

echo "$PROJECT_ROOT/.worktrees"
