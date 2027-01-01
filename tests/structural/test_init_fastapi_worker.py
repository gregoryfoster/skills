"""SERVICE_SHAPE=worker gives a service with no web framework, proven (#958).

The bootstrap only built a FastAPI app on uvicorn, which can't be a consumer, a
poller or a CONNECT listener. worker.md now says what to change, and these tests
follow it: a scaffold is made from the references as that file reads, and the
scaffold's own tests run in it, `tests/deploy/` included.

- Hermetic: this repo's venv has pydantic (anthropic's), and no pydantic-settings, python-json-logger or
  pytest-asyncio, so the scaffold gets the small stand-ins below. The real ones
  were used on both Pythons when #958 was built.
- Nothing the worker is made of imports a web framework, and every line worker.md
  says to leave out of pyproject.toml is one the template has.
- hook-contract.md's `verify` counts a ready record only from the unit's own
  invocation and main process, and only on the build the deploy wants.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import INSTALL, clean_env
from tests.structural.init_fastapi_rig import (
    REFS,
    ROOT,
    SKILL,
    agents_md,
    bash_blocks,
    fences,
    without_defs,
)
from tests.utils.nested_pytest import nested_pytest_env

WORKER = (REFS / "worker.md").read_text()
BODY = (SKILL / "SKILL.md").read_text()
DEPLOYING = ROOT / "skills" / "deploying-releases"
CONTRACT = (DEPLOYING / "references" / "hook-contract.md").read_text()
WEB = {"fastapi", "uvicorn", "httpx", "starlette", "anyio"}

UNIT_SETTINGS = {
    "STATUS_URL": "http://elsewhere:1",
    "STALE_AFTER_S": "0.001",
    "LIVE_MONITOR_ID": "01LIVE",
    "STATUS_CHECKIN_KEY": "live",
}

STAND_INS = {
    "pydantic_settings.py": """\
import os
from pydantic import BaseModel

SettingsConfigDict = dict


class BaseSettings(BaseModel):
    def __init__(self, **values):
        env = {n: os.environ[n.upper()] for n in type(self).model_fields if n.upper() in os.environ}
        super().__init__(**{**env, **values})
""",
    "pythonjsonlogger/__init__.py": "",
    "pythonjsonlogger/json.py": """\
import json
import logging

_OWN = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    def __init__(self, *args, **kwargs):
        super().__init__()

    def format(self, record):
        extra = {k: v for k, v in vars(record).items() if k not in _OWN}
        fields = {"level": record.levelname, "logger": record.name}
        return json.dumps({**fields, "message": record.getMessage(), **extra})
""",
    "conftest.py": """\
import asyncio
import inspect

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem):
    if not inspect.iscoroutinefunction(pyfuncitem.obj):
        return None
    names = pyfuncitem._fixtureinfo.argnames
    asyncio.run(pyfuncitem.obj(**{n: pyfuncitem.funcargs[n] for n in names}))
    return True
""",
}


def copies() -> list[tuple[str, str]]:
    """worker.md's `cp` lines: (asset, where it goes)."""
    return re.findall(r'^cp "<SKILL_DIR>/assets/(\S+)" (\S+)$', WORKER, re.M)


def unit(port: str) -> str:
    """The unit as service.tmpl and worker.md's edits give it."""
    argv = "python -m src.worker"
    if port != "none":
        argv += f" --host 127.0.0.1 --port {port}"
    text = (DEPLOYING / "assets" / "units" / "service.tmpl").read_text()
    (edits,) = fences("worker.md", "ini")
    text = text.replace(" <EXEC_START>\n", f" {argv}\n").replace("<NAME>", "worker")
    # Each line of the edits replaces the template's own, or is new.
    for line in edits.splitlines():
        key = line.split("=")[0]
        if not line.startswith("#"):
            text = re.sub(rf"^{key}=.*\n", "", text, flags=re.M)
    text = text.replace("[Service]\n", "[Service]\n" + edits)
    return text.replace("<PROJECT_NAME>", "acme").replace("<PROJECT>", "acme")


@pytest.fixture(params=["8000", "none"])
def scaffold(tmp_path, request) -> Path:
    repo = tmp_path / "acme"
    for package in ("src", "src/core", "tests", "tests/core", "tests/deploy"):
        (repo / package).mkdir(parents=True, exist_ok=True)
        (repo / package / "__init__.py").touch()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=clean_env())
    install = ["bash", str(INSTALL), "--repo", str(repo)]
    subprocess.run(install, check=True, env=clean_env(), capture_output=True)
    hooks = repo / "scripts" / "deploy_hooks.sh"
    text = hooks.read_text().replace("<PROJECT>", "acme")
    (verify,) = [b for b in bash_blocks(CONTRACT) if '"ready"' in b]
    old = text[text.index("verify() {") : text.index("# After a verified deploy")]
    text = text.replace(old, verify + "\n").replace("<OWNER>/<REPO>", "acme/acme")
    text = text.replace("IMPORT_MODULES=()", "IMPORT_MODULES=(src.worker)")
    hooks.write_text(text)

    settings = fences("settings-scaffolding.md", "python")[0]
    (fields,) = [b for b in fences("worker.md", "python") if "live_monitor_id" in b]
    level = '    log_level: str = "INFO"\n'
    assert level in settings
    settings = settings.replace(level, level + fields)
    settings = "from pydantic import PositiveFloat, SecretStr\n" + settings
    (repo / "src/core/config.py").write_text(settings)
    logs = fences("source-skeleton.md", "python", "## `src/core/logging.py`")[0]
    logs = without_defs(logs, ["ColorMessageFilter"])
    (repo / "src/core/logging.py").write_text(logs)
    for asset, target in copies():
        shutil.copy2(SKILL / "assets" / asset, repo / target)
    (repo / "deploy").mkdir()
    (repo / "deploy" / "acme-worker.service").write_text(unit(request.param))
    for path in (DEPLOYING / "assets" / "tests").glob("test_*.py"):
        shutil.copy(path, repo / "tests" / "deploy" / path.name)
    for name, source in STAND_INS.items():
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(source)
    return repo


def test_a_worker_scaffold_passes_its_own_tests(scaffold):
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=scaffold,
        capture_output=True,
        text=True,
        # CR 7439: a shell with the unit's settings in it changes no result.
        env=nested_pytest_env(scaffold.parent, clean_env(UNIT_SETTINGS)),
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    ran = int(re.search(r"(\d+) passed", result.stdout)[1])
    assert ran >= 30, f"only {ran} ran: {result.stdout}"


def test_it_copies_all_of_the_workers_assets():
    names = {"worker.py", "liveness.py", "health.py", "test-worker.py"}
    assert {asset for asset, _ in copies()} == names | {"test-liveness.py"}


@pytest.mark.parametrize("asset", [a for a, _ in copies()])
def test_no_part_of_it_imports_a_web_framework(asset):
    tree = ast.parse((SKILL / "assets" / asset).read_text())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add((node.module or "").split(".")[0])
    assert not found & WEB


def test_the_dependencies_it_leaves_out_are_the_web_ones():
    phase = WORKER.split("## Phase 3", 1)[1].split("\n## ", 1)[0]
    left_out = set(re.findall(r"`([a-z]+)(?:\[\w+\])?`", phase)) - {"dependencies"}
    left_out -= {"dev", "select"}
    project = fences("pyproject-toml.md", "toml")[0]
    kept = [
        re.match(r'\s*"([\w.-]+)', line)[1]
        for line in project.splitlines()
        if re.match(r'\s*"[\w.-]+', line)
    ]
    assert left_out <= set(kept), f"not in the template: {left_out - set(kept)}"
    assert not (set(kept) - left_out) & WEB


def test_the_tests_it_drops_exist_and_the_rest_need_nothing_they_used():
    source = fences("tests-scaffolding.md", "python", "## `tests/core/test_logging.py`")
    names = re.findall(r"^  - `(test_\w+)`$", WORKER, re.M)
    assert len(names) == 4
    left = without_defs(source[0], names)
    used = [n.id for n in ast.walk(ast.parse(left)) if isinstance(n, ast.Name)]
    assert "ColorMessageFilter" not in used
    assert used.count("LOG_CONFIG_PATH") == 1, "only its definition is left"


def test_the_choices_it_refuses_are_named():
    table = WORKER.split("## Phase 3", 1)[0]
    for name in ("AUTH_STYLE", "ADMIN_UI", "SETTINGS_STYLE", "BIND", "LAYOUT"):
        rows = [ln for ln in table.splitlines() if ln.startswith("| `")]
        (row,) = [ln for ln in rows if f"`{name}`" in ln.split("|")[1]]
        assert "refuse" in row, name


def test_the_body_offers_the_shape_and_says_which_phases_change():
    assert "| `SERVICE_SHAPE` | `api` | `api` \\| `worker` |" in BODY
    (said,) = re.findall(r"`worker\.md` changes Phases ([^.]+)\.", BODY)
    headings = " ".join(re.findall(r"^## Phases? ([^:\n]+)", WORKER, re.M))
    assert set(re.findall(r"\d+\w?", said)) == set(re.findall(r"\d+\w?", headings))


def test_the_workers_agents_md_names_no_web_app():
    text = agents_md(SERVICE_SHAPE="worker", AUTH_STYLE="none")
    assert "src/worker.py" in text
    # The exploration policy, whose text init-socraticode shares, has an example.
    policy = r"<!-- BEGIN socraticode-policy -->.*?<!-- END socraticode-policy -->"
    text = re.sub(policy, "", text, flags=re.S)
    assert "src/api" not in text and "src.api" not in text
    assert "src/api/main.py" in agents_md()


FAKES = {
    "systemctl": 'printf "MainPID=%s\\nInvocationID=%s\\n" "$PID" abc\n',
    # Only the two matches the hook has to ask for find the record.
    "journalctl": 'case " $* " in\n'
    '  *" _SYSTEMD_INVOCATION_ID=abc _PID=42 "*) cat "$JOURNAL" ;;\n'
    "esac\n",
}


def run_verify(tmp: Path, unit: str, journal: str, pid: str = "42"):
    if shutil.which("jq") is None:
        pytest.skip("no jq: hook-contract.md's verify DID NOT RUN")
    fakes = tmp / "bin"
    fakes.mkdir()
    for name, body in FAKES.items():
        (fakes / name).write_text("#!/bin/sh\n" + body)
        (fakes / name).chmod(0o755)
    (tmp / "journal").write_text(journal)
    (verify,) = [b for b in bash_blocks(CONTRACT) if '"ready"' in b]
    script = (
        "set -euo pipefail\nPROJECT=acme VERIFY_SECONDS=0\n"
        'say() { echo "$*"; }\nnote() { echo "$*" >&2; }\n'
        f'{verify}\nverify "$1" build1\n'
    )
    env = clean_env({"JOURNAL": str(tmp / "journal"), "PID": pid})
    env["PATH"] = f"{fakes}:{env['PATH']}"
    return subprocess.run(
        ["bash", "-c", script, "bash", unit], capture_output=True, text=True, env=env
    )


READY = '{"message": "ready", "revision": "%s"}\n'


@pytest.mark.parametrize(
    ("journal", "pid", "code"),
    [
        ("not json\n[1]\n" + READY % "build1", "42", 0),
        (READY % "build0", "42", 1),
        ('{"message": "stopped", "revision": "build1"}\n', "42", 1),
        ("", "42", 1),
        (READY % "build1", "41", 1),
        (READY % "build1", "0", 1),
    ],
    ids=["ready", "another-build", "another-record", "none", "another-pid", "no-pid"],
)
def test_verify_counts_only_this_processs_ready_record(tmp_path, journal, pid, code):
    result = run_verify(tmp_path, "acme-worker.service", journal, pid)
    assert result.returncode == code, result.stdout + result.stderr


def test_verify_has_no_check_for_another_unit(tmp_path):
    assert run_verify(tmp_path, "acme-sweep.service", READY % "build1").returncode == 2


def test_the_monitor_is_the_units_alone():
    """CR 7435: the dev recipe loads /etc/<project>/<project>.env, so a monitor
    named there has a dev worker checking in for a dead live one."""
    assert "`Environment=LIVE_MONITOR_ID=<its id>` to the unit" in WORKER
    assert "Never put it in the env file" in WORKER


def test_a_worker_with_no_port_is_told_each_line_that_names_one():
    """CR 7436: AGENTS.md read "Port none belongs to the release"."""
    phase = WORKER.split("## Phase 4", 1)[1].split("\n## ", 1)[0]
    for deploy in ("releases", "none"):
        text = agents_md(
            SERVICE_SHAPE="worker", AUTH_STYLE="none", DEPLOY_TARGET=deploy
        )
        told = 0
        for line in text.splitlines():
            if re.search(r"[Pp]ort `?<API_PORT", line) and not line.startswith("|"):
                opening = re.split(
                    r"`?<API_PORT", line.replace("**Dev server workflow.** ", "")
                )[0]
                assert opening.strip("* ") in phase, line
                told += 1
        assert told, deploy


def test_an_invalid_setting_is_not_retried():
    """CR 7440: Restart=on-failure started it ten times over."""
    assert "\nRestartPreventExitStatus=2\n" in unit("none")
    assert "return 2" in (SKILL / "assets" / "worker.py").read_text()


def test_ready_is_logged_after_what_it_vouches_for():
    """CR 7444: the deploy's verify reads `ready`, so a listener started after it
    would be verified before it can take a connection."""
    source = (SKILL / "assets" / "worker.py").read_text()
    run = source.split("async def run(", 1)[1].split("\ndef ", 1)[0]
    order = [run.index(s) for s in ("serve_health(", '"ready"', "while not stop")]
    assert order == sorted(order)
    assert "Start it in `run()`, before `ready` is logged" in WORKER


def test_the_workers_unit_gets_what_the_api_units_phase_adds():
    """CR 7446: SKILL.md says "the API unit", which a worker has none of."""
    phase = BODY.split("### Phase 7b", 1)[1].split("### Phase 7c", 1)[0]
    ours = WORKER.split("## Phase 7b", 1)[1].split("\n## ", 1)[0]
    for name in ("database_url", "_ALLOW_PRODUCTION_DB", "postgresql.service"):
        assert name in phase and name in ours, name
