"""The retrofit cutover: which form of the deploy recovers, and which can't (#837).

``references/retrofit.md`` section 5 picks the form by the long-running units.
Each case here is one row of that choice, against the core on the rig's
throwaway world: units installed and running the checkout, and a release whose
units run ``live``. The runbook's own first command is read from the page and
run, so the page can't go back to a form that puts nothing back.

The plain form's recovery is also pinned by the core's suite
(``test_a_failed_cutover_proves_the_checkout_units_it_put_back``), and a release
whose units were installed by hand first by
``test_a_first_deploy_that_fails_removes_the_link``.
Linux only but for the page's own test, as the core's tests are.
"""

from __future__ import annotations

import re
import shlex

import pytest

from tests.structural.deploying_releases_rig import (
    API,
    HOOKS,
    SKILL,
    World,
    assert_ok,
    require_linux_tools,
    restarts,
    unit,
)

RETROFIT = SKILL / "references" / "retrofit.md"
WEB = "acme-web.service"
# The core's own check of a restarted unit: its new process, on the new release.
BY_PROCESS = HOOKS + "verify() { return 2; }\n"


@pytest.fixture
def world(tmp_path):
    require_linux_tools()
    w = World(tmp_path)
    w.hooks(BY_PROCESS)
    yield w
    w.cleanup()


def runbook_command() -> list[str]:
    """The arguments of the first deploy section 5's numbered steps run."""
    section = RETROFIT.read_text().split("## 5. The cutover runbook", 1)[1]
    section = section.split("\n## ", 1)[0]
    steps = section[section.index("\n1. ") :]
    return shlex.split(re.search(r"`scripts/deploy\.sh([^`]*)`", steps)[1])


def renamed(world: World) -> str:
    """A release whose API unit has a new name; returns its commit."""
    units: dict[str, str | None] = dict(world.live_units)
    units[API] = None
    units[WEB] = unit(WEB, world.root / "live")
    return world.push(units)


def test_the_runbook_deploys_in_one_plain_run():
    assert runbook_command() == []


def test_the_runbooks_command_puts_the_checkouts_unit_back(world):
    build = world.build(world.push(world.live_units))
    result = world.run(*runbook_command(), FAKE_DIES_ON=build)
    assert result.returncode == 1, result.stderr
    assert "which is answering" in result.stderr
    assert world.target() is None
    assert world.installed(API) == world.dev_units[API]
    assert (world.state / f"{API}.active").read_text() == "active\n"


def test_two_steps_put_nothing_back(world):
    build = world.build(world.push(world.live_units))
    assert_ok(world.run("--no-restart"))
    result = world.run("--verify", build, FAKE_DIES_ON=build)
    assert result.returncode == 4, result.stderr
    assert "nothing to switch back to" in result.stderr
    assert world.target() == f"releases/{build}"
    assert world.installed(API) == world.live_units[API]
    assert (world.state / f"{API}.active").read_text() == "failed\n"


@pytest.mark.parametrize("enable_new", ["", f"ENABLE_NEW=({WEB})\n"])
def test_a_plain_run_proves_nothing_of_a_renamed_service(world, enable_new):
    """Exit 0 on a build that dies: the new unit isn't enabled when the core
    verifies, and the old one, which the release lacks, still runs the checkout."""
    world.hooks(BY_PROCESS + enable_new)
    build = world.build(renamed(world))
    result = world.run(FAKE_DIES_ON=build)
    assert_ok(result)
    assert restarts(world.calls()) == []
    assert f"{WEB} is installed but not enabled" in result.stderr
    assert f"{API} is installed but not in {build}" in result.stderr
    assert world.installed(API) == world.dev_units[API]
    assert API in world.enabled()


def test_a_renamed_service_swapped_between_two_steps_leaves_the_old_unit(world):
    """The way back is a swap by hand: the core never touched the old unit."""
    build = world.build(renamed(world))
    assert_ok(world.run("--no-restart"))
    world.disable(API)
    with (world.state / "enabled").open("a") as f:
        f.write(f"{WEB}\n")
    world.start(WEB)
    result = world.run("--verify", build, FAKE_DIES_ON=build)
    assert result.returncode == 4, result.stderr
    assert world.installed(API) == world.dev_units[API]


def test_a_new_timer_needs_no_pause(world):
    """The plain run proves the services, and names the timer to enable after."""
    units = dict(world.live_units)
    units["acme-sweep.service"] = unit(
        "acme-sweep.service", world.root / "live", kind="oneshot"
    )
    units["acme-sweep.timer"] = unit("acme-sweep.timer", None)
    build = world.build(world.push(units))
    result = world.run(FAKE_INACTIVE="acme-sweep.timer")
    assert_ok(result)
    assert restarts(world.calls()) == [API]
    assert f"{API} runs {build}" in result.stderr
    assert "enable --now acme-sweep.timer" in result.stderr
