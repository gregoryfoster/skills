"""What the core tells an operator about a unit it won't start (#844, #841, #840).

The advice is a command an operator pastes, so a wrong one is a wrong action:
``systemctl enable --now`` on a timer-run oneshot exits 0, runs it once and
leaves the schedule off (measured, systemd 255). The rules held here:

- a oneshot with a timer is never the unit to enable: its timer is;
- a unit with no ``[Install]`` section, a template above all, has nothing to
  enable;
- ``ENABLE_NEW`` enables only what a deploy adds, and a timer it names that an
  earlier deploy installed is said to be the operator's to enable;
- a unit the release dropped gets the command that stops it, by the same rules;
- a unit file in ``UNITS_DIR`` that isn't the project's by name is named, since
  nothing else says the core skips it.

Linux only but for the pages' own tests, as the core's tests are.
"""

from __future__ import annotations

import re

import pytest

from tests.structural.deploying_releases_rig import (
    API,
    CORE,
    HOOKS,
    SKILL,
    World,
    assert_ok,
    require_linux_tools,
    unit,
)

DRIFT = "acme-drift.service"
TIMER = "acme-drift.timer"
HANDLER = "acme-failure-notify@.service"
NAMED = f"ENABLE_NEW=({TIMER})\n"
RETROFIT = SKILL / "references" / "retrofit.md"


@pytest.fixture
def world(tmp_path):
    require_linux_tools()
    w = World(tmp_path)
    w.go_live()
    yield w
    w.cleanup()


def drift_units(world) -> dict[str, str]:
    live = world.root / "live"
    return {
        DRIFT: unit(DRIFT, live, kind="oneshot"),
        TIMER: unit(TIMER, None),
        HANDLER: unit(HANDLER, live, kind="oneshot"),
    }


def about(result, name: str) -> list[str]:
    """The deploy's lines that lead with *name*, but for the installed list."""
    return [
        line.removeprefix("deploy: ")
        for line in result.stderr.splitlines()
        if line.startswith(f"deploy: {name} ")
    ]


def commands(result, verb: str) -> list[str]:
    """Every unit the deploy says to `systemctl <verb> --now`."""
    return re.findall(rf"systemctl {verb} --now (\S+)", result.stderr)


class TestEnabling:
    def test_a_new_oneshot_is_enabled_through_its_timer(self, world):
        world.push(drift_units(world))
        result = world.run(FAKE_INACTIVE=TIMER)
        assert_ok(result)
        assert set(commands(result, "enable")) == {TIMER}
        assert any("not verified" in line for line in about(result, DRIFT))

    def test_a_template_gets_no_command(self, world):
        world.push(drift_units(world))
        result = world.run(FAKE_INACTIVE=TIMER)
        assert HANDLER not in commands(result, "enable")
        (line,) = about(result, HANDLER)
        assert "nothing to enable" in line

    def test_a_oneshot_with_no_install_section_gets_no_command(self, world):
        """A migrate oneshot a hook starts: enable --now would run it."""
        name = "acme-migrate.service"
        world.push({name: unit(name, world.root / "live", kind="oneshot")})
        result = world.run()
        assert_ok(result)
        assert commands(result, "enable") == []
        assert "nothing to enable" in about(result, name)[0]

    def test_a_new_long_running_unit_still_does(self, world):
        name = "acme-web.service"
        world.push({name: unit(name, world.root / "live")})
        result = world.run()
        assert_ok(result)
        assert set(commands(result, "enable")) == {name}

    def test_enable_new_makes_it_no_decision(self, world):
        world.hooks(HOOKS + NAMED)
        world.push(drift_units(world))
        result = world.run(FAKE_INACTIVE=TIMER)
        assert_ok(result)
        assert TIMER in world.enabled()
        assert commands(result, "enable") == []
        assert "is a decision" not in result.stderr
        (line,) = about(result, DRIFT)
        assert "not verified" in line and "once it verifies" in line

    def test_a_timer_an_earlier_deploy_installed_is_the_operators(self, world):
        """notifier's case: the units went in with ENABLE_NEW empty."""
        world.push(drift_units(world))
        assert_ok(world.run(FAKE_INACTIVE=TIMER))
        world.hooks(HOOKS + NAMED)
        world.push()
        result = world.run(FAKE_INACTIVE=TIMER)
        assert_ok(result)
        assert TIMER not in world.enabled(), "an operator's disable sticks"
        assert commands(result, "enable") == [TIMER]
        (line,) = about(result, DRIFT)
        assert "ENABLE_NEW enables only" in line

    def test_no_restart_promises_nothing(self, world):
        """CR 5566: --no-restart enables nothing, and the --verify after it adds
        no unit, so a unit ENABLE_NEW names is the operator's there."""
        world.hooks(HOOKS + NAMED)
        world.push(drift_units(world))
        result = world.run("--no-restart", FAKE_INACTIVE=TIMER)
        assert_ok(result)
        assert TIMER not in world.enabled()
        (line,) = about(result, TIMER)
        assert "once this deploy verifies" not in line
        assert commands(result, "enable") == [TIMER]

    def test_enable_new_naming_the_service_is_no_success(self, world):
        """CR 5569: it starts the oneshot once and leaves the schedule off."""
        world.hooks(HOOKS + f"ENABLE_NEW=({DRIFT})\n")
        world.push(drift_units(world))
        result = world.run(FAKE_INACTIVE=TIMER)
        assert_ok(result)
        assert not [x for x in about(result, DRIFT) if x.startswith(f"{DRIFT} enabled")]
        (line,) = [x for x in about(result, DRIFT) if "nothing to enable" in x]
        assert f"name {TIMER}" in line


class TestAUnitTheReleaseDropped:
    @pytest.fixture
    def dropped(self, world):
        world.push(drift_units(world))
        assert_ok(world.run())
        world.push(dict.fromkeys(drift_units(world)))
        result = world.run()
        assert_ok(result)
        return result

    def test_a_oneshot_is_stopped_through_its_timer(self, dropped):
        assert commands(dropped, "disable") == [TIMER]
        assert any("not in" in x and TIMER in x for x in about(dropped, DRIFT))

    def test_a_template_runs_nothing(self, dropped):
        (line,) = about(dropped, HANDLER)
        assert "keeps running" not in line and "disable" not in line

    def test_a_long_running_unit_is_disabled(self, world):
        name = "acme-web.service"
        world.push({name: unit(name, world.root / "live")})
        assert_ok(world.run())
        world.push({name: None})
        result = world.run()
        assert commands(result, "disable") == [name]
        assert any("keeps running" in x for x in about(result, name))


class TestAUnitFileTheCoreSkips:
    STRAYS = {
        "libpostal.service": "[Service]\n",
        "cache-sweep.timer": "[Timer]\n",
        "acme.socket": "[Socket]\n",
    }

    def note(self, result) -> str:
        lines = [x for x in result.stderr.splitlines() if "never installed" in x]
        assert len(lines) <= 1, lines
        return lines[0] if lines else ""

    @pytest.mark.parametrize("args", [(), ("--build-only",), ("--no-restart",)])
    def test_each_is_named_once(self, world, args):
        world.push({**self.STRAYS, "README.md": "x\n", "apt/acme.pref": "x\n"})
        result = world.run(*args)
        assert_ok(result)
        note = self.note(result)
        for name in self.STRAYS:
            assert name in note
            assert world.installed(name) is None
        assert "README" not in note and API not in note and "acme.pref" not in note
        assert "HOST_CONFIGS" in note

    def test_before_anything_is_switched(self, world):
        world.push(self.STRAYS)
        said = world.run().stderr
        assert said.index("never installed") < said.index("live is on")

    def test_one_the_hooks_list_is_not(self, world):
        world.hooks(
            HOOKS
            + 'HOST_CONFIGS=("libpostal.service=/etc/systemd/system/libpostal.service")\n'
            + "DERIVED_CONFIGS=(cache-sweep.timer)\n"
        )
        world.push(self.STRAYS)
        result = world.run()
        note = self.note(result)
        assert "acme.socket" in note
        assert "libpostal" not in note and "cache-sweep" not in note
        assert "host config deploy/libpostal.service is not installed" in result.stderr

    def test_a_repo_with_none_hears_nothing(self, world):
        assert self.note(world.run()) == ""


class TestThePages:
    def test_retrofits_inventory_states_the_rule(self):
        section = RETROFIT.read_text().split("## 1. Inventory", 1)[1]
        section = section.split("\n## ", 1)[0]
        (bullet,) = [x for x in section.splitlines() if x.startswith("- **Units and")]
        assert "`<repo>-*`" in bullet and "skips" in bullet
        assert "HOST_CONFIGS" in bullet and "#when-the-cutover-takes-two-steps" in (
            bullet
        )

    def test_the_design_note_asks_for_them(self):
        note = (SKILL / "assets" / "design-note.md.tmpl").read_text()
        (row,) = [x for x in note.splitlines() if x.startswith("| Units and timers")]
        assert "not named" in row and "`<REPO>-*`" in row

    def test_the_drift_timer_says_what_silences_a_lag(self):
        text = (SKILL / "assets" / "units" / "drift.timer.tmpl").read_text()
        comment = " ".join(
            x.removeprefix("# ") for x in text.splitlines() if x.startswith("#")
        )
        assert "is how a lag kept on purpose is silenced" not in comment
        assert "pause" in comment and "missing" in comment

    def test_no_restart_is_for_units_not_enabled_yet(self):
        """#840 item 2: the header and --help sent any cutover that way."""
        lines = [
            x
            for x in CORE.read_text().splitlines()
            if "scripts/deploy.sh --no-restart [<ref>]" in x
        ]
        assert len(lines) == 2
        for line in lines:
            assert "cutover" not in line and "not enabled yet" in line
