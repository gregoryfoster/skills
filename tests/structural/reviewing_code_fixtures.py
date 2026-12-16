"""Fixture repos for the folded reviewing-code (#536). Not a test module.

One repo per shape the plan names (docs/plans/2026-12-16-reviewing-code-fold.md,
"Fixture repos"): each is a git repo on `main` with one commit, then a `work`
branch carrying one more, so the changed-files list has something in it. The
tools come from gate_fakes, so nothing real runs, and HOME is the fixture's
own, so no vendored curating-context on this machine answers the budget block.

Every git call scrubs the inherited GIT_* variables (#189).
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from tests.structural.gate_fakes import fake_env
from tests.utils.skill_loader import SKILLS_DIR

FOLDED = SKILLS_DIR / "reviewing-code" / "scripts" / "gather-context.sh"

FASTAPI_PYPROJECT = (
    '[project]\nname = "svc"\nversion = "0.1.0"\n'
    'dependencies = ["fastapi>=0.110", "pydantic>=2"]\n'
)
PLAIN_PYPROJECT = (
    '[project]\nname = "worker"\nversion = "0.1.0"\ndependencies = ["redis>=5"]\n'
)
CLICK_PYPROJECT = (
    '[project]\nname = "clitool"\nversion = "0.1.0"\ndependencies = ["click>=8"]\n'
)
UNIT = "[Unit]\nDescription=x\n\n[Service]\nExecStart=/bin/true\n"

# shape -> {path: text}, committed on main. A path ending in "/" is a directory.
SHAPES: dict[str, dict[str, str]] = {
    "fastapi": {
        "pyproject.toml": FASTAPI_PYPROJECT,
        "uv.lock": "version = 1\n",
        "src/__init__.py": "",
        "deploy/svc.service": UNIT,
        "alembic.ini": "[alembic]\n",
    },
    "click": {
        "pyproject.toml": CLICK_PYPROJECT,
        "uv.lock": "version = 1\n",
        "clitool/__init__.py": "",
        "tests/test_cli.py": "def test_x():\n    pass\n",
    },
    "php": {
        "composer.json": "{}\n",
        "themes/site/composer.json": "{}\n",
        "themes/site/index.php": "<?php\n",
    },
    "uv-service": {
        "pyproject.toml": PLAIN_PYPROJECT,
        "uv.lock": "version = 1\n",
        "worker/__init__.py": "",
        "deploy/worker.service": UNIT,
        "deploy/worker.timer": "[Timer]\nOnCalendar=daily\n",
    },
    # A Python repo uv does not manage (pip or Poetry): CR 4716.
    "fastapi-pip": {
        "pyproject.toml": FASTAPI_PYPROJECT,
        "requirements.txt": "fastapi>=0.110\n",
        "src/__init__.py": "",
    },
    "uv-workspace": {
        "pyproject.toml": (
            '[project]\nname = "ws"\nversion = "0.1.0"\n\n'
            '[tool.uv.workspace]\nmembers = ["packages/*"]\n'
        ),
        "uv.lock": "version = 1\n",
    },
    "npm-alongside": {
        "pyproject.toml": FASTAPI_PYPROJECT,
        "uv.lock": "version = 1\n",
        "src/__init__.py": "",
        "package.json": '{"scripts": {"lint": "eslint ."}}\n',
    },
    "none": {
        "go.mod": "module example.com/x\n",
        "main.go": "package main\n",
    },
}

# The one change on the `work` branch, per shape.
CHANGE = {
    "fastapi": ("src/routes.py", "x = 1\n"),
    "click": ("clitool/cli.py", "x = 1\n"),
    "php": ("themes/site/functions.php", "<?php\n"),
    "uv-service": ("worker/run.py", "x = 1\n"),
    "fastapi-pip": ("src/routes.py", "x = 1\n"),
    "uv-workspace": ("README.md", "ws\n"),
    "npm-alongside": ("src/routes.py", "x = 1\n"),
    "none": ("main.go", "package main\n\nfunc main() {}\n"),
}


def clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@example.com",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.com",
    )
    return env


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    return r.stdout.strip()


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def make_repo(tmp_path: Path, shape: str, extra: dict[str, str] | None = None) -> Path:
    """The shape's repo, on `work`, one commit beyond `main`."""
    repo = tmp_path / f"repo-{shape}"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for rel, text in {**SHAPES[shape], **(extra or {})}.items():
        _write(repo, rel, text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "initial")
    git(repo, "checkout", "-q", "-b", "work")
    rel, text = CHANGE[shape]
    _write(repo, rel, text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the change")
    return repo


def run(
    script: Path,
    repo: Path,
    tmp_path: Path,
    tag: str = "run",
    path_prefix: Path | None = None,
    **env_extra: str,
) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Run `script` in `repo` with the fake tools, `path_prefix` ahead of them
    when given. Returns the result and the tool calls it made, one
    space-joined line each."""
    home = tmp_path / f"home-{tag}"
    home.mkdir(exist_ok=True)
    log = tmp_path / f"tools-{tag}.log"
    if log.exists():
        log.unlink()
    env = fake_env(tmp_path / f"fakebin-{tag}", log, **env_extra)
    # A hook-exported GIT_DIR would aim the script's git at this repo (#189).
    env = {k: v for k, v in env.items() if not k.startswith("GIT_")}
    env["HOME"] = str(home)
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}:{env['PATH']}"
    r = subprocess.run(
        ["bash", str(script)],
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    calls: list[str] = []
    if log.exists():
        for line in log.read_text().splitlines():
            calls.append(" ".join(json.loads(line)))
    return r, calls


def sections(stdout: str) -> dict[str, list[str]]:
    """`=== X ===` header -> body lines, in order. The Changed files header
    carries the merge base it ran from, so it is keyed as `Changed files`."""
    out: dict[str, list[str]] = {}
    key = None
    for line in stdout.splitlines():
        if line.startswith("=== ") and line.endswith(" ==="):
            title = line[4:-4]
            key = "Changed files" if title.startswith("Changed files") else title
            out[key] = []
        elif key is not None:
            out[key].append(line)
    return {k: [ln for ln in v if ln.strip()] for k, v in out.items()}


def stack(stdout: str) -> list[str]:
    """The `=== Stack ===` section's lines, tabs kept."""
    return sections(stdout).get("Stack", [])
