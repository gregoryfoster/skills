#!/usr/bin/env bash
# install-due.sh — install the patch-due check's units, with the timer left as it is.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: sudo bash install-due.sh [--host NAME] [--config FILE]
                                [--scripts-dir DIR] [--check] [--root DIR]

Installs patching-hosts-due.service and patching-hosts-due.timer into
/etc/systemd/system, rendered from assets/due/ with the patch-due.sh beside
this script, the knob, the host and the knob's key file (references/due.md,
#625). Run it as root from the repo's checkout, or, on a host whose units
run a release, through its live link with --scripts-dir. It's
non-interactive and idempotent: a unit whose bytes already match isn't
written, and systemd is reloaded only when one was. It never enables,
disables, starts or stops anything: a first install leaves the timer off,
and a re-install leaves it as it was. Turning it on is a separate step,
once the monitor has taken a first check-in (references/due.md):

  systemctl enable --now patching-hosts-due.timer

It needs the knob's patch-due line for the host, a host whose posture is
scheduled, and not the key file: the service fails until the file is
there, root's, mode 0600.

Options:
  --host NAME    whose knob sections apply, pinned into the service
                 (default: `hostname`)
  --config FILE  the knob (default: .skills/patching-hosts at the root of the
                 repo around the current directory), pinned into the service
  --scripts-dir DIR
                 the directory the service runs patch-due.sh from, kept as given
                 (default: this script's own, its links resolved). For a host
                 whose units run a release (#882): DIR goes through the live
                 link, and so does this run. It must be absolute, lead to
                 the directory this script runs from, and be root's alone
                 all the way there
  --check        write nothing: exit 0 when the installed units match, 1
                 when they'd change, in a comment alone too: directives says
  --root DIR     install under DIR, reloading nothing: for fixtures
  -h, --help     show this help

Prints one JSON object: service, timer, host, monitor, url, changed (the
units written, or with --check, those that differ), directives (for each of
those, the names that differ, as Timer.OnCalendar, or ? for one this script
doesn't render; [] when only comments or blank lines do, null when it wasn't
installed), timer_enabled (systemctl is-enabled's word, or null), key_file,
and key_file_ok (there, a regular file, root's, mode 0600).

Exit codes:
  0  installed, or with --check, up to date
  1  --check: a unit differs; or a write failed
  2  usage error, not root, no patch-due line for the host, a posture other
     than scheduled, a path a unit file can't hold as written, a --scripts-dir
     that isn't as above, or this script or the knob in a linked worktree,
     whose removal would break the units
USAGE
}

host="" config="" check=0 root="" scripts="" scripts_set=0
while [ "$#" -gt 0 ]; do
  case $1 in
    --host | --config | --root | --scripts-dir)
      [ "$#" -ge 2 ] || { echo "ERROR $1 needs a value" >&2; exit 2; }
      case $1 in
        --host) host=$2 ;;
        --config) config=$2 ;;
        --root) root=$2 ;;
        --scripts-dir) scripts=$2 scripts_set=1 ;;
      esac
      shift 2 ;;
    --check) check=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done
case $root in "" | /*) ;; *) echo "ERROR --root takes an absolute path" >&2; exit 2 ;; esac
root=${root%/}
if [ -z "$root" ] && [ "$(id -u)" -ne 0 ]; then
  echo "ERROR run as root: it writes /etc/systemd/system" >&2
  exit 2
fi

# --- shared libraries ---------------------------------------------------------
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
_assets="$(cd "$_libdir/../assets/due" 2>/dev/null && pwd -P)" || _assets=""
for _f in "$_libdir/_knob-lib.sh" "$_libdir/_unit-lib.sh" "$_libdir/patch-due.sh" \
  "$_assets/patching-hosts-due.service.tmpl" "$_assets/patching-hosts-due.timer.tmpl"; do
  if [ -z "$_libdir" ] || [ -z "$_assets" ] || [ ! -f "$_f" ]; then
    echo "ERROR ${_f##*/} not found beside $_self" >&2
    exit 2
  fi
done
# shellcheck source=_knob-lib.sh
. "$_libdir/_knob-lib.sh"
# shellcheck source=_unit-lib.sh
. "$_libdir/_unit-lib.sh"
export LC_ALL=C

# --- what the units name ------------------------------------------------------
if [ "$scripts_set" -eq 1 ]; then
  while [ "$scripts" != "${scripts%/}" ]; do scripts=${scripts%/}; done
else
  scripts=$_libdir
fi
if [ -z "$config" ]; then
  config="$(git rev-parse --show-toplevel 2>/dev/null || pwd)/.skills/patching-hosts"
fi
case $config in /*) ;; *) config="$(pwd -P)/$config" ;; esac
[ -n "$host" ] || host=$(hostname)
knob_load "$config" "$host" "$(date -u +%Y-%m-%d)"
if [ -z "$KNOB_DUE_LINE" ]; then
  echo "ERROR the knob ($config) has no patch-due line for $host, or only one in a glob section: add patch-due <monitor-id> to its [host $host] section (references/knob.md)" >&2
  exit 2
fi
# A window can be missed only under scheduled: automatic has none, and the
# check would alert knob every hour.
if [ "$KNOB_POSTURE" != scheduled ]; then
  echo "ERROR $host's posture is $KNOB_POSTURE: the patch-due check is for a scheduled host, whose run someone starts" >&2
  exit 2
fi
# A dated window is a one-off, so a host with only those has no window to
# miss, and the check would alert knob every hour from the first (CR 4221).
_recurring=0
for _r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
  IFS=$KNOB_US read -r -a _f <<<"$_r"
  [ -n "${_f[6]}" ] || _recurring=1
done
if [ "$_recurring" -ne 1 ]; then
  echo "ERROR $host's knob has no weekday or #N window line, so no window says when a run is due, and a dated one is a one-off: add one (references/knob.md) before installing the check" >&2
  exit 2
fi
for _v in "$scripts/patch-due.sh" "$config" "$host" "$KNOB_DUE_KEY"; do
  if ! unit_value_ok "$_v"; then
    echo "ERROR a unit file can't hold this path or name as written (whitespace, a quote, a backslash, % or \$): ${_v//[![:print:]]/?}" >&2
    exit 2
  fi
done

if [ "$scripts_set" -eq 1 ]; then
  unit_scripts_why _w "$scripts" "$_libdir" patch-due.sh
  if [ -n "$_w" ]; then
    echo "ERROR $_w" >&2
    exit 2
  fi
fi
for _v in "$scripts/patch-due.sh" "$config"; do
  unit_worktree_why _w "$_v"
  if [ -n "$_w" ]; then
    echo "ERROR $_w" >&2
    exit 2
  fi
done

svc="" tmr=""
unit_render svc "$_assets/patching-hosts-due.service.tmpl" \
  "DUE=$scripts/patch-due.sh" "CONFIG=$config" "HOST=$host" "KEY=$KNOB_DUE_KEY" || {
  echo "ERROR the service's template left a placeholder unreplaced" >&2
  exit 2
}
unit_render tmr "$_assets/patching-hosts-due.timer.tmpl" || {
  echo "ERROR the timer's template left a placeholder unreplaced" >&2
  exit 2
}

dir="$root/etc/systemd/system"
mode=""
[ "$check" -eq 0 ] || mode=check
unit_install "$dir" patching-hosts-due.service "$svc" ${mode:+"$mode"} || {
  echo "ERROR couldn't write $dir/patching-hosts-due.service" >&2
  exit 1
}
unit_install "$dir" patching-hosts-due.timer "$tmr" ${mode:+"$mode"} || {
  echo "ERROR couldn't write $dir/patching-hosts-due.timer" >&2
  exit 1
}
[ -n "$root" ] || unit_reload

# --- what it says -------------------------------------------------------------
js() {  # a JSON string
  local s=$1
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//[![:print:]]/?}
  printf '"%s"' "$s"
}
changed=""
if [ "$check" -eq 1 ]; then
  for _u in ${UNIT_DIFFERS[@]+"${UNIT_DIFFERS[@]}"}; do changed="$changed${changed:+, }$(js "$_u")"; done
else
  for _u in ${UNIT_CHANGED[@]+"${UNIT_CHANGED[@]}"}; do changed="$changed${changed:+, }$(js "$_u")"; done
fi
directives=""
unit_directives_json directives
enabled=null
if [ -z "$root" ]; then
  _e=$(systemctl is-enabled patching-hosts-due.timer 2>/dev/null) || true
  _e=${_e%%$'\n'*}
  [ -z "$_e" ] || enabled=$(js "$_e")
fi
# The key file as the service will read it: root's own, 0600. Never read.
key_ok=false
_k=$root$KNOB_DUE_KEY
if [ -f "$_k" ] && [ ! -L "$_k" ] && [ -n "$(find "$_k" -maxdepth 0 -perm 0600 -user 0 2>/dev/null)" ]; then
  key_ok=true
fi
printf '{"service": "patching-hosts-due.service", "timer": "patching-hosts-due.timer", "host": %s, "monitor": %s, "url": %s, "changed": [%s], "directives": %s, "timer_enabled": %s, "key_file": %s, "key_file_ok": %s}\n' \
  "$(js "$host")" "$(js "$KNOB_DUE_MONITOR")" "$(js "$KNOB_DUE_URL")" "$changed" "$directives" "$enabled" "$(js "$KNOB_DUE_KEY")" "$key_ok"
if [ "$key_ok" = false ]; then
  echo "NOTE the key file isn't there yet as root's, mode 0600: the service fails until it is" >&2
fi
if [ "$check" -eq 1 ] && unit_only_comments; then
  echo "NOTE only comments or blank lines differ: the installed units do the same, so the install can wait" >&2
fi
if [ "$check" -eq 1 ] && [ "${#UNIT_DIFFERS[@]}" -gt 0 ]; then exit 1; fi
exit 0
