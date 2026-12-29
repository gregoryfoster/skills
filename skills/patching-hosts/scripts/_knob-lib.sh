#!/usr/bin/env bash
# _knob-lib.sh — reads .skills/patching-hosts for one host. Sourced, not run.
#
# read-knob.sh prints what this resolves as JSON. The probe and apply.sh (later
# steps of the plan) source it directly, so a knob means the same thing to every
# script that reads it. The grammar is references/knob.md.
#
# Written for bash 3.2, the macOS default the suite runs under: indexed arrays
# only, and every expansion of an array that may be empty is guarded as
# ${a[@]+"${a[@]}"}, because 3.2 calls a bare empty "${a[@]}" unbound under -u.

# The KNOB_* variables are this library's output; its callers read them.
# shellcheck disable=SC2034
set -euo pipefail

# Fields inside one record are joined by US (\037). No knob line can hold one:
# a line carrying any control character but a tab is malformed.
KNOB_US=$'\037'

# Precedence ranks: the global lines, then each matching glob section at 2 plus
# its specificity (its characters that aren't * or ?), then an exact section. A
# record that doesn't apply to this host has no rank (-1). A default hold has
# none either: it applies only when no line names its step.
KNOB_RANK_GLOBAL=1
KNOB_RANK_GLOB=2
KNOB_RANK_EXACT=100000

knob_lib_usage() {
  cat <<'USAGE'
_knob-lib.sh: the .skills/patching-hosts reader patching-hosts' scripts share

This file is a library. Source it; do not run it:

  . "<dir>/_knob-lib.sh"
  knob_load <path> <host> <today YYYY-MM-DD>
      returns 2 if <path> exists but can't be read, or the host or date
      isn't one; a <path> that doesn't exist returns 0, KNOB_PRESENT=0.
      One the caller can't read, or can't see for a symlink or a directory
      it can't follow, is read through sudo -n where that asks no password
      (a run's copy of a --config knob is root's, #681), unless
      P_NO_SUDO=1; one root can't read, or finds no file at, returns 2.
      KNOB_TEXT holds the bytes parsed

Call knob_load plainly, never inside if, && or ||: bash turns errexit off for
everything a condition runs, and a failure in the library would go unseen.

Then read the KNOB_* variables knob_load sets. Records join their fields with
$KNOB_US; the field order of each array is documented at knob_reset.
USAGE
}

# Only honour --help when executed directly. When sourced, $0 and $1 belong to
# the caller, whose own --help would otherwise exit here with the wrong text.
case "${0##*/}" in
  _knob-lib.sh)
    case "${1-}" in
      -h | --help) knob_lib_usage; exit 0 ;;
    esac
    ;;
esac

# Every result variable, reset.
#
# Scalars: KNOB_PATH, KNOB_HOST, KNOB_TODAY, KNOB_PRESENT (0|1), KNOB_CLASS,
# KNOB_POSTURE, KNOB_CADENCE, KNOB_BULK_FACTOR, KNOB_PHASING,
# KNOB_IMAGE_OWNER and KNOB_RECORDS, each value with a *_LINE (empty for a default), and
# KNOB_REPORT_ONLY (0|1). KNOB_TEXT: the knob's bytes, as parsed.
# Lists of plain strings: KNOB_SECTIONS (applied, least specific first) and
# KNOB_REPORT_ONLY_WHY.
#
# Field order per record:
#   KNOB_WINDOW     weekday start end wraps line week date reason
#                   expired(0|1); week (1-5) for a week of the month, or
#                   empty, and date (YYYY-MM-DD) for a dated line, whose
#                   weekday is the one its date falls on, or empty (#421)
#   KNOB_QUIET      weekday-or-empty start end wraps line
#   KNOB_INFLIGHT, KNOB_HEALTH, KNOB_RECOVERY   command line
#   KNOB_RESTARTER, KNOB_SERVICE                unit line
#   KNOB_BACKUP     unit covers line object (covers space-separated, each a
#                   datastore unit or <unit>:<db>,<db>...; backup_covers
#                   reads them); object, its object= ERE, or empty (#785)
#   KNOB_CALLER     repo line
#   KNOB_DEPENDS    datastore-unit unit line
#   KNOB_DATASTORE  engine unit databases(space-separated) line; for
#                   qdrant, the third field is "container url key-file"
#                   (key-file - for none), and for redis "user key-file",
#                   or empty for none
#   KNOB_HOLD       step globs(space-separated) line-or-empty(default)
#   KNOB_OWNER      component repo line
#   KNOB_ORIGIN     origin policy value line
#   KNOB_EXCEPTION  what review-by reason expired(0|1) line
#   KNOB_FINDING    line-or-empty kind message
#   KNOB_STANDING   lane no-reboot(0|1) no-datastore(0|1) no-held(0|1)
#                   defer-reboot(0|1) offnode-log(0|1) review-by reason
#                   expired(0|1) line; one per lane, the
#                   lane security, maintenance or origin:<origin> as
#                   apply.sh's --lane names it (#673). An expired one
#                   approves nothing.
#
# The rebuild section (#673), what an executor reads to rebuild the host onto
# a new VM; no script here runs or opens any of it. KNOB_REBUILD is 1 when
# any rebuild-* line applies to the host. KNOB_REBUILD_IMAGE, _INSTALL,
# _RESTORE and _SYNC are one value each, with a *_LINE. _SYNC (#716) is what
# the cutover runs on the old VM once its writers stop, or none. _GATE_CLOSE
# and _GATE_OPEN (#935), the same, are what keep other hosts out of a data
# store this one serves, and let them back. _LEAVES (#935), the same, is the
# owner's words for what the last backup leaves out, or none.
#   KNOB_REBUILD_CHECK   command line
#   KNOB_REBUILD_UNIT    unit line (#935: stopped for the move, and neither
#                        a service nor a restarter)
#   KNOB_REBUILD_SECRET  path line (a path only: never opened or statted)
#   KNOB_REBUILD_STEP    host name run line undo undo-line; host is the one
#                        whose rebuild it steps around, and undo and its
#                        line are empty where no rebuild-undo pairs it
#
# The daily report (#486): KNOB_REPORT_VM, _URL and _KEY (the key file's path:
# never opened), _AT (its timer's UTC HH:MM, #753, or empty: daily), with
# KNOB_REPORT_LINE, all empty where the host reports nothing.
#
# The patch-due check (#625): KNOB_DUE_MONITOR (a co-status monitor's ULID),
# _KEY (the key file's path: never opened) and _URL (co-status's monitors
# base), the line's or the defaults, with KNOB_DUE_LINE, all empty where the
# host has no check.
KNOB_DUE_DEFAULT_KEY=/etc/patching-hosts/status-checkin.key
# deploying-releases' drift check's base (#641): co-status on the tailnet.
KNOB_DUE_DEFAULT_URL=http://status:9000/api/v1/monitors
knob_reset() {
  KNOB_PATH="" KNOB_HOST="" KNOB_TODAY="" KNOB_PRESENT=0 KNOB_TEXT=""
  KNOB_CLASS="production" KNOB_CLASS_LINE=""
  KNOB_POSTURE="automatic" KNOB_POSTURE_LINE=""
  # #529: how often the scheduled run comes round. probe.sh's read_cadence
  # checks the last run against it (#592).
  KNOB_CADENCE="weekly" KNOB_CADENCE_LINE=""
  # #556: the bulk's own budget is this many times its dry run. An empty
  # line number means no bulk-factor line: a bulk's size can then raise it
  # (#906, _span-lib.sh's bulk_budget).
  KNOB_BULK_FACTOR="3" KNOB_BULK_FACTOR_LINE=""
  # #686: whether the maintenance lane leaves the phased updates apt would
  # defer on this machine (respect), or takes them, as unattended-upgrade
  # does (ignore).
  KNOB_PHASING="ignore" KNOB_PHASING_LINE=""
  KNOB_IMAGE_OWNER="" KNOB_IMAGE_OWNER_LINE=""
  KNOB_RECORDS="" KNOB_RECORDS_LINE=""
  KNOB_SECTIONS=()
  KNOB_WINDOW=() KNOB_QUIET=() KNOB_INFLIGHT=() KNOB_HEALTH=() KNOB_RECOVERY=()
  KNOB_RESTARTER=() KNOB_SERVICE=() KNOB_BACKUP=() KNOB_CALLER=() KNOB_DEPENDS=()
  KNOB_DATASTORE=() KNOB_HOLD=() KNOB_OWNER=() KNOB_ORIGIN=()
  KNOB_EXCEPTION=() KNOB_FINDING=() KNOB_STANDING=()
  KNOB_REBUILD=0 KNOB_REBUILD_IMAGE="" KNOB_REBUILD_IMAGE_LINE=""
  KNOB_REBUILD_INSTALL="" KNOB_REBUILD_INSTALL_LINE=""
  KNOB_REBUILD_RESTORE="" KNOB_REBUILD_RESTORE_LINE=""
  KNOB_REBUILD_SYNC="" KNOB_REBUILD_SYNC_LINE=""
  KNOB_REBUILD_GATE_CLOSE="" KNOB_REBUILD_GATE_CLOSE_LINE=""
  KNOB_REBUILD_GATE_OPEN="" KNOB_REBUILD_GATE_OPEN_LINE=""
  KNOB_REBUILD_LEAVES="" KNOB_REBUILD_LEAVES_LINE=""
  KNOB_REBUILD_CHECK=() KNOB_REBUILD_UNIT=() KNOB_REBUILD_SECRET=() KNOB_REBUILD_STEP=()
  KNOB_REPORT_VM="" KNOB_REPORT_URL="" KNOB_REPORT_KEY="" KNOB_REPORT_AT="" KNOB_REPORT_LINE=""
  KNOB_DUE_MONITOR="" KNOB_DUE_KEY="" KNOB_DUE_URL="" KNOB_DUE_LINE=""
  KNOB_REPORT_ONLY=0 KNOB_REPORT_ONLY_WHY=()
  # Parsed records: one entry per valid directive line, in file order.
  _KP_LINE=() _KP_SEC=() _KP_DIR=() _KP_KEY=() _KP_VAL=()
  # Sections: header glob, header line, exact (no * or ?), and rank for this host.
  _KS_GLOB=() _KS_LINE=() _KS_EXACT=() _KS_RANK=()
  _KNOB_MALFORMED=0 _KNOB_AMBIGUOUS=0
  # Dated windows' lines whose reason a '#' cut, reported only where the
  # line applies to the host, as past-window is (#656, CR 2518).
  _KNOB_CUT_LINES=" "
}

_knob_finding() {  # <line-or-empty> <kind> <message>
  KNOB_FINDING+=("$1$KNOB_US$2$KNOB_US$3")
}

_knob_malformed() {  # <line> <message>
  _KNOB_MALFORMED=1
  _knob_finding "$1" malformed "$2"
}

_knob_trim() {  # <text> -> _KR
  local re='^[[:space:]]*(.*[^[:space:]])[[:space:]]*$'
  if [[ $1 =~ $re ]]; then _KR=${BASH_REMATCH[1]}; else _KR=""; fi
}

# A unit as systemd reads its name: x is x.service, as _probe-lib.sh's
# unit_name has it, which read-knob.sh doesn't source.
_knob_unit_name() {  # <unit> -> _KR
  case $1 in *.*) _KR=$1 ;; *) _KR=$1.service ;; esac
}

_knob_is_time_range() {  # <HH:MM-HH:MM> -> _KT_START _KT_END _KT_WRAPS; 1 if not one
  local re='^(([01][0-9]|2[0-3]):[0-5][0-9])-(([01][0-9]|2[0-3]):[0-5][0-9])$'
  [[ $1 =~ $re ]] || return 1
  _KT_START=${BASH_REMATCH[1]} _KT_END=${BASH_REMATCH[3]}
  # A range ending where it starts is either empty or a whole day. Neither
  # reading is safe to guess, so it's malformed rather than silently one.
  [ "$_KT_START" != "$_KT_END" ] || return 1
  if [[ $_KT_END < $_KT_START ]]; then _KT_WRAPS=1; else _KT_WRAPS=0; fi
}

_knob_is_weekday() {
  case $1 in Mon | Tue | Wed | Thu | Fri | Sat | Sun) return 0 ;; esac
  return 1
}

_knob_is_repo() {
  local re='^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$'
  [[ $1 =~ $re ]]
}

_knob_is_host() {
  local re='^[A-Za-z0-9][A-Za-z0-9._-]*$'
  [[ $1 =~ $re ]]
}

_knob_is_date() {
  local re='^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
  [[ $1 =~ $re ]]
}

# A date on the calendar, from 1970 on: one a window can open on (#421).
_knob_is_day() {
  local _kd _km
  _knob_is_date "$1" || return 1
  [ "$((10#${1:0:4}))" -ge 1970 ] || return 1
  knob_epoch_day _kd "$1"
  knob_mday _km "$_kd"
  [ "$_km" -eq "$((10#${1:8:2}))" ]
}

# Days since 1970-01-01 of a YYYY-MM-DD, by the proleptic Gregorian calendar
# (Hinnant's days_from_civil), in shell arithmetic: BSD and GNU date parse a
# date with different flags. A day that isn't on the calendar, such as the
# 31st of April, counts on into the next month.
knob_epoch_day() {  # <var> <YYYY-MM-DD>
  local _y=$((10#${2:0:4})) _m=$((10#${2:5:2})) _d=$((10#${2:8:2})) _e _yoe _mp _doe
  if [ "$_m" -gt 2 ]; then _mp=$((_m - 3)); else _mp=$((_m + 9)) _y=$((_y - 1)); fi
  _e=$((_y / 400))
  _yoe=$((_y - _e * 400))
  _doe=$((_yoe * 365 + _yoe / 4 - _yoe / 100 + (153 * _mp + 2) / 5 + _d - 1))
  printf -v "$1" '%s' "$((_e * 146097 + _doe - 719468))"
}

# The day of the month of a day since 1970-01-01 (Hinnant's civil_from_days).
knob_mday() {  # <var> <days since 1970-01-01, not negative>
  local _z=$(($2 + 719468)) _e _doe _yoe _doy
  _e=$((_z / 146097))
  _doe=$((_z - _e * 146097))
  _yoe=$(((_doe - _doe / 1460 + _doe / 36524 - _doe / 146096) / 365))
  _doy=$((_doe - (365 * _yoe + _yoe / 4 - _yoe / 100)))
  printf -v "$1" '%s' "$((_doy - (153 * ((5 * _doy + 2) / 153) + 2) / 5 + 1))"
}

_knob_record() {  # <line> <sec> <dir> <key> <val>
  _KP_LINE+=("$1") _KP_SEC+=("$2") _KP_DIR+=("$3") _KP_KEY+=("$4") _KP_VAL+=("$5")
}

# Validates one directive line and records it, or reports it malformed.
_knob_directive() {  # <line> <sec> <text>
  local n=$1 sec=$2 s=$3 dir rest u=$KNOB_US
  local -a tok=()
  dir=${s%%[[:space:]]*}
  _knob_trim "${s#"$dir"}"
  rest=$_KR
  [ -z "$rest" ] || read -r -a tok <<<"$rest"
  local nt=${#tok[@]}
  case $dir in
    class)
      case "$nt:${tok[0]:-}" in
        1:production | 1:staging | 1:dev | 1:ephemeral)
          _knob_record "$n" "$sec" class "" "${tok[0]}" ;;
        *) _knob_malformed "$n" "class takes one of production, staging, dev, ephemeral" ;;
      esac ;;
    posture)
      case "$nt:${tok[0]:-}" in
        1:automatic | 1:scheduled) _knob_record "$n" "$sec" posture "" "${tok[0]}" ;;
        *) _knob_malformed "$n" "posture takes automatic or scheduled" ;;
      esac ;;
    cadence)
      case "$nt:${tok[0]:-}" in
        1:weekly | 1:monthly) _knob_record "$n" "$sec" cadence "" "${tok[0]}" ;;
        *) _knob_malformed "$n" "cadence takes weekly or monthly" ;;
      esac ;;
    bulk-factor)
      # #556: a number from 1 to 99.99, at most two decimals. Below 1
      # would budget the bulk less than its own dry run took, which is
      # what a held step gets; 0.35 is more likely 3.5 mistyped than meant.
      # Two digits each side keep apply.sh's integer arithmetic in range.
      local bre='^[1-9][0-9]?([.][0-9][0-9]?)?$'
      if [ "$nt" -eq 1 ] && [[ ${tok[0]} =~ $bre ]]; then
        _knob_record "$n" "$sec" bulk-factor "" "${tok[0]}"
      else
        _knob_malformed "$n" "bulk-factor takes one number from 1 to 99.99, with at most two decimals"
      fi ;;
    phasing)
      case "$nt:${tok[0]:-}" in
        1:respect | 1:ignore) _knob_record "$n" "$sec" phasing "" "${tok[0]}" ;;
        *) _knob_malformed "$n" "phasing takes respect or ignore" ;;
      esac ;;
    window)
      # #421: a weekday, that weekday in one week of the month (Sun#2 is the
      # 2nd Sunday: the 8th to the 14th), or a date, which alone may carry
      # a reason. A dated line is recorded apart: no scope's list replaces it.
      local wre='^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)(#([1-5]))?$' wd="" wn="" wdate="" wdir=window wday
      local -a wnames=(Thu Fri Sat Sun Mon Tue Wed)
      if [[ ${tok[0]:-} =~ $wre ]]; then
        wd=${BASH_REMATCH[1]} wn=${BASH_REMATCH[3]}
      elif _knob_is_day "${tok[0]:-}"; then
        wdate=${tok[0]} wdir=window-dated
        knob_epoch_day wday "$wdate"
        wd=${wnames[$((wday % 7))]}
      fi
      if [ -n "$wd" ] && [ "$nt" -ge 2 ] && { [ "$nt" -eq 2 ] || [ -n "$wdate" ]; } &&
        _knob_is_time_range "${tok[1]}"; then
        _knob_record "$n" "$sec" "$wdir" "" "$wd$u$_KT_START$u$_KT_END$u$_KT_WRAPS$u$n$u$wn$u$wdate$u${tok[*]:2}"
        # #656: '#113' after the range, or part-way through the reason, opens
        # a comment, so the run's record of why it ran loses that much with
        # nothing to say so. '# text' and '##' are comments written as one.
        case ${wdate:+$_KNOB_CUT} in
          "##"*) ;;
          "#"[![:space:]]*) _KNOB_CUT_LINES="$_KNOB_CUT_LINES$n " ;;
        esac
      else
        _knob_malformed "$n" "window takes <weekday> <HH:MM-HH:MM>, <weekday>#<week of the month, 1 to 5> <HH:MM-HH:MM>, or <YYYY-MM-DD> <HH:MM-HH:MM> [<reason>], with a weekday Mon to Sun, a date on the calendar, and an end that differs from the start"
      fi ;;
    quiet)
      local qre='^\*:([0-5][0-9])-\*:([0-5][0-9])$' qa qb qh qe
      if { [ "$nt" -eq 1 ] || { [ "$nt" -eq 2 ] && _knob_is_weekday "${tok[1]}"; }; } &&
        _knob_is_time_range "${tok[0]}"; then
        _knob_record "$n" "$sec" quiet "" "${tok[1]:-}$u$_KT_START$u$_KT_END$u$_KT_WRAPS"
      elif { [ "$nt" -eq 1 ] || { [ "$nt" -eq 2 ] && _knob_is_weekday "${tok[1]}"; }; } &&
        [[ ${tok[0]} =~ $qre ]] && [ "${BASH_REMATCH[1]}" != "${BASH_REMATCH[2]}" ]; then
        # #384: every hour's range, as an hourly backup needs: one record
        # per hour, so a span is held to each as to a line of its own. An
        # end before the start runs into the next hour.
        qa=${BASH_REMATCH[1]} qb=${BASH_REMATCH[2]}
        for qh in 00 01 02 03 04 05 06 07 08 09 10 11 12 13 14 15 16 17 18 19 20 21 22 23; do
          qe=$qh
          if [[ $qb < $qa ]]; then qe=$(printf '%02d' $(((10#$qh + 1) % 24))); fi
          _knob_is_time_range "$qh:$qa-$qe:$qb"
          _knob_record "$n" "$sec" quiet "" "${tok[1]:-}$u$_KT_START$u$_KT_END$u$_KT_WRAPS"
        done
      else
        _knob_malformed "$n" "quiet takes <HH:MM-HH:MM> [<weekday>], or *:MM-*:MM for every hour, with an end that differs from the start"
      fi ;;
    inflight | health | recovery)
      if [ -n "$rest" ]; then
        _knob_record "$n" "$sec" "$dir" "" "$rest"
      else
        _knob_malformed "$n" "$dir takes a command"
      fi ;;
    # #384: a unit a data store needs up first, as broker's Redis needs
    # tailscaled for the address it binds.
    depends)
      if [ "$nt" -eq 2 ]; then
        _knob_record "$n" "$sec" depends "" "${tok[0]}$u${tok[1]}"
      else
        _knob_malformed "$n" "depends takes <datastore unit> <unit it needs up first>"
      fi ;;
    restarter | service)
      if [ "$nt" -eq 1 ]; then
        _knob_record "$n" "$sec" "$dir" "" "${tok[0]}"
      else
        _knob_malformed "$n" "$dir takes one unit"
      fi ;;
    # A backup regime names what it covers: unbound, it would stand in for
    # every datastore's dump, one it never copies included (CR 194). A
    # Postgres unit may carry the databases it takes, as <unit>:<db>,<db>
    # (#480), split at the first colon.
    # object=<ERE> names the object a run wrote off the node, from its own
    # log: one capture group, at most one a line (#785). It's taken off
    # before the covers, whose shape an ERE's ':' or ',' would fail.
    backup)
      local cover ok=1 obj="" objs=0 rc ng
      local -a bcov=()
      [ "$nt" -ge 2 ] || ok=0
      for cover in "${tok[@]:1}"; do
        case $cover in
          object=*) obj=${cover#object=} objs=$((objs + 1)) ;;
          *)
            bcov+=("$cover")
            [[ $cover =~ ^[^:,]+(:[^:,]+(,[^:,]+)*)?$ ]] || ok=0 ;;
        esac
      done
      [ "${#bcov[@]}" -gt 0 ] || ok=0
      if [ "$ok" -eq 1 ] && [ "$objs" -gt 0 ]; then
        # Matching "" against <ERE>|^ succeeds unless the ERE doesn't
        # compile, as a group around it can hide (CR 4668: ")("). Then
        # (<ERE>)? always matches: BASH_REMATCH holds its groups, plus two.
        rc=0 ng=0
        if [ -n "$obj" ]; then [[ "" =~ $obj|^ ]] || rc=2; fi
        if [ "$rc" -eq 0 ] && [ -n "$obj" ]; then [[ "" =~ ($obj)? ]] || rc=2; fi
        [ "$rc" -ne 0 ] || [ -z "$obj" ] || ng=$((${#BASH_REMATCH[@]} - 2))
        if [ "$objs" -gt 1 ] || [ "$ng" -ne 1 ]; then
          _knob_malformed "$n" "backup's object= takes one extended regular expression, once a line, with one capture group: the object's name"
          return 0
        fi
      fi
      if [ "$ok" -eq 1 ]; then
        _knob_record "$n" "$sec" backup "" "${tok[0]}$u${bcov[*]}$u$obj"
      else
        _knob_malformed "$n" "backup takes <unit> and each datastore unit it covers, as datastore lines name them, or <datastore unit>:<database>,... for the databases it takes of a Postgres one"
      fi ;;
    caller)
      if [ "$nt" -eq 1 ] && _knob_is_repo "${tok[0]}"; then
        _knob_record "$n" "$sec" caller "" "${tok[0]}"
      else
        _knob_malformed "$n" "caller takes one repo, as owner/name"
      fi ;;
    datastore)
      if [ "$nt" -ge 3 ] && [ "${tok[0]}" = postgres ]; then
        # One record per database, keyed by unit and database, so two lines
        # naming the same cluster add up instead of one replacing the other.
        local db
        for db in "${tok[@]:2}"; do
          _knob_record "$n" "$sec" datastore "${tok[1]} $db" "postgres$u${tok[1]}$u$db"
        done
      elif [ "$nt" -eq 2 ] && [ "${tok[0]}" = redis ]; then
        _knob_record "$n" "$sec" datastore "${tok[1]}" "redis$u${tok[1]}$u"
      elif [ "$nt" -eq 4 ] && [ "${tok[0]}" = redis ] \
        && [[ ${tok[2]} =~ ^[A-Za-z0-9][A-Za-z0-9_.@-]*$ ]] \
        && case ${tok[3]} in /*) true ;; *) false ;; esac; then
        # #379: the ACL user the scripts log in as, where a command needs a
        # login, and the root-only file, or systemd-creds credential, that
        # holds its password.
        _knob_record "$n" "$sec" datastore "${tok[1]}" "redis$u${tok[1]}$u${tok[2]} ${tok[3]}"
      elif [ "$nt" -eq 5 ] && [ "${tok[0]}" = qdrant ] \
        && [[ ${tok[2]} =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] \
        && [[ ${tok[3]} =~ ^https?://[^/]+ ]] \
        && case ${tok[4]} in - | /*) true ;; *) false ;; esac; then
        # #367: the container its snapshot is copied out of, the API's base
        # as its certificate names it, and a root-only key file, or - .
        # A key goes over plain http only to this host, as SocratiCode's
        # own rule has it (CR 217).
        local qhost=${tok[3]#*://}
        qhost=${qhost%%/*}
        case $qhost in
          \[*) qhost=${qhost%%]*}] ;;
          *) qhost=${qhost%:*} ;;
        esac
        # Loopback by address, never by a name that starts 127. (CR 225).
        local loop='^(localhost|\[::1\]|127(\.[0-9]{1,3}){3})$'
        if [ "${tok[4]}" != - ] && [[ ${tok[3]} == http://* ]] && ! [[ $qhost =~ $loop ]]; then
          _knob_malformed "$n" "datastore qdrant would send its API key over plain http to another host: use https://, as its certificate names it, or this host's own address (127.0.0.1, localhost, [::1])"
        else
          # The scripts append /collections and /snapshots to it (CR 220).
          _knob_record "$n" "$sec" datastore "${tok[1]}" "qdrant$u${tok[1]}$u${tok[2]} ${tok[3]%/} ${tok[4]}"
        fi
      else
        _knob_malformed "$n" "datastore takes postgres <unit> <database>..., redis <unit> [<ACL user> <key-file, an absolute path>], or qdrant <unit> <container> <http(s)://url> <key-file, an absolute path, or ->"
      fi ;;
    hold)
      # No tok[-1]: bash 3.2 rejects a negative subscript.
      local step="" sre='^[a-z0-9][a-z0-9-]*$'
      [ "$nt" -lt 2 ] || step=${tok[$((nt - 1))]}
      if [ -n "$step" ] && [[ $step =~ $sre ]]; then
        local globs=("${tok[@]:0:$((nt - 1))}")
        _knob_record "$n" "$sec" hold "$step" "$step$u${globs[*]}"
      else
        _knob_malformed "$n" "hold takes <package-glob>... <step>, with a step name of lowercase letters, digits and hyphens"
      fi ;;
    owner)
      if [ "$nt" -eq 2 ] && { _knob_is_repo "${tok[1]}" || [ "${tok[1]}" = self ] || [ "${tok[1]}" = image ]; }; then
        _knob_record "$n" "$sec" owner "${tok[0]}" "${tok[0]}$u${tok[1]}"
      else
        _knob_malformed "$n" "owner takes <component-glob> <repo>, the repo as owner/name, self or image"
      fi ;;
    image-owner)
      if [ "$nt" -eq 1 ] && _knob_is_repo "${tok[0]}"; then
        _knob_record "$n" "$sec" image-owner "" "${tok[0]}"
      else
        _knob_malformed "$n" "image-owner takes one repo, as owner/name"
      fi ;;
    origin)
      local o=${tok[0]:-} pol=${tok[1]:-}
      if [ "$nt" -eq 2 ] && [ "$pol" = follow ]; then
        _knob_record "$n" "$sec" origin "$o" "$o${u}follow$u"
      elif [ "$nt" -eq 3 ] && [ "$pol" = pin ]; then
        _knob_record "$n" "$sec" origin "$o" "$o${u}pin$u${tok[2]}"
      elif [ "$nt" -ge 3 ] && [ "$pol" = hold ]; then
        _knob_record "$n" "$sec" origin "$o" "$o${u}hold$u${tok[*]:2}"
      else
        _knob_malformed "$n" "origin takes <origin> follow, <origin> pin <version>, or <origin> hold <reason>"
      fi ;;
    exception)
      if [ "$nt" -ge 3 ] && _knob_is_date "${tok[1]}"; then
        _knob_record "$n" "$sec" exception "${tok[0]}" "${tok[0]}$u${tok[1]}$u${tok[*]:2}"
      else
        _knob_malformed "$n" "exception takes <what> <review-by YYYY-MM-DD> <reason>"
      fi ;;
    # #673: the owner's standing approval of one lane, within its limits.
    standing)
      local sl=${tok[0]:-} si=1 snr=0 snd=0 snh=0 sdr=0 sol=0 sok=1
      local slre='^origin:[A-Za-z0-9][A-Za-z0-9._-]*$'
      case $sl in
        security | maintenance) ;;
        *) [[ $sl =~ $slre ]] || sok=0 ;;
      esac
      while [ "$si" -lt "$nt" ]; do
        case ${tok[$si]} in
          no-reboot) snr=1 ;;
          no-datastore) snd=1 ;;
          no-held) snh=1 ;;
          defer-reboot) sdr=1 ;;
          offnode-log) sol=1 ;;
          *) break ;;
        esac
        si=$((si + 1))
      done
      # A limit after the date would read as reason, so the line would
      # approve more than the owner wrote (CR 2534).
      local sw
      for sw in "${tok[@]:$((si + 1))}"; do
        case $sw in no-reboot | no-datastore | no-held | defer-reboot | offnode-log) sok=0 ;; esac
      done
      # #627: no-reboot refuses the bulk a reboot would follow, defer-reboot
      # runs it and leaves the reboot owed. A line can't say both.
      [ "$snr$sdr" != 11 ] || sok=0
      if [ "$sok" -eq 1 ] && [ "$nt" -ge $((si + 2)) ] && _knob_is_date "${tok[$si]}"; then
        _knob_record "$n" "$sec" standing "$sl" "$sl$u$snr$u$snd$u$snh$u$sdr$u$sol$u${tok[$si]}$u${tok[*]:$((si + 1))}"
      else
        _knob_malformed "$n" "standing takes <lane: security, maintenance or origin:<origin>> [no-reboot] [no-datastore] [no-held] [defer-reboot] [offnode-log] <review-by YYYY-MM-DD> <reason>, each limit before the date and none in the reason, and never both no-reboot and defer-reboot"
      fi ;;
    # #673: how the host is rebuilt onto a new VM, for an executor to run.
    # The commands take the rest of the line, as health's does.
    rebuild-image)
      if [ "$nt" -eq 1 ]; then
        _knob_record "$n" "$sec" rebuild-image "" "${tok[0]}"
      else
        _knob_malformed "$n" "rebuild-image takes one image family"
      fi ;;
    rebuild-install | rebuild-restore | rebuild-check | rebuild-sync | rebuild-gate-close | rebuild-gate-open)
      if [ -n "$rest" ]; then
        _knob_record "$n" "$sec" "$dir" "" "$rest"
      else
        _knob_malformed "$n" "$dir takes a command"
      fi ;;
    rebuild-leaves)
      if [ -n "$rest" ]; then
        _knob_record "$n" "$sec" rebuild-leaves "" "$rest"
      else
        _knob_malformed "$n" "rebuild-leaves takes what the last backup leaves out, or none"
      fi ;;
    rebuild-unit)
      if [ "$nt" -eq 1 ]; then
        _knob_record "$n" "$sec" rebuild-unit "" "${tok[0]}"
      else
        _knob_malformed "$n" "rebuild-unit takes one unit"
      fi ;;
    rebuild-secret)
      if [ "$nt" -eq 1 ]; then
        _knob_record "$n" "$sec" rebuild-secret "" "${tok[0]}"
      else
        _knob_malformed "$n" "rebuild-secret takes one path"
      fi ;;
    # A step a dependent runs when <host> is rebuilt, and its undo, paired
    # by host and name.
    rebuild-step | rebuild-undo)
      local rsre='^[a-z0-9][a-z0-9-]*$' rcmd
      # Each fault named as itself (CR 2540).
      if [ "$nt" -lt 3 ]; then
        _knob_malformed "$n" "$dir takes <host> <name> <command>"
      elif ! _knob_is_host "${tok[0]}"; then
        _knob_malformed "$n" "$dir's <host> is one host's name, the host it steps around: letters, digits, '.', '-' and '_', and no glob"
      elif ! [[ ${tok[1]} =~ $rsre ]]; then
        _knob_malformed "$n" "$dir's <name> is lowercase letters, digits and hyphens"
      else
        _knob_trim "${rest#"${tok[0]}"}"
        _knob_trim "${_KR#"${tok[1]}"}"
        rcmd=$_KR
        _knob_record "$n" "$sec" "$dir" "${tok[0]} ${tok[1]}" "${tok[0]}$u${tok[1]}$u$rcmd"
      fi ;;
    # #486: where the host's daily report goes. The key file is a path, as a
    # rebuild-secret's is: no script here reads it but the report's unit,
    # through LoadCredential=. No message echoes a value: a URL may be
    # private.
    report)
      local rvre='^[a-z0-9][a-z0-9-]{0,62}$'
      local rure='^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$'
      if [ "$nt" -ne 3 ] && [ "$nt" -ne 5 ]; then
        _knob_malformed "$n" "report takes <vm> <url> <key-file> [at HH:MM]"
      elif [ "$nt" -eq 5 ] && { [ "${tok[3]}" != at ] || ! [[ ${tok[4]} =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]]; }; then
        _knob_malformed "$n" "report's schedule is at HH:MM, a UTC time from 00:00 to 23:59"
      elif ! [[ ${tok[0]} =~ $rvre ]]; then
        _knob_malformed "$n" "report's <vm> is the VM's name: lowercase letters, digits and hyphens, at most 63, never a glob"
      elif ! [[ ${tok[1]} =~ $rure ]]; then
        _knob_malformed "$n" "report's <url> is http:// or https://, a host, and an optional port and path, with no user, query or fragment"
      else
        case ${tok[2]} in
          /*) _knob_record "$n" "$sec" report "" "${tok[0]}$u${tok[1]}$u${tok[2]}$u${tok[4]-}" ;;
          *) _knob_malformed "$n" "report's <key-file> is an absolute path, from /" ;;
        esac
      fi ;;
    # #625: the hourly patch-due check's co-status monitor, and optionally
    # its key file and co-status's base, told apart by their shapes. No
    # message echoes a value, as report's doesn't.
    patch-due)
      local pmre='^[0-9A-HJKMNP-TV-Z]{26}$' pk="" pu="" pt pbad=""
      local pure='^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$'
      if [ "$nt" -lt 1 ] || [ "$nt" -gt 3 ]; then
        _knob_malformed "$n" "patch-due takes <monitor-id> [<key-file>] [<url>]"
      elif ! [[ ${tok[0]} =~ $pmre ]]; then
        _knob_malformed "$n" "patch-due's <monitor-id> is a co-status monitor's ULID: 26 characters, digits and upper-case letters but I, L, O and U"
      else
        for pt in "${tok[@]:1}"; do
          case $pt in
            /*)
              if [ -n "$pk" ]; then pbad="patch-due takes one <key-file>"; else pk=$pt; fi ;;
            http://* | https://*)
              if [ -n "$pu" ]; then
                pbad="patch-due takes one <url>"
              elif ! [[ $pt =~ $pure ]]; then
                pbad="patch-due's <url> is http:// or https://, a host, and an optional port and path, with no user, query or fragment"
              else
                pu=$pt
              fi ;;
            *) pbad="patch-due's <key-file> is an absolute path, from /, and its <url> starts http:// or https://" ;;
          esac
        done
        if [ -n "$pbad" ]; then
          _knob_malformed "$n" "$pbad"
        else
          _knob_record "$n" "$sec" patch-due "" "${tok[0]}$u$pk$u$pu"
        fi
      fi ;;
    records)
      if [ "$nt" -eq 1 ]; then
        _knob_record "$n" "$sec" records "" "${tok[0]}"
      else
        _knob_malformed "$n" "records takes one path or repo"
      fi ;;
    *) _knob_malformed "$n" "unknown directive" ;;
  esac
}

_knob_parse_file() {  # <the file to read>
  local n=0 sec=-1 line s t j glob hre _KNOB_CUT=""
  hre='^\[host[[:space:]]+([^][:space:]]+)[[:space:]]*\]$'
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    line=${line%$'\r'}
    # Checked on the raw line, before the comment is cut: a control character
    # in a comment is as unrepresentable in a record as one anywhere else.
    t=${line//$'\t'/ }
    case $t in *[[:cntrl:]]*)
      _knob_malformed "$n" "the line holds a control character"
      continue ;;
    esac
    # '#' opens a comment only at the start of a line or after whitespace, so
    # a command can hold a URL fragment. %% cuts from the first such '#'.
    s=" $line"
    s=${s%%[[:space:]]#*}
    # What was cut, from its '#', for a dated window's reason (#656).
    _knob_trim "${line:$((${#s} - 1))}"
    _KNOB_CUT=$_KR
    _knob_trim "$s"
    s=$_KR
    [ -n "$s" ] || continue
    case $s in
      "["*)
        if [[ $s =~ $hre ]] && [[ ${BASH_REMATCH[1]} != *"["* ]]; then
          glob=${BASH_REMATCH[1]}
          sec=-1
          for j in ${_KS_GLOB[@]+"${!_KS_GLOB[@]}"}; do
            if [ "${_KS_GLOB[$j]}" = "$glob" ]; then
              sec=$j
              _knob_finding "$n" duplicate-section \
                "[host $glob] also opens at line ${_KS_LINE[$j]}; their lines are read as one section"
              break
            fi
          done
          if [ "$sec" -eq -1 ]; then
            sec=${#_KS_GLOB[@]}
            _KS_GLOB+=("$glob") _KS_LINE+=("$n") _KS_RANK+=(-1)
            case $glob in *[*?]*) _KS_EXACT+=(0) ;; *) _KS_EXACT+=(1) ;; esac
          fi
        else
          # The lines that follow can't be placed, so they're dropped with it
          # rather than read as global.
          _knob_malformed "$n" "a section header is [host <glob>], the glob using only * and ?"
          sec=-2
        fi ;;
      *)
        if [ "$sec" -eq -2 ]; then
          _knob_malformed "$n" "under a malformed section header, so it applies to no host"
        else
          _knob_directive "$n" "$sec" "$s"
        fi ;;
    esac
  done <"$1"
}

# Which sections apply to this host, and at what rank. Globs apply from the
# least specific to the most, so [host co-worker-*] refines [host co-*]. Two
# matching globs equally specific are a tie: neither applies, and the host is
# report-only.
_knob_match_sections() {
  local j k spec lines tied
  local -a matched=() specs=()
  for j in ${_KS_GLOB[@]+"${!_KS_GLOB[@]}"}; do
    if [ "${_KS_EXACT[$j]}" -eq 1 ]; then
      [ "${_KS_GLOB[$j]}" != "$KNOB_HOST" ] || _KS_RANK[j]=$KNOB_RANK_EXACT
    else
      # Unquoted on purpose: the header is a glob, matched as a pattern.
      # shellcheck disable=SC2053
      if [[ $KNOB_HOST == ${_KS_GLOB[$j]} ]]; then
        spec=${_KS_GLOB[$j]//[*?]/}
        _KS_RANK[j]=$((KNOB_RANK_GLOB + ${#spec}))
        matched+=("$j") specs+=("${#spec}")
      fi
    fi
  done
  for j in ${matched[@]+"${!matched[@]}"}; do
    tied=0 lines=""
    for k in "${!matched[@]}"; do
      [ "${specs[$k]}" = "${specs[$j]}" ] || continue
      lines="$lines, [host ${_KS_GLOB[${matched[$k]}]}] (line ${_KS_LINE[${matched[$k]}]})"
      [ "$k" -eq "$j" ] || tied=1
    done
    [ "$tied" -eq 1 ] || continue
    _KNOB_AMBIGUOUS=1
    _KS_RANK[${matched[$j]}]=-1
    # Reported once, by the first section of the tie.
    for k in "${!matched[@]}"; do
      [ "${specs[$k]}" = "${specs[$j]}" ] || continue
      [ "$k" -lt "$j" ] && continue 2
      break
    done
    _knob_finding "" ambiguous-sections \
      "$KNOB_HOST matches glob sections that are equally specific: ${lines#, }. None of them applies until one is narrowed or an exact section is added"
  done
  # Applied sections, least specific first, as they layer. Ordered in bash: a
  # sort inside a for word list can fail, and no errexit would see it.
  local best
  local -a left=()
  for j in ${_KS_GLOB[@]+"${!_KS_GLOB[@]}"}; do
    [ "${_KS_RANK[$j]}" -le 0 ] || left+=("$j")
  done
  while [ "${#left[@]}" -gt 0 ]; do
    best=0
    for k in "${!left[@]}"; do
      [ "${_KS_RANK[${left[$k]}]}" -ge "${_KS_RANK[${left[$best]}]}" ] || best=$k
    done
    KNOB_SECTIONS+=("${_KS_GLOB[${left[$best]}]}")
    unset "left[$best]"
    left=(${left[@]+"${left[@]}"})
  done
}

_knob_rank_of() {  # <record index> -> _KR (-1 when it doesn't apply to this host)
  local sec=${_KP_SEC[$1]}
  if [ "$sec" -eq -1 ]; then _KR=$KNOB_RANK_GLOBAL; else _KR=${_KS_RANK[$sec]}; fi
}

# The records of one directive that win for this host, in file order -> _KSEL.
#   keyed: per key, the highest rank wins; a repeat at that rank is a finding,
#          and the later line wins.
#   list:  the highest rank that declares the directive replaces the others.
_knob_select() {  # <directive> <keyed|list>
  local dir=$1 mode=$2 i k ri rk top=-1 beaten by
  _KSEL=()
  for i in ${_KP_DIR[@]+"${!_KP_DIR[@]}"}; do
    [ "${_KP_DIR[$i]}" = "$dir" ] || continue
    _knob_rank_of "$i"; ri=$_KR
    [ "$ri" -gt 0 ] || continue
    if [ "$mode" = list ]; then
      [ "$ri" -le "$top" ] || top=$ri
      continue
    fi
    beaten=0 by=""
    for k in "${!_KP_DIR[@]}"; do
      if [ "$k" = "$i" ] || [ "${_KP_DIR[$k]}" != "$dir" ] || [ "${_KP_KEY[$k]}" != "${_KP_KEY[$i]}" ]; then
        continue
      fi
      _knob_rank_of "$k"; rk=$_KR
      [ "$rk" -gt 0 ] || continue
      if [ "$rk" -gt "$ri" ]; then beaten=1; by=""; break; fi
      if [ "$rk" -eq "$ri" ] && [ "$k" -gt "$i" ]; then beaten=1; by=${_KP_LINE[$k]}; fi
    done
    if [ "$beaten" -eq 0 ]; then
      _KSEL+=("$i")
    elif [ -n "$by" ]; then
      _knob_finding "${_KP_LINE[$i]}" repeated \
        "$dir${_KP_KEY[$i]:+ ${_KP_KEY[$i]}} is set again at the same precedence; line $by wins"
    fi
  done
  if [ "$mode" = list ] && [ "$top" -gt 0 ]; then
    for i in "${!_KP_DIR[@]}"; do
      [ "${_KP_DIR[$i]}" = "$dir" ] || continue
      _knob_rank_of "$i"
      [ "$_KR" -ne "$top" ] || _KSEL+=("$i")
    done
  fi
}

_knob_resolve() {
  local i k d u=$KNOB_US step val next
  local -a f=()

  _knob_select class keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_CLASS=${_KP_VAL[$i]} KNOB_CLASS_LINE=${_KP_LINE[$i]}; done
  _knob_select posture keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_POSTURE=${_KP_VAL[$i]} KNOB_POSTURE_LINE=${_KP_LINE[$i]}; done
  _knob_select cadence keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_CADENCE=${_KP_VAL[$i]} KNOB_CADENCE_LINE=${_KP_LINE[$i]}; done
  _knob_select bulk-factor keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_BULK_FACTOR=${_KP_VAL[$i]} KNOB_BULK_FACTOR_LINE=${_KP_LINE[$i]}; done
  _knob_select phasing keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_PHASING=${_KP_VAL[$i]} KNOB_PHASING_LINE=${_KP_LINE[$i]}; done
  _knob_select image-owner keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_IMAGE_OWNER=${_KP_VAL[$i]} KNOB_IMAGE_OWNER_LINE=${_KP_LINE[$i]}; done
  _knob_select records keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_RECORDS=${_KP_VAL[$i]} KNOB_RECORDS_LINE=${_KP_LINE[$i]}; done

  # Windows: the recurring lines are a list, replaced whole by the most
  # specific scope that declares one; every dated line that applies to the
  # host is added, wherever it sits (#421). In file order.
  local wtoday wdd
  local -a wsel=()
  _knob_select window list
  wsel=(${_KSEL[@]+"${_KSEL[@]}"})
  knob_epoch_day wtoday "$KNOB_TODAY"
  for i in ${_KP_DIR[@]+"${!_KP_DIR[@]}"}; do
    case ${_KP_DIR[$i]} in
      window)
        for k in ${wsel[@]+"${wsel[@]}"}; do
          [ "$k" != "$i" ] || KNOB_WINDOW+=("${_KP_VAL[$i]}${u}0")
        done ;;
      window-dated)
        _knob_rank_of "$i"
        [ "$_KR" -gt 0 ] || continue
        IFS=$u read -r -a f <<<"${_KP_VAL[$i]}"
        case $_KNOB_CUT_LINES in *" ${f[4]} "*)
          _knob_finding "${f[4]}" window-reason-cut \
            "window ${f[6]} ${f[1]}-${f[2]}: its reason stops at a '#' that starts a word, which opens a comment, so the reason drops what follows. Name an issue as <repo>#N, which holds its '#' inside a word" ;;
        esac
        knob_epoch_day wdd "${f[6]}"
        # Passed once the day it closes on has: the day itself still counts.
        if [ "$wtoday" -gt "$((wdd + f[3]))" ]; then
          KNOB_WINDOW+=("${_KP_VAL[$i]}${u}1")
          _knob_finding "${f[4]}" past-window \
            "window ${f[6]} ${f[1]}-${f[2]} has passed; remove the line, which git history keeps"
        else
          KNOB_WINDOW+=("${_KP_VAL[$i]}${u}0")
        fi ;;
    esac
  done

  for d in quiet inflight health recovery restarter service backup caller depends; do
    _knob_select "$d" list
    for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
      val="${_KP_VAL[$i]}$u${_KP_LINE[$i]}"
      case $d in
        quiet) KNOB_QUIET+=("$val") ;;
        inflight) KNOB_INFLIGHT+=("$val") ;;
        health) KNOB_HEALTH+=("$val") ;;
        recovery) KNOB_RECOVERY+=("$val") ;;
        restarter) KNOB_RESTARTER+=("$val") ;;
        service) KNOB_SERVICE+=("$val") ;;
        # The line before the object pattern, where backup_covers reads it.
        backup) KNOB_BACKUP+=("${_KP_VAL[$i]%"$u"*}$u${_KP_LINE[$i]}$u${_KP_VAL[$i]##*"$u"}") ;;
        caller) KNOB_CALLER+=("$val") ;;
        depends) KNOB_DEPENDS+=("$val") ;;
      esac
    done
  done

  # Datastores: the winning records are one per unit and database, grouped
  # back into one entry per unit, with the line that first names it.
  local -a du=() de=() dd=() dl=()
  local found
  _knob_select datastore keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
    IFS=$u read -r -a f <<<"${_KP_VAL[$i]}"
    found=-1
    for k in ${du[@]+"${!du[@]}"}; do
      if [ "${du[$k]}" = "${f[1]}" ]; then found=$k; break; fi
    done
    if [ "$found" -eq -1 ]; then
      du+=("${f[1]}") de+=("${f[0]}") dd+=("${f[2]:-}") dl+=("${_KP_LINE[$i]}")
    elif [ -n "${f[2]:-}" ]; then
      dd[found]="${dd[$found]:+${dd[$found]} }${f[2]}"
    fi
  done
  for k in ${du[@]+"${!du[@]}"}; do
    KNOB_DATASTORE+=("${de[$k]}$u${du[$k]}$u${dd[$k]}$u${dl[$k]}")
  done

  for d in owner origin exception; do
    _knob_select "$d" keyed
    for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
      val="${_KP_VAL[$i]}"
      case $d in
        owner) KNOB_OWNER+=("$val$u${_KP_LINE[$i]}") ;;
        origin) KNOB_ORIGIN+=("$val$u${_KP_LINE[$i]}") ;;
        exception)
          IFS=$u read -r -a f <<<"$val"
          # A passed review-by date expires it: the day itself still counts.
          if [[ $KNOB_TODAY > ${f[1]} ]]; then
            KNOB_EXCEPTION+=("$val${u}1$u${_KP_LINE[$i]}")
            # A disable or remove stage's date is its soak, so its passing
            # is the prompt for the next stage, not a lapse; a purge has
            # none, and keeps expired-exception like every other (#636).
            case ${f[0]} in
              disabled:* | removed:*)
                next=${f[0]#*:}
                case $next in
                  docker | postgres | redis | valkey | nginx | ollama | qdrant) # the seven (#636, #706)
                    next="the probe reports the component again; prune-plan.sh --component $next names the next stage" ;;
                  *) next="the probe doesn't read an apt package; prune-plan.sh --component apt:$next names the next stage" ;;
                esac
                _knob_finding "${_KP_LINE[$i]}" soak-ended \
                  "exception ${f[0]} passed its review-by date, ${f[1]}: its soak ended, and $next" ;;
              *)
                _knob_finding "${_KP_LINE[$i]}" expired-exception \
                  "exception ${f[0]} passed its review-by date, ${f[1]}; it no longer covers its deviation, which is a finding again unless another line covers it" ;;
            esac
          else
            KNOB_EXCEPTION+=("$val${u}0$u${_KP_LINE[$i]}")
          fi ;;
      esac
    done
  done

  # Standing approvals, one per lane (#673). Past its review-by date one
  # approves nothing, as an expired exception covers nothing.
  local o followed
  _knob_select standing keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
    IFS=$u read -r -a f <<<"${_KP_VAL[$i]}"
    if [[ $KNOB_TODAY > ${f[6]} ]]; then
      KNOB_STANDING+=("${_KP_VAL[$i]}${u}1$u${_KP_LINE[$i]}")
      _knob_finding "${_KP_LINE[$i]}" expired-standing \
        "standing ${f[0]} passed its review-by date, ${f[6]}; it approves nothing until it's renewed, so each step needs the owner's approval in the host's own session, or a plan"
    else
      KNOB_STANDING+=("${_KP_VAL[$i]}${u}0$u${_KP_LINE[$i]}")
    fi
    case ${f[0]} in origin:*)
      o=${f[0]#origin:} followed=0
      for k in ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}; do
        case $k in "$o${u}follow$u"*) followed=1 ;; esac
      done
      [ "$followed" -eq 1 ] || _knob_finding "${_KP_LINE[$i]}" standing-origin \
        "standing ${f[0]} names an origin the knob doesn't follow, so apply.sh refuses its lane and the line approves nothing: declare origin $o follow, or remove the line" ;;
    esac
  done

  _knob_resolve_rebuild
  _knob_resolve_report
  _knob_resolve_patch_due

  # Holds: the defaults, each replaced by a knob line naming its step, plus
  # any step only the knob names. Valkey's packages go in the redis step:
  # valkey-server's postinst restarts it on an upgrade (#706, measured).
  _knob_select hold keyed
  local defaults=("postgres${u}postgresql-* libpq5" "redis${u}redis-server redis-tools valkey-server valkey-tools" "docker${u}docker.io containerd")
  for val in "${defaults[@]}"; do
    step=${val%%"$u"*}
    for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
      [ "${_KP_KEY[$i]}" != "$step" ] || continue 2
    done
    KNOB_HOLD+=("$val$u")
  done
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_HOLD+=("${_KP_VAL[$i]}$u${_KP_LINE[$i]}"); done
}

# The daily report (#486). A report line in a glob section would give every
# host it matches one VM's name, and the service would take each host's
# reading as that VM's, or refuse it with a 403: so it's a finding, and
# the host reports nothing until the line moves to the global lines or an
# exact section. Nothing here stops a patch run.
_knob_resolve_report() {
  local i u=$KNOB_US
  for i in ${_KP_DIR[@]+"${!_KP_DIR[@]}"}; do
    [ "${_KP_DIR[$i]}" = report ] || continue
    _knob_rank_of "$i"
    [ "$_KR" -gt 0 ] || continue
    if [ "${_KP_SEC[$i]}" -ne -1 ] && [ "${_KS_EXACT[${_KP_SEC[$i]}]}" -ne 1 ]; then
      _knob_finding "${_KP_LINE[$i]}" report-glob \
        "a report line in a [host <glob>] section would give each host it matches one VM's name: put it in an exact [host <name>] section, or in the global lines of a one-host knob"
    fi
  done
  _knob_select report keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
    KNOB_REPORT_VM="" KNOB_REPORT_URL="" KNOB_REPORT_KEY="" KNOB_REPORT_AT="" KNOB_REPORT_LINE=""
    if [ "${_KP_SEC[$i]}" -ne -1 ] && [ "${_KS_EXACT[${_KP_SEC[$i]}]}" -ne 1 ]; then continue; fi
    IFS=$u read -r KNOB_REPORT_VM KNOB_REPORT_URL KNOB_REPORT_KEY KNOB_REPORT_AT <<<"${_KP_VAL[$i]}"
    KNOB_REPORT_LINE=${_KP_LINE[$i]}
  done
}

# The patch-due check (#625). A line in a glob section would give every host
# it matches one monitor, which would hear each host's check-ins as one
# host's: so it's a finding, as report's is, and the host gets no check.
_knob_resolve_patch_due() {
  local i u=$KNOB_US
  for i in ${_KP_DIR[@]+"${!_KP_DIR[@]}"}; do
    [ "${_KP_DIR[$i]}" = patch-due ] || continue
    _knob_rank_of "$i"
    [ "$_KR" -gt 0 ] || continue
    if [ "${_KP_SEC[$i]}" -ne -1 ] && [ "${_KS_EXACT[${_KP_SEC[$i]}]}" -ne 1 ]; then
      _knob_finding "${_KP_LINE[$i]}" patch-due-glob \
        "a patch-due line in a [host <glob>] section would give each host it matches one monitor: put it in an exact [host <name>] section, or in the global lines of a one-host knob"
    fi
  done
  _knob_select patch-due keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
    KNOB_DUE_MONITOR="" KNOB_DUE_KEY="" KNOB_DUE_URL="" KNOB_DUE_LINE=""
    if [ "${_KP_SEC[$i]}" -ne -1 ] && [ "${_KS_EXACT[${_KP_SEC[$i]}]}" -ne 1 ]; then continue; fi
    IFS=$u read -r KNOB_DUE_MONITOR KNOB_DUE_KEY KNOB_DUE_URL <<<"${_KP_VAL[$i]}"
    KNOB_DUE_KEY=${KNOB_DUE_KEY:-$KNOB_DUE_DEFAULT_KEY}
    KNOB_DUE_URL=${KNOB_DUE_URL:-$KNOB_DUE_DEFAULT_URL}
    KNOB_DUE_LINE=${_KP_LINE[$i]}
  done
}

# The rebuild section (#673). Nothing here stops a patch run: a line that
# parses but can't serve a rebuild is a finding, never report-only.
_knob_resolve_rebuild() {
  local i k u=$KNOB_US first="" missing="" sy="" lv="" ru other
  local -a f=() g=() undos=()
  _knob_select rebuild-image keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_IMAGE=${_KP_VAL[$i]} KNOB_REBUILD_IMAGE_LINE=${_KP_LINE[$i]}; done
  _knob_select rebuild-install keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_INSTALL=${_KP_VAL[$i]} KNOB_REBUILD_INSTALL_LINE=${_KP_LINE[$i]}; done
  _knob_select rebuild-restore keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_RESTORE=${_KP_VAL[$i]} KNOB_REBUILD_RESTORE_LINE=${_KP_LINE[$i]}; done
  # #716: none is the owner's claim, given as is: no state beyond the repo,
  # the image and the rebuild-secret files.
  _knob_select rebuild-sync keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_SYNC=${_KP_VAL[$i]} KNOB_REBUILD_SYNC_LINE=${_KP_LINE[$i]}; done
  # #935: what keeps other hosts out of a data store this one serves.
  _knob_select rebuild-gate-close keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_GATE_CLOSE=${_KP_VAL[$i]} KNOB_REBUILD_GATE_CLOSE_LINE=${_KP_LINE[$i]}; done
  _knob_select rebuild-gate-open keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_GATE_OPEN=${_KP_VAL[$i]} KNOB_REBUILD_GATE_OPEN_LINE=${_KP_LINE[$i]}; done
  if [ -n "$KNOB_REBUILD_GATE_CLOSE_LINE" ] && [ -z "$KNOB_REBUILD_GATE_OPEN_LINE" ]; then
    _knob_finding "$KNOB_REBUILD_GATE_CLOSE_LINE" rebuild-gate-half \
      "rebuild-gate-close has no rebuild-gate-open: a store the move shut would stay shut"
  elif [ -n "$KNOB_REBUILD_GATE_OPEN_LINE" ] && [ -z "$KNOB_REBUILD_GATE_CLOSE_LINE" ]; then
    _knob_finding "$KNOB_REBUILD_GATE_OPEN_LINE" rebuild-gate-half \
      "rebuild-gate-open has no rebuild-gate-close: nothing shuts the store before its last backup"
  fi
  # #935: a backup can succeed and still skip files, and at a cutover those
  # stay on the old VM unless the sync carries them.
  _knob_select rebuild-leaves keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_LEAVES=${_KP_VAL[$i]} KNOB_REBUILD_LEAVES_LINE=${_KP_LINE[$i]}; done
  if [ -n "$KNOB_REBUILD_LEAVES_LINE" ] && [ "$KNOB_REBUILD_LEAVES" != none ] && [ "$KNOB_REBUILD_SYNC" = none ]; then
    _knob_finding "$KNOB_REBUILD_LEAVES_LINE" rebuild-leaves-unshipped \
      "rebuild-leaves names what the last backup leaves out, and rebuild-sync none (line $KNOB_REBUILD_SYNC_LINE) ships nothing: a cutover would leave it on the old VM"
  fi
  _knob_select rebuild-check list
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do KNOB_REBUILD_CHECK+=("${_KP_VAL[$i]}$u${_KP_LINE[$i]}"); done
  # A unit has one place in the cutover's order (#935), and these directives
  # each give it another. Named as systemd reads it: x is x.service.
  _knob_select rebuild-unit list
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
    KNOB_REBUILD_UNIT+=("${_KP_VAL[$i]}$u${_KP_LINE[$i]}")
    _knob_unit_name "${_KP_VAL[$i]}"
    ru=$_KR other=""
    for k in ${KNOB_SERVICE[@]+"${KNOB_SERVICE[@]}"}; do
      _knob_unit_name "${k%%"$u"*}"
      [ "$_KR" != "$ru" ] || other="$other, service (line ${k##*"$u"})"
    done
    for k in ${KNOB_RESTARTER[@]+"${KNOB_RESTARTER[@]}"}; do
      _knob_unit_name "${k%%"$u"*}"
      [ "$_KR" != "$ru" ] || other="$other, restarter (line ${k##*"$u"})"
    done
    for k in ${KNOB_BACKUP[@]+"${KNOB_BACKUP[@]}"}; do
      IFS=$u read -r -a f <<<"$k"
      _knob_unit_name "${f[0]}"
      [ "$_KR" != "$ru" ] || other="$other, backup (line ${f[2]})"
    done
    [ -z "$other" ] || _knob_finding "${_KP_LINE[$i]}" rebuild-unit-named \
      "rebuild-unit ${_KP_VAL[$i]} is also named by ${other#, }: each has its own place in a cutover's order, so remove this line, or that one"
  done
  _knob_select rebuild-secret list
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
    KNOB_REBUILD_SECRET+=("${_KP_VAL[$i]}$u${_KP_LINE[$i]}")
    case ${_KP_VAL[$i]} in
      /*) ;;
      *) _knob_finding "${_KP_LINE[$i]}" rebuild-secret-path \
        "rebuild-secret ${_KP_VAL[$i]} isn't an absolute path: name the file on the old VM from /" ;;
    esac
  done
  # A rebuild section of the host's own: anything but a dependent's steps.
  for k in "$KNOB_REBUILD_IMAGE_LINE" "$KNOB_REBUILD_INSTALL_LINE" "$KNOB_REBUILD_RESTORE_LINE" "$KNOB_REBUILD_SYNC_LINE" \
    "$KNOB_REBUILD_GATE_CLOSE_LINE" "$KNOB_REBUILD_GATE_OPEN_LINE" "$KNOB_REBUILD_LEAVES_LINE"; do
    [ -n "$first" ] || first=$k
  done
  [ -n "$first" ] || [ "${#KNOB_REBUILD_CHECK[@]}" -eq 0 ] || first=${KNOB_REBUILD_CHECK[0]##*"$u"}
  [ -n "$first" ] || [ "${#KNOB_REBUILD_UNIT[@]}" -eq 0 ] || first=${KNOB_REBUILD_UNIT[0]##*"$u"}
  [ -n "$first" ] || [ "${#KNOB_REBUILD_SECRET[@]}" -eq 0 ] || first=${KNOB_REBUILD_SECRET[0]##*"$u"}
  if [ -n "$first" ]; then
    KNOB_REBUILD=1
    [ -n "$KNOB_REBUILD_IMAGE_LINE" ] || missing="$missing, rebuild-image"
    [ -n "$KNOB_REBUILD_INSTALL_LINE" ] || missing="$missing, rebuild-install"
    [ -n "$KNOB_REBUILD_RESTORE_LINE" ] || missing="$missing, rebuild-restore"
    [ "${#KNOB_REBUILD_CHECK[@]}" -gt 0 ] || missing="$missing, rebuild-check"
    # Without it, a cutover drops what the old VM wrote since the rehearsal,
    # unless the host keeps nothing: an executor can't tell which (#716).
    [ -n "$KNOB_REBUILD_SYNC_LINE" ] || missing="$missing, rebuild-sync"
    case $missing in
      *rebuild-sync*) sy="; on a host that keeps no state beyond its repo, its image and its rebuild-secret files, that's rebuild-sync none" ;;
      *) sy="" ;;
    esac
    # Asked only of a host with a backup to leave something out of (#935).
    if [ "${#KNOB_BACKUP[@]}" -gt 0 ] && [ -z "$KNOB_REBUILD_LEAVES_LINE" ]; then
      missing="$missing, rebuild-leaves"
      lv="; rebuild-leaves is what the last backup leaves out, or none"
    fi
    [ -z "$missing" ] || _knob_finding "" rebuild-incomplete \
      "the rebuild section has no ${missing#, }: an executor can't rebuild this host until it has each$sy$lv"
  fi
  # Steps pair with their undo by host and name.
  _knob_select rebuild-undo keyed
  undos=(${_KSEL[@]+"${_KSEL[@]}"})
  _knob_select rebuild-step keyed
  for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
    KNOB_REBUILD=1
    IFS=$u read -r -a f <<<"${_KP_VAL[$i]}"
    g=()
    for k in ${undos[@]+"${undos[@]}"}; do
      if [ "${_KP_KEY[$k]}" = "${_KP_KEY[$i]}" ]; then
        IFS=$u read -r -a g <<<"${_KP_VAL[$k]}"
        g+=("${_KP_LINE[$k]}")
        break
      fi
    done
    if [ "${#g[@]}" -eq 0 ]; then
      KNOB_REBUILD_STEP+=("${f[0]}$u${f[1]}$u${f[2]}$u${_KP_LINE[$i]}$u$u")
      _knob_finding "${_KP_LINE[$i]}" rebuild-no-undo \
        "rebuild-step ${f[0]} ${f[1]} has no rebuild-undo ${f[0]} ${f[1]}: a rebuild whose step can't be undone can't be rolled back, so an executor won't plan it"
    else
      KNOB_REBUILD_STEP+=("${f[0]}$u${f[1]}$u${f[2]}$u${_KP_LINE[$i]}$u${g[2]}$u${g[3]}")
    fi
  done
  for k in ${undos[@]+"${undos[@]}"}; do
    KNOB_REBUILD=1
    for i in ${_KSEL[@]+"${_KSEL[@]}"}; do
      [ "${_KP_KEY[$i]}" != "${_KP_KEY[$k]}" ] || continue 2
    done
    _knob_finding "${_KP_LINE[$k]}" rebuild-no-step \
      "rebuild-undo ${_KP_KEY[$k]} undoes no rebuild-step ${_KP_KEY[$k]}"
  done
}

_knob_report_only() {
  if [ "$KNOB_PRESENT" -eq 0 ]; then
    KNOB_REPORT_ONLY_WHY+=("no knob: the host is compared against the reference automatic posture, and nothing is applied")
  elif [ -z "$KNOB_POSTURE_LINE" ]; then
    KNOB_REPORT_ONLY_WHY+=("no posture line for this host: compared against automatic, and nothing is applied")
  fi
  [ "$KNOB_CLASS" != ephemeral ] ||
    KNOB_REPORT_ONLY_WHY+=("class ephemeral: the host is patched by rebuilding its image")
  [ "$_KNOB_MALFORMED" -eq 0 ] ||
    KNOB_REPORT_ONLY_WHY+=("a malformed line: the knob isn't trusted for an apply until every line parses")
  [ "$_KNOB_AMBIGUOUS" -eq 0 ] ||
    KNOB_REPORT_ONLY_WHY+=("glob sections that are equally specific match this host")
  [ "${#KNOB_REPORT_ONLY_WHY[@]}" -eq 0 ] || KNOB_REPORT_ONLY=1
}

# Whether PATH is out of the caller's sight: a file it can't read, or a path
# it can't see for a symlink it can't follow or a directory on the way it
# can't enter, however far up (CR 2798). The nearest ancestor it sees
# decides: one it can enter means the path is absent, to root as well.
_knob_hidden() {  # <path> [<links followed so far>]
  local _kh_d=$1 _kh_p _kh_t
  if [ -e "$1" ]; then
    if [ ! -d "$1" ] && [ ! -r "$1" ]; then return 0; fi
    return 1
  fi
  # A link that resolves to nothing is decided by its target: one the caller
  # can see is absent is the plain no-knob case, one it can't see is asked
  # of root (CR 2798). Past the kernel's own 40 links, a loop among them,
  # root is asked too, and its "no file" refuses: never the defaults.
  if [ -L "$1" ]; then
    [ "${2:-0}" -lt 40 ] || return 0
    _kh_t=$(readlink -- "$1") || return 0
    case $_kh_t in /*) ;; *) _kh_t=$(dirname -- "$1")/$_kh_t ;; esac
    _knob_hidden "$_kh_t" $((${2:-0} + 1))
    return
  fi
  while :; do
    _kh_p=$_kh_d
    _kh_d=$(dirname -- "$_kh_d")
    # A directory link that resolves to nothing, by the same rule.
    if [ -L "$_kh_d" ] && [ ! -e "$_kh_d" ]; then
      _knob_hidden "$_kh_d" "${2:-0}"
      return
    fi
    if [ -e "$_kh_d" ]; then
      if [ -d "$_kh_d" ] && [ ! -x "$_kh_d" ]; then return 0; fi
      return 1
    fi
    if [ "$_kh_d" = "$_kh_p" ]; then return 1; fi
  done
}

# PATH's bytes as root: VAR := them. 0 read; 3 where root sees no file there
# either; 1 where root can't be asked, with KNOB_ROOT_WHY saying why. In
# as_root's form, sudo -n -- env LC_ALL=C, but not through it: the knob is
# read before probe_init sets P_PRIV, and read-knob.sh doesn't source
# _probe-lib.sh at all.
KNOB_ROOT_WHY=""
_knob_root_text() {  # <var> <path>
  local _kr_t
  KNOB_ROOT_WHY=""
  if [ "${P_NO_SUDO:-0}" = 1 ]; then
    KNOB_ROOT_WHY="--no-sudo (P_NO_SUDO=1) keeps it from being read as root"
    return 1
  fi
  if [ "$(id -u)" -eq 0 ]; then
    KNOB_ROOT_WHY="not even root can read it"
    return 1
  fi
  if ! command -v sudo >/dev/null 2>&1; then
    KNOB_ROOT_WHY="sudo isn't on PATH to read it as root"
    return 1
  fi
  if sudo -n -- env LC_ALL=C test -e "$2" 2>/dev/null; then
    # The x keeps a trailing newline the substitution would strip.
    if ! _kr_t=$(sudo -n -- env LC_ALL=C cat -- "$2" 2>/dev/null && printf x); then
      KNOB_ROOT_WHY="sudo -n couldn't read it"
      return 1
    fi
    printf -v "$1" '%s' "${_kr_t%x}"
    return 0
  fi
  if sudo -n -- true 2>/dev/null; then return 3; fi
  KNOB_ROOT_WHY="sudo -n couldn't read it: it asks for a password"
  return 1
}

knob_load() {  # <path> <host> <today YYYY-MM-DD>
  # Words split and join on the default separators, whatever the caller set:
  # under a strict IFS=$'\n\t', a line would read as one word, and a joined
  # list would carry a newline.
  local IFS=$' \t\n'
  knob_reset
  # Checked here, not left to each caller: an empty date sorts before every
  # review-by date, so no exception would ever expire, and a host holding a
  # control character would reach the output unescaped.
  if ! _knob_is_date "$3"; then
    echo "ERROR knob_load takes the date as YYYY-MM-DD" >&2
    return 2
  fi
  if ! _knob_is_host "$2"; then
    echo "ERROR knob_load takes a host name of letters, digits, '.', '-' and '_'" >&2
    return 2
  fi
  KNOB_PATH=$1 KNOB_HOST=$2 KNOB_TODAY=$3
  local _kl_have=0 _kl_rc=0 _kl_l=""
  # Read once, into KNOB_TEXT, and parsed from there: a run keeps a copy of
  # the bytes its gates read, not of a file edited since (#681, CR 2799).
  # A run's copy of a --config knob is root's, in a 0700 directory: one the
  # caller can't read, or can't see, is read as root, through sudo -n where
  # that asks no password, as the probe's other root-only reads are. One it
  # still can't read, or that root finds no file at, is an error, never an
  # absent knob, which would read as the defaults (CR 2798). A path the
  # caller can see is absent there is the documented no-knob case.
  if _knob_hidden "$KNOB_PATH"; then
    _knob_root_text KNOB_TEXT "$KNOB_PATH" || _kl_rc=$?
    case $_kl_rc in
      0) _kl_have=1 ;;
      3)
        echo "ERROR the knob at $KNOB_PATH isn't there, even to root, and the caller can't see that path: name a knob that exists" >&2
        return 2 ;;
      *)
        echo "ERROR the knob at $KNOB_PATH can't be read: it, or a directory on its path, is root's, and $KNOB_ROOT_WHY" >&2
        return 2 ;;
    esac
  elif [ -e "$KNOB_PATH" ]; then
    if [ -d "$KNOB_PATH" ] || ! { : <"$KNOB_PATH"; } 2>/dev/null; then
      echo "ERROR the knob at $KNOB_PATH exists but can't be read" >&2
      return 2
    fi
    # Builtins only, as the parse always was: the reader needs no tool but
    # bash. A last line without its newline is kept without one.
    while :; do
      if IFS= read -r _kl_l; then
        KNOB_TEXT="$KNOB_TEXT$_kl_l"$'\n'
      else
        KNOB_TEXT="$KNOB_TEXT$_kl_l"
        break
      fi
    done <"$KNOB_PATH"
    _kl_have=1
  fi
  if [ "$_kl_have" -eq 1 ]; then
    KNOB_PRESENT=1
    local LC_ALL=C
    _knob_parse_file <(printf '%s' "$KNOB_TEXT")
    _knob_match_sections
  fi
  _knob_resolve
  _knob_report_only
}
