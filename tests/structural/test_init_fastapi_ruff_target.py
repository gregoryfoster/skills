"""#648 — the FastAPI scaffold's ruff target matches its `requires-python` floor.

`init-project-fastapi` scaffolded `requires-python = ">=3.13"` while both ruff
lint profiles said `target-version = "py314"`. With that target, `ruff format`
rewrites `except (KeyError, ValueError):` into PEP 758's bare
`except KeyError, ValueError:`, which 3.13 rejects as a `SyntaxError`, and the
scaffold's `ruff-format` pre-commit hook applies it on the next commit
[measured, ruff 0.16.6]. A repo that declares 3.13 then no longer imports on it.

What this file pins:

- **Target equals floor**: every `[tool.ruff]` `target-version` in
  `pyproject-toml.md`'s TOML fences is the `pyNNN` of the `requires-python`
  floor, and there is at least one of each, so it cannot pass vacuously. Both
  are placeholders since #958, so it holds for each `HOST_RELEASE`, rendered.
- **Current hook id**: the scaffold's `.pre-commit-config.yaml` runs
  ruff-pre-commit's `ruff-check`, not the bare `ruff` that current releases
  run as a legacy alias.
- **No `TCH`**: neither profile moves an import pydantic or FastAPI reads at runtime.

Keep this list current — it is the file's index.
"""

import re
from pathlib import Path

import pytest
import tomllib

from tests.structural.init_fastapi_rig import HOST_RELEASES, render

REFS = Path(__file__).resolve().parents[2] / "skills/init-project-fastapi/references"
PYPROJECT = REFS / "pyproject-toml.md"
CORE_CONFIG = REFS / "core-config-files.md"

FENCE = re.compile(r"^```(\w*)\n(.*?)^```", re.MULTILINE | re.DOTALL)


def _fences(path: Path, lang: str) -> list[str]:
    return [body for tag, body in FENCE.findall(path.read_text()) if tag == lang]


def _floor_target(text: str) -> tuple[list[str], list[str]]:
    """(the floors as `pyNNN`, the ruff target-versions) across `text`'s fences."""
    floors, targets = [], []
    for body in FENCE.findall(text):
        if body[0] != "toml":
            continue
        doc = tomllib.loads(body[1])
        spec = doc.get("project", {}).get("requires-python")
        if spec is not None:
            m = re.fullmatch(r">=\s*3\.(\d+)", spec)
            assert m, f"requires-python {spec!r} is not a bare >=3.N floor"
            floors.append(f"py3{m.group(1)}")
        target = doc.get("tool", {}).get("ruff", {}).get("target-version")
        if target is not None:
            targets.append(target)
    return floors, targets


@pytest.mark.parametrize("release", HOST_RELEASES)
class TestRuffTargetMatchesFloor:
    def test_target_version_equals_the_requires_python_floor(self, release: str):
        floors, targets = _floor_target(render(PYPROJECT.read_text(), release))
        assert len(floors) == 1, f"expected one requires-python, found {floors}"
        assert targets, "no [tool.ruff] target-version found — nothing checked"
        wrong = [t for t in targets if t != floors[0]]
        assert not wrong, (
            f"ruff target-version {wrong} differs from the requires-python floor "
            f"{floors[0]}: ruff format would write syntax the floor can't parse (#648)"
        )

    def test_a_mismatch_is_caught(self, release: str):
        text = PYPROJECT.read_text().replace('"<PYTHON_TAG>"', '"py310"')
        floors, targets = _floor_target(render(text, release))
        assert floors and targets and set(targets) != {floors[0]}


class TestPreCommitHookId:
    def test_ruff_pre_commit_uses_ruff_check(self):
        ids = [
            hook_id
            for body in _fences(CORE_CONFIG, "yaml")
            if "astral-sh/ruff-pre-commit" in body
            for hook_id in re.findall(r"^\s*-\s+id:\s*(\S+)", body, re.MULTILINE)
        ]
        assert "ruff-check" in ids, f"ruff-pre-commit hooks {ids} lack ruff-check"
        assert "ruff" not in ids, (
            "bare `ruff` is ruff-pre-commit's legacy alias; use `ruff-check` (#648)"
        )


def test_no_profile_moves_an_import_that_is_read_at_runtime():
    """CR 7433: under py314 ruff's TC rules flag imports that pydantic and
    FastAPI read from annotations at runtime, and the fix breaks Settings()."""
    docs = [tomllib.loads(body) for body in _fences(PYPROJECT, "toml")]
    ruffs = [doc.get("tool", {}).get("ruff", {}) for doc in docs]
    selects = [ruff["lint"]["select"] for ruff in ruffs if "lint" in ruff]
    assert len(selects) == 2, "the minimal and strict profiles"
    for rules in selects:
        assert not [rule for rule in rules if rule.startswith("TC")]
