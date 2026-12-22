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
  unit_worktree_why <var> <path>
      VAR := why a unit can't be left pointing at PATH, or empty: a linked
      worktree holds it, by itself or around a submodule (#829)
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

# A linked worktree is removed when its branch is done, and a unit whose
# ExecStart= names a path in it then breaks with nobody at a terminal (#829).
# Its .git is a file whose git directory holds a commondir. Every checkout
# around PATH is read, not the innermost alone: a skill vendored as a
# submodule of a linked worktree is its own checkout, whose --git-dir equals
# its --git-common-dir. Read from the files, since git refuses root a tree
# it doesn't own. A bare repo's worktrees have no main checkout to run from,
# so they pass.
unit_worktree_why() {  # <var> <absolute path>
  local _uw_d _uw_l _uw_g _uw_c
  printf -v "$1" '%s' ""
  _uw_d=$(cd "${2%/*}/" 2>/dev/null && pwd -P) || return 0
  while [ -n "$_uw_d" ]; do
    _uw_l="" _uw_c=""
    if [ -f "$_uw_d/.git" ]; then IFS= read -r _uw_l <"$_uw_d/.git" || true; fi
    _uw_g=${_uw_l#gitdir: }
    case $_uw_l in
      "gitdir: /"*) ;;
      "gitdir: "?*) _uw_g=$_uw_d/$_uw_g ;;
      *) _uw_g="" ;;
    esac
    if [ -n "$_uw_g" ] && [ -f "$_uw_g/commondir" ]; then
      IFS= read -r _uw_c <"$_uw_g/commondir" || true
      case $_uw_c in /*) ;; *) _uw_c=$_uw_g/$_uw_c ;; esac
      _uw_c=$(cd "$_uw_c" 2>/dev/null && pwd -P) || _uw_c=""
      if [ -z "$_uw_c" ] || ! grep -Eq '^[[:space:]]*bare[[:space:]]*=[[:space:]]*true' "$_uw_c/config" 2>/dev/null; then
        case $_uw_c in */.git) _uw_c=${_uw_c%/.git} ;; *) _uw_c="its main checkout" ;; esac
        printf -v "$1" '%s' "$2 is in a linked worktree, $_uw_d, and the units would break once it's removed: run this from $_uw_c"
        return 0
      fi
    fi
    _uw_d=${_uw_d%/*}
  done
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
