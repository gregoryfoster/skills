#!/usr/bin/env bash
# install.sh — install the deploying-releases core, its co-pypi wrapper, or its
# drift check or hook harness into a consuming repo.
#
# The core: this skill's assets/deploy.sh to <repo>/scripts/deploy.sh, and the
# hooks template to <repo>/scripts/deploy_hooks.sh when the repo has none.
# --co-pypi: assets/co-pypi/co-pypi.sh, co_pypi_token.py (#632), the wheel
# fetcher co_pypi_wheels.py (#652) and the closure diff co_pypi_closure_diff.py
# (#454) to <repo>/scripts/, and their tests to <repo>/tests/test_co_pypi.py,
# test_co_pypi_wheels.py and test_co_pypi_closure_diff.py, each when absent.
# --drift: assets/drift/deploy_drift.py to <repo>/scripts/deploy_drift.py (#641),
# and its test to <repo>/tests/deploy/test_deploy_drift.py when the repo has none.
# The drift check runs from the release, so <repo> is the release's root: a repo
# whose SERVICE_DIR is not . passes --repo <repo>/<SERVICE_DIR>.
# --harness: assets/harness/deploy_harness.py to <repo>/tests/deploy/ (#640), and
# the starter test_deploy_hooks.py beside it when the repo has none.
# Each is a copy, never a symlink and never run from skills-vendor/: production
# runs what the consumer reviewed and committed, so an upgrade shows up as a
# diff in its own tree, not a submodule bump (#372).
#
# Refuses to overwrite a file that is not ours (the repo's own deploy or
# wrapper) unless --replace says that is the point: adopting it in a repo that
# has its own copy. Never overwrites deploy_hooks.sh or a test, so a test that
# changed within a version never reaches the repo through an install: --check
# and every install that leaves the copy in place name a test that is absent or
# differs from its asset, and assets/once-only.sha256 tells an older copy the
# skill shipped (delete it and re-install) from the repo's own edit (#805). A
# starter the repo fills in (deploy_hooks.sh, the harness's test) is not listed,
# so it is never compared (CR 5116).
#
# Usage: bash install.sh [--co-pypi | --drift | --harness] [--check] [--replace] [--repo <dir>] [--help]
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash <skill>/scripts/install.sh [--co-pypi | --drift | --harness] [--check] [--replace] [--repo <dir>]

Installs the deploying-releases core as <repo>/scripts/deploy.sh, and the hooks
template as <repo>/scripts/deploy_hooks.sh when there is none. With --co-pypi,
installs the co-pypi set instead: scripts/co-pypi.sh,
scripts/co_pypi_token.py, the wheel fetcher scripts/co_pypi_wheels.py and the
closure diff scripts/co_pypi_closure_diff.py, and their three tests under
tests/, each when absent. With --drift, installs the drift check: scripts/deploy_drift.py, and
tests/deploy/test_deploy_drift.py when there is none. With --harness, installs
the hook harness: tests/deploy/deploy_harness.py, and
tests/deploy/test_deploy_hooks.py when there is none. One mode per run.

  --co-pypi      the co-pypi set, not the core (run both for a repo with both)
  --drift        the drift check, not the core; --repo is the release's root
  --harness      the hook harness, not the core
  --check        change nothing; report the installed copy against this skill's
  --replace      overwrite the repo's own deploy.sh (or wrapper, drift check or harness)
  --repo <dir>   the consuming repo (default: the git top level of the cwd)
  --help         this text

Prints one TSV line on stdout: <state> <installed version> <vendored version>.
States: installed, updated, current, drift, edited (an installed file no longer
matches its own sha256 marker: a hand edit), missing, foreign (not ours).
For --co-pypi the state is the set's: foreign or edited if any file is,
missing if all are, current if all are, otherwise drift.

A test the mode ships is written only when absent, and never overwritten. It
counts toward no state: under --check, and after an install, a stderr line
names each one that is absent or differs from this skill's asset, and says
whether it is an older copy the skill shipped (delete it and re-run) or holds
the repo's own edits (merge by hand). A starter the repo fills in,
deploy_hooks.sh or the harness's test_deploy_hooks.py, is never compared.

Exit codes:
  0  installed, updated or current
  1  --check found drift, a hand edit or no copy
  2  refused (a foreign file without --replace, an edited copy), or a usage
     or tooling error
EOF
}

CHECK=0
REPLACE=0
CO_PYPI=0
DRIFT=0
HARNESS=0
REPO=""
while (($#)); do
  case "$1" in
    --check) CHECK=1 ;;
    --replace) REPLACE=1 ;;
    --co-pypi) CO_PYPI=1 ;;
    --drift) DRIFT=1 ;;
    --harness) HARNESS=1 ;;
    --repo)
      (($# > 1)) || {
        echo "install.sh: --repo needs a directory" >&2
        exit 2
      }
      REPO="$2"
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "install.sh: unknown argument $1 (see --help)" >&2
      exit 2
      ;;
  esac
  shift
done
if ((CO_PYPI + DRIFT + HARNESS > 1)); then
  echo "install.sh: --co-pypi, --drift and --harness are one mode each; run install.sh once per mode" >&2
  exit 2
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ASSETS="$HERE/../assets"
# Each copy: <asset> <path in the repo> <mode>. Each once-only file (the hooks
# template, a test) is written when absent and never overwritten, with its note.
if ((CO_PYPI)); then
  NAME="co-pypi set"
  FLAG=--co-pypi
  MARK='deploying-releases-co-pypi'
  SRCS=("$ASSETS/co-pypi/co-pypi.sh" "$ASSETS/co-pypi/co_pypi_token.py"
    "$ASSETS/co-pypi/co_pypi_wheels.py" "$ASSETS/co-pypi/co_pypi_closure_diff.py")
  DESTS=(scripts/co-pypi.sh scripts/co_pypi_token.py scripts/co_pypi_wheels.py
    scripts/co_pypi_closure_diff.py)
  MODES=(755 644 644 644)
  ONCE_SRCS=("$ASSETS/co-pypi/test_co_pypi.py" "$ASSETS/co-pypi/test_co_pypi_wheels.py"
    "$ASSETS/co-pypi/test_co_pypi_closure_diff.py")
  ONCE_DESTS=(tests/test_co_pypi.py tests/test_co_pypi_wheels.py
    tests/test_co_pypi_closure_diff.py)
  ONCE_NOTES=("the co-pypi index's invariants" "the wheel fetcher's contract"
    "the closure diff's walk; name the roots in .skills/closure_roots unless src and scripts")
  EDIT_ADVICE="raise the change upstream, restore the file, then install"
elif ((DRIFT)); then
  NAME="drift check"
  FLAG=--drift
  MARK='deploying-releases-drift'
  SRCS=("$ASSETS/drift/deploy_drift.py")
  DESTS=(scripts/deploy_drift.py)
  MODES=(644)
  ONCE_SRCS=("$ASSETS/drift/test_deploy_drift.py")
  ONCE_DESTS=(tests/deploy/test_deploy_drift.py)
  ONCE_NOTES=("render deploy/<project>-drift.service and .timer from the skill's assets/units/")
  EDIT_ADVICE="raise the change upstream, restore the file, then install"
elif ((HARNESS)); then
  NAME="hook harness"
  FLAG=--harness
  MARK='deploying-releases-harness'
  SRCS=("$ASSETS/harness/deploy_harness.py")
  DESTS=(tests/deploy/deploy_harness.py)
  MODES=(644)
  ONCE_SRCS=("$ASSETS/harness/test_deploy_hooks.py")
  ONCE_DESTS=(tests/deploy/test_deploy_hooks.py)
  ONCE_NOTES=("register a fake per verify helper, then add a case per hook")
  EDIT_ADVICE="raise the change upstream, restore the file, then install"
else
  NAME="core"
  FLAG=""
  MARK='deploying-releases-core'
  SRCS=("$ASSETS/deploy.sh")
  DESTS=(scripts/deploy.sh)
  MODES=(755)
  ONCE_SRCS=("$ASSETS/deploy_hooks.sh.tmpl")
  ONCE_DESTS=(scripts/deploy_hooks.sh)
  ONCE_NOTES=("fill in PROJECT and GITHUB_REPO")
  EDIT_ADVICE="Move the change into deploy_hooks.sh (or raise it upstream), restore the file, then install"
fi
# Every copy of a once-only test this skill has shipped, by its digest (#805).
# A once-only file it doesn't name is a starter, never compared.
SHIPPED="$ASSETS/once-only.sha256"
for f in "${SRCS[@]}" "${ONCE_SRCS[@]}" "$SHIPPED"; do
  [[ -f "$f" ]] || {
    echo "install.sh: the skill's assets are missing ($f)" >&2
    exit 2
  }
done

# The re-run a message names: with --repo when the run was given one, as a
# drift check under a SERVICE_DIR is (CR 5117).
RERUN="install.sh${FLAG:+ $FLAG}${REPO:+ --repo $REPO}"
if [[ -z "$REPO" ]]; then
  REPO="$(git rev-parse --show-toplevel)" || {
    echo "install.sh: not in a git repo; pass --repo <dir>" >&2
    exit 2
  }
fi
[[ -d "$REPO" ]] || {
  echo "install.sh: $REPO is not a directory" >&2
  exit 2
}

MARK_VERSION="# $MARK: version "
MARK_SHA="# $MARK-sha256: "
ZEROS=0000000000000000000000000000000000000000000000000000000000000000

sha256() { # stdin -> hex digest
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | cut -d' ' -f1
  else
    shasum -a 256 | cut -d' ' -f1
  fi
}

version_of() { # <file>: its version, or nothing for a file that is not ours
  sed -n "2s/^${MARK_VERSION}//p" "$1" 2>/dev/null
}

# The digest a copy records of itself: the file with its own digest zeroed.
body_sha() { # <file>
  sed "s/^\(${MARK_SHA}\).*$/\1${ZEROS}/" "$1" | sha256
}
recorded_sha() { # <file>
  sed -n "s/^${MARK_SHA}//p" "$1" | head -n 1
}

vendored="$(version_of "${SRCS[0]}")"
for src in "${SRCS[@]}"; do
  [[ -n "$vendored" && "$(version_of "$src")" == "$vendored" &&
    "$(body_sha "$src")" == "$(recorded_sha "$src")" ]] || {
    echo "install.sh: this skill's own $src fails its sha256 marker; refusing to install it" >&2
    exit 2
  }
done

report() { printf '%s\t%s\t%s\n' "$1" "${2:--}" "$vendored"; }

# The once-only files: never over a repo's own. On every path that leaves the
# copy in place, so a repo with the copy and no hooks (or test) gets one, and a
# repo updating the set gets a test the set has gained.
ensure_once() {
  local i dest
  for i in "${!ONCE_SRCS[@]}"; do
    dest="$REPO/${ONCE_DESTS[$i]}"
    [[ ! -e "$dest" ]] || continue
    if mkdir -p "$(dirname "$dest")" && cp "${ONCE_SRCS[$i]}" "$dest"; then
      echo "install.sh: wrote $dest; ${ONCE_NOTES[$i]}" >&2
    else
      echo "install.sh: could not write $dest" >&2
      exit 2
    fi
  done
}

# Each once-only test that is absent (under --check: an install writes it) or
# differs from its asset, named on stderr with its remedy. The state and the
# exit code never move: a test that differs may be the repo's own (#805). Only
# the files once-only.sha256 names are compared: a starter the repo fills in
# would always differ (CR 5116).
report_once() {
  local i dest rel
  for i in "${!ONCE_SRCS[@]}"; do
    dest="${ONCE_DESTS[$i]}"
    rel="${ONCE_SRCS[$i]#"$ASSETS"/}"
    awk -v r="$rel" '$1 !~ /^#/ && $2 == r { f = 1 } END { exit !f }' "$SHIPPED" || continue
    if [[ ! -e "$REPO/$dest" ]]; then
      echo "install.sh: no $dest in $REPO; $RERUN writes it" >&2
    elif [[ ! -f "$REPO/$dest" ]]; then
      # Neither an older copy nor an edit: a directory, say (CR 5119).
      echo "install.sh: $dest in $REPO is not a file; remove it and re-run $RERUN" >&2
    elif cmp -s "${ONCE_SRCS[$i]}" "$REPO/$dest"; then
      continue
    elif grep -Fxq "$(sha256 <"$REPO/$dest")  $rel" "$SHIPPED"; then
      echo "install.sh: $dest in $REPO is an older copy of this skill's assets/$rel," \
        "unedited: delete it and re-run $RERUN to take the new one" >&2
    else
      echo "install.sh: $dest in $REPO differs from this skill's assets/$rel and matches" \
        "no copy it shipped, so it holds the repo's own edits: merge the asset's changes" \
        "by hand, or delete it and re-run $RERUN to take it whole" >&2
    fi
  done
}

# Whether pyproject.toml's [tool.ruff] reaches <path>: it has the table and no
# exclude or extend-exclude in it names <path> (quoted either way, ./ or not),
# on one line or across an array's lines. Only those keys count: the drift
# table's runtime_paths names its module, a coverage omit another (CR 3717).
ruff_reaches() { # <path>
  awk -v want="$1" -v q="'" '
    function named(line, w) { return index(line, "\"" w "\"") || index(line, q w q) }
    /^[[:space:]]*\[/ { sec = $0; sub(/[[:space:]]*(#.*)?$/, "", sec); sub(/^[[:space:]]*/, "", sec); inx = 0 }
    sec == "[tool.ruff]" { ruff = 1 }
    sec == "[tool.ruff]" && /^[[:space:]]*(extend-)?exclude[[:space:]]*=/ { inx = 1 }
    inx && (named($0, want) || named($0, "./" want)) { found = 1 }
    inx && /\]/ { inx = 0 }
    END { exit !(ruff && !found) }
  ' "$REPO/pyproject.toml" 2>/dev/null
}

# What the installed copy needs from pyproject.toml, named on every path that
# leaves it in place, so a re-run that changes nothing still says it.
warn_setup() {
  if ((HARNESS)); then
    if ruff_reaches tests/deploy/deploy_harness.py; then
      echo "install.sh: a ruff --fix or format pass would edit the installed harness:" \
        "add \"tests/deploy/deploy_harness.py\" to [tool.ruff] extend-exclude" >&2
    fi
    return 0
  fi
  if ((DRIFT)); then
    if ! grep -q '^\[tool\.deploying-releases\.drift\]' "$REPO/pyproject.toml" 2>/dev/null; then
      echo "install.sh: the drift check reads pyproject.toml's [tool.deploying-releases.drift]," \
        "which is missing: add repo and runtime_paths at least (references/drift.md)" >&2
    fi
    if ruff_reaches scripts/deploy_drift.py; then
      echo "install.sh: a ruff --fix or format pass would edit the installed drift check:" \
        "add \"scripts/deploy_drift.py\" to [tool.ruff] extend-exclude" >&2
    fi
    return 0
  fi
  ((CO_PYPI)) || return 0
  if ! grep -Eq '^co-pypi *=' "$REPO/pyproject.toml" 2>/dev/null; then
    echo "install.sh: the wrapper runs pyproject.toml's co-pypi dependency group, which is missing:" \
      "add co-pypi = [\"google-auth[requests]>=2,<3\"] under [dependency-groups], then uv lock" >&2
  fi
  if ruff_reaches scripts/co_pypi_token.py; then
    echo "install.sh: a ruff --fix or format pass would edit the installed minter:" \
      "add \"scripts/co_pypi_token.py\" to [tool.ruff] extend-exclude" >&2
  fi
  if ruff_reaches scripts/co_pypi_wheels.py; then
    echo "install.sh: a ruff --fix or format pass would edit the installed wheel fetcher:" \
      "add \"scripts/co_pypi_wheels.py\" to [tool.ruff] extend-exclude" >&2
  fi
  if ruff_reaches scripts/co_pypi_closure_diff.py; then
    echo "install.sh: a ruff --fix or format pass would edit the installed closure diff:" \
      "add \"scripts/co_pypi_closure_diff.py\" to [tool.ruff] extend-exclude" >&2
  fi
}

# Each file's state, then the set's: foreign and edited win, then missing (all
# of them), current (all of them), and anything else is drift.
installed=""
states=()
for i in "${!SRCS[@]}"; do
  dest="$REPO/${DESTS[$i]}"
  if [[ ! -e "$dest" ]]; then
    states+=(missing)
    continue
  fi
  v="$(version_of "$dest")"
  if [[ -z "$v" ]]; then
    states+=(foreign)
  elif [[ "$(body_sha "$dest")" != "$(recorded_sha "$dest")" ]]; then
    states+=(edited)
  elif cmp -s "${SRCS[$i]}" "$dest"; then
    states+=(current)
  else
    states+=(drift)
  fi
  if [[ -n "$v" && -z "$installed" ]]; then installed="$v"; fi
done
any() { # <state>: one file is in it
  local s
  for s in "${states[@]}"; do [[ "$s" != "$1" ]] || return 0; done
  return 1
}
every() { # <state>: every file is in it
  local s
  for s in "${states[@]}"; do [[ "$s" == "$1" ]] || return 1; done
}
named() { # <state>: the repo paths of the files in it, so a message names the right one
  local i out=()
  for i in "${!states[@]}"; do [[ "${states[$i]}" != "$1" ]] || out+=("${DESTS[$i]}"); done
  echo "${out[*]}"
}
if any foreign; then
  state=foreign
elif any edited; then
  state=edited
elif every missing; then
  state=missing
elif every current; then
  state=current
else
  state=drift
fi

DEST="$REPO/${DESTS[0]}"
if ((CHECK)); then
  report "$state" "$installed"
  # A repo with none of the set needs the install, not a line per test.
  [[ "$state" == missing ]] || report_once
  case "$state" in
    current) exit 0 ;;
    edited) echo "install.sh: $(named edited) in $REPO was edited by hand; $EDIT_ADVICE" >&2 ;;
    foreign)
      echo "install.sh: $(named foreign) in $REPO is this repo's own, not the $NAME" >&2
      if any edited; then echo "install.sh: and $(named edited) was edited by hand; $EDIT_ADVICE" >&2; fi
      ;;
    missing) echo "install.sh: no $NAME at $DEST" >&2 ;;
    drift) echo "install.sh: the $NAME in $REPO is version ${installed:-?} or partial; this skill ships $vendored" >&2 ;;
  esac
  exit 1
fi

case "$state" in
  current)
    report current "$installed"
    ensure_once
    report_once
    warn_setup
    exit 0
    ;;
  edited)
    echo "install.sh: $(named edited) in $REPO was edited by hand, so an upgrade would discard that edit." \
      "$EDIT_ADVICE" >&2
    report edited "$installed"
    exit 2
    ;;
  foreign)
    # --replace adopts the repo's own file, never discards a hand edit to ours
    # beside it (CR 4416): a set holds both in replicator's shape.
    if any edited; then
      echo "install.sh: $(named edited) in $REPO was edited by hand, so --replace would discard that edit." \
        "$EDIT_ADVICE" >&2
      report foreign ""
      exit 2
    fi
    if ((!REPLACE)); then
      echo "install.sh: $REPO holds this repo's own $(named foreign). Adopting the $NAME replaces it:" \
        "pass --replace once its behaviour is covered" >&2
      report foreign ""
      exit 2
    fi
    ;;
esac

for i in "${!SRCS[@]}"; do
  dest="$REPO/${DESTS[$i]}"
  dir="$(dirname "$dest")"
  mkdir -p "$dir" || {
    echo "install.sh: cannot make $dir" >&2
    exit 2
  }
  # Through a temp file in the destination's own directory and a rename, so an
  # interrupted copy never leaves half a file.
  tmp="$(mktemp "$dir/.install.XXXXXX")" || {
    echo "install.sh: cannot make a temp file in $dir" >&2
    exit 2
  }
  if ! { cp "${SRCS[$i]}" "$tmp" && chmod "${MODES[$i]}" "$tmp" && mv -f "$tmp" "$dest"; }; then
    rm -f "$tmp" || :
    echo "install.sh: could not write $dest" >&2
    exit 2
  fi
done
if [[ "$state" == missing || "$state" == foreign ]]; then
  report installed ""
else
  report updated "$installed"
fi
ensure_once
report_once
warn_setup
