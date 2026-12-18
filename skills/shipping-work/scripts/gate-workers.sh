#!/usr/bin/env bash
# gate-workers.sh
# Decides how many pytest-xdist workers a gate may use, and prints the number.
# 0 means "run serially". The suite's verdict never depends on this answer —
# only its wall clock does — so a gate that cannot use the number (no xdist in
# the venv) runs serially and says so; it never skips a test (#537).
#
# RESOLUTION — first match wins (#537, decision D2)
#
#   1. PYTEST_XDIST_AUTO_NUM_WORKERS — pytest-xdist's own variable, the one
#      `-n auto` reads. A coordinator running N agents on one host is the only
#      party that knows N, so it sets this in each worker's brief: cores / N.
#   2. .skills/test-workers — the project's standing choice: `off`, `auto`, or
#      a number. `off` is for a suite whose tests share a database or a port.
#      One word, `#` comments, read as .skills/test-dist is (#589): a second
#      word warns and is ignored, a knob that is a directory, a dangling link
#      or unreadable warns and is auto, and any other word is exit 2.
#   3. auto:
#      - 1 core -> 0.
#      - otherwise min(8, cores / (active gates + 1)), where active gates are
#        the live slot files under <git-common-dir>/gate-slots/. That spreads
#        the cores across concurrent worktrees of one repo when no coordinator
#        is counting. 8 is measured, not guessed: on a 14-core Mac this repo's
#        suite ran 3:10 at -n 6, 2:30 at -n 8 and 2:40 at -n 12.
#      A result under 2 is 0: one xdist worker is serial plus its overhead.
#      So a 2-core host, every exe.dev VM, runs 2 workers alone and serially
#      beside another gate. 2 cores used to be serial outright, on the guess
#      that a pool there competes with the agent driving it. CannObserv/
#      observo measured otherwise on a 2-vCPU VM: serial 337 s, -n 2 191 s
#      (#537 step 1). A suite whose tests share a database or a port commits
#      .skills/test-workers off.
#
# SLOTS
#
#   `--slot-dir` prints (and creates) the slot directory. A caller that is
#   about to run a suite writes its own PID there and removes the file when it
#   finishes; a slot whose PID is gone is stale and is removed when counted.
#
# DIST MODE (#563)
#
#   `--dist` prints the xdist --dist mode instead, first match wins:
#   PYTEST_XDIST_DIST, then .skills/test-dist (one word, `#` comments), then
#   loadfile. It takes loadfile, load, loadscope, loadgroup or worksteal; any
#   other value warns on stderr and is loadfile. A second word on the knob's
#   line warns and is ignored, and a knob that is a directory, a dangling
#   link or unreadable warns and is loadfile. loadfile keeps a file on one
#   worker, so a class- or module-scoped fixture is never split: a repo that
#   picks another mode owns that risk. The env name is this script's, not
#   xdist's — xdist 3.8 reads only PYTEST_XDIST_AUTO_NUM_WORKERS. It is the
#   only route: pytest puts PYTEST_ADDOPTS ahead of the command line, so a
#   gate's own --dist wins over one set there.
#
# Usage: bash "<gate-workers.sh>" [--explain | --slot-dir | --dist | --help]
set -euo pipefail

MAX_WORKERS=8
DIST_MODES="loadfile load loadscope loadgroup worksteal"

usage() {
  echo "Usage: bash \"$0\" [--explain | --slot-dir | --dist | --help]"
  echo ""
  echo "Prints how many pytest-xdist workers a gate may use (0 = serial)."
  echo ""
  echo "Resolution, first match wins:"
  echo "  1. PYTEST_XDIST_AUTO_NUM_WORKERS   set by a coordinator, per agent"
  echo "  2. .skills/test-workers            off | auto | <number>"
  echo "  3. auto: 0 on 1 core; else min($MAX_WORKERS, cores / (active gates + 1)), under 2 is 0"
  echo ""
  echo "Options:"
  echo "  --explain   also print the reason for the answer on stderr"
  echo "  --slot-dir  print the slot directory (created if absent) and exit"
  echo "  --dist      print the xdist --dist mode and exit: PYTEST_XDIST_DIST, then"
  echo "              .skills/test-dist, then loadfile. One of $DIST_MODES;"
  echo "              anything else warns and is loadfile"
  echo ""
  echo "Exit codes:"
  echo "  0  a number was printed (with --dist, a mode: an unknown one warns)"
  echo "  2  a configured worker count is not a number, off or auto; nothing printed"
}

EXPLAIN=0
SLOT_DIR_ONLY=0
DIST_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --help) usage; exit 0 ;;
    --explain) EXPLAIN=1 ;;
    --slot-dir) SLOT_DIR_ONLY=1 ;;
    --dist) DIST_ONLY=1 ;;
    *) echo "ERROR: unknown argument '$arg'" >&2; usage >&2; exit 2 ;;
  esac
done

say() {
  if [[ "$EXPLAIN" -eq 1 ]]; then
    echo "gate-workers: $*" >&2
  fi
}

answer() {
  say "$2"
  echo "$1"
  exit 0
}

is_count() {
  [[ "$1" =~ ^[0-9]+$ ]]
}

slot_dir() {
  local common
  common=$(git rev-parse --git-common-dir 2>/dev/null) || return 1
  mkdir -p "$common/gate-slots"
  (cd "$common/gate-slots" && pwd -P)
}

if [[ "$SLOT_DIR_ONLY" -eq 1 ]]; then
  slot_dir || { echo "ERROR: not inside a git repository — no slot directory" >&2; exit 2; }
  exit 0
fi

ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)

# knob_word PATH NAME DEFAULT — the one reader of a one-word knob, for
# .skills/test-dist (CR 1853) and .skills/test-workers (#589). Returns 1 when
# PATH is absent. Otherwise returns 0 with KNOB_WORD set to the first word of
# the first line that has one (`#` starts a comment, a trailing CR is
# dropped), or empty when the knob says nothing. Two cases warn on stderr
# rather than pass in silence:
#   - a second word on that line is a typo (`load scope`, `1 2`), never
#     joined into a value; the first word is used;
#   - a directory, a dangling link or an unreadable file is a knob that is
#     there but says nothing, which must not pass for "no knob": DEFAULT.
knob_word() {
  local path=$1 name=$2 default=$3 line
  local -a words
  KNOB_WORD=""
  [[ -e "$path" || -L "$path" ]] || return 1
  if [[ ! -f "$path" || ! -r "$path" ]]; then
    echo "WARN: $name exists but is not a readable file; using $default" >&2
    return 0
  fi
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    line=${line%%#*}
    read -r -a words <<<"$line"
    [[ ${#words[@]} -gt 0 ]] || continue
    KNOB_WORD=${words[0]}
    if [[ ${#words[@]} -gt 1 ]]; then
      echo "WARN: $name says '${words[*]}' — one word is read; using '$KNOB_WORD'" >&2
    fi
    break
  done <"$path"
  return 0
}

# --dist: the env, then the knob's one word, then loadfile. A value it does
# not know is a warning, never a stop: the mode only sets how the suite is
# spread, and loadfile is what ran before.
if [[ "$DIST_ONLY" -eq 1 ]]; then
  MODE="" FROM=""
  if [[ -n "${PYTEST_XDIST_DIST:-}" ]]; then
    MODE=$PYTEST_XDIST_DIST FROM="PYTEST_XDIST_DIST"
  elif knob_word "$ROOT/.skills/test-dist" .skills/test-dist loadfile; then
    MODE=$KNOB_WORD FROM=".skills/test-dist"
  fi
  if [[ -z "$MODE" ]]; then
    answer loadfile "dist loadfile (the default)"
  fi
  for known in $DIST_MODES; do
    if [[ "$MODE" == "$known" ]]; then answer "$MODE" "dist $MODE, from $FROM"; fi
  done
  echo "WARN: $FROM says '$MODE' — expected one of $DIST_MODES; using loadfile" >&2
  answer loadfile "dist loadfile (the default)"
fi

# 1. The coordinator's per-agent figure.
if [[ -n "${PYTEST_XDIST_AUTO_NUM_WORKERS:-}" ]]; then
  if ! is_count "$PYTEST_XDIST_AUTO_NUM_WORKERS"; then
    echo "ERROR: PYTEST_XDIST_AUTO_NUM_WORKERS='$PYTEST_XDIST_AUTO_NUM_WORKERS' is not a number" >&2
    exit 2
  fi
  answer "$PYTEST_XDIST_AUTO_NUM_WORKERS" \
    "PYTEST_XDIST_AUTO_NUM_WORKERS=$PYTEST_XDIST_AUTO_NUM_WORKERS (set by the caller)"
fi

# 2. The project's knob: its one word, read as .skills/test-dist's is (#589).
# A knob that says nothing usable (not a readable file, or comments only)
# is auto; a word that is not off, auto or a number is still exit 2.
if knob_word "$ROOT/.skills/test-workers" .skills/test-workers auto; then
  SETTING=${KNOB_WORD:-auto}
  case "$SETTING" in
    off) answer 0 ".skills/test-workers says off" ;;
    auto) ;;
    *)
      if ! is_count "$SETTING"; then
        echo "ERROR: .skills/test-workers says '$SETTING' — expected off, auto or a number" >&2
        exit 2
      fi
      answer "$SETTING" ".skills/test-workers says $SETTING"
      ;;
  esac
fi

# 3. auto. nproc first: it counts the CPUs this process's affinity allows, so a
# container pinned to 2 CPUs on a big host is the 2-core machine it is
# (CR 1392). getconf counts every online CPU; sysctl is macOS without
# coreutils. A CFS quota (`docker --cpus`) is invisible to all three.
CORES=$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 1)
is_count "$CORES" || CORES=1
if [[ "$CORES" -le 1 ]]; then
  answer 0 "auto: $CORES core, so serial"
fi

ACTIVE=0
if DIR=$(slot_dir); then
  for slot in "$DIR"/*; do
    [[ -e "$slot" ]] || continue
    pid=${slot##*/}
    if is_count "$pid" && kill -0 "$pid" 2>/dev/null; then
      ACTIVE=$((ACTIVE + 1))
    else
      rm -f "$slot"
    fi
  done
fi

N=$((CORES / (ACTIVE + 1)))
if [[ "$N" -gt "$MAX_WORKERS" ]]; then
  N=$MAX_WORKERS
fi
if [[ "$N" -lt 2 ]]; then
  N=0
fi
answer "$N" "auto: $CORES cores, $ACTIVE other gate(s) running, so $N"
