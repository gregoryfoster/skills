#!/usr/bin/env bash
# detect-surface.sh: what a repo puts in front of a person, for the a11y skill
# (#790). detect-stack.sh beside it says toolchain and framework; FastAPI
# doesn't mean a UI, so this answers only what that one can't (plan decision
# 4): which templates and scripts are in scope, which a11y tooling the repo
# already carries, and where its a11y rules are written.
#
# Scope comes from the contract (read-contract.sh beside this script). A
# malformed contract stops the probe: counting without the repo's exclusions
# would report paths it has said are out of scope.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash detect-surface.sh [--help]

Prints tab-separated lines about the repo the current directory is in:

  contract  present|absent               whether docs/ACCESSIBILITY.md has
                                         a valid contract block
  scope     include|exclude  <path>      the contract's path rules, applied
  surface   <kind>  <count>              files in scope, by kind:
              jinja       .jinja/.jinja2/.j2, or .html/.htm under templates/
              blade       .blade.php
              html        any other .html/.htm
              htmx        jinja/blade/html files carrying hx- attributes
              shell       .sh/.bash, and extensionless files with a sh, bash,
                          zsh, dash or ksh shebang under bin/ or an include
              python-cli  entries in [project.scripts] of a pyproject.toml
  tooling   <name>  <evidence path>      a11y tooling already tracked
                                         (axe-core, axe-playwright-python,
                                         playwright, pa11y, html-validate,
                                         djlint, stylelint-a11y, lighthouse,
                                         accessibility-checker, jsx-a11y)
  doc       <path>  <heading>            a heading naming accessibility,
                                         a11y or WCAG in a root *.md or a
                                         docs/ file (not plans, specs,
                                         research or archive)

Scope: every tracked file except those under a tests, test, fixtures,
__fixtures__, vendor, node_modules or docs directory. The contract's
`exclude:` takes a path out; `include:` puts one back, whatever removed it.
Tooling and doc lines ignore scope. A kind with no files prints no line.

Exit codes:
  0  done (a repo with nothing in scope prints only its contract line)
  2  not inside a git repository, read-contract.sh missing beside this
     script, a malformed contract (its error is shown), a failing git or
     grep, or a bad argument; nothing on stdout
EOF
}

case ${1:-} in
  "") ;;
  --help) usage; exit 0 ;;
  *) echo "ERROR: unknown argument '$1' (try --help)" >&2; exit 2 ;;
esac

# This script's own directory, through the symlink chain (as reviewing-code's
# gather-context.sh does): a per-script link puts this file in a directory
# with no read-contract.sh beside it, while the link's target has it.
_self=${BASH_SOURCE[0]}
_n=0
while [[ -L $_self && $_n -lt 10 ]]; do
  _t=$(readlink "$_self") || break
  case $_t in
    /*) _self=$_t ;;
    *) _self=$(dirname "$_self")/$_t ;;
  esac
  _n=$((_n + 1))
done
SCRIPT_DIR=$(cd -P "$(dirname "$_self")" && pwd -P) || {
  echo "ERROR: could not resolve this script's directory (from $_self)" >&2
  exit 2
}
READ_CONTRACT=$SCRIPT_DIR/read-contract.sh
if [[ ! -f $READ_CONTRACT ]]; then
  echo "ERROR: read-contract.sh is missing beside this script ($SCRIPT_DIR)" >&2
  exit 2
fi

ROOT_RC=0
ROOT=$(git rev-parse --show-toplevel 2>&1) || ROOT_RC=$?
if [[ $ROOT_RC -ne 0 ]]; then
  echo "ERROR: not inside a git repository: $ROOT" >&2
  exit 2
fi
cd "$ROOT"

TMP=$(mktemp -d) || { echo "ERROR: mktemp failed" >&2; exit 2; }
trap 'rm -rf "$TMP"' EXIT

# --- The contract -----------------------------------------------------------
RC_RC=0
bash "$READ_CONTRACT" >"$TMP/contract" 2>"$TMP/contract.err" || RC_RC=$?
case $RC_RC in
  0) CONTRACT=present ;;
  3) CONTRACT=absent; : >"$TMP/contract" || { echo "ERROR: cannot write $TMP" >&2; exit 2; } ;;
  *)
    cat "$TMP/contract.err" >&2
    echo "ERROR: the a11y contract could not be read (read-contract.sh exit $RC_RC); fix it before counting the surface" >&2
    exit 2 ;;
esac
awk -F'\t' '$1 == "include" { print $2 }' "$TMP/contract" >"$TMP/include" \
  || { echo "ERROR: cannot write $TMP/include" >&2; exit 2; }
awk -F'\t' '$1 == "exclude" { print $2 }' "$TMP/contract" >"$TMP/exclude" \
  || { echo "ERROR: cannot write $TMP/exclude" >&2; exit 2; }

# --- Tracked files ----------------------------------------------------------
LS_RC=0
git -c core.quotepath=off ls-files >"$TMP/files" 2>"$TMP/files.err" || LS_RC=$?
if [[ $LS_RC -ne 0 ]]; then
  cat "$TMP/files.err" >&2
  echo "ERROR: git ls-files failed (exit $LS_RC)" >&2
  exit 2
fi

# One `<class>\t<path>` line per in-scope file worth a look. `candidate` is an
# extensionless file whose shebang decides whether it's a shell script.
AWK_RC=0
awk -v incf="$TMP/include" -v excf="$TMP/exclude" '
  function hit(p, r) {
    if (substr(r, length(r)) == "/") return substr(p, 1, length(r)) == r
    return p == r
  }
  function any(p, arr, n,   i) {
    for (i = 1; i <= n; i++) if (hit(p, arr[i])) return 1
    return 0
  }
  BEGIN {
    while ((getline l < incf) > 0) I[++ni] = l
    while ((getline l < excf) > 0) E[++ne] = l
    split("tests test fixtures __fixtures__ vendor node_modules docs", SKIP, " ")
  }
  {
    p = $0
    skipped = 0
    for (s in SKIP) if (index("/" p, "/" SKIP[s] "/")) skipped = 1
    inc = any(p, I, ni)
    if (!inc && (skipped || any(p, E, ne))) next
    n = split(p, parts, "/"); base = parts[n]
    if (p ~ /\.blade\.php$/) print "blade\t" p
    else if (p ~ /\.(jinja|jinja2|j2)$/) print "jinja\t" p
    else if (p ~ /\.html?$/ && index("/" p, "/templates/")) print "jinja\t" p
    else if (p ~ /\.html?$/) print "html\t" p
    else if (p ~ /\.(sh|bash)$/) print "shell\t" p
    else if (base == "pyproject.toml") print "pyproject\t" p
    else if (base !~ /\./ && (index("/" p, "/bin/") || inc)) print "candidate\t" p
  }
' "$TMP/files" >"$TMP/classes" || AWK_RC=$?
if [[ $AWK_RC -ne 0 ]]; then
  echo "ERROR: classifying the tracked files failed (awk exit $AWK_RC)" >&2
  exit 2
fi

count() { awk -F'\t' -v c="$1" '$1 == c { n++ } END { print n + 0 }' "$TMP/classes"; }

# Extensionless candidates count when their first line is a shell shebang.
SHEBANG_RE='^#![^[:space:]]*/(env[[:space:]]+)?(ba|z|da|k)?sh([[:space:]]|$)'
SHEBANG_SHELLS=0
while IFS=$'\t' read -r CLASS P; do
  [[ $CLASS == candidate && -f $P ]] || continue
  FIRST=""
  IFS= read -r FIRST <"$P" || true  # a file with no newline still yields its text
  [[ $FIRST =~ $SHEBANG_RE ]] && SHEBANG_SHELLS=$((SHEBANG_SHELLS + 1))
done <"$TMP/classes"

# Templates carrying htmx attributes (hx-get, data-hx-target, ...).
HTMX_RE='(^|[^A-Za-z0-9_-])(data-)?hx-[a-z]'
HTMX=0
while IFS=$'\t' read -r CLASS P; do
  case $CLASS in jinja|blade|html) ;; *) continue ;; esac
  [[ -f $P ]] || continue
  G_RC=0
  grep -qE -- "$HTMX_RE" "$P" || G_RC=$?
  case $G_RC in
    0) HTMX=$((HTMX + 1)) ;;
    1) ;;
    *) echo "ERROR: grep failed on $P (exit $G_RC)" >&2; exit 2 ;;
  esac
done <"$TMP/classes"

# [project.scripts] entries: one `name = "module:func"` line each.
PYCLI=0
while IFS=$'\t' read -r CLASS P; do
  [[ $CLASS == pyproject && -f $P ]] || continue
  N_RC=0
  N=$(awk '
    /^[[:space:]]*\[/ { inside = ($0 ~ /^[[:space:]]*\[project\.scripts\][[:space:]]*$/); next }
    inside && /^[[:space:]]*("[^"]+"|[A-Za-z0-9_.-]+)[[:space:]]*=/ { n++ }
    END { print n + 0 }
  ' "$P") || N_RC=$?
  [[ $N_RC -eq 0 ]] || { echo "ERROR: reading $P failed (awk exit $N_RC)" >&2; exit 2; }
  PYCLI=$((PYCLI + N))
done <"$TMP/classes"

# --- Output -----------------------------------------------------------------
# Buffered, so an exit 2 below leaves stdout empty, as --help promises.
{
echo "contract	$CONTRACT"
awk -F'\t' '$1 == "include" || $1 == "exclude" { print "scope\t" $1 "\t" $2 }' "$TMP/contract"

emit() { [[ $2 -eq 0 ]] || printf 'surface\t%s\t%s\n' "$1" "$2"; }
emit jinja "$(count jinja)"
emit blade "$(count blade)"
emit html "$(count html)"
emit htmx "$HTMX"
emit shell "$(( $(count shell) + SHEBANG_SHELLS ))"
emit python-cli "$PYCLI"

# Tooling, over every tracked file: power-map pins its axe under tests/.
# name<TAB>ERE, matched against package.json and pyproject.toml content.
cat >"$TMP/tools" <<'EOF' || { echo "ERROR: cannot write $TMP/tools" >&2; exit 2; }
axe-core	"(axe-core|@axe-core/[a-z-]+)"
axe-playwright-python	axe-playwright-python
playwright	(@playwright/test|"playwright"|"playwright-core"|pytest-playwright|"playwright[<>=~!]|^playwright *=)
pa11y	"pa11y(-ci)?"
html-validate	"html-validate"
djlint	djlint
stylelint-a11y	stylelint-a11y
lighthouse	("lighthouse"|"@lhci/cli")
accessibility-checker	"accessibility-checker"
jsx-a11y	eslint-plugin-jsx-a11y
EOF
while IFS= read -r P; do
  B=${P##*/}
  if [[ $B =~ ^axe([.-]core)?([.-][0-9][0-9.]*)?(\.min)?\.js$ ]]; then
    printf 'tooling\taxe-core\t%s\n' "$P"
    continue
  fi
  if [[ $B == .htmlvalidate.json ]]; then
    printf 'tooling\thtml-validate\t%s\n' "$P"
    continue
  fi
  [[ $B == package.json || $B == pyproject.toml ]] || continue
  [[ -f $P ]] || continue
  case /$P in */node_modules/*) continue ;; esac
  while IFS=$'\t' read -r NAME RE; do
    T_RC=0
    grep -qE -- "$RE" "$P" || T_RC=$?
    case $T_RC in
      0) printf 'tooling\t%s\t%s\n' "$NAME" "$P" ;;
      1) ;;
      *) echo "ERROR: grep failed on $P (exit $T_RC)" >&2; exit 2 ;;
    esac
  done <"$TMP/tools"
done <"$TMP/files"

# Docs: headings that name the subject, outside code fences.
while IFS= read -r P; do
  case $P in
    */*) case $P in docs/*.md) ;; *) continue ;; esac ;;
    *.md) ;;
    *) continue ;;
  esac
  case $P in docs/plans/*|docs/specs/*|docs/research/*|docs/archive/*) continue ;; esac
  [[ -f $P ]] || continue
  D_RC=0
  awk -v path="$P" '
    /^ ? ? ?(```|~~~)/ { fence = !fence; next }  # no {m,n}: older mawk lacks it
    fence { next }
    /^#+[[:space:]]/ {
      h = $0
      sub(/^#+[[:space:]]+/, "", h); sub(/[[:space:]]+#*[[:space:]]*$/, "", h)
      l = tolower(h)
      if (l ~ /accessib|a11y|wcag/) print "doc\t" path "\t" h
    }
  ' "$P" || D_RC=$?
  [[ $D_RC -eq 0 ]] || { echo "ERROR: reading $P failed (awk exit $D_RC)" >&2; exit 2; }
done <"$TMP/files"
} >"$TMP/out" || { echo "ERROR: cannot write $TMP/out" >&2; exit 2; }
cat "$TMP/out"
