"""This repo's deploy hooks, run through its installed core (deploying-releases, #640).

Written once by deploying-releases' ``install.sh --harness``; the repo owns it
after. ``deploy_harness.py`` beside it is the installed harness, never edited
here: it builds a throwaway origin, checkout, deploy root and host from this
repo's own tree, with stubs for systemd, sudo, uv and GitHub, and runs
``scripts/deploy.sh`` there with these hooks.

What to write: a few lines per hook. Register the fake each verify helper
needs in the ``harness`` fixture, then, per case, the world and the outcome:
the deploy exits 0 and live is on the build, or, given a failure, it switches
back with exit 1. ``deploy_harness.py``'s docstring lists the ``FAKE_*``
failures. Linux only, as the core is: elsewhere these skip, loudly, and
``GNUBIN_REQUIRED=1`` makes that a failure (set it in a Linux CI job).
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
HARNESS = HERE / "deploy_harness.py"
MARK_SHA = "# deploying-releases-harness-sha256: "


def _load():
    """By path, so no package layout under tests/ is assumed."""
    spec = importlib.util.spec_from_file_location("deploy_harness", HARNESS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deploy_harness = _load()


@pytest.fixture
def harness(tmp_path):
    h = deploy_harness.Harness(REPO, tmp_path)
    # One fake per verify helper the hooks' verify() calls, for example:
    #   h.health("http://127.0.0.1:8000/health", f"{h.project}-api.service")
    #   h.health(url, unit, body={"data": {"build": h.BUILD}}), for a hook's own jq
    #   h.journal(f"{h.project}-probe.service", "Probe summary")
    #   h.forced_run(f"{h.project}-backup.service", tmp_path / "backup.json")
    yield h
    h.cleanup()


def long_running(h) -> list[str]:
    """The enabled services the core restarts: not a template, not a oneshot."""
    return [
        name
        for name in h.enabled()
        if name.endswith(".service")
        and "@" not in name
        and "Type=oneshot" not in (h.installed(name) or "").splitlines()
    ]


def test_the_harness_is_unedited():
    text = HARNESS.read_text()
    match = re.search(rf"^{re.escape(MARK_SHA)}(\w+)$", text, flags=re.M)
    assert match, "deploy_harness.py has no marker: run install.sh --harness"
    zeroed = text.replace(match.group(0), MARK_SHA + "0" * 64, 1)
    assert hashlib.sha256(zeroed.encode()).hexdigest() == match.group(1), (
        "tests/deploy/deploy_harness.py was edited by hand: raise the change on "
        "gregoryfoster/skills, then install.sh --harness"
    )


def test_a_deploy_of_main_verifies(harness):
    result = harness.deploy()
    assert result.returncode == 0, result.stdout + result.stderr
    build = harness.build(harness.main[-1])
    linked = [harness.target(t) for t in ("dev", "live")]
    assert any(linked), "the deploy switched no target"
    assert all(link.endswith(f"releases/{build}") for link in linked if link)


def test_a_service_that_dies_on_the_new_build_switches_back(harness):
    if not long_running(harness):
        pytest.skip("no enabled long-running service: nothing restarts to die")
    assert harness.deploy().returncode == 0
    before = [harness.target(t) for t in ("dev", "live")]
    sha = harness.push()
    result = harness.deploy(FAKE_DIES_ON=harness.build(sha))
    assert result.returncode == 1, result.stdout + result.stderr
    assert [harness.target(t) for t in ("dev", "live")] == before


def test_a_first_deploy_that_fails_puts_the_checkouts_units_back(harness):
    """A retrofit's cutover, and its way back: the units run the checkout, and
    the first build dies. For the plain form alone: after ``--no-restart``, a
    failed ``--verify`` puts nothing back. Delete it once the repo has cut over."""
    if not long_running(harness):
        pytest.skip("no enabled long-running service: nothing restarts to die")
    old = {}
    for path in harness.unit_dir.iterdir():
        text = path.read_text()
        for target in ("live", "dev"):
            text = text.replace(f"{harness.root}/{target}", str(harness.checkout))
        path.write_text(text)
        old[path.name] = text
    result = harness.deploy(FAKE_DIES_ON=harness.build(harness.main[-1]))
    assert result.returncode == 1, result.stdout + result.stderr
    assert [harness.target(t) for t in ("dev", "live")] == [None, None]
    assert {p.name: p.read_text() for p in harness.unit_dir.iterdir()} == old
    assert all(harness.active(name) for name in long_running(harness))
