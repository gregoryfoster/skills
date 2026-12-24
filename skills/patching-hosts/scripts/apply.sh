#!/usr/bin/env bash
# apply.sh — run one step of a patch run, gated, and record it as root.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: bash apply.sh --step bulk|<held step> [--approve] [--run DIR]
                     [--plan FILE | --standing]
                     [--lane security|maintenance|origin:<origin>]
                     [--dry-run DIR] [--offnode-sha256 HEX]...
                     [--offnode-object NAME]... [--health-within SECONDS]
                     [--config FILE] [--host NAME] [--today YYYY-MM-DD]

Runs one step of the apply in references/run.md section 3, under the gate before
it, and records it as root in the run's directory. Until every check
passes it changes nothing, and prints why.

Steps:
  bulk         refreshes apt's lists, records the before-versions, downloads
               everything the run takes (#818), holds the
               pending packages of every hold group that its lane takes (the
               dry run's selection, or one whose candidate moved since it;
               #488), runs unattended-upgrade on the rest, and polls the
               health checks. One it left unheld that unattended-upgrade
               took anyway fails it, named (CR 894). Approval 2.
  <held step>  one hold group: postgres, redis, docker, or a step the knob's
               hold lines name. Stops each restarter that was active, then
               releases what the bulk held for it, runs the same command,
               polls the health checks every second, runs each recovery
               line once where the step restarted a declared data store
               (or its start couldn't be read), and starts the
               restarters again: on a green step, or one that failed before
               the upgrade. After a failed upgrade they stay stopped, for
               the owner. Approval 3(a): each group is its own invocation.

Lanes (references/policy.md):
  security     what the host's own unattended-upgrades origins take, which
               must be no wider than -security and the release pocket
               unless exception uu:origins covers more
  maintenance  those, plus Ubuntu's -updates and each origin the knob
               follows, from an APT_CONFIG file in the run's directory. Never
               a pinned or held origin
  origin:<origin>  one origin the knob follows, and nothing else: a
               security bulletin's out-of-cycle window. Its file adds that
               origin, and skips every other pending package
               (Package-Blacklist)
The bulk names the lane; its held steps run the same one.

Every step runs `NEEDRESTART_MODE=l choom -n 0 -- unattended-upgrade -v` as
root, with no memory cap, then runs probe.sh into the run's directory. It
never reboots, unmasks or enables anything, and never holds or releases a
package the owner held. It runs no apt-get remove or purge; the packages
unattended-upgrade auto-removes itself are reported, under
upgrade.auto_removed. A step takes minutes: start it where
nothing cuts it off, in the background, and read its JSON when it ends.

Options:
  --step STEP              bulk, or a held step (required)
  --approve                the owner's approval of this step: given in the
                           host's own session, or, with --plan, by a plan
                           approved off the host (references/executor.md)
  --plan FILE              a fleet executor's plan: the step runs only if it
                           covers this host and this step, hasn't passed its
                           not-after, and the bulk's fresh reading is inside
                           its envelope: strict, or the host section's
                           envelope policy (#753). Without --approve it changes
                           nothing, and gate.plan says what it would decide
  --standing               the approval is the knob's standing line for the
                           step's lane: refused unless an unexpired one
                           covers it, within its limits (no-reboot,
                           no-datastore, no-held, defer-reboot,
                           offnode-log), and the selection holds
                           only what the lane takes. gate.standing says so,
                           with or without --approve. Under defer-reboot
                           the bulk runs where its run would reboot, and
                           writes reboot-deferred in the run: the reboot is
                           owed to a plan or a session. Under offnode-log
                           it names each backup unit's object from the
                           recovery point's record, as a plan's offnode
                           backup-log does (#627)
  --lane LANE              the bulk only: security (the default),
                           maintenance or origin:<origin>
  --run DIR                the run's directory, an absolute path. A held step
                           needs it. On a host that declares a datastore,
                           pass the bulk the directory recovery-point.sh
                           wrote: without --run, the bulk makes
                           /var/backups/patching-hosts-<UTC>, which holds no
                           recovery point
  --dry-run DIR            the bulk only, and required there: the directory
                           probe.sh --dry-run-into wrote, within 24 hours,
                           for the same lane, against lists fetched within
                           24 hours (--refresh-into). Its wall time is a
                           held step's expected duration; the bulk's is
                           three times it, or the knob's bulk-factor times
                           it, rounded up, and its span is the rest of the
                           run (below). Its dry-run.log names what the bulk
                           selects
  --offnode-sha256 HEX     the bulk only: a dump's sha256, typed after the
                           owner checks their own copy off the node. One per
                           dump the recovery point recorded
  --offnode-object NAME    the bulk only: the object a backup unit wrote off
                           the node, typed after the owner confirms it
                           exists. One per backup unit. Under a plan whose
                           section says offnode backup-log, the bulk names
                           each from the recovery point's record instead,
                           and a name typed must be one of those; a plan
                           without it refuses a bulk a backup unit stands
                           in for. A standing line that says offnode-log
                           does the same (references/executor.md)
  --health-within SECONDS  how long the health checks may take to pass twice
                           in a row after a step (default 300), and how
                           long a Qdrant or Redis the step restarted may
                           take to answer its own check after them
  --config FILE            the knob (default: .skills/patching-hosts at the
                           root of the repo around the current directory, or
                           in the current directory outside a repo). One
                           given is kept in the run's directory, root's at
                           600, as knob-<sha256's first 12>: apply.knob_copy
  --host NAME              whose knob sections apply (default: `hostname`)
  --today YYYY-MM-DD       the date exceptions expire against (default:
                           today, UTC)
  -h, --help               show this help

It refuses (exit 3) for each reason under refused, among them: without
--approve; on a report-only host (no knob, no posture line, class
ephemeral, a malformed line, a tie); without root, or as root with no
invoking user while the knob has inflight, health or recovery commands, which never
run as root (run it through sudo from your own account); when a command it
needs isn't on PATH (choom among them); when unattended-upgrade would
reboot by itself (Automatic-Reboot), or would take more than -security
without an unexpired exception uu:origins; in another lane, when the
host's own origins could take an origin the knob holds or pins, or apt
doesn't read the lane's file, or a held step's knob follows other origins
than its bulk did, or origin:<origin> names one the knob doesn't follow;
for the bulk, without --dry-run, or when its summary is missing, failed, is
more than 24 hours old, counted against lists more than 24 hours old or of
unknown age, or counted another lane, or in the one-origin lane,
nothing or not all of the origin's upgrades; when dpkg --audit isn't
clean; when what the step writes wouldn't fit (#390): its download in
the run's archives, and its install growth plus its largest upgrade, unpacked
beside the files it replaces, on /, each filesystem keeping 131072 KiB
free, or a step that would take the disk GC's [sensor] mount to its
alert_at_percent or past it, as its sensor reads use (df's Use%, rounded
up), where /etc/cannobserv/disk-gc/disk-gc.conf is there, or that file
can't be read or parsed (the bulk reads these after
its list refresh, and stops there with nothing held: exit 1); when the
step's span, from now to now plus its expected duration,
isn't wholly inside one window or overlaps a quiet range (a held step's
span is the dry run's wall time, plus --health-within where the knob has
health lines, --health-within more where a datastore line names a Qdrant or
a Redis, and 60 s for each recovery line; the bulk's span is the rest of
the run: itself, at three times the dry run (or the knob's bulk-factor
times it) plus --health-within where the
knob has health lines, each held step its selection reaches, and the
reboot chain's 780 s wherever a kernel, or a package owning a file mapped
by PID 1, dbus, logind, a user@ or a datastore unit's processes, makes a
reboot certain, or one of those maps can't be read, or a reboot is
already due: one of those processes maps a deleted file, or
/run/reboot-required is there; so the bulk also
refuses when the dry run left no dry-run.log); while an
automatic apt run is in progress, or apt-daily-upgrade.timer could start
one inside the span (apt-daily.timer isn't read: on noble its 12-hour
random delay, twice a day, spans the whole day); while the run's reboot
chain is scheduled or
running; when an inflight command prints anything but 0, or exits
non-zero; and for a held step, when the run aborted at an earlier step,
its bulk isn't green, the step already ran, or the run holds nothing for
it. On a host that declares a datastore, the bulk also refuses until the
recovery point began within 24 hours, covers every datastore, and has left
the node: each dump attested by its sha256, and each backup unit, one the
knob declares, run successfully since the recovery point began, with its
object named. A backup unit stands in only for the datastores the record
says it covered, which its knob line must name too: each other datastore
needs its own dump. On a Postgres unit whose datastore lines name more than
one database, the backup line must name the databases it takes, as
<unit>:<db>,<db> (#480), or the bulk refuses.

The run's directory is root-only: 0700, and each file 0600.
  recovery-point   written before the bulk (run.md section 2 has its lines)
  lane.conf        the run's APT_CONFIG, which each step reads: another
                   lane's origins, and the run's own archives (#818)
  dry-run          the dry run's summary, for the held steps' gate
  knob-<sha12>     each --config knob a step ran under, by its sha256 (#681)
  before-versions, before-showhold, before-showauto
  holds            "<step> <package>": each hold the run placed
  hold-versions    "<package> <version> <class>": each held package's candidate
                   after the bulk's list refresh
  steps            one tab-separated line per step that began its upgrade:
                   <step>, ok or failed, when apply.sh started (epoch), and
                   the upgrade's wall seconds and max RSS in KiB, either
                   empty when it wasn't measured
  skill-commits    "<step> <commit> <dirty>": the skill's commit each step
                   ran from, - unread, and dirty, clean or - for its tracked
                   files (#720). recovery-point.sh and reboot-chain.sh add
                   their lines; a probe with the run compares the bulk's
  apt-get-update.log, download.log, <step>.log, <step>.max-rss-kib, <step>-health.log,
  probe-after-<step>.json and .err

Output: one JSON object on stdout, for exits 0, 1 and 3. Keys: apply,
refused, gate (gate.space: the step's download, growth and peak in KiB from
apt's metadata, each filesystem's free and need, and the GC's headroom line,
null without its config), then what the step did: holds (the bulk's with each held
package's candidate against the dry run's version), archives (the bulk's, #818: how
many .debs it reused from the dry run, how many it fetched, and each it
wouldn't reuse; dir null, and why, where it downloads as it installs
instead), installed (what a held step installed of its group), upgrade, health, recovery (a held step's
recovery lines, each run once after its health checks where it restarted a
declared data store: what restarted, what couldn't be read, each line's
exit and whether all passed, or why none ran), qdrant
(each Qdrant datastore, and for one the held step restarted, its counts
against the recovery point's), redis (each Redis datastore, and for one the
held step restarted, what its log says of the shutdown before and the load
after), restarters, verdict (version_moved lists each held package whose
version differs from the one the dry run counted, outside the security lane:
a line for the owner, never a refusal), abort, next and reprobe. The
bulk's upgrade also has uncounted, each package it took that the dry run
didn't count, published since (null where the dry run's selection wasn't
read), and dry_run_age_seconds, the dry run's age at the bulk's start
(#680).

Exit codes:
  0  the step ran, and its verdict is green
  1  the step failed. Before its upgrade (a refresh, a record, a release
     or a stop that failed, or a bulk that wouldn't fit once its lists
     were refreshed), abort.instructions says so: nothing was
     upgraded and the step isn't recorded, so fix what failed and run it
     again. After it: stop. Its abort says what to do, and lists the holds
     the run left and any restarters still stopped. With nothing on
     stdout, it failed before the gate: read stderr
  2  usage error, an unreadable knob, or a library missing: nothing on
     stdout
  3  refused: nothing was changed
  *  any other code: apply.sh failed unexpectedly; read the run's
     directory, if it has one
USAGE
}

step="" approve=0 run="" dryrun="" config="" config_given=0 host="" today="" health_within=300 lane="" planf="" standing=0
attest=() objects=()
while [ "$#" -gt 0 ]; do
  case $1 in
    --step | --run | --lane | --dry-run | --offnode-sha256 | --offnode-object | --health-within | --config | --host | --today | --plan)
      [ "$#" -ge 2 ] || { echo "ERROR $1 needs a value" >&2; exit 2; }
      case $1 in
        --step) step=$2 ;;
        --plan)
          planf=$2
          # An empty one would read as no plan, and the session's approval
          # (CR 2533).
          [ -n "$planf" ] || { echo "ERROR --plan takes a file: the plan an executor carries" >&2; exit 2; } ;;
        --run) run=$2 ;;
        --lane) lane=$2 ;;
        --dry-run) dryrun=$2 ;;
        --offnode-sha256) attest+=("$2") ;;
        --offnode-object) objects+=("$2") ;;
        --health-within) health_within=$2 ;;
        --config) config=$2 config_given=1 ;;
        --host) host=$2 ;;
        --today) today=$2 ;;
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
step_re='^[a-z0-9][a-z0-9-]*$'
sha_re='^[0-9a-f]{64}$'
date_re='^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
if [ -z "$step" ]; then
  echo "ERROR --step is required: bulk, or a held step (see --help)" >&2
  exit 2
fi
if ! [[ $step =~ $step_re ]]; then
  echo "ERROR --step takes bulk or a held step's name: lowercase letters, digits and hyphens" >&2
  exit 2
fi
for _v in "$run" "$dryrun" "$config" "$planf" ${objects[@]+"${objects[@]}"}; do
  case $_v in *[[:cntrl:]]*)
    echo "ERROR an argument holds a control character" >&2
    exit 2 ;;
  esac
done
for _v in ${objects[@]+"${objects[@]}"}; do
  if [ -z "$_v" ]; then
    echo "ERROR --offnode-object takes the object's name" >&2
    exit 2
  fi
done
case $run in
  "" | /*) ;;
  *) echo "ERROR --run takes an absolute path" >&2; exit 2 ;;
esac
case $health_within in
  '' | *[!0-9]* | 0) echo "ERROR --health-within takes a number of seconds, 1 or more" >&2; exit 2 ;;
esac
sums=()
for _v in ${attest[@]+"${attest[@]}"}; do
  _v=$(printf '%s' "$_v" | tr 'A-F' 'a-f')
  if ! [[ $_v =~ $sha_re ]]; then
    echo "ERROR --offnode-sha256 takes a sha256: 64 hex digits" >&2
    exit 2
  fi
  sums+=("$_v")
done
case $lane in
  "" | security | maintenance | origin:?*) ;;
  *) echo "ERROR --lane takes security, maintenance or origin:<an origin the knob follows>" >&2; exit 2 ;;
esac
if [ "$step" != bulk ]; then
  if [ -n "$dryrun$lane" ] || [ "${#sums[@]}" -gt 0 ] || [ "${#objects[@]}" -gt 0 ]; then
    echo "ERROR --lane, --dry-run, --offnode-sha256 and --offnode-object belong to the bulk step: a held step runs its bulk's lane" >&2
    exit 2
  fi
  if [ -z "$run" ]; then
    echo "ERROR a held step needs --run DIR, the run its bulk made" >&2
    exit 2
  fi
fi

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
for _lib in _knob-lib.sh _probe-lib.sh _gate-lib.sh _plan-lib.sh probe.sh; do
  if [ -z "$_libdir" ] || [ ! -f "$_libdir/$_lib" ]; then
    echo "ERROR $_lib not found next to $_self" >&2
    exit 2
  fi
done
# shellcheck source=_knob-lib.sh
. "$_libdir/_knob-lib.sh"
# shellcheck source=_probe-lib.sh
. "$_libdir/_probe-lib.sh"
ME=apply
# shellcheck source=_gate-lib.sh
. "$_libdir/_gate-lib.sh"
# shellcheck source=_plan-lib.sh
. "$_libdir/_plan-lib.sh"

# Every line parsed below is C-locale output, and so is the JSON builder's
# '?' for a byte that isn't printable ASCII.
export LC_ALL=C
# unattended-upgrade reads the host's own configuration, never a caller's.
unset APT_CONFIG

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
# apply.sh acts on the running system, never on a tree, so every reading it
# takes asks that system: the probe's test for an offline tree doesn't apply.
P_LIVE=1
# unit_show sets these by name.
U_Result="" U_ExecMainStartTimestamp="" U_ExecMainExitTimestamp="" U_LoadState="" U_ActiveEnterTimestamp=""

[ -n "$run" ] || default_run run

# The lane: the bulk names it, and each held step runs its bulk's, as the
# dry run that bulk recorded says.
LANE=${lane:-security} _o="" LANE_READ=1
if [ "$step" != bulk ]; then
  # Read from the run, or a standing line's lane is unknown (#673).
  LANE_READ=0
  if [ "$P_PRIV" != none ] && root_read _o "$run/dry-run"; then
    while IFS= read -r _l; do
      case $_l in lane=*) LANE=${_l#lane=} LANE_READ=1 ;; esac
    done <<<"$_o"
  fi
fi
case $LANE in security | maintenance | origin:?*) ;; *) LANE=unknown ;; esac

# A simulation run as root rewrites /var/log/apt/eipp.log.xz, apt's log of
# the last real install, so one after the install overwrote that install's
# own (CR 2779). None writes it.
SIM_NOLOG=(-o Dir::Log::Planner=/dev/null)
SP_GET=(as_root apt-get -s "${SIM_NOLOG[@]}")
# What a step writes is read as root, as its other simulations are.
SS_APT_GET=(as_root apt-get -s "${SIM_NOLOG[@]}")

# --- the gate -------------------------------------------------------------------
# _gate-lib.sh holds refuse and fail, the root-only records, the span and the
# inflight gate. No function here ends on a bare `[ … ] && …`: a function that
# returns non-zero stops the script under errexit, wherever it is called
# plainly.
NEXT=()
J_GATE="" J_HOLDS=null J_ARCHIVES=null J_UPGRADE=null J_HEALTH=null J_RESTARTERS=null J_QDRANT=null J_REDIS=null J_INSTALLED=null
J_RECOVERY=null
# A held group's version that differs from the dry run's (#383).
VERSION_MOVED=()
J_VERDICT=null J_ABORT=null J_REPROBE=null
# What read_stale finds after a step (#699): null until it reads.
J_STALE=null J_STALE_UNREAD=null
STALE_N=0
NOT_IN_EFFECT=() STALE_NEXT=()

HOLD_STEPS=""
for _r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do HOLD_STEPS="$HOLD_STEPS ${_r%%"$KNOB_US"*}"; done
HOLD_STEPS=${HOLD_STEPS# }

gate_host() {
  local why t
  [ "$approve" -eq 1 ] ||
    refuse "no --approve: the owner approves each step, in the host's own session, by a plan that covers it, or by the knob's standing line (run.md, Approvals; references/executor.md)"
  for why in ${KNOB_REPORT_ONLY_WHY[@]+"${KNOB_REPORT_ONLY_WHY[@]}"}; do
    refuse "report-only: $why"
  done
  if [ "$P_PRIV" = none ]; then
    refuse "no root: run apply.sh as root, or as a user sudo -n lets through"
  fi
  for t in apt-get apt-mark dpkg dpkg-query unattended-upgrade systemctl; do
    have "$t" || refuse "$t isn't on PATH"
  done
  have choom ||
    refuse "choom isn't on PATH: the step would inherit this session's OOM adj, which may be -1000, so the kernel would kill a production service first (run.md section 3)"
  if in_words bulk "$HOLD_STEPS"; then
    refuse "the knob names a hold step bulk, the bulk step's own name: rename it"
  fi
  if [ "$step" != bulk ] && ! in_words "$step" "$HOLD_STEPS"; then
    refuse "no hold step $step for this host: its held steps are $HOLD_STEPS"
  fi
}

# unattended-upgrade reboots the host itself once reboot-required appears
# when Automatic-Reboot is true (2.9.1's reboot_if_requested_and_needed). It
# takes no -o, and APT_CONFIG is read before apt.conf.d, so nothing passed
# to it could override the host's setting: the step refuses instead.
HOST_PATTERNS=()
gate_uu() {
  local out line ur="" v n=0 wide="" wide_json="" origins="" o="" excepted=0 r
  local -a f=()
  if ! have apt-config; then
    refuse "apt-config isn't on PATH, so whether unattended-upgrade would reboot, and what it takes, is unknown"
    jadd J_GATE unattended_upgrade null
    return 0
  fi
  capture out apt-config shell UR Unattended-Upgrade::Automatic-Reboot
  if [ "$CAP_RC" -ne 0 ]; then
    refuse "apt-config couldn't be read, so whether unattended-upgrade would reboot, and what it takes, is unknown"
    jadd J_GATE unattended_upgrade null
    return 0
  fi
  while IFS= read -r line; do
    case $line in UR=*) ur=${line#UR=} ur=${ur#\'} ur=${ur%\'} ;; esac
  done <<<"$out"
  # apt's own false values; anything else, apt may read as true.
  case $(printf '%s' "$ur" | tr '[:upper:]' '[:lower:]') in
    '' | 0 | false | no | off | without | disable) ;;
    *) refuse "Unattended-Upgrade::Automatic-Reboot is \"$ur\": unattended-upgrade would reboot the host itself once reboot-required appears, and a step never reboots. Set it to false first: the owner's change" ;;
  esac
  capture out apt-config dump
  if [ "$CAP_RC" -ne 0 ]; then
    refuse "apt-config dump couldn't be read, so what unattended-upgrade takes is unknown"
  fi
  while IFS= read -r line; do
    case $line in
      "Unattended-Upgrade::Allowed-Origins:: "* | "Unattended-Upgrade::Origins-Pattern:: "*)
        v=${line#*:: \"}
        v=${v%\";}
        n=$((n + 1))
        HOST_PATTERNS+=("$v")
        jpushs origins "$v"
        if widens "$v"; then
          wide="$wide, $v"
          jpushs wide_json "$v"
        fi ;;
    esac
  done <<<"$out"
  wide=${wide#, }
  if [ "$CAP_RC" -eq 0 ] && [ "$n" -eq 0 ]; then
    refuse "unattended-upgrades takes no origin, so the step would upgrade nothing"
  fi
  if [ -n "$wide" ]; then
    for r in ${KNOB_EXCEPTION[@]+"${KNOB_EXCEPTION[@]}"}; do
      IFS=$KNOB_US read -r -a f <<<"$r"
      if [ "${f[0]}" = uu:origins ] && [ "${f[3]}" = 0 ]; then excepted=1; fi
    done
    [ "$excepted" -eq 1 ] ||
      refuse "unattended-upgrades takes more than -security: $wide. The security lane would apply them too: narrow its origins, or declare exception uu:origins (policy.md)"
  fi
  jaddsn o automatic_reboot "$ur"
  jadd o origins "[$origins]"
  jadd o wider "[$wide_json]"
  jaddb o wider_excepted "$excepted"
  jadd J_GATE unattended_upgrade "{$o}"
}

# The origins and sites an unattended-upgrades entry names, each as the knob
# names it (_ for a space): an Origins-Pattern's o=, origin= and site=
# fields, or an Allowed-Origins entry's part before the colon.
pattern_names() {  # <var> <entry>
  local _pn_e=$2 _pn_f _pn_n="" _pn_v
  local -a _pn_fs=()
  case $_pn_e in
    *=*)
      IFS=, read -r -a _pn_fs <<<"$_pn_e"
      for _pn_f in ${_pn_fs[@]+"${_pn_fs[@]}"}; do
        case $_pn_f in
          o=* | origin=* | site=*) _pn_v=${_pn_f#*=} _pn_n="$_pn_n ${_pn_v// /_}" ;;
        esac
      done ;;
    *:*)
      _pn_v=${_pn_e%%:*}
      _pn_v=${_pn_v//"$UU_DISTRO_ID"/Ubuntu}
      _pn_n=" ${_pn_v// /_}" ;;
  esac
  printf -v "$1" '%s' "${_pn_n# }"
}

# Another lane than security. The host's own origins, which it adds to,
# can't take an origin the knob holds or pins, and apt must read the lane's
# file. A held step runs its bulk's lane: the knob must follow the same
# origins now. The one-origin lane's skip list is the bulk's (do_bulk).
LANE_CONF=""
# 1 when a security lane's run reads lane.conf: its phased blacklist, and the
# run's own archives (#818).
LANE_FILE=0
gate_lane() {
  local o="" a="" p r v n names stops="" out got="" missing="" l
  local -a f=()
  if [ "$LANE" = unknown ]; then
    refuse "$run/dry-run names a lane this apply.sh doesn't know: start a new run"
    return 0
  fi
  jadds o name "$LANE"
  if [ "$LANE" = security ]; then
    # Its held steps read the bulk's lane.conf, when it wrote one: its phased
    # blacklist (CR 2805), and the run's own archives (#818).
    if [ "$step" != bulk ] && root_has "$run/lane.conf"; then LANE_FILE=1; fi
    jadd o patterns "[]"
    jadd J_GATE lane "{$o}"
    return 0
  fi
  if ! lane_patterns "$LANE"; then
    refuse "$LANE_WHY"
    jadd J_GATE lane "{$o}"
    return 0
  fi
  LANE_CONF=$(lane_conf "${LANE_PATTERNS[@]}")
  for r in ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    [ "${f[1]}" = follow ] || stops="$stops ${f[0]}"
  done
  # The security entries name Ubuntu's own pockets: only a wider one, which
  # exception uu:origins let through, could reach a third party.
  if [ -n "$stops" ]; then
    for p in ${HOST_PATTERNS[@]+"${HOST_PATTERNS[@]}"}; do
      widens "$p" || continue
      pattern_names names "$p"
      if [ -z "$names" ]; then
        refuse "the host's own unattended-upgrades origins take \"$p\", which names no origin or site, so the $LANE lane couldn't tell it from an origin the knob holds or pins:$stops. Narrow it first"
        continue
      fi
      for n in $names; do
        case $n in
          *[*?[]*) refuse "the host's own unattended-upgrades origins take \"$p\", whose $n is a pattern, so the $LANE lane couldn't tell it from an origin the knob holds or pins:$stops. Narrow it first" ;;
          *) in_words "$n" "$stops" && refuse "the host's own unattended-upgrades origins take \"$p\", which names ${n//_/ }, an origin the knob holds or pins: the $LANE lane would take it. Narrow the host's origins first" ;;
        esac
      done
    done
  fi
  # apt reads the lane's file, and adds its patterns to the host's.
  printf '%s\n' "$LANE_CONF" >"$P_TMP/lane.conf"
  capture out env APT_CONFIG="$P_TMP/lane.conf" apt-config dump
  while IFS= read -r l; do
    case $l in
      "Unattended-Upgrade::Origins-Pattern:: "*)
        v=${l#*:: \"}
        got="$got|${v%\";}" ;;
    esac
  done <<<"$out"
  for p in "${LANE_PATTERNS[@]}"; do
    case "$got|" in *"|$p|"*) ;; *) missing="$missing \"$p\"" ;; esac
    jpushs a "$p"
  done
  if [ "$CAP_RC" -ne 0 ] || [ -n "$missing" ]; then
    refuse "apt-config didn't read the $LANE lane's patterns (${missing# }) from APT_CONFIG${CAP_ERR:+: $CAP_ERR}, so unattended-upgrade wouldn't either"
  fi
  if [ "$step" != bulk ]; then
    if ! root_read l "$run/lane.conf"; then
      refuse "$run/lane.conf couldn't be read, so the lane its bulk ran is unknown"
    elif [ "${l:0:${#LANE_CONF}}" != "$LANE_CONF" ]; then
      refuse "the knob follows other origins than it did at the bulk, so this step would take another selection: restore its origin lines, or start a new run"
    fi
  fi
  jadd o patterns "[$a]"
  jadd J_GATE lane "{$o}"
}

gate_dpkg() {
  local out first
  [ "$P_PRIV" != none ] || return 0
  capture out as_root dpkg --audit
  if [ "$CAP_RC" -ne 0 ] || [ -n "$out" ]; then
    first=${out%%$'\n'*}
    [ -n "$first" ] || first=${CAP_ERR:-exit $CAP_RC}
    refuse "dpkg --audit isn't clean ($first): fix dpkg first, or a failure in this step couldn't be told from what was broken already"
  fi
}

# The run's state, read before a step: which steps ran, the holds the bulk
# placed, the owner's holds before it, and the dry run's cost.
RUN_STEPS="" RUN_FAILED="" BEFORE_HOLDS="" EXPECT="" RELEASED=""
RUN_HOLD_STEP=() RUN_HOLD_PKG=()
read_run_holds() {
  local out s p
  RUN_HOLD_STEP=() RUN_HOLD_PKG=()
  root_read out "$run/holds" || return 1
  while read -r s p; do
    if [ -n "$s" ] && [ -n "$p" ]; then RUN_HOLD_STEP+=("$s") RUN_HOLD_PKG+=("$p"); fi
  done <<<"$out"
}

gate_run() {
  local mode out s r rest line i n=0
  [ "$P_PRIV" != none ] || return 0
  if [ "$step" = bulk ]; then
    root_has "$run" || return 0
    file_mode mode "$run"
    [ "$mode" = 0700 ] || refuse "$run is mode ${mode:-unknown}, not 0700: a run's records are root-only"
    if root_has "$run/holds"; then
      refuse "$run's bulk already started: continue it with a held step, or start a new run"
    fi
    return 0
  fi
  if ! root_has "$run/steps"; then
    refuse "$run holds no bulk step: a held step continues a run whose bulk went green"
    return 0
  fi
  root_read out "$run/steps" || { refuse "$run/steps couldn't be read"; return 0; }
  while read -r s r rest; do
    [ -n "$s" ] || continue
    case $r in
      ok) RUN_STEPS="$RUN_STEPS $s" ;;
      *) RUN_FAILED=$s ;;
    esac
    [ "$s" = bulk ] || RELEASED="$RELEASED $s"
  done <<<"$out"
  if [ -n "$RUN_FAILED" ]; then
    refuse "the run aborted at $RUN_FAILED: no further held step, and no reboot, until the owner decides (run.md, Abort branch)"
  fi
  in_words bulk "$RUN_STEPS" || refuse "the run's bulk isn't green: a held step comes after it"
  if in_words "$step" "$RELEASED"; then refuse "step $step already ran in this run"; fi
  if read_run_holds; then
    for i in ${RUN_HOLD_STEP[@]+"${!RUN_HOLD_STEP[@]}"}; do
      [ "${RUN_HOLD_STEP[$i]}" != "$step" ] || n=$((n + 1))
    done
    [ "$n" -gt 0 ] ||
      refuse "the run holds nothing for $step: none of its packages was pending at the bulk, so there's no step to run"
  else
    refuse "$run/holds couldn't be read"
  fi
  if root_read out "$run/before-showhold"; then
    words_of BEFORE_HOLDS "$out"
  else
    refuse "$run/before-showhold couldn't be read, so the owner's holds are unknown"
  fi
  if root_read out "$run/dry-run"; then
    while IFS= read -r line; do
      case $line in wall_seconds=*) EXPECT=${line#wall_seconds=} ;; esac
    done <<<"$out"
  fi
  is_int "$EXPECT" || refuse "$run/dry-run holds no wall time, so the step's span is unknown"
}

# A step never runs into the reboot its run scheduled: the chain stops at a
# package manager running when it starts, but not at one that starts after.
gate_reboot() {
  local out
  [ "$P_PRIV" != none ] || return 0
  root_read out "$run/reboot-chain.unit" || return 0
  if chain_active "${out%% *}"; then
    refuse "the run's reboot chain, ${CHAIN_STATE% *}, is ${CHAIN_STATE##* }: no step until the host is back. Read $run/reboot-chain.log"
  fi
}

# A dry run counts the set pending that day: a month-old one counted
# another, so its wall time isn't this run's floor.
DRY_SUMMARY="" DRY_MAX_AGE=86400
# What the dry run selected, as the probe's simulation read each package:
# its candidate and class (#673), for a plan's envelope. SEL_READ is 1 only
# where this skill's probe wrote them.
DRY_SECURITY_ONLY="" SEL_READ=0
SEL_NAME=() SEL_VERSION=() SEL_CLASS=()
# What the dry run left as phased updates apt would defer here (#686).
DRY_DEFERRED=""
# A Debian package name, with an architecture: one goes into root's
# lane.conf from the operator's summary file (CR 2810).
PKG_NAME_RE='^[a-z0-9][a-z0-9+.-]*(:[a-z0-9]+)?$'
# Whether the lane can take a phased update: the maintenance lane, or a
# security lane an exception uu:origins widens (CR 2805). Not the one-origin
# lane, which takes its third-party origin's packages alone, never phased,
# and whose lane.conf is its skip list (CR 2812).
lane_phases() {
  case $LANE in
    maintenance) return 0 ;;
    security) [ "$DRY_SECURITY_ONLY" != 1 ] ;;
    *) return 1 ;;
  esac
}
# Whether the lane leaves those apt would defer here (#686).
phasing_applies() {
  [ "$KNOB_PHASING" = respect ] && lane_phases
}
# What the dry run counted, by name: its select lines and the bulk's own
# share. DRY_COUNTED_READ is 1 where either was read (#680).
DRY_BEGAN="" DRY_COUNTED="" DRY_COUNTED_READ=0
gate_dry() {
  local line rc="" count="" began="" iso dlane=security dleft="" dleft_seen=0 dphasing=ignore dpd_seen=0
  local -a _sf=()
  local lref="" lage=""
  [ "$step" = bulk ] || return 0
  if [ -z "$dryrun" ]; then
    refuse "no --dry-run DIR: count first with probe.sh --refresh-into DIR --dry-run-into DIR (run.md section 3). Its wall time is the floor of the step's expected duration"
    return 0
  fi
  if [ ! -r "$dryrun/summary" ]; then
    refuse "$dryrun/summary is missing: run probe.sh --refresh-into DIR --dry-run-into $dryrun first"
    return 0
  fi
  DRY_SUMMARY=$(cat "$dryrun/summary")
  while IFS= read -r line; do
    case $line in
      began=*) began=${line#began=} ;;
      exit=*) rc=${line#exit=} ;;
      count=*) count=${line#count=} ;;
      wall_seconds=*) EXPECT=${line#wall_seconds=} ;;
      lane=*) dlane=${line#lane=} ;;
      phasing=*) dphasing=${line#phasing=} ;;
      phased_deferred=*) DRY_DEFERRED=${line#phased_deferred=} dpd_seen=1 ;;
      origin_left=*) dleft=${line#origin_left=} dleft_seen=1 ;;
      lists_refreshed=*) lref=${line#lists_refreshed=} ;;
      lists_age_hours=*) lage=${line#lists_age_hours=} ;;
      security_only=*) DRY_SECURITY_ONLY=${line#security_only=} ;;
      select_read=1) SEL_READ=1 DRY_COUNTED_READ=1 ;;
      bulk_takes=*) DRY_COUNTED="$DRY_COUNTED ${line#bulk_takes=}" DRY_COUNTED_READ=1 ;;
      select=*)
        read -r -a _sf <<<"${line#select=}"
        if [ "${#_sf[@]}" -eq 3 ]; then
          SEL_NAME+=("${_sf[0]}") SEL_VERSION+=("${_sf[1]}") SEL_CLASS+=("${_sf[2]}")
          DRY_COUNTED="$DRY_COUNTED ${_sf[0]}"
        fi ;;
    esac
  done <<<"$DRY_SUMMARY"
  # A count of 0 is a selection read too, of nothing (CR 2797).
  if [ "$count" = 0 ]; then DRY_COUNTED_READ=1; fi
  # Its wall time is this step's floor only for the selection it counted.
  if [ "$dlane" != "$LANE" ]; then
    refuse "the dry run counted the $dlane lane, and this bulk runs the $LANE lane: count again with probe.sh --lane $LANE --refresh-into DIR --dry-run-into DIR"
  fi
  # Its count is this lane's only under the same phasing, where any phased
  # update would be deferred: a dry run from before #686 took every one, as
  # ignore does, and didn't say which (CR 2809). Not where the selection is
  # security alone, which takes none.
  if [ "$dlane" = "$LANE" ] && [ "$dphasing" != "$KNOB_PHASING" ] &&
    lane_phases &&
    { [ "$dpd_seen" -eq 0 ] || [ -n "${DRY_DEFERRED// /}" ]; }; then
    refuse "the dry run counted with phasing $dphasing, and the knob says $KNOB_PHASING: count again with probe.sh --lane $LANE --refresh-into DIR --dry-run-into DIR"
  fi
  for line in $DRY_DEFERRED; do
    if ! [[ $line =~ $PKG_NAME_RE ]]; then
      refuse "$dryrun/summary's phased_deferred names \"$line\", which isn't a package name, and the bulk would write it into root's lane.conf: count again with this skill's probe.sh"
    fi
  done
  if [ "$rc" != 0 ]; then
    refuse "the dry run exited ${rc:-unknown}: read $dryrun/dry-run.log, and count again"
  elif ! is_int "$count"; then
    # Exit 0 with nothing counted: Update-Days, InstallOnShutdown or a lock
    # made unattended-upgrade skip the run, and the step would skip it the
    # same way, after holding every group.
    refuse "the dry run exited 0 but counted nothing: read $dryrun/dry-run.log, and count again"
  elif [ "$dlane" = "$LANE" ] && [[ $LANE == origin:* ]]; then
    # It counts that origin's packages alone, and names the ones it would
    # leave: a window that can't take them all fails after changing the
    # host, so it doesn't start.
    if [ "$dleft_seen" -eq 0 ]; then
      refuse "$dryrun/summary doesn't say which of the ${LANE#origin:} origin's packages the dry run would leave: count again with this skill's probe.sh"
    elif [ -n "$dleft" ]; then
      refuse "the dry run would leave $dleft from the ${LANE#origin:} origin pending: unattended-upgrade passes over an upgrade that needs a package from another origin, which this lane skips, or one the host's own Package-Blacklist names. Read $dryrun/dry-run.log; one whose dependency is another origin's needs a lane that takes both, such as maintenance; one in the probe's pending.blocked, no lane takes (#819)"
    elif [ "$count" -eq 0 ]; then
      refuse "the dry run counted nothing from the ${LANE#origin:} origin, so this window would take nothing: its packages are current, its source isn't configured, or the owner holds them. Read $dryrun/dry-run.log"
    fi
  fi
  # On lists more than a day old the count is the lists', in any lane:
  # address-validator's security lane counted 0 in 3 s on 167-hour-old ones,
  # which set the bulk's budget, and its bulk took 18 packages in 113 s
  # (#629). Fresh is what probe.sh counts with: fetched in its run, or
  # within lists:stale's 24 hours.
  if [ -z "$lref" ]; then
    refuse "$dryrun/summary doesn't say whether the lists it counted against were fresh: count again with this skill's probe.sh --refresh-into DIR --dry-run-into DIR"
  elif [ "$lref" != 1 ] && ! is_int "$lage"; then
    refuse "the dry run counted against lists whose age is unknown, so its count may be the lists', not the host's: count again with probe.sh --refresh-into DIR --dry-run-into DIR"
  elif [ "$lref" != 1 ] && [ "$lage" -gt 24 ]; then
    refuse "the dry run counted against lists fetched $lage hours before it, so its count is the lists', not the host's: count again with probe.sh --refresh-into DIR --dry-run-into DIR"
  fi
  is_int "$EXPECT" || refuse "$dryrun/summary holds no wall time"
  DRY_BEGAN=$began
  if ! is_int "$began"; then
    refuse "$dryrun/summary doesn't say when the dry run began: count again with this skill's probe.sh"
  elif [ $((P_NOW - began)) -gt "$DRY_MAX_AGE" ]; then
    iso_utc iso "$began"
    refuse "the dry run began $iso, more than 24 hours ago: count again"
  fi
}

# The bulk is budgeted at BULK_FACTOR times its dry run: the knob's
# bulk-factor line (#556), or 3. Three is the typical figure, not a ceiling,
# from the measured spread run.md's gate section records (2.0 to 4.0 across
# the cohort's runs), so an owner whose bulks run past it sets their host's
# own. The library takes a number from 1 to 99.99, at most two decimals. A
# held step takes a group's few packages, and keeps the whole dry run's wall
# time as its own.
BULK_FACTOR=$KNOB_BULK_FACTOR
# SECONDS times the factor, rounded up to the second: bash's arithmetic is
# integer, so the factor is read in hundredths.
bulk_budget() {  # <var> <seconds>
  local i=${BULK_FACTOR%%.*} d=""
  case $BULK_FACTOR in *.*) d=${BULK_FACTOR#*.} ;; esac
  d=${d}00
  printf -v "$1" '%s' $((($2 * (10#$i * 100 + 10#${d:0:2}) + 99) / 100))
}
# What the dry run selected: the bulk sizes it, less what its holds take.
DRY_SEL=""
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

# The step's span: the dry run's wall time, plus the time the health checks
# may take. The bulk's is the rest of the run (#362): itself at BULK_FACTOR
# times its dry run, each held step its selection reaches, and, where the
# selection makes a reboot certain or that can't be read, or one is already
# due (#655), the reboot chain. Otherwise a late bulk leaves the reboot no
# room, and the host runs on deleted libraries until the next window.
# What the bulk's span read, for a plan's envelope (#673): each held step
# its selection reaches, and the reboot: 0 certain or due, 1 not, 2 unknown.
SPAN_READ=0 SPAN_GROUPS="" SPAN_RC=2
gate_step_span() {
  local x="" h=0 hh line sel="" p r g groups="" o="" w rc=0 due
  local -a f=()
  if [ "${#KNOB_HEALTH[@]}" -gt 0 ]; then h=$health_within; fi
  # A held step that restarts a Qdrant asks its counts for up to as long
  # again (CR 218), and one that restarts a Redis reads its log as long.
  hh=$h
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    case ${f[0]} in qdrant | redis) hh=$((h + health_within)) ;; esac
  done
  # Each recovery line runs once after a held step, each up to its limit.
  hh=$((hh + ${#KNOB_RECOVERY[@]} * KNOB_CMD_TIMEOUT))
  if ! is_int "$EXPECT"; then
    gate_span ""
    return 0
  fi
  if [ "$step" != bulk ]; then
    gate_span "$((EXPECT + hh))"
    return 0
  fi
  if [ ! -r "$dryrun/dry-run.log" ]; then
    refuse "$dryrun/dry-run.log is missing, so what the bulk selects, and so the run's span, is unknown: count again with probe.sh --refresh-into DIR --dry-run-into DIR"
    gate_span ""
    return 0
  fi
  while IFS= read -r line; do
    case $line in *"Packages that will be upgraded:"*) sel=${line#*Packages that will be upgraded:} ;; esac
  done <"$dryrun/dry-run.log"
  DRY_SEL=$sel
  bulk_budget x "$EXPECT"
  x=$((x + h))
  jadd o bulk_factor "$BULK_FACTOR"
  jaddn o bulk_seconds "$x"
  for p in $sel; do
    for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
      IFS=$KNOB_US read -r -a f <<<"$r"
      if glob_match "$p" "${f[1]}"; then
        in_words "${f[0]}" "$groups" || groups="$groups ${f[0]}"
        break
      fi
    done
  done
  for g in $groups; do x=$((x + EXPECT + hh)); done
  json_words w "$groups"
  jadd o held_steps "$w"
  # What the bulk takes itself, less what its held steps take: where that's
  # nothing, the owner approves it knowing it's bookkeeping (#607). It isn't
  # refused: a held step needs a green bulk.
  bulk_split "$sel"
  json_words w "$BS_TAKE"
  jadd o bulk_takes "$w"
  takes_nothing_note w "$BS_TAKE" "$BS_STEPS"
  jaddsn o takes_nothing "$w"
  SPAN_GROUPS=${groups# }
  predict_reboot "$sel" || rc=$?
  # A reboot already due before the bulk is the run's too (#655): PID 1, or
  # another process step 4 reboots for, mapping a file an earlier upgrade
  # deleted, as the security lane leaves them between attended runs; or an
  # earlier upgrade's reboot-required. predict_reboot read every map unless
  # the selection decided it first.
  due=0
  if [ "$rc" -ne 0 ]; then
    if [ -e "$REBOOT_REQUIRED" ]; then
      due=1 REBOOT_WHY="already due before the bulk: /run/reboot-required is there, from an earlier upgrade"
    elif [ -n "$RB_DUE" ]; then
      due=1 REBOOT_WHY="already due before the bulk: $RB_DUE"
    fi
    [ "$due" -eq 0 ] || rc=0
  fi
  case $rc in
    0) jadd o reboot true ;;
    1) jadd o reboot false ;;
    *) jadd o reboot null ;;
  esac
  jaddsn o reboot_why "$REBOOT_WHY"
  jaddb o reboot_due "$due"
  w=""
  if [ "$rc" -ne 1 ]; then
    x=$((x + CHAIN_SPAN))
    w=", and the reboot"
    # A refusal says when the reboot was due before the bulk (CR 2520).
    [ "$due" -eq 0 ] || w="$w, already due"
  fi
  SPAN_RC=$rc SPAN_READ=1
  jaddn o run_seconds "$x"
  jadd J_GATE run_span "{$o}"
  SPAN_WHAT="the run's span (the bulk at $BULK_FACTOR times its dry run${groups:+, held steps$groups}$w)"
  gate_span "$x"
}

# A fleet executor's plan (#673, references/executor.md). The skill can't
# see the owner's approval, only the file: it covers this host and step and
# hasn't passed its not-after, or the step is refused. For the bulk, the
# fresh reading is held to the plan's envelope:
#   inside: a planned package at a newer version; a new package in the
#     security lane; a planned package no longer selected (noted);
#   outside: a held step the plan doesn't name, which is where a data store
#     restarts; a reboot, certain, due or unknown, where the plan says no;
#     an unplanned package from -updates, ESM, Ubuntu's other pockets or a
#     followed origin; an origin the plan doesn't name; a planned package at
#     another version that isn't newer; and anything that can't be read.
# A section's `envelope policy` (#753) takes, besides, the drift a lane's
# maintenance scope already names: a planned package now of class security,
# or now from an origin the knob follows, at its planned version or a newer
# one; and an unplanned package from a followed origin, either one only where
# the lane takes that origin (maintenance, or an origin lane). A move away
# from security, -updates, ESM and Ubuntu's other pockets, an origin the knob
# doesn't follow, a held step, a reboot and anything unread stay outside, and
# so does every check after the dry run: what reaches a held step must be
# planned (CR 2545). Each difference says whether the policy took it.
# Without --approve nothing is refused for it: gate.plan says what the plan
# would decide, which is the executor's read-only check.
PLAN_DIFFS="" PLAN_OUTSIDE=()
plan_diff() {  # <inside 1|0> <kind> <what> <detail> [policy 1|0]
  local _d=""
  jadds _d kind "$2"
  jadds _d what "$3"
  jaddb _d inside "$1"
  jaddb _d policy "${5:-0}"
  jadds _d detail "$4"
  jpush PLAN_DIFFS "{$_d}"
  if [ "$1" -eq 0 ]; then PLAN_OUTSIDE+=("$2 $3: $4"); fi
}

SV="" SC=""
sel_of() {  # <package>: SV, SC := its candidate and class, or empty
  local _i
  SV="" SC=""
  for _i in ${SEL_NAME[@]+"${!SEL_NAME[@]}"}; do
    if [ "${SEL_NAME[$_i]}" = "$1" ]; then
      SV=${SEL_VERSION[$_i]} SC=${SEL_CLASS[$_i]}
      return 0
    fi
  done
}

# Whether the plan's envelope policy (#753) takes drift to CLASS in the
# plan's lane: security in any lane; an origin the knob follows in the
# maintenance lane or an origin lane, as the standing line's lane-scope
# reads the maintenance lane. Strict, nothing. An origin lane takes any
# followed origin here, as lane-scope does: its dry run selects only its own.
policy_takes() {  # <class>
  [ "$PLAN_ENVELOPE" = policy ] || return 1
  case $1 in
    security) return 0 ;;
    third-party:*)
      case $LANE in
        maintenance | origin:*) followed_class "$1" ;;
        *) return 1 ;;
      esac ;;
    *) return 1 ;;
  esac
}

# A planned package's candidate, now of class SC, under the policy: inside
# when the policy takes SC, the planned class isn't security, and the
# candidate is the planned version or a newer one. Its kind, as strict.
plan_policy_moved() {  # <kind> <package> <planned version> <planned class> <strict detail>
  if [ "$4" != security ] && policy_takes "$SC" &&
    { [ "$SV" = "$3" ] || dpkg --compare-versions "$SV" gt "$3"; }; then
    plan_diff 1 "$1" "$2" "$5; inside under the plan's envelope policy, which takes drift to ${SC} in the $LANE lane" 1
  else
    plan_diff 0 "$1" "$2" "$5"
  fi
}

plan_envelope() {
  local i p pv pc planned w
  if [ "$SPAN_READ" -ne 1 ] || [ "$SEL_READ" -ne 1 ]; then
    plan_diff 0 unread selection "the bulk's selection, each package's candidate and class, or its reboot couldn't be read, so its envelope can't be checked: count again with this skill's probe.sh --refresh-into DIR --dry-run-into DIR"
    return 0
  fi
  for i in ${PLAN_PKG_NAME[@]+"${!PLAN_PKG_NAME[@]}"}; do
    p=${PLAN_PKG_NAME[$i]} pv=${PLAN_PKG_VERSION[$i]} pc=${PLAN_PKG_CLASS[$i]}
    if ! in_words "$p" "$DRY_SEL"; then
      plan_diff 1 not-pending "$p" "planned at $pv, and the dry run doesn't select it"
      continue
    fi
    sel_of "$p"
    if [ -z "$SV" ]; then
      plan_diff 0 unread "$p" "the dry run selects it, and its candidate and class weren't read"
      continue
    fi
    if [[ $SC == third-party:* ]] && ! in_words "${SC#third-party:}" "$PLAN_ORIGINS"; then
      plan_policy_moved new-origin "$p" "$pv" "$pc" "planned as $pc at $pv, and its candidate, $SV, comes from ${SC#third-party:}, an origin the plan doesn't name"
      continue
    fi
    # Its class, as planned (CR 2531). One exception: in a security lane
    # whose origins are security alone, the simulation shows a newer
    # -updates version over the -security one the step installs, so a
    # planned security package can read updates.
    if [ "$SC" != "$pc" ] && ! { [ "$pc" = security ] && [ "$SC" = updates ] &&
      [ "$LANE" = security ] && [ "$DRY_SECURITY_ONLY" = 1 ]; }; then
      plan_policy_moved class-changed "$p" "$pv" "$pc" "planned as $pc at $pv, and its candidate, $SV, is $SC now"
      continue
    fi
    [ "$SV" != "$pv" ] || continue
    if dpkg --compare-versions "$SV" gt "$pv"; then
      plan_diff 1 version-newer "$p" "planned at $pv, and its candidate is now $SV"
    else
      plan_diff 0 version-other "$p" "planned at $pv, and its candidate is $SV, which isn't newer"
    fi
  done
  for p in $DRY_SEL; do
    planned=0
    for i in ${PLAN_PKG_NAME[@]+"${!PLAN_PKG_NAME[@]}"}; do
      if [ "${PLAN_PKG_NAME[$i]}" = "$p" ]; then planned=1; fi
    done
    [ "$planned" -eq 0 ] || continue
    sel_of "$p"
    if [ -z "$SC" ]; then
      plan_diff 0 unread "$p" "the dry run selects it, the plan doesn't list it, and its class wasn't read"
    elif [[ $SC == third-party:* ]] && ! in_words "${SC#third-party:}" "$PLAN_ORIGINS"; then
      if policy_takes "$SC"; then
        plan_diff 1 new-origin "$p" "$SV from ${SC#third-party:}, an origin the plan doesn't name; inside under the plan's envelope policy: the knob follows it, and the $LANE lane takes it" 1
      else
        plan_diff 0 new-origin "$p" "$SV from ${SC#third-party:}, an origin the plan doesn't name"
      fi
    elif [ "$SC" = security ]; then
      plan_diff 1 new-security "$p" "$SV, in the security lane, which the plan doesn't list"
    elif [ "$LANE" = security ] && [ "$DRY_SECURITY_ONLY" = 1 ]; then
      # The masking rule (CR 2532): a security lane whose origins are
      # security alone selected it, so the step takes its -security
      # version, though the simulation shows a newer one from elsewhere.
      plan_diff 1 new-security "$p" "selected by the security lane, whose origins are security alone, so the step takes its -security version; $SV is the simulation's candidate, from $SC. The plan doesn't list it"
    elif policy_takes "$SC"; then
      plan_diff 1 new-package "$p" "$SV, class $SC, which the plan doesn't list; inside under the plan's envelope policy: the knob follows ${SC#third-party:}, and the $LANE lane takes it" 1
    else
      plan_diff 0 new-package "$p" "$SV, class $SC, which the plan doesn't list: only a new security package is inside"
    fi
  done
  for p in $SPAN_GROUPS; do
    if ! in_words "$p" "$PLAN_HELD"; then
      plan_diff 0 held-step "$p" "the selection reaches the held step $p, which the plan doesn't name: a data store restarts in a held step"
    fi
  done
  if [ "$PLAN_REBOOT" = no ] && [ "$SPAN_RC" -ne 1 ]; then
    if [ "$SPAN_RC" -eq 0 ]; then
      plan_diff 0 reboot host "the plan says reboot no, and the run reboots: $REBOOT_WHY"
    else
      w=$REBOOT_WHY
      [ -n "$w" ] || w="a map that decides it can't be read"
      plan_diff 0 reboot host "the plan says reboot no, and whether the run reboots is unknown: $w"
    fi
  fi
}

# The bulk, against the lists it just refreshed (CR 2530): each package it
# will install under the plan, its own selection's and those it holds for a
# step the plan approves, at the candidate those lists offer; and none it
# would hold for a step the plan doesn't name (CR 2554). A planned one
# must be at its planned version or a newer one; an unplanned one held for
# an approved step is outside, since that step would install it and restart
# its data store, whether or not the dry run selected it (CR 2545). One of
# the dry run's own, unplanned and not held, the gate judged.
RECHECK_WHY=""
plan_recheck_bulk() {  # <the refreshed simulation>
  local i p c pv seen=" " held
  RECHECK_WHY=""
  for p in $DRY_SEL ${RUN_HOLD_PKG[@]+"${RUN_HOLD_PKG[@]}"}; do
    case $seen in *" $p "*) continue ;; esac
    seen="$seen$p "
    held=""
    for i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
      if [ "${RUN_HOLD_PKG[$i]}" = "$p" ]; then held=${RUN_HOLD_STEP[$i]}; fi
    done
    # Held for a step the plan doesn't name: that step can never run under
    # it, so the package would stay held (CR 2554).
    if [ -n "$held" ] && ! in_words "$held" "$PLAN_HELD"; then
      sim_candidate c "$p" "$1"
      RECHECK_WHY="$RECHECK_WHY; $p ${c:-}, which the bulk would hold for $held, a held step the plan doesn't name"
      continue
    fi
    sim_candidate c "$p" "$1"
    [ -n "$c" ] || continue
    pv=""
    for i in ${PLAN_PKG_NAME[@]+"${!PLAN_PKG_NAME[@]}"}; do
      if [ "${PLAN_PKG_NAME[$i]}" = "$p" ]; then pv=${PLAN_PKG_VERSION[$i]}; fi
    done
    if [ -z "$pv" ]; then
      # Held for an approved step, it's outside whatever the dry run said
      # (CR 2545): that step would refuse it, and leave the group held.
      if [ -n "$held" ]; then
        RECHECK_WHY="$RECHECK_WHY; $p $c, which the held step $held would install, isn't in the plan"
      fi
      continue
    fi
    [ "$c" != "$pv" ] || continue
    if ! dpkg --compare-versions "$c" gt "$pv"; then
      RECHECK_WHY="$RECHECK_WHY; $p is planned at $pv, and the refreshed lists offer $c, which isn't newer"
    fi
  done
}

# A held step under a plan (CR 2530): its bulk ran under the same plan, and
# each package it releases is one the plan lists, at its planned version or
# a newer one, as the bulk's refreshed lists offered it.
plan_held() {
  local out s p c pv i
  if ! root_read out "$run/hold-versions"; then
    plan_diff 0 unread hold-versions "$run/hold-versions can't be read, so what this step installs is unknown"
    return 0
  fi
  read_run_holds || true
  for i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
    [ "${RUN_HOLD_STEP[$i]}" = "$step" ] || continue
    p=${RUN_HOLD_PKG[$i]} c=""
    while read -r s pv _; do
      if [ "$s" = "$p" ]; then c=$pv; fi
    done <<<"$out"
    pv=""
    for s in ${PLAN_PKG_NAME[@]+"${!PLAN_PKG_NAME[@]}"}; do
      if [ "${PLAN_PKG_NAME[$s]}" = "$p" ]; then pv=${PLAN_PKG_VERSION[$s]}; fi
    done
    if [ -z "$pv" ]; then
      plan_diff 0 held-package "$p" "${c:-a version} the bulk held for $step, which the plan doesn't list: the step would install it, and restart what it serves"
    elif [ -z "$c" ]; then
      plan_diff 0 unread "$p" "planned at $pv, and the bulk recorded no candidate for it"
    elif [ "$c" != "$pv" ]; then
      if dpkg --compare-versions "$c" gt "$pv"; then
        plan_diff 1 version-newer "$p" "planned at $pv, and the bulk's refreshed lists offered $c"
      else
        plan_diff 0 version-other "$p" "planned at $pv, and the bulk's refreshed lists offered $c, which isn't newer"
      fi
    fi
  done
}

gate_plan() {
  local o="" w="" r refused=0
  PLAN_DIFFS="" PLAN_OUTSIDE=()
  if [ -z "$planf" ]; then
    jadd J_GATE plan null
    return 0
  fi
  if ! plan_gate "$approve" "$planf" "$host"; then
    # plan_gate refused it already, under --approve.
    w=$PLAN_WHY refused=1
  elif [ "$PLAN_LANE" != "$LANE" ]; then
    w="the plan $PLAN_ID approves the $PLAN_LANE lane, and this step runs the $LANE lane"
  elif [ "$step" != bulk ] && ! in_words "$step" "$PLAN_HELD"; then
    w="the plan $PLAN_ID doesn't name the held step $step"
  elif [ "$step" != bulk ] && ! plan_run_approval "$run"; then
    w=$PLAN_WHY
  else
    plan_span_why w
  fi
  plan_json_head o "$planf"
  if [ -n "$w" ]; then
    if [ "$approve" -eq 1 ] && [ "$refused" -eq 0 ]; then refuse "$w"; fi
    jaddb o covers 0
    jadds o why "$w"
    jadd o inside null
    jadd o differences "[]"
    jadd J_GATE plan "{$o}"
    return 0
  fi
  jaddb o covers 1
  jadd o why null
  if [ "$step" = bulk ]; then plan_envelope; else plan_held; fi
  jaddb o inside "$(( ${#PLAN_OUTSIDE[@]} == 0 ))"
  jadd o differences "[$PLAN_DIFFS]"
  jadd J_GATE plan "{$o}"
  if [ "$approve" -eq 1 ]; then
    for r in ${PLAN_OUTSIDE[@]+"${PLAN_OUTSIDE[@]}"}; do
      refuse "outside the plan $PLAN_ID's envelope: $r"
    done
  fi
}

# The knob's standing approval (#673 item 4, references/executor.md): the
# owner's declaration that a step of one lane needs no approval in the
# session, within its limits. A held step's lane is the one its bulk ran in,
# from the run's record; unread, nothing approves it. Its limits:
#   no-reboot: the run's reboot must read "no": certain, due (#655) or
#     unknown refuses;
#   no-held: no held step, in the selection or run on its own;
#   no-datastore: no held step at all, and no reboot where the knob declares
#     a data store (CR 2542, CR 2544, CR 2547). A hold group exists to
#     restart a data store or a container, default or the knob's own,
#     declared or not, and a group's name doesn't say which: fail closed;
#   defer-reboot (#627): a run that reboots is inside, its reboot owed and
#     recorded, so no-datastore's reboot refusal doesn't apply under it;
#   offnode-log (#627): the off-node object is named from the run's log;
# and the selection may hold only what the lane takes, by each package's
# class: the security lane, security (or a dry run whose origins are
# security alone); the maintenance lane, those plus -updates and the
# followed origins. An unread class refuses. Reported in gate.plan's shape.
# A followed origin may be declared by its o= name or by its site
# (knob.md), which apt-cache policy maps to its o= names, as the lanes read
# it (CR 2548). The policy is read once, and unread, a site matches nothing.
FC_POLICY="" FC_POLICY_READ=0
followed_class() {  # <class>: 0 when it's third-party:<an origin the knob follows>
  local _fc_k _fc_o _fc_n _fc_x
  case $1 in third-party:*) ;; *) return 1 ;; esac
  for _fc_k in ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}; do
    case $_fc_k in *"${KNOB_US}follow$KNOB_US"*)
      _fc_o=${_fc_k%%"$KNOB_US"*}
      case $_fc_o in *.*)
        if [ "$FC_POLICY_READ" -eq 0 ]; then
          FC_POLICY_READ=1
          capture FC_POLICY apt-cache policy
          [ "$CAP_RC" -eq 0 ] || FC_POLICY=""
        fi ;;
      esac
      origin_names _fc_n "$_fc_o" "$FC_POLICY"
      _fc_n=${_fc_n#|}
      while [ -n "$_fc_n" ]; do
        _fc_x=${_fc_n%%|*}
        _fc_n=${_fc_n#*|}
        if [ -n "$_fc_x" ] && [ "${1#third-party:}" = "${_fc_x// /_}" ]; then return 0; fi
      done ;;
    esac
  done
  return 1
}

standing_held() {  # <held step>
  if [ "$ST_NO_HELD" = 1 ]; then
    plan_diff 0 held-step "$1" "the standing line says no-held, and the run reaches the held step $1"
  elif [ "$ST_NO_DS" = 1 ]; then
    plan_diff 0 datastore "$1" "the standing line says no-datastore, and every held step may restart a data store or a container, declared or not: $1 is one"
  fi
}

# Whether the standing line's lane takes a package of CLASS (CR 2543): the
# security lane, security, or anything where its dry run's origins were
# security alone; the maintenance lane, those plus -updates and followed
# origins; an origin lane, what its own dry run selected. Unknown refuses.
standing_scope() {  # <package> <version> <class> <security_only>
  if [ -z "$3" ] || [ "$3" = "?" ]; then
    plan_diff 0 unread "$1" "its class wasn't read, so whether the $LANE lane's line takes it is unknown"
    return 0
  fi
  case $LANE in
    security)
      if [ "$3" != security ] && [ "$4" != 1 ]; then
        plan_diff 0 lane-scope "$1" "$2, class $3, which the security lane's standing line doesn't take"
      fi ;;
    maintenance)
      case $3 in
        security | updates) ;;
        *) followed_class "$3" || plan_diff 0 lane-scope "$1" "$2, class $3, which the maintenance lane's standing line doesn't take" ;;
      esac ;;
  esac
}

# A held step under a standing line: each package it releases, at the
# class the bulk recorded, within the lane (CR 2543).
standing_held_scope() {
  local out s v c so="" i p pv cl
  if ! root_read out "$run/hold-versions"; then
    plan_diff 0 unread hold-versions "$run/hold-versions can't be read, so what this step installs is unknown"
    return 0
  fi
  if root_read s "$run/dry-run"; then
    while IFS= read -r v; do
      case $v in security_only=*) so=${v#security_only=} ;; esac
    done <<<"$s"
  fi
  read_run_holds || true
  for i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
    [ "${RUN_HOLD_STEP[$i]}" = "$step" ] || continue
    p=${RUN_HOLD_PKG[$i]} v="" c=""
    while read -r s pv cl; do
      if [ "$s" = "$p" ]; then v=$pv c=${cl:-}; fi
    done <<<"$out"
    standing_scope "$p" "${v:-a version}" "$c" "$so"
  done
}

standing_envelope() {
  local p g
  if [ "$SPAN_READ" -ne 1 ] || [ "$SEL_READ" -ne 1 ]; then
    plan_diff 0 unread selection "the bulk's selection, each package's class, or its reboot couldn't be read, so its standing limits can't be checked: count again with this skill's probe.sh --refresh-into DIR --dry-run-into DIR"
    return 0
  fi
  for p in $DRY_SEL; do
    sel_of "$p"
    if [ -z "$SC" ]; then
      plan_diff 0 unread "$p" "the dry run selects it, and its class wasn't read"
      continue
    fi
    standing_scope "$p" "$SV" "$SC" "$DRY_SECURITY_ONLY"
  done
  for g in $SPAN_GROUPS; do standing_held "$g"; done
  # defer-reboot (#627): a run that reboots, certain, due or unknown, runs
  # its bulk and leaves the reboot owed, which reboot-chain.sh refuses under
  # the line, and the bulk records (reboot-deferred). So neither limit below
  # refuses it: the reboot they guard doesn't happen under this line.
  if [ "$ST_DEFER_REBOOT" = 1 ] && [ "$SPAN_RC" -ne 1 ]; then
    g=$REBOOT_WHY
    [ -n "$g" ] || g="whether it does can't be read"
    plan_diff 1 reboot host "the run may reboot, and the standing line says defer-reboot: the bulk runs, and the reboot is owed to a plan or the owner's session: $g"
  # no-datastore where the knob declares one: the reboot chain stops each,
  # so a run that reboots, certain, due or unknown, is outside it, as
  # reboot-chain.sh refuses it (CR 2542, CR 2553).
  elif [ "$ST_NO_DS" = 1 ] && [ "${#KNOB_DATASTORE[@]}" -gt 0 ] && [ "$SPAN_RC" -ne 1 ]; then
    g=$REBOOT_WHY
    [ -n "$g" ] || g="whether it does can't be read"
    plan_diff 0 datastore host "the standing line says no-datastore, the knob declares a data store, which the reboot chain stops, and the run may reboot: $g"
  fi
  if [ "$ST_NO_REBOOT" = 1 ] && [ "$SPAN_RC" -ne 1 ]; then
    if [ "$SPAN_RC" -eq 0 ]; then
      plan_diff 0 reboot host "the standing line says no-reboot, and the run reboots: $REBOOT_WHY"
    else
      g=$REBOOT_WHY
      [ -n "$g" ] || g="a map that decides it can't be read"
      plan_diff 0 reboot host "the standing line says no-reboot, and whether the run reboots is unknown: $g"
    fi
  fi
}

gate_standing() {
  local o="" w="" r
  if [ "$standing" -ne 1 ]; then
    jadd J_GATE standing null
    return 0
  fi
  PLAN_DIFFS="" PLAN_OUTSIDE=()
  if [ "$LANE_READ" -ne 1 ] || [ "$LANE" = unknown ]; then
    standing_for "" || true
    w="the lane its bulk ran in can't be read from $run/dry-run, so which standing line applies is unknown"
  elif ! standing_for "$LANE"; then
    w=$ST_WHY
  elif [ "$step" != bulk ] && ! standing_run_approval "$run" "$LANE"; then
    w=$ST_WHY
  fi
  standing_json_head o
  if [ -n "$w" ]; then
    if [ "$approve" -eq 1 ]; then refuse "$w"; fi
    jaddb o covers 0
    jadds o why "$w"
    jadd o inside null
    jadd o differences "[]"
    jadd J_GATE standing "{$o}"
    return 0
  fi
  jaddb o covers 1
  jadd o why null
  if [ "$step" = bulk ]; then
    standing_envelope
  else
    standing_held "$step"
    standing_held_scope
  fi
  jaddb o inside "$(( ${#PLAN_OUTSIDE[@]} == 0 ))"
  jadd o differences "[$PLAN_DIFFS]"
  jadd J_GATE standing "{$o}"
  if [ "$approve" -eq 1 ]; then
    for r in ${PLAN_OUTSIDE[@]+"${PLAN_OUTSIDE[@]}"}; do
      refuse "outside the standing approval for the $LANE lane (knob line $ST_LINE): $r"
    done
  fi
}

# Where the apt timers run, their unattended-upgrade takes the lock a step
# needs: one running now, or one that starts inside the span, fails the step
# with nothing upgraded ("Lock file is already taken", 2.9.1), after a held
# step has released its group and stopped its restarters. The timer's next
# run is no guide: systemd draws its random delay again at every
# daemon-reload, and a step's maintainer scripts reload it. So the span must
# miss the whole range the run can start in, each calendar time plus the
# delay, read from busctl in microseconds (FixedRandomDelay=no; systemd 255,
# measured 2026-10-01). A stopped timer still reports its calendar times.
APT_TIMER=/org/freedesktop/systemd1/unit/apt_2ddaily_2dupgrade_2etimer
gate_apt() {
  local u st out d=0 base end s_iso e_iso o="" a="" w="" e re='" ([0-9]+)(.*)$'
  for u in apt-daily.service apt-daily-upgrade.service; do
    st=$(systemctl is-active -- "$u" 2>/dev/null) || true
    case $st in
      active | activating | deactivating | reloading)
        jpushs a "$u"
        refuse "$u is $st: an automatic apt run is in progress. Wait for it to end, then gate again" ;;
    esac
  done
  jadd o running "[$a]"
  st=$(systemctl is-active -- apt-daily-upgrade.timer 2>/dev/null) || true
  if [ -n "$SPAN_S" ] && [ "$st" = active ]; then
    capture out busctl get-property org.freedesktop.systemd1 "$APT_TIMER" org.freedesktop.systemd1.Timer RandomizedDelayUSec
    case $out in "t "*) d=${out#t } ;; esac
    is_int "$d" || d=0
    capture out busctl get-property org.freedesktop.systemd1 "$APT_TIMER" org.freedesktop.systemd1.Timer TimersCalendar
    while [[ $out =~ $re ]]; do
      out=${BASH_REMATCH[2]}
      base=$((10#${BASH_REMATCH[1]} / 1000000))
      [ "$base" -gt 0 ] || continue
      end=$((base + d / 1000000))
      iso_utc s_iso "$base"
      iso_utc e_iso "$end"
      e=""
      jadds e from "$s_iso"
      jadds e to "$e_iso"
      jpush w "{$e}"
      if [ "$base" -le "$SPAN_E" ] && [ "$SPAN_S" -le "$end" ]; then
        refuse "apt-daily-upgrade.timer can start unattended-upgrade from $s_iso to $e_iso, which the step's span meets: start the step where its span misses that range"
      fi
    done
  fi
  jadd o upgrade_timer "[$w]"
  jadd J_GATE apt "{$o}"
}

# A dump can't be seen leaving the node from on it, so the bulk binds to the
# owner's attestation: each dump's sha256, typed after they check their own
# copy, and for a backup unit, which writes off the node itself, a run that
# started after the recovery point began and succeeded, plus the object's
# name. A recovery point from another day isn't one for this run. Under a
# plan's offnode backup-log, the name is the one the record kept from the
# run's own log, and no owner types it (#785).
RP_MAX_AGE=86400
# Each backup unit's object, from the name the recovery point recorded from
# its run's log: a unit with none is refused, and so is a typed name that
# isn't one of them. Reads and appends gate_recovery's locals (bash's
# dynamic scope): backups, rp_ounits, rp_onames, objects, rp_names.
offnode_from_log() {  # <what approves it, for the refusal>
  local i unit k x s ok
  for i in "${!backups[@]}"; do
    unit=${backups[$i]}
    unit_name unit "$unit"
    k=""
    for x in ${rp_ounits[@]+"${!rp_ounits[@]}"}; do [ "${rp_ounits[$x]}" != "$unit" ] || k=${rp_onames[$x]}; done
    if [ -n "$k" ]; then
      rp_names+=("$k")
    else
      refuse "backup unit $unit's recovery point recorded no object name, which $1 takes from its run's log: give its backup line an object= pattern (references/knob.md), and take the recovery point again"
    fi
  done
  for s in ${objects[@]+"${objects[@]}"}; do
    ok=0
    for k in ${rp_names[@]+"${rp_names[@]}"}; do [ "$k" != "$s" ] || ok=1; done
    [ "$ok" -eq 1 ] ||
      refuse "--offnode-object $s isn't the name the recovery point recorded from a backup unit's log: under $1, the bulk names them itself"
  done
}

gate_recovery() {
  local rec line kind engine unit raw rest db sha path key n=0 i r s x began="" retain="" o="" a="" e iso="" ok u k declared d kc w from
  local by=""
  local -a f=() dbs=() need=() dkeys=() dsums=() dpaths=() backups=() bcovers=()
  local -a rp_ounits=() rp_onames=() rp_olines=() rp_names=() ran_units=() ran_s=() ran_x=() ran_lines=()
  [ "$step" = bulk ] || return 0
  if [ "${#KNOB_DATASTORE[@]}" -eq 0 ]; then
    if [ "${#sums[@]}" -gt 0 ] || [ "${#objects[@]}" -gt 0 ]; then
      refuse "the knob declares no datastore, so there's nothing to attest off the node: if this host holds one, declare it first"
    fi
    jadd J_GATE recovery_point null
    return 0
  fi
  # Units compare with their suffix, whichever way each side spells them.
  for r in "${KNOB_DATASTORE[@]}"; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name u "${f[1]}"
    case ${f[0]} in
      postgres)
        read -r -a dbs <<<"${f[2]}"
        for db in "${dbs[@]}"; do need+=("postgres $u $db"); done ;;
      qdrant) need+=("qdrant $u") ;;
      *) need+=("redis $u") ;;
    esac
  done
  jadds o path "$run/recovery-point"
  if [ "$P_PRIV" = none ] || ! root_read rec "$run/recovery-point"; then
    refuse "the host declares a datastore, and $run holds no recovery point that could be read: take one first, and pass its directory with --run (run.md section 2)"
    jadd J_GATE recovery_point "{$o}"
    return 0
  fi
  while IFS= read -r line; do
    n=$((n + 1))
    [ -n "$line" ] || continue
    kind="" engine="" unit="" rest="" db="" sha="" path=""
    read -r kind engine unit rest <<<"$line"
    # object <backup unit> <name>: the name its run's log gave (#785),
    # placed against the backup lines once they're all read.
    if [ "$kind" = object ]; then
      if [ -n "$engine" ] && [ -n "$unit" ] && [ -z "$rest" ]; then
        unit_name u "$engine"
        rp_ounits+=("$u") rp_onames+=("$unit") rp_olines+=("$n")
      else
        refuse "the recovery point's line $n isn't one apply.sh reads (references/executor.md, an object's name)"
      fi
      continue
    fi
    # ran <backup unit> <start> <end> [<invocation>]: the run it watched
    # (#862), placed the same way.
    if [ "$kind" = ran ]; then
      if [[ "$unit $rest" =~ ^([0-9]{1,12})\ ([0-9]{1,12})(\ [0-9a-f]{32})?$ ]]; then
        unit_name u "$engine"
        ran_units+=("$u") ran_s+=("${BASH_REMATCH[1]}") ran_x+=("${BASH_REMATCH[2]}") ran_lines+=("$n")
      else
        refuse "the recovery point's line $n isn't one apply.sh reads (run.md section 2)"
      fi
      continue
    fi
    raw=$unit
    if [ -n "$unit" ]; then unit_name unit "$unit"; fi
    case $kind:$engine in
      began:*) began=$engine ;;
      dump:postgres) read -r db sha path <<<"$rest"; key="postgres $unit $db" ;;
      dump:redis) read -r sha path <<<"$rest"; key="redis $unit" ;;
      dump:qdrant) read -r sha path <<<"$rest"; key="qdrant $unit" ;;
      # Kept on the node for the check after a restart (#367).
      counts:qdrant) [ -n "$unit" ] && [ -n "$rest" ] || kind=bad ;;
      # How a Redis persists, for a restore (#381).
      persistence:redis)
        case $unit:$rest in
          ?*:aof | ?*:rdb | ?*:none | ?*:unknown) ;;
          *) kind=bad ;;
        esac ;;
      # The AOF manifest's base, for the check after a restart (#733).
      aof-base:redis)
        [[ $unit:$rest =~ ^[^:]+:(unknown|[^[:space:]]+\ [0-9]+)$ ]] || kind=bad ;;
      # A backup line names its unit and each datastore unit it covered, or
      # <unit>:<db> for each database it covered of one (#480).
      backup:*)
        if [ -n "$engine" ] && [ -n "$unit" ]; then
          w=""
          for d in $raw $rest; do cover_name d "$d"; w="$w $d"; done
          backups+=("$engine") bcovers+=("${w# }")
        else
          kind=bad
        fi ;;
      local:* | personal:*) [ -n "$engine" ] || kind=bad ;;
      retain:*) if [[ $engine =~ $date_re ]]; then retain=$engine; else kind=bad; fi ;;
      *) kind=bad ;;
    esac
    if [ "$kind" = dump ]; then
      if [[ $sha =~ $sha_re ]] && [ -n "$path" ]; then
        dkeys+=("$key") dsums+=("$sha") dpaths+=("$path")
      else
        kind=bad
      fi
    fi
    [ "$kind" != bad ] || refuse "the recovery point's line $n isn't one apply.sh reads (run.md section 2)"
  done <<<"$rec"
  # Each names a backup unit the record names, once.
  for i in ${rp_ounits[@]+"${!rp_ounits[@]}"}; do
    s=0
    for u in ${backups[@]+"${backups[@]}"}; do
      unit_name u "$u"
      [ "$u" != "${rp_ounits[$i]}" ] || s=1
    done
    for ((x = 0; x < i; x++)); do [ "${rp_ounits[$x]}" != "${rp_ounits[$i]}" ] || s=0; done
    [ "$s" -eq 1 ] || refuse "the recovery point's line ${rp_olines[$i]} isn't one apply.sh reads (references/executor.md, an object's name)"
  done
  for i in ${ran_units[@]+"${!ran_units[@]}"}; do
    s=0
    for u in ${backups[@]+"${backups[@]}"}; do
      unit_name u "$u"
      [ "$u" != "${ran_units[$i]}" ] || s=1
    done
    for ((x = 0; x < i; x++)); do [ "${ran_units[$x]}" != "${ran_units[$i]}" ] || s=0; done
    [ "$s" -eq 1 ] || refuse "the recovery point's line ${ran_lines[$i]} isn't one apply.sh reads (run.md section 2)"
  done
  if ! is_int "$began"; then
    refuse "the recovery point has no began line, so whether it's this run's is unknown"
  elif [ $((P_NOW - began)) -gt "$RP_MAX_AGE" ]; then
    iso_utc iso "$began"
    refuse "the recovery point began $iso, more than 24 hours ago: take one for this run"
  fi
  iso_utc iso "$began"
  jaddsn o began "$iso"
  jaddsn o retain_until "$retain"
  # A backup line that can't stand in for a dump as the knob spells it is
  # refused here too, whatever the record says (#480).
  for r in ${KNOB_BACKUP[@]+"${KNOB_BACKUP[@]}"}; do
    backup_covers "$r"
    for w in ${BC_WHY[@]+"${BC_WHY[@]}"}; do refuse "$w"; done
  done
  # Each datastore needs a dump, or a backup unit that covered its unit, or
  # that database of it: a backup stands in only for what its line names
  # (CR 194, #480).
  for key in ${need[@]+"${need[@]}"}; do
    s=0
    for i in ${dkeys[@]+"${!dkeys[@]}"}; do [ "${dkeys[$i]}" != "$key" ] || s=1; done
    u=${key#* } u=${u%% *} db=""
    case $key in "postgres "*) db=${key##* } ;; esac
    for i in ${bcovers[@]+"${!bcovers[@]}"}; do
      in_words "$u" "${bcovers[$i]}" && s=1
      if [ -n "$db" ] && in_words "$u:$db" "${bcovers[$i]}"; then s=1; fi
    done
    [ "$s" -eq 1 ] || refuse "the recovery point holds no dump of $key, and no backup unit covered $u"
  done
  for i in ${dkeys[@]+"${!dkeys[@]}"}; do
    s=0
    for sha in ${sums[@]+"${sums[@]}"}; do [ "$sha" != "${dsums[$i]}" ] || s=1; done
    e=""
    jadds e datastore "${dkeys[$i]}"
    jadds e path "${dpaths[$i]}"
    jaddb e attested "$s"
    jpush a "{$e}"
    [ "$s" -eq 1 ] ||
      refuse "the dump ${dpaths[$i]} (${dkeys[$i]}) isn't attested off the node: once the owner's own copy checks out, pass its sha256 with --offnode-sha256"
  done
  jadd o dumps "[$a]"
  for sha in ${sums[@]+"${sums[@]}"}; do
    s=0
    for i in ${dsums[@]+"${!dsums[@]}"}; do [ "${dsums[$i]}" != "$sha" ] || s=1; done
    [ "$s" -eq 1 ] ||
      refuse "--offnode-sha256 $sha matches no dump the recovery point recorded: check which copy it came from"
  done
  a=""
  for i in ${backups[@]+"${!backups[@]}"}; do
    unit=${backups[$i]}
    unit_name unit "$unit"
    e="" ok=0 declared=0 kc=""
    jadds e unit "$unit"
    json_words w "${bcovers[$i]}"
    jadd e datastores "$w"
    # Only the host's own regime stands in for a dump: a unit a backup line
    # names, or the service a declared timer starts, and only for the
    # datastores that line names.
    for r in ${KNOB_BACKUP[@]+"${KNOB_BACKUP[@]}"}; do
      IFS=$KNOB_US read -r -a f <<<"$r"
      unit_name k "${f[0]}"
      if [ "$k" = "$unit" ] || [ "$k" = "${unit%.service}.timer" ]; then
        declared=1
        backup_covers "$r"
        kc="$kc $BC_COVERS"
      fi
    done
    jaddb e declared "$declared"
    # A database the record names is covered by its line's naming it, or
    # its unit whole, which a Postgres unit of one database may (#480).
    w=""
    for d in ${bcovers[$i]}; do
      in_words "$d" "$kc" && continue
      case $d in *:*) in_words "${d%%:*}" "$kc" && continue ;; esac
      w="$w $d"
    done
    if [ "$declared" -eq 0 ]; then
      refuse "backup unit $unit isn't one the knob declares: only the host's own backup regime, named by a backup line (knob.md), stands in for a dump"
    elif [ -n "$w" ]; then
      refuse "backup unit $unit is recorded as covering$w, which its backup line doesn't name: take the recovery point again"
    elif ! unit_show "$unit" Result ExecMainStartTimestamp ExecMainExitTimestamp; then
      refuse "backup unit $unit's last run couldn't be read"
    else
      s=${U_ExecMainStartTimestamp#@} x=${U_ExecMainExitTimestamp#@} from=systemd LR=none
      # systemd holds no run of a unit no active timer keeps loaded, or
      # since a boot: the record's is read (#862), unless the journal's
      # newest run of the unit failed.
      if [ -z "$s$x" ]; then
        from=""
        for d in ${ran_units[@]+"${!ran_units[@]}"}; do
          [ "${ran_units[$d]}" != "$unit" ] || from=record s=${ran_s[$d]} x=${ran_x[$d]}
        done
        journal_last_run "$unit"
      fi
      jaddsn e result "$U_Result"
      jaddsn e run_from "$from"
      iso_utc iso "$s"
      jaddsn e started "$iso"
      # Its start, not its exit: a run begun before the recovery point read
      # the data as it stood then, whenever it finished.
      if [ -z "$from" ]; then
        refuse "systemd holds no run of backup unit $unit, as after a boot or with no active timer, and the recovery point records none: take it again"
      elif [ "$LR" = failed ]; then
        refuse "backup unit $unit's newest run in the journal ended in $LR_SAID, not success"
      elif ! is_int "$s" || ! is_int "$began" || [ "$s" -lt "$began" ]; then
        refuse "backup unit $unit hasn't started since the recovery point began: its last run started ${iso:-never}. Start it, and wait for it to succeed"
      elif ! is_int "$x" || [ "$x" -lt "$s" ]; then
        refuse "backup unit $unit hasn't finished the run it started at $iso"
      elif [ "$U_Result" != success ]; then
        refuse "backup unit $unit's last run ended in ${U_Result:-an unknown result}, not success"
      else
        ok=1
      fi
    fi
    jaddb e ok "$ok"
    jpush a "{$e}"
  done
  jadd o backups "[$a]"
  if [ "${#backups[@]}" -gt 0 ] && [ "$standing" -eq 1 ] && [ "$ST_OFFNODE_LOG" = 1 ]; then
    # #627: a standing line that says offnode-log approves the name the
    # run's log gave, as a plan's offnode backup-log does (#785).
    by=standing
    offnode_from_log "the standing line's offnode-log"
  elif [ "${#backups[@]}" -gt 0 ] && [ -n "$planf" ]; then
    # Under a plan no owner is present to type a name: the plan approves
    # the one the run's log gave, or none (#785).
    if [ "$PLAN_OFFNODE" != backup-log ]; then
      refuse "the plan ${PLAN_ID:-given} doesn't approve naming the object a backup unit wrote off the node, and no owner is present to type it: add offnode backup-log to its [host $host] section, or run the bulk in the host's own session (references/executor.md)"
    else
      by=plan
      offnode_from_log "the plan's offnode backup-log"
    fi
  else
    [ "${#backups[@]}" -eq 0 ] || by=typed
    if [ "${#objects[@]}" -ne "${#backups[@]}" ]; then
      refuse "${#backups[@]} backup units wrote off the node, and ${#objects[@]} --offnode-object names were given: name each one's object, once the owner confirms it exists"
    fi
    rp_names=(${objects[@]+"${objects[@]}"})
  fi
  a=""
  for s in ${rp_names[@]+"${rp_names[@]}"}; do jpushs a "$s"; done
  jadd o objects "[$a]"
  jaddsn o offnode "$by"
  jadd J_GATE recovery_point "{$o}"
}

# Whether what a step writes fits, and stays under the disk GC's headroom
# line (#390): _probe-lib.sh's step_space and space_gate. A held step reads
# the lists its bulk refreshed, so it's gated here; the bulk's figures are
# right only once it has refreshed them, so do_bulk reads its own after.
# ARCH_OWN: whether the run has its own archives (#818, below).
SPACE_REASONS=() BULK_DOWNLOAD="" ARCH_OWN=0
space_check() {  # <the step> <package>...: SPACE_REASONS := why it can't run
  local what=$1
  shift
  SPACE_REASONS=()
  if ! step_space "$@"; then
    SPACE_REASONS+=("the sizes $what would write couldn't be read: $SS_WHY")
    jadd J_GATE space null
    return 0
  fi
  # The bulk downloads for its held steps too (#818).
  if [ -n "$BULK_DOWNLOAD" ]; then SS_DOWNLOAD=$BULK_DOWNLOAD; fi
  space_gate "$what"
  jadd J_GATE space "$SPACE_JSON"
  SPACE_REASONS=(${SPACE_WHY[@]+"${SPACE_WHY[@]}"})
}

gate_space() {
  local i r
  local -a pk=()
  [ "$step" != bulk ] || return 0
  [ "$P_PRIV" != none ] || return 0
  # What the bulk fetched for this step is in the run's own archives (#818).
  if root_read r "$run/lane.conf" && [[ $r == *"Dir::Cache::archives \"$ARCHIVES/\";"* ]]; then
    ARCH_OWN=1 LANE_FILE=1 SS_ARCHIVES=$ARCHIVES
  fi
  for i in ${RUN_HOLD_STEP[@]+"${!RUN_HOLD_STEP[@]}"}; do
    [ "${RUN_HOLD_STEP[$i]}" != "$step" ] || pk+=("${RUN_HOLD_PKG[$i]}")
  done
  space_check "step $step" ${pk[@]+"${pk[@]}"}
  for r in ${SPACE_REASONS[@]+"${SPACE_REASONS[@]}"}; do refuse "$r"; done
}

# Each restarter's state, read and recorded before the step. A held step
# stops the active ones around its restart.
R_UNIT=() R_BEFORE=()
gate_restarters() {
  local r u st a="" e
  local -a f=()
  for r in ${KNOB_RESTARTER[@]+"${KNOB_RESTARTER[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name u "${f[0]}"
    # is-active reads a unit that doesn't exist as inactive (exit 4, systemd
    # 255), so a misspelled restarter would never be stopped.
    if ! unit_show "$u" LoadState; then
      refuse "restarter $u (line ${f[1]}): whether it's a unit on this host couldn't be read"
    elif [ "$U_LoadState" = not-found ]; then
      refuse "restarter $u (line ${f[1]}) isn't a unit on this host: a misspelled one leaves the real restarter running through the restart"
    fi
    st=$(systemctl is-active -- "$u" 2>/dev/null) || true
    R_UNIT+=("$u") R_BEFORE+=("${st:-unknown}")
    e=""
    jadds e unit "$u"
    jadds e state "${st:-unknown}"
    jpush a "{$e}"
  done
  jadd J_GATE restarters "[$a]"
}

emit() {
  local o="" a="" r
  jadds a step "$step"
  jadds a lane "$LANE"
  jadds a run "$run"
  jaddb a approved "$approve"
  plan_approval r "$approve" "$planf" "$standing"
  jadd a approval "$r"
  jadds a host "$host"
  jadds a knob "$config"
  jadd a knob_copy "$KNOB_COPY_J"
  jadd o apply "{$a}"
  a=""
  for r in ${REFUSED[@]+"${REFUSED[@]}"}; do jpushs a "$r"; done
  jadd o refused "[$a]"
  jadd o gate "{$J_GATE}"
  jadd o holds "$J_HOLDS"
  jadd o installed "$J_INSTALLED"
  jadd o archives "$J_ARCHIVES"
  jadd o upgrade "$J_UPGRADE"
  jadd o health "$J_HEALTH"
  jadd o recovery "$J_RECOVERY"
  jadd o qdrant "$J_QDRANT"
  jadd o redis "$J_REDIS"
  jadd o restarters "$J_RESTARTERS"
  jadd o stale_binary "$J_STALE"
  jadd o stale_binary_unread "$J_STALE_UNREAD"
  jadd o verdict "$J_VERDICT"
  jadd o abort "$J_ABORT"
  a=""
  for r in ${NEXT[@]+"${NEXT[@]}"}; do jpushs a "$r"; done
  jadd o next "[$a]"
  jadd o reprobe "$J_REPROBE"
  printf '{%s}\n' "$o"
}

# What the run records of the bulk's approval (CR 2530).
RUN_APPROVAL=session
if [ -n "$planf" ]; then RUN_APPROVAL=plan; elif [ "$standing" -eq 1 ]; then RUN_APPROVAL="standing $LANE"; fi
gate_host
gate_uu
gate_lane
gate_dpkg
gate_run
gate_reboot
gate_dry
gate_step_span
gate_plan
gate_standing
gate_apt
gate_recovery
gate_restarters
gate_space
# Last, so its reading is the freshest.
gate_inflight

if [ "${#REFUSED[@]}" -gt 0 ]; then
  for _r in "${REFUSED[@]}"; do echo "apply: refused: $_r" >&2; done
  emit
  exit 3
fi

# --- the step -------------------------------------------------------------------
# From here on the host changes. Each failure is recorded, and stops what
# would follow it.

# The holds apt-mark should show now: the owner's, plus the run's own for
# every held step that hasn't released them.
expected_holds() {  # <var>
  local _eh=$BEFORE_HOLDS _i
  for _i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
    in_words "${RUN_HOLD_STEP[$_i]}" "$RELEASED" || _eh="$_eh ${RUN_HOLD_PKG[$_i]}"
  done
  words_of "$1" "$_eh"
}

check_holds() {
  local want got p missing="" extra=""
  local -a w=()
  expected_holds want
  capture got apt-mark showhold
  if [ "$CAP_RC" -ne 0 ]; then
    fail "apt-mark showhold couldn't be read after the step, so the holds are unproven"
    return 0
  fi
  words_of got "$got"
  read -r -a w <<<"$want" || true
  for p in ${w[@]+"${w[@]}"}; do in_words "$p" "$got" || missing="$missing $p"; done
  read -r -a w <<<"$got" || true
  for p in ${w[@]+"${w[@]}"}; do in_words "$p" "$want" || extra="$extra $p"; done
  if [ -n "$missing$extra" ]; then
    fail "apt-mark showhold isn't the owner's holds plus the run's unreleased ones:${missing:+ not held:$missing}${extra:+;}${extra:+ held besides:$extra}"
  fi
}

# The one-origin lane is there to take its origin's fix, and
# unattended-upgrade passes a package over without failing. It logs why, in
# a "Package <name> is ..." line: "kept back because a related package is
# kept back" for one whose upgrade needs a package the lane skips, "is
# blacklisted" for one the host's own Package-Blacklist names. With nothing
# else to take, it logs "No packages found" and exits 0 (2.9.1's
# find_kept_packages, read 2026-10-03; the blacklist's, seen live on noble the
# same day). So what the step took is read from apt afterwards: each of
# LANE_TAKE, the origin's packages this step is to take, must no longer be
# pending.
LANE_TAKE="" ORIGIN_LEFT="" ORIGIN_READ=0 ORIGIN_ERR=""
# The pending set (sim_pending, #819). In the one-origin lane, with what only
# dist-upgrade's removals would let through too: the lane is there to take its
# origin's fix, so a package of its that no lane can take still counts as
# left, and another origin's is still skipped by name.
sim_lane() {  # <var> [apt option...]
  local _sl_o
  sim_pending _sl_o "${@:2}" || return 1
  case $LANE in origin:*) sim_add _sl_o "$_sl_o" "$SP_RAW" ;; esac
  printf -v "$1" '%s' "$_sl_o"
}
read_origin_left() {
  local out kw p rest
  if ! sim_lane out "${APT_SIM_PHASED[@]}"; then
    ORIGIN_ERR=$SP_WHY
    return 0
  fi
  ORIGIN_READ=1
  while read -r kw p rest; do
    if [ "$kw" = Inst ] && in_words "$p" "$LANE_TAKE"; then ORIGIN_LEFT="$ORIGIN_LEFT $p"; fi
  done <<<"$out"
}

# The run's own archives (#818): a directory docker-clean doesn't empty
# between two install steps, holding everything the run takes before it holds
# or installs anything. ARCH_OWN, set at the space gate, is 1 where the
# run's lane.conf points apt at it.
# Root's, but for partial/, which apt's sandbox user downloads into; without
# that user, apt downloads as root. The script runs as root, in sh: its
# expansions are its own.
# shellcheck disable=SC2016
archives_make() {  # keep or empty
  as_root sh -c 'umask 022
    mkdir -p -- "$1/partial" && chmod 755 "$1" && chmod 700 "$1/partial" || exit 1
    chown _apt "$1/partial" 2>/dev/null || :
    [ "$2" = keep ] || rm -f -- "$1"/*.deb "$1"/partial/*.deb "$1/.taking"' sh "$ARCHIVES" "$1"
}

# Copies in each of the dry run's downloads the refreshed index still lists,
# by the index's own sha256. apt trusts a file already in its archives at its
# size and never hashes it again (2.8.4), and the dry run's directory is the
# session user's, so the copy is what's hashed, after it's root's.
# ARCH_TOOK counts them, and ARCH_LEFT names each one not taken.
ARCH_TOOK=0 ARCH_LEFT="" ARCH_WHY=""
# The script runs as root, in sh: its expansions are its own. capture calls it.
# shellcheck disable=SC2016,SC2329
archives_copy() {
  as_root sh -c 'umask 077
    while read -r h f; do
      [ -f "$2/$f" ] || continue
      if cp -- "$2/$f" "$1/.taking" && x=$(sha256sum <"$1/.taking") && [ "${x%% *}" = "$h" ] &&
        chmod 644 "$1/.taking" && mv -f -- "$1/.taking" "$1/$f"; then
        echo "took $f"
      else
        rm -f -- "$1/.taking"
        echo "left $f"
      fi
    done' sh "$ARCHIVES" "$dryrun/archives"
}
archives_take() {  # <name>:<arch>=<version>...
  local out l k p="" a="" v="" h="" list=""
  local -a ask=()
  for k in "$@"; do
    k=${k%%=*}
    ask+=("${k%:all}")
  done
  [ "${#ask[@]}" -gt 0 ] || return 0
  # Every version each has: the security lane takes one older than the
  # candidate, where -updates has a newer.
  capture out apt-cache show "${ask[@]}"
  if [ "$CAP_RC" -ne 0 ]; then
    ARCH_WHY="apt-cache show exited $CAP_RC${CAP_ERR:+: $CAP_ERR}, so nothing the dry run downloaded could be checked"
    return 0
  fi
  while IFS= read -r l; do
    case $l in
      "Package: "*) p=${l#Package: } ;;
      "Architecture: "*) a=${l#Architecture: } ;;
      "Version: "*) v=${l#Version: } ;;
      "SHA256: "*) h=${l#SHA256: } ;;
      "")
        # The installed version's own record has no hash.
        if [ -n "$p" ] && [ -n "$a" ] && [ -n "$v" ] && [ -n "$h" ]; then
          list="$list$h ${p}_${v//:/%3a}_$a.deb"$'\n'
        fi
        p="" a="" v="" h="" ;;
    esac
  done <<<"$out"$'\n'
  capture out archives_copy <<<"$list"
  if [ "$CAP_RC" -ne 0 ]; then ARCH_WHY="copying the dry run's downloads exited $CAP_RC${CAP_ERR:+: $CAP_ERR}"; fi
  while read -r k l; do
    case $k in
      took) ARCH_TOOK=$((ARCH_TOOK + 1)) ;;
      left) ARCH_LEFT="$ARCH_LEFT $l" ;;
    esac
  done <<<"$out"
}

# Fills them for the whole run, held steps included, before any hold: what
# the dry run downloaded, then what it didn't, published since, which is the
# likeliest to lag. unattended-upgrade --download-only selects as the run
# will, and exits 0 when a .deb doesn't come, or when the fetch itself
# raises (2.9.1), so its log is read: it must say the fetch completed.
# Anything less fails the bulk here, with nothing held.
archives_fill() {  # <name>:<arch>=<version>...
  local out rc=0 bad="" o="" w f n=0 put=root_append
  local log=$run/download.log
  # Added to the file the bulk just wrote for its lane, or its phased
  # blacklist. Where it wrote none, one there is an earlier try's.
  if [ "$LANE" = security ] && [ "$LANE_FILE" -eq 0 ]; then put=root_write; fi
  if ! printf 'Dir::Cache::archives "%s/";\n' "$ARCHIVES" | "$put" "$run/lane.conf"; then
    fail "$run/lane.conf couldn't be written: nothing was held or upgraded"
    return 0
  fi
  LANE_FILE=1
  archives_take "$@"
  echo "apply: downloading what the dry run didn't; the log is $log" >&2
  root_logged "$log" env "APT_CONFIG=$run/lane.conf" choom -n 0 -- unattended-upgrade --download-only -d || rc=$?
  root_read out "$log" || out=""
  fetch_failures bad "$out"
  for f in "$ARCHIVES"/*.deb; do
    if [ -f "$f" ]; then n=$((n + 1)); fi
  done
  jadds o dir "$ARCHIVES"
  jaddn o reused "$ARCH_TOOK"
  jaddn o fetched "$((n > ARCH_TOOK ? n - ARCH_TOOK : 0))"
  json_words w "$ARCH_LEFT"
  jadd o not_reused "$w"
  jaddsn o why "$ARCH_WHY"
  jadds o log "$log"
  J_ARCHIVES="{$o}"
  if [ -n "$bad" ]; then
    fail "$bad didn't download: nothing was held or upgraded. A mirror address that lags answers 404 for a package it doesn't have yet, so run the bulk again"
  elif [ "$rc" -ne 0 ]; then
    fail "unattended-upgrade --download-only exited $rc: read $log. Nothing was held or upgraded"
  elif [[ $out == *"GetArchives() failed"* || $'\n'$out$'\n' != *$'\n'"fetch.run() result: 0"$'\n'* ]]; then
    fail "unattended-upgrade --download-only exited 0, but didn't log a completed fetch: read $log. Nothing was held or upgraded"
  fi
}

# Emptied once no hold of the run's is left to take from them. It's only
# space, so a failure is said and fails nothing.
archives_done() {
  local i
  [ "$ARCH_OWN" -eq 1 ] && [ "${#FAILED[@]}" -eq 0 ] || return 0
  for i in ${RUN_HOLD_STEP[@]+"${!RUN_HOLD_STEP[@]}"}; do
    in_words "${RUN_HOLD_STEP[$i]}" "$RELEASED" || return 0
  done
  archives_make empty || NEXT+=("$ARCHIVES couldn't be emptied: remove its .deb files.")
}

UU_RC="" UU_WALL="" UU_RSS="" UU_INSTALLED=0 UU_NOTHING=0 UU_UPGRADED="" UU_REMOVED=""
run_uu() {
  local log=$run/$step.log rss=$run/$step.max-rss-kib t0 out line o="" w p un="" n bad=""
  local -a lenv=()
  # Another lane adds its origins to the host's own through APT_CONFIG,
  # read before apt.conf.d.
  if [ "$LANE" != security ] || [ "$LANE_FILE" = 1 ]; then lenv=("APT_CONFIG=$run/lane.conf"); fi
  rss_timer "$rss"
  echo "apply: running unattended-upgrade for $step; its log is $log" >&2
  t0=$SECONDS
  UU_RC=0
  # NEEDRESTART_MODE backs up the drop-in: in apt's hook there's no -r, so
  # the variable wins. choom puts the step at adj 0, so the kernel doesn't
  # sacrifice a production service to protect a -1000 session. No memory
  # cap: a kill mid-dpkg leaves packages half-configured.
  root_logged "$log" env ${lenv[@]+"${lenv[@]}"} NEEDRESTART_MODE=l choom -n 0 -- ${TIMER[@]+"${TIMER[@]}"} unattended-upgrade -v || UU_RC=$?
  UU_WALL=$((SECONDS - t0))
  if [ "${#TIMER[@]}" -gt 0 ] && root_read out "$rss"; then rss_of UU_RSS "$out"; fi
  root_read out "$log" || out=""
  if [ "$UU_RC" -ne 0 ]; then
    fetch_failures bad "$out"
    [ -z "$bad" ] || bad=". It couldn't download $bad"
  fi
  while IFS= read -r line; do
    case $line in
      *"All upgrades installed"*) UU_INSTALLED=1 ;;
      *"No packages found that can be upgraded unattended"*) UU_NOTHING=1 ;;
      *"Packages that will be upgraded:"*) UU_UPGRADED=${line#*Packages that will be upgraded:} ;;
      *"Packages that were successfully auto-removed:"*) UU_REMOVED=${line#*auto-removed:} ;;
    esac
  done <<<"$out"
  case $LANE in
    origin:*)
      if [ -z "$LANE_TAKE" ]; then
        ORIGIN_READ=1
      elif [ "$UU_RC" -eq 0 ]; then
        read_origin_left
      fi ;;
  esac
  jaddn o exit "$UU_RC"
  # The one-origin lane's: what the step was to take from the origin, and
  # what apt still has pending of it, or null when that wasn't read.
  case $LANE in
    origin:*)
      json_words w "$LANE_TAKE"
      jadd o origin_pending "$w"
      w=null
      if [ "$ORIGIN_READ" -eq 1 ]; then json_words w "$ORIGIN_LEFT"; fi
      jadd o origin_left "$w" ;;
  esac
  jaddn o wall_seconds "$UU_WALL"
  jaddn o max_rss_kib "$UU_RSS"
  jaddb o all_installed "$UU_INSTALLED"
  jaddb o nothing_to_do "$UU_NOTHING"
  json_words w "$UU_UPGRADED"
  jadd o upgraded "$w"
  json_words w "$UU_REMOVED"
  jadd o auto_removed "$w"
  # What the bulk took that its dry run didn't count: published since. On
  # power-map, noble-security's libcpanel-json-xs-perl came out between a
  # 01:04Z dry run and a 05:36Z bulk, and only a diff by hand found it
  # (#680). Read against the dry run's selection, so null where that wasn't.
  if [ "$step" = bulk ]; then
    w=null
    if [ "$DRY_COUNTED_READ" -eq 1 ]; then
      for p in $UU_UPGRADED; do in_words "$p" "$DRY_COUNTED" || un="$un $p"; done
      json_words w "$un"
    fi
    jadd o uncounted "$w"
    n=""
    if is_int "$DRY_BEGAN"; then n=$((P_NOW - DRY_BEGAN)); fi
    jaddn o dry_run_age_seconds "$n"
    if [ -n "$un" ]; then
      words_of un "$un"
      NEXT+=("The bulk took what its dry run didn't count, published in the ${n:-unknown} s since it began: $un (upgrade.uncounted). Read them before the next approval.")
    fi
  fi
  jadds o log "$log"
  J_UPGRADE="{$o}"
  # The verdict: the exit code, the line, and dpkg's own audit. Never a
  # count of "Failed" or "error" lines: a clean apply logged about 100.
  if [ "$UU_RC" -ne 0 ]; then
    fail "unattended-upgrade exited $UU_RC: read $log$bad"
  elif [ "$UU_INSTALLED" -eq 0 ] && [ "$UU_NOTHING" -eq 0 ]; then
    fail "unattended-upgrade exited 0, but logged neither \"All upgrades installed\" nor \"No packages found\": read $log. Update-Days or InstallOnShutdown can make it skip the run"
  elif [ -n "$ORIGIN_ERR" ]; then
    fail "after the upgrade, $ORIGIN_ERR, so whether it took$LANE_TAKE from the ${LANE#origin:} origin is unknown"
  elif [ -n "$ORIGIN_LEFT" ]; then
    fail "unattended-upgrade exited 0 but left$ORIGIN_LEFT from the ${LANE#origin:} origin pending: $log says why, in a \"Package <name> is ...\" line for each. One kept back by a related package from another origin, which this lane skips, needs a lane that takes both, such as maintenance; one in the probe's pending.blocked, no lane takes (#819)"
  fi
  capture out as_root dpkg --audit
  if [ "$CAP_RC" -ne 0 ] || [ -n "$out" ]; then
    line=${out%%$'\n'*}
    fail "dpkg --audit isn't clean after the step: ${line:-${CAP_ERR:-exit $CAP_RC}}"
  fi
}

# Every health command, every second, each result logged with its time,
# until all of them pass twice in a row or the time runs out.
HEALTH_OK=""
poll_health() {
  local r c l rc all streak=0 polls=0 t0=$SECONDS log=$run/$step-health.log lines="" ts o=""
  local -a f=()
  if [ "${#KNOB_HEALTH[@]}" -eq 0 ]; then
    jaddn o declared 0
    jadd o passed null
    J_HEALTH="{$o}"
    return 0
  fi
  while :; do
    polls=$((polls + 1))
    all=1
    for r in "${KNOB_HEALTH[@]}"; do
      IFS=$KNOB_US read -r -a f <<<"$r"
      c=${f[0]} l=${f[1]}
      rc=0
      knob_cmd "$c" >/dev/null 2>&1 || rc=$?
      iso_utc ts "$(date +%s)"
      lines="$lines$ts line $l exit $rc"$'\n'
      echo "apply: health $ts line $l exit $rc" >&2
      [ "$rc" -eq 0 ] || all=0
    done
    if [ "$all" -eq 1 ]; then streak=$((streak + 1)); else streak=0; fi
    if [ "$streak" -ge 2 ]; then
      HEALTH_OK=1
      break
    fi
    if [ $((SECONDS - t0)) -ge "$health_within" ]; then
      HEALTH_OK=0
      break
    fi
    sleep 1
  done
  printf '%s' "$lines" | root_write "$log" || fail "the health log $log couldn't be written"
  jaddn o declared "${#KNOB_HEALTH[@]}"
  jaddn o polls "$polls"
  jaddb o passed "$HEALTH_OK"
  jaddn o within_seconds "$health_within"
  jadds o log "$log"
  J_HEALTH="{$o}"
  [ "$HEALTH_OK" -eq 1 ] ||
    fail "the health checks didn't pass twice in a row within $health_within s: read $log"
}

# Every declared data store's start, before a held step's upgrade and after
# it (CR 1294): its unit's ActiveEnterTimestamp, and for a Qdrant line its
# container's StartedAt too, since a docker step restarts the container under
# a unit whose start doesn't move. "?" when it can't be read.
DS_WHAT=() DS_BEFORE=()
ds_start() {  # <var> <unit, or container:<name>>
  local _ds_t="?" _ds_o
  case $2 in
    container:*)
      if have docker && _ds_o=$(docker inspect --format '{{.State.StartedAt}}' -- "${2#container:}" 2>/dev/null) &&
        [ -n "$_ds_o" ]; then _ds_t=$_ds_o; fi ;;
    *) if unit_show "$2" ActiveEnterTimestamp; then _ds_t=$U_ActiveEnterTimestamp; fi ;;
  esac
  printf -v "$1" '%s' "$_ds_t"
}

ds_mark() {
  local r u t
  local -a f=() q=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name u "${f[1]}"
    ds_start t "$u"
    DS_WHAT+=("$u") DS_BEFORE+=("$t")
    if [ "${f[0]}" = qdrant ]; then
      read -r -a q <<<"${f[2]}"
      ds_start t "container:${q[0]}"
      DS_WHAT+=("container:${q[0]}") DS_BEFORE+=("$t")
    fi
  done
}

# Each recovery line once, after a held step's health checks and its data
# stores' own checks pass (#423): a real request, a new row, a cache hit,
# which every probe would repeat if it were a health line. Only after a step
# that restarted a declared data store (CR 1294), or one whose start couldn't
# be read, since unread is never "didn't restart". Not after a step that
# failed: the abort branch is already taken.
run_recovery() {
  local r rc a="" e="" o="" ok=1 said i t moved="" unread="" w
  local -a f=()
  jaddn o declared "${#KNOB_RECOVERY[@]}"
  for i in ${DS_WHAT[@]+"${!DS_WHAT[@]}"}; do
    ds_start t "${DS_WHAT[$i]}"
    if [ "$t" = "?" ] || [ "${DS_BEFORE[$i]}" = "?" ]; then
      unread="$unread ${DS_WHAT[$i]}"
    elif [ "$t" != "${DS_BEFORE[$i]}" ]; then
      moved="$moved ${DS_WHAT[$i]}"
    fi
  done
  json_words w "$moved"
  jadd o restarted "$w"
  json_words w "$unread"
  jadd o unread "$w"
  if [ "${#FAILED[@]}" -gt 0 ] || [ "${#KNOB_RECOVERY[@]}" -eq 0 ]; then
    jadd o checks "[]"
    jadd o passed null
    J_RECOVERY="{$o}"
    return 0
  fi
  if [ -z "$moved$unread" ]; then
    jadd o checks "[]"
    jadd o passed null
    jadds o skipped "the step restarted no declared data store, so no recovery line ran: each makes a real request or writes a row (#423)"
    J_RECOVERY="{$o}"
    return 0
  fi
  for r in "${KNOB_RECOVERY[@]}"; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    rc=0
    knob_cmd "${f[0]}" >/dev/null 2>&1 </dev/null || rc=$?
    echo "apply: recovery line ${f[1]} exit $rc" >&2
    e=""
    jadds e command "${f[0]}"
    jaddn e line "${f[1]}"
    jaddn e exit "$rc"
    jpush a "{$e}"
    if [ "$rc" -ne 0 ]; then
      ok=0
      says said "$rc"
      fail "the recovery check on knob line ${f[1]} $said after the step: the path through the data store isn't proven"
    fi
  done
  jadd o checks "[$a]"
  jaddb o passed "$ok"
  J_RECOVERY="{$o}"
}

# The holds this run still has on, for the abort and the record: each one
# apt-mark still shows, whatever its step, since a release can fail part-way
# and a hold can fail to take. Only when showhold can't be read, those of the
# steps that haven't released theirs.
holds_left() {  # <var>: JSON array
  local _hl="" _i _e _now="" _read=1
  capture _now apt-mark showhold
  if [ "$CAP_RC" -ne 0 ]; then _read=0 _now=""; fi
  words_of _now "$_now"
  for _i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
    if [ "$_read" -eq 1 ]; then
      in_words "${RUN_HOLD_PKG[$_i]}" "$_now" || continue
    else
      in_words "${RUN_HOLD_STEP[$_i]}" "$RELEASED" && continue
    fi
    _e=""
    jadds _e step "${RUN_HOLD_STEP[$_i]}"
    jadds _e package "${RUN_HOLD_PKG[$_i]}"
    jpush _hl "{$_e}"
  done
  printf -v "$1" '[%s]' "$_hl"
}

# Each knob service's binary after the step (#699). A process still running
# a file dpkg replaced reads "<path> (deleted)" at /proc/<pid>/exe, and runs
# the old version until it restarts. A postinst that restarts nothing leaves
# it there, though the step installed the new version and its health
# passed: cloudflared's unit, which `cloudflared service install` writes
# outside the package's files, ran the replaced binary until a reboot. Read
# for every declared service, whichever step replaced its binary, so one an
# earlier step or unattended-upgrades left is named too. Not a failure: the
# step did what it ran, so the verdict says what hasn't taken effect.
#
# Every process in the unit's cgroup, as reboot_pids lists them, not its
# MainPID alone: a oneshot's RemainAfterExit, or Type=forking with
# GuessMainPID=no, leaves MainPID at 0 or a wrapper while the daemon runs
# as its child (CR 2778). What needrestart passes over isn't stale: a memfd
# exec reads "/memfd:<name> (deleted)", and no restart clears it (CR 2776).
stale_owner() {  # <path>: SO_PKG, SO_VER := its package and installed version, or empty
  local _so_out _so_l _so_v
  SO_PKG="" SO_VER=""
  case $1 in /*) ;; *) return 0 ;; esac
  # path_owners retries a usr-merged path without /usr, as noble's dpkg
  # records iproute2's /sbin/ip, which /proc reads as /usr/sbin/ip (CR
  # 2777). Its first package, as reboot_maps reads them all (#703).
  path_owners _so_out "$1" || return 0
  _so_l=${_so_out%%[[:space:]]*}
  SO_PKG=${_so_l%%:*}
  [ -n "$SO_PKG" ] || return 0
  capture _so_out dpkg-query -W "$SO_PKG"
  while read -r _so_l _so_v; do
    if [ "${_so_l%%:*}" = "$SO_PKG" ]; then SO_VER=$_so_v; fi
  done <<<"$_so_out"
}

SO_PKG="" SO_VER=""
read_stale() {
  local r u pids pid x path o="" un="" e what rc t seen hit unread
  local -a f=()
  for r in ${KNOB_SERVICE[@]+"${KNOB_SERVICE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name u "${f[0]}"
    if ! reboot_pids pids "$u"; then
      e=""
      jadds e unit "$u"
      jadd e pid null
      jadds e why "$RB_WHY"
      jpush un "{$e}"
      STALE_NEXT+=("read $u's binary by hand: sudo readlink /proc/<each pid in its cgroup>/exe, where a target ending (deleted) means this step hasn't taken effect for it")
      continue
    fi
    seen=$'\n' hit=0 unread=0
    for pid in $pids; do
      capture x as_root readlink -- "$PROC_DIR/$pid/exe"
      if [ "$CAP_RC" -ne 0 ] || [ -z "$x" ]; then
        # Exited since its cgroup was read, only where root finds no entry.
        rc=0
        as_root test -e "$PROC_DIR/$pid" || rc=$?
        [ "$rc" -ne 1 ] || continue
        e=""
        jadds e unit "$u"
        jaddn e pid "$pid"
        jadds e why "/proc/$pid/exe couldn't be read as root"
        jpush un "{$e}"
        if [ "$unread" -eq 0 ]; then
          STALE_NEXT+=("read $u's binary by hand: sudo readlink /proc/$pid/exe, where a target ending (deleted) means this step hasn't taken effect for it")
        fi
        unread=1
        continue
      fi
      x=${x%%$'\n'*}
      case $x in *" (deleted)") ;; *) continue ;; esac
      if deleted_passed_over "$x"; then continue; fi
      path=${x% (deleted)}
      # One entry a binary: a daemon's workers share it.
      case $seen in *$'\n'"$path"$'\n'*) continue ;; esac
      seen="$seen$path"$'\n'
      # The file now at that path is the new version's.
      stale_owner "$path"
      e=""
      jadds e unit "$u"
      jaddn e pid "$pid"
      jadds e path "$path"
      jaddsn e package "$SO_PKG"
      jaddsn e version "$SO_VER"
      t=0
      if [ -n "$SO_PKG" ] && in_words "$SO_PKG" "$UU_UPGRADED"; then t=1; fi
      jaddb e taken "$t"
      jpush o "{$e}"
      hit=1
      what="${SO_PKG:-the package owning $path}${SO_VER:+ $SO_VER}"
      NOT_IN_EFFECT+=("$u still runs the replaced $path, so $what hasn't taken effect for it")
      STALE_NEXT+=("restart $u, or reboot, before $what takes effect: it still runs the replaced $path (stale_binary)")
    done
    STALE_N=$((STALE_N + hit))
  done
  J_STALE="[$o]" J_STALE_UNREAD="[$un]"
}

STOPPED=""
finish() {
  local o="" a="" r rc=0 out result=ok ok=1 left u i err="" aa
  if [ "$STARTED" -eq 1 ]; then read_stale; fi
  if [ "${#FAILED[@]}" -gt 0 ]; then result=failed; fi
  if [ "$STARTED" -eq 1 ]; then
    printf '%s\t%s\t%s\t%s\t%s\n' "$step" "$result" "$P_NOW" "${UU_WALL:-}" "${UU_RSS:-}" | root_append "$run/steps" ||
      { fail "$run/steps couldn't be written: the run's state is unrecorded"; result=failed; }
    record_skill "$run" "$step" "$_libdir"
  fi
  # After the record, so a record that couldn't be written fails the verdict.
  for r in ${FAILED[@]+"${FAILED[@]}"}; do jpushs a "$r"; done
  if [ "$result" = failed ]; then ok=0; fi
  jaddb o ok "$ok"
  jadd o why "[$a]"
  a=""
  for r in ${VERSION_MOVED[@]+"${VERSION_MOVED[@]}"}; do
    jpushs a "$r"
    NEXT+=("A version moved since the dry run, for the owner to read before the next approval: $r.")
  done
  jadd o version_moved "[$a]"
  a=""
  for r in ${NOT_IN_EFFECT[@]+"${NOT_IN_EFFECT[@]}"}; do jpushs a "$r"; done
  jadd o not_in_effect "[$a]"
  J_VERDICT="{$o}"
  if [ "$result" = failed ] && [ "$STARTED" -eq 0 ]; then
    o="" a="" left="[]"
    if [ "$step" = bulk ]; then
      jpushs a "Nothing was held or upgraded: fix what failed, then run this step again."
    else
      holds_left left
      jpushs a "Nothing was upgraded, and the step isn't recorded: fix what failed, then run it again."
    fi
    if [ -n "$STOPPED" ]; then
      jpushs a "These restarters are still stopped:$STOPPED. Start each when the owner decides."
    fi
    jadd o instructions "[$a]"
    jadd o holds_left "$left"
    json_words a "$STOPPED"
    jadd o restarters_stopped "$a"
    J_ABORT="{$o}"
  elif [ "$result" = failed ]; then
    holds_left left
    o="" a=""
    jpushs a "Stop: no further held step, and no reboot, until the owner decides (run.md, Abort branch)."
    jpushs a "If dpkg --audit lists anything, consider sudo dpkg --configure -a, after recording the state."
    jpushs a "A rollback reinstalls the version recorded in $run/before-versions. Where apt's cache is emptied after each run (docker-clean), fetch it from snapshot.ubuntu.com."
    if [ "$left" != "[]" ]; then
      jpushs a "Each hold this run left is still on: release it with sudo apt-mark unhold <package>, or declare it as exception held:<package> <review-by> <reason>. An undeclared hold skips that package in every later run."
    fi
    if [ -n "$STOPPED" ]; then
      jpushs a "These restarters are still stopped:$STOPPED. Start each when the owner decides."
    fi
    jadd o instructions "[$a]"
    jadd o holds_left "$left"
    json_words a "$STOPPED"
    jadd o restarters_stopped "$a"
    J_ABORT="{$o}"
  else
    # In the knob's order, not apt's, by this script's own path: from the
    # project root, a bare apply.sh resolves to nothing (#63).
    for u in $HOLD_STEPS; do
      in_words "$u" "$RELEASED" && continue
      for i in ${RUN_HOLD_STEP[@]+"${!RUN_HOLD_STEP[@]}"}; do
        [ "${RUN_HOLD_STEP[$i]}" = "$u" ] || continue
        approval_args aa "$planf" "$standing"
        NEXT+=("bash \"$_libdir/apply.sh\" --approve$aa --step $u --run \"$run\": approval 3(a), a restart")
        break
      done
    done
    NEXT+=(${STALE_NEXT[@]+"${STALE_NEXT[@]}"})
    case $STALE_N in
      0) NEXT+=("the reboot decision: reboot-and-record.md section 4") ;;
      1) NEXT+=("the reboot decision: reboot-and-record.md section 4. 1 declared service still runs a replaced binary (stale_binary): restart it, or reboot") ;;
      *) NEXT+=("the reboot decision: reboot-and-record.md section 4. $STALE_N declared services still run a replaced binary (stale_binary): restart them, or reboot") ;;
    esac
  fi
  # #627 (CR 5266): under defer-reboot the standing chain refuses any reboot,
  # so one the upgrade itself made due is owed too, though the bulk read
  # none before it.
  if [ "$step" = bulk ] && [ "$STARTED" -eq 1 ] && [ "$standing" -eq 1 ] && [ "$ST_DEFER_REBOOT" = 1 ]; then
    local owed=""
    if root_read owed "$run/reboot-deferred"; then
      owed=1
    elif [ -e "$REBOOT_REQUIRED" ]; then
      if printf 'standing %s line %s: /run/reboot-required is there after the bulk\n' "$LANE" "$ST_LINE" | root_write "$run/reboot-deferred"; then
        owed=1
      else
        NEXT+=("$run/reboot-deferred couldn't be written: the reboot this run owes is unrecorded, so take it in a plan or the owner's session now")
      fi
    fi
    if [ -n "$owed" ]; then
      NEXT+=("the reboot is owed under the standing line's defer-reboot (knob line $ST_LINE): take it in a plan or the owner's session, reboot-chain.sh without --standing. The cadence counts it from this run")
    fi
  fi
  # The probe again, into the run, for the record: never part of the verdict.
  out=$(bash "$_libdir/probe.sh" --config "$config" --host "$host" --today "$today" 2>"$P_TMP/reprobe.err") || rc=$?
  o=""
  jaddn o exit "$rc"
  if printf '%s\n' "$out" | root_write "$run/probe-after-$step.json"; then
    jadds o path "$run/probe-after-$step.json"
  else
    jadd o path null
  fi
  # Its diagnostics too, which the scratch directory would lose at exit, and
  # on a failure their last line, where the probe says why.
  if root_write "$run/probe-after-$step.err" <"$P_TMP/reprobe.err"; then
    jadds o stderr "$run/probe-after-$step.err"
  else
    jadd o stderr null
  fi
  if [ "$rc" -ne 0 ]; then err=$(tail -n 1 "$P_TMP/reprobe.err" 2>/dev/null) || err=""; fi
  jaddsn o error "$err"
  J_REPROBE="{$o}"
  emit
  if [ "$result" = ok ]; then exit 0; fi
  exit 1
}

STARTED=0

LANE_KEEP=""
do_bulk() {
  local out pend="" p i r s g o="" a="" names="" e kw rest pol="" polrc polerr onames oskip sim kept="" bv dv="" dseen=0 c d line vout="" va="" outside="" bver=""
  local deferred="" ph newly="" newly_got
  local btake hsteps="" cl
  local -a f=() w=() akeys=()
  if ! root_has "$run" && ! as_root mkdir -p -m 700 -- "$run"; then
    fail "$run couldn't be made"
    return 0
  fi
  if ! knob_keep "$config_given" "$config" "$run" 1; then
    fail "$KNOB_COPY_WHY: nothing was held or upgraded"
    return 0
  fi
  [ -z "$KNOB_COPY_NOTE" ] || NEXT+=("$KNOB_COPY_NOTE")
  # The host's own lists: the probe's dry run counted against a scratch copy,
  # and on a host whose timers are masked, these may be months old. Every
  # source must fetch: without --error-on=any, one that fails exits 0, and
  # the bulk upgrades against its old lists (#542).
  if ! root_logged "$run/apt-get-update.log" apt-get update --error-on=any; then
    fail "apt-get update failed: read $run/apt-get-update.log. Nothing was held or upgraded"
    return 0
  fi
  printf '%s\n' "$DRY_SUMMARY" | root_write "$run/dry-run" || { fail "$run/dry-run couldn't be written"; return 0; }
  # The lane's selection, which the bulk and each held step read.
  if [ "$LANE" = maintenance ] && ! printf '%s\n' "$LANE_CONF" | root_write "$run/lane.conf"; then
    fail "$run/lane.conf couldn't be written: nothing was held or upgraded"
    return 0
  fi
  capture out dpkg-query -W
  if [ "$CAP_RC" -ne 0 ] || ! printf '%s\n' "$out" | root_write "$run/before-versions"; then
    fail "the before-versions couldn't be recorded: nothing was held or upgraded"
    return 0
  fi
  bver=$out
  capture out apt-mark showauto
  if [ "$CAP_RC" -ne 0 ] || ! printf '%s\n' "$out" | root_write "$run/before-showauto"; then
    fail "apt-mark showauto couldn't be recorded: nothing was held or upgraded"
    return 0
  fi
  capture out apt-mark showhold
  if [ "$CAP_RC" -ne 0 ] || ! printf '%s\n' "$out" | root_write "$run/before-showhold"; then
    fail "the owner's holds couldn't be recorded: nothing was held or upgraded"
    return 0
  fi
  words_of BEFORE_HOLDS "$out"
  # What's pending now, against the refreshed lists: every upgrade, from any
  # origin, so a group is held whichever origin its update comes from, and
  # whatever its phase: unattended-upgrade ignores phasing (_probe-lib.sh).
  # It's what a lane can take: a held group's package that dist-upgrade would
  # remove, and that upgrades cleanly, would otherwise go in the bulk (#819).
  if ! sim_lane out "${APT_SIM_PHASED[@]}"; then
    fail "$SP_WHY: nothing was held or upgraded"
    return 0
  fi
  while read -r kw p rest; do
    case $kw:$rest in Inst:"["*) pend="$pend $p" ;; esac
  done <<<"$out"
  sim=$out kept=$SP_KEPT
  # The release lines that map each Inst line's Label to its repo's o=
  # (#695), from the same lists. Unread, a class keys on the Label, as
  # before; the one-origin lane can't tell its packages without them.
  capture pol apt-cache policy
  polrc=$CAP_RC polerr=$CAP_ERR
  [ "$polrc" -eq 0 ] || pol=""
  # The one-origin lane takes that origin's packages alone: every other
  # pending package goes in its file's Package-Blacklist, and only its own
  # are candidates for a hold group. The split reads the lists just
  # refreshed, so it's what unattended-upgrade sees.
  case $LANE in
    origin:*)
      if [ "$polrc" -ne 0 ]; then
        fail "apt-cache policy failed (${CAP_ERR:-exit $polrc}), so the ${LANE#origin:} origin's packages are unknown: nothing was held or upgraded"
        return 0
      fi
      origin_names onames "${LANE#origin:}" "$pol"
      origin_split LANE_KEEP oskip "$onames" "$out" "$pol"
      # A window with nothing from the origin in it fails here, before any
      # hold: unattended-upgrade would log "No packages found" and exit 0.
      if [ "$onames" = "|" ]; then
        fail "apt-cache policy lists no origin at ${LANE#origin:}, so nothing from it is pending: is its source configured? Nothing was held or upgraded"
        return 0
      elif [ -z "$LANE_KEEP" ] && [ -n "$OS_AMBIG" ]; then
        fail "nothing pending can be told to be from the ${LANE#origin:} origin: two repos print the same release text ($OS_AMBIG) in apt-get -s, so a package's class can't be keyed on its o= (#695). Nothing was held or upgraded"
        return 0
      elif [ -z "$LANE_KEEP" ]; then
        fail "nothing from the ${LANE#origin:} origin is pending against the refreshed lists: its packages are current, its source isn't configured, or the owner holds them (apt-mark showhold: ${BEFORE_HOLDS:-none}). Nothing was held or upgraded"
        return 0
      fi
      pend=""
      for p in $LANE_KEEP; do pend="$pend $p"; done
      # A word list, each a package name.
      # shellcheck disable=SC2086
      if ! { printf '%s\n' "$LANE_CONF"; lane_skip_conf $oskip; } | root_write "$run/lane.conf"; then
        fail "$run/lane.conf couldn't be written: nothing was held or upgraded"
        return 0
      fi ;;
  esac
  # Under phasing respect, a lane wider than security leaves the phased
  # updates apt would defer on this machine (#686, CR 2805), against the
  # lists just refreshed, and each its dry run left: blacklisted, so neither
  # the bulk nor a held step takes one, and no group holds one.
  if phasing_applies; then
    read -r -a w <<<"$pend" || true
    ph=" "
    if [ "${#w[@]}" -gt 0 ]; then
      capture out apt-cache policy "${w[@]}"
      if [ "$CAP_RC" -ne 0 ]; then
        fail "apt-cache policy over the pending set failed (${CAP_ERR:-exit $CAP_RC}), so which updates are phased is unknown, and the knob's phasing respect can't be kept: nothing was held or upgraded"
        return 0
      fi
      phased_of ph "$out" "$pend"
    fi
    if [ -n "${ph// /}" ]; then
      if ! sim_lane out; then
        fail "without Always-Include-Phased-Updates, $SP_WHY, so which phased updates apt would defer is unknown, and the knob's phasing respect can't be kept: nothing was held or upgraded"
        return 0
      fi
      phased_deferred deferred "$sim" "$out" "$ph"
    fi
    # In phase at the dry run, deferred now: it leaves what the owner
    # approved, and a held step of its may take nothing (CR 2808).
    for p in $deferred; do
      in_words "$p" "$DRY_DEFERRED" && continue
      newly="$newly $p"
      in_words "$p" "$DRY_SEL" || continue
      g=""
      for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
        IFS=$KNOB_US read -r -a f <<<"$r"
        if glob_match "$p" "${f[1]}"; then g=${f[0]} && break; fi
      done
      NEXT+=("$p was in phase when the dry run counted it, and apt defers it on this machine now, so the bulk leaves it (phasing respect, holds.newly_deferred)${g:+: its held step $g has nothing of it to take}. Tell the owner, whose approval counted it.")
    done
    for p in $DRY_DEFERRED; do in_words "$p" "$deferred" || deferred="$deferred $p"; done
    deferred=${deferred# }
    if [ -n "$deferred" ]; then
      # A word list, each a package name.
      # shellcheck disable=SC2086
      { printf '%s\n' "$LANE_CONF"; lane_skip_conf $deferred; } >"$P_TMP/phased.conf"
      # apt reads the blacklist, as gate_lane checks the lane's patterns
      # (CR 2806). unattended-upgrade re-reads apt.conf.d after it, so the
      # bulk checks what it took, too.
      capture out env APT_CONFIG="$P_TMP/phased.conf" apt-config dump
      ph="" newly_got="|"
      while IFS= read -r line; do
        case $line in
          "Unattended-Upgrade::Package-Blacklist:: "*)
            line=${line#*:: \"}
            line=${line%\";}
            newly_got="$newly_got${line//\\/}|" ;;
        esac
      done <<<"$out"
      for p in $deferred; do
        case $newly_got in *"|^$p\$|"*) ;; *) ph="$ph $p" ;; esac
      done
      if [ "$CAP_RC" -ne 0 ] || [ -n "$ph" ]; then
        fail "apt-config didn't read the phased updates' Package-Blacklist (${ph# }) from APT_CONFIG${CAP_ERR:+: $CAP_ERR}, so unattended-upgrade would take them, against the knob's phasing respect: a host apt.conf.d line may clear it. Nothing was held or upgraded"
        return 0
      fi
      if ! root_write "$run/lane.conf" <"$P_TMP/phased.conf"; then
        fail "$run/lane.conf couldn't be written: nothing was held or upgraded"
        return 0
      fi
      LANE_FILE=1
    fi
    json_words e "$deferred"
    jadd o phased_deferred "$e"
    json_words e "$newly"
    jadd o newly_deferred "$e"
  fi
  # Each held group's candidate now, and the version the dry run counted.
  hold_group_versions bv "$sim"
  while IFS= read -r line; do
    case $line in held_versions=*) dv=${line#held_versions=} dseen=1 ;; esac
  done <<<"$DRY_SUMMARY"
  # Each pending package matching a hold group's globs, in the knob's order,
  # unless the owner already holds it: the run never holds or releases those.
  # In the security and maintenance lanes, only one the lane takes (#488):
  # its dry run's selection, as the span gate counted it. One it passed
  # over, at the candidate it counted, is left alone: host 6's security
  # lane held a -updates containerd it could never take, and the held step
  # that released it upgraded nothing. One whose candidate moved since, or
  # that a dry run from before #383 never counted, is held as before: the
  # lane may take a release its dry run never saw, and unheld, the bulk
  # would.
  # One apt keeps back at its candidate, and the dry run selected, is taken
  # at an older version from the lane's own origins: a group's is held too, or
  # the bulk would take it under approval 2 (CR 5367).
  case $LANE in
    origin:*) ;;
    *) for p in $kept; do
      if in_words "$p" "$DRY_SEL" && ! in_words "$p" "$pend"; then pend="$pend $p"; fi
    done ;;
  esac
  read -r -a w <<<"$pend" || true
  for p in ${w[@]+"${w[@]}"}; do
    in_words "$p" "$BEFORE_HOLDS" && continue
    # Blacklisted, a hold group's is left unheld, and checked untaken.
    if in_words "$p" "$deferred"; then
      for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
        IFS=$KNOB_US read -r -a f <<<"$r"
        if glob_match "$p" "${f[1]}"; then outside="$outside $p" && break; fi
      done
      continue
    fi
    case $LANE in
      origin:*) ;;
      *)
        if [ "$dseen" -eq 1 ] && ! in_words "$p" "$DRY_SEL"; then
          version_in c "$bv" "$p"
          version_in d "$dv" "$p"
          if [ -n "$d" ] && [ "$c" = "$d" ]; then
            outside="$outside $p"
            continue
          fi
        fi ;;
    esac
    for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
      IFS=$KNOB_US read -r -a f <<<"$r"
      if glob_match "$p" "${f[1]}"; then
        RUN_HOLD_STEP+=("${f[0]}") RUN_HOLD_PKG+=("$p")
        break
      fi
    done
  done
  # Each held package's candidate now, from the lists just refreshed,
  # against the version the dry run counted (#383): a release published
  # between the two is what its held step would take, so the owner reads it
  # before approving 3(a). Never a refusal. Not in the security lane: there
  # the simulation's candidate can be a newer -updates version than the one
  # unattended-upgrade takes from -security (usa-wa), so a comparison would
  # name a version the step won't install (CR 238).
  for i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
    p=${RUN_HOLD_PKG[$i]}
    version_in c "$bv" "$p"
    version_in d "$dv" "$p"
    # Its class, from the lists just refreshed, or ? where they don't list
    # it (CR 2543, CR 2552): a held step under a standing line takes only its
    # lane's.
    sim_class cl "$p" "$sim" "$pol"
    vout="$vout$p $c ${cl:-?}"$'\n'
    e=""
    jadds e package "$p"
    jadds e step "${RUN_HOLD_STEP[$i]}"
    if [ "$dseen" -eq 1 ]; then jaddsn e dry_run "$d"; else jadd e dry_run null; fi
    jaddsn e candidate "$c"
    jpush va "{$e}"
    if [ "$LANE" != security ] && [ "$dseen" -eq 1 ] && [ -n "$c" ] && [ "$c" != "$d" ]; then
      VERSION_MOVED+=("$p (${RUN_HOLD_STEP[$i]}): the dry run counted ${d:-no version of it}, and the refreshed lists offer $c, which its held step would take")
    fi
  done
  jadd o versions "[$va]"
  if [ "$LANE" = security ]; then
    jadds o versions_not_compared "the security lane takes each package's -security version, which the simulation's candidate isn't where -updates has a newer one"
  fi
  # Unread, a class keys a third party on apt's Label (CR 2771).
  if [ "$polrc" -ne 0 ]; then
    jadds o classes_by_label "apt-cache policy failed (${polerr:-exit $polrc}), so each held package's class keys a third party on apt's Label, not its repo's o= (#695)"
  fi
  if ! printf '%s' "$vout" | root_write "$run/hold-versions"; then
    fail "$run/hold-versions couldn't be written: nothing was held or upgraded"
    return 0
  fi
  # Under a plan, what it will install is held to it again, against the
  # lists just refreshed: the dry run's are up to a day old (CR 2530).
  if [ -n "$planf" ]; then
    plan_recheck_bulk "$sim"
    if [ -n "$RECHECK_WHY" ]; then
      fail "outside the plan $PLAN_ID against the refreshed lists: ${RECHECK_WHY#; }. Nothing was held or upgraded"
      return 0
    fi
  fi
  # Under a standing line, each package the bulk holds is of a class its
  # lane takes, as the refreshed lists read it (CR 2552): one that isn't, or
  # can't be read, would leave its held step refused and the package held.
  if [ "$standing" -eq 1 ]; then
    PLAN_DIFFS="" PLAN_OUTSIDE=()
    while read -r p c cl; do
      [ -n "$p" ] || continue
      standing_scope "$p" "$c" "$cl" "$DRY_SECURITY_ONLY"
    done <<<"$vout"
    if [ "${#PLAN_OUTSIDE[@]}" -gt 0 ]; then
      r=""
      for i in "${PLAN_OUTSIDE[@]}"; do r="$r; $i"; done
      fail "outside the standing approval for the $LANE lane (knob line $ST_LINE) against the refreshed lists: ${r#; }. Nothing was held or upgraded"
      return 0
    fi
  fi
  # Under a standing line that refuses every held step, no-held or
  # no-datastore, the bulk holds nothing (CR 2546): a group it held could
  # never be released under the line, and its next step would be refused.
  if [ "$standing" -eq 1 ] && { [ "$ST_NO_HELD" = 1 ] || [ "$ST_NO_DS" = 1 ]; } &&
    [ "${#RUN_HOLD_PKG[@]}" -gt 0 ]; then
    r=""
    for i in "${!RUN_HOLD_PKG[@]}"; do r="$r, ${RUN_HOLD_PKG[$i]} for ${RUN_HOLD_STEP[$i]}"; done
    fail "the standing approval for the $LANE lane (knob line $ST_LINE) refuses every held step, and the refreshed lists would have the bulk hold ${r#, }: nothing was held or upgraded"
    return 0
  fi
  # Which approval the bulk ran under: its held steps and its reboot, under a
  # plan, must run under the same one.
  if [ -n "$planf" ]; then RUN_APPROVAL="plan $PLAN_SHA $PLAN_ID"; fi
  if ! printf '%s\n' "$RUN_APPROVAL" | root_write "$run/approval"; then
    fail "$run/approval couldn't be written: nothing was held or upgraded"
    return 0
  fi
  out=""
  for i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
    out="$out${RUN_HOLD_STEP[$i]} ${RUN_HOLD_PKG[$i]}"$'\n'
    names="$names ${RUN_HOLD_PKG[$i]}"
  done
  # The bulk takes the origin's packages no group holds; each held step, its
  # own (do_held).
  for p in $LANE_KEEP; do in_words "$p" "$names" || LANE_TAKE="$LANE_TAKE $p"; done
  # What it writes, against the lists just refreshed (#390): the dry run's
  # selection, or the one origin's packages, less what a hold takes, the
  # run's or the owner's. A shortfall stops it here, with nothing held.
  w=()
  case $LANE in
    origin:*) for p in $LANE_TAKE; do w+=("$p"); done ;;
    *)
      for p in $DRY_SEL; do
        in_words "$p" "$names" || in_words "$p" "$BEFORE_HOLDS" || in_words "$p" "$deferred" || w+=("$p")
      done ;;
  esac
  btake=${w[*]-}
  # The run's own archives, where the host's apt takes them (#818): emptied
  # first, so the gate sizes the whole download, the held steps' with it.
  if ! own_archives "$P_TMP/archives.conf"; then
    ARCH_WHY="$OA_WHY, so the bulk downloads there, as it installs"
  elif ! archives_make empty; then
    SS_ARCHIVES=$APT_ARCHIVES
    ARCH_WHY="$ARCHIVES couldn't be made, so the bulk downloads into apt's own cache, as it installs"
  else
    ARCH_OWN=1
    if step_space ${w[@]+"${w[@]}"} ${RUN_HOLD_PKG[@]+"${RUN_HOLD_PKG[@]}"}; then
      BULK_DOWNLOAD=$SS_DOWNLOAD
      akeys=(${SS_KEYS[@]+"${SS_KEYS[@]}"})
    fi
  fi
  if [ "$ARCH_OWN" -eq 0 ]; then
    e=""
    jadd e dir null
    jadds e why "$ARCH_WHY"
    J_ARCHIVES="{$e}"
  fi
  space_check "the bulk" ${w[@]+"${w[@]}"}
  if [ "${#SPACE_REASONS[@]}" -gt 0 ]; then
    for r in "${SPACE_REASONS[@]}"; do fail "$r"; done
    return 0
  fi
  if [ "$ARCH_OWN" -eq 1 ]; then
    archives_fill ${akeys[@]+"${akeys[@]}"}
    [ "${#FAILED[@]}" -eq 0 ] || return 0
  fi
  # Written before the hold, so a hold that half-works is still on record.
  if ! printf '%s' "$out" | root_write "$run/holds"; then
    fail "$run/holds couldn't be written: nothing was held or upgraded"
    return 0
  fi
  # #627: a reboot this bulk's standing line defers is owed, and the probe's
  # cadence counts it from this run until the host boots again. The last
  # write before the hold, so a bulk that fails before it changes anything
  # owes none (CR 5267).
  if [ "$standing" -eq 1 ] && [ "$ST_DEFER_REBOOT" = 1 ] && [ "$SPAN_RC" -ne 1 ]; then
    r=$REBOOT_WHY
    [ -n "$r" ] || r="whether it reboots can't be read"
    if ! printf 'standing %s line %s: %s\n' "$LANE" "$ST_LINE" "$r" | root_write "$run/reboot-deferred"; then
      fail "$run/reboot-deferred couldn't be written, so the reboot this run owes would go unrecorded: nothing was held or upgraded"
      return 0
    fi
  fi
  STARTED=1
  for s in $HOLD_STEPS; do
    g=""
    for i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
      [ "${RUN_HOLD_STEP[$i]}" != "$s" ] || g="$g ${RUN_HOLD_PKG[$i]}"
    done
    if [ -n "$g" ]; then
      json_words e "$g"
      jadd a "$s" "$e"
      hsteps="$hsteps $s"
    fi
  done
  jadd o placed "{$a}"
  # What the bulk takes itself, after the holds: nothing, where its held
  # steps take every package, and then it says so (#607).
  json_words e "$btake"
  jadd o bulk_takes "$e"
  takes_nothing_note e "$btake" "${hsteps# }"
  jaddsn o takes_nothing "$e"
  # A hold group's pending package the lane's selection doesn't take (#488).
  json_words e "$outside"
  jadd o not_in_lane "$e"
  json_words e "$BEFORE_HOLDS"
  jadd o owner "$e"
  J_HOLDS="{$o}"
  read -r -a w <<<"$names" || true
  if [ "${#w[@]}" -gt 0 ] && ! as_root apt-mark hold "${w[@]}" >/dev/null; then
    fail "apt-mark hold failed: the bulk didn't run"
    return 0
  fi
  check_holds
  [ "${#FAILED[@]}" -eq 0 ] || return 0
  run_uu
  # A deferred update it took: the blacklist didn't hold (CR 2806).
  for p in $UU_UPGRADED; do
    if in_words "$p" "$deferred"; then
      fail "unattended-upgrade took $p, a phased update apt defers on this machine, which the knob's phasing respect blacklisted: the blacklist didn't hold, so a host apt.conf.d line read after APT_CONFIG may clear it. Read $run/$step.log"
    fi
  done
  e=""
  for p in $outside; do in_words "$p" "$deferred" || e="$e $p"; done
  check_unheld "$e" "$bver"
  json_words e "$TAKEN_UNHELD"
  jadd o taken_unheld "$e"
  J_HOLDS="{$o}"
  check_holds
  archives_done
  poll_health
}

# The narrowing's limit, made loud (CR 894): a hold group's package left
# unheld, outside the dry run's selection at the candidate it counted, can
# still be taken, as a -security release behind an unchanged, newer
# -updates candidate is. Taken, it had none of its held step's protections:
# no restarter stopped, no checkpoint, no health poll of its own. That can't
# be undone here, so each one whose version moved fails the bulk, named, and
# the run takes the abort branch: no held step and no reboot chain until
# the owner decides. TAKEN_UNHELD := those packages.
TAKEN_UNHELD=""
check_unheld() {  # <packages left unheld> <the before-versions, dpkg-query -W's>
  local out p x y b v g r
  local -a ps=() f=()
  read -r -a ps <<<"$1" || true
  [ "${#ps[@]}" -gt 0 ] || return 0
  # Exit 1 means one isn't installed now: the others still print.
  capture out dpkg-query -W "${ps[@]}"
  if [ "$CAP_RC" -gt 1 ]; then
    fail "dpkg-query -W couldn't read$1 after the upgrade (${CAP_ERR:-exit $CAP_RC}), so whether the bulk took one the run left unheld is unknown: read $run/$step.log"
    return 0
  fi
  for p in "${ps[@]}"; do
    b="" v=""
    # A Multi-Arch package prints with its architecture (CR 237).
    while read -r x y; do
      if [ "${x%%:*}" = "$p" ]; then b=$y; fi
    done <<<"$2"
    while read -r x y; do
      if [ "${x%%:*}" = "$p" ]; then v=$y; fi
    done <<<"$out"
    [ "$v" != "$b" ] || continue
    g=""
    for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
      IFS=$KNOB_US read -r -a f <<<"$r"
      if glob_match "$p" "${f[1]}"; then g=${f[0]} && break; fi
    done
    TAKEN_UNHELD="$TAKEN_UNHELD $p"
    fail "unattended-upgrade took $p (${b:-not installed} to ${v:-not installed}), a $g package the run left unheld as outside its lane's selection: its held step's protections didn't apply (no restarter stopped, no checkpoint). Read $run/$step.log, and check what $g runs by hand"
  done
}

# Each Qdrant datastore's start, before a held step, so a restart the step
# caused (Docker's, through Requires=) is seen, and its counts are checked
# against the recovery point's after it (#367).
QD_UNITS=() QD_ENTER=() QD_LINE=()
qdrant_mark() {
  local r u t
  local -a f=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    [ "${f[0]}" = qdrant ] || continue
    unit_name u "${f[1]}"
    # "?" when it can't be read: two unread starts would compare equal
    # (CR 222).
    t="?"
    if unit_show "$u" ActiveEnterTimestamp; then t=$U_ActiveEnterTimestamp; fi
    QD_UNITS+=("$u") QD_ENTER+=("$t") QD_LINE+=("${f[2]}")
  done
}

qdrant_after() {
  local i u rec="" cpath before qurl qkey a="" e n t
  for i in ${QD_UNITS[@]+"${!QD_UNITS[@]}"}; do
    u=${QD_UNITS[$i]}
    e=""
    jadds e unit "$u"
    t="?"
    if unit_show "$u" ActiveEnterTimestamp; then t=$U_ActiveEnterTimestamp; fi
    if [ "$t" = "?" ] || [ "${QD_ENTER[$i]}" = "?" ]; then
      jadd e restarted null
      jpush a "{$e}"
      NEXT+=("whether $u restarted in this step couldn't be read (systemctl show): list its collections and their counts by hand.")
      continue
    fi
    if [ "$t" = "${QD_ENTER[$i]}" ]; then
      jaddb e restarted 0
      jpush a "{$e}"
      continue
    fi
    jaddb e restarted 1
    read -r _ qurl qkey <<<"${QD_LINE[$i]}"
    if [ -z "$rec" ] && ! root_read rec "$run/recovery-point"; then rec=""; fi
    cpath=""
    qdrant_counts_path cpath "$rec" "$u"
    if [ -z "$cpath" ] || ! root_read before "$cpath"; then
      jadd e ok null
      NEXT+=("$u restarted in this step, and the run's recovery point holds no counts of it to check against: list its collections and their counts by hand.")
    else
      # A restarted Qdrant loads its collections before it answers, so it's
      # asked once a second, as the health checks are (CR 218), for no
      # longer than --health-within seconds, the time the step's span gave
      # it: one slow attempt can take minutes (CR 226).
      n=0 t=$SECONDS
      while :; do
        n=$((n + 1))
        qdrant_loss "$qurl" "$qkey" "$before"
        if [ "$QL_OK" = 1 ] || [ "$n" -ge "$health_within" ] ||
          [ $((SECONDS - t)) -ge "$health_within" ]; then
          break
        fi
        sleep 1
      done
      jaddb e ok "$QL_OK"
      jaddn e attempts "$n"
      jadds e evidence "$QL_WHY"
      [ "$QL_OK" = 1 ] || fail "$u after the step, asked $n times in $((SECONDS - t)) s: $QL_WHY"
    fi
    jpush a "{$e}"
  done
  if [ "${#QD_UNITS[@]}" -gt 0 ]; then J_QDRANT="[$a]"; fi
}

# What a held step installed of its packages, against the version the dry
# run counted and the bulk's candidate after its refresh (#383).
held_installed() {  # <packages>...
  local p v x y d c out dv="" bv="" line a="" e
  [ "$#" -gt 0 ] || return 0
  if root_read out "$run/dry-run"; then
    while IFS= read -r line; do
      case $line in held_versions=*) dv=${line#held_versions=} ;; esac
    done <<<"$out"
  fi
  if root_read out "$run/hold-versions"; then
    while read -r x y _; do
      if [ -n "$x" ]; then bv="$bv $x=$y"; fi
    done <<<"$out"
  fi
  capture out dpkg-query -W "$@"
  for p in "$@"; do
    v=""
    # A Multi-Arch package prints with its architecture, libpq5:arm64
    # (measured on noble), and the hold names it without (CR 237).
    while read -r x y; do
      if [ "${x%%:*}" = "$p" ]; then v=$y; fi
    done <<<"$out"
    version_in d "$dv" "$p"
    version_in c "$bv" "$p"
    e=""
    jadds e package "$p"
    jaddsn e version "$v"
    jaddsn e dry_run "$d"
    jaddsn e candidate "$c"
    jpush a "{$e}"
    if [ "$LANE" != security ] && [ -n "$v" ] && [ -n "$d" ] && [ "$v" != "$d" ]; then
      VERSION_MOVED+=("$p ($step): the step installed $v, and the dry run counted $d")
    fi
  done
  J_INSTALLED="[$a]"
}

# Each Redis datastore's start, before a held step, so a restart the step
# caused (noble's redis-server postinst restarts it) is checked from its own
# log after it, as --post-boot checks one after a boot (#380). Under
# appendonly yes, its AOF manifest's base too, read here, just before the
# step, rather than from the recovery point's record: the step may run before
# or after the recovery point, and what the step moved is the change from
# this reading, not from one taken earlier (#733).
RD_UNITS=() RD_ENTER=() RD_AOF=()
redis_mark() {
  local r u t b p
  local -a f=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    [ "${f[0]}" = redis ] || continue
    unit_name u "${f[1]}"
    t="?"
    if unit_show "$u" ActiveEnterTimestamp; then t=$U_ActiveEnterTimestamp; fi
    redis_conf "$u"
    redis_persistence p
    b=""
    if [ "$p" = aof ]; then aof_base b; fi
    RD_UNITS+=("$u") RD_ENTER+=("$t") RD_AOF+=("$b")
  done
}

redis_after() {
  local i u a="" e n t b
  for i in ${RD_UNITS[@]+"${!RD_UNITS[@]}"}; do
    u=${RD_UNITS[$i]}
    e=""
    jadds e unit "$u"
    t="?"
    if unit_show "$u" ActiveEnterTimestamp; then t=$U_ActiveEnterTimestamp; fi
    if [ "$t" = "?" ] || [ "${RD_ENTER[$i]}" = "?" ]; then
      jadd e restarted null
      jpush a "{$e}"
      NEXT+=("whether $u restarted in this step couldn't be read (systemctl show): read its log by hand for a clean shutdown, then a load and a ready.")
      continue
    fi
    if [ "$t" = "${RD_ENTER[$i]}" ]; then
      jaddb e restarted 0
      jpush a "{$e}"
      continue
    fi
    jaddb e restarted 1
    # Ready a moment after the unit is active: asked once a second, as the
    # health checks are, for no longer than --health-within seconds.
    n=0 t=$SECONDS
    while :; do
      n=$((n + 1))
      redis_restart_check "$u"
      # Once it's ready, what its log says is final.
      if [ "$RL_READY" = 1 ] || [ "$n" -ge "$health_within" ] ||
        [ $((SECONDS - t)) -ge "$health_within" ]; then
        break
      fi
      sleep 1
    done
    jaddb e ok "$RL_OK"
    jaddn e attempts "$n"
    jadds e evidence "$RL_WHY"
    # redis_restart_check read its file again: a base read before the step
    # is read again now.
    if [ -n "${RD_AOF[$i]}" ]; then
      aof_base b
      jadds e aof_base_before "${RD_AOF[$i]}"
      jadds e aof_base_after "$b"
      aof_compare "${RD_AOF[$i]}" "$b" "before the step"
      if [ "$AC_MOVED" = 1 ]; then
        NEXT+=("$u restarted in this step, and $AC_WHY.")
      elif [ -z "$AC_OK" ]; then
        NEXT+=("$u restarted in this step, and $AC_WHY: read its AOF manifest's base line by hand (file <name> seq <n> type b) against the recovery point's aof-base line.")
      fi
    fi
    jpush a "{$e}"
    if [ "$RL_OK" = 0 ]; then
      fail "$u after the step: $RL_WHY"
    elif [ -z "$RL_OK" ]; then
      NEXT+=("$u restarted in this step, and its log couldn't say how ($RL_WHY): read it by hand for a clean shutdown, then a load and a ready.")
    fi
  done
  if [ "${#RD_UNITS[@]}" -gt 0 ]; then J_REDIS="[$a]"; fi
}

do_held() {
  local i out o="" a="" e names="" rel="" u st left x
  local -a w=()
  read_run_holds || true
  for i in ${RUN_HOLD_PKG[@]+"${!RUN_HOLD_PKG[@]}"}; do
    [ "${RUN_HOLD_STEP[$i]}" != "$step" ] || names="$names ${RUN_HOLD_PKG[$i]}"
  done
  read -r -a w <<<"$names" || true
  # Without partial/, every download fails (noble, 2026-10-01).
  if [ "$ARCH_OWN" -eq 1 ] && ! archives_make keep; then
    fail "$ARCHIVES couldn't be made: nothing was released or upgraded"
  fi
  # Stopped around the restart, so a health timer doesn't restart the app
  # into a database that's down. Stopped before the release, too: a stop
  # that fails then leaves the group held, rather than open to the next
  # automatic upgrade with the step unable to run again.
  for i in ${R_UNIT[@]+"${!R_UNIT[@]}"}; do
    [ "${R_BEFORE[$i]}" = active ] && [ "${#FAILED[@]}" -eq 0 ] || continue
    if ! as_root systemctl stop -- "${R_UNIT[$i]}"; then
      fail "systemctl stop ${R_UNIT[$i]} failed: nothing was released or upgraded"
      break
    fi
    STOPPED="$STOPPED ${R_UNIT[$i]}"
  done
  if [ "${#FAILED[@]}" -eq 0 ] && [ "${#w[@]}" -gt 0 ] &&
    ! as_root apt-mark unhold "${w[@]}" >/dev/null; then
    fail "apt-mark unhold failed: nothing was upgraded"
  fi
  # Released once the unhold ran and exited 0. Whether showhold agrees is
  # read after the upgrade.
  if [ "${#FAILED[@]}" -eq 0 ]; then rel=$names; fi
  json_words e "$rel"
  jadd o released "$e"
  json_words e "$BEFORE_HOLDS"
  jadd o owner "$e"
  J_HOLDS="{$o}"
  # The step starts with the upgrade: until then nothing it changed needs
  # the owner, and it isn't recorded, so it can run again.
  if [ "${#FAILED[@]}" -eq 0 ]; then
    STARTED=1
    RELEASED="$RELEASED $step"
    # In the one-origin lane, a group holds only the origin's packages.
    case $LANE in origin:*) LANE_TAKE=$rel ;; esac
    qdrant_mark
    redis_mark
    ds_mark
    run_uu
    check_holds
    held_installed ${w[@]+"${w[@]}"}
    archives_done
    poll_health
    qdrant_after
    redis_after
    run_recovery
  fi
  # Started again on a green step, and on one that failed before the
  # upgrade, which restarted nothing. After a failed upgrade, the owner
  # decides.
  if [ "${#FAILED[@]}" -eq 0 ] || [ "$STARTED" -eq 0 ]; then
    for i in ${R_UNIT[@]+"${!R_UNIT[@]}"}; do
      u=${R_UNIT[$i]}
      in_words "$u" "$STOPPED" || continue
      if ! as_root systemctl start -- "$u"; then
        fail "systemctl start $u failed"
        continue
      fi
      st=$(systemctl is-active -- "$u" 2>/dev/null) || true
      if [ "$st" = active ]; then
        left=""
        for x in $STOPPED; do [ "$x" = "$u" ] || left="$left $x"; done
        STOPPED=$left
      else
        fail "restarter $u is ${st:-unknown} after its start, not active"
      fi
    done
  fi
  for i in ${R_UNIT[@]+"${!R_UNIT[@]}"}; do
    e=""
    jadds e unit "${R_UNIT[$i]}"
    jadds e before "${R_BEFORE[$i]}"
    x=0
    if in_words "${R_UNIT[$i]}" "$STOPPED"; then x=1; fi
    jaddb e left_stopped "$x"
    jpush a "{$e}"
  done
  J_RESTARTERS="[$a]"
}

if [ "$step" = bulk ]; then
  do_bulk
elif ! knob_keep "$config_given" "$config" "$run" 1; then
  fail "$KNOB_COPY_WHY: nothing was released or upgraded"
else
  [ -z "$KNOB_COPY_NOTE" ] || NEXT+=("$KNOB_COPY_NOTE")
  do_held
fi
finish
