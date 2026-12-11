"""using-github-cli's gh-env.sh: GH_TOKEN for a session's Bash calls, never its value (#334, #748).

Claude Code inlines the text of `CLAUDE_ENV_FILE` into every Bash call's
`bash -c` command line, and any local user can read a command line
(`/proc/<pid>/cmdline` is 0444, and `ps` shows it). The hook that four cohort
repos ran wrote `export GH_TOKEN=<value>` there (#748). This one writes a line
that reads the value inside the call, so the command line holds only paths.

What is pinned, and why:

- **No value in the file, ever:** a unique fake token is the sentinel, checked
  in the env file, in the hook's output, and in the command line of a shell
  built the way the harness builds it, read back from the OS.
  `TestTheChecksCatchTheCohortsHook` runs the same checks against the
  value-writing shape and requires them to fail, so they can't pass by
  checking nothing.
- **One line,** after re-runs and resumes. The hook appends only when the file
  doesn't hold the exact line, and never rewrites the file to get there:
  other hooks (cloudsdk-config-env.sh) write the same file in parallel.
- **D7, the one rewrite:** value lines an older hook left in a resumed session
  are removed in place, the other lines kept in order on the same inode. It
  happens only when such a line is present, and the hook gives up if the file
  changes under it.
- **The primary checkout's paths,** so a session started in a worktree keeps
  the token after that worktree is removed. The paths are `%q`-quoted.
- **A read that fails leaves GH_TOKEN unset,** prints nothing and doesn't
  stop the call.
- **The rest of #334's hook:** a GH_TOKEN that is already set is left alone, a
  missing key or an unset CLAUDE_ENV_FILE is named, gh below v2.78.0
  (compared as versions) or missing is warned about, and the hook exits 0.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
SKILL = REPO / "skills" / "using-github-cli"
HOOK = SKILL / "scripts" / "gh-env.sh"
BASH = shutil.which("bash") or "bash"
LINUX = sys.platform.startswith("linux")

# The cohort's shape (power-map, processor, status at 2026-12-11), reduced to
# what matters: the value, %q-quoted, appended to the env file on every start.
VALUE_HOOK = r"""#!/usr/bin/env bash
set -uo pipefail
root=${CLAUDE_PROJECT_DIR:-$(pwd)}
token=$(sed -n 's/^GH_TOKEN=//p' "$root/.env" | tail -n1)
printf 'export GH_TOKEN=%q\n' "$token" >>"$CLAUDE_ENV_FILE"
"""


def _env(**extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "CLAUDE_ENV_FILE", "CLAUDE_PROJECT_DIR"):
        env.pop(name, None)
    env.update(extra)
    return env


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        env=_env(),
        timeout=60,
    )


class Project:
    """A consumer: the skill linked at skills/using-github-cli, a .env, a fake gh."""

    def __init__(self, tmp_path: Path, name: str = "proj") -> None:
        self.tmp = tmp_path
        self.root = tmp_path / name
        self.root.mkdir(parents=True)
        _git(self.root, "init", "-q")
        _git(self.root, "commit", "-q", "--allow-empty", "-m", "init")
        (self.root / "skills").mkdir()
        (self.root / "skills" / "using-github-cli").symlink_to(SKILL)
        self.token = "ghp_SENTINEL" + uuid.uuid4().hex
        (self.root / ".env").write_text(f"OTHER=1\nGH_TOKEN={self.token}\n")
        self.env_file = tmp_path / "session-env" / "hook-0.sh"
        self.env_file.parent.mkdir(exist_ok=True)
        self.bin = tmp_path / "bin"
        self.bin.mkdir(exist_ok=True)
        self.gh("2.106.1")

    def gh(self, version: str | None) -> None:
        path = self.bin / "gh"
        if version is None:
            path.unlink(missing_ok=True)
            return
        path.write_text(f"#!/bin/sh\necho 'gh version {version} (2026-12-01)'\n")
        path.chmod(0o755)

    def run(
        self, hook: Path = HOOK, project: Path | None = None, **extra: str
    ) -> subprocess.CompletedProcess:
        env = _env(
            CLAUDE_PROJECT_DIR=str(project or self.root),
            CLAUDE_ENV_FILE=str(self.env_file),
            GH_ENV_GH=str(self.bin / "gh"),
        )
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        r = subprocess.run(
            [BASH, str(hook)],
            cwd=project or self.root,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
        assert self.token not in r.stdout + r.stderr, "the hook printed the token"
        return r

    def text(self) -> str:
        return self.env_file.read_text() if self.env_file.exists() else ""

    def gh_lines(self) -> list[str]:
        return [ln for ln in self.text().splitlines() if "GH_TOKEN" in ln]


def _call(env_text: str, command: str, cwd: Path) -> subprocess.CompletedProcess:
    """A Bash call as the harness makes it: the env file's text inlined into
    one `bash -c` argument, ahead of the command."""
    script = f"{env_text.rstrip()} && eval {shlex.quote(command)}"
    return subprocess.run(
        [BASH, "-c", script],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=_env(),
        timeout=60,
    )


# The call reads its own command line back from the OS, as another user would.
SELF_ARGV = "tr '\\0' ' ' </proc/$$/cmdline" if LINUX else "ps -ww -o args= -p $$"


def assert_no_value(p: Project) -> None:
    """The checks #748 asks for, in one place so the cohort's hook can be run
    through them too."""
    assert p.token not in p.text(), "the env file holds the token's value"
    r = _call(p.text(), 'printf "%s\\n" "${GH_TOKEN:+set}"; ' + SELF_ARGV, p.root)
    assert r.returncode == 0, r
    first, _, argv = r.stdout.partition("\n")
    assert first == "set", f"GH_TOKEN is not set in the call: {r}"
    assert "GH_TOKEN" in argv, f"the read-back isn't this shell's argv: {argv!r}"
    assert p.token not in argv, "the call's command line holds the token"


def assert_token_reaches_the_call(p: Project) -> None:
    r = _call(p.text(), 'printf "%s" "$GH_TOKEN"', p.root)
    assert (r.returncode, r.stdout, r.stderr) == (0, p.token, ""), r


# --- #748 fix 1 and 3: a reference, never the value ---------------------------


class TestNeverTheValue:
    def test_the_line_reads_the_token_in_the_call(self, tmp_path: Path):
        p = Project(tmp_path)
        assert p.run().returncode == 0
        assert len(p.gh_lines()) == 1, p.text()
        assert_no_value(p)
        assert_token_reaches_the_call(p)

    def test_a_rotated_token_reaches_the_next_call(self, tmp_path: Path):
        p = Project(tmp_path)
        p.run()
        p.token = "ghp_ROTATED" + uuid.uuid4().hex
        (p.root / ".env").write_text(f"GH_TOKEN={p.token}\n")
        assert_token_reaches_the_call(p)

    def test_a_failed_read_leaves_it_unset_quietly(self, tmp_path: Path):
        p = Project(tmp_path)
        p.run()
        (p.root / ".env").unlink()
        r = _call(p.text(), 'printf "%s|%s" "${GH_TOKEN+set}" ran', p.root)
        assert (r.returncode, r.stdout, r.stderr) == (0, "|ran", ""), r

    def test_a_line_on_its_own_works_too(self, tmp_path: Path):
        """If the harness ever joins the file with newlines rather than `&&`."""
        p = Project(tmp_path)
        p.run()
        r = subprocess.run(
            [BASH, "-c", p.text() + 'printf "%s" "$GH_TOKEN"'],
            capture_output=True,
            text=True,
            env=_env(),
            timeout=60,
        )
        assert r.stdout == p.token, r

    def test_paths_with_spaces_and_metacharacters(self, tmp_path: Path):
        p = Project(tmp_path / "a b", name="it's $HOME; `x`")
        p.run()
        assert_no_value(p)
        assert_token_reaches_the_call(p)


@pytest.mark.skipif(not LINUX, reason="/proc and a second user: run in the Linux rig")
class TestAnotherUserReads:
    """The case #748 measured: a different user reads the call's command line."""

    def _as_nobody(self) -> list[str] | None:
        if os.geteuid() == 0 and shutil.which("setpriv"):
            return ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups"]
        probe = (
            subprocess.run(["sudo", "-n", "-u", "nobody", "true"], capture_output=True)
            if shutil.which("sudo")
            else None
        )
        if probe is not None and probe.returncode == 0:
            return ["sudo", "-n", "-u", "nobody"]
        return None

    def test_nobody_sees_no_token(self, tmp_path: Path):
        prefix = self._as_nobody()
        if prefix is None:
            pytest.skip("needs root with setpriv, or sudo -n to nobody")
        p = Project(tmp_path)
        p.run()
        # The call sleeps while another user reads its command line.
        script = f"{p.text().rstrip()} && eval 'sleep 3'"
        call = subprocess.Popen([BASH, "-c", script], cwd=p.root, env=_env())
        try:
            seen = subprocess.run(
                [*prefix, "cat", f"/proc/{call.pid}/cmdline"],
                capture_output=True,
                timeout=30,
            )
        finally:
            call.kill()
            call.wait()
        assert seen.returncode == 0, seen
        argv = seen.stdout.decode(errors="replace")
        assert "GH_TOKEN" in argv, argv
        assert p.token not in argv


class TestTheChecksCatchTheCohortsHook:
    """Red against the shape the cohort ran: each check must fail on it."""

    @pytest.fixture
    def leaky(self, tmp_path: Path) -> Project:
        hook = tmp_path / "value-hook.sh"
        hook.write_text(VALUE_HOOK)
        p = Project(tmp_path)
        p.run(hook=hook)
        p.run(hook=hook)
        return p

    def test_the_value_check_fails_on_it(self, leaky: Project):
        with pytest.raises(AssertionError, match="holds the token"):
            assert_no_value(leaky)

    def test_the_argv_check_fails_on_it_too(self, leaky: Project):
        """Without the file check, the read-back alone still catches it."""
        r = _call(leaky.text(), SELF_ARGV, leaky.root)
        assert leaky.token in r.stdout, r

    def test_the_duplicate_check_fails_on_it(self, leaky: Project):
        assert len(leaky.gh_lines()) == 2


# --- #748 fix 2: one line, never a general rewrite ----------------------------


class TestOneLine:
    def test_two_starts_and_a_resume_leave_one_line(self, tmp_path: Path):
        p = Project(tmp_path)
        for source in ("startup", "startup", "resume", "compact"):
            p.run(CLAUDE_HOOK_SOURCE=source)
        assert len(p.gh_lines()) == 1, p.text()

    def test_other_hooks_lines_are_left_alone(self, tmp_path: Path):
        p = Project(tmp_path)
        p.env_file.write_text("export CLOUDSDK_CONFIG=/a\n")
        p.run()
        p.env_file.write_text(p.text() + "export CLOUDSDK_CONFIG=/b\n")
        before = p.env_file.stat().st_ino
        p.run()
        lines = p.text().splitlines()
        assert lines[0] == "export CLOUDSDK_CONFIG=/a"
        assert lines[2] == "export CLOUDSDK_CONFIG=/b"
        assert len(lines) == 3 and p.env_file.stat().st_ino == before

    def test_an_existing_line_means_no_write_at_all(self, tmp_path: Path):
        p = Project(tmp_path)
        p.run()
        stamp = p.env_file.stat().st_mtime_ns
        os.utime(p.env_file, ns=(stamp - 10**9, stamp - 10**9))
        stamp = p.env_file.stat().st_mtime_ns
        p.run()
        assert p.env_file.stat().st_mtime_ns == stamp

    def test_a_moved_checkout_adds_its_own_line_and_the_later_wins(
        self, tmp_path: Path
    ):
        p = Project(tmp_path)
        p.run()
        moved = tmp_path / "moved"
        p.root.rename(moved)
        p.root = moved
        p.run()
        assert len(p.gh_lines()) == 2, p.text()
        assert_no_value(p)
        assert_token_reaches_the_call(p)


# --- D7: value lines an older hook left behind --------------------------------


class TestOldValueLines:
    def _seed(self, p: Project) -> list[str]:
        old = "ghp_OLDVALUE" + uuid.uuid4().hex
        lines = [
            "export CLOUDSDK_CONFIG=/a",
            f"export GH_TOKEN={old}",
            "export FOO=bar",
            f"export GH_TOKEN={old}",
        ]
        p.env_file.write_text("\n".join(lines) + "\n")
        return lines

    def test_they_are_removed_in_place(self, tmp_path: Path):
        p = Project(tmp_path)
        self._seed(p)
        inode = p.env_file.stat().st_ino
        r = p.run()
        lines = p.text().splitlines()
        assert lines[:2] == ["export CLOUDSDK_CONFIG=/a", "export FOO=bar"], lines
        assert len(lines) == 3 and "OLDVALUE" not in p.text()
        assert p.env_file.stat().st_ino == inode
        assert "removed 2" in r.stdout, r
        assert_no_value(p)

    def test_they_go_even_when_gh_token_is_already_set(self, tmp_path: Path):
        p = Project(tmp_path)
        self._seed(p)
        p.run(GH_TOKEN="from-the-launcher")
        assert p.text().splitlines() == ["export CLOUDSDK_CONFIG=/a", "export FOO=bar"]

    def test_they_go_even_when_env_has_no_token(self, tmp_path: Path):
        p = Project(tmp_path)
        self._seed(p)
        (p.root / ".env").write_text("OTHER=1\n")
        p.run()
        assert "GH_TOKEN" not in p.text()

    def test_a_quoted_value_line_goes_too(self, tmp_path: Path):
        p = Project(tmp_path)
        p.env_file.write_text("export GH_TOKEN='ghp_x y'\nexport GH_TOKEN=\"ghp_z\"\n")
        p.run()
        assert len(p.gh_lines()) == 1 and "ghp_" not in p.text()

    def test_a_reference_line_is_not_a_value_line(self, tmp_path: Path):
        """A dead line from a moved checkout stays: appending is the rule."""
        p = Project(tmp_path)
        dead = 'export GH_TOKEN="$(bash /gone/env-value.sh GH_TOKEN /gone/.env 2>/dev/null)"; [ -n "$GH_TOKEN" ] || unset GH_TOKEN'
        p.env_file.write_text(dead + "\n")
        r = p.run()
        assert p.text().splitlines()[0] == dead
        assert "removed" not in r.stdout
        assert_token_reaches_the_call(p)

    def test_a_backslash_path_still_matches_its_own_line(self, tmp_path: Path):
        """Archiver's trap: `awk -v` turns %q's backslashes into escapes."""
        p = Project(tmp_path, name="sp ace")
        p.run()
        assert "\\" in p.text(), p.text()
        p.env_file.write_text(p.text() + "export GH_TOKEN=ghp_late\n")
        p.run()
        assert len(p.gh_lines()) == 1 and "ghp_late" not in p.text(), p.text()
        assert_token_reaches_the_call(p)

    def test_a_file_that_changes_underneath_is_left_alone(self, tmp_path: Path):
        p = Project(tmp_path)
        self._seed(p)
        r = p.run(
            GH_ENV_BEFORE_WRITE=f"echo 'export LATE=1' >>{shlex.quote(str(p.env_file))}"
        )
        assert "OLDVALUE" in p.text() and "export LATE=1" in p.text()
        assert "changed while" in r.stdout, r
        assert r.returncode == 0


# --- the primary checkout ----------------------------------------------------


class TestWorktrees:
    def test_a_worktree_session_names_the_primary_and_outlives_it(self, tmp_path: Path):
        p = Project(tmp_path)
        _git(p.root, "worktree", "add", "-q", "-b", "w", str(tmp_path / "wt"))
        wt = tmp_path / "wt"
        (wt / "skills").mkdir(exist_ok=True)
        if not (wt / "skills" / "using-github-cli").exists():
            (wt / "skills" / "using-github-cli").symlink_to(SKILL)
        p.run(project=wt)
        assert str(wt) not in p.text(), p.text()
        _git(p.root, "worktree", "remove", "--force", str(wt))
        assert_token_reaches_the_call(p)

    def test_no_reader_found_is_named_and_nothing_written(self, tmp_path: Path):
        p = Project(tmp_path)
        (p.root / "skills" / "using-github-cli").unlink()
        hook_copy = tmp_path / "hooks" / "gh-env.sh"
        hook_copy.parent.mkdir()
        shutil.copy(HOOK, hook_copy)
        r = p.run(hook=hook_copy)
        assert r.returncode == 0 and "env-value.sh" in r.stdout, r
        assert p.gh_lines() == []

    def test_a_symlinked_hook_finds_the_reader_beside_its_target(self, tmp_path: Path):
        p = Project(tmp_path)
        (p.root / "skills" / "using-github-cli").unlink()
        hooks = p.root / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        (hooks / "gh-env.sh").symlink_to(HOOK)
        p.run(hook=hooks / "gh-env.sh")
        assert_token_reaches_the_call(p)


# --- the rest of #334's hook --------------------------------------------------


class TestTheRest:
    def test_a_token_already_set_is_left_alone(self, tmp_path: Path):
        p = Project(tmp_path)
        assert p.run(GH_TOKEN="from-the-launcher").stdout == ""
        assert p.gh_lines() == []

    def test_no_token_in_env_is_named_and_nothing_written(self, tmp_path: Path):
        p = Project(tmp_path)
        (p.root / ".env").write_text("OTHER=1\n")
        r = p.run()
        assert "no GH_TOKEN" in r.stdout and r.returncode == 0, r
        assert p.gh_lines() == []

    def test_no_env_file_is_named(self, tmp_path: Path):
        p = Project(tmp_path)
        (p.root / ".env").unlink()
        r = p.run()
        assert "could not read" in r.stdout and r.returncode == 0, r
        assert p.gh_lines() == []

    def test_an_unset_claude_env_file_prints_the_manual_export(self, tmp_path: Path):
        p = Project(tmp_path)
        r = p.run(CLAUDE_ENV_FILE=None)
        assert "CLAUDE_ENV_FILE is unset" in r.stdout, r
        assert "env-value.sh GH_TOKEN" in r.stdout and r.returncode == 0

    @pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only file")
    def test_an_unwritable_env_file_is_named(self, tmp_path: Path):
        p = Project(tmp_path)
        p.env_file.write_text("")
        p.env_file.chmod(0o444)
        r = p.run()
        assert "could not write" in r.stdout and r.returncode == 0, r

    def test_no_project_dir_falls_back_to_the_working_directory(self, tmp_path: Path):
        p = Project(tmp_path)
        p.run(CLAUDE_PROJECT_DIR=None)
        assert_token_reaches_the_call(p)

    @pytest.mark.parametrize(
        ("version", "warned"),
        [
            ("2.45.0", True),
            ("2.9.0", True),
            ("2.78.0", False),
            ("2.106.1", False),
            ("3.0.0", False),
        ],
    )
    def test_the_floor_is_a_version_comparison(
        self, tmp_path: Path, version: str, warned: bool
    ):
        p = Project(tmp_path)
        p.gh(version)
        r = p.run()
        assert ("older than 2.78.0" in r.stdout) is warned, r

    def test_a_missing_gh_is_warned_and_the_line_still_written(self, tmp_path: Path):
        p = Project(tmp_path)
        p.gh(None)
        r = p.run()
        assert "gh not found" in r.stdout, r
        assert len(p.gh_lines()) == 1

    def test_help(self):
        r = subprocess.run([BASH, str(HOOK), "--help"], capture_output=True, text=True)
        assert r.returncode == 0 and "CLAUDE_ENV_FILE" in r.stdout, r
