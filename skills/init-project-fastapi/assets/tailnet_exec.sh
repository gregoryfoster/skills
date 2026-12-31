#!/usr/bin/env bash
# Run one of the venv's programs on this host's tailnet address, and no other.
#
# Copied in by init-project-fastapi (BIND=tailnet). The argument TAILNET_HOST,
# exactly, becomes the address scripts/tailnet_bind.sh prints:
#
#   scripts/tailnet_exec.sh uvicorn src.api.main:app --host TAILNET_HOST --port 8000
#
# The unit and the dev server both start this way. Finding the address and
# binding it in one process means a start can't use one an earlier start found.
# Exit 2 when no argument is TAILNET_HOST, since the program would then choose
# its own address.
set -euo pipefail

case "${1:-}" in
  "" | -h | --help)
    sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p;}' "$0"
    [[ -n "${1:-}" ]] && exit 0
    exit 2
    ;;
esac

# By the physical path: under the unit this is releases/<sha12>, never the live
# link, or a process still draining after a deploy would import the next
# release's packages (gregoryfoster/skills#649).
ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
program="$1"
shift

found=0
for arg in "$@"; do
  if [[ "$arg" == TAILNET_HOST ]]; then found=1; fi
done
if ((!found)); then
  echo "tailnet_exec: no argument is TAILNET_HOST, so $program would choose its own address" >&2
  exit 2
fi

host="$("$ROOT/scripts/tailnet_bind.sh")"
args=()
for arg in "$@"; do
  if [[ "$arg" == TAILNET_HOST ]]; then arg="$host"; fi
  args+=("$arg")
done
cd "$ROOT"
# The venv's own program, never `uv run`: a release is read-only, and no start
# syncs anything.
exec "$ROOT/.venv/bin/$program" "${args[@]}"
