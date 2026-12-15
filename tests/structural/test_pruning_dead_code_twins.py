"""The dead-code kind filter is one definition in two copies (#377 §4).

`dead_code_filter` lives in the ship gate (`shipping-work/scripts/pre-ship.sh`)
and in `pruning-dead-code/scripts/scan.sh`, copied, not shared. Under D4 the
gate does not call the skill, because a consumer that links only some of the
skill's files would then lose the check without a word. A copy drifts unless
something holds it, so this feeds one vulture stream through both, end to end,
and requires them to classify every line the same way. That is the stronger pin
`test_heredoc_twins.py` prefers where the behaviour can be exercised.

Both run under the same fake `uv` (`gate_fakes.py`). No API calls.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.structural.gate_fakes import fake_env

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE = REPO_ROOT / "skills" / "shipping-work" / "scripts" / "pre-ship.sh"
SCAN = REPO_ROOT / "skills" / "pruning-dead-code" / "scripts" / "scan.sh"

# Every kind vulture 2.16 reports (core.py, reachability.py), `sort_by_size`'s
# `, N lines` suffix (CR 4467), two paths with awkward characters, a blank
# line and a CRLF line. Kept: everything but variables, attributes and imports.
STREAM = [
    ("pkg/a.py:3: unused function 'f' (60% confidence)", True),
    ("pkg/a.py:4: unused variable 'x' (60% confidence)", False),
    ("pkg/a.py:5: unused attribute 'y' (60% confidence)", False),
    ("pkg/a.py:1: unused import 'os' (90% confidence)", False),
    ("pkg/a.py:9: unused class 'C' (60% confidence)", True),
    ("pkg/a.py:10: unused method 'm' (60% confidence)", True),
    ("pkg/a.py:11: unused property 'p' (60% confidence)", True),
    ("pkg/a.py:12: unreachable code after 'return' (100% confidence)", True),
    ("pkg/a.py:13: unsatisfiable 'if' condition (100% confidence)", True),
    ("pkg/a.py:14: unsatisfiable 'ternary' condition (100% confidence)", True),
    ("pkg/a.py:15: unreachable 'else' block (100% confidence)", True),
    ("pkg/a.py:16: unreachable 'else' expression (100% confidence)", True),
    ("pkg/a.py:17: redundant if-condition (100% confidence)", True),
    ("pkg/a.py:18: unused function 'big' (60% confidence, 12 lines)", True),
    ("pkg/a.py:19: unused variable 'v' (100% confidence, 1 line)", False),
    ("pkg/sub dir/b.py:2: unused function 'g' (60% confidence)", True),
    ("pkg/c:d.py:7: unused variable 'z' (60% confidence)", False),
    ("", None),
    ("pkg/e.py:2: unused function 'h' (60% confidence)\r", True),
]

# Each is a line no finding looks like; any one of them fails the scan.
NOT_FINDINGS = [
    'pkg/bad.py:1: invalid syntax at "def broken(:"',
    "Error: /x/pkg could not be found.",
    "Please pass at least one file or directory",
    "pkg/a.py:3: unused function 'f'",
    "pkg/a.py: unused function 'f' (60% confidence)",
    "pkg/a.py:3: unused function 'f' (sixty% confidence)",
    "pkg/a.py:3: unused function 'f' (60% confidence, many lines)",
    "Scanning: pkg/a.py",
]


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
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo-app"\n\n[tool.vulture]\npaths = ["pkg"]\n'
    )
    (repo / "uv.lock").write_text("version = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "state")
    return repo


def _run(script: Path, repo: Path, out: str, err: str, rc: str, *args: str):
    (repo.parent / "out").write_text(out, newline="")
    (repo.parent / "err").write_text(err, newline="")
    env = fake_env(
        repo.parent / "fakebin",
        repo.parent / "tools.log",
        FAKE_VULTURE="1",
        FAKE_VULTURE_OUT=str(repo.parent / "out"),
        FAKE_VULTURE_ERR=str(repo.parent / "err"),
        FAKE_VULTURE_RC=rc,
        GATE_STAMP="off",
        FAKE_UV_WARNING="1",
    )
    return subprocess.run(
        ["bash", str(script), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def _gate_kept(result: subprocess.CompletedProcess) -> list[str] | None:
    """The candidates the gate listed, or None when it said the scan failed."""
    assert result.returncode == 0, result.stdout + result.stderr
    if "dead-code scan failed" in result.stderr:
        return None
    if "No new dead-code candidates." in result.stdout:
        return []
    lines = result.stderr.splitlines()
    start = next(i for i, ln in enumerate(lines) if "new dead-code candidate" in ln)
    return [ln.strip() for ln in lines[start + 1 :] if "% confidence)" in ln]


def _scan_kept(result: subprocess.CompletedProcess) -> list[str] | None:
    if result.returncode == 2:
        return None
    assert result.returncode in (0, 1), result.stdout + result.stderr
    return [ln.strip() for ln in result.stdout.splitlines() if "% confidence)" in ln]


def _stream(lines: list[str]) -> str:
    return "".join(f"{line}\n" for line in lines)


def test_the_stream_is_classified_the_same_by_both(repo):
    out = _stream([line for line, _ in STREAM])
    expected = [line.rstrip("\r") for line, keep in STREAM if keep]
    gate = _gate_kept(_run(GATE, repo, out, "", "3"))
    scan = _scan_kept(_run(SCAN, repo, out, "", "3"))
    assert gate == expected
    assert scan == expected


@pytest.mark.parametrize("bad", NOT_FINDINGS)
@pytest.mark.parametrize("where", ["stdout", "stderr"])
def test_a_line_that_is_not_a_finding_fails_both(repo, bad, where):
    good = _stream([STREAM[0][0]])
    out, err = (good + bad + "\n", "") if where == "stdout" else (good, bad + "\n")
    assert _gate_kept(_run(GATE, repo, out, err, "3")) is None
    assert _scan_kept(_run(SCAN, repo, out, err, "3")) is None


@pytest.mark.parametrize("rc", ["1", "2", "4"])
def test_an_exit_other_than_0_or_3_fails_both(repo, rc):
    out = _stream([STREAM[0][0]])
    assert _gate_kept(_run(GATE, repo, out, "", rc)) is None
    assert _scan_kept(_run(SCAN, repo, out, "", rc)) is None


def test_json_normalises_every_kind(repo):
    """CR 4475: every message vulture 2.16 prints gets a short kind."""
    out = _stream([line for line, keep in STREAM if keep])
    result = _run(SCAN, repo, out, "", "3", "--json")
    assert result.returncode == 1, result.stdout + result.stderr
    kinds = {row["kind"] for row in json.loads(result.stdout)}
    assert kinds == {
        "function",
        "class",
        "method",
        "property",
        "unreachable code",
        "unsatisfiable condition",
        "redundant condition",
    }


def test_the_two_copies_are_still_two():
    """The pin is only worth having while the copies exist: if one script
    ever sources the other, this file's premise is gone and it should go."""
    for script in (GATE, SCAN):
        assert "dead_code_filter() {" in script.read_text(), script
