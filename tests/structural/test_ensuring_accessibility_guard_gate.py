"""`a11y-gate.sh`: run the contract's `ship` guards when a change needs them (#790).

Release 2 decision 7. power-map's wrapper (`scripts/pre-ship.sh` with
`scripts/pre-ship-a11y-paths`, read-only) runs its two slow tiers only when a
change touches a listed path, and reads each tier's verdict rather than its
exit code alone. This ports that skeleton, with the contract as the one list:

- **when:** a changed path (merge-base to `HEAD`, the working tree, and
  untracked files) under a `trigger:` entry runs them; `PRE_SHIP_A11Y=on`
  forces it; a change it can't measure, or a contract with no `trigger:`,
  runs them anyway;
- **which:** every `guard:` row whose runs-at is `ship`, as `bash -c` from
  the repo root;
- **verdict:** exit 0 with no `N passed` line is **vacuous**, a failure; exit
  5 (pytest collected nothing) is vacuous too; exit 1 reporting errors and no
  failed test is **infra**; any other exit is infra. Infra wins: exit 2.
  Otherwise any failure is exit 1.

`guard` copies it beside `read-contract.sh` into `scripts/a11y/`; these tests
run that layout in throwaway repos.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "ensuring-accessibility"
GATE = SKILL / "assets" / "guard" / "a11y-gate.sh"
READER = SKILL / "scripts" / "read-contract.sh"

OPEN = "<!-- a11y:contract -->"
CLOSE = "<!-- /a11y:contract -->"


def _env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for k in ("PRE_SHIP_A11Y", "PRE_SHIP_A11Y_BASE"):
        env.pop(k, None)
    env.update(
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@example.invalid",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.invalid",
    )
    env.update(extra)
    return env


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_env(),
    ).stdout.strip()


def _contract(guards, triggers=("src/templates/", "src/app.py")) -> str:
    lines = ["- target: WCAG 2.2 AA", "- surface: jinja"]
    lines += [f"- trigger: {t}" for t in triggers]
    lines += [f"- guard: {g}" for g in guards]
    return "# Accessibility\n\n" + "\n".join([OPEN, *lines, CLOSE]) + "\n"


@pytest.fixture
def make(tmp_path):
    def _make(guards, triggers=("src/templates/", "src/app.py")) -> tuple[Path, str]:
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(
            ["git", "init", "-q", "-b", "main", str(repo)], check=True, env=_env()
        )
        (repo / "scripts" / "a11y").mkdir(parents=True)
        shutil.copy(GATE, repo / "scripts" / "a11y" / "a11y-gate.sh")
        shutil.copy(READER, repo / "scripts" / "a11y" / "read-contract.sh")
        (repo / "docs").mkdir()
        (repo / "docs" / "ACCESSIBILITY.md").write_text(_contract(guards, triggers))
        (repo / "src" / "templates").mkdir(parents=True)
        (repo / "src" / "templates" / "a.html").write_text("<p>a</p>\n")
        (repo / "src" / "app.py").write_text("x = 1\n")
        (repo / "README.md").write_text("r\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "base")
        base = _git(repo, "rev-parse", "HEAD")
        return repo, base

    return _make


def _gate(repo: Path, *args: str, **env) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "scripts/a11y/a11y-gate.sh", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_env(**env),
    )


def _rows(r) -> list:
    return [line.split("\t") for line in r.stdout.splitlines()]


def _change(repo: Path, rel: str, commit: bool = True) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(p.read_text() + "more\n" if p.exists() else "new\n")
    if commit:
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "change")


PASS = 'browser | ship | touch ran && echo "3 passed in 1.2s"'


class TestWhen:
    def test_a_committed_change_under_a_prefix_runs_the_ship_guards(self, make):
        repo, base = make([PASS])
        _change(repo, "src/templates/sub/b.html")
        r = _gate(repo, PRE_SHIP_A11Y_BASE=base)
        assert r.returncode == 0, r.stderr
        rows = _rows(r)
        assert (
            rows[0][:2] == ["decision", "run"]
            and "src/templates/sub/b.html" in rows[0][2]
        )
        assert rows[1][:3] == ["guard", "browser", "passed"]
        assert (repo / "ran").exists()

    def test_a_change_elsewhere_skips_them(self, make):
        repo, base = make([PASS])
        _change(repo, "README.md")
        r = _gate(repo, PRE_SHIP_A11Y_BASE=base)
        assert r.returncode == 0, r.stderr
        assert _rows(r) == [["decision", "skip", "no change under a trigger path"]]
        assert not (repo / "ran").exists()

    def test_an_exact_trigger_matches_only_that_path(self, make):
        repo, base = make([PASS])
        _change(repo, "src/app.py.bak")
        assert _rows(_gate(repo, PRE_SHIP_A11Y_BASE=base))[0][1] == "skip"
        _change(repo, "src/app.py")
        assert _rows(_gate(repo, PRE_SHIP_A11Y_BASE=base))[0][1] == "run"

    def test_working_tree_and_untracked_changes_count(self, make):
        repo, base = make([PASS])
        _change(repo, "src/templates/a.html", commit=False)
        assert _rows(_gate(repo, PRE_SHIP_A11Y_BASE=base))[0][1] == "run"
        _git(repo, "checkout", "-q", "--", "src/templates/a.html")
        _change(repo, "src/templates/new.html", commit=False)
        assert _rows(_gate(repo, PRE_SHIP_A11Y_BASE=base))[0][1] == "run"

    def test_forced_runs_without_a_change(self, make):
        repo, base = make([PASS])
        r = _gate(repo, PRE_SHIP_A11Y_BASE=base, PRE_SHIP_A11Y="on")
        assert _rows(r)[0] == ["decision", "run", "forced by PRE_SHIP_A11Y=on"]

    def test_an_unmeasurable_change_runs_them_anyway(self, make):
        repo, _ = make([PASS])
        r = _gate(repo, PRE_SHIP_A11Y_BASE="no-such-ref")
        assert r.returncode == 0, r.stderr
        assert (
            _rows(r)[0][:2] == ["decision", "run"] and "can't measure" in _rows(r)[0][2]
        )

    def test_no_origin_and_no_base_runs_them_anyway(self, make):
        repo, _ = make([PASS])
        assert _rows(_gate(repo))[0][:2] == ["decision", "run"]

    def test_a_contract_with_no_trigger_runs_them_every_time(self, make):
        repo, base = make([PASS], triggers=())
        r = _gate(repo, PRE_SHIP_A11Y_BASE=base)
        assert _rows(r)[0] == ["decision", "run", "the contract has no trigger: lines"]

    def test_no_ship_guard_is_a_no_op(self, make):
        repo, base = make(["lint | commit | touch ran && echo '1 passed'"])
        _change(repo, "src/app.py")
        r = _gate(repo, PRE_SHIP_A11Y_BASE=base)
        assert r.returncode == 0
        assert _rows(r) == [["decision", "skip", "the contract has no ship guard"]]
        assert not (repo / "ran").exists()


class TestVerdict:
    def _one(self, make, cmd):
        repo, base = make([f"browser | ship | {cmd}", "lint | commit | touch lint-ran"])
        return _gate(repo, PRE_SHIP_A11Y="on"), repo

    def test_only_ship_guards_run(self, make):
        r, repo = self._one(make, 'echo "1 passed"')
        assert r.returncode == 0 and not (repo / "lint-ran").exists()

    def test_exit_0_with_nothing_passed_is_vacuous(self, make):
        r, _ = self._one(make, "true")
        assert r.returncode == 1 and _rows(r)[1][2] == "vacuous"

    def test_exit_5_is_vacuous(self, make):
        r, _ = self._one(make, 'echo "no tests ran"; exit 5')
        assert r.returncode == 1 and _rows(r)[1][2] == "vacuous"

    def test_a_failed_test_is_failed(self, make):
        r, _ = self._one(make, 'echo "1 failed, 2 passed"; exit 1')
        assert r.returncode == 1 and _rows(r)[1][2] == "failed"
        assert "1 failed" in r.stderr

    def test_errors_without_a_failure_are_infra(self, make):
        r, _ = self._one(make, 'echo "2 errors in 0.3s"; exit 1')
        assert r.returncode == 2 and _rows(r)[1][2] == "infra"

    def test_any_other_exit_is_infra(self, make):
        r, _ = self._one(make, "exit 4")
        assert r.returncode == 2 and _rows(r)[1][2] == "infra"

    def test_infra_wins_over_a_failure_and_every_guard_runs(self, make):
        repo, _ = make(
            ['browser | ship | echo "1 failed"; exit 1', "render | ship | exit 3"]
        )
        r = _gate(repo, PRE_SHIP_A11Y="on")
        assert r.returncode == 2
        assert [row[2] for row in _rows(r)[1:]] == ["failed", "infra"]

    def test_the_command_runs_from_the_repo_root(self, make):
        repo, _ = make(['browser | ship | test -f README.md && echo "1 passed"'])
        sub = repo / "src"
        r = subprocess.run(
            ["bash", "../scripts/a11y/a11y-gate.sh"],
            cwd=sub,
            capture_output=True,
            text=True,
            env=_env(PRE_SHIP_A11Y="on"),
        )
        assert r.returncode == 0, r.stdout + r.stderr


class TestInterface:
    def test_help(self, make):
        repo, _ = make([PASS])
        r = _gate(repo, "--help")
        assert (
            r.returncode == 0 and "PRE_SHIP_A11Y" in r.stdout and "trigger" in r.stdout
        )

    def test_an_unknown_argument_is_exit_2(self, make):
        repo, _ = make([PASS])
        assert _gate(repo, "--nope").returncode == 2

    def test_no_contract_is_exit_2(self, make):
        repo, _ = make([PASS])
        (repo / "docs" / "ACCESSIBILITY.md").unlink()
        r = _gate(repo, PRE_SHIP_A11Y="on")
        assert r.returncode == 2 and "style" in r.stderr

    def test_a_missing_reader_is_exit_2(self, make):
        repo, _ = make([PASS])
        (repo / "scripts" / "a11y" / "read-contract.sh").unlink()
        r = _gate(repo, PRE_SHIP_A11Y="on")
        assert r.returncode == 2 and "read-contract.sh" in r.stderr

    def test_an_unknown_force_value_is_exit_2(self, make):
        repo, _ = make([PASS])
        assert _gate(repo, PRE_SHIP_A11Y="yes").returncode == 2


class TestCodeReview:
    """CR 5334 and 5340 (#790 release 2)."""

    def test_5334_a_long_change_list_is_not_a_broken_pipe(self, make):
        # The match sorts first and 6,000 paths follow it: an awk that exits
        # on the first hit leaves tr writing into a closed pipe.
        repo, base = make([PASS], triggers=("a/",))
        (repo / "a").mkdir()
        (repo / "a" / "new.html").write_text("<p>n</p>\n")
        many = repo / "zz"
        many.mkdir()
        for i in range(6000):
            (many / f"f{i:05d}-{'x' * 40}.txt").write_text("x")
        r = _gate(repo, PRE_SHIP_A11Y_BASE=base)
        assert r.returncode == 0, r.stderr
        assert _rows(r)[0][:2] == ["decision", "run"]

    def _pytest_guard(self, make, tmp_path, body: str) -> subprocess.CompletedProcess:
        cmd = (
            f"{sys.executable} -m pytest -qq -p no:cacheprovider -p no:xdist t_guard.py"
        )
        repo, _ = make([f"browser | ship | {cmd}"])
        (repo / "t_guard.py").write_text(body)
        env = nested_pytest_env(tmp_path, _env(PRE_SHIP_A11Y="on"))
        return subprocess.run(
            ["bash", "scripts/a11y/a11y-gate.sh"],
            cwd=repo,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_5340_a_quiet_green_pytest_is_passed(self, make, tmp_path):
        r = self._pytest_guard(make, tmp_path, "def test_ok():\n    assert True\n")
        assert r.returncode == 0, r.stdout + r.stderr
        assert _rows(r)[1][2] == "passed"

    def test_5340_a_quiet_failing_pytest_is_failed(self, make, tmp_path):
        r = self._pytest_guard(make, tmp_path, "def test_no():\n    assert False\n")
        assert r.returncode == 1 and _rows(r)[1][2] == "failed"

    def test_5340_a_quiet_all_skipped_pytest_is_vacuous(self, make, tmp_path):
        body = "import pytest\n\ndef test_s():\n    pytest.skip('no browser')\n"
        r = self._pytest_guard(make, tmp_path, body)
        assert r.returncode == 1 and _rows(r)[1][2] == "vacuous"

    def test_5340_a_fixture_error_is_infra(self, make, tmp_path):
        body = (
            "import pytest\n\n@pytest.fixture\ndef db():\n    raise RuntimeError('no db')\n\n"
            "def test_x(db):\n    pass\n"
        )
        r = self._pytest_guard(make, tmp_path, body)
        assert r.returncode == 2 and _rows(r)[1][2] == "infra"

    def test_5340_a_playwright_setup_error_is_infra(self, make):
        repo, _ = make(
            [
                'browser | ship | echo "Error: Process from config.webServer was not able to start."; exit 1'
            ]
        )
        r = _gate(repo, PRE_SHIP_A11Y="on")
        assert r.returncode == 2 and _rows(r)[1][2] == "infra"
