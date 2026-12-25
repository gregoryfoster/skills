"""init-project-fastapi's scripts that are copied into a repo's `scripts/` and
read by its CI, `ci_service.sh` (#854) and `ci_tested.sh` (#877), each carry a
version and a sha256 of themselves.

A copy learns that it lags from the number alone, so every change to a script
is a new version. The guard that reads the marker in a consuming repo is
`assets/test-ci-workflow.py`, tested in `test_init_fastapi_ci_template.py`.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ASSETS = "skills/init-project-fastapi/assets"
GUARD = REPO / ASSETS / "test-ci-workflow.py"

# Each version's digest, by script. Add a line; never change one.
SHIPPED: dict[str, dict[int, str]] = {
    "ci_service.sh": {
        1: "b50e43fa2bf0d513f7105611fb5e5a9be2c130ec288379a6d57fbddc61341158",
    },
    "ci_tested.sh": {
        1: "9d1bb05391869a0d92b373e80fd1a3e96fbe3ff8c4c0648882fea172a3f31a81",
    },
}

# ci_tested.sh as it shipped before it had a marker, by the commit that wrote
# it. Copies of these are out there, unedited.
UNMARKED = {
    "af444d44": "98f62f2321b13f80dfcbedcec527be65f7c22389eaa6feb2e8218c940a9f65dd",
    "161e4988": "84861cd82c508c621ffe1e239423b8d2059aa86d476cdf9dbdc39692a20e6a90",
}


def _mark(name: str) -> str:
    stem = name.removesuffix(".sh").replace("_", "-")
    return f"# init-project-fastapi-{stem}"


@pytest.mark.parametrize("name", sorted(SHIPPED))
def test_the_marker_is_the_files_own_and_every_change_is_a_version(name):
    text = (REPO / ASSETS / name).read_text(encoding="utf-8")
    mark, lines = _mark(name), text.splitlines()
    assert lines[1].startswith(f"{mark}: version "), f"{name}: no version on line 2"
    version = int(lines[1].removeprefix(f"{mark}: version "))
    recorded = lines[2].removeprefix(f"{mark}-sha256: ")
    zeroed = re.sub(rf"(?m)^({mark}-sha256: ).*$", rf"\g<1>{'0' * 64}", text)
    digest = hashlib.sha256(zeroed.encode()).hexdigest()
    assert recorded == digest, f"{name}: line 3 should record {digest}"
    shipped = SHIPPED[name]
    assert max(shipped, default=0) == version and shipped[version] == digest, (
        f"{name} changed: bump its version, and add it to SHIPPED"
    )


@pytest.mark.parametrize("commit", sorted(UNMARKED))
def test_the_guard_knows_each_unmarked_copy(commit):
    digest = UNMARKED[commit]
    assert digest in GUARD.read_text(encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    shown = subprocess.run(
        ["git", "show", f"{commit}:{ASSETS}/ci_tested.sh"],
        cwd=REPO,
        env=env,
        capture_output=True,
    )
    if shown.returncode != 0:
        pytest.skip(f"no {commit} in this checkout's history")
    assert hashlib.sha256(shown.stdout).hexdigest() == digest
