"""One Python per scaffold: its host's own, in both skills (#958).

`init-project-fastapi` wrote `requires-python = ">=3.13"` and a 3.14
`.python-version`, while `deploying-releases` built every release with
`/usr/bin/python3.12`. uv refuses that with exit 2, so a default scaffold's
first release build failed. `HOST_RELEASE` now names the host's Ubuntu release,
and everything takes its Python from one table.

- The table is each release's real `python3`, and its two spellings agree.
- Every place that states a version uses the placeholder. No literal is left
  in the skill outside the table, so a new one cannot drift.
- The default release's Python is the deploy core's default, and the hooks
  template's. When a release changes those, this says so.
- fresh.md, which a repo follows by hand, names `PYTHON` too.
"""

from __future__ import annotations

import re

import pytest

from tests.structural.init_fastapi_rig import (
    CORE_CONFIG,
    HOST_RELEASES,
    REFS,
    ROOT,
    SKILL,
    render,
)

DEPLOYING = ROOT / "skills" / "deploying-releases"
BODY = (SKILL / "SKILL.md").read_text()
LITERAL = re.compile(r"\b3\.1[0-9]\b|\bpy31[0-9]\b|\bcpython-31[0-9]\b")


def default_release() -> str:
    found = re.findall(r"^\| `HOST_RELEASE` \| `(\d\d\.\d\d)` \|", BODY, re.M)
    assert len(found) == 1, f"SKILL.md's HOST_RELEASE row: {found}"
    return found[0]


def test_the_table_is_ubuntus():
    # apt in ubuntu:24.04 and ubuntu:26.04, 2026-12-31: 3.12.3 and 3.14.3.
    # The runner labels are GitHub's, and the Postgres majors apt's (#960).
    assert HOST_RELEASES == {
        "24.04": ("3.12", "py312", "ubuntu-24.04", "16"),
        "26.04": ("3.14", "py314", "ubuntu-26.04", "18"),
    }


def test_the_parameter_offers_the_tables_releases():
    row = next(ln for ln in BODY.splitlines() if ln.startswith("| `HOST_RELEASE` |"))
    assert set(re.findall(r"`(\d\d\.\d\d)`", row)) == set(HOST_RELEASES)


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("pyproject-toml.md", 'requires-python = ">=<PYTHON_VERSION>"'),
        ("pyproject-toml.md", 'target-version = "<PYTHON_TAG>"'),
        ("core-config-files.md", "## `.python-version`\n\n```\n<PYTHON_VERSION>\n```"),
        ("agents-md-template.md", "Python ≥<PYTHON_VERSION>"),
    ],
)
def test_each_place_takes_the_placeholder(name, line):
    assert line in (REFS / name).read_text()


def test_the_deploys_interpreter_is_the_hosts():
    phase = BODY.split("### Phase 7b", 1)[1].split("### Phase 7c", 1)[0]
    assert "`PYTHON=/usr/bin/python<PYTHON_VERSION>`" in phase


def test_no_literal_version_is_left_outside_the_table():
    found = []
    for path in [SKILL / "SKILL.md", *sorted(REFS.rglob("*.md"))]:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            in_table = path == CORE_CONFIG and line.startswith("| `2")
            if not in_table and LITERAL.search(line):
                found.append(f"{path.name}:{n}: {line[:80]}")
    assert not found, "\n".join(found)


@pytest.mark.parametrize(
    "name", ["assets/deploy.sh", "assets/deploy_hooks.sh.tmpl"], ids=["core", "hooks"]
)
def test_the_default_is_the_deploy_skills_default(name):
    found = re.findall(r"^PYTHON=(\S+)$", (DEPLOYING / name).read_text(), re.M)
    want = render("/usr/bin/python<PYTHON_VERSION>", default_release())
    assert found == [want], (
        f"{name} builds with {found}, and a default scaffold declares {want}: "
        "uv refuses an interpreter outside requires-python (#958)"
    )


def test_fresh_mode_lists_python_for_each_release():
    fresh = (DEPLOYING / "references" / "fresh.md").read_text()
    step = next(ln for ln in fresh.splitlines() if ln.startswith("2. **Fill in"))
    assert "`PYTHON`" in step
    for row in HOST_RELEASES.values():
        assert f"`/usr/bin/python{row.python}`" in step
