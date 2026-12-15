"""The ship gate's advisory dead-code block (#377).

A uv repo with a `[tool.vulture]` table in its root `pyproject.toml` gets a
vulture scan after a passing test phase. The block reports and never decides:
no state of it moves the gate's exit code (D5). Variables, attributes and
imports are filtered out (D3), and any line vulture prints that is not a
finding means the scan failed. vulture 2.16 prints a syntax error on stderr
and still exits 3 when another file has findings, so the exit code alone
cannot prove the scan covered every file.

It also runs when the gate reuses a recorded pass. Otherwise the stamp hides
it exactly when an author re-gates a tree, and a vulture upgrade under an
unchanged tree would never show (decision 2 on #377).

Every tool is faked (`gate_fakes.py`). No API calls.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.structural.gate_fakes import fake_env

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE = REPO_ROOT / "skills" / "shipping-work" / "scripts" / "pre-ship.sh"

CONFIGURED = '[project]\nname = "demo-app"\n\n[tool.vulture]\npaths = ["src"]\n'
UNCONFIGURED = '[project]\nname = "demo-app"\n'

KEPT = [
    "src/app.py:3: unused function 'orphan' (60% confidence)",
    "src/app.py:9: unused class 'Gone' (60% confidence)",
    "src/app.py:12: unreachable code after 'return' (100% confidence)",
]
DROPPED = [
    "src/app.py:4: unused variable 'field' (60% confidence)",
    "src/app.py:5: unused attribute 'slot' (60% confidence)",
    "src/app.py:1: unused import 'os' (90% confidence)",
]
SYNTAX_ERROR = 'src/bad.py:1: invalid syntax at "def broken(:"'

NOT_INSTALLED = (
    "WARN: [tool.vulture] configured but vulture is not installed"
    " — dead-code check did not run"
)
SCAN_FAILED = "WARN: dead-code scan failed — check did not run"
CLEAN = "No new dead-code candidates."


def _git(repo: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(repo), *args], check=True, env=env)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "test")
    return repo


def _uv_repo(repo: Path, pyproject: str = CONFIGURED) -> Path:
    (repo / "pyproject.toml").write_text(pyproject)
    (repo / "uv.lock").write_text("version = 1\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text("def test_x(): pass\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "state")
    return repo


def _gate(
    repo: Path, out: list[str] | None = None, err: list[str] | None = None, **env: str
) -> subprocess.CompletedProcess:
    """Run the gate, with vulture printing `out` and `err`."""
    for name, lines in (("FAKE_VULTURE_OUT", out), ("FAKE_VULTURE_ERR", err)):
        if lines is not None:
            path = repo.parent / name.lower()
            path.write_text("".join(f"{line}\n" for line in lines))
            env[name] = str(path)
    return subprocess.run(
        ["bash", str(GATE)],
        cwd=repo,
        capture_output=True,
        text=True,
        env=fake_env(repo.parent / "fakebin", repo.parent / "tools.log", **env),
        timeout=120,
    )


def _uv_calls(repo: Path) -> list[list[str]]:
    log = repo.parent / "tools.log"
    if not log.exists():
        return []
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    return [c[1:] for c in calls if c[0] == "uv" and c[1:2] == ["run"]]


def _vulture_calls(repo: Path) -> list[list[str]]:
    return [c for c in _uv_calls(repo) if "vulture" in c]


def _probe_calls(repo: Path) -> list[list[str]]:
    return [c for c in _uv_calls(repo) if c[-1] == "import vulture"]


def _all(result: subprocess.CompletedProcess) -> str:
    return result.stdout + result.stderr


class TestStates:
    """One case per row of #377 §5; the gate exits 0 in every one."""

    def test_not_configured_says_nothing_and_runs_nothing(self, repo):
        _uv_repo(repo, UNCONFIGURED)
        result = _gate(repo, out=KEPT, FAKE_VULTURE="1", FAKE_VULTURE_RC="3")
        assert result.returncode == 0, _all(result)
        assert _vulture_calls(repo) == []
        assert _probe_calls(repo) == []
        assert "dead-code" not in _all(result).lower()
        assert "Dead code" not in _all(result)

    def test_a_vulture_table_further_down_is_still_configured(self, repo):
        """The table header is what turns it on, wherever it sits."""
        _uv_repo(
            repo,
            '[project]\nname = "demo-app"\n\n[tool.ruff]\nline-length = 88\n\n'
            '[tool.vulture]  # dead code\npaths = ["src"]\n',
        )
        result = _gate(repo, out=[], FAKE_VULTURE="1")
        assert result.returncode == 0, _all(result)
        assert len(_vulture_calls(repo)) == 1
        assert CLEAN in result.stdout

    def test_a_similarly_named_table_is_not_the_table(self, repo):
        _uv_repo(repo, UNCONFIGURED + '\n[tool.vulturex]\npaths = ["src"]\n')
        result = _gate(repo, out=KEPT, FAKE_VULTURE="1")
        assert result.returncode == 0, _all(result)
        assert _vulture_calls(repo) == []

    def test_configured_but_not_installed_warns(self, repo):
        _uv_repo(repo)
        result = _gate(repo, out=KEPT, FAKE_VULTURE_RC="3")
        assert result.returncode == 0, _all(result)
        assert NOT_INSTALLED in result.stderr
        assert _vulture_calls(repo) == []

    @pytest.mark.parametrize("rc", ["1", "2"])
    def test_a_vulture_error_is_a_failed_scan_with_its_output(self, repo, rc):
        _uv_repo(repo)
        result = _gate(
            repo,
            err=["Error: src could not be found."],
            FAKE_VULTURE="1",
            FAKE_VULTURE_RC=rc,
        )
        assert result.returncode == 0, _all(result)
        assert SCAN_FAILED in result.stderr
        assert "Error: src could not be found." in _all(result)
        assert CLEAN not in _all(result)

    def test_a_syntax_error_beside_findings_is_a_failed_scan(self, repo):
        """vulture 2.16: the syntax error goes to stderr, the findings to
        stdout, and the exit is 3, as for findings alone."""
        _uv_repo(repo)
        result = _gate(
            repo,
            out=KEPT,
            err=[SYNTAX_ERROR],
            FAKE_VULTURE="1",
            FAKE_VULTURE_RC="3",
        )
        assert result.returncode == 0, _all(result)
        assert SCAN_FAILED in result.stderr
        assert SYNTAX_ERROR in _all(result)
        assert "new dead-code candidate" not in _all(result)

    def test_findings_are_listed_without_the_dropped_kinds(self, repo):
        _uv_repo(repo)
        result = _gate(repo, out=KEPT + DROPPED, FAKE_VULTURE="1", FAKE_VULTURE_RC="3")
        assert result.returncode == 0, _all(result)
        assert "WARN: 3 new dead-code candidate(s)" in result.stderr
        for line in KEPT:
            assert line in result.stderr
        for line in DROPPED:
            assert line not in _all(result)
        assert "pruning-dead-code" in result.stderr
        assert "allowlist" in result.stderr

    def test_one_candidate(self, repo):
        _uv_repo(repo)
        result = _gate(repo, out=KEPT[:1], FAKE_VULTURE="1", FAKE_VULTURE_RC="3")
        assert "WARN: 1 new dead-code candidate(s)" in result.stderr

    def test_only_dropped_kinds_is_clean(self, repo):
        _uv_repo(repo)
        result = _gate(repo, out=DROPPED, FAKE_VULTURE="1", FAKE_VULTURE_RC="3")
        assert result.returncode == 0, _all(result)
        assert CLEAN in result.stdout
        assert "WARN" not in result.stderr

    def test_a_uv_warning_is_not_a_failed_scan(self, repo):
        """CR 4466: uv's own `warning:` lines share vulture's stderr; `-q`
        keeps them out, and a vulture syntax error still comes through."""
        _uv_repo(repo)
        result = _gate(repo, out=[], FAKE_VULTURE="1", FAKE_UV_WARNING="1")
        assert result.returncode == 0, _all(result)
        assert CLEAN in result.stdout

    def test_sort_by_size_findings_are_findings(self, repo):
        """CR 4467: `sort_by_size = true` appends `, N lines` inside the
        parentheses."""
        _uv_repo(repo)
        out = [
            "src/app.py:3: unused function 'orphan' (60% confidence, 3 lines)",
            "src/app.py:4: unused variable 'field' (60% confidence, 1 line)",
        ]
        result = _gate(repo, out=out, FAKE_VULTURE="1", FAKE_VULTURE_RC="3")
        assert "WARN: 1 new dead-code candidate(s)" in result.stderr
        assert out[0] in result.stderr

    def test_clean(self, repo):
        _uv_repo(repo)
        result = _gate(repo, out=[], FAKE_VULTURE="1")
        assert result.returncode == 0, _all(result)
        assert CLEAN in result.stdout
        assert len(_vulture_calls(repo)) == 1


class TestNeverDecides:
    def test_a_failing_suite_exits_1_and_never_reaches_the_block(self, repo):
        _uv_repo(repo)
        result = _gate(
            repo, out=KEPT, FAKE_VULTURE="1", FAKE_VULTURE_RC="3", FAKE_PYTEST_RC="1"
        )
        assert result.returncode == 1
        assert _vulture_calls(repo) == []
        assert _probe_calls(repo) == []

    def test_an_empty_suite_still_reaches_it(self, repo):
        """pytest's exit 5 is a pass to this gate (row 9)."""
        _uv_repo(repo)
        result = _gate(repo, out=[], FAKE_VULTURE="1", FAKE_PYTEST_RC="5")
        assert result.returncode == 0, _all(result)
        assert CLEAN in result.stdout

    def test_a_failing_composer_check_still_fails_the_gate(self, repo):
        """The block sits before composer and npm, and changes nothing
        after it."""
        (repo / "composer.json").write_text("{}\n")
        _uv_repo(repo)
        result = _gate(
            repo,
            out=KEPT,
            FAKE_VULTURE="1",
            FAKE_VULTURE_RC="3",
            FAKE_FAIL="validate",
        )
        assert result.returncode == 1
        assert "new dead-code candidate" in result.stderr


class TestUvArgs:
    def test_the_projects_uv_args_reach_the_probe_and_the_scan(self, repo):
        (repo / ".skills").mkdir()
        (repo / ".skills" / "pre-ship-uv-args").write_text("--group seed\n")
        _uv_repo(repo)
        result = _gate(repo, out=[], FAKE_VULTURE="1")
        assert result.returncode == 0, _all(result)
        (probe,) = _probe_calls(repo)
        (scan,) = _vulture_calls(repo)
        assert probe[:3] == ["run", "--group", "seed"]
        assert scan[:3] == ["run", "--group", "seed"]
        assert scan[3:] == ["-q", "vulture"]


class TestTheStampDoesNotHideIt:
    def test_a_reused_pass_still_runs_the_block(self, repo):
        _uv_repo(repo)
        first = _gate(repo, out=KEPT, FAKE_VULTURE="1", FAKE_VULTURE_RC="3")
        assert first.returncode == 0, _all(first)
        assert "already passed" not in first.stdout
        (repo.parent / "tools.log").unlink()
        second = _gate(repo, out=KEPT, FAKE_VULTURE="1", FAKE_VULTURE_RC="3")
        assert second.returncode == 0, _all(second)
        assert "already passed" in second.stdout
        assert not [c for c in _uv_calls(repo) if "pytest" in c]
        assert len(_vulture_calls(repo)) == 1
        assert "WARN: 3 new dead-code candidate(s)" in second.stderr

    def test_a_reused_pass_with_a_failed_scan_still_exits_0(self, repo):
        _uv_repo(repo)
        _gate(repo, out=[], FAKE_VULTURE="1")
        second = _gate(repo, err=[SYNTAX_ERROR], FAKE_VULTURE="1", FAKE_VULTURE_RC="1")
        assert "already passed" in second.stdout
        assert second.returncode == 0
        assert SCAN_FAILED in second.stderr

    def test_a_reused_pass_in_an_unconfigured_repo_says_nothing(self, repo):
        _uv_repo(repo, UNCONFIGURED)
        _gate(repo)
        (repo.parent / "tools.log").unlink()
        second = _gate(repo, FAKE_VULTURE="1")
        assert "already passed" in second.stdout
        assert _probe_calls(repo) == []
        assert _vulture_calls(repo) == []
        assert "dead-code" not in _all(second).lower()


def test_help_names_the_block():
    result = subprocess.run(
        ["bash", str(GATE), "--help"], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0
    assert "[tool.vulture]" in result.stdout
    assert "advisory" in result.stdout
