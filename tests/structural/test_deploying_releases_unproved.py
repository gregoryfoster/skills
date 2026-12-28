"""A target the core never proved is proved by the next deploy (#909), and no
hook reads the core's own lists (#910). Core version 4.

``<root>/<target>.unproved`` is a link to the last build proved there, or to
``none``: written before a switch, removed once the target verifies. While it
exists the target is unproved, whatever its own link names, so a plain deploy
restarts and verifies it. Before version 4 that deploy found the link unmoved,
restarted nothing and exited 0.

``FAKE_TERM_AT`` in the rig sends the deploy a SIGTERM in place of one sudo
command, as an agent's tool timeout does. Linux only, as the core's tests are.
"""

from __future__ import annotations

import os

import pytest

from tests.structural.deploying_releases_rig import (
    API,
    HOOKS,
    World,
    assert_ok,
    require_linux_tools,
    restarts,
    unit,
)

RESTART = "systemctl restart"
LOG_SERVICE = "acme-log.service"  # under no target: it runs from /


@pytest.fixture
def world(tmp_path):
    require_linux_tools()
    w = World(tmp_path)
    yield w
    w.cleanup()


@pytest.fixture
def two(world) -> tuple[str, str]:
    """Live proved on the first build, and a second one pushed."""
    first = world.build(world.go_live())
    assert_ok(world.run())
    assert world.target("live.unproved") is None, "a proved target keeps no marker"
    second = world.build(world.push())
    world.reset_log()
    return first, second


def runs(world: World, name: str = API) -> str:
    """The build the unit's main process was started on."""
    pid = (world.state / f"{name}.pid").read_text().strip()
    return os.readlink(world.proc / pid / "cwd").rsplit("/", 1)[-1]


class TestHooksReadNothing:
    @pytest.mark.parametrize("eat", ["", "cat >/dev/null;"])
    def test_a_verify_hook_that_reads_stdin(self, world, tmp_path, eat):
        seen = tmp_path / "seen"
        world.go_live()
        assert_ok(world.run())
        world.hooks(HOOKS + f'verify() {{ echo "$1" >>{seen}; {eat} return 0; }}\n')
        world.push()
        assert_ok(world.run())
        assert len(seen.read_text().split()) == 3

    def test_every_hook_gets_an_empty_stdin(self, world, tmp_path):
        seen = tmp_path / "seen"
        names = (
            "build_extra",
            "post_build_check",
            "pre_switch_check",
            "migrate",
            "verify",
            "post_verify",
        )
        world.hooks(
            HOOKS
            + "".join(
                f"{n}() {{ echo {n} $(readlink /proc/self/fd/0) >>{seen}; }}\n"
                for n in names
            )
        )
        world.go_live()
        assert_ok(world.run())
        said = {tuple(line.split()) for line in seen.read_text().splitlines()}
        assert said == {(n, "/dev/null") for n in names}


class TestAnInterruptedDeploy:
    def test_the_advice_proves_a_bad_build(self, world, tmp_path):
        """#909's snippet: a SIGTERM in the first verify of a build that fails."""
        world.go_live()
        assert_ok(world.run())
        flag = tmp_path / "interrupted"
        world.hooks(
            HOOKS
            + f"verify() {{ [[ -e {flag} ]] || {{ touch {flag}; kill -TERM $$; sleep 1; }}; return 1; }}\n"
        )
        bad = world.build(world.push())
        first = world.run()
        assert first.returncode == 4
        assert f"scripts/deploy.sh --verify {bad}," in first.stderr
        assert "Deploy again" not in first.stderr
        assert world.run("--verify", bad).returncode == 4

    @pytest.mark.parametrize("args", [(), ("--verify",)])
    def test_before_the_restart_the_next_deploy_restarts_and_proves(
        self, world, two, args
    ):
        first, second = two
        result = world.run(FAKE_TERM_AT=RESTART)
        assert result.returncode == 4, result.stderr
        assert restarts(world.calls()) == []
        assert world.target() == f"releases/{second}"
        assert world.target("live.unproved") == f"releases/{first}"
        result = world.run(*args)
        assert_ok(result)
        assert restarts(world.calls()) == [API] and runs(world) == second
        assert "was never proved there" in result.stderr
        assert world.target("live.unproved") is None
        world.reset_log()
        assert_ok(world.run())
        assert restarts(world.calls()) == [], "proved, so a plain re-run does nothing"

    def test_a_bad_build_goes_back_to_the_last_one_proved(self, world, two):
        first, second = two
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        result = world.run(FAKE_HEALTH_STALE_ON=second)
        assert result.returncode == 1, result.stderr
        assert f"back to {first}, the last build proved there" in result.stderr
        assert "which is answering" in result.stderr
        assert world.target() == f"releases/{first}" and runs(world) == first
        assert world.target("live.unproved") is None

    def test_not_back_across_a_changed_unit(self, world, two):
        """The old units are gone with the first run, so its code would run under
        the new ones: exit 4, naming the deploy that installs both."""
        first, _ = two
        new = {API: unit(API, world.root / "live", version="v2")}
        third = world.build(world.push(new))
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        result = world.run(FAKE_HEALTH_STALE_ON=third)
        assert result.returncode == 4, result.stderr
        assert f"scripts/deploy.sh {first}" in result.stderr
        assert world.target() == f"releases/{third}"
        assert world.target("live.unproved") == f"releases/{first}"
        assert_ok(world.run(first))
        assert world.installed(API) == world.live_units[API] and runs(world) == first
        assert world.target("live.unproved") is None

    def test_while_switching_back(self, world, two):
        """The link names the old build again, and the new one still runs."""
        first, second = two
        result = world.run(
            FAKE_HEALTH_STALE_ON=second, FAKE_TERM_AT=RESTART, FAKE_TERM_NTH="2"
        )
        assert result.returncode == 4, result.stderr
        assert f"scripts/deploy.sh --verify {first}," in result.stderr
        assert world.target() == f"releases/{first}" and runs(world) == second
        assert_ok(world.run(first))
        assert runs(world) == first

    def test_before_the_switch_nothing_is_restarted_after(self, world, two):
        first, _ = two
        world.hooks(HOOKS + "migrate() { kill -TERM $$; }\n")
        assert world.run().returncode == 1
        assert world.target("live.unproved") is None
        world.hooks(HOOKS)
        assert_ok(world.run(first))
        assert restarts(world.calls()) == []

    def test_a_first_deploy_has_nothing_to_go_back_to(self, world):
        build = world.build(world.go_live())
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        assert world.target("live.unproved") == "none"
        result = world.run(FAKE_HEALTH_STALE_ON=build)
        assert result.returncode == 4, result.stderr
        assert "nothing to switch back to" in result.stderr
        assert world.target() == f"releases/{build}"

    def test_a_unit_under_no_target_is_restarted_too(self, world, two):
        """Installed by the interrupted run, and in no link that moves."""
        log = {LOG_SERVICE: unit(LOG_SERVICE, "/")}
        world.install(log)
        world.start(LOG_SERVICE)
        world.push(log)
        assert_ok(world.run())
        world.push({LOG_SERVICE: unit(LOG_SERVICE, "/", version="v2")})
        world.reset_log()
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        world.hooks(HOOKS.replace("*) return 2", f"{LOG_SERVICE}) ;; *) return 2"))
        assert_ok(world.run())
        assert restarts(world.calls()) == [API, LOG_SERVICE]

    def test_a_derived_config_is_compared_with_the_last_proved_build(self, world, two):
        """The interrupted run never got that far, and the link has moved since."""
        world.hooks(HOOKS + 'DERIVED_CONFIGS=("acme.ini")\n')
        world.push({"acme.ini": "a\n"})
        assert_ok(world.run())
        before = world.build(world.main[-1])
        world.push({"acme.ini": "b\n"})
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        result = world.run()
        assert_ok(result)
        assert f"deploy/acme.ini changed since {before}" in result.stderr

    def test_no_restart_is_what_its_advice_repeats(self, world, two):
        world.push({API: unit(API, world.root / "live", version="v2")})
        result = world.run("--no-restart", FAKE_TERM_AT="systemctl daemon-reload")
        assert result.returncode == 4, result.stderr
        assert f"--no-restart {world.build(world.main[-1])}," in result.stderr


class TestAFailureIsNotForgotten:
    def test_a_failed_verify_fails_the_plain_deploy_after_it(self, world, two):
        _, second = two
        assert_ok(world.run())
        bad = {"FAKE_HEALTH_STALE_ON": second}
        assert world.run("--verify", second, **bad).returncode == 4
        assert world.run(**bad).returncode == 4
        assert_ok(world.run())
        assert world.target("live.unproved") is None

    def test_an_old_build_that_does_not_answer_fails_its_own_deploy(self, world, two):
        first, _ = two
        down = {"FAKE_HEALTH_DOWN": "1"}
        assert world.run(**down).returncode == 4
        assert world.target() == f"releases/{first}"
        assert world.run(first, **down).returncode == 4
        assert_ok(world.run(first))

    def test_two_bad_builds_name_the_last_one_proved(self, world, two):
        first, _ = two
        down = {"FAKE_HEALTH_DOWN": "1"}
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        world.push()
        result = world.run(**down)
        assert result.returncode == 4, result.stderr
        assert f"scripts/deploy.sh {first})" in result.stderr
        assert world.target("live.unproved") == f"releases/{first}"

    def test_the_next_build_fails_and_the_unproved_one_is_proved(self, world, two):
        """A fix that fails goes back to what the link named, as ever."""
        _, second = two
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        third = world.build(world.push())
        result = world.run(FAKE_HEALTH_STALE_ON=third)
        assert result.returncode == 1, result.stderr
        assert world.target() == f"releases/{second}" and runs(world) == second
        assert world.target("live.unproved") is None


class TestNoRestart:
    def test_the_next_plain_deploy_restarts_and_proves(self, world, two):
        _, second = two
        result = world.run("--no-restart")
        assert_ok(result)
        assert restarts(world.calls()) == []
        assert "the next deploy restarts and verifies it" in result.stderr
        assert_ok(world.run())
        assert restarts(world.calls()) == [API] and runs(world) == second

    def test_a_proved_build_it_changes_nothing_of_stays_proved(self, world, two):
        first, _ = two
        result = world.run("--no-restart", first)
        assert_ok(result)
        assert world.target("live.unproved") is None
        assert "the next deploy restarts" not in result.stderr

    def test_a_failed_install_puts_everything_back_and_leaves_no_marker(
        self, world, two
    ):
        first, _ = two
        world.push({API: unit(API, world.root / "live", version="v2")})
        result = world.run("--no-restart", FAKE_INSTALL_FAIL=API)
        assert result.returncode == 1, result.stderr
        assert world.target() == f"releases/{first}"
        assert world.target("live.unproved") is None

    def test_a_failed_install_keeps_an_earlier_marker(self, world, two):
        first, _ = two
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        world.push({API: unit(API, world.root / "live", version="v2")})
        assert world.run("--no-restart", FAKE_INSTALL_FAIL=API).returncode == 1
        assert world.target("live.unproved") == f"releases/{first}"


class TestRunningButNotEnabled:
    """A service someone started and never enabled. Once it died it was neither
    enabled nor active, so nothing verified it, and the deploy exited 0."""

    @pytest.fixture
    def started(self, world) -> tuple[str, str]:
        world.hooks(HOOKS + "verify() { return 2; }\n")
        first = world.build(world.go_live())
        assert_ok(world.run())
        enabled = world.enabled()
        enabled.remove(API)
        (world.state / "enabled").write_text("".join(f"{x}\n" for x in enabled))
        second = world.build(world.push())
        world.reset_log()
        return first, second

    def state(self, world) -> str:
        return (world.state / f"{API}.active").read_text().strip()

    def test_one_that_dies_on_the_new_build_switches_back(self, world, started):
        first, second = started
        result = world.run(FAKE_DIES_ON=second)
        assert result.returncode == 1, result.stderr
        assert world.target() == f"releases/{first}"
        assert runs(world) == first and self.state(world) == "active"

    def test_the_next_deploy_still_starts_one_an_interrupt_left_dead(
        self, world, started
    ):
        first, second = started
        result = world.run(FAKE_DIES_ON=second, FAKE_TERM_AT=RESTART, FAKE_TERM_NTH="2")
        assert result.returncode == 4, result.stderr
        assert self.state(world) == "failed"
        assert_ok(world.run(first))
        assert runs(world) == first and self.state(world) == "active"

    def test_one_stopped_by_hand_stays_stopped(self, world, started):
        """Marked or not: inactive is an operator's stop, never a crash."""
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        world.disable(API)
        result = world.run()
        assert_ok(result)
        assert restarts(world.calls()) == [] and self.state(world) == "inactive"
        assert f"{API} is installed but not enabled" in result.stderr


class TestTheMarker:
    def test_no_marker_no_switch(self, world, two):
        first, _ = two
        result = world.run(FAKE_MV_FAIL="1")
        assert result.returncode == 1 and "nothing switched" in result.stderr
        assert world.target() == f"releases/{first}"

    def test_a_switch_that_fails_leaves_none(self, world, two):
        first, _ = two
        result = world.run(FAKE_MV_FAIL="2")
        assert result.returncode == 1 and "nothing switched" in result.stderr
        assert world.target() == f"releases/{first}"
        assert world.target("live.unproved") is None

    def test_each_target_has_its_own(self, world):
        dev = "acme-api-dev.service"
        units = {**world.live_units, dev: unit(dev, world.root / "dev")}
        world.go_live(units)
        world.start(dev)
        assert_ok(world.run())
        world.push()
        # dev is restarted and proved first; live's restart is the second.
        result = world.run(FAKE_TERM_AT=RESTART, FAKE_TERM_NTH="2")
        assert result.returncode == 4
        assert world.target("dev.unproved") is None
        live = world.target("live.unproved")
        assert live
        world.reset_log()
        feature = world.push(branch="feature", units=units)
        assert_ok(world.run("--target", "dev", feature))
        assert world.target("live.unproved") == live
        assert restarts(world.calls()) == [dev]

    def test_the_advice_names_the_target_a_branch_commit_needs(self, world):
        dev = "acme-api-dev.service"
        units = {**world.live_units, dev: unit(dev, world.root / "dev")}
        world.go_live(units)
        world.start(dev)
        assert_ok(world.run())
        feature = world.push(branch="feature", units=units)
        result = world.run("--target", "dev", feature, FAKE_TERM_AT=RESTART)
        build = world.build(feature)
        assert f"scripts/deploy.sh --target dev --verify {build}," in result.stderr
        assert_ok(world.run("--target", "dev", "--verify", build))

    def test_prune_spares_the_build_it_names(self, world, two):
        """Live's marker outlives dev deploys, each of which prunes."""
        first, _ = two
        dev = "acme-api-dev.service"
        body = unit(dev, world.root / "dev")
        world.push({dev: body})
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        assert world.target("live.unproved") == f"releases/{first}"
        for _ in range(3):
            world.push({dev: body})
            assert_ok(world.run("--target", "dev", ACME_DEPLOY_KEEP="0"))
        assert (world.root / "releases" / first / "REVISION").exists()

    def test_the_rerun_that_proves_a_build_keeps_the_one_before_it(self, world, two):
        """What a rollback deploys: by then the link no longer names it."""
        first, second = two
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        assert_ok(world.run(ACME_DEPLOY_KEEP="0"))
        left = {p.name for p in (world.root / "releases").iterdir()}
        assert left == {first, second}

    def test_a_pruned_last_proved_build_is_not_gone_back_to(self, world, two):
        first, second = two
        assert world.run(FAKE_TERM_AT=RESTART).returncode == 4
        world.cleanup()
        (world.root / "releases" / first / "REVISION").unlink()
        world.root.chmod(0o555)
        result = world.run(FAKE_HEALTH_STALE_ON=second)
        assert result.returncode == 4, result.stderr
        assert world.target() == f"releases/{second}"
