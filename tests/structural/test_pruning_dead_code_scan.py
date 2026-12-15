"""pruning-dead-code's `scan.sh`, against real vulture on fixture packages (#377).

`scan.sh` runs `uv run vulture` with the project's own `[tool.vulture]` and
applies the kind filter. Here `uv` is a pass-through shim onto this
interpreter, so the vulture is the real one pinned in requirements-test.txt
(`vulture==2.16`) and nothing is fetched. Without it installed every test here
skips, and says how to install it.

Exit codes: 0 clean, 1 findings, 2 tooling. `--json` prints one object per
finding, and `--attribute` names the commit that most likely orphaned each
named one.

No API calls.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip(
    "vulture",
    reason="vulture is not installed: pip install -r requirements-test.txt",
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN = REPO_ROOT / "skills" / "pruning-dead-code" / "scripts" / "scan.sh"

# `uv run [opts] <tool> ...` → this interpreter. NO_VULTURE makes the import
# probe fail, as it does when vulture isn't a dev dependency.
SHIM = r"""import os, sys
argv = sys.argv[1:]
if argv[:1] == ["--version"]:
    print("uv 0.0.0-shim")
    sys.exit(0)
assert argv[0] == "run", argv
i = next(i for i, a in enumerate(argv) if a in ("python", "vulture"))
tool, rest = argv[i], argv[i + 1:]
if os.environ.get("UV_WARNING") and "-q" not in argv[:i]:
    sys.stderr.write("warning: `VIRTUAL_ENV=/x/.venv` does not match the project\n")
if os.environ.get("NO_VULTURE") and (tool == "vulture" or rest == ["-c", "import vulture"]):
    sys.exit(1)
if tool == "vulture":
    rest = ["-m", "vulture", *rest]
os.execv(sys.executable, [sys.executable, *rest])
"""
LAUNCHER = '#!/bin/sh\nexec "$SHIM_PYTHON" "$SHIM_PY" "$@"\n'

CONFIG = '[project]\nname = "demo"\n\n[tool.vulture]\npaths = ["pkg"]\n'

LIVE = """\
from dataclasses import dataclass


@dataclass
class Model:
    field: int


def used():
    return Model(field=1)


print(used())
"""

DEAD = (
    LIVE
    + """

def orphan():
    return 1
"""
)


def _git_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_git_env(),
    ).stdout.strip()


def _commit(repo: Path, msg: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)
    return _git(repo, "rev-parse", "--short", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "test")
    (repo / "pyproject.toml").write_text(CONFIG)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv.py").write_text(SHIM)
    (bin_dir / "uv").write_text(LAUNCHER)
    (bin_dir / "uv").chmod(0o755)
    return repo


def _scan(repo: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    full = _git_env()
    full.update(
        PATH=f"{repo.parent / 'bin'}{os.pathsep}/usr/bin:/bin",
        SHIM_PYTHON=sys.executable,
        SHIM_PY=str(repo.parent / "bin" / "uv.py"),
        **env,
    )
    return subprocess.run(
        ["bash", str(SCAN), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=full,
        timeout=120,
    )


def _out(result: subprocess.CompletedProcess) -> str:
    return result.stdout + result.stderr


class TestExitCodes:
    def test_clean_is_0_and_fields_are_filtered(self, repo):
        (repo / "pkg" / "__init__.py").write_text(LIVE)
        _commit(repo, "live")
        result = _scan(repo)
        assert result.returncode == 0, _out(result)
        assert "field" not in result.stdout

    def test_findings_are_1(self, repo):
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        _commit(repo, "dead")
        result = _scan(repo)
        assert result.returncode == 1, _out(result)
        assert "unused function 'orphan'" in result.stdout
        assert "unused variable" not in result.stdout

    def test_a_syntax_error_beside_findings_is_2(self, repo):
        """vulture exits 3 here, as for findings alone; the stderr line is
        what tells them apart."""
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        (repo / "pkg" / "bad.py").write_text("def broken(:\n")
        _commit(repo, "bad")
        result = _scan(repo)
        assert result.returncode == 2, _out(result)
        assert "invalid syntax" in _out(result)

    def test_not_configured_is_2(self, repo):
        (repo / "pyproject.toml").write_text('[project]\nname = "demo"\n')
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        _commit(repo, "unconfigured")
        result = _scan(repo)
        assert result.returncode == 2
        assert "[tool.vulture]" in result.stderr

    def test_no_paths_is_2(self, repo):
        (repo / "pyproject.toml").write_text(
            '[project]\nname = "demo"\n\n[tool.vulture]\nmin_confidence = 60\n'
        )
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        _commit(repo, "no paths")
        result = _scan(repo)
        assert result.returncode == 2, _out(result)

    def test_vulture_not_installed_is_2(self, repo):
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        _commit(repo, "dead")
        result = _scan(repo, NO_VULTURE="1")
        assert result.returncode == 2
        assert "not installed" in result.stderr

    def test_a_uv_warning_is_not_a_failed_scan(self, repo):
        """CR 4466: uv's warnings share vulture's stderr unless `-q`."""
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        _commit(repo, "dead")
        result = _scan(repo, UV_WARNING="1")
        assert result.returncode == 1, _out(result)

    def test_sort_by_size_is_still_read(self, repo):
        """CR 4467: `sort_by_size` appends `, N lines` to each finding."""
        (repo / "pyproject.toml").write_text(CONFIG + "sort_by_size = true\n")
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        _commit(repo, "dead")
        result = _scan(repo, "--json")
        assert result.returncode == 1, _out(result)
        (row,) = json.loads(result.stdout)
        assert (row["name"], row["confidence"]) == ("orphan", 60)

    def test_an_unknown_flag_is_2(self, repo):
        assert _scan(repo, "--bogus").returncode == 2


class TestJson:
    def test_the_shape(self, repo):
        body = DEAD + "\n\nclass Unused:\n    pass\n"
        (repo / "pkg" / "__init__.py").write_text(body)
        _commit(repo, "dead")
        result = _scan(repo, "--json")
        assert result.returncode == 1, _out(result)
        rows = json.loads(result.stdout)
        assert {r["name"] for r in rows} == {"orphan", "Unused"}
        orphan = next(r for r in rows if r["name"] == "orphan")
        assert orphan == {
            "kind": "function",
            "name": "orphan",
            "file": "pkg/__init__.py",
            "line": DEAD.splitlines().index("def orphan():") + 1,
            "confidence": 60,
        }

    def test_clean_is_an_empty_list(self, repo):
        (repo / "pkg" / "__init__.py").write_text(LIVE)
        _commit(repo, "live")
        result = _scan(repo, "--json")
        assert result.returncode == 0, _out(result)
        assert json.loads(result.stdout) == []

    def test_unreachable_code_has_a_kind_and_no_name(self, repo):
        (repo / "pkg" / "__init__.py").write_text(
            LIVE + "\n\ndef early():\n    return 1\n    print('never')\n\n\nearly()\n"
        )
        _commit(repo, "unreachable")
        result = _scan(repo, "--json")
        assert result.returncode == 1, _out(result)
        (row,) = json.loads(result.stdout)
        assert row["kind"] == "unreachable code"
        assert row["name"] is None
        assert row["confidence"] == 100


class TestAttribute:
    def test_names_the_commit_that_removed_the_last_caller(self, repo):
        lib = "def helper():\n    return 1\n"
        (repo / "pkg" / "__init__.py").write_text("")
        (repo / "pkg" / "lib.py").write_text(lib)
        (repo / "pkg" / "app.py").write_text(
            "from pkg.lib import helper\n\nprint(helper())\n"
        )
        _commit(repo, "a caller")
        (repo / "pkg" / "app.py").write_text("print(2)\n")
        removed = _commit(repo, "the caller goes")
        result = _scan(repo, "--json", "--attribute")
        assert result.returncode == 1, _out(result)
        (row,) = [r for r in json.loads(result.stdout) if r["name"] == "helper"]
        assert row["likely_orphaned_by"] == removed

    def test_plain_output_carries_the_attribution_too(self, repo):
        (repo / "pkg" / "__init__.py").write_text("")
        (repo / "pkg" / "lib.py").write_text("def helper():\n    return 1\n")
        (repo / "pkg" / "app.py").write_text(
            "from pkg.lib import helper\n\nprint(helper())\n"
        )
        _commit(repo, "a caller")
        (repo / "pkg" / "app.py").write_text("print(2)\n")
        removed = _commit(repo, "the caller goes")
        result = _scan(repo, "--attribute")
        assert result.returncode == 1, _out(result)
        line = next(ln for ln in result.stdout.splitlines() if "'helper'" in ln)
        assert f"likely orphaned by {removed}" in line

    def test_a_glob_character_in_the_path_excludes_only_that_file(self, repo):
        """CR 4471: the defining file is excluded literally, not as a glob:
        `[x].py` must not also exclude `x.py`."""
        (repo / "pkg" / "__init__.py").write_text("")
        (repo / "pkg" / "[x].py").write_text("def helper():\n    return 1\n")
        (repo / "pkg" / "x.py").write_text("print(helper)\n")
        _commit(repo, "a caller in x.py")
        (repo / "pkg" / "x.py").write_text("print(2)\n")
        removed = _commit(repo, "the caller goes")
        result = _scan(repo, "--json", "--attribute")
        assert result.returncode == 1, _out(result)
        (row,) = [r for r in json.loads(result.stdout) if r["name"] == "helper"]
        assert row["likely_orphaned_by"] == removed

    def test_no_attribution_without_the_flag(self, repo):
        (repo / "pkg" / "__init__.py").write_text(DEAD)
        _commit(repo, "dead")
        rows = json.loads(_scan(repo, "--json").stdout)
        assert all("likely_orphaned_by" not in r for r in rows)
