"""Behavioral tests for destroying a worktree that holds submodules (#763).

git refuses to remove ANY worktree with checked-out submodules, clean or
dirty, before it looks at dirtiness (`fatal: working trees containing
submodules cannot be moved or removed`, git 2.54). So every destroy of such a
worktree stopped and asked for `--force`, which also skips git's dirty check.
Under merge on green (#760) that stopped every ship at its last step.

`worktree-destroy.sh` now checks the worktree itself and forces only when the
check passes: nothing in `git status --ignore-submodules=none`, no submodule
commit that no remote-tracking ref reaches, no submodule stash. The last two
live only in `<common>/worktrees/<wt>/modules/<sub>`, which `--force` deletes,
and a status check cannot see either.

Each case builds a real superproject with a local submodule, a linked
worktree on a branch merged into main (so the Iron Law passes), and the
submodule initialized inside it, as `.skills/doctor.sh` leaves it.

No API calls. Self-contained: each test gets a fresh tmp repo.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parent.parent.parent
    / "skills"
    / "using-git-worktrees"
    / "scripts"
    / "worktree-destroy.sh"
)

# Local-path submodules need this since git 2.38.1 (CVE-2022-39253).
FILE_OK = ("-c", "protocol.file.allow=always")


def _clean_env() -> dict:
    """Env without inherited GIT_* vars (docs/STYLE.md, #189, #725).

    A commit hook exports GIT_INDEX_FILE (and GIT_DIR from a linked
    worktree), which outrank `git -C` and cwd, so a fixture would otherwise
    write to the real repo. The identity is set after the scrub.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="test",
        GIT_AUTHOR_EMAIL="test@example.com",
        GIT_COMMITTER_NAME="test",
        GIT_COMMITTER_EMAIL="test@example.com",
    )
    return env


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env=_clean_env(),
    ).stdout


def _destroy(repo: Path, *args: str) -> subprocess.CompletedProcess:
    env = _clean_env()
    env["WORKTREE_ROOT"] = str(repo / ".worktrees")
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(repo),
        env=env,
    )


def _show(result: subprocess.CompletedProcess) -> str:
    return (
        f"exit {result.returncode}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )


@pytest.fixture
def layout(tmp_path: Path) -> dict:
    """A superproject on main with submodule `sub`, and a linked worktree.

    subsrc                     — the submodule's upstream (origin)
    repo                       — main: README + submodule `sub`
    repo/.worktrees/feature    — branch `feature` at main (merged), with
                                 `sub` initialized, so its git dir is
                                 repo/.git/worktrees/feature/modules/sub
    """
    subsrc = tmp_path / "subsrc"
    subsrc.mkdir()
    _git(subsrc, "init", "-q", "-b", "main")
    (subsrc / "lib.txt").write_text("lib\n")
    _git(subsrc, "add", "lib.txt")
    _git(subsrc, "commit", "-qm", "lib")

    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("initial\n")
    (repo / ".gitignore").write_text(".worktrees/\n")
    _git(repo, "add", "README.md", ".gitignore")
    _git(repo, "commit", "-qm", "initial")
    _git(repo, *FILE_OK, "submodule", "add", "-q", str(subsrc), "sub")
    _git(repo, "commit", "-qm", "add sub")
    _git(repo, "branch", "feature")

    wt = repo / ".worktrees" / "feature"
    _git(repo, "worktree", "add", "-q", str(wt), "feature")
    _git(wt, *FILE_OK, "submodule", "update", "--init", "-q")
    assert (wt / "sub" / "lib.txt").is_file()
    return {"repo": repo, "wt": wt, "sub": wt / "sub", "subsrc": subsrc}


def _commit_in_sub(sub: Path, name: str = "local.txt") -> str:
    (sub / name).write_text("local\n")
    _git(sub, "add", name)
    _git(sub, "commit", "-qm", "local only")
    return _git(sub, "rev-parse", "--short", "HEAD").strip()


def _assert_refused(
    layout: dict, result: subprocess.CompletedProcess, *names: str
) -> None:
    assert result.returncode == 2, _show(result)
    assert layout["wt"].is_dir(), "a refused destroy must leave the worktree in place"
    for name in names:
        assert name in result.stderr, f"the refusal must name {name!r}\n{_show(result)}"
    assert "--force" in result.stderr, (
        f"the refusal keeps the --force hint\n{_show(result)}"
    )


class TestCleanWorktreeIsRemoved:
    def test_clean_worktree_with_submodules_is_removed_without_force(self, layout):
        result = _destroy(layout["repo"], "feature")
        assert result.returncode == 0, _show(result)
        assert not layout["wt"].exists()
        assert "feature" not in _git(layout["repo"], "worktree", "list")

    def test_superproject_stash_on_the_branch_warns_and_removes(self, layout):
        """A stash lives in the shared refs/stash, so the removal loses nothing.

        It is named, not refused: a refusal here would make --force, which
        skips every check that does protect work, the routine way out.
        """
        (layout["wt"] / "README.md").write_text("stashed\n")
        _git(layout["wt"], "stash", "push", "-q", "-m", "keep me")
        result = _destroy(layout["repo"], "feature")
        assert result.returncode == 0, _show(result)
        assert not layout["wt"].exists()
        assert "stash@{0}" in result.stderr, _show(result)
        assert "keep me" in _git(layout["repo"], "stash", "list")


class TestDirtyWorktreeIsRefused:
    def test_dirty_superproject_file(self, layout):
        (layout["wt"] / "README.md").write_text("edited\n")
        _assert_refused(layout, _destroy(layout["repo"], "feature"), "README.md")

    def test_untracked_file_in_superproject(self, layout):
        (layout["wt"] / "new.txt").write_text("new\n")
        _assert_refused(layout, _destroy(layout["repo"], "feature"), "new.txt")

    def test_untracked_file_inside_submodule(self, layout):
        (layout["sub"] / "scratch.txt").write_text("x\n")
        _assert_refused(layout, _destroy(layout["repo"], "feature"), "scratch.txt")
        assert (layout["sub"] / "scratch.txt").is_file()

    def test_moved_submodule_pointer(self, layout):
        """A new submodule commit the superproject has not recorded."""
        short = _commit_in_sub(layout["sub"])
        _assert_refused(layout, _destroy(layout["repo"], "feature"), "M sub", short)

    def test_local_only_submodule_commit_already_pinned(self, layout):
        """Status is clean, yet --force would delete the only copy of the pin.

        The superproject commits the pointer and main takes it, so the Iron
        Law passes and `git status --ignore-submodules=none` prints nothing.
        The commit lives only in repo/.git/worktrees/feature/modules/sub.
        """
        short = _commit_in_sub(layout["sub"])
        _git(layout["wt"], "add", "sub")
        _git(layout["wt"], "commit", "-qm", "bump sub")
        _git(layout["repo"], "merge", "-q", "--ff-only", "feature")
        assert (
            _git(layout["wt"], "status", "--porcelain", "--ignore-submodules=none")
            == ""
        )
        result = _destroy(layout["repo"], "feature")
        _assert_refused(layout, result, short, "remote")

    def test_submodule_stash_entry(self, layout):
        (layout["sub"] / "lib.txt").write_text("stashed\n")
        _git(layout["sub"], "stash", "push", "-q", "-m", "sub work")
        assert (
            _git(layout["wt"], "status", "--porcelain", "--ignore-submodules=none")
            == ""
        )
        _assert_refused(layout, _destroy(layout["repo"], "feature"), "stash")


class TestNestedAndUncheckable:
    def test_untracked_file_inside_a_nested_submodule(self, tmp_path):
        """The check walks submodules recursively, as --force deletes them."""
        inner = tmp_path / "inner"
        inner.mkdir()
        _git(inner, "init", "-q", "-b", "main")
        (inner / "inner.txt").write_text("inner\n")
        _git(inner, "add", "inner.txt")
        _git(inner, "commit", "-qm", "inner")
        outer = tmp_path / "outer"
        outer.mkdir()
        _git(outer, "init", "-q", "-b", "main")
        _git(outer, *FILE_OK, "submodule", "add", "-q", str(inner), "nested")
        _git(outer, "commit", "-qm", "nested")
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text(".worktrees/\n")
        _git(repo, "add", ".gitignore")
        _git(repo, "commit", "-qm", "initial")
        _git(repo, *FILE_OK, "submodule", "add", "-q", str(outer), "sub")
        _git(repo, "commit", "-qm", "add sub")
        _git(repo, "branch", "feature")
        wt = repo / ".worktrees" / "feature"
        _git(repo, "worktree", "add", "-q", str(wt), "feature")
        _git(wt, *FILE_OK, "submodule", "update", "--init", "--recursive", "-q")
        (wt / "sub" / "nested" / "deep.txt").write_text("x\n")
        layout = {"wt": wt}
        result = _destroy(repo, "feature")
        _assert_refused(layout, result, "sub/nested", "deep.txt")

    def test_modules_dir_with_nothing_checked_out_is_left_to_git(self, layout):
        """A deinit leaves the submodule's git dir: git still refuses, and
        there is no checkout to verify, so the script does not force it."""
        _git(layout["wt"], "submodule", "deinit", "-q", "-f", "sub")
        dry = _destroy(layout["repo"], "feature", "--dry-run")
        assert dry.returncode == 2, _show(dry)
        assert "none is checked out" in dry.stdout, _show(dry)
        result = _destroy(layout["repo"], "feature")
        _assert_refused(layout, result, "could not verify")


class TestDryRun:
    def test_clean_predicts_forced_removal(self, layout):
        result = _destroy(layout["repo"], "feature", "--dry-run")
        assert result.returncode == 0, _show(result)
        assert "verified clean" in result.stdout, _show(result)
        assert "git worktree remove --force" in result.stdout, _show(result)
        assert layout["wt"].is_dir()

    def test_dirty_predicts_the_refusal(self, layout):
        (layout["sub"] / "scratch.txt").write_text("x\n")
        result = _destroy(layout["repo"], "feature", "--dry-run")
        assert result.returncode == 2, _show(result)
        assert "WOULD REFUSE" in result.stdout, _show(result)
        assert layout["wt"].is_dir()


class TestRefusalComesFirst:
    def test_refusal_leaves_processes_alone(self, layout):
        """The check runs before the kills: a refused destroy kills nothing.

        The process carries the worktree path in its argv, so the
        straggler kill (pgrep -f <path>) would reach it.
        """
        (layout["wt"] / "README.md").write_text("edited\n")
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", str(layout["wt"])]
        )
        try:
            time.sleep(0.2)
            result = _destroy(layout["repo"], "feature")
            assert result.returncode == 2, _show(result)
            assert proc.poll() is None, (
                "the refused destroy killed a process referencing the worktree\n"
                + _show(result)
            )
            assert "Killing processes" not in result.stdout, _show(result)
        finally:
            proc.kill()
            proc.wait()


class TestForceKeepsItsMeaning:
    def test_force_removes_a_dirty_worktree(self, layout):
        """--force bypasses everything, as before. Green at the base: a guard."""
        (layout["sub"] / "scratch.txt").write_text("x\n")
        (layout["wt"] / "README.md").write_text("edited\n")
        result = _destroy(layout["repo"], "feature", "--force")
        assert result.returncode == 0, _show(result)
        assert not layout["wt"].exists()


class TestACommitThePrimaryHoldsSurvives:
    """CR 4167: a pin no remote-tracking ref reaches isn't lost when the
    primary's own copy of the submodule holds it: --force deletes only the
    worktree's copy."""

    def test_a_pin_to_a_deleted_upstream_branch_is_removed(self, tmp_path):
        subsrc = tmp_path / "subsrc"
        subsrc.mkdir()
        _git(subsrc, "init", "-q", "-b", "main")
        _git(subsrc, "config", "uploadpack.allowAnySHA1InWant", "true")
        (subsrc / "lib.txt").write_text("lib\n")
        _git(subsrc, "add", "lib.txt")
        _git(subsrc, "commit", "-qm", "lib")
        _git(subsrc, "switch", "-q", "-c", "topic")
        (subsrc / "topic.txt").write_text("topic\n")
        _git(subsrc, "add", "topic.txt")
        _git(subsrc, "commit", "-qm", "topic")
        pin = _git(subsrc, "rev-parse", "HEAD").strip()
        _git(subsrc, "switch", "-q", "main")

        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text(".worktrees/\n")
        _git(repo, "add", ".gitignore")
        _git(repo, "commit", "-qm", "initial")
        _git(repo, *FILE_OK, "submodule", "add", "-q", str(subsrc), "sub")
        _git(repo / "sub", "fetch", "-q", "origin", "topic")
        _git(repo / "sub", "checkout", "-q", pin)
        _git(repo, "add", "sub")
        _git(repo, "commit", "-qm", "pin sub to topic")
        _git(repo, "branch", "feature")
        _git(subsrc, "branch", "-q", "-D", "topic")

        wt = repo / ".worktrees" / "feature"
        _git(repo, "worktree", "add", "-q", str(wt), "feature")
        _git(wt, *FILE_OK, "submodule", "update", "--init", "-q")
        assert _git(wt / "sub", "rev-parse", "HEAD").strip() == pin
        _git(wt / "sub", "fetch", "-q", "--prune", "origin")
        lost = _git(wt / "sub", "rev-list", "HEAD", "--branches", "--not", "--remotes")
        assert pin in lost, "the fixture must reach no remote-tracking ref"

        result = _destroy(repo, "feature")
        assert result.returncode == 0, _show(result)
        assert not wt.exists()
