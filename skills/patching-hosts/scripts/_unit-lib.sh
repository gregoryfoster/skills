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
      NAME to UNIT_DIFFERS. Either way it appends to UNIT_DIRECTIVES what
      differs, for unit_directives_json. Returns 1 when the write fails
  unit_directives_json <var>
      VAR := a JSON object of each unit in UNIT_DIRECTIVES: the names of the
      directives that differ, Section.Name each, and ? for one the new unit
      doesn't have, or a line that's no directive; [] when only comments,
      blank lines or spacing do; null when it wasn't installed. Never a
      value, nor any other text a hand-edited unit holds (#849)
  unit_only_comments
      0 when some unit differs, and none in a directive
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

# UNIT_DIRECTIVES holds one entry per unit that differs: its name, a colon,
# then ! where it wasn't installed, or the names that differ, one a line.
UNIT_CHANGED=() UNIT_DIFFERS=() UNIT_DIRECTIVES=()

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

# The directives that differ between two texts of a unit, as systemd reads a
# file: comments and blank lines dropped, a trailing backslash joining the
# next line, spacing around = ignored, and a directive given twice kept in
# order. A line that's none of these is "?", so it's never taken for a
# comment. A name is printed only where the new text, the rendered template,
# has it: a wrapped base64 secret ends in = as a name does (CR 5667).
# systemd also ends a line at a CR or a NUL, so a directive after one inside a
# comment is live, and hidden here: either text holding one is "?" (CR 5666;
# unit_install reads a NUL as a CR, since bash drops it).
unit_directives() {  # <var> <installed> <new>
  local _ud
  _ud=$(printf '%s\n\001\n%s' "$2" "$3" | awk '
    function add(line,   i, name, k) {
      if (line ~ /^\[.*\]$/) {
        sec = substr(line, 2, length(line) - 2)
        if (side == 2) known[sec] = 1
        return
      }
      i = index(line, "=")
      name = i ? substr(line, 1, i - 1) : ""
      sub(/[ \t]+$/, "", name)
      if (name != "") {
        line = substr(line, i + 1)
        sub(/^[ \t]+/, "", line)
      }
      k = sec SUBSEP name
      if (!(k in at)) { order[++n] = k; at[k] = sec }
      if (side == 2) known[k] = 1
      text[side, k] = text[side, k] "\n" line
    }
    function say(what) { if (!(what in said)) { said[what] = 1; print what } }
    BEGIN { side = 1 }
    side == 1 && $0 == "\001" { if (joined) add(buf); joined = 0; side = 2; sec = ""; next }
    /\r/ { odd = 1 }
    {
      line = $0
      sub(/^[ \t]+/, "", line)
      if (line ~ /^[#;]/ || (line == "" && !joined)) next
      # A joined line keeps its spacing, and the backslash reads as a space.
      if (joined) line = buf " " $0
      joined = sub(/\\$/, "", line)
      buf = line
      if (!joined) { sub(/[ \t]+$/, "", buf); add(buf) }
    }
    END {
      if (joined) add(buf)
      if (side != 2 || odd) say("?")
      for (i = 1; i <= n; i++) {
        k = order[i]
        if (text[1, k] == text[2, k]) continue
        split(k, part, SUBSEP)
        if (k in known) say((at[k] == "" ? "" : at[k] ".") part[2])
        else if (at[k] in known) say(at[k] ".?")
        else say("?")
      }
    }') || _ud="?"
  printf -v "$1" '%s' "$_ud"
}

unit_directives_json() {  # <var>
  local _uj_o="" _uj_e _uj_d _uj_a
  for _uj_e in ${UNIT_DIRECTIVES[@]+"${UNIT_DIRECTIVES[@]}"}; do
    _uj_a=null
    if [ "${_uj_e#*:}" != "!" ]; then
      _uj_a=""
      while IFS= read -r _uj_d; do
        [ -z "$_uj_d" ] || _uj_a="$_uj_a${_uj_a:+, }\"$_uj_d\""
      done <<<"${_uj_e#*:}"
      _uj_a="[$_uj_a]"
    fi
    _uj_o="$_uj_o${_uj_o:+, }\"${_uj_e%%:*}\": $_uj_a"
  done
  printf -v "$1" '{%s}' "$_uj_o"
}

unit_only_comments() {
  local _uo
  [ "${#UNIT_DIRECTIVES[@]}" -gt 0 ] || return 1
  for _uo in "${UNIT_DIRECTIVES[@]}"; do [ -z "${_uo#*:}" ] || return 1; done
  return 0
}

# Every path is absolute, so no option can be mistaken for one: BSD chmod
# takes no --.
unit_install() {  # <dir> <name> <content> [check]
  local _ui_p="$1/$2" _ui_cur="" _ui_tmp _ui_d="!"
  if [ -f "$_ui_p" ]; then _ui_cur=$(tr '\000' '\r' <"$_ui_p" && printf x) || return 1; _ui_cur=${_ui_cur%x}; fi
  [ "$_ui_cur" != "$3" ] || return 0
  # A masked unit is a link to /dev/null: there, with every directive gone.
  if [ -e "$_ui_p" ] || [ -L "$_ui_p" ]; then unit_directives _ui_d "$_ui_cur" "$3"; fi
  if [ "${4-}" = check ]; then
    UNIT_DIFFERS+=("$2") UNIT_DIRECTIVES+=("$2:$_ui_d")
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
  UNIT_CHANGED+=("$2") UNIT_DIRECTIVES+=("$2:$_ui_d")
}

unit_reload() {
  [ "${#UNIT_CHANGED[@]}" -gt 0 ] || return 0
  systemctl daemon-reload
}
