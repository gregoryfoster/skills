"""Tag a published client's releases, and fail CI while one is untagged.

A producer that generates its own client publishes it by git tag, and consumers
pin the tag. Until the tag exists, nobody can install the release, and nothing
else in CI notices.

**The commit a tag marks** is the one on the branch's first-parent line where the
client's version changes: the PR's merge commit, or its squash commit. It carries
every fix the PR made after its bump. Both subcommands find it the same way, so
the tag made and the tag checked cannot disagree.

**Tags are annotated and never moved.** A consumer's ``uv.lock`` pins the commit,
and ``git push --follow-tags`` passes over a lightweight tag without a word. If a
tag is wrong, release a new version, tag it, and raise ``FLOOR`` past the bad one.

Usage::

    python3 scripts/sdk_tag.py tag [--push]   # after the PR with the bump merges
    python3 scripts/sdk_tag.py check <ref>    # CI: every release on <ref> is tagged

``tag`` annotates every untagged release on ``origin``'s branch since ``FLOOR``,
and prints the push line unless ``--push`` is given. ``check`` asks ``origin`` for
its tags with ``git ls-remote``, which is what a consumer's ``uv`` sees. In CI,
give it the PR's *base*: the PR that bumps the version then stays green, and
every later one fails until the tag is pushed. It needs full history, and Python 3.11.

Exit: 0 ok · 1 a release is untagged or wrongly tagged · 2 usage, settings or git error.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tomllib
from dataclasses import dataclass

# EDIT ME: this producer's settings.
#: The client's version, read from ``[project].version``.
VERSION_FILE = "clients/python/pyproject.toml"
#: "v" when client and app share one version; "sdk-v" when the client has its own.
TAG_PREFIX = "v"
#: The first release to check, as "X.Y.Z". Earlier ones are never tagged or checked.
FLOOR = ""

REMOTE = "origin"
BRANCH = "main"


class TagError(Exception):
    """The question could not be answered: a setting, or a git command."""


@dataclass(frozen=True)
class Release:
    """A client version and the first-parent commit that introduced it."""

    version: str
    commit: str

    @property
    def tag(self) -> str:
        """The release's tag name."""
        return f"{TAG_PREFIX}{self.version}"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    try:
        cmd = ["git", *args]
        return subprocess.run(cmd, text=True, capture_output=True, check=False)
    except OSError as e:
        raise TagError(f"git could not run: {e}") from e


def git(*args: str) -> str:
    """Run git and return its stripped stdout; raise TagError on failure."""
    result = _run(*args)
    if result.returncode != 0:
        raise TagError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout.strip()


def _key(version: str, where: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError as e:
        raise TagError(f"{where}: version {version!r} is not X.Y.Z") from e


def version_at(rev: str) -> str | None:
    """The client's version at ``rev``, or None where the file or field is absent."""
    result = _run("show", f"{rev}:{VERSION_FILE}")
    if result.returncode != 0:
        return None
    try:
        return tomllib.loads(result.stdout).get("project", {}).get("version")
    except tomllib.TOMLDecodeError as e:
        raise TagError(f"{rev[:12]}: {VERSION_FILE} is not valid TOML: {e}") from e


def releases(ref: str) -> list[Release]:
    """Every release since ``FLOOR`` on ``ref``'s first-parent line, oldest first.

    A version that comes back after a reverted bump keeps the commit that first set
    it, which is where its tag already is. A shallow clone is refused: at its edge a
    commit has no parent to compare with, so it would look like a release. A version
    that can't be read is an error, unless a later one is still below the floor.
    """
    if not FLOOR:
        raise TagError("FLOOR is not set: name the first release to check")
    floor = _key(FLOOR, "FLOOR")
    if git("rev-parse", "--is-shallow-repository") == "true":
        raise TagError("a shallow clone has no history to read; fetch it all")
    git("rev-parse", "--verify", f"{ref}^{{commit}}")
    if version_at(ref) is None:
        # A mistyped path would otherwise find no releases, and pass for good.
        raise TagError(f"{VERSION_FILE} has no [project].version at {ref[:40]}")
    found: dict[str, Release] = {}
    path = f":(top){VERSION_FILE}"  # unanchored, it is read from the current directory
    history = git("rev-list", "--first-parent", "--reverse", ref, "--", path)
    unreadable: TagError | None = None
    for commit in history.split():
        try:
            version = version_at(commit)
            released = version is not None and _key(version, commit[:12]) >= floor
        except TagError as e:
            unreadable = unreadable or e
            continue
        if released:
            if unreadable:
                raise unreadable
            found.setdefault(version, Release(version, commit))
        elif version is not None and not found:
            unreadable = None
    if unreadable:
        raise unreadable
    return list(found.values())


def remote_tags() -> dict[str, tuple[str, bool]]:
    """``origin``'s tags with this prefix: name -> (commit, whether it is annotated)."""
    tags: dict[str, tuple[str, bool]] = {}
    listed = git("ls-remote", "--tags", REMOTE, f"refs/tags/{TAG_PREFIX}*")
    for line in listed.splitlines():
        sha, ref = line.split("\t")
        name = ref.removeprefix("refs/tags/")
        if name.endswith("^{}"):  # the commit an annotated tag points at
            tags[name[:-3]] = (sha, True)
        else:
            tags.setdefault(name, (sha, False))
    return tags


def problem(release: Release, tags: dict[str, tuple[str, bool]]) -> str | None:
    """Why ``release``'s tag on origin is unusable, or None when it is right."""
    if release.tag not in tags:
        return f"{release.tag} is not on {REMOTE}"
    commit, annotated = tags[release.tag]
    if commit != release.commit:
        return (
            f"{release.tag} on {REMOTE} marks {commit[:12]}, not {release.commit[:12]}, "
            f"the commit that set {release.version}"
        )
    if not annotated:
        return f"{release.tag} on {REMOTE} is lightweight, not annotated"
    return None


def check(ref: str) -> int:
    """Exit 1 unless every release since ``FLOOR`` on ``ref`` has its tag on origin."""
    git("rev-parse", "--verify", f"{ref}^{{commit}}")
    if version_at(ref) is None and version_at("HEAD") is not None:
        print(f"sdk_tag: no releases yet, {VERSION_FILE} is new since {ref[:40]}")
        return 0
    found = releases(ref)
    tags = remote_tags()
    problems = [why for release in found if (why := problem(release, tags))]
    if not problems:
        print(f"sdk_tag: {len(found)} release(s) since {FLOOR}, all tagged")
        return 0
    for why in problems:
        print(f"sdk_tag: {why}", file=sys.stderr)
    print(
        "sdk_tag: make a missing tag from the main checkout with "
        "`python3 scripts/sdk_tag.py tag --push`. A wrong tag is never moved: "
        "release a new version, then raise FLOOR past the bad one.",
        file=sys.stderr,
    )
    return 1


def _local_problem(release: Release) -> str | None:
    """Why a local tag of this name can't be pushed, or None if absent or right."""
    if not git("tag", "--list", release.tag):
        return None
    commit = git("rev-parse", f"{release.tag}^{{commit}}")
    if commit != release.commit:
        return f"local {release.tag} marks {commit[:12]}, not {release.commit[:12]}"
    if git("cat-file", "-t", f"refs/tags/{release.tag}") != "tag":
        return f"local {release.tag} is lightweight, not annotated"
    return None


def tag(push: bool) -> int:
    """Annotate every untagged release on origin's branch; push them with ``push``."""
    git("fetch", "--quiet", REMOTE, BRANCH)
    found = releases(f"{REMOTE}/{BRANCH}")
    tags = remote_tags()
    pending = []
    problems = []
    for release in found:
        if release.tag in tags:
            if why := problem(release, tags):
                problems.append(f"{why}; a pushed tag is never moved")
            continue
        pending.append(release)
        if why := _local_problem(release):
            problems.append(f"{why}; delete it and rerun")
    if problems:
        for why in problems:
            print(f"sdk_tag: {why}", file=sys.stderr)
        return 1
    for release in pending:
        if not git("tag", "--list", release.tag):
            git("tag", "-a", release.tag, release.commit, "-m", release.tag)
        print(f"sdk_tag: {release.tag} -> {release.commit[:12]}")
    if not pending:
        print(f"sdk_tag: {len(found)} release(s) since {FLOOR}, all tagged")
        return 0
    refs = [f"refs/tags/{release.tag}" for release in pending]
    if push:
        git("push", "--quiet", REMOTE, *refs)
        print(f"sdk_tag: pushed {', '.join(release.tag for release in pending)}")
    else:
        print(f"push with: git push {REMOTE} {' '.join(refs)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    tag_parser = sub.add_parser("tag", help="annotate untagged releases on the branch")
    tag_parser.add_argument("--push", action="store_true", help="push them to origin")
    check_parser = sub.add_parser("check", help="every release on REF is tagged")
    check_parser.add_argument("ref", help="a commit; in CI, the PR's base")
    args = parser.parse_args(argv)
    try:
        return tag(args.push) if args.command == "tag" else check(args.ref)
    except TagError as e:
        print(f"sdk_tag: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
