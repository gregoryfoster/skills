#!/usr/bin/env bash
# fetch-axe.sh: vendor one axe-core build, checked twice (#790 release 2).
#
# The browser tier runs a vendored axe.min.js, never one fetched at test time
# (decision 4). This is the one step that touches the network, run once by
# `guard`. It refuses to write unless the npm tarball matches the registry's
# own sha512 integrity AND axe.min.js matches the sha256 this skill pins for
# the version, the same table axe_check.py holds. A registry that serves other
# bytes under the right name passes the first check and fails the second.
set -euo pipefail

DEFAULT_VERSION=4.14.1

pinned_sha256() {
  case $1 in
    4.14.1) echo 29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c ;;
    *) return 1 ;;
  esac
}

usage() {
  cat <<EOF
Usage: bash fetch-axe.sh --dest DIR [--version V] [--registry URL]
                         [--expect-sha256 HEX] [--help]

Downloads axe-core V (default $DEFAULT_VERSION, the version this skill pins)
from the npm registry, checks the tarball against the registry's
dist.integrity (sha512) and package/axe.min.js against the pinned sha256,
then writes DIR/axe-core-V.min.js and prints one tab-separated line:

  axe  <version>  <path>  <sha256>

--registry URL  another registry (default https://registry.npmjs.org);
                file:// works, which is how the tests run it
--expect-sha256 the sha256 for a version this skill does not pin. A pinned
                version takes no override.

Needs curl, tar and python3. Nothing is written on any failure.

Exit codes:
  0  written (or already present with the same bytes)
  2  a bad argument, an unpinned version with no --expect-sha256, or the
     registry or tarball could not be read
  3  refused: the tarball failed the registry's integrity, or axe.min.js
     failed the sha256
EOF
}

die() { echo "ERROR: $*" >&2; exit 2; }
refuse() { echo "REFUSED: $*" >&2; exit 3; }

VERSION=$DEFAULT_VERSION
DEST=""
REGISTRY=https://registry.npmjs.org
EXPECT=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --help) usage; exit 0 ;;
    --dest|--version|--registry|--expect-sha256)
      [[ $# -ge 2 && -n $2 ]] || die "$1 needs a value"
      case $1 in
        --dest) DEST=$2 ;;
        --version) VERSION=$2 ;;
        --registry) REGISTRY=${2%/} ;;
        --expect-sha256) EXPECT=$2 ;;
      esac
      shift 2 ;;
    *) die "unknown argument '$1' (try --help)" ;;
  esac
done
[[ -n $DEST ]] || die "--dest is required (try --help)"
[[ $VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+([-.][0-9A-Za-z.]+)?$ ]] || die "version '$VERSION' is not semver"

if PIN=$(pinned_sha256 "$VERSION"); then
  [[ -z $EXPECT ]] || die "$VERSION is pinned by this skill; --expect-sha256 is for an unpinned version"
  WANT=$PIN
else
  [[ -n $EXPECT ]] || die "this skill pins no sha256 for axe-core $VERSION; pass --expect-sha256 HEX"
  [[ $EXPECT =~ ^[0-9a-f]{64}$ ]] || die "--expect-sha256 must be 64 lowercase hex digits"
  WANT=$EXPECT
fi

for tool in curl tar python3; do
  command -v "$tool" >/dev/null || die "$tool is not on PATH"
done

TMP=$(mktemp -d) || die "cannot make a temp directory"
trap 'rm -rf "$TMP"' EXIT

curl -fsSL "$REGISTRY/axe-core/$VERSION" -o "$TMP/meta.json" \
  || die "cannot read $REGISTRY/axe-core/$VERSION"

META_RC=0
META=$(python3 - "$TMP/meta.json" <<'PY'
import json, sys
dist = json.load(open(sys.argv[1], encoding="utf-8"))["dist"]
print(dist["tarball"])
print(dist["integrity"])
PY
) || META_RC=$?
[[ $META_RC -eq 0 ]] || die "the registry's metadata for axe-core $VERSION has no dist.tarball or dist.integrity"
TARBALL=$(sed -n 1p <<<"$META")
INTEGRITY=$(sed -n 2p <<<"$META")
[[ $INTEGRITY == sha512-* ]] || die "the registry gave no sha512 integrity for axe-core $VERSION ('$INTEGRITY')"

curl -fsSL "$TARBALL" -o "$TMP/axe.tgz" || die "cannot download $TARBALL"

GOT_RC=0
GOT=$(python3 - "$TMP/axe.tgz" <<'PY'
import base64, hashlib, sys
print("sha512-" + base64.b64encode(hashlib.sha512(open(sys.argv[1], "rb").read()).digest()).decode())
PY
) || GOT_RC=$?
[[ $GOT_RC -eq 0 ]] || die "cannot hash the tarball"
[[ $GOT == "$INTEGRITY" ]] || refuse "the tarball's sha512 integrity is $GOT, the registry says $INTEGRITY"

tar -xzf "$TMP/axe.tgz" -C "$TMP" package/axe.min.js \
  || die "the tarball has no package/axe.min.js"

SHA_RC=0
SHA=$(python3 - "$TMP/package/axe.min.js" <<'PY'
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
PY
) || SHA_RC=$?
[[ $SHA_RC -eq 0 ]] || die "cannot hash axe.min.js"
[[ $SHA == "$WANT" ]] || refuse "axe.min.js has sha256 $SHA, expected $WANT for axe-core $VERSION"

mkdir -p "$DEST" || die "cannot create $DEST"
OUT=$DEST/axe-core-$VERSION.min.js
if ! cp "$TMP/package/axe.min.js" "$OUT.tmp"; then
  rm -f "$OUT.tmp"
  die "cannot write $OUT.tmp"
fi
if ! mv -f "$OUT.tmp" "$OUT"; then
  rm -f "$OUT.tmp"
  die "cannot move $OUT.tmp into place"
fi
printf 'axe\t%s\t%s\t%s\n' "$VERSION" "$OUT" "$SHA"
