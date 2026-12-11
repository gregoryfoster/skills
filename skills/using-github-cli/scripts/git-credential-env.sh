#!/usr/bin/env bash
# git-credential-env.sh — a git credential helper that answers from .env (#754).
#
# git doesn't read GH_TOKEN, so a push to an HTTPS origin needs a helper.
# This one hands git the repo's own GH_TOKEN, read from the primary checkout's
# .env through env-value.sh (beside this script) on every call, so a rotated
# token is used at once. install-git-credential.sh registers it in the clone's
# local .git/config, scoped to origin's push URL with useHttpPath, so git asks
# it about that one repository and nothing else.
#
# It answers `get` only. `store` and `erase` are no-ops here, and the
# installer's reset entry keeps every other helper from seeing origin's
# token, so nothing keeps a copy (CR 4121). With no token it prints nothing
# and exits 0, and git falls through to its usual failure. The token reaches
# git on stdout, never on a command line.
#
# git runs it as `<configured command> <op>`: $1 is the .env file, $2 the op.
set -euo pipefail

case ${1:-} in
  -h | --help)
    cat <<'USAGE'
git-credential-env.sh — git credential helper: GH_TOKEN from a .env file

Usage (git runs it; install-git-credential.sh registers it):
  bash git-credential-env.sh <ENV_FILE> <get|store|erase>

`get` for https://github.com prints `username=x-access-token` and
`password=<GH_TOKEN>` from ENV_FILE, read as data by env-value.sh. Any other
op, protocol or host, or no token, prints nothing. Always exits 0.
USAGE
    exit 0
    ;;
esac

env_file=${1:-}
op=${2:-}
# git writes the request on stdin; read it all, so git never writes to a
# closed pipe, and keep the protocol and host for the checks below.
protocol=""
host=""
while IFS= read -r kv; do
  [ -n "$kv" ] || break
  case $kv in
    protocol=*) protocol=${kv#protocol=} ;;
    host=*) host=${kv#host=} ;;
  esac
done || true
[ "$op" = get ] || exit 0
# The config scopes this helper to one github.com URL. If it is ever reached
# for anything else anyway, it says nothing: another host, or plain http,
# which would send the token in the clear (CR 4134). git always names both.
# It matches hosts without case, and :443 is https's own port, so both are
# normalised first (CR 4123).
[ "$protocol" = https ] || exit 0
host=$(printf '%s' "$host" | tr '[:upper:]' '[:lower:]')
host=${host%:443}
[ "$host" = github.com ] || exit 0
[ -n "$env_file" ] || exit 0

dir=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 0
token=$(bash "$dir/env-value.sh" GH_TOKEN "$env_file" 2>/dev/null) || exit 0
[ -n "$token" ] || exit 0
printf 'username=x-access-token\npassword=%s\n' "$token"
