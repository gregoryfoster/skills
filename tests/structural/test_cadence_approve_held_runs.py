"""The measurement PR's checks start with no human step (#803).

In `pr` mode the cadence pushes `context/weekly-measurement` and opens or
updates one PR with `GITHUB_TOKEN`. GitHub creates that push's `pull_request`
runs and holds them for a maintainer's approval (`action_required`, no jobs),
so on a repo whose default branch requires a check the PR sat `BLOCKED` every
week until a human closed and reopened it (#751).

Measured on a scratch repo with a required check (#803, plan comment
7846094100):
- a `workflow_dispatch` run of the CI on the branch never satisfies the PR's
  required check, whoever dispatches it and whether or not the held run is
  deleted first, so the issue's proposal was dropped;
- `POST …/actions/runs/{id}/approve` with the workflow's own `GITHUB_TOKEN`
  (`actions: write`) is accepted (201), the real `pull_request` run executes,
  and the PR reads `CLEAN` and merges, for a fresh PR and for a later run's
  push to it, which gets a held run of its own;
- a held run appears 7–8 s after the push, one per `pull_request` workflow.

So a `pr` render adds a `start-checks` job that approves the held runs on the
commit the measure job pushed. It holds `actions: write` and nothing else, and
checks nothing out (skills CR 5066): that token may approve any held run and
dispatch workflows, so it never meets the key or the vendored scripts. A
refusal fails the run (the operator's pick on #803); a transient failure does
not (skills CR 5069, CR 5072). No held run within the minute is a notice: a
repo may run no `pull_request` workflow on the branch.

Uses `test_cadence_merge_mode`'s rig: a bare origin, fresh runner clones, a
fake `gh` serving the Actions endpoints, and a `sleep` that only logs. The rig
runs the start-checks job after a commit step that output `pushed`.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

from tests.structural.test_cadence_merge_mode import (
    PR_BRANCH,
    START_CHECKS,
    Rig,
    _git,
    _init,
    _install,
    _render,
    _steps,
)

REPO = "o/r"
CRON = ("--cron", "0 15 * * 1")
WF = Path(".github/workflows/context-cadence.yml")


def _runs(rig: Rig, *runs: dict) -> None:
    (rig.gh / "runs.json").write_text(json.dumps(list(runs)))


def _held(run_id: int, head: str = "@head", **over) -> dict:
    """A run as GitHub lists a held one: completed, action_required."""
    run = {
        "id": run_id,
        "head_sha": head,
        "event": "pull_request",
        "status": "completed",
        "conclusion": "action_required",
        "repo": REPO,
    }
    run.update(over)
    return run


def _lines(rig: Rig, name: str) -> list[str]:
    f = rig.gh / name
    return f.read_text().split() if f.exists() else []


def _approved(rig: Rig) -> list[int]:
    return [int(x) for x in _lines(rig, "approved")]


def _flag(rig: Rig, name: str, text: str = "") -> None:
    (rig.gh / name).write_text(text)


def _ok(rig: Rig, r: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
    """The measure job and the start-checks job both green; the latter's
    result."""
    assert r.returncode == 0, r.stdout + r.stderr
    assert rig.start_checks is not None, "the start-checks job did not run"
    sc = rig.start_checks
    assert sc.returncode == 0, sc.stdout + sc.stderr
    return sc


class TestTheRender:
    def test_only_a_pr_render_has_the_job(self, tmp_path: Path):
        direct = yaml.safe_load(_render(tmp_path, None, "d"))
        pr = yaml.safe_load(_render(tmp_path, "pr\n", "p"))
        assert list(direct["jobs"]) == ["measure"]
        assert list(pr["jobs"]) == ["measure", START_CHECKS]

    def test_no_job_holding_the_key_holds_actions_write(self, tmp_path: Path):
        """CR 5066: actions: write may approve a fork's held run and dispatch
        workflows that hold their own secrets. It lives only in a job that
        checks nothing out and reads no secret."""
        doc = yaml.safe_load(_render(tmp_path, "pr\n"))
        assert "actions" not in doc["permissions"]
        assert "permissions" not in doc["jobs"]["measure"]
        job = doc["jobs"][START_CHECKS]
        assert job["permissions"] == {"actions": "write"}
        text = yaml.safe_dump(job)
        assert "secrets." not in text
        assert not [s for s in job["steps"] if "uses" in s], "it checks nothing out"

    def test_it_runs_only_after_a_push(self, tmp_path: Path):
        doc = yaml.safe_load(_render(tmp_path, "pr\n"))
        job = doc["jobs"][START_CHECKS]
        assert job["needs"] == "measure"
        assert job["if"] == (
            "${{ !cancelled() && needs.measure.outputs.pushed != '' }}"
        )
        assert doc["jobs"]["measure"]["outputs"] == {
            "pushed": "${{ steps.commit.outputs.pushed }}"
        }

    def test_it_never_dispatches(self, tmp_path: Path):
        """A dispatched run's check never satisfied the required check [#803,
        measured three ways], so the job must not lean on one."""
        (script,) = _steps(_render(tmp_path, "pr\n"), START_CHECKS).values()
        assert "workflow run" not in script and "/dispatches" not in script
        assert "/approve" in script

    def test_its_script_parses_and_runs_no_live_substitution(self, tmp_path: Path):
        from tests.structural.test_cadence_rendered_shell import _strip_heredocs

        (script,) = _steps(_render(tmp_path, "pr\n"), START_CHECKS).values()
        r = subprocess.run(["bash", "-n"], input=script, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        live = [ln for ln in _strip_heredocs(script) if re.search(r"(?<!\\)`", ln)]
        assert not live, live


class TestAFreshPr:
    def test_its_held_run_is_approved(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101, appear=2))
        sc = _ok(rig, rig.run("2026-10-08"))
        assert [c for c in rig.calls() if c.startswith("pr create")], rig.calls()
        assert _approved(rig) == [101]
        assert "approved held run 101" in sc.stdout

    def test_it_lists_the_commit_the_measure_job_pushed(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _ok(rig, rig.run("2026-10-08"))
        tip = _git(rig.origin, "rev-parse", PR_BRANCH)
        listing = next(c for c in rig.calls() if "/actions/runs?" in c)
        assert f"head_sha={tip}" in listing, listing
        assert "event=pull_request" in listing and "status=action_required" in listing

    def test_every_workflows_run_is_approved_even_a_late_one(self, tmp_path: Path):
        """One held run per `pull_request` workflow, and they need not appear
        together (CR 5068): the whole minute is polled."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101, appear=1), _held(102, appear=4), _held(103, appear=12))
        _ok(rig, rig.run("2026-10-08"))
        assert sorted(_approved(rig)) == [101, 102, 103]
        assert sum(int(s) for s in _lines(rig, "sleeps")) == 60

    def test_a_run_still_listed_after_approval_is_approved_once(self, tmp_path: Path):
        """CR 5071: GitHub's listing can lag the approval."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _flag(rig, "approve_stays")
        _ok(rig, rig.run("2026-10-08"))
        assert _lines(rig, "approve_calls") == ["101"]


class TestALaterPush:
    def test_the_open_prs_new_held_run_is_approved(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _ok(rig, rig.run("2026-10-08"))
        first = _git(rig.origin, "rev-parse", PR_BRANCH)
        # The first push's run, approved and run; the second push gets its own.
        _runs(
            rig,
            _held(101, head=first, conclusion="success"),
            _held(102),
        )
        r = rig.run("2026-10-15")
        assert "updated PR #" in r.stdout
        _ok(rig, r)
        assert _approved(rig) == [101, 102]


class TestAMeasureJobThatFails:
    """#865: a step after the push can fail the measure job. The row is on the
    PR by then, so its held runs still need approving."""

    def test_after_the_push_the_held_run_is_still_approved(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _ok(rig, rig.run("2026-10-08", fails_after_push=True))
        assert _approved(rig) == [101]

    def test_a_refused_push_skips_the_job(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        hook = rig.origin / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'GH013: refused' >&2\nexit 1\n")
        hook.chmod(0o755)
        r = rig.run("2026-10-08")
        assert r.returncode != 0 and "was not pushed" in r.stdout, r.stdout
        assert rig.start_checks is None
        assert _approved(rig) == []

    def test_a_cancelled_run_approves_nothing(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        assert rig.run("2026-10-08", cancelled=True).returncode == 0
        assert rig.start_checks is None


class TestWhatIsNotApproved:
    def test_an_older_head_a_fork_and_other_events_are_left_alone(self, tmp_path: Path):
        """Required checks read the head, so a run held on an older commit is
        stale; a fork's run is not this job's to start."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(
            rig,
            _held(201, head="0" * 40),
            _held(202, repo="someone/r"),
            _held(203, event="push"),
            _held(205, conclusion="success"),
            _held(204),
        )
        _ok(rig, rig.run("2026-10-08"))
        assert _approved(rig) == [204]

    def test_a_direct_run_skips_the_job(self, tmp_path: Path):
        """The knob says direct at run time: nothing is pushed to a PR, so the
        measure job outputs no commit and the job is skipped."""
        rig = Rig(tmp_path, knob="direct\n")
        rig.rendered = _render(tmp_path, "pr\n", "pr-render")
        _runs(rig, _held(101))
        assert rig.run("2026-10-08").returncode == 0
        assert rig.start_checks is None
        assert not [c for c in rig.calls() if c.startswith("api ")]

    def test_a_failed_pr_create_skips_the_job(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _flag(rig, "create_err", "boom\n")
        assert rig.run("2026-10-08").returncode != 0
        assert rig.start_checks is None


class TestWhenItCannot:
    def test_an_approval_refused_twice_fails_the_run(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _flag(rig, "approve_err", "HTTP 403: Resource not accessible\n")
        assert rig.run("2026-10-08").returncode == 0, "the measure job is green"
        sc = rig.start_checks
        assert sc.returncode != 0, sc.stdout
        err = [ln for ln in sc.stdout.splitlines() if ln.startswith("::error::")]
        assert err and "101" in err[0], sc.stdout
        assert "HTTP 403" in sc.stderr, "gh's own error reaches the log"
        assert _lines(rig, "approve_calls") == ["101", "101"]
        # The row and the PR are already there; the error says what's left.
        assert rig.has_branch(PR_BRANCH)
        assert "close and reopen" in sc.stdout and "actions: write" in sc.stdout

    def test_a_momentary_refusal_is_tried_again(self, tmp_path: Path):
        """CR 5069: a 502 is not a refusal."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _flag(rig, "approve_err_once")
        sc = _ok(rig, rig.run("2026-10-08"))
        assert _approved(rig) == [101]
        assert "second try" in sc.stdout

    def test_a_run_started_meanwhile_is_not_a_failure(self, tmp_path: Path):
        """CR 5072: a human approved it between the listing and the POST."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _flag(rig, "approve_raced")
        sc = _ok(rig, rig.run("2026-10-08"))
        assert "started meanwhile" in sc.stdout
        assert _lines(rig, "approve_calls") == ["101"]

    def test_a_failed_listing_is_tried_again(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _flag(rig, "list_runs_err_once")
        sc = _ok(rig, rig.run("2026-10-08"))
        assert "::warning::" in sc.stdout
        assert _approved(rig) == [101]

    def test_no_listing_in_a_minute_fails_the_run(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        _flag(rig, "list_runs_err", "HTTP 502\n")
        rig.run("2026-10-08")
        sc = rig.start_checks
        assert sc.returncode != 0, sc.stdout
        assert "::error::" in sc.stdout
        assert _approved(rig) == []

    def test_no_held_run_in_a_minute_is_a_notice(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        sc = _ok(rig, rig.run("2026-10-08"))
        assert "::notice::" in sc.stdout and "::error::" not in sc.stdout
        assert sum(int(s) for s in _lines(rig, "sleeps")) == 60
        assert _approved(rig) == []

    def test_no_repository_named_fails_rather_than_guessing(self, tmp_path: Path):
        """Outside Actions there is no GITHUB_REPOSITORY, and the API path
        would name no repo."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        rig.start_checks_unset = ("GITHUB_REPOSITORY",)
        rig.run("2026-10-08")
        sc = rig.start_checks
        assert sc.returncode != 0, sc.stdout
        assert "GITHUB_REPOSITORY" in sc.stdout
        assert _approved(rig) == []


def test_check_reads_a_render_without_the_job_as_behind(tmp_path: Path):
    """#803's done-when: --check reports a render that predates this as
    behind. The whole-file comparison (#647) is what says it."""
    repo = _init(tmp_path / "r", "https://github.com/CannObserv/processor.git")
    r = _install(repo, *CRON, "--merge-mode", "pr")
    assert r.returncode == 0, r.stdout + r.stderr
    wf = repo / WF
    text = wf.read_text()
    cut = text.index("\n  # merge_mode pr (gregoryfoster/skills#803)")
    wf.write_text(text[: cut + 1])
    assert f"\n  {START_CHECKS}:" not in wf.read_text()
    c = _install(repo, "--check", "--merge-mode", "pr")
    assert re.search(r"^re-render: +behind\b", c.stdout, re.M), c.stdout
