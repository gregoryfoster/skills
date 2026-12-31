"""BIND=tailnet listens on the host's tailnet address and nothing else (#958).

The bootstrap bound loopback in production and 0.0.0.0 in dev, so a service for
other cohort hosts was unreachable in one and open to everyone in the other.
tailnet-bind.md says what changes, and these tests follow it: the unit is
rendered as that file reads, AGENTS.md as its template does, and the test the
scaffold carries (test-tailnet-bind.py) runs over both.

- That carried test fails when the unit or the docs bind another address, when
  the restart window can't count slow failures, and when a unit sets the
  override. Without these a weakened copy would still pass.
- `loopback`'s own command is unchanged: exe.dev's proxy needs 0.0.0.0 in dev.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import clean_env
from tests.structural.init_fastapi_rig import (
    REFS,
    ROOT,
    SKILL,
    agents_md,
    dev_servers,
    fences,
)
from tests.utils.nested_pytest import nested_pytest_env

TAILNET = (REFS / "tailnet-bind.md").read_text()
BODY = (SKILL / "SKILL.md").read_text()
TEMPLATE = ROOT / "skills" / "deploying-releases" / "assets" / "units" / "service.tmpl"
UNIT = Path("deploy") / "acme-api.service"


def edited_unit() -> str:
    """The API unit after tailnet-bind.md's edits."""
    (exec_start,) = fences("tailnet-bind.md", "ini")
    text = re.sub(
        r"^ExecStart=.*\n", lambda _: exec_start, TEMPLATE.read_text(), flags=re.M
    )
    after = "After=network-online.target"
    assert after in text and "Add `tailscaled.service` to `After=`" in TAILNET
    text = text.replace(after, after + " tailscaled.service")
    (window,) = re.findall(r"^- Set `(StartLimitIntervalSec=\d+)`", TAILNET, re.M)
    text = re.sub(r"^StartLimitIntervalSec=\d+$", window, text, flags=re.M)
    for name, value in {
        "PROJECT": "acme",
        "PROJECT_NAME": "acme",
        "NAME": "api",
        "API_PORT": "8000",
    }.items():
        text = text.replace(f"<{name}>", value)
    return text


@pytest.fixture
def scaffold(tmp_path) -> Path:
    repo = tmp_path / "acme"
    for name in ("scripts", "deploy", "tests/deploy"):
        (repo / name).mkdir(parents=True)
    for asset in ("tailnet_bind.sh", "tailnet_exec.sh"):
        assert f"assets/{asset}" in TAILNET
        shutil.copy2(SKILL / "assets" / asset, repo / "scripts" / asset)
    (repo / UNIT).write_text(edited_unit())
    (repo / "AGENTS.md").write_text(agents_md(BIND="tailnet"))
    line = (
        'cp "<SKILL_DIR>/assets/test-tailnet-bind.py" tests/deploy/test_tailnet_bind.py'
    )
    assert line in TAILNET
    shutil.copy2(
        SKILL / "assets" / "test-tailnet-bind.py",
        repo / "tests" / "deploy" / "test_tailnet_bind.py",
    )
    return repo


def run_tests(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=repo,
        capture_output=True,
        text=True,
        env=nested_pytest_env(repo.parent, clean_env()),
        timeout=120,
    )


def test_a_tailnet_scaffold_passes_its_own_test(scaffold):
    result = run_tests(scaffold)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "passed" in result.stdout


@pytest.mark.parametrize(
    ("path", "old", "new", "caught_by"),
    [
        (UNIT, "TAILNET_HOST", "127.0.0.1", "a_unit_that_listens"),
        (UNIT, "TAILNET_HOST", "0.0.0.0", "nothing_says_to_bind_another"),
        (UNIT, "scripts/$$0", ".venv/bin/$$0", "a_unit_that_listens"),
        (UNIT, "=900", "=300", "slow_failures"),
        (
            UNIT,
            "[Service]\n",
            "[Service]\nEnvironment=TAILNET_BIND_HOST=0\n",
            "no_unit_or_env_file",
        ),
        ("AGENTS.md", "--host TAILNET_HOST", "--host 0.0.0.0", "nothing_says_to_bind"),
        ("AGENTS.md", "scripts/tailnet_exec.sh", "UVICORN_HOST=:: x", "nothing_says"),
        (
            UNIT,
            "[Install]\n",
            "ExecStart=/x/gunicorn -b [::]:8000 app\n[Install]\n",
            "a_unit_that_listens",
        ),
        ("scripts/tailnet_bind.sh", '"$FIB_TRIE"', "/dev/null", "own_tailnet_address"),
        ("scripts/tailnet_bind.sh", "octet[1] == 100 &&", "", "own_tailnet_address"),
        ("scripts/tailnet_exec.sh", "cd -P", "cd", "releases_own_program"),
        ("scripts/tailnet_exec.sh", "exit 2\nfi", "fi", "names_no_address"),
    ],
)
def test_the_carried_test_catches_each_way_to_break_it(
    scaffold, path, old, new, caught_by
):
    text = (scaffold / path).read_text()
    assert old in text, old
    (scaffold / path).write_text(text.replace(old, new))
    result = run_tests(scaffold)
    assert result.returncode == 1, result.stdout + result.stderr
    assert caught_by in result.stdout.split("short test summary")[-1]


def test_the_units_command_is_the_templates_but_for_the_directory():
    form = r"^ExecStart=(/bin/sh -c '[^']+')"
    (ours,) = re.findall(form, edited_unit(), re.M)
    (templates,) = re.findall(form, TEMPLATE.read_text(), re.M)
    assert ours == templates.replace("/.venv/bin/", "/scripts/")


def test_only_loopbacks_own_dev_server_binds_every_address():
    servers = dev_servers()
    assert set(servers) == {
        (shape, bind) for shape in ("api", "worker") for bind in ("loopback", "tailnet")
    }
    open_to_all = {key for key, command in servers.items() if "0.0.0.0" in command}
    assert open_to_all == {("api", "loopback")}
    for (_, bind), command in servers.items():
        through = command.startswith("scripts/tailnet_exec.sh ")
        assert through is (bind == "tailnet"), command
        assert ("--host TAILNET_HOST" in command) is (bind == "tailnet"), command


@pytest.mark.parametrize("deploy", ["releases", "none"])
@pytest.mark.parametrize("shape", ["api", "worker"])
def test_a_tailnet_agents_md_gives_no_other_address(shape, deploy):
    choices = {"AUTH_STYLE": "none"} if shape == "worker" else {}
    text = agents_md(
        SERVICE_SHAPE=shape, BIND="tailnet", DEPLOY_TARGET=deploy, **choices
    )
    assert "0.0.0.0" not in text and "exe.xyz" not in text
    assert text.count(dev_servers()[shape, "tailnet"]) == 2


def test_the_default_agents_md_still_says_how_exe_devs_proxy_reaches_dev():
    text = agents_md()
    assert "https://<PROJECT_NAME>.exe.xyz:<API_PORT_DEV>/" in text
    assert text.count("--host 0.0.0.0") == 2
    assert "tailnet" not in text


def test_it_refuses_the_admin_ui_whose_header_a_tailnet_host_could_forge():
    assert "Refuse it with `ADMIN_UI=htmx`" in TAILNET
    assert "`BIND=tailnet` is refused" in (REFS / "admin-ui.md").read_text()


def test_the_body_offers_the_bind():
    assert "| `BIND` | `loopback` | `loopback` \\| `tailnet` |" in BODY


def test_a_workspace_still_collects_the_guard():
    """CR 7437: `testpaths = ["packages"]` left tests/deploy/ out of every run."""
    text = (REFS / "workspace-layout.md").read_text()
    (paths,) = re.findall(r"`testpaths = \[(.*?)\]`", text)
    assert '"tests"' in paths


def test_the_carried_test_finds_the_units_where_the_hooks_say(scaffold):
    """CR 7438: with another UNITS_DIR its checks of each unit were skipped."""
    (scaffold / "deploy").rename(scaffold / "infra")
    (scaffold / "scripts" / "deploy_hooks.sh").write_text("UNITS_DIR=infra\n")
    assert run_tests(scaffold).returncode == 0
    moved = scaffold / "infra" / UNIT.name
    moved.write_text(moved.read_text().replace("TAILNET_HOST", "127.0.0.1"))
    assert run_tests(scaffold).returncode == 1
