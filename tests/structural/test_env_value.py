"""using-github-cli's env-value.sh: one value from a .env file, read as data (#334).

The GH_TOKEN hook's line runs this on every Bash call, and an agent runs it per
call for a cross-repo `GH_TOKEN_<REPO>`. It never sources the file, so nothing
in it executes, and it reads by the grammar the two parsers managing-skills
already ships use (doctor's `env_value`, the refresh hook's `_env_value`):
`export ` dropped, one layer of matching quotes dropped, the last assignment
winning. The parity class runs doctor's function on the same files.

Exit codes are the hook's to branch on: 0 printed, 1 absent or empty,
2 unreadable or bad usage.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
READER = REPO / "skills" / "using-github-cli" / "scripts" / "env-value.sh"
DOCTOR = REPO / "skills" / "managing-skills" / "scripts" / "doctor.sh"
BASH = shutil.which("bash") or "bash"


def _env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _read(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Bytes, decoded without newline translation, so a \r reads as itself."""
    r = subprocess.run(
        [BASH, str(READER), *args],
        capture_output=True,
        cwd=cwd,
        env=_env(),
        timeout=30,
    )
    return subprocess.CompletedProcess(
        r.args, r.returncode, r.stdout.decode(), r.stderr.decode()
    )


def _file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text)
    return path


CASES = [
    ("plain", "GH_TOKEN=abc\n", "abc"),
    ("export prefix", "export GH_TOKEN=abc\n", "abc"),
    ("double quotes", 'GH_TOKEN="a b"\n', "a b"),
    ("single quotes", "GH_TOKEN='a b'\n", "a b"),
    ("one layer only", "GH_TOKEN=\"'x'\"\n", "'x'"),
    ("last wins", "GH_TOKEN=one\nGH_TOKEN=two\n", "two"),
    ("leading space", "   GH_TOKEN=abc\n", "abc"),
    ("space before =", "GH_TOKEN =abc\n", "abc"),
    ("comment skipped", "# GH_TOKEN=no\nGH_TOKEN=yes\n", "yes"),
    ("prefix name is another key", "GH_TOKEN_X=no\nGH_TOKEN=yes\n", "yes"),
    ("an = in the value", "GH_TOKEN=a=b=c\n", "a=b=c"),
    ("no trailing newline", "GH_TOKEN=abc", "abc"),
    ("crlf", "GH_TOKEN=abc\r\n", "abc"),
]

# CR 4068: a trailing CR is dropped here and kept by doctor's parser, which
# would hand gh a token GitHub refuses. The managing-skills parsers follow in
# #756; until then parity is held on every other case.
PARITY_CASES = [c for c in CASES if c[0] != "crlf"]


class TestTheGrammar:
    @pytest.mark.parametrize(
        ("text", "want"), [c[1:] for c in CASES], ids=[c[0] for c in CASES]
    )
    def test_reads_by_the_shared_grammar(self, tmp_path: Path, text: str, want: str):
        r = _read("GH_TOKEN", str(_file(tmp_path, text)))
        assert (r.returncode, r.stdout, r.stderr) == (0, want, ""), r

    def test_a_cross_repo_name_is_its_own_key(self, tmp_path: Path):
        path = _file(tmp_path, "GH_TOKEN=a\nGH_TOKEN_X=b\n")
        assert _read("GH_TOKEN_X", str(path)).stdout == "b"

    def test_nothing_in_the_file_executes(self, tmp_path: Path):
        marker = tmp_path / "ran"
        path = _file(tmp_path, f'GH_TOKEN="$(touch {marker})"\n`touch {marker}`\n')
        r = _read("GH_TOKEN", str(path))
        assert r.returncode == 0 and r.stdout == f"$(touch {marker})", r
        assert not marker.exists()

    def test_a_key_is_not_a_pattern(self, tmp_path: Path):
        path = _file(tmp_path, "GHXTOKEN=no\n")
        assert _read("GH.TOKEN", str(path)).returncode == 2


class TestExitCodes:
    def test_absent_is_1(self, tmp_path: Path):
        r = _read("GH_TOKEN", str(_file(tmp_path, "OTHER=1\n")))
        assert (r.returncode, r.stdout, r.stderr) == (1, "", ""), r

    def test_empty_is_1(self, tmp_path: Path):
        r = _read("GH_TOKEN", str(_file(tmp_path, "GH_TOKEN=x\nGH_TOKEN=\n")))
        assert (r.returncode, r.stdout) == (1, ""), r

    def test_a_missing_file_is_2_and_quiet(self, tmp_path: Path):
        r = _read("GH_TOKEN", str(tmp_path / "nope"))
        assert (r.returncode, r.stdout, r.stderr) == (2, "", ""), r

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a 000 file")
    def test_an_unreadable_file_is_2(self, tmp_path: Path):
        path = _file(tmp_path, "GH_TOKEN=x\n")
        path.chmod(0)
        try:
            r = _read("GH_TOKEN", str(path))
        finally:
            path.chmod(0o600)
        assert (r.returncode, r.stdout) == (2, ""), r

    @pytest.mark.parametrize("args", [(), ("A", "B", "C"), ("",), ("1BAD",)])
    def test_bad_usage_is_2(self, args: tuple[str, ...]):
        r = _read(*args)
        assert r.returncode == 2 and r.stdout == "", r
        assert "usage" in r.stderr.lower(), r


class TestTheDefaultFile:
    def _repo(self, tmp_path: Path) -> Path:
        repo = tmp_path / "repo"
        repo.mkdir()
        for args in (
            ["init", "-q"],
            [
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@t",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "x",
            ],
        ):
            subprocess.run(
                ["git", *args], cwd=repo, check=True, env=_env(), capture_output=True
            )
        (repo / ".env").write_text("GH_TOKEN=primary\n")
        return repo

    def test_the_working_directorys_env(self, tmp_path: Path):
        repo = self._repo(tmp_path)
        assert _read("GH_TOKEN", cwd=repo).stdout == "primary"

    def test_a_linked_worktree_reads_the_primarys(self, tmp_path: Path):
        repo = self._repo(tmp_path)
        wt = tmp_path / "wt"
        subprocess.run(
            ["git", "worktree", "add", "-q", "-b", "w", str(wt)],
            cwd=repo,
            check=True,
            env=_env(),
            capture_output=True,
        )
        assert _read("GH_TOKEN", cwd=wt).stdout == "primary"

    def test_a_submodule_never_reads_beside_its_git_dir(self, tmp_path: Path):
        """CR 4070: a submodule's common dir is <super>/.git/modules/<name>.
        Its parent is git's own store, not a checkout, so no .env is read
        from there."""
        src = self._repo(tmp_path)
        sup = tmp_path / "sup"
        sup.mkdir()
        for args in (
            ["init", "-q"],
            [
                "-c",
                "protocol.file.allow=always",
                "submodule",
                "add",
                "-q",
                str(src),
                "sub",
            ],
        ):
            subprocess.run(
                ["git", *args], cwd=sup, check=True, env=_env(), capture_output=True
            )
        (sup / ".git" / "modules" / ".env").write_text("GH_TOKEN=git-store\n")
        assert _read("GH_TOKEN", cwd=sup / "sub").returncode == 2

    def test_outside_a_repository_with_no_env_is_2(self, tmp_path: Path):
        assert _read("GH_TOKEN", cwd=tmp_path).returncode == 2


class TestParityWithDoctor:
    """The same files, read by doctor's env_value and by this script."""

    def _doctor_env_value(self) -> str:
        m = re.search(r"^env_value\(\) \{\n.*?^\}\n", DOCTOR.read_text(), re.M | re.S)
        assert m, "doctor.sh has no env_value() at column 0"
        return m.group(0)

    @pytest.mark.parametrize(
        "text", [c[1] for c in PARITY_CASES], ids=[c[0] for c in PARITY_CASES]
    )
    def test_the_same_answer(self, tmp_path: Path, text: str):
        path = _file(tmp_path, text)
        theirs = subprocess.run(
            [
                BASH,
                "-c",
                self._doctor_env_value() + 'env_value "$1" GH_TOKEN',
                "_",
                str(path),
            ],
            capture_output=True,
            timeout=30,
        )
        assert _read("GH_TOKEN", str(path)).stdout == theirs.stdout.decode()
