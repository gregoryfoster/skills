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
- `POST …/actions/runs/{id}/approve` with the job's own `GITHUB_TOKEN`
  (`actions: write`) is accepted (201), the real `pull_request` run executes,
  and the PR reads `CLEAN` and merges, for a fresh PR and for a later run's
  push to it, which gets a held run of its own;
- a held run appears 7–8 s after the push, one per `pull_request` workflow.

So a `pr` render asks for `actions: write` and, after each push, approves the
held runs on the commit it pushed. A refusal fails the run (the operator's
pick on #803): the PR is blocked until a human acts, and red is how this job
says its mechanism broke. No held run within the window is a notice, not a
failure: a repo may run no `pull_request` workflow on the branch.

Uses `test_cadence_merge_mode`'s rig: a bare origin, fresh runner clones, a
fake `gh` serving the two Actions endpoints, and a `sleep` that only logs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from tests.structural.test_cadence_merge_mode import (
    PR_BRANCH,
    Rig,
    _git,
    _init,
    _install,
    _render,
)

REPO = "o/r"
CRON = ("--cron", "0 15 * * 1")
WF = Path(".github/workflows/context-cadence.yml")
START = "# >>> start the PR's checks"
END = "# <<< start the PR's checks"


def _runs(rig: Rig, *runs: dict) -> None:
    (rig.gh / "runs.json").write_text(json.dumps(list(runs)))


def _held(run_id: int, head: str = "@head", **over) -> dict:
    run = {
        "id": run_id,
        "head_sha": head,
        "event": "pull_request",
        "status": "action_required",
        "repo": REPO,
    }
    run.update(over)
    return run


def _approved(rig: Rig) -> list[int]:
    f = rig.gh / "approved"
    return [int(x) for x in f.read_text().split()] if f.exists() else []


def _slept(rig: Rig) -> list[str]:
    f = rig.gh / "sleeps"
    return f.read_text().split() if f.exists() else []


def _listings(rig: Rig) -> list[str]:
    return [c for c in rig.calls() if c.startswith("api ") and "/actions/runs?" in c]


class TestTheRender:
    def test_only_a_pr_render_may_approve_runs(self, tmp_path: Path):
        direct = _render(tmp_path, None, "d")
        pr = _render(tmp_path, "pr\n", "p")
        assert "actions" not in yaml.safe_load(direct)["permissions"]
        assert yaml.safe_load(pr)["permissions"]["actions"] == "write"
        assert "/approve" not in direct
        assert pr.count(START) == 1 and pr.count(END) == 1

    def test_the_approval_is_never_a_dispatch(self, tmp_path: Path):
        """A dispatched run's check never satisfied the required check [#803,
        measured three ways], so the render must not lean on one."""
        block = _render(tmp_path, "pr\n").split(START, 1)[1].split(END, 1)[0]
        assert "gh workflow run" not in block
        assert "/approve" in block


class TestAFreshPr:
    def test_its_held_run_is_approved(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101, appear=2))
        r = rig.run("2026-10-08")
        assert r.returncode == 0, r.stdout + r.stderr
        assert [c for c in rig.calls() if c.startswith("pr create")], rig.calls()
        assert _approved(rig) == [101]
        assert "approved held run 101" in r.stdout

    def test_it_lists_the_commit_it_pushed(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        assert rig.run("2026-10-08").returncode == 0
        tip = _git(rig.origin, "rev-parse", PR_BRANCH)
        listing = _listings(rig)[0]
        assert f"head_sha={tip}" in listing, listing
        assert "event=pull_request" in listing and "status=action_required" in listing

    def test_every_pull_request_workflows_run_is_approved(self, tmp_path: Path):
        """One held run per `pull_request` workflow, not always listed at
        once: the poll goes on until a listing finds nothing new."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101, appear=1), _held(102, appear=2))
        r = rig.run("2026-10-08")
        assert r.returncode == 0, r.stdout + r.stderr
        assert sorted(_approved(rig)) == [101, 102]
        assert len(_listings(rig)) == 3, (
            "it stops at the first listing with nothing new"
        )


class TestALaterPush:
    def test_the_open_prs_new_held_run_is_approved(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        assert rig.run("2026-10-08").returncode == 0
        first = _git(rig.origin, "rev-parse", PR_BRANCH)
        # The first push's run, now run; the second push gets one of its own.
        _runs(rig, _held(101, head=first, status="completed"), _held(102))
        r = rig.run("2026-10-15")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "updated PR #" in r.stdout
        assert _approved(rig) == [101, 102]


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
            _held(204),
        )
        r = rig.run("2026-10-08")
        assert r.returncode == 0, r.stdout + r.stderr
        assert _approved(rig) == [204]

    def test_a_direct_run_never_calls_the_api(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="direct\n")
        rig.rendered = _render(tmp_path, "pr\n", "pr-render")
        _runs(rig, _held(101))
        assert rig.run("2026-10-08").returncode == 0
        assert not [c for c in rig.calls() if c.startswith("api ")]


class TestWhenItCannot:
    def test_a_refused_approval_fails_the_run(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        (rig.gh / "approve_err").write_text("HTTP 403: Resource not accessible\n")
        r = rig.run("2026-10-08")
        assert r.returncode != 0, r.stdout
        err = [ln for ln in r.stdout.splitlines() if ln.startswith("::error::")]
        assert err and "101" in err[0], r.stdout
        # The row and the PR are already there; the error says what's left.
        assert rig.has_branch(PR_BRANCH)
        assert [c for c in rig.calls() if c.startswith("pr create")]
        assert "close and reopen" in r.stdout
        assert "actions: write" in r.stdout

    def test_an_unreadable_listing_fails_the_run(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        (rig.gh / "list_runs_err").write_text("HTTP 502\n")
        r = rig.run("2026-10-08")
        assert r.returncode != 0, r.stdout
        assert "::error::" in r.stdout
        assert _approved(rig) == []

    def test_no_held_run_in_a_minute_is_a_notice(self, tmp_path: Path):
        rig = Rig(tmp_path, knob="pr\n")
        r = rig.run("2026-10-08")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "::notice::" in r.stdout and "::error::" not in r.stdout
        assert sum(int(s) for s in _slept(rig)) == 60, _slept(rig)
        assert _approved(rig) == []

    def test_no_repository_named_fails_rather_than_guessing(self, tmp_path: Path):
        """Outside Actions there is no GITHUB_REPOSITORY, and the API path
        would name no repo."""
        rig = Rig(tmp_path, knob="pr\n")
        _runs(rig, _held(101))
        real = rig.step

        def step(name, cwd, env):
            env = {k: v for k, v in env.items() if k != "GITHUB_REPOSITORY"}
            return real(name, cwd, env)

        rig.step = step
        r = rig.run("2026-10-08")
        assert r.returncode != 0, r.stdout
        assert "GITHUB_REPOSITORY" in r.stdout
        assert _approved(rig) == []


def test_check_reads_a_render_without_the_approval_as_behind(tmp_path: Path):
    """#803's done-when: --check reports a render that predates this as
    behind. The whole-file comparison (#647) is what says it."""
    repo = _init(tmp_path / "r", "https://github.com/CannObserv/processor.git")
    r = _install(repo, *CRON, "--merge-mode", "pr")
    assert r.returncode == 0, r.stdout + r.stderr
    wf = repo / WF
    text = wf.read_text()
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    head = head[: head.rstrip(" ").rfind("\n") + 1]
    tail = tail[tail.find("\n") + 1 :]
    old = re.sub(r"\n(  #[^\n]*\n)*  actions: write\n", "\n", head + tail)
    assert old != text and "actions: write" not in old
    wf.write_text(old)
    c = _install(repo, "--check", "--merge-mode", "pr")
    assert re.search(r"^re-render: +behind\b", c.stdout, re.M), c.stdout
