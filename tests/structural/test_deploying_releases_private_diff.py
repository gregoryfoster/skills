"""A closure report that holds private source says so in its first line (#847).

``co_pypi_closure_diff.py`` writes Markdown meant to be pasted into a pin's
commit or PR. Under ``--diff`` it adds code from co-pypi wheels, which are
private, and a consumer's repo may be public. So the warning is in the report
itself, not only on stderr: the report is what gets pasted. It appears only
when a diff does, since a warning on a report with no source in it would teach
people to ignore it.

These run the CLI on the fake wheels of the diff's own shipped test. They live
here, not in that test, so a consumer's copy of it stays as it is.
Portable: runs on macOS too.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import SKILL, clean_env

sys.dont_write_bytecode = True  # no __pycache__/ beside the skill's scripts

DIFF = SKILL / "assets" / "co-pypi" / "co_pypi_closure_diff.py"
SHIPPED_TEST = SKILL / "assets" / "co-pypi" / "test_co_pypi_closure_diff.py"
WARNING = "> **Contains private source** (`--diff`): don't post it in a public repo."


def _fakes():
    spec = importlib.util.spec_from_file_location("closure_diff_fakes", SHIPPED_TEST)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        "from co_core.models import changes\nfrom co_core.bus import streams\n"
    )
    _fakes()._two_versions(tmp_path / "wheels")
    return tmp_path


def run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    argv = [sys.executable, "-B", str(DIFF), *args, "--root", str(repo / "src")]
    argv += ["--package", "co-core", "--wheels", str(repo / "wheels")]
    result = subprocess.run(argv, capture_output=True, text=True, env=clean_env())
    assert result.returncode == 0, result.stderr
    return result


def test_a_report_with_a_diff_opens_with_the_warning(repo):
    report = run(repo, "1.0.0", "1.1.0", "--diff").stdout
    assert "```diff" in report
    assert report.splitlines()[:2] == [WARNING, ""]


def test_a_report_without_a_diff_has_no_warning(repo):
    report = run(repo, "1.0.0", "1.1.0").stdout
    assert "Contains private" not in report
    assert report.startswith("## Import closure, 1.0.0 → 1.1.0\n")


def test_diff_with_nothing_changed_has_no_warning(repo):
    plain = run(repo, "1.0.0", "1.0.0").stdout
    assert run(repo, "1.0.0", "1.0.0", "--diff").stdout == plain


def test_the_warning_and_the_diffs_are_all_that_diff_adds(repo):
    plain = run(repo, "1.0.0", "1.1.0").stdout
    full = run(repo, "1.0.0", "1.1.0", "--diff").stdout
    body = full.removeprefix(f"{WARNING}\n\n")
    head, limits = plain.rsplit("\n_Limits:", 1)
    assert body.startswith(head)
    assert body.endswith(f"\n_Limits:{limits}")


def test_the_flags_help_says_so():
    argv = [sys.executable, "-B", str(DIFF), "--help"]
    text = subprocess.run(argv, capture_output=True, text=True, check=True).stdout
    flag = " ".join(text.split("--diff", 2)[2].split())
    assert "private" in flag and "public repo" in flag
