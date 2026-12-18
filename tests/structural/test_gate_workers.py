"""`gate-workers.sh` decides how many xdist workers a gate may use (#537, D2).

Resolution, first match wins: PYTEST_XDIST_AUTO_NUM_WORKERS (a coordinator's
per-agent figure), then `.skills/test-workers` (off | auto | a number), then
auto — serial on 1 core, otherwise min(8, cores / (active gates + 1)), with
a result under 2 meaning serial. So a 2-core host (every exe.dev VM) runs 2
workers alone and serially beside another gate (#537 step 1).

The core count is faked by an `nproc` and a `getconf` earlier on PATH, so
these run the same on a 2-vCPU VM and a 14-core Mac. No API calls; each test
gets a fresh repo.
"""

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "skills" / "shipping-work" / "scripts" / "gate-workers.sh"


def _clean_env(**extra: str) -> dict:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_")
        and k not in ("PYTEST_XDIST_AUTO_NUM_WORKERS", "PYTEST_XDIST_DIST")
    }
    env.update(extra)
    return env


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=_clean_env())
    return repo


def _fake_cores(tmp_path: Path, cores: int, online: int | None = None) -> str:
    """A PATH whose `nproc` reports `cores`, ahead of the real one.

    `getconf` reports `online` (default: the same): every CPU the host has,
    which a CPU-pinned container may not be allowed to use.
    """
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir(exist_ok=True)
    for tool, count in (("nproc", cores), ("getconf", online or cores)):
        (bin_dir / tool).write_text(f"#!/bin/sh\necho {count}\n")
        (bin_dir / tool).chmod(0o755)
    return f"{bin_dir}:{os.environ['PATH']}"


def _run(repo: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_clean_env(**env),
    )


def _answer(repo: Path, **env: str) -> int:
    result = _run(repo, "--explain", **env)
    assert result.returncode == 0, result.stderr
    return int(result.stdout.strip())


def _knob(repo: Path, name: str, text: str) -> None:
    (repo / ".skills").mkdir(exist_ok=True)
    (repo / ".skills" / name).write_text(text)


def _dist(repo: Path, **env: str) -> subprocess.CompletedProcess:
    return _run(repo, "--dist", "--explain", **env)


class TestTheDistMode:
    """#563: `--dist` prints the xdist mode the gate passes, first match
    wins: PYTEST_XDIST_DIST, then `.skills/test-dist`, then loadfile."""

    def test_loadfile_by_default(self, repo):
        result = _dist(repo)
        assert result.returncode == 0, result.stderr
        assert result.stdout == "loadfile\n"

    @pytest.mark.parametrize(
        "mode", ["loadfile", "load", "loadscope", "loadgroup", "worksteal"]
    )
    def test_the_knob_is_read(self, repo, mode):
        _knob(repo, "test-dist", f"# one big file\n\n  {mode}  # spread it\n")
        result = _dist(repo)
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"{mode}\n"

    def test_the_env_wins_over_the_knob(self, repo):
        _knob(repo, "test-dist", "loadscope\n")
        assert _dist(repo, PYTEST_XDIST_DIST="load").stdout == "load\n"

    def test_a_knob_of_comments_only_is_loadfile(self, repo):
        _knob(repo, "test-dist", "# nothing chosen yet\n\n")
        assert _dist(repo).stdout == "loadfile\n"

    @pytest.mark.parametrize("where", ["env", "knob"])
    def test_an_unknown_mode_warns_and_is_loadfile(self, repo, where):
        """As worktree_venv does: a warning, never a stop. `each` is a real
        xdist mode, but it runs every test on every worker."""
        env = {}
        if where == "env":
            env["PYTEST_XDIST_DIST"] = "each"
        else:
            _knob(repo, "test-dist", "each\n")
        result = _dist(repo, **env)
        assert result.returncode == 0
        assert result.stdout == "loadfile\n"
        assert "WARN" in result.stderr and "'each'" in result.stderr

    def test_a_second_word_warns_and_is_not_joined(self, repo):
        """CR 1853: the reader deleted every space, so `load scope` became
        `loadscope`, a mode the knob never named. It takes the first word."""
        _knob(repo, "test-dist", "# spread it\nload scope  # typo\n")
        result = _dist(repo)
        assert result.returncode == 0, result.stderr
        assert result.stdout == "load\n"
        assert "WARN" in result.stderr and "'load scope'" in result.stderr

    def test_one_word_and_a_crlf_ending_does_not_warn(self, repo):
        _knob(repo, "test-dist", "  worksteal \t\r\n")
        result = _dist(repo)
        assert result.stdout == "worksteal\n"
        assert "WARN" not in result.stderr

    @pytest.mark.parametrize("kind", ["directory", "dangling-link"])
    def test_a_knob_that_is_not_a_file_warns(self, repo, kind):
        """CR 1853: a directory or a dangling link at the knob's path fell
        back to loadfile without a word, as if there were no knob."""
        (repo / ".skills").mkdir()
        knob = repo / ".skills" / "test-dist"
        if kind == "directory":
            knob.mkdir()
        else:
            knob.symlink_to(repo / "no-such-file")
        result = _dist(repo)
        assert result.returncode == 0
        assert result.stdout == "loadfile\n"
        assert "WARN" in result.stderr and "not a readable file" in result.stderr

    def test_it_does_not_touch_the_worker_count(self, repo, tmp_path):
        _knob(repo, "test-dist", "load\n")
        _knob(repo, "test-workers", "5\n")
        assert _answer(repo, PATH=_fake_cores(tmp_path, 14)) == 5

    def test_help_names_it(self, repo):
        result = _run(repo, "--help")
        assert "--dist" in result.stdout and ".skills/test-dist" in result.stdout


class TestTheCoordinatorsFigureWins:
    def test_it_beats_the_knob(self, repo, tmp_path):
        (repo / ".skills").mkdir()
        (repo / ".skills" / "test-workers").write_text("off\n")
        assert _answer(repo, PYTEST_XDIST_AUTO_NUM_WORKERS="3") == 3

    def test_a_non_number_is_refused(self, repo):
        result = _run(repo, PYTEST_XDIST_AUTO_NUM_WORKERS="lots")
        assert result.returncode == 2
        assert "not a number" in result.stderr
        assert result.stdout == ""


class TestTheKnob:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [("off\n", 0), ("5\n", 5), ("# a comment\n\n  4  \n", 4)],
    )
    def test_it_is_read(self, repo, tmp_path, text, expected):
        (repo / ".skills").mkdir()
        (repo / ".skills" / "test-workers").write_text(text)
        assert _answer(repo, PATH=_fake_cores(tmp_path, 14)) == expected

    def test_auto_falls_through_to_the_core_count(self, repo, tmp_path):
        (repo / ".skills").mkdir()
        (repo / ".skills" / "test-workers").write_text("auto\n")
        assert _answer(repo, PATH=_fake_cores(tmp_path, 14)) == 8

    def test_garbage_is_refused_by_name(self, repo):
        (repo / ".skills").mkdir()
        (repo / ".skills" / "test-workers").write_text("several\n")
        result = _run(repo)
        assert result.returncode == 2
        assert ".skills/test-workers" in result.stderr


class TestAuto:
    @pytest.mark.parametrize(("cores", "expected"), [(1, 0), (2, 2), (3, 3), (14, 8)])
    def test_the_core_count_decides(self, repo, tmp_path, cores, expected):
        assert _answer(repo, PATH=_fake_cores(tmp_path, cores)) == expected

    def test_the_cpus_it_may_use_not_the_cpus_online(self, repo, tmp_path):
        """A container pinned to 2 CPUs on a 14-core host is a 2-core machine.

        getconf counts every online CPU; nproc counts the ones this process's
        affinity allows, which is what a worker pool actually gets. 14 online
        would read 8.
        """
        assert _answer(repo, PATH=_fake_cores(tmp_path, 2, online=14)) == 2

    def test_a_live_gate_takes_its_share(self, repo, tmp_path):
        path = _fake_cores(tmp_path, 14)
        slots = Path(_run(repo, "--slot-dir").stdout.strip())
        (slots / str(os.getpid())).touch()
        assert _answer(repo, PATH=path) == 7

    def test_two_cores_beside_another_gate_is_serial(self, repo, tmp_path):
        """#537 step 1: 2 cores alone is 2 workers, but a live gate halves it
        to 1, and one worker is serial plus its overhead."""
        path = _fake_cores(tmp_path, 2)
        slots = Path(_run(repo, "--slot-dir").stdout.strip())
        (slots / str(os.getpid())).touch()
        assert _answer(repo, PATH=path) == 0

    def test_a_share_under_two_is_serial(self, repo, tmp_path):
        path = _fake_cores(tmp_path, 3)
        slots = Path(_run(repo, "--slot-dir").stdout.strip())
        (slots / str(os.getpid())).touch()
        assert _answer(repo, PATH=path) == 0

    def test_a_dead_gates_slot_is_cleared_not_counted(self, repo, tmp_path):
        path = _fake_cores(tmp_path, 14)
        slots = Path(_run(repo, "--slot-dir").stdout.strip())
        dead = subprocess.Popen(["true"])
        dead.wait()
        stale = slots / str(dead.pid)
        stale.touch()
        assert _answer(repo, PATH=path) == 8
        assert not stale.exists()

    def test_the_reason_is_on_stderr_only(self, repo, tmp_path):
        result = _run(repo, "--explain", PATH=_fake_cores(tmp_path, 1))
        assert result.stdout.strip() == "0"
        assert "serial" in result.stderr


def test_slots_live_in_the_common_dir_shared_by_worktrees(repo):
    slots = Path(_run(repo, "--slot-dir").stdout.strip())
    assert slots == (repo / ".git" / "gate-slots").resolve()


class TestTheKnobReadsOneWord:
    """#589: set T brought `.skills/test-dist`'s reader up (CR 1853) and left
    `.skills/test-workers`'s with the old flaws. It deleted inner whitespace,
    so `1 2` read as `12`, and a knob that was a directory or a dangling link
    fell back to auto without a word. Now it reads one word, as test-dist's
    reader does, and says on stderr what it ignored."""

    def test_a_second_word_warns_and_is_not_joined(self, repo, tmp_path):
        _knob(repo, "test-workers", "# workers\n1 2  # typo\n")
        result = _run(repo, PATH=_fake_cores(tmp_path, 14))
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
        assert "WARN" in result.stderr and "'1 2'" in result.stderr

    def test_a_malformed_first_word_is_still_exit_2(self, repo):
        """The exit-2 rule for a malformed count stays, extra words or not."""
        _knob(repo, "test-workers", "several 4\n")
        result = _run(repo)
        assert result.returncode == 2
        assert result.stdout == ""
        assert "'several'" in result.stderr

    def test_one_word_and_a_crlf_ending_does_not_warn(self, repo, tmp_path):
        _knob(repo, "test-workers", "  6 \t\r\n")
        result = _run(repo, PATH=_fake_cores(tmp_path, 14))
        assert result.stdout == "6\n"
        assert "WARN" not in result.stderr

    @pytest.mark.parametrize("kind", ["directory", "dangling-link"])
    def test_a_knob_that_is_not_a_file_warns_and_is_auto(self, repo, tmp_path, kind):
        (repo / ".skills").mkdir()
        knob = repo / ".skills" / "test-workers"
        if kind == "directory":
            knob.mkdir()
        else:
            knob.symlink_to(repo / "no-such-file")
        result = _run(repo, PATH=_fake_cores(tmp_path, 14))
        assert result.returncode == 0, result.stderr
        assert result.stdout == "8\n", "auto, on 14 cores"
        assert "WARN" in result.stderr and "not a readable file" in result.stderr
        assert ".skills/test-workers" in result.stderr

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
    def test_an_unreadable_knob_warns_and_is_auto(self, repo, tmp_path):
        _knob(repo, "test-workers", "off\n")
        knob = repo / ".skills" / "test-workers"
        knob.chmod(0)
        try:
            result = _run(repo, PATH=_fake_cores(tmp_path, 14))
        finally:
            knob.chmod(0o644)
        assert result.returncode == 0, result.stderr
        assert result.stdout == "8\n"
        assert "WARN" in result.stderr and "not a readable file" in result.stderr
