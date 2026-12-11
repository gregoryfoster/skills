#!/usr/bin/env bash
# install-git-credential.sh — register git-credential-env.sh for origin (#754).
#
# Writes two keys to the clone's local config (.git/config, which linked
# worktrees share), scoped to origin's push URL:
#
#   credential.<url>.helper      = !bash '<helper>' '<primary>/.env'
#   credential.<url>.useHttpPath = true
#
# git matches a credential section against the URL it contacts, path
# included once useHttpPath is set, so the token goes to this repository's
# own remote only: never to another repo, another host, or a public
# submodule fetch. The URL is `git remote get-url --push origin`, after
# insteadOf and pushurl, because that is the one git contacts.
#
# Helpers the host already has stay where they are, and git asks them first.
# This adds one after them and removes only what it wrote. An SSH origin needs
# nothing, and the script says so.
#
# Paths are the primary checkout's, by the rule gh-env.sh uses (CR 4070): a
# common dir named .git sits in its checkout; any other shape (a submodule's)
# is its own primary.
set -euo pipefail

usage() {
  cat <<'USAGE'
install-git-credential.sh — let git push to an HTTPS origin with .env's GH_TOKEN

Usage (from inside the repository):
  bash install-git-credential.sh            install or update
  bash install-git-credential.sh --check    report; change nothing
  bash install-git-credential.sh --uninstall

Registers git-credential-env.sh in the clone's local config, scoped to
origin's push URL, so git gets GH_TOKEN from the primary checkout's .env for
that repository only. Never prints the token.

Exit codes:
  0  installed and current, or nothing to do (origin is not HTTPS)
  1  --check only: origin is HTTPS and the entry is missing or stale
  2  not a repository, no origin, origin's URL carries credentials, or
     git-credential-env.sh not found
USAGE
}

mode=install
case ${1:-} in
  "") ;;
  --check) mode=check ;;
  --uninstall) mode=uninstall ;;
  -h | --help)
    usage
    exit 0
    ;;
  *)
    echo "install-git-credential.sh: unknown argument: $1 (--help for usage)" >&2
    exit 2
    ;;
esac

say() { printf 'git-credential: %s\n' "$*"; }
die() {
  printf 'git-credential: %s\n' "$*" >&2
  exit 2
}
git_clean() { env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git "$@"; }

SKILL_REL=skills/using-github-cli/scripts
HELPER_NAME=git-credential-env.sh
# git config matches a value pattern as a regex.
HELPER_RE='git-credential-env\.sh'

root=$(git_clean rev-parse --show-toplevel 2>/dev/null) || die "not inside a git repository"
primary=$root
common=$(git_clean -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || common=""
case $common in */.git) [ ! -d "${common%/.git}" ] || primary=${common%/.git} ;; esac

# Our entries, anywhere in the local config: "<key> <value>" lines whose value
# names this helper.
ours() {
  git_clean -C "$root" config --local --get-regexp '^credential\..*\.helper$' 2>/dev/null |
    grep -F -- "$HELPER_NAME" || true
}

# remove_entries <url>: our helper under that URL, and useHttpPath
# when nothing else is left there.
remove_entries() {
  local url=$1
  git_clean -C "$root" config --local --unset-all "credential.$url.helper" "$HELPER_RE" 2>/dev/null || true
  if ! git_clean -C "$root" config --local --get-all "credential.$url.helper" >/dev/null 2>&1; then
    git_clean -C "$root" config --local --unset-all "credential.$url.usehttppath" 2>/dev/null || true
  fi
}

# The URL of a "credential.<url>.helper <value>" line.
url_of() {
  local key=${1%% *}
  key=${key#credential.}
  printf '%s' "${key%.helper}"
}

if [ "$mode" = uninstall ]; then
  n=0
  while IFS= read -r entry; do
    [ -n "$entry" ] || continue
    remove_entries "$(url_of "$entry")"
    n=$((n + 1))
  done <<EOF
$(ours)
EOF
  say "removed $n entr$([ "$n" -eq 1 ] && echo y || echo ies) naming $HELPER_NAME"
  exit 0
fi

url=$(git_clean -C "$root" remote get-url --push origin 2>/dev/null) || die "this repository has no origin remote"
case $url in
  https://*@* | http://*@*)
    die "origin's URL carries credentials; remove them from the URL first (it is not printed here)"
    ;;
  https://*) ;;
  *)
    say "origin is not HTTPS, so git needs no credential helper from this skill; nothing to do"
    exit 0
    ;;
esac

helper=""
for cand in "$primary/$SKILL_REL/$HELPER_NAME" "$primary/.claude/$SKILL_REL/$HELPER_NAME" \
  "$root/$SKILL_REL/$HELPER_NAME"; do
  if [ -f "$cand" ]; then
    helper=$cand
    break
  fi
done
if [ -z "$helper" ]; then
  self_dir=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || self_dir=""
  [ -z "$self_dir" ] || [ ! -f "$self_dir/$HELPER_NAME" ] || helper=$self_dir/$HELPER_NAME
fi
[ -n "$helper" ] || die "$HELPER_NAME not found; link the using-github-cli skill at $SKILL_REL/.."
env_file=$primary/.env
if ! [ -e "$env_file" ] && [ -e "$root/.env" ]; then
  env_file=$root/.env
fi

value=$(printf '!bash %q %q' "$helper" "$env_file")
current=$(git_clean -C "$root" config --local --get-all "credential.$url.helper" 2>/dev/null | grep -F -- "$HELPER_NAME" || true)
stale=$(ours | while IFS= read -r entry; do
  [ "$(url_of "$entry")" = "$url" ] || printf '%s\n' "$(url_of "$entry")"
done)

if [ "$mode" = check ]; then
  rc=0
  if [ "$current" != "$value" ]; then
    say "origin ($url) has no current entry for $HELPER_NAME; install it with: bash $0"
    rc=1
  else
    say "origin ($url) asks $HELPER_NAME for GH_TOKEN from $env_file"
  fi
  if [ -n "$stale" ]; then
    say "stale entries for other URLs (origin moved?): $(printf '%s' "$stale" | tr '\n' ' ')"
    rc=1
  fi
  [ -r "$env_file" ] || say "warning: $env_file is not readable, so the helper will answer nothing"
  others=$(git_clean -C "$root" config --show-scope --get-regexp '^credential\.(.*\.)?helper$' 2>/dev/null | grep -vF -- "$HELPER_NAME" || true)
  if [ -n "$others" ]; then
    say "other credential helpers git may ask first (scope, key, value):"
    printf '%s\n' "$others" | sed 's/^/  /'
  fi
  exit "$rc"
fi

# Install: drop stale entries (ours only), then write the current one once.
if [ -n "$stale" ]; then
  while IFS= read -r old; do
    [ -n "$old" ] && remove_entries "$old"
  done <<EOF
$stale
EOF
fi
if [ "$current" = "$value" ]; then
  say "already installed for origin ($url)"
  exit 0
fi
[ -z "$current" ] || git_clean -C "$root" config --local --unset-all "credential.$url.helper" "$HELPER_RE"
git_clean -C "$root" config --local --add "credential.$url.helper" "$value"
git_clean -C "$root" config --local "credential.$url.useHttpPath" true
say "installed for origin ($url): git asks $HELPER_NAME for GH_TOKEN from $env_file"
[ -r "$env_file" ] || say "warning: $env_file is not readable yet, so the helper answers nothing until it is"
