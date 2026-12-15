"""pruning-dead-code's copyable allowlist test, run inside fixture projects (#377).

`assets/test_vulture_whitelist.py` is copied unedited into a consumer. It finds
the allowlist itself: each `.py` entry of `[tool.vulture] paths` in the nearest
`pyproject.toml` above it, which is vulture's whitelist convention. Every entry
must be in import form with a reason (D6). So it fails on:

- a missing reason;
- vulture's generated reason, `unused <kind> (<file>:<line>)`;
- an `_.name` entry;
- a stale entry, whose import or attribute no longer resolves.

Each case runs the asset under a nested pytest in a throwaway project, as the
adopting-dependabot assets are run. No API calls.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.utils.nested_pytest import nested_pytest_env
from tests.utils.skill_loader import SKILLS_DIR

ASSET = SKILLS_DIR / "pruning-dead-code" / "assets" / "test_vulture_whitelist.py"

CONFIG = """\
[project]
name = "demo"

[tool.vulture]
paths = ["src/demo", "vulture_whitelist.py"]
min_confidence = 60
"""

PACKAGE = """\
class ULIDType:
    def process_bind_param(self, value, dialect):
        return value


class ColorMessageFilter:
    pass
"""

VALID = """\
from demo import ColorMessageFilter, ULIDType

ULIDType.process_bind_param  # SQLAlchemy TypeDecorator hook, called by the ORM
ColorMessageFilter  # named as a string in log_config.json "()"
"""


def _project(tmp_path: Path, allowlist: str, config: str = CONFIG) -> Path:
    root = tmp_path / "proj"
    (root / "src" / "demo").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "pyproject.toml").write_text(config)
    (root / "src" / "demo" / "__init__.py").write_text(PACKAGE)
    (root / "vulture_whitelist.py").write_text(allowlist)
    shutil.copy(ASSET, root / "tests" / "test_vulture_whitelist.py")
    return root


def _pytest(root: Path) -> subprocess.CompletedProcess:
    env = nested_pytest_env(root.parent)
    env["PYTHONPATH"] = str(root / "src")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(root),
            "tests/test_vulture_whitelist.py",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def _out(result: subprocess.CompletedProcess) -> str:
    return result.stdout + result.stderr


def test_a_valid_allowlist_passes(tmp_path):
    result = _pytest(_project(tmp_path, VALID))
    assert result.returncode == 0, _out(result)
    assert "passed" in result.stdout


def test_a_reason_may_follow_a_multi_line_expression(tmp_path):
    allowlist = VALID + "(\n    ULIDType\n)  # wrapped, still one entry\n"
    result = _pytest(_project(tmp_path, allowlist))
    assert result.returncode == 0, _out(result)


@pytest.mark.parametrize(
    "allowlist, needle",
    [
        pytest.param(
            VALID + "ULIDType\n",
            "no reason",
            id="missing-reason",
        ),
        pytest.param(
            VALID + "ULIDType  #   \n",
            "no reason",
            id="empty-reason",
        ),
        pytest.param(
            VALID + "ULIDType  # unused class (src/demo/__init__.py:1)\n",
            "generated",
            id="generated-reason",
        ),
        pytest.param(
            VALID + "_.process_bind_param  # TypeDecorator hook\n",
            "_.name",
            id="underscore-entry",
        ),
        pytest.param(
            VALID.replace("ColorMessageFilter, ULIDType", "ColorMessageFilter, Gone")
            + "Gone  # was here once\n",
            "ImportError",
            id="stale-import",
        ),
        pytest.param(
            VALID + "ULIDType.process_result_value  # never defined\n",
            "AttributeError",
            id="stale-attribute",
        ),
        pytest.param(
            VALID + "ULIDType  # noqa: B018\n",
            "no reason",
            id="noqa-only",
        ),
        pytest.param(
            VALID + "ULIDType  # type: ignore\n",
            "no reason",
            id="type-comment-only",
        ),
        pytest.param(
            VALID + "x = ULIDType  # an assignment is not an entry\n",
            "import or an expression",
            id="assignment",
        ),
    ],
)
def test_a_bad_allowlist_fails(tmp_path, allowlist, needle):
    result = _pytest(_project(tmp_path, allowlist))
    assert result.returncode == 1, _out(result)
    assert needle in _out(result)


def test_a_module_docstring_is_not_an_entry(tmp_path):
    """CR 4469."""
    result = _pytest(_project(tmp_path, '"""Kept on purpose."""\n\n' + VALID))
    assert result.returncode == 0, _out(result)


def test_a_reason_beside_a_noqa_is_still_a_reason(tmp_path):
    allowlist = VALID + "ULIDType  # noqa: B018  # ORM hook\n"
    result = _pytest(_project(tmp_path, allowlist))
    assert result.returncode == 0, _out(result)


def test_every_failure_is_reported_at_once(tmp_path):
    allowlist = VALID + "ULIDType\n_.x  # y\n"
    result = _pytest(_project(tmp_path, allowlist))
    assert result.returncode == 1
    assert "no reason" in _out(result)
    assert "_.name" in _out(result)


def test_no_allowlist_in_paths_skips(tmp_path):
    config = CONFIG.replace(', "vulture_whitelist.py"', "")
    result = _pytest(_project(tmp_path, VALID, config))
    assert result.returncode == 0, _out(result)
    assert "skipped" in result.stdout


def test_no_vulture_table_skips(tmp_path):
    result = _pytest(_project(tmp_path, VALID, '[project]\nname = "demo"\n'))
    assert result.returncode == 0, _out(result)
    assert "skipped" in result.stdout


def test_a_listed_allowlist_that_is_missing_fails(tmp_path):
    root = _project(tmp_path, VALID)
    (root / "vulture_whitelist.py").unlink()
    result = _pytest(root)
    assert result.returncode == 1, _out(result)
    assert "vulture_whitelist.py" in _out(result)
