"""The rendered cadence workflow names this repo in every issue ref (#743).

`install-cadence.sh` writes `.github/workflows/context-cadence.yml` into an
adopting repo, and that file is read where it is installed. A bare `#N` in a
repo's own file means that repo's issue, so a comment citing this repo's #163
sent a reader in CannObserv/processor to an open, unrelated DNS issue. A YAML
comment never links, so nothing marks the ref as foreign, and the file is
generated, so the adopter cannot fix it: the next re-render puts it back.

Each ref is written `gregoryfoster/skills#N` and each review number
`skills CR NNNN`. The refs stay, because they are the only route from a comment
to its reasoning. The slug is a literal, not read from the checkout: the numbers
belong to this tracker, which a fork inherits the history of but not the issues.

These tests run against the render itself, in both merge modes, so a later fix
that adds a bare ref to the template fails here rather than in an adopter.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.utils.skill_loader import SKILLS_DIR

INSTALL_CADENCE = SKILLS_DIR / "curating-context" / "scripts" / "install-cadence.sh"
UPSTREAM = "gregoryfoster/skills"
CRON = ("--cron", "0 15 * * 1")
# A `#N` not prefixed by owner/repo: the issue's own pattern.
BARE_REF = re.compile(r"(^|[^A-Za-z0-9/_.-])#[0-9]+")
BARE_CR = re.compile(r"(?<!skills )\bCR [0-9]+")
MODES = ("direct", "pr")


def _env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    return env


def _render(tmp_path: Path, mode: str, origin: str) -> str:
    repo = tmp_path / mode
    repo.mkdir(parents=True)
    for args in (
        ["init", "-q", "-b", "main"],
        ["remote", "add", "origin", origin],
    ):
        r = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            env=_env(),
        )
        assert r.returncode == 0, r.stderr
    r = subprocess.run(
        ["bash", str(INSTALL_CADENCE), "--print", *CRON, "--merge-mode", mode],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=_env(),
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


ADOPTER = "https://github.com/CannObserv/processor.git"


@pytest.mark.parametrize("mode", MODES)
def test_no_bare_issue_ref_reaches_the_render(tmp_path, mode):
    out = _render(tmp_path, mode, ADOPTER)
    bare = [ln.strip() for ln in out.splitlines() if BARE_REF.search(ln)]
    assert not bare, (
        f"{len(bare)} line(s) of the {mode} render cite an issue as a bare #N, "
        f"which the adopting repo reads as its own; write {UPSTREAM}#N:\n"
        + "\n".join(bare)
    )


@pytest.mark.parametrize("mode", MODES)
def test_no_bare_review_number_reaches_the_render(tmp_path, mode):
    out = _render(tmp_path, mode, ADOPTER)
    bare = [ln.strip() for ln in out.splitlines() if BARE_CR.search(ln)]
    assert not bare, (
        f"{len(bare)} line(s) of the {mode} render carry a bare CR number; "
        "write `skills CR NNNN`:\n" + "\n".join(bare)
    )


def test_the_refs_are_kept_not_dropped(tmp_path):
    """The four that collided in processor (#743's table) still lead upstream,
    and the pr render's review numbers are still there, named."""
    out = _render(tmp_path, "pr", ADOPTER)
    for n in (118, 123, 145, 163):
        assert f"({UPSTREAM}#{n})" in out, f"the render lost its ref to #{n}"
    assert len(re.findall(r"\bskills CR [0-9]+", out)) >= 6


@pytest.mark.parametrize("mode", MODES)
def test_the_slug_is_not_read_from_the_checkout(tmp_path, mode):
    """A fork renders the same refs: the issues live in this tracker."""
    ours = _render(tmp_path / "a", mode, ADOPTER)
    fork = _render(tmp_path / "b", mode, "git@github.com:someone/skills-fork.git")
    assert ours == fork
