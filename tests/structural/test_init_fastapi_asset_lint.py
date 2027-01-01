"""init-project-fastapi's new Python assets pass the lint a scaffold gives them (#958, CR 7441).

This repo's ruff leaves import order in `assets/` alone, since `src` isn't its
own package. A scaffold's doesn't, and its Phase 12 runs `ruff check .`, so an
asset that sorts wrongly there fails a bootstrap that did nothing wrong. Each is
linted here with the template's own two profiles, for both Pythons.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import tomllib

from tests.structural.init_fastapi_rig import HOST_RELEASES, SKILL, fences, render
from tests.structural.test_asset_format_fixed_point import _ruff_problem, lint

PLACES = {
    "worker.py": "src/worker.py",
    "liveness.py": "src/core/liveness.py",
    "health.py": "src/core/health.py",
    "test-worker.py": "tests/test_worker.py",
    "test-liveness.py": "tests/core/test_liveness.py",
    "test-db-safety.py": "tests/core/test_db_safety.py",
    "test-database.py": "tests/api/test_database.py",
    "test-tailnet-bind.py": "tests/deploy/test_tailnet_bind.py",
}


@pytest.mark.parametrize("release", HOST_RELEASES)
def test_a_scaffolds_own_ruff_passes_them(tmp_path: Path, release: str):
    if problem := _ruff_problem():
        pytest.skip(problem)
    profiles = [
        body
        for body in fences("pyproject-toml.md", "toml")
        if "ruff" in tomllib.loads(render(body, release)).get("tool", {})
    ]
    assert len(profiles) == 2, "minimal and strict"
    for name, place in PLACES.items():
        (tmp_path / place).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(SKILL / "assets" / name, tmp_path / place)
    for profile in profiles:
        (tmp_path / "pyproject.toml").write_text(render(profile, release))
        # From the scaffold's root: its per-file ignores are relative to it.
        result = subprocess.run(
            [lint._require_ruff(), "check", "--no-cache", "--output-format=json", "."],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=tmp_path,
        )
        found = [
            f"{Path(f['filename']).name}:{f['location']['row']}: {f['code']}"
            for f in json.loads(result.stdout)
        ]
        assert not found, "\n".join(found)
