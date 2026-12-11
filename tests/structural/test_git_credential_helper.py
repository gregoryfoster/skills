"""#754 — git gets GH_TOKEN for an HTTPS push to origin, and for nothing else.

git reads no GH_TOKEN, so the gh-env hook (#334) leaves `git push` to an
HTTPS origin with no credential. `install-git-credential.sh` registers
`git-credential-env.sh` in the clone's local config, scoped to origin's push
URL with useHttpPath. These tests drive it through `git credential fill`,
which is what `git push` asks, so no network is needed.

Every git here runs with HOME in tmp_path, no system config and no terminal
prompt, so a helper on the machine running the suite can't answer for ours,
and a missing answer fails fast instead of prompting.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
SKILL = REPO / "skills" / "using-github-cli"
SCRIPTS = SKILL / "scripts"
INSTALL = SCRIPTS / "install-git-credential.sh"
HELPER = SCRIPTS / "git-credential-env.sh"
HOOK = SCRIPTS / "gh-env.sh"
BASH = shutil.which("bash") or "bash"

ORIGIN = "https://github.com/CannObserv/status.git"
TOKEN = "ghp_SENTINEL754abcdef"


def _env(home: Path, **extra: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for name in (
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "CLAUDE_ENV_FILE",
        "CLAUDE_PROJECT_DIR",
        "SSH_ASKPASS",
        "GIT_ASKPASS",
    ):
        env.pop(name, None)
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
    )
    env.update(extra)
    return env


class Clone:
    """A clone with an HTTPS origin, the skill linked, and a .env."""

    def __init__(
        self, tmp: Path, name: str = "proj", origin: str | None = ORIGIN
    ) -> None:
        self.tmp = tmp
        self.home = tmp / "home"
        self.home.mkdir(exist_ok=True)
        self.root = tmp / name
        self.root.mkdir()
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "init")
        if origin:
            self.git("remote", "add", "origin", origin)
        (self.root / "skills").mkdir()
        (self.root / "skills" / "using-github-cli").symlink_to(SKILL)
        (self.root / ".env").write_text(f"OTHER=1\nGH_TOKEN={TOKEN}\n")

    def run(
        self, *args: str, cwd: Path | None = None, **kw
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            list(args),
            cwd=cwd or self.root,
            capture_output=True,
            text=True,
            env=_env(self.home),
            timeout=60,
            **kw,
        )

    def git(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        r = self.run("git", "-c", "user.name=t", "-c", "user.email=t@t", *args, cwd=cwd)
        assert r.returncode == 0, r
        return r

    def install(
        self, *args: str, cwd: Path | None = None
    ) -> subprocess.CompletedProcess:
        r = self.run(BASH, str(INSTALL), *args, cwd=cwd)
        assert TOKEN not in r.stdout + r.stderr, "the installer printed the token"
        return r

    def fill(self, url: str, cwd: Path | None = None) -> str | None:
        """The password git would push with, or None when it has none."""
        r = self.run("git", "credential", "fill", input=f"url={url}\n\n", cwd=cwd)
        if r.returncode != 0:
            return None
        for line in r.stdout.splitlines():
            if line.startswith("password="):
                return line.removeprefix("password=")
        return None

    def config(self) -> str:
        return (self.root / ".git" / "config").read_text()

    def settings(self) -> list[str]:
        """The local config as git reads it: each key's values in order,
        whatever the file's layout."""
        r = self.run("git", "config", "--local", "--list")
        return sorted(r.stdout.splitlines(), key=lambda line: line.split("=", 1)[0])

    def helpers(self) -> list[str]:
        r = self.run("git", "config", "--local", "--get-regexp", r"^credential\..*")
        return r.stdout.splitlines()


@pytest.fixture
def clone(tmp_path: Path) -> Clone:
    return Clone(tmp_path)


# --- the helper, through git -------------------------------------------------


class TestOnlyOriginGetsTheToken:
    def test_origin_gets_it(self, clone: Clone):
        assert clone.install().returncode == 0
        assert clone.fill(ORIGIN) == TOKEN

    @pytest.mark.parametrize(
        "url",
        [
            "https://github.com/CannObserv/notifier.git",
            "https://github.com/gregoryfoster/skills.git",
            "https://github.com/CannObserv/status",
            "https://gitlab.com/CannObserv/status.git",
            "http://github.com/CannObserv/status.git",
        ],
    )
    def test_nothing_else_does(self, clone: Clone, url: str):
        clone.install()
        assert clone.fill(url) is None

    def test_the_token_is_never_in_the_config(self, clone: Clone):
        clone.install()
        assert TOKEN not in clone.config()

    def test_a_rotated_token_is_used_at_once(self, clone: Clone):
        clone.install()
        (clone.root / ".env").write_text("GH_TOKEN=ghp_rotated\n")
        assert clone.fill(ORIGIN) == "ghp_rotated"

    def test_no_token_falls_through(self, clone: Clone):
        clone.install()
        (clone.root / ".env").write_text("OTHER=1\n")
        assert clone.fill(ORIGIN) is None

    def test_crlf_and_quotes_give_the_bare_token(self, clone: Clone):
        clone.install()
        (clone.root / ".env").write_bytes(f'GH_TOKEN="{TOKEN}"\r\n'.encode())
        assert clone.fill(ORIGIN) == TOKEN

    def test_from_a_subdirectory(self, clone: Clone):
        clone.install()
        sub = clone.root / "a" / "b"
        sub.mkdir(parents=True)
        assert clone.fill(ORIGIN, cwd=sub) == TOKEN

    def test_approve_and_reject_store_nothing(self, clone: Clone):
        """`store` and `erase` are no-ops: no copy of the token lands anywhere."""
        clone.install()
        before = clone.config()
        req = f"url={ORIGIN}\nusername=x-access-token\npassword={TOKEN}\n\n"
        for op in ("approve", "reject"):
            r = clone.run("git", "credential", op, input=req)
            assert r.returncode == 0, r
        assert clone.config() == before
        for path in clone.home.rglob("*"):
            if path.is_file():
                assert TOKEN not in path.read_text(errors="replace"), path

    def test_the_hosts_helpers_are_cleared_for_origin_only(self, clone: Clone):
        """CR 4121: the reset entry before ours keeps a host helper from
        answering for origin. Another repo still gets the host's."""
        clone.git(
            "config",
            "--global",
            "credential.helper",
            "!f() { printf 'username=host\\npassword=from-host\\n'; }; f",
        )
        clone.install()
        assert clone.fill(ORIGIN) == TOKEN
        assert clone.fill("https://github.com/CannObserv/notifier.git") == "from-host"

    def test_a_host_store_keeps_no_copy(self, clone: Clone):
        """CR 4121: after a push git sends `store` to every helper it asked.
        A host's `store` must never see origin's token, or it answers with
        the stale copy once the token rotates."""
        creds = clone.home / "stored-credentials"
        clone.git("config", "--global", "credential.helper", f"store --file {creds}")
        clone.install()
        filled = clone.run("git", "credential", "fill", input=f"url={ORIGIN}\n\n")
        assert filled.returncode == 0, filled
        r = clone.run("git", "credential", "approve", input=filled.stdout + "\n")
        assert r.returncode == 0, r
        assert not creds.exists() or TOKEN not in creds.read_text()
        (clone.root / ".env").write_text("GH_TOKEN=ghp_rotated\n")
        assert clone.fill(ORIGIN) == "ghp_rotated"
        other = "url=https://github.com/o/other.git\nusername=a\npassword=b\n\n"
        clone.run("git", "credential", "approve", input=other)
        assert "github.com" in creds.read_text(), (
            "the host's store stopped working elsewhere"
        )

    @pytest.mark.parametrize(
        "origin",
        [
            "https://GitHub.com/CannObserv/status.git",
            "https://github.com:443/CannObserv/status.git",
        ],
    )
    def test_how_git_spells_the_host_does_not_matter(self, tmp_path: Path, origin: str):
        """CR 4123: git matches hosts without case and treats :443 as https's."""
        c = Clone(tmp_path, origin=origin)
        assert c.install().returncode == 0
        assert c.fill(origin) == TOKEN


class TestTheHelperAlone:
    def _call(self, clone: Clone, op: str, request: str) -> subprocess.CompletedProcess:
        return clone.run(BASH, str(HELPER), str(clone.root / ".env"), op, input=request)

    def test_get(self, clone: Clone):
        r = self._call(clone, "get", "protocol=https\nhost=github.com\n\n")
        assert (r.returncode, r.stdout) == (
            0,
            f"username=x-access-token\npassword={TOKEN}\n",
        )

    @pytest.mark.parametrize("op", ["store", "erase", "", "bogus"])
    def test_other_ops_say_nothing(self, clone: Clone, op: str):
        r = self._call(clone, op, "protocol=https\nhost=github.com\npassword=x\n\n")
        assert (r.returncode, r.stdout, r.stderr) == (0, "", "")

    def test_another_host_gets_nothing(self, clone: Clone):
        r = self._call(clone, "get", "protocol=https\nhost=gitlab.com\n\n")
        assert (r.returncode, r.stdout) == (0, "")

    @pytest.mark.parametrize(
        "request_",
        [
            "protocol=http\nhost=github.com\n\n",
            "protocol=ssh\nhost=github.com\n\n",
            "host=github.com\n\n",
            "protocol=https\n\n",
        ],
    )
    def test_only_https_to_github_gets_it(self, clone: Clone, request_: str):
        """CR 4134: plain http would carry the token in the clear."""
        r = self._call(clone, "get", request_)
        assert (r.returncode, r.stdout) == (0, "")

    def test_registered_for_http_it_still_says_nothing(self, clone: Clone):
        """Through git: even a section that sends it an http request gets no
        token, since that check is the helper's own, not the config's."""
        clone.install()
        value = clone.run(
            "git", "config", "--get", f"credential.{ORIGIN}.usingGithubCliHelper"
        ).stdout.strip()
        clone.git("config", "credential.http://github.com.helper", value)
        assert clone.fill("http://github.com/CannObserv/status.git") is None
        assert clone.fill(ORIGIN) == TOKEN

    def test_a_missing_env_file_says_nothing(self, clone: Clone):
        r = clone.run(
            BASH, str(HELPER), str(clone.root / "nope.env"), "get", input="\n"
        )
        assert (r.returncode, r.stdout, r.stderr) == (0, "", "")

    def test_help(self, clone: Clone):
        r = clone.run(BASH, str(HELPER), "--help")
        assert r.returncode == 0 and "credential helper" in r.stdout


# --- the installer -------------------------------------------------------------


class TestTheInstaller:
    def test_check_before_and_after(self, clone: Clone):
        assert clone.install("--check").returncode == 1
        r = clone.install()
        assert r.returncode == 0 and "left alone" not in r.stdout, r
        r = clone.install("--check")
        assert r.returncode == 0, r

    def test_a_rerun_changes_nothing(self, clone: Clone):
        clone.install()
        before = clone.config()
        r = clone.install()
        assert r.returncode == 0 and "already installed" in r.stdout, r
        assert clone.config() == before
        r = clone.run(
            "git", "config", "--local", "--get-all", f"credential.{ORIGIN}.helper"
        )
        values = r.stdout.splitlines()
        assert values[0] == "" and len(values) == 2, values

    def test_an_ssh_origin_needs_nothing(self, tmp_path: Path):
        c = Clone(tmp_path, origin="git@github.com:CannObserv/status.git")
        before = c.config()
        for args in ((), ("--check",)):
            r = c.install(*args)
            assert r.returncode == 0 and "not HTTPS" in r.stdout, r
        assert c.config() == before

    def test_no_origin_is_2(self, tmp_path: Path):
        c = Clone(tmp_path, origin=None)
        assert c.install().returncode == 2

    def test_a_url_with_credentials_is_refused_unprinted(self, tmp_path: Path):
        c = Clone(
            tmp_path, origin="https://u:secretpw@github.com/CannObserv/status.git"
        )
        r = c.install()
        assert r.returncode == 2, r
        assert "secretpw" not in r.stdout + r.stderr
        assert "credential.http" not in c.config()

    def test_the_push_url_is_the_scope(self, clone: Clone):
        """git asks about the URL it contacts: pushurl wins over url."""
        push = "https://github.com/CannObserv/status-push.git"
        clone.git("remote", "set-url", "--push", "origin", push)
        clone.install()
        assert clone.fill(push) == TOKEN
        assert clone.fill(ORIGIN) is None

    def test_a_moved_origin_is_stale_until_reinstalled(self, clone: Clone):
        clone.install()
        moved = "https://github.com/CannObserv/status-moved.git"
        clone.git("remote", "set-url", "origin", moved)
        r = clone.install("--check")
        assert r.returncode == 1 and "stale" in r.stdout, r
        clone.install()
        assert clone.install("--check").returncode == 0
        assert clone.fill(moved) == TOKEN
        assert clone.fill(ORIGIN) is None
        assert ORIGIN not in clone.config()

    def test_uninstall_removes_only_its_own(self, clone: Clone):
        other = "!f() { :; }; f"
        clone.git("config", "--local", "--add", f"credential.{ORIGIN}.helper", other)
        clone.install()
        r = clone.run(
            "git", "config", "--local", "--get-all", f"credential.{ORIGIN}.helper"
        )
        values = r.stdout.splitlines()
        assert values[0] == other and values[1] == "", values
        assert "git-credential-env.sh" in values[2], values
        clone.install("--uninstall")
        r = clone.run(
            "git", "config", "--local", "--get-all", f"credential.{ORIGIN}.helper"
        )
        assert r.stdout.splitlines() == [other]

    def test_what_the_user_set_survives_uninstall(self, clone: Clone):
        """CR 4125: a reset and a useHttpPath of the user's own stay, and so
        does a look-alike entry for another URL, which is reported, not
        removed."""
        mine = "!bash /opt/mine/git-credential-env.sh /opt/fork.env"
        fork = "https://github.com/CannObserv/fork.git"
        clone.git("config", "--local", "--add", f"credential.{ORIGIN}.helper", "")
        clone.git("config", "--local", f"credential.{ORIGIN}.useHttpPath", "true")
        clone.git("config", "--local", f"credential.{fork}.helper", mine)
        before = clone.settings()
        r = clone.install()
        assert "left alone" in r.stdout and fork in r.stdout, r
        clone.install("--uninstall")
        assert clone.settings() == before

    def test_a_move_to_ssh_removes_the_entry(self, clone: Clone):
        """CR 4126: once origin is SSH, the old HTTPS entry is stale."""
        clone.install()
        clone.git("remote", "set-url", "origin", "git@github.com:CannObserv/status.git")
        r = clone.install("--check")
        assert r.returncode == 1 and "stale" in r.stdout, r
        clone.install()
        assert clone.fill(ORIGIN) is None
        assert "credential" not in clone.config()

    def test_a_url_with_a_space(self, tmp_path: Path):
        """CR 4127: keys are read NUL-separated, so a space survives."""
        url = "https://github.com/CannObserv/my repo.git"
        c = Clone(tmp_path, origin=url)
        c.install()
        assert c.install("--check").returncode == 0
        assert c.fill(url) == TOKEN
        c.install("--uninstall")
        assert "credential" not in c.config()

    @pytest.mark.parametrize(
        "url",
        [
            "https://github.com/CannObserv/r@v2.git",
            "https://github.com/CannObserv/r+x.git",
            "https://github.com/CannObserv/status/",
            "https://github.com/CannObserv/st%61tus.git",
        ],
    )
    def test_the_key_is_spelled_as_git_asks(self, tmp_path: Path, url: str):
        """CR 4133: userinfo sits before the first `/`, so a path may hold
        `@`; and git matches the path decoded, trimmed and re-encoded, so
        the key is written that way or it never matches."""
        c = Clone(tmp_path, origin=url)
        assert c.install().returncode == 0
        assert c.install("--check").returncode == 0
        assert c.fill(url) == TOKEN
        c.install("--uninstall")
        assert "credential" not in c.config()

    def test_a_literal_key_from_before_is_replaced(self, tmp_path: Path):
        """A key an earlier version wrote unencoded never matched: stale."""
        url = "https://github.com/CannObserv/r@v2.git"
        c = Clone(tmp_path, origin=url)
        c.install()
        good = c.config()
        c.git(
            "config",
            "--rename-section",
            "credential.https://github.com/CannObserv/r%40v2.git",
            f"credential.{url}",
        )
        assert c.install("--check").returncode == 1
        c.install()
        assert c.config() == good
        assert c.fill(url) == TOKEN

    def test_another_host_is_refused(self, tmp_path: Path):
        """CR 4123: the helper answers for github.com only, so the installer
        doesn't claim success elsewhere."""
        c = Clone(tmp_path, origin="https://github.example.com/o/r.git")
        assert c.install().returncode == 2
        assert "credential" not in c.config()

    def test_a_non_ascii_path_is_quoted_for_sh(self, tmp_path: Path):
        """CR 4124: git runs the helper with sh, and dash has no $'...'."""
        c = Clone(tmp_path, name="jos\u00e9 proj")
        c.install()
        assert "$'" not in c.config()
        assert c.fill(ORIGIN) == TOKEN

    def test_check_never_prints_another_helpers_value(self, clone: Clone):
        """CR 4122: an inline helper can hold a literal secret."""
        clone.git(
            "config",
            "--global",
            "credential.https://gitlab.com.helper",
            "!f() { echo password=glpat_LITERALSECRET; }; f",
        )
        clone.install()
        r = clone.install("--check")
        assert "glpat_LITERALSECRET" not in r.stdout + r.stderr

    def test_uninstall_leaves_no_trace(self, clone: Clone):
        before = clone.config()
        clone.install()
        r = clone.install("--uninstall")
        assert r.returncode == 0 and "for 1 URL" in r.stdout, r
        assert clone.helpers() == []
        assert clone.config() == before

    def test_paths_with_spaces(self, tmp_path: Path):
        c = Clone(tmp_path, name="my proj")
        c.install()
        assert c.fill(ORIGIN) == TOKEN

    def test_a_linked_worktree_installs_the_primarys_paths(self, clone: Clone):
        wt = clone.tmp / "wt"
        clone.git("worktree", "add", "-q", "-b", "w", str(wt))
        r = clone.install(cwd=wt)
        assert r.returncode == 0, r
        assert str(wt) not in clone.config()
        clone.git("worktree", "remove", "--force", str(wt))
        assert clone.fill(ORIGIN) == TOKEN

    def test_a_path_inside_a_linked_worktree_is_named(self, clone: Clone):
        """CR 4135: with nothing in the primary checkout, the paths written
        are the worktree's, and they die with it."""
        (clone.root / "skills" / "using-github-cli").unlink()
        (clone.root / ".env").unlink()
        wt = clone.tmp / "wt"
        clone.git("worktree", "add", "-q", "-b", "w", str(wt))
        (wt / "skills").mkdir(exist_ok=True)
        (wt / "skills" / "using-github-cli").symlink_to(SKILL)
        (wt / ".env").write_text(f"GH_TOKEN={TOKEN}\n")
        r = clone.install(cwd=wt)
        assert r.returncode == 0, r
        assert "inside this linked worktree" in r.stderr + r.stdout, r
        check = clone.install("--check", cwd=wt)
        assert "inside this linked worktree" in check.stderr + check.stdout, check

    def test_the_primarys_paths_are_not_named(self, clone: Clone):
        wt = clone.tmp / "wt"
        clone.git("worktree", "add", "-q", "-b", "w", str(wt))
        r = clone.install(cwd=wt)
        assert "linked worktree" not in r.stderr + r.stdout, r

    def test_help(self, clone: Clone):
        r = clone.install("--help")
        assert r.returncode == 0 and "--uninstall" in r.stdout


# --- the gh-env hook's warning -------------------------------------------------


class TestTheHookNamesTheGap:
    def _hook(self, clone: Clone) -> subprocess.CompletedProcess:
        env_file = clone.tmp / "session-env"
        env_file.write_text("")
        fake_gh = clone.tmp / "gh"
        fake_gh.write_text("#!/bin/sh\necho 'gh version 2.106.1 (2026-12-01)'\n")
        fake_gh.chmod(0o755)
        r = subprocess.run(
            [BASH, str(HOOK)],
            cwd=clone.root,
            capture_output=True,
            text=True,
            env=_env(
                clone.home,
                CLAUDE_PROJECT_DIR=str(clone.root),
                CLAUDE_ENV_FILE=str(env_file),
                GH_ENV_GH=str(fake_gh),
            ),
            timeout=60,
        )
        assert r.returncode == 0, r
        assert TOKEN not in r.stdout + r.stderr
        return r

    def test_an_https_origin_with_no_helper_is_named(self, clone: Clone):
        r = self._hook(clone)
        assert "no credential helper" in r.stdout, r
        assert "install-git-credential.sh" in r.stdout, r

    def test_quiet_once_installed(self, clone: Clone):
        clone.install()
        assert "credential helper" not in self._hook(clone).stdout

    def test_quiet_when_the_host_has_one(self, clone: Clone):
        clone.git("config", "--global", "credential.helper", "!f() { :; }; f")
        assert "credential helper" not in self._hook(clone).stdout

    def test_quiet_for_another_host(self, tmp_path: Path):
        """CR 4132: the installer accepts github.com only, so advising it
        elsewhere would fail when followed."""
        c = Clone(tmp_path, origin="https://gitlab.com/CannObserv/status.git")
        assert "credential helper" not in self._hook(c).stdout

    def test_named_for_an_uppercase_host(self, tmp_path: Path):
        c = Clone(tmp_path, origin="https://GitHub.com/CannObserv/status.git")
        assert "no credential helper" in self._hook(c).stdout

    def test_quiet_once_installed_for_a_path_git_encodes(self, tmp_path: Path):
        """CR 4133: the hook asks with the URL as git spells it."""
        c = Clone(tmp_path, origin="https://github.com/CannObserv/r@v2.git")
        c.install()
        assert "credential helper" not in self._hook(c).stdout

    def test_both_scripts_spell_the_url_alike(self):
        """gh-env.sh carries a copy of the installer's git_url."""

        def body(path: Path) -> str:
            text = path.read_text()
            start = text.index("git_url() {")
            return text[start : text.index("\n}\n", start)]

        assert body(HOOK) == body(INSTALL)

    def test_quiet_for_ssh(self, tmp_path: Path):
        c = Clone(tmp_path, origin="git@github.com:CannObserv/status.git")
        assert "credential helper" not in self._hook(c).stdout

    def test_named_when_gh_token_is_inherited_too(self, clone: Clone):
        """CR 4130: a session started with GH_TOKEN set still hears about it."""
        env_file = clone.tmp / "session-env"
        r = subprocess.run(
            [BASH, str(HOOK)],
            cwd=clone.root,
            capture_output=True,
            text=True,
            env=_env(
                clone.home,
                CLAUDE_PROJECT_DIR=str(clone.root),
                CLAUDE_ENV_FILE=str(env_file),
                GH_TOKEN="ghp_inherited",
                GH_ENV_GH="/nonexistent",
            ),
            timeout=60,
        )
        assert r.returncode == 0 and "no credential helper" in r.stdout, r
        assert not env_file.exists() or "GH_TOKEN" not in env_file.read_text()

    def test_a_url_with_credentials_is_not_printed(self, tmp_path: Path):
        c = Clone(
            tmp_path, origin="https://u:secretpw@github.com/CannObserv/status.git"
        )
        r = self._hook(c)
        assert "secretpw" not in r.stdout + r.stderr
