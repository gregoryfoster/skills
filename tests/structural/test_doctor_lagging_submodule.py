"""A submodule checked out behind the pointer the index records (#761).

`git pull` does not move submodules. A consumer that pulls a merged pointer
bump (a merge_mode pr refresh's pull request, or a bump committed from another
checkout) records the new pointer and keeps the old commit checked out. Before
#761 the next `.skills/doctor.sh` run copied that old tree's doctor over the
tracked one the pull had just brought in: the merge reverted itself and the
checkout went dirty. The refresh hook's session-start install did the same.

Now the doctor fast-forwards a lagging submodule that is clean and holds its
pointer, and install-doctor.sh declines (exit 3) to install from a tree behind
its pointer. A tree AHEAD of its pointer is still installed from: that is the
direct-mode refresh between its update and its commit.

Run against real submodules over the `file` transport: the defect is the
relation between the gitlink and the submodule's HEAD, which a shim cannot
hold.

Coverage:
- a clean lagging submodule is moved to its pointer; the doctor and the tree
  stay clean
- one with local changes is left, said, and the doctor is not rolled back
- a pointer the clone has not fetched is said; the doctor is not rolled back
- a half-healed submodule (#176) is left to the init path, and no move is
  claimed that git did not make (CR 4149)
- a submodule held with `update = none` is left, and said (CR 4150)
- a lag the heal passes over is still reported, once, by the installer's
  decline; one the heal reported is not repeated (CR 4151)
- the heal holds with a git hook's GIT_DIR and GIT_INDEX_FILE exported
  (CR 4154)
- --check-only says what it would move and moves nothing
- a tree ahead of its pointer is left there and still installed from
- install-doctor.sh exits 3 on a lagging tree, naming the repair
- the refresh hook's session-start install leaves the doctor in the lag
  window, without calling it a failure

Keep this list current — it is the file's index.
"""

import datetime
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = (
    Path(__file__).resolve().parent.parent.parent
    / "skills"
    / "managing-skills"
    / "scripts"
)
HOOK = SCRIPTS / "skills-submodule-update.sh"
DOCTOR = SCRIPTS / "doctor.sh"
INSTALLER = SCRIPTS / "install-doctor.sh"

SUB = "skills-vendor/acme-skills"
MS_SCRIPTS = "skills/managing-skills/scripts"

# `git submodule` refuses the `file` transport by default since git 2.38
# (CVE-2022-39253); the throwaway upstream needs it.
FILE_TRANSPORT = {"GIT_ALLOW_PROTOCOL": "file"}


def _clean_env() -> dict:
    """Env without inherited GIT_* vars: `GIT_DIR` outranks `git -C` and the
    cwd, and git exports it to every hook, so an unscrubbed fixture would
    address the real repository (docs/STYLE.md). An identity is supplied
    because the fixture commits."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        {
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
            **FILE_TRANSPORT,
        }
    )
    return env


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env=_clean_env(),
        timeout=60,
    ).stdout


def _run(cwd: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        list(argv),
        cwd=cwd,
        capture_output=True,
        text=True,
        env=_clean_env(),
        timeout=120,
    )


def _doctor_text(stamp: str) -> str:
    """A real doctor under a distinguishable VERSION stamp, so the copies
    differ while each still carries the marker install-doctor.sh checks."""
    text = DOCTOR.read_text()
    stamped = text.replace('VERSION="', f'VERSION="{stamp}-', 1)
    assert stamped != text, "VERSION assignment not found in doctor.sh"
    return stamped


def _vendor_commit(up: Path, doctor: str, message: str) -> str:
    scripts = up / MS_SCRIPTS
    (scripts / "doctor.sh").write_text(doctor)
    _git(up, "add", "-A")
    _git(up, "commit", "-qm", message)
    return _git(up, "rev-parse", "HEAD").strip()


@pytest.fixture
def lagging(tmp_path: Path) -> SimpleNamespace:
    """A consumer that pulled a merged bump: HEAD and the index record B and
    the tracked doctor is B's, but the submodule is still checked out at A."""
    up = tmp_path / "up"
    scripts = up / MS_SCRIPTS
    scripts.mkdir(parents=True)
    shutil.copy2(INSTALLER, scripts / "install-doctor.sh")
    (scripts / "install-doctor.sh").chmod(0o755)
    (up / "README.md").write_text("vendor\n")
    _git(tmp_path, "init", "-q", "-b", "main", str(up))
    old = _doctor_text("pre-bump")
    a = _vendor_commit(up, old, "vendor at A")

    repo = tmp_path / "repo"
    _git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "skills").mkdir()
    os.symlink(f"../{SUB}/skills/managing-skills", repo / "skills" / "managing-skills")
    doctor = repo / ".skills" / "doctor.sh"
    doctor.parent.mkdir()
    doctor.write_text(old)
    doctor.chmod(0o755)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    _git(repo, "submodule", "add", "-q", str(up), SUB)
    _git(repo, "commit", "-qm", "vendor at A")

    new = _doctor_text("post-bump")
    b = _vendor_commit(up, new, "vendor at B: a newer doctor")
    _git(repo / SUB, "fetch", "-q", "origin")
    _git(repo / SUB, "checkout", "-q", "--detach", b)
    doctor.write_text(new)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "the merged bump: B and its doctor")

    # What the pull leaves: the gitlink and the doctor are B's, the tree A's.
    _git(repo / SUB, "checkout", "-q", "--detach", a)
    return SimpleNamespace(path=repo, up=up, doctor=doctor, old=old, new=new, a=a, b=b)


def _checked_out(repo: Path) -> str:
    return _git(repo / SUB, "rev-parse", "HEAD").strip()


def _doctor_status(repo: Path) -> str:
    return _git(repo, "status", "--porcelain", "--", ".skills")


class TestTheDoctorHealsTheLag:
    def test_a_clean_lagging_submodule_is_moved_to_its_pointer(self, lagging):
        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert result.returncode == 0, result.stderr
        assert _checked_out(lagging.path) == lagging.b, result.stderr
        assert lagging.doctor.read_text() == lagging.new, (
            f"the doctor was rolled back to the lagging tree's:\n{result.stderr}"
        )
        assert _git(lagging.path, "status", "--porcelain") == "", (
            "the checkout must be clean once the submodule is on its pointer"
        )
        assert f"moved {SUB} from {lagging.a[:7]} to {lagging.b[:7]}" in result.stderr

    def test_local_changes_leave_the_submodule_and_the_doctor(self, lagging):
        (lagging.path / SUB / "README.md").write_text("an edit of my own\n")

        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert result.returncode == 0, result.stderr
        assert _checked_out(lagging.path) == lagging.a
        assert "has local changes" in result.stderr
        assert f"git submodule update --checkout -- {SUB}" in result.stderr
        assert lagging.doctor.read_text() == lagging.new, result.stderr
        assert _doctor_status(lagging.path) == ""
        assert "refreshed .skills/doctor.sh" not in result.stderr

    def test_an_unfetched_pointer_is_said_and_not_installed_from(self, lagging):
        missing = "1" * 40
        _git(
            lagging.path,
            "update-index",
            "--cacheinfo",
            f"160000,{missing},{SUB}",
        )
        _git(lagging.path, "commit", "-qm", "a pointer this clone never fetched")

        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert result.returncode == 0, result.stderr
        assert "has not fetched" in result.stderr
        assert _checked_out(lagging.path) == lagging.a
        assert lagging.doctor.read_text() == lagging.new, result.stderr

    def test_a_half_healed_submodule_is_left_to_the_init_path(self, lagging):
        """#176's state: content and gitfile on disk, nothing in .git/config.
        `git submodule update` without --init skips it and exits 0, so a heal
        that trusted the exit code claimed a move that never happened (CR
        4149). The init path brings it to its pointer instead."""
        _git(lagging.path, "config", "--remove-section", f"submodule.{SUB}")

        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert result.returncode == 0, result.stderr
        assert "moved" not in result.stderr, result.stderr
        assert _checked_out(lagging.path) == lagging.b, result.stderr
        assert lagging.doctor.read_text() == lagging.new, result.stderr

    def test_a_hold_is_honoured(self, lagging):
        """`--checkout` overrides `update = none`, so a held submodule would
        move on a review preflight unless the heal reads the hold (CR 4150)."""
        _git(
            lagging.path,
            "config",
            "-f",
            ".gitmodules",
            f"submodule.{SUB}.update",
            "none",
        )

        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert result.returncode == 0, result.stderr
        assert "held with 'update = none'" in result.stderr
        assert _checked_out(lagging.path) == lagging.a, result.stderr
        assert lagging.doctor.read_text() == lagging.new, result.stderr

    def test_a_lag_the_heal_passes_over_is_still_reported(self, lagging):
        """A gitlink .gitmodules no longer maps is one heal_lag cannot name, so
        it passes over it without a word. The installer's decline is then the
        only report, and was printed only under --verbose (CR 4151)."""
        _git(
            lagging.path,
            "config",
            "-f",
            ".gitmodules",
            "--unset",
            f"submodule.{SUB}.path",
        )

        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert result.returncode == 0, result.stderr
        assert "self-sync declined" in result.stderr
        assert f"not installing from {SUB}" in result.stderr
        assert lagging.doctor.read_text() == lagging.new, result.stderr

    def test_a_reported_lag_is_not_reported_twice(self, lagging):
        (lagging.path / SUB / "README.md").write_text("an edit of my own\n")

        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert "has local changes" in result.stderr
        assert "self-sync declined" not in result.stderr, result.stderr

    def test_the_heal_holds_under_a_git_hooks_environment(self, lagging):
        """A git hook exports GIT_DIR and GIT_INDEX_FILE, and each beats -C, so
        an unscrubbed probe of the submodule reads the superproject (CR 1895).
        heal_lag and install-doctor.sh scrub them; this pins it (CR 4154)."""
        env = _clean_env()
        env["GIT_DIR"] = str(lagging.path / ".git")
        env["GIT_INDEX_FILE"] = str(lagging.path / ".git" / "index")

        result = subprocess.run(
            ["bash", ".skills/doctor.sh"],
            cwd=lagging.path,
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )

        assert result.returncode == 0, result.stderr
        assert _checked_out(lagging.path) == lagging.b, result.stderr
        assert lagging.doctor.read_text() == lagging.new, result.stderr

    def test_check_only_says_what_it_would_move(self, lagging):
        result = _run(lagging.path, "bash", ".skills/doctor.sh", "--check-only")

        assert result.returncode == 0, result.stderr
        assert "a run without --check-only fast-forwards it" in result.stderr
        assert _checked_out(lagging.path) == lagging.a
        assert lagging.doctor.read_text() == lagging.new

    def test_a_tree_ahead_of_its_pointer_is_left_and_installed_from(self, lagging):
        """An unstaged bump: the direct-mode refresh before its commit, or the
        operator's own. Moving it back would undo it."""
        ahead = _doctor_text("ahead")
        c = _vendor_commit(lagging.up, ahead, "vendor at C")
        _git(lagging.path / SUB, "fetch", "-q", "origin")
        _git(lagging.path / SUB, "checkout", "-q", "--detach", c)

        result = _run(lagging.path, "bash", ".skills/doctor.sh")

        assert result.returncode == 0, result.stderr
        assert _checked_out(lagging.path) == c
        assert lagging.doctor.read_text() == ahead, result.stderr
        assert "refreshed .skills/doctor.sh" in result.stderr


class TestTheInstallerDeclinesALaggingTree:
    def test_exit_3_names_the_repair_and_writes_nothing(self, lagging):
        installer = f"{SUB}/{MS_SCRIPTS}/install-doctor.sh"

        result = _run(lagging.path, "bash", installer, "--quiet")

        assert result.returncode == 3, result.stderr
        assert f"behind the {lagging.b[:7]} the index records" in result.stderr
        assert f"git submodule update --checkout -- {SUB}" in result.stderr
        assert lagging.doctor.read_text() == lagging.new
        assert _doctor_status(lagging.path) == ""

    def test_a_tree_on_its_pointer_installs(self, lagging):
        """The guard is about the lag, not the submodule: on its pointer the
        installer writes as it always did."""
        _git(lagging.path / SUB, "checkout", "-q", "--detach", lagging.b)
        lagging.doctor.write_text(lagging.old)
        installer = f"{SUB}/{MS_SCRIPTS}/install-doctor.sh"

        result = _run(lagging.path, "bash", installer, "--quiet")

        assert result.returncode == 0, result.stderr
        assert lagging.doctor.read_text() == lagging.new


class TestTheRefreshHookInTheLagWindow:
    def test_the_session_start_install_leaves_the_doctor(self, lagging):
        """Call site 1 runs every session, ahead of the once-per-day gate; a
        lock stamped today stops the run right after it, which is the window
        between the pull and the next day's refresh."""
        today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
        (lagging.path / ".git" / "skills-update.lock").write_text(today + "\n")

        result = _run(lagging.path, "bash", str(HOOK))

        assert result.returncode == 0, result.stderr
        assert lagging.doctor.read_text() == lagging.new, result.stderr
        assert _doctor_status(lagging.path) == ""
        log = (lagging.path / ".git" / "skills-update.log").read_text()
        assert "lags the pointer the index records" in log
        assert "could not install .skills/doctor.sh" not in result.stderr
