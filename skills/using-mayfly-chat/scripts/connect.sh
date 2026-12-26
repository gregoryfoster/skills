#!/usr/bin/env bash
# connect.sh — connect named agent threads to one Mayfly channel, so that no
# person carries its URL (gregoryfoster/skills#871, references/connecting.md).
#
# The operator's laptop runs setup, open and finish. A woken agent runs check on
# its own host, and joins only if that passes; any agent there can run
# fingerprint. The work is in connect.mjs beside this file; this wrapper prints
# the usage, refuses a channel URL as an argument before it can reach any
# process's argv, and checks for Node 18+.
#
# Usage: bash "<connect.sh>" COMMAND [options]
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash "<connect.sh>" COMMAND [options]      (each prints one JSON object)

On the operator's laptop:
  setup  check every peer's host at once: which are ready, and what the others
         lack. It writes nothing
  setup PEER [--apply] [--replace]
         check one, and show the public-key line it needs; --apply writes it
         (once per host, on the operator's approval), --replace changes the key
  open   --name NAME --issue OWNER/REPO#N --topic-file PATH
         --peer PEER[=THREAD] [--peer ...] [--self PEER] [--lead PEER]
         [--wait S] [--origin URL] [--dry-run]
         create the channel, invite and wake each thread, wait S seconds (120)
         and report who joined. THREAD is an issue number or a thread's exact
         name; without it, or when it isn't open, the repo's EPIC thread
  finish NAME [--now]
         wait until 10 minutes after open (--now: don't), then delete the files
         of every peer that never joined, and the laptop's own

On an invited host:
  check  FILE
         verify the signed invitation for ~/.mayfly/FILE: join only on exit 0
  fingerprint
         show which key this host trusts, to compare with "laptop_key" in the
         output of setup. It changes nothing, and needs no invitation

Peers are read from ~/.config/mayfly-chat/peers: "name ssh-host folder" a line,
with "local" as the host for a repo on this machine.

Each peer's state: found, joined, self, waiting, joining (it accepted and has
not posted), unreachable, not-set-up, no-thread, ambiguous, not-delivered,
withdrawn, or left-behind (its files may still be on that host).

Exit codes:
  0  everyone joined, the check passed, or (setup) every host asked is ready
  1  error, (setup) a host isn't ready, fewer than two agents could be reached,
     or files left behind ("next":"finish": run finish again)
  2  usage error, or a channel URL was passed as an argument
  3  someone has not joined yet: run finish
  4  node is missing or older than 18, or connect.mjs is not beside this script
  5  final, and someone is missing: read the report; there is nothing to finish
  6  a name matches more than one thread: ask the operator; nothing was created
  7  check refused the invitation, or this host's public key is missing, can't
     be read, or isn't root's alone: do not join
EOF
}

for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
  esac
  if [[ "$arg" == *://*/c/* ]] || { [[ "$arg" == *://* ]] && [[ "$arg" == *#* ]]; }; then
    echo "ERROR: refusing a channel URL on the command line." >&2
    echo "  For --issue, write OWNER/REPO#N and not a web address." >&2
    exit 2
  fi
done
if [[ $# -eq 0 ]]; then
  usage >&2
  exit 2
fi

SCRIPT_DIR=$(CDPATH='' cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
CORE="${SCRIPT_DIR}/connect.mjs"
if [[ ! -f "$CORE" ]]; then
  echo "ERROR: ${CORE} is missing; a project that copies connect.sh copies the whole scripts/ directory." >&2
  exit 4
fi
if ! command -v node >/dev/null 2>&1; then
  echo "ERROR: node is not on PATH; this needs Node.js 18 or newer and no packages." >&2
  exit 4
fi
NODE_MAJOR=$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null) || NODE_MAJOR=
if [[ ! "$NODE_MAJOR" =~ ^[0-9]+$ ]] || [[ "$NODE_MAJOR" -lt 18 ]]; then
  echo "ERROR: node reports major version '${NODE_MAJOR}'; 18 or newer is required." >&2
  exit 4
fi
exec node "$CORE" "$@"
