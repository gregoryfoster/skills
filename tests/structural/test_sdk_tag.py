"""#378 / #651 — `sdk_tag.py`, the release tags of a client its producer publishes.

A consumer pins the client by git tag, so an untagged release can't be installed.
`check` is the CI gate and `tag` makes the tags. Each test builds a bare origin and
a clone in `tmp_path`, lands versions as GitHub's merges do, and runs the script as a
producer would hold it: a copy with its settings filled in.

The rule that sets it apart from "the current version has a tag" is
`test_releases_landed_back_to_back_are_each_checked`: that shorter rule passes for as
long as every merge is itself a bump.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ASSET = (
    Path(__file__).resolve().parents[2]
    / "skills"
    / "vendoring-openapi-client"
    / "assets"
    / "sdk_tag.py"
)
VERSION_FILE = "clients/python/pyproject.toml"
FLOOR = "5.19.0"

#: A commit hook exports `GIT_DIR` and `GIT_INDEX_FILE`, which outrank `cwd` (#189).
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV["GIT_TERMINAL_PROMPT"] = "0"


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, check=True, text=True, capture_output=True, env=ENV
    )
    return result.stdout.strip()


def _pyproject(version: str) -> str:
    return f'[project]\nname = "some-client"\nversion = "{version}"\n'


@dataclass
class Producer:
    """A producer's clone, its origin, and its copy of the script."""

    work: Path
    origin: Path
    script: Path
    prefix: str = "v"

    def git(self, *args: str) -> str:
        return _git(self.work, *args)

    def configure(self, **settings: str) -> None:
        """Fill in the copy's settings, as the EDIT ME block asks."""
        lines = ASSET.read_text("utf-8").splitlines(keepends=True)
        for name, value in settings.items():
            at = [i for i, line in enumerate(lines) if line.startswith(f"{name} = ")]
            assert len(at) == 1, f"sdk_tag.py sets {name} on one line"
            lines[at[0]] = f'{name} = "{value}"\n'
        self.script.write_text("".join(lines), "utf-8")
        self.prefix = settings.get("TAG_PREFIX", "v")

    def commit(self, subject: str, files: dict[str, str]) -> str:
        for name, content in files.items():
            path = self.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, "utf-8")
            self.git("add", name)
        self.git("commit", "-q", "--no-verify", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def land(self, *commits: dict[str, str]) -> tuple[str, str]:
        """Merge a branch of `commits` with `--no-ff`: (its first commit, the merge)."""
        self.git("switch", "-q", "-c", "topic", "main")
        shas = [self.commit(f"topic {i}", files) for i, files in enumerate(commits)]
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "--no-verify", "-m", "Merge topic", "topic")
        self.git("branch", "-q", "-D", "topic")
        self.git("push", "-q", "origin", "main")
        return shas[0], self.git("rev-parse", "HEAD")

    def bump(self, version: str) -> tuple[str, str]:
        """Land a bump and then a fix to the client: (the bump, the merge)."""
        fix = {"clients/python/client.py": f"# fixed in {version}\n"}
        return self.land({VERSION_FILE: _pyproject(version)}, fix)

    def push_tag(self, version: str, commit: str, *flags: str) -> None:
        name = f"{self.prefix}{version}"
        self.git("tag", *flags, name, commit)
        self.git("push", "-q", "origin", f"refs/tags/{name}")

    def run(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.script), *args],
            cwd=cwd or self.work,
            text=True,
            capture_output=True,
            check=False,
            env=ENV,
        )

    def tags_on_origin(self) -> str:
        return self.git("ls-remote", "--tags", "origin")

    def tagged(self, version: str) -> str:
        return self.git("rev-parse", f"{self.prefix}{version}^{{commit}}")


@pytest.fixture
def producer(tmp_path: Path) -> Producer:
    """A clone on `main` with 5.18.0 pushed, one release below the floor."""
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(work))
    made = Producer(work, origin, tmp_path / "sdk_tag.py")
    for key, value in (("user.email", "t@example.invalid"), ("user.name", "Test")):
        made.git("config", key, value)
    made.git("switch", "-q", "-c", "main")
    made.commit("base", {VERSION_FILE: _pyproject("5.18.0")})
    made.git("push", "-q", "origin", "main")
    made.configure(FLOOR=FLOOR)
    return made


@pytest.mark.parametrize("prefix", ["v", "sdk-v"])
def test_the_tag_marks_the_merge_not_the_bump(producer: Producer, prefix: str) -> None:
    producer.configure(FLOOR=FLOOR, TAG_PREFIX=prefix)
    bump, merge = producer.bump(FLOOR)
    result = producer.run("tag", "--push")
    assert result.returncode == 0, result.stderr
    assert producer.tagged(FLOOR) == merge != bump
    assert f"{merge}\trefs/tags/{prefix}{FLOOR}^{{}}" in producer.tags_on_origin()
    assert producer.run("check", "origin/main").returncode == 0


def test_a_squash_merge_is_tagged_at_the_squash_commit(producer: Producer) -> None:
    squash = producer.commit("Release (#7)", {VERSION_FILE: _pyproject(FLOOR)})
    producer.git("push", "-q", "origin", "main")
    assert producer.run("tag", "--push").returncode == 0
    assert producer.tagged(FLOOR) == squash


def test_without_push_origin_is_untouched_and_the_push_is_printed(
    producer: Producer,
) -> None:
    producer.bump(FLOOR)
    result = producer.run("tag")
    assert result.returncode == 0, result.stderr
    assert producer.tags_on_origin() == ""
    assert f"git push origin refs/tags/v{FLOOR}" in result.stdout
    assert producer.run("tag", "--push").returncode == 0  # reuses the local tag
    assert f"refs/tags/v{FLOOR}" in producer.tags_on_origin()


def test_tagging_twice_changes_nothing(producer: Producer) -> None:
    producer.bump(FLOOR)
    producer.run("tag", "--push")
    before = producer.tags_on_origin()
    again = producer.run("tag", "--push")
    assert again.returncode == 0, again.stderr
    assert producer.tags_on_origin() == before


def test_tag_reads_origins_branch_not_the_local_one(producer: Producer) -> None:
    producer.git("switch", "-q", "-c", "unmerged")
    producer.commit("local only", {VERSION_FILE: _pyproject("5.20.0")})
    _, merge = producer.bump(FLOOR)
    producer.git("switch", "-q", "unmerged")
    assert producer.run("tag").returncode == 0
    assert producer.git("tag", "--list") == f"v{FLOOR}"
    assert producer.tagged(FLOOR) == merge


def test_releases_landed_back_to_back_are_each_checked(producer: Producer) -> None:
    producer.bump(FLOOR)
    producer.bump("5.20.0")
    _, last = producer.bump("5.21.0")
    producer.push_tag("5.21.0", last, "-a", "-m", "the current version alone")
    result = producer.run("check", "origin/main")
    assert result.returncode == 1
    assert f"v{FLOOR} is not on origin" in result.stderr
    assert "v5.20.0 is not on origin" in result.stderr
    assert producer.run("tag", "--push").returncode == 0
    assert producer.run("check", "origin/main").returncode == 0
    assert "v5.18.0" not in producer.tags_on_origin()  # below the floor


def test_the_bump_prs_base_is_green_and_the_next_prs_is_red(producer: Producer) -> None:
    producer.bump(FLOOR)
    producer.run("tag", "--push")
    base = producer.git("rev-parse", "origin/main")
    producer.bump("5.20.0")
    assert producer.run("check", base).returncode == 0
    red = producer.run("check", "origin/main")
    assert red.returncode == 1
    assert "sdk_tag.py tag --push" in red.stderr


def test_a_tag_on_the_wrong_commit_fails_and_is_never_moved(producer: Producer) -> None:
    bump, merge = producer.bump(FLOOR)
    producer.push_tag(FLOOR, bump, "-a", "-m", "the branch's commit")
    before = producer.tags_on_origin()
    checked = producer.run("check", "origin/main")
    assert checked.returncode == 1
    assert bump[:12] in checked.stderr
    assert merge[:12] in checked.stderr
    tagged = producer.run("tag", "--push")
    assert tagged.returncode == 1
    assert "never moved" in tagged.stderr
    assert producer.tags_on_origin() == before


def test_one_bad_tag_stops_every_push(producer: Producer) -> None:
    bump, _ = producer.bump(FLOOR)
    producer.push_tag(FLOOR, bump, "-a", "-m", "the branch's commit")
    producer.bump("5.20.0")
    assert producer.run("tag", "--push").returncode == 1
    assert "v5.20.0" not in producer.tags_on_origin()


def test_a_lightweight_tag_fails(producer: Producer) -> None:
    _, merge = producer.bump(FLOOR)
    producer.push_tag(FLOOR, merge)
    result = producer.run("check", "origin/main")
    assert result.returncode == 1
    assert "lightweight" in result.stderr


@pytest.mark.parametrize("flags", [("-a", "-m", "wrong commit"), ()])
def test_a_wrong_local_tag_is_not_pushed(
    producer: Producer, flags: tuple[str, ...]
) -> None:
    """An annotated tag on another commit, and a lightweight one on the right one."""
    bump, merge = producer.bump(FLOOR)
    producer.git("tag", *flags, f"v{FLOOR}", bump if flags else merge)
    result = producer.run("tag", "--push")
    assert result.returncode == 1
    assert "delete it and rerun" in result.stderr
    assert producer.tags_on_origin() == ""


def test_a_version_restored_by_a_revert_keeps_its_first_commit(
    producer: Producer,
) -> None:
    _, first = producer.bump(FLOOR)
    producer.bump("5.20.0")
    producer.land({VERSION_FILE: _pyproject(FLOOR)})
    assert producer.run("tag", "--push").returncode == 0
    assert producer.tagged(FLOOR) == first
    assert producer.run("check", "origin/main").returncode == 0


def test_a_shallow_clone_is_refused(producer: Producer, tmp_path: Path) -> None:
    """At its edge every commit looks like the one that set the version."""
    producer.bump(FLOOR)
    shallow = tmp_path / "shallow"
    origin = producer.origin.as_uri()
    _git(tmp_path, "clone", "-q", "--depth", "1", origin, str(shallow))
    result = producer.run("check", "origin/main", cwd=shallow)
    assert result.returncode == 2
    assert "shallow" in result.stderr


@pytest.mark.parametrize(
    ("settings", "named"),
    [
        ({}, "FLOOR is not set"),
        ({"FLOOR": "next"}, "'next' is not X.Y.Z"),
        ({"FLOOR": FLOOR, "VERSION_FILE": "client/pyproject.toml"}, "no [project]"),
    ],
    ids=["unfilled", "not a version", "mistyped path"],
)
def test_wrong_settings_never_pass_as_nothing_to_check(
    producer: Producer, settings: dict[str, str], named: str
) -> None:
    """Exit 2: a mistyped path finds no releases, which would be green for good."""
    producer.bump(FLOOR)
    producer.run("tag", "--push")
    producer.configure(**settings)
    result = producer.run("check", "origin/main")
    assert result.returncode == 2
    assert named in result.stderr


@pytest.mark.parametrize(
    "content",
    [_pyproject("5.20.0rc1"), "[project\nversion = 5.20.0\n"],
    ids=["not X.Y.Z", "malformed toml"],
)
def test_an_unreadable_version_is_exit_2(producer: Producer, content: str) -> None:
    """Exit 1 means untagged; a version the script can't read is not that."""
    _, merge = producer.land({VERSION_FILE: content})
    result = producer.run("check", "origin/main")
    assert result.returncode == 2
    assert merge[:12] in result.stderr or "origin/main" in result.stderr
    assert "Traceback" not in result.stderr


def test_an_unknown_ref_is_exit_2(producer: Producer) -> None:
    result = producer.run("check", "0" * 40)
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_check_from_a_subdirectory_still_finds_the_releases(producer: Producer) -> None:
    """CR 6019: a path is read from the current directory unless it is anchored."""
    producer.bump(FLOOR)
    result = producer.run("check", "origin/main", cwd=producer.work / "clients")
    assert result.returncode == 1
    assert f"v{FLOOR} is not on origin" in result.stderr


def test_the_pr_that_adds_the_client_is_green(producer: Producer) -> None:
    """CR 6020: its base has no version file yet, which is no mistyped path."""
    producer.git("rm", "-q", VERSION_FILE)
    producer.git("commit", "-q", "--no-verify", "-m", "an app with no client")
    base = producer.git("rev-parse", "HEAD")
    producer.commit("add the client", {VERSION_FILE: _pyproject(FLOOR)})
    result = producer.run("check", base)
    assert result.returncode == 0, result.stderr
    assert "no releases yet" in result.stdout


@pytest.mark.parametrize(
    "content",
    [_pyproject("5.18.1rc1"), "[project\n"],
    ids=["not X.Y.Z", "malformed toml"],
)
def test_an_unreadable_version_below_the_floor_is_ignored(
    producer: Producer, content: str
) -> None:
    """CR 6022: or a repo with one in its past could never adopt the check."""
    producer.land({VERSION_FILE: content})
    producer.land({VERSION_FILE: _pyproject("5.18.2")})
    producer.bump(FLOOR)
    assert producer.run("tag", "--push").returncode == 0
    result = producer.run("check", "origin/main")
    assert result.returncode == 0, result.stderr
    assert "1 release(s)" in result.stdout


def test_an_unreadable_version_between_releases_is_an_error(producer: Producer) -> None:
    """Above the floor it may be a release nobody can check."""
    producer.bump(FLOOR)
    producer.land({VERSION_FILE: _pyproject("5.20.0rc1")})
    producer.bump("5.20.0")
    result = producer.run("check", "origin/main")
    assert result.returncode == 2
    assert "5.20.0rc1" in result.stderr


def test_a_missing_git_is_exit_2(producer: Producer, tmp_path: Path) -> None:
    """CR 6024: a traceback exits 1, which means a release is untagged."""
    result = subprocess.run(
        [sys.executable, str(producer.script), "check", "HEAD"],
        cwd=producer.work,
        text=True,
        capture_output=True,
        check=False,
        env={"PATH": str(tmp_path)},
    )
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
