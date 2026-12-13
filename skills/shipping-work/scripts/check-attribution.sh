#!/usr/bin/env bash
# check-attribution.sh
# After the push, asks GitHub whether it links the pushed commit's author and
# committer to an account (#759).
#
# A throwaway identity, `t <t@e.x>`, once replaced a workstation's own in its
# global ~/.gitconfig. gh stayed logged in as the right account, so pushes,
# PRs and comments all looked right, and GitHub wrote the merge commits
# itself. For a month every commit made on the machine was linked to no
# account, and nothing said so. GitHub's commit API answers `"author": null`
# for exactly that, so one call after the push catches it on the first ship.
#
# It runs after push.sh, never inside it: without its knob, push.sh makes no
# gh call (#688). It reports and never fails the ship: the push has landed,
# and a pushed commit keeps its identity.
#
# The repository is origin's, read as push.sh's attestation reads it: its
# push URL, else its URL, through _attest-gate.sh's _attest_repo_of, so a
# deploy-key ssh alias and GitHub Enterprise resolve as they do there. That
# library is looked for beside this path, then beside its target.
#
# Usage: bash "<check-attribution.sh>" [<commit>] [--help]
set -euo pipefail

if [[ "${1:-}" == "--help" ]]; then
  echo "Usage: bash \"$0\" [<commit>]"
  echo ""
  echo "Asks GitHub whether it links <commit> (default HEAD), already pushed to"
  echo "origin, to an account: its author, then its committer. Run it after"
  echo "push.sh. It changes nothing."
  echo ""
  echo "Exit codes:"
  echo "  0  both are linked to an account"
  echo "  1  one or both are linked to no account: the identity, and the file"
  echo "     git's own identity comes from, on stderr; one line on stdout"
  echo "  2  not checked, said on both streams: no such commit, origin names"
  echo "     no host/owner/repo,"
  echo "     gh is missing or refused (its own message is shown), or"
  echo "     _attest-gate.sh is not beside this script or its target"
  exit 0
fi

REV=${1:-HEAD}
SELF=${BASH_SOURCE[0]}
case $SELF in /*) ;; *) SELF=$PWD/$SELF ;; esac

# Said on both streams, as an unposted attestation is (CR 4157): Step 7
# reports the stdout line, and the reason is on stderr.
not_checked() {
  echo "Attribution: NOT checked: $1." >&2
  echo "Attribution: NOT checked on $REV; the reason is on stderr."
  exit 2
}

# This script's own directory through the symlink chain, as push.sh finds
# _attest-gate.sh: a per-file link's directory may hold nothing else.
_self=$SELF
_n=0
while [[ -L $_self && $_n -lt 10 ]]; do
  _t=$(readlink "$_self") || break
  case $_t in
    /*) _self=$_t ;;
    *) _self=$(dirname "$_self")/$_t ;;
  esac
  _n=$((_n + 1))
done
LIB=""
for _d in "$(dirname "$SELF")" "$(cd -P "$(dirname "$_self")" 2>/dev/null && pwd -P)"; do
  if [[ -n "$_d" && -f "$_d/_attest-gate.sh" ]]; then
    LIB="$_d/_attest-gate.sh"
    break
  fi
done
[[ -n "$LIB" ]] || not_checked "_attest-gate.sh is not beside $SELF or its target; link or restore it"
# shellcheck source=_attest-gate.sh
. "$LIB"

# Intentional silent fallback: outside a git checkout there is no toplevel, so
# run against the current directory, where the rev-parse below then fails on
# its own terms.
PROJECT_ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
cd "$PROJECT_ROOT"

SHA=$(git rev-parse --verify --quiet "$REV^{commit}") || not_checked "'$REV' names no commit here"

# Where the push went: origin's push URL when it has one, else its URL. The
# configured value, not `git remote get-url`, which expands insteadOf.
URL=$(git config --get-all remote.origin.pushurl) || URL=""
case $URL in
  *$'\n'*) not_checked "origin pushes to more than one URL, so there is no one repository to ask" ;;
  "") URL=$(git config --get remote.origin.url) || URL="" ;;
esac
_attest_repo_of "$URL"
REPO=$ATTEST_REPO
[[ -n "$REPO" ]] || not_checked "origin ($(_attest_shown "${URL:-none}")) can't be read as a repository: $ATTEST_WHY"
HOST=${REPO%%/*}
API_PATH=${REPO#*/}
command -v gh >/dev/null 2>&1 || not_checked "gh is not on PATH"

# gh's stderr is not redirected: its refusal is the operator's to read.
RC=0
LINKED=$(gh api --hostname "$HOST" "repos/$API_PATH/commits/$SHA" \
  --jq '[(.author != null), (.committer != null)] | map(tostring) | join(" ")') || RC=$?
[[ $RC -eq 0 ]] || not_checked "gh could not read $SHA on $REPO (exit $RC; its own message is above)"
read -r AUTHOR_LINKED COMMITTER_LINKED <<<"$LINKED"
case "$AUTHOR_LINKED $COMMITTER_LINKED" in
  "true true")
    echo "Attribution: GitHub links $SHA's author and committer to an account ($REPO)."
    exit 0
    ;;
  "true false" | "false true" | "false false") ;;
  *) not_checked "gh answered '$LINKED' for $SHA on $REPO, which is not two true/false words" ;;
esac

UNLINKED=""
[[ $AUTHOR_LINKED == true ]] || UNLINKED="author $(git log -1 --format='%an <%ae>' "$SHA")"
if [[ $COMMITTER_LINKED != true ]]; then
  [[ -z "$UNLINKED" ]] || UNLINKED="$UNLINKED, "
  UNLINKED="${UNLINKED}committer $(git log -1 --format='%cn <%ce>' "$SHA")"
fi

{
  echo ""
  echo "NOT ATTRIBUTED: GitHub links $SHA on $REPO to no account for its"
  echo "  $UNLINKED."
  echo "  Commits pushed under it keep it. While git's identity here is the same,"
  echo "  every new commit gets it too. git's identity, and where each value is set:"
  for key in user.name user.email; do
    git config --show-origin --get "$key" | sed "s/^/    $key  /" || echo "    $key  (unset)"
  done
  for var in GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL EMAIL; do
    [[ -z "${!var:-}" ]] || echo "    $var is set in the environment, and outranks the config"
  done
  echo "  If it isn't the identity you commit as (a test identity never is), put"
  echo "  yours back where it is set, before the next commit. A fixture's"
  echo "  identity goes in git -c or the fixture repo's own config, never --global."
  echo "  An email that is on no account, or not verified on one, reads the same."
} >&2
echo "Attribution: NOT linked on $SHA ($UNLINKED); the reason is on stderr."
exit 1
