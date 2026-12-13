"""The suite never writes the real global git config, and says so if it did (#759).

A throwaway identity, `t <t@e.x>`, replaced the workstation's own in
`~/.gitconfig` during an agent session. Every commit made on the machine for
a month carried it, and GitHub linked none of them to an account. The cause
was never recovered, so the suite closes its own path and watches for the
rest:

- **The mirror carries a test identity.** `tests/utils/unsigned_git.py`
  points `HOME` at a mirror for the session (#546). Its `.gitconfig` now sets
  `user.name` / `user.email` after including the caller's, so a fixture
  commit with no identity of its own gets the test one, and a
  `git config --global` from a test writes the mirror, never the real file.
- **A sentinel.** The real `~/.gitconfig`, the XDG `git/config` and a
  caller's `GIT_CONFIG_GLOBAL` are snapshotted at configure and compared at
  session finish. A change fails the session, names the file, saves its old
  content and shows the identity before and after.

The end-to-end tests run an inner pytest under a throwaway HOME, as
test_unsigned_fixture_commits.py does, so the real one is never touched.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

from tests.utils import unsigned_git
from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
CALLER = (
    "[user]\n\tname = caller\n\temail = caller@example.com\n[alias]\n\tco = checkout\n"
)


def _git_env(**extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(extra)
    return env


def _global(home: Path, key: str) -> str:
    return subprocess.run(
        ["git", "config", "--includes", "--global", key],
        capture_output=True,
        text=True,
        env=_git_env(HOME=str(home)),
    ).stdout.strip()


def _caller_home(tmp_path: Path) -> Path:
    real = tmp_path / "real"
    real.mkdir()
    (real / ".gitconfig").write_text(CALLER)
    return real


class TestTheMirrorsIdentity:
    def test_the_test_identity_wins_and_the_rest_is_still_included(self, tmp_path):
        real = _caller_home(tmp_path)
        environ = {"HOME": str(real)}
        done = unsigned_git.isolate(environ)
        home = Path(environ["HOME"])
        assert _global(home, "user.name") == unsigned_git.IDENTITY_NAME
        assert _global(home, "user.email") == unsigned_git.IDENTITY_EMAIL
        assert _global(home, "alias.co") == "checkout"
        unsigned_git.restore(done, environ)

    def test_a_fixture_commit_with_no_identity_of_its_own_gets_it(self, tmp_path):
        real = _caller_home(tmp_path)
        environ = {"HOME": str(real)}
        done = unsigned_git.isolate(environ)
        repo = tmp_path / "repo"
        env = _git_env(HOME=environ["HOME"])
        subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"],
            check=True,
            env=env,
        )
        who = subprocess.run(
            ["git", "-C", str(repo), "log", "-1", "--format=%an <%ae>|%cn <%ce>"],
            capture_output=True,
            text=True,
            check=True,
            env=env,
        ).stdout.strip()
        test = f"{unsigned_git.IDENTITY_NAME} <{unsigned_git.IDENTITY_EMAIL}>"
        assert who == f"{test}|{test}"
        unsigned_git.restore(done, environ)

    def test_a_global_write_lands_in_the_mirror_and_goes_with_it(self, tmp_path):
        real = _caller_home(tmp_path)
        environ = {"HOME": str(real)}
        done = unsigned_git.isolate(environ)
        for key, value in (("user.name", "t"), ("user.email", "t@e.x")):
            subprocess.run(
                ["git", "config", "--global", key, value],
                check=True,
                env=_git_env(HOME=environ["HOME"]),
            )
        assert _global(Path(environ["HOME"]), "user.email") == "t@e.x"
        assert (real / ".gitconfig").read_text() == CALLER
        assert unsigned_git.changes(done) == []
        unsigned_git.restore(done, environ)
        assert not done.root.exists()

    def test_this_session_has_the_test_identity(self):
        assert _global(Path(os.environ["HOME"]), "user.email") == (
            unsigned_git.IDENTITY_EMAIL
        )


class TestTheSentinel:
    def _isolated(self, tmp_path: Path, **extra: str):
        real = _caller_home(tmp_path)
        environ = {"HOME": str(real), **extra}
        return real, environ, unsigned_git.isolate(environ)

    def test_nothing_changed_is_nothing_to_say(self, tmp_path):
        _, environ, done = self._isolated(tmp_path)
        assert unsigned_git.changes(done) == []
        unsigned_git.restore(done, environ)

    def test_a_write_past_the_mirror_is_named_saved_and_shown(self, tmp_path):
        real, environ, done = self._isolated(tmp_path)
        (real / ".gitconfig").write_text("[user]\n\tname = t\n\temail = t@e.x\n")
        lines = unsigned_git.changes(done)
        assert lines[0] == f"{real / '.gitconfig'}: its content changed"
        saved = Path(lines[1].rsplit(" ", 1)[1])
        try:
            assert saved.read_text() == CALLER
            assert saved.stat().st_mode & 0o077 == 0, "it may hold credentials"
            assert lines[2].endswith("caller <caller@example.com>")
            assert lines[3].endswith("t <t@e.x>")
        finally:
            saved.unlink()
        unsigned_git.restore(done, environ)

    def test_the_xdg_config_is_watched_too(self, tmp_path):
        """The mirror links `.config` through, so its git/config is the real one."""
        real = _caller_home(tmp_path)
        (real / ".config").mkdir()
        environ = {"HOME": str(real)}
        done = unsigned_git.isolate(environ)
        xdg = Path(environ["HOME"]) / ".config" / "git"
        xdg.mkdir()
        (xdg / "config").write_text("[user]\n\tname = t\n")
        assert unsigned_git.changes(done) == [
            f"{real / '.config' / 'git' / 'config'}: created",
            "  identity now:    t <(unset)>",
        ]
        unsigned_git.restore(done, environ)

    def test_a_callers_git_config_global_is_watched(self, tmp_path):
        own = tmp_path / "own.gitconfig"
        own.write_text(CALLER)
        _, environ, done = self._isolated(tmp_path, GIT_CONFIG_GLOBAL=str(own))
        own.unlink()
        lines = unsigned_git.changes(done)
        assert lines[0] == f"{own}: removed"
        saved = Path(lines[1].rsplit(" ", 1)[1])
        assert saved.read_text() == CALLER
        saved.unlink()
        assert len(lines) == 3, "no identity now: there is no file"
        unsigned_git.restore(done, environ)

    def test_a_relinked_config_is_a_change(self, tmp_path):
        """A dotfiles checkout links ~/.gitconfig: another target is a change
        even when it holds the same bytes."""
        real = tmp_path / "real"
        real.mkdir()
        for name in ("a", "b"):
            (tmp_path / name).write_text(CALLER)
        (real / ".gitconfig").symlink_to(tmp_path / "a")
        environ = {"HOME": str(real)}
        done = unsigned_git.isolate(environ)
        (real / ".gitconfig").unlink()
        (real / ".gitconfig").symlink_to(tmp_path / "b")
        lines = unsigned_git.changes(done)
        assert lines[0].startswith(f"{real / '.gitconfig'}: its link now points at")
        Path(lines[1].rsplit(" ", 1)[1]).unlink()
        unsigned_git.restore(done, environ)


def _inner(tmp_path: Path, body: str) -> tuple[subprocess.CompletedProcess, Path]:
    """An inner pytest whose real HOME is a throwaway one holding CALLER, with
    this repo's conftest loaded as a plugin and one probe test."""
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(CALLER)
    probe = tmp_path / "probe" / "test_probe.py"
    probe.parent.mkdir()
    probe.write_text(textwrap.dedent(body))
    env = nested_pytest_env(
        tmp_path,
        {
            k: v
            for k, v in os.environ.items()
            if k != unsigned_git.MARKER and not k.startswith("GIT_")
        },
    )
    env.update(HOME=str(home), PYTHONPATH=str(REPO_ROOT))
    env.pop("XDG_CONFIG_HOME", None)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "tests.conftest",
            "--rootdir",
            str(probe.parent),
            str(probe),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    return result, home


class TestTheSessionFails:
    def test_a_test_that_writes_the_real_file_fails_the_session(self, tmp_path):
        result, home = _inner(
            tmp_path,
            """\
            import os
            from pathlib import Path


            def test_writes_past_the_mirror():
                real = Path(os.environ["SKILLS_TESTS_REAL_HOME"], ".gitconfig")
                real.write_text("[user]\\n\\tname = t\\n\\temail = t@e.x\\n")
            """,
        )
        out = result.stdout + result.stderr
        assert "1 passed" in out, out
        assert result.returncode == 1, out
        assert "GLOBAL GIT CONFIG CHANGED" in out
        assert f"{home / '.gitconfig'}: its content changed" in out
        assert "identity before: caller <caller@example.com>" in out
        assert "identity now:    t <t@e.x>" in out
        saved = next(
            line.rsplit(" ", 1)[1] for line in out.splitlines() if "is saved at" in line
        )
        assert Path(saved).read_text() == CALLER
        Path(saved).unlink()

    def test_a_status_that_already_failed_is_kept(self, tmp_path):
        """CR 4156: only a pass becomes 1; a run that stopped keeps its code."""
        result, _ = _inner(
            tmp_path,
            """\
            import os
            from pathlib import Path

            import pytest


            def test_writes_then_stops():
                real = Path(os.environ["SKILLS_TESTS_REAL_HOME"], ".gitconfig")
                real.write_text("[user]\\n\\tname = t\\n")
                pytest.exit("stopping", returncode=4)
            """,
        )
        out = result.stdout + result.stderr
        assert result.returncode == 4, out
        assert "GLOBAL GIT CONFIG CHANGED" in out
        saved = next(
            line.rsplit(" ", 1)[1] for line in out.splitlines() if "is saved at" in line
        )
        Path(saved).unlink()

    def test_a_global_config_write_from_a_test_passes_and_changes_nothing(
        self, tmp_path
    ):
        """The likeliest shape of the incident, inside the suite: it reaches
        the mirror, and the session stays green."""
        result, home = _inner(
            tmp_path,
            """\
            import subprocess


            def test_sets_a_global_identity():
                for key, value in (("user.name", "t"), ("user.email", "t@e.x")):
                    subprocess.run(["git", "config", "--global", key, value], check=True)
            """,
        )
        out = result.stdout + result.stderr
        assert result.returncode == 0, out
        assert "GLOBAL GIT CONFIG CHANGED" not in out
        assert (home / ".gitconfig").read_text() == CALLER
