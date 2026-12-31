#!/usr/bin/env bash
# install-doctor.sh — copy doctor.sh into a consumer repo's .skills/ directory.
#
# The doctor MUST be a real file (not a symlink) at the consumer side
# because its job is to diagnose broken vendor symlinks. A symlinked
# doctor would itself be unreachable in the exact failure mode it's
# meant to repair.
#
# This script is invoked in three contexts:
#   1. From the managing-skills 'add skill repo' procedure (one-time setup).
#   2. From the auto-refresh hook on every run (opportunistic backport).
#   3. From doctor.sh's own sync_self, which re-syncs the installed copy
#      from the vendored source on every doctor run (issue #84). That means
#      this script routinely rewrites a doctor.sh that is executing right
#      now — see the write step at the bottom for why the rename matters.
#
# Idempotent: copies only when content differs — never mtime. Git stamps
# checkout times, so an mtime test misreads both a freshly-initialized
# submodule (always looks "newer") and a deliberate rollback ("older").
# Refuses to overwrite an existing .skills/doctor.sh that does not look
# like a doctor (header check), so user-authored files at that path
# cannot be silently clobbered.
#
# Usage: bash install-doctor.sh [--quiet] [--help]
set -euo pipefail

QUIET=0
for arg in "$@"; do
  case "$arg" in
    --quiet|-q) QUIET=1 ;;
    --help|-h)
      cat <<EOF
Usage: bash <vendor>/managing-skills/scripts/install-doctor.sh [--quiet]

Copies doctor.sh from the vendor location into <consumer-root>/.skills/doctor.sh.
Idempotent — no-op if the destination already matches the source.

Options:
  --quiet, -q   Suppress 'installed' / 'updated' messages (errors still print).
  --help, -h    Show this help and exit.

Exit codes:
  0  Success (installed, updated, or no-op).
  1  Source doctor.sh not found, or the destination is a non-doctor file
     or not a regular file at all (e.g. a directory).
  3  Declined, nothing written: the source is a submodule of this checkout,
     checked out behind the pointer its index records, or at a commit that
     pointer cannot be compared with (#761). Installing from it would roll
     .skills/doctor.sh back. The message names the repair.
EOF
      exit 0
      ;;
  esac
done

log() { [ "$QUIET" = "1" ] || echo "install-doctor: $*"; }
err() { echo "install-doctor: $*" >&2; }

# Source: doctor.sh lives next to this script.
SRC="$(cd "$(dirname "$0")" && pwd)/doctor.sh"
if [ ! -f "$SRC" ]; then
  err "source doctor.sh not found at $SRC"
  exit 1
fi

# Destination: consumer repo root. The consumer's repo root is whichever
# directory contains skills-vendor/ — but since install-doctor.sh is invoked
# from inside the consumer's checkout, the CWD is authoritative. Fall back
# to git rev-parse for robustness when invoked from a subdirectory.
DEST_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
DEST_DIR="$DEST_ROOT/.skills"
DEST="$DEST_DIR/doctor.sh"

mkdir -p "$DEST_DIR"

# Sweep temp files orphaned by a hard kill — SIGKILL and machine loss both
# bypass the EXIT trap installed further down. Runs before the no-op check so
# orphans are still collected on runs that have nothing to install. The age
# floor is what makes this safe: a concurrent installer's in-flight temp file
# is minutes old at most, so it can never be swept out from under it.
#
# stderr is deliberately NOT silenced. `|| true` already makes this
# non-blocking, so a find that fails for an unexpected reason (permissions,
# an exotic filesystem) costs nothing by printing — whereas swallowing it
# would make "swept nothing" and "could not look" indistinguishable.
find "$DEST_DIR" -maxdepth 1 -name '.doctor.sh.tmp.*' -mmin +1440 -delete || true

# Refuse a destination that exists but is not a regular file — in practice a
# directory. Every check below is `[ -f "$DEST" ]`, so such a path falls through
# all of them, and then SURVIVES the write: `mv -f "$TMP" "$DEST"` moves the temp
# file *into* a directory and exits 0. The installer printed `installed …
# /.skills/doctor.sh` and exited 0 with the doctor stranded inside under its temp
# name, which the auto-refresh hook and sync_self both read as success (#181).
#
# `-f` is true through a symlink to a file, so the case the doctor exists to
# repair — a symlinked .skills/doctor.sh, which mv then replaces with a real
# file — is deliberately not caught here.
if [ -e "$DEST" ] && [ ! -f "$DEST" ]; then
  err "refusing to write $DEST — it exists and is not a regular file"
  err "remove it manually if you want to install the doctor"
  exit 1
fi

# If destination exists and isn't recognizably a doctor, refuse to clobber.
# Grep for the stable marker comment that doctor.sh carries near the top of
# the file (intentionally orthogonal to the wording of the doctor's intro
# paragraph, which is allowed to change).
if [ -f "$DEST" ] && ! grep -q '^# managing-skills-doctor:' < <(head -n 3 "$DEST"); then
  err "refusing to overwrite $DEST — file exists and is not a managing-skills doctor"
  err "remove the file manually if you want to install the doctor"
  exit 1
fi

# No-op if content already matches.
if [ -f "$DEST" ] && cmp -s "$SRC" "$DEST"; then
  log "no-op (already up to date)"
  exit 0
fi

# Never install from a vendored tree that lags its pointer (#761). A consumer
# that pulls a merged pointer bump (a merge_mode pr refresh, or a bump
# committed from another checkout) has the new pointer in its index and the
# old commit checked out, because `git pull` does not move submodules. That
# tree's doctor is the old one: copied over the tracked .skills/doctor.sh, it
# reverts what the pull brought in and dirties the checkout. The pointer is
# the one the INDEX records, as `git submodule status` reads it, so a bump the
# operator has staged counts.
#
# A tree AHEAD of its pointer is installed from, as before. That is the
# direct-mode refresh between its `git submodule update --remote` and its
# commit, which installs the bump's doctor so the commit ships it with the
# pointer; and it is an operator's unstaged bump, whose doctor goes with it.
# Only a source that is a submodule of this checkout is compared: one under
# ~/.claude/skills, or the skills repo's own, has no pointer to lag.
#
# Below the no-op, so a lag that does not change the doctor says nothing.
#
# The submodule is asked without an inherited GIT_DIR, GIT_WORK_TREE,
# GIT_COMMON_DIR or GIT_INDEX_FILE: a git hook exports them, and each beats -C,
# so a doctor run from one would read the superproject instead (CR 1895).
sub_git() {
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE git -C "$@"
}
SRC_TOP="$(sub_git "$(dirname "$SRC")" rev-parse --show-toplevel 2>/dev/null || true)"
case "$SRC_TOP" in
  "$DEST_ROOT"/?*)
    SRC_REL="${SRC_TOP#"$DEST_ROOT"/}"
    RECORDED="$(git -C "$DEST_ROOT" ls-files -s -- "$SRC_REL" 2>/dev/null |
      awk '$1 == "160000" && $3 == "0" { print $2 }')" || RECORDED=""
    CHECKED="$(sub_git "$SRC_TOP" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null)" || CHECKED=""
    if [ -n "$RECORDED" ] && [ "$CHECKED" != "$RECORDED" ] &&
      ! sub_git "$SRC_TOP" merge-base --is-ancestor "$RECORDED" "$CHECKED" 2>/dev/null; then
      SHOWN="${CHECKED:0:7}"
      if [ -n "$CHECKED" ] &&
        sub_git "$SRC_TOP" merge-base --is-ancestor "$CHECKED" "$RECORDED" 2>/dev/null; then
        err "not installing from $SRC_REL: it is checked out at $SHOWN, behind the ${RECORDED:0:7} the index records, so its doctor is the older one"
        err "a pull does not move submodules. To sync it: git submodule update --checkout -- $SRC_REL"
      else
        # Not behind: the recorded commit is unfetched, or the histories part.
        # A checkout there can leave commits of the operator's own behind,
        # reachable only from the reflog, so the remedy says so (CR 4152).
        err "not installing from $SRC_REL: it is checked out at ${SHOWN:-no commit}, which is neither the ${RECORDED:0:7} the index records nor ahead of it"
        err "put any commits of your own there on a branch first, since the checkout leaves them: git submodule update --checkout -- $SRC_REL"
      fi
      exit 3
    fi
    ;;
esac

# Write to a temp file in the destination directory, then rename into place.
#
# The destination may be executing right now: doctor.sh re-syncs itself from
# the vendored source (sync_self), and the SessionStart hook can fire while a
# preflight-invoked doctor is mid-run. Bash reads a script incrementally from
# an open fd, so a truncating in-place write makes the running instance resume
# at a byte offset into new content and execute garbage. rename(2) is atomic
# within a filesystem and leaves the running instance holding the old inode,
# which it reads to completion undisturbed.
#
# The in-place writers are `cp` onto an existing file and a shell redirect —
# which is why this copies to a NEW path and never onto $DEST. `install -m 755`
# is not one: measured, BSD install (macOS) and GNU coreutils 9.1 install both
# give $DEST a new inode, so either would spare the running instance too. The
# rename stays because it promises what install does not: one atomic swap, so
# a doctor starting mid-install never opens a half-written file.
TMP="$DEST_DIR/.doctor.sh.tmp.$$"
# Trap covers the window between cp and mv; after a successful mv the rm is a
# harmless no-op on a path that no longer exists.
trap 'rm -f "$TMP"' EXIT
cp "$SRC" "$TMP"
chmod 755 "$TMP"
mv -f "$TMP" "$DEST"

log "installed $DEST"
exit 0
