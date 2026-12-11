#!/usr/bin/env bash
# install-git-credential.sh — register git-credential-env.sh for origin (#754).
#
# Writes to the clone's local config (.git/config, which linked worktrees
# share), in origin's push-URL section:
#
#   credential.<url>.helper = ''                                      (a reset)
#   credential.<url>.helper = !bash '<helper>' '<primary>/.env'
#   credential.<url>.useHttpPath = true
#   credential.<url>.usingGithubCliHelper = <that helper value>      (marker)
#   credential.<url>.usingGithubCliAdded  = reset usehttppath        (marker)
#
# git matches a credential section against the URL it contacts, path
# included once useHttpPath is set, so the token goes to this repository's
# own remote only: never to another repo, another host, or a public
# submodule fetch. The URL is `git remote get-url --push origin`, after
# insteadOf and pushurl, because that is the one git contacts, spelled as
# git matches it, its path percent-encoded (CR 4133). Only a
# github.com origin is accepted, since the helper answers for no other host.
#
# The empty entry clears every helper configured before it, for origin's URL
# only (CR 4121). git sends `store` to every helper after a push, so without
# it a host's osxkeychain, libsecret or `store` would keep a copy of the
# token, and answer with that stale copy after a rotation. Other URLs keep
# the host's helpers.
#
# The markers record exactly what this script wrote, so it removes only that
# (CR 4125): a look-alike entry someone else wrote is reported, never touched,
# and a reset or useHttpPath that was already there stays. Entries for a URL
# that is no longer origin's, HTTPS or not, are stale and removed (CR 4126).
#
# Paths are the primary checkout's, by the rule gh-env.sh uses (CR 4070): a
# common dir named .git sits in its checkout; any other shape (a submodule's)
# is its own primary. They are written in POSIX single quotes, since git runs
# the helper with sh, and dash has no $'…' (CR 4124). Needs git 2.31 or later.
set -euo pipefail

usage() {
  cat <<'USAGE'
install-git-credential.sh — let git push to an HTTPS origin with .env's GH_TOKEN

Usage (from inside the repository):
  bash install-git-credential.sh            install or update
  bash install-git-credential.sh --check    report; change nothing
  bash install-git-credential.sh --uninstall

Registers git-credential-env.sh in the clone's local config, for origin's
push URL alone, so git gets GH_TOKEN from the primary checkout's .env for
that repository only, and no other credential helper is asked about it or
stores it. Never prints the token. Needs git 2.31 or later.

Exit codes:
  0  installed and current, or nothing to do (origin is not HTTPS)
  1  --check only: origin's entry is missing or out of date, or a stale
     entry remains for another URL
  2  not a repository, git too old, no origin, origin's URL carries
     credentials, origin is not on github.com, or git-credential-env.sh
     not found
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
# sq <s>: s in POSIX single quotes, for a command sh will run.
sq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

SKILL_REL=skills/using-github-cli/scripts
HELPER_NAME=git-credential-env.sh
MARK_HELPER=usinggithubclihelper
MARK_ADDED=usinggithubcliadded

root=$(git_clean rev-parse --show-toplevel 2>/dev/null) || die "not inside a git repository"
lcfg() { git_clean -C "$root" config --local "$@"; }

# git before 2.31 has no --path-format and answers with something else, so
# anything but one absolute path is refused rather than guessed at (CR 4128).
common=$(git_clean -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || common=""
case $common in
  /*) ;;
  *) die "git 2.31 or later is needed (rev-parse --path-format=absolute); this git is $(git --version)" ;;
esac
case $common in *$'\n'*) die "git 2.31 or later is needed (rev-parse --path-format=absolute)" ;; esac
primary=$root
case $common in */.git) [ ! -d "${common%/.git}" ] || primary=${common%/.git} ;; esac

# --- what this script wrote before: one section per marker ----------------
# `git config -z` ends each entry with NUL and puts a newline between key and
# value, so a URL with a space survives (CR 4127).
MARKED_URLS=()
MARKED_VALUES=()
while IFS= read -r -d '' entry; do
  key=${entry%%$'\n'*}
  val=${entry#*$'\n'}
  key=${key#credential.}
  MARKED_URLS+=("${key%."$MARK_HELPER"}")
  MARKED_VALUES+=("$val")
done < <(lcfg -z --get-regexp "^credential\\..*\\.$MARK_HELPER\$" 2>/dev/null || true)

# remove_ours <url> <helper value>: exactly what the markers say was written.
remove_ours() {
  local url=$1 val=$2 added v i n reset=""
  local -a vals=() keep=()
  added=$(lcfg --get "credential.$url.$MARK_ADDED" 2>/dev/null || true)
  case " $added " in *" reset "*) reset=1 ;; esac
  # Rebuild the section's helper list without our value, and without the one
  # reset written just before it, so a reset of the user's own stays.
  while IFS= read -r -d '' v; do vals+=("$v"); done < <(lcfg -z --get-all "credential.$url.helper" 2>/dev/null || true)
  n=${#vals[@]}
  i=0
  while [ "$i" -lt "$n" ]; do
    if [ -n "$reset" ] && [ -z "${vals[i]}" ] && [ $((i + 1)) -lt "$n" ] && [ "${vals[i + 1]}" = "$val" ]; then
      i=$((i + 2))
      reset=""
      continue
    fi
    [ "${vals[i]}" = "$val" ] || keep+=("${vals[i]}")
    i=$((i + 1))
  done
  if [ "${#keep[@]}" -ne "$n" ]; then
    lcfg --unset-all "credential.$url.helper" 2>/dev/null || true
    for v in ${keep[@]+"${keep[@]}"}; do lcfg --add "credential.$url.helper" "$v"; done
  fi
  case " $added " in *" usehttppath "*) lcfg --unset-all "credential.$url.usehttppath" 2>/dev/null || true ;; esac
  lcfg --unset-all "credential.$url.$MARK_HELPER" 2>/dev/null || true
  lcfg --unset-all "credential.$url.$MARK_ADDED" 2>/dev/null || true
}

# Entries that name the helper but that no marker accounts for: reported only.
report_lookalikes() {
  local entry key val i known
  while IFS= read -r -d '' entry; do
    key=${entry%%$'\n'*}
    val=${entry#*$'\n'}
    case $val in *"$HELPER_NAME"*) ;; *) continue ;; esac
    known=""
    # What this run just wrote for origin counts as ours too.
    [ -z "${target:-}" ] || [ "credential.$target.helper" != "$key" ] || [ "$val" != "${value:-}" ] || known=1
    for i in "${!MARKED_VALUES[@]}"; do
      [ "credential.${MARKED_URLS[i]}.helper" = "$key" ] && [ "${MARKED_VALUES[i]}" = "$val" ] && known=1
    done
    [ -n "$known" ] || say "left alone: $key names $HELPER_NAME but this script didn't write it"
  done < <(lcfg -z --get-regexp '^credential\..*\.helper$' 2>/dev/null || true)
}

# The URL as git matches a credential section against it (credential.c):
# the path decoded, trailing slashes trimmed, then every byte but
# [A-Za-z0-9._~-] and `/` percent-encoded in upper case. A key spelled any
# other way never matches: git asks for r%40v2.git, not r@v2.git (CR 4133).
# Bytes, through od, so the locale doesn't matter. gh-env.sh keeps a copy.
git_url() {
  local u=$1 rest path out="" i=0 b c
  local -a hex
  rest=${u#*://}
  case $rest in */*) ;; *)
    printf '%s' "$u"
    return
    ;;
  esac
  path=${rest#*/}
  # od prints the bytes as whitespace-separated hex, so splitting is the point.
  # shellcheck disable=SC2207
  hex=($(printf '%s' "$path" | od -An -v -tx1))
  while [ "$i" -lt "${#hex[@]}" ]; do
    b=${hex[i]}
    i=$((i + 1))
    # %XX is byte XX, decoded before it is encoded again.
    if [ "$b" = 25 ] && [ $((i + 2)) -le "${#hex[@]}" ]; then
      printf -v c '%b' "\\x${hex[i]}\\x${hex[i + 1]}"
      case $c in [0-9A-Fa-f][0-9A-Fa-f])
        printf -v b '%02x' "$((16#$c))"
        i=$((i + 2))
        ;;
      esac
    fi
    case $b in
      2d | 2e | 2f | 5f | 7e | 3[0-9] | 4[1-9a-f] | 5[0-9a] | 6[1-9a-f] | 7[0-9a]) printf -v c '%b' "\\x$b" ;;
      *) printf -v c '%%%02X' "$((16#$b))" ;;
    esac
    out+=$c
  done
  while [ "${out%/}" != "$out" ]; do out=${out%/}; done
  printf '%s://%s/%s' "${u%%://*}" "${rest%%/*}" "$out"
}

# --- origin ------------------------------------------------------------------
url=$(git_clean -C "$root" remote get-url --push origin 2>/dev/null) || url=""
target=""
problem=""
# Credentials live in the authority, before the first `/`; an `@` in the
# path is just a name (CR 4133).
authority=${url#*://}
authority=${authority%%/*}
case $url in
  "") problem="this repository has no origin remote" ;;
  http://* | https://*)
    case $authority in
      *@*) problem="origin's URL carries credentials; remove them from the URL first (it is not printed here)" ;;
      *)
        hostport=$(printf '%s' "$authority" | tr '[:upper:]' '[:lower:]')
        case $url in
          https://*)
            if [ "${hostport%:443}" = github.com ]; then
              target=$(git_url "$url")
            else
              problem="origin ($url) is not on github.com, and $HELPER_NAME answers for github.com only"
            fi
            ;;
        esac
        ;;
    esac
    ;;
esac

# Sections marked for any URL but the current target are stale.
STALE_URLS=()
STALE_VALUES=()
for i in "${!MARKED_URLS[@]}"; do
  if [ "${MARKED_URLS[i]}" != "$target" ]; then
    STALE_URLS+=("${MARKED_URLS[i]}")
    STALE_VALUES+=("${MARKED_VALUES[i]}")
  fi
done

if [ "$mode" = uninstall ]; then
  for i in "${!MARKED_URLS[@]}"; do
    remove_ours "${MARKED_URLS[i]}" "${MARKED_VALUES[i]}"
  done
  n=${#MARKED_URLS[@]}
  say "removed this script's entries for $n URL$([ "$n" -eq 1 ] || echo s)"
  report_lookalikes
  exit 0
fi

rc=0
if [ "${#STALE_URLS[@]}" -gt 0 ]; then
  for i in "${!STALE_URLS[@]}"; do
    if [ "$mode" = check ]; then
      say "stale: an entry for ${STALE_URLS[i]}, which is not origin's HTTPS URL (origin moved?); install removes it"
      rc=1
    else
      remove_ours "${STALE_URLS[i]}" "${STALE_VALUES[i]}"
      say "removed the stale entry for ${STALE_URLS[i]}"
    fi
  done
fi
[ -z "$problem" ] || die "$problem"
if [ -z "$target" ]; then
  say "origin is not HTTPS, so git needs no credential helper from this skill; nothing to do"
  report_lookalikes
  exit "$rc"
fi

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
value="!bash $(sq "$helper") $(sq "$env_file")"
# From a linked worktree, a path inside it dies with it, and the config that
# names it is shared by every checkout of this clone: say so, as gh-env.sh
# does (CR 4066, CR 4135).
if [ "$root" != "$primary" ]; then
  for p in "$helper" "$env_file"; do
    case $p in
      "$root"/*)
        say "warning: the helper entry names $p, inside this linked worktree, so pushes from every checkout of this clone lose the token once the worktree is removed; link the skill and keep .env in the primary checkout, $primary, then re-run"
        break
        ;;
    esac
  done
fi

# Current: the marker names this value, and origin's helper list is a reset
# followed, somewhere later, by this value as its last entry.
is_current() {
  local marked list last seen_reset="" v
  marked=$(lcfg --get "credential.$target.$MARK_HELPER" 2>/dev/null || true)
  [ "$marked" = "$value" ] || return 1
  list=$(lcfg -z --get-all "credential.$target.helper" 2>/dev/null | tr '\0' '\n') || return 1
  last=""
  while IFS= read -r v; do
    [ -n "$v" ] || seen_reset=1
    last=$v
  done <<EOF
$list
EOF
  [ -n "$seen_reset" ] && [ "$last" = "$value" ]
}

if [ "$mode" = check ]; then
  if is_current; then
    say "origin ($target) asks $HELPER_NAME alone for GH_TOKEN, from $env_file"
  else
    say "origin ($target) has no current entry for $HELPER_NAME; install it with: bash $(sq "$0")"
    rc=1
  fi
  [ -r "$env_file" ] || say "warning: $env_file is not readable, so the helper will answer nothing"
  report_lookalikes
  exit "$rc"
fi

if is_current; then
  say "already installed for origin ($target)"
  report_lookalikes
  exit 0
fi
# Out of date: take out what was written before, then write it afresh, the
# reset first so it clears everything ahead of ours.
old=$(lcfg --get "credential.$target.$MARK_HELPER" 2>/dev/null || true)
[ -z "$old" ] || remove_ours "$target" "$old"
added="reset"
lcfg --add "credential.$target.helper" ""
lcfg --add "credential.$target.helper" "$value"
if [ "$(lcfg --type=bool --get "credential.$target.usehttppath" 2>/dev/null || true)" != true ]; then
  lcfg --unset-all "credential.$target.usehttppath" 2>/dev/null || true
  lcfg "credential.$target.useHttpPath" true
  added="$added usehttppath"
fi
lcfg "credential.$target.usingGithubCliHelper" "$value"
lcfg "credential.$target.usingGithubCliAdded" "$added"
say "installed for origin ($target): git asks $HELPER_NAME alone for GH_TOKEN, from $env_file"
[ -r "$env_file" ] || say "warning: $env_file is not readable yet, so the helper answers nothing until it is"
report_lookalikes
