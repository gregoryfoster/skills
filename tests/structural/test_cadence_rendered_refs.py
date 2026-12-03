"""The rendered cadence workflow names this repo in every issue ref (#743).

`install-cadence.sh` writes `.github/workflows/context-cadence.yml` into an
adopting repo, and that file is read where it is installed. A bare `#N` in a
repo's own file means that repo's issue, so a comment citing this repo's #163
sent a reader in CannObserv/processor to an open, unrelated DNS issue. A YAML
comment never links, so nothing marks the ref as foreign, and the file is
generated, so the adopter cannot fix it: the next re-render puts it back.

Each ref is written `gregoryfoster/skills#N` and each review number
`skills CR NNNN`. The refs stay, because they are the only route from a comment
to its reasoning. The slug is a literal, not read from any checkout: the numbers
belong to this tracker, which a fork inherits the history of but not the issues.

These tests run against the render itself, in both merge modes, so a later fix
that adds a bare or misnamed ref to the template fails here rather than in an
adopter.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.test_cadence_merge_mode import _env, _init, _install
from tests.utils.skill_loader import SKILLS_DIR

UPSTREAM = "gregoryfoster/skills"
CRON = ("--cron", "0 15 * * 1")
ADOPTER = "https://github.com/CannObserv/processor.git"
FORK = "git@github.com:someone/skills-fork.git"
MODES = ("direct", "pr")
# A `#N` not prefixed by owner/repo: the issue's own pattern.
BARE_REF = re.compile(r"(^|[^A-Za-z0-9/_.-])#[0-9]+")
# Any prefix a `#N` carries, so a partial or wrong slug (`skills#683`,
# `someone/fork#683`) is caught as well as a bare one (CR 3814). A runtime
# `PR #$N` names the adopter's own PR, and has no digit after the `#`.
ANY_REF = re.compile(r"([A-Za-z0-9/_.-]*)#[0-9]+")
# A review number in any spelling (`CR 2565`, `CR2565`, `CRs 2564-2575`) not
# preceded by `skills ` on the same line.
BARE_CR = re.compile(r"(?<!skills )\bCRs?\W*[0-9]")


def _render(tmp_path: Path, mode: str, origin: str = ADOPTER) -> str:
    repo = _init(tmp_path / mode, origin)
    r = _install(repo, "--print", *CRON, "--merge-mode", mode)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.mark.parametrize("mode", MODES)
def test_no_bare_issue_ref_reaches_the_render(tmp_path, mode):
    out = _render(tmp_path, mode)
    bare = [ln.strip() for ln in out.splitlines() if BARE_REF.search(ln)]
    assert not bare, (
        f"{len(bare)} line(s) of the {mode} render cite an issue as a bare #N, "
        f"which the adopting repo reads as its own; write {UPSTREAM}#N:\n"
        + "\n".join(bare)
    )


@pytest.mark.parametrize("mode", MODES)
def test_every_issue_ref_names_this_repo(tmp_path, mode):
    out = _render(tmp_path, mode)
    wrong = [
        ln.strip()
        for ln in out.splitlines()
        if any(m.group(1) != UPSTREAM for m in ANY_REF.finditer(ln))
    ]
    assert not wrong, (
        f"{len(wrong)} line(s) of the {mode} render cite an issue under a "
        f"prefix other than {UPSTREAM}:\n" + "\n".join(wrong)
    )


@pytest.mark.parametrize("mode", MODES)
def test_no_bare_review_number_reaches_the_render(tmp_path, mode):
    out = _render(tmp_path, mode)
    bare = [ln.strip() for ln in out.splitlines() if BARE_CR.search(ln)]
    assert not bare, (
        f"{len(bare)} line(s) of the {mode} render carry a bare CR number; "
        "write `skills CR NNNN`:\n" + "\n".join(bare)
    )


def test_the_refs_are_kept_not_dropped(tmp_path):
    """The four that collided in processor (#743's table) still lead upstream,
    and the pr render's review numbers are still there, named."""
    out = _render(tmp_path, "pr")
    for n in (118, 123, 145, 163):
        assert f"({UPSTREAM}#{n})" in out, f"the render lost its ref to #{n}"
    assert len(re.findall(r"\bskills CR [0-9]+", out)) >= 6


@pytest.mark.parametrize("mode", MODES)
def test_the_slug_is_not_read_from_the_adopters_origin(tmp_path, mode):
    ours = _render(tmp_path / "a", mode)
    other = _render(tmp_path / "b", mode, FORK)
    assert ours == other


def test_the_slug_is_not_read_from_the_vendored_checkout(tmp_path):
    """A fork vendored in place of this repo renders the same refs: the skill
    copied into a checkout whose origin is a fork, run from there (CR 3815)."""
    vendored = _init(tmp_path / "skills-fork", FORK)
    shutil.copytree(
        SKILLS_DIR / "curating-context", vendored / "skills" / "curating-context"
    )
    script = vendored / "skills" / "curating-context" / "scripts" / "install-cadence.sh"
    repo = _init(tmp_path / "adopter", ADOPTER)
    r = subprocess.run(
        ["bash", str(script), "--print", *CRON, "--merge-mode", "pr"],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=60,
        env=_env(),
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout == _render(tmp_path / "ours", "pr")
