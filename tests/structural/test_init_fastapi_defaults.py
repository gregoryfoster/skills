"""The bootstrap's defaults, where a wrong one costs a new repo (#960).

- CI is on, and runs the host's own release and Postgres, never `ubuntu-latest`.
- With CI on, the default scaffold must clear its coverage gate. It read 70%
  against 80, because its database guards had no test. They have one now, and
  the tests are in assets/, so a scaffold copies them.
- `/ready` answered 500 with Postgres down: asyncpg raises OSError there, which
  SQLAlchemy doesn't wrap. Those tests found it.
- `.skills/deploy_command` is `setsid -w scripts/deploy.sh` wherever a skill
  says what to write in it.
- A unit outranks the agents' sessions when memory runs out, and a dev unit
  doesn't.

This repo's venv has no SQLAlchemy or FastAPI, so the copied tests run in a
rendered scaffold, not here. What they need of the templates is held here.
"""

from __future__ import annotations

import re

import pytest

from tests.structural.init_fastapi_rig import HOST_RELEASES, REFS, ROOT, SKILL, fences
from tests.structural.init_fastapi_rig import render as for_release

DEPLOYING = ROOT / "skills" / "deploying-releases"
BODY = (SKILL / "SKILL.md").read_text()
DATABASE = (REFS / "database-scaffolding.md").read_text()


def test_ci_is_on_by_default():
    (row,) = re.findall(r"^\| `GITHUB_CI` \| `([\w-]+)` \|", BODY, re.M)
    assert row == "yes"
    assert "Default is `GITHUB_CI=yes`" in (REFS / "github-ci.md").read_text()
    assert "- **`GITHUB_CI=yes`**" in (REFS / "cohort-context.md").read_text()


@pytest.mark.parametrize("release", HOST_RELEASES)
def test_ci_runs_what_the_host_does(release):
    workflow = for_release(fences("github-ci.md", "yaml")[0], release)
    row = HOST_RELEASES[release]
    assert re.findall(r"runs-on: (.+)", workflow) == [row.runner] * 2
    assert f"--image postgres:{row.postgres} " in workflow
    assert "ubuntu-latest" not in workflow


@pytest.mark.parametrize(
    ("asset", "target"),
    [
        ("test-db-safety.py", "tests/core/test_db_safety.py"),
        ("test-database.py", "tests/api/test_database.py"),
    ],
)
def test_a_database_scaffold_copies_the_guards_tests(asset, target):
    assert f'cp "<SKILL_DIR>/assets/{asset}" {target}\n' in DATABASE
    assert (SKILL / "assets" / asset).is_file()


def test_a_worker_takes_only_the_test_it_can_run():
    worker = (REFS / "worker.md").read_text()
    assert "copy `test-db-safety.py` and not `test-database.py`" in worker


def test_ready_is_503_when_the_driver_cannot_connect():
    main = fences("source-skeleton.md", "python")[0]
    assert "except (SQLAlchemyError, OSError):" in main


def test_the_guards_parse_the_url_and_never_split_it():
    """`?host=/run/postgresql` made the name `postgresql`, and
    `?sslrootcert=/etc/ca_test` made production look like a test database."""
    tests = (REFS / "tests-scaffolding.md").read_text()
    for text in (DATABASE, tests):
        assert 'rsplit("/", 1)' not in text
        assert re.search(r"db_name = make_url\(\w+\)\.database or", text)


def test_ulids_come_with_the_models_that_use_them():
    text = (REFS / "pyproject-toml.md").read_text()
    assert "python-ulid" not in fences("pyproject-toml.md", "toml")[0]
    (line,) = [
        ln for ln in text.splitlines() if ln.startswith("- When `DB_BACKED=yes`")
    ]
    assert '"python-ulid>=' in line


def test_the_disk_skill_advises_the_same():
    knobs = ROOT / "skills/maintaining-host-disk/references/repo-knobs.md"
    block = knobs.read_text().split("```toml", 1)[1].split("```", 1)[0]
    assert "tmp_path_retention_count = 1\n" in block
    assert "tmp_path_retention_policy" not in block


def test_a_passing_run_keeps_its_temp_tree():
    """`policy = "failed"` deletes it, and two runs that end at once then race
    to unlink `pytest-current`: 12 of 48 green runs exited 1 (CR 7450)."""
    options = fences("pyproject-toml.md", "toml")[1]
    assert "\ntmp_path_retention_count = 1\n" in options
    assert "tmp_path_retention_policy" not in options


@pytest.mark.parametrize(
    "name",
    [
        "SKILL.md",
        "references/fresh.md",
        "references/retrofit.md",
        "assets/design-note.md.tmpl",
    ],
)
def test_the_deploy_command_detaches_and_waits(name):
    lines = [
        ln
        for ln in (DEPLOYING / name).read_text().splitlines()
        if "`.skills/deploy_command`" in ln
    ]
    assert lines, name
    for line in lines:
        assert "`setsid -w scripts/deploy.sh`" in line, line


def test_a_live_unit_outranks_a_session_and_a_dev_unit_does_not():
    unit = (DEPLOYING / "assets" / "units" / "service.tmpl").read_text()
    assert "\nOOMScoreAdjust=-500\n" in unit
    fresh = (DEPLOYING / "references" / "fresh.md").read_text()
    dev = fresh.split("## A dev unit\n", 1)[1].split("\n### ", 1)[0]
    assert "- no `OOMScoreAdjust=`" in dev
