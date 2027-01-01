"""A scaffold ships the drift check, and its copied test passes on it (#960).

`DRIFT` was off by default and the bootstrap never raised it, though 9 of the
cohort's 14 services run one. It's on now, so the bootstrap has two tables to
fill in. Each scaffold here is the directories a bootstrap commits and the
tables as `pyproject-toml.md` gives them, its bullets applied, and the test
that `install.sh --drift` copies in has to pass. That test fails a directory
in neither table and an entry that covers nothing, so a table written for one
mix of choices can't be right for another by luck.

The timer is the trap: with no monitor every run exits 1. So nothing that runs
at the first deploy may enable it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
import tomllib

from tests.structural.deploying_releases_rig import INSTALL, clean_env
from tests.structural.init_fastapi_rig import ROOT, SKILL, fences
from tests.utils.nested_pytest import nested_pytest_env

DEPLOYING = ROOT / "skills" / "deploying-releases"
UNITS = DEPLOYING / "assets" / "units"
BODY = (SKILL / "SKILL.md").read_text()
REF = (SKILL / "references" / "pyproject-toml.md").read_text()
BULLETS = REF.split("## The drift check's tables", 1)[1]


def tables(db: bool, ci: bool, tailnet: bool) -> str:
    """The reference's tables, with each bullet that applies carried out."""
    (text,) = [b for b in fences("pyproject-toml.md", "toml") if "not_run" in b]
    text = text.replace("<GITHUB_ORG>", "acme-org").replace("<PROJECT_NAME>", "acme")
    if not db:
        assert "- `DB_BACKED=no`: drop `alembic/*` and `alembic.ini`." in BULLETS
        text = text.replace('"alembic/*", "alembic.ini", ', "")
    if not ci:
        assert '- `GITHUB_CI=no`: drop `.github`, and add `workflow = ""`' in BULLETS
        text = text.replace('".github" = "CI"\n', "")
        text = text.replace("runtime_paths", 'workflow = ""\nruntime_paths', 1)
    if tailnet:
        assert '- `BIND=tailnet`: add `"scripts/tailnet_*.sh"`' in BULLETS
        text = text.replace('"src/*"', '"src/*", "scripts/tailnet_*.sh"')
    return text


def scaffold(tmp_path: Path, db: bool, ci: bool, tailnet: bool) -> Path:
    repo = tmp_path / "acme"
    env = clean_env()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    for flags in ([], ["--drift"]):
        install = ["bash", str(INSTALL), "--repo", str(repo), *flags]
        subprocess.run(install, check=True, env=env, capture_output=True)
    hooks = repo / "scripts" / "deploy_hooks.sh"
    text = hooks.read_text().replace("<PROJECT>", "acme")
    text = text.replace("<OWNER>/<REPO>", "acme-org/acme")
    if not ci:
        text = text.replace("\nCI=github\n", "\nCI=none\n")
    hooks.write_text(text)
    program = "uvicorn src.api.main:app --port 8000"
    api = (UNITS / "service.tmpl").read_text().replace("<NAME>", "api")
    if tailnet:
        # tailnet-bind.md's ExecStart=, in place of the template's.
        (line,) = re.findall(
            r"^ExecStart=.*$", "\n".join(fences("tailnet-bind.md", "ini")), re.M
        )
        api = re.sub(r"^ExecStart=.*$", lambda _: line, api, flags=re.M)
        api = api.replace("<API_PORT>", "8000")
    files = {
        "deploy/acme-api.service": api.replace("<EXEC_START>", program),
        "deploy/acme-drift.service": (UNITS / "drift.service.tmpl").read_text(),
        "deploy/acme-drift.timer": (UNITS / "drift.timer.tmpl").read_text(),
        "src/__init__.py": "",
        "src/api/__init__.py": "",
        "src/api/main.py": "",
        "tests/__init__.py": "",
        "tests/deploy/__init__.py": "",
        "docs/COMMANDS.md": "",
        "skills/reviewing-code": "a link",
        ".claude/settings.json": "{}",
        ".skills/merge_mode": "pr",
        "pyproject.toml": tables(db, ci, tailnet),
    }
    if db:
        files |= {
            "alembic/env.py": "",
            "alembic.ini": "",
            "deploy/acme-migrate@.service": (UNITS / "migrate@.tmpl").read_text(),
            "src/core/__init__.py": "",
            "src/core/schema_state.py": "",
        }
    if ci:
        files[".github/workflows/ci.yml"] = "name: CI"
    if tailnet:
        for name in ("tailnet_bind.sh", "tailnet_exec.sh"):
            files[f"scripts/{name}"] = (SKILL / "assets" / name).read_text()
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.replace("<PROJECT>", "acme"))
    git = ["git", "-C", str(repo)]
    subprocess.run([*git, "add", "-A"], check=True, env=env)
    # The vendored skills are submodules: in a release, empty directories.
    for vendor in ("gregoryfoster-skills", "obra-superpowers"):
        link = f"160000,{'1' * 40},skills-vendor/{vendor}"
        add = [*git, "update-index", "--add", "--cacheinfo", link]
        subprocess.run(add, check=True, env=env)
    return repo


def run(repo: Path) -> subprocess.CompletedProcess:
    test = "tests/deploy/test_deploy_drift.py"
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", test],
        cwd=repo,
        capture_output=True,
        text=True,
        env=nested_pytest_env(repo.parent, clean_env()),
        timeout=120,
    )


@pytest.mark.parametrize(
    ("db", "ci", "tailnet"),
    [
        (True, True, False),
        (False, True, False),
        (True, False, False),
        (False, True, True),
    ],
    ids=["default", "no-db", "no-ci", "tailnet"],
)
def test_the_copied_drift_test_passes_a_scaffold(tmp_path, db, ci, tailnet):
    result = run(scaffold(tmp_path, db, ci, tailnet))
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("db", "ci", "table"),
    [(False, True, (False, False, False)), (False, False, (False, True, False))],
    ids=["ci-undeclared", "ci-declared-and-absent"],
)
def test_it_fails_on_another_mixs_tables(tmp_path, db, ci, table):
    """The control: the bullets are needed, not decoration."""
    repo = scaffold(tmp_path, db, ci, tailnet=False)
    (repo / "pyproject.toml").write_text(tables(*table))
    assert run(repo).returncode == 1


def test_the_patching_units_entries_fit_beside_the_tables(tmp_path):
    """due.md's two, for a host whose root units run the release's scripts."""
    due = (ROOT / "skills/patching-hosts/references/due.md").read_text()
    added = ("skills-vendor/gregoryfoster-skills", ".skills/patching-hosts")
    assert "count `{}` and `{}` in its `runtime_paths`".format(*added) in due
    repo = scaffold(tmp_path, db=True, ci=True, tailnet=False)
    (repo / ".skills" / "patching-hosts").write_text("posture scheduled\n")
    add = ["git", "-C", str(repo), "add", ".skills"]
    subprocess.run(add, check=True, env=clean_env())
    last = '"scripts/deploy_drift.py"]'
    text = tables(True, True, False)
    assert text.count(last) == 1
    more = ", ".join(f'"{path}"' for path in added)
    (repo / "pyproject.toml").write_text(text.replace(last, f"{last[:-1]}, {more}]"))
    result = run(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_workspaces_members_count(tmp_path):
    """Its code is in packages/, which neither table named (CR 7453)."""
    assert '- `LAYOUT=workspace`: `"packages/*"` in place of `"src/*"`.' in BULLETS
    repo = scaffold(tmp_path, db=True, ci=True, tailnet=False)
    member = repo / "packages" / "acme-api"
    member.mkdir(parents=True)
    (repo / "src").rename(member / "src")
    text = tables(True, True, False)
    members = '[tool.uv.workspace]\nmembers = ["packages/*"]\n\n'
    add = ["git", "-C", str(repo), "add", "-A", "packages", "src"]
    subprocess.run(add, check=True, env=clean_env())
    (repo / "pyproject.toml").write_text(members + text)
    assert run(repo).returncode == 1
    (repo / "pyproject.toml").write_text(
        members + text.replace('"src/*"', '"packages/*"')
    )
    result = run(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_tables_name_no_monitor():
    found = tomllib.loads(tables(True, True, False))["tool"]["deploying-releases"]
    assert "monitor" not in found["drift"]


def test_ruff_leaves_the_installed_module_alone():
    (line,) = [ln for ln in REF.splitlines() if "extend-exclude` array in" in ln]
    assert '`DEPLOY_TARGET=releases`, append `"scripts/deploy_drift.py"`' in line


def test_the_bootstrap_asks_for_it_and_leaves_the_timer_off():
    phase = BODY.split("### Phase 7b", 1)[1].split("### Phase 7c", 1)[0]
    (line,) = [ln for ln in phase.splitlines() if ln.startswith("- `DRIFT=yes`")]
    assert "its timer stays off, and out of `ENABLE_NEW`" in line
    fresh = (DEPLOYING / "references" / "fresh.md").read_text()
    assert "| `DRIFT` | yes |" in fresh
    assert "never name `<PROJECT>-drift.timer` in `ENABLE_NEW` before that" in fresh


def test_the_first_deploy_does_not_enable_the_drift_timer():
    """Step 5 said "for each unit": the host then failed a unit every hour."""
    text = (DEPLOYING / "assets" / "DEPLOYMENT.md.tmpl").read_text()
    for line in text.splitlines():
        if "enable --now <unit>` for each unit" in line:
            assert "for each unit but `<PROJECT>-drift.timer`" in line
            break
    else:
        raise AssertionError("no enable step")
    (step,) = [ln for ln in text.splitlines() if ln.startswith("6. ")]
    order = ["monitor", "its key", "deployed", "test alert", "enable --now"]
    at = [step.index(word) for word in order]
    assert at == sorted(at), step
