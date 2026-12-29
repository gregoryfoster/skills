#!/usr/bin/env bash
# read-knob.sh — resolve .skills/patching-hosts for one host and print it as JSON.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: bash read-knob.sh [--config FILE] [--host NAME] [--today YYYY-MM-DD]

Reads the patching-hosts knob, applies the global lines and the [host <glob>]
sections that match this host, and prints what results as one JSON object on
stdout. Read-only: it runs no command the knob names.

Options:
  --config FILE   the knob (default: .skills/patching-hosts at the root of the
                  repo around the current directory, or in the current
                  directory outside a repo). A knob that doesn't exist isn't
                  an error: knob.present is false, and the host report-only
  --host NAME     the host whose sections apply (default: `hostname`)
  --today YYYY-MM-DD  the date exceptions are checked against (default:
                  today, UTC)
  -h, --help      show this help

Output keys: knob, host, sections, class, posture, cadence, bulk_factor,
phasing, report_only, report_only_reasons, window, quiet, inflight, health,
recovery, restarter, service, backup, caller, depends, datastore, hold,
owner, image_owner, origin, exception, standing, records, rebuild, report,
patch_due, findings.
A window carries weekday, week (of the month, or null), date (a dated
line's, or null), start, end, wraps, reason, expired and line. rebuild is
null where no rebuild-* line applies to the host, or image, install and
restore (each a value and its line), check, secret (paths: the reader never
opens one), sync (a value and its line, none as given: #716), unit (each unit
a move stops that has no other place in its order), gate (close and open,
each a value and its line: #935), leaves (what the last backup leaves out,
a value and its line, none as given: #935) and step (host, name, run, line,
undo, undo_line). A standing approval carries lane,
no_reboot, no_datastore, no_held, defer_reboot, offnode_log, review_by,
reason, expired and line.
report is null where no report line applies to the host, or one in a glob
section does (report-glob), else vm, url, key_file (a path: the reader never
opens it), at (the timer's UTC HH:MM, or null: daily, #753) and line (#486).
patch_due is null where no patch-due line applies, or one in a glob section
does (patch-due-glob), else monitor, key_file and url, the line's or the
defaults, and line (#625).
Every
value from the knob carries its line number, but a datastore's databases,
merged per unit, carry the line that first names the unit; sections are the
matching headers' globs, with no line. A default carries line null. The
grammar: references/knob.md.

A malformed line, an expired exception, an ambiguous section, a section
repeated or a value set twice at the same precedence is a finding in the
output, not an error. The host is report-only, each reason under
report_only_reasons, with no knob, no posture line, class ephemeral, a
malformed line or an ambiguous section.

Exit codes:
  0  resolved; read findings and report_only
  2  usage error, a knob that exists but can't be read, or the library
     missing: nothing on stdout
  *  any other code: the reader failed; don't trust stdout
USAGE
}

config="" host="" today=""
while [ "$#" -gt 0 ]; do
  case $1 in
    --config) [ "$#" -ge 2 ] || { echo "ERROR --config needs a file" >&2; exit 2; }; config=$2; shift 2 ;;
    --host) [ "$#" -ge 2 ] || { echo "ERROR --host needs a name" >&2; exit 2; }; host=$2; shift 2 ;;
    --today) [ "$#" -ge 2 ] || { echo "ERROR --today needs a date" >&2; exit 2; }; today=$2; shift 2 ;;
    -h | --help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done

# --- shared library -------------------------------------------------------
# Resolved through a symlink chain first: the skill is usually reached through
# a symlinked vendor tree, where ${BASH_SOURCE[0]}'s dirname holds no library.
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
if [ -z "$_libdir" ] || [ ! -f "$_libdir/_knob-lib.sh" ]; then
  echo "ERROR _knob-lib.sh not found next to $_self" >&2
  exit 2
fi
# shellcheck source=_knob-lib.sh
. "$_libdir/_knob-lib.sh"

if [ -z "$config" ]; then
  config="$(git rev-parse --show-toplevel 2>/dev/null || pwd)/.skills/patching-hosts"
fi
case $config in *[[:cntrl:]]*)
  echo "ERROR the config path holds a control character" >&2
  exit 2 ;;
esac
[ -n "$host" ] || host=$(hostname)
[ -n "$today" ] || today=$(date -u +%Y-%m-%d)

# Called plainly, never in a condition: bash turns errexit off for everything a
# condition runs, so a failure inside the library would go unseen. Its return
# of 2 still exits 2 here.
knob_load "$config" "$host" "$today"

# --- JSON -------------------------------------------------------------------
# Every string printed is knob text (no control character but a tab: the parser
# rejects the rest), a host name (knob_load checks it) or the config path
# (checked above). So escaping the backslash, the quote and the tab covers
# them; a newline and a carriage return are escaped too, in case one ever
# gets past those checks.
js() {
  local s=$1
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//$'\t'/\\t}
  s=${s//$'\n'/\\n}
  s=${s//$'\r'/\\r}
  printf '"%s"' "$s"
}
js_or_null() { if [ -n "$1" ]; then js "$1"; else printf null; fi; }
num_or_null() { if [ -n "$1" ]; then printf '%s' "$1"; else printf null; fi; }
js_words() {  # space-separated words -> JSON array
  local w first=1
  local -a words=()
  [ -z "$1" ] || read -r -a words <<<"$1"
  printf '['
  for w in ${words[@]+"${words[@]}"}; do
    [ "$first" -eq 1 ] || printf ', '
    first=0
    js "$w"
  done
  printf ']'
}
js_bool() { if [ "$1" -eq 1 ]; then printf true; else printf false; fi; }

# Prints one key holding an array of objects, one record each, built by <fn>.
# A record's empty fields survive the split (US isn't whitespace), except a
# trailing one, which each builder defaults.
emit_records() {  # <key> <fn> <trailer> <records>...
  local key=$1 fn=$2 trailer=$3 rec first=1
  local -a f=()
  shift 3
  printf '  "%s": [' "$key"
  for rec in "$@"; do
    if [ "$first" -eq 1 ]; then printf '\n'; else printf ',\n'; fi
    first=0
    IFS=$KNOB_US read -r -a f <<<"$rec"
    printf '    '
    "$fn" ${f[@]+"${f[@]}"}
  done
  if [ "$first" -eq 1 ]; then printf ']%s\n' "$trailer"; else printf '\n  ]%s\n' "$trailer"; fi
}

js_list() {  # <strings>... -> JSON array
  local s first=1
  printf '['
  for s in "$@"; do
    [ "$first" -eq 1 ] || printf ', '
    first=0
    js "$s"
  done
  printf ']'
}

# #421: week is a week of the month, 1 to 5; date, a dated line's, whose
# weekday is the one it falls on; expired, a dated line whose close has passed.
o_window() {
  printf '{"weekday": %s, "week": %s, "date": %s, "start": %s, "end": %s, "wraps": %s, "reason": %s, "expired": %s, "line": %s}' \
    "$(js "$1")" "$(num_or_null "$6")" "$(js_or_null "$7")" "$(js "$2")" "$(js "$3")" "$(js_bool "$4")" "$(js_or_null "$8")" "$(js_bool "$9")" "$5"
}
o_quiet() { printf '{"weekday": %s, "start": %s, "end": %s, "wraps": %s, "line": %s}' "$(js_or_null "$1")" "$(js "$2")" "$(js "$3")" "$(js_bool "$4")" "$5"; }
o_command() { printf '{"command": %s, "line": %s}' "$(js "$1")" "$2"; }
o_unit() { printf '{"unit": %s, "line": %s}' "$(js "$1")" "$2"; }
o_caller() { printf '{"repo": %s, "line": %s}' "$(js "$1")" "$2"; }
o_depends() { printf '{"datastore": %s, "unit": %s, "line": %s}' "$(js "$1")" "$(js "$2")" "$3"; }
o_datastore() {
  local key
  local -a q=()
  if [ "$1" = qdrant ]; then
    read -r -a q <<<"$3"
    key=${q[2]}
    if [ "$key" = - ]; then key=""; fi
    printf '{"engine": %s, "unit": %s, "databases": [], "container": %s, "url": %s, "key_file": %s, "line": %s}' \
      "$(js "$1")" "$(js "$2")" "$(js "${q[0]}")" "$(js "${q[1]}")" "$(js_or_null "$key")" "$4"
    return 0
  fi
  if [ "$1" = redis ]; then
    # #379: the ACL user and its key file, or none.
    read -r -a q <<<"$3" || true
    printf '{"engine": %s, "unit": %s, "databases": [], "user": %s, "key_file": %s, "line": %s}' \
      "$(js "$1")" "$(js "$2")" "$(js_or_null "${q[0]:-}")" "$(js_or_null "${q[1]:-}")" "$4"
    return 0
  fi
  printf '{"engine": %s, "unit": %s, "databases": %s, "line": %s}' "$(js "$1")" "$(js "$2")" "$(js_words "$3")" "$4"
}
o_hold() { printf '{"step": %s, "globs": %s, "line": %s}' "$(js "$1")" "$(js_words "$2")" "$(num_or_null "${3:-}")"; }
o_owner() { printf '{"component": %s, "repo": %s, "line": %s}' "$(js "$1")" "$(js "$2")" "$3"; }
o_backup() {
  local -a d=()
  read -r -a d <<<"$2"
  printf '{"unit": %s, "datastores": %s, "object": %s, "line": %s}' "$(js "$1")" "$(js_list ${d[@]+"${d[@]}"})" "$(js_or_null "${4:-}")" "$3"
}
o_origin() { printf '{"origin": %s, "policy": %s, "value": %s, "line": %s}' "$(js "$1")" "$(js "$2")" "$(js_or_null "$3")" "$4"; }
o_exception() { printf '{"what": %s, "review_by": %s, "reason": %s, "expired": %s, "line": %s}' "$(js "$1")" "$(js "$2")" "$(js "$3")" "$(js_bool "$4")" "$5"; }
o_standing() {
  printf '{"lane": %s, "no_reboot": %s, "no_datastore": %s, "no_held": %s, "defer_reboot": %s, "offnode_log": %s, "review_by": %s, "reason": %s, "expired": %s, "line": %s}' \
    "$(js "$1")" "$(js_bool "$2")" "$(js_bool "$3")" "$(js_bool "$4")" "$(js_bool "$5")" "$(js_bool "$6")" "$(js "$7")" "$(js "$8")" "$(js_bool "$9")" "${10}"
}
o_check() { printf '{"command": %s, "line": %s}' "$(js "$1")" "$2"; }
o_secret() { printf '{"path": %s, "line": %s}' "$(js "$1")" "$2"; }
o_step() {
  printf '{"host": %s, "name": %s, "run": %s, "line": %s, "undo": %s, "undo_line": %s}' \
    "$(js "$1")" "$(js "$2")" "$(js "$3")" "$4" "$(js_or_null "${5:-}")" "$(num_or_null "${6:-}")"
}
# One key holding an inline array of objects, one record each, built by <fn>.
js_records() {  # <fn> <records>...
  local fn=$1 rec first=1
  local -a f=()
  shift
  printf '['
  for rec in "$@"; do
    [ "$first" -eq 1 ] || printf ', '
    first=0
    IFS=$KNOB_US read -r -a f <<<"$rec"
    "$fn" ${f[@]+"${f[@]}"}
  done
  printf ']'
}
o_finding() { printf '{"line": %s, "kind": %s, "message": %s}' "$(num_or_null "$1")" "$(js "$2")" "$(js "$3")"; }

printf '{\n'
printf '  "knob": {"path": %s, "present": %s},\n' "$(js "$KNOB_PATH")" "$(js_bool "$KNOB_PRESENT")"
printf '  "host": %s,\n' "$(js "$KNOB_HOST")"
printf '  "sections": %s,\n' "$(js_list ${KNOB_SECTIONS[@]+"${KNOB_SECTIONS[@]}"})"
printf '  "class": {"value": %s, "line": %s},\n' "$(js "$KNOB_CLASS")" "$(num_or_null "$KNOB_CLASS_LINE")"
printf '  "posture": {"value": %s, "line": %s},\n' "$(js "$KNOB_POSTURE")" "$(num_or_null "$KNOB_POSTURE_LINE")"
printf '  "cadence": {"value": %s, "line": %s},\n' "$(js "$KNOB_CADENCE")" "$(num_or_null "$KNOB_CADENCE_LINE")"
# A number: the library takes nothing else (#556).
printf '  "bulk_factor": {"value": %s, "line": %s},\n' "$KNOB_BULK_FACTOR" "$(num_or_null "$KNOB_BULK_FACTOR_LINE")"
printf '  "phasing": {"value": %s, "line": %s},\n' "$(js "$KNOB_PHASING")" "$(num_or_null "$KNOB_PHASING_LINE")"
printf '  "report_only": %s,\n' "$(js_bool "$KNOB_REPORT_ONLY")"
printf '  "report_only_reasons": %s,\n' "$(js_list ${KNOB_REPORT_ONLY_WHY[@]+"${KNOB_REPORT_ONLY_WHY[@]}"})"
emit_records window o_window , ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}
emit_records quiet o_quiet , ${KNOB_QUIET[@]+"${KNOB_QUIET[@]}"}
emit_records inflight o_command , ${KNOB_INFLIGHT[@]+"${KNOB_INFLIGHT[@]}"}
emit_records health o_command , ${KNOB_HEALTH[@]+"${KNOB_HEALTH[@]}"}
emit_records recovery o_command , ${KNOB_RECOVERY[@]+"${KNOB_RECOVERY[@]}"}
emit_records restarter o_unit , ${KNOB_RESTARTER[@]+"${KNOB_RESTARTER[@]}"}
emit_records service o_unit , ${KNOB_SERVICE[@]+"${KNOB_SERVICE[@]}"}
emit_records backup o_backup , ${KNOB_BACKUP[@]+"${KNOB_BACKUP[@]}"}
emit_records caller o_caller , ${KNOB_CALLER[@]+"${KNOB_CALLER[@]}"}
emit_records depends o_depends , ${KNOB_DEPENDS[@]+"${KNOB_DEPENDS[@]}"}
emit_records datastore o_datastore , ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}
emit_records hold o_hold , ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}
emit_records owner o_owner , ${KNOB_OWNER[@]+"${KNOB_OWNER[@]}"}
printf '  "image_owner": {"value": %s, "line": %s},\n' "$(js_or_null "$KNOB_IMAGE_OWNER")" "$(num_or_null "$KNOB_IMAGE_OWNER_LINE")"
emit_records origin o_origin , ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}
emit_records exception o_exception , ${KNOB_EXCEPTION[@]+"${KNOB_EXCEPTION[@]}"}
emit_records standing o_standing , ${KNOB_STANDING[@]+"${KNOB_STANDING[@]}"}
printf '  "records": {"value": %s, "line": %s},\n' "$(js_or_null "$KNOB_RECORDS")" "$(num_or_null "$KNOB_RECORDS_LINE")"
# #673: what an executor reads to rebuild the host, or null.
if [ "$KNOB_REBUILD" -eq 1 ]; then
  printf '  "rebuild": {\n'
  printf '    "image": {"value": %s, "line": %s},\n' "$(js_or_null "$KNOB_REBUILD_IMAGE")" "$(num_or_null "$KNOB_REBUILD_IMAGE_LINE")"
  printf '    "install": {"value": %s, "line": %s},\n' "$(js_or_null "$KNOB_REBUILD_INSTALL")" "$(num_or_null "$KNOB_REBUILD_INSTALL_LINE")"
  printf '    "restore": {"value": %s, "line": %s},\n' "$(js_or_null "$KNOB_REBUILD_RESTORE")" "$(num_or_null "$KNOB_REBUILD_RESTORE_LINE")"
  printf '    "check": %s,\n' "$(js_records o_check ${KNOB_REBUILD_CHECK[@]+"${KNOB_REBUILD_CHECK[@]}"})"
  printf '    "secret": %s,\n' "$(js_records o_secret ${KNOB_REBUILD_SECRET[@]+"${KNOB_REBUILD_SECRET[@]}"})"
  printf '    "sync": {"value": %s, "line": %s},\n' "$(js_or_null "$KNOB_REBUILD_SYNC")" "$(num_or_null "$KNOB_REBUILD_SYNC_LINE")"
  printf '    "unit": %s,\n' "$(js_records o_unit ${KNOB_REBUILD_UNIT[@]+"${KNOB_REBUILD_UNIT[@]}"})"
  printf '    "gate": {"close": {"value": %s, "line": %s}, "open": {"value": %s, "line": %s}},\n' \
    "$(js_or_null "$KNOB_REBUILD_GATE_CLOSE")" "$(num_or_null "$KNOB_REBUILD_GATE_CLOSE_LINE")" \
    "$(js_or_null "$KNOB_REBUILD_GATE_OPEN")" "$(num_or_null "$KNOB_REBUILD_GATE_OPEN_LINE")"
  printf '    "leaves": {"value": %s, "line": %s},\n' "$(js_or_null "$KNOB_REBUILD_LEAVES")" "$(num_or_null "$KNOB_REBUILD_LEAVES_LINE")"
  printf '    "step": %s\n' "$(js_records o_step ${KNOB_REBUILD_STEP[@]+"${KNOB_REBUILD_STEP[@]}"})"
  printf '  },\n'
else
  printf '  "rebuild": null,\n'
fi
# #486: where the daily report goes, or null. The key file's path, never the key.
if [ -n "$KNOB_REPORT_LINE" ]; then
  _at=null
  [ -z "$KNOB_REPORT_AT" ] || _at=$(js "$KNOB_REPORT_AT")
  printf '  "report": {"vm": %s, "url": %s, "key_file": %s, "at": %s, "line": %s},\n' \
    "$(js "$KNOB_REPORT_VM")" "$(js "$KNOB_REPORT_URL")" "$(js "$KNOB_REPORT_KEY")" "$_at" "$KNOB_REPORT_LINE"
else
  printf '  "report": null,\n'
fi
# #625: the patch-due check's monitor, or null. The key file's path, never the key.
if [ -n "$KNOB_DUE_LINE" ]; then
  printf '  "patch_due": {"monitor": %s, "key_file": %s, "url": %s, "line": %s},\n' \
    "$(js "$KNOB_DUE_MONITOR")" "$(js "$KNOB_DUE_KEY")" "$(js "$KNOB_DUE_URL")" "$KNOB_DUE_LINE"
else
  printf '  "patch_due": null,\n'
fi
emit_records findings o_finding "" ${KNOB_FINDING[@]+"${KNOB_FINDING[@]}"}
printf '}\n'
