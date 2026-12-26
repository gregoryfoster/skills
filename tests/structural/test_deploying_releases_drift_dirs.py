"""deploying-releases' copied drift test asks about every directory (#886).

``assets/drift/test_deploy_drift.py`` read only what the units name, so it
passed over a table with no ``templates/``, ``static/`` or ``alembic/``: a merge
that changed one and was never deployed read as "none that runs", and nothing
alerted (wslcb-licensing-tracker#297). And it looked for a unit's module at the
release's root alone, so a ``src/`` layout failed a table that was right.

What this file pins, on a rendered consumer whose copy is unedited:

- every tracked file under a top-level directory counts, or it is under a path
  that ``[tool.deploying-releases.not_run]`` names with a reason. A pattern that
  counts part of a directory settles that part alone;
- that table is beside the drift table, not in it: the module refuses a key it
  doesn't know, and production never reads this one. An entry with no reason, or
  that excuses nothing, fails;
- the release is what git tracks, a submodule's empty directory included, read
  from this checkout whatever repo a commit hook's ``GIT_*`` names;
- a unit's module is looked up at the root, under ``src/``, in each uv workspace
  member, and where hatch's ``packages`` say, the first that holds it. One found
  nowhere fails.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import clean_env
from tests.structural.test_deploying_releases_drift import (
    DRIFT,
    _count,
    _declare,
    consumer,
    run_tests,
)

DIRECTORIES = "test_every_directory_in_the_release_counts_or_is_declared"
ENTRIES = "test_every_not_run_entry_says_why_and_excuses_something"
MODULES = "test_every_module_a_unit_runs_counts"


@pytest.fixture
def acme(tmp_path) -> Path:
    return consumer(tmp_path)


def _write(repo: Path, rel: str, text: str = "x\n") -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text)


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, old
    path.write_text(text.replace(old, new))


def failed(result: subprocess.CompletedProcess) -> set[str]:
    assert result.returncode in (0, 1), result.stdout + result.stderr
    return set(re.findall(r"^FAILED \S+::(\w+)", result.stdout, flags=re.M))


def passes(repo: Path) -> None:
    result = run_tests(repo)
    assert result.returncode == 0, result.stdout + result.stderr


# --- every directory is counted or declared ----------------------------------


@pytest.mark.parametrize(
    "rel", ["templates/index.html", "static/app.css", "alembic/versions/0001_init.py"]
)
def test_an_unlisted_directory_fails_until_it_is_counted_or_declared(acme, rel):
    _write(acme, rel)
    top = rel.split("/")[0]
    result = run_tests(acme)
    assert failed(result) == {DIRECTORIES}, result.stdout
    assert f"{top}/" in result.stdout and rel in result.stdout
    before = (acme / "pyproject.toml").read_text()
    _count(acme, f"{top}/*")
    passes(acme)
    (acme / "pyproject.toml").write_text(before)
    _declare(acme, top, "built by hand, never by a release")
    passes(acme)


def test_a_pattern_that_counts_part_of_a_directory_settles_that_part_alone(acme):
    """The same gap a level down: src/*.py leaves out src/acme/templates/."""
    _edit(acme / "pyproject.toml", '"src/*"', '"src/*.py"')
    passes(acme)
    _write(acme, "src/acme/templates/index.html")
    result = run_tests(acme)
    assert failed(result) == {DIRECTORIES}, result.stdout
    assert "src/acme/templates/index.html" in result.stdout
    _declare(acme, "src/acme/templates", "mail drafts nothing renders")
    passes(acme)


def test_a_declared_path_is_a_directory_never_a_prefix(acme):
    _write(acme, "data/seed.csv")
    _write(acme, "data-live/rates.csv")
    _declare(acme, "data", "the test suite's seed")
    result = run_tests(acme)
    assert failed(result) == {DIRECTORIES}, result.stdout
    assert "data-live/rates.csv" in result.stdout
    assert "data/seed.csv" not in result.stdout


def test_a_file_git_does_not_track_is_not_in_the_release(acme):
    _write(acme, ".gitignore", "node_modules/\n")
    _write(acme, "node_modules/left-pad/index.js")
    passes(acme)


def test_a_file_at_the_root_is_not_asked_about(acme):
    """drift.md has the repo name these by hand, as alembic.ini."""
    _write(acme, "alembic.ini")
    _write(acme, "README.md")
    passes(acme)


def test_a_name_git_would_quote_is_read_whole(acme):
    _write(acme, "templates/caf\u00e9 menu.html")
    result = run_tests(acme)
    assert failed(result) == {DIRECTORIES}, result.stdout
    _count(acme, "templates/*")
    passes(acme)


@pytest.mark.parametrize("rel", ["vendor", "skills-vendor/acme-skills"])
def test_a_submodule_is_a_directory_to_decide_on(acme, rel):
    """git archive leaves it empty, and a build may fill it: GitHub names a bump
    by the submodule's path alone, at the root too."""
    sub = acme / rel
    sub.mkdir(parents=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run([*git, *args], cwd=sub, check=True, env=clean_env())
    result = run_tests(acme)
    assert failed(result) == {DIRECTORIES}, result.stdout
    assert rel in result.stdout
    _count(acme, rel)
    passes(acme)


def test_the_release_is_this_checkouts_whatever_a_hook_exports(acme, tmp_path):
    """A commit hook exports GIT_INDEX_FILE, and GIT_DIR from a linked worktree."""
    other = tmp_path / "other"
    subprocess.run(["git", "init", "-q", str(other)], check=True, env=clean_env())
    exports = (
        f"import os\nos.environ['GIT_DIR'] = {str(other / '.git')!r}\n"
        f"os.environ['GIT_INDEX_FILE'] = {str(other / '.git/index')!r}\n"
    )
    _write(acme, "tests/deploy/conftest.py", exports)
    _write(acme, "templates/index.html")
    assert failed(run_tests(acme)) == {DIRECTORIES}


def test_outside_a_git_checkout_the_directories_are_a_named_skip(acme):
    shutil.rmtree(acme / ".git")
    result = run_tests(acme, "-rs", add=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "not in a git checkout" in result.stdout


# --- the entries -------------------------------------------------------------


@pytest.mark.parametrize("reason", ["", "  "])
def test_an_entry_with_no_reason_fails(acme, reason):
    _write(acme, "docs/guide.md")
    _declare(acme, "docs", reason)
    result = run_tests(acme)
    assert failed(result) == {ENTRIES}, result.stdout
    assert "docs" in result.stdout


def test_an_unquoted_dotted_path_is_no_entry(acme):
    """TOML reads docs.api = "…" as a table docs, which would excuse all of it."""
    _write(acme, "docs/guide.md")
    _edit(
        acme / "pyproject.toml",
        "[tool.deploying-releases.not_run]\n",
        '[tool.deploying-releases.not_run]\ndocs.api = "rendered elsewhere"\n',
    )
    assert ENTRIES in failed(run_tests(acme))


@pytest.mark.parametrize(
    ("path", "why"), [("docs", "no such directory"), ("src", "wholly counted")]
)
def test_an_entry_that_excuses_nothing_fails(acme, path, why):
    """Stale, it would excuse the next directory of that name unasked."""
    _declare(acme, path, why)
    result = run_tests(acme)
    assert failed(result) == {ENTRIES}, result.stdout
    assert path in result.stdout


def test_the_module_never_reads_the_entries(acme):
    """A sibling table, so no version of the module refuses it as an unknown key."""
    text = DRIFT.read_text()
    assert "not_run" not in text
    assert 'get("deploying-releases", {}).get("drift")' in text


# --- where a unit's module is ------------------------------------------------


def _unit(acme: Path, command: str) -> None:
    """One more unit, running *command* from live's venv."""
    _write(
        acme,
        "deploy/acme-extra.service",
        "[Unit]\nDescription=acme extra\n\n[Service]\nType=oneshot\n"
        "WorkingDirectory=/srv/acme/live\n"
        f"ExecStart=/srv/acme/live/.venv/bin/{command}\n",
    )


@pytest.mark.parametrize(
    ("command", "module", "file"),
    [
        ("uvicorn acme.app:app --port 8000", "acme.app", "src/acme/app.py"),
        ("python -m acme.sweep", "acme.sweep", "src/acme/sweep.py"),
        ("python -m acme", "acme", "src/acme/__main__.py"),
        ("uvicorn acme.web:app", "acme.web", "src/acme/web/__init__.py"),
    ],
)
def test_a_src_layout_passes_and_its_module_must_count(acme, command, module, file):
    _unit(acme, command)
    _write(acme, file, "")
    passes(acme)
    _edit(acme / "pyproject.toml", '"src/*"', '"src/api/*", "src/sweep.py"')
    result = run_tests(acme)
    assert failed(result) == {MODULES, DIRECTORIES}, result.stdout
    # Declared as not run, the directory is settled, and a unit still runs it.
    _declare(acme, "src/acme", "wrongly")
    result = run_tests(acme)
    assert failed(result) == {MODULES}, result.stdout
    assert file in result.stdout


def test_a_workspace_members_module_is_found(acme):
    """usa-wa: packages/<dist>/src/<package>/."""
    _unit(acme, "uvicorn acme_api.api.main:app")
    _write(acme, "packages/acme-api/src/acme_api/api/main.py", "")
    _write(acme, "packages/acme-api/pyproject.toml", '[project]\nname = "acme-api"\n')
    with (acme / "pyproject.toml").open("a") as f:
        f.write('\n[tool.uv.workspace]\nmembers = ["packages/*"]\n')
    result = run_tests(acme)
    assert failed(result) == {MODULES, DIRECTORIES}, result.stdout
    assert "packages/acme-api/src/acme_api/api/main.py" in result.stdout
    _count(acme, "packages/*")
    passes(acme)


def test_a_package_hatch_declares_elsewhere_is_found(acme):
    _unit(acme, "python -m acme.sweep")
    _write(acme, "lib/acme/sweep.py", "")
    _count(acme, "lib/*")
    assert failed(run_tests(acme)) == {MODULES}, "lib/ is nobody's default"
    with (acme / "pyproject.toml").open("a") as f:
        f.write('\n[tool.hatch.build.targets.wheel]\npackages = ["lib/acme"]\n')
    passes(acme)


def test_a_module_found_nowhere_fails(acme):
    _unit(acme, "python -m acme.gone")
    result = run_tests(acme)
    assert failed(result) == {MODULES}, result.stdout
    assert "acme.gone" in result.stdout


def test_the_root_is_looked_at_before_src(acme):
    """python -m finds the working directory's module first, so a counted file of
    the same name under src/ never stands in for it."""
    _unit(acme, "python -m backup")
    _write(acme, "backup.py", "")
    _write(acme, "src/backup.py", "")
    result = run_tests(acme)
    assert failed(result) == {MODULES}, result.stdout
    assert "'backup.py'" in result.stdout
