#!/usr/bin/env bash
# report.sh — build the host's daily report and send it to the inventory service.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: bash report.sh [--config FILE] [--host NAME] [--root DIR]
                      [--print [--read-at ISO-8601]] [--retry-delay SECONDS]

Reads the host, builds its daily report, one JSON object of version 1, and
POSTs it to <url>/api/v1/inventory/<vm>/readings, as the knob's report line
names them (references/report.md, #486). The patching-hosts-report.service
unit runs it as root, daily; turning its timer on is a separate step.

The report is built key by key, never filtered from the probe's JSON: it
carries no apt URI, cmdline, PID, path or finding. Its facts come from
probe.sh --refresh-into <its own temp dir> --no-language --report-facts,
which never touches /var/lib/apt/lists; the temp dir and its lists are
removed on exit. When the facts call the reading quiet (a scheduled
host, nothing pending a lane takes, no reboot due), it writes the stamp
the probe dates the last run by to
/var/lib/patching-hosts-report/quiet-reading, whatever the push does;
never with --print (#749). A field a pattern refuses is sent as null,
never failing the push, and the journal names the field and the
pattern, never the value.
Over 262,144 bytes, maps is dropped, then candidates, then the run fails.

The key is read from $CREDENTIALS_DIRECTORY/inventory-key, which the unit's
LoadCredential= provides from the knob's key file, and reaches curl on
stdin: never argv, the environment or the knob.

Options:
  --config FILE      the knob (default: .skills/patching-hosts at the root of
                     the repo around the current directory)
  --host NAME        whose knob sections apply (default: `hostname`). The
                     install pins it: on <name>-next, during a move, it's
                     still <name>. The VM's name is the knob's, never this
  --root DIR         for fixtures: the probe reads DIR as probe.sh --root
                     does, and the disk GC's files are read under DIR;
                     hostname, df, tailscale, dpkg-query, apt-cache and the
                     runtimes' binaries still read the live system. The
                     quiet reading's marker is written under DIR
  --print            print the report and send nothing; needs no key
  --read-at ISO      with --print only: read_at, for a fixture's bytes
  --retry-delay SECONDS  the wait before the one retry (default 60)
  -h, --help         show this help

Exit codes:
  0  sent: the service answered 201 (new) or 200 (the same bytes again); or,
     with --print, printed
  1  the report couldn't be built: the probe's library missing, the host's
     name unreadable, or a body still over the cap with maps and
     candidates dropped
  2  usage error, an unreadable knob, no report line for this host, no
     key under $CREDENTIALS_DIRECTORY, or a key file that isn't one line of
     printable characters without spaces
  3  refused: 401 (the key is missing, unknown or revoked), 403 (a key for
     another vm), 413 (too large), 422 (not the contract: the service names
     the path), another 4xx, or a redirect (a 3xx: the URL is wrong)
  4  not sent: a 5xx or a transport error, twice; or a code the service
     never answers (a 1xx, or a 2xx but 200 and 201), once
USAGE
}

config="" host="" root="" print=0 read_at="" retry_delay=60
while [ "$#" -gt 0 ]; do
  case $1 in
    --config | --host | --root | --read-at | --retry-delay)
      [ "$#" -ge 2 ] || { echo "ERROR $1 needs a value" >&2; exit 2; }
      case $1 in
        --config) config=$2 ;;
        --host) host=$2 ;;
        --root) root=$2 ;;
        --read-at) read_at=$2 ;;
        --retry-delay) retry_delay=$2 ;;
      esac
      shift 2 ;;
    --print) print=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done
if [ -n "$read_at" ] && [ "$print" -ne 1 ]; then
  echo "ERROR --read-at goes with --print: a sent reading is read now" >&2
  exit 2
fi
case $retry_delay in '' | *[!0-9]*) echo "ERROR --retry-delay takes whole seconds" >&2; exit 2 ;; esac
case $root in "" | /*) ;; *) echo "ERROR --root takes an absolute path" >&2; exit 2 ;; esac
root=${root%/}

# --- shared libraries ---------------------------------------------------------
# Resolved through a symlink chain first, as probe.sh does: the skill is
# usually reached through a symlinked vendor tree.
_self="${BASH_SOURCE[0]}"
_n=0
while [ -L "$_self" ] && [ "$_n" -lt 10 ]; do
  _t="$(readlink "$_self" 2>/dev/null)" || break
  case "$_t" in
    /*) _self="$_t" ;;
    *) _self="$(dirname "$_self")/$_t" ;;
  esac
  _n=$((_n + 1))
done
_libdir="$(cd "$(dirname "$_self")" 2>/dev/null && pwd -P)" || _libdir=""
for _lib in _knob-lib.sh _report-lib.sh probe.sh; do
  if [ -z "$_libdir" ] || [ ! -f "$_libdir/$_lib" ]; then
    echo "ERROR $_lib not found next to $_self" >&2
    exit 1
  fi
done
# shellcheck source=_knob-lib.sh
. "$_libdir/_knob-lib.sh"
# shellcheck source=_report-lib.sh
. "$_libdir/_report-lib.sh"

# Every pattern above is C-locale: [:print:] is ASCII's.
export LC_ALL=C

# --- the knob's report line ---------------------------------------------------
if [ -z "$config" ]; then
  config="$(git rev-parse --show-toplevel 2>/dev/null || pwd)/.skills/patching-hosts"
fi
[ -n "$host" ] || host=$(hostname)
# Called plainly, never in a condition, as read-knob.sh calls it.
knob_load "$config" "$host" "$(date -u +%Y-%m-%d)"
if [ -z "$KNOB_REPORT_LINE" ]; then
  echo "ERROR the knob has no report line for $host (or only one in a glob section): this host doesn't report. See references/report.md" >&2
  exit 2
fi
vm=$KNOB_REPORT_VM url=${KNOB_REPORT_URL%/}

key=""
if [ "$print" -ne 1 ]; then
  kf="${CREDENTIALS_DIRECTORY:-}/inventory-key"
  if [ -z "${CREDENTIALS_DIRECTORY:-}" ] || [ ! -r "$kf" ]; then
    echo "ERROR no key at \$CREDENTIALS_DIRECTORY/inventory-key: run me through patching-hosts-report.service, whose LoadCredential= reads the knob's key file" >&2
    exit 2
  fi
  # One line, printable, no space: a key with another line would send
  # that line as a header of its own. Held in this shell only, never argv
  # or the environment.
  # The whole file, its trailing newlines dropped: a second line is
  # refused, not ignored.
  key=$(cat -- "$kf") || key=""
  key=${key%$'\r'}
  if [ -z "$key" ] || [ "${#key}" -gt 4096 ] || [[ $key == *[![:graph:]]* ]]; then
    echo "ERROR the key file isn't one line of printable characters without spaces" >&2
    exit 2
  fi
fi

# --- the read -----------------------------------------------------------------
tmp=$(mktemp -d "${TMPDIR:-/tmp}/patching-hosts-report.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

if [ -z "$read_at" ]; then read_at=$(date -u +%Y-%m-%dT%H:%M:%S+00:00); fi

# The probe, into its own temp dir: its lists are removed with it. Its JSON
# goes nowhere; only the facts file is read.
_pargs=(--config "$config" --host "$host" --refresh-into "$tmp/apt" --no-language --report-facts "$tmp/facts")
if [ -n "$root" ]; then _pargs+=(--root "$root"); fi
# The quiet reading's stamp, from before the probe starts (#749).
_qstamp=$(date -u +%Y%m%dT%H%M%SZ)
_prc=0
bash "$_libdir/probe.sh" "${_pargs[@]}" >/dev/null 2>"$tmp/probe.err" || _prc=$?
if [ "$_prc" -ne 0 ]; then
  echo "WARNING probe.sh exited $_prc, so probe is null and the host gets no plan: $(head -c 256 "$tmp/probe.err" | tr -c '[:print:]' ' ')" >&2
else
  rp_read_facts "$tmp/facts"
  [ "$RP_FACTS_OK" -eq 1 ] || echo "WARNING probe.sh's facts didn't finish, so probe is null" >&2
fi
rp_fact _v lists_refreshed
if [ "$_v" = 1 ] && [ -d "$tmp/apt/lists" ]; then
  RP_APT_OPTS+=(-o "Dir::State::Lists=$tmp/apt/lists/")
fi
# A quiet reading dates the host's last run, whatever the push then does
# (#749): only from a probe that exited 0 and finished its facts, and
# never with --print.
if [ "$print" -ne 1 ]; then
  if [ "$_prc" -ne 0 ]; then
    echo "quiet reading: not written: probe.sh exited $_prc" >&2
  elif [ "$RP_FACTS_OK" -ne 1 ]; then
    echo "quiet reading: not written: probe.sh's facts didn't finish" >&2
  else
    rp_quiet_marker "$root" "$_qstamp"
  fi
fi

_h=$(hostname 2>/dev/null) || _h=""
_h=${_h%%$'\n'*}
if [ -z "$_h" ] || ! rp_str_ok "$_h"; then
  echo "ERROR hostname couldn't be read as a string the contract carries: hostname is required" >&2
  exit 1
fi

RP_VM=$vm RP_READ_AT=$read_at RP_HOSTNAME=$_h
rp_pending_sets
rp_maps
rp_image_conf RP_IMAGE
rp_tailscale RP_TAILSCALE
rp_disk_gc RP_DISK_GC "$root"
rp_disk RP_DISK
rp_runtimes RP_RUNTIMES
body=""
_brc=0
rp_body body || _brc=$?
for _m in ${RP_NOTES[@]+"${RP_NOTES[@]}"}; do echo "NOTE $_m" >&2; done
if [ "$_brc" -ne 0 ]; then
  echo "ERROR the report is ${#body} bytes with maps and candidates dropped, over $RP_MAX_BODY: not sent" >&2
  exit 1
fi

if [ "$print" -eq 1 ]; then
  printf '%s\n' "$body"
  exit 0
fi

# --- sending ------------------------------------------------------------------
printf '%s' "$body" >"$tmp/body"
endpoint="$url/api/v1/inventory/$vm/readings"
send() {  # -> CODE (000 on a transport error) and CURL_RC
  CURL_RC=0
  # -q first: root's ~/.curlrc never applies, whose -v would write the key's
  # header to curl.err, and whose -L or proxy would send it elsewhere (CR 3319).
  CODE=$(printf 'X-API-Key: %s\n' "$key" |
    curl -q -sS -o "$tmp/resp" -w '%{http_code}' --max-time 60 \
      -H @- -H 'Content-Type: application/json' \
      --data-binary @"$tmp/body" "$endpoint" 2>"$tmp/curl.err") || CURL_RC=$?
  [ -n "$CODE" ] || CODE=000
}
send
tries=once
case $CODE in
  5[0-9][0-9] | 000)
    echo "WARNING not sent (HTTP $CODE, curl $CURL_RC): retrying once in ${retry_delay}s" >&2
    sleep "$retry_delay"
    send
    tries=twice ;;
esac
# What the service said, capped and on one line: a 422 names the path and
# the problem, never a value.
said=""
if [ -s "$tmp/resp" ]; then
  said=$(head -c 512 "$tmp/resp" | tr -c '[:print:]' ' ')
fi
case $CODE in
  201) echo "sent: 201, a new reading for $vm"; exit 0 ;;
  200) echo "sent: 200, the same reading again for $vm"; exit 0 ;;
  401) echo "ERROR 401: the key is missing, unknown or revoked${said:+: $said}" >&2; exit 3 ;;
  403) echo "ERROR 403: the key is for another vm than $vm${said:+: $said}" >&2; exit 3 ;;
  413) echo "ERROR 413: the body was too large${said:+: $said}" >&2; exit 3 ;;
  422) echo "ERROR 422: the service refused the report as not the contract${said:+: $said}" >&2; exit 3 ;;
  4[0-9][0-9]) echo "ERROR $CODE${said:+: $said}" >&2; exit 3 ;;
  # curl follows no redirect, and the key mustn't follow one either: fix the
  # knob's URL (CR 3318).
  3[0-9][0-9]) echo "ERROR $CODE: the service redirected; the knob's report URL isn't the service's own${said:+: $said}" >&2; exit 3 ;;
  000)
    echo "ERROR not sent: curl exited $CURL_RC $tries ($(head -c 256 "$tmp/curl.err" | tr -c '[:print:]' ' '))" >&2
    exit 4 ;;
  # Only a 5xx or a transport error was retried: say what happened (CR 3327).
  *) echo "ERROR HTTP $CODE, $tries${said:+: $said}" >&2; exit 4 ;;
esac
