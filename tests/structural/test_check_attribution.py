"""shipping-work's check-attribution.sh: after the push, does GitHub link the
commit to an account (#759)?

A throwaway identity replaced a workstation's own in `~/.gitconfig`, and a
month of commits went unattributed. gh stayed logged in as the right
account, so nothing looked wrong. GitHub's commit API answers
`"author": null` for an email it links to no account, and one call after
the push says so.

What this file pins:

- **Linked is 0, unlinked is 1, not checked is 2.** 1 names the unlinked
  role and its identity, and shows where git's own identity is set
  (`git config --show-origin`), so the fix is one read away.
- **Never a pass it didn't read.** gh missing, gh refusing (its stderr shown
  as it is), an answer that isn't two true/false words, an origin that names
  no repository, and a missing library are each exit 2.
- **The repository is origin's**, read through `_attest-gate.sh`'s parser,
  so an ssh alias resolves as it does for the attestation.

No network: `gh` and `ssh` are fakes that record their arguments.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.test_attest_local_gate import _path_without_gh
from tests.utils.skill_loader import SKILLS_DIR

SCRIPTS = SKILLS_DIR / "shipping-work" / "scripts"
SCRIPT = SCRIPTS / "check-attribution.sh"
GITHUB_URL = "https://github.com/acme/widgets.git"

FAKE_GH = """\
#!/usr/bin/env bash
{ printf 'gh'; for a in "$@"; do printf '\\t%s' "$a"; done; printf '\\n'; } >>"${CALLS:?}"
[ -z "${GH_STDERR:-}" ] || echo "$GH_STDERR" >&2
[ "${GH_EXIT:-0}" = 0 ] || exit "$GH_EXIT"
echo "${GH_LINKED:-true true}"
"""

FAKE_SSH = """\
#!/usr/bin/env bash
host=""
for a in "$@"; do host=$a; done
case "$host" in
  github-acme) echo "hostname github.com" ;;
  *) echo "hostname $host" ;;
esac
"""


def _env(**extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "GH_HOST", "EMAIL"):
        env.pop(name, None)
    env.update(extra)
    return env


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_env(),
    ).stdout.strip()


class World:
    def __init__(self, root: Path, url: str = GITHUB_URL):
        self.root = root
        self.repo = root / "repo"
        self.bindir = root / "bin"
        self.calls = root / "calls.log"
        self.repo.mkdir(parents=True)
        self.bindir.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.name", "t")
        _git(self.repo, "config", "user.email", "t@e.x")
        _git(self.repo, "remote", "add", "origin", url)
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "one")
        for name, text in (("gh", FAKE_GH), ("ssh", FAKE_SSH)):
            (self.bindir / name).write_text(text)
            (self.bindir / name).chmod(0o755)

    @property
    def head(self) -> str:
        return _git(self.repo, "rev-parse", "HEAD")

    def gh_calls(self) -> list[list[str]]:
        if not self.calls.exists():
            return []
        return [line.split("\t") for line in self.calls.read_text().splitlines()]

    def run(
        self, *args: str, script: Path = SCRIPT, path: str | None = None, **env: str
    ) -> subprocess.CompletedProcess:
        base = _env(CALLS=str(self.calls), **env)
        base["PATH"] = path or f"{self.bindir}:{base.get('PATH', '/usr/bin:/bin')}"
        return subprocess.run(
            ["bash", str(script), *args],
            cwd=self.repo,
            capture_output=True,
            text=True,
            env=base,
            timeout=60,
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path / "w")


class TestTheVerdict:
    def test_linked_is_0_and_asks_origins_repo_for_this_commit(self, world):
        result = world.run()
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout == (
            f"Attribution: GitHub links {world.head}'s author and committer "
            "to an account (github.com/acme/widgets).\n"
        )
        [call] = world.gh_calls()
        assert call[1:4] == ["api", "--hostname", "github.com"]
        assert call[4] == f"repos/acme/widgets/commits/{world.head}"

    @pytest.mark.parametrize(
        "linked, named",
        [
            ("false true", "author t <t@e.x>"),
            ("true false", "committer t <t@e.x>"),
            ("false false", "author t <t@e.x>, committer t <t@e.x>"),
        ],
        ids=["author", "committer", "both"],
    )
    def test_unlinked_is_1_and_names_the_role_and_identity(self, world, linked, named):
        result = world.run(GH_LINKED=linked)
        assert result.returncode == 1, result.stdout + result.stderr
        assert result.stdout == (
            f"Attribution: NOT linked on {world.head} ({named}); "
            "the reason is on stderr.\n"
        )
        assert "NOT ATTRIBUTED" in result.stderr
        assert f"  {named}.\n" in result.stderr

    def test_it_shows_where_gits_identity_is_set(self, world):
        """git names the local config by its relative path."""
        result = world.run(GH_LINKED="false true")
        assert "    user.name  file:.git/config\tt\n" in result.stderr, result.stderr
        assert "    user.email  file:.git/config\tt@e.x\n" in result.stderr

    def test_an_unset_identity_says_unset(self, world):
        _git(world.repo, "config", "--unset", "user.name")
        result = world.run(
            GH_LINKED="false true",
            HOME=str(world.root),
            XDG_CONFIG_HOME=str(world.root),
        )
        assert result.returncode == 1, result.stderr
        assert "    user.name  (unset)\n" in result.stderr

    def test_an_identity_from_the_environment_is_named(self, world):
        result = world.run(GH_LINKED="false true", GIT_AUTHOR_EMAIL="t@e.x")
        assert "GIT_AUTHOR_EMAIL is set in the environment" in result.stderr

    def test_another_commit_can_be_named(self, world):
        first = world.head
        _git(world.repo, "commit", "-q", "--allow-empty", "-m", "two")
        result = world.run("HEAD~1")
        assert result.returncode == 0, result.stderr
        assert world.gh_calls()[0][4].endswith(f"/commits/{first}")


class TestNeverAPassItDidNotRead:
    def test_ghs_refusal_is_2_with_its_own_message(self, world):
        result = world.run(
            GH_EXIT="1", GH_STDERR="gh: No commit found for SHA (HTTP 422)"
        )
        assert result.returncode == 2
        assert "gh: No commit found for SHA (HTTP 422)" in result.stderr
        assert "Attribution: NOT checked: gh could not read" in result.stderr
        assert result.stdout == (
            "Attribution: NOT checked on HEAD; the reason is on stderr.\n"
        ), "CR 4157: Step 7 reports the stdout line"

    def test_an_answer_that_is_not_two_words_is_2(self, world):
        result = world.run(GH_LINKED="null")
        assert result.returncode == 2
        assert "not two true/false words" in result.stderr

    @pytest.mark.parametrize("farm", [False, True], ids=["system", "farm"])
    def test_no_gh_on_path_is_2(self, world, tmp_path, farm):
        result = world.run(path=_path_without_gh(tmp_path, farm))
        assert result.returncode == 2, result.stdout + result.stderr
        assert "gh is not on PATH" in result.stderr

    def test_an_origin_that_names_no_repository_is_2_with_no_gh_call(self, tmp_path):
        w = World(tmp_path / "w", url=str(tmp_path / "remote.git"))
        result = w.run()
        assert result.returncode == 2
        assert "can't be read as a repository" in result.stderr
        assert w.gh_calls() == []

    def test_no_such_commit_is_2(self, world):
        result = world.run("nope")
        assert result.returncode == 2
        assert result.stdout == (
            "Attribution: NOT checked on nope; the reason is on stderr.\n"
        )
        assert "'nope' names no commit here" in result.stderr

    def test_a_missing_library_is_2(self, world, tmp_path):
        alone = tmp_path / "alone"
        alone.mkdir()
        shutil.copy(SCRIPT, alone / SCRIPT.name)
        result = world.run(script=alone / SCRIPT.name)
        assert result.returncode == 2
        assert "_attest-gate.sh is not beside" in result.stderr
        assert result.stdout.startswith("Attribution: NOT checked on HEAD;")
        assert world.gh_calls() == []


class TestTheRepository:
    def test_a_per_file_symlink_finds_the_library_at_its_target(self, world, tmp_path):
        links = tmp_path / "links"
        links.mkdir()
        (links / SCRIPT.name).symlink_to(SCRIPT)
        result = world.run(script=links / SCRIPT.name)
        assert result.returncode == 0, result.stderr

    def test_an_ssh_alias_resolves_as_the_attestation_does(self, tmp_path):
        w = World(tmp_path / "w", url="git@github-acme:acme/widgets.git")
        result = w.run()
        assert result.returncode == 0, result.stderr
        assert w.gh_calls()[0][3:5] == [
            "github.com",
            f"repos/acme/widgets/commits/{w.head}",
        ]

    def test_the_push_url_wins(self, world):
        _git(
            world.repo,
            "remote",
            "set-url",
            "--push",
            "origin",
            "https://github.com/acme/fork.git",
        )
        result = world.run()
        assert result.returncode == 0, result.stderr
        assert world.gh_calls()[0][4].startswith("repos/acme/fork/")


def test_help_exits_0_and_names_the_codes():
    result = subprocess.run(
        ["bash", str(SCRIPT), "--help"], capture_output=True, text=True
    )
    assert result.returncode == 0
    for code in ("0  both", "1  one or both", "2  not checked"):
        assert code in result.stdout
