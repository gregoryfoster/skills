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
              jinja       .html/.htm, .jinja or .jinja2 under a templates/
                          directory, or *.html.j2 / *.html.jinja(2) anywhere
              blade       .blade.php
              html        any other .html/.htm
              htmx        jinja/blade/html files with an hx-* or data-hx-*
                          attribute (any case)
              shell       .sh/.bash, and extensionless files with a sh, bash,
                          zsh, dash or ksh shebang under bin/ or an include
              python-cli  [project.scripts] entries in a pyproject.toml,
                          table or inline form
  uncounted python  <directory>  <count>  Python scripts in scope that no
                                         surface line counts, by directory: a
                                         .py with a python shebang or a
                                         `__main__` guard, a __main__.py, or an
                                         extensionless python file under bin/.
                                         Whether a person runs them is the
                                         repo's to say. A [project.scripts]
                                         entry's own module isn't listed
  tooling   <name>  <evidence path>      a11y tooling a manifest declares as
                                         a dependency, or a vendored axe file
                                         or html-validate config
  doc       <path>  <heading>            a heading naming accessibility,
                                         a11y or WCAG in a root *.md or a
                                         docs/ file (not plans, specs,
                                         research or archive)

Scope: every tracked regular file except those under a tests, test,
fixtures, __fixtures__, vendor, node_modules, skills-vendor, .claude or docs
directory. Tracked symlinks and submodules never count: what they point at
counts where it lives. The contract's `exclude:` takes a path out; `include:`
puts one back, whatever removed it. A scope rule that matches no tracked
file is named on stderr. Tooling and doc lines ignore scope. A kind with no
files prints no line.

Exit codes:
  0  done (a repo with nothing in scope prints only its contract line)
  2  not inside a git repository, read-contract.sh missing beside this
     script, a malformed contract (its error is shown), a failing git, grep
     or awk, an unreadable tracked file, or a bad argument; nothing on stdout
EOF
}

case $# in
  0) ;;
  1) [[ $1 == --help ]] && { usage; exit 0; }
     echo "ERROR: unknown argument '$1' (try --help)" >&2; exit 2 ;;
  *) echo "ERROR: detect-surface.sh takes no arguments but --help" >&2; exit 2 ;;
esac

die() { echo "ERROR: $*" >&2; exit 2; }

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
SCRIPT_DIR=$(cd -P "$(dirname "$_self")" && pwd -P) \
  || die "could not resolve this script's directory (from $_self)"
READ_CONTRACT=$SCRIPT_DIR/read-contract.sh
[[ -f $READ_CONTRACT ]] || die "read-contract.sh is missing beside this script ($SCRIPT_DIR)"

ROOT_RC=0
ROOT=$(git rev-parse --show-toplevel 2>&1) || ROOT_RC=$?
[[ $ROOT_RC -eq 0 ]] || die "not inside a git repository: $ROOT"
cd "$ROOT"

TMP=$(mktemp -d) || die "mktemp failed"
trap 'rm -rf "$TMP"' EXIT

# --- The contract -----------------------------------------------------------
RC_RC=0
bash "$READ_CONTRACT" >"$TMP/contract" 2>"$TMP/contract.err" || RC_RC=$?
case $RC_RC in
  0) CONTRACT=present ;;
  3) CONTRACT=absent; : >"$TMP/contract" || die "cannot write $TMP/contract" ;;
  *)
    cat "$TMP/contract.err" >&2
    die "the a11y contract could not be read (read-contract.sh exit $RC_RC); fix it before counting the surface" ;;
esac
awk -F'\t' '$1 == "include" { print $2 }' "$TMP/contract" >"$TMP/include" \
  || die "cannot write $TMP/include"
awk -F'\t' '$1 == "exclude" { print $2 }' "$TMP/contract" >"$TMP/exclude" \
  || die "cannot write $TMP/exclude"

# --- Tracked files ----------------------------------------------------------
# -z, so a path with a quote, backslash or control character arrives raw
# rather than C-quoted. A newline inside a path becomes \001 here, so that
# one file is never found on disk; nothing else can split a record.
LS_RC=0
git ls-files -s -z >"$TMP/raw" 2>"$TMP/raw.err" || LS_RC=$?
if [[ $LS_RC -ne 0 ]]; then
  cat "$TMP/raw.err" >&2
  die "git ls-files failed (exit $LS_RC)"
fi
tr '\n\000' '\001\n' <"$TMP/raw" >"$TMP/staged" || die "cannot write $TMP/staged"
# `<mode> <sha> <stage>\t<path>`: keep regular files only. A symlink (120000)
# counts where its target lives; a submodule (160000) is another repo.
awk '{ t = index($0, "\t"); m = substr($0, 1, 6)
       if (t && m != "120000" && m != "160000") print substr($0, t + 1) }' \
  "$TMP/staged" | sort -u >"$TMP/files" || die "listing the tracked files failed"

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
    ns = split("tests test fixtures __fixtures__ vendor node_modules skills-vendor .claude docs", SKIP, " ")
  }
  {
    p = $0
    skipped = 0
    for (s = 1; s <= ns; s++) if (index("/" p, "/" SKIP[s] "/")) skipped = 1
    inc = any(p, I, ni)
    if (!inc && (skipped || any(p, E, ne))) next
    n = split(p, parts, "/"); base = parts[n]
    tpl = index("/" p, "/templates/")
    if (p ~ /\.blade\.php$/) print "blade\t" p
    else if (p ~ /\.html?\.(j2|jinja|jinja2)$/) print "jinja\t" p
    else if (tpl && p ~ /\.(html?|jinja|jinja2)$/) print "jinja\t" p
    else if (p ~ /\.html?$/) print "html\t" p
    else if (p ~ /\.(sh|bash)$/) print "shell\t" p
    else if (base == "pyproject.toml") print "pyproject\t" p
    else if (p ~ /\.py$/) print "python\t" p
    else if (base !~ /\./ && (index("/" p, "/bin/") || inc)) print "candidate\t" p
  }
' "$TMP/files" >"$TMP/classes" || AWK_RC=$?
[[ $AWK_RC -eq 0 ]] || die "classifying the tracked files failed (awk exit $AWK_RC)"

# A scope rule matching no tracked file is most likely a typo: say so.
cat "$TMP/include" "$TMP/exclude" >"$TMP/rules" || die "cannot write $TMP/rules"
while IFS= read -r RULE; do
  [[ -n $RULE ]] || continue
  M_RC=0
  awk -v r="$RULE" '
    (substr(r, length(r)) == "/" && substr($0, 1, length(r)) == r) || $0 == r { f = 1; exit }
    END { exit !f }' "$TMP/files" || M_RC=$?
  case $M_RC in
    0) ;;
    1) echo "WARN: scope rule '$RULE' matches no tracked file (a directory prefix ends in /)" >&2 ;;
    *) die "matching scope rule '$RULE' failed (awk exit $M_RC)" ;;
  esac
done <"$TMP/rules"

count() {
  awk -F'\t' -v c="$1" '$1 == c { n++ } END { print n + 0 }' "$TMP/classes" \
    || die "counting $1 failed"
}
N_JINJA=$(count jinja) || exit 2
N_BLADE=$(count blade) || exit 2
N_HTML=$(count html) || exit 2
N_SHELL=$(count shell) || exit 2

# Extensionless candidates count when their first line is a shell shebang
# (`#!/bin/sh`, `#! /bin/bash`, `#!/usr/bin/env -S bash -e`). A Python script,
# extensionless or .py, is set aside for the uncounted lines (#870).
: >"$TMP/pyscripts" || die "cannot write $TMP/pyscripts"
PY_SHEBANG_RE='^#![[:space:]]*[^[:space:]]*/(env[[:space:]]+(-S[[:space:]]+)?)?(python[0-9.]*|uv[[:space:]]+run)([[:space:]]|$)'
PY_MAIN_RE="^if[[:space:]]+__name__[[:space:]]*==[[:space:]]*[\"']__main__[\"']"
SHEBANG_RE='^#![[:space:]]*[^[:space:]]*/(env[[:space:]]+(-S[[:space:]]+)?)?(ba|z|da|k)?sh([[:space:]]|$)'
while IFS=$'\t' read -r CLASS P; do
  case $CLASS in candidate|python) ;; *) continue ;; esac
  [[ -f $P ]] || continue
  [[ -r $P ]] || die "cannot read $P"
  FIRST=""
  # A readable file always yields its first line; read's non-zero here only
  # means the line had no newline, or the file was empty.
  IFS= read -r FIRST <"$P" || true
  if [[ $CLASS == candidate && $FIRST =~ $SHEBANG_RE ]]; then
    N_SHELL=$((N_SHELL + 1))
    continue
  fi
  if [[ ! $FIRST =~ $PY_SHEBANG_RE && ${P##*/} != __main__.py ]]; then
    [[ $CLASS == python ]] || continue
    G_RC=0
    grep -qE -- "$PY_MAIN_RE" "$P" || G_RC=$?
    case $G_RC in
      0) ;;
      1) continue ;;
      *) die "grep failed on $P (exit $G_RC)" ;;
    esac
  fi
  printf '%s\n' "$P" >>"$TMP/pyscripts" || die "cannot write $TMP/pyscripts"
done <"$TMP/classes"

# Templates carrying an htmx attribute: `hx-get=`, `data-hx-target =`, any
# case. A class name or a path containing "hx-" doesn't count.
HTMX_RE='(^|[[:space:]])(data-)?hx-[a-z-]+[[:space:]]*='
N_HTMX=0
while IFS=$'\t' read -r CLASS P; do
  case $CLASS in jinja|blade|html) ;; *) continue ;; esac
  [[ -f $P ]] || continue
  G_RC=0
  grep -qiE -- "$HTMX_RE" "$P" || G_RC=$?
  case $G_RC in
    0) N_HTMX=$((N_HTMX + 1)) ;;
    1) ;;
    *) die "grep failed on $P (exit $G_RC)" ;;
  esac
done <"$TMP/classes"

# [project.scripts] entries: a table, `[project.scripts]` (a trailing comment
# allowed), or an inline `scripts = { a = "m:f", ... }` under [project]. Each
# entry's module is kept as a path, `m/n` for "m.n:f", beside its pyproject.toml
# and under src/ there: it is counted here, so it isn't also an uncounted script.
N_PYCLI=0
: >"$TMP/entries" || die "cannot write $TMP/entries"
while IFS=$'\t' read -r CLASS P; do
  [[ $CLASS == pyproject && -f $P ]] || continue
  N_RC=0
  D=""
  [[ $P != */* ]] || D=${P%/*}/
  N=$(awk -v q="'" -v ef="$TMP/entries" -v dir="$D" '
    function entries(s,   m) {
      while (match(s, "[\"" q "][A-Za-z0-9_.]+[[:space:]]*:")) {
        m = substr(s, RSTART + 1, RLENGTH - 2); s = substr(s, RSTART + RLENGTH)
        sub(/[[:space:]]+$/, "", m); gsub(/\./, "/", m)
        print dir m >>ef; print dir "src/" m >>ef
      }
    }
    BEGIN { key = "^[[:space:]]*(\"[^\"]+\"|" q "[^" q "]+" q "|[A-Za-z0-9_.-]+)[[:space:]]*=" }
    /^[[:space:]]*\[/ {
      h = $0; sub(/[[:space:]]*#.*$/, "", h); gsub(/[[:space:]]/, "", h)
      sec = h; next
    }
    sec == "[project.scripts]" && $0 ~ key { n++; entries($0); next }
    sec == "[project]" && /^[[:space:]]*scripts[[:space:]]*=[[:space:]]*\{/ {
      s = $0; sub(/^[^{]*\{/, "", s); sub(/\}.*$/, "", s); n += gsub(/=/, "=", s); entries(s)
    }
    END { print n + 0 }
  ' "$P") || N_RC=$?
  [[ $N_RC -eq 0 ]] || die "reading $P failed (awk exit $N_RC)"
  N_PYCLI=$((N_PYCLI + N))
done <"$TMP/classes"

# The Python scripts left over, by directory. An entry `m/n` names m/n.py, or
# that package's __init__.py or __main__.py.
U_RC=0
awk -v ef="$TMP/entries" '
  function module(p) { sub(/\.py$/, "", p); sub(/\/__(init|main)__$/, "", p); return p }
  BEGIN { while ((getline l < ef) > 0) E[module(l)] = 1 }
  module($0) in E { next }
  {
    d = $0; sub(/[^\/]*$/, "", d); if (d == "") d = "./"
    c[d]++
  }
  END { for (d in c) print "uncounted\tpython\t" d "\t" c[d] }
' "$TMP/pyscripts" >"$TMP/uncounted.raw" || U_RC=$?
[[ $U_RC -eq 0 ]] || die "listing the uncounted Python scripts failed (awk exit $U_RC)"
sort "$TMP/uncounted.raw" >"$TMP/uncounted" || die "cannot write $TMP/uncounted"

# --- Tooling ----------------------------------------------------------------
# Over every tracked file, ignoring scope: power-map pins its axe under tests/.
# name<TAB>package.json keys<TAB>Python requirement names ("-" for none). A
# JSON hit is a key ("name": ...), so "keywords" arrays don't count; a Python
# hit must sit in a dependency table or array, as a requirement string or a
# Poetry-style key.
cat >"$TMP/tools" <<'EOF' || die "cannot write $TMP/tools"
axe-core	axe-core|@axe-core/[a-z-]+	-
axe-playwright-python	-	axe-playwright-python
axe-selenium-python	-	axe-selenium-python
axe-core-python	-	axe-core-python
playwright	@playwright/test|playwright|playwright-core	playwright|pytest-playwright
pa11y	pa11y|pa11y-ci	-
html-validate	html-validate	-
djlint	-	djlint
stylelint-a11y	stylelint-a11y|@double-great/stylelint-a11y	-
lighthouse	lighthouse|@lhci/cli	-
accessibility-checker	accessibility-checker	-
jsx-a11y	eslint-plugin-jsx-a11y	-
EOF

# The dependency lines of a pyproject.toml: [project] dependencies (one line
# or many), [project.optional-dependencies], [dependency-groups], [tool.uv],
# and Poetry's dependency tables. Comment lines are dropped.
py_deps() {
  awk -v q="'" '
    BEGIN { close_re = "(^|[\"" q "][[:space:]]*,?)[[:space:]]*\\][[:space:]]*(#.*)?$" }
    /^[[:space:]]*#/ { next }
    /^[[:space:]]*\[/ {
      h = $0; sub(/[[:space:]]*#.*$/, "", h); gsub(/[][[:space:]]/, "", h)
      sec = h; inarr = 0; next
    }
    sec == "project" {
      if (inarr) { print; if ($0 ~ close_re) inarr = 0; next }
      if ($0 ~ /^[[:space:]]*dependencies[[:space:]]*=/) {
        print; if ($0 !~ close_re) inarr = 1
      }
      next
    }
    sec == "project.optional-dependencies" || sec == "dependency-groups" || sec == "tool.uv" { print; next }
    sec ~ /^tool\.poetry\.(.+\.)?(dev-)?dependencies$/ { print }
  ' "$1"
}

: >"$TMP/tooling" || die "cannot write $TMP/tooling"
while IFS= read -r P; do
  B=${P##*/}
  if [[ $B =~ ^axe([.-]core)?([.-][0-9][0-9.]*)?(\.min)?\.js$ ]]; then
    printf 'tooling\taxe-core\t%s\n' "$P" >>"$TMP/tooling" || die "cannot write $TMP/tooling"
    continue
  fi
  case $B in
    .htmlvalidate.json|.htmlvalidate.js|.htmlvalidate.cjs|.htmlvalidate.mjs)
      printf 'tooling\thtml-validate\t%s\n' "$P" >>"$TMP/tooling" || die "cannot write $TMP/tooling"
      continue ;;
    package.json|pyproject.toml) ;;
    *) continue ;;
  esac
  case /$P in */node_modules/*) continue ;; esac
  [[ -f $P ]] || continue
  [[ -r $P ]] || die "cannot read $P"
  if [[ $B == pyproject.toml ]]; then
    D_RC=0
    py_deps "$P" >"$TMP/deps" || D_RC=$?
    [[ $D_RC -eq 0 ]] || die "reading $P's dependencies failed (awk exit $D_RC)"
    SRC=$TMP/deps
  else
    SRC=$P
  fi
  while IFS=$'\t' read -r NAME JSON PY; do
    if [[ $B == package.json ]]; then
      [[ $JSON != - ]] || continue
      RE="\"($JSON)\"[[:space:]]*:"
    else
      [[ $PY != - ]] || continue
      RE="(^|[\"'[:space:]])($PY)([[:space:]]*[][<>=~!;(,\"']|[[:space:]]*\$)"
    fi
    T_RC=0
    grep -qE -- "$RE" "$SRC" || T_RC=$?
    case $T_RC in
      0) printf 'tooling\t%s\t%s\n' "$NAME" "$P" >>"$TMP/tooling" || die "cannot write $TMP/tooling" ;;
      1) ;;
      *) die "grep failed on $P (exit $T_RC)" ;;
    esac
  done <"$TMP/tools"
done <"$TMP/files"

# --- Docs -------------------------------------------------------------------
# Headings that name the subject, outside code fences (CommonMark: a fence
# closes only on its own character, at least as long, with nothing after).
: >"$TMP/docs" || die "cannot write $TMP/docs"
while IFS= read -r P; do
  case $P in
    */*) case $P in docs/*.md) ;; *) continue ;; esac ;;
    *.md) ;;
    *) continue ;;
  esac
  case $P in docs/plans/*|docs/specs/*|docs/research/*|docs/archive/*) continue ;; esac
  [[ -f $P ]] || continue
  [[ -r $P ]] || die "cannot read $P"
  D_RC=0
  awk -v path="$P" '
    function run(s, c,   n) { n = 0; while (substr(s, n + 1, 1) == c) n++; return n }
    {
      line = $0; ind = 0
      while (ind < 4 && substr(line, ind + 1, 1) == " ") ind++
      if (ind < 4) {
        s = substr(line, ind + 1); c = substr(s, 1, 1)
        if (c == "`" || c == "~") {
          n = run(s, c)
          if (n >= 3) {
            rest = substr(s, n + 1)
            if (fence) {
              if (c == fc && n >= fl && rest ~ /^[ \t]*$/) { fence = 0; next }
            } else if (c == "~" || index(rest, "`") == 0) {
              fence = 1; fc = c; fl = n; next
            }
          }
        }
      }
      if (fence) next
      if (ind < 4 && s ~ /^#+[ \t]/) {
        h = s
        sub(/^#+[ \t]+/, "", h); sub(/[ \t]+#*[ \t]*$/, "", h)
        if (tolower(h) ~ /accessib|a11y|wcag/) print "doc\t" path "\t" h
      }
    }
  ' "$P" >>"$TMP/docs" || D_RC=$?
  [[ $D_RC -eq 0 ]] || die "reading $P failed (awk exit $D_RC)"
done <"$TMP/files"

# --- Output: built above, printed only now, so exit 2 leaves stdout empty ----
emit() { [[ $2 -eq 0 ]] || printf 'surface\t%s\t%s\n' "$1" "$2"; }
{
  printf 'contract\t%s\n' "$CONTRACT"
  awk -F'\t' '$1 == "include" || $1 == "exclude" { print "scope\t" $1 "\t" $2 }' "$TMP/contract"
  emit jinja "$N_JINJA"
  emit blade "$N_BLADE"
  emit html "$N_HTML"
  emit htmx "$N_HTMX"
  emit shell "$N_SHELL"
  emit python-cli "$N_PYCLI"
  cat "$TMP/uncounted" "$TMP/tooling" "$TMP/docs"
} >"$TMP/out" || die "cannot write $TMP/out"
cat "$TMP/out"
