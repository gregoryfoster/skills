#!/usr/bin/env bash
# _report-lib.sh — the daily report's builders and checks (#486). Sourced by
# report.sh, not run.
#
# The report is built key by key from values this library checks, never
# filtered from the probe's JSON. Its contract is #486's, as the inventory
# service's model holds it (issuecomment-7314948327, -7315482995 and
# -7326789228), and assets/report/contract.schema.json copies it.
#
# Written for bash 3.2, as the rest of the skill is: indexed arrays only,
# and every expansion of an array that may be empty is guarded. Each
# function writes its result with printf -v into the caller's name, so a
# caller never passes a name the callee declares local: the write would
# land in the callee's own copy.

# The RP_* variables are this library's output; report.sh reads them.
# shellcheck disable=SC2034
set -euo pipefail

report_lib_usage() {
  cat <<'USAGE'
_report-lib.sh: the daily report's builders and checks (#486)

This file is a library. Source it; do not run it. report.sh sources it:

  . "<dir>/_report-lib.sh"
  rp_read_facts <probe.sh --report-facts' file>
  rp_pending_sets; rp_maps
  rp_image_conf RP_IMAGE; rp_tailscale RP_TAILSCALE
  rp_disk_gc RP_DISK_GC <root, or empty>; rp_disk RP_DISK
  rp_runtimes RP_RUNTIMES
  RP_VM=... RP_READ_AT=... RP_HOSTNAME=...; rp_body <var>
      returns 1 when the body is still over RP_MAX_BODY with maps and
      candidates dropped. RP_NOTES names each field nulled, and why.

The contract: references/report.md and assets/report/contract.schema.json.
USAGE
}

# Only honour --help when executed directly. When sourced, $0 and $1 belong to
# the caller, whose own --help would otherwise exit here with the wrong text.
case "${0##*/}" in
  _report-lib.sh)
    case "${1-}" in
      -h | --help) report_lib_usage; exit 0 ;;
    esac
    ;;
esac

# The service's body cap, live since 2026-12-01 (issuecomment-7326789228).
RP_MAX_BODY=262144
RP_MAX_STR=256
RP_MAX_LIST=2048
RP_MAX_MAPS=256
RP_MAX_MARKERS=64

# The contract's patterns (issuecomment-7314948327, a candidate's version
# from -7315482995, skill's commit from -7326789228).
RP_RE_NAME='^[a-z0-9][a-z0-9+.-]*(:[a-z0-9-]+)?$'
RP_RE_VERSION='^[0-9][A-Za-z0-9.+~:_-]*$'
RP_RE_ORIGIN='^[A-Za-z0-9]([A-Za-z0-9 ._+-]*[A-Za-z0-9._+-])?$'
RP_RE_CLASS='^(security|updates|esm|ubuntu-other|third-party:[A-Za-z0-9._+-]{1,64})$'
RP_RE_UNIT='^[A-Za-z0-9][A-Za-z0-9@._:-]*$'
RP_RE_COMMIT='^([0-9a-f]{40}|[0-9a-f]{64})$'

# Each field the report nulls, and why, for the journal: a field and the
# pattern it failed, never the value (the service's ask, 14:51:31Z).
RP_NOTES=()
rp_note() {  # <message>
  RP_NOTES+=("$1")
}

# --- strings ----------------------------------------------------------------

# A string the contract can carry: printable ASCII, at most 256 characters,
# taken whole. A value with any other byte, or over the cap, is never
# rewritten or cut: the caller sends null, or fails where null isn't
# allowed. LC_ALL=C makes [:print:] ASCII's.
rp_str_ok() {  # <value> [<max>]
  local _m=${2:-$RP_MAX_STR}
  [ "${#1}" -le "$_m" ] || return 1
  case $1 in *[![:print:]]*) return 1 ;; esac
  return 0
}

rp_json_str() {  # <var> <value, already checked>
  local _s=$2
  _s=${_s//\\/\\\\}
  _s=${_s//\"/\\\"}
  printf -v "$1" '"%s"' "$_s"
}

# A string or null: null when empty or unusable, with a note naming FIELD.
rp_strn() {  # <var> <value> <field>
  if [ -z "$2" ]; then
    printf -v "$1" null
  elif rp_str_ok "$2"; then
    rp_json_str "$1" "$2"
  else
    rp_note "$3 is null: it isn't printable ASCII of at most $RP_MAX_STR characters"
    printf -v "$1" null
  fi
}

rp_add() {  # <var> <key> <json>
  if [ -n "${!1}" ]; then
    printf -v "$1" '%s, "%s": %s' "${!1}" "$2" "$3"
  else
    printf -v "$1" '"%s": %s' "$2" "$3"
  fi
}

rp_push() {  # <var> <json>
  if [ -n "${!1}" ]; then
    printf -v "$1" '%s, %s' "${!1}" "$2"
  else
    printf -v "$1" '%s' "$2"
  fi
}

rp_bool() {  # <var> <1|0|other>
  case $2 in
    1) printf -v "$1" true ;;
    0) printf -v "$1" false ;;
    *) printf -v "$1" null ;;
  esac
}

# A non-negative integer, without leading zeros or a sign, or null.
rp_int() {  # <var> <value>
  if [[ $2 =~ ^(0|[1-9][0-9]{0,17})$ ]]; then
    printf -v "$1" '%s' "$2"
  else
    printf -v "$1" null
  fi
}

# --- time -------------------------------------------------------------------

# An epoch second as ISO 8601 UTC with its offset, by Hinnant's
# civil_from_days in shell arithmetic: BSD and GNU date take an epoch with
# different flags, and bash 3.2 has no printf %(...)T.
rp_iso() {  # <var> <seconds since 1970, not negative>
  local _t=$2 _d _s _z _e _doe _yoe _y _doy _mp _dd _mm
  _d=$((_t / 86400)) _s=$((_t % 86400))
  _z=$((_d + 719468))
  _e=$((_z / 146097))
  _doe=$((_z - _e * 146097))
  _yoe=$(((_doe - _doe / 1460 + _doe / 36524 - _doe / 146096) / 365))
  _y=$((_yoe + _e * 400))
  _doy=$((_doe - (365 * _yoe + _yoe / 4 - _yoe / 100)))
  _mp=$(((5 * _doy + 2) / 153))
  _dd=$((_doy - (153 * _mp + 2) / 5 + 1))
  if [ "$_mp" -lt 10 ]; then _mm=$((_mp + 3)); else _mm=$((_mp - 9)); fi
  if [ "$_mm" -le 2 ]; then _y=$((_y + 1)); fi
  printf -v "$1" '%04d-%02d-%02dT%02d:%02d:%02d+00:00' \
    "$_y" "$_mm" "$_dd" "$((_s / 3600))" "$((_s % 3600 / 60))" "$((_s % 60))"
}

# --- the probe's facts --------------------------------------------------------

# The facts file probe.sh --report-facts wrote, read into RF_* arrays: one
# entry per KEY=VALUE line, in order. RP_FACTS_OK is 1 only when its last
# line is end=1: anything else is a reading that didn't finish.
RF_KEY=() RF_VAL=() RP_FACTS_OK=0
rp_read_facts() {  # <file>
  local _l
  RF_KEY=() RF_VAL=() RP_FACTS_OK=0
  [ -r "$1" ] || return 0
  while IFS= read -r _l || [ -n "$_l" ]; do
    case $_l in *=*) ;; *) continue ;; esac
    RF_KEY+=("${_l%%=*}")
    RF_VAL+=("${_l#*=}")
  done <"$1"
  if [ "${#RF_KEY[@]}" -gt 0 ] && [ "${RF_KEY[${#RF_KEY[@]} - 1]}=${RF_VAL[${#RF_VAL[@]} - 1]}" = end=1 ]; then
    RP_FACTS_OK=1
  fi
}

# The first value of KEY, or empty; rp_fact_has says whether it's there.
rp_fact() {  # <var> <key>
  local _i
  printf -v "$1" '%s' ""
  for _i in ${RF_KEY[@]+"${!RF_KEY[@]}"}; do
    if [ "${RF_KEY[$_i]}" = "$2" ]; then
      printf -v "$1" '%s' "${RF_VAL[$_i]}"
      return 0
    fi
  done
}

rp_fact_has() {  # <key>
  local _i
  for _i in ${RF_KEY[@]+"${!RF_KEY[@]}"}; do
    [ "${RF_KEY[$_i]}" != "$1" ] || return 0
  done
  return 1
}

# The quiet reading's marker (#749): the facts say the probe's reading is
# quiet (probe.sh's read_quiet: scheduled, refreshed, nothing pending a
# lane takes, no reboot due), so the host's last run is dated by it, as
# run.md's record step dates a run with nothing pending by its own marker.
# The probe reads both. STAMP is from before the probe started, so the
# marker never post-dates what was read. One line, through a temp file in
# its own directory and mv, mode 0644 as the run marker's. The directory is
# the unit's StateDirectory=, which ProtectSystem=strict leaves writable:
# no unit of the report's writes /var/backups. Journalled either way, and
# never the report's exit: its job is the push.
RP_QUIET_MARKER=/var/lib/patching-hosts-report/quiet-reading
rp_quiet_marker() {  # <root, or empty> <stamp>
  local _v _f="$1$RP_QUIET_MARKER" _d _t
  _d=${_f%/*}
  rp_fact _v quiet_reading
  if [ "$_v" != 1 ]; then
    rp_fact _v quiet_reading_why
    [ -n "$_v" ] || _v="the facts carry no quiet_reading=1"
    echo "quiet reading: not written: $_v" >&2
    return 0
  fi
  if [ ! -d "$_d" ]; then
    echo "quiet reading: not written: $_d isn't there; re-install the units (install-report.sh or install-due.sh), whose StateDirectory= makes it" >&2
    return 0
  fi
  if ! _t=$(mktemp "$_d/.quiet-reading.XXXXXX" 2>/dev/null); then
    echo "quiet reading: not written: no temp file could be made in $_d" >&2
    return 0
  fi
  if printf '%s\n' "$2" >"$_t" && chmod 0644 "$_t" && mv -f "$_t" "$_f"; then
    echo "quiet reading: written $_f $2" >&2
  else
    rm -f "$_t"
    echo "quiet reading: not written: $_f couldn't be replaced" >&2
  fi
}

# --- the report's objects -----------------------------------------------------

# image_conf: the five labels, or null where image.conf wasn't read.
rp_image_conf() {  # <var>
  local _o="" _v _j _i _k _w
  local -a _keys=(created revision version source ref_name)
  rp_fact _v image_conf
  if [ "$RP_FACTS_OK" -ne 1 ] || [ "$_v" != 1 ]; then
    printf -v "$1" null
    return 0
  fi
  for _k in "${_keys[@]}"; do
    _w=""
    for _i in ${RF_KEY[@]+"${!RF_KEY[@]}"}; do
      if [ "${RF_KEY[$_i]}" = image ] && [ "${RF_VAL[$_i]%% *}" = "$_k" ]; then
        _w=${RF_VAL[$_i]#* }
      fi
    done
    rp_strn _j "$_w" "image_conf.$_k"
    rp_add _o "$_k" "$_j"
  done
  printf -v "$1" '{%s}' "$_o"
}

# The probe's markers, typed: b a boolean, n an integer, s a string, each
# empty for null. More than 64, or a key that isn't a string the contract
# carries, makes markers null.
rp_markers() {  # <var>
  local _o="" _i _n=0 _k _t _v _j
  for _i in ${RF_KEY[@]+"${!RF_KEY[@]}"}; do
    [ "${RF_KEY[$_i]}" = marker ] || continue
    _n=$((_n + 1))
    _k=${RF_VAL[$_i]%% *}
    _t=${RF_VAL[$_i]#* }
    _v=${_t#? }
    [ "$_v" != "$_t" ] || _v=""
    _t=${_t%% *}
    if ! rp_str_ok "$_k" || [ -z "$_k" ]; then
      rp_note "probe.markers is null: a marker's name isn't a string the contract carries"
      printf -v "$1" null
      return 0
    fi
    case $_t in
      b) rp_bool _j "$_v" ;;
      n) rp_int _j "$_v" ;;
      s) rp_strn _j "$_v" "probe.markers.$_k" ;;
      *) _j=null ;;
    esac
    rp_add _o "$_k" "$_j"
  done
  if [ "$_n" -gt "$RP_MAX_MARKERS" ]; then
    rp_note "probe.markers is null: over $RP_MAX_MARKERS"
    printf -v "$1" null
    return 0
  fi
  printf -v "$1" '{%s}' "$_o"
}

# The pending set: packages by class and each candidate, from the pkg=
# lines. Each is all or nothing: a name, version or class its pattern
# refuses nulls candidates, and a name nulls packages too. Over 2,048 in a
# class, or in all, nulls the same. Candidates are null unless the probe
# read them against lists it fetched itself (#486, 11-24).
RP_PACKAGES=null RP_CANDIDATES=null
rp_pending_sets() {
  local _i _n _v _c _cls _j _k _o="" _cand="" _ok_names=1 _ok_cand=1 _total=0
  local -a _ns=() _cs=()
  local _sec="" _upd="" _esm="" _tp="" _uo="" _nsec=0 _nupd=0 _nesm=0 _ntp=0 _nuo=0
  RP_PACKAGES=null RP_CANDIDATES=null
  rp_fact_has sim || return 0
  for _i in ${RF_KEY[@]+"${!RF_KEY[@]}"}; do
    [ "${RF_KEY[$_i]}" = pkg ] || continue
    _total=$((_total + 1))
    read -r _n _v _c _k <<<"${RF_VAL[$_i]}" || true
    if ! [[ $_n =~ $RP_RE_NAME ]] || [ "${#_n}" -gt 128 ]; then _ok_names=0; fi
    if [ -n "$_k" ] || [ -z "$_v" ] || ! [[ $_v =~ $RP_RE_VERSION ]] || [ "${#_v}" -gt "$RP_MAX_STR" ]; then
      if [ "$_ok_cand" -eq 1 ]; then rp_note "probe.pending.candidates is null: a candidate's version fails the version pattern"; fi
      _ok_cand=0
    fi
    if ! [[ $_c =~ $RP_RE_CLASS ]]; then
      if [ "$_ok_cand" -eq 1 ]; then rp_note "probe.pending.candidates is null: a candidate's class fails the class pattern"; fi
      _ok_cand=0
    fi
    [ "$_ok_names" -eq 1 ] || continue
    rp_json_str _j "$_n"
    # By the probe's own keys (pk_class_key): anything not named is
    # ubuntu_other.
    case $_c in
      security) rp_push _sec "$_j" && _nsec=$((_nsec + 1)) ;;
      updates) rp_push _upd "$_j" && _nupd=$((_nupd + 1)) ;;
      esm) rp_push _esm "$_j" && _nesm=$((_nesm + 1)) ;;
      third-party:*) rp_push _tp "$_j" && _ntp=$((_ntp + 1)) ;;
      *) rp_push _uo "$_j" && _nuo=$((_nuo + 1)) ;;
    esac
    if [ "$_ok_cand" -eq 1 ]; then
      _o=""
      rp_add _o name "$_j"
      rp_json_str _k "$_v"
      rp_add _o version "$_k"
      rp_json_str _k "$_c"
      rp_add _o class "$_k"
      rp_push _cand "{$_o}"
    fi
  done
  if [ "$_ok_names" -ne 1 ]; then
    rp_note "probe.pending.packages and candidates are null: a package's name fails the name pattern"
    return 0
  fi
  for _k in "$_nsec" "$_nupd" "$_nesm" "$_ntp" "$_nuo"; do
    if [ "$_k" -gt "$RP_MAX_LIST" ]; then
      rp_note "probe.pending.packages and candidates are null: a class is over $RP_MAX_LIST names"
      return 0
    fi
  done
  RP_PACKAGES="{\"security\": [$_sec], \"updates\": [$_upd], \"esm\": [$_esm], \"third_party\": [$_tp], \"ubuntu_other\": [$_uo]}"
  rp_fact _k lists_refreshed
  if [ "$_k" != 1 ]; then
    rp_note "probe.pending.candidates is null: the probe didn't read them against lists it fetched itself"
  elif [ "$_total" -gt "$RP_MAX_LIST" ]; then
    rp_note "probe.pending.candidates is null: over $RP_MAX_LIST"
  elif [ "$_ok_cand" -eq 1 ]; then
    RP_CANDIDATES="[$_cand]"
  fi
}

# Each unit mapping a pending package: its name and packages, never a PID
# or a path. A unit or a name its pattern refuses, or over 256 units, nulls
# maps whole.
RP_MAPS=null
rp_maps() {
  local _i _u _p _w _j _o _all="" _n=0
  local -a _ps=()
  RP_MAPS=null
  rp_fact_has maps || return 0
  for _i in ${RF_KEY[@]+"${!RF_KEY[@]}"}; do
    [ "${RF_KEY[$_i]}" = map ] || continue
    _n=$((_n + 1))
    _ps=()
    read -r _u _w <<<"${RF_VAL[$_i]}" || true
    read -r -a _ps <<<"$_w" || true
    if ! [[ $_u =~ $RP_RE_UNIT ]] || [ "${#_u}" -gt "$RP_MAX_STR" ]; then
      rp_note "probe.pending.maps is null: a unit fails the unit pattern"
      return 0
    fi
    if [ "${#_ps[@]}" -gt "$RP_MAX_LIST" ]; then
      rp_note "probe.pending.maps is null: a unit maps over $RP_MAX_LIST packages"
      return 0
    fi
    _w=""
    for _p in ${_ps[@]+"${_ps[@]}"}; do
      if ! [[ $_p =~ $RP_RE_NAME ]] || [ "${#_p}" -gt 128 ]; then
        rp_note "probe.pending.maps is null: a package's name fails the name pattern"
        return 0
      fi
      rp_json_str _j "$_p"
      rp_push _w "$_j"
    done
    _o=""
    rp_json_str _j "$_u"
    rp_add _o unit "$_j"
    rp_add _o packages "[$_w]"
    rp_push _all "{$_o}"
  done
  if [ "$_n" -gt "$RP_MAX_MAPS" ]; then
    rp_note "probe.pending.maps is null: over $RP_MAX_MAPS units"
    return 0
  fi
  RP_MAPS="[$_all]"
}

# probe.probe.skill: both keys always, each nullable (-7326789228).
rp_skill() {  # <var>
  local _c _d _o="" _j
  rp_fact _c skill_commit
  rp_fact _d skill_dirty
  if [[ $_c =~ $RP_RE_COMMIT ]]; then rp_json_str _j "$_c"; else _j=null; fi
  rp_add _o commit "$_j"
  rp_bool _j "$_d"
  rp_add _o dirty "$_j"
  printf -v "$1" '{%s}' "$_o"
}

# The report's probe object, or null where the probe failed. Its pending
# takes the candidates and maps the caller passes, so the size ladder can
# drop them.
rp_probe() {  # <var> <candidates json> <maps json>
  local _o="" _p="" _pd="" _j _v _sk _mk
  if [ "$RP_FACTS_OK" -ne 1 ]; then
    printf -v "$1" null
    return 0
  fi
  rp_fact _v version
  rp_int _j "$_v"
  rp_add _p version "$_j"
  rp_fact _v privilege
  rp_strn _j "$_v" probe.probe.privilege
  rp_add _p privilege "$_j"
  rp_fact _v live
  rp_bool _j "$_v"
  rp_add _p live "$_j"
  rp_skill _sk
  rp_add _p skill "$_sk"
  rp_add _o probe "{$_p}"
  rp_fact _v profile
  rp_strn _j "$_v" probe.profile
  rp_add _o profile "$_j"
  rp_fact _v generation
  rp_strn _j "$_v" probe.generation
  rp_add _o generation "$_j"
  rp_markers _mk
  rp_add _o markers "$_mk"
  rp_add _pd packages "$RP_PACKAGES"
  rp_fact _v reboot_required
  rp_bool _j "$_v"
  rp_add _pd reboot_required "$_j"
  rp_add _pd candidates "$2"
  rp_add _pd maps "$3"
  rp_fact _v pid1_deleted_maps
  rp_int _j "$_v"
  rp_add _pd pid1_deleted_maps "$_j"
  rp_fact _v lists_refreshed
  rp_bool _j "$_v"
  rp_add _pd lists_refreshed "$_j"
  rp_add _o pending "{$_pd}"
  printf -v "$1" '{%s}' "$_o"
}

# --- the body -----------------------------------------------------------------

# The report, in the contract table's order, from the RP_* values report.sh
# read. The ladder (14:48:02Z): over the cap, maps goes first, since it costs
# the host a reboot; then candidates, which cost it the day's run; then the
# body isn't sent, and this returns 1.
RP_VM="" RP_READ_AT="" RP_HOSTNAME=""
RP_IMAGE=null RP_TAILSCALE=null RP_DISK_GC=null RP_DISK=null RP_RUNTIMES=null
rp_assemble() {  # <var> <candidates json> <maps json>
  local _o="" _j _pr
  rp_add _o schema 1
  rp_json_str _j "$RP_VM"
  rp_add _o vm "$_j"
  rp_json_str _j "$RP_READ_AT"
  rp_add _o read_at "$_j"
  rp_json_str _j "$RP_HOSTNAME"
  rp_add _o hostname "$_j"
  rp_add _o image_conf "$RP_IMAGE"
  rp_add _o tailscale "$RP_TAILSCALE"
  rp_probe _pr "$2" "$3"
  rp_add _o probe "$_pr"
  rp_add _o disk_gc "$RP_DISK_GC"
  rp_add _o disk "$RP_DISK"
  rp_add _o runtimes "$RP_RUNTIMES"
  printf -v "$1" '{%s}' "$_o"
}

rp_body() {  # <var>
  local _b
  rp_assemble _b "$RP_CANDIDATES" "$RP_MAPS"
  if [ "${#_b}" -gt "$RP_MAX_BODY" ]; then
    rp_note "probe.pending.maps is null: the body was over $RP_MAX_BODY bytes"
    rp_assemble _b "$RP_CANDIDATES" null
  fi
  if [ "${#_b}" -gt "$RP_MAX_BODY" ]; then
    rp_note "probe.pending.candidates is null: the body was over $RP_MAX_BODY bytes"
    rp_assemble _b null null
  fi
  printf -v "$1" '%s' "$_b"
  [ "${#_b}" -le "$RP_MAX_BODY" ]
}

# --- the reporter's own reads -------------------------------------------------

# Another program's read, bounded (CR 3326): a wedged tailscaled, or a
# binary that blocks, would otherwise hold the oneshot to its 15-minute
# limit, and nothing would be sent. A read that runs out fails, as any
# failed read does: its fields are null. Unbounded where there's no timeout.
RP_READ_TIMEOUT=20
rp_bounded() {  # <command> [args...]
  if command -v timeout >/dev/null 2>&1; then
    timeout -k 2 "$RP_READ_TIMEOUT" "$@"
  else
    "$@"
  fi
}

# tailscale status --json's top-level Version and BackendState, and Self's
# HostName, DNSName and first IPv4, by a bounded reader: a key read twice,
# or a string with an escape, reads as nothing, never a guess. Prints
# key<TAB>value lines. Written for mawk, as Ubuntu's default awk is.
# An awk program, single-quoted so the shell expands none of it.
# shellcheck disable=SC2016
RP_TS_AWK='
function emit(k, v) { if (k in seen) dup[k] = 1; else { seen[k] = 1; val[k] = v } }
{ buf = buf $0 "\n" }
END {
  n = length(buf); d = 0; i = 1; key = ""; inself = 0; selfd = 0; inips = 0
  while (i <= n) {
    c = substr(buf, i, 1)
    if (c == "\"") {
      j = i + 1; s = ""; esc = 0
      while (j <= n) {
        ch = substr(buf, j, 1)
        if (ch == "\\") { esc = 1; j += 2; continue }
        if (ch == "\"") break
        s = s ch; j++
      }
      i = j + 1
      # A key is a string followed by a colon.
      k = i; while (k <= n && substr(buf, k, 1) ~ /[ \t\n\r]/) k++
      if (substr(buf, k, 1) == ":") { key = s; i = k + 1; continue }
      v = esc ? "\001" : s
      if (d == 1 && (key == "Version" || key == "BackendState")) emit(key, v)
      if (inself && d == selfd + 1 && (key == "HostName" || key == "DNSName")) emit(key, v)
      if (inips && v !~ /:/ && !("ipv4" in seen)) emit("ipv4", v)
      continue
    }
    if (c == "{" || c == "[") {
      d++
      if (d == 2 && key == "Self" && c == "{") { inself = 1; selfd = 1 }
      if (inself && d == selfd + 2 && key == "TailscaleIPs" && c == "[") inips = 1
      key = ""
    } else if (c == "}" || c == "]") {
      if (inips && c == "]") inips = 0
      d--
      if (inself && d == selfd) inself = 0
    }
    i++
  }
  for (k in val) if (!(k in dup) && val[k] != "\001") printf "%s\t%s\n", k, val[k]
}'

rp_tailscale() {  # <var>
  local _o="" _j _v _out _k _w _en="" _ac=""
  local _ver="" _bs="" _hn="" _dn="" _ip=""
  if ! command -v tailscale >/dev/null 2>&1; then
    printf -v "$1" null
    return 0
  fi
  # systemctl's stdout as printed, even when it exits non-zero.
  _en=$(systemctl is-enabled tailscaled 2>/dev/null) || true
  _ac=$(systemctl is-active tailscaled 2>/dev/null) || true
  _en=${_en%%$'\n'*} _ac=${_ac%%$'\n'*}
  if _out=$(rp_bounded tailscale status --json --peers=false 2>/dev/null); then
    _out=$(printf '%s\n' "$_out" | awk "$RP_TS_AWK") || _out=""
    while IFS=$'\t' read -r _k _w; do
      case $_k in
        Version) _ver=$_w ;;
        BackendState) _bs=$_w ;;
        HostName) _hn=$_w ;;
        DNSName) _dn=${_w%.} ;;
        ipv4) _ip=$_w ;;
      esac
    done <<<"$_out"
  fi
  rp_strn _j "$_en" tailscale.tailscaled_enabled
  rp_add _o tailscaled_enabled "$_j"
  rp_strn _j "$_ac" tailscale.tailscaled_active
  rp_add _o tailscaled_active "$_j"
  rp_strn _j "$_ver" tailscale.version
  rp_add _o version "$_j"
  rp_strn _j "$_bs" tailscale.backend_state
  rp_add _o backend_state "$_j"
  rp_strn _j "$_hn" tailscale.host_name
  rp_add _o host_name "$_j"
  rp_strn _j "$_dn" tailscale.dns_name
  rp_add _o dns_name "$_j"
  if ! [[ $_ip =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then _ip=""; fi
  rp_strn _j "$_ip" tailscale.ipv4
  rp_add _o ipv4 "$_j"
  printf -v "$1" '{%s}' "$_o"
}

# The cohort's disk GC: its VERSION, and sensor.json's hold as the GC
# itself reads it (VERSION 5's read_hold): held_since a finite number at or
# past 1970, and alert_at and clear_at integers, or else no hold, all three
# null. Null where the GC isn't installed.
RP_GC_VERSION=/usr/local/lib/cannobserv/disk-gc/VERSION
RP_GC_SENSOR=/var/lib/cannobserv-disk-gc/sensor.json
rp_json_number() {  # <var> <JSON text> <key>: the key's one bare value, or empty
  local _re="\"$3\"[[:space:]]*:[[:space:]]*([^,}[:space:]]+)" _t=$2 _n=0 _v=""
  while [[ $_t =~ $_re ]]; do
    _n=$((_n + 1))
    _v=${BASH_REMATCH[1]}
    _t=${_t#*"${BASH_REMATCH[0]}"}
  done
  [ "$_n" -eq 1 ] || _v=""
  printf -v "$1" '%s' "$_v"
}
rp_disk_gc() {  # <var> <root, or empty>
  local _o="" _j _ver="" _t="" _hs _al _cl _since="" _a=null _c=null
  if [ ! -e "$2$RP_GC_VERSION" ]; then
    printf -v "$1" null
    return 0
  fi
  IFS= read -r _ver <"$2$RP_GC_VERSION" 2>/dev/null || true
  _ver=${_ver%$'\r'}
  rp_strn _j "$_ver" disk_gc.version
  rp_add _o version "$_j"
  if [ -r "$2$RP_GC_SENSOR" ]; then _t=$(cat -- "$2$RP_GC_SENSOR" 2>/dev/null) || _t=""; fi
  rp_json_number _hs "$_t" held_since
  rp_json_number _al "$_t" alert_at
  rp_json_number _cl "$_t" clear_at
  # A finite, non-negative number: an integer or a plain decimal, whose
  # whole seconds are the hold's start. JSON's exponent form, never
  # written by the GC, reads as no hold rather than a guess.
  # Past 9999-12-31 it would print a five-digit year, which the contract's
  # date refuses: read as no hold (CR 3314).
  if [[ $_hs =~ ^(0|[1-9][0-9]{0,11})(\.[0-9]+)?$ ]] && [ "${_hs%%.*}" -le 253402300799 ] &&
    [[ $_al =~ ^-?(0|[1-9][0-9]{0,17})$ ]] && [[ $_cl =~ ^-?(0|[1-9][0-9]{0,17})$ ]]; then
    rp_iso _since "${_hs%%.*}"
    rp_json_str _since "$_since"
    _a=$_al _c=$_cl
  else
    _since=null
  fi
  rp_add _o held_since "$_since"
  rp_add _o alert_at "$_a"
  rp_add _o clear_at "$_c"
  printf -v "$1" '{%s}' "$_o"
}

# df -B1 /: its size and used bytes, or null where it can't be read.
rp_disk() {  # <var>
  local _out _l _f _s _u _o="" _j
  if ! _out=$(df -B1 / 2>/dev/null); then
    printf -v "$1" null
    return 0
  fi
  _l=${_out#*$'\n'}
  _l=${_l%%$'\n'*}
  read -r _f _s _u _ <<<"$_l" || true
  rp_int _j "$_s"
  rp_add _o size_bytes "$_j"
  rp_int _j "$_u"
  rp_add _o used_bytes "$_j"
  printf -v "$1" '{%s}' "$_o"
}

# --- runtimes (#486, 11-13) -----------------------------------------------------

# apt-cache's options: never its cache files, which a root apt-cache would
# rewrite from lists removed moments later, as the probe's own APT_OPTS
# (CR 3315); report.sh adds the lists the probe fetched, so runtimes and
# candidates read one moment.
RP_APT_OPTS=(-o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache=)
RP_POLICY_ALL="" RP_POLICY_READ=0

# A package's installed version, when ${db:Status-Abbrev}'s second letter is
# i: a held one (hi) counts, a removed one (rc) doesn't.
# Each name is a package's, never an option: a name never starts with -, and
# neither does an absolute path.
rp_installed() {  # <var> <package>
  local _o
  printf -v "$1" '%s' ""
  _o=$(dpkg-query -W -f '${db:Status-Abbrev}\t${Version}\n' "$2" 2>/dev/null) || return 1
  _o=${_o%%$'\n'*}
  case ${_o:1:1} in i) ;; *) return 1 ;; esac
  printf -v "$1" '%s' "${_o#*$'\t'}"
}

# The newest installed phpX.Y-<kind>, by X then Y.
rp_newest_php() {  # <var> <fpm|cli>
  local _o _a _p _v _best="" _bx=-1 _by=-1 _x _y
  printf -v "$1" '%s' ""
  _o=$(dpkg-query -W -f '${db:Status-Abbrev}\t${Package}\n' "php*-$2" 2>/dev/null) || return 0
  while IFS=$'\t' read -r _a _p; do
    case ${_a:1:1} in i) ;; *) continue ;; esac
    [[ $_p =~ ^php([0-9]+)\.([0-9]+)-$2$ ]] || continue
    _x=${BASH_REMATCH[1]} _y=${BASH_REMATCH[2]}
    if [ "$_x" -gt "$_bx" ] || { [ "$_x" -eq "$_bx" ] && [ "$_y" -gt "$_by" ]; }; then
      _best=$_p _bx=$_x _by=$_y
    fi
  done <<<"$_o"
  printf -v "$1" '%s' "$_best"
}

# The origin of the apt index that lists PACKAGE's installed version: the
# first index line under apt-cache policy's *** version, past dpkg's
# status, then the same line in plain apt-cache policy and the lines under
# it. Its release line's o= where the contract's pattern takes it; else the
# site its origin line names, as the knob's origin lines name a repo by it
# (#344): NodeSource's o= is aptly's ". nodistro" (#747). dpkg where no
# index lists it; unlabeled where it has no o= and no site the pattern
# takes (none printed, as file: and cdrom: print none, or an IPv6 host's).
# An o= that fails with no site that passes goes on as read, so the caller
# nulls runtimes. Never the index's URI: it can carry a token. The origin
# line is the URI's host alone, no port or credential (apt 2.8.4, #747's
# measurement), and were one there, the pattern refuses its : and @ (CR
# 4020). Fails where the policy can't be read.
rp_origin() {  # <var> <package>
  local _p _l _t _idx="" _in=0 _next=0 _o="" _hado=0 _site=""
  printf -v "$1" '%s' ""
  _p=$(apt-cache ${RP_APT_OPTS[@]+"${RP_APT_OPTS[@]}"} policy "$2" 2>/dev/null) || return 1
  while IFS= read -r _l; do
    case $_l in
      " *** "*) _in=1; continue ;;
      "     "[0-9]*" "*) [ "$_in" -eq 0 ] || break ;;
    esac
    [ "$_in" -eq 1 ] || continue
    _t=${_l#"${_l%%[![:space:]]*}"}
    case $_t in *" /var/lib/dpkg/status") continue ;; esac
    _idx=$_t
    break
  done <<<"$_p"
  if [ -z "$_idx" ]; then
    printf -v "$1" dpkg
    return 0
  fi
  if [ "$RP_POLICY_READ" -ne 1 ]; then
    RP_POLICY_ALL=$(apt-cache ${RP_APT_OPTS[@]+"${RP_APT_OPTS[@]}"} policy 2>/dev/null) || return 1
    RP_POLICY_READ=1
  fi
  while IFS= read -r _l; do
    _t=${_l#"${_l%%[![:space:]]*}"}
    if [ "$_next" -eq 1 ]; then
      case $_t in
        # The next index line: this one's lines end. A flat repo without a
        # Release file may print no release line (CR 3316).
        [0-9]*" "*) break ;;
        "release "*)
          case ",${_t#release }," in
            *",o="*)
              _hado=1
              _o=${_t#release }
              _o=",$_o"
              _o=${_o#*,o=}
              _o=${_o%%,*} ;;
          esac ;;
        "origin "*) _site=${_t#origin } ;;
      esac
      continue
    fi
    [ "$_t" != "$_idx" ] || _next=1
  done <<<"$RP_POLICY_ALL"
  [ "$_next" -eq 1 ] || return 1
  # An empty o= is none.
  [ -n "$_o" ] || _hado=0
  if [ "$_hado" -eq 1 ] && rp_origin_ok "$_o"; then
    printf -v "$1" '%s' "$_o"
  elif [ -n "$_site" ] && rp_origin_ok "$_site"; then
    printf -v "$1" '%s' "$_site"
  elif [ "$_hado" -eq 1 ]; then
    printf -v "$1" '%s' "$_o"
  else
    printf -v "$1" unlabeled
  fi
}

# Whether the contract's runtime origin takes VALUE: its pattern, at most 64.
rp_origin_ok() {  # <value>
  [[ $1 =~ $RP_RE_ORIGIN ]] && [ "${#1}" -le 64 ]
}

# A runtime's binary's own version, by its known first line: php --version
# and openssl version print a word, then the version; nginx -v prints
# "nginx version: nginx/<v>"; node --version prints v<v>. Taken whole or
# not at all, and bounded: a binary that blocks reads as no version.
rp_binary_version() {  # <var> <runtime> <binary path>
  local _o="" _a _b _c
  printf -v "$1" '%s' ""
  case $2 in
    php) _o=$(rp_bounded "$3" --version 2>/dev/null) || _o="" ;;
    nginx) _o=$(rp_bounded "$3" -v 2>&1) || _o="" ;;
    openssl) _o=$(rp_bounded "$3" version 2>/dev/null) || _o="" ;;
    node) _o=$(rp_bounded "$3" --version 2>/dev/null) || _o="" ;;
  esac
  _o=${_o%%$'\n'*}
  read -r _a _b _c _ <<<"$_o" || true
  case $2 in
    php | openssl) _o=$_b ;;
    nginx) case $_c in nginx/*) _o=${_c#nginx/} ;; *) _o="" ;; esac ;;
    node) case $_a in v[0-9]*) _o=${_a#v} ;; *) _o="" ;; esac ;;
  esac
  printf -v "$1" '%s' "$_o"
}

# One runtime: null when not installed, else {version, origin}. RP_RT_FAIL
# is set where its origin can't be read or isn't one the contract carries:
# runtimes is then null, the read failed, never a guess.
RP_RT_FAIL=0
rp_runtime() {  # <var> <runtime> <candidate packages...>
  local _var=$1 _rt=$2 _p _pkg="" _v="" _o="" _org="" _bin _real _own _j _out=""
  shift 2
  for _p in "$@"; do
    if [ -n "$_p" ] && rp_installed _v "$_p"; then _pkg=$_p; break; fi
  done
  if [ -z "$_pkg" ]; then
    _bin=$(command -v "$_rt" 2>/dev/null) || _bin=""
    if [ -z "$_bin" ]; then
      printf -v "$_var" null
      return 0
    fi
    # A binary a package owns reads as that package.
    for _real in "$_bin" "$(readlink -f -- "$_bin" 2>/dev/null || true)"; do
      [ -n "$_real" ] || continue
      _own=$(dpkg-query -S "$_real" 2>/dev/null) || continue
      _own=${_own%%$'\n'*}
      _own=${_own%%: /*}
      _own=${_own%%,*}
      if rp_installed _v "$_own"; then _pkg=$_own; break; fi
    done
    if [ -z "$_pkg" ]; then
      rp_binary_version _v "$_rt" "$_bin"
      _o=binary
    fi
  fi
  if [ -n "$_pkg" ]; then
    if rp_origin _org "$_pkg"; then
      _o=$_org
    else
      rp_note "runtimes is null: $_rt's origin couldn't be read"
      RP_RT_FAIL=1
    fi
  fi
  if ! rp_origin_ok "$_o"; then
    [ "$RP_RT_FAIL" -eq 1 ] || rp_note "runtimes is null: $_rt's origin fails the origin pattern"
    RP_RT_FAIL=1
  fi
  if [ -n "$_v" ] && [[ $_v =~ $RP_RE_VERSION ]] && [ "${#_v}" -le "$RP_MAX_STR" ]; then
    rp_json_str _j "$_v"
  else
    [ -z "$_v" ] || rp_note "runtimes.$_rt.version is null: it fails the version pattern"
    _j=null
  fi
  rp_add _out version "$_j"
  rp_json_str _j "$_o"
  rp_add _out origin "$_j"
  printf -v "$_var" '{%s}' "$_out"
}

rp_runtimes() {  # <var>
  local _o="" _rtj _fpm _cli
  RP_RT_FAIL=0
  if ! command -v dpkg-query >/dev/null 2>&1; then
    printf -v "$1" null
    return 0
  fi
  rp_newest_php _fpm fpm
  rp_newest_php _cli cli
  rp_runtime _rtj php "$_fpm" "$_cli"
  rp_add _o php "$_rtj"
  rp_runtime _rtj nginx nginx nginx-core nginx-full nginx-light nginx-extras
  rp_add _o nginx "$_rtj"
  rp_runtime _rtj openssl libssl3t64 libssl3
  rp_add _o openssl "$_rtj"
  rp_runtime _rtj node nodejs
  rp_add _o node "$_rtj"
  if [ "$RP_RT_FAIL" -eq 1 ]; then
    printf -v "$1" null
    return 0
  fi
  printf -v "$1" '{%s}' "$_o"
}
