#!/usr/bin/env bash
# scan.sh
# pruning-dead-code's scan (#377): `uv run vulture` from the git toplevel with
# the project's own [tool.vulture], then the kind filter the ship gate applies.
#
# vulture matches names, not references, so a finding is a candidate, not a
# verdict: triage it (references/triage.md) before deleting anything.
#
# Usage: bash "<scan.sh>" [--json] [--attribute] [--help]
set -euo pipefail

usage() {
  echo "Usage: bash \"$0\" [--json] [--attribute] [--help]"
  echo ""
  echo "Runs uv run vulture with the project's [tool.vulture] config, from the git"
  echo "toplevel, and drops unused variable, attribute and import findings. Any line"
  echo "vulture prints that is not a finding (a syntax error, an error) fails the scan."
  echo ""
  echo "  --json       print [{kind, name, file, line, confidence}] on stdout (needs"
  echo "               python3); name is null for unreachable code and conditions"
  echo "  --attribute  add the commit that most likely orphaned each named finding:"
  echo "               git log -S<name> -1 outside its defining file. \"Likely\": the"
  echo "               pickaxe matches docs and comments too. JSON key"
  echo "               likely_orphaned_by; plain output appends it to the line"
  echo ""
  echo "Exit codes:"
  echo "  0  no candidates"
  echo "  1  candidates found (listed on stdout)"
  echo "  2  tooling failure: not a git repo, no [tool.vulture] table, uv or vulture"
  echo "     missing, vulture exit 1 or 2, a line that is not a finding (verbose ="
  echo "     true prints them), or --attribute where git log fails (no commits yet)"
}

JSON=0
ATTRIBUTE=0
for arg in "$@"; do
  case "$arg" in
    --json) JSON=1 ;;
    --attribute) ATTRIBUTE=1 ;;
    --help) usage; exit 0 ;;
    *) echo "ERROR: unknown argument '$arg'" >&2; usage >&2; exit 2 ;;
  esac
done

ROOT=$(git rev-parse --show-toplevel) || {
  echo "ERROR: not inside a git repository" >&2
  exit 2
}
cd "$ROOT"

if [[ ! -f pyproject.toml ]] || ! grep -Eq '^[[:space:]]*\[tool\.vulture\][[:space:]]*(#.*)?$' pyproject.toml; then
  echo "ERROR: no [tool.vulture] table in $ROOT/pyproject.toml." >&2
  echo "       Run the pruning-dead-code skill's install mode first." >&2
  exit 2
fi
if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: uv is not installed" >&2
  exit 2
fi
if [[ $JSON -eq 1 ]] && ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: --json needs python3 on PATH" >&2
  exit 2
fi

TMP=$(mktemp -d) || { echo "ERROR: mktemp failed" >&2; exit 2; }
trap 'rm -rf "$TMP"' EXIT

if ! uv run python -c "import vulture" >/dev/null 2>"$TMP/probe.err"; then
  echo "ERROR: vulture is not installed in the project's environment." >&2
  echo "       Add it as a dev dependency (install mode pins vulture==2.16)." >&2
  cat "$TMP/probe.err" >&2
  exit 2
fi

# The kind filter: a finding is `<path>:<line>: <message> (<NN>% confidence)`,
# with `, <N> lines` before the `)` under sort_by_size (CR 4467).
# Variables, attributes and imports are dropped: a field's deadness is a
# schema question, and imports are ruff F401's. Every other finding is
# printed. Any other non-blank line means the scan failed, since vulture 2.16
# prints a syntax error on stderr and still exits 3 when another file has
# findings. ONE DEFINITION, TWO COPIES: this and shipping-work's pre-ship.sh,
# held together by tests/structural/test_pruning_dead_code_twins.py in the
# skills repo.
dead_code_filter() {
  local line bad=0
  local finding='^(.+):([0-9]+): (.+) \(([0-9]+)% confidence(, [0-9]+ lines?)?\)$'
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line%$'\r'}
    [[ -n "${line//[[:space:]]/}" ]] || continue
    if [[ "$line" =~ $finding ]]; then
      case ${BASH_REMATCH[3]} in
        "unused variable"* | "unused attribute"* | "unused import"*) ;;
        *) printf '%s\n' "$line" ;;
      esac
    else
      bad=1
    fi
  done
  return "$bad"
}

# Both streams: the syntax-error line is on stderr. `-q` keeps uv's own
# `warning:` lines (a mismatched VIRTUAL_ENV, a deprecated setting) out of
# them, or every scan would read as failed (CR 4466).
RC=0
uv run -q vulture >"$TMP/raw" 2>&1 || RC=$?
if [[ $RC -ne 0 && $RC -ne 3 ]] || ! dead_code_filter <"$TMP/raw" >"$TMP/kept"; then
  echo "ERROR: the dead-code scan failed (vulture exit $RC):" >&2
  cat "$TMP/raw" >&2
  exit 2
fi

# One line per kept finding, in order: the short sha, or empty.
: >"$TMP/attr"
if [[ $ATTRIBUTE -eq 1 ]]; then
  named="^(.+):[0-9]+: unused [a-z]+ '([^']+)' \\("
  while IFS= read -r line; do
    sha=""
    if [[ "$line" =~ $named ]]; then
      file=${BASH_REMATCH[1]} name=${BASH_REMATCH[2]}
      sha=$(GIT_LITERAL_PATHSPECS=0 git log -S"$name" -1 --format=%h -- . ":(exclude,literal)$file") || {
        echo "ERROR: git log failed attributing '$name' ($file)" >&2
        exit 2
      }
    fi
    printf '%s\n' "$sha" >>"$TMP/attr"
  done <"$TMP/kept"
fi

N=$(grep -c . "$TMP/kept") || N=0

if [[ $JSON -eq 1 ]]; then
  # -I: the project root is the cwd, and a json.py there must not shadow.
  python3 -I - "$TMP/kept" "$TMP/attr" "$ATTRIBUTE" <<'PY'
import json
import re
import sys

kept_path, attr_path, attribute = sys.argv[1], sys.argv[2], sys.argv[3] == "1"
FINDING = re.compile(r"^(.+):([0-9]+): (.+) \(([0-9]+)% confidence(?:, [0-9]+ lines?)?\)$")
UNUSED = re.compile(r"^unused (\w+) '(.+)'$")
# vulture 2.16's reachability messages (reachability.py), by their first word.
KINDS = {
    "unreachable": "unreachable code",
    "unsatisfiable": "unsatisfiable condition",
    "redundant": "redundant condition",
}

kept = [ln for ln in open(kept_path).read().splitlines() if ln]
shas = open(attr_path).read().splitlines()
rows = []
for i, line in enumerate(kept):
    path, lineno, message, confidence = FINDING.match(line).groups()
    unused = UNUSED.match(message)
    if unused:
        kind, name = unused.groups()
    else:
        kind, name = KINDS.get(message.split()[0], message), None
    row = {
        "kind": kind,
        "name": name,
        "file": path,
        "line": int(lineno),
        "confidence": int(confidence),
    }
    if attribute:
        row["likely_orphaned_by"] = (shas[i] if i < len(shas) else "") or None
    rows.append(row)
json.dump(rows, sys.stdout, indent=2)
print()
PY
else
  if [[ $ATTRIBUTE -eq 1 ]]; then
    paste -d '\t' "$TMP/kept" "$TMP/attr" | while IFS=$'\t' read -r line sha; do
      if [[ -n "$sha" ]]; then
        printf '%s  (likely orphaned by %s)\n' "$line" "$sha"
      else
        printf '%s\n' "$line"
      fi
    done
  else
    cat "$TMP/kept"
  fi
fi

if [[ $N -eq 0 ]]; then
  echo "No dead-code candidates." >&2
  exit 0
fi
echo "$N dead-code candidate(s): triage each (references/triage.md) before deleting." >&2
exit 1
