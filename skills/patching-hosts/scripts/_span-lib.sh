#!/usr/bin/env bash
# _span-lib.sh — when a step may start: a span against the knob's windows and
# quiet ranges, the run's expected span, and the start slots each step still
# to come has (#856). One test, span_at, answers for the gate, which asks
# about now, and for the slots, which ask about every time the answer can
# change: a second copy of the rule could disagree with the gate.
# Sourced after _knob-lib.sh and _probe-lib.sh, and before _gate-lib.sh's
# gate_span is called.
# The SA_*, RS_*, APT_*, RB_*, SW_*, REBOOT_WHY and STARTS* variables are its
# output.
# shellcheck disable=SC2034
set -euo pipefail

span_lib_usage() {
  cat <<'USAGE'
Usage: . _span-lib.sh    (sourced by apply.sh, reboot-chain.sh, probe.sh and
                         recovery-point.sh; running it does nothing)

  span_at START SECONDS     whether that span is wholly inside one window and
                            meets no quiet range: SA_WINDOW := the window's
                            JSON, or null, SA_QUIET := a JSON array body of
                            the ranges it meets, SA_QUIET_SAY := each in words
  apt_ranges                APT_FROM, APT_TO := when apt-daily-upgrade.timer
                            can next start unattended-upgrade, where it's
                            active; none where it isn't
  apt_meets I START END     whether that range meets the span
  bulk_budget VAR SECONDS PACKAGES
                            the bulk's own budget, from its dry run's SECONDS
                            and how many PACKAGES it takes; BB_BY := factor
                            or packages, which of the two set it
  held_seconds VAR WALL WITHIN
                            a held step's expected span: the dry run's wall
                            time, and its checks at WITHIN (--health-within)
  run_span SELECTION WALL WITHIN
                            the bulk's span, the rest of the run (#362):
                            RS_BULK, RS_N (its packages), RS_BY (BB_BY),
                            RS_GROUPS, RS_RC (the reboot: 0 certain
                            or due, 1 not, 2 unknown), RS_DUE and RS_RUN
  reboot_due                whether a reboot is due now: 0, 1, or 2 unknown
  predict_reboot SELECTION  whether installing it makes a reboot certain:
                            0, 1, or 2 unknown, with REBOOT_WHY
  windows_ahead NOW         the windows open at NOW or ahead of it, in order:
                            SW_FROM, SW_TO
  span_starts NOW ESTIMATE STEP=SECONDS...
                            each step's start slots from NOW, in the order
                            the run takes them: STARTS := a JSON array,
                            STARTS_SAY := a line for each. ESTIMATE 1 marks
                            all but the first, before the bulk has run
USAGE
}

case "${0##*/}" in
  _span-lib.sh) case "${1-}" in -h | --help) span_lib_usage; exit 0 ;; esac ;;
esac

hm_sec() {  # <var> <HH:MM>
  printf -v "$1" '%s' "$((10#${2%%:*} * 3600 + 10#${2##*:} * 60))"
}

dow_of() {  # <var> <Mon..Sun>: 0 for Monday
  local _d _i=0
  for _d in Mon Tue Wed Thu Fri Sat Sun; do
    if [ "$_d" = "$2" ]; then
      printf -v "$1" '%s' "$_i"
      return 0
    fi
    _i=$((_i + 1))
  done
  return 1
}

# A KNOB_WINDOW record: weekday start end wraps line week date reason expired
# (#421). WO_S, WO_E := when it opens and closes in the week whose Monday
# 00:00 UTC is given, or on its own date whatever the week. 1 when it doesn't
# open then: a week of the month is the one the range starts in, so Sun#2 is
# a Sunday from the 8th to the 14th.
WO_S="" WO_E=""
window_opens() {  # <record> <Monday, epoch>
  local _wo_s _wo_e _wo_d _wo_m
  local -a _wo_f=()
  IFS=$KNOB_US read -r -a _wo_f <<<"$1"
  hm_sec _wo_s "${_wo_f[1]}"
  hm_sec _wo_e "${_wo_f[2]}"
  [ "${_wo_f[3]}" -eq 0 ] || _wo_e=$((_wo_e + 86400))
  if [ -n "${_wo_f[6]}" ]; then
    knob_epoch_day _wo_d "${_wo_f[6]}"
    _wo_d=$((_wo_d * 86400))
  else
    dow_of _wo_d "${_wo_f[0]}"
    _wo_d=$(($2 + _wo_d * 86400))
    if [ -n "${_wo_f[5]}" ]; then
      knob_mday _wo_m "$(((_wo_d + _wo_s) / 86400))"
      [ $(((_wo_m - 1) / 7 + 1)) -eq "${_wo_f[5]}" ] || return 1
    fi
  fi
  WO_S=$((_wo_d + _wo_s)) WO_E=$((_wo_d + _wo_e))
}

monday_of() {  # <var> <epoch>: 1970-01-01 was a Thursday
  printf -v "$1" '%s' $(($2 - (($2 / 86400 + 3) % 7) * 86400 - $2 % 86400))
}

# A KNOB_QUIET record, decoded: QF_S and QF_LEN in seconds, QF_D its weekday,
# 0 for Monday, or empty for every day.
QF_S="" QF_LEN="" QF_D=""
quiet_fields() {  # <record>
  local _qf_e
  local -a _qf=()
  IFS=$KNOB_US read -r -a _qf <<<"$1"
  hm_sec QF_S "${_qf[1]}"
  hm_sec _qf_e "${_qf[2]}"
  [ "${_qf[3]}" -eq 0 ] || _qf_e=$((_qf_e + 86400))
  QF_LEN=$((_qf_e - QF_S)) QF_D=""
  if [ -n "${_qf[0]}" ]; then dow_of QF_D "${_qf[0]}"; fi
}

SA_WINDOW=null SA_QUIET="" SA_QUIET_SAY=()
span_at() {  # <start, epoch> <seconds>
  local S=$1 E=$(($1 + $2)) r wk w day os q
  local -a f=()
  SA_WINDOW=null SA_QUIET="" SA_QUIET_SAY=()
  monday_of wk "$S"
  for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
    # Last week's occurrence too: one that wraps past Sunday midnight.
    for w in $((wk - 7 * 86400)) "$wk"; do
      window_opens "$r" "$w" || continue
      if [ "$WO_S" -le "$S" ] && [ "$E" -le "$WO_E" ]; then
        IFS=$KNOB_US read -r -a f <<<"$r"
        q=""
        jadds q weekday "${f[0]}"
        jaddn q week "${f[5]}"
        jaddsn q date "${f[6]}"
        jadds q start "${f[1]}"
        jadds q end "${f[2]}"
        jaddn q line "${f[4]}"
        SA_WINDOW="{$q}"
        break 2
      fi
    done
  done
  for r in ${KNOB_QUIET[@]+"${KNOB_QUIET[@]}"}; do
    quiet_fields "$r"
    for ((day = S / 86400 - 1; day <= E / 86400; day++)); do
      if [ -n "$QF_D" ] && [ $(((day + 3) % 7)) -ne "$QF_D" ]; then continue; fi
      os=$((day * 86400 + QF_S))
      if [ "$os" -lt "$E" ] && [ "$S" -lt $((os + QF_LEN)) ]; then
        IFS=$KNOB_US read -r -a f <<<"$r"
        q=""
        jaddsn q weekday "${f[0]}"
        jadds q start "${f[1]}"
        jadds q end "${f[2]}"
        jaddn q line "${f[4]}"
        jpush SA_QUIET "{$q}"
        SA_QUIET_SAY+=("${f[1]}-${f[2]}${f[0]:+ ${f[0]}} (line ${f[4]})")
        break
      fi
    done
  done
  [ "$SA_WINDOW" != null ] && [ -z "$SA_QUIET" ]
}

# When apt-daily-upgrade.timer can start unattended-upgrade next: each
# calendar time plus the random delay, which systemd draws again at every
# daemon-reload, so the whole range counts. Read from busctl in microseconds
# (FixedRandomDelay=no; systemd 255, measured 2026-10-01). A stopped timer
# still reports its calendar times, so only an active one has a range. It's
# the next run's alone: systemd gives no later one, so a slot days ahead can
# meet a run this doesn't show, and the gate then says so.
APT_TIMER=/org/freedesktop/systemd1/unit/apt_2ddaily_2dupgrade_2etimer
APT_FROM=() APT_TO=()
apt_ranges() {
  local st out d=0 base re='" ([0-9]+)(.*)$'
  APT_FROM=() APT_TO=()
  st=$(systemctl is-active -- apt-daily-upgrade.timer 2>/dev/null) || true
  [ "$st" = active ] || return 0
  capture out busctl get-property org.freedesktop.systemd1 "$APT_TIMER" org.freedesktop.systemd1.Timer RandomizedDelayUSec
  case $out in "t "*) d=${out#t } ;; esac
  is_int "$d" || d=0
  capture out busctl get-property org.freedesktop.systemd1 "$APT_TIMER" org.freedesktop.systemd1.Timer TimersCalendar
  while [[ $out =~ $re ]]; do
    out=${BASH_REMATCH[2]}
    base=$((10#${BASH_REMATCH[1]} / 1000000))
    [ "$base" -gt 0 ] || continue
    APT_FROM+=("$base") APT_TO+=("$((base + d / 1000000))")
  done
}
apt_meets() {  # <index> <start> <end>
  [ "${APT_FROM[$1]}" -le "$3" ] && [ "$2" -le "${APT_TO[$1]}" ]
}

# With no bulk-factor line, the bulk is budgeted at the larger of 3 times its
# dry run and BULK_FIXED seconds plus BULK_EACH for each package it takes
# (#906). Three times alone was run past by 14 of the 45 bulks the process
# log times: the ratio moves with the dry run's own time, and the three that
# took nothing still ran 47 to 90 s. All 45 fit the larger of the two, the
# tightest with 5% to spare (test_patching_hosts_bulk_budget.py has each).
# An owner's bulk-factor line (#556) is the whole budget, the size never
# raising it: it's a decision made for that host, as where a quiet range
# leaves the run little room. The library takes a number from 1 to 99.99, at
# most two decimals. A held step takes a group's few packages, and keeps the
# whole dry run's wall time as its own.
# SECONDS times the factor, rounded up to the second: bash's arithmetic is
# integer, so the factor is read in hundredths.
BULK_FIXED=90 BULK_EACH=7 BB_BY=""
bulk_budget() {  # <var> <seconds> <packages>
  local _bb_i=${KNOB_BULK_FACTOR%%.*} _bb_d="" _bb_s _bb_p
  case $KNOB_BULK_FACTOR in *.*) _bb_d=${KNOB_BULK_FACTOR#*.} ;; esac
  _bb_d=${_bb_d}00
  _bb_s=$((($2 * (10#$_bb_i * 100 + 10#${_bb_d:0:2}) + 99) / 100))
  _bb_p=$((BULK_FIXED + BULK_EACH * $3))
  BB_BY=factor
  if [ -z "$KNOB_BULK_FACTOR_LINE" ] && [ "$_bb_p" -gt "$_bb_s" ]; then _bb_s=$_bb_p BB_BY=packages; fi
  printf -v "$1" '%s' "$_bb_s"
}

# reboot-chain.sh's default span: its 120 s delay, its gate's 60 s of
# re-reads at the chain's start (#646), and 600 s for the boot and the
# post-boot checks.
CHAIN_SPAN=780
# Where processes and the units' cgroups are read; a test points them at a
# fixture. So is the flag an earlier upgrade leaves for a reboot (/var/run
# is a link to /run).
PROC_DIR=/proc
CGROUP_DIR=/sys/fs/cgroup
REBOOT_REQUIRED=/run/reboot-required

# reboot_pids, in _probe-lib.sh, reads the cgroups under CGROUP_DIR.

# Whether a package in the selection owns a file these processes map: 0
# with REBOOT_WHY naming it and WHO, 1 not, 2 with RB_WHY where a map that
# could have decided it can't be read. Each map is read as root, since
# another user's is "Permission denied" otherwise. A process that exited
# since its cgroup was read maps nothing. The first WHO found mapping a
# deleted file sets RB_DUE (#655): a reboot already due, whatever the
# selection.
#
# The span holds the reboot step 4 will decide on, so each map is read as
# step 4 reads it (CR 2515). PID 1's is raw, as step 4's sudo grep -c
# '(deleted)' /proc/1/maps counts it: any line naming "(deleted)". Every
# other process step 4 reboots for is one needrestart lists, so its map is
# read as needrestart 3.6 reads it (noble's 3.6-7ubuntu4.6, measured
# 2026-11-18): an executable mapping (perms holding x), an inode that isn't
# 0, a path ending " (deleted)", and none of the default blacklist_mappings
# in /etc/needrestart/needrestart.conf, matched on the path with that
# suffix still on, as it matches them: deleted_passed_over, in
# _probe-lib.sh, which read_stale shares (CR 2776). needrestart's other
# test isn't read here: a mapping whose file was replaced without the
# marker, which it finds by comparing map_files' inodes. dpkg replaces a
# library by rename, which shows as "(deleted)", so that case is rare
# (CR 2526).
RB_DUE=""
reboot_maps() {  # <the selection> <who> <pid>...
  local _rm_sel=$1 _rm_who=$2 _rm_pid _rm_maps _rm_out _rm_line _rm_p _rm_owners="" _rm_paths="" _rm_unk="" _rm_v=maps _rm_rc _rm_x _rm_del="" _rm_n=0 _rm_first=""
  # A maps line: address, perms, offset, dev, inode, then the path, which
  # may hold a space (CR 2516), so it's the rest of the line.
  local _rm_re='^[^ ]+ +([^ ]+) +[^ ]+ +[^ ]+ +([^ ]+)( +(.*))?$'
  local -a _rm_ps=()
  # "PID 1 maps", "dbus.service's processes map".
  case $_rm_who in *s) _rm_v=map ;; esac
  shift 2
  for _rm_pid in "$@"; do
    capture _rm_maps as_root cat -- "$PROC_DIR/$_rm_pid/maps"
    if [ "$CAP_RC" -ne 0 ]; then
      # Exited only where root, too, finds no /proc entry: hidepid=2 hides
      # other users' processes from the user, PID 1's included, and PID 1
      # never exits (CR 1643). test's 1 is "not there"; anything else,
      # such as as_root's 126 without root, can't say.
      if [ "$_rm_pid" != 1 ]; then
        _rm_rc=0
        as_root test -e "$PROC_DIR/$_rm_pid" || _rm_rc=$?
        [ "$_rm_rc" -ne 1 ] || continue
      fi
      [ -n "$_rm_unk" ] || _rm_unk="$PROC_DIR/$_rm_pid/maps ($_rm_who) couldn't be read as root"
      continue
    fi
    while IFS= read -r _rm_line; do
      [[ $_rm_line =~ $_rm_re ]] || continue
      _rm_x=${BASH_REMATCH[4]}
      # The whole path, a space included, less the deleted marker (CR 2523):
      # one per line, so dpkg-query -S is asked about the file itself.
      _rm_p=${_rm_x% (deleted)}
      case $_rm_p in
        /*) case $'\n'$_rm_paths in *$'\n'"$_rm_p"$'\n'*) ;; *) _rm_paths="$_rm_paths$_rm_p"$'\n' ;; esac ;;
      esac
      if [ "$_rm_who" = "PID 1" ]; then
        case $_rm_line in *"(deleted)"*) ;; *) continue ;; esac
      else
        case ${BASH_REMATCH[1]} in *x*) ;; *) continue ;; esac
        [ "${BASH_REMATCH[2]}" != 0 ] || continue
        case $_rm_x in *" (deleted)") ;; *) continue ;; esac
        if deleted_passed_over "$_rm_x"; then continue; fi
      fi
      _rm_x=${_rm_x% (deleted)}
      # A file maps a segment a line: count it once.
      case $'\n'$_rm_del in *$'\n'"$_rm_x"$'\n'*) continue ;; esac
      _rm_del="$_rm_del$_rm_x"$'\n'
      _rm_n=$((_rm_n + 1))
      [ -n "$_rm_first" ] || _rm_first=$_rm_x
    done <<<"$_rm_maps"
  done
  if [ "$_rm_n" -gt 0 ] && [ -z "$RB_DUE" ]; then
    _rm_x="files"
    [ "$_rm_n" -ne 1 ] || _rm_x="file"
    RB_DUE="$_rm_who $_rm_v $_rm_n deleted $_rm_x, $_rm_first among them"
  fi
  while IFS= read -r _rm_p; do
    [ -z "$_rm_p" ] || _rm_ps+=("$_rm_p")
  done <<<"$_rm_paths"
  if [ "${#_rm_ps[@]}" -gt 0 ]; then
    # A path no package owns is passed over, after the usr-merge retry
    # (#703): only a failure past that leaves the reboot unknown.
    if ! path_owners _rm_out "${_rm_ps[@]}"; then
      RB_WHY="dpkg-query -S over the files $_rm_who $_rm_v exited $OW_RC"
      return 2
    fi
    while IFS= read -r _rm_line; do
      _rm_line=${_rm_line%%$'\t'*}
      for _rm_p in $_rm_line; do _rm_owners="$_rm_owners ${_rm_p%%:*}"; done
    done <<<"$_rm_out"
    for _rm_p in $_rm_sel; do
      if in_words "$_rm_p" "$_rm_owners"; then
        REBOOT_WHY="$_rm_p, which owns a file $_rm_who $_rm_v"
        return 0
      fi
    done
  fi
  if [ -n "$_rm_unk" ]; then
    RB_WHY=$_rm_unk
    return 2
  fi
  return 1
}

# Whether the bulk's selection makes a reboot certain (#362, #365): a
# kernel, or a package owning a file mapped by a process
# reboot-and-record.md's step 4 reboots for. That's PID 1 (on wslcb it
# mapped 15 deleted libraries after the bulk), the dbus daemon,
# systemd-logind, every user@ and each datastore unit: watcher's PostgreSQL
# backends mapped libxml2, which PID 1 doesn't. 0 predicted, 1 not, 2
# unknown, with REBOOT_WHY saying why. A map that can't be read makes it
# unknown, unless another decides it.
predict_reboot() {  # <the selection, space-separated>
  local p r u k kinds pids list unknown="" rc
  local -a units=(dbus.service systemd-logind.service) f=()
  REBOOT_WHY="" RB_DUE=""
  for p in $1; do
    case $p in linux-image-*)
      REBOOT_WHY="$p, a kernel"
      return 0 ;;
    esac
  done
  rc=0
  reboot_maps "$1" "PID 1" 1 || rc=$?
  case $rc in
    0) return 0 ;;
    2) unknown=$RB_WHY ;;
  esac
  # Each user@, and where a datastore line names Ubuntu's umbrella
  # postgresql.service, each cluster's postgresql@: the umbrella is an
  # active (exited) oneshot, so its own cgroup holds no process (CR 1640).
  kinds=user@
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name u "${f[1]}"
    in_words "$u" "${units[*]}" || units+=("$u")
    if [ "${f[0]}" = postgres ] && [ "$u" = postgresql.service ]; then kinds="user@ postgresql@"; fi
  done
  for k in $kinds; do
    capture list systemctl list-units --plain --no-legend --full -- "$k*.service"
    if [ "$CAP_RC" -ne 0 ]; then
      unknown=${unknown:-"systemctl couldn't list the $k units${CAP_ERR:+: $CAP_ERR}"}
      continue
    fi
    while read -r u _; do
      case $u in
        "$k"*.service) in_words "$u" "${units[*]}" || units+=("$u") ;;
      esac
    done <<<"$list"
  done
  for u in "${units[@]}"; do
    if ! reboot_pids pids "$u"; then
      unknown=${unknown:-$RB_WHY}
      continue
    fi
    [ -n "$pids" ] || continue
    rc=0
    # Its PIDs are words.
    # shellcheck disable=SC2086
    reboot_maps "$1" "$u's processes" $pids || rc=$?
    case $rc in
      0) return 0 ;;
      2) unknown=${unknown:-$RB_WHY} ;;
    esac
  done
  if [ -n "$unknown" ]; then
    REBOOT_WHY=$unknown
    return 2
  fi
  return 1
}

# What a held step's checks may take on top of WITHIN, the seconds the health
# checks may: a step that restarts a Qdrant asks its counts for up to as long
# again (CR 218), and one that restarts a Redis reads its log as long. Each
# recovery line runs once after it, each up to its limit.
held_seconds() {  # <var> <the dry run's wall time> <--health-within>
  local _hs_h=0 _hs_x r
  if [ "${#KNOB_HEALTH[@]}" -gt 0 ]; then _hs_h=$3; fi
  _hs_x=$_hs_h
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    case ${r%%"$KNOB_US"*} in qdrant | redis) _hs_x=$((_hs_h + $3)) ;; esac
  done
  printf -v "$1" '%s' "$(($2 + _hs_x + ${#KNOB_RECOVERY[@]} * KNOB_CMD_TIMEOUT))"
}

# The bulk's span is the rest of the run (#362): itself at bulk_budget's
# figure, for the packages no held step takes, each held step its selection
# reaches, and, where the selection makes a reboot certain or that can't be
# read, or one is already due (#655), the reboot chain. Otherwise a late bulk
# leaves the reboot no room, and the host runs on deleted libraries until the
# next window.
RS_BULK="" RS_N="" RS_BY="" RS_GROUPS="" RS_RC=2 RS_DUE=0 RS_RUN=""
run_span() {  # <the selection> <the dry run's wall time> <--health-within>
  local g x hs
  local -a take=()
  RS_RC=0 RS_DUE=0
  bulk_split "$1"
  RS_GROUPS=$BS_STEPS
  read -r -a take <<<"$BS_TAKE" || true
  RS_N=${#take[@]}
  bulk_budget RS_BULK "$2" "$RS_N"
  RS_BY=$BB_BY
  if [ "${#KNOB_HEALTH[@]}" -gt 0 ]; then RS_BULK=$((RS_BULK + $3)); fi
  x=$RS_BULK
  held_seconds hs "$2" "$3"
  for g in $RS_GROUPS; do x=$((x + hs)); done
  predict_reboot "$1" || RS_RC=$?
  # A reboot already due before the bulk is the run's too (#655): PID 1, or
  # another process step 4 reboots for, mapping a file an earlier upgrade
  # deleted, as the security lane leaves them between attended runs; or an
  # earlier upgrade's reboot-required. predict_reboot read every map unless
  # the selection decided it first.
  if [ "$RS_RC" -ne 0 ] && already_due; then
    RS_DUE=1 RS_RC=0 REBOOT_WHY="already due before the bulk: $AD_WHY"
  fi
  if [ "$RS_RC" -ne 1 ]; then x=$((x + CHAIN_SPAN)); fi
  RS_RUN=$x
}
# What predict_reboot's reading, and the flag, say is due already.
AD_WHY=""
already_due() {
  if [ -e "$REBOOT_REQUIRED" ]; then
    AD_WHY="/run/reboot-required is there, from an earlier upgrade"
  elif [ -n "$RB_DUE" ]; then
    AD_WHY=$RB_DUE
  else
    return 1
  fi
}
# With nothing selected, predict_reboot only reads the maps.
reboot_due() {
  local rc=0
  predict_reboot "" || rc=$?
  if already_due; then return 0; fi
  return "$rc"
}

# The windows open at NOW or ahead of it, in order, those that overlap or
# touch joined: SW_FROM, SW_TO. Seventeen weeks ahead reaches the next fifth
# weekday of a month, the longest gap between two (#918). OC_S and OC_E are
# each window's own.
SW_FROM=() SW_TO=() OC_S=() OC_E=()
windows_ahead() {  # <now>
  local r w wk s e n seen
  SW_FROM=() SW_TO=() OC_S=() OC_E=()
  monday_of wk "$1"
  while read -r s e; do
    [ -n "$s" ] || continue
    OC_S+=("$s") OC_E+=("$e")
    n=${#SW_TO[@]}
    if [ "$n" -gt 0 ] && [ "$s" -le "${SW_TO[$((n - 1))]}" ]; then
      [ "$e" -le "${SW_TO[$((n - 1))]}" ] || SW_TO[n - 1]=$e
    else
      SW_FROM+=("$s") SW_TO+=("$e")
    fi
  done < <(
    for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
      seen=""
      for ((w = -1; w <= 17; w++)); do
        window_opens "$r" "$((wk + w * 7 * 86400))" || continue
        # A dated window opens once, whatever the week.
        [ "$WO_S" != "$seen" ] || break
        seen=$WO_S
        [ "$WO_E" -le "$1" ] || printf '%s %s\n' "$WO_S" "$WO_E"
      done
    done | sort -u -k1,1n -k2,2n
  )
}

span_ok() {  # <start> <seconds>: whether the gate would pass that start
  local i
  span_at "$1" "$2" || return 1
  for i in ${APT_FROM[@]+"${!APT_FROM[@]}"}; do
    if apt_meets "$i" "$1" "$(($1 + $2))"; then return 1; fi
  done
}

# The start slots of a span, in the first window from NOW that has one:
# SL_FROM, SL_TO, both ends in the slot. The gate's answer changes only at a
# window's edge, a quiet range's or the apt timer's, each less the span where
# it bounds the end. So span_ok is asked at each such time, and between two.
SL_FROM=() SL_TO=()
span_slots() {  # <now> <seconds>
  local k i r day lo hi a="" b ok edges
  SL_FROM=() SL_TO=()
  for k in ${SW_FROM[@]+"${!SW_FROM[@]}"}; do
    lo=${SW_FROM[$k]} hi=$((${SW_TO[$k]} - $2))
    [ "$lo" -ge "$1" ] || lo=$1
    [ "$lo" -le "$hi" ] || continue
    edges="$lo $hi"
    for i in ${OC_S[@]+"${!OC_S[@]}"}; do edges="$edges ${OC_S[$i]} $((${OC_E[$i]} - $2))"; done
    for i in ${APT_FROM[@]+"${!APT_FROM[@]}"}; do
      edges="$edges $((${APT_FROM[$i]} - $2 - 1)) $((${APT_TO[$i]} + 1))"
    done
    for r in ${KNOB_QUIET[@]+"${KNOB_QUIET[@]}"}; do
      quiet_fields "$r"
      for ((day = lo / 86400 - 1; day <= (hi + $2) / 86400; day++)); do
        if [ -n "$QF_D" ] && [ $(((day + 3) % 7)) -ne "$QF_D" ]; then continue; fi
        i=$((day * 86400 + QF_S))
        edges="$edges $((i - $2)) $((i + QF_LEN))"
      done
    done
    a="" ok=0
    # Its words are times.
    # shellcheck disable=SC2086
    while read -r b; do
      if [ "$b" -lt "$lo" ] || [ "$b" -gt "$hi" ]; then continue; fi
      i=${#SL_TO[@]}
      if [ "$ok" -eq 1 ] && ! span_ok "$(((a + b) / 2))" "$2"; then ok=0; fi
      if span_ok "$b" "$2"; then
        if [ "$ok" -eq 1 ]; then SL_TO[i - 1]=$b; else SL_FROM+=("$b") SL_TO+=("$b"); fi
        ok=1
      else
        ok=0
      fi
      a=$b
    done < <(printf '%s\n' $edges | sort -n -u)
    [ "${#SL_TO[@]}" -eq 0 ] || return 0
  done
  return 1
}

# How many slots a line names before it only counts them.
SLOTS_SAID=6
STARTS=null STARTS_SAY=()
span_starts() {  # <now> <estimate 0|1> <step>=<seconds>...
  local now=$1 est=$2 item step sec rest i n cnt iso iso2 e s w what say why after a="" first=1 names
  local -a items=()
  shift 2
  items=("$@")
  STARTS_SAY=()
  apt_ranges
  windows_ahead "$now"
  for n in ${items[@]+"${!items[@]}"}; do
    item=${items[$n]}
    step=${item%%=*} sec=${item#*=} rest=0 names="" e="" s="" why="" say="" w=null
    # What follows it in the run. The bulk's own span holds the rest already.
    if [ "$step" != bulk ]; then
      for after in "${items[@]:$((n + 1))}"; do
        rest=$((rest + ${after#*=})) names="$names, ${after%%=*}"
      done
      names=${names#, }
    fi
    case $step in
      bulk) what="the bulk, whose span holds the rest of the run" ;;
      reboot) what="the reboot chain" ;;
      *) what="held step $step" ;;
    esac
    jadds e step "$step"
    jaddn e expected_seconds "$sec"
    i=0
    if [ "$est" -eq 1 ] && [ "$first" -eq 0 ]; then i=1; fi
    jaddb e estimate "$i"
    first=0
    if span_slots "$now" "$sec"; then
      for i in "${!SL_TO[@]}"; do
        iso_utc iso "${SL_FROM[$i]}"
        iso_utc iso2 "${SL_TO[$i]}"
        after=""
        jadds after from "$iso"
        jadds after to "$iso2"
        jpush s "{$after}"
        if [ "$i" -lt "$SLOTS_SAID" ]; then say="$say, $iso to $iso2"; fi
      done
      cnt=${#SL_TO[@]}
      jadd e slots "[$s]"
      jadds e latest_start "$iso2"
      iso=$iso2
      [ "$cnt" -le "$SLOTS_SAID" ] || say="$say, and $((cnt - SLOTS_SAID)) more"
      if [ "$cnt" -gt 1 ]; then say="in $cnt start slots (${say#, })"; else iso_utc say "${SL_FROM[0]}" && say="from $say"; fi
      say="$what ($sec s expected) can start $say, and no later than $iso"
      if [ "$rest" -gt 0 ]; then
        if span_slots "$now" "$((sec + rest))"; then
          iso_utc iso2 "${SL_TO[$((${#SL_TO[@]} - 1))]}"
          say="$say; by $iso2 to leave room for what follows it ($names)"
        else
          iso2=""
          say="$say; no start leaves room for what follows it ($names)"
        fi
        w=""
        jaddn w expected_seconds "$((sec + rest))"
        jaddsn w latest_start "$iso2"
        w="{$w}"
      fi
    else
      if [ "${#SW_FROM[@]}" -eq 0 ]; then
        why="no window is open or ahead, so set one of at least $sec s, clear of every quiet range"
      else
        iso_utc iso "${SW_FROM[0]}"
        iso_utc iso2 "${SW_TO[0]}"
        why="no window open or ahead has a start slot long enough: the first is $iso to $iso2"
      fi
      jadd e slots "[]"
      jadd e latest_start null
      say="$what ($sec s expected) has no start slot: $why"
    fi
    jadd e with_rest "$w"
    jaddsn e why "$why"
    jadds e say "$say"
    jpush a "{$e}"
    STARTS_SAY+=("$say")
  done
  STARTS="[$a]"
}

# A run's steps still to come, in the knob's order, as span_starts takes
# them: STEPS_AHEAD.
STEPS_AHEAD=()
steps_ahead() {  # <held steps still to come> <seconds of each> <reboot: 0 due, 1 not, 2 unknown>
  local r g seen=""
  for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
    g=${r%%"$KNOB_US"*}
    if in_words "$g" "$1" && ! in_words "$g" "$seen"; then STEPS_AHEAD+=("$g=$2") seen="$seen $g"; fi
  done
  [ "$3" -eq 1 ] || STEPS_AHEAD+=("reboot=$CHAIN_SPAN")
}
