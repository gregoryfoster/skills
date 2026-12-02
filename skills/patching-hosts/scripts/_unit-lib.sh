#!/usr/bin/env bash
# _unit-lib.sh — install a scheduled job's fixed systemd units, idempotently.
# Sourced, not run.
#
# The pattern the daily report's install uses (#486), for any patching-hosts
# job on a host's clock (#625, #627 may reuse it): render a template from
# assets/, compare the bytes with what's installed, write only on a
# difference, reload only then, and never change whether a timer is
# enabled: turning one on is the owner's separate step.

# The UNIT_* variables are this library's output; its callers read them.
# shellcheck disable=SC2034
set -euo pipefail

unit_lib_usage() {
  cat <<'USAGE'
_unit-lib.sh: install a scheduled job's fixed systemd units, idempotently

This file is a library. Source it; do not run it:

  . "<dir>/_unit-lib.sh"
  unit_value_ok <value>
      0 when VALUE can stand in a unit file as written: an absolute path or
      a name with no whitespace, quote, backslash, %, $ or control character
      (systemd expands % and $ in ExecStart=)
  unit_render <var> <template> <KEY=VALUE>...
      VAR := the template, each @KEY@ replaced by its VALUE; returns 1 when
      an @...@ is left unreplaced
  unit_install <dir> <name> <content> [check]
      writes DIR/NAME through a temp file only when its bytes differ, and
      appends NAME to UNIT_CHANGED; with check, writes nothing and appends
      NAME to UNIT_DIFFERS. Returns 1 when the write fails
  unit_reload
      systemctl daemon-reload, when UNIT_CHANGED names any unit

It never enables, disables, starts or stops a unit.
USAGE
}

case "${0##*/}" in
  _unit-lib.sh)
    case "${1-}" in
      -h | --help) unit_lib_usage; exit 0 ;;
    esac
    ;;
esac

UNIT_CHANGED=() UNIT_DIFFERS=()

unit_value_ok() {  # <value>
  case $1 in
    "" | *[[:space:]]* | *[[:cntrl:]]* | *\"* | *\'* | *\\* | *%* | *\$*) return 1 ;;
  esac
  return 0
}

unit_render() {  # <var> <template file> <KEY=VALUE>...
  local _ur_var=$1 _ur_t _ur_kv _ur_k _ur_v
  _ur_t=$(cat "$2") || return 1
  shift 2
  for _ur_kv in "$@"; do
    _ur_k=${_ur_kv%%=*} _ur_v=${_ur_kv#*=}
    # Quoted: under bash 5.2's patsub_replacement an unquoted & is the match
    # (CR 3317).
    _ur_t=${_ur_t//@$_ur_k@/"$_ur_v"}
  done
  printf -v "$_ur_var" '%s\n' "$_ur_t"
  case $_ur_t in *@[A-Z_]*@*) return 1 ;; esac
  return 0
}

# Every path is absolute, so no option can be mistaken for one: BSD chmod
# takes no --.
unit_install() {  # <dir> <name> <content> [check]
  local _ui_p="$1/$2" _ui_cur="" _ui_tmp
  if [ -f "$_ui_p" ]; then _ui_cur=$(cat "$_ui_p"; printf x) || return 1; _ui_cur=${_ui_cur%x}; fi
  [ "$_ui_cur" != "$3" ] || return 0
  if [ "${4-}" = check ]; then
    UNIT_DIFFERS+=("$2")
    return 0
  fi
  mkdir -p "$1" || return 1
  _ui_tmp=$(mktemp "$1/.$2.XXXXXX") || return 1
  if ! printf '%s' "$3" >"$_ui_tmp"; then
    rm -f "$_ui_tmp"
    return 1
  fi
  if ! chmod 0644 "$_ui_tmp" || ! mv -f "$_ui_tmp" "$_ui_p"; then
    rm -f "$_ui_tmp"
    return 1
  fi
  UNIT_CHANGED+=("$2")
}

unit_reload() {
  [ "${#UNIT_CHANGED[@]}" -gt 0 ] || return 0
  systemctl daemon-reload
}
