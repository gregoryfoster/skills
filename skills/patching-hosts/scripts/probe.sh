#!/usr/bin/env bash
# probe.sh — read a host's update state, read-only, and print it as JSON.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: bash probe.sh [--config FILE] [--host NAME] [--root DIR] [--repo DIR]
                     [--refresh-into DIR] [--no-language] [--dry-run-into DIR]
                     [--lane security|maintenance|origin:<origin>]
                     [--post-boot [--health-within SECONDS]] [--run DIR]
                     [--session-pid PID]
                     [--no-sudo] [--today YYYY-MM-DD] [--report-facts FILE]
       bash probe.sh --cadence-only [--cadence-facts FILE] [--config FILE]
                     [--host NAME] [--root DIR] [--today YYYY-MM-DD]

Reads the host and prints one JSON object on stdout: its environment, what
updates it, the pending set by class, what an apply would touch, dormant
components, and every finding against the posture its knob declares. It
installs, removes, holds, restarts and configures nothing. Run as root, the
Ubuntu Pro read writes pro's own /var/log/ubuntu-advantage.log,
/var/lib/ubuntu-advantage/lock and apt caches, and --dry-run-into writes
unattended-upgrade's stamp and runs the host's DPkg hooks: the host state it
changes (references/readings.md). It runs the
knob's health lines, which must be safe at any time, and its recovery lines
only under --post-boot. The readings, and the mistake each one prevents:
references/readings.md, references/pending-set.md and references/impact.md.

Options:
  --config FILE       the knob (default: .skills/patching-hosts at the root of
                      the repo around the current directory, or in the
                      current directory outside a repo; never --repo's)
  --host NAME         whose knob sections apply (default: `hostname`; under
                      --root, DIR/etc/hostname's first word, and without one,
                      pass --host)
  --root DIR          read DIR's files instead of /'s: an image tree, or a
                      fixture. What only a running system can answer
                      (systemctl, journalctl, docker, psql, needrestart, ss,
                      redis-cli, tailscale, /proc, knob commands, among
                      others) is read only when DIR/run/systemd/system
                      exists, and then from the machine the probe runs on
  --repo DIR          the repo whose deploy/ units and docs may name an engine
                      (default: the repo around the current directory)
  --refresh-into DIR  refresh apt's lists into DIR/lists first, never into
                      /var/lib/apt/lists, and count against them (the ESM
                      count, from pro, still reads the host's own lists).
                      The host's APT::Update hooks don't run: as root, they
                      start services and move update-success-stamp (#696).
                      DIR may not start with -. Unless --no-language,
                      it also audits each service's uv.lock against OSV
                      (pending.language), which nothing else asks for: per
                      package, its advisories' ids, and in the same order
                      the versions that fix each ([] none, null unread)
  --no-language       take --refresh-into's lists without the uv.lock audit,
                      as a scheduled report does (#702): pending.language is
                      null and not_read says it wasn't asked. Without
                      --refresh-into there's no audit to drop, and only
                      not_read's reason changes; under --post-boot, which
                      reads no pending set, nothing does
  --dry-run-into DIR  count the selection with unattended-upgrade --dry-run,
                      as root, with apt's cache in DIR/archives. It downloads
                      the whole set (290 MB and 9 minutes on one host) and
                      leaves it there for you to remove. It doesn't start
                      when that wouldn't fit: first, apt-get --print-uris
                      sizes the whole pending set (in the one-origin lane,
                      that origin's packages) as an upper bound,
                      pending.dry_run.download_bound_kib, and it must fit on
                      DIR's filesystem with 131072 KiB left. The count is the
                      security set exactly only while pending.dry_run's
                      security_only is true; wider origins, or another lane,
                      put other packages on the same line. It counts only
                      against lists fetched within 24 hours: pass
                      --refresh-into DIR with it (#629). DIR/summary holds
                      when it began, its exit, count, wall time, lane and
                      security_only, in the one-origin lane what it would
                      leave, the version it counted of each package a
                      hold group takes, what the bulk would take and the
                      held steps that take the rest (pending.dry_run's
                      takes_nothing says when that's nothing; #607), and
                      whether its lists were refreshed and their age, which
                      apply.sh --dry-run reads. DIR/findings holds this
                      reading's findings, which the bulk keeps for the
                      after reading (#906). pending.dry_run.starts
                      gives the latest start of the bulk, each held
                      step and the reboot, by apply.sh's own gate with
                      its default --health-within (#856). Its
                      download size, memory and free disk are in the JSON. An earlier
                      summary is removed first. What the run would write is
                      sized from apt's metadata, as apply.sh gates each step
                      (#390), under pending.dry_run.space, with the free
                      space on / and on /var/backups beside it: a finding
                      when it wouldn't fit with 131072 KiB left on each
                      filesystem, when it would take the disk GC's [sensor]
                      mount to its alert_at_percent, or when the GC's
                      config can't be read or parsed. A dry run that doesn't run
                      (no root, without --refresh-into the host's lists
                      older than 24 hours or of unknown age, a lane the
                      knob doesn't resolve, an
                      unsimulated set, an origin's site unread, a download
                      that wouldn't fit or can't be sized) still exits
                      0: it's a finding with id dry-run, and leaves no
                      summary
  --lane LANE         the dry run's selection, as apply.sh --lane takes it:
                      security (the default), what the host's
                      unattended-upgrades origins take; maintenance, which
                      adds Ubuntu's -updates and each origin the knob
                      follows; or origin:<origin>, one followed origin and
                      nothing else, which counts only against lists this
                      run fetched, so it takes --refresh-into too. With
                      --dry-run-into only: without it, a lane is ignored
                      with a warning, so the after reading takes none
  --post-boot         the checks after a reboot (reboot-and-record.md
                      section 6), not the readings before a run. Takes
                      neither --refresh-into nor --dry-run-into. It waits
                      for the host to finish starting first (#932), and
                      only then takes the checks: post_boot_wait says how
                      long that took
  --health-within SECONDS  with --post-boot only: how long the knob's health
                      lines may take to pass twice in a row, asked once a
                      second (default 300). Each Qdrant and Redis datastore
                      then has what's left of it to load, and is read at
                      least once. The recovery lines run after that, once
                      each, and only where the health lines passed. The
                      limit is read between rounds, and one health line can
                      take 60 s, so the wait can pass it. No wait where no
                      health line can run: a knob with none, --root, or
                      root with no SUDO_USER
  --run DIR           the run this reading belongs to, with --post-boot or
                      --refresh-into, and named as probe.run. With
                      --post-boot: the run whose reboot chain copied a
                      volatile journal into DIR/journal (default: the newest
                      /var/backups/patching-hosts-<UTC>). A persistent
                      journal isn't copied: the previous boot's own last
                      lines are read instead. With --refresh-into, the after
                      reading: there's no default, since the newest run may
                      be weeks old, and a directory with no bulk line in its
                      steps reads as no run, as does one whose steps can't
                      be read, which not_read names. Against one with a bulk line,
                      each class's pending count is split beside it:
                      by_class.left_by_run and published_since, and
                      pending.since_run says when the bulk began, why it
                      wasn't split, and a notice for what came since (#721).
                      unjudged then lists each finding of the reading before
                      the run that's gone only because this one couldn't
                      judge it, with why: it isn't resolved (#906). Null
                      where the run kept no before-findings
  --session-pid PID   where the session's chain to PID 1 starts (default: the
                      probe itself)
  --no-sudo           never escalate. Without it, a non-root probe reads the
                      root-only readings through sudo -n wherever that asks
                      no password, and probe.privilege says sudo; with it,
                      those readings are in not_read
  --today YYYY-MM-DD  the date exceptions expire against (default: today, UTC)
  --report-facts FILE also write, once the reading is done, the facts the
                      daily report reads (#486), one per line, as
                      KEY=VALUE: report.sh reads them, and never this
                      JSON. Its last line is end=1, so a file without it
                      is a reading that didn't finish. Not with --post-boot
  --cadence-only      read the cadence alone (#625): the knob, the run
                      directories and the two markers, dpkg.log where the
                      cadence is overdue, and nothing else of apt, dpkg,
                      needrestart, systemd or the environment. Prints
                      probe, knob, cadence (the full reading's
                      updates.cadence), the cadence:* findings and
                      exceptions, and not_read. Takes none of
                      --refresh-into, --dry-run-into, --post-boot,
                      --report-facts or --run
  --cadence-facts FILE  also write the cadence reading as KEY=VALUE lines,
                      for the patch-due check (references/due.md), which
                      reads no JSON: the same from --cadence-only as from a
                      full reading. Its last line is end=1. Not with
                      --post-boot
  -h, --help          show this help

--refresh-into and --dry-run-into need a running system: without
DIR/run/systemd/system, the probe exits 2 and reads nothing.

Top-level keys: probe, knob, environment, then updates, pending, impact and
dormant (or post_boot and post_boot_wait), then findings, excepted and
not_read. post_boot_wait gives the health lines declared, whether they
passed (null when none ran, and why says so), its polls and seconds, and
within_seconds, the limit. A finding's
kind is one of: deviation, from the posture; leftover, from provisioning;
risk, which a run must plan around; unknown, a reading the posture depends
on that couldn't be taken or isn't set anywhere; dormant, a component
nothing uses; post-boot, a failed check after a reboot; knob, a problem with
the knob. unjudged comes before not_read, only with --run on a run with a
bulk line. A finding that names an exception_what, and that an unexpired
exception covers, is listed under excepted instead; one with none takes no
exception. A dormant component the owner keeps (keep:, or a prune stage) is
no finding at all: its dormant entry's verdict is kept. A reading the probe
couldn't take is null, never its default, and not_read says why.

pending is what a lane could take (#819): pending.packages by class, and
apart from it pending.blocked, each package with a newer version apt can't
install as things stand, with its candidate, class and apt's reason why.
Its older_release is one below the candidate that a lane without the
candidate's origin still takes, or null.
pending.removals are those apt-get -s dist-upgrade would remove instead.

environment.profile names the environment profile the host matches
(references/environments/) and its image generation, read from the
profile's markers. Its name is null when none matches: read SKILL.md's
"Hosts no profile matches".

probe.skill is the skill's own commit, which a host's bump moves between
runs or inside one (#720): commit, read from SKILL_COMMIT beside this script
where git archive <commit> wrote it (#821), else from git's files above it,
null with neither; source, archive or git; dirty, whether a tracked file
under the skill's directory differs from it, null unread or from an
archive; and with a run (probe.run),
bulk_commit, the last bulk line of its skill-commits, and notice, set where
the two differ, with the git -C <the skill's checkout> log range between
them, which reads from any directory: a finding new since may be the
skill's, not the host's. A notice is never a finding.

Exit codes:
  0  read; act on findings. A dry run asked for may not have run: look for
     a finding with id dry-run
  2  usage error (a host name that isn't one included), an unreadable knob,
     or a library missing: nothing on stdout
  *  any other code: the probe failed; don't trust stdout
USAGE
}

config="" host="" root=/ repo="" refresh="" dryrun="" postboot=0 session_pid="" today="" lane="" run="" facts=""
cadence_only=0 cfacts="" health_within=300 hw_given=0
P_NO_SUDO=0 no_language=0
repo_set=0
while [ "$#" -gt 0 ]; do
  case $1 in
    --config | --host | --root | --repo | --refresh-into | --dry-run-into | --lane | --session-pid | --today | --run | --report-facts | --cadence-facts | --health-within)
      [ "$#" -ge 2 ] || { echo "ERROR $1 needs a value" >&2; exit 2; }
      # A forgotten DIR would take the next option as a directory. Before,
      # mkdir -p failed on it with a usage error; now the refusal names the
      # option (CR 2847, 2854).
      case $1:$2 in
        --refresh-into:-* | --dry-run-into:-*)
          echo "ERROR $1 takes a directory, and $2 reads as an option: name the directory (./$2 for one so named)" >&2
          exit 2 ;;
        --report-facts:-* | --cadence-facts:-*)
          echo "ERROR $1 takes a file, and $2 reads as an option: name the file (./$2 for one so named)" >&2
          exit 2 ;;
      esac
      case $1 in
        --config) config=$2 ;;
        --host) host=$2 ;;
        --root) root=$2 ;;
        --repo) repo=$2 repo_set=1 ;;
        --refresh-into) refresh=$2 ;;
        --dry-run-into) dryrun=$2 ;;
        --lane) lane=$2 ;;
        --session-pid) session_pid=$2 ;;
        --today) today=$2 ;;
        --run) run=$2 ;;
        --report-facts) facts=$2 ;;
        --cadence-facts) cfacts=$2 ;;
        --health-within) health_within=$2 hw_given=1 ;;
      esac
      shift 2 ;;
    --post-boot) postboot=1; shift ;;
    --cadence-only) cadence_only=1; shift ;;
    --no-sudo) P_NO_SUDO=1; shift ;;
    --no-language) no_language=1; shift ;;
    -h | --help) usage; exit 0 ;;
    *) echo "ERROR unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done

# --- shared libraries ---------------------------------------------------------
# Resolved through a symlink chain first, as read-knob.sh does: the skill is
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
for _lib in _knob-lib.sh _probe-lib.sh _span-lib.sh read-knob.sh; do
  if [ -z "$_libdir" ] || [ ! -f "$_libdir/$_lib" ]; then
    echo "ERROR $_lib not found next to $_self" >&2
    exit 2
  fi
done
# shellcheck source=_knob-lib.sh
. "$_libdir/_knob-lib.sh"
# shellcheck source=_probe-lib.sh
. "$_libdir/_probe-lib.sh"
# shellcheck source=_span-lib.sh
. "$_libdir/_span-lib.sh"

# Every parse below reads C-locale output, and the JSON builder's '?' for a
# byte that isn't printable ASCII depends on it too.
export LC_ALL=C
# The apt timers run with no APT_CONFIG, so the probe reads what they read.
unset APT_CONFIG

for _v in "$config" "$root" "$repo" "$refresh" "$dryrun"; do
  case $_v in *[[:cntrl:]]*)
    echo "ERROR a path holds a control character" >&2
    exit 2 ;;
  esac
done
if [ ! -d "$root" ]; then
  echo "ERROR --root $root is not a directory" >&2
  exit 2
fi
root=$(cd "$root" && pwd -P)
if [ -n "$session_pid" ] && ! is_int "$session_pid"; then
  echo "ERROR --session-pid takes a process id" >&2
  exit 2
fi
if [ "$hw_given" -eq 1 ] && [ "$postboot" -ne 1 ]; then
  echo "ERROR --health-within is --post-boot's: a reading before a run takes each health line once" >&2
  exit 2
fi
# Base 10, so 08 is 8, in the arithmetic and in the JSON.
case $health_within in
  '' | *[!0-9]*) health_within=0 ;;
  *) health_within=$((10#$health_within)) ;;
esac
if [ "$health_within" -lt 1 ]; then
  echo "ERROR --health-within takes a number of seconds, 1 or more" >&2
  exit 2
fi
# The cadence alone (#625): an option that reads more is refused, never
# ignored, so a caller that asked for both learns it got one. One that only
# scopes a reading the cadence doesn't take (--lane, --repo, --session-pid,
# --no-sudo) reads nothing more, and is accepted and does nothing (CR 4221).
if [ "$cadence_only" -eq 1 ]; then
  for _o in "--refresh-into:$refresh" "--dry-run-into:$dryrun" "--report-facts:$facts" "--run:$run"; do
    if [ -n "${_o#*:}" ]; then
      echo "ERROR --cadence-only reads the cadence alone: it takes no ${_o%%:*}" >&2
      exit 2
    fi
  done
  if [ "$postboot" -eq 1 ]; then
    echo "ERROR --cadence-only reads the cadence alone: it takes no --post-boot" >&2
    exit 2
  fi
fi
if [ -n "$cfacts" ] && [ "$postboot" -eq 1 ]; then
  echo "ERROR --cadence-facts is a pre-run reading's: --post-boot reads no cadence" >&2
  exit 2
fi
case $lane in
  "" | security | maintenance | origin:?*) ;;
  *) echo "ERROR --lane takes security, maintenance or origin:<an origin the knob follows>" >&2; exit 2 ;;
esac
# Only read_dry_run reads the lane, so without a dry run it scopes nothing:
# the after reading, a refresh, is often passed the run's lane (#593).
if [ -n "$lane" ] && [ -z "$dryrun" ]; then
  echo "WARNING --lane scopes only the dry run, and without --dry-run-into it's ignored: a refresh reads every class anyway" >&2
  lane=""
fi
lane=${lane:-security}
if [ -n "$refresh$dryrun" ] && [ "$postboot" -eq 1 ]; then
  echo "ERROR --post-boot takes neither --refresh-into nor --dry-run-into" >&2
  exit 2
fi
if [ -n "$facts" ] && [ "$postboot" -eq 1 ]; then
  echo "ERROR --report-facts is a pre-run reading's: --post-boot reads no pending set" >&2
  exit 2
fi
if [ -n "$run" ] && [ "$postboot" -ne 1 ] && [ -z "$refresh" ]; then
  echo "ERROR --run names the run a reading belongs to: it goes with --post-boot, or with --refresh-into for the after reading" >&2
  exit 2
fi
case $run in "" | /*) ;; *) echo "ERROR --run takes an absolute path" >&2; exit 2 ;; esac
# Under --root, the tree's own name: never the probing machine's, whose
# knob sections aren't the tree's. A CR or blank a file ends with isn't part
# of the name.
if [ -z "$host" ]; then
  if [ "$root" = / ]; then
    host=$(hostname)
  else
    if [ -r "$root/etc/hostname" ]; then IFS= read -r host <"$root/etc/hostname" || true; fi
    host=${host#"${host%%[![:space:]]*}"}
    host=${host%%[[:space:]]*}
    if [ -z "$host" ]; then
      echo "ERROR --root $root has no readable etc/hostname naming the host: pass --host" >&2
      exit 2
    fi
  fi
fi
if [ -z "$config" ]; then
  config="$(git rev-parse --show-toplevel 2>/dev/null || pwd)/.skills/patching-hosts"
fi
if [ "$repo_set" -eq 0 ]; then
  repo=$(git rev-parse --show-toplevel 2>/dev/null) || repo=""
fi
[ -n "$today" ] || today=$(date -u +%Y-%m-%d)

# Called plainly, never in a condition: bash turns errexit off for everything
# a condition runs (read-knob.sh's note). A return of 2 exits 2 here.
knob_load "$config" "$host" "$today"
knob_json=$(bash "$_libdir/read-knob.sh" --config "$config" --host "$host" --today "$today")

probe_init "$root"
trap 'rm -rf "$P_TMP"' EXIT
SESSION_PID=${session_pid:-$$}
if [ -n "$refresh$dryrun" ] && [ "$P_LIVE" -ne 1 ]; then
  echo "ERROR --refresh-into and --dry-run-into need a running system, and ${P_ROOT:-}/run/systemd/system is absent" >&2
  exit 2
fi
# Made only now, so a refused run leaves nothing behind.
if [ -n "$refresh" ]; then
  mkdir -p "$refresh"
  refresh=$(cd "$refresh" && pwd -P)
fi
if [ -n "$dryrun" ]; then
  mkdir -p "$dryrun"
  dryrun=$(cd "$dryrun" && pwd -P)
fi

# --- helpers ------------------------------------------------------------------
# No function here ends on a bare `[ … ] && …`: a function that returns
# non-zero stops the script under errexit, wherever it is called plainly.

# dpkg-query's format fields, not shell expansions.
# shellcheck disable=SC2016
DPKG_STATUS='${db:Status-Abbrev}' DPKG_VERSION='${Version}' DPKG_PKG_STATUS='${Package} ${db:Status-Abbrev}\n' DPKG_CONFFILES='${Conffiles}\n'
# unit_show sets these by name.
U_LoadState="" U_ConditionResult="" U_Result="" U_ActiveState="" U_MainPID="" U_After=""
U_RequiredBy="" U_BoundBy="" U_NRestarts="" U_ExecMainExitTimestamp="" U_InactiveEnterTimestamp=""
U_NextElapseUSecRealtime="" U_NextElapseUSecMonotonic="" U_ActiveEnterTimestamp="" U_InactiveExitTimestamp="" U_ActiveEnterTimestampMonotonic=""

capture2() {  # <var> <cmd>...: as capture, with stderr in VAR too
  local _cv=$1 _co
  shift
  CAP_RC=0 CAP_ERR=""
  _co=$("$@" 2>&1) || CAP_RC=$?
  printf -v "$_cv" '%s' "$_co"
}

nlines() {  # <var> <text>: its count of non-empty lines
  local _nl_n=0 _nl_l
  while IFS= read -r _nl_l; do
    if [ -n "$_nl_l" ]; then _nl_n=$((_nl_n + 1)); fi
  done <<<"$2"
  printf -v "$1" '%s' "$_nl_n"
}

json_list() {  # <var> <space-separated words>: VAR := a JSON array of them
  local _jl_a="" _jl
  local -a _jl_w=()
  read -r -a _jl_w <<<"$2" || true
  for _jl in ${_jl_w[@]+"${_jl_w[@]}"}; do jpushs _jl_a "$_jl"; done
  printf -v "$1" '[%s]' "$_jl_a"
}

# One line of --report-facts (#486): KEY=VALUE, appended to VAR. A control
# character in the value is '?', as the JSON builder writes it, so one fact
# is one line, and the report's patterns refuse what it turns into.
fact_line() {  # <var> <key> <value>
  local _fl_v=${3//[[:cntrl:]]/?}
  if [ -n "${!1}" ]; then
    printf -v "$1" '%s\n%s=%s' "${!1}" "$2" "$_fl_v"
  else
    printf -v "$1" '%s=%s' "$2" "$_fl_v"
  fi
}

apt_env() {  # an apt command, reading ROOT's configuration and state
  if [ -n "$P_ROOT" ]; then APT_CONFIG=$P_TMP/apt-root.conf "$@"; else "$@"; fi
}

dpkgq() {
  if [ -n "$P_ROOT" ]; then dpkg-query --admindir="$P_ROOT/var/lib/dpkg" "$@"; else dpkg-query "$@"; fi
}

installed() {  # <package>: dpkg calls it installed
  local s
  have dpkg-query || return 1
  s=$(dpkgq -W -f "$DPKG_STATUS" "$1" 2>/dev/null) || return 1
  case $s in ii*) return 0 ;; esac
  return 1
}

jctl() {  # journalctl, as root when it can: a user reads only their own journal
  if [ "$P_PRIV" != none ]; then as_root journalctl "$@"; else journalctl "$@"; fi
}

# Whether Docker can be asked without changing the host: docker.socket starts
# dockerd on its first client, so a docker call to an idle Docker starts it,
# and restarts the idle clock a dormant verdict reads. exeuntu ships
# docker.service disabled and docker.socket enabled (read in the image,
# 2026-10-01).
docker_running() {
  live_cmd docker || return 1
  unit_show docker.service ActiveState || return 1
  [ "$U_ActiveState" = active ]
}

docker_socket_listens() {  # whether docker.socket would start dockerd on a docker call
  unit_show docker.socket ActiveState || return 1
  [ "$U_ActiveState" = active ]
}

# What Docker holds, read from its data root as root, with no daemon to ask:
# each container's restart policy from hostconfig.json, whether it was
# stopped by hand, and each named volume. The data root is daemon.json's, or
# /var/lib/docker.
DISK_CONTAINERS="" DISK_RESTARTING="" DISK_VOLUMES=""
docker_on_disk() {
  local root=/var/lib/docker r out kind pol manual
  DISK_CONTAINERS="" DISK_RESTARTING="" DISK_VOLUMES=""
  if [ -r "$P_ROOT/etc/docker/daemon.json" ]; then
    r=$(grep -o '"data-root": *"[^"]*"' "$P_ROOT/etc/docker/daemon.json" 2>/dev/null | head -n 1) || r=""
    r=${r%\"}
    r=${r##*\"}
    if [ -n "$r" ]; then root=$r; fi
  fi
  [ "$P_PRIV" != none ] || return 0
  # The script runs as root, in sh: its expansions are its own.
  # shellcheck disable=SC2016
  capture out as_root sh -c '
    cd "$1" 2>/dev/null || exit 3
    for d in containers/*/; do
      [ -f "${d}hostconfig.json" ] || continue
      p=$(grep -o "\"RestartPolicy\": *{ *\"Name\": *\"[a-z-]*\"" "${d}hostconfig.json" | head -n 1)
      p=${p%\"}
      p=${p##*\"}
      m=no
      if grep -q "\"HasBeenManuallyStopped\":true" "${d}config.v2.json" 2>/dev/null; then m=yes; fi
      echo "container ${p:-no} $m"
    done
    for v in volumes/*/; do
      if [ -d "$v" ]; then echo volume; fi
    done' sh "$P_ROOT$root"
  case $CAP_RC in
    0) ;;
    3) DISK_CONTAINERS=0 DISK_RESTARTING=0 DISK_VOLUMES=0; return 0 ;;
    *) return 0 ;;
  esac
  DISK_CONTAINERS=0 DISK_RESTARTING=0 DISK_VOLUMES=0
  while read -r kind pol manual; do
    case $kind in
      container)
        DISK_CONTAINERS=$((DISK_CONTAINERS + 1))
        # What dockerd starts again when it comes up: always, and
        # unless-stopped unless it was stopped by hand.
        case $pol/$manual in
          always/* | unless-stopped/no) DISK_RESTARTING=$((DISK_RESTARTING + 1)) ;;
        esac ;;
      volume) DISK_VOLUMES=$((DISK_VOLUMES + 1)) ;;
    esac
  done <<<"$out"
}

docker_cmd() {  # docker, then docker as root when the user isn't in its group
  if docker "$@" 2>/dev/null; then return 0; fi
  if [ "$P_PRIV" = none ]; then return 1; fi
  as_root docker "$@"
}

live_cmd() {  # <cmd>: whether a reading from the running system can be taken with it
  [ "$P_LIVE" -eq 1 ] && have "$1"
}

F_KIND=() F_ID=() F_WHAT=() F_MSG=()
finding() {  # <kind> <id> <what an exception names, or empty> <message>
  F_KIND+=("$1")
  F_ID+=("$2")
  F_WHAT+=("$3")
  F_MSG+=("$4")
}

NOT_READ="" NOT_READ_N=0
not_read() {
  jpushs NOT_READ "$1"
  NOT_READ_N=$((NOT_READ_N + 1))
}

# Which findings a reading that wasn't taken leaves unjudged (#906): one
# id, or every id with a prefix. read_unjudged asks them of the findings of
# the reading before the run, so one that's gone unread isn't read as fixed.
# A finding raised anyway, or raised by another reading, is never listed.
UJ_ID=() UJ_ALL=() UJ_WHY=()
unjudged() {  # <finding id> <why it couldn't be judged>
  UJ_ID+=("$1") UJ_ALL+=(0) UJ_WHY+=("$2")
}
unjudged_all() {  # <prefix of finding ids> <why>
  UJ_ID+=("$1") UJ_ALL+=(1) UJ_WHY+=("$2")
}

# A database:<what> may be a glob, * and ? as [host <glob>] takes them, so a
# test suite's per-worker databases need one line (#455), and so may a
# not-restarter:<what>, so a repo's family of timer services does (#656).
# An exact <what> wins over any glob, and of two globs the more specific, by
# its count of characters that aren't * or ?, as [host]'s precedence reads
# it; the first in the knob on a tie. An expired glob is passed over, so it
# can't shadow a live broader one (CR 2519); an expired exact line still
# answers, expired. A not-restarter: glob covers only what the scan
# couldn't read: a caller passes exact for a script line it matched, which
# a glob would silence unread (CR 2514). The finding a glob covers still names
# its own <what>, so excepted lists each service it matched. No other kind
# takes one: a held:<package> or a keep:<component> names one thing, and a
# glob there would over-cover.
exception_for() {  # <what> [exact]: sets EX_*; returns 1 when the knob declares none
  local _r _g _s _k _best=-1
  local -a _f=() _hit=()
  EX_LINE="" EX_REVIEW="" EX_REASON="" EX_EXPIRED=""
  for _r in ${KNOB_EXCEPTION[@]+"${KNOB_EXCEPTION[@]}"}; do
    IFS=$KNOB_US read -r -a _f <<<"$_r"
    if [ "${_f[0]}" = "$1" ]; then
      EX_REVIEW=${_f[1]} EX_REASON=${_f[2]} EX_EXPIRED=${_f[3]} EX_LINE=${_f[4]}
      return 0
    fi
  done
  [ "${2:-}" != exact ] || return 1
  case $1 in database:* | not-restarter:*) _k=${1%%:*}: ;; *) return 1 ;; esac
  for _r in ${KNOB_EXCEPTION[@]+"${KNOB_EXCEPTION[@]}"}; do
    IFS=$KNOB_US read -r -a _f <<<"$_r"
    case ${_f[0]} in "$_k"*[*?]*) ;; *) continue ;; esac
    _g=${_f[0]#"$_k"}
    # The exception's glob is a pattern on purpose.
    # shellcheck disable=SC2254
    case ${1#"$_k"} in $_g) ;; *) continue ;; esac
    [ "${_f[3]}" = 0 ] || continue
    _s=${_g//[*?]/}
    if [ "${#_s}" -gt "$_best" ]; then _best=${#_s} _hit=("${_f[@]}"); fi
  done
  [ "$_best" -ge 0 ] || return 1
  EX_REVIEW=${_hit[1]} EX_REASON=${_hit[2]} EX_EXPIRED=${_hit[3]} EX_LINE=${_hit[4]}
  return 0
}

knob_units() {  # <var> <list-directive records>...: VAR := their units, space-separated
  local _ku_v=$1 _ku_r _ku_u _ku_all=""
  local -a _ku_f=()
  shift
  for _ku_r in "$@"; do
    IFS=$KNOB_US read -r -a _ku_f <<<"$_ku_r"
    unit_name _ku_u "${_ku_f[0]}"
    _ku_all="$_ku_all $_ku_u"
  done
  printf -v "$_ku_v" '%s' "${_ku_all# }"
}

if [ -n "$P_ROOT" ]; then
  printf 'Dir "%s/";\n' "$P_ROOT" >"$P_TMP/apt-root.conf"
fi
# apt never writes its binary cache here: a non-root probe can't, and the
# host's may be stale against refreshed lists. Nor its planner log: run as
# root, a simulation rewrote /var/log/apt/eipp.log.xz, the log of the host's
# last real install (apt 2.8.3, #696).
APT_OPTS=(-o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache= -o Dir::Log::Planner=/dev/null)
LISTS_DIR=$P_ROOT/var/lib/apt/lists
REFRESHED=0
LISTS_OPT=()

if [ "$P_LIVE" -ne 1 ]; then
  not_read "readings from a running system (systemctl, journalctl, docker, psql, needrestart, knob commands): ${P_ROOT:-}/run/systemd/system is absent, so nothing runs this tree"
fi
if [ "$P_PRIV" = none ]; then
  _w="sudo -n needs a password"
  if [ "$P_NO_SUDO" -eq 1 ]; then _w="--no-sudo"; fi
  not_read "root-only readings (other users' /proc maps, needrestart, the Postgres catalogs, the whole journal): not root, and $_w"
fi

# --- environment ------------------------------------------------------------
BTIME="" UPTIME_DAYS="" MANAGER_DAYS=""
read_boot() {
  local o="" line at out
  if [ -r "$P_ROOT/proc/stat" ]; then
    while IFS= read -r line; do
      case $line in "btime "*) BTIME=${line#btime } ;; esac
    done <"$P_ROOT/proc/stat"
  fi
  is_int "$BTIME" || BTIME=""
  if [ -n "$BTIME" ]; then UPTIME_DAYS=$(((P_NOW - BTIME) / 86400)); fi
  iso_utc at "$BTIME"
  jaddn o btime "$BTIME"
  jaddsn o at "$at"
  # When systemd itself started: a unit never active since then has been idle
  # that long. It's later than the kernel's boot in a container, or after a
  # soft reboot.
  if live_cmd systemctl; then
    capture out systemctl show --timestamp=unix -p UserspaceTimestamp
    case $out in UserspaceTimestamp=@[0-9]*)
      out=${out#UserspaceTimestamp=@}
      out=${out%%[!0-9]*}
      MANAGER_DAYS=$(((P_NOW - out) / 86400)) ;;
    esac
  fi
  jaddn o uptime_days "$UPTIME_DAYS"
  jaddn o systemd_started_days "$MANAGER_DAYS"
  jadds o source "/proc/stat btime; who -b was wrong on three hosts"
  R_BOOT=$o
}

journal_first_line() { { jctl -q -o short-unix --no-pager 2>/dev/null || true; } | head -n 1; }

# journald's settings, read as journald reads them (#608), ported from
# maintaining-host-disk's install-disk-gc.sh, which measured them by running
# systemd-journald 249 to 259 (#604). The main file: on 255 and older,
# /etc's only; from 256, the first of /etc, /run, /usr/local/lib and
# /usr/lib, a dangling link passed over, and a link to /dev/null, an empty
# file or a directory masking the rest. The version is the root's dpkg
# database's: unread, the file is read as 256 and newer read it, and that's
# in not_read when it's another file than /etc's. PID 1 reads system.conf
# by the same rule (systemd 256's config_parse_standard_file_with_dropins).
# dpkg-query's format fields, not shell expansions.
# shellcheck disable=SC2016
DPKG_STATUS_VERSION='${db:Status-Status} ${Version}'
SD_MAIN_ANY="" SD_MAIN_GOT=""  # systemd's version, read once for both main files
systemd_main_file() {  # <var> <name under systemd/> <whose>: its main file, under P_ROOT; empty for none
  local _jm_rc=0 _jm_d _jm_f _jm_main=""
  if [ -z "$SD_MAIN_ANY" ]; then
    SD_MAIN_ANY=1
    if have dpkg-query && have dpkg; then capture SD_MAIN_GOT dpkgq -W -f "$DPKG_STATUS_VERSION" systemd; fi
    case $SD_MAIN_GOT in
      "installed "?*)
        dpkg --compare-versions "${SD_MAIN_GOT#installed }" lt 256~ 2>/dev/null || _jm_rc=$?
        case $_jm_rc in 0) SD_MAIN_ANY=0 ;; 1) ;; *) SD_MAIN_GOT="" ;; esac ;;
      *) SD_MAIN_GOT="" ;;
    esac
  fi
  for _jm_d in etc run usr/local/lib usr/lib; do
    [ "$SD_MAIN_ANY" -eq 1 ] || [ "$_jm_d" = etc ] || continue
    _jm_f=$P_ROOT/$_jm_d/systemd/$2
    # -e follows a link: a dangling one isn't there.
    if [ -e "$_jm_f" ]; then
      if [ -f "$_jm_f" ]; then _jm_main=$_jm_f; fi
      break
    fi
  done
  if [ -z "$SD_MAIN_GOT" ] && [ -n "$_jm_main" ] && [ "$_jm_d" != etc ]; then
    not_read "$3 main file: systemd's version couldn't be read from /var/lib/dpkg, so it's read as systemd 256 and newer read it, the first of /etc, /run, /usr/local/lib and /usr/lib: ${_jm_main#"$P_ROOT"}"
  fi
  printf -v "$1" '%s' "$_jm_main"
}

JD_READ_KMSG=1
read_journal() {
  local o="" f line n storage="" ssrc="" flush flush_live="" out pc="" vc="" verdict=unknown oldest="" reach="" at dfs main sect k v
  # The main file, then the drop-ins as journald reads them (#515).
  systemd_main_file main journald.conf "journald's"
  dropin_files dfs "$P_ROOT/etc/systemd/journald.conf.d" "$P_ROOT/run/systemd/journald.conf.d" \
    "$P_ROOT/usr/local/lib/systemd/journald.conf.d" "$P_ROOT/usr/lib/systemd/journald.conf.d"
  # Each line as journald's parser takes it (#608): trimmed, a # or ; line a
  # comment, [Journal]'s keys only, the blanks around = gone. Storage= is an
  # enum, parsed by config_parse_storage (DEFINE_CONFIG_PARSE_ENUM in
  # systemd's conf-parser.h, v249 to v259): a value storage_from_string
  # doesn't match exactly, an empty one included, is logged and ignored, and
  # the one before it stands.
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    n=0 sect=""
    while IFS= read -r line || [ -n "$line" ]; do
      n=$((n + 1))
      trim line "$line"
      case $line in
        '' | '#'* | ';'*) continue ;;
        '['*']') sect=$line; continue ;;
        *=*) ;;
        *) continue ;;
      esac
      [ "$sect" = '[Journal]' ] || continue
      trim k "${line%%=*}"
      trim v "${line#*=}"
      case $k in
        Storage)
          case $v in
            auto | volatile | persistent | none)
              storage=$v
              ssrc="${f#"$P_ROOT"}:$n" ;;
          esac ;;
        # PID 1's kmsg lines reach the journal only while journald reads
        # kmsg: ReadKMsg=, a boolean, yes unless set (#684, CR 2775).
        ReadKMsg)
          case $v in
            1 | [Yy] | [Yy][Ee][Ss] | [Tt] | [Tt][Rr][Uu][Ee] | [Oo][Nn]) JD_READ_KMSG=1 ;;
            0 | [Nn] | [Nn][Oo] | [Ff] | [Ff][Aa][Ll][Ss][Ee] | [Oo][Ff][Ff]) JD_READ_KMSG=0 ;;
          esac ;;
      esac
    done <"$f"
  done <<<"$main"$'\n'"$dfs"
  unit_disk_state flush systemd-journal-flush.service
  if live_cmd systemctl; then
    capture flush_live systemctl is-enabled systemd-journal-flush.service
    flush_live=${flush_live%%$'\n'*}
  fi
  for f in var/log/journal run/log/journal; do
    n=""
    if [ -d "$P_ROOT/$f" ]; then
      if [ "$P_PRIV" != none ]; then
        capture out as_root find "$P_ROOT/$f" -name '*.journal'
      else
        capture out find "$P_ROOT/$f" -name '*.journal'
      fi
      if [ "$CAP_RC" -eq 0 ]; then nlines n "$out"; fi
    elif [ "$f" = var/log/journal ]; then
      n=0
    fi
    if [ "$f" = var/log/journal ]; then pc=$n; else vc=$n; fi
  done
  # Persistent only when files are actually there: Storage=persistent with the
  # flush masked leaves /var/log/journal empty, and a reboot erases the lot
  # (address-validator's 51 days).
  if is_int "$pc" && [ "$pc" -gt 0 ]; then
    verdict=persistent
  elif [ "$storage" = volatile ] || [ "$storage" = none ]; then
    verdict=$storage
  elif [ "$flush" = masked ] || [ "$flush_live" = masked ]; then
    verdict=volatile
  elif [ "$pc" = 0 ] && is_int "$vc" && [ "$vc" -gt 0 ]; then
    verdict=volatile
  fi
  if live_cmd journalctl; then
    capture line journal_first_line
    oldest=${line%%[. ]*}
    is_int "$oldest" || oldest=""
    if [ -n "$oldest" ]; then reach=$(((P_NOW - oldest) / 86400)); fi
  fi
  iso_utc at "$oldest"
  JOURNAL_VERDICT=$verdict
  jaddsn o storage "$storage"
  jaddsn o storage_set_in "$ssrc"
  jadds o flush "$flush"
  jaddsn o flush_live "$flush_live"
  jaddn o persistent_files "$pc"
  jaddn o volatile_files "$vc"
  jadds o verdict "$verdict"
  jaddsn o oldest_entry "$at"
  jaddn o reach_days "$reach"
  R_JOURNAL=$o
  if [ "$verdict" = unknown ]; then unjudged journal:volatile "whether the journal is volatile couldn't be read"; fi
  if [ "$verdict" = volatile ]; then
    finding risk journal:volatile journal:volatile "The journal is volatile (Storage=${storage:-unset}, systemd-journal-flush ${flush_live:-$flush}, ${pc:-an unknown number of} files under /var/log/journal): a reboot erases everything before it. Copy it as the reboot chain's last step (reboot-and-record.md section 5)."
  fi
}

# The session's own processes end below the platform's agent: exe.dev's
# exe-init stays at -1000 and, since its fix, starts each session's
# processes at 0 (CannObserv/replicator#125, #353). On the older layouts the
# session runs under exe.dev's sshd instead, at -1000 on every build, while
# sshd-session and the session read 0 on a fixed one (#346, 13 hosts,
# 2026-10-01). Stock OpenSSH does the same: noble's sshd puts its listener
# at -1000 and each connection's sshd and session at 0 (measured with
# CAP_SYS_RESOURCE, 2026-10-06; without it the listener can't lower itself
# and reads 0). So stopping at the first sshd keeps a stock host's session
# from reading as -1000 (CR 201, CR 206).
# The agent's adj is reported apart, so the finding names the session's
# own -1000 only.
PLATFORM_AGENTS="exe-init sshd"
read_session() {
  local o="" chain="" e pid=$SESSION_PID n=0 ppid adj comm line min="" complete=0 last="" agent="" below=1
  while [ -n "$pid" ] && [ "$n" -lt 64 ]; do
    n=$((n + 1))
    adj="" comm="" ppid=""
    if [ -r "$P_ROOT/proc/$pid/oom_score_adj" ]; then IFS= read -r adj <"$P_ROOT/proc/$pid/oom_score_adj" || true; fi
    if [ -r "$P_ROOT/proc/$pid/comm" ]; then IFS= read -r comm <"$P_ROOT/proc/$pid/comm" || true; fi
    if [ -r "$P_ROOT/proc/$pid/status" ]; then
      while IFS= read -r line; do
        case $line in PPid:*) ppid=${line#PPid:} ppid=${ppid//[[:space:]]/} ;; esac
      done <"$P_ROOT/proc/$pid/status"
    fi
    is_int "$adj" || adj=""
    e=""
    jaddn e pid "$pid"
    jaddsn e comm "$comm"
    jaddn e adj "$adj"
    jpush chain "{$e}"
    if [ "$below" -eq 1 ] && [ "$pid" != "$SESSION_PID" ] && in_words "$comm" "$PLATFORM_AGENTS"; then
      below=0
      jaddn agent pid "$pid"
      jaddsn agent comm "$comm"
      jaddn agent adj "$adj"
    fi
    if [ "$below" -eq 1 ] && [ -n "$adj" ] && { [ -z "$min" ] || [ "$adj" -lt "$min" ]; }; then min=$adj; fi
    last=$pid
    if [ "$pid" = 1 ]; then
      complete=1
      break
    fi
    if [ -z "$adj" ] || ! is_int "$ppid" || [ "$ppid" -eq 0 ]; then break; fi
    pid=$ppid
  done
  jaddn o start_pid "$SESSION_PID"
  jadd o chain "[$chain]"
  jaddb o reaches_pid1 "$complete"
  jaddn o min_adj "$min"
  if [ -n "$agent" ]; then jadd o platform_agent "{$agent}"; else jadd o platform_agent null; fi
  jadds o source "each process's /proc/<pid>/oom_score_adj, read directly up the chain; min_adj stops below the platform's agent"
  R_SESSION=$o
  R_SESSION_MIN=$min
  if [ -n "$min" ] && [ "$min" -le -1000 ]; then
    finding risk session:adj session:adj "A process in this session's chain runs at oom_score_adj $min, so under memory pressure a production service is killed first. Run the apply and the dry run under choom -n 0 (run.md section 3)."
  fi
  if [ "$complete" -ne 1 ]; then
    unjudged session:adj "the session's chain wasn't read as far as PID 1"
    if [ "$ppid" = 0 ]; then
      finding unknown session:chain "" "The session's chain from pid $SESSION_PID leaves this PID namespace at pid $last, as under docker exec: an adj beyond it can't be read."
    else
      finding unknown session:chain "" "The session's chain from pid $SESSION_PID stopped at pid $last before PID 1: an adj beyond it wasn't read."
    fi
  fi
}

# Secret patterns, reported by name and line, never by value.
SP_NAME=(tailscale-auth-key tailscale-key github-token github-pat anthropic-key openai-key aws-access-key-id slack-token private-key credential-assignment)
SP_FLAG=("" "" "" "" "" "" "" "" "" i)
SP_RE=(
  'tskey-auth-[A-Za-z0-9]'
  'tskey-(api|client|scim|webhook)-[A-Za-z0-9]'
  'gh[pousr]_[A-Za-z0-9]{20,}'
  'github_pat_[A-Za-z0-9_]{20,}'
  'sk-ant-[A-Za-z0-9_-]{10,}'
  'sk-(proj-)?[A-Za-z0-9]{20,}'
  'AKIA[0-9A-Z]{16}'
  'xox[abprs]-[A-Za-z0-9-]{10,}'
  '-----BEGIN [A-Z ]*PRIVATE KEY-----'
  '(password|passwd|secret|token|api_?key|auth_?key)[a-z_]*[[:space:]]*[=:][[:space:]]*[^[:space:]]'
)

# Line numbers only: grep's matching lines go straight into cut, so a
# secret's value never reaches a variable, stdout or stderr.
_secret_lines() {  # <as-root 0|1> <flags> <ere> <file>
  if [ "$1" -eq 1 ]; then
    as_root grep -n"$2" -E -e "$3" -- "$4" 2>/dev/null
  else
    grep -n"$2" -E -e "$3" -- "$4" 2>/dev/null
  fi
  echo "rc=$?"
}

scan_secrets() {  # <file>: SECRETS (JSON array body), SECRET_SUMMARY, SCAN_OK
  local i out l rc sudo=0
  SECRETS="" SECRET_SUMMARY="" SCAN_OK=1
  if [ ! -r "$1" ]; then
    if [ "$P_PRIV" = none ]; then
      SCAN_OK=0
      return 0
    fi
    sudo=1
  fi
  for i in "${!SP_NAME[@]}"; do
    out=$(_secret_lines "$sudo" "${SP_FLAG[$i]}" "${SP_RE[$i]}" "$1" | cut -d: -f1)
    rc=${out##*rc=}
    if [ "$rc" != 0 ] && [ "$rc" != 1 ]; then
      SCAN_OK=0
      continue
    fi
    while IFS= read -r l; do
      is_int "$l" || continue
      jpush SECRETS "{\"pattern\": \"${SP_NAME[$i]}\", \"line\": $l}"
      SECRET_SUMMARY="$SECRET_SUMMARY, ${SP_NAME[$i]} at line $l"
    done <<<"$out"
  done
  SECRET_SUMMARY=${SECRET_SUMMARY#, }
}

read_setup() {
  local o="" u="" fo="" f="$P_ROOT/exe.dev/setup" disk present=0 mode="" readable="" owner="" contained=0 bootlist line id bo="" boots="" nb=0 nyes=0 nno=0 cond res verdict=unknown msg lines
  unit_disk_state disk exe-setup.service
  unit_show exe-setup.service LoadState ConditionResult Result ActiveState || true
  jadds u disk "$disk"
  jaddsn u load_state "$U_LoadState"
  jaddsn u condition_result "$U_ConditionResult"
  jaddsn u result "$U_Result"
  jaddsn u active_state "$U_ActiveState"
  SECRETS="" SECRET_SUMMARY="" SCAN_OK=1
  if [ -e "$f" ] || [ -L "$f" ]; then
    present=1
    file_mode mode "$f"
    case $mode in ???[4567]) readable=1 ;; ????) readable=0 ;; esac
    file_owner owner "$f"
    # Contained in place: root's alone, and the unit that runs it as exedev
    # off. The platform leaves a 0600 file be, and delivers a shredded one
    # again at 0755 (CannObserv/notifier#99, across an in-guest reboot,
    # 2026-10-02).
    case $owner:$mode:$disk in 0:??00:disabled | 0:??00:masked | 0:??00:masked-runtime) contained=1 ;; esac
    scan_secrets "$f"
  fi
  jaddb fo present "$present"
  jaddsn fo mode "$mode"
  jaddn fo owner_uid "$owner"
  jaddb fo readable_by_all "$readable"
  jadd fo secrets "[$SECRETS]"
  if [ "$present" -eq 1 ]; then jaddb fo scanned "$SCAN_OK"; fi
  # Each retained boot: did the unit run? Its lines are only classified, and
  # none is printed: the script's own output is among them. PID 1 logs to the
  # console on exeuntu, so a boot with no line at all stays unknown.
  if live_cmd journalctl && [ "$disk" != not-found ]; then
    capture bootlist jctl --list-boots --no-pager -q
    while IFS= read -r line; do
      read -r _ id _ <<<"$line"
      case $id in *[!0-9a-f]* | '') continue ;; esac
      [ "${#id}" -eq 32 ] || continue
      capture lines jctl -b "$id" -u exe-setup.service -o cat --no-pager -q
      cond=unknown res=""
      if [ -n "$lines" ]; then
        case $lines in
          *"unmet condition"*) cond=no ;;
          *) cond=yes res=unknown ;;
        esac
        if [ "$cond" = yes ]; then
          case $lines in
            *"Failed with result"* | *"Failed to start"*) res=failed ;;
            *"Finished "* | *"Deactivated successfully"*) res=success ;;
          esac
        fi
      fi
      nb=$((nb + 1))
      if [ "$cond" = yes ]; then
        nyes=$((nyes + 1))
      elif [ "$cond" = no ]; then
        nno=$((nno + 1))
      fi
      bo=""
      jadds bo boot "$id"
      jadds bo ran "$cond"
      jaddsn bo result "$res"
      jpush boots "{$bo}"
    done <<<"$bootlist"
  fi
  if [ "$contained" -eq 1 ]; then
    verdict=contained
  elif [ "$present" -eq 1 ]; then
    verdict=present
  elif [ "$disk" = not-found ] && [ -z "$U_LoadState" ]; then
    verdict="no-consumer"
  elif [ "$nb" -gt 0 ] && [ "$nyes" -eq "$nb" ]; then
    verdict=redelivered
  elif [ "$nb" -gt 0 ] && [ "$nno" -eq "$nb" ]; then
    verdict=none-delivered
  fi
  jadd o unit "{$u}"
  jadd o file "{$fo}"
  jadd o boots "[$boots]"
  jadds o verdict "$verdict"
  R_SETUP=$o
  if [ "$verdict" = unknown ]; then unjudged_all setup-script: "no retained boot says whether exe-setup.service ran"; fi
  case $verdict in
    present)
      msg="/exe.dev/setup is on disk (mode ${mode:-unknown}"
      if [ "$readable" = 1 ]; then msg="$msg, readable by every user"; fi
      msg="$msg; exe-setup.service result ${U_Result:-unknown})."
      if [ -n "$SECRET_SUMMARY" ]; then
        msg="$msg It holds $SECRET_SUMMARY. Revoke each key first: the platform delivers the script again at the next boot (the profile)."
      elif [ "$SCAN_OK" -ne 1 ]; then
        msg="$msg It couldn't be read to check for secrets."
      fi
      msg="$msg Then contain it in place: sudo systemctl disable exe-setup.service, and sudo chmod 600 /exe.dev/setup, root's alone. Don't shred it: the platform delivers it again at the next boot, at 0755 (the profile)."
      finding leftover setup-script:present "" "$msg" ;;
    redelivered)
      # Revoking the key changes nothing the probe can read, so the owner
      # declares it: an exception, with a review-by date (#352).
      finding leftover setup-script:redelivered setup-script:redelivered "exe-setup.service ran on each of the $nb retained boots read, though /exe.dev/setup is absent now: the platform delivers the script again every boot, so an absent file isn't cleanup. Revoke any key the script carries, then declare it: exception setup-script:redelivered <review-by> <reason> (policy.md). Once it's back on disk, contain it in place: disable exe-setup.service and chmod 600 /exe.dev/setup (the profile)." ;;
  esac
}

read_tmp() {
  local o="" staged="" name count=0
  tmp_rule
  if [ -d "$P_ROOT/tmp" ]; then
    for name in "$P_ROOT"/tmp/* "$P_ROOT"/tmp/.[!.]*; do
      if [ ! -e "$name" ] && [ ! -L "$name" ]; then continue; fi
      [ "$name" != "$P_TMP" ] || continue
      name=${name##*/}
      case $name in systemd-private-* | snap-private-tmp | .X11-unix | .ICE-unix | .XIM-unix | .font-unix | .Test-unix) continue ;; esac
      count=$((count + 1))
      if [ "$count" -le 50 ]; then jpushs staged "$name"; fi
    done
  fi
  jaddsn o rule "$TMP_RULE"
  jaddsn o rule_file "$TMP_RULE_FILE"
  jaddb o cleared_at_boot "$TMP_CLEARED"
  jaddn o staged_count "$count"
  jadd o staged "[$staged]"
  R_TMP=$o
}

# Which environment profile (references/environments/) the host matches. The
# guest can't see its image digest, so the profile's markers decide, each
# read on its own: usa-wa's image had exe-setup.service but no exeuntu. The
# platform's (/exe.dev/, exe-init as init=) exist only on an exe.dev VM: the
# image doesn't carry /exe.dev/. The image's are in any tree of it, which is
# all an offline read sees, and only they can date it.
PROFILE="" GENERATION="" MARKER_FACTS=""
read_profile() {
  local o="" m="" cmdline="" init="" dir=0 account=0 wrapper=0 exeuntu=0 setup out p kimg="" kernel=""
  local platform=0 image=0
  if [ -r "$P_ROOT/proc/cmdline" ]; then
    IFS= read -r cmdline <"$P_ROOT/proc/cmdline" || true
    init=0
    case " $cmdline " in *" init=/exe.dev/bin/exe-init "*) init=1 ;; esac
  fi
  if [ -d "$P_ROOT/exe.dev" ]; then dir=1; fi
  # The image's since its import (boldsoftware/exeuntu 6f88f30, 2026-01-22):
  # the ubuntu account renamed exedev, "exe.dev user", and /usr/local/bin/init,
  # the init wrapper, which names the image.
  if [ -r "$P_ROOT/etc/passwd" ] &&
    grep -q '^exedev:[^:]*:[^:]*:[^:]*:exe\.dev user[,:]' "$P_ROOT/etc/passwd"; then
    account=1
  fi
  if [ -r "$P_ROOT/usr/local/bin/init" ] &&
    grep -q 'boldsoftware/exeuntu' "$P_ROOT/usr/local/bin/init"; then
    wrapper=1
  fi
  if [ -e "$P_ROOT/usr/local/bin/exeuntu" ]; then exeuntu=1; fi
  unit_disk_state setup exe-setup.service
  # No linux-image package: the platform supplies the kernel.
  if have dpkg-query; then
    capture out dpkgq -W -f "$DPKG_PKG_STATUS" 'linux-image-*'
    if [ "$CAP_RC" -eq 0 ]; then
      kimg=0
      while IFS= read -r p; do
        case $p in *" ii"*) kimg=$((kimg + 1)) ;; esac
      done <<<"$out"
    else
      case $CAP_ERR in *"no packages found"*) kimg=0 ;; esac
    fi
  fi
  if [ -r "$P_ROOT/proc/sys/kernel/osrelease" ]; then
    IFS= read -r kernel <"$P_ROOT/proc/sys/kernel/osrelease" || true
  fi
  if [ "$dir" -eq 1 ] || [ "$init" = 1 ]; then platform=1; fi
  if [ "$account" -eq 1 ] || [ "$wrapper" -eq 1 ]; then image=1; fi
  if [ "$platform" -eq 1 ] || [ "$image" -eq 1 ]; then
    PROFILE="exe-dev-exeuntu"
    # Only the image's markers date it: on the platform alone, the image
    # could be another. The generations differ by these two (the profile's
    # table).
    GENERATION=unknown
    if [ "$image" -eq 1 ]; then
      if [ "$setup" = not-found ] && [ "$exeuntu" -eq 0 ]; then
        GENERATION=feb-2026
      elif [ "$setup" != not-found ] && [ "$exeuntu" -eq 0 ]; then
        GENERATION=may-2026
      elif [ "$setup" != not-found ]; then
        GENERATION=newer
      fi
    fi
  fi
  jaddb m exe_init_cmdline "$init"
  jaddb m exe_dev_dir "$dir"
  jaddb m exedev_account "$account"
  jaddb m init_wrapper "$wrapper"
  jaddb m exeuntu "$exeuntu"
  jadds m exe_setup_unit "$setup"
  jaddn m linux_image_packages "$kimg"
  jaddsn m kernel "$kernel"
  # The same markers, typed, for the daily report (#486): b a boolean, n an
  # integer, s a string; an empty value is null.
  MARKER_FACTS=""
  fact_line MARKER_FACTS marker "exe_init_cmdline b $init"
  fact_line MARKER_FACTS marker "exe_dev_dir b $dir"
  fact_line MARKER_FACTS marker "exedev_account b $account"
  fact_line MARKER_FACTS marker "init_wrapper b $wrapper"
  fact_line MARKER_FACTS marker "exeuntu b $exeuntu"
  fact_line MARKER_FACTS marker "exe_setup_unit s $setup"
  fact_line MARKER_FACTS marker "linux_image_packages n $kimg"
  fact_line MARKER_FACTS marker "kernel s $kernel"
  jaddsn o name "$PROFILE"
  if [ -n "$PROFILE" ]; then
    jadds o reference "references/environments/$PROFILE.md"
  else
    jadd o reference null
  fi
  jaddsn o generation "$GENERATION"
  jaddb o platform "$platform"
  jaddb o image "$image"
  jadd o markers "{$m}"
  if [ -z "$PROFILE" ]; then
    jadds o fallback "no profile matches: read SKILL.md's \"Hosts no profile matches\""
  fi
  R_PROFILE=$o
}

# exe.dev's own files, read on an exe.dev host alone (#388). image.conf is
# the image's OCI config, and its labels the only image identity the guest
# can read: the build's time, its commit, its channel (main or nightly), its
# source repo and its ref name, the last two for the daily report (#486). A
# label the file lacks, or a file that can't be read, is null, never a
# default.
IMAGE_CONF=/exe.dev/etc/image.conf
R_IMAGE=null
IMAGE_FACTS=""  # the report's facts: image_conf=1 and an image= line per label
image_label() {  # <var> <JSON text> <label>: VAR := its value, or empty
  local _il
  _il=$(printf '%s\n' "$2" | grep -o "\"${3//./\\.}\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" | head -n 1) || _il=""
  _il=${_il%\"}
  printf -v "$1" '%s' "${_il##*\"}"
}
read_image_conf() {
  local o="" t="" l v ok=0
  R_IMAGE=null IMAGE_FACTS="image_conf=0"
  [ "$PROFILE" = exe-dev-exeuntu ] || return 0
  jadds o path "$IMAGE_CONF"
  if [ ! -e "$P_ROOT$IMAGE_CONF" ]; then
    jaddb o present 0
  else
    jaddb o present 1
    capture t as_reader cat -- "$P_ROOT$IMAGE_CONF"
    if [ "$CAP_RC" -eq 0 ]; then
      ok=1
    else
      not_read "the exe.dev image's labels: $IMAGE_CONF couldn't be read, even as root${CAP_ERR:+ ($CAP_ERR)}"
    fi
  fi
  if [ "$ok" -eq 1 ]; then IMAGE_FACTS="image_conf=1"; fi
  for l in created revision version source ref.name; do
    v=""
    if [ "$ok" -eq 1 ]; then image_label v "$t" "org.opencontainers.image.$l"; fi
    jaddsn o "${l/./_}" "$v"
    if [ -n "$v" ]; then fact_line IMAGE_FACTS image "${l/./_} $v"; fi
  done
  R_IMAGE="{$o}"
}

# exe-init's layout, from what's resident: a separate axis from the image's
# generation (the profile's "exe-init's layout is a separate axis"). None
# resident is init only, exe-init op-ssh and memd are the May-2026 layout,
# and exe-init guestd is every image's from 2026-08-25. Unknown where a
# role isn't one of those, or where /proc hides other users' processes, as
# hidepid would hide exe-init with PID 1.
# Resident means root's process running the platform's own binary, with a
# role: not the operator's `exe-init --version`, which the profile says to
# run, nor another binary named exe-init (CR 1645). /proc/<pid>/exe is
# root's alone to read, so it's read as root where it must be, and one that
# can't be read makes the layout unknown.
EXE_INIT_BIN=/exe.dev/bin/exe-init
R_EXE_INIT=null
read_exe_init() {
  local o="" f pid comm args role rest res="" layout="init-only" e k v uid exe unread=""
  R_EXE_INIT=null
  [ "$PROFILE" = exe-dev-exeuntu ] || return 0
  jadds o source "/proc/*/comm, cmdline, status and exe"
  if [ "$P_LIVE" -ne 1 ]; then
    jadd o layout null
    jadd o resident null
    R_EXE_INIT="{$o}"
    not_read "exe-init's layout: nothing runs this tree"
    return 0
  fi
  if [ ! -r "$P_ROOT/proc/1/comm" ]; then
    jadds o layout unknown
    jadd o resident null
    R_EXE_INIT="{$o}"
    not_read "exe-init's layout: /proc/1/comm can't be read, so /proc may hide the processes that would show it"
    return 0
  fi
  for f in "$P_ROOT"/proc/[0-9]*/comm; do
    [ -r "$f" ] || continue
    IFS= read -r comm <"$f" || true
    [ "$comm" = exe-init ] || continue
    pid=${f%/comm}
    pid=${pid##*/}
    cmdline_of args "$pid"
    role="" rest=""
    read -r _ role rest <<<"$args" || true
    # A query alone, such as the profile's exe-init --version, is an
    # invocation, not a resident. Any other leading option, or a query
    # word with more after it (-v for verbose), is a role the layout
    # doesn't know, so it reads unknown (CR 1649, CR 1654).
    case $role in
      --version | -v | --help | -h) [ -n "$rest" ] || continue ;;
    esac
    uid=""
    if [ -r "$P_ROOT/proc/$pid/status" ]; then
      while read -r k v _; do
        if [ "$k" = Uid: ]; then uid=$v; fi
      done <"$P_ROOT/proc/$pid/status"
    fi
    if [ -z "$uid" ]; then
      unread="${unread:+$unread, }/proc/$pid/status"
      continue
    fi
    [ "$uid" = 0 ] || continue
    capture exe readlink -- "$P_ROOT/proc/$pid/exe"
    if [ "$CAP_RC" -ne 0 ]; then capture exe as_root readlink -- "$P_ROOT/proc/$pid/exe"; fi
    if [ "$CAP_RC" -ne 0 ]; then
      unread="${unread:+$unread, }/proc/$pid/exe"
      continue
    fi
    # A binary swapped since it started still ran the platform's.
    [ "${exe% (deleted)}" = "$EXE_INIT_BIN" ] || continue
    e=""
    jaddn e pid "$pid"
    jaddsn e role "$role"
    jpush res "{$e}"
    case $layout:$role in
      init-only:guestd | guestd:guestd) layout=guestd ;;
      init-only:op-ssh | init-only:memd | op-ssh+memd:op-ssh | op-ssh+memd:memd) layout=op-ssh+memd ;;
      *) layout=unknown ;;
    esac
  done
  if [ -n "$unread" ]; then
    layout=unknown
    not_read "exe-init's layout: $unread couldn't be read, even as root, so whether that exe-init is the platform's resident one is unknown"
  fi
  jadds o layout "$layout"
  jadd o resident "[$res]"
  R_EXE_INIT="{$o}"
}

# PID 1's log target (#684): the live one, argv's, and what the next
# daemon-reload and re-exec apply, from systemd v255's main.c. A boot runs on
# argv's: exeuntu's exe-init passes --log-target=syslog, which PID 1 reads as
# the journal (log.c's upgrade_syslog_to_journal). A daemon-reload doesn't
# read argv: parse_configuration() reads system.conf's LogTarget=, then the
# kernel's systemd.log_target=, then PID 1's SYSTEMD_LOG_TARGET, each later
# one winning, and reset_arguments() leaves the target alone, so with none
# set it keeps the live one (CR 2774). A re-exec passes argv on (filter_args)
# and parses it last, so argv's wins, then those three, then the default the
# new PID 1 starts from (CR 2783). exeuntu's container-overrides.conf sets
# console, so PID 1's lines stop at the first daemon-reload; a systemd
# upgrade's re-exec puts them back until the next (CannObserv/wslcb-
# licensing-tracker's host, systemd 255.4-1ubuntu8.19, 2026-11-20; #684,
# #685). A runtime set-log-target survives both, and nothing here tells it
# from argv's. Nor is a ManagerEnvironment= SYSTEMD_LOG_TARGET read:
# /proc/1/environ holds the environment PID 1 started with.
LT_LIVE="" LT_ARGV="" LT_ARGV_READ=0 LT_CONF="" LT_CONF_IN="" LT_KERNEL="" LT_ENV="" LT_RELOAD="" LT_REEXEC=""
LT_VALID=" console console-prefixed kmsg journal journal-or-kmsg syslog syslog-or-kmsg auto null "
# kmsg reaches the journal while journald reads it (journald-kmsg.c files
# PID 1's lines as _TRANSPORT=kernel SYSLOG_PID=1). auto opens the journal
# itself once journald runs, as journal-or-kmsg does (log.c's log_open;
# manager_recheck_journal lifts prohibit_ipc), whatever ReadKMsg says (CR 2789).
log_target_journal() {  # <var> <target>: 1 when PID 1 logs to the journal on it, 0 when not, empty when unknown
  case $2 in
    journal | journal-or-kmsg | syslog | syslog-or-kmsg) printf -v "$1" 1 ;;
    auto) printf -v "$1" 1 ;;
    kmsg) printf -v "$1" '%s' "$JD_READ_KMSG" ;;
    console | console-prefixed | null) printf -v "$1" 0 ;;
    *) printf -v "$1" '%s' "" ;;
  esac
}

read_log_target() {
  local a prev="" main dfs f n line sect k v w env=""
  local -a kw=()
  if live_cmd systemd-analyze; then
    capture LT_LIVE systemd-analyze get-log-target
    LT_LIVE=${LT_LIVE%%$'\n'*}
  fi
  # getopt's: --log-target=X or --log-target X, the last one winning.
  if [ "$P_LIVE" -eq 1 ] && [ -r "$P_ROOT/proc/1/cmdline" ]; then
    LT_ARGV_READ=1
    while IFS= read -r -d '' a || [ -n "$a" ]; do
      case $prev in --log-target) LT_ARGV=$a ;; esac
      case $a in --log-target=*) LT_ARGV=${a#--log-target=} ;; esac
      prev=$a
    done <"$P_ROOT/proc/1/cmdline"
  fi
  # As PID 1 parses it: [Manager]'s keys only, trimmed, # and ; comments; a
  # value log_target_from_string doesn't take, an empty one included, is
  # logged and ignored (config_parse_target), and the one before it stands.
  systemd_main_file main system.conf "PID 1's"
  dropin_files dfs "$P_ROOT/etc/systemd/system.conf.d" "$P_ROOT/run/systemd/system.conf.d" \
    "$P_ROOT/usr/local/lib/systemd/system.conf.d" "$P_ROOT/usr/lib/systemd/system.conf.d"
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    n=0 sect=""
    while IFS= read -r line || [ -n "$line" ]; do
      n=$((n + 1))
      trim line "$line"
      case $line in
        '' | '#'* | ';'*) continue ;;
        '['*']') sect=$line; continue ;;
        *=*) ;;
        *) continue ;;
      esac
      [ "$sect" = '[Manager]' ] || continue
      trim k "${line%%=*}"
      [ "$k" = LogTarget ] || continue
      trim v "${line#*=}"
      case $LT_VALID in *" $v "*) LT_CONF=$v LT_CONF_IN="${f#"$P_ROOT"}:$n" ;; esac
    done <"$f"
  done <<<"$main"$'\n'"$dfs"
  # The kernel's, - and _ alike in its key; a value PID 1 can't parse is
  # ignored, and the one before it stands.
  if [ "$P_LIVE" -eq 1 ] && [ -r "$P_ROOT/proc/cmdline" ]; then
    read -r -a kw <"$P_ROOT/proc/cmdline" || true
    for w in ${kw[@]+"${kw[@]}"}; do
      case $w in systemd.log[_-]target=*)
        v=${w#*=}
        case $LT_VALID in *" $v "*) LT_KERNEL=$v ;; esac ;;
      esac
    done
  fi
  # PID 1's environment is root's alone to read, so sh opens it, as root
  # where it must.
  if [ "$P_LIVE" -eq 1 ] && [ -e "$P_ROOT/proc/1/environ" ]; then
    # sh's own $1, the file: it expands in that sh, not here.
    # shellcheck disable=SC2016
    capture env as_reader sh -c 'tr "\0" "\n" <"$1"' sh "$P_ROOT/proc/1/environ"
    if [ "$CAP_RC" -ne 0 ]; then
      not_read "PID 1's SYSTEMD_LOG_TARGET: /proc/1/environ couldn't be read, even as root, so the target after a reload leaves it out"
    else
      while IFS= read -r line; do
        case $line in SYSTEMD_LOG_TARGET=*)
          v=${line#*=}
          case $LT_VALID in *" $v "*) LT_ENV=$v ;; esac ;;
        esac
      done <<<"$env"
    fi
  fi
  LT_RELOAD=${LT_ENV:-${LT_KERNEL:-${LT_CONF:-$LT_LIVE}}}
  # A host's PID 1 starts from journal-or-kmsg (a container's from journal).
  if [ "$LT_ARGV_READ" -eq 1 ]; then
    LT_REEXEC=${LT_ARGV:-${LT_ENV:-${LT_KERNEL:-${LT_CONF:-journal-or-kmsg}}}}
  fi
}

read_environment() {
  local o="" j="" b
  read_profile
  read_image_conf
  read_exe_init
  read_boot
  read_journal
  read_log_target
  read_session
  read_setup
  read_tmp
  jadd o profile "{$R_PROFILE}"
  jadd o image_conf "$R_IMAGE"
  jadd o exe_init "$R_EXE_INIT"
  jadd o boot "{$R_BOOT}"
  jadd o journal "{$R_JOURNAL}"
  jaddsn o pid1_log_target "$LT_LIVE"
  jaddsn o pid1_log_target_argv "$LT_ARGV"
  jaddsn o pid1_log_target_conf "$LT_CONF"
  jaddsn o pid1_log_target_conf_set_in "$LT_CONF_IN"
  jaddsn o pid1_log_target_kernel "$LT_KERNEL"
  jaddsn o pid1_log_target_env "$LT_ENV"
  jaddsn o pid1_log_target_reload "$LT_RELOAD"
  jaddsn o pid1_log_target_reexec "$LT_REEXEC"
  log_target_journal b "$LT_LIVE"
  jaddb j now "$b"
  log_target_journal b "$LT_RELOAD"
  jaddb j after_reload "$b"
  log_target_journal b "$LT_REEXEC"
  jaddb j after_reexec "$b"
  jadd o pid1_logs_to_journal "{$j}"
  jadd o session "{$R_SESSION}"
  jadd o setup_script "{$R_SETUP}"
  jadd o tmp "{$R_TMP}"
  R_ENV=$o
}

# --- what updates this host -------------------------------------------------
APT_UNITS="apt-daily.timer apt-daily-upgrade.timer unattended-upgrades.service update-notifier-download.timer update-notifier-motd.timer"
UNIT_STATE=""  # " unit=state ..." pairs: the live state when there is one, else the disk's
PERIODIC_E="" PERIODIC_U="" PERIODIC_UU="" UU_REBOOT="" UU_WIDE="" UU_ORIGINS_N=0 APT_CONFIG_OK=0
NR_RESTART="" NR_PROOF=unknown NR_INSTALLED=0 UU_INSTALLED=0 NR_SVC="" NR_KSTA="" NR_READ=0

state_of() {  # <var> <unit>: the state read_updates recorded
  local _so=${UNIT_STATE#* "$2"=}
  if [ "$_so" = "$UNIT_STATE" ]; then _so=""; fi
  printf -v "$1" '%s' "${_so%% *}"
}

set_in() {  # <var> <ere>: VAR := the apt.conf files, with line numbers, whose lines match; SET_IN_PLAIN the same as text
  local _si_out="" _si_f _si_l _si_n
  SET_IN_PLAIN=""
  for _si_f in "$P_ROOT/etc/apt/apt.conf" "$P_ROOT"/etc/apt/apt.conf.d/*; do
    [ -f "$_si_f" ] || continue
    _si_n=0
    while IFS= read -r _si_l || [ -n "$_si_l" ]; do
      _si_n=$((_si_n + 1))
      case $_si_l in [[:space:]]*'//'* | '//'* | '#'*) continue ;; esac
      if [[ $_si_l =~ $2 ]]; then
        jpushs _si_out "${_si_f#"$P_ROOT"}:$_si_n"
        SET_IN_PLAIN="$SET_IN_PLAIN, ${_si_f#"$P_ROOT"}:$_si_n"
      fi
    done <"$_si_f"
  done
  SET_IN_PLAIN=${SET_IN_PLAIN#, }
  printf -v "$1" '[%s]' "$_si_out"
}

refresh_lists() {
  local out
  [ -n "$refresh" ] || return 0
  mkdir -p "$refresh/lists/partial" "$refresh/archives/partial"
  # The refresh runs none of the host's APT::Update hooks (#696). As root, on a
  # 24.04 image, they started apt-news and esm-cache, rebuilt command-not-found's
  # and AppStream's data and the motd's count from the host's own lists, and
  # touched update-success-stamp, which APT::Periodic and the motd read as the
  # host's last update. None of it reads the lists this refresh fetched, and the
  # probe reads none of it. Only a -c file can #clear them: it's read after
  # apt.conf.d, and APT_CONFIG before it (apt 2.8.3, measured).
  printf '%s\n' '#clear APT::Update::Pre-Invoke;' '#clear APT::Update::Post-Invoke;' '#clear APT::Update::Post-Invoke-Success;' >"$P_TMP/apt-no-update-hooks.conf"
  # --error-on=any (apt 2.1.16; noble ships 2.8): without it, a source that
  # fails to fetch is a warning, the update exits 0, and the pending set is
  # counted against that source's old lists, or none (#542).
  capture2 out apt_env apt-get update --error-on=any -c "$P_TMP/apt-no-update-hooks.conf" -o "Dir::State::Lists=$refresh/lists/" -o "Dir::Cache::archives=$refresh/archives/" "${APT_OPTS[@]}"
  if [ "$CAP_RC" -eq 0 ]; then
    LISTS_DIR=$refresh/lists REFRESHED=1
    LISTS_OPT=(-o "Dir::State::Lists=$refresh/lists/")
  else
    finding unknown lists:refresh "" "apt-get update into $refresh/lists failed (exit $CAP_RC), so every count is against the host's own lists."
  fi
}

read_units() {
  local u disk live e
  R_UNITS=""
  for u in $APT_UNITS; do
    unit_disk_state disk "$u"
    live=""
    if live_cmd systemctl; then
      capture live systemctl is-enabled "$u"
      live=${live%%$'\n'*}
    fi
    UNIT_STATE="$UNIT_STATE $u=${live:-$disk}"
    e=""
    jadds e unit "$u"
    jadds e disk "$disk"
    jaddsn e live "$live"
    jpush R_UNITS "{$e}"
  done
}

# The effective values, through apt-config: a file named after Docker sets
# Enable to 0 on the base image, whatever 20auto-upgrades says.
read_periodic() {
  local out line name val files e v
  R_PERIODIC="" R_UU=""
  if have apt-config; then
    capture out apt_env apt-config shell PE APT::Periodic::Enable PU APT::Periodic::Update-Package-Lists PUU APT::Periodic::Unattended-Upgrade UR Unattended-Upgrade::Automatic-Reboot
    if [ "$CAP_RC" -eq 0 ]; then
      APT_CONFIG_OK=1
      while IFS= read -r line; do
        name=${line%%=*} val=${line#*=}
        val=${val#\'} val=${val%\'}
        case $name in
          PE) PERIODIC_E=$val ;;
          PU) PERIODIC_U=$val ;;
          PUU) PERIODIC_UU=$val ;;
          UR) UU_REBOOT=$val ;;
        esac
      done <<<"$out"
    fi
  fi
  for name in Enable Update-Package-Lists Unattended-Upgrade; do
    case $name in
      Enable) val=$PERIODIC_E ;;
      Update-Package-Lists) val=$PERIODIC_U ;;
      *) val=$PERIODIC_UU ;;
    esac
    set_in files "Periodic::${name}[[:space:]]"
    e=""
    jaddsn e value "$val"
    jadd e set_in "$files"
    jadd R_PERIODIC "$name" "{$e}"
  done
  if installed unattended-upgrades; then UU_INSTALLED=1; fi
  local origins=""
  if [ "$APT_CONFIG_OK" -eq 1 ]; then
    capture out apt_env apt-config dump
    while IFS= read -r line; do
      case $line in
        "Unattended-Upgrade::Allowed-Origins:: "* | "Unattended-Upgrade::Origins-Pattern:: "*)
          v=${line#*:: \"}
          v=${v%\";}
          UU_ORIGINS_N=$((UU_ORIGINS_N + 1))
          jpushs origins "$v"
          if widens "$v"; then UU_WIDE="$UU_WIDE, $v"; fi ;;
      esac
    done <<<"$out"
    UU_WIDE=${UU_WIDE#, }
  fi
  jaddb R_UU installed "$UU_INSTALLED"
  if [ "$APT_CONFIG_OK" -eq 1 ]; then jadd R_UU origins "[$origins]"; else jadd R_UU origins null; fi
  jaddsn R_UU automatic_reboot "$UU_REBOOT"
}

# needrestart: the file that sets the key, then the proof that it loads.
read_needrestart() {
  local f line n re src="" ver="" out
  R_NR=""
  if installed needrestart; then
    NR_INSTALLED=1
    ver=$(dpkgq -W -f "$DPKG_VERSION" needrestart 2>/dev/null) || ver=""
  fi
  re="^[[:space:]]*\\\$nrconf\\{restart\\}[[:space:]]*=[[:space:]]*['\"]([a-z])['\"]"
  for f in "$P_ROOT/etc/needrestart/needrestart.conf" "$P_ROOT"/etc/needrestart/conf.d/*.conf; do
    [ -f "$f" ] || continue
    n=0
    while IFS= read -r line || [ -n "$line" ]; do
      n=$((n + 1))
      if [[ $line =~ $re ]]; then
        NR_RESTART=${BASH_REMATCH[1]}
        src="${f#"$P_ROOT"}:$n"
      fi
    done <"$f"
  done
  if [ "$NR_INSTALLED" -eq 1 ] && live_cmd needrestart && [ "$P_PRIV" != none ]; then
    capture2 out as_root needrestart -m u -b -r l
    case $out in
      *"Disabling Ubuntu mode, explicit restart mode configured"*) NR_PROOF=explicit ;;
      *NEEDRESTART-VER*) NR_PROOF=ubuntu-mode ;;
    esac
    # Its batch output names what it found, an empty list included.
    case $out in *NEEDRESTART-VER*) NR_READ=1 ;; esac
    while IFS= read -r line; do
      case $line in
        NEEDRESTART-SVC:*) NR_SVC="$NR_SVC ${line#NEEDRESTART-SVC:}" ;;
        NEEDRESTART-KSTA:*) NR_KSTA=${line#NEEDRESTART-KSTA:} ;;
      esac
    done <<<"$out"
  fi
  jaddb R_NR installed "$NR_INSTALLED"
  jaddsn R_NR version "$ver"
  jaddsn R_NR restart "$NR_RESTART"
  jaddsn R_NR restart_set_in "$src"
  jadds R_NR proof "$NR_PROOF"
  jadds R_NR proof_command "sudo needrestart -m u -b -r l"
}

read_sources() {
  local f line uris v s i
  local -a w=()
  R_SOURCES=""
  for f in "$P_ROOT/etc/apt/sources.list" "$P_ROOT"/etc/apt/sources.list.d/*.list "$P_ROOT"/etc/apt/sources.list.d/*.sources; do
    [ -f "$f" ] || continue
    uris=""
    while IFS= read -r line || [ -n "$line" ]; do
      case $line in
        "deb "* | "deb-src "*)
          read -r -a w <<<"$line"
          i=1
          if [ "${w[1]:0:1}" = "[" ]; then
            while [ "$i" -lt "${#w[@]}" ] && [[ ${w[$i]} != *"]" ]]; do i=$((i + 1)); done
            i=$((i + 1))
          fi
          if [ "$i" -lt "${#w[@]}" ]; then jpushs uris "${w[$i]}"; fi ;;
        URIs:*)
          read -r -a w <<<"${line#URIs:}"
          for v in ${w[@]+"${w[@]}"}; do jpushs uris "$v"; done ;;
      esac
    done <"$f"
    s=""
    jadds s file "${f#"$P_ROOT"}"
    jadd s uris "[$uris]"
    jpush R_SOURCES "{$s}"
  done
}

# "origin|site" entries. A repository names its own origin, so the names stay
# in arrays: split unquoted, a '*' in one would expand against the current
# directory.
THIRD_PARTY=()
read_origins() {
  local out line v os="" oa="" osite third po seen="" third_seen=""
  local -a kv=()
  R_ORIGINS=""
  POLICY_WHY="apt-cache isn't installed"
  have apt-cache || return 0
  capture out apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"} policy
  # The one-origin lane's dry run maps a site to its o= names from it.
  POLICY_OUT=$out
  if [ "$CAP_RC" -eq 0 ]; then POLICY_WHY=""; else POLICY_WHY="apt-cache policy exited $CAP_RC${CAP_ERR:+: $CAP_ERR}"; fi
  while IFS= read -r line; do
    case $line in
      *" release "*)
        os="" oa=""
        IFS=, read -r -a kv <<<"${line#*release }"
        for v in ${kv[@]+"${kv[@]}"}; do
          case $v in o=*) os=${v#o=} ;; a=*) oa=${v#a=} ;; esac
        done ;;
      *" origin "*)
        osite=${line#*origin }
        if [ -n "$os$oa" ] && [ "$oa" != now ] && ! in_words "${os// /_}|$oa|$osite" "$seen"; then
          seen="$seen ${os// /_}|$oa|$osite"
          third=1
          if in_words "$os" "$FIRST_PARTY_ORIGINS"; then third=0; fi
          po=""
          jaddsn po origin "$os"
          jaddsn po archive "$oa"
          jadds po site "$osite"
          jaddb po third_party "$third"
          jpush R_ORIGINS "{$po}"
          if [ "$third" -eq 1 ] && ! in_words "${os// /_}|$osite" "$third_seen"; then
            third_seen="$third_seen ${os// /_}|$osite"
            THIRD_PARTY+=("${os// /_}|$osite")
          fi
        fi
        os="" oa="" ;;
    esac
  done <<<"$out"
}

# A followed origin is scoped to what it was added for (policy.md). A
# "Package: *" pin for its site shows as the priority on its release lines,
# and a package pin is listed under "Pinned packages:", by name, for each
# version it matches. Measured on noble with NodeSource (apt 2.8.3,
# 2026-10-05): unpinned at 500, its nodejs replaced Ubuntu's; at 100 or 499,
# Ubuntu's stayed. But an installed NodeSource nodejs was still upgraded at
# 100, and kept only at 99: only a package pin says which ones it serves.
# A package pin sets the installed version's priority too, so one at 99
# didn't keep it. A pin on its installed version kept it at 501; at 500
# with no catch-all, and at 100 under one, it tied the newer one, which won.
SCOPE_KEY=() SCOPE_SITES=() SCOPE_PRIO=() SCOPE_UNPINNED=()
SCOPE_READ=""  # 1 when every installed package's candidate was read
POLICY_WHY="not read"  # why apt-cache policy's own output isn't a reading, or empty
R_SCOPE=""
read_scope() {
  local r line v o="" prio="" key sites max pins="" follow="" out pkg="" cand="" incand=0 host i e why=""
  local -a f=() kv=() rp=() ro=() rs=() scope_pkgs=()
  R_SCOPE=""
  # Each release's priority, o= and site, and the package pins.
  while IFS= read -r line; do
    if [ "$line" = "Pinned packages:" ]; then pins=" "; continue; fi
    if [ -n "$pins" ]; then
      case $line in *" -> "*)
        v=${line%% -> *}
        v=${v##* }
        v=${v%%:*}
        if ! in_words "$v" "$pins"; then pins="$pins$v "; fi ;;
      esac
      continue
    fi
    case $line in
      *" release "*)
        o=""
        IFS=, read -r -a kv <<<"${line#*release }"
        for v in ${kv[@]+"${kv[@]}"}; do
          case $v in o=*) o=${v#o=} ;; esac
        done ;;
      *" origin "*)
        if [ -n "$prio" ]; then rp+=("$prio") ro+=("$o") rs+=("${line#*origin }"); fi
        o="" prio="" ;;
      *)
        if [[ $line =~ ^\ *(-?[0-9]+)\  ]]; then prio=${BASH_REMATCH[1]}; fi ;;
    esac
  done <<<"$POLICY_OUT"
  # Each followed origin's sites, as origin_names reads its key, and its
  # highest priority among them.
  for r in ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    [ "${f[1]}" = follow ] || continue
    key=${f[0]} sites=" " max=""
    for i in ${rs[@]+"${!rs[@]}"}; do
      case $key in
        *.*) [ "${rs[$i]}" = "$key" ] || continue ;;
        *) [ "${ro[$i]}" = "${key//_/ }" ] || continue ;;
      esac
      if ! in_words "${rs[$i]}" "$sites"; then sites="$sites${rs[$i]} "; fi
      if [ -z "$max" ] || [ "${rp[$i]}" -gt "$max" ]; then max=${rp[$i]}; fi
    done
    SCOPE_KEY+=("$key") SCOPE_SITES+=("$sites") SCOPE_PRIO+=("$max") SCOPE_UNPINNED+=(" ")
    follow="$follow$sites"
  done
  # Each installed package whose candidate one of those sites serves, from
  # one apt-cache policy over every installed package: a version's sources
  # are indented under it, a URL's host being the site. A version line has
  # 5 columns before it; a source line right-aligns its priority after 7 or
  # more, so 1001 has 7.
  # Without the policy, no origin's sites or priority are known: each is
  # unread, never an origin apt doesn't list.
  if [ -n "$POLICY_WHY" ] && [ "${#SCOPE_KEY[@]}" -gt 0 ]; then
    not_read "each followed origin's scope: $POLICY_WHY"
  fi
  if [ -z "$POLICY_WHY" ] && [ -n "${follow// /}" ]; then
    SCOPE_READ=0
    if ! have dpkg-query; then
      why="dpkg-query isn't installed"
    else
      capture out dpkgq -W -f "$DPKG_PKG_STATUS"
      if [ "$CAP_RC" -ne 0 ]; then
        why="dpkg-query -W exited $CAP_RC${CAP_ERR:+: $CAP_ERR}"
      else
        while read -r pkg v; do
          if [ "${v:1:1}" = i ]; then scope_pkgs+=("$pkg"); fi
        done <<<"$out"
        if [ "${#scope_pkgs[@]}" -eq 0 ]; then
          why="dpkg-query -W listed no installed package"
        else
          capture out apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"} policy "${scope_pkgs[@]}"
          if [ "$CAP_RC" -ne 0 ]; then
            why="apt-cache policy over the installed packages exited $CAP_RC${CAP_ERR:+: $CAP_ERR}"
          fi
        fi
      fi
    fi
    if [ -z "$why" ]; then SCOPE_READ=1; fi
    if [ "$SCOPE_READ" -eq 1 ]; then
      pkg=""
      while IFS= read -r line; do
        case $line in
          [!\ ]*:)
            pkg=${line%:}
            pkg=${pkg%%:*}
            cand="" incand=0 ;;
          "  Candidate: "*) cand=${line#  Candidate: } ;;
          " *** "* | "     "[!\ ]*)
            v=${line:5}
            incand=0
            if [ "${v%% *}" = "$cand" ]; then incand=1; fi ;;
          "       "*)
            if [ "$incand" -eq 0 ] || [ -z "$pkg" ]; then continue; fi
            in_words "$pkg" "$pins" && continue
            v=${line#"${line%%[![:space:]]*}"}
            v=${v#* }
            case $v in *://*) ;; *) continue ;; esac
            host=${v#*://}
            host=${host%%/*}
            host=${host##*@}
            host=${host%%:*}
            for i in ${SCOPE_KEY[@]+"${!SCOPE_KEY[@]}"}; do
              if in_words "$host" "${SCOPE_SITES[$i]}" && ! in_words "$pkg" "${SCOPE_UNPINNED[$i]}"; then
                SCOPE_UNPINNED[i]="${SCOPE_UNPINNED[$i]}$pkg "
              fi
            done ;;
        esac
      done <<<"$out"
    else
      unjudged_all unpinned: "which installed packages a followed origin serves couldn't be read: $why"
      not_read "which installed packages a followed origin serves: $why"
    fi
  fi
  for i in ${SCOPE_KEY[@]+"${!SCOPE_KEY[@]}"}; do
    e=""
    jadds e origin "${SCOPE_KEY[$i]}"
    if [ -n "$POLICY_WHY" ]; then
      jadd e sites null
      jadd e priority null
      jadd e unpinned null
      jpush R_SCOPE "{$e}"
      continue
    fi
    json_list v "${SCOPE_SITES[$i]}"
    jadd e sites "$v"
    jaddn e priority "${SCOPE_PRIO[$i]}"
    if [ "$SCOPE_READ" = 1 ]; then
      json_list v "${SCOPE_UNPINNED[$i]}"
      jadd e unpinned "$v"
    elif [ -n "${SCOPE_SITES[$i]// /}" ]; then
      jadd e unpinned null
    else
      jadd e unpinned "[]"
    fi
    jpush R_SCOPE "{$e}"
  done
}

# The knob's owner for one component: the last owner line whose glob
# matches it. A binary's glob matches its path or its basename, an image's
# its repository:tag or every tag of its repository (#427), and a tree's its
# directory. Every line that matches is noted in OWNER_HIT, so a line that
# matches nothing is a knob finding (owner_lines).
OWNER_HIT="" OWNER_UNREAD=""
knob_owner() {  # <binary|image|tree> <name>: sets KO_OWNER and KO_LINE
  local _ko_r _ko_g
  local -a _ko_f=()
  KO_OWNER="" KO_LINE=""
  for _ko_r in ${KNOB_OWNER[@]+"${KNOB_OWNER[@]}"}; do
    IFS=$KNOB_US read -r -a _ko_f <<<"$_ko_r"
    case $1 in
      binary) _ko_g="${_ko_f[0]} */${_ko_f[0]}" ;;
      image) _ko_g="${_ko_f[0]} ${_ko_f[0]}:*" ;;
      *) _ko_g=${_ko_f[0]} ;;
    esac
    if glob_match "$2" "$_ko_g"; then
      KO_OWNER=${_ko_f[1]} KO_LINE=${_ko_f[2]}
      in_words "$KO_LINE" "$OWNER_HIT" || OWNER_HIT="$OWNER_HIT $KO_LINE"
    fi
  done
}

# An owner line that matches nothing the probe read does nothing, and says
# so nowhere: the component it named has moved or gone (#508, #427). It's a
# finding only when every reading it could match was taken.
owner_lines() {
  local r
  local -a of=()
  for r in ${KNOB_OWNER[@]+"${KNOB_OWNER[@]}"}; do
    IFS=$KNOB_US read -r -a of <<<"$r"
    in_words "${of[2]}" "$OWNER_HIT" && continue
    if [ -n "$OWNER_UNREAD" ]; then
      unjudged "owner:${of[0]}" "it matches nothing read, and $OWNER_UNREAD weren't read"
      not_read "the knob's owner line ${of[2]}: it matches nothing read, and ${OWNER_UNREAD} weren't read, so whether it names anything on this host is unknown"
    else
      finding knob "owner:${of[0]}" "" "knob line ${of[2]}: owner ${of[0]} matches nothing on this host, no binary under /usr/local/bin or ~/.local/bin, no container image and no unit's WorkingDirectory=, so it does nothing. What it named has moved or gone: correct the line, or remove it."
    fi
  done
}

# Outside apt: binaries under /usr/local/bin and ~/.local/bin, with any owner
# the knob names, and container images with their age and owner.
read_outside_apt() {
  local list="" path age mt e c=0 out line img ci=""
  for path in "$P_ROOT"/usr/local/bin/* "$P_ROOT"/home/*/.local/bin/* "$P_ROOT"/root/.local/bin/*; do
    [ -f "$path" ] || continue
    c=$((c + 1))
    # Past the first 100 too, so a line naming one is no finding.
    knob_owner binary "${path#"$P_ROOT"}"
    [ "$c" -le 100 ] || continue
    file_mtime mt "$path"
    age=""
    if [ -n "$mt" ]; then age=$(((P_NOW - mt) / 86400)); fi
    e=""
    jadds e path "${path#"$P_ROOT"}"
    jaddn e age_days "$age"
    jaddsn e owner "$KO_OWNER"
    jaddn e owner_line "$KO_LINE"
    jpush list "{$e}"
  done
  if docker_running; then
    capture out docker_cmd images --format '{{.Repository}}:{{.Tag}}|{{.CreatedSince}}'
    if [ "$CAP_RC" -eq 0 ]; then
      while IFS= read -r line; do
        [ -n "$line" ] || continue
        img=""
        jadds img image "${line%%|*}"
        jadds img created "${line#*|}"
        knob_owner image "${line%%|*}"
        jaddsn img owner "$KO_OWNER"
        jaddn img owner_line "$KO_LINE"
        jpush ci "{$img}"
      done <<<"$out"
      ci="[$ci]"
    fi
  elif live_cmd docker; then
    if docker_socket_listens; then
      not_read "container images: docker.service isn't running, and asking would start it through docker.socket"
    else
      not_read "container images: docker.service isn't running"
    fi
  fi
  # No docker on a running host has no images. Otherwise unread images
  # could hold one an owner line names.
  if [ -z "$ci" ] && { [ "$P_LIVE" -ne 1 ] || have docker; }; then
    OWNER_UNREAD="${OWNER_UNREAD:+$OWNER_UNREAD and }container images"
  fi
  R_OUTSIDE=""
  jadd R_OUTSIDE binaries "[$list]"
  jaddn R_OUTSIDE binaries_count "$c"
  jadd R_OUTSIDE container_images "${ci:-null}"
}

# Tailscale updates itself when its own auto-update is on (tailscale set
# --auto-update): outside any window, an upgrade drops the host's tailnet
# path, and anything that reaches the host over it. tailscale debug prefs
# reads it, no root needed (the socket is 0666): AutoUpdate.Apply is true,
# false, or null when nothing ever set it on the node, as on a daemon that
# never logged in (noble, 2026-10-03). The node's own false doesn't hold:
# on co-replicator, tailscaled logged "using tailnet default auto-update
# setting: true" at a later boot and set Apply true again (2026-10-06,
# #357). So --post-boot reads it again.
TS_APPLY=""
read_tailscale() {
  local out re v=""
  R_TAILSCALE=null TS_APPLY=""
  installed tailscale || return 0
  R_TAILSCALE=""
  if [ "$P_LIVE" -ne 1 ] || ! have tailscale; then
    unjudged tailscale:auto-update "tailscale debug prefs needs a running system with the CLI"
    not_read "Tailscale's auto-update: tailscale debug prefs needs a running system with the CLI"
    jadd R_TAILSCALE auto_update null
    R_TAILSCALE="{$R_TAILSCALE}"
    return 0
  fi
  capture out tailscale version
  jaddsn R_TAILSCALE version "${out%%$'\n'*}"
  # That's the CLI's. The daemon keeps running the old binary until it
  # restarts, and only --daemon reads it: plain tailscale version printed
  # 1.102.4 over a 1.102.2 tailscaled (noble, 2026-10-04). daemonLong is
  # <major.minor.patch>-t<commit>-g<commit>; without a daemon it exits 1.
  v=""
  capture out tailscale version --daemon --json
  re='"daemonLong": *"([0-9][^"-]*)'
  if [ "$CAP_RC" -eq 0 ] && [[ $out =~ $re ]]; then v=${BASH_REMATCH[1]}; fi
  jaddsn R_TAILSCALE daemon_version "$v"
  v=""
  capture out tailscale debug prefs
  re='"AutoUpdate": *\{[^}]*"Apply": *(true|false|null)'
  if [ "$CAP_RC" -eq 0 ] && [[ $out =~ $re ]]; then
    v=${BASH_REMATCH[1]}
    TS_APPLY=$v
    jadd R_TAILSCALE auto_update "$v"
  else
    unjudged tailscale:auto-update "tailscale debug prefs couldn't be read (${CAP_ERR:-exit $CAP_RC})"
    not_read "Tailscale's auto-update: tailscale debug prefs couldn't be read (${CAP_ERR:-exit $CAP_RC}); is tailscaled running?"
    jadd R_TAILSCALE auto_update null
  fi
  R_TAILSCALE="{$R_TAILSCALE}"
}

# The last run, from local facts only (#592): never the knob's records, so
# a probe needs no gh and no network. Every run directory,
# /var/backups/patching-hosts-<UTC>, is a run (CR 1979-1983). Its name says
# when it was made, which on a datastore host is the recovery point's start,
# before the window, so it's dated by the bulk's line in its steps, which
# apply.sh writes when the bulk step ends, with its start; else by the fire
# time reboot-chain.sh records in reboot-chain.unit; else, emptied by its
# retention, unreadable or abandoned, by its name. The period floor below
# absorbs a recovery point taken before its window. A directory is an
# attempt, so this reads the last attempt, not the last success: a failed or
# abandoned one resets the count, only windows after it count, and its own
# record is where the failure shows (CR 1984). A run that left no bulk
# record, one with nothing pending or one done by hand, writes the marker
# (run.md). The daily report writes its own marker when its reading is
# quiet (#749, report.md): nothing pending a lane takes and no reboot due,
# under scheduled. Its own file, in the report unit's StateDirectory=, so
# that unit never writes /var/backups, and last_run_from tells it from a
# run. The newest of them all is the last run.
RUN_MARKER=/var/backups/patching-hosts-last-reading
QUIET_MARKER=/var/lib/patching-hosts-report/quiet-reading
# A stamp further past the probe's clock than this is a clock or a typo,
# never the last run (CR 1960); one within it is taken as now.
RUN_CLOCK_SLACK_S=3600
stamp_epoch() {  # <var> <YYYYMMDDTHHMMSSZ>: VAR := its seconds since 1970, or empty when it isn't one
  local _se_v=$1 _se_y _se_mo _se_d _se_h _se_mi _se_s _se_day
  local re='^([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z$'
  printf -v "$_se_v" '%s' ""
  [[ $2 =~ $re ]] || return 0
  _se_y=${BASH_REMATCH[1]} _se_mo=${BASH_REMATCH[2]} _se_d=${BASH_REMATCH[3]}
  _se_h=$((10#${BASH_REMATCH[4]})) _se_mi=$((10#${BASH_REMATCH[5]})) _se_s=$((10#${BASH_REMATCH[6]}))
  _knob_is_day "$_se_y-$_se_mo-$_se_d" || return 0
  if [ "$_se_h" -gt 23 ] || [ "$_se_mi" -gt 59 ] || [ "$_se_s" -gt 59 ]; then return 0; fi
  knob_epoch_day _se_day "$_se_y-$_se_mo-$_se_d"
  printf -v "$_se_v" '%s' "$((_se_day * 86400 + _se_h * 3600 + _se_mi * 60 + _se_s))"
}

# When the run in one directory took place: RUN_AT, and RUN_BY, what said
# so: bulk, chain or name. Only a bulk line says when a bulk started.
run_at() {  # <directory> <the epoch its name says>
  local _ra_o _ra_s _ra_r _ra_at _ra_rest _ra_u
  RUN_AT="" RUN_BY=bulk
  capture _ra_o as_reader cat -- "$1/steps"
  if [ "$CAP_RC" -eq 0 ]; then
    while read -r _ra_s _ra_r _ra_at _ra_rest; do
      if [ "$_ra_s" = bulk ] && [[ $_ra_at =~ ^[0-9]+$ ]]; then RUN_AT=$_ra_at; fi
    done <<<"$_ra_o"
  fi
  if [ -z "$RUN_AT" ]; then
    RUN_BY=chain
    capture _ra_o as_reader cat -- "$1/reboot-chain.unit"
    if [ "$CAP_RC" -eq 0 ]; then
      read -r _ra_u _ra_at <<<"$_ra_o" || true
      stamp_epoch RUN_AT "${_ra_at//[-:]/}"
    fi
  fi
  if [ -z "$RUN_AT" ]; then RUN_AT=$2 RUN_BY=name; fi
}

# One KNOB_WINDOW record, decoded for the cadence checks: WF_WD, its
# weekday, 0 on a Monday; WF_WS, the seconds into the day it opens; WF_LEN,
# how long it stays open, a day more for a range that wraps past midnight;
# WF_WEEK, its #N or empty; WF_DATE, a dated line's date or empty; WF_TEXT,
# the line as the knob reads it (Sun#2 08:00-12:00).
window_fields() {  # <record>
  local -a _wf=()
  IFS=$KNOB_US read -r -a _wf <<<"$1"
  WF_WS=$((10#${_wf[1]%%:*} * 3600 + 10#${_wf[1]##*:} * 60))
  WF_LEN=$((10#${_wf[2]%%:*} * 3600 + 10#${_wf[2]##*:} * 60 - WF_WS))
  [ "${_wf[3]}" -eq 0 ] || WF_LEN=$((WF_LEN + 86400))
  case ${_wf[0]} in Mon) WF_WD=0 ;; Tue) WF_WD=1 ;; Wed) WF_WD=2 ;; Thu) WF_WD=3 ;; Fri) WF_WD=4 ;; Sat) WF_WD=5 ;; *) WF_WD=6 ;; esac
  WF_WEEK=${_wf[5]} WF_DATE=${_wf[6]}
  WF_TEXT="${_wf[0]}${WF_WEEK:+#$WF_WEEK} ${_wf[1]}-${_wf[2]}"
}

# Whether a day is in a #N window's week of the month: the 1st to the 7th
# is #1. A window with no #N takes every week.
in_window_week() {  # <days since 1970-01-01>
  local _md
  [ -n "$WF_WEEK" ] || return 0
  knob_mday _md "$1"
  [ $(((_md - 1) / 7 + 1)) -eq "$WF_WEEK" ]
}

# Whether an instant falls inside a weekday or #N window line: one opening
# on its day or the day before, for a range that wraps past midnight, in
# the week of the month the range starts in. A dated line isn't asked.
in_recurring_window() {  # <epoch>: returns 0 when inside one
  local r d os
  for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
    window_fields "$r"
    [ -z "$WF_DATE" ] || continue
    for d in $(($1 / 86400)) $(($1 / 86400 - 1)); do
      [ $(((d + 3) % 7)) -eq "$WF_WD" ] || continue
      os=$((d * 86400 + WF_WS))
      if [ "$1" -lt "$os" ] || [ "$1" -ge $((os + WF_LEN)) ]; then continue; fi
      in_window_week "$d" || continue
      return 0
    done
  done
  return 1
}

# The weekday or #N window open at an instant (#625): OW_OPEN and OW_CLOSE,
# the epochs it opened and closes, or empty outside every one. OW_DUE is 1
# when a run is due in it: it opens past window_lo's bound, as a closed one
# must to count toward cadence:overdue, so a run inside a period's floor
# leaves the windows after it not due (CR 4217). Of several open at once,
# the first a run is due in, else the first: no run since then is one
# window owed.
open_window() {  # <epoch> <last real run, or empty> <last quiet reading, or empty>
  local r d os due_os="" due_oe="" any_os="" any_oe=""
  OW_OPEN="" OW_CLOSE="" OW_DUE=0
  for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
    window_fields "$r"
    [ -z "$WF_DATE" ] || continue
    window_lo "$2" "$3"
    for d in $(($1 / 86400)) $(($1 / 86400 - 1)); do
      [ $(((d + 3) % 7)) -eq "$WF_WD" ] || continue
      os=$((d * 86400 + WF_WS))
      if [ "$1" -lt "$os" ] || [ "$1" -ge $((os + WF_LEN)) ]; then continue; fi
      in_window_week "$d" || continue
      if [ -z "$any_os" ] || [ "$os" -lt "$any_os" ]; then any_os=$os any_oe=$((os + WF_LEN)); fi
      if [ -z "$WF_LO" ] || [ "$os" -gt "$WF_LO" ]; then
        if [ -z "$due_os" ] || [ "$os" -lt "$due_os" ]; then due_os=$os due_oe=$((os + WF_LEN)); fi
      fi
    done
  done
  if [ -n "$due_os" ]; then
    OW_OPEN=$due_os OW_CLOSE=$due_oe OW_DUE=1
  else
    OW_OPEN=$any_os OW_CLOSE=$any_oe
  fi
}

# The newest weekday or #N window that has closed by an instant (CR 4216):
# LC_OPEN, the epoch it opened, or empty. The patch-due check keys what a
# reading settled on it, so each window that closes is read once, a no-run
# host's included. A #5 window can skip months, so it looks back 26 weeks.
last_closed_window() {  # <epoch>
  local r d n
  LC_OPEN=""
  for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
    window_fields "$r"
    [ -z "$WF_DATE" ] || continue
    d=$(($1 / 86400))
    d=$((d - ((d + 3) % 7 - WF_WD + 7) % 7))
    n=0
    while [ "$n" -lt 27 ]; do
      n=$((n + 1))
      if [ $((d * 86400 + WF_WS + WF_LEN)) -le "$1" ] && in_window_week "$d"; then
        if [ -z "$LC_OPEN" ] || [ $((d * 86400 + WF_WS)) -gt "$LC_OPEN" ]; then LC_OPEN=$((d * 86400 + WF_WS)); fi
        break
      fi
      d=$((d - 7))
    done
  done
}

# A window's period floor and the bound it must open past to count: WF_FLOOR
# and WF_LO, from the window_fields just read. It counts once it opens a
# floor past the last run, and past the last quiet reading, which shows
# nothing was owed until then but is no run: daily, it would push every
# miss a period out (CR 4014). WF_LO is empty with neither on record.
window_lo() {  # <last real run, or empty> <last quiet reading, or empty>
  WF_FLOOR=$CADENCE_WEEK_S
  if [ "$KNOB_CADENCE" = monthly ]; then
    WF_FLOOR=$CADENCE_MONTH_S
    [ -z "$WF_WEEK" ] || WF_FLOOR=$CADENCE_MONTH_WEEK_S
  fi
  WF_LO=""
  [ -z "$1" ] || WF_LO=$(($1 + WF_FLOOR))
  if [ -n "$2" ] && { [ -z "$WF_LO" ] || [ "$2" -gt "$WF_LO" ]; }; then WF_LO=$2; fi
}

# A scheduled host's weekday and #N windows that closed since its last run.
# A dated window is a one-off, and missing it isn't overdue. A host's window
# lines are alternatives, when a run may happen, so a window counts only
# once it opens most of a period after the last run (CR 1957): under weekly,
# more than 6 days after; under monthly, a #N window more than 21 days
# after, and a plain weekday window, one of a month's several, more than 31.
# automatic has no window to miss.
CADENCE_WEEK_S=$((6 * 86400)) CADENCE_MONTH_WEEK_S=$((21 * 86400)) CADENCE_MONTH_S=$((31 * 86400))
R_CADENCE=""
# What --cadence-facts writes (#625), set by read_cadence: the JSON's values
# as text, empty for null, and what only the facts carry.
CF_LAST="" CF_FROM="" CF_PERIODS="" CF_MISSED="" CF_FIRST="" CF_OPENED="" CF_CLOSES=""
CF_WINDOWS="" CF_DUE=0 CF_WHY="" CF_NOT_READ=0 CF_LAST_CLOSED="" CF_OWED="" CF_NEWER=""
# A reboot a standing line deferred (#627, defer-reboot) is owed from the
# oldest run that deferred one since the host last booted: apply.sh writes
# reboot-deferred in that run's directory. The cadence counts windows from
# there, not from the newest run, so a standing bulk each week doesn't hide
# a reboot owed past a period. A boot time that can't be read settles
# nothing: the deferral stands. Sets OWED, its epoch, or empty.
OWED=""
reboot_owed() {  # <deferring runs' epochs, space-separated>
  local _ro_b="" _ro_l _ro_e
  OWED=""
  [ -n "$1" ] || return 0
  if [ -r "$P_ROOT/proc/stat" ]; then
    while IFS= read -r _ro_l; do
      case $_ro_l in "btime "*) _ro_b=${_ro_l#btime } ;; esac
    done <"$P_ROOT/proc/stat"
  fi
  if ! is_int "$_ro_b"; then
    _ro_b=""
    not_read "the boot time (/proc/stat btime): whether the host booted since a run whose standing line deferred its reboot can't be read, so the reboot is taken as owed"
  fi
  for _ro_e in $1; do
    [ -z "$_ro_b" ] || [ "$_ro_e" -gt "$_ro_b" ] || continue
    if [ -z "$OWED" ] || [ "$_ro_e" -lt "$OWED" ]; then OWED=$_ro_e; fi
  done
}

# A run directory is the run's record, so one deleted whole, with its
# recovery point, leaves last_run an older run and the count too long (#829):
# co-index read 7 weeks missed with two runs in between, both in dpkg.log.
# So an overdue reading names the newest day dpkg.log holds an upgrade on,
# where that's after the last run. It never changes the count: an upgrade by
# hand is logged the same. A run is dated by its bulk's start, and its held
# steps and reboot follow within the day, so a batch counts as newer only
# past RUN_SPAN_S. Rotated logs are read newest first, up to the first that
# holds an upgrade. dpkg logs local time, read at the offset of now: an hour
# out across a DST change, which the span absorbs.
RUN_SPAN_S=86400
NU_ON="" NU_N="" NU_LOG="" NU_WHY=""
newer_upgrades() {  # <the last run's epoch>: NU_ON, its day; NU_N, how many packages; NU_LOG; all empty for none. NU_WHY, where a log couldn't be read
  local _nu_i _nu_f _nu_o _nu_d="" _nu_t="" _nu_n="" _nu_e _nu_z _nu_seen=0
  NU_ON="" NU_N="" NU_LOG="" NU_WHY=""
  for ((_nu_i = 0; _nu_i <= 24; _nu_i++)); do
    _nu_f=/var/log/dpkg.log
    [ "$_nu_i" -eq 0 ] || _nu_f=$_nu_f.$_nu_i
    if [ -f "$P_ROOT$_nu_f" ]; then
      capture _nu_o as_reader cat -- "$P_ROOT$_nu_f"
    elif [ -f "$P_ROOT$_nu_f.gz" ]; then
      _nu_f=$_nu_f.gz
      capture _nu_o as_reader gzip -dc -- "$P_ROOT$_nu_f"
    else
      continue
    fi
    _nu_seen=1
    if [ "$CAP_RC" -ne 0 ]; then
      NU_WHY="$_nu_f couldn't be read (${CAP_ERR:-exit $CAP_RC})"
      return 0
    fi
    # "2026-11-13 06:10:02 upgrade libc6:amd64 <old> <new>"
    read -r _nu_d _nu_t _nu_n < <(awk '$3 == "upgrade" { if ($1 != d) { d = $1; n = 0 } n++; t = $2 }
      END { print d, t, n }' <<<"$_nu_o") || true
    [ -z "$_nu_n" ] || break
  done
  if [ "$_nu_seen" -eq 0 ]; then
    NU_WHY="there's no /var/log/dpkg.log"
    return 0
  fi
  [ -n "$_nu_n" ] || return 0
  stamp_epoch _nu_e "${_nu_d//-/}T${_nu_t//:/}Z"
  _nu_z=$(date +%z 2>/dev/null) || _nu_z=""
  if [ -z "$_nu_e" ] || ! [[ $_nu_z =~ ^([+-])([0-9]{2})([0-9]{2})$ ]]; then
    NU_WHY="$_nu_f's newest upgrade, $_nu_d $_nu_t, couldn't be dated"
    return 0
  fi
  _nu_z=$((10#${BASH_REMATCH[2]} * 3600 + 10#${BASH_REMATCH[3]} * 60))
  if [ "${BASH_REMATCH[1]}" = - ]; then _nu_z=$((-_nu_z)); fi
  _nu_e=$((_nu_e - _nu_z))
  if [ "$_nu_e" -le $(($1 + RUN_SPAN_S)) ] || [ "$_nu_e" -gt $((P_NOW + RUN_CLOCK_SLACK_S)) ]; then return 0; fi
  NU_ON=$_nu_d NU_N=$_nu_n NU_LOG=$_nu_f
}

read_cadence() {
  local t e last="" from="" m="" r d os oe missed="" first="" why="" recurring=0 iso nu="" nuj=""
  local nr0=$NOT_READ_N
  local real="" quiet="" lo deferred=""
  local periods="" prev pfloor unit wl="" b1="" b2="" by1="" by2=""
  local -a f=() opens=() attempts=()
  for t in "$P_ROOT"/var/backups/patching-hosts-2*; do
    [ -d "$t" ] || continue
    stamp_epoch e "${t##*/patching-hosts-}"
    [ -n "$e" ] || continue
    run_at "$t" "$e"
    if [ "$RUN_AT" -gt $((P_NOW + RUN_CLOCK_SLACK_S)) ]; then
      iso_utc iso "$RUN_AT"
      not_read "the run in ${t#"$P_ROOT"}: it's dated $iso, past the probe's clock, so it isn't counted"
      continue
    fi
    [ "$RUN_AT" -le "$P_NOW" ] || RUN_AT=$P_NOW
    if as_reader test -e "$t/reboot-deferred" 2>/dev/null; then deferred="$deferred $RUN_AT"; fi
    attempts+=("$RUN_AT $RUN_BY")
    if [ -z "$last" ] || [ "$RUN_AT" -gt "$last" ]; then last=$RUN_AT from=${t#"$P_ROOT"}; fi
    if [ -z "$real" ] || [ "$RUN_AT" -gt "$real" ]; then real=$RUN_AT; fi
  done
  for t in "$RUN_MARKER" "$QUIET_MARKER"; do
    [ -e "$P_ROOT$t" ] || continue
    capture m as_reader head -n 1 -- "$P_ROOT$t"
    trim m "$m"
    stamp_epoch e "$m"
    if [ "$CAP_RC" -ne 0 ]; then
      not_read "the run marker $t: it couldn't be read, so it isn't counted"
    elif [ -z "$e" ]; then
      not_read "the run marker $t: its first line isn't a UTC stamp, YYYYMMDDTHHMMSSZ, so it isn't counted"
    elif [ "$e" -gt $((P_NOW + RUN_CLOCK_SLACK_S)) ]; then
      not_read "the run marker $t: it's dated $m, past the probe's clock, so it isn't counted"
    else
      [ "$e" -le "$P_NOW" ] || e=$P_NOW
      if [ -z "$last" ] || [ "$e" -gt "$last" ]; then last=$e from=$t; fi
      if [ "$t" = "$QUIET_MARKER" ]; then
        quiet=$e
      elif [ -z "$real" ] || [ "$e" -gt "$real" ]; then
        real=$e
      fi
    fi
  done
  for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    if [ -z "${f[6]}" ]; then recurring=1; fi
  done
  reboot_owed "$deferred"
  # The windows count from the owed reboot's run, when it's older.
  if [ -n "$OWED" ] && { [ -z "$real" ] || [ "$OWED" -lt "$real" ]; }; then real=$OWED; fi
  if [ "$KNOB_POSTURE" != scheduled ]; then
    why="posture $KNOB_POSTURE: the apt timers patch daily, and there's no window to miss"
  elif [ "$recurring" -eq 0 ]; then
    why="no weekday or #N window says when a run is due, and a dated window is a one-off"
  elif [ -z "$last" ]; then
    why="no run on record"
    finding unknown cadence:no-run "" "No run is on record: no /var/backups/patching-hosts-<UTC> directory and no $RUN_MARKER or $QUIET_MARKER marker, so whether a $KNOB_CADENCE window was missed can't be read. A retention sweep that removed every run directory reads the same. Read the last run in the host's records; the next run records one again, and so does one with nothing pending, which writes the marker (run.md), or the daily report's quiet reading (report.md)."
  else
    missed=0
    for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
      window_fields "$r"
      [ -z "$WF_DATE" ] || continue
      window_lo "$real" "$quiet"
      lo=$WF_LO
      # The first such weekday on or after that day: 1970-01-01 was a
      # Thursday, so (day + 3) % 7 is 0 on a Monday.
      d=$((lo / 86400))
      d=$((d + (WF_WD - (d + 3) % 7 + 7) % 7))
      while os=$((d * 86400 + WF_WS)) && [ "$os" -le "$P_NOW" ]; do
        oe=$((os + WF_LEN))
        d=$((d + 7))
        if [ "$os" -le "$lo" ] || [ "$oe" -gt "$P_NOW" ]; then continue; fi
        in_window_week "$((os / 86400))" || continue
        missed=$((missed + 1))
        opens+=("$os")
        if [ -z "$first" ] || [ "$os" -lt "$first" ]; then first=$os; fi
      done
    done
    # The periods missed (CR 1973): windows are alternatives, so seven daily
    # windows in a week are one week. A window opening more than a period's
    # floor after the last one counted starts the next period.
    periods=0 prev=""
    pfloor=$CADENCE_WEEK_S
    [ "$KNOB_CADENCE" != monthly ] || pfloor=$CADENCE_MONTH_WEEK_S
    if [ "${#opens[@]}" -gt 0 ]; then
      while read -r os; do
        if [ -z "$prev" ] || [ "$os" -gt $((prev + pfloor)) ]; then periods=$((periods + 1)) prev=$os; fi
      done < <(printf '%s\n' "${opens[@]}" | sort -n)
    fi
  fi
  R_CADENCE=""
  jadds R_CADENCE cadence "$KNOB_CADENCE"
  iso_utc iso "$last"
  jaddsn R_CADENCE last_run "$iso"
  jaddsn R_CADENCE last_run_from "$from"
  iso_utc iso "$OWED"
  jaddsn R_CADENCE reboot_owed_since "$iso"
  CF_OWED=$iso
  jaddn R_CADENCE periods_missed "$periods"
  jaddn R_CADENCE windows_missed "$missed"
  iso_utc iso "$first"
  jaddsn R_CADENCE first_missed "$iso"
  NU_ON="" NU_N="" NU_LOG="" NU_WHY=""
  if is_int "$periods" && [ "$periods" -gt 0 ]; then newer_upgrades "$last"; fi
  CF_NEWER=""
  if [ -n "$NU_ON" ]; then
    CF_NEWER="$NU_ON $NU_N $NU_LOG"
    jadds nuj on "$NU_ON"
    jaddn nuj packages "$NU_N"
    jadds nuj log "$NU_LOG"
    jadd R_CADENCE newer_upgrades "{$nuj}"
    t=s
    [ "$NU_N" -ne 1 ] || t=""
    nu=" But $NU_LOG holds $NU_N package$t upgraded on $NU_ON, after that run: the directory of a run since may have been deleted whole, or they were upgraded by hand, so this count may be too long. Read the host's records before acting on it."
  else
    jadd R_CADENCE newer_upgrades null
  fi
  jaddsn R_CADENCE unchecked_why "$why"
  # The window open now (#625): a scheduled host's weekday or #N line, so the
  # patch-due check can say a run is due while it's open.
  OW_OPEN="" OW_CLOSE="" OW_DUE=0 LC_OPEN=""
  if [ "$KNOB_POSTURE" = scheduled ] && [ "$recurring" -eq 1 ]; then
    open_window "$P_NOW" "$real" "$quiet"
    last_closed_window "$P_NOW"
  fi
  iso_utc iso "$OW_OPEN"
  jaddsn R_CADENCE window_opened "$iso"
  CF_OPENED=$iso
  iso_utc iso "$OW_CLOSE"
  jaddsn R_CADENCE window_closes "$iso"
  CF_CLOSES=$iso
  CF_DUE=$OW_DUE
  iso_utc CF_LAST_CLOSED "$LC_OPEN"
  iso_utc CF_LAST "$last"
  iso_utc CF_FIRST "$first"
  CF_FROM=$from CF_PERIODS=$periods CF_MISSED=$missed CF_WHY=$why CF_WINDOWS=""
  for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
    window_fields "$r"
    [ -z "$WF_DATE" ] || continue
    CF_WINDOWS="${CF_WINDOWS:+$CF_WINDOWS, }$WF_TEXT"
  done
  if is_int "$periods" && [ "$periods" -gt 0 ]; then
    local s=s ws_=s lr fm
    unit=week
    [ "$KNOB_CADENCE" != monthly ] || unit=month
    [ "$periods" -ne 1 ] || s=""
    [ "$missed" -ne 1 ] || ws_=""
    iso_utc lr "$last"
    iso_utc fm "$first"
    if [ -n "$OWED" ]; then
      iso_utc iso "$OWED"
      finding deviation cadence:overdue cadence:overdue "A reboot a standing line deferred (defer-reboot) has been owed since $iso, and the host hasn't booted since: $periods $unit$s of this $KNOB_CADENCE host went by with it owed, $missed window$ws_ closed since, the first $fm, though the last run was $lr ($from) (knob.md, standing). Take the reboot in a plan or the owner's session: reboot-chain.sh without --standing.$nu"
    else
      finding deviation cadence:overdue cadence:overdue "No run or attempt since $lr ($from): $periods $unit$s of this $KNOB_CADENCE host went by with none, $missed window$ws_ closed since, the first $fm (knob.md). A scheduled host is patched only when someone starts its run: run it in the next window, or declare a freeze the owner chose as exception cadence:overdue <review-by> <reason>. A run that left no bulk record, one that found nothing pending or one done by hand, counts only once it writes the marker $RUN_MARKER (run.md, A run with nothing pending); a quiet week reads as one where the daily report runs, which writes $QUIET_MARKER (report.md).$nu"
    fi
  fi
  # Runs that drift off their window (#708): cadence:overdue counts periods,
  # so a host whose catch-ups keep running the day after its window reads on
  # time. The newest two run directories must both be dated by their bulk
  # lines, and both bulks must have started outside every weekday and #N
  # line. A chain's fire time or a directory's name dates an attempt, not a
  # bulk's start, so it stops the check. The marker isn't asked: a run with
  # nothing pending needs no window (run.md, CR 2848). A dated line is a
  # one-off, and never puts a run in its window. Window lines are today's,
  # so runs in a window since moved read off it.
  if [ -n "$periods" ] && [ "${#attempts[@]}" -ge 2 ]; then
    { read -r b1 by1 && read -r b2 by2; } < <(printf '%s\n' "${attempts[@]}" | sort -rn) || true
    if [ "$by1" = bulk ] && [ "$by2" = bulk ] && ! in_recurring_window "$b1" && ! in_recurring_window "$b2"; then
      for r in ${KNOB_WINDOW[@]+"${KNOB_WINDOW[@]}"}; do
        window_fields "$r"
        [ -z "$WF_DATE" ] || continue
        wl="${wl:+$wl, }$WF_TEXT"
      done
      iso_utc b1 "$b1"
      iso_utc b2 "$b2"
      finding deviation cadence:off-window cadence:off-window "The newest two run directories' bulks started outside every weekday and #N window ($wl): $b2 and $b1. On cadence or not, the runs have left the window, and cadence:overdue doesn't say so, since it counts periods (knob.md). Move the window line to when the runs happen, or run in it; a dated window doesn't count. Catch-ups in dated windows read off-window too: their cause is the missed $KNOB_CADENCE run, which cadence:overdue reports, and a run in the window settles both. An owner's choice to run elsewhere for a while is exception cadence:off-window <review-by> <reason>."
    fi
  fi
  CF_NOT_READ=$((NOT_READ_N - nr0))
  # After the count: no run record, so it can't clear a miss (CR 4219).
  [ -z "$NU_WHY" ] || not_read "whether packages were upgraded after the last run on record: $NU_WHY, so a run whose directory was deleted whole can't be told from none (#829)"
}

read_updates() {
  local o=""
  read_units
  read_periodic
  read_needrestart
  read_sources
  read_origins
  read_scope
  read_outside_apt
  read_tailscale
  read_cadence
  jadd o units "[$R_UNITS]"
  jadd o periodic "{$R_PERIODIC}"
  jaddb o apt_config_read "$APT_CONFIG_OK"
  jadd o unattended_upgrades "{$R_UU}"
  jadd o needrestart "{$R_NR}"
  jadd o sources "[$R_SOURCES]"
  # Unread, the origins are unknown, never none: a third-party one would
  # go without its policy finding.
  if [ -n "$POLICY_WHY" ]; then
    jadd o origins null
    unjudged_all origin: "$POLICY_WHY"
    unjudged_all unscoped: "$POLICY_WHY"
    unjudged_all unpinned: "$POLICY_WHY"
    not_read "apt's origins, and whether each third-party one has a policy: $POLICY_WHY"
  else
    jadd o origins "[$R_ORIGINS]"
  fi
  jadd o origin_scope "[$R_SCOPE]"
  jadd o outside_apt "{$R_OUTSIDE}"
  jadd o tailscale "$R_TAILSCALE"
  jadd o cadence "{$R_CADENCE}"
  R_UPD=$o
}

evaluate_posture() {
  local u st p=$KNOB_POSTURE key val files t os site r found i pk
  local -a of=()
  for u in apt-daily.timer apt-daily-upgrade.timer; do
    state_of st "$u"
    if [ "$p" = automatic ]; then
      case $st in
        enabled | enabled-runtime) ;;
        *) finding deviation "timer:$u" "timer:$u" "$u is $st; the automatic posture needs it enabled (policy.md)." ;;
      esac
    else
      case $st in
        masked | masked-runtime | not-found) ;;
        *) finding deviation "timer:$u" "timer:$u" "$u is $st; the scheduled posture keeps it masked, so nothing patches the host outside its window (policy.md)." ;;
      esac
    fi
  done
  if [ "$p" = automatic ]; then
    if [ "$APT_CONFIG_OK" -ne 1 ]; then
      unjudged_all periodic: "apt-config couldn't be run"
      unjudged_all uu: "apt-config couldn't be run"
      unjudged package:unattended-upgrades "apt-config couldn't be run, and it's asked first"
      finding unknown periodic:unread periodic:unread "apt-config couldn't be run, so the effective APT::Periodic values are unknown."
    else
      for key in Enable Update-Package-Lists Unattended-Upgrade; do
        case $key in
          Enable) val=$PERIODIC_E ;;
          Update-Package-Lists) val=$PERIODIC_U ;;
          *) val=$PERIODIC_UU ;;
        esac
        set_in files "Periodic::${key}[[:space:]]"
        if [ -z "$val" ]; then
          finding unknown "periodic:$key" "periodic:$key" "APT::Periodic::$key is set nowhere. apt.systemd.daily has a default, but the probe reports only what's set: declare it."
        elif [ "$key" = Enable ] && [ "$val" != 1 ]; then
          finding deviation "periodic:$key" "periodic:$key" "APT::Periodic::Enable is \"$val\" (${SET_IN_PLAIN:-set in no file the probe could read}), which makes the timers no-ops. Set \"1\" in a file sorting after it (policy.md)."
        elif [ "$key" != Enable ] && { ! is_int "$val" || [ "$val" -lt 1 ]; }; then
          finding deviation "periodic:$key" "periodic:$key" "APT::Periodic::$key is \"$val\" (${SET_IN_PLAIN:-set in no file the probe could read}); the automatic posture needs 1 or more."
        fi
      done
      if [ "$UU_INSTALLED" -ne 1 ]; then
        finding deviation package:unattended-upgrades package:unattended-upgrades "unattended-upgrades isn't installed; the automatic posture runs it daily."
      elif [ "$UU_ORIGINS_N" -eq 0 ]; then
        finding unknown uu:origins uu:origins "No Unattended-Upgrade::Allowed-Origins or Origins-Pattern entry is set, so what the daily run would take is unknown."
      elif [ -n "$UU_WIDE" ]; then
        finding deviation uu:origins uu:origins "unattended-upgrades takes more than -security: $UU_WIDE. The automatic posture is security-only; the rest belongs to the maintenance lane (policy.md)."
      fi
      if [ -z "$UU_REBOOT" ]; then
        finding unknown uu:automatic-reboot uu:automatic-reboot "Unattended-Upgrade::Automatic-Reboot is set nowhere. Its built-in default is false, but the probe reports only what's set: declare \"false\"."
      elif [ "$UU_REBOOT" = true ] || [ "$UU_REBOOT" = 1 ]; then
        finding deviation uu:automatic-reboot uu:automatic-reboot "Unattended-Upgrade::Automatic-Reboot is \"$UU_REBOOT\"; the posture never reboots automatically."
      fi
    fi
  fi
  # The drop-in belongs to both postures: every run relies on the hook
  # restarting nothing.
  if [ "$NR_INSTALLED" -eq 1 ]; then
    if [ -z "$NR_RESTART" ]; then
      finding deviation needrestart:restart needrestart:restart "No file sets \$nrconf{restart}, so needrestart's apt hook runs in Ubuntu mode and restarts services itself. Install the drop-in (run.md section 1)."
    elif [ "$NR_RESTART" != l ]; then
      finding deviation needrestart:restart needrestart:restart "\$nrconf{restart} is '$NR_RESTART'; both postures need 'l', so the hook lists restarts rather than performing them (run.md section 1)."
    elif [ "$NR_PROOF" = ubuntu-mode ]; then
      finding deviation needrestart:restart needrestart:restart "A file sets \$nrconf{restart} to 'l', but needrestart ran without \"Disabling Ubuntu mode\": the file doesn't load (run.md section 1)."
    elif [ "$NR_PROOF" = unknown ]; then
      unjudged needrestart:restart "needrestart didn't answer, so whether it loads the drop-in is unknown"
    fi
  fi
  # Each third-party origin needs a policy for the maintenance lane.
  for t in ${THIRD_PARTY[@]+"${THIRD_PARTY[@]}"}; do
    os=${t%%|*} site=${t#*|}
    found=0
    for r in ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}; do
      IFS=$KNOB_US read -r -a of <<<"$r"
      if [ "${of[0]}" = "$os" ] || [ "${of[0]}" = "$site" ]; then found=1; fi
    done
    if [ "$found" -eq 0 ]; then
      finding knob "origin:${os//_/ }" "" "The third-party origin ${os//_/ } ($site) has no policy: add origin $os follow, pin <version> or hold <reason> (knob.md). The maintenance lane takes nothing from it until then."
    fi
  done
  # Each followed origin is scoped to the packages it was added for.
  for i in ${SCOPE_KEY[@]+"${!SCOPE_KEY[@]}"}; do
    key=${SCOPE_KEY[$i]}
    if is_int "${SCOPE_PRIO[$i]}" && [ "${SCOPE_PRIO[$i]}" -ge 500 ]; then
      finding deviation "unscoped:$key" "unscoped:$key" "The followed origin $key is at apt priority ${SCOPE_PRIO[$i]}, at least Ubuntu's 500, so a package it serves under a name this host already has, at a higher version, replaces Ubuntu's in the maintenance lane and in a one-origin run (--lane origin:$key), not only what it was added for. Scope it: a Package: * pin for its site below 500, and a package pin above 500 for each package it was added for (policy.md)."
    fi
    for pk in ${SCOPE_UNPINNED[$i]}; do
      finding deviation "unpinned:$pk" "unpinned:$pk" "$pk is installed, and its candidate comes from the followed origin $key, but no package pin names it: the maintenance lane and a one-origin run (--lane origin:$key) take its upgrades, though nothing declares the origin was added for it, and a Package: * pin stops that only below 100. Pin it above 500 if the origin was added for it. To keep it where it is, pin its installed version above 500: a lower pin can tie the newer version, which then wins, and a package pin below 100 lowers the installed version too (policy.md)."
    done
  done
  # Either posture: Tailscale belongs in the maintenance lane, or in an
  # expedited window (policy.md), never in an update of its own choosing.
  case $TS_APPLY in
    true) finding deviation tailscale:auto-update tailscale:auto-update "Tailscale updates itself (AutoUpdate.Apply is true): outside any window, an upgrade drops this host's tailnet path, and anything that reaches it over the tailnet. Turn it off for the tailnet (the admin console's auto-updates) as well as with tailscale set --auto-update=false: the tailnet's default re-applied over the node's setting at a boot. Take its updates in the maintenance lane (policy.md)." ;;
    null) finding unknown tailscale:auto-update tailscale:auto-update "Tailscale's auto-update was never set on this node (AutoUpdate.Apply is null), so nothing on record says whether it updates itself, and the tailnet's default can set it at a boot. Turn it off for the tailnet, and on the node: tailscale set --auto-update=false (policy.md)." ;;
  esac
}

# --- the pending set --------------------------------------------------------
PEND=""        # " name ... ": everything apt-get -s would install or upgrade
SIM_DIST_OUT="" SIM_OK=0 POLICY_OUT=""  # the pending set's simulation (sim_pending) and apt-cache policy's output
SEC_EXACT=""   # the dry run's selection, when it ran
R_PHASED=null  # {package: percent} for each phased candidate in the set
R_PHASING=null  # {knob, deferred, in_phase}: the phased split (#686)
PHASED_READ=0 PHASED_DEFERRED=""  # 1 when read; those apt would defer here
DRY_SECURITY_ONLY=0  # 1 when that selection is security alone
PK_NAME=() PK_CLASS=() PK_VER=()
SIM_AMBIG=" "  # each pending package whose release text two repos print alike
R_PASSED_OVER=null  # {by_class key: n} the dry run passes over (#361)
# Each package with a newer version apt can't install as things stand (#819):
# in no lane's selection, so in no count, and named with apt's reason.
BK_NAME=() BK_VER=() BK_CLASS=() BK_WHY=() BK_DEP=()
BK_HELD=""     # the packages the owner holds, where one is kept back
SIM_REMOVES=0  # 1 where dist-upgrade removes something (sim_pending's SP_REMOVES)
R_BLOCKED=null
BLOCKED_WHY_MAX=25  # packages asked why: each takes a simulation of its own

pk_class_key() {  # <var> <package>: by_class's key for it, or empty
  local _pk_i _pk_k=""
  for _pk_i in ${PK_NAME[@]+"${!PK_NAME[@]}"}; do
    if [ "${PK_NAME[$_pk_i]}" = "$2" ]; then
      case ${PK_CLASS[$_pk_i]} in
        security) _pk_k=security_lower_bound ;;
        updates) _pk_k=updates ;;
        esm) _pk_k=esm_visible ;;
        third-party:*) _pk_k=third_party ;;
        *) _pk_k=ubuntu_other ;;
      esac
      break
    fi
  done
  printf -v "$1" '%s' "$_pk_k"
}

# A package's class as the simulation read it (inst_class's), or empty.
PK_C=""
pk_class() {  # <package>: PK_C := its class
  local _pc_i
  PK_C=""
  for _pc_i in ${PK_NAME[@]+"${!PK_NAME[@]}"}; do
    if [ "${PK_NAME[$_pc_i]}" = "$1" ]; then
      PK_C=${PK_CLASS[$_pc_i]}
      return 0
    fi
  done
}

# The lists' age from their fetch, not the archive's (#493). apt sets an
# InRelease's mtime from the archive's Last-Modified, so a quiet day for
# noble-security read as stale lists right after an apt-get update. Its ctime
# moves at each fetch, a Hit included, and not at a failed one (apt 2.8.3,
# noble, 2026-10-30); lists/partial/'s mtime moves at a failed one too.
# A ctime is also when the tree was unpacked, though (CR 1295): an image's
# lists would read as fetched at provisioning. So it counts as a fetch only
# when it's no older than the probe's start, or more than an hour newer than
# os-release's, a file apt-get update never writes. An hour, because an
# unpack isn't instant and the lists sit in a later layer than os-release's
# (a RUN apt-get update makes them): buildpack-deps:noble's top layer
# unpacked a second after its os-release, and exeuntu is several GB
# (CR 1300). Erring that way costs only a quiet day's false stale reading on
# a host fetched within the hour of its provisioning. Otherwise the age is
# the mtime's, and says so.
LISTS_UNPACK_MARGIN_S=3600
LISTS_REF="" LISTS_REF_CT=""
lists_reference() {
  local f
  for f in usr/lib/os-release etc/os-release; do
    if [ -f "$P_ROOT/$f" ] && [ ! -L "$P_ROOT/$f" ]; then
      file_ctime LISTS_REF_CT "$P_ROOT/$f"
      if [ -n "$LISTS_REF_CT" ]; then LISTS_REF=/$f; fi
      return 0
    fi
  done
}

list_fetched() {  # <var> <list file>: when it was fetched, or empty when its ctime can't say
  local _lf_c
  file_ctime _lf_c "$2"
  if [ -n "$_lf_c" ] && { [ "$_lf_c" -ge "$P_NOW" ] ||
    { [ -n "$LISTS_REF_CT" ] && [ "$_lf_c" -gt $((LISTS_REF_CT + LISTS_UNPACK_MARGIN_S)) ]; }; }; then
    printf -v "$1" '%s' "$_lf_c"
  else
    printf -v "$1" '%s' ""
  fi
}

# LISTS_FETCHED := the security list's fetch, or empty.
LISTS_FETCHED=""
read_lists_age() {
  local f mt ct newest="" age="" lm="" seen=0 src
  R_LISTS="" LISTS_FETCHED="" LISTS_SEC_MTIME=""
  lists_reference
  for f in "$LISTS_DIR"/*-security_InRelease "$LISTS_DIR"/*-security_Release; do
    [ -f "$f" ] || continue
    seen=1
    file_mtime mt "$f"
    list_fetched ct "$f"
    if [ -n "$mt" ] && { [ -z "$newest" ] || [ "$mt" -gt "$newest" ]; }; then newest=$mt; fi
    if [ -n "$ct" ] && { [ -z "$LISTS_FETCHED" ] || [ "$ct" -gt "$LISTS_FETCHED" ]; }; then LISTS_FETCHED=$ct; fi
  done
  if [ -n "$newest" ]; then lm=$(((P_NOW - newest) / 3600)) LISTS_SEC_MTIME=$newest; fi
  src="when the security InRelease was last fetched: its ctime, which apt moves at every fetch and not at a failed one, and which is more than an hour newer than ${LISTS_REF:-os-release}'s, which no fetch writes, so no unpack spans the gap. Its mtime is the archive's Last-Modified (security_last_modified_hours)"
  if [ -n "$LISTS_FETCHED" ]; then
    age=$(((P_NOW - LISTS_FETCHED) / 3600))
  elif [ "$seen" -eq 1 ]; then
    # An unpacked list's age, as the archive's, is a bound: the list is no
    # newer than the archive it came from.
    age=$lm
    if [ -n "$LISTS_REF" ]; then
      src="the security InRelease's mtime, the archive's Last-Modified: its ctime is within an hour of $LISTS_REF's, or older, a gap an image's layered unpack can span, so it dates the tree's unpacking, not a fetch"
    else
      src="the security InRelease's mtime, the archive's Last-Modified: with no os-release to read, its ctime can't be told from the tree's unpacking"
    fi
  fi
  jadds R_LISTS dir "${LISTS_DIR#"$P_ROOT"}"
  jaddb R_LISTS refreshed "$REFRESHED"
  jaddn R_LISTS security_age_hours "$age"
  jaddn R_LISTS security_last_modified_hours "$lm"
  jadds R_LISTS source "$src"
  if [ -z "$age" ]; then
    finding unknown lists:age "" "No security InRelease under ${LISTS_DIR#"$P_ROOT"}, so the counts have no security list behind them."
  elif [ "$age" -gt 24 ] && [ "$REFRESHED" -eq 0 ]; then
    if [ -n "$LISTS_FETCHED" ]; then
      finding risk lists:stale "" "The security list was fetched $age hours ago, so the counts measure the lists, not the host. Run apt-get update, or re-run with --refresh-into DIR."
    else
      finding risk lists:stale "" "The security list's archive last changed $age hours ago, and when it was fetched can't be told from when the tree was unpacked (lists.source), so the counts may measure the image's lists, not the host. Run apt-get update, or re-run with --refresh-into DIR."
    fi
  fi
}

# A lower bound for security: where -updates carries a newer version, apt
# shows only that one, and unattended-upgrade still takes the security one
# (usa-wa: 178 against 185). --dry-run-into gives the exact count.
read_simulation() {
  local out line rest name cls w t n c tpo="" pk="" seen
  local sec=0 upd=0 esm=0 other=0 ns="" nu="" ne="" nt="" no=""
  local -a thirds=() tp=()
  R_BYCLASS=null R_PACKAGES=null R_REMOVALS=null
  if ! have apt-get; then
    finding unknown pending:simulate "" "apt-get isn't on PATH, so the pending set is unknown."
    return 0
  fi
  SP_GET=(apt_env apt-get -s -o Debug::NoLocking=1 "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"})
  if ! sim_pending out "${APT_SIM_PHASED[@]}"; then
    finding unknown pending:simulate "" "$SP_WHY, so the pending set is unknown."
    return 0
  fi
  # The one-origin lane's dry run splits it by origin.
  SIM_DIST_OUT=$out SIM_OK=1 SIM_REMOVES=$SP_REMOVES
  while IFS= read -r line; do
    case $line in
      "Inst "*)
        rest=${line#Inst }
        name=${rest%% *}
        # Keyed on the repo's o=, as a knob's origin lines name it (#695).
        inst_class cls "$line" "$POLICY_OUT"
        [ -z "$INST_AMBIG" ] || SIM_AMBIG="$SIM_AMBIG$name "
        PK_NAME+=("$name")
        PK_CLASS+=("$cls")
        # The candidate, off the same Inst line: "<name> [<old>] (<new> ...".
        w=${rest#"$name"}
        w=${w# }
        case $w in "["*) w=${w#*] } ;; esac
        case $w in "("*) w=${w#(} w=${w%% *} ;; *) w="" ;; esac
        PK_VER+=("$w")
        PEND="$PEND $name"
        case $cls in
          security) sec=$((sec + 1)) ns="$ns $name" ;;
          updates) upd=$((upd + 1)) nu="$nu $name" ;;
          esm) esm=$((esm + 1)) ne="$ne $name" ;;
          third-party:*)
            nt="$nt $name"
            thirds+=("${cls#third-party:}") ;;
          *) other=$((other + 1)) no="$no $name" ;;
        esac ;;
    esac
  done <<<"$out"
  PEND="$PEND "
  # Arrays, not split strings: the origin is the vendor's name (above).
  for t in ${thirds[@]+"${thirds[@]}"}; do
    seen=0
    for c in ${tp[@]+"${tp[@]}"}; do
      if [ "$c" = "$t" ]; then seen=1; fi
    done
    if [ "$seen" -eq 0 ]; then tp+=("$t"); fi
  done
  for t in ${tp[@]+"${tp[@]}"}; do
    n=0
    for c in ${thirds[@]+"${thirds[@]}"}; do
      if [ "$c" = "$t" ]; then n=$((n + 1)); fi
    done
    jaddn tpo "${t//_/ }" "$n"
  done
  R_BYCLASS=""
  jaddn R_BYCLASS security_lower_bound "$sec"
  jaddn R_BYCLASS updates "$upd"
  jaddn R_BYCLASS esm_visible "$esm"
  jaddn R_BYCLASS ubuntu_other "$other"
  jadd R_BYCLASS third_party "{$tpo}"
  R_BYCLASS="{$R_BYCLASS}"
  json_list w "$ns"
  jadd pk security "$w"
  json_list w "$nu"
  jadd pk updates "$w"
  json_list w "$ne"
  jadd pk esm "$w"
  json_list w "$nt"
  jadd pk third_party "$w"
  json_list w "$no"
  jadd pk ubuntu_other "$w"
  R_PACKAGES="{$pk}"
  json_list R_REMOVALS "$SP_GONE"
  read_blocked "$SP_KEPT"
  read_phased
}

# What apt keeps back but the owner's holds, which read_holds reports. Before
# #819 dist-upgrade's removals hid some, and one stuck with nothing else
# broken was in no line the probe read.
# A lane whose origins don't carry a package's candidate takes the newest
# version they do carry: the security lane, where -updates has a newer one. So
# where apt can't install the candidate, it can still take an older release of
# another class, and "no lane takes it" would be false (CR 5367).
older_release() {  # <var> <package> <the candidate's class> <its apt-cache policy>
  local _or_v _or_c _or_o _or_l _or_got
  printf -v "$1" '%s' ""
  while read -r _or_v; do
    [ -n "$_or_v" ] || continue
    # Its class, asked as though it were the candidate.
    _or_c=${4#*$'\n'"  Candidate: "}
    policy_classes _or_c "${4%%$'\n'"  Candidate: "*}"$'\n'"  Candidate: $_or_v"$'\n'"${_or_c#*$'\n'}" "$POLICY_OUT"
    read -r _ _ _or_c <<<"$_or_c" || true
    if [ -z "$_or_c" ] || [ "$_or_c" = "$3" ]; then continue; fi
    capture _or_o "${SP_GET[@]}" "${APT_SIM_PHASED[@]}" install --only-upgrade "$2=$_or_v"
    [ "$CAP_RC" -eq 0 ] || continue
    _or_got=0
    while IFS= read -r _or_l; do
      case $_or_l in "Inst $2 "*) _or_got=1 ;; "Remv "*) _or_got=0 && break ;; esac
    done <<<"$_or_o"
    if [ "$_or_got" -eq 1 ]; then
      printf -v "$1" '%s' "$_or_v"
      return 0
    fi
  done < <(printf '%s\n' "$4" | awk '
    /^  Candidate: / { c = $2; next }
    /^ \*\*\* / { exit }
    /^     [^ ]/ { if (past && $2 >= 500) print $1; if ($1 == c) past = 1 }')
}
read_blocked() {  # <each package apt kept back>
  local out="" held="" classes="" pol="" one old olds="" p v c i=0 w="" e=""
  local -a stuck=()
  R_BLOCKED="[]"
  [ -n "$1" ] || return 0
  if have apt-mark; then capture held apt_env apt-mark showhold; else CAP_RC=127 CAP_ERR="apt-mark isn't installed"; fi
  if [ "$CAP_RC" -ne 0 ]; then
    held=""
    not_read "which packages the owner holds (apt-mark showhold: ${CAP_ERR:-exit $CAP_RC}): pending.blocked may name one"
  fi
  held=${held//$'\n'/ } BK_HELD=$held
  for p in $1; do in_words "$p" "$held" || stuck+=("$p"); done
  [ "${#stuck[@]}" -gt 0 ] || return 0
  if have apt-cache; then
    capture out apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"} policy "${stuck[@]}"
    policy_classes classes "$out" "$POLICY_OUT"
    pol=$'\n'$out$'\n'
  fi
  R_BLOCKED=""
  for p in "${stuck[@]}"; do
    i=$((i + 1)) v="" c=""
    while read -r e w out; do
      if [ "$e" = "$p" ]; then v=$w c=$out; fi
    done <<<"$classes"
    KW_WHY="" KW_DEP="" old=""
    if [ "$i" -le "$BLOCKED_WHY_MAX" ]; then
      kept_why "$p" "${stuck[*]}" "${APT_SIM_PHASED[@]}"
      case $pol in *$'\n'"$p:"$'\n'*)
        # This package's own block: up to the next line that isn't indented.
        one=$(printf '%s' "$pol" | awk -v p="$p:" '/^[^ ]/ { on = ($0 == p) } on')
        older_release old "$p" "$c" "$one" ;;
      esac
    fi
    [ -z "$old" ] || olds="$olds, $p $old"
    BK_NAME+=("$p") BK_VER+=("$v") BK_CLASS+=("$c") BK_WHY+=("$KW_WHY") BK_DEP+=("$KW_DEP")
    e=""
    jadds e package "$p"
    jaddsn e candidate "$v"
    jaddsn e class "$c"
    jaddsn e why "$KW_WHY"
    jaddsn e older_release "$old"
    jpush R_BLOCKED "{$e}"
  done
  R_BLOCKED="[$R_BLOCKED]"
  if [ "$i" -gt "$BLOCKED_WHY_MAX" ]; then
    not_read "why apt keeps back $((i - BLOCKED_WHY_MAX)) of the $i packages in pending.blocked: only the first $BLOCKED_WHY_MAX are asked"
  fi
  # The cause itself where one names it, else the first reason there is.
  w=""
  for i in "${!BK_NAME[@]}"; do
    if [ -n "${BK_DEP[$i]}" ]; then w=${BK_WHY[$i]} && break; fi
    [ -n "$w" ] || w=${BK_WHY[$i]}
  done
  [ -z "$w" ] || w=" The reason apt gives: $w."
  p="${#stuck[@]} packages have" c=them
  if [ "${#stuck[@]}" -eq 1 ]; then p="1 package has" c=it; fi
  [ -z "$olds" ] || olds=" apt can install an older release than the candidate: ${olds#, }. A lane that takes that release's origin and not the candidate's takes it, and the class counts leave it out: count the lane with --dry-run-into."
  finding deviation pending:blocked pending:blocked "$p a newer version that apt can't install as things stand, so no lane takes $c at that version and no count holds $c: ${stuck[*]}.$w$olds Each one's candidate, class and reason is in pending.blocked. The host's own pins usually decide it: the owner moves one, or declares exception pending:blocked <review-by> <reason> (policy.md)."
}

# Which pending candidates are phased, with their percentage: apt-cache
# policy marks the version "(phased N%)". The simulation shows them all,
# since unattended-upgrade takes them all (#354), so this only flags them.
read_phased() {
  local out w o=""
  local -a pend_pkgs=()
  R_PHASED=null
  read -r -a pend_pkgs <<<"$PEND" || true
  if [ "${#pend_pkgs[@]}" -eq 0 ]; then
    R_PHASED="{}"
    read_phasing " "
    return 0
  fi
  if ! have apt-cache; then
    not_read "which pending updates are phased: apt-cache isn't installed"
    return 0
  fi
  capture out apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"} policy "${pend_pkgs[@]}"
  if [ "$CAP_RC" -ne 0 ]; then
    not_read "which pending updates are phased: apt-cache policy exited $CAP_RC${CAP_ERR:+: $CAP_ERR}"
    return 0
  fi
  phased_of out "$out" "$PEND"
  for w in $out; do jaddn o "${w%%=*}" "${w#*=}"; done
  R_PHASED="{$o}"
  read_phasing "$out"
}

# Which of them apt would defer on this machine, and which it's in phase
# for (#686): the simulation without APT_SIM_PHASED leaves the deferred
# out. Run only with one phased: address-validator's maintenance lane took
# 22 phased -updates, where apt-get -s upgrade deferred 13.
read_phasing() {  # <phased_of's " name=N ... ">
  local out d="" i="" w o=""
  if [ -n "${1// /}" ]; then
    if ! sim_pending out; then
      not_read "which phased updates apt would defer on this machine: without Always-Include-Phased-Updates, $SP_WHY"
      return 0
    fi
    phased_deferred d "$SIM_DIST_OUT" "$out" "$1"
  fi
  for w in $1; do
    in_words "${w%%=*}" "$d" || i="$i ${w%%=*}"
  done
  PHASED_READ=1 PHASED_DEFERRED=$d
  jadds o knob "$KNOB_PHASING"
  json_list w "$d"
  jadd o deferred "$w"
  json_list w "$i"
  jadd o in_phase "$w"
  R_PHASING="{$o}"
}

# Ubuntu Pro / ESM: noble-security doesn't patch universe.
read_esm() {
  local pro re k po=""
  R_ESM=null
  # pro takes no root: it reads the machine it runs on, which an offline
  # tree under --root isn't. Inside the image itself, / is that tree.
  if [ -n "$P_ROOT" ] && [ "$P_LIVE" -ne 1 ]; then
    not_read "Ubuntu Pro / ESM: pro security-status reads only the machine it runs on, not a tree under --root, and \"0 security pending\" never covers universe"
    return 0
  fi
  if have pro; then
    capture pro pro security-status --format json
    if [ "$CAP_RC" -ne 0 ] && cap_read_only; then
      not_read "Ubuntu Pro / ESM: pro security-status exited $CAP_RC on a read-only filesystem, writing its own log or lock (a sandbox such as ProtectSystem=strict), so it read nothing; pro itself isn't shown broken, and \"0 security pending\" never covers universe"
      return 0
    fi
    if [ "$CAP_RC" -eq 0 ]; then
      for k in num_esm_apps_updates num_esm_infra_updates num_universe_packages num_installed_packages; do
        re="\"$k\": *([0-9]+)"
        if [[ $pro =~ $re ]]; then jaddn po "$k" "${BASH_REMATCH[1]}"; else jadd po "$k" null; fi
      done
      re='"attached": *(true|false)'
      if [[ $pro =~ $re ]]; then jadd po attached "${BASH_REMATCH[1]}"; fi
      # pro reads apt's own lists: --refresh-into can't reach it, so these
      # counts can be staler than the ones beside them.
      jadds po lists "the host's own, even under --refresh-into"
      R_ESM="{$po}"
    fi
  fi
  if [ "$R_ESM" = null ]; then
    not_read "Ubuntu Pro / ESM: pro security-status couldn't be read, and \"0 security pending\" never covers universe"
  fi
}

# Language dependencies (#366): the tree a service runs from, which apt never
# sees. A wheel bundles its own native libraries (cryptography's OpenSSL), so
# "0 security pending" never covers it. v1 audits uv.lock only; any other
# lockfile is reported as found, not audited, so it never reads as clean.
LANG_OTHER_LOCKS="package-lock.json poetry.lock Pipfile.lock pnpm-lock.yaml yarn.lock"

passwd_entry() {  # <uid>: PW_NAME and PW_HOME from the tree's /etc/passwd, or both empty
  local _pl _pf
  local -a _pw=()
  PW_NAME="" PW_HOME=""
  [ -r "$P_ROOT/etc/passwd" ] || return 0
  while IFS= read -r _pl || [ -n "$_pl" ]; do
    IFS=: read -r -a _pw <<<"$_pl" || true
    _pf=${_pw[2]:-}
    if [ "$_pf" = "$1" ]; then
      PW_NAME=${_pw[0]} PW_HOME=${_pw[5]:-}
      return 0
    fi
  done <"$P_ROOT/etc/passwd"
}

passwd_home() {  # <var> <user>: that user's home from the tree's /etc/passwd, or empty
  local _ph="" _pl
  local -a _pw=()
  if [ -r "$P_ROOT/etc/passwd" ]; then
    while IFS= read -r _pl || [ -n "$_pl" ]; do
      IFS=: read -r -a _pw <<<"$_pl" || true
      if [ "${_pw[0]:-}" = "$2" ]; then _ph=${_pw[5]:-}; fi
    done <"$P_ROOT/etc/passwd"
  fi
  printf -v "$1" '%s' "$_ph"
}

# The checkout's origin as owner/name, from .git/config read as a file. Only
# a GitHub remote is named, and only by owner/name: a URL can carry a token.
# An ssh host alias whose name starts with github counts too, the
# <user>@github-<repo>:Owner/name init-project-fastapi's deploy key sets up
# (#391). It's matched by that shape alone: no ssh config is read, and no
# ssh -G runs.
git_origin() {  # <var> <dir>
  local _go="" _gl _gin=0 _gc re='github\.com[:/]+([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$'
  local ra='^[A-Za-z0-9_.-]+@github[A-Za-z0-9_.-]*:([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$'
  capture _gc as_reader cat -- "$P_ROOT$2/.git/config"
  if [ "$CAP_RC" -eq 0 ]; then
    while IFS= read -r _gl || [ -n "$_gl" ]; do
      _gl=${_gl#"${_gl%%[![:space:]]*}"}
      case $_gl in
        '[remote "origin"]') _gin=1 ;;
        '['*) _gin=0 ;;
        url*=*)
          if [ "$_gin" -eq 1 ]; then
            _gl=${_gl#*=}
            _gl=${_gl#"${_gl%%[![:space:]]*}"}
            _gl=${_gl%/}
            _gl=${_gl%.git}
            if [[ $_gl =~ $re ]] || [[ $_gl =~ $ra ]]; then _go="${BASH_REMATCH[1]}/${BASH_REMATCH[2]}"; fi
          fi
          ;;
      esac
    done <<<"$_gc"
  fi
  printf -v "$1" '%s' "$_go"
}

# The first uv with `audit`: 0.10.4 to 0.10.7 refuse it as an unrecognized
# subcommand, and 0.10.8 runs it (each from its PyPI wheel, 2026-10-30, #422).
UV_AUDIT_MIN=0.10.8

# Whether only root can change PATH: it and its directory are uid 0's, and
# neither is writable by its group or by others. A link is judged by what it
# runs, and by the directory holding the link too: a link's own mode reads
# 0777, and an installer's /usr/local/bin/uv can be one (CR 1138).
root_only() {  # <path>
  local _ro_p _ro_u _ro_m _ro_r=$1
  if [ -L "$1" ]; then
    _ro_r=$(readlink -f -- "$1" 2>/dev/null) || _ro_r=""
    [ -n "$_ro_r" ] || return 1
  fi
  for _ro_p in "$_ro_r" "${_ro_r%/*}" "${1%/*}"; do
    file_owner _ro_u "$_ro_p"
    file_mode _ro_m "$_ro_p"
    [ "$_ro_u" = 0 ] && [ -n "$_ro_m" ] || return 1
    [ $((8#$_ro_m & 8#022)) -eq 0 ] || return 1
  done
}

# A tree's uv.lock, audited in a copy as the lockfile's owner: never in the
# tree, and never as root, since the uv found may be ~/.local/bin's, which
# its user can rewrite. A root-owned lock, such as a release tree a deploy
# builds as root, is audited as nobody, with a uv only root can change
# (#456). uv 0.11.8 exits 0 clean, 1 with advisories and 2 on an error; its
# output is text only (0.13.5 adds --output-format json, which the minimum
# lacks). It never fetches a newer uv for one without `audit` (#422). Sets
# LA_AUDITED, LA_N, LA_PKGS (a JSON array body) and LA_WHY.
#
# Each package's advisories come from the lines beneath its header (#594):
# "- <id>: <title>", then "  Fixed in: <v>, <v>" or "  No fix versions
# available" (uv 0.11.8 and 0.13.5, read 2026-11-07). ids keeps uv's order,
# and fixed_in follows it, one list per advisory: its versions, [] where uv
# says no fix exists, or null where it said neither. A fix can span release
# lines (urllib3's "2.0.7, 1.26.18"), and a union per package would lose
# which advisory has none.
LA_P="" LA_IDS="" LA_FIXES="" LA_FIX="" LA_IN_ADV=0
la_adv_end() {
  [ "$LA_IN_ADV" -eq 1 ] || return 0
  jpush LA_FIXES "$LA_FIX"
  LA_IN_ADV=0
}
la_pkg_end() {
  la_adv_end
  [ -n "$LA_P" ] || return 0
  jadd LA_P ids "[$LA_IDS]"
  jadd LA_P fixed_in "[$LA_FIXES]"
  jpush LA_PKGS "{$LA_P}"
  LA_P="" LA_IDS="" LA_FIXES=""
}
lang_audit() {  # <dir> <user> <home>
  local d=$1 u=$2 home=$3 uvb="" out err="" line re ra rf rc n=0 sum="" p v as asw advice priv
  local -a fv=()
  LA_AUDITED=0 LA_N="" LA_PKGS="" LA_WHY=""
  if [ ! -e "$P_ROOT$d/pyproject.toml" ] && ! as_root test -e "$P_ROOT$d/pyproject.toml" 2>/dev/null; then
    LA_WHY="no pyproject.toml beside its uv.lock, which uv audit needs"
    return 0
  fi
  # Another user's tree is audited as that user, which as_user can't switch
  # to without root: it returns 126, which read as uv's own "exited 126"
  # (#635). So with no privilege, the tree says why and isn't audited. The
  # --version below is asked only after the audit ran as the user, so it
  # never meets that 126.
  if [ "$u" = root ]; then
    as=nobody asw="its uv.lock is root's, so it's audited as nobody"
  else
    as=$u asw="it's audited as its uv.lock's owner, $u"
  fi
  if [ "$as" != "$P_USER" ] && [ "$P_PRIV" = none ]; then
    advice="run the probe under sudo" priv="needs root, and sudo -n needs a password"
    if [ "$P_NO_SUDO" -eq 1 ]; then advice="run the probe without --no-sudo" priv="needs root"; fi
    LA_WHY="$asw, and running uv as another user $priv: $advice"
    not_read "language dependencies: $d's uv.lock can't be audited without root, since it's audited as $as: $advice"
    return 0
  fi
  if [ "$u" = root ]; then
    u=nobody home=""
    for p in /usr/local/bin/uv /usr/bin/uv; do
      if [ -x "$P_ROOT$p" ] && root_only "$P_ROOT$p"; then
        uvb=$P_ROOT$p
        break
      fi
    done
    if [ -z "$uvb" ]; then
      LA_WHY="its uv.lock is root's, so it's audited as nobody with a uv only root can change, and neither /usr/local/bin/uv nor /usr/bin/uv is one"
      return 0
    fi
  fi
  # The owner's own uv first, then the system's, and the probe's PATH last:
  # one in the probe user's home may be one the owner can't run (CR 233).
  if [ -z "$uvb" ]; then
    for p in ${home:+"$home/.local/bin/uv"} /usr/local/bin/uv /usr/bin/uv; do
      if [ -x "$P_ROOT$p" ]; then
        uvb=$P_ROOT$p
        break
      fi
    done
    [ -n "$uvb" ] || uvb=$(command -v uv 2>/dev/null) || uvb=""
  fi
  if [ -z "$uvb" ]; then
    LA_WHY="no uv in $u's ~/.local/bin, /usr/local/bin, /usr/bin or on PATH"
    return 0
  fi
  # The script's $1..$3 are expanded by the inner sh, from its arguments.
  # shellcheck disable=SC2016
  capture out as_user "$u" env HOME="${home:-/}" sh -c '
    t=$(mktemp -d) || exit 3
    if cp -- "$1" "$2" "$t"/ && cd "$t"; then
      timeout -k 10 60 "$3" audit --frozen --no-cache --no-python-downloads --no-config
      r=$?
    else
      r=3
    fi
    cd / && rm -rf "$t"
    exit $r' sh "$P_ROOT$d/pyproject.toml" "$P_ROOT$d/uv.lock" "$uvb"
  rc=$CAP_RC
  err=$(cat "$P_TMP/stderr" 2>/dev/null) || err=""
  # uv exits 0, 1 or 2, so 3 is the copy: nobody can't read a tree that
  # isn't world-readable, or make a directory in a TMPDIR that's root's
  # alone (CR 1139).
  if [ "$rc" -eq 3 ]; then
    LA_WHY="$u couldn't copy its pyproject.toml and uv.lock to a scratch directory${CAP_ERR:+: $CAP_ERR}"
    return 0
  fi
  case $err in
    *"unrecognized subcommand 'audit'"*)
      capture out as_user "$u" "$uvb" --version
      re='^uv ([0-9][^ ]*)'
      v=""
      if [[ $out =~ $re ]]; then v=${BASH_REMATCH[1]}; fi
      LA_WHY="uv${v:+ $v} has no \`audit\`; needs >= $UV_AUDIT_MIN: upgrade ${uvb#"$P_ROOT"}"
      return 0
      ;;
  esac
  re='^([^ ]+) ([^ ]+) has ([0-9]+) known vulnerabilit(y|ies):$'
  ra='^- ([^ :]+): '
  rf='^  Fixed in: (.+)$'
  LA_P="" LA_IDS="" LA_FIXES="" LA_IN_ADV=0
  while IFS= read -r line; do
    if [[ $line =~ $re ]]; then
      la_pkg_end
      jadds LA_P name "${BASH_REMATCH[1]}"
      jadds LA_P version "${BASH_REMATCH[2]}"
      jaddn LA_P advisories "${BASH_REMATCH[3]}"
      n=$((n + BASH_REMATCH[3]))
    elif [ -n "$LA_P" ] && [[ $line =~ $ra ]]; then
      la_adv_end
      jpushs LA_IDS "${BASH_REMATCH[1]}"
      LA_FIX=null LA_IN_ADV=1
    elif [ "$LA_IN_ADV" -eq 1 ] && [[ $line =~ $rf ]]; then
      p=""
      read -r -a fv <<<"${BASH_REMATCH[1]//,/ }" || true
      for v in ${fv[@]+"${fv[@]}"}; do jpushs p "$v"; done
      LA_FIX="[$p]"
    elif [ "$LA_IN_ADV" -eq 1 ] && [ "$line" = "  No fix versions available" ]; then
      LA_FIX="[]"
    fi
  done <<<"$out"
  la_pkg_end
  re='Found ([0-9]+) known vulnerabilit'
  if [[ $err =~ $re ]]; then sum=${BASH_REMATCH[1]}; fi
  if [ "$rc" -eq 0 ]; then
    LA_AUDITED=1 LA_N=0 LA_PKGS=""
  elif [ "$rc" -eq 1 ] && [ -n "$LA_PKGS" ]; then
    LA_AUDITED=1 LA_N=${sum:-$n}
  else
    # The first error line, else the last line: the experimental warning
    # comes first, and says nothing about this tree.
    LA_WHY=""
    while IFS= read -r line; do
      case $line in error:*) [ -n "$LA_WHY" ] || LA_WHY=$line ;; esac
    done <<<"$err"
    if [ -z "$LA_WHY" ]; then
      while IFS= read -r line; do [ -z "$line" ] || LA_WHY=$line; done <<<"$err"
    fi
    if [ "$rc" -eq 1 ]; then
      LA_WHY="uv audit exited 1, and no advisory in its output could be read${LA_WHY:+: $LA_WHY}"
    else
      LA_WHY="uv audit exited $rc${LA_WHY:+: $LA_WHY}"
    fi
    LA_PKGS=""
  fi
}

read_language() {
  local f u dir user line trees="" complete=1 i e o uid lf k found svc unreadf="" owner oline
  local -a dirs=() units=() owners=() olines=()
  R_LANG=null
  # Every unit file the host's admin installed, and each knob service. Read
  # on every probe, so an owner line is judged against the trees whether or
  # not they're audited.
  local files="" d dn
  for f in "$P_ROOT"/etc/systemd/system/*.service; do
    [ -f "$f" ] && files="$files"$'\n'"$f"
  done
  # A packaged unit an admin customised with a drop-in counts too: the
  # drop-in may be what sets its WorkingDirectory= (CR 234).
  local dropins=""
  for f in "$P_ROOT"/etc/systemd/system/*.service.d; do
    [ -d "$f" ] || continue
    f=${f##*/}
    dropins="$dropins ${f%.d}"
  done
  for u in $KNOB_SERVICES $dropins; do
    for d in etc/systemd/system run/systemd/system usr/local/lib/systemd/system usr/lib/systemd/system lib/systemd/system; do
      if [ -f "$P_ROOT/$d/$u" ]; then
        case $files in *$'\n'"$P_ROOT/$d/$u"*) ;; *) files="$files"$'\n'"$P_ROOT/$d/$u" ;; esac
        break
      fi
    done
  done
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    capture o as_reader cat -- "$f"
    if [ "$CAP_RC" -ne 0 ]; then
      unreadf="$unreadf"$'\n'"$f"
      continue
    fi
    # Its drop-ins after it, so a later WorkingDirectory= wins, as in
    # systemd: every unit directory's, in name order, a higher directory's
    # copy of a name taking its place (CR 236, #484 site 5).
    unit_dropins dn "${f##*/}"
    while IFS= read -r d; do
      [ -n "$d" ] || continue
      capture line as_reader cat -- "$d"
      if [ "$CAP_RC" -eq 0 ]; then
        o="$o"$'\n'"$line"
      else
        unreadf="$unreadf"$'\n'"$d"
      fi
    done <<<"$dn"
    dir="" user=""
    while IFS= read -r line || [ -n "$line" ]; do
      case $line in
        WorkingDirectory=*) dir=${line#WorkingDirectory=} ;;
        User=*) user=${line#User=} ;;
      esac
    done <<<"$o"
    dir=${dir#-}
    case $dir in
      '' | *%*) continue ;;
      '~')
        passwd_home dir "${user:-root}"
        [ -n "$dir" ] || continue
        ;;
      /*) ;;
      *) continue ;;
    esac
    dir=${dir%/}
    [ -n "$dir" ] || dir=/
    k=-1
    for i in ${dirs[@]+"${!dirs[@]}"}; do
      if [ "${dirs[$i]}" = "$dir" ]; then k=$i; fi
    done
    if [ "$k" -ge 0 ]; then
      units[k]="${units[$k]} ${f##*/}"
    else
      dirs+=("$dir") units+=("${f##*/}")
    fi
  done <<<"$files"
  if [ -n "$unreadf" ]; then
    OWNER_UNREAD="${OWNER_UNREAD:+$OWNER_UNREAD and }unit files"
  fi
  for i in ${dirs[@]+"${!dirs[@]}"}; do
    knob_owner tree "${dirs[$i]}"
    owners[i]=$KO_OWNER olines[i]=$KO_LINE
  done

  if [ "$P_LIVE" -ne 1 ]; then
    not_read "language dependencies: uv audit runs only on the machine it audits, not a tree under --root"
    return 0
  fi
  # An audit asks OSV, and takes up to a minute a tree. Like the lists'
  # refresh, it's taken only when asked: apply.sh's probe after each step
  # never asks, and an apt step can't change a lockfile (CR 231). A caller
  # that wants the lists alone, a daily report, declines it (#702).
  if [ "$no_language" -eq 1 ]; then
    not_read "language dependencies: not asked (--no-language)"
    return 0
  fi
  if [ -z "$refresh" ]; then
    not_read "language dependencies: audited only with --refresh-into, which takes the probe's network readings"
    return 0
  fi
  # A unit file or drop-in it couldn't read may set the WorkingDirectory=
  # of a tree that would otherwise vanish while the class reads complete
  # (CR 1143, as CR 235 for a tree it can't enter).
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if [ "$P_PRIV" = none ]; then
      not_read "language dependencies: ${f#"$P_ROOT"} couldn't be read without root, so a WorkingDirectory= it sets wasn't seen: run the probe under sudo"
    else
      not_read "language dependencies: ${f#"$P_ROOT"} couldn't be read, even as root, so a WorkingDirectory= it sets wasn't seen"
    fi
    complete=0
  done <<<"$unreadf"
  for i in ${dirs[@]+"${!dirs[@]}"}; do
    dir=${dirs[$i]}
    owner=${owners[$i]} oline=${olines[$i]}
    if [ -z "$owner" ]; then git_origin owner "$dir"; fi
    # A tree the probe can't enter, with no root to enter it as, would
    # otherwise vanish while the class reads complete (CR 235).
    if [ ! -x "$P_ROOT$dir" ] && [ "$P_PRIV" = none ]; then
      not_read "language dependencies: $dir can't be entered without root, so its lockfiles weren't looked for: run the probe under sudo"
      complete=0
      continue
    fi
    found=0
    for lf in uv.lock $LANG_OTHER_LOCKS; do
      if [ ! -e "$P_ROOT$dir/$lf" ] && ! as_root test -e "$P_ROOT$dir/$lf" 2>/dev/null; then continue; fi
      found=1
      e=""
      jadds e dir "$dir"
      jadds e lockfile "$lf"
      o=""
      for u in ${units[$i]}; do jpushs o "$u"; done
      jadd e units "[$o]"
      jadds e owner "${owner:-unknown}"
      jaddn e owner_line "$oline"
      if [ "$lf" = uv.lock ]; then
        file_owner uid "$P_ROOT$dir/$lf"
        # A tree in another user's private home was found as root, so its
        # owner is read as root too (CR 232).
        if [ -z "$uid" ]; then
          uid=$(as_root stat -c %u -- "$P_ROOT$dir/$lf" 2>/dev/null ||
            as_root stat -f %u -- "$P_ROOT$dir/$lf" 2>/dev/null) || uid=""
          case $uid in *[!0-9]*) uid="" ;; esac
        fi
        PW_NAME=""
        if [ -n "$uid" ]; then passwd_entry "$uid"; fi
        if [ -z "$uid" ]; then
          LA_AUDITED=0 LA_N="" LA_PKGS="" LA_WHY="its uv.lock's owner couldn't be read, even as root"
        elif [ -z "$PW_NAME" ]; then
          LA_AUDITED=0 LA_N="" LA_PKGS="" LA_WHY="its uv.lock's owner, uid $uid, isn't in /etc/passwd"
        else
          lang_audit "$dir" "$PW_NAME" "$PW_HOME"
        fi
      else
        LA_AUDITED=0 LA_N="" LA_PKGS="" LA_WHY="$lf: v1 audits uv.lock only"
      fi
      jaddb e audited "$LA_AUDITED"
      jaddn e advisories "$LA_N"
      if [ "$LA_AUDITED" -eq 1 ]; then jadd e packages "[$LA_PKGS]"; else jadd e packages null; fi
      jaddsn e why "$LA_WHY"
      [ "$LA_AUDITED" -eq 1 ] || complete=0
      jpush trees "{$e}"
    done
    # A knob service's tree with no lockfile is listed, not dropped: its
    # WorkingDirectory= moved off the lock, and the lock it runs goes
    # unaudited (#508). Another unit's directory is nobody's tree.
    [ "$found" -eq 0 ] || continue
    svc=0
    for u in ${units[$i]}; do
      if in_words "$u" "$KNOB_SERVICES"; then svc=1; fi
    done
    [ "$svc" -eq 1 ] || continue
    e="" o=""
    jadds e dir "$dir"
    jadd e lockfile null
    for u in ${units[$i]}; do jpushs o "$u"; done
    jadd e units "[$o]"
    jadds e owner "${owner:-unknown}"
    jaddn e owner_line "$oline"
    jaddb e audited 0
    jadd e advisories null
    jadd e packages null
    jadds e why "a knob service runs from it, and it holds no lockfile (uv.lock, ${LANG_OTHER_LOCKS// /, })"
    complete=0
    jpush trees "{$e}"
  done
  o=""
  jadd o trees "[$trees]"
  jaddb o complete "$complete"
  R_LANG="{$o}"
}

# A changed conffile's state on disk, for each conffile a package lists that
# isn't obsolete: missing, modified, or unread. unattended-upgrade passes a
# package over at a conffile prompt even where dpkg wouldn't ask, as for a
# conffile the image deleted (wslcb's fwupd, #361). 1 when dpkg can't say.
conffile_states() {  # <var> <package>: VAR := a JSON array body
  local _cs_out _cs_p _cs_m _cs_o _cs_cur _cs_st _cs_e _cs_a=""
  capture _cs_out dpkgq -W -f "$DPKG_CONFFILES" "$2"
  [ "$CAP_RC" -eq 0 ] || return 1
  while read -r _cs_p _cs_m _cs_o; do
    [ -n "$_cs_p" ] || continue
    if [ "$_cs_o" = obsolete ] || [ "$_cs_m" = newconffile ]; then continue; fi
    if [ ! -e "$P_ROOT$_cs_p" ] && [ ! -L "$P_ROOT$_cs_p" ]; then
      _cs_st=missing
    else
      capture _cs_cur as_reader md5sum -- "$P_ROOT$_cs_p"
      _cs_cur=${_cs_cur%% *}
      if [ "$CAP_RC" -ne 0 ] || [ -z "$_cs_cur" ]; then
        _cs_st=unread
      elif [ "$_cs_cur" != "$_cs_m" ]; then
        _cs_st=modified
      else
        continue
      fi
    fi
    _cs_e=""
    jadds _cs_e path "$_cs_p"
    jadds _cs_e state "$_cs_st"
    jpush _cs_a "{$_cs_e}"
  done <<<"$_cs_out"
  printf -v "$1" '%s' "$_cs_a"
}

# What the dry run would download into DIR/archives, read before it runs
# (#499): it fetches its whole selection there as root, and nothing after it
# can undo a full disk. The selection isn't known until it has run, so the
# bound is apt's own answer for the whole pending set, or in the one-origin
# lane that origin's packages: each archive --print-uris lists, which leaves
# out one DIR/archives already holds (apt 2.8.3, noble, 2026-10-30). It reads
# the dry run's own apt config, so its cache and lists are the dry run's.
DRY_BOUND="" DRY_FREE="" DRY_KIND="" DRY_WHY=""
dry_run_fits() {  # <apt config> <the one origin's packages>: 1 with DRY_KIND and DRY_WHY when it doesn't
  local out line size bytes=0 need
  local -a w=() what=(dist-upgrade)
  DRY_BOUND="" DRY_FREE="" DRY_KIND=unknown DRY_WHY=""
  case $lane in
    origin:*)
      read -r -a w <<<"$2" || true
      what=(install --only-upgrade ${w[@]+"${w[@]}"}) ;;
    *)
      # dist-upgrade downloads nothing for what it would remove, so where it
      # removes something, the pending set is sized by name (CR 5374).
      if [ "$SIM_REMOVES" -eq 1 ]; then
        read -r -a w <<<"$PEND" || true
        if [ "${#w[@]}" -gt 0 ]; then what=(install --only-upgrade "${w[@]}"); fi
      fi ;;
  esac
  capture out env "APT_CONFIG=$1" apt-get --print-uris -qq -o Debug::NoLocking=1 "${APT_OPTS[@]}" "${APT_SIM_PHASED[@]}" --allow-change-held-packages "${what[@]}"
  if [ "$CAP_RC" -ne 0 ]; then
    DRY_WHY="its download couldn't be sized: apt-get --print-uris exited $CAP_RC${CAP_ERR:+ ($CAP_ERR)}"
    return 1
  fi
  # 'URI' <file> <size> <hash>, a line for each archive apt would fetch.
  while IFS= read -r line; do
    case $line in "'"*) ;; *) continue ;; esac
    read -r _ _ size _ <<<"$line" || true
    case $size in '' | *[!0-9]*)
      DRY_WHY="its download couldn't be sized: apt-get --print-uris printed a line it doesn't read: $line"
      return 1 ;;
    esac
    bytes=$((bytes + size))
  done <<<"$out"
  DRY_BOUND=$(((bytes + 1023) / 1024))
  if ! fs_reading "$dryrun/archives"; then
    DRY_WHY="the free space under $dryrun/archives couldn't be read (df -Pk), so whether its download of up to $DRY_BOUND KiB fits is unknown"
    return 1
  fi
  DRY_FREE=$FS_FREE
  need=$((DRY_BOUND + SPACE_FLOOR_KIB))
  if [ "$FS_FREE" -lt "$need" ]; then
    DRY_KIND=risk
    DRY_WHY="it may download up to $DRY_BOUND KiB into $dryrun/archives (the $lane lane's pending set, as apt-get --print-uris sizes it), and $FS_MOUNT, which holds it, has $FS_FREE KiB free: less than $need KiB, that and the $SPACE_FLOOR_KIB KiB floor. Free space there, or point --dry-run-into at a filesystem with room"
    return 1
  fi
}

# The sites a knob origin's lists are named after: a site key itself, or
# for an o= name, each site apt-cache policy (POLICY_OUT) lists under it.
origin_sites() {  # <var> <key>
  local _os_l _os_o="" _os_s=""
  local -a _os_kv=()
  case $2 in
    *.*) _os_s=$2 ;;
    *)
      while IFS= read -r _os_l; do
        case $_os_l in
          *" release "*)
            _os_o=""
            IFS=, read -r -a _os_kv <<<"${_os_l#*release }"
            for _os_l in ${_os_kv[@]+"${_os_kv[@]}"}; do
              case $_os_l in o=*) _os_o=${_os_l#o=} ;; esac
            done ;;
          *" origin "*)
            if [ "$_os_o" = "${2//_/ }" ] && ! in_words "${_os_l#*origin }" "$_os_s"; then
              _os_s="$_os_s ${_os_l#*origin }"
            fi
            _os_o="" ;;
        esac
      done <<<"$POLICY_OUT" ;;
  esac
  printf -v "$1" '%s' "${_os_s# }"
}

# Whether every list of the origin was fetched in this run: its ctime no
# older than the probe's start. OF_WHY := why not, and OF_KIND its kind.
OF_WHY="" OF_KIND=""
origin_fresh() {  # <key>
  local sites site f c t any=0 stale=0 oldest=""
  OF_WHY="" OF_KIND=risk
  origin_sites sites "$1"
  if [ -z "$sites" ]; then
    OF_KIND=unknown
    OF_WHY="which sites serve the origin $1 couldn't be read from apt-cache policy${POLICY_WHY:+ ($POLICY_WHY)}, so whether its lists were fetched in this run is unknown"
    return 0
  fi
  for site in $sites; do
    for f in "$LISTS_DIR/${site}_"*_InRelease "$LISTS_DIR/${site}_"*_Release; do
      [ -f "$f" ] || continue
      any=1
      file_ctime c "$f"
      if [ -n "$c" ] && [ "$c" -ge "$P_NOW" ]; then continue; fi
      stale=1
      list_fetched t "$f"
      if [ -z "$t" ]; then
        oldest=unpacked
      elif [ "$oldest" != unpacked ] && { [ -z "$oldest" ] || [ "$t" -lt "$oldest" ]; }; then
        oldest=$t
      fi
    done
  done
  if [ "$any" -eq 0 ]; then
    OF_WHY="no list of $1 was fetched in this run, so its lists' age is unknown"
  elif [ "$stale" -eq 1 ] && [ "$oldest" = unpacked ]; then
    OF_WHY="its lists weren't fetched in this run, and when they were can't be told from the tree's unpacking"
  elif [ "$stale" -eq 1 ]; then
    OF_WHY="its lists were fetched $(((P_NOW - oldest) / 3600)) hours before this run"
  fi
}

read_dry_run() {
  local o="" conf t0 t1 out rc line names="" n="" dlk="" free="" rss="" w sel=0 lnames="" lkeep="" lskip=""
  local oleft="" left_read=0 kw p rest unlisted="" prompts="" cfp="" cfs="" i k keys="" po="" hv
  local lage="" btake=null bsteps=null bnote="" forced="" secure=0 phases=0
  local -a words=() cf_states=() cf_keys=() fw=()
  R_DRY=null R_PASSED_OVER=null
  if [ -z "$dryrun" ]; then
    not_read "the exact security count and the dry run's cost: only with --dry-run-into DIR, which downloads the whole set as root"
    return 0
  fi
  # apply.sh counts with DIR/summary: an earlier one goes first, so a dry
  # run that doesn't run, or fails, never leaves another's behind.
  rm -f -- "$dryrun/summary" "$dryrun/findings" 2>/dev/null || true
  if [ -e "$dryrun/summary" ]; then
    finding unknown dry-run "" "the dry run didn't run: an earlier $dryrun/summary couldn't be removed, and apply.sh would count with it. Remove it, then count again."
    return 0
  fi
  if [ "$P_PRIV" = none ]; then
    finding unknown dry-run "" "--dry-run-into needs root, and sudo -n needs a password: the dry run didn't run."
    return 0
  fi
  conf=$dryrun/apt.conf
  # apt fetches into archives/partial, and the dry run's fetcher never makes
  # it: without it, every download failed (noble, 2026-10-01).
  mkdir -p "$dryrun/archives/partial" "$dryrun/unattended-upgrades"
  # Another lane counts what apply.sh takes in it: the host's own origins,
  # plus the lane's, and for one origin, every other pending package skipped.
  if [ "$lane" != security ] && ! lane_patterns "$lane"; then
    finding unknown dry-run "" "the $lane lane's dry run didn't run: $LANE_WHY."
    return 0
  fi
  # The selection is whatever the host's unattended-upgrades origins take:
  # security alone only when apt-config was read, an origin is set, and none
  # widens them (read_periodic). Otherwise it holds -updates or third-party
  # packages too, and isn't a security count.
  # No other lane's is: maintenance adds -updates and the followed origins,
  # and origin:<key> takes one origin alone.
  if [ "$lane" = security ] && [ "$APT_CONFIG_OK" -eq 1 ] && [ "$UU_ORIGINS_N" -gt 0 ] && [ -z "$UU_WIDE" ]; then
    secure=1
  fi
  # Under phasing respect, a selection wider than security leaves what apt
  # would defer here (#686): the maintenance lane's, or a security lane's
  # whose own origins an exception uu:origins widens (CR 2805).
  # Not the one-origin lane: its origin's packages alone, never phased, and
  # its skip list is its whole blacklist (CR 2812).
  case $lane in origin:*) ;; *) [ "$secure" -eq 1 ] || phases=1 ;; esac
  if [ "$phases" -eq 1 ] && [ "$KNOB_PHASING" = respect ] && [ "$PHASED_READ" -ne 1 ]; then
    if [ "$SIM_OK" -ne 1 ]; then
      w="the pending set couldn't be simulated (pending:simulate)"
    else
      w="which they are couldn't be read (not_read)"
    fi
    finding unknown dry-run "" "the $lane lane's dry run didn't run: the knob's phasing respect leaves the phased updates apt would defer on this machine, and $w."
    return 0
  fi
  case $lane in
    origin:*)
      if [ "$SIM_OK" -ne 1 ]; then
        finding unknown dry-run "" "the $lane lane's dry run didn't run: the pending set couldn't be simulated, so what it would skip is unknown."
        return 0
      fi
      # A site maps to its o= names through apt-cache policy: unread, or
      # listing no origin there, nothing would be told from the rest, and
      # the dry run would skip everything and count nothing.
      case ${lane#origin:} in *.*)
        if [ -n "$POLICY_WHY" ]; then
          finding unknown dry-run "" "the $lane lane's dry run didn't run: $POLICY_WHY, so which pending packages come from ${lane#origin:} is unknown."
          return 0
        fi ;;
      esac
      origin_names lnames "${lane#origin:}" "$POLICY_OUT"
      if [ "$lnames" = "|" ]; then
        finding unknown dry-run "" "the $lane lane's dry run didn't run: apt-cache policy lists no origin at ${lane#origin:}, so nothing from it is pending: is its source configured?"
        return 0
      fi
      # On the origin's lists fetched before the run, it can count an older
      # release of its package, and that passes every gate (#523): only the
      # origin's own lists fetched in this run count it. Not the security
      # pocket's (CR 1296): apt-get update exited 0 when one source failed,
      # and left that source's list as it was. --error-on=any now fails the
      # refresh instead (#542); this reads the origin's own list either way.
      origin_fresh "${lane#origin:}"
      if [ -n "$OF_WHY" ]; then
        finding "$OF_KIND" dry-run "" "the $lane lane's dry run didn't run: $OF_WHY, and on lists older than the run it can count an older release of the origin's package with every gate passed (#523). Count again with --refresh-into DIR beside --dry-run-into."
        return 0
      fi
      origin_split lkeep lskip "$lnames" "$SIM_DIST_OUT" "$POLICY_OUT"
      if [ -z "$lkeep" ] && [ -n "$OS_AMBIG" ]; then
        finding unknown dry-run "" "the $lane lane's dry run didn't run: two repos print the same release text ($OS_AMBIG) in apt-get -s, so which pending packages come from ${lane#origin:} can't be keyed on its o= (#695)."
        return 0
      fi ;;
  esac
  # On lists more than a day old it counts the lists, not the host, in any
  # lane: address-validator's, 167 hours old, counted 0 where a refresh
  # counted 19, and that 3 s set the bulk's budget; replicator's, 525 hours
  # old, aborted on a .deb the archive had dropped, after 60 MiB of downloads
  # (#629). Fresh is fetched in this run, or a security list fetched within
  # lists:stale's 24 hours, by the same ctime reading. An age that can't be
  # read isn't fresh.
  if [ -n "$LISTS_FETCHED" ]; then lage=$(((P_NOW - LISTS_FETCHED) / 3600)); fi
  if [ "$REFRESHED" -eq 0 ] && [ -z "$lage" ]; then
    finding unknown dry-run "" "the $lane lane's dry run didn't run: when the host's security list was fetched can't be read (pending.lists.source), and on lists more than a day old it counts the lists, not the host (#629). Count with --refresh-into DIR --dry-run-into DIR."
    return 0
  elif [ "$REFRESHED" -eq 0 ] && [ "$lage" -gt 24 ]; then
    finding risk dry-run "" "the $lane lane's dry run didn't run: the host's security list was fetched $lage hours ago (lists:stale), and on lists that old it counts the lists, not the host: 0 where they name nothing pending, or an abort on a .deb the archive has dropped (#629). Count with --refresh-into DIR --dry-run-into DIR."
    return 0
  fi
  {
    if [ -n "$P_ROOT" ]; then printf 'Dir "%s/";\n' "$P_ROOT"; fi
    printf 'Dir::Cache::archives "%s/archives/";\n' "$dryrun"
    if [ "$REFRESHED" -eq 1 ]; then printf 'Dir::State::Lists "%s/";\n' "$LISTS_DIR"; fi
    # Nor the host's binary cache, planner log, history.log or term.log, nor
    # unattended-upgrade's own logs, which a dry run doesn't make the
    # directory for (CR 2773). Run as root with archives alone, it wrote
    # each, and fake Upgrade: lines in history.log, which the dormant reading
    # reads (2.9.1, apt 2.8.3). Its DPkg hooks still run: python-apt's
    # Cache(rootdir="/") re-reads /etc/apt/apt.conf.d after this file, so a
    # #clear here is undone, and Debug::RunScripts only logs each one (#928).
    printf '%s\n' 'Dir::Cache::pkgcache "";' 'Dir::Cache::srcpkgcache "";' 'Dir::Log::Planner "/dev/null";' 'Dir::Log::History "/dev/null";' 'Dir::Log::Terminal "/dev/null";'
    printf 'Unattended-Upgrade::LogDir "%s/unattended-upgrades/";\n' "$dryrun"
    if [ "$lane" != security ]; then lane_conf "${LANE_PATTERNS[@]}"; fi
    # Word lists, each a package name.
    # shellcheck disable=SC2086
    case $lane in origin:*) lane_skip_conf $lskip ;; esac
    if [ "$phases" -eq 1 ] && [ "$KNOB_PHASING" = respect ] && [ -n "$PHASED_DEFERRED" ]; then
      # A word list, each a package name.
      # shellcheck disable=SC2086
      lane_skip_conf $PHASED_DEFERRED
    fi
  } >"$conf"
  if ! dry_run_fits "$conf" "$lkeep"; then
    finding "$DRY_KIND" dry-run "" "the dry run didn't run: $DRY_WHY."
    return 0
  fi
  jaddn o download_bound_kib "$DRY_BOUND"
  jaddn o free_kib_dry_run_dir "$DRY_FREE"
  if [ -n "$lkeep$lskip" ]; then
    json_list w "$lkeep"
    jadd o origin_pending "$w"
  fi
  rss_timer "$dryrun/max-rss-kib"
  t0=$(date +%s)
  rc=0
  # At adj 0: the session may run at -1000, and the dry run would inherit it.
  if have choom; then
    as_root env "APT_CONFIG=$conf" choom -n 0 -- ${TIMER[@]+"${TIMER[@]}"} unattended-upgrade --dry-run -d >"$dryrun/dry-run.log" 2>&1 || rc=$?
  else
    as_root env "APT_CONFIG=$conf" ${TIMER[@]+"${TIMER[@]}"} unattended-upgrade --dry-run -d >"$dryrun/dry-run.log" 2>&1 || rc=$?
  fi
  t1=$(date +%s)
  # The selection line can be empty: with nothing to upgrade but auto-removals
  # pending, unattended-upgrade still logs it (2.9.1's run()). Seen, it's the
  # count, 0 included, whether or not a space follows the colon.
  while IFS= read -r line; do
    case $line in
      *"Packages that will be upgraded:"*) names=${line#*Packages that will be upgraded:} sel=1 ;;
      *"No packages found that can be upgraded unattended"*) n=0 ;;
      # unattended-upgrade 2.9.1 prints it, and logs it as a warning.
      *"Package "*" has conffile prompt and needs to be upgraded manually"*)
        p=${line##*Package }
        p=${p%% has conffile prompt*}
        in_words "$p" "$prompts" || prompts="$prompts $p" ;;
    esac
  done <"$dryrun/dry-run.log"
  if [ "$sel" -eq 1 ]; then
    read -r -a words <<<"$names" || true
    n=${#words[@]}
    SEC_EXACT=" ${words[*]-} "
    # What it selects and the class lists don't name would reach the host
    # unseen in the proposal: replicator's phased package did (#354).
    if [ "$SIM_OK" -eq 1 ]; then
      for p in ${words[@]+"${words[@]}"}; do
        in_words "$p" "$PEND" || unlisted="$unlisted $p"
      done
    fi
    # The phased updates it takes that apt would defer here (#686).
    for p in ${words[@]+"${words[@]}"}; do
      if in_words "$p" "$PHASED_DEFERRED"; then forced="$forced $p"; fi
    done
  fi
  # The origin's upgrades the selection leaves out: unattended-upgrade would
  # pass them over, so apply.sh refuses the window before it changes
  # anything. Only upgrades count: a new package an upgrade needs comes with
  # it, and is never named in the selection.
  case $lane in
    origin:*)
      if [ -n "$n" ]; then
        left_read=1
        while read -r kw p rest; do
          case $kw:$rest in
            Inst:"["*) if in_words "$p" "$lkeep" && ! in_words "$p" "${words[*]-}"; then oleft="$oleft $p"; fi ;;
          esac
        done <<<"$SIM_DIST_OUT"
        # One apt can't install at all is left too (#819).
        for i in ${BK_NAME[@]+"${!BK_NAME[@]}"}; do
          if in_words "${BK_NAME[$i]}" "${words[*]-}"; then continue; fi
          case "${lnames// /_}" in *"|${BK_CLASS[$i]#third-party:}|"*) oleft="$oleft ${BK_NAME[$i]}" ;; esac
        done
      fi ;;
  esac
  out=$(cat "$dryrun/max-rss-kib" 2>/dev/null) || out=""
  rss_of rss "$out"
  out=$(du -sk "$dryrun/archives" 2>/dev/null) || out=""
  dlk=${out%%[[:space:]]*}
  out=$(df -Pk "$P_ROOT/var/cache/apt/archives" 2>/dev/null) || out=""
  free=$(printf '%s\n' "$out" | awk 'NR == 2 { print $4 }')
  jaddn o exit "$rc"
  jaddn o count "$n"
  json_list w "$names"
  jadd o packages "$w"
  w=null
  if [ "$PHASED_READ" -eq 1 ] && [ "$sel" -eq 1 ]; then json_list w "$forced"; fi
  jadd o phased_deferred "$w"
  jaddn o wall_seconds "$((t1 - t0))"
  jaddn o max_rss_kib "$rss"
  jaddn o download_kib "$dlk"
  jaddn o free_kib_apt_cache "$free"
  # Beside it, the free space on / and under the run's default directory,
  # where the recovery point and the journal copy go (#390).
  w=""
  if fs_reading "$P_ROOT/"; then w=$FS_FREE; fi
  jaddn o free_kib_root "$w"
  w=""
  if fs_reading "$P_ROOT/var/backups"; then w=$FS_FREE; fi
  jaddn o free_kib_run_dir "$w"
  jadds o log "$dryrun/dry-run.log"
  jadds o cache "$dryrun/archives, root-owned: the bulk installs from it, so remove it after"
  DRY_SECURITY_ONLY=$secure
  jadds o lane "$lane"
  jaddb o security_only "$DRY_SECURITY_ONLY"
  if [ "$SIM_OK" -eq 1 ] && [ "$sel" -eq 1 ]; then
    json_list w "$unlisted"
    jadd o unlisted "$w"
  else
    jadd o unlisted null
  fi
  # Each package it passed over at a conffile prompt: its class still counts
  # it, though the lane won't install it, so by_class.passed_over marks it
  # (#361). Read once each: the record and the finding say the same thing
  # (CR 213).
  for p in $prompts; do
    w=""
    jadds w package "$p"
    pk_class_key k "$p"
    cf_keys+=("$k")
    if [ -n "$k" ]; then
      jadds w class "$k"
      keys="$keys $k"
    else
      jadd w class null
    fi
    if conffile_states cfs "$p"; then
      jadd w conffiles "[$cfs]"
      cf_states+=("$cfs")
    else
      jadd w conffiles null
      cf_states+=("?")
    fi
    jpush cfp "{$w}"
  done
  jadd o conffile_prompts "[$cfp]"
  for k in security_lower_bound updates esm_visible ubuntu_other third_party; do
    i=0
    for w in $keys; do
      if [ "$w" = "$k" ]; then i=$((i + 1)); fi
    done
    if [ "$i" -gt 0 ]; then jaddn po "$k" "$i"; fi
  done
  R_PASSED_OVER="{$po}"
  case $lane in
    origin:*)
      w=null
      if [ "$left_read" -eq 1 ]; then json_list w "$oleft"; fi
      jadd o origin_left "$w" ;;
  esac
  # Each held group's candidate versions, for the steps to compare (#383).
  hold_group_versions hv "$SIM_DIST_OUT"
  w=""
  for p in $hv; do
    k=""
    jadds k package "${p%%=*}"
    jadds k version "${p#*=}"
    jpush w "{$k}"
  done
  jadd o held_versions "[$w]"
  # What the bulk would take itself, and the held steps that take the rest:
  # where they take it all, the bulk takes nothing, and says so (#607).
  if [ "$sel" -eq 1 ]; then
    bulk_split "${words[*]-}"
    json_list btake "$BS_TAKE"
    json_list bsteps "$BS_STEPS"
    takes_nothing_note bnote "$BS_TAKE" "$BS_STEPS"
  fi
  # Counted 0, the selection is known and empty (CR 2797).
  if [ "$sel" -eq 0 ] && [ "$n" = 0 ]; then btake="[]" bsteps="[]"; fi
  jadd o bulk_takes "$btake"
  jadd o held_steps "$bsteps"
  jaddsn o takes_nothing "$bnote"
  # apply.sh reads it: the dry run's wall time is the floor of each step's
  # expected duration, in the one-origin lane what it would leave, and the
  # versions it counted for the held steps.
  {
    printf 'began=%s\nexit=%s\ncount=%s\nwall_seconds=%s\nsecurity_only=%s\nlane=%s\n' \
      "$t0" "$rc" "$n" "$((t1 - t0))" "$DRY_SECURITY_ONLY" "$lane"
    if [ "$left_read" -eq 1 ]; then printf 'origin_left=%s\n' "${oleft# }"; fi
    printf 'held_versions=%s\n' "$hv"
    # What it left, under phasing respect, the bulk leaves too (#686).
    printf 'phasing=%s\n' "$KNOB_PHASING"
    if [ "$PHASED_READ" -eq 1 ]; then printf 'phased_deferred=%s\n' "$PHASED_DEFERRED"; fi
    if [ "$sel" -eq 1 ]; then
      printf 'bulk_takes=%s\nheld_steps=%s\n' "$BS_TAKE" "$BS_STEPS"
    elif [ "$n" = 0 ]; then
      # Counted 0: the bulk takes nothing it counted, so what it takes
      # after is all uncounted (CR 2797).
      printf 'bulk_takes=\nheld_steps=\n'
    fi
    # Each selected package's candidate and class, as the simulation reads
    # them, for a plan's envelope (#673): a package the simulation doesn't
    # list is left out, and apply.sh reads it as unknown.
    if [ "$sel" -eq 1 ] && [ "$SIM_OK" -eq 1 ]; then
      printf 'select_read=1\n'
      for p in ${words[@]+"${words[@]}"}; do
        sim_candidate w "$p"
        pk_class "$p"
        if [ -n "$w" ] && [ -n "$PK_C" ]; then printf 'select=%s %s %s\n' "$p" "$w" "$PK_C"; fi
      done
    fi
    # Whether its lists were fresh, which apply.sh checks in every lane (#629).
    printf 'lists_refreshed=%s\nlists_age_hours=%s\n' "$REFRESHED" "$lage"
  } >"$dryrun/summary"
  jadds o summary "$dryrun/summary"
  # What the run would write, sized as apply.sh sizes each step (#390),
  # against the lists the dry run counted with.
  if [ "$sel" -eq 1 ]; then
    SS_APT_GET=(apt_env apt-get -s -o Debug::NoLocking=1 "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"})
    SS_APT_CACHE=(apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"})
    SS_DPKGQ=(dpkgq)
    # Sized where the run will put its archives (#818), or in apt's cache.
    own_archives "$P_TMP/archives.conf" || true
    if step_space ${words[@]+"${words[@]}"}; then
      space_gate "the run"
      jadd o space "$SPACE_JSON"
      for i in ${SPACE_WHY[@]+"${!SPACE_WHY[@]}"}; do
        w=${SPACE_WHY[$i]}
        w="$(printf '%s' "${w:0:1}" | tr '[:lower:]' '[:upper:]')${w:1}"
        finding "${SPACE_KIND[$i]}" "dry-run:${SPACE_ID[$i]}" "" "$w (apply.sh won't run such a step)."
      done
    else
      jadd o space null
      finding unknown dry-run:space "" "The sizes the run would write couldn't be read ($SS_WHY), so whether it fits, and stays under the disk GC's headroom line, is unknown."
    fi
  else
    jadd o space null
  fi
  # When each step can last start (#856), as apply.sh's gate would take it,
  # its --health-within at the default.
  STARTS=null
  if [ "$sel" -eq 1 ] && [ "$rc" -eq 0 ]; then
    local PROC_DIR=$P_ROOT/proc CGROUP_DIR=$P_ROOT/sys/fs/cgroup REBOOT_REQUIRED=$P_ROOT/run/reboot-required
    run_span "${words[*]-}" "$((t1 - t0))" 300
    held_seconds w "$((t1 - t0))" 300
    STEPS_AHEAD=("bulk=$RS_RUN")
    steps_ahead "$RS_GROUPS" "$w" "$RS_RC"
    span_starts "$t1" 1 "${STEPS_AHEAD[@]}"
  fi
  jadd o starts "$STARTS"
  R_DRY="{$o}"
  i=0
  for p in $prompts; do
    cfs=${cf_states[$i]}
    k=${cf_keys[$i]}
    i=$((i + 1))
    if [ "$cfs" != "?" ]; then
      cfs=$(printf '%s' "$cfs" | sed -e 's/{"path": "\([^"]*\)", "state": "\([^"]*\)"}/\1 (\2)/g')
      cfs=${cfs:-none it could read as changed}
    else
      cfs="unknown: dpkg-query couldn't list them"
    fi
    # --force-confmiss reinstalls only a build apt can still fetch, and a
    # deleted conffile can be restored alone from that build's .deb (#582).
    # The command names the build: a newer candidate is always pending here,
    # and an unversioned --reinstall takes it (noble's apt, CR 1955). Quoted,
    # and only for a name and version in Debian's own characters.
    installed_fetchable "$p"
    if [ "$IF_STATE" = yes ] && [[ $p =~ $DEB_NAME_RE ]] && [[ $IF_VERSION =~ $DEB_VERSION_RE ]]; then
      w="reinstall that build, named: apt-get install --reinstall -o Dpkg::Options::=--force-confmiss '$p=$IF_VERSION' (a deleted conffile; unnamed, apt takes the candidate)"
    elif [ "$IF_STATE" = yes ]; then
      # Read, and fetchable, but not safe to paste (CR 1967).
      w="apt can fetch its installed build, but the name or version apt printed has a character outside Debian's own characters, so no command is given: a reinstall with --force-confmiss must name that build, or it upgrades"
    elif [ "$IF_STATE" = no ]; then
      w="no reinstall: apt lists its installed $IF_VERSION from no archive, only dpkg's status file, so naming that version fails, and a reinstall with --force-confmiss would upgrade it to ${IF_CANDIDATE:-its candidate}"
    else
      w="whether apt can fetch its installed build couldn't be read, and a reinstall with --force-confmiss must name that build or it upgrades"
    fi
    case ${cf_states[$((i - 1))]} in
      *'"state": "missing"'*) w="$w; restore the deleted conffile alone from the ${IF_VERSION:-installed} .deb, checked against dpkg's md5 (policy.md, the conffile restore)" ;;
    esac
    finding risk "dry-run:conffile:$p" "" "unattended-upgrade passes over $p at a conffile prompt, so the lane won't install it${k:+, though by_class.$k counts it (by_class.passed_over marks it)} (the dry run exited $rc). Its conffiles on disk: $cfs. Choose a remedy: hold it, declared as exception held:$p <review-by> <reason>; $w; settle the change by hand (a modified conffile); or prune it (policy.md)."
  done
  # Absent, phasing is ignore; declared ignore is the owner's choice. Under
  # respect, one taken means the blacklist didn't hold (#686, CR 2806).
  if [ -n "$forced" ] && { [ -z "$KNOB_PHASING_LINE" ] || [ "$KNOB_PHASING" = respect ]; }; then
    read -r -a fw <<<"$forced" || true
    w=s
    [ "${#fw[@]}" -ne 1 ] || w=""
    if [ "$KNOB_PHASING" = respect ]; then
      finding risk dry-run:phased "" "The $lane lane's dry run takes ${#fw[@]} phased update$w apt would defer on this machine (${forced# }), though the knob's phasing respect blacklisted them: the blacklist didn't hold. A host apt.conf.d line read after APT_CONFIG, such as #clear Unattended-Upgrade::Package-Blacklist, clears it. Find it before a bulk, which would fail on the same."
    else
      finding risk dry-run:phased "" "The $lane lane takes ${#fw[@]} phased update$w apt would defer on this machine (${forced# }): unattended-upgrade ignores phasing, so the lane forces them, whatever this machine's phase. To leave them to a later run, declare phasing respect; to take them, phasing ignore (knob.md)."
    fi
  fi
  if [ -n "$unlisted" ]; then
    finding risk dry-run:unlisted "" "The dry run selects${unlisted}, which the pending set's class lists don't name: the proposal's counts leave them out, and the apply would take them. Read each in apt-cache policy before proposing."
  fi
  if [ "$rc" -ne 0 ]; then
    w=""
    if [ -n "$prompts" ]; then w=" It passed over${prompts} at a conffile prompt: see each dry-run:conffile finding."; fi
    out=$(cat "$dryrun/dry-run.log" 2>/dev/null) || out=""
    fetch_failures line "$out"
    if [ -n "$line" ]; then w="$w It couldn't download $line. A mirror address that lags answers 404 for a package it doesn't have yet, so count again: what this run fetched into $dryrun/archives is kept."; fi
    finding unknown dry-run "" "unattended-upgrade --dry-run exited $rc: read $dryrun/dry-run.log. The security count stays a lower bound.$w"
  elif [ -z "$n" ]; then
    finding unknown dry-run "" "unattended-upgrade --dry-run exited 0, but its log has neither a \"Packages that will be upgraded\" line nor \"No packages found\": read $dryrun/dry-run.log. The security count stays a lower bound."
  fi
}

read_holds() {
  local r name m hm e hl flag
  local -a hf=() all=()
  R_HOLDGROUPS="" R_OWNERHOLDS=null
  read -r -a all <<<"$PEND $SEC_EXACT" || true
  # Held groups: which of each hold step's globs are in the set.
  for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
    IFS=$KNOB_US read -r -a hf <<<"$r"
    m=""
    for name in ${all[@]+"${all[@]}"}; do
      if ! in_words "$name" "$m" && glob_match "$name" "${hf[1]}"; then m="$m $name"; fi
    done
    json_list hm "$m"
    # Which of its globs are pending is unknown while the set is.
    if [ "$SIM_OK" -ne 1 ]; then hm=null; fi
    e=""
    jadds e step "${hf[0]}"
    jadd e pending "$hm"
    jaddn e line "${hf[2]-}"
    jpush R_HOLDGROUPS "{$e}"
  done
  # The owner's own holds. apt-get -s keeps a held package back, so it never
  # reaches the set above: each hold's installed and candidate versions come
  # from apt-cache policy instead. One with an update waiting defers the fix
  # indefinitely unless an exception declares it (policy.md).
  if ! have apt-mark; then
    unjudged_all held: "apt-mark isn't installed, so the owner's holds weren't read"
    return 0
  fi
  capture hl apt_env apt-mark showhold
  if [ "$CAP_RC" -ne 0 ]; then
    unjudged_all held: "apt-mark showhold couldn't be read (${CAP_ERR:-exit $CAP_RC})"
    return 0
  fi
  R_OWNERHOLDS=""
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    held_versions "$name"
    flag=""
    # A hold on a package that isn't installed defers nothing.
    if [ -n "$HV_INSTALLED" ] && [ -n "$HV_CANDIDATE" ]; then
      flag=0
      if [ "$HV_INSTALLED" != "(none)" ] && [ "$HV_CANDIDATE" != "$HV_INSTALLED" ] &&
        [ "$HV_CANDIDATE" != "(none)" ]; then flag=1; fi
    else
      unjudged "held:$name" "apt-cache policy didn't give its versions"
    fi
    if [ "$flag" = 1 ]; then
      if [ "$HV_SECURITY" -eq 1 ]; then e="a security update"; else e="an update"; fi
      finding deviation "held:$name" "held:$name" "$name is held (apt-mark showhold) with $e waiting ($HV_INSTALLED to $HV_CANDIDATE), so every run and the daily timer skip it. Declare exception held:$name <review-by> <reason>, or release the hold (policy.md)."
    fi
    e=""
    jadds e package "$name"
    jaddsn e installed "$HV_INSTALLED"
    jaddsn e candidate "$HV_CANDIDATE"
    jaddb e pending "$flag"
    if [ "$flag" = 1 ]; then jaddb e security "$HV_SECURITY"; fi
    jpush R_OWNERHOLDS "{$e}"
  done <<<"$hl"
  R_OWNERHOLDS="[$R_OWNERHOLDS]"
}

# Whether apt can fetch the installed build again (#582): apt-cache policy
# lists it from a source other than dpkg's status file. A build superseded
# in -updates is listed from the status file alone, and a reinstall then
# resolves to the candidate: an upgrade, outside every gate.
# A version line starts " *** " or five spaces and the version. A source
# line is seven spaces and its priority right-aligned in four columns, so
# one four or more characters wide (1000 and up, -100 and down) has seven
# leading spaces, and only -1 to -99 keep eight like 100 to 999 (noble's
# apt, Pin-Priority 1001, 32767, -10 and -1000; CR 1946, CR 1968).
# A package name and a version in Debian policy's characters, which a
# command quoted in single quotes can print as they are (CR 1955).
DEB_NAME_RE='^[a-z0-9][a-z0-9.+-]*$'
DEB_VERSION_RE='^[A-Za-z0-9][A-Za-z0-9.+~:-]*$'
installed_fetchable() {  # <package>: IF_STATE := yes, no, or empty when unread; IF_VERSION and IF_CANDIDATE
  local out line mine=0 src='^       +-?[0-9]+ '
  IF_STATE="" IF_VERSION="" IF_CANDIDATE=""
  have apt-cache || return 0
  capture out apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"} policy "$1"
  [ "$CAP_RC" -eq 0 ] || return 0
  while IFS= read -r line; do
    case $line in
      "  Candidate: "*) IF_CANDIDATE=${line#"  Candidate: "} ;;
      " *** "*)
        mine=1 IF_STATE=no
        read -r _ IF_VERSION _ <<<"$line" ;;
      "     "[!\ ]*) mine=0 ;;
      *)
        if [ "$mine" -eq 1 ] && [[ $line =~ $src ]]; then
          case $line in */var/lib/dpkg/status) ;; *) IF_STATE=yes ;; esac
        fi ;;
    esac
  done <<<"$out"
}

held_versions() {  # <package>: HV_INSTALLED, HV_CANDIDATE, and HV_SECURITY 1 when a newer version is in a -security suite
  local out line newer=1
  HV_INSTALLED="" HV_CANDIDATE="" HV_SECURITY=0
  have apt-cache || return 0
  capture out apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"} policy "$1"
  [ "$CAP_RC" -eq 0 ] || return 0
  while IFS= read -r line; do
    case $line in
      *"Installed: "*) HV_INSTALLED=${line#*Installed: } ;;
      *"Candidate: "*) HV_CANDIDATE=${line#*Candidate: } ;;
      " *** "*) newer=0 ;;
      *-security/*) if [ "$newer" -eq 1 ]; then HV_SECURITY=1; fi ;;
    esac
  done <<<"$out"
}

# An after reading that names its run splits each class's pending count
# beside it (#721). left_by_run: still at the version the run left installed
# (its before-versions), and pending in apply.sh's probe after the bulk,
# against the bulk's own lists, or held by the run for a step.
# published_since: every other package pending now, one the run upgraded
# with a newer candidate since, or one not pending against the bulk's lists.
# The dry run's selection isn't read: it was counted before the bulk's own
# refresh, so a package published between the two (#680's uncounted) would
# read as the run's. Each class's own count reads as it did. A run directory
# with no bulk line is no run, and adds nothing.
R_SPLIT_LEFT=null R_SPLIT_SINCE=null R_SINCE=""
SR_PACKAGES='"packages": \{"security": \[([^]]*)\], "updates": \[([^]]*)\], "esm": \[([^]]*)\], "third_party": \[([^]]*)\], "ubuntu_other": \[([^]]*)\]\}'
read_since_run() {
  local out s r a rest at="" iso f why="" notice="" before kept="" line name inst t i k n
  local l_sec=0 l_upd=0 l_esm=0 l_oth=0 p_sec=0 p_upd=0 p_esm=0 p_oth=0 o lb="" pb="" tpl=""
  local -a marks=() tp=()
  [ -n "$run" ] && [ "$postboot" -ne 1 ] || return 0
  capture out as_reader cat -- "$P_ROOT$run/steps"
  [ "$CAP_RC" -eq 0 ] || return 0
  while read -r s r a rest; do
    if [ "$s" = bulk ] && [[ $a =~ ^[0-9]+$ ]]; then at=$a; fi
  done <<<"$out"
  [ -n "$at" ] || return 0
  iso_utc iso "$at"
  f=$run/probe-after-bulk.json
  if [ "$SIM_OK" -ne 1 ]; then
    why="this reading's pending set wasn't read"
  else
    capture out as_reader cat -- "$P_ROOT$f"
    if [ "$CAP_RC" -ne 0 ] || ! [[ $out =~ $SR_PACKAGES ]]; then
      why="$f couldn't be read, or holds no pending set: the run stopped before apply.sh's probe after its bulk, or that probe failed (its .err). What the bulk left can't be told from what came since, so the counts aren't split"
    else
      for i in 1 2 3 4 5; do kept="$kept ${BASH_REMATCH[$i]}"; done
      kept=${kept//[\",]/ }
      capture before as_reader cat -- "$P_ROOT$run/before-versions"
      if [ "$CAP_RC" -ne 0 ]; then
        why="$run/before-versions couldn't be read, so what the run upgraded is unknown and the counts aren't split"
      fi
    fi
  fi
  if [ -z "$why" ]; then
    # Each package the run held for a step is the run's, though the probe
    # after the bulk didn't count it.
    capture out as_reader cat -- "$P_ROOT$run/holds"
    if [ "$CAP_RC" -eq 0 ]; then
      while read -r s name rest; do kept="$kept $name"; done <<<"$out"
    fi
    printf '%s\n' "$before" >"$P_TMP/sr-before"
    read -r -a marks <<<"$kept" || true
    printf '%s\n' ${marks[@]+"${marks[@]}"} >"$P_TMP/sr-kept"
    while IFS= read -r line; do
      case $line in
        "Inst "*)
          rest=${line#Inst }
          name=${rest%% *} inst=""
          rest=${rest#"$name"}
          case $rest in " ["*) inst=${rest#" ["} inst=${inst%%]*} ;; esac
          printf '%s\t%s\n' "$name" "$inst" ;;
      esac
    done <<<"$SIM_DIST_OUT" >"$P_TMP/sr-now"
    # dpkg names a Multi-Arch: same package with its architecture, and apt's
    # simulation doesn't: an unqualified name falls back to the first.
    out=$(awk -F '\t' '
      FILENAME == ARGV[1] { b[$1] = $2; seen[$1] = 1
        i = index($1, ":"); if (i > 1) { p = substr($1, 1, i - 1); if (!(p in sp)) sp[p] = $2 }
        next }
      FILENAME == ARGV[2] { k[$1] = 1; next }
      { v = ""; if ($1 in seen) v = b[$1]; else if ($1 in sp) v = sp[$1]
        if ($2 != v) print "P"; else if ($1 in k) print "L"; else print "P" }
    ' "$P_TMP/sr-before" "$P_TMP/sr-kept" "$P_TMP/sr-now") || out=""
    read -r -d '' -a marks <<<"$out" || true
    if [ "${#marks[@]}" -ne "${#PK_NAME[@]}" ]; then
      why="the simulation's packages couldn't be matched to the run's records, so the counts aren't split"
    fi
  fi
  if [ -z "$why" ]; then
    for i in ${PK_NAME[@]+"${!PK_NAME[@]}"}; do
      case ${PK_CLASS[$i]} in
        security) k=sec ;;
        updates) k=upd ;;
        esm) k=esm ;;
        third-party:*) k=tp tp+=("${marks[$i]}${PK_CLASS[$i]#third-party:}") ;;
        *) k=oth ;;
      esac
      [ "$k" = tp ] && continue
      if [ "${marks[$i]}" = L ]; then t=l_$k; else t=p_$k; fi
      printf -v "$t" '%s' "$((${!t} + 1))"
    done
    # Third-party counts by origin, as by_class has them.
    for o in ${tp[@]+"${tp[@]}"}; do
      t=${o#?}
      case $tpl in *"<$t>"*) continue ;; esac
      for k in L P; do
        n=0
        for s in ${tp[@]+"${tp[@]}"}; do
          if [ "$s" = "$k$t" ]; then n=$((n + 1)); fi
        done
        if [ "$n" -gt 0 ] && [ "$k" = L ]; then jaddn lb "${t//_/ }" "$n"; fi
        if [ "$n" -gt 0 ] && [ "$k" = P ]; then jaddn pb "${t//_/ }" "$n"; fi
      done
      tpl="$tpl<$t>"
    done
    R_SPLIT_LEFT="" R_SPLIT_SINCE=""
    jaddn R_SPLIT_LEFT security_lower_bound "$l_sec"
    jaddn R_SPLIT_LEFT updates "$l_upd"
    jaddn R_SPLIT_LEFT esm_visible "$l_esm"
    jaddn R_SPLIT_LEFT ubuntu_other "$l_oth"
    jadd R_SPLIT_LEFT third_party "{$lb}"
    R_SPLIT_LEFT="{$R_SPLIT_LEFT}"
    jaddn R_SPLIT_SINCE security_lower_bound "$p_sec"
    jaddn R_SPLIT_SINCE updates "$p_upd"
    jaddn R_SPLIT_SINCE esm_visible "$p_esm"
    jaddn R_SPLIT_SINCE ubuntu_other "$p_oth"
    jadd R_SPLIT_SINCE third_party "{$pb}"
    R_SPLIT_SINCE="{$R_SPLIT_SINCE}"
    n=0
    for k in ${marks[@]+"${marks[@]}"}; do
      if [ "$k" = P ]; then n=$((n + 1)); fi
    done
    if [ "$n" -gt 0 ]; then
      notice="$n published since the bulk at ${iso:-$at}: the next run takes them."
      # The pocket's Last-Modified only corroborates: it's one time for the
      # whole security pocket, and -updates and the origins have none.
      if [ "$p_sec" -gt 0 ] && [ -n "$LISTS_SEC_MTIME" ]; then
        iso_utc t "$LISTS_SEC_MTIME"
        if [ -n "$t" ]; then notice="$notice The security pocket last changed at $t."; fi
      fi
    fi
  fi
  R_SINCE=""
  jaddsn R_SINCE bulk_started "${iso:-}"
  jadds R_SINCE read_from "$f"
  jaddsn R_SINCE not_split "$why"
  jaddsn R_SINCE notice "$notice"
}

read_pending() {
  local o=""
  read_lists_age
  read_simulation
  read_esm
  read_language
  if [ "$SIM_OK" -ne 1 ]; then unjudged pending:blocked "the pending set couldn't be simulated"; fi
  read_dry_run
  read_holds
  read_since_run
  jadd o lists "{$R_LISTS}"
  if [ "$R_BYCLASS" != null ]; then
    R_BYCLASS=${R_BYCLASS#\{}
    R_BYCLASS=${R_BYCLASS%\}}
    jadd R_BYCLASS passed_over "$R_PASSED_OVER"
    if [ -n "$R_SINCE" ]; then
      jadd R_BYCLASS left_by_run "$R_SPLIT_LEFT"
      jadd R_BYCLASS published_since "$R_SPLIT_SINCE"
    fi
    R_BYCLASS="{$R_BYCLASS}"
  fi
  jadd o by_class "$R_BYCLASS"
  if [ -n "$R_SINCE" ]; then jadd o since_run "{$R_SINCE}"; fi
  jadd o packages "$R_PACKAGES"
  jadd o removals "$R_REMOVALS"
  jadd o blocked "$R_BLOCKED"
  jadd o phased "$R_PHASED"
  jadd o phasing "$R_PHASING"
  jadd o esm "$R_ESM"
  jadd o language "$R_LANG"
  jadd o dry_run "$R_DRY"
  jadd o hold_groups "[$R_HOLDGROUPS]"
  jadd o owner_holds "$R_OWNERHOLDS"
  R_PEND=$o
}

# --- impact -----------------------------------------------------------------
DS_UNITS="" KNOB_SERVICES="" KNOB_RESTARTERS="" KNOB_BACKUPS=""

unit_of_pid() {  # <var> <pid>: the systemd unit its cgroup names, or empty
  local _up_l _up_u=""
  if [ -r "$P_ROOT/proc/$2/cgroup" ]; then
    while IFS= read -r _up_l; do
      case $_up_l in 0::*) _up_u=${_up_l##*/} ;; esac
    done <"$P_ROOT/proc/$2/cgroup"
    case $_up_u in *.service | *.scope) ;; *) _up_u="" ;; esac
  fi
  printf -v "$1" '%s' "$_up_u"
}

# Which processes map a shared object from a pending package: Postgres needs
# a restart when its backends map libc6 or libxml2, even with its own
# package out of the set. MAPS_PAIRS keeps each "<unit>|<package>|<pid>".
MAPS_PAIRS=""
MAPS_READ=0    # whether they were read, or there was nothing to read them for
MAPS_FACTS=""  # the report's: a map=<unit> <package>... line per unit (#486)
read_maps() {
  local p f out line pid pkg u e w pairs="" ulist="" pk pids np lp
  local -a maps=()
  R_MAPS=null MAPS_FACTS=""
  MAPS_READ=0
  # An unsimulated set isn't an empty one: what maps it is unknown.
  if [ "$SIM_OK" -ne 1 ]; then
    not_read "which processes map a library in the set: the pending set couldn't be simulated"
    return 0
  fi
  if [ -z "${PEND// /}" ]; then
    R_MAPS='{"units": [], "note": "nothing pending"}'
    if [ "${#BK_NAME[@]}" -eq 0 ]; then
      MAPS_READ=1
      return 0
    fi
  fi
  if [ "$P_LIVE" -ne 1 ] || [ "$P_PRIV" = none ] || ! have dpkg-query; then
    not_read "which processes map a library in the set: needs root and a running system"
    return 0
  fi
  : >"$P_TMP/libs.tsv"
  : >"$P_TMP/libs.pat"
  # A package apt keeps back is no part of what a run touches, so no unit
  # below lists it: check_exposure alone reads which services map it (#820).
  for p in $PEND ${BK_NAME[@]+"${BK_NAME[@]}"}; do
    capture out dpkgq -L "$p"
    while IFS= read -r f; do
      case $f in
        *.so | *.so.[0-9]*)
          printf '%s\t%s\n' "$p" "${f#/usr}" >>"$P_TMP/libs.tsv"
          printf '%s\n' "${f#/usr}" >>"$P_TMP/libs.pat" ;;
      esac
    done <<<"$out"
  done
  if [ ! -s "$P_TMP/libs.pat" ]; then
    R_MAPS='{"units": [], "note": "no shared object in the pending set"}'
    MAPS_READ=1
    return 0
  fi
  for f in "$P_ROOT"/proc/[0-9]*/maps; do
    if [ -e "$f" ]; then maps+=("$f"); fi
  done
  if [ "${#maps[@]}" -eq 0 ]; then return 0; fi
  capture out as_root grep -H -o -F -f "$P_TMP/libs.pat" -- "${maps[@]}"
  if [ "$CAP_RC" -gt 1 ] && [ -z "$out" ]; then
    not_read "which processes map a library in the set: grep over /proc/*/maps failed as root"
    return 0
  fi
  # "<pid> <package>" once per pair; a /usr-less pattern matches either path.
  MAPS_READ=1
  printf '%s\n' "$out" >"$P_TMP/maps.out"
  out=$(awk 'NR == FNR { split($0, a, "\t"); pkg[a[2]] = a[1]; next }
    { i = index($0, ":"); path = substr($0, 1, i - 1); lib = substr($0, i + 1)
      if (!(lib in pkg)) next
      n = split(path, parts, "/"); k = parts[n - 1] " " pkg[lib]
      if (!(k in seen)) { seen[k] = 1; print k } }' "$P_TMP/libs.tsv" "$P_TMP/maps.out")
  while read -r pid pkg; do
    [ -n "$pid" ] || continue
    unit_of_pid u "$pid"
    MAPS_PAIRS="$MAPS_PAIRS ${u:-unknown}|$pkg|$pid"
    in_words "$pkg" "$PEND" || continue
    pairs="$pairs ${u:-unknown}|$pkg|$pid"
    in_words "${u:-unknown}" "$ulist" || ulist="$ulist ${u:-unknown}"
  done <<<"$out"
  local byunit=""
  for u in $ulist; do
    pk="" pids="" np=0
    for e in $pairs; do
      case $e in "$u|"*)
        p=${e#*|}
        pid=${p#*|}
        p=${p%%|*}
        in_words "$p" "$pk" || pk="$pk $p"
        if ! in_words "$pid" "$pids"; then
          pids="$pids $pid"
          np=$((np + 1))
        fi ;;
      esac
    done
    e=""
    jadds e unit "$u"
    jaddn e processes "$np"
    json_list w "$pk"
    jadd e packages "$w"
    if in_words "$u" "$DS_UNITS"; then jaddb e datastore 1; else jaddb e datastore 0; fi
    # Which of them the dry run's lane takes (#686): the security lane's
    # listed libsystemd0, mapped by PID 1 and Postgres, with no systemd
    # package in its selection. All stay listed, to compare lanes.
    if [ -n "$SEC_EXACT" ]; then
      lp=""
      for p in $pk; do
        if in_words "$p" "$SEC_EXACT"; then lp="$lp $p"; fi
      done
      json_list w "$lp"
      jadd e lane_packages "$w"
      if [ -n "$lp" ]; then jaddb e in_lane 1; else jaddb e in_lane 0; fi
    fi
    jpush byunit "{$e}"
    fact_line MAPS_FACTS map "$u$pk"
  done
  w=""
  jadd w units "[$byunit]"
  if [ -n "$SEC_EXACT" ]; then jadds w lane "$lane"; fi
  jadds w source "/proc/*/maps, read as root, against each pending package's shared objects"
  R_MAPS="{$w}"
}

# A third-party origin carrying a serving runtime (#464): a pending package
# from a non-Ubuntu origin whose shared object a running service maps puts
# that origin's whole pending set at security, not maintenance. It reads
# read_maps' pairs, never a second process scan. Whether a process listens
# isn't there (ss -Hltn names no pid), so a process in a .service unit, a
# daemon or a worker, stands in; a session's .scope, or a process whose unit
# can't be read, doesn't. The map matches shared objects only, so a runtime
# that's one executable with none of its own (NodeSource's node) isn't seen.
# What apt keeps back of an origin's, and the first cause it names.
EB_N=0 EB_NAMES="" EB_WHY="" EB_DEP=""
exposure_kept() {  # <origin, _ for spaces>
  local i
  EB_N=0 EB_NAMES="" EB_WHY="" EB_DEP=""
  for i in ${BK_CLASS[@]+"${!BK_CLASS[@]}"}; do
    [ "${BK_CLASS[$i]}" = "third-party:$1" ] || continue
    EB_N=$((EB_N + 1)) EB_NAMES="$EB_NAMES ${BK_NAME[$i]}"
    if [ -z "$EB_DEP" ] && [ -n "${BK_DEP[$i]}" ]; then EB_DEP=${BK_DEP[$i]} EB_WHY=${BK_WHY[$i]}; fi
    [ -n "$EB_WHY" ] || EB_WHY=${BK_WHY[$i]}
  done
}

# One that no lane can close (#820): apt keeps back a package the service
# maps, so the maintenance lane leaves it, and the origin's own lane is
# refused (origin_left). Where what it maps upgrades cleanly, the maintenance
# lane closes it, and that's exposure:<origin> (CR 5371). Reported with what apt waits for and the owner's two decisions, never
# the lane. The exception stays exposure:<origin>, so one line covers it
# whichever way the pending set reads.
exposure_blocked() {  # <origin, _ for spaces> <the knob's key> <units> <mapped packages> <pending>: 1 when it maps none that's kept back
  local i m names=$EB_NAMES why=$EB_WHY dep=$EB_DEP out="" line cand="" newest="" cls="" have_v="" o=${1//_/ } bn=$EB_N s=s hit=0
  for i in $4; do
    if in_words "$i" "$names"; then hit=1; fi
  done
  [ "$hit" -eq 1 ] || return 1
  [ "$bn" -ne 1 ] || s=""
  m="Running services map the third-party origin $o's $4: $3. So its pending set is a security exposure, not maintenance (impact.md), and no lane can close it: apt keeps back $bn package$s of its,$names${why:+ ($why)}."
  if [ -n "$dep" ] && have apt-cache; then
    capture out apt_env apt-cache "${APT_OPTS[@]}" ${LISTS_OPT[@]+"${LISTS_OPT[@]}"} policy "$dep"
    # apt lists the versions newest first, whatever a pin prefers.
    while IFS= read -r line; do
      case $line in
        "  Installed: "*) have_v=${line#  Installed: } ;;
        "  Candidate: "*) cand=${line#  Candidate: } ;;
        " *** "* | "     "[!\ ]*)
          line=${line# \*\*\*}
          read -r newest line <<<"$line"
          break ;;
      esac
    done <<<"$out"
    if [ -n "$newest" ] && [ "$newest" != "$cand" ]; then
      policy_classes cls "${out/  Candidate: $cand/  Candidate: $newest}" "$POLICY_OUT"
      read -r _ _ cls <<<"$cls"
      cls=${cls#third-party:}
      cls=${cls//_/ }
    fi
  fi
  if [ -n "$cand" ] && [ -n "$newest" ] && [ "$newest" != "$cand" ]; then
    m="$m apt lists $dep $newest${cls:+ from $cls}, and the host's pins choose $cand. The owner decides: pin $dep to that source too, which gives every package that uses it that source's build, and its security fixes from there; or"
  elif [ -n "$dep" ] && in_words "$dep" "$BK_HELD"; then
    m="$m The owner holds $dep at ${have_v:-its installed release} (apt-mark hold), and apt has ${cand:-a newer one}. The owner decides: release that hold, which upgrades it for every package that uses it; or"
  elif [ -n "$dep" ] && [ -n "$cand" ] && [ "$cand" != "$have_v" ] && [ "$cand" != "(none)" ]; then
    m="$m apt has $dep $cand and can't install it either as things stand. The owner decides: change what keeps that back (apt-get -s install $dep says what); or"
  elif [ -n "$dep" ]; then
    m="$m No source apt reads has a newer $dep, so it waits on the origin or on a source for one. Until then the owner decides whether to accept it:"
  else
    m="$m The owner decides: change the pin or the hold that keeps it back; or"
  fi
  m="$m declare exception exposure:$2 <review-by> <reason>, and stay on the installed release until then (policy.md)."
  if [ "$5" -gt 0 ]; then m="$m The $5 of its packages in the pending set upgrade without it."; fi
  finding risk "exposure-blocked:$2" "exposure:$2" "$m"
}

check_exposure() {
  local e u p c i j n key pol val s tpm=" " seen=" "
  local -a eo=() eu=() ep=() f=()
  # Each third-party package's origin, built once: a lookup per pair over
  # every pending package cost seconds on bash 3.2 at a few thousand pairs
  # (CR 1962). An origin the knob can't name, a first party one, is left out
  # (CR 1959). Neither a package name nor a class holds a space.
  for i in ${PK_NAME[@]+"${!PK_NAME[@]}"}; do
    c=${PK_CLASS[$i]}
    case $c in third-party:?*) c=${c#third-party:} ;; *) continue ;; esac
    if in_words "${c//_/ }" "$FIRST_PARTY_ORIGINS"; then continue; fi
    tpm="$tpm${PK_NAME[$i]}|$c "
  done
  for i in ${BK_CLASS[@]+"${!BK_CLASS[@]}"}; do
    c=${BK_CLASS[$i]}
    case $c in third-party:?*) tpm="$tpm${BK_NAME[$i]}|${c#third-party:} " ;; esac
  done
  [ -n "${tpm// /}" ] || return 0
  for e in $MAPS_PAIRS; do
    u=${e%%|*} p=${e#*|}
    p=${p%%|*}
    case $u in *.service) ;; *) continue ;; esac
    case $seen in *" $u|$p "*) continue ;; esac
    seen="$seen$u|$p "
    case $tpm in *" $p|"*) ;; *) continue ;; esac
    c=${tpm#*" $p|"}
    c=${c%% *}
    j=""
    for i in ${eo[@]+"${!eo[@]}"}; do
      if [ "${eo[$i]}" = "$c" ]; then j=$i; fi
    done
    if [ -z "$j" ]; then
      j=${#eo[@]}
      eo+=("$c") eu+=(" ") ep+=(" ")
    fi
    in_words "$u" "${eu[$j]}" || eu[j]="${eu[$j]}$u "
    in_words "$p" "${ep[$j]}" || ep[j]="${ep[$j]}$p "
  done
  for j in ${eo[@]+"${!eo[@]}"}; do
    c=${eo[$j]}
    exposure_kept "$c"
    n=0
    for i in ${PK_CLASS[@]+"${!PK_CLASS[@]}"}; do
      if [ "${PK_CLASS[$i]}" = "third-party:$c" ]; then n=$((n + 1)); fi
    done
    # As the knob names it: its o= field, or a site apt lists it at.
    key="" pol="" val=""
    for e in ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}; do
      IFS=$KNOB_US read -r -a f <<<"$e"
      if [ "${f[0]}" = "$c" ]; then key=${f[0]} pol=${f[1]} val=${f[2]-}; break; fi
      case ${f[0]} in *.*) ;; *) continue ;; esac
      for i in ${THIRD_PARTY[@]+"${THIRD_PARTY[@]}"}; do
        if [ "$i" = "$c|${f[0]}" ] && [ -z "$key" ]; then key=${f[0]} pol=${f[1]} val=${f[2]-}; fi
      done
    done
    s=s
    [ "$n" -ne 1 ] || s=""
    u=${eu[$j]# } p=${ep[$j]# }
    # Pinned or held, the line itself is the owner's decision, and says so.
    case $pol in pin | hold) ;; *)
      if exposure_blocked "$c" "${key:-$c}" "${u% }" "${p% }" "$n"; then continue; fi ;;
    esac
    e="$n package$s pending from the third-party origin ${c//_/ }"
    [ "$EB_N" -eq 0 ] || e="$e, $EB_N more that apt keeps back (pending.blocked)"
    e="$e, and running services map its ${p% }: ${u% }. So its pending set is a security exposure, not maintenance (impact.md)."
    case $pol in
      follow) if [ "$EB_N" -gt 0 ]; then
        e="$e The knob follows it, which takes it only in the maintenance lane, at the host's cadence. Expedite it there: a dated window line from date -u (#421), then apply.sh --lane maintenance with the owner's approval. The origin's own lane is refused while apt keeps back any of its."
      else
        e="$e The knob follows it, which takes it only in the maintenance lane, at the host's cadence. Expedite it: a dated window line from date -u (#421), then apply.sh --lane origin:$key with the owner's approval (policy.md, a pre-announced security release)."
      fi ;;
      pin) e="$e The knob pins it at $val, so no lane takes the set: the exposure stays until the owner moves the pin (policy.md)." ;;
      hold) e="$e The knob holds it ($val), so no lane takes the set: the exposure stays until the owner lifts the hold (policy.md)." ;;
      *) e="$e No knob line names it (the origin:${c//_/ } finding), so no lane takes the set: follow it to have an expedite path (knob.md)." ;;
    esac
    finding risk "exposure:${key:-$c}" "exposure:${key:-$c}" "$e"
  done
}

PG_CLUSTERS=""  # " ver/name/port/status/logfile ..."
# One record per database, its fields split on the unit separator: a name
# may hold a space, a '*' or a '|', so it's never split on IFS or globbed.
PG_ROWS=()     # ver/name db writes stats_reset own_tables created started sessions
PG_READ=""      # " ver/name ...": clusters whose catalogs were read
read_pg_clusters() {
  local out line ver name port status owner dir log
  PG_CLUSTERS=""
  live_cmd pg_lsclusters || return 1
  capture out pg_lsclusters -h
  [ "$CAP_RC" -eq 0 ] || return 1
  while IFS= read -r line; do
    read -r ver name port status owner dir log <<<"$line"
    [ -n "$ver" ] || continue
    PG_CLUSTERS="$PG_CLUSTERS $ver/$name/$port/${status%%,*}/$log"
  done <<<"$out"
  return 0
}

# The creation dates need pg_stat_file, which a role that isn't a superuser
# may not run, and Postgres checks that before the query runs, so a CASE
# around it doesn't help (measured on 16). Refused, pg_databases asks again
# without it: only the dates are lost.
PG_Q_HEAD="select d.datname, pg_database_size(d.oid), coalesce(s.tup_inserted + s.tup_updated + s.tup_deleted, 0), coalesce(extract(epoch from s.stats_reset)::bigint::text, ''), d.datcollate, coalesce(to_jsonb(d) ->> 'datlocprovider', 'c'), coalesce(to_jsonb(d) ->> 'datcollversion', ''), coalesce(case when d.datname = current_database() then (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p', 'm') and n.nspname <> 'information_schema' and n.nspname !~ '^pg_')::text end, '')"
PG_Q_TAIL="extract(epoch from pg_postmaster_start_time())::bigint, coalesce(to_jsonb(s) ->> 'sessions', '') from pg_database d left join pg_stat_database s on s.datid = d.oid where not d.datistemplate order by 1"
PG_Q="$PG_Q_HEAD, coalesce(extract(epoch from (pg_stat_file('base/' || d.oid || '/PG_VERSION', true)).modification)::bigint::text, ''), $PG_Q_TAIL"
PG_Q_PLAIN="$PG_Q_HEAD, '', $PG_Q_TAIL"

# Fields split on the unit separator, not a tab: a tab is IFS whitespace, so
# an empty stats_reset would vanish and shift every field after it. In order:
# name, size, writes, stats_reset, collate, provider, collversion; then
# own_tables, the connected database's own tables, so only postgres's row has
# it (the default database, where an app may keep its tables); created,
# PG_VERSION's mtime (empty outside the default tablespace); the server's
# start; and the sessions since the statistics were reset (Postgres 14 on).
# datlocprovider and datcollversion came with Postgres 15: read through
# to_jsonb, they're null on 14 (jammy's), where naming them fails the whole
# query. Before 15 every database's provider was libc, so a missing one
# reads c.
pg_databases() {  # <port>: rows of PG_Q, as the postgres user; of PG_Q_PLAIN when pg_stat_file is refused
  local _pd_rc=0
  as_user postgres psql -XAtq -F "$KNOB_US" -p "$1" -d postgres -c "$PG_Q" 2>"$P_TMP/pg_q.err" || _pd_rc=$?
  if [ "$_pd_rc" -ne 0 ] && grep -q pg_stat_file "$P_TMP/pg_q.err"; then
    as_user postgres psql -XAtq -F "$KNOB_US" -p "$1" -d postgres -c "$PG_Q_PLAIN"
    return
  fi
  cat "$P_TMP/pg_q.err" >&2
  return "$_pd_rc"
}

# Each cluster's databases, with collation and activity, and any database no
# datastore line names: the recovery point wouldn't cover it.
read_datastores() {
  local r e c out db size writes reset coll prov cver own created started sess dbs d declared="" cls="" ver name port status what
  local -a df=()
  R_DS=""
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a df <<<"$r"
    if [ "${df[0]}" = postgres ]; then declared="$declared ${df[2]}"; fi
  done
  if ! read_pg_clusters; then
    # Without pg_lsclusters there's no cluster to hold one.
    if have pg_lsclusters; then unjudged_all database: "pg_lsclusters couldn't be read"; fi
    jadd R_DS postgres null
    return 0
  fi
  for c in $PG_CLUSTERS; do
    IFS=/ read -r ver name port status _ <<<"$c"
    e="" dbs=""
    jadds e cluster "$ver/$name"
    jaddn e port "$port"
    jadds e status "$status"
    if [ "$status" = online ]; then
      capture out pg_databases "$port"
      if [ "$CAP_RC" -eq 0 ]; then
        PG_READ="$PG_READ $ver/$name"
        while IFS=$KNOB_US read -r db size writes reset coll prov cver own created started sess; do
          [ -n "$db" ] || continue
          d=""
          jadds d name "$db"
          jaddn d size_bytes "$size"
          jaddn d writes_since_stats_reset "$writes"
          jaddn d stats_reset "$reset"
          jaddsn d collate "$coll"
          jaddsn d provider "$prov"
          jaddsn d collversion "$cver"
          if [ -n "$own" ]; then jaddn d own_tables "$own"; fi
          jaddn d created "$created"
          jaddn d sessions_since_stats_reset "$sess"
          jpush dbs "{$d}"
          PG_ROWS+=("$ver/$name$KNOB_US$db$KNOB_US${writes:-0}$KNOB_US${reset:-}$KNOB_US${own:-}$KNOB_US${created:-}$KNOB_US${started:-}$KNOB_US${sess:-}")
          case $db in template0 | template1) continue ;; esac
          what="$db,"
          if [ "$db" = postgres ]; then
            is_int "$own" || unjudged database:postgres "whether it holds tables of its own wasn't read"
            if ! is_int "$own" || [ "$own" -eq 0 ]; then continue; fi
            what="its postgres database, with $own tables of its own,"
          fi
          if ! in_words "$db" "$declared"; then
            finding knob "database:$db" "database:$db" "The $ver/$name cluster holds $what which no datastore line names, so the recovery point wouldn't cover it. Name it in a datastore postgres line (knob.md)."
          fi
        done <<<"$out"
        jadd e databases "[$dbs]"
      else
        unjudged_all database: "the $ver/$name cluster's databases couldn't be read: ${CAP_ERR:-psql as postgres failed}"
        jadd e databases null
        jadds e unread "${CAP_ERR:-psql as postgres failed}"
      fi
    else
      unjudged_all database: "the $ver/$name cluster is $status, so its databases weren't read"
    fi
    jpush cls "{$e}"
  done
  jadd R_DS postgres "[$cls]"
}

cmdline_of() {  # <var> <pid>
  local _ca
  _ca=$(tr '\0' ' ' <"$P_ROOT/proc/$2/cmdline" 2>/dev/null) || _ca=""
  printf -v "$1" '%s' "${_ca% }"
}

# A process's arguments as live_args emits them, by the name rule in
# _probe-lib.sh's redact_word (#698), read from the NUL-separated argv so a
# value holding a space stays one value; an element holding whitespace, a
# wrapper's script string or an argv rewritten as one string, is read by its
# lines and words, and its quotes, too (CR 2768, CR 2785, #707). One that
# names a secret is one value, redacted whole; one whose last word names a
# secret takes the next element as its value, an auth one only if
# secret_next says it's a secret's (#730); and a URL's userinfo or
# parameter is redacted across the whole element first, spaces and all
# (CR 2832, CR 2833, CR 2840). Every element is read up to ARGS_MAX bytes,
# cut back to its last whole word, and the argv up to ARGS_MAX in all: what's
# left is marked <...>, so a local user's argv can't stall the probe
# (CR 2835, CR 2839, CR 2841). cmdline_of stays whole for the probe's reads.
ARGS_MAX=16384
redacted_cmdline_of() {  # <var> <pid>
  local _rc_w _rc_out="" _rc_next=0 _rc_cut _rc_pc=0 _rc_was _rc_k
  local -a _rc_a=()
  while IFS= read -r -d '' _rc_w || [ -n "$_rc_w" ]; do
    _rc_a+=("$_rc_w")
  done 2>/dev/null <"$P_ROOT/proc/$2/cmdline" || true
  for _rc_w in ${_rc_a[@]+"${_rc_a[@]}"}; do
    if [ "${#_rc_out}" -gt "$ARGS_MAX" ]; then
      _rc_out="$_rc_out <...>"
      break
    fi
    _rc_cut=0
    if [ "${#_rc_w}" -gt "$ARGS_MAX" ]; then
      _rc_w=${_rc_w:0:$ARGS_MAX} _rc_cut=1
      case $_rc_w in
        *[$' \t\n']*) _rc_w=${_rc_w%[$' \t\n']*} ;;
        *) _rc_w="" ;;
      esac
    fi
    _rc_k=0
    if [ "$_rc_next" -eq 2 ]; then
      _rc_next=0
      secret_next "$_rc_w" || _rc_k=$?
      [ "$_rc_k" -ne 0 ] || _rc_next=1
    fi
    if [ "$_rc_next" -eq 1 ] && secret_pair_name "$_rc_w"; then _rc_next=0; fi
    if [ "$_rc_next" -eq 1 ]; then
      _rc_next=0
      _rc_out="$_rc_out <redacted>"
      continue
    fi
    redact_url _rc_w "$_rc_w"
    RS_OUT="" RS_Q="" RS_NEXT=0 RS_LIST=0 RS_WRAP="" RS_WHOLE=1 RS_SCANNED=0
    redact_word "$_rc_w"
    _rc_next=$RS_NEXT
    # A lone = or : leaves an auth name's value to the next (CR 3266).
    [ "$_rc_k" -ne 3 ] || _rc_next=2
    # #712's forms, over what it shows, from where the last element left
    # them: a name that ends one takes the next as its value.
    _rc_was=$RS_OUT
    redact_pairs RS_OUT "$RS_OUT" "$_rc_pc"
    _rc_pc=1
    # An element all inside the last one's value shows nothing.
    [ -n "$RS_OUT" ] || [ -z "$_rc_was" ] || continue
    # A short value's <redacted> is longer than it: cut back to ARGS_MAX.
    if [ "${#RS_OUT}" -gt "$ARGS_MAX" ]; then
      RS_OUT=${RS_OUT:0:$ARGS_MAX} _rc_cut=1
      RS_OUT=${RS_OUT% *}
    fi
    if [ "$_rc_cut" -eq 1 ] && [[ $RS_OUT != *"<...>" ]]; then RS_OUT="${RS_OUT:+$RS_OUT }<...>"; fi
    if [ "$RP_JOIN" -eq 1 ]; then _rc_out="$_rc_out$RS_OUT"; else _rc_out="$_rc_out $RS_OUT"; fi
  done
  # Without the empty elements a rewritten argv is padded with.
  while [[ $_rc_out == *" " ]]; do _rc_out=${_rc_out% }; done
  printf -v "$1" '%s' "${_rc_out# }"
}

# Live arguments come from /proc/<pid>/cmdline, never the journal, which keeps
# every start's arguments (wslcb quoted earlyoom's boot-time block).
read_cmdlines() {
  local f pid comm args svc e
  R_ARGS=""
  for f in "$P_ROOT"/proc/[0-9]*/comm; do
    [ -r "$f" ] || continue
    IFS= read -r comm <"$f" || true
    [ "$comm" = earlyoom ] || continue
    pid=${f%/comm}
    pid=${pid##*/}
    redacted_cmdline_of args "$pid"
    e=""
    jadds e process earlyoom
    jaddn e pid "$pid"
    jadds e args "$args"
    jadds e source "/proc/$pid/cmdline"
    jpush R_ARGS "{$e}"
  done
  for svc in $KNOB_SERVICES; do
    unit_show "$svc" MainPID || continue
    pid=$U_MainPID
    if is_int "$pid" && [ "$pid" -gt 0 ] && [ -r "$P_ROOT/proc/$pid/cmdline" ]; then
      redacted_cmdline_of args "$pid"
      e=""
      jadds e process "$svc"
      jaddn e pid "$pid"
      jadds e args "$args"
      jadds e source "/proc/$pid/cmdline"
      jpush R_ARGS "{$e}"
    fi
  done
}

ordering_ok() {  # <datastore unit> <After= list>
  case " $2 " in *" $1 "*) return 0 ;; esac
  case $1 in postgresql@*) case " $2 " in *" postgresql.service "*) return 0 ;; esac ;; esac
  return 1
}

# Whether a service's processes run a binary dpkg has since replaced:
# /proc/<pid>/exe reads "<path> (deleted)" until it restarts, whatever an
# earlier run or unattended-upgrades installed (#699). Every process in the
# unit's cgroup and the cgroups below it, as apply.sh's read_stale lists
# them through reboot_pids, not its MainPID alone, which a wrapper or a
# oneshot's RemainAfterExit leaves elsewhere (CR 2778, CR 2784); what
# needrestart passes over, such as a memfd exec, isn't stale (CR 2776).
# true; false; or null with no process, a cgroup that can't be read, or a
# link neither the user nor root can read and none stale. Another user's
# link is "Permission denied" without root.
exe_deleted() {  # <var> <unit>
  local _ed_pids _ed_p _ed_x _ed_v=null _ed_unread=0 _ed_stale=""
  # reboot_pids reads the caller's CGROUP_DIR: the probe's, under its root.
  local CGROUP_DIR=$P_ROOT/sys/fs/cgroup
  reboot_pids _ed_pids "$2" || _ed_unread=1
  for _ed_p in $_ed_pids; do
    _ed_x=$(readlink -- "$P_ROOT/proc/$_ed_p/exe" 2>/dev/null) ||
      _ed_x=$(as_root readlink -- "$P_ROOT/proc/$_ed_p/exe" 2>/dev/null) || _ed_x=""
    case $_ed_x in
      "") _ed_unread=1 ;;
      *" (deleted)")
        if deleted_passed_over "$_ed_x"; then
          [ "$_ed_v" = true ] || _ed_v=false
        else
          _ed_v=true
          in_words "${_ed_x% (deleted)}" "$_ed_stale" || _ed_stale="$_ed_stale ${_ed_x% (deleted)}"
        fi ;;
      *) [ "$_ed_v" = true ] || _ed_v=false ;;
    esac
  done
  if [ "$_ed_v" = false ] && [ "$_ed_unread" -eq 1 ]; then _ed_v=null; fi
  # With no process, it runs no replaced binary: only an unread one counts.
  if [ "$_ed_v" = null ] && [ "$_ed_unread" -eq 1 ]; then unjudged "stale-binary:$2" "the binary $2 runs couldn't be read"; fi
  if [ "$_ed_v" = true ]; then
    finding risk "stale-binary:$2" "" "$2 still runs${_ed_stale}, which an upgrade has since replaced (/proc/<pid>/exe reads deleted): the installed version hasn't taken effect for it. Restart it, or take the reboot, with the owner's approval (reboot-and-record.md section 4)."
  fi
  printf -v "$1" '%s' "$_ed_v"
}

# Each runbook service: its ordering on every data store, and what Requires= it.
read_services() {
  local svc e ds bad w
  R_SVC=""
  for svc in $KNOB_SERVICES; do
    e=""
    jadds e unit "$svc"
    if unit_show "$svc" After RequiredBy BoundBy Result NRestarts ActiveState; then
      jadds e active_state "$U_ActiveState"
      jaddsn e result "$U_Result"
      jaddn e restarts "$U_NRestarts"
      exe_deleted w "$svc"
      jadd e exe_deleted "$w"
      bad=""
      for ds in $DS_UNITS; do
        # A service that is itself the data store, as co-index's Qdrant is.
        [ "$ds" != "$svc" ] || continue
        ordering_ok "$ds" "$U_After" || bad="$bad $ds"
      done
      json_list w "$bad"
      jadd e missing_after "$w"
      json_list w "$U_RequiredBy $U_BoundBy"
      jadd e required_by "$w"
      if [ -n "$bad" ]; then
        finding risk "ordering:$svc" "ordering:$svc" "$svc has no After= on${bad}: its first start after a boot succeeds only by luck, whatever its last start did (CannObserv/address-validator#239). Add After=, not Wants=."
      fi
    else
      unjudged "stale-binary:$svc" "systemctl show $svc couldn't be read"
      unjudged "ordering:$svc" "systemctl show $svc couldn't be read"
      jadd e active_state null
    fi
    jpush R_SVC "{$e}"
  done
}

# Each depends line: the unit a data store needs up first, and whether the
# data store is ordered After= it (#384). broker's Redis binds the tailnet
# address and needs tailscaled; a service line naming tailscaled would draw
# ordering: the wrong way round, since tailscaled has no After= on Redis.
R_DEPENDS=""
read_depends() {
  local r ds u e
  local -a f=()
  R_DEPENDS=""
  for r in ${KNOB_DEPENDS[@]+"${KNOB_DEPENDS[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name ds "${f[0]}"
    unit_name u "${f[1]}"
    e=""
    jadds e datastore "$ds"
    jadds e unit "$u"
    if ! in_words "$ds" "$DS_UNITS"; then
      jadd e after null
      finding knob "depends:$ds:$u" "" "The knob's depends line ${f[2]} names $ds, which no datastore line declares: depends is a data store's own dependency."
    elif unit_show "$ds" After; then
      if ordering_ok "$u" "$U_After"; then
        jaddb e after 1
      else
        jaddb e after 0
        finding risk "depends:$ds:$u" "depends:$ds:$u" "$ds has no After= on $u, which it needs up first: its first start after a boot succeeds only by luck. Add After=$u to it (with Wants= where nothing else starts $u)."
      fi
    else
      unjudged "depends:$ds:$u" "systemctl show $ds couldn't be read"
      jadd e after null
    fi
    jpush R_DEPENDS "{$e}"
  done
}

# What runs a unit's Exec lines can restart: a systemctl start or restart on
# the line, or in a script it runs. Comment lines don't count: replicator's
# notifier mentions `systemctl status` in one.
RESTART_RE='systemctl[^#]*(start|restart|try-restart|reload-or-restart)'

# Programs that start no unit, whatever their arguments, and the shell
# builtins an inline command may use.
INERT_PROGS="curl wget logger systemd-cat true echo printf"
SHELL_BUILTINS=": [ test exit"

# Whether an inline command (sh -c '...') restarts anything, read as simple
# commands: 0 when it can, 1 when each command word was read and can't, 2
# when one couldn't be, with IV_WHY saying which (CR 205). A path runs a
# script, read like any other, a relative one against the unit's
# WorkingDirectory= as an Exec line's is (#484 site 1, #418); a bare name
# must start nothing. Every script that matches is read and recorded through
# ur_match, its caller's, not the first alone (#419's shape), so a 0 can
# come with an unread one too, and the unread one is still named.
inline_verdict() {  # <command> [<working directory>]
  local cmd=$1 wd=${2-} seg w i rc=1 v hit=0
  local -a ws=()
  IV_WHY=""
  cmd=${cmd//[\'\"]/ }
  cmd=${cmd//&&/$'\n'}
  cmd=${cmd//||/$'\n'}
  cmd=${cmd//[;&|()]/$'\n'}
  while IFS= read -r seg; do
    read -r -a ws <<<"$seg" || true
    i=0
    while [ "$i" -lt "${#ws[@]}" ] && case ${ws[$i]} in *=* | exec | command | nohup) true ;; *) false ;; esac; do i=$((i + 1)); done
    [ "$i" -lt "${#ws[@]}" ] || continue
    w=${ws[$i]}
    case $w in
      */*)
        v=0
        script_verdict "$w" "$wd" || v=$?
        case $v in
          0) hit=1 && ur_match ;;
          2) IV_WHY=$SV_WHY rc=2 ;;
        esac ;;
      *)
        if ! in_words "$w" "$INERT_PROGS $SHELL_BUILTINS"; then
          IV_WHY="$w, a command it can't read"
          rc=2
        fi ;;
    esac
  done <<<"$cmd"
  [ "$hit" -eq 0 ] || return 0
  return $rc
}

# What one option word does to an interpreter's arguments (#484 site 2),
# its letters read one by one as each one's getopt reads them, so a
# combined -um or -ec is read as its parts. OC := flag; inline (a shell's
# -c: the command follows); code (another language's code on the command
# line, which the scan doesn't read); or module (Python's -m, with OC_MOD
# the module when it's attached). OC_SKIP := how many words after it are
# its options' values: bash -o and --rcfile, perl -I, node -r, Python's -X
# and --check-hash-based-pycs. A value read as the script was read as a path.
opt_word() {  # <sh, python, perl, ruby or node> <word>
  local w=$2 c rest k=1
  OC=flag OC_MOD="" OC_SKIP=0
  case $1:$w in
    sh:+[oO] | sh:--rcfile | sh:--init-file | python:--check-hash-based-pycs | node:-r | node:--require) OC_SKIP=1 && return 0 ;;
    node:-e | node:--eval | node:-p | node:--print) OC=code && return 0 ;;
    *:--* | node:*) return 0 ;;
  esac
  while [ "$k" -lt "${#w}" ]; do
    c=${w:k:1} rest=${w:k+1}
    k=$((k + 1))
    case $1:$c in
      sh:c) OC=inline ;;
      sh:[oO]) OC_SKIP=$((OC_SKIP + 1)) ;;
      python:m) OC=module OC_MOD=$rest && return 0 ;;
      python:c | perl:[eE] | ruby:e) OC=code && return 0 ;;
      # perl's and ruby's -x take a directory attached or none, never the
      # next word, which is the script (CR 888).
      python:[XWQ] | perl:[IMm] | ruby:[rICE])
        if [ -z "$rest" ]; then OC_SKIP=$((OC_SKIP + 1)); fi
        return 0 ;;
      # -l and -0 take octal digits, attached: -l0e is -l0, then -e.
      perl:[l0]) while [[ ${w:k:1} == [0-9] ]]; do k=$((k + 1)); done ;;
    esac
  done
}

# Whether a script restarts anything: 0 when it can, 1 when it's read and
# can't, 2 when it can't be read, with SV_WHY saying why. One level deep: a
# script it calls in turn isn't followed, so a restart two scripts down is
# missed (CR 208). A relative path is read where systemd runs it, against
# the unit's WorkingDirectory= (#418); one it can't place stays unread. Every
# line but a comment counts, a docstring's too, since a restarter missed runs
# unstopped through a data-store step; SV_MATCH names every line that
# matched, three of them with their text and the count of the rest, so the
# owner can tell a call from a mention and none is declared away unread
# (#419). SV_PATH is the path it read.
script_verdict() {  # <path> [<working directory>]
  local p=$1 wd=${2-} rc=0 m n k=0 at="" texts=""
  SV_WHY="" SV_MATCH="" SV_PATH=""
  case $1 in
    *%*) SV_WHY="$1, a path with a specifier" && return 2 ;;
    /*) ;;
    *)
      case $wd in
        "") SV_WHY="$1, a path relative to a working directory the unit doesn't set" && return 2 ;;
        *%*) SV_WHY="$1, a path relative to its working directory $wd, which has a specifier" && return 2 ;;
        /*) p=${wd%/}/${1#./} ;;
        "~"*) SV_WHY="$1, a path relative to its working directory $wd, in a home directory the scan doesn't resolve" && return 2 ;;
        *) SV_WHY="$1, a path relative to its working directory $wd, which the scan doesn't resolve" && return 2 ;;
      esac ;;
  esac
  # grep -I reads a binary as no match (1), and exits 2 on an error.
  as_reader grep -qI '' "$P_ROOT$p" 2>/dev/null || rc=$?
  case $rc in
    0) ;;
    1) SV_WHY="$p, a binary" && return 2 ;;
    *) SV_WHY="$p, which couldn't be read" && return 2 ;;
  esac
  SV_PATH=$p
  while IFS= read -r m; do
    n=${m%%:*} m=${m#*:}
    if [[ $m =~ ^[[:space:]]*# ]]; then continue; fi
    k=$((k + 1))
    [ "$k" -le 3 ] || continue
    m=${m#"${m%%[![:space:]]*}"}
    if [ "${#m}" -gt 120 ]; then m="${m:0:117}..."; fi
    if [ "$k" -eq 1 ]; then SV_MATCH=$m at=$n; fi
    texts="${texts:+$texts; }line $n: $m"
    if [ "$k" -gt 1 ]; then at="$at, $n"; fi
  done < <(as_reader grep -nE "$RESTART_RE" "$P_ROOT$p" 2>/dev/null || true)
  case $k in
    0) return 1 ;;
    1) SV_MATCH="$p, which matches at line $at: $SV_MATCH" ;;
    2 | 3) SV_MATCH="$p, which matches at lines ${at%, *} and ${at##*, } ($texts)" ;;
    *) SV_MATCH="$p, which matches at lines $at and $((k - 3)) more ($texts)" ;;
  esac
  return 0
}

# Whether an OnFailure= target starts or restarts anything (#351). A unit
# that isn't a service can't be read from Exec lines, and stays a restarter
# (CR 199). 0 when it can restart, 1 when it can't, 2 when that couldn't be
# read, with OF_WHY saying what, and OF_MATCH the script line that matched.
onfailure_restarts() {  # <target unit>
  local rc=0
  OF_WHY="" OF_MATCH=""
  case $1 in
    *.service) ;;
    *)
      OF_WHY="its OnFailure= target $1 isn't a service, so what it does can't be read from Exec lines"
      return 2 ;;
  esac
  unit_restarts "$1" "its OnFailure= target $1" || rc=$?
  OF_WHY=$UR_WHY OF_MATCH=$UR_MATCH
  return $rc
}

# Whether what a service runs starts or restarts anything: its unit file,
# its template's, their drop-ins, and what each Exec line runs. It's cleared
# only when everything it runs was read, one script deep: an interpreter's
# script (through env), a program that starts nothing, and each command of
# an inline one. A binary or an unreadable script can't be (CR 205). 0 when
# it can restart, 1 when it can't, 2 when that couldn't be read, with UR_WHY
# saying what, after WHO. A restart on an Exec line of any of its files
# wins over anything a script matched: that line was read. A 0 from scripts'
# lines alone sets UR_MATCH to every script that matched and its lines
# (#419).
unit_restarts() {  # <service> <who>
  local t=$1 who=$2 tmpl="" d f files="" line raw prog base script rc=1 w i v text mod wd="" exec_restarts=0 seen="" ml="" lang user="" home
  local -a tok=() texts=()
  UR_WHY="" UR_MATCH=""
  case $t in *@*.*) tmpl=${t%%@*}@.${t##*.} ;; esac
  for d in etc/systemd/system run/systemd/system usr/local/lib/systemd/system usr/lib/systemd/system lib/systemd/system; do
    for f in "$P_ROOT/$d/$t" ${tmpl:+"$P_ROOT/$d/$tmpl"}; do
      if [ -f "$f" ] && [ -z "$files" ]; then files=$f; fi
    done
  done
  if [ -z "$files" ]; then
    UR_WHY="$who has no unit file to read"
    return 2
  fi
  unit_dropins f "$t" "$tmpl"
  if [ -n "$f" ]; then files="$files"$'\n'"$f"; fi
  # Each file is read once, before any Exec line is: its WorkingDirectory=
  # is the last assignment across them all, a drop-in's over the unit's in
  # systemd's drop-in order (#484 site 5), and a leading - only lets the
  # directory be missing (#418).
  while IFS= read -r f; do
    capture text as_reader cat -- "$f"
    if [ "$CAP_RC" -ne 0 ]; then
      UR_WHY="$who: ${f#"$P_ROOT"} couldn't be read"
      rc=2
      continue
    fi
    texts+=("$text")
    while IFS= read -r line || [ -n "$line" ]; do
      case $line in
        [[:space:]]*WorkingDirectory=* | WorkingDirectory=*)
          read -r wd <<<"${line#*=}" || true
          wd=${wd#-} ;;
        [[:space:]]*User=* | User=*) read -r user <<<"${line#*=}" || true ;;
        [[:space:]]*Exec*=* | Exec*=*)
          if [[ $line =~ $RESTART_RE ]]; then exec_restarts=1; fi ;;
      esac
    done <<<"$text"
  done <<<"$files"
  if [ "$exec_restarts" -eq 1 ]; then return 0; fi
  # ~ is User='s home, root's without one, as read_language reads it
  # (#484 site 3). One passwd doesn't name stays ~, and unread.
  if [ "$wd" = "~" ]; then
    passwd_home home "${user:-root}"
    if [ -n "$home" ]; then wd=$home; fi
  fi
  for text in ${texts[@]+"${texts[@]}"}; do
    while IFS= read -r line || [ -n "$line" ]; do
      case $line in [[:space:]]*Exec*=* | Exec*=*) ;; *) continue ;; esac
      # Quotes and shell punctuation off, so a path inside sh -c '...' is a
      # word of its own.
      line=${line#*=}
      raw=$line
      line=${line//[\'\";()&|]/ }
      read -r -a tok <<<"$line" || true
      [ "${#tok[@]}" -gt 0 ] || continue
      prog=${tok[0]}
      while case $prog in [-@+!:]*) true ;; *) false ;; esac; do prog=${prog#?}; done
      i=1
      # env runs the program after its own options and assignments.
      while [ "${prog##*/}" = env ]; do
        while [ "$i" -lt "${#tok[@]}" ] && case ${tok[$i]} in -* | *=*) true ;; *) false ;; esac; do i=$((i + 1)); done
        prog=${tok[$i]:-}
        i=$((i + 1))
      done
      base=${prog##*/}
      script=""
      case $base in
        "") continue ;;
        sh | bash | dash | zsh | python | python[0-9]* | perl | perl[0-9]* | ruby | node)
          # Its script is its first argument that isn't an option or an
          # option's value (#484 site 2: opt_word). A shell's -c is followed
          # by the command, and each simple command in it is read. Python's
          # -m takes a module, which isn't followed to a file (#393), and
          # another language's code on the command line isn't read.
          case $base in
            python*) lang=python ;;
            perl*) lang=perl ;;
            ruby | node) lang=$base ;;
            *) lang="sh" ;;
          esac
          while [ "$i" -lt "${#tok[@]}" ]; do
            w=${tok[$i]}
            i=$((i + 1))
            case $w in
              -?* | +[oO]) ;;
              *) script=$w && break ;;
            esac
            opt_word "$lang" "$w"
            case $OC in
              inline)
                inline_verdict "${raw#* "$w" }" "$wd" || true
                if [ -n "$IV_WHY" ]; then UR_WHY="$who runs $IV_WHY" rc=2; fi
                break ;;
              module)
                mod=${OC_MOD:-${tok[$i]:-}}
                UR_WHY="$who runs $base -m $mod, a Python module the scan doesn't follow to a file" rc=2
                break ;;
              code)
                UR_WHY="$who runs $base $w, code the scan doesn't read" rc=2
                break ;;
            esac
            i=$((i + OC_SKIP))
          done ;;
        *) in_words "$base" "$INERT_PROGS" || script=$prog ;;
      esac
      if [ -n "$script" ]; then
        v=0
        script_verdict "$script" "$wd" || v=$?
        case $v in
          0) ur_match ;;
          2) UR_WHY="$who runs $SV_WHY" rc=2 ;;
        esac
      fi
      # Any other script the line names, read where it can be.
      for w in "${tok[@]:1}"; do
        case $w in /*) [ "$w" != "$script" ] || continue ;; *) continue ;; esac
        if [ -f "$P_ROOT$w" ] && script_verdict "$w"; then ur_match; fi
      done
    done <<<"$text"
  done
  if [ -n "$ml" ]; then
    UR_MATCH="$who runs $ml"
    return 0
  fi
  return $rc
}

# unit_restarts' record of a script that matched, once a script: it adds
# to its caller's seen and ml.
ur_match() {
  if in_words "$SV_PATH" "$seen"; then return 0; fi
  seen="$seen $SV_PATH"
  ml=${ml:+$ml, and }$SV_MATCH
}

# In-host restarters: a unit whose Exec line runs systemctl restart, or one
# whose OnFailure= target starts or restarts a service. One that only
# notifies isn't a restarter: declaring it would stop the service it watches
# around every held step (#351). One the knob doesn't name isn't stopped
# around a data-store step. A unit found only through an OnFailure= target
# the scan can't read, or a script line it matched, takes exception
# not-restarter:<target>, keyed by the target's template when it has one, so
# one line covers every unit hooked to it (#420, #419); a timer's service
# found through its script's line takes not-restarter:<service>. One found
# through an Exec line takes none: that line was read.
read_restarters() {
  local f u base found="" stem declared e how line t rc text unread="" svc opaque="" open=0 runs="" listed=""
  # soft: what a unit was found through that an exception can declare
  # away, a line each: unit, way, the exception's key, whether the scan
  # matched a line (m) or couldn't read what it runs (u), and that line or
  # why.
  local key what kind detail way hard="" of_hard="" covered soft="" x
  local -a tok=() s=()
  R_RESTARTERS="" R_RESTARTERS_READ="" R_EXACT_IDS=""
  for f in "$P_ROOT"/etc/systemd/system/*.service "$P_ROOT"/etc/systemd/system/*.service.d/*.conf; do
    [ -f "$f" ] || continue
    case $f in
      *.service.d/*)
        base=${f%/*}
        base=${base##*/}
        base=${base%.d} ;;
      *) base=${f##*/} ;;
    esac
    # Read as root where the user can't: a file left unread would leave its
    # restarter out of a list that then reads as clean (#360).
    capture text as_reader cat -- "$f"
    if [ "$CAP_RC" -ne 0 ]; then
      unread="$unread ${f#"$P_ROOT"}"
      continue
    fi
    # RESTART_RE, start included, as every other site reads it (#484 site 4).
    if grep -qE "^[[:space:]]*Exec[A-Za-z]*=.*$RESTART_RE" <<<"$text"; then
      in_words "$base:restart" "$found" || found="$found $base:restart"
      hard="$hard $base"
    fi
    while IFS= read -r line; do
      read -r -a tok <<<"${line#*=}" || true
      for t in ${tok[@]+"${tok[@]}"}; do
        rc=0
        onfailure_restarts "$t" || rc=$?
        if [ "$rc" -ne 1 ]; then
          in_words "$base:on-failure" "$found" || found="$found $base:on-failure"
          key=$t
          case $t in *@*.*) key=${t%%@*}@.${t##*.} ;; esac
          if [ "$rc" -eq 2 ]; then
            soft="$soft$base${KNOB_US}on-failure$KNOB_US$key${KNOB_US}u$KNOB_US$OF_WHY"$'\n'
          elif [ -n "$OF_MATCH" ]; then
            soft="$soft$base${KNOB_US}on-failure$KNOB_US$key${KNOB_US}m$KNOB_US$OF_MATCH"$'\n'
          else
            hard="$hard $base" of_hard="$of_hard $base"
          fi
        fi
      done
    done < <(grep -E '^[[:space:]]*OnFailure=' <<<"$text" || true)
  done
  # A timer's service is read through what it runs, one script deep, as an
  # OnFailure= target is: a restart "only if the cert changed" lives in a
  # script (#368). One it can't follow leaves the list incomplete until it's
  # declared, either way: a restarter, or not-restarter:<service>.
  for f in "$P_ROOT"/etc/systemd/system/*.timer; do
    [ -f "$f" ] || continue
    base=${f##*/}
    capture text as_reader cat -- "$f"
    if [ "$CAP_RC" -ne 0 ]; then
      unread="$unread ${f#"$P_ROOT"}"
      continue
    fi
    svc=${base%.timer}.service
    while IFS= read -r line; do
      read -r svc <<<"${line#*=}" || true
    done < <(grep -E '^[[:space:]]*Unit=' <<<"$text" || true)
    # Which timer runs it: Unit= may name a service of another stem.
    runs="$runs $svc=$base"
    if in_words "$svc:restart" "$found"; then continue; fi
    rc=0
    unit_restarts "$svc" "$svc" || rc=$?
    case $rc in
      0)
        in_words "$svc:script" "$found" || found="$found $svc:script"
        if [ -n "$UR_MATCH" ]; then
          soft="$soft$svc${KNOB_US}script$KNOB_US$svc${KNOB_US}m$KNOB_US$UR_MATCH"$'\n'
        else
          hard="$hard $svc"
        fi ;;
      2)
        if in_words "$svc" "$KNOB_RESTARTERS" || in_words "$base" "$KNOB_RESTARTERS"; then continue; fi
        if ! { exception_for "not-restarter:$svc" && [ "$EX_EXPIRED" = 0 ]; }; then open=1; fi
        if ! in_words "$svc" "$opaque"; then
          opaque="$opaque $svc"
          unjudged "restarter:$svc" "the restarter scan can't follow it: $UR_WHY"
          finding unknown "restarters:unread:$svc" "not-restarter:$svc" "$base runs $svc, and the restarter scan can't follow it: $UR_WHY. If it can start or restart a service, declare restarter $base; if it can't, declare exception not-restarter:$svc <review-by> <reason> (knob.md)."
        fi ;;
    esac
  done
  for f in $found; do
    u=${f%%:*}
    # One entry, and one finding, a unit: the first way it was found
    # names it (CR 224).
    if in_words "$u" "$listed"; then continue; fi
    listed="$listed $u"
    stem=${u%.service}
    declared=0
    if in_words "$u" "$KNOB_RESTARTERS" || in_words "$stem.timer" "$KNOB_RESTARTERS"; then declared=1; fi
    for t in $runs; do
      if [ "${t%%=*}" = "$u" ] && in_words "${t#*=}" "$KNOB_RESTARTERS"; then declared=1; fi
    done
    # The exception it can take: the first of its keys no live exception
    # covers, or, when each is covered, the first, which lands it in
    # excepted and off the list. detail is what the way that named it read,
    # or, where a key is left uncovered, what that key's way read, so the
    # finding shows the line its exception would answer for (CR 2525).
    what="" kind="" covered=0 detail="" way=${f#*:}
    while IFS=$KNOB_US read -r -a s; do
      if [ "${#s[@]}" -ne 5 ] || [ "${s[0]}" != "$u" ]; then continue; fi
      if [ -z "$detail" ] && [ "${s[1]}" = "${f#*:}" ]; then detail=${s[3]}${s[4]}; fi
      if in_words "$u" "$hard"; then continue; fi
      [ -n "$what" ] || what=${s[2]} kind=${s[3]} covered=1
      x=""
      [ "${s[3]}" != m ] || x=exact
      if [ "$covered" -eq 1 ] && ! { exception_for "not-restarter:${s[2]}" ${x:+"$x"} && [ "$EX_EXPIRED" = 0 ]; }; then
        what=${s[2]} kind=${s[3]} covered=0 way=${s[1]} detail=${s[3]}${s[4]}
      fi
    done <<<"$soft"
    if [ "$declared" -eq 1 ] || [ "$covered" -eq 0 ]; then
      e=""
      jadds e unit "$u"
      jadds e how "${f#*:}"
      jaddb e declared "$declared"
      jpush R_RESTARTERS "{$e}"
    fi
    if [ "$declared" -eq 0 ]; then
      how="an Exec line runs systemctl restart"
      if [ "$way" = script ]; then how="what its timer runs starts or restarts one"; fi
      if [ "$way" = on-failure ]; then how="its OnFailure= target starts or restarts one"; fi
      if [ "$way" = on-failure ] && in_words "$u" "$of_hard"; then
        :
      elif [ "${detail:0:1}" = m ]; then
        detail=${detail:1}
        how="$how: ${detail#its OnFailure= target }"
      elif [ "${detail:0:1}" = u ]; then
        how="it may: ${detail:1}"
      fi
      case $kind in
        u) finding knob "restarter:$u" "not-restarter:$what" "$u can restart a service ($how), and no restarter line names it or its timer, so a data-store step wouldn't stop it. If it can start or restart a service, declare it; if it can't, declare exception not-restarter:$what <review-by> <reason> (knob.md)." ;;
        m)
          R_EXACT_IDS="$R_EXACT_IDS restarter:$u"
          finding knob "restarter:$u" "not-restarter:$what" "$u can restart a service ($how), and no restarter line names it or its timer, so a data-store step wouldn't stop it. Declare it; if none of the lines it matched is a call, declare exception not-restarter:$what <review-by> <reason> (knob.md)." ;;
        *) finding knob "restarter:$u" "" "$u can restart a service ($how), and no restarter line names it or its timer, so a data-store step wouldn't stop it. Declare it (knob.md)." ;;
      esac
    fi
  done
  # What was found is still listed; the list just isn't the whole answer.
  R_RESTARTERS_READ=1
  if [ "$open" -eq 1 ]; then
    R_RESTARTERS_READ=0
    not_read "in-host restarters: a timer's service the scan can't follow, so whether it restarts one is unknown (each restarters:unread finding)"
  fi
  if [ -n "$unread" ]; then
    R_RESTARTERS_READ=0
    unjudged_all restarter: "the restarter scan couldn't read${unread}"
    unjudged_all restarters:unread: "the restarter scan couldn't read${unread}"
    not_read "in-host restarters: ${unread# } couldn't be read, even as root, so a restarter among them is unknown"
    finding unknown restarters:unread "" "The restarter scan couldn't read${unread}, even as root: a restarter there would go unstopped through a data-store step. Read it as root, and declare any restarter it holds (knob.md)."
  fi
}

read_backups() {
  local u e age f base stem cands=""
  R_BACKUPS=""
  for u in $KNOB_BACKUPS; do
    e=""
    jadds e unit "$u"
    if unit_show "$u" Result ExecMainExitTimestamp ActiveState; then
      jaddsn e result "$U_Result"
      age=""
      case $U_ExecMainExitTimestamp in @[0-9]*) age=$(((P_NOW - ${U_ExecMainExitTimestamp#@}) / 3600)) ;; esac
      jaddn e last_exit_hours_ago "$age"
    fi
    jpush R_BACKUPS "{$e}"
  done
  for f in "$P_ROOT"/etc/systemd/system/*backup*.service "$P_ROOT"/etc/systemd/system/*dump*.service "$P_ROOT"/etc/systemd/system/*backup*.timer "$P_ROOT"/etc/systemd/system/*dump*.timer; do
    [ -f "$f" ] || continue
    base=${f##*/}
    stem=${base%.*}
    in_words "$stem" "$cands" && continue
    cands="$cands $stem"
    if ! in_words "$stem.service" "$KNOB_BACKUPS" && ! in_words "$stem.timer" "$KNOB_BACKUPS"; then
      finding knob "backup:$stem" "" "$base looks like a backup regime, and no backup line names it: declare it with each datastore unit it copies, backup $stem <datastore unit>..., so the recovery point can prefer a fresh success of it for those (knob.md, recovery-point.md)."
    fi
  done
}

# A datastore redis line with no user, on a Redis whose config sets the
# users (an aclfile or a user line), has no login: the recovery point
# refuses its dump unless a backup line covers it, and the chain refuses
# it where its stop wouldn't persist it. Raised here, before the run (#458):
# host 6 learned it at the recovery point, 3 hours before its window. The
# knob's line is the fix, so no exception covers it.
read_redis_logins() {
  local r u p needs="" covers=""
  local -a f=()
  for r in ${KNOB_BACKUP[@]+"${KNOB_BACKUP[@]}"}; do
    backup_covers "$r"
    covers="$covers $BC_COVERS"
  done
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    if [ "${f[0]}" != redis ] || [ -n "${f[2]:-}" ]; then continue; fi
    unit_name u "${f[1]}"
    redis_conf "$u"
    if [ "$RC_READ" -eq 0 ]; then
      unjudged "redis-login:$u" "$RC_CONF couldn't be read as root"
      not_read "whether $u's config sets its users, so that its datastore line needs a user: $RC_CONF couldn't be read as root"
      continue
    elif [ "$RC_ACL" -ne 1 ]; then
      if [ "$RC_INCLUDE" -eq 1 ]; then
        unjudged "redis-login:$u" "a file $RC_INCLUDE_IN includes isn't read"
        not_read "whether $u's users are set in a file $RC_INCLUDE_IN includes, which isn't read: if they are, its requirepass logs nobody in, and its datastore line needs a user and key file"
      fi
      continue
    fi
    needs=""
    in_words "$u" "$covers" || needs="the recovery point can't BGSAVE it for its dump"
    redis_persistence p
    case $p in
      none) needs="${needs:+$needs, and }the reboot chain can't SAVE it before a stop that wouldn't persist it" ;;
      unknown) needs="${needs:+$needs, and }the reboot chain can't SAVE it before a stop that may not persist it" ;;
    esac
    [ -n "$needs" ] || continue
    finding knob "redis-login:$u" "" "datastore redis ${f[1]} (knob line ${f[3]}) names no user, and $RC_ACL_WHY, so its requirepass isn't one to try: $needs, so each refuses. Give the line a user and key file, datastore redis ${f[1]} <user> <key-file> (knob.md)."
  done
}

health_says() {  # <var> <exit status>: how a knob check ended, in words
  if [ "$2" = 124 ]; then
    printf -v "$1" 'times out after %s s' "$KNOB_CMD_TIMEOUT"
  elif [ "$2" = 137 ]; then
    printf -v "$1" 'is killed (exit 137): it outlived the %s s limit and its TERM, or something else killed it' "$KNOB_CMD_TIMEOUT"
  else
    printf -v "$1" 'exits %s' "$2"
  fi
}

HEALTH_RC=() HEALTH_LINE=()  # parallel to KNOB_HEALTH: each check's exit status, or empty, and its knob line
FAILED_UNITS=""
read_health() {  # <pre-run|post-boot>: after a boot, the statuses post_wait's last round read
  local r e rc failed="" out line w kind=risk said
  local -a hf=()
  R_HEALTH="" HEALTH_RC=() HEALTH_LINE=()
  if [ "$1" = post-boot ]; then kind=post-boot; fi
  for r in ${KNOB_HEALTH[@]+"${KNOB_HEALTH[@]}"}; do
    IFS=$KNOB_US read -r -a hf <<<"$r"
    rc=""
    if [ "$P_LIVE" -eq 1 ] && [ -n "$P_KNOB_USER" ]; then
      rc=0
      if [ "$kind" = post-boot ]; then
        rc=${HP_RC[${#HEALTH_RC[@]}]}
      else
        knob_cmd "${hf[0]}" >/dev/null 2>&1 </dev/null || rc=$?
      fi
      if [ "$rc" -ne 0 ] && [ "$kind" = risk ]; then
        health_says said "$rc"
        finding risk "health:${hf[1]}" "" "The health check on knob line ${hf[1]} $said before any change, so a run has no green baseline to compare against."
      fi
    else
      unjudged "health:${hf[1]}" "the knob's health checks weren't run"
    fi
    HEALTH_RC+=("$rc")
    HEALTH_LINE+=("${hf[1]}")
    e=""
    jadds e command "${hf[0]}"
    jaddn e line "${hf[1]}"
    jaddn e exit "$rc"
    jpush R_HEALTH "{$e}"
  done
  if [ "$P_LIVE" -eq 1 ] && [ -z "$P_KNOB_USER" ] && [ -n "$R_HEALTH" ]; then
    not_read "the knob's health checks: running as root with no SUDO_USER, and a knob command never runs as root (knob.md)"
  fi
  R_FAILED=null
  if live_cmd systemctl; then
    capture out systemctl list-units --failed --plain --no-legend --no-pager
    if [ "$CAP_RC" -eq 0 ]; then
      while IFS= read -r line; do
        read -r w _ <<<"$line"
        if [ -n "$w" ]; then failed="$failed $w"; fi
      done <<<"$out"
      json_list R_FAILED "$failed"
      FAILED_UNITS=${failed# }
      if [ -n "$failed" ] && [ "$kind" = risk ]; then
        finding risk failed-units "" "Units have failed before any change:${failed}. Record them as the baseline, or fix them first."
      fi
    fi
  fi
  if [ "$R_FAILED" = null ]; then unjudged failed-units "systemctl list-units --failed couldn't be read"; fi
}

REBOOT_REQ=0 REBOOT_DEL=""
read_reboot() {  # <pre-run|post-boot>
  local f pk="" line out w mt since="" age
  REBOOT_REQ=0 REBOOT_DEL=""
  for f in "$P_ROOT/run/reboot-required" "$P_ROOT/var/run/reboot-required"; do
    [ -e "$f" ] || continue
    REBOOT_REQ=1
    # How long it has been due (#713): the file's mtime, as a date and
    # whole days. An mtime that can't be read, or is ahead of now, adds
    # nothing.
    file_mtime mt "$f"
    if [ -n "$mt" ] && [ "$mt" -le "$P_NOW" ]; then
      iso_utc since "$mt"
      age=$(((P_NOW - mt) / 86400))
      case $age in
        0) age="less than a day" ;;
        1) age="1 day" ;;
        *) age="$age days" ;;
      esac
      [ -z "$since" ] || since=", pending since ${since%%T*} ($age)"
    fi
    if [ -r "$f.pkgs" ]; then
      while IFS= read -r line || [ -n "$line" ]; do
        if [ -n "$line" ]; then jpushs pk "$line"; fi
      done <"$f.pkgs"
    fi
    break
  done
  if [ -e "$P_ROOT/proc/1/maps" ] && [ "$P_PRIV" != none ]; then
    capture out as_root grep -c '(deleted)' "$P_ROOT/proc/1/maps"
    if [ "$CAP_RC" -le 1 ] && is_int "$out"; then REBOOT_DEL=$out; fi
  fi
  R_REBOOT=""
  jaddb R_REBOOT required "$REBOOT_REQ"
  jadd R_REBOOT packages "[$pk]"
  jaddn R_REBOOT pid1_deleted_maps "$REBOOT_DEL"
  json_list w "$NR_SVC"
  if [ "$NR_READ" -ne 1 ]; then w=null; fi
  jadd R_REBOOT needrestart_services "$w"
  jaddsn R_REBOOT needrestart_kernel_status "$NR_KSTA"
  # exe.dev has no guest kernel, so needrestart's kernel lines mean nothing
  # there (the profile's update channels).
  if [ "$PROFILE" = exe-dev-exeuntu ]; then
    jadds R_REBOOT kernel_status_note "the platform's kernel: never decide a reboot from it"
  fi
  if [ "$REBOOT_REQ" -eq 1 ] && [ "$1" = pre-run ]; then
    finding risk reboot:pending "" "A reboot is already pending from an earlier upgrade (/run/reboot-required$since${pk:+, packages listed under impact.reboot}). Plan it into this run's window."
  fi
}

# Each running Qdrant container, and whether a datastore qdrant line names
# it (#367): one no line names is the analogue of database:<name>, a store
# no recovery point covers. null when Docker couldn't be read.
read_qdrant_containers() {
  local r out name image base declared="" e a="" d
  local -a f=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    if [ "${f[0]}" = qdrant ]; then declared="$declared ${f[2]%% *}"; fi
  done
  if ! docker_running; then
    # Without docker there's no container to hold one.
    if have docker; then unjudged_all datastore: "docker.service isn't running, or couldn't be asked, so its containers weren't read"; fi
    jadd R_DS qdrant null
    return 0
  fi
  capture out docker_cmd ps --format '{{.Names}} {{.Image}}'
  if [ "$CAP_RC" -ne 0 ]; then
    unjudged_all datastore: "docker ps couldn't be read (${CAP_ERR:-exit $CAP_RC})"
    jadd R_DS qdrant null
    return 0
  fi
  while read -r name image; do
    [ -n "$name" ] || continue
    # Its repository, without a tag or a digest, from any registry.
    base=${image%%@*}
    case ${base##*/} in *:*) base=${base%:*} ;; esac
    case $base in qdrant/qdrant | */qdrant/qdrant) ;; *) continue ;; esac
    d=0
    if in_words "$name" "$declared"; then d=1; fi
    e=""
    jadds e container "$name"
    jadds e image "$image"
    jaddb e declared "$d"
    jpush a "{$e}"
    if [ "$d" -eq 0 ]; then
      finding knob "datastore:$name" "datastore:$name" "The container $name runs $image, and no datastore line names it, so no recovery point covers it, and the reboot chain doesn't stop it as a data store. Name it: datastore qdrant <unit> $name <url> <key-file>. A store the owner chooses to rebuild instead takes exception datastore:$name <review-by> <reason> (knob.md)."
    fi
  done <<<"$out"
  jadd R_DS qdrant "[$a]"
}

read_impact() {
  local o="" w=""
  read_maps
  # An exposure is a third-party package's, pending or kept back: with none
  # left, there's none to judge, whatever the maps say (CR 6717).
  if [ "$SIM_OK" -ne 1 ]; then
    w="the pending set couldn't be simulated"
  elif [ "$MAPS_READ" -ne 1 ]; then
    case " ${PK_CLASS[*]-} ${BK_CLASS[*]-}" in
      *" third-party:"*) w="which processes map a library in the pending set wasn't read" ;;
    esac
  fi
  if [ -n "$w" ]; then
    unjudged_all exposure: "$w"
    unjudged_all exposure-blocked: "$w"
  fi
  read_datastores
  read_qdrant_containers
  read_cmdlines
  read_services
  read_depends
  read_restarters
  read_backups
  read_redis_logins
  read_health pre-run
  read_reboot pre-run
  jadd o maps "$R_MAPS"
  jadd o datastores "{$R_DS}"
  jadd o live_args "[$R_ARGS]"
  jadd o services "[$R_SVC]"
  jadd o depends "[$R_DEPENDS]"
  jadd o restarters "[$R_RESTARTERS]"
  jaddb o restarters_complete "$R_RESTARTERS_READ"
  jadd o backups "[$R_BACKUPS]"
  jadd o health "[$R_HEALTH]"
  jadd o failed_units "$R_FAILED"
  jadd o reboot "{$R_REBOOT}"
  R_IMPACT=$o
  not_read "callers and traffic: the service's own access or audit log, by UTC hour"
  not_read "what reads 200 while a dependency is down: the code path, read in the repo"
  not_read "the test suite's pass and skip counts, for the health baseline"
}

# --- dormant components -----------------------------------------------------
# One entry per engine the probe knows. The verdict is in-use, dormant, kept,
# named (#491) or unknown (policy.md): never dormant on evidence it couldn't read, or on
# fewer than 30 days of it.
DORMANT=""
# The log directories already named in not_read (CR 2164).
LOG_UNREAD=""
SS_LOCAL=()

idle_days() {  # <unit> [<log dir>] [<package globs>]: IDLE := the days it has been inactive, or empty; IDLE_FROM := the clock, where it isn't the unit's own stop
  IDLE="" IDLE_FROM=""
  unit_show "$1" ActiveState InactiveEnterTimestamp || return 0
  case $U_ActiveState in
    inactive | failed)
      case $U_InactiveEnterTimestamp in
        @[0-9]*) IDLE=$(((P_NOW - ${U_InactiveEnterTimestamp#@}) / 86400)) ;;
        *) idle_since_boot "${2-}" "${3-}" ;;
      esac ;;
  esac
}

# A unit that hasn't started since the boot has no InactiveEnterTimestamp,
# and the boot's clock resets at every boot: co-index reboots weekly for its
# patching runs, so its unused nginx never read dormant (#633). Evidence
# that outlives a boot reaches further back: first the component's log
# directory, whose newest file dates its last write (a log that is empty was
# never written at all), else the latest install of its packages in apt's
# history. Never dpkg's .list mtime: dpkg rewrites it at every upgrade. Each
# counts only where it reaches further back than the boot.
idle_since_boot() {  # <log dir> <package globs>: IDLE and IDLE_FROM
  local boot=${MANAGER_DAYS:-$UPTIME_DAYS} d="" from="" lrc=1
  if [ -n "$1" ]; then lrc=0; log_dir_age "$1" || lrc=$?; fi
  if [ "$lrc" -eq 0 ]; then
    d=$LOG_DAYS
    if [ "$LOG_EMPTY" -eq 1 ]; then
      from="counted from $1, whose files are all empty, the newest dated $LOG_ON"
    else
      from="counted from $1, last written $LOG_ON"
    fi
  elif [ "$lrc" -eq 2 ]; then
    # A log it couldn't read may hold a write after the install: the install
    # date would overstate the idle time, and a false dormant is a prune
    # proposal (CR 2159). Named once in not_read, where an owner looks for
    # what root would read (CR 2164).
    IDLE=$boot IDLE_FROM="counted from the boot, which it hasn't started since: $1 couldn't be read, and the install date would pass over what it holds"
    if ! in_words "$1" "$LOG_UNREAD"; then
      LOG_UNREAD="$LOG_UNREAD $1"
      not_read "dormant components: $1 couldn't be read, so the idle clock of a unit that hasn't started since the boot is the boot's: a probe with root reads it"
    fi
    return 0
  elif [ -n "$2" ] && apt_install_age "$2"; then
    d=$INSTALL_DAYS from="counted from its install on $INSTALL_ON in apt's history"
  fi
  if is_int "$d" && { ! is_int "$boot" || [ "$d" -gt "$boot" ]; }; then
    IDLE=$d IDLE_FROM="$from; it hasn't started since the boot"
  else
    IDLE=$boot IDLE_FROM="counted from the boot, which it hasn't started since: no log or install date reaches further back"
  fi
}

# A log directory's newest file, by mtime, and whether every file is empty.
# /var/log/redis is redis's alone (2750), so it's read as root.
log_dir_age() {  # <dir>: LOG_DAYS, LOG_ON (its date) and LOG_EMPTY (1|0); 1 when it's absent or holds no file, 2 when it couldn't be read
  local d=$P_ROOT$1 out t z newest="" f
  local -a via=() files=()
  LOG_DAYS="" LOG_ON="" LOG_EMPTY=1
  [ -d "$d" ] || return 1
  if [ ! -r "$d" ] || [ ! -x "$d" ]; then via=(as_root); fi
  capture out ${via[@]+"${via[@]}"} find "$d" -mindepth 1 -maxdepth 2 -type f
  [ "$CAP_RC" -eq 0 ] || return 2
  [ -n "$out" ] || return 1
  while IFS= read -r f; do files+=("$f"); done <<<"$out"
  # GNU first, as file_mtime.
  capture out ${via[@]+"${via[@]}"} stat -c '%Y %s' -- "${files[@]}"
  if [ "$CAP_RC" -ne 0 ]; then capture out ${via[@]+"${via[@]}"} stat -f '%m %z' -- "${files[@]}"; fi
  # Files it found but couldn't date are a log it couldn't read, as much as a
  # directory it couldn't list (CR 2163).
  [ "$CAP_RC" -eq 0 ] || return 2
  while read -r t z; do
    is_int "$t" && is_int "$z" || return 2
    if [ "$z" -gt 0 ]; then LOG_EMPTY=0; fi
    if [ -z "$newest" ] || [ "$t" -gt "$newest" ]; then newest=$t; fi
  done <<<"$out"
  [ -n "$newest" ] || return 1
  LOG_DAYS=$(((P_NOW - newest) / 86400))
  iso_utc LOG_ON "$newest"
  LOG_ON=${LOG_ON%%T*}
}

# The latest day an Install: line in apt's history names one of the
# packages, rotated logs included. Upgrades don't count; logrotate ages the
# logs out in the end, so the log directory goes first.
apt_install_age() {  # <package globs>: INSTALL_DAYS and INSTALL_ON; 1 when none is found
  local f out line day="" on="" w ed
  local -a ws=()
  INSTALL_DAYS="" INSTALL_ON=""
  for f in "$P_ROOT"/var/log/apt/history.log "$P_ROOT"/var/log/apt/history.log.*; do
    [ -f "$f" ] || continue
    case $f in
      *.gz) capture out as_reader gzip -dc -- "$f" ;;
      *) capture out as_reader cat -- "$f" ;;
    esac
    [ "$CAP_RC" -eq 0 ] || continue
    while IFS= read -r line; do
      case $line in
        Start-Date:*)
          read -r _ day _ <<<"$line"
          _knob_is_date "$day" || day="" ;;
        Install:*)
          [ -n "$day" ] || continue
          # nginx-common:amd64 (1.24.0-2ubuntu7, automatic), nginx:amd64 (1.24.0-2ubuntu7)
          read -r -a ws <<<"${line#Install:}" || true
          for w in ${ws[@]+"${ws[@]}"}; do
            case $w in '('* | *')' | *'),' | *,) continue ;; esac
            if glob_match "${w%%:*}" "$1" && [[ $day > $on ]]; then on=$day; fi
          done ;;
      esac
    done <<<"$out"
  done
  [ -n "$on" ] || return 1
  knob_epoch_day ed "$on"
  INSTALL_ON=$on INSTALL_DAYS=$((P_NOW / 86400 - ed))
}

active_days() {  # <unit>: ACTIVE := the days it has been active, else since systemd or the kernel started
  ACTIVE=${MANAGER_DAYS:-$UPTIME_DAYS}
  unit_show "$1" ActiveEnterTimestamp || return 0
  case $U_ActiveEnterTimestamp in
    @[0-9]*) ACTIVE=$(((P_NOW - ${U_ActiveEnterTimestamp#@}) / 86400)) ;;
  esac
}

# A component's name counts where it begins a word (#634): a unit
# (After=redis-server.service), a command (/usr/bin/docker, redis-cli, psql),
# a path's own directory or file (/run/containerd/containerd.sock), a URL
# (redis://). Inside another name it doesn't: co-replicator's deploy unit ran
# check_redis_floor.sh, a check of the remote broker, and a masked local
# Redis read as in-use. A word holds letters, digits and _ . @ + -, and may
# start with dashes (--redis-url).
word_ere() {  # <var> <ere>: VAR := an ERE matching <ere> only where it begins a word
  printf -v "$1" '%s' "(^|[^A-Za-z0-9_.@+-])-*($2)"
}

# A quoted line's secrets, masked (CR 2158): the probe names a secret, never
# its value (SP_RE), and evidence lands in run records and issues. A URL's
# user and password, a credential assignment's value, and a password flag's
# argument (redis-cli -a) read as <redacted>, a quoted value whole (#726),
# and one whose quote doesn't close on its line to the line's end (CR 3364).
# The floor under the name rule in quote_line: it alone hides -a's and
# --auth's value, a URL's user, and a name that starts with a secret's word.
# A word of its own it hides that the rule reads as a secret's name, with
# no value of its own (--auth "--password" x, --password= --token "x y"),
# hides the value after it too (#731), when that's a plain word: the rule
# can't read a name the floor hid, and that value is the one or the
# other's. So a password that starts with a dash (-a "-secret" ping) stays
# hidden, with the word after. A word after it that may be a name (-a,
# password=, Authorization:) is left to the floor and the rule (CR 3365).
MASK_V="(\"[^\"]*\"|'[^']*'|\"[^\"]*\$|'[^']*\$|[^[:space:]<][^[:space:]]*)"
MASK_RE=(
  '([A-Za-z][A-Za-z0-9+.-]*://)[^/@[:space:]<][^/@[:space:]]*@'
  "((password|passwd|secret|token|api_?key|auth_?key)[A-Za-z_]*[[:space:]]*[=:][[:space:]]*)$MASK_V"
  "((^|[[:space:]])(-a|--pass|--password|--requirepass|--auth)([[:space:]]*[=:][[:space:]]*|[[:space:]]+))(\"[^\"]*\"|'[^']*'|\"[^\"]*\$|'[^']*\$|[^[:space:]<=:-][^[:space:]]*)"
)
# The last pass's own (#736), after the rule and the cut: a password flag
# after a quote (app "--auth= x"), and a value after a spaced = or : that
# follows a hidden word (PASSWORD "--" : -x). In the first pass they hide a
# word the rule reads as a name (-a : "--auth" = "x y), and the line after
# it showed. Past MASK_LAST, they run only when mask_secrets is told late.
# The last is a list's element or a quoted word (#739): compose's exec form
# (["redis-cli","-a","x"], [redis-server, --requirepass, x]) and a quoted
# whole option ("-a" x), any option mask_flag reads as a secret's, its
# value after a comma, a space, or = or :. MASK_FLAG names it.
MASK_LAST=3
MASK_RE+=(
  "(([\"'])(-a|--pass|--password|--requirepass|--auth)([[:space:]]*[=:][[:space:]]*|[[:space:]]+))(\"[^\"]*\"|'[^']*'|\"[^\"]*\$|'[^']*\$|[^[:space:]<=:-][^[:space:]]*)"
  "(<redacted>[[:space:]]+[=:][[:space:]]*)$MASK_V"
  "(([[,][[:space:]]*|[\"'])([\"']?)(--?[A-Za-z0-9][A-Za-z0-9_.-]*)([\"']?)([[:space:]]*[=:,][[:space:]]*|[[:space:]]+))(\"[^\"]*\"|'[^']*'|\"[^\"]*\$|'[^']*\$|[^[:space:]<=:-][^[:space:]]*)"
)
MASK_TO=('<redacted>@' '<redacted>' '<redacted>' '<redacted>' '<redacted>' '<redacted>')
MASK_FLAG=5
mask_flag() {  # <option, its dashes on> <its value>: 0 when the option names a secret, and the value is its
  local _mf=$1
  _mf=${_mf#"${_mf%%[!-]*}"}
  # -a is the floor's: the rule never reads a one-letter option.
  case $_mf in a) return 0 ;; esac
  secret_named "$_mf" "$2"
}
MASK_NEXT="^([[:space:]]+([=:][[:space:]]*)?)$MASK_V"
mask_name() {  # <word the floor hid> <the value after it>: 0 when the word is a secret's name the rule reads, so the value is a secret's
  local _mw=$1 _mr=0
  case $_mw in \"*\" | \'*\') _mw=${_mw:1:$((${#_mw} - 2))} ;; esac
  case $_mw in *[=:]?*) return 1 ;; esac
  case $_mw in
    -?*)
      _mw=${_mw#"${_mw%%[!-]*}"}
      secret_arg_name "${_mw%[=:]}" || _mr=$? ;;
    *) secret_pair_name "$_mw" || _mr=$? ;;
  esac
  # An auth name's only when the value is a secret's (#730).
  if [ "$_mr" -eq 2 ]; then secret_next "$2" || return 1; return 0; fi
  return "$_mr"
}
MASK_PLAIN_RE='^[A-Za-z0-9][A-Za-z0-9_.@%+/~-]*$'
MASK_PLAIN_Q_RE='^[A-Za-z0-9_.@%+/~ -]*$'
mask_plain() {  # <word>: 0 when it's a value no reading takes for a name, and holds no quote, = or :
  local _mp_w=$1 _mp_r=0
  case $_mp_w in
    \"*\" | \'*\')
      _mp_w=${_mp_w:1:$((${#_mp_w} - 2))}
      [[ $_mp_w =~ $MASK_PLAIN_Q_RE ]] || return 1
      case $_mp_w in -* | *" -"*) return 1 ;; esac ;;
    *) [[ $_mp_w =~ $MASK_PLAIN_RE ]] || return 1 ;;
  esac
  [[ $_mp_w =~ (password|passwd|secret|token|api_?key|auth_?key) ]] && return 1
  ql_secret_name "$_mp_w" || _mp_r=$?
  [ "$_mp_r" -eq 1 ]
}
mask_secrets() {  # <var> <text> [late]: the first MASK_LAST patterns, or with late the rest
  local _ms=$2 _m0=0 _mk=$MASK_LAST _mi _nc=0 _mf _mv _mq _mo _mr _mp _ma _mm _mg _mh _mn _mx _mz
  if shopt -q nocasematch; then _nc=1; fi
  shopt -s nocasematch
  if [ -n "${3-}" ]; then _m0=$MASK_LAST _mk=${#MASK_RE[@]}; fi
  for ((_mi = _m0; _mi < _mk; _mi++)); do
    # Each match is cut from the text by its length, and the scan goes on
    # after it: a substitution from the line's start made a line of dense
    # pairs cubic, 35 s at 4 KB (#731). The text before a match is the
    # text before its first occurrence, which is where a leftmost match is.
    _mo="" _mr=$_ms
    while [[ $_mr =~ ${MASK_RE[$_mi]} ]]; do
      _mm=${BASH_REMATCH[0]} _mg=${BASH_REMATCH[1]} _mf=${BASH_REMATCH[4]-}
      _mv=${BASH_REMATCH[${#BASH_REMATCH[@]} - 1]}
      _mp=${_mr%%"$_mm"*}
      _ma=${_mr:$((${#_mp} + ${#_mm}))}
      # An option that names no secret is passed over, one character on.
      if [ "$_mi" -eq "$MASK_FLAG" ] && ! mask_flag "$_mf" "$_mv"; then
        _mo+=$_mp${_mm:0:1} _mr=${_mr:$((${#_mp} + 1))}
        continue
      fi
      # ^ is the line's start, not the scan's: a match there after a value
      # that ended in a quote (--auth "x"-a y) starts one character on.
      if [ -z "$_mp" ] && [ -n "$_mo" ] && [ "${MASK_RE[$_mi]:0:3}" = "((^" ] &&
        [[ ${_mm:0:1} != [[:space:]] ]]; then
        _mo+=${_mr:0:1} _mr=${_mr:1}
        continue
      fi
      _mh=${MASK_TO[$_mi]}
      if [ "$_mi" -gt 0 ] && [[ $_mg == *[[:space:]] ]]; then
        while [[ $_ma =~ $MASK_NEXT ]]; do
          _mn=${BASH_REMATCH[0]} _mx=${BASH_REMATCH[3]} _mz=${BASH_REMATCH[1]}
          mask_name "$_mv" "$_mx" || break
          # Only a plain word: one the rule could read as a name, or that
          # moves its quotes, is left to the scan and the rule, as before.
          mask_plain "$_mx" || break
          case ${_ma:${#_mn}:1} in "" | [[:space:]]) ;; *) break ;; esac
          # Its quotes stay, so the rule pairs the line's quotes after it
          # as it did before.
          case $_mx in
            [\"\']*) _mh+="$_mz${_mx:0:1}<redacted>${_mx:0:1}" ;;
            *) _mh+="$_mz<redacted>" ;;
          esac
          _mv=$_mx _ma=${_ma:${#_mn}}
        done
      fi
      # A value, the last group, keeps a quote it closes but didn't open
      # ("PASSWORD=x" "HOST=y"), so the name rule after it reads the next
      # word as the line has it (#726).
      _mq=""
      if [ "$_mi" -gt 0 ]; then
        case $_mv in
          *\") _mq=${_mv//[!\"]/} ;;
          *\') _mq=${_mv//[!\']/} ;;
        esac
        [ "${#_mq}" -eq 1 ] || _mq=""
      fi
      _mo+=$_mp$_mg$_mh$_mq _mr=$_ma
    done
    _ms=$_mo$_mr
  done
  if [ "$_nc" -eq 0 ]; then shopt -u nocasematch; fi
  printf -v "$1" '%s' "$_ms"
}

# A line quoted as evidence: trimmed, masked, redacted by the name rule the
# backup log uses (#726), masked again, cut at 160 characters, and masked
# by the last pass's own patterns (#736). The rule
# reads what the mask shows, so nothing the mask hid can show. Three forms
# of a deploy/ file come first:
# - a unit's Key= whose key isn't a secret's is set aside, so
#   Environment=REDIS_PASS=x reads as the assignment it holds;
# - an = or : spaced from a secret's name joins it, and the value after an
#   = (password = x, --token= x, key ="x y", secret : x), as the rule
#   reads a name;
# - a first word that names a secret by a directive's word, with a value
#   after it, is a config file's directive (requirepass x), read as its
#   option. Not by pass or key: proxy_pass and ssl_certificate_key name an
#   upstream and a path, which is what the evidence shows.
# The rule joins words by one space, so a line it hides nothing in stays as
# the mask left it.
QL_KEY_RE='^[[:alpha:]][[:alnum:]]*='
QL_NAME_RE='^[[:alpha:]][[:alnum:]_.-]*$'
QL_CLOSE_RE="^[^\"'=:]+[\"']\$"
QL_DIRECTIVE_WORDS="password passwd passphrase token secret apikey"
ql_directive() {  # <name>: 0 when a config file's directive by that name holds a secret
  rp_listed "$1" "$SECRET_ARG_NAMES" || rp_listed "${1##*[._-]}" "$QL_DIRECTIVE_WORDS"
}
ql_secret_name() {  # <word>: 0 when it's an option or a bare name that marks a secret; 2 when only its value can say
  case $1 in
    -*) secret_arg_name "${1#"${1%%[!-]*}"}" ;;
    *) [[ $1 =~ $QL_NAME_RE ]] && secret_env_name "$1" ;;
  esac
}
ql_secret_word() {  # <word>: 0 when it's an option or a header's or pair's name that marks a secret
  local _qw=$1
  case $_qw in
    -?*)
      _qw=${_qw#"${_qw%%[!-]*}"}
      secret_arg_name "${_qw%%=*}" ;;
    *) secret_pair_name "$_qw" ;;
  esac
}
quote_line() {  # <var> <line>
  local _ql=$2 _qk="" _qd="" _qy _qr _qj _qo _qi _qn _qp _qc _qs _qx _qf _qa _qe=""
  local -a _qw=() _qv=()
  _ql=${_ql#"${_ql%%[![:space:]]*}"}
  # A line past QS_MAX isn't quoted (#731): its time grows faster than its
  # length, and a cut could leave a value's quote open. What isn't read
  # isn't shown.
  if [ "${#_ql}" -gt "$QS_MAX" ]; then
    printf -v "$1" '<a line of %s bytes, not quoted>' "${#_ql}"
    return 0
  fi
  mask_secrets _ql "$_ql"
  if [[ $_ql =~ $QL_KEY_RE ]]; then
    _qk=${BASH_REMATCH[0]}
    _qx=${_ql:${#_qk}}
    if secret_env_named "${_qk%=}" "${_qx%%[[:space:]]*}"; then _qk=""; else _ql=${_ql:${#_qk}}; fi
  fi
  # The words as read, joined as the rule joins them: what it shows of a
  # line it hides nothing in.
  read -r -a _qw <<<"$_ql" || true
  _qo=${_qw[*]-}
  redact_url_spans _qr "$_ql"
  read -r -a _qw <<<"$_qr" || true
  _qn=${#_qw[@]} _qi=0
  while [ "$_qi" -lt "$_qn" ]; do
    _qc=${_qw[$_qi]}
    if [ "$_qi" -gt 0 ]; then
      _qp=${_qv[${#_qv[@]} - 1]}
      _qs=0 _qy=$_qp
      # A quoted option, a spaced =, and a plain word that closes its quote
      # ("--requirepass = x") join as the unquoted one does (#739). Only
      # that word: a quote the join moved paired the line's quotes after it
      # otherwise, and showed what they had hidden.
      case $_qy in
        [\"\']-*)
          if [ "$_qc" = "=" ] && [[ ${_qw[$((_qi + 1))]-} =~ $QL_CLOSE_RE ]] &&
            [ "${_qw[$((_qi + 1))]: -1}" = "${_qy:0:1}" ]; then
            _qy=${_qy:1}
          fi ;;
      esac
      ql_secret_name "${_qy%=}" || _qs=$?
      if [ "$_qs" -ne 1 ]; then
        _qj="" _qx="" _qf=1 _qa=0
        if [ "$_qp" != "${_qp%=}" ]; then
          _qj=$_qc _qx=$_qc
        else
          case $_qc in
            =) [ "$((_qi + 1))" -ge "$_qn" ] || _qj="=${_qw[$((_qi + 1))]}" _qx=${_qw[$((_qi + 1))]} _qa=1 ;;
            :) [[ $_qp == -* ]] || _qj=":" _qx=${_qw[$((_qi + 1))]-} ;;
            =?*) _qj=$_qc _qx=${_qc:1} _qf=0 ;;
            :?*) [[ $_qp == -* ]] || _qj=$_qc _qx=${_qc:1} _qf=0 ;;
          esac
        fi
        # A word of its own that the rule reads as a secret's name, an
        # option or a header's or pair's, isn't joined as the value: the
        # rule hides its own (CR 3272). An auth name joins only a secret's
        # value: secret_value's, or secret_next's for a word of its own.
        if [ -n "$_qj" ] && [ "$_qf" -eq 1 ] && ql_secret_word "$_qx"; then _qj=""; fi
        if [ -n "$_qj" ] && [ "$_qs" -eq 2 ]; then
          if [ "$_qf" -eq 1 ]; then
            secret_next "$_qx" || _qj=""
          else
            secret_value "$_qx" || _qj=""
          fi
        fi
        if [ -n "$_qj" ]; then
          _qv[${#_qv[@]} - 1]=$_qp$_qj _qi=$((_qi + _qa + 1))
          continue
        fi
      fi
    fi
    _qv+=("$_qc")
    _qi=$((_qi + 1))
  done
  if [ -z "$_qk" ] && [ "${#_qv[@]}" -gt 1 ] && [[ ${_qv[0]} =~ $QL_NAME_RE ]] &&
    [[ ${_qv[1]} != [=:] ]] && ql_directive "${_qv[0]}"; then
    _qd=-- _qv[0]=--${_qv[0]}
  fi
  RW_QUOTE=""
  redact_words _qj ${_qv[@]+"${_qv[@]}"}
  redact_pairs _qj "$_qj"
  _qj=${_qj#"$_qd"}
  if [ "$_qj" != "$_qo" ]; then _ql=$_qj; fi
  mask_secrets _ql "$_qk$_ql"
  # The last pass runs on the cut line: a value it hides before the cut
  # brings nothing past it into view (#736). Its <redacted> may be longer
  # than the value, so the line is cut again after it (CR 3421).
  if [ "${#_ql}" -gt 160 ]; then _ql=${_ql:0:157} _qe=...; fi
  mask_secrets _ql "$_ql" late
  _ql+=$_qe
  if [ "${#_ql}" -gt 160 ]; then _ql="${_ql:0:157}..."; fi
  printf -v "$1" '%s' "$_ql"
}

# What the repo says of a component (#491). Only a deploy/ line that isn't a
# comment uses it: co-processor's deploy/processor.service said in a comment
# that its user is *not* in group docker, which read as in-use and hid a
# prune candidate. A comment, or prose (a .md file), is text alone. The
# evidence quotes the line, so the owner can judge it without the grep (#634).
named_by() {  # <ere>: NAMED (JSON array body); NAMED_USE, the deploy/ line that uses it; NAMED_TEXT, the deploy/ files that name it only in text
  local out f hit rel lines line re q
  NAMED="" NAMED_USE="" NAMED_TEXT=""
  word_ere re "$1"
  if [ -n "$repo" ] && [ -d "$repo" ]; then
    for f in deploy docs AGENTS.md README.md; do
      [ -e "$repo/$f" ] || continue
      capture out grep -rliE -- "$re" "$repo/$f"
      while IFS= read -r hit; do
        [ -n "$hit" ] || continue
        rel=${hit#"$repo"/}
        jpushs NAMED "$rel"
        case $rel in deploy/*) ;; *) continue ;; esac
        if [ -z "$NAMED_USE" ] && [[ $rel != *.md ]]; then
          capture lines grep -iE -- "$re" "$hit"
          while IFS= read -r line; do
            [[ $line =~ ^[[:space:]]*(#|\;|//) ]] && continue
            quote_line q "$line"
            NAMED_USE="$rel names it on a line that isn't a comment: $q"
            break
          done <<<"$lines"
          [ -z "$NAMED_USE" ] || continue
        fi
        NAMED_TEXT="${NAMED_TEXT:+$NAMED_TEXT, }$rel"
      done <<<"$out"
    done
  fi
  if [ -r "$config" ] && grep -qiE -- "$re" "$config" 2>/dev/null; then jpushs NAMED "the knob"; fi
}

# A host unit that uses a component (#491): an admin's unit or drop-in whose
# Requires=, After= or Exec* line names it. The component's own units, and
# their drop-ins, don't count: a name that starts with the component's, as
# postgresql@16-main and redis-server do, and app-redis-worker doesn't
# (CR 889). The name counts where it begins a word, as in named_by (#634).
# NAMED_UNIT := the first, in words, quoting the word that names it, or
# empty. Only the word: a host unit's command line is the host's, not the
# repo's, and may hold a secret no pattern knows (CR 2158).
unit_names() {  # <ere> [<engine>]
  local f base out re w q
  local -a ws=()
  NAMED_UNIT=""
  word_ere re "$1"
  for f in "$P_ROOT"/etc/systemd/system/*.service "$P_ROOT"/etc/systemd/system/*.service.d/*.conf; do
    [ -f "$f" ] || continue
    base=${f#"$P_ROOT"/etc/systemd/system/}
    base=${base%%/*}
    if grep -qiE -- "^($1)" <<<"$base"; then continue; fi
    capture out as_reader grep -m1 -iE -- "^[[:space:]]*(Requires|After|Exec[A-Za-z]*)=(.*[^A-Za-z0-9_.@+-])?-*($1)" "$f"
    if [ "$CAP_RC" -eq 0 ] && [ -n "$out" ]; then
      # A unit that runs a Redis or Valkey server is evidence for the one
      # it runs, never the other: @/usr/bin/valkey-server redis-server ...
      # names redis-server, and a Redis started from a file under
      # /etc/valkey names valkey (CR 2836). A drop-in is its unit's.
      case ${2-} in
        redis | valkey)
          redis_engine "${base%.d}" || true
          if [ "$RE_FROM" = run ] && [ "$RE_ENGINE" != "$2" ]; then continue; fi ;;
      esac
      q=""
      read -r -a ws <<<"${out#*=}" || true
      for w in ${ws[@]+"${ws[@]}"}; do
        w=${w#[\"\']} w=${w%[\"\']}
        if grep -qiE -- "$re" <<<"$w"; then q=$w; break; fi
      done
      trim out "${out%%=*}"
      if [ -n "$q" ]; then
        quote_line q "$q"
        NAMED_UNIT="${f#"$P_ROOT"} names it on its $out= line, as $q"
      else
        NAMED_UNIT="${f#"$P_ROOT"} names it on its $out= line"
      fi
      return 0
    fi
  done
}

# The security set only: what a dormant component costs is the security fixes
# it takes for nothing (nginx was in the set on six hosts). The simulation's
# security class counts, and so does the dry run's selection when its
# origins are security alone.
pending_in() {  # <var> <globs>: VAR := the pending security packages they match
  local _pi_i _pi_n _pi_m=""
  local -a _pi_all=()
  if [ "$DRY_SECURITY_ONLY" -eq 1 ]; then read -r -a _pi_all <<<"$SEC_EXACT" || true; fi
  for _pi_i in ${PK_NAME[@]+"${!PK_NAME[@]}"}; do
    if [ "${PK_CLASS[$_pi_i]}" = security ]; then _pi_all+=("${PK_NAME[$_pi_i]}"); fi
  done
  for _pi_n in ${_pi_all[@]+"${_pi_all[@]}"}; do
    if [ -n "$2" ] && glob_match "$_pi_n" "$2" && ! in_words "$_pi_n" "$_pi_m"; then _pi_m="$_pi_m $_pi_n"; fi
  done
  printf -v "$1" '%s' "${_pi_m# }"
}

listeners_for() {  # <var> <ports>: VAR := the listening addresses on them
  local _lf_a _lf_p _lf_m=""
  for _lf_a in ${SS_LOCAL[@]+"${SS_LOCAL[@]}"}; do
    for _lf_p in $2; do
      case $_lf_a in *":$_lf_p") _lf_m="$_lf_m $_lf_a" ;; esac
    done
  done
  printf -v "$1" '%s' "${_lf_m# }"
}

read_listeners() {
  local out line a
  live_cmd ss || return 0
  capture out ss -Hltn
  [ "$CAP_RC" -eq 0 ] || return 0
  while IFS= read -r line; do
    read -r _ _ _ a _ <<<"$line"
    if [ -n "$a" ]; then SS_LOCAL+=("$a"); fi
  done <<<"$out"
}

window_ok() {  # <days>: 30 days of evidence or more
  is_int "${1-}" && [ "$1" -ge 30 ]
}

# #719: a restart resets the counters an in-use verdict was read from, so
# after a run's reboot a busy Redis reads "up only 0 days". A reader whose
# unknown is only that sets UNK_RESET to the unit whose start its evidence
# counts from. An after reading that names its run (--run) then carries the
# run's last reading from before that unit's restart, if it read in-use:
# never dormant, whose 30 days must come from a source a boot doesn't reset
# (policy.md), and never over a fresh verdict, which is read first.
UNK_RESET=""
run_mtime() {  # <var> <path>: its mtime, read as root where the run's 0700 directory needs it
  local _rm=""
  file_mtime _rm "$2"
  if [ -z "$_rm" ]; then
    capture _rm as_root stat -c %Y -- "$2"
    case $_rm in '' | *[!0-9]*) _rm="" ;; esac
  fi
  printf -v "$1" '%s' "$_rm"
}
# The restart is the run's when the unit entered active after one of the
# run's readings and either before its last one (a held step's restart), or
# with the boot the run's reboot chain began: this boot started after the
# chain's time, and the unit before the boot finished starting. A later
# reboot, or a restart later in the boot, isn't the run's.
carry_in_use() {  # <name> <unit> <the unit whose start dates the evidence>: CARRY_WHY, CARRY_FROM
  local out d=$P_ROOT$run step res at rest m bulk="" src="" srcm="" last="" enter ct="" fin how=restart end v
  local re
  CARRY_WHY="" CARRY_FROM=""
  [ -n "$run" ] && [ "$postboot" -eq 0 ] || return 1
  unit_show "$3" ActiveState ActiveEnterTimestamp || return 1
  [ "$U_ActiveState" = active ] || return 1
  case $U_ActiveEnterTimestamp in @[0-9]*) enter=${U_ActiveEnterTimestamp#@} ;; *) return 1 ;; esac
  is_int "$enter" || return 1
  capture out as_reader cat -- "$d/steps"
  [ "$CAP_RC" -eq 0 ] || return 1
  while read -r step res at rest; do
    [ -n "$step" ] || continue
    if [ "$step" = bulk ] && is_int "$at"; then bulk=$at; fi
    run_mtime m "$d/probe-after-$step.json"
    [ -n "$m" ] || continue
    if [ -z "$last" ] || [ "$m" -gt "$last" ]; then last=$m; fi
    if [ "$m" -lt "$enter" ] && { [ -z "$srcm" ] || [ "$m" -ge "$srcm" ]; }; then src=$step srcm=$m; fi
  done <<<"$out"
  [ -n "$bulk" ] && [ -n "$src" ] && [ "$enter" -ge "$bulk" ] || return 1
  end=$last
  capture out as_reader cat -- "$d/reboot-chain.unit"
  if [ "$CAP_RC" -eq 0 ]; then
    read -r _ ct <<<"$out" || true
    stamp_epoch ct "${ct//[-:]/}"
  fi
  if [ -n "$ct" ] && is_int "$BTIME" && [ "$BTIME" -ge "$ct" ] && [ "$enter" -ge "$BTIME" ]; then
    capture out systemctl show --timestamp=unix -p FinishTimestamp
    fin=${out#FinishTimestamp=@}
    fin=${fin%%[!0-9]*}
    if is_int "$fin" && [ "$enter" -le "$fin" ]; then how=reboot end=$enter; fi
  fi
  [ "$enter" -le "$end" ] || return 1
  capture out as_reader cat -- "$d/probe-after-$src.json"
  [ "$CAP_RC" -eq 0 ] || return 1
  case $out in *'"dormant": ['*) out=${out#*\"dormant\": \[} ;; *) return 1 ;; esac
  case $out in *"{\"name\": \"$1\", \"unit\": \"$2\", "*) out=${out#*"{\"name\": \"$1\", \"unit\": \"$2\", "} ;; *) return 1 ;; esac
  re='"verdict": "([a-z-]+)", "evidence": "(([^"\\]|\\.)*)"'
  [[ $out =~ $re ]] || return 1
  [ "${BASH_REMATCH[1]}" = in-use ] || return 1
  v=${BASH_REMATCH[2]}
  v=${v//\\\\/$'\001'}
  v=${v//\\\"/\"}
  v=${v//$'\001'/\\}
  CARRY_FROM="$run/probe-after-$src.json"
  CARRY_WHY="in-use before this run's $how ($CARRY_FROM): $v"
}

# <name> <installed 0|1> <unit> <ports> <ere> <package globs> <workload json>
# <in-use evidence> <dormant evidence> <why unknown>
engine() {
  local name=$1 inst=$2 unit=$3 ports=$4 ere=$5 pkgs=$6 wl=$7 inuse=$8 dorm=$9 unk=${10}
  local e="" disk verdict=unknown why stage="" w x carried=""
  [ "$inst" -eq 1 ] || { UNK_RESET=""; return 0; }
  unit_disk_state disk "$unit"
  unit_show "$unit" ActiveState || true
  named_by "$ere"
  unit_names "$ere" "$name"
  if [ -z "$inuse" ]; then inuse=${NAMED_USE:-$NAMED_UNIT}; fi
  for x in keep disabled removed purged; do
    if exception_for "$x:$name" && [ "$EX_EXPIRED" = 0 ]; then
      stage=$x
      break
    fi
  done
  why=$unk
  if [ -n "$inuse" ]; then
    verdict=in-use why=$inuse
  elif [ -n "$stage" ]; then
    verdict=kept why="exception $stage:$name on knob line $EX_LINE, review by $EX_REVIEW"
  elif [ -n "$NAMED_TEXT" ]; then
    # Text isn't use, and isn't idleness either: the operator looks (#491).
    verdict=named why=${dorm:-$unk}
  elif [ -n "$dorm" ]; then
    verdict=dormant why=$dorm
  elif [ -n "$UNK_RESET" ] && carry_in_use "$name" "$unit" "$UNK_RESET"; then
    verdict=in-use why="$CARRY_WHY. Now: $unk" carried=$CARRY_FROM
  fi
  UNK_RESET=""
  jadds e name "$name"
  jadds e unit "$unit"
  jadds e disk "$disk"
  jaddsn e active_state "$U_ActiveState"
  listeners_for w "$ports"
  json_list x "$w"
  jadd e listeners "$x"
  jadd e workload "${wl:-null}"
  jadd e named_by "[$NAMED]"
  pending_in w "$pkgs"
  json_list x "$w"
  jadd e pending_security "$x"
  jadds e verdict "$verdict"
  jaddsn e evidence "$why"
  jaddsn e carried_from "$carried"
  if [ -n "$stage" ]; then jadds e exception "$stage:$name"; fi
  jpush DORMANT "{$e}"
  if [ "$verdict" = dormant ]; then
    finding dormant "dormant:$name" "keep:$name" "$name is installed and nothing uses it ($why). It's patch surface and attack surface for no benefit: propose a prune (policy.md), or declare exception keep:$name <review-by> <reason>."
  elif [ "$verdict" = unknown ] || { [ "$verdict" = named ] && [ -z "$dorm" ]; }; then
    # As a boot leaves one whose evidence it reset: idle, but not for the
    # 30 days a verdict needs (policy.md).
    unjudged "dormant:$name" "whether anything uses it can't be told: $why"
    unjudged "named:$name" "whether anything uses it can't be told: $why"
  elif [ "$verdict" = named ] && [ -n "$dorm" ]; then
    finding dormant "named:$name" "keep:$name" "$name is installed, and $NAMED_TEXT names it only in a comment or prose, which isn't use ($dorm). Read what it says, and look before proposing a prune (pruning.md), or declare exception keep:$name <review-by> <reason>."
  fi
}

idle_verdict() {  # <unit> <state> [<log dir>] [<package globs>]: sets DORM or UNK from how long the unit has been idle
  idle_days "$1" "${3-}" "${4-}"
  if window_ok "$IDLE"; then
    DORM="$2 for $IDLE days${IDLE_FROM:+, $IDLE_FROM}"
  else
    UNK="$2 for ${IDLE:-an unknown number of} days: fewer than 30${IDLE_FROM:+, $IDLE_FROM}"
  fi
}

read_docker() {
  local inst=0 out c im vol state
  WL="" INUSE="" DORM="" UNK=""
  if installed docker.io || installed docker-ce || [ -x "$P_ROOT/usr/bin/dockerd" ]; then inst=1; fi
  if [ "$inst" -eq 1 ]; then
    unit_show docker.service ActiveState || true
    if [ "$U_ActiveState" = active ] && live_cmd docker; then
      capture out docker_cmd ps -aq
      if [ "$CAP_RC" -eq 0 ]; then
        nlines c "$out"
        capture out docker_cmd images -q
        nlines im "$out"
        capture out docker_cmd volume ls -q
        nlines vol "$out"
        WL="{\"containers\": $c, \"images\": $im, \"volumes\": $vol}"
        active_days docker.service
        if [ "$c" -gt 0 ]; then
          INUSE="$c containers"
        elif window_ok "$ACTIVE"; then
          DORM="active for $ACTIVE days with no container in any state"
        else
          UNK="no container in any state, but active for only ${ACTIVE:-an unknown number of} days: fewer than 30"
        fi
      else
        UNK="docker couldn't be read, as the user or as root"
      fi
    elif [ "$U_ActiveState" = active ]; then
      UNK="active, but the docker CLI isn't on PATH, so its containers weren't read"
    elif [ -n "$U_ActiveState" ]; then
      # Idle isn't empty: what's on disk would go with a prune.
      state=$U_ActiveState
      docker_on_disk
      if [ -z "$DISK_CONTAINERS" ]; then
        UNK="$state, and what it holds on disk couldn't be read as root"
      else
        WL="{\"containers\": $DISK_CONTAINERS, \"volumes\": $DISK_VOLUMES, \"read_from\": \"disk\"}"
        if [ "$DISK_CONTAINERS" -gt 0 ] || [ "$DISK_VOLUMES" -gt 0 ]; then
          UNK="$state, but $DISK_CONTAINERS containers and $DISK_VOLUMES volumes are on disk, and a prune would take them"
        else
          # Docker logs to the journal: it has no log directory.
          idle_verdict docker.service "$state" "" 'docker.io docker-ce'
        fi
      fi
    else
      UNK="its state couldn't be read"
    fi
  fi
  # Its CLI plugins too, by Ubuntu's names and Docker's own (#611), as
  # _prune-lib.sh's roots_of docker.
  engine docker "$inst" docker.service "" 'docker|containerd' 'docker.io docker-ce* docker-buildx docker-buildx-plugin docker-compose docker-compose-plugin docker-compose-v2 containerd* runc' "$WL" "$INUSE" "$DORM" "$UNK"
}

read_postgres() {
  local inst=0 out p r c online=0 nusr=0 wr=0 window="" reset d db writes own created started sess ses=0 ses_why="" ver name status up="" up_unit="" pg_own="" span_unknown=0 gap="" down="" down_from=""
  local -a df=()
  WL="" INUSE="" DORM="" UNK=""
  if have dpkg-query; then
    capture out dpkgq -W -f "$DPKG_PKG_STATUS" 'postgresql-[0-9]*'
    while IFS= read -r p; do
      case $p in *" ii"*) inst=1 ;; esac
    done <<<"$out"
  fi
  if [ "$inst" -eq 1 ]; then
    for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
      IFS=$KNOB_US read -r -a df <<<"$r"
      if [ "${df[0]}" = postgres ]; then INUSE="a datastore line declares it"; fi
    done
    if [ -z "$PG_CLUSTERS" ] && ! read_pg_clusters; then
      UNK="pg_lsclusters couldn't be read"
    elif [ -z "$PG_CLUSTERS" ]; then
      UNK="no cluster"
    else
      # Every cluster counts: an online one once its catalogs were read, a
      # down one by its own unit's idle time. postgresql.service can't speak
      # for them: on Debian it's an umbrella that stays active (exited) with
      # every cluster down.
      for c in $PG_CLUSTERS; do
        IFS=/ read -r ver name _ status _ <<<"$c"
        if [ "$status" = online ]; then
          online=1
          if ! in_words "$ver/$name" "$PG_READ"; then gap="$gap $ver/$name (unread)"; fi
        else
          # Every cluster logs its start and its stop there (#633).
          idle_days "postgresql@$ver-$name.service" /var/log/postgresql "postgresql-$ver"
          if ! window_ok "$IDLE"; then
            gap="$gap $ver/$name (down ${IDLE:-an unknown number of} days${IDLE_FROM:+, $IDLE_FROM})"
          elif [ -z "$down" ] || [ "$IDLE" -lt "$down" ]; then
            down=$IDLE down_from=$IDLE_FROM
          fi
        fi
      done
      if [ "$online" -eq 0 ] && [ -z "$gap" ]; then
        DORM="every cluster down, the latest for $down days${down_from:+, $down_from}"
      elif [ "$online" -eq 0 ]; then
        UNK="every cluster down, but not each for 30 days:$gap"
      elif [ -z "${PG_READ// /}" ]; then
        UNK="its activity needs a login as postgres, and that failed"
      elif [ -n "$gap" ]; then
        UNK="not every cluster could be judged:$gap"
      else
        for r in ${PG_ROWS[@]+"${PG_ROWS[@]}"}; do
          IFS=$KNOB_US read -r _ db writes reset own created started sess <<<"$r"
          case $db in template0 | template1) continue ;; esac
          # postgres counts as a database of its own only with tables in it.
          if [ "$db" = postgres ]; then
            if ! is_int "$own"; then pg_own=unknown; continue; fi
            if [ "$own" -eq 0 ]; then continue; fi
          fi
          nusr=$((nusr + 1))
          if is_int "$writes"; then wr=$((wr + writes)); fi
          # No row written isn't idleness: an app may only read. sessions
          # counts client connections alone (a read moves it, autovacuum
          # doesn't: measured on 16), so a database with none had no client.
          # postgres's own include the probe's, and before 14 there's none.
          if [ "$db" = postgres ]; then
            ses_why="the postgres database's sessions include the probe's own"
          elif is_int "$sess"; then
            ses=$((ses + sess))
          else
            ses_why="the server counts no sessions (before Postgres 14)"
          fi
          # What its counters cover: since a reset, or else since the later of
          # its creation and the server's start. Never reset, they outlive a
          # clean restart but not a crash, and they begin with the database,
          # so the server's start alone overstates one created after it
          # (measured on 16).
          d=""
          if is_int "$reset"; then
            d=$(((P_NOW - reset) / 86400))
          elif is_int "$created" && is_int "$started"; then
            if [ "$created" -gt "$started" ]; then started=$created; fi
            d=$(((P_NOW - started) / 86400))
          fi
          if [ -z "$d" ]; then
            span_unknown=1
          elif [ -z "$window" ] || [ "$d" -lt "$window" ]; then
            window=$d
          fi
        done
        if [ "$span_unknown" -eq 1 ]; then window=""; fi
        # With no database to read, the servers' own uptime bounds the
        # evidence: in a container, or after a soft reboot, the kernel booted
        # long before them.
        for c in $PG_CLUSTERS; do
          case $c in */online/*)
            IFS=/ read -r ver name _ <<<"$c"
            active_days "postgresql@$ver-$name.service"
            if is_int "$ACTIVE" && { [ -z "$up" ] || [ "$ACTIVE" -lt "$up" ]; }; then up=$ACTIVE up_unit=postgresql@$ver-$name.service; fi ;;
          esac
        done
        WL="{\"databases\": $nusr, \"writes_since_stats_reset\": $wr, \"sessions_since_stats_reset\": $ses}"
        if [ -n "$ses_why" ]; then WL="{\"databases\": $nusr, \"writes_since_stats_reset\": $wr, \"sessions_since_stats_reset\": null}"; fi
        if [ "$nusr" -eq 0 ] && [ -n "$pg_own" ]; then
          UNK="no database but postgres and the templates, but whether postgres holds tables of its own wasn't read"
        elif [ "$nusr" -eq 0 ]; then
          if window_ok "$up"; then
            DORM="no database but postgres and the templates, up $up days"
          else
            UNK="no database but postgres and the templates, but up only ${up:-an unknown number of} days: fewer than 30" UNK_RESET=$up_unit
          fi
        elif [ "$wr" -gt 0 ]; then
          INUSE=${INUSE:-"$wr rows written since the statistics were reset"}
        elif [ -n "$ses_why" ]; then
          UNK="no row written, but whether anything read it isn't known: $ses_why"
        elif [ "$ses" -gt 0 ]; then
          UNK="no row written, but $ses sessions since the statistics were reset: a read and a backup look alike"
        elif window_ok "$window"; then
          DORM="$nusr databases, and no row written and no session in the $window days their statistics cover"
        elif [ -n "$window" ]; then
          UNK="no row written, but the statistics cover only $window days: fewer than 30"
        else
          UNK="no row written, but how many days the statistics cover couldn't be read"
        fi
      fi
    fi
  fi
  engine postgres "$inst" postgresql.service 5432 'postgres|psql|pg_dump' 'postgresql-* libpq5' "$WL" "$INUSE" "$DORM" "$UNK"
}

# Redis, and Ubuntu's Valkey, which renames its unit, client, log directory
# and packages, and co-installs with redis-server (#706): each its own
# engine, read the same way. broker keeps a stopped redis-server for
# rollback while its Valkey serves, so a datastore line counts for the
# engine its unit runs (redis_engine), not for both.
read_redis() {
  read_redis_engine redis redis-server /var/log/redis 'redis-server redis-tools redis'
  read_redis_engine valkey valkey-server /var/log/valkey 'valkey-server valkey-tools valkey-redis-compat'
}

read_redis_engine() {  # <engine> <server package, and its unit's name> <log dir> <package globs>
  local name=$1 server=$2 inst=0 out r keys=0 up="" v look=0 exp=0 subs=0 clients="" seen=0 cli u ports="" held=0
  local -a df=() addr=()
  WL="" INUSE="" DORM="" UNK=""
  if installed "$server"; then inst=1; fi
  if [ "$inst" -eq 1 ]; then
    # Its postinst restarts it on an upgrade (noble's redis-server and
    # valkey-server both): outside every hold step, the bulk would. A hold
    # line naming the redis step replaces the default, and a cohort knob's
    # names redis-server alone (CR 2829).
    for r in ${KNOB_HOLD[@]+"${KNOB_HOLD[@]}"}; do
      IFS=$KNOB_US read -r -a df <<<"$r"
      if glob_match "$server" "${df[1]}"; then held=1; fi
    done
    if [ "$held" -eq 0 ]; then
      finding knob "hold:$server" "" "$server is installed, and no hold step's globs cover it: its postinst restarts it on an upgrade, so the bulk would restart it outside a held step. A hold line naming a default step replaces that default: add $server ${server%-server}-tools to the line for the redis step (knob.md)."
    fi
    for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
      IFS=$KNOB_US read -r -a df <<<"$r"
      [ "${df[0]}" = redis ] || continue
      unit_name u "${df[1]}"
      redis_engine "$u" || true
      if [ "$RE_ENGINE" = "$name" ]; then INUSE="a datastore line declares it"; fi
    done
    # The client its server takes (#706), at the address its own file and
    # arguments set: Redis and Valkey may both run, each on its own port
    # (CR 2828). Unauthenticated, as before, and over TCP where it listens
    # on a port, a unixsocket's too: the probe isn't root.
    redis_conf "$server.service"
    redis_addr tcp
    cli=$RE_CLI addr=("${RA_ARGS[@]}")
    unit_show "$server.service" ActiveState || true
    # What listens is its own only while it runs: a stopped one's port may
    # be another's, as a rollback redis-server's is Valkey's.
    if [ "$U_ActiveState" = active ]; then ports=$RA_PORT; fi
    if [ "$U_ActiveState" = active ] && live_cmd "$cli"; then
      capture out "$cli" "${addr[@]}" INFO
      out=${out//$'\r'/}
      if [ "$CAP_RC" -eq 0 ] && [[ $out == *uptime_in_days:* ]]; then
        while IFS= read -r r; do
          case $r in
            uptime_in_days:*) up=${r#uptime_in_days:} ;;
            db[0-9]*:keys=*)
              r=${r#*keys=}
              r=${r%%,*}
              if is_int "$r"; then keys=$((keys + r)); fi ;;
            # No key isn't idleness: a cache whose keys expired, or a bus,
            # holds none. A fresh server reads 0 for each of these, and 1
            # client, the probe's own (measured on 7).
            keyspace_hits:* | keyspace_misses:* | expired_keys:* | pubsub_channels:* | pubsub_patterns:* | connected_clients:*)
              v=${r#*:}
              if is_int "$v"; then
                seen=$((seen + 1))
                case $r in
                  keyspace_*) look=$((look + v)) ;;
                  expired_keys:*) exp=$v ;;
                  pubsub_*) subs=$((subs + v)) ;;
                  *) clients=$v ;;
                esac
              fi ;;
          esac
        done <<<"$out"
        WL="{\"keys\": $keys, \"uptime_days\": ${up:-null}, \"key_lookups\": $look, \"expired_keys\": $exp, \"subscriptions\": $subs, \"clients\": ${clients:-null}}"
        if [ "$keys" -gt 0 ]; then
          INUSE=${INUSE:-"$keys keys"}
        elif [ "$look" -gt 0 ]; then
          INUSE=${INUSE:-"no key now, but $look key lookups since it started"}
        elif [ "$exp" -gt 0 ]; then
          INUSE=${INUSE:-"no key now, but $exp keys expired since it started"}
        elif [ "$subs" -gt 0 ]; then
          INUSE=${INUSE:-"no key, but $subs pub/sub subscriptions"}
        elif is_int "$clients" && [ "$clients" -gt 1 ]; then
          INUSE=${INUSE:-"no key, but $((clients - 1)) clients besides the probe"}
        elif [ "$seen" -lt 6 ]; then
          UNK="no key, but INFO lacked the lookup, expiry, subscription or client counts"
        elif window_ok "$up"; then
          DORM="no key, and no lookup, expiry, subscription or client but the probe in the $up days it's been up"
        else
          UNK="no key, but up only ${up:-an unknown number of} days: fewer than 30" UNK_RESET=$server.service
        fi
      else
        # Unauthenticated, so a Redis that needs a login answers NOAUTH, and
        # nothing reaches its ACL LOG (#379; measured on 7.0).
        case $out in
          NOAUTH*) UNK="active, but it needs a login (INFO answered NOAUTH), so its keys weren't read" ;;
          *) UNK="$cli INFO couldn't be read${CAP_ERR:+: $CAP_ERR}" ;;
        esac
      fi
    elif [ "$U_ActiveState" = active ]; then
      UNK="active, but $cli isn't on PATH, so its keys weren't read"
    elif [ -n "$U_ActiveState" ]; then
      idle_verdict "$server.service" "$U_ActiveState" "$3" "$server"
    else
      UNK="its state couldn't be read"
    fi
  fi
  engine "$name" "$inst" "$server.service" "$ports" "$name" "$4" "$WL" "$INUSE" "$DORM" "$UNK"
}

read_nginx() {
  local inst=0 sites=0 other=0 s
  WL="" INUSE="" DORM="" UNK=""
  if installed nginx || installed nginx-core || installed nginx-full || installed nginx-light; then inst=1; fi
  if [ "$inst" -eq 1 ]; then
    for s in "$P_ROOT"/etc/nginx/sites-enabled/*; do
      if [ ! -e "$s" ] && [ ! -L "$s" ]; then continue; fi
      sites=$((sites + 1))
      if [ "${s##*/}" != default ]; then other=$((other + 1)); fi
    done
    WL="{\"sites_enabled\": $sites}"
    unit_show nginx.service ActiveState || true
    if [ "$U_ActiveState" = active ]; then
      if [ "$other" -gt 0 ]; then
        INUSE="active, with $other sites besides default"
      else
        UNK="active with only the default site: whether anything calls it isn't read"
      fi
    elif [ -n "$U_ActiveState" ]; then
      idle_verdict nginx.service "$U_ActiveState" /var/log/nginx 'nginx nginx-core nginx-full nginx-light'
    else
      UNK="its state couldn't be read"
    fi
  fi
  engine nginx "$inst" nginx.service '80 443' 'nginx' 'nginx nginx-* libnginx-*' "$WL" "$INUSE" "$DORM" "$UNK"
}

# Ollama and Qdrant come from outside apt, and are found by their unit or
# binary.
read_unpackaged() {  # <name> <unit> <binary> <store> <ports>
  local inst=0 ud out n=""
  WL="" INUSE="" DORM="" UNK=""
  unit_disk_state ud "$2"
  if [ -x "$P_ROOT$3" ] || [ "$ud" != not-found ]; then inst=1; fi
  if [ "$inst" -eq 1 ]; then
    if [ -d "$P_ROOT$4" ]; then
      if [ "$P_PRIV" != none ]; then
        capture out as_root find "$P_ROOT$4" -mindepth 1 -maxdepth 4 -type f
      else
        capture out find "$P_ROOT$4" -mindepth 1 -maxdepth 4 -type f
      fi
      if [ "$CAP_RC" -eq 0 ]; then nlines n "$out"; fi
    fi
    WL="{\"stored_files\": ${n:-null}}"
    unit_show "$2" ActiveState || true
    if is_int "$n" && [ "$n" -gt 0 ]; then
      INUSE="$n files under $4"
    elif [ -n "$U_ActiveState" ] && [ "$U_ActiveState" != active ]; then
      idle_verdict "$2" "$U_ActiveState"
    elif [ "$n" = 0 ] && [ "$U_ActiveState" = active ]; then
      active_days "$2"
      if window_ok "$ACTIVE"; then
        DORM="active for $ACTIVE days with nothing stored under $4"
      else
        UNK="nothing stored under $4, but active for only ${ACTIVE:-an unknown number of} days: fewer than 30"
      fi
    else
      UNK="whether anything calls it isn't read"
    fi
  fi
  engine "$1" "$inst" "$2" "$5" "$1" "" "$WL" "$INUSE" "$DORM" "$UNK"
}

read_dormant() {
  read_listeners
  read_docker
  read_postgres
  read_redis
  read_nginx
  read_unpackaged ollama ollama.service /usr/local/bin/ollama /usr/share/ollama/.ollama/models/manifests 11434
  read_unpackaged qdrant qdrant.service /usr/local/bin/qdrant /var/lib/qdrant/storage/collections '6333 6334'
  not_read "whether each component came with the image or was installed later: that needs the image's build date, and the guest sees neither its image's digest nor its date (the profile's Detection)"
}

# --- after the boot (reboot-and-record.md §6) -------------------------------
POST=""
# A failed check files a finding; the <what> an exception may cover is the
# same reading's before a run, so the knob's line holds after the boot too
# (#534).
check() {  # <name> <ok 1|0|""> <evidence> [<what an exception names>]
  local e=""
  jadds e check "$1"
  jaddb e ok "$2"
  jaddsn e evidence "$3"
  jpush POST "{$e}"
  if [ "$2" = 0 ]; then finding post-boot "post-boot:$1" "${4:-}" "$1: $3"; fi
}

# The boot is when the tailnet's default re-applied over the node's own
# setting (#357), so it's read again after one.
check_tailscale_auto_update() {
  read_tailscale
  installed tailscale || return 0
  case $TS_APPLY in
    false) check tailscale:auto-update 1 "AutoUpdate.Apply is false" ;;
    true)
      if exception_for tailscale:auto-update && [ "$EX_EXPIRED" = 0 ]; then
        check tailscale:auto-update 1 "AutoUpdate.Apply is true, excepted by knob line $EX_LINE"
      else
        check tailscale:auto-update 0 "AutoUpdate.Apply is true after the boot: the tailnet's default re-applies over the node's setting, so turn it off for the tailnet too (policy.md)"
      fi ;;
    null) check tailscale:auto-update "" "AutoUpdate.Apply is null: nothing set it on the node" ;;
    *) check tailscale:auto-update "" "tailscale debug prefs couldn't be read" ;;
  esac
}

JOURNAL_VERDICT=unknown
check_shutdown() {
  local c ver name port status log out line ok ev
  if read_pg_clusters; then
    for c in $PG_CLUSTERS; do
      IFS=/ read -r ver name port status log <<<"$c"
      ok="" ev="its log couldn't be read as root"
      if [ -n "$log" ] && [ "$P_PRIV" != none ]; then
        capture out as_root tail -n 400 "$P_ROOT$log"
        if [ "$CAP_RC" -eq 0 ]; then
          ev="no shutdown line in the log's last 400 lines"
          while IFS= read -r line; do
            case $line in
              *"database system was shut down at"*) ok=1 ev="database system was shut down, and no redo followed" ;;
              *"database system was interrupted"*) ok=0 ev="database system was interrupted" ;;
              *"redo starts"*) ok=0 ev="redo starts: it recovered from a crash" ;;
            esac
          done <<<"$out"
        fi
      fi
      check "shutdown:postgres:$ver/$name" "$ok" "$ev"
    done
  fi
  if live_cmd journalctl; then
    capture out jctl -k -b 0 -q --no-pager
    if [ "$CAP_RC" -eq 0 ]; then
      case $out in
        *orphan*) check shutdown:ext4-orphans 0 "the kernel ran orphan recovery at this boot: the last shutdown wasn't clean" ;;
        *) check shutdown:ext4-orphans 1 "no orphan recovery in this boot's kernel log" ;;
      esac
    fi
  fi
  check_journal_record
}

# The shutdown's own record (#356). A persistent journal survives the boot,
# so the previous boot's last lines are read: journald's "Journal stopped"
# is its last, written only when the shutdown reached it. A volatile one is
# gone, and the chain's copy in <run>/journal is the record: reboot-chain.sh
# writes it there, one directory per journal it copied.
# The run a post-boot probe reads: --run, or the newest one under
# /var/backups, or empty.
post_run_dir() {  # <var>
  local _pr_r=$run _pr_t
  if [ -z "$_pr_r" ]; then
    for _pr_t in "$P_ROOT"/var/backups/patching-hosts-2*; do
      if [ -d "$_pr_t" ]; then _pr_r=${_pr_t#"$P_ROOT"}; fi
    done
  fi
  printf -v "$1" '%s' "$_pr_r"
}

# The skill's commit for the reading (#720), and with a run, the bulk's,
# the last bulk line of its skill-commits. Where they differ, a notice: a
# finding new since may be the skill's, not the host's. Never a finding, since
# the commit is no reading of the host.
R_SKILL=""
read_skill() {  # <the run's directory, or empty>
  local _rk_o _rk_s _rk_c _rk_rest _rk_b="" _rk_n="" _rk_p
  skill_commit "$_libdir"
  skill_dirty "${_libdir%/*}"
  if [ -n "$1" ]; then
    capture _rk_o as_reader cat -- "$P_ROOT$1/skill-commits"
    if [ "$CAP_RC" -eq 0 ]; then
      while read -r _rk_s _rk_c _rk_rest; do
        if [ "$_rk_s" = bulk ]; then _rk_b=$_rk_c; fi
      done <<<"$_rk_o"
    fi
  fi
  [[ $_rk_b =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] || _rk_b=""
  R_SKILL=""
  jaddsn R_SKILL commit "$SKILL_COMMIT"
  case $SKILL_DIRTY in
    1) jadd R_SKILL dirty true ;;
    0) jadd R_SKILL dirty false ;;
    *) jadd R_SKILL dirty null ;;
  esac
  jaddsn R_SKILL source "$SKILL_SOURCE"
  jaddsn R_SKILL bulk_commit "$_rk_b"
  if [ -n "$SKILL_COMMIT" ] && [ -n "$_rk_b" ] && [ "$SKILL_COMMIT" != "$_rk_b" ]; then
    # The skill's own directory in its checkout: skills/patching-hosts in
    # this repo or a vendored copy of it.
    _rk_p=${_libdir%/*}
    _rk_p=${_rk_p#"$SKILL_CHECKOUT"/}
    _rk_o="git -C $SKILL_CHECKOUT log ${_rk_b:0:12}..${SKILL_COMMIT:0:12} -- $_rk_p"
    if [ -z "$SKILL_CHECKOUT" ]; then
      _rk_o="git log ${_rk_b:0:12}..${SKILL_COMMIT:0:12} -- skills/patching-hosts, in a checkout of the skill's repo (this copy came from git archive)"
    fi
    _rk_n="this reading ran ${SKILL_COMMIT:0:12}; the bulk ran ${_rk_b:0:12}: a finding new since may come from the skill, not the host. What changed: $_rk_o"
  fi
  jaddsn R_SKILL notice "$_rk_n"
}

# Each Qdrant against the counts the run's recovery point took (#367).
check_qdrant() {
  local r u qurl qkey rd="" rec cpath before left
  local -a f=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    [ "${f[0]}" = qdrant ] || continue
    unit_name u "${f[1]}"
    read -r _ qurl qkey <<<"${f[2]}"
    if [ "$P_LIVE" -ne 1 ] || [ "$P_PRIV" = none ]; then
      check "qdrant:$u" "" "its counts need a running system, read as root"
      continue
    fi
    [ -n "$rd" ] || post_run_dir rd
    if [ -z "$rd" ]; then
      check "qdrant:$u" "" "no run directory under /var/backups/patching-hosts-<UTC>: pass --run, the run whose recovery point counted it"
      continue
    fi
    capture rec as_root cat "$P_ROOT$rd/recovery-point"
    if [ "$CAP_RC" -ne 0 ]; then
      check "qdrant:$u" "" "$rd/recovery-point couldn't be read as root"
      continue
    fi
    qdrant_counts_path cpath "$rec" "$u"
    if [ -z "$cpath" ]; then
      check "qdrant:$u" "" "$rd/recovery-point holds no counts of it: an older version of the skill took it (before #848 where a backup unit covered it, #367 otherwise), or it was taken before its datastore line. List its collections and their counts by hand"
      continue
    fi
    capture before as_root cat "$P_ROOT$cpath"
    if [ "$CAP_RC" -ne 0 ]; then
      check "qdrant:$u" "" "$cpath couldn't be read as root"
      continue
    fi
    post_left left
    qdrant_settle "$qurl" "$qkey" "$before" "$left"
    check "qdrant:$u" "$QL_OK" "$QL_WHY"
  done
}

# Each depends line after the boot (#384): the unit is active, and it
# entered active before the data store did.
check_depends() {
  local r ds u t_ds t_u
  local -a f=()
  for r in ${KNOB_DEPENDS[@]+"${KNOB_DEPENDS[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    unit_name ds "${f[0]}"
    unit_name u "${f[1]}"
    t_ds="" t_u=""
    if unit_show "$ds" ActiveEnterTimestampMonotonic; then t_ds=$U_ActiveEnterTimestampMonotonic; fi
    if ! unit_show "$u" ActiveState ActiveEnterTimestampMonotonic || ! is_int "$t_ds"; then
      check "depends:$ds:$u" "" "systemctl couldn't be read"
    elif [ "$U_ActiveState" != active ]; then
      check "depends:$ds:$u" 0 "$u is $U_ActiveState, and $ds needs it up first"
    else
      t_u=$U_ActiveEnterTimestampMonotonic
      if ! is_int "$t_u"; then
        check "depends:$ds:$u" "" "$u's start couldn't be read"
      elif [ "$t_u" -le "$t_ds" ]; then
        check "depends:$ds:$u" 1 "$u entered active before $ds"
      else
        check "depends:$ds:$u" 0 "$u entered active after $ds: its start at this boot didn't wait for it" "depends:$ds:$u"
      fi
    fi
  done
}

# Each Redis from its own log (#380): a clean shutdown before the boot, and
# a load and a ready after it.
check_redis() {
  local r u left
  local -a f=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    [ "${f[0]}" = redis ] || continue
    unit_name u "${f[1]}"
    if [ "$P_LIVE" -ne 1 ] || [ "$P_PRIV" = none ]; then
      check "redis:$u" "" "its log needs a running system, read as root"
      continue
    fi
    post_left left
    redis_settle "$u" "$left"
    check "redis:$u" "$RL_OK" "$RL_WHY"
  done
}

# Each Redis under appendonly yes, its AOF manifest's base against the one
# its recovery point recorded (#733): a moved base is a rewrite, whichever
# process did it, which INFO's aof_rewrites, reset with the process, can't
# say. Its own check, since a post_boot entry carries no notice: ok with the
# move named, unknown where a side can't be read, never a failure, since a
# rewrite loses nothing. One whose file says appendonly no, and whose record
# holds no base, gets none.
check_redis_aof() {
  local r u p rd="" rec="" rec_read=0 before="" now
  local -a f=()
  for r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    [ "${f[0]}" = redis ] || continue
    unit_name u "${f[1]}"
    if [ "$P_LIVE" -ne 1 ] || [ "$P_PRIV" = none ]; then
      redis_conf "$u"
      redis_persistence p
      [ "$p" = rdb ] || [ "$p" = none ] ||
        check "redis-aof:$u" "" "its AOF's base needs a running system, read as root"
      continue
    fi
    if [ "$rec_read" -eq 0 ]; then
      rec_read=1
      post_run_dir rd
      if [ -n "$rd" ]; then
        capture rec as_root cat "$P_ROOT$rd/recovery-point"
        [ "$CAP_RC" -eq 0 ] || rec=""
      fi
    fi
    before=""
    aof_base_recorded before "$rec" "$u"
    redis_conf "$u"
    redis_persistence p
    if [ -z "$before" ] && { [ "$p" = rdb ] || [ "$p" = none ]; }; then continue; fi
    if [ -z "$rd" ]; then
      check "redis-aof:$u" "" "no run directory under /var/backups/patching-hosts-<UTC>: pass --run, the run whose recovery point recorded its AOF's base"
    elif [ -z "$rec" ]; then
      check "redis-aof:$u" "" "$rd/recovery-point couldn't be read as root"
    elif [ -z "$before" ]; then
      check "redis-aof:$u" "" "$rd/recovery-point holds no AOF base of it: it's older than #733, it didn't run appendonly yes then, or its persistence read unknown then (an include line, or a file root couldn't read), so its base wasn't read"
    elif [ "$before" = unknown ]; then
      check "redis-aof:$u" "" "the recovery point couldn't read its AOF's base, so whether it moved can't be said"
    else
      aof_base now
      aof_compare "$before" "$now" "at the recovery point"
      check "redis-aof:$u" "$AC_OK" "$AC_WHY"
    fi
  done
}

# PID 1's own shutdown lines in the previous boot, judged by their presence
# (#684). The new boot's pid1_log_target isn't the target the shutdown ran
# on: the first reload after a boot can move PID 1 to the console, as
# exeuntu's container-overrides.conf does. Its kmsg lines are journald's
# _TRANSPORT=kernel SYSLOG_PID=1, with no _PID (CR 2775). Present, they're evidence of the
# shutdown; absent, they're none either way, so that reads unknown, not a
# failure.
check_pid1_lines() {  # after previous_boot
  local out ev=""
  capture out jctl "${PB_ARGS[@]}" _PID=1 + _TRANSPORT=kernel SYSLOG_PID=1 -n 200 -q --no-pager -o cat
  if [ "$CAP_RC" -ne 0 ]; then
    check shutdown:pid1-lines "" "PID 1's lines in the previous boot couldn't be read (${CAP_ERR:-exit $CAP_RC})$PB_NONE"
    return 0
  fi
  case $out in *"Reached target final.target"*) ev="Reached target final.target" ;; esac
  case $out in *"Shutting down."*) ev="${ev:+$ev, }Shutting down." ;; esac
  if [ -n "$ev" ]; then
    check shutdown:pid1-lines 1 "the previous boot's journal holds PID 1's own shutdown lines: $ev$PB_WHERE"
  else
    check shutdown:pid1-lines "" "the previous boot's journal holds none of PID 1's shutdown lines (Reached target final.target, Shutting down.): a reload may have moved PID 1 to the console before the shutdown, as exeuntu's container-overrides.conf does, so their absence says nothing either way$PB_WHERE"
  fi
}

# Which journal holds the previous boot (#822). `journalctl -b -1` reads only
# the directory named for the current /etc/machine-id, and a host whose ID was
# reset in its last life boots into a new one. So the directory the chain
# recorded comes first, then -b -1, then the newest other directory. Either
# directory counts only where its last line is at most PB_SPAN_S before this
# boot: an older one is another life's. Its last boot is -b 0 there: under -D,
# -b -1 is the one before (measured on systemd 255).
PB_SPAN_S=3600
PB_ARGS=(-b -1) PB_WHERE="" PB_NONE="" PB_OWN=1
journal_end() {  # <var> <machine ID>: when its last line was logged, where that's just before this boot
  local _je_o
  printf -v "$1" '%s' ""
  [ -n "$BTIME" ] || return 0
  capture _je_o jctl -D "$P_ROOT/var/log/journal/$2" -n 1 -q --no-pager -o short-unix
  [ "$CAP_RC" -eq 0 ] || return 0
  _je_o=${_je_o%%[. ]*}
  is_int "$_je_o" || return 0
  # A minute over: the clock can step at the boot.
  if [ "$_je_o" -ge $((BTIME - PB_SPAN_S)) ] && [ "$_je_o" -le $((BTIME + 60)) ]; then
    printf -v "$1" '%s' "$_je_o"
  fi
}

is_machine_id() {
  case $1 in *[!0-9a-f]*) return 1 ;; esac
  [ "${#1}" -eq 32 ]
}

previous_boot() {
  local cur="" r out line id="" d at best="" best_at=0
  if [ -r "$P_ROOT/etc/machine-id" ]; then
    IFS= read -r cur <"$P_ROOT/etc/machine-id" || true
  fi
  post_run_dir r
  if [ -n "$r" ]; then
    capture out as_root cat "$P_ROOT$r/reboot-chain.log"
    if [ "$CAP_RC" -eq 0 ]; then
      while IFS= read -r line; do
        case $line in *" journald's open journal: /var/log/journal/"*) id=${line##*/} ;; esac
      done <<<"$out"
    fi
  fi
  if is_machine_id "$id" && [ "$id" != "$cur" ]; then
    journal_end at "$id"
    if [ -n "$at" ]; then
      PB_ARGS=(-D "$P_ROOT/var/log/journal/$id" -b 0)
      PB_WHERE=" (read in /var/log/journal/$id, the journal the chain recorded: the machine ID has changed since)"
      return 0
    fi
  fi
  capture out jctl -b -1 -n 1 -q --no-pager -o cat
  [ "$CAP_RC" -ne 0 ] || return 0
  for d in "$P_ROOT"/var/log/journal/*; do
    id=${d##*/}
    if ! is_machine_id "$id" || [ "$id" = "$cur" ]; then continue; fi
    journal_end at "$id"
    if [ -n "$at" ] && [ "$at" -gt "$best_at" ]; then best=$id best_at=$at; fi
  done
  if [ -n "$best" ]; then
    PB_ARGS=(-D "$P_ROOT/var/log/journal/$best" -b 0) PB_OWN=0
    PB_WHERE=" (read in /var/log/journal/$best, which ends just before this boot: the current machine ID has no previous boot)"
  else
    PB_NONE=", and no other journal directory ends within an hour before this boot"
  fi
}

check_journal_record() {
  local out r
  if [ "$JOURNAL_VERDICT" = persistent ]; then
    if ! live_cmd journalctl; then
      check shutdown:journal-stopped "" "the previous boot's journal needs a running system to read"
      return 0
    fi
    previous_boot
    capture out jctl "${PB_ARGS[@]}" -n 20 -q --no-pager -o cat
    if [ "$CAP_RC" -ne 0 ]; then
      check shutdown:journal-stopped "" "the previous boot's journal couldn't be read (${CAP_ERR:-exit $CAP_RC})$PB_NONE"
    else
      case $out in
        *"Journal stopped"*) check shutdown:journal-stopped 1 "the persistent journal's previous boot ends with Journal stopped$PB_WHERE" ;;
        # A clone carries its source's journal, cut off where its disk was
        # copied, so a directory only its time picked out fails nothing.
        *) if [ "$PB_OWN" -eq 0 ]; then
             check shutdown:journal-stopped "" "a journal that ends just before this boot has no Journal stopped in its last 20 lines, and nothing says it's this host's own (a clone carries its source's)$PB_WHERE"
           else
             check shutdown:journal-stopped 0 "the previous boot's last 20 journal lines have no Journal stopped: the shutdown never reached journald's stop$PB_WHERE"
           fi ;;
      esac
    fi
    check_pid1_lines
    return 0
  fi
  post_run_dir r
  if [ -z "$r" ]; then
    check shutdown:journal-copy "" "no run directory under /var/backups/patching-hosts-<UTC>: pass --run, the run whose chain copied the journal"
    return 0
  fi
  # The chain's own log says what step 5 did: a directory can hold a copy
  # that failed partway (CR 200). The run is root's, at 0700.
  capture out as_root cat "$P_ROOT$r/reboot-chain.log"
  if [ "$CAP_RC" -ne 0 ]; then
    if [ "$P_PRIV" = none ]; then
      check shutdown:journal-copy "" "$r/reboot-chain.log needs root to read"
    else
      check shutdown:journal-copy "" "no reboot chain log in $r (${CAP_ERR:-exit $CAP_RC}): pass --run, the run whose chain rebooted the host"
    fi
    return 0
  fi
  case $out in
    *"the copy of "*" failed"*) check shutdown:journal-copy 0 "the chain's copy of the volatile journal failed ($r/reboot-chain.log): the shutdown has no record" ;;
    *" copied to "*", and read back"*) check shutdown:journal-copy 1 "the chain copied the volatile journal into $r/journal, and read it back" ;;
    *"holds no journal"*) check shutdown:journal-copy 0 "the chain found no volatile journal to copy, and the journal isn't persistent (verdict $JOURNAL_VERDICT): the shutdown has no record" ;;
    *) check shutdown:journal-copy "" "$r/reboot-chain.log has no journal step: the chain ended before it" ;;
  esac
}

# Whether the first start held. NRestarts can't say: it counts only
# Restart='s own restarts, so a first start that failed and was then started
# by hand reads 0 (CannObserv/address-validator#239). systemd sets
# InactiveEnterTimestamp only when a unit stops or fails, so one that started
# (InactiveExitTimestamp) with it still unset has run since, whatever the
# journal kept: measured on systemd 255. One that did stop needs PID 1's
# lines in this boot's journal to tell a failure from a stop by hand, and PID
# 1 logs to the console on exeuntu from the first reload (#684).
first_start() {  # <unit>, after unit_show read its Inactive*Timestamps: FIRST_START := held, failed, stopped, or empty when nothing tells
  local out
  FIRST_START=""
  if [ -n "$U_InactiveExitTimestamp" ] && [ -z "$U_InactiveEnterTimestamp" ]; then
    FIRST_START=held
    return 0
  fi
  live_cmd journalctl || return 0
  capture out jctl -b 0 -u "$1" -o cat --no-pager -q
  [ "$CAP_RC" -eq 0 ] || return 0
  case $out in
    *"$1: Failed with result"* | *"Failed to start $1"*) FIRST_START=failed ;;
    *"Started $1"*) FIRST_START=stopped ;;
  esac
}

# A host that boots fast is probed before its services answer: a Type=simple
# unit, or one that runs docker run, is active seconds before it listens, and
# address-validator's healthy host read as failed (#932). So the health lines
# are waited for first, as after a held step.
R_WAIT="" WAIT_T0=0
post_wait() {
  local why=""
  WAIT_T0=$SECONDS
  if [ "${#KNOB_HEALTH[@]}" -eq 0 ]; then
    why="the knob declares no health line, so there was nothing to wait for"
  elif [ "$P_LIVE" -ne 1 ] || [ -z "$P_KNOB_USER" ]; then
    why="the knob's health checks weren't run: a knob command needs a running system and a user who isn't root"
  else
    health_poll "$health_within" probe
  fi
  jaddn R_WAIT declared "${#KNOB_HEALTH[@]}"
  jaddb R_WAIT passed "$HP_OK"
  jaddn R_WAIT polls "$HP_POLLS"
  jaddn R_WAIT seconds "$HP_SECONDS"
  jaddn R_WAIT within_seconds "$health_within"
  jaddsn R_WAIT why "$why"
}

post_left() {  # <var>: the seconds of --health-within left since the wait began, never below 0
  local _pl=$((health_within - (SECONDS - WAIT_T0)))
  [ "$_pl" -ge 0 ] || _pl=0
  printf -v "$1" '%s' "$_pl"
}

read_post_boot() {
  local svc ds t out line down="" i said r rc
  local -a f=()
  # Everything that waits comes first, so a unit that dies during it is seen
  # by the checks after it.
  post_wait
  check_qdrant
  check_redis
  check_shutdown
  for svc in $KNOB_SERVICES; do
    if unit_show "$svc" ActiveState Result NRestarts After InactiveExitTimestamp InactiveEnterTimestamp; then
      if [ "$U_ActiveState" != active ] || [ "${U_NRestarts:-0}" != 0 ]; then
        check "service:$svc" 0 "$U_ActiveState, ${U_NRestarts:-unknown} automatic restarts, result ${U_Result:-unknown}: the first start didn't hold"
      else
        first_start "$svc"
        case $FIRST_START in
          held) check "service:$svc" 1 "active, 0 automatic restarts, and never stopped or failed since it started" ;;
          failed) check "service:$svc" 0 "active now, but this boot's journal shows it failing: a start by hand doesn't count in NRestarts" ;;
          stopped) check "service:$svc" 1 "active, 0 automatic restarts: it stopped since it started, and this boot's journal shows no failure" ;;
          *) check "service:$svc" "" "active with 0 automatic restarts, but it stopped or failed since it started, and this boot's journal has none of PID 1's lines to say which" ;;
        esac
      fi
      for ds in $DS_UNITS; do
        [ "$ds" != "$svc" ] || continue
        if ordering_ok "$ds" "$U_After"; then
          check "ordering:$svc" 1 "After= $ds"
        else
          check "ordering:$svc" 0 "no After= $ds: its start at this boot succeeded by luck" "ordering:$svc"
        fi
      done
    else
      check "service:$svc" "" "systemctl couldn't be read"
    fi
  done
  check_depends
  for t in $KNOB_RESTARTERS; do
    if unit_show "$t" ActiveState NextElapseUSecRealtime NextElapseUSecMonotonic; then
      if [ "$U_ActiveState" = active ]; then check "restarter:$t" 1 active; else check "restarter:$t" 0 "$U_ActiveState"; fi
      # A monotonic timer (OnBootSec=, OnUnitActiveSec=) has no realtime
      # elapse: systemd leaves NextElapseUSecRealtime empty for it (#363).
      # A stopped one reads NextElapseUSecMonotonic=infinity, and a calendar
      # one 0 (systemd 255, measured 2026-10-07; CR 211).
      case $t in
        *.timer)
          if [ -n "$U_NextElapseUSecRealtime" ] && [ "$U_NextElapseUSecRealtime" != 0 ]; then
            check "timer:$t" 1 "scheduled, realtime"
          elif [ -n "$U_NextElapseUSecMonotonic" ] && [ "$U_NextElapseUSecMonotonic" != 0 ] && [ "$U_NextElapseUSecMonotonic" != infinity ]; then
            check "timer:$t" 1 "scheduled, monotonic: $U_NextElapseUSecMonotonic"
          else
            check "timer:$t" 0 "not scheduled"
          fi ;;
      esac
    else
      check "restarter:$t" "" "systemctl couldn't be read"
    fi
  done
  NR_SVC=""
  if installed needrestart && live_cmd needrestart && [ "$P_PRIV" != none ]; then
    capture2 out as_root needrestart -b -r l
    while IFS= read -r line; do
      case $line in NEEDRESTART-SVC:*) NR_SVC="$NR_SVC ${line#NEEDRESTART-SVC:}" ;; esac
    done <<<"$out"
    if [ -z "${NR_SVC// /}" ]; then check needrestart 1 "no service left to restart"; else check needrestart 0 "still to restart:$NR_SVC"; fi
  else
    check needrestart "" "needrestart couldn't be run as root"
  fi
  check_redis_aof
  read_reboot post-boot
  check_tailscale_auto_update
  if is_int "$REBOOT_DEL"; then
    if [ "$REBOOT_DEL" -eq 0 ]; then check pid1-deleted-maps 1 "PID 1 maps no deleted file"; else check pid1-deleted-maps 0 "PID 1 maps $REBOOT_DEL deleted files"; fi
  else
    check pid1-deleted-maps "" "/proc/1/maps couldn't be read as root"
  fi
  if [ "$REBOOT_REQ" -eq 1 ]; then check reboot-required 0 "/run/reboot-required is still there"; else check reboot-required 1 absent; fi
  # The same reading as session:adj's before a run, so its exception holds
  # here too (#581).
  if [ -n "$R_SESSION_MIN" ] && [ "$R_SESSION_MIN" -le -1000 ]; then
    check session-adj 0 "the session's chain still runs at $R_SESSION_MIN" session:adj
  elif [ -n "$R_SESSION_MIN" ]; then
    check session-adj 1 "lowest adj in the session's chain, below the platform's agent: $R_SESSION_MIN"
  fi
  if docker_running; then
    capture out docker_cmd ps -a --format '{{.Names}} {{.State}}'
    if [ "$CAP_RC" -eq 0 ]; then
      while IFS= read -r line; do
        [ -n "$line" ] || continue
        case $line in *" running") ;; *) down="$down ${line%% *}" ;; esac
      done <<<"$out"
      if [ -z "$down" ]; then check containers 1 "every container is running"; else check containers 0 "not running:$down"; fi
    fi
  elif live_cmd docker; then
    # Read from disk instead: with docker.service down, nothing brings a
    # container back at boot, whatever its restart policy.
    docker_on_disk
    if [ -z "$DISK_CONTAINERS" ]; then
      check containers "" "docker.service isn't running, and its containers on disk couldn't be read as root"
    elif [ "$DISK_RESTARTING" -gt 0 ]; then
      if docker_socket_listens; then
        check containers 0 "docker.service isn't running, so $DISK_RESTARTING containers with a restart policy aren't back: only docker.socket listens, and it starts dockerd on the first docker call"
      else
        check containers 0 "docker.service isn't running, so $DISK_RESTARTING containers with a restart policy aren't back"
      fi
    else
      check containers 1 "docker.service isn't running, and none of the $DISK_CONTAINERS containers on disk has a restart policy that would bring it back"
    fi
  fi
  read_health post-boot
  for i in ${HEALTH_RC[@]+"${!HEALTH_RC[@]}"}; do
    if [ -z "${HEALTH_RC[$i]}" ]; then
      check "health:${HEALTH_LINE[$i]}" "" "not run"
    elif [ "${HEALTH_RC[$i]}" -ne 0 ]; then
      health_says said "${HEALTH_RC[$i]}"
      check "health:${HEALTH_LINE[$i]}" 0 "the check on knob line ${HEALTH_LINE[$i]} $said, after a wait of $HP_SECONDS s and $HP_POLLS polls (--health-within $health_within)"
    elif [ "$HP_OK" = 0 ] && [ "$HP_ALL" -eq 1 ] && [ "${HP_PREV[$i]:-}" != 0 ]; then
      # Time ran out on the first round that passed whole. Without this, every
      # line would read green under a wait that didn't pass.
      check "health:${HEALTH_LINE[$i]}" 0 "the check on knob line ${HEALTH_LINE[$i]} passed at the last poll, but not twice in a row, in a wait of $HP_SECONDS s and $HP_POLLS polls (--health-within $health_within)"
    else
      check "health:${HEALTH_LINE[$i]}" 1 "exit 0"
    fi
  done
  # A recovery line proves the path through a data store with a real request
  # or a new row, so it runs here and around a data-store step, never at a
  # reading before a run (#423).
  for r in ${KNOB_RECOVERY[@]+"${KNOB_RECOVERY[@]}"}; do
    IFS=$KNOB_US read -r -a f <<<"$r"
    if [ "$P_LIVE" -ne 1 ] || [ -z "$P_KNOB_USER" ]; then
      check "recovery:${f[1]}" "" "not run: a knob command needs a running system and a user who isn't root"
      continue
    fi
    # It writes a real row, so it's never retried, and never run at a host
    # that isn't up, as after a held step.
    if [ "$HP_OK" = 0 ]; then
      check "recovery:${f[1]}" "" "not run: the health lines didn't pass twice in a row in $HP_SECONDS s, and a recovery line runs once, only after they do"
      continue
    fi
    rc=0
    knob_cmd "${f[0]}" >/dev/null 2>&1 </dev/null || rc=$?
    if [ "$rc" -eq 0 ]; then
      check "recovery:${f[1]}" 1 "exit 0"
    else
      health_says said "$rc"
      check "recovery:${f[1]}" 0 "the check on knob line ${f[1]} $said"
    fi
  done
  case $R_FAILED in
    null) check failed-units "" "systemctl couldn't be read" ;;
    '[]') check failed-units 1 none ;;
    *) check failed-units 0 "$FAILED_UNITS" ;;
  esac
  not_read "the downtime: from the stop line or the last request to the first good response"
}

# --- run -----------------------------------------------------------------------
knob_units KNOB_SERVICES ${KNOB_SERVICE[@]+"${KNOB_SERVICE[@]}"}
knob_units KNOB_RESTARTERS ${KNOB_RESTARTER[@]+"${KNOB_RESTARTER[@]}"}
knob_units KNOB_BACKUPS ${KNOB_BACKUP[@]+"${KNOB_BACKUP[@]}"}
_u=""
for _r in ${KNOB_DATASTORE[@]+"${KNOB_DATASTORE[@]}"}; do
  IFS=$KNOB_US read -r -a _f <<<"$_r"
  unit_name _u "${_f[1]}"
  in_words "$_u" "$DS_UNITS" || DS_UNITS="$DS_UNITS $_u"
done

# A run --run names whose steps can't be read is said (CR 2914): #719,
# #720, #721 and #906 each read it as no run, which would look like a reading
# taken with none. --post-boot's own checks say it for theirs.
read_run_named() {
  local out
  [ -n "$run" ] || return 0
  capture out as_reader cat -- "$P_ROOT$run/steps"
  [ "$CAP_RC" -ne 0 ] || return 0
  not_read "the run --run names, $run: its steps couldn't be read${CAP_ERR:+ ($CAP_ERR)}, so it's read as no run: the pending set isn't split by it (#721), no in-use is carried from it (#719), its bulk's commit isn't compared (#720), and no finding is named as unjudged (#906)"
}

# An after reading that names its run lists each finding of the reading
# before it that's gone without having been judged (#906): host 6's count
# fell from 7 to 5 with one resolved, since the reboot left the images
# unread, and an owner line that matches nothing said so only in not_read.
# The bulk kept those findings, from its dry run's directory. A finding of
# the dry run itself (dry-run and dry-run:*) was about that one, and an
# after reading takes none, so it's left out. R_UNJUDGED stays empty with no
# run, or one with no bulk line, and is null where the run kept no findings.
R_UNJUDGED=""
read_unjudged() {
  local out s r a at="" kind id i why e list="" n=0 names="" w=findings
  [ -n "$run" ] || return 0
  capture out as_reader cat -- "$P_ROOT$run/steps"
  [ "$CAP_RC" -eq 0 ] || return 0
  while read -r s r a _; do
    if [ "$s" = bulk ] && is_int "$a"; then at=$a; fi
  done <<<"$out"
  [ -n "$at" ] || return 0
  capture out as_reader cat -- "$P_ROOT$run/before-findings"
  if [ "$CAP_RC" -ne 0 ]; then
    R_UNJUDGED=null
    not_read "which findings of the reading before the run went unjudged in this one: $run/before-findings couldn't be read${CAP_ERR:+ ($CAP_ERR)}. A dry run by a probe.sh older than #906 kept none: compare the two readings' findings by hand"
    return 0
  fi
  while IFS=$'\t' read -r kind id; do
    case $id in '' | dry-run | dry-run:*) continue ;; esac
    for i in ${F_ID[@]+"${!F_ID[@]}"}; do
      if [ "${F_ID[$i]}" = "$id" ]; then continue 2; fi
    done
    why=""
    for i in ${UJ_ID[@]+"${!UJ_ID[@]}"}; do
      if [ "${UJ_ID[$i]}" = "$id" ] || { [ "${UJ_ALL[$i]}" -eq 1 ] && [ "${id#"${UJ_ID[$i]}"}" != "$id" ]; }; then
        why=${UJ_WHY[$i]}
        break
      fi
    done
    [ -n "$why" ] || continue
    e=""
    jadds e id "$id"
    jadds e kind "$kind"
    jadds e why "$why"
    jpush list "{$e}"
    n=$((n + 1)) names="$names, $id"
  done <<<"$out"
  R_UNJUDGED="[$list]"
  [ "$n" -gt 0 ] || return 0
  [ "$n" -ne 1 ] || w=finding
  not_read "$n $w of the reading before the run went unjudged in this one, so gone from findings without being resolved: ${names#, } (unjudged says why)"
}

if [ "$cadence_only" -eq 1 ]; then
  # The cadence alone (#625): no environment, no apt, no unit.
  read_cadence
elif [ "$postboot" -eq 1 ]; then
  read_environment
  read_post_boot
else
  read_environment
  read_run_named
  refresh_lists
  read_updates
  evaluate_posture
  read_pending
  read_impact
  check_exposure
  read_dormant
  owner_lines
fi

# The knob's own findings join the probe's. An exception covers a finding
# only when the finding names a <what>, and only until its review-by date.
# A cadence-only reading lists the cadence's findings alone (#625).
if [ "$cadence_only" -ne 1 ]; then
  for _r in ${KNOB_FINDING[@]+"${KNOB_FINDING[@]}"}; do
    IFS=$KNOB_US read -r -a _f <<<"$_r"
    finding knob "knob:${_f[1]}" "" "knob line ${_f[0]:-(none)}: ${_f[2]}"
  done
  # A backup line the recovery point and the bulk would refuse, named before
  # a run (#480). No exception covers it: the knob's own line is the fix.
  for _r in ${KNOB_BACKUP[@]+"${KNOB_BACKUP[@]}"}; do
    backup_covers "$_r"
    IFS=$KNOB_US read -r -a _f <<<"$_r"
    unit_name _u "${_f[0]}"
    for _i in ${BC_WHY[@]+"${!BC_WHY[@]}"}; do
      finding knob "backup-covers:$_u:${BC_WHY_DS[$_i]}" "" "${BC_WHY[$_i]}."
    done
  done
fi
if [ "$cadence_only" -ne 1 ] && [ "$postboot" -ne 1 ]; then read_unjudged; fi
# Each finding not excepted, as "<kind><tab><id>": the dry run's directory
# keeps them for the bulk, and it for the after reading (#906).
F_KEPT=""
FINDINGS="" EXCEPTED=""
# What --cadence-facts says of the cadence's findings (#625).
CF_OVERDUE=0 CF_EXCEPTED=0 CF_REVIEW="" CF_REASON="" CF_NO_RUN=0 CF_OFF=0
for _i in ${F_ID[@]+"${!F_ID[@]}"}; do
  case ${F_ID[$_i]} in
    cadence:overdue) CF_OVERDUE=1 ;;
    cadence:no-run) CF_NO_RUN=1 ;;
    cadence:off-window) CF_OFF=1 ;;
  esac
  _e=""
  jadds _e kind "${F_KIND[$_i]}"
  jadds _e id "${F_ID[$_i]}"
  jaddsn _e exception_what "${F_WHAT[$_i]}"
  jadds _e message "${F_MSG[$_i]}"
  _x=""
  if in_words "${F_ID[$_i]}" "${R_EXACT_IDS:-}"; then _x=exact; fi
  if [ -n "${F_WHAT[$_i]}" ] && exception_for "${F_WHAT[$_i]}" ${_x:+"$_x"} && [ "$EX_EXPIRED" = 0 ]; then
    jaddn _e exception_line "$EX_LINE"
    jadds _e review_by "$EX_REVIEW"
    jadds _e reason "$EX_REASON"
    if [ "${F_ID[$_i]}" = cadence:overdue ]; then CF_EXCEPTED=1 CF_REVIEW=$EX_REVIEW CF_REASON=$EX_REASON; fi
    EXCEPTED="${EXCEPTED:+$EXCEPTED,
}    {$_e}"
  else
    FINDINGS="${FINDINGS:+$FINDINGS,
}    {$_e}"
    F_KEPT="$F_KEPT${F_KIND[$_i]}"$'\t'"${F_ID[$_i]}"$'\n'
  fi
done
# Only beside a summary, which a dry run that didn't run leaves none of.
if [ -n "$dryrun" ] && [ -f "$dryrun/summary" ]; then
  if ! printf '%s' "$F_KEPT" >"$dryrun/findings"; then
    rm -f -- "$dryrun/findings" 2>/dev/null || true
    not_read "$dryrun/findings couldn't be written, so the after reading won't say which of these it couldn't judge"
  fi
fi

_p=""
jaddn _p version 1
if [ "$cadence_only" -eq 1 ]; then
  jadds _p mode cadence-only
elif [ "$postboot" -eq 1 ]; then
  jadds _p mode post-boot
else
  jadds _p mode pre-run
fi
jadds _p root "${P_ROOT:-/}"
jaddb _p live "$P_LIVE"
jadds _p privilege "$P_PRIV"
jadds _p today "$today"
jaddsn _p repo "$repo"
jaddsn _p refreshed_into "$refresh"
jaddsn _p dry_run_into "$dryrun"
# The run read: --run, or under --post-boot the newest. Never a default for
# an after reading, whose run directory is named or not read.
_r=$run
if [ "$postboot" -eq 1 ]; then post_run_dir _r; fi
jaddsn _p run "$_r"
read_skill "$_r"
jadd _p skill "{$R_SKILL}"

# Whether this reading is quiet (#749): under scheduled, a refreshed
# reading with nothing pending that a lane takes and no reboot due, which
# the daily report records (QUIET_MARKER). Pending: security, -updates and
# ESM, and a third-party origin the knob follows, by the lanes' own rule
# (apply.sh's followed_class: origin_names over the policy); a phased
# -updates package apt defers here only under phasing respect, as the
# lanes do (#686). ubuntu-other and an origin pinned, held or unnamed: no
# lane takes them. A third-party package counts when the policy wasn't
# read or its release text is two repos' (CR 4016): which origin it is
# can't be told. A reboot is due on /run/reboot-required, PID 1 mapping a
# deleted file, a service needrestart names, any of those unread, or a
# pending kernel, KSTA 2 or 3, off exe.dev (reboot-and-record.md, CR
# 4015). No KSTA line is no kernel check, as in a container: the file
# still speaks. QUIET_WHY says why not, for the report's journal, and
# QUIET_UNREAD whether it's because something couldn't be read rather than
# something owed: the patch-due check reads again on the one and alerts on
# the other (#625).
QUIET=0 QUIET_WHY="" QUIET_UNREAD=0
read_quiet() {
  local i c n=0 w="" e names x follow
  local -a f=()
  QUIET=0 QUIET_WHY="" QUIET_UNREAD=0
  if [ "$KNOB_POSTURE" != scheduled ]; then
    QUIET_WHY="posture $KNOB_POSTURE: no window to miss"
    return 0
  fi
  if [ -z "$refresh" ] || [ "$REFRESHED" -ne 1 ]; then
    QUIET_WHY="the lists weren't refreshed (lists:refresh), so nothing pending may be months old"
    QUIET_UNREAD=1
    return 0
  fi
  if [ "$SIM_OK" -ne 1 ]; then
    QUIET_WHY="the pending set couldn't be simulated"
    QUIET_UNREAD=1
    return 0
  fi
  for i in ${PK_NAME[@]+"${!PK_NAME[@]}"}; do
    c=${PK_CLASS[$i]}
    case $c in
      security | esm) ;;
      updates)
        if [ "$KNOB_PHASING" = respect ] && [ "$PHASED_READ" -eq 1 ] && in_words "${PK_NAME[$i]}" "$PHASED_DEFERRED"; then continue; fi ;;
      third-party:?*)
        if [ -z "$POLICY_WHY" ] && ! in_words "${PK_NAME[$i]}" "$SIM_AMBIG"; then
          follow=0
          for e in ${KNOB_ORIGIN[@]+"${KNOB_ORIGIN[@]}"}; do
            IFS=$KNOB_US read -r -a f <<<"$e"
            [ "${f[1]}" = follow ] || continue
            origin_names names "${f[0]}" "$POLICY_OUT"
            names=${names#|}
            while [ -n "$names" ]; do
              x=${names%%|*}
              names=${names#*|}
              if [ -n "$x" ] && [ "${c#third-party:}" = "${x// /_}" ]; then follow=1; fi
            done
          done
          [ "$follow" -eq 1 ] || continue
        fi ;;
      *) continue ;;
    esac
    n=$((n + 1))
    [ "$n" -gt 5 ] || w="$w ${PK_NAME[$i]}"
  done
  if [ "$n" -gt 0 ]; then
    [ "$n" -le 5 ] || w="$w ..."
    QUIET_WHY="$n pending that a lane takes:$w"
  elif [ "$REBOOT_REQ" -eq 1 ]; then
    QUIET_WHY="a reboot is due: /run/reboot-required is there"
  elif ! is_int "$REBOOT_DEL"; then
    QUIET_WHY="whether PID 1 maps a deleted file couldn't be read"
    QUIET_UNREAD=1
  elif [ "$REBOOT_DEL" -gt 0 ]; then
    QUIET_WHY="a reboot is due: PID 1 maps $REBOOT_DEL deleted files"
  elif [ "$NR_READ" -ne 1 ]; then
    QUIET_WHY="whether a service maps a deleted file couldn't be read: needrestart didn't answer"
    QUIET_UNREAD=1
  elif [ -n "${NR_SVC// /}" ]; then
    read -r -a f <<<"$NR_SVC"
    QUIET_WHY="a restart is due: needrestart names ${f[*]}"
  elif [ "$PROFILE" != exe-dev-exeuntu ] && { [ "${NR_KSTA// /}" = 2 ] || [ "${NR_KSTA// /}" = 3 ]; }; then
    QUIET_WHY="a reboot is due: needrestart's kernel status is ${NR_KSTA// /}, a pending kernel"
  else
    QUIET=1
  fi
}

# The daily report's facts (#486), from the readings above, never from the
# JSON below: report.sh builds its allowlisted object from these lines
# alone. Classes are inst_class's, as the probe's own (#695). A set the
# simulation didn't read has no sim=1, and maps no maps=1: absent is null.
if [ -n "$facts" ]; then
  _rf=""
  fact_line _rf version 1
  fact_line _rf privilege "$P_PRIV"
  fact_line _rf live "$P_LIVE"
  fact_line _rf profile "$PROFILE"
  fact_line _rf generation "$GENERATION"
  if [ -n "$MARKER_FACTS" ]; then _rf="$_rf"$'\n'"$MARKER_FACTS"; fi
  _rf="$_rf"$'\n'"${IMAGE_FACTS:-image_conf=0}"
  fact_line _rf skill_commit "$SKILL_COMMIT"
  fact_line _rf skill_dirty "$SKILL_DIRTY"
  fact_line _rf lists_refreshed "$REFRESHED"
  if [ "$SIM_OK" -eq 1 ]; then
    fact_line _rf sim 1
    for _i in ${PK_NAME[@]+"${!PK_NAME[@]}"}; do
      fact_line _rf pkg "${PK_NAME[$_i]} ${PK_VER[$_i]} ${PK_CLASS[$_i]}"
    done
  fi
  fact_line _rf reboot_required "$REBOOT_REQ"
  fact_line _rf pid1_deleted_maps "$REBOOT_DEL"
  read_quiet
  fact_line _rf quiet_reading "$QUIET"
  [ "$QUIET" -eq 1 ] || fact_line _rf quiet_reading_why "$QUIET_WHY"
  [ "$QUIET_UNREAD" -ne 1 ] || fact_line _rf quiet_reading_unread 1
  if [ "$R_MAPS" != null ]; then
    fact_line _rf maps 1
    if [ -n "$MAPS_FACTS" ]; then _rf="$_rf"$'\n'"$MAPS_FACTS"; fi
  fi
  fact_line _rf end 1
  printf '%s\n' "$_rf" >"$facts"
fi

# The cadence reading as lines (#625): every value the patch-due check
# reads, null as empty, in the order the JSON's cadence has them, then
# what only the facts carry (last_closed, due and the findings').
if [ -n "$cfacts" ]; then
  _cf=""
  fact_line _cf version 1
  fact_line _cf posture "$KNOB_POSTURE"
  fact_line _cf cadence "$KNOB_CADENCE"
  fact_line _cf last_run "$CF_LAST"
  fact_line _cf last_run_from "$CF_FROM"
  fact_line _cf reboot_owed_since "$CF_OWED"
  fact_line _cf periods_missed "$CF_PERIODS"
  fact_line _cf windows_missed "$CF_MISSED"
  fact_line _cf first_missed "$CF_FIRST"
  fact_line _cf window_opened "$CF_OPENED"
  fact_line _cf window_closes "$CF_CLOSES"
  fact_line _cf windows "$CF_WINDOWS"
  fact_line _cf last_closed "$CF_LAST_CLOSED"
  fact_line _cf due "$CF_DUE"
  fact_line _cf overdue "$CF_OVERDUE"
  fact_line _cf excepted "$CF_EXCEPTED"
  fact_line _cf review_by "$CF_REVIEW"
  fact_line _cf reason "$CF_REASON"
  fact_line _cf no_run "$CF_NO_RUN"
  fact_line _cf off_window "$CF_OFF"
  fact_line _cf newer_upgrades "$CF_NEWER"
  fact_line _cf unchecked_why "$CF_WHY"
  fact_line _cf not_read "$CF_NOT_READ"
  fact_line _cf end 1
  printf '%s\n' "$_cf" >"$cfacts"
fi

if [ "$cadence_only" -eq 1 ]; then
  printf '{\n'
  printf '  "probe": {%s},\n' "$_p"
  printf '  "knob": %s,\n' "$knob_json"
  printf '  "cadence": {%s},\n' "$R_CADENCE"
  if [ -n "$FINDINGS" ]; then printf '  "findings": [\n%s\n  ],\n' "$FINDINGS"; else printf '  "findings": [],\n'; fi
  if [ -n "$EXCEPTED" ]; then printf '  "excepted": [\n%s\n  ],\n' "$EXCEPTED"; else printf '  "excepted": [],\n'; fi
  printf '  "not_read": [%s]\n' "$NOT_READ"
  printf '}\n'
  exit 0
fi

printf '{\n'
printf '  "probe": {%s},\n' "$_p"
printf '  "knob": %s,\n' "$knob_json"
printf '  "environment": {%s},\n' "$R_ENV"
if [ "$postboot" -eq 1 ]; then
  printf '  "post_boot": [%s],\n' "$POST"
  printf '  "post_boot_wait": {%s},\n' "$R_WAIT"
else
  printf '  "updates": {%s},\n' "$R_UPD"
  printf '  "pending": {%s},\n' "$R_PEND"
  printf '  "impact": {%s},\n' "$R_IMPACT"
  printf '  "dormant": [%s],\n' "$DORMANT"
fi
if [ -n "$FINDINGS" ]; then printf '  "findings": [\n%s\n  ],\n' "$FINDINGS"; else printf '  "findings": [],\n'; fi
if [ -n "$EXCEPTED" ]; then printf '  "excepted": [\n%s\n  ],\n' "$EXCEPTED"; else printf '  "excepted": [],\n'; fi
if [ -n "$R_UNJUDGED" ]; then printf '  "unjudged": %s,\n' "$R_UNJUDGED"; fi
printf '  "not_read": [%s]\n' "$NOT_READ"
printf '}\n'
