"""`pr-merge.sh wait-main`: the default branch's push run gates the pull (#766).

Under `on-green` the post-merge pass pulled the merge commit into the main
checkout at once. Where that checkout is a unit's `WorkingDirectory=`, the
pull is production, and it landed before the push run on the merge commit
reported: about 100 s of a tree no CI had seen
(CannObserv/wslcb-licensing-tracker PR #288, 2026-12-13). With strict
required checks off, and attestation's skipped `test`, that push run is the
first test of the tree that lands. `wait-main <merge-sha>` waits on it with
`merge`'s own green, re-reads the tip once green and waits on a tip that
moved, and prints the SHA it proved, which the pull fast-forwards to. Its
codes parallel `merge`'s, after a merge that already happened: 1 red, 3 no
push-triggered check, 4 pending at the timeout.

The fake `gh` and the `World` are test_pr_merge.py's.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.structural.test_pr_merge import MERGE_SHA, OTHER, SCRIPT, World, _run

FAST = ["--interval", "0", "--settle", "0", "--timeout", "30"]


@pytest.fixture
def world(tmp_path: Path) -> World:
    if shutil.which("jq") is None:
        pytest.skip("the fake gh applies --jq with jq")
    w = World(tmp_path)
    w.tip(MERGE_SHA)
    return w


def _wait(world: World, *extra: str, sha: str = MERGE_SHA):
    return world.run("wait-main", sha, *FAST, *extra)


def _last(result) -> list[str]:
    return result.stdout.splitlines()[-1].split("\t")


def test_a_green_push_run_proves_the_merge_commit(world):
    world.checks([_run("Tests")], sha=MERGE_SHA)
    result = _wait(world)
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert _last(result) == ["green", MERGE_SHA]
    assert "check\tsuccess\tTests\t" in result.stdout
    assert [c for c in world.calls() if f"commits/{MERGE_SHA}/check-runs" in c]


def test_a_red_push_run_stops_before_the_pull(world):
    world.checks([_run("Tests", "failure")], sha=MERGE_SHA)
    result = _wait(world)
    assert result.returncode == 1, (result.returncode, result.stderr)
    assert "check\tfailure\tTests\t" in result.stdout
    assert "green" not in result.stdout
    assert "nothing was pulled" in result.stderr, result.stderr


def test_no_push_triggered_check_stops_and_asks(world):
    world.checks([], sha=MERGE_SHA)
    result = _wait(world)
    assert result.returncode == 3, (result.returncode, result.stderr)
    assert "--allow-no-checks" in result.stderr


def test_no_push_triggered_check_proves_nothing_until_allowed(world):
    world.checks([], sha=MERGE_SHA)
    result = _wait(world, "--allow-no-checks")
    assert result.returncode == 0, result.stderr
    assert _last(result) == ["green", MERGE_SHA]


def test_a_slow_push_run_is_waited_on(world):
    world.checks([_run("Tests", None, "in_progress")], n=1, sha=MERGE_SHA)
    world.checks([_run("Tests", None, "in_progress")], n=2, sha=MERGE_SHA)
    world.checks([_run("Tests")], n=3, sha=MERGE_SHA)
    result = _wait(world)
    assert result.returncode == 0, result.stderr
    assert _last(result) == ["green", MERGE_SHA]
    assert "waiting on 1 of 1" in result.stderr, result.stderr


def test_a_push_run_pending_past_the_timeout_resumes_with_wait_main(world):
    world.checks([_run("Tests", None, "queued")], sha=MERGE_SHA)
    result = _wait(world, "--timeout", "0")
    assert result.returncode == 4, (result.returncode, result.stderr)
    assert "wait-main" in result.stderr and "nothing was pulled" in result.stderr


def test_a_tip_that_moved_is_waited_on_too(world):
    world.checks([_run("Tests")], sha=MERGE_SHA)
    world.tip(OTHER)
    world.checks([_run("Tests", None, "in_progress")], n=1, sha=OTHER)
    world.checks([_run("Tests")], n=2, sha=OTHER)
    result = _wait(world)
    assert result.returncode == 0, result.stderr
    assert _last(result) == ["green", OTHER]
    assert [c for c in world.calls() if f"commits/{OTHER}/check-runs" in c]
    assert "moved" in result.stderr, result.stderr


def test_a_moved_tip_whose_run_is_red_stops_before_the_pull(world):
    world.checks([_run("Tests")], sha=MERGE_SHA)
    world.tip(OTHER)
    world.checks([_run("Tests", "failure")], sha=OTHER)
    result = _wait(world)
    assert result.returncode == 1, result.stderr
    assert "green" not in result.stdout


def test_a_red_commit_status_on_the_merge_commit_is_red(world):
    world.checks([], sha=MERGE_SHA)
    world.statuses(
        [{"context": "ci/x", "state": "failure", "target_url": None}], sha=MERGE_SHA
    )
    result = _wait(world)
    assert result.returncode == 1, result.stderr


@pytest.mark.parametrize("key", ["checks", "status", "branch", "repo"])
def test_a_failed_gh_read_is_no_verdict(world, key):
    world.checks([_run("Tests")])
    world.fail(key, f"HTTP 502: {key}")
    result = _wait(world)
    assert result.returncode == 2, (result.returncode, result.stderr)
    assert "green" not in result.stdout


@pytest.mark.parametrize(
    "args",
    [[], ["abc"], [MERGE_SHA, "--timeout", "x"], [MERGE_SHA, "--method", "merge"]],
)
def test_a_bad_argument_is_exit_2_and_calls_nothing(world, args):
    result = world.run("wait-main", *args)
    assert result.returncode == 2, result.stderr
    assert world.calls() == []


def test_help_names_wait_main_and_its_exits():
    import subprocess

    out = subprocess.run(
        ["bash", str(SCRIPT), "--help"], capture_output=True, text=True, check=True
    ).stdout
    assert "wait-main <sha>" in out
    assert "nothing was pulled" in out or "not pulled" in out


# --- CR 4166, 4168, 4172 ----------------------------------------------------


def test_a_run_cancelled_by_a_later_push_waits_on_the_tip(world):
    """CR 4166: a concurrency group cancels the merge commit's run when a
    later merge lands; that is superseded, not red."""
    world.checks([_run("Tests", "cancelled")], sha=MERGE_SHA)
    world.tip(OTHER)
    world.checks([_run("Tests")], sha=OTHER)
    result = _wait(world)
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert _last(result) == ["green", OTHER]
    assert "cancelled" in result.stderr


def test_a_cancelled_run_on_the_tip_itself_is_red(world):
    world.checks([_run("Tests", "cancelled")], sha=MERGE_SHA)
    result = _wait(world)
    assert result.returncode == 1, result.stderr


def test_allow_no_checks_does_not_green_a_later_tip_before_settle(world):
    """CR 4168: the yes was for the merge commit; the tip's run may not have
    registered on the first poll.

    The settle is long on purpose (#855). `SECONDS` moves in whole seconds, so
    a settle of 1 is met by one tick, however little time has passed. The red
    ends the wait, so a long one costs nothing."""
    world.checks([], sha=MERGE_SHA)
    world.tip(OTHER)
    world.checks([], n=1, sha=OTHER)
    world.checks([_run("Tests", None, "in_progress")], n=2, sha=OTHER)
    world.checks([_run("Tests", "failure")], n=3, sha=OTHER)
    result = world.run(
        "wait-main",
        MERGE_SHA,
        "--interval",
        "0",
        "--settle",
        "30",
        "--timeout",
        "30",
        "--allow-no-checks",
    )
    assert result.returncode == 1, (result.returncode, result.stdout, result.stderr)
    assert "green" not in result.stdout


def test_red_on_a_later_tip_names_the_proved_merge(world):
    """CR 4172: the red belongs to a later merge; ours was proved green."""
    world.checks([_run("Tests")], sha=MERGE_SHA)
    world.tip(OTHER)
    world.checks([_run("Tests", "failure")], sha=OTHER)
    result = _wait(world)
    assert result.returncode == 1, result.stderr
    assert f"a later merge than {MERGE_SHA}" in result.stderr, result.stderr
    assert f"{MERGE_SHA} was proved green" in result.stderr, result.stderr
