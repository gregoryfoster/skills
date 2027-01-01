#!/usr/bin/env bash
# Print this host's Tailscale address, waiting for tailscaled to assign one.
#
# Copied in by init-project-fastapi (BIND=tailnet), from CannObserv/notifier's.
# The service binds this address alone, so nothing off the tailnet can reach it.
#
# After=tailscaled.service orders the start, but doesn't wait for an address,
# and binding one that isn't there yet fails. Two rules, both from
# CannObserv/observo#473 and #479, where a broker was down for two weeks:
#
#   1. Read /proc/net/fib_trie, never `ip addr` or another netlink client. A
#      unit's sandbox can kill one without a word, and the wait then sees nothing.
#   2. Time out with an error. There is no other address that is safe to bind,
#      so the start fails and systemd retries it.
#
# Usage: host="$(scripts/tailnet_bind.sh)": the address on stdout, notes on stderr.
# Exit 0 with an address, 1 when none came within TAILNET_WAIT_SECONDS (60), or
# when there are two in Tailscale's range. Carrier and cloud networks use that
# range too, and nothing here says which of the two is the tailnet's. A host whose
# own network is in 100.64.0.0/10 can't use this script.
set -euo pipefail

case "${1:-}" in
  -h | --help)
    sed -n '2,/^set /{/^set /d;s/^# \{0,1\}//;p;}' "$0"
    exit 0
    ;;
esac

# For tests, and a laptop with no tailnet. Never in a unit or an env file: every
# start would then bind it, on the tailnet or not. test_tailnet_bind.py checks.
if [[ -n "${TAILNET_BIND_HOST:-}" ]]; then
  echo "tailnet_bind: TAILNET_BIND_HOST is set: $TAILNET_BIND_HOST, not the tailnet's address" >&2
  echo "$TAILNET_BIND_HOST"
  exit 0
fi

WAIT_SECONDS="${TAILNET_WAIT_SECONDS:-60}"
[[ "$WAIT_SECONDS" =~ ^[0-9]+$ ]] || {
  echo "tailnet_bind: TAILNET_WAIT_SECONDS=$WAIT_SECONDS is not a whole number" >&2
  exit 1
}
FIB_TRIE="${TAILNET_FIB_TRIE:-/proc/net/fib_trie}" # another file in a test

# Tailscale's range is 100.64.0.0/10. Only an address the kernel calls LOCAL
# counts, so a peer's route is never taken for this host's own address.
tailnet_addresses() {
  awk '
    $1 == "|--" { split($2, octet, "."); address = $2; next }
    /\/32 host LOCAL/ && octet[1] == 100 && octet[2] >= 64 && octet[2] <= 127 {
      if (!seen[address]++) print address
    }
  ' "$FIB_TRIE"
}

deadline=$((SECONDS + WAIT_SECONDS))
announced=0
while :; do
  if address="$(tailnet_addresses)" && [[ -n "$address" ]]; then
    if [[ "$address" == *$'\n'* ]]; then
      echo "tailnet_bind: more than one address in 100.64.0.0/10, so which is the tailnet's is unknown:" \
        "${address//$'\n'/ }" >&2
      exit 1
    fi
    if ((announced)); then echo "tailnet_bind: address ready: $address" >&2; fi
    echo "$address"
    exit 0
  fi
  if ((SECONDS >= deadline)); then
    echo "tailnet_bind: no Tailscale address after ${WAIT_SECONDS}s, and no other is safe to bind." \
      "See: systemctl status tailscaled; tailscale status" >&2
    exit 1
  fi
  if ((!announced)); then
    echo "tailnet_bind: waiting up to ${WAIT_SECONDS}s for tailscaled to assign an address" >&2
    announced=1
  fi
  sleep 1
done
