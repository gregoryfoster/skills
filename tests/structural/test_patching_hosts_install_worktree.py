"""patching-hosts: neither installer pins a unit into a linked worktree (#829).

`install-due.sh` and `install-report.sh` write units whose `ExecStart=` keeps
the script's own resolved path and the knob's. Run from a linked worktree,
the units point into it, and they break once it's removed: the check goes
silent until co-status's grace, and the report until a host reads stale.

What this file pins:

- both refuse, writing nothing, when the script or the knob is in a linked
  worktree, and name it and the main checkout;
- the skill vendored as a submodule of a linked worktree counts. There,
  `git rev-parse --git-dir` equals `--git-common-dir`, so every enclosing
  checkout is read, not the innermost;
- a main checkout, a submodule of one and a tree outside git install;
- a worktree of a bare repo installs: there's no main checkout to run from.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env

REL = Path("skills/patching-hosts")
KNOB = (
    "posture scheduled\nwindow Mon 23:00-05:00\n[host web-1]\n"
    "patch-due 01ARZ3NDEKTSV4RRFFQ69G5FAV\n"
    "report web-1 http://inventory.example:8000 /etc/patching-hosts/inventory-key\n"
)
SCRIPTS = ["install-due.sh", "install-report.sh"]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "-c", "user.name=t"]
        + ["-c", "user.email=t@example.invalid", *args],
        cwd=cwd,
        env=clean_env(),
        check=True,
        capture_output=True,
    )


def _skill_repo(at: Path) -> Path:
    """A repo holding the skill, as this one does."""
    for sub in ("scripts", "assets"):
        shutil.copytree(SKILL / sub, at / REL / sub)
    _git(at, "init", "-q", ".")
    _git(at, "add", "-A")
    _git(at, "commit", "-qm", "skill")
    return at


@pytest.fixture(scope="module")
def tree(tmp_path_factory) -> Path:
    """host/, a repo with a knob and the skill as a submodule; wt/, a linked
    worktree of it, its submodule checked out; bare-wt/, a worktree of a bare
    clone."""
    top = tmp_path_factory.mktemp("wt")
    _skill_repo(top / "skill")
    host = top / "host"
    (host / ".skills").mkdir(parents=True)
    (host / ".skills" / "patching-hosts").write_text(KNOB)
    _git(host, "init", "-q", ".")
    _git(host, "submodule", "add", "-q", str(top / "skill"), "vendor")
    _git(host, "add", "-A")
    _git(host, "commit", "-qm", "host")
    _git(host, "worktree", "add", "-q", str(top / "wt"))
    _git(top / "wt", "submodule", "update", "-q", "--init")
    _git(top, "clone", "-q", "--bare", str(top / "skill"), "bare.git")
    _git(top / "bare.git", "worktree", "add", "-q", str(top / "bare-wt"))
    return top


def _run(script: Path, knob: Path, root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(script), "--host", "web-1", "--config", str(knob)]
        + ["--root", str(root)],
        capture_output=True,
        text=True,
        env=clean_env(),
        cwd=root.parent,
    )


@pytest.mark.parametrize("name", SCRIPTS)
@pytest.mark.parametrize(
    "script_in, knob_in",
    [("wt", "wt"), ("wt", "host"), ("host", "wt")],
    ids=["both", "script", "knob"],
)
def test_a_linked_worktree_is_refused_and_named(
    tree, tmp_path, name, script_in, knob_in
):
    r = _run(
        tree / script_in / "vendor" / REL / "scripts" / name,
        tree / knob_in / ".skills" / "patching-hosts",
        tmp_path / "root",
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "linked worktree" in r.stderr
    assert str((tree / "wt").resolve()) in r.stderr
    assert str((tree / "host").resolve()) in r.stderr
    assert not (tmp_path / "root").exists()


@pytest.mark.parametrize("name", SCRIPTS)
@pytest.mark.parametrize(
    "script", ["host/vendor", "skill", "bare-wt"], ids=["submodule", "main", "bare"]
)
def test_any_other_checkout_installs(tree, tmp_path, name, script):
    r = _run(
        tree / script / REL / "scripts" / name,
        tree / "host" / ".skills" / "patching-hosts",
        tmp_path / "root",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "worktree" not in r.stderr


@pytest.mark.parametrize("name", SCRIPTS)
def test_help_says_so(name):
    out = subprocess.run(
        ["bash", str(SKILL / "scripts" / name), "--help"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "linked worktree" in out
