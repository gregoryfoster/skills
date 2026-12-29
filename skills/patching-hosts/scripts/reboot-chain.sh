#!/usr/bin/env bash
# reboot-chain.sh — write a run's reboot chain as a root script, and launch
# it detached, so the operator's disconnect can't cut it off.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: bash reboot-chain.sh --run DIR [--approve] [--plan FILE | --standing]
                            [--delay SECONDS] [--expect SECONDS]
                            [--config FILE] [--host NAME]
                            [--today YYYY-MM-DD]

Writes the reboot chain in references/reboot-and-record.md section 5 into
the run's directory, as a 0700 root script, records its unit, and launches
it detached, with what's left of the delay once the gate has run:
  systemd-run --unit=patching-hosts-reboot-<UTC> --on-active=<left>
              --timer-property=AccuracySec=1s
By default the transient timer fired 41 s late. Without --approve it changes
nothing, and prints the chain: every command it would run, the knob's
inflight commands verbatim, so the owner approves exactly what runs
(approval 3(b)).

The chain, logged to the run's reboot-chain.log, root's only:
  1. the gate again: no package manager running, and every inflight command
     prints 0, run as the user recorded here, never as root. Otherwise it
     reads it again each second, for up to 60 s, logging each busy read,
     then stops nothing and ends: a short oneshot is waited out, a long one
     isn't overridden;
  2. stop each restarter, then each service;
  3. a checkpoint, then stop each data store (Postgres: CHECKPOINT; Redis:
     SAVE first only where its file sets no save points and no appendonly,
     or can't be read, so its stop wouldn't persist it);
  4. journalctl --sync;
  5. copy the volatile journal into the run, last, so it holds every stop
     line, and read it back: it's the only record of the shutdown. A
     persistent journal survives the boot, so it isn't copied: a copy would
     land on the disk the data stores boot from. Each source is copied only
     where it fits: its du -sk, plus a 131072 KiB floor, within the free
     space under the run's directory (df -Pk). Otherwise, or where either
     can't be read, the chain logs why and copies nothing of it, and a copy
     that fails part-way is removed, so no partial copy fills the disk the
     host boots from. One made whole but not read back is kept, and logged
     so;
  6. sync, then systemctl reboot. In-guest only: a platform restart is a
     hard reset.
After a stop, nothing aborts it: the host comes back with what it stopped.

Options:
  --run DIR          the run's directory, an absolute path (required)
  --approve          the owner's approval of the reboot, 3(b): given in the
                     host's own session, or, with --plan, by a plan
                     approved off the host (references/executor.md)
  --plan FILE        a fleet executor's plan: it must cover this host, not
                     have passed its not-after, and say reboot yes
  --standing         the approval is the knob's standing line for the lane
                     the run's bulk ran in, read from its dry-run record:
                     refused when that can't be read, when no unexpired
                     line covers the lane, when the run's bulk didn't run
                     under that lane's line, as its approval record says,
                     or when the line says no-reboot, defer-reboot (its
                     bulk left the reboot owed to a plan or a session), or
                     no-datastore where the knob declares a data store,
                     which the chain stops
  --delay SECONDS    the seconds from reboot-chain.sh's start to the chain's
                     (default 120). The gate's own time comes out of it, so
                     the chain starts where its span was gated from. Where
                     the knob has an inflight line, work that starts inside
                     it can abort the chain, and next says so (#900)
  --expect SECONDS   how long the boot and the post-boot checks take
                     (default 600). The span is the delay, the gate's 60 s
                     of re-reads at the chain's start, and this. The default
                     holds probe.sh --post-boot's wait at its own default,
                     --health-within 300: raise both by as much (#932)
  --config FILE      the knob (default: .skills/patching-hosts at the root of
                     the repo around the current directory, or in the
                     current directory outside a repo). One given is kept
                     in the run's directory, root's at 600, as
                     knob-<sha256's first 12>, reboot_chain.knob_copy, and
                     next's post-boot command names that copy (#681)
  --host NAME        whose knob sections apply (default: `hostname`)
  --today YYYY-MM-DD the date exceptions expire against (default: today, UTC)
  -h, --help         show this help

It refuses (exit 3) for each reason under refused, among them: without
--approve; on a report-only host; without root, or as root with no invoking
user while the knob has inflight, health or recovery commands (run it through sudo
from your own account); when systemd-run, systemctl, journalctl, pgrep or
runuser isn't on PATH, or ss with a Redis datastore; when --run doesn't
exist or isn't mode 0700; when the run aborted at a step; while the run's
chain is scheduled or running, or once one ran and didn't end in ABORT (an
aborted one stopped nothing, and may go again); when the span isn't wholly
inside one window or meets a quiet range; while a package manager runs or an
inflight command prints anything but 0; when a Postgres datastore's cluster
can't be found, isn't online, or its port can't be read, so a stopped
cluster blocks the reboot; when a running Redis's unit isn't the process ss
finds listening at its address, or the chain must SAVE it and has no login
to (an aclfile or a user line in its config sets the users, and its
datastore line has no user and key file), or its key file can't be read as
root; and when a Qdrant's unit isn't active or its
container isn't running.

Output: one JSON object on stdout. Keys: reboot_chain, refused, gate, chain
(its lines), launched (with fires_at, and outcome: the command that shows
the chain's log, to run once fires_at has passed), tmp (the tmpfiles rule
for /tmp, and whether the boot empties it), tmp_staged (what the boot will
empty: none where the rule keeps /tmp), next.

Exit codes:
  0  the chain is launched
  1  nothing is scheduled: the chain or its unit's record couldn't be
     written, systemd-run failed, or the gate took the whole delay
  2  usage error, an unreadable knob, or a library or probe.sh missing:
     nothing on stdout
  3  refused: nothing was changed
USAGE
}

approve=0 run="" planf="" standing=0 config="" config_given=0 host="" today="" delay=120 expect=600
# The chain's gate reads a busy host again each second for up to this long
# before it aborts (#646): co-status's chain fired as a 60 s timer's 3 s
# sweep began, aborted, and told no one. Its span holds the wait.
CHAIN_WAIT=60
while [ "$#" -gt 0 ]; do
  case $1 in
    --run | --delay | --expect | --config | --host | --today | --plan)
      [ "$#" -ge 2 ] || { echo "ERROR $1 needs a value" >&2; exit 2; }
      case $1 in
        --run) run=$2 ;;
        --delay) delay=$2 ;;
        --expect) expect=$2 ;;
        --config) config=$2 config_given=1 ;;
        --host) host=$2 ;;
        --today) today=$2 ;;
        --plan)
          planf=$2
          # An empty one would read as no plan, and the session's approval
          # (CR 2533).
          [ -n "$planf" ] || { echo "ERROR --plan takes a file: the plan an executor carries" >&2; exit 2; } ;;
      esac
      shift 2 ;;
    --approve) approve=1; shift ;;
    --standing) standing=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done
if [ -n "$planf" ] && [ "$standing" -eq 1 ]; then
  echo "ERROR --plan and --standing are two forms of the owner's approval: pass one" >&2
  exit 2
fi

if [ -z "$run" ]; then
  echo "ERROR --run DIR is required: the chain, its log and the journal copy go in the run's directory" >&2
  exit 2
fi
case $run in
  /*) ;;
  *) echo "ERROR --run takes an absolute path" >&2; exit 2 ;;
esac
case $run$config$planf in *[[:cntrl:]]*)
  echo "ERROR an argument holds a control character" >&2
  exit 2 ;;
esac
for _v in "$delay" "$expect"; do
  case $_v in
    '' | *[!0-9]* | 0) echo "ERROR --delay and --expect take a number of seconds, 1 or more" >&2; exit 2 ;;
  esac
done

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
for _lib in _knob-lib.sh _probe-lib.sh _span-lib.sh _gate-lib.sh _plan-lib.sh probe.sh; do
  if [ -z "$_libdir" ] || [ ! -f "$_libdir/$_lib" ]; then
    echo "ERROR $_lib not found next to $_self" >&2
    exit 2
  fi
done
# shellcheck source=_knob-lib.sh
. "$_libdir/_knob-lib.sh"
# shellcheck source=_probe-lib.sh
. "$_libdir/_probe-lib.sh"
ME=reboot-chain
# shellcheck source=_span-lib.sh
. "$_libdir/_span-lib.sh"
# shellcheck source=_gate-lib.sh
. "$_libdir/_gate-lib.sh"
# shellcheck source=_plan-lib.sh
. "$_libdir/_plan-lib.sh"

# Every line parsed below is C-locale output, and so is the JSON builder's
# '?' for a byte that isn't printable ASCII.
export LC_ALL=C

[ -n "$host" ] || host=$(hostname)
if [ -z "$config" ]; then
  config="$(git rev-parse --show-toplevel 2>/dev/null || pwd)/.skills/patching-hosts"
fi
[ -n "$today" ] || today=$(date -u +%Y-%m-%d)

# Called plainly, never in a condition: bash turns errexit off for everything
# a condition runs (read-knob.sh's note). A return of 2 exits 2 here.
knob_load "$config" "$host" "$today"
probe_init /
trap 'rm -rf "$P_TMP"' EXIT
# It acts on the running system, never on a tree.
P_LIVE=1

stamp=""
iso_utc stamp "$P_NOW"
stamp=${stamp//[-:]/}
unit=patching-hosts-reboot-$stamp
script=$run/reboot-chain.sh
log=$run/reboot-chain.log
# What shows the chain's outcome: its log is root's only (#646).
outcome="sudo tail -n 5 \"$log\""

# --- the gate -------------------------------------------------------------------
# No function here ends on a bare `[ … ] && …`: a function that returns
# non-zero stops the script under errexit, wherever it is called plainly.
J_GATE="" J_LAUNCHED=null
NEXT=()

gate_host() {
  local why t r
  local -a f=()
  [ "$approve" -eq 1 ] ||
    refuse "no --approve: the owner approves the reboot, 3(b), in the host's own session, by a plan that covers it, or by the knob's standing line (references/executor.md). The chain is below, every command it would run"
  for why in ${KNOB_REPORT_ONLY_WHY[@]+"${KNOB_REPORT_ONLY_WHY[@]}"}; do
    refuse "report-only: $why"
  done
  if [ "$P_PRIV" = none ]; then
    refuse "no root: run reboot-chain.sh as root, or as a user sudo -n lets through"
  fi
  for t in systemd-run systemctl journalctl pgrep runuser; do
    have "$t" || refuse "$t isn't on PATH"
  done
  # ss reads which process listens at a Redis's address (#379, CR 239).
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    if [ "${f[0]}" = redis ]; then
      have ss || refuse "ss isn't on PATH, and the knob declares a Redis datastore"
      break
    fi
  done
}

gate_run() {
  local mode out s r rest failed="" u l last="" e=""
  [ "$P_PRIV" != none ] || return 0
  if ! root_has "$run"; then
    refuse "$run doesn't exist: the chain belongs to a run, after its last step"
    return 0
  fi
  file_mode mode "$run"
  [ "$mode" = 0700 ] || refuse "$run is mode ${mode:-unknown}, not 0700: a run's records are root-only"
  if root_read out "$run/steps"; then
    while read -r s r rest; do
      [ -n "$s" ] || continue
      [ "$r" = ok ] || failed=$s
    done <<<"$out"
  fi
  if [ -n "$failed" ]; then
    refuse "the run aborted at $failed: no reboot until the owner decides (run.md, Abort branch)"
  fi
  # A chain launched before goes again only where it stopped nothing: its
  # log ends in ABORT, or it never started, since a boot drops a timer that
  # hasn't fired.
  if root_read out "$run/reboot-chain.unit"; then
    u=${out%% *}
    if root_read l "$log"; then last=${l##*$'\n'}; fi
    jadds e unit "$u"
    jaddsn e last_line "$last"
    jadd J_GATE earlier_chain "{$e}"
    if chain_active "$u"; then
      refuse "this run's chain, ${CHAIN_STATE% *}, is ${CHAIN_STATE##* }: it's scheduled or running. Read $log"
    elif [ -n "$last" ] && [[ $last != *" ABORT: "* ]]; then
      refuse "this run's chain, $u, ran and didn't end in ABORT, so it stopped what it stops (its log ends: $last). Read $log"
    fi
  fi
}

gate_packages() {
  local who=""
  package_manager who
  if [ -n "$who" ]; then
    refuse "$who is running: a reboot now could cut it off mid-dpkg. Wait for it to end"
  fi
  jaddsn J_GATE package_manager_running "$who"
}

# Each data store's checkpoint and stop: a Postgres cluster's port, for
# Redis its address and the file that holds any password, and for Qdrant
# nothing to checkpoint: its container's stop is its clean shutdown (#367).
DS_LINES=()
gate_datastores() {
  local r u port a="" e seen="" rc qc out ru rk persist who why
  local -a f=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name u "${f[1]}"
    in_words "$u" "$seen" && continue
    seen="$seen $u"
    e=""
    jadds e unit "$u"
    if [ "${f[0]}" = postgres ]; then
      port=""
      if ! pg_port port "$u"; then
        refuse "datastore postgres $u: $PG_WHY"
        continue
      fi
      jaddn e port "$port"
      DS_LINES+=("postgres $u $port")
    elif [ "${f[0]}" = qdrant ]; then
      read -r qc _ <<<"${f[2]}"
      jadds e container "$qc"
      U_ActiveState=""
      unit_show "$u" ActiveState || true
      if [ "$U_ActiveState" != active ]; then
        refuse "datastore qdrant $u is ${U_ActiveState:-unknown}, not active: start it, and check its collections, before the reboot"
        continue
      fi
      capture out as_root docker inspect -f '{{.State.Running}}' "$qc"
      if [ "$CAP_RC" -ne 0 ] || [ "$out" != true ]; then
        refuse "datastore qdrant $u: its container $qc isn't running (docker inspect: ${out:-${CAP_ERR:-no answer}})"
        continue
      fi
      DS_LINES+=("qdrant $u")
    else
      read -r ru rk <<<"${f[2]:-}" || true
      redis_conn "$u" "$ru" "$rk"
      # The chain would check and save another Redis. One that isn't running
      # has nothing to save.
      rc=0
      redis_owned "$u" || rc=$?
      if [ "$rc" -eq 1 ]; then
        refuse "datastore redis $u: $REDIS_WHY"
        continue
      fi
      jadds e address "${REDIS_ARGS[*]}"
      # Its stop persists it under appendonly yes, which fsyncs the AOF,
      # or with save points, which save the RDB file (measured on 7.0): no
      # login then. Only one with neither, or unknown, is saved first, and
      # that needs a login the chain can make (#379).
      redis_persistence persist
      jadds e persistence "$persist"
      # One that isn't running at the gate has nothing to save then, and
      # needs no login to pass it. Its stop wouldn't persist it, so the chain
      # asks again at the stop, in case it started since (CR 240).
      if [ "$rc" -eq 2 ]; then
        jaddb e running 0
        case $persist in
          none | unknown)
            if [ "$REDIS_LOGIN" = none ]; then
              persist=stopped-nologin
            elif ! redis_key_ok; then
              # Its own reason, at the stop (CR 243).
              persist=stopped-nokey
            else
              persist=stopped-$persist
            fi ;;
        esac
      fi
      case $persist in
        none | unknown)
          if [ "$REDIS_LOGIN" = none ]; then
            if [ "$persist" = none ]; then
              why="its file sets no save points and no appendonly, so the chain must SAVE it before the stop"
            elif [ "$RC_READ" -eq 0 ]; then
              why="$RC_CONF couldn't be read as root, so the chain must ask it at the stop whether it saves"
            else
              why="$RC_CONF has an include, which may set how it persists, so the chain must ask it at the stop whether it saves"
            fi
            redis_as who
            refuse "datastore redis $u: $why, and it would log in as $who. Give its datastore line a user and key file (datastore redis <unit> <user> <key-file>)"
            continue
          fi
          if ! redis_key_ok; then
            refuse "datastore redis $u: $REDIS_WHY"
            continue
          fi ;;
      esac
      # The chain runs the client only to SAVE or ask: a Valkey's is
      # valkey-cli, and valkey-tools ships no redis-cli (#706).
      case $persist in
        none | unknown | stopped-none | stopped-unknown)
          if ! have "$REDIS_CLI"; then
            refuse "datastore redis $u: the chain must SAVE it before its stop, and $REDIS_CLI isn't on PATH"
            continue
          fi ;;
      esac
      DS_LINES+=("redis $u $persist ${REDIS_CONF:--} $REDIS_LOGIN ${REDIS_USER:--} ${REDIS_KEY:--} $REDIS_CLI ${REDIS_ARGS[*]}")
    fi
    jpush a "{$e}"
  done
  jadd J_GATE datastores "[$a]"
}

emit() {
  local o="" a="" r
  jadds a run "$run"
  jadds a script "$script"
  jadds a log "$log"
  jadds a unit "$unit"
  jaddn a delay_seconds "$delay"
  jaddn a gate_wait_seconds "$CHAIN_WAIT"
  jaddb a approved "$approve"
  plan_approval r "$approve" "$planf" "$standing"
  jadd a approval "$r"
  jadds a host "$host"
  jadds a knob "$config"
  jadd a knob_copy "$KNOB_COPY_J"
  jadd o reboot_chain "{$a}"
  a=""
  for r in ${REFUSED[@]+"${REFUSED[@]}"}; do jpushs a "$r"; done
  jadd o refused "[$a]"
  jadd o gate "{$J_GATE}"
  a=""
  while IFS= read -r r; do jpushs a "$r"; done <<<"${CHAIN%$'\n'}"
  jadd o chain "[$a]"
  jadd o launched "$J_LAUNCHED"
  jadd o tmp "{$J_TMPRULE}"
  jadd o tmp_staged "$J_TMP"
  a=""
  for r in ${NEXT[@]+"${NEXT[@]}"}; do jpushs a "$r"; done
  jadd o next "[$a]"
  printf '{%s}\n' "$o"
}

# --- the chain ------------------------------------------------------------------
# Written as sh, every value quoted, so the text the owner approves is the
# text that runs. It runs as root, under systemd-run.
CHAIN=""
c() { CHAIN="$CHAIN$*"$'\n'; }

# Single quotes, the log's words too: a unit's name is the knob's, and a
# $( ) in it would run as root.
stop_line() {  # <unit>
  local q m x
  sq q "$1"
  sq m "stop $1"
  sq x "stop $1 failed"
  c "say $m; systemctl stop -- $q || say $x"
}

# The chain is sh text, written literally: its expansions are its own.
# shellcheck disable=SC2016
write_chain() {
  local r q u kind conf rest l cmd user t m x ra pw persist login ruser rkey cli guard why
  local -a f=() w=()
  sq q "$log"
  c '#!/bin/sh'
  c "# The reboot chain for $host, run $run: approval 3(b)."
  c "# Written by reboot-chain.sh. Every command it runs is below."
  c 'set -u'
  c 'set -f'
  c '# Its log holds journal lines, and a journal can hold secrets.'
  c 'umask 077'
  c "LOG=$q"
  sq q "$run/journal"
  c "JOURNAL=$q"
  c "JOURNAL_DIRS='/run/log/journal'"
  c 'exec >>"$LOG" 2>&1'
  c "say() { printf '%s %s\\n' \"\$(date -u +%Y-%m-%dT%H:%M:%SZ)\" \"\$*\"; }"
  c 'abort() { say "ABORT: $*. Nothing was stopped."; exit 1; }'
  c 'say start'
  c ''
  c "# 1. The gate again. While it reads busy, it's read again each second, for up"
  c "# to $CHAIN_WAIT s, each busy read logged: a short oneshot is waited out, and a"
  c "# long one isn't overridden. Each read follows a 1 s sleep, so the reads"
  c "# count the seconds where the clock can't be read."
  c "WAIT=$CHAIN_WAIT"
  c 'gate() {'
  c '  BUSY=""'
  c '  # No package manager running:'
  sq q "$PKG_RE"
  c "  if pgrep -x 'dpkg|apt|apt-get' >/dev/null || pgrep -f $q >/dev/null; then BUSY='a package manager is running'; return; fi"
  user=$P_KNOB_USER
  if [ "${#KNOB_INFLIGHT[@]}" -gt 0 ]; then
    sq u "$user"
    t=""
    if have timeout; then t="timeout -k $KNOB_CMD_KILL_AFTER $KNOB_CMD_TIMEOUT "; fi
    c "  # Every inflight command prints 0, run as $user, never as root:"
    for r in "${KNOB_INFLIGHT[@]}"; do
      IFS=$KNOB_US read -r -a f <<<"$r"
      cmd=${f[0]} l=${f[1]}
      sq q "$cmd"
      c "  # knob line $l: $cmd"
      c "  out=\$(runuser -u $u -- ${t}sh -c $q 2>/dev/null); rc=\$?"
      c '  set -- $out'
      c "  if [ \"\$rc\" -ne 0 ] || [ \"\$#\" -ne 1 ] || [ \"\$1\" != 0 ]; then BUSY=\"inflight (knob line $l) exited \$rc and printed: \$*\"; return; fi"
    done
  fi
  c '}'
  c 'T0=$(date +%s 2>/dev/null) || T0=""'
  c 'n=0'
  c 'while gate; [ -n "$BUSY" ]; do'
  c '  now=$(date +%s 2>/dev/null) || now=""'
  c '  waited=$n'
  c '  case "$T0:$now" in'
  c '    *[!0-9:]* | :* | *:) ;;'
  c '    *) [ $((now - T0)) -le "$n" ] || waited=$((now - T0)) ;;'
  c '  esac'
  c '  if [ "$waited" -ge "$WAIT" ]; then say "the gate still read busy after $waited s and $((n + 1)) reads"; abort "$BUSY"; fi'
  c '  say "busy: $BUSY. Read again in 1 s ($waited of $WAIT s)"'
  c '  n=$((n + 1))'
  c '  sleep 1'
  c 'done'
  c 'say "gate passed"'
  c ''
  c '# 2. Each restarter, then each service.'
  for r in ${KNOB_RESTARTER[@]+"${KNOB_RESTARTER[@]}"} ${KNOB_SERVICE[@]+"${KNOB_SERVICE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name u "${f[0]}"
    stop_line "$u"
  done
  c ''
  c '# 3. A checkpoint, then each data store.'
  for r in ${DS_LINES[@]+"${DS_LINES[@]}"}; do
    # "postgres <unit> <port>", "redis <unit> <persistence> <conf or ->
    # <login> <user or -> <key file or -> <client> <its words>", or
    # "qdrant <unit>".
    read -r kind u conf rest <<<"$r"
    if [ "$kind" = qdrant ]; then
      c "# Its container's stop is Qdrant's clean shutdown: no checkpoint."
    elif [ "$kind" = postgres ]; then
      # pg_port's port is a number.
      sq m "checkpoint $u"
      c "say $m; runuser -u postgres -- psql -XAtq -p $conf -d postgres -c CHECKPOINT || say \"CHECKPOINT failed: the stop checkpoints anyway\""
    else
      persist=$conf guard=""
      read -r conf login ruser rkey cli rest <<<"$rest"
      case $persist in
        aof)
          c "# Its stop fsyncs its AOF (appendonly yes, as its file says): no SAVE, and no login."
          stop_line "$u"
          continue ;;
        rdb)
          c "# Its stop saves the RDB file (its file's save points): no SAVE, and no login."
          stop_line "$u"
          continue ;;
        stopped-nologin | stopped-nokey)
          sq x "$u"
          if [ "$persist" = stopped-nokey ]; then
            why="its key file $rkey can't be read as root"
          else
            why="the chain has no login to SAVE it"
          fi
          sq m "$u started since the gate, and its stop may persist nothing it holds: $why"
          c "# It wasn't running at the gate, and $why."
          c "if systemctl is-active --quiet $x; then say $m; fi"
          stop_line "$u"
          continue ;;
        stopped-*)
          persist=${persist#stopped-}
          sq guard "$u" ;;
      esac
      # The address and the socket come from redis.conf, which the redis
      # user can write: each one quoted.
      read -r -a w <<<"$rest"
      ra=""
      if [ "$login" = key ]; then
        sq x "$ruser"
        ra=" --user $x"
      fi
      for x in ${w[@]+"${w[@]}"}; do
        case $x in -h | -p | -s) ;; *) sq x "$x" ;; esac
        ra="$ra $x"
      done
      if [ "$login" = key ]; then
        # The knob's user, with its key file, decrypted by systemd-creds
        # where it's an encrypted credential: read as redis_cli reads it.
        sq l "$rkey"
        case $rkey in
          "$REDIS_CREDSTORE"*) c "REDISCLI_AUTH=\$(systemd-creds decrypt $l - 2>/dev/null)" ;;
          *) c "REDISCLI_AUTH=\$(cat -- $l 2>/dev/null)" ;;
        esac
        c '[ -n "$REDISCLI_AUTH" ] && export REDISCLI_AUTH || unset REDISCLI_AUTH'
      elif [ "$conf" != - ]; then
        # Read as redis_cli reads it, and as Redis does.
        sq l "$conf"
        sq pw "$REDIS_PW_SED"
        c "REDISCLI_AUTH=\$(sed $pw $l 2>/dev/null | tail -n 1)"
        c '[ -n "$REDISCLI_AUTH" ] && export REDISCLI_AUTH || unset REDISCLI_AUTH'
      else
        # No file to read one from, and the last Redis's isn't this one's.
        c 'unset REDISCLI_AUTH'
      fi
      # The client exits 0 on an error reply, and prints it on stdout; an
      # AUTH warning goes to stderr, which is the log (measured on 7.0). So
      # stdout alone says whether the SAVE took.
      sq m "SAVE $u"
      if [ -n "$guard" ]; then
        c "# It wasn't running at the gate: saved only if it started since."
        c "if systemctl is-active --quiet $guard; then"
      fi
      if [ "$persist" = none ]; then
        c "# Its file sets no save points and no appendonly: its stop would save nothing."
        c "say $m; reply=\$($cli$ra SAVE); [ \"\$reply\" = OK ] || say \"SAVE failed: \$reply\""
      else
        c "# Whether its stop saves can't be read from its file: asked now."
        c "if [ -z \"\$($cli$ra CONFIG GET save | sed -n 2p)\" ] && [ \"\$($cli$ra CONFIG GET appendonly | sed -n 2p)\" != yes ]; then say $m; reply=\$($cli$ra SAVE); [ \"\$reply\" = OK ] || say \"SAVE failed: \$reply\"; fi"
      fi
      if [ -n "$guard" ]; then c 'fi'; fi
    fi
    stop_line "$u"
  done
  c ''
  c '# 4.'
  c 'journalctl --sync'
  c "# Which journal this life's lines are in: journald's own open file, since"
  c '# /etc/machine-id can already hold the ID the next boot writes under (#822).'
  c 'PROC=/proc'
  c 'p=$(systemctl show -p MainPID --value systemd-journald.service 2>/dev/null) || p=""'
  c 'j=$(ls -l "$PROC/${p:-0}/fd" 2>/dev/null | sed -n '"'"'s#^.* -> \(/.*\)/system\.journal$#\1#p'"'"' | head -n 1) || j=""'
  c 'if [ -n "$j" ]; then say "journald'"'"'s open journal: $j"; else say "journald'"'"'s open journal couldn'"'"'t be read"; fi'
  c ''
  c '# 5. The volatile journal, last, so it holds every stop line, readable by'
  c '# root only. A persistent one, in /var/log/journal, survives the boot, and'
  c '# a copy of it would land on the disk the data stores boot from.'
  c "# Each is copied only where it fits with $SPACE_FLOOR_KIB KiB left free, and a"
  c '# copy that fails is removed: a partial one would fill the disk the host'
  c '# boots from. One made whole but not read back is kept: it is still the'
  c '# only record of the stops.'
  c "FLOOR=$SPACE_FLOOR_KIB"
  c 'install -d -m 700 "$JOURNAL"'
  c 'for d in $JOURNAL_DIRS; do'
  c '  if [ -z "$(ls -A "$d" 2>/dev/null)" ]; then say "$d holds no journal: a persistent one survives the boot"; continue; fi'
  c '  t=$JOURNAL/$(printf %s "$d" | tr / _)'
  c '  need=$(du -sk "$d" 2>/dev/null) || need=""'
  c '  set -- $need'
  c '  need=${1-}'
  c '  free=$(df -Pk "$JOURNAL" 2>/dev/null | sed -n 2p) || free=""'
  c '  set -- $free'
  c '  free=${4-}'
  c '  case "${need:-x}:${free:-x}" in'
  c '    *[!0-9:]*) say "the size of $d, or the free space under $JOURNAL, couldn'"'"'t be read: not copied, so no copy fills the disk the host boots from"; continue ;;'
  c '  esac'
  c '  if [ $((need + FLOOR)) -gt "$free" ]; then'
  c '    say "$d holds $need KiB, and $JOURNAL has $free KiB free: not copied, so the boot keeps $FLOOR KiB"'
  c '    continue'
  c '  fi'
  c '  if install -d -m 700 "$t" && cp -a "$d/." "$t/" && chmod -R go-rwx "$t"; then'
  c '    if journalctl -D "$t" -n 5 --no-pager; then'
  c '      say "journal $d copied to $t, and read back"'
  c '    else'
  c '      say "journal $d copied to $t, but it couldn'"'"'t be read back: kept, as the shutdown'"'"'s only record"'
  c '    fi'
  c '  else'
  c '    rm -rf -- "$t"'
  c '    say "the copy of $d failed, and what it copied is removed: the shutdown has no record of its own"'
  c '  fi'
  c 'done'
  c ''
  c '# 6. In-guest only: a platform restart is a hard reset.'
  c 'sync'
  c 'say reboot'
  c 'systemctl reboot'
}

gate_host
plan_gate_record "$approve" "$planf" "$host" 1 "$run"
standing_gate_record "$approve" "$standing" "$run" 1
gate_run
# The chain's gate may wait CHAIN_WAIT before its stops (#646).
gate_span "$((delay + CHAIN_WAIT + expect))"
plan_span_gate "$approve" "$planf"
gate_packages
gate_datastores
# Last, so its reading is the freshest.
gate_inflight
write_chain

# What the boot will empty: anything staged under /tmp, but this script's
# own scratch directory, which goes when it exits. Where the rule keeps /tmp
# nothing is, and a list of it would read as data the boot loses (#355).
J_TMP="" J_TMPRULE="" _a="" TMP_N=0
tmp_rule
jaddsn J_TMPRULE rule "$TMP_RULE"
jaddsn J_TMPRULE rule_file "$TMP_RULE_FILE"
jaddb J_TMPRULE cleared_at_boot "$TMP_CLEARED"
if [ "$TMP_CLEARED" != 0 ]; then
  while IFS= read -r _f; do
    [ -n "$_f" ] || continue
    [ "$_f" != "$P_TMP" ] || continue
    case ${_f##*/} in systemd-private-* | .*-unix | snap-private-tmp) continue ;; esac
    jpushs _a "$_f"
    TMP_N=$((TMP_N + 1))
  done < <(find "$P_ROOT/tmp" -mindepth 1 -maxdepth 1 2>/dev/null | sort)
fi
J_TMP="[$_a]"

# As an absolute path, so the post-boot command runs from any directory.
case $config in /*) config_abs=$config ;; *) config_abs=$PWD/$config ;; esac

# The launch returns once the timer is set, so the session never sees the
# chain's outcome: these say when to read it, and how (#646).
next_lines() {  # <the chain's fire time, or empty when nothing is scheduled>
  local ab="A last line with ABORT means the chain stopped nothing: read why, then run reboot-chain.sh again once the gate would pass"
  if [ -n "$1" ]; then
    NEXT+=("The chain fires at $1. Read its outcome once that has passed, and do not wait for the session to drop: $outcome. Busy lines are its gate reading again, for up to $CHAIN_WAIT s. $ab.")
  else
    NEXT+=("Once a launched chain's fire time has passed, read its outcome: $outcome. $ab.")
  fi
  # On co-index a client began indexing 78 s into the delay, and the chain
  # aborted (#900). Before the approval too, which covers the delay.
  if [ "${#KNOB_INFLIGHT[@]}" -gt 0 ]; then
    NEXT+=("The knob has an inflight line, so work that starts in the $delay s before the chain fires aborts it, if it's still going $CHAIN_WAIT s after. Where clients start work at any time, a shorter --delay leaves less room for that. It must be longer than this script's own gate takes, which comes out of it, or nothing is scheduled.")
  fi
  # The run's copy of a --config knob, which the boot can't empty (#681).
  NEXT+=("After the boot: bash \"$_libdir/probe.sh\" --post-boot --run \"$run\" --config \"${KNOB_COPY:-$config_abs}\" --host $host (reboot-and-record.md section 6). Run it in the background: it waits for the services to come up, for up to 300 s by default (#932).")
  NEXT+=("The journal copy in $run/journal is a recovery-point file: delete it with the others, on their retention.")
}

# Said where the owner reads before approving, not left in tmp_staged: on
# power-map's run the list was in the JSON, and nobody read it out (#680).
if [ "$TMP_N" -gt 0 ]; then
  _w=paths
  [ "$TMP_N" -ne 1 ] || _w=path
  if [ "$TMP_CLEARED" = 1 ]; then
    NEXT+=("The boot empties /tmp: $TMP_N $_w under it will be gone (tmp_staged lists them). Copy anything to keep, such as a session's notes, before the reboot: a --config knob is kept in the run's directory already.")
  else
    NEXT+=("Whether the boot empties /tmp is unknown: $TMP_N $_w under it may be gone (tmp_staged lists them). Copy anything to keep before the reboot.")
  fi
fi

if [ "${#REFUSED[@]}" -gt 0 ]; then
  for _r in "${REFUSED[@]}"; do echo "reboot-chain: refused: $_r" >&2; done
  # Nothing is written before an approval: an earlier step's copy is named.
  knob_keep "$config_given" "$config" "$run" 0 || true
  [ -z "$KNOB_COPY_NOTE" ] || NEXT+=("$KNOB_COPY_NOTE")
  next_lines ""
  emit
  exit 3
fi

# --- the launch ------------------------------------------------------------------
_o="" _rc=0 _fire=$((P_NOW + delay)) _iso="" _now="" _left=""
if ! knob_keep "$config_given" "$config" "$run" 1; then
  fail "$KNOB_COPY_WHY: nothing is scheduled"
# An absolute path, so no --: BSD chmod reads it as a file.
elif ! printf '%s' "$CHAIN" | root_write "$script" || ! as_root chmod 700 "$script"; then
  fail "$script couldn't be written"
else
  # The span was gated from P_NOW, and every inflight command has run
  # since: the timer gets what's left of the delay, so the chain starts at
  # the time its span was gated from.
  _now=$(date +%s) || _now=""
  is_int "$_now" || _now=$P_NOW
  _left=$((_fire - _now))
  iso_utc _iso "$_fire"
  if [ "$_left" -lt 1 ]; then
    fail "the gate took $((_now - P_NOW)) s, the whole --delay of $delay s: nothing is scheduled. Run reboot-chain.sh again"
  # Recorded before it's launched: a launched chain is always one the
  # earlier-chain gate can see, and one recorded but never launched is
  # inactive with no log, which that gate lets go again.
  elif ! printf '%s %s\n' "$unit" "$_iso" | root_write "$run/reboot-chain.unit"; then
    fail "$run/reboot-chain.unit couldn't be written: nothing is scheduled"
  else
    as_root systemd-run --unit="$unit" --on-active="$_left" --timer-property=AccuracySec=1s "$script" >&2 || _rc=$?
    if [ "$_rc" -ne 0 ]; then
      fail "systemd-run exited $_rc: nothing is scheduled"
      as_root rm -f -- "$run/reboot-chain.unit" || true
    else
      record_skill "$run" reboot-chain "$_libdir"
    fi
  fi
fi
[ -z "$KNOB_COPY_NOTE" ] || NEXT+=("$KNOB_COPY_NOTE")
jaddn _o exit "$_rc"
jadds _o unit "$unit"
jaddn _o on_active_seconds "$_left"
if [ "${#FAILED[@]}" -eq 0 ]; then
  jadds _o fires_at "$_iso"
  jadds _o outcome "$outcome"
  next_lines "$_iso"
else
  jadd _o fires_at null
  jadd _o outcome null
  next_lines ""
fi
_a=""
for _r in ${FAILED[@]+"${FAILED[@]}"}; do jpushs _a "$_r"; done
jadd _o why "[$_a]"
J_LAUNCHED="{$_o}"
emit
[ "${#FAILED[@]}" -eq 0 ] || exit 1
exit 0
