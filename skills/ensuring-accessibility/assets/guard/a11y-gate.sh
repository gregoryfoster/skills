#!/usr/bin/env bash
# ensuring-accessibility guard asset a11y-gate.sh v1
# a11y-gate.sh: run the a11y contract's `ship` guards when a change needs them.
#
# Copied unedited by the ensuring-accessibility skill's `guard` mode into
# scripts/a11y/, beside read-contract.sh; the repo's scripts/pre-ship.sh
# wrapper calls it before the vendored gate. Ported from power-map's
# wrapper: the changed-path set, the forced run, run-when-unsure, and
# reading each tier's verdict rather than its exit code alone.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash scripts/a11y/a11y-gate.sh [--help]

Runs every `guard:` row of docs/ACCESSIBILITY.md's contract whose runs-at is
`ship`, from the repo root, when a change touches a `trigger:` path, and
prints tab-separated lines:

  decision  run|skip  <why>
  guard     <tier>    passed|failed|vacuous|infra  <command>

When it runs:
  - a path changed since the merge-base with the base (PRE_SHIP_A11Y_BASE,
    else origin/HEAD, else origin/main), in the working tree, or untracked,
    is under a `trigger:` entry (a trailing / is a directory prefix);
  - PRE_SHIP_A11Y=on forces a run;
  - the change can't be measured (no base, no merge-base), or the contract
    has no `trigger:` line: it runs, since skipping would be a guess.

Verdicts. A pytest guard is read from a JUnit report the gate asks for
(PYTEST_ADDOPTS gains --junitxml), so -qq or a quiet addopts can't hide its
counts:
  failed   a test failed
  infra    errors and no failure (fixture or collection setup), or a
           non-zero exit with neither (usage, interrupted)
  passed   exit 0 and at least one test passed
  vacuous  exit 0 or 5 with nothing passed (all skipped, none collected)
Any other command (Playwright, a script) is read from its exit and output:
  passed   exit 0 and an "N passed" line; exit 0 without one is vacuous
  vacuous  exit 5
  failed   exit 1 with an "N failed" line
  infra    exit 1 without one (a webServer that never started, no tests
           found), or any other exit

Every ship guard runs before the verdict; a failing one's output goes to
stderr.

Exit codes:
  0  nothing due, or every guard passed
  1  a guard failed or was vacuous
  2  infrastructure (a guard's setup, no contract, read-contract.sh missing,
     a bad argument or PRE_SHIP_A11Y value)
EOF
}

die() { echo "ERROR: $*" >&2; exit 2; }

[[ $# -eq 0 ]] || { [[ $1 == --help ]] && { usage; exit 0; }; die "unknown argument '$1' (try --help)"; }

FORCE=${PRE_SHIP_A11Y:-}
[[ -z $FORCE || $FORCE == on ]] || die "PRE_SHIP_A11Y is '$FORCE'; the only value is 'on'"

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd) || die "cannot resolve this script's directory"
READER=$HERE/read-contract.sh
[[ -f $READER ]] || die "read-contract.sh is missing beside this script ($HERE); re-run the skill's guard mode"

ROOT_RC=0
ROOT=$(git rev-parse --show-toplevel 2>&1) || ROOT_RC=$?
[[ $ROOT_RC -eq 0 ]] || die "not inside a git repository: $ROOT"
cd "$ROOT" || die "cannot enter $ROOT"

TMP=$(mktemp -d) || die "cannot make a temp directory"
trap 'rm -rf "$TMP"' EXIT

RC=0
bash "$READER" >"$TMP/contract" 2>"$TMP/contract.err" || RC=$?
if [[ $RC -ne 0 ]]; then
  cat "$TMP/contract.err" >&2
  [[ $RC -eq 3 ]] && die "no a11y contract: run the skill's style mode first"
  die "the a11y contract could not be read (read-contract.sh exit $RC)"
fi

awk -F'\t' '$1 == "trigger" { print $2 }' "$TMP/contract" >"$TMP/triggers" \
  || die "cannot write $TMP/triggers"
awk -F'\t' '$1 == "guard" && $3 == "ship" { print $2 "\t" $4 }' "$TMP/contract" >"$TMP/guards" \
  || die "cannot write $TMP/guards"

if [[ ! -s $TMP/guards ]]; then
  printf 'decision\tskip\tthe contract has no ship guard\n'
  exit 0
fi

changed_paths() {  # prints NUL-separated changed paths; non-zero when unmeasurable
  local base mb
  if [[ -n ${PRE_SHIP_A11Y_BASE:-} ]]; then
    base=$PRE_SHIP_A11Y_BASE
  elif git rev-parse -q --verify origin/HEAD >/dev/null; then
    base=origin/HEAD
  elif git rev-parse -q --verify origin/main >/dev/null; then
    base=origin/main
  else
    return 1
  fi
  mb=$(git merge-base "$base" HEAD 2>/dev/null) || return 1
  git diff -z --name-only --no-renames "$mb" HEAD || return 1
  git diff -z --name-only --no-renames HEAD || return 1
  git ls-files -z --others --exclude-standard || return 1
}

WHY=""
if [[ $FORCE == on ]]; then
  WHY="forced by PRE_SHIP_A11Y=on"
elif [[ ! -s $TMP/triggers ]]; then
  WHY="the contract has no trigger: lines"
elif ! changed_paths >"$TMP/changed"; then
  WHY="can't measure the change (no base or merge-base), so running anyway"
else
  HIT_RC=0
  HIT=$(tr '\0' '\n' <"$TMP/changed" | awk -v tf="$TMP/triggers" '
    BEGIN { while ((getline t < tf) > 0) trig[++n] = t }
    # No early exit: under pipefail, tr would die of SIGPIPE on a long list.
    hit == "" {
      for (i = 1; i <= n; i++) {
        t = trig[i]
        if (substr(t, length(t)) == "/" ? index($0, t) == 1 : $0 == t) { hit = $0; break }
      }
    }
    END { if (hit != "") print hit }') || HIT_RC=$?
  [[ $HIT_RC -eq 0 ]] || die "cannot match the changed paths against the triggers"
  if [[ -z $HIT ]]; then
    printf 'decision\tskip\tno change under a trigger path\n'
    exit 0
  fi
  WHY="a change under a trigger path: $HIT"
fi
printf 'decision\trun\t%s\n' "$WHY"

junit_counts() {  # $1 report; prints "tests failures errors skipped"
  command -v python3 >/dev/null || return 1
  python3 - "$1" <<'PY'
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
keys = ("tests", "failures", "errors", "skipped")
print(*(sum(int(s.get(k, 0)) for s in suites) for k in keys))
PY
}

WORST=0
N=0
while IFS=$'\t' read -r TIER CMD; do
  N=$((N + 1))
  LOG=$TMP/guard-$N.log
  JUNIT=$TMP/guard-$N.xml
  echo "a11y-gate: running the $TIER guard: $CMD" >&2
  GRC=0
  PYTEST_ADDOPTS="${PYTEST_ADDOPTS:-} '--junitxml=$JUNIT'" bash -c "$CMD" >"$LOG" 2>&1 </dev/null \
    || GRC=$?
  COUNTS=""
  if [[ -s $JUNIT ]]; then
    COUNTS=$(junit_counts "$JUNIT") || COUNTS=""
  fi
  if [[ -n $COUNTS ]]; then
    read -r T F E S <<<"$COUNTS"
    P=$((T - F - E - S))
    if [[ $F -gt 0 ]]; then
      VERDICT=failed
    elif [[ $E -gt 0 ]]; then
      VERDICT=infra
    elif [[ $GRC -eq 0 && $P -gt 0 ]]; then
      VERDICT=passed
    elif [[ $GRC -eq 0 || $GRC -eq 5 ]]; then
      VERDICT=vacuous
    else
      VERDICT=infra
    fi
  elif [[ $GRC -eq 0 ]]; then
    if grep -Eq '[0-9]+ passed' "$LOG"; then VERDICT=passed; else VERDICT=vacuous; fi
  elif [[ $GRC -eq 5 ]]; then
    VERDICT=vacuous
  elif [[ $GRC -eq 1 ]] && grep -Eq '[0-9]+ failed' "$LOG"; then
    VERDICT=failed
  else
    VERDICT=infra
  fi
  printf 'guard\t%s\t%s\t%s\n' "$TIER" "$VERDICT" "$CMD"
  case $VERDICT in
    passed) ;;
    infra)
      echo "a11y-gate: the $TIER guard did not reach a verdict (exit $GRC); that is infrastructure:" >&2
      tail -n 40 "$LOG" >&2
      WORST=2 ;;
    *)
      echo "a11y-gate: the $TIER guard is $VERDICT (exit $GRC):" >&2
      tail -n 40 "$LOG" >&2
      [[ $WORST -eq 2 ]] || WORST=1 ;;
  esac
done <"$TMP/guards"
exit "$WORST"
