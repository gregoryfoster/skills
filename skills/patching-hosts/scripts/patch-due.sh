#!/usr/bin/env bash
# patch-due.sh — tell co-status, hourly, whether this host's patch run is due or missed.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: bash patch-due.sh [--config FILE] [--host NAME] [--root DIR]
                         [--print] [--test-alert]

Reads whether a scheduled host's patch run is due or missed, and checks in
once to the co-status monitor the knob's patch-due line names
(references/due.md, #625). The patching-hosts-due.service unit runs it as
root, hourly; turning its timer on is a separate step. It never starts a
run: a run stays the owner's, in the host's own session.

Each hour it reads the cadence alone (probe.sh --cadence-only), with no apt.
When a weekday or #N window has closed with nothing on record after it, it
takes one full reading, the daily report's own (probe.sh --refresh-into
<its temp dir> --no-language --report-facts), to tell a quiet week from a
missed one: a quiet reading writes the quiet marker the probe dates the last
run by (report.md, A quiet week), and anything owed is a miss. What it
settled is kept in /var/lib/patching-hosts-due/settled, so the same window
is read once.

The kinds, each check-in's variables.kind:
  ok          within the cadence, a quiet week, or an excepted
              cadence:overdue: a freeze the owner declared (knob.md)
  due         an ok: a weekday or #N window is open, with no run since it
              opened
  missed      an alert: a window closed with no run since, and something a
              lane takes is pending, or a reboot is due
  no-run      an alert: no run is on record at all, and something is owed
  unreadable  an alert: a reading failed or couldn't be taken; the next hour
              reads again. Never an ok, never silence
  knob        an alert: the posture isn't scheduled, or no weekday or #N
              window says when a run is due
  test        an alert, sent by hand with --test-alert, reading nothing
Every check-in carries kind, host, last_run, window and body, and an alert
metadata.fault, its kind: co-status's shape (status#51), as the drift check
sends it (#641). One attempt: the next hour is the retry.

The key is read from $CREDENTIALS_DIRECTORY/status-checkin-key, which the
unit's LoadCredential= provides from the knob's key file, and reaches curl
on stdin: never argv, the environment or the knob.

Options:
  --config FILE   the knob (default: .skills/patching-hosts at the root of
                  the repo around the current directory)
  --host NAME     whose knob sections apply (default: `hostname`)
  --root DIR      for fixtures: the probe reads DIR as probe.sh --root does,
                  and the quiet marker and the settled record are under DIR
  --print         print the check-in it would send and send nothing; needs
                  no key, and writes neither the marker nor the record
  --test-alert    send one test alert, reading nothing: a real page
  -h, --help      show this help

Exit codes:
  0  co-status took the check-in (202), ok or alert; or, with --print,
     printed
  1  co-status didn't take it: another code, a redirect or a transport
     error. Nothing was sent that counts, and the monitor's grace turns the
     silence into missing
  2  usage error, an unreadable knob, no patch-due line for this host, no
     key under $CREDENTIALS_DIRECTORY, or a key file that isn't one line of
     printable characters without spaces
USAGE
}

config="" host="" root="" print=0 test_alert=0
while [ "$#" -gt 0 ]; do
  case $1 in
    --config | --host | --root)
      [ "$#" -ge 2 ] || { echo "ERROR $1 needs a value" >&2; exit 2; }
      case $1 in
        --config) config=$2 ;;
        --host) host=$2 ;;
        --root) root=$2 ;;
      esac
      shift 2 ;;
    --print) print=1; shift ;;
    --test-alert) test_alert=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done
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
    exit 2
  fi
done
# shellcheck source=_knob-lib.sh
. "$_libdir/_knob-lib.sh"
# shellcheck source=_report-lib.sh
. "$_libdir/_report-lib.sh"
export LC_ALL=C

# --- the knob's patch-due line ------------------------------------------------
if [ -z "$config" ]; then
  config="$(git rev-parse --show-toplevel 2>/dev/null || pwd)/.skills/patching-hosts"
fi
[ -n "$host" ] || host=$(hostname)
# Called plainly, never in a condition, as read-knob.sh calls it.
knob_load "$config" "$host" "$(date -u +%Y-%m-%d)"
if [ -z "$KNOB_DUE_LINE" ]; then
  echo "ERROR the knob has no patch-due line for $host (or only one in a glob section): this host has no check. See references/due.md" >&2
  exit 2
fi
url=${KNOB_DUE_URL%/}

key=""
if [ "$print" -ne 1 ]; then
  kf="${CREDENTIALS_DIRECTORY:-}/status-checkin-key"
  if [ -z "${CREDENTIALS_DIRECTORY:-}" ] || [ ! -r "$kf" ]; then
    echo "ERROR no key at \$CREDENTIALS_DIRECTORY/status-checkin-key: run me through patching-hosts-due.service, whose LoadCredential= reads the knob's key file" >&2
    exit 2
  fi
  # The whole file, its trailing newlines dropped: a second line is refused,
  # not ignored, since it would go out as a header of its own. Held in this
  # shell only, never argv or the environment.
  key=$(cat -- "$kf") || key=""
  key=${key%$'\r'}
  if [ -z "$key" ] || [ "${#key}" -gt 4096 ] || [[ $key == *[![:graph:]]* ]]; then
    echo "ERROR the key file isn't one line of printable characters without spaces" >&2
    exit 2
  fi
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/patching-hosts-due.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

# --- the verdict --------------------------------------------------------------
KIND="" BODY="" LAST=none WINDOW=none
verdict() { KIND=$1 BODY=$2; }

# A probe's stderr, its first line, capped and printable: never a value of
# ours, since the probe reads no key.
first_err() {  # <file>
  head -n 1 -- "$1" 2>/dev/null | head -c 200 | tr -c '[:print:]' ' '
}

# The settled record (#625): one line, tab-separated, of the window's key
# (last run, windows missed, the first, and the last window closed, which
# alone changes for a host with no run on record, CR 4216), what its
# reading said (quiet or owed), when, and why. Written through a checked temp file, under the
# unit's StateDirectory=; a write that fails is said, and costs only a
# second reading next hour.
STATE_DIR=$root/var/lib/patching-hosts-due
write_settled() {  # <line>
  local t
  if [ ! -d "$STATE_DIR" ]; then
    echo "settled: not written: $STATE_DIR isn't there; re-install the units (install-due.sh), whose StateDirectory= makes it" >&2
    return 0
  fi
  if ! t=$(mktemp "$STATE_DIR/.settled.XXXXXX" 2>/dev/null); then
    echo "settled: not written: no temp file could be made in $STATE_DIR" >&2
    return 0
  fi
  if printf '%s\n' "$1" >"$t" && chmod 0644 "$t" && mv -f "$t" "$STATE_DIR/settled"; then
    :
  else
    rm -f "$t"
    echo "settled: not written: $STATE_DIR/settled couldn't be replaced" >&2
  fi
}

stamp_iso() {  # <var> <YYYYMMDDTHHMMSSZ>
  local s=$2
  printf -v "$1" '%s-%s-%sT%s:%s:%sZ' "${s:0:4}" "${s:4:2}" "${s:6:2}" "${s:9:2}" "${s:11:2}" "${s:13:2}"
}

pargs=(--config "$config" --host "$host")
if [ -n "$root" ]; then pargs+=(--root "$root"); fi

# A closed window, or no run on record: one full reading says whether
# anything was owed, once per window.
settle() {
  local skey s0="" v0="" t0="" w0="" stamp frc=0 q unread why miss=missed iso m
  skey="$LAST $C_MISSED ${C_FIRST:-none} ${C_CLOSED:-none}"
  [ "$C_NO_RUN" != 1 ] || miss=no-run
  if [ -r "$STATE_DIR/settled" ]; then
    IFS=$'\t' read -r s0 v0 t0 w0 <"$STATE_DIR/settled" || true
  fi
  if [ "$s0" = "$skey" ] && [ "$v0" = owed ]; then
    verdict "$miss" "$(miss_body "$w0") (read at $t0; the record is what that reading settled)"
    return 0
  fi
  if [ "$s0" = "$skey" ] && [ "$v0" = quiet ]; then
    verdict ok "A quiet week: nothing a lane takes was pending and no reboot was due, read at $t0."
    return 0
  fi
  # The stamp from before the reading starts, as the report takes it (#749).
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  bash "$_libdir/probe.sh" "${pargs[@]}" --refresh-into "$tmp/apt" --no-language \
    --report-facts "$tmp/facts" >/dev/null 2>"$tmp/full.err" || frc=$?
  if [ "$frc" -ne 0 ]; then
    verdict unreadable "A window closed with no run on record since $LAST, and the reading that says whether anything was owed failed: probe.sh exited $frc: $(first_err "$tmp/full.err"). The next hour reads again."
    return 0
  fi
  rp_read_facts "$tmp/facts"
  if [ "$RP_FACTS_OK" -ne 1 ]; then
    verdict unreadable "A window closed with no run on record since $LAST, and the reading that says whether anything was owed didn't finish. The next hour reads again."
    return 0
  fi
  rp_fact q quiet_reading
  rp_fact unread quiet_reading_unread
  rp_fact why quiet_reading_why
  stamp_iso iso "$stamp"
  if [ "$q" = 1 ]; then
    # rp_quiet_marker says a failure and returns 0, and without the marker
    # the probe and the report still read the window missed: the record is
    # written only over a marker that holds this stamp (CR 4218).
    m=""
    if [ "$print" -ne 1 ]; then
      rp_quiet_marker "$root" "$stamp"
      if [ -r "$root$RP_QUIET_MARKER" ]; then m=$(head -n 1 -- "$root$RP_QUIET_MARKER" 2>/dev/null) || m=""; fi
    fi
    if [ "$print" -eq 1 ] || [ "$m" = "$stamp" ]; then
      [ "$print" -eq 1 ] || write_settled "$skey"$'\t'quiet$'\t'"$iso"$'\t'
      LAST=$iso
      verdict ok "A quiet week: nothing a lane takes was pending and no reboot was due, read at $iso; the quiet reading dates it (report.md, A quiet week)."
    else
      verdict ok "A quiet week: nothing a lane takes was pending and no reboot was due, read at $iso, but the quiet marker $RP_QUIET_MARKER couldn't be written (the journal says why), so the probe and the report still read the window missed, and the next hour reads again. Re-install the units (install-due.sh), whose StateDirectory= makes its directory."
    fi
  elif [ "$unread" = 1 ]; then
    verdict unreadable "A window closed with no run on record since $LAST, and whether anything was owed couldn't be read: $why. The next hour reads again."
  else
    [ "$print" -eq 1 ] || write_settled "$skey"$'\t'owed$'\t'"$iso"$'\t'"$why"
    verdict "$miss" "$(miss_body "$why")"
  fi
}

miss_body() {  # <why something is owed>
  local s=s
  if [ "$C_NO_RUN" = 1 ]; then
    printf 'No run is on record on %s, no run directory and no marker, and something is owed: %s. Run it in the next window (%s), or in a dated one (knob.md).' "$host" "$1" "$WINDOW"
    return 0
  fi
  [ "$C_MISSED" != 1 ] || s=""
  if [ -n "$C_OWED" ]; then
    # #627: a standing line's defer-reboot left the reboot owed, and the
    # cadence counts from the run that deferred it, not the last one.
    printf 'A reboot a standing line deferred has been owed since %s, and the host has not booted since: %s window%s closed since, the first opening %s, though the last run was %s, and something is owed: %s. Take the reboot in a plan or the owner'"'"'s session (reboot-chain.sh without --standing) in the next window (%s) (knob.md, standing).' \
      "$C_OWED" "$C_MISSED" "$s" "$C_FIRST" "$LAST" "$1" "$WINDOW"
    return 0
  fi
  printf '%s window%s closed with no run since %s, the first opening %s, and something is owed: %s. Run it in the next window (%s), or in a dated one; a freeze the owner chose is exception cadence:overdue <review-by> <reason> (knob.md).' \
    "$C_MISSED" "$s" "$LAST" "$C_FIRST" "$1" "$WINDOW"
}

if [ "$test_alert" -eq 1 ]; then
  verdict test "A test alert, sent by hand with --test-alert: nothing was read. The next hourly check clears it."
else
  crc=0
  bash "$_libdir/probe.sh" "${pargs[@]}" --cadence-only --cadence-facts "$tmp/cadence" \
    >/dev/null 2>"$tmp/cadence.err" || crc=$?
  RP_FACTS_OK=0
  [ "$crc" -ne 0 ] || rp_read_facts "$tmp/cadence"
  if [ "$crc" -ne 0 ]; then
    verdict unreadable "The cadence reading failed: probe.sh --cadence-only exited $crc: $(first_err "$tmp/cadence.err"). The next hour reads again."
  elif [ "$RP_FACTS_OK" -ne 1 ]; then
    verdict unreadable "The cadence reading didn't finish: its facts have no end=1. The next hour reads again."
  else
    rp_fact C_POSTURE posture
    rp_fact C_CADENCE cadence
    rp_fact C_LAST last_run
    rp_fact C_FROM last_run_from
    rp_fact C_OWED reboot_owed_since
    rp_fact C_MISSED windows_missed
    rp_fact C_FIRST first_missed
    rp_fact C_OPENED window_opened
    rp_fact C_CLOSES window_closes
    rp_fact C_WINDOWS windows
    rp_fact C_CLOSED last_closed
    rp_fact C_DUE due
    rp_fact C_OVERDUE overdue
    rp_fact C_EXCEPTED excepted
    rp_fact C_REVIEW review_by
    rp_fact C_REASON reason
    rp_fact C_NO_RUN no_run
    rp_fact C_OFF off_window
    rp_fact C_WHY unchecked_why
    rp_fact C_NOT_READ not_read
    rp_fact C_NEWER newer_upgrades
    LAST=${C_LAST:-none} WINDOW=${C_WINDOWS:-none}
    if [ "$C_POSTURE" != scheduled ]; then
      verdict knob "$host's posture is $C_POSTURE: no window to miss, and this check is for a scheduled host. Put the posture back, or remove the patch-due line and turn the timer off (due.md)."
    elif [ "$C_OVERDUE" = 1 ] && [ "$C_EXCEPTED" = 1 ]; then
      verdict ok "Excepted until $C_REVIEW: $C_REASON. ${C_MISSED:-0} window(s) closed with no run since $LAST (exception cadence:overdue, knob.md)."
    elif [ "$C_OVERDUE" = 1 ] || [ "$C_NO_RUN" = 1 ]; then
      settle
    elif [ -n "$C_WHY" ]; then
      verdict knob "The knob doesn't say when a run is due: $C_WHY. Add a weekday or #N window line (knob.md), or remove the patch-due line."
    elif [ "$C_DUE" = 1 ]; then
      verdict due "The window that opened $C_OPENED is open until $C_CLOSES, and a run is due in it: the last, $LAST, is more than a $C_CADENCE period before it."
    else
      verdict ok "Within its $C_CADENCE cadence: the last run $LAST ($C_FROM)."
    fi
    if [ "$C_OFF" = 1 ]; then BODY="$BODY The newest two runs started outside every weekday and #N window (cadence:off-window, knob.md)."; fi
    # Upgrades after the last run on record (#829): a run whose directory was
    # deleted whole reads as none, so a miss says the count may be too long.
    case $KIND:$C_NEWER in
      missed:?* | unreadable:?*)
        read -r _on _n _log <<<"$C_NEWER"
        BODY="$BODY $_log holds upgrades on $_on ($_n), after that run: a run since may have had its directory deleted, or they were by hand, so the count may be too long (due.md)." ;;
    esac
    # A run record the probe couldn't count (CR 4219): dated past its clock,
    # or a marker whose first line isn't a stamp. It may be the run that
    # would clear a miss, so a miss is unreadable, and any other body names it.
    case $C_NOT_READ in
      "" | 0 | *[!0-9]*) ;;
      *)
        nr="$C_NOT_READ run records couldn't be counted"
        [ "$C_NOT_READ" != 1 ] || nr="1 run record couldn't be counted"
        nr="$nr: a run directory or marker dated past the clock, or a marker whose first line isn't a UTC stamp (probe.sh --cadence-only names each under not_read)."
        case $KIND in
          missed | no-run) KIND=unreadable BODY="Whether a window was missed can't be read: $nr Without it, this reads: $BODY" ;;
          *) BODY="$BODY $nr" ;;
        esac
        ;;
    esac
  fi
fi

# --- the check-in -------------------------------------------------------------
js() {  # a JSON string, every character outside printable ASCII as '?'
  local s=$1
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//[![:print:]]/?}
  printf '"%s"' "$s"
}
status=alert
case $KIND in ok | due) status=ok ;; esac
BODY=${BODY:0:2000}
payload="{\"status\": \"$status\", \"variables\": {\"kind\": $(js "$KIND"), \"host\": $(js "$host"), \"last_run\": $(js "$LAST"), \"window\": $(js "$WINDOW"), \"body\": $(js "$BODY")}"
if [ "$status" = alert ]; then payload="$payload, \"metadata\": {\"fault\": $(js "$KIND")}"; fi
payload="$payload}"

if [ "$print" -eq 1 ]; then
  printf '%s\n' "$payload"
  echo "patch-due: $KIND ($status): $BODY: not sent (--print)" >&2
  exit 0
fi

echo "patch-due: $KIND ($status): $BODY"
printf '%s' "$payload" >"$tmp/body"
CURL_RC=0
# -q first: root's ~/.curlrc never applies, whose -v would write the key's
# header to curl.err, and whose -L or proxy would send it elsewhere, as the
# report's send does (CR 3319). No -L: a redirect is refused, never followed.
CODE=$(printf 'X-API-Key: %s\n' "$key" |
  curl -q -sS -o "$tmp/resp" -w '%{http_code}' --max-time 30 \
    -H @- -H 'Content-Type: application/json' \
    --data-binary @"$tmp/body" "$url/$KNOB_DUE_MONITOR/checkin" 2>"$tmp/curl.err") || CURL_RC=$?
[ -n "$CODE" ] || CODE=000
if [ "$CODE" = 202 ]; then
  echo "checked in $status ($KIND): HTTP 202"
  exit 0
fi
said=""
if [ -s "$tmp/resp" ]; then said=$(head -c 512 "$tmp/resp" | tr -c '[:print:]' ' '); fi
case $CODE in
  000) echo "ERROR check-in $status ($KIND) not taken: curl exited $CURL_RC ($(first_err "$tmp/curl.err"))" >&2 ;;
  3[0-9][0-9]) echo "ERROR check-in $status ($KIND) not taken: HTTP $CODE, a redirect: the knob's patch-due URL isn't co-status's own${said:+: $said}" >&2 ;;
  *) echo "ERROR check-in $status ($KIND) not taken: HTTP $CODE${said:+: $said}" >&2 ;;
esac
exit 1
