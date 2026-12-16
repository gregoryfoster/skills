"""deploying-releases' core version 2: a merge commit merge-check skipped (#776).

#537 step 11's template skips a merge commit's jobs when a passing
pull_request run already tested its tree. Version 1's CI gate refused any job
that wasn't `success`, so a core repo couldn't deploy those merge commits.
Version 2 accepts that push run, but only with the tested-tree evidence, read
as `init-project-fastapi/assets/ci_tested.sh` and `coordinating-epics`'
verify-ci read it. `test_init_fastapi_ci_tested.py` holds the three readers to
one verdict per job shape. These cases run the whole path through the rig:

- the push run concluded success, `merge-check` passed and every other job
  skipped. A run with some jobs run and others skipped is refused;
- the commit is a merge, and a pull_request run of CI_WORKFLOW on its second
  parent is from the repo, completed and green;
- in that run every job passed (`merge-check` may skip), each job the push
  skipped is there, and a step names `tested tree <tree(M)>`.

Linux only, as the rest of the core's tests are.
"""

from __future__ import annotations

import json

import pytest

from tests.structural.deploying_releases_rig import (
    HOOKS,
    JOB,
    World,
    assert_ok,
    require_linux_tools,
)

GATE = "merge-check"
SLUG = "CannObserv/acme"


@pytest.fixture
def world(tmp_path):
    require_linux_tools()
    w = World(tmp_path)
    yield w
    w.cleanup()


def job(name: str, conclusion: str = "success", tree: str | None = None) -> dict:
    steps = [{"name": "Set up job", "conclusion": "success"}]
    if tree:
        steps.append({"name": f"tested tree {tree}", "conclusion": "success"})
    return {
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "steps": steps,
    }


def pr_run(head: str, run_id: int = 7, **over) -> dict:
    run = {
        "id": run_id,
        "html_url": f"https://github.test/runs/{run_id}",
        "event": "pull_request",
        "head_sha": head,
        "head_repository": {"full_name": SLUG},
        "status": "completed",
        "conclusion": "success",
        "created_at": f"2026-12-0{min(run_id, 9)}T00:00:00Z",
    }
    run.update(over)
    return run


def push_run(sha: str, conclusion: str) -> dict:
    return {
        "id": 1,
        "head_sha": sha,
        "event": "push",
        "head_branch": "main",
        "status": "completed",
        "conclusion": conclusion,
        "created_at": "2026-10-01T00:00:00Z",
        "html_url": "https://github.test/runs/1",
    }


def skipped_push(world: World, *others: dict) -> None:
    """Push run 1 (the stub's default): merge-check passed, JOB skipped."""
    world.serve_jobs(1, [job(GATE), job(JOB, "skipped"), *others])


def github_calls(world: World) -> list[str]:
    return [c for c in world.calls() if c.startswith("curl https://api.github.com/")]


@pytest.fixture
def merged(world):
    """Live on main; then a PR's merge commit whose push run merge-check
    skipped, and that PR's own run, which tested the merge's tree."""
    world.go_live()
    merge, head, tree = world.push_merge()
    skipped_push(world)
    world.serve_pr_runs([pr_run(head)])
    world.serve_jobs(7, [job(GATE, "skipped"), job(JOB, tree=tree)])
    world.reset_log()
    return {"merge": merge, "head": head, "tree": tree}


class TestTheTestedTreeIsTheEvidence:
    def test_a_skipped_merge_commit_deploys_on_its_pr_runs_tested_tree(
        self, world, merged
    ):
        result = world.run()
        assert_ok(result)
        assert world.target() == f"releases/{world.build(merged['merge'])}"
        assert "tested by https://github.test/runs/7" in result.stderr
        assert merged["tree"][:12] in result.stderr
        journaled = [c for c in world.calls() if c.startswith("logger")]
        assert any("tested by https://github.test/runs/7" in c for c in journaled)

    def test_the_pr_runs_are_ci_workflows_on_the_merges_second_parent(
        self, world, merged
    ):
        assert_ok(world.run())
        calls = github_calls(world)
        (pr,) = [c for c in calls if "event=pull_request" in c]
        assert (
            f"/repos/{SLUG}/actions/workflows/ci.yml/runs?head_sha={merged['head']}"
            in pr
        )
        assert any(c.endswith("/actions/runs/7/jobs?per_page=100") for c in calls)

    def test_the_evidence_costs_two_calls_when_the_first_candidate_holds(
        self, world, merged
    ):
        """Decision 3: anonymous reads are 60 an hour per address. A finished
        push run costs 2; its evidence 1 runs list and 1 jobs list."""
        assert_ok(world.run())
        assert len(github_calls(world)) == 4, github_calls(world)

    def test_at_most_three_candidates_are_read(self, world, merged):
        runs = [pr_run(merged["head"], run_id=i) for i in range(2, 7)]
        world.serve_pr_runs(runs)
        for i in range(2, 7):
            world.serve_jobs(i, [job(JOB, tree="0" * 40)])
        world.serve_jobs(2, [job(JOB, tree=merged["tree"])])  # the oldest: unread
        result = world.run()
        assert result.returncode == 1
        read = [c for c in github_calls(world) if "/jobs?" in c]
        assert [c.rsplit("/runs/", 1)[1] for c in read] == [
            "1/jobs?per_page=100",
            "6/jobs?per_page=100",
            "5/jobs?per_page=100",
            "4/jobs?per_page=100",
        ]
        assert len(github_calls(world)) == 6

    def test_the_repos_name_is_matched_whatever_its_case(self, world, merged):
        world.serve_pr_runs(
            [pr_run(merged["head"], head_repository={"full_name": SLUG.lower()})]
        )
        assert_ok(world.run())

    def test_ci_auth_gh_reads_the_evidence_through_gh_without_a_token(
        self, world, merged
    ):
        world.hooks(HOOKS + "CI_AUTH=gh\n")
        result = world.run(GH_TOKEN="ghp_not_a_real_token")
        assert_ok(result)
        gh = [c for c in world.calls() if c.startswith("gh ")]
        assert any("event=pull_request" in c for c in gh), gh
        assert all("token= " in c for c in gh), gh


class TestEverythingElseIsRefused:
    def refused(self, world, *said: str, **fake: str) -> str:
        result = world.run(**fake)
        assert result.returncode == 1, result.stdout + result.stderr
        for s in said:
            assert s in result.stderr, result.stderr
        assert not (world.root / "releases").exists()
        return result.stderr

    def test_a_partly_skipped_run_is_never_a_pass(self, world, merged):
        skipped_push(world, job("browser"))
        self.refused(world, "lint + test (skipped)", "partly skipped")
        assert not any("event=pull_request" in c for c in world.calls())

    def test_a_skip_on_a_commit_that_isnt_a_merge(self, world):
        world.go_live()
        world.push()
        skipped_push(world)
        world.reset_log()
        self.refused(world, "not a merge")
        assert not any("event=pull_request" in c for c in world.calls())

    @pytest.mark.parametrize(
        "over",
        [
            {"head_repository": {"full_name": "fork/acme"}},
            {"conclusion": "failure"},
            {"status": "in_progress", "conclusion": None},
            {"head_sha": "f" * 40},
            {"event": "push"},
        ],
        ids=["a fork", "red", "still running", "another head", "not a PR's"],
    )
    def test_a_run_that_isnt_the_prs_own_pass(self, world, merged, over):
        world.serve_pr_runs([pr_run(merged["head"], **over)])
        self.refused(world, "no passing pull_request run")

    def test_no_pr_run_at_all(self, world, merged):
        world.serve_pr_runs([])
        self.refused(world, "no passing pull_request run")

    def test_a_job_in_the_pr_run_that_didnt_pass(self, world, merged):
        world.serve_jobs(
            7,
            [
                job(GATE, "skipped"),
                job("lint", "failure"),
                job(JOB, tree=merged["tree"]),
            ],
        )
        self.refused(world, "lint (failure)")

    def test_another_tree(self, world, merged):
        world.serve_jobs(7, [job(GATE, "skipped"), job(JOB, tree="0" * 40)])
        self.refused(world, f"tested tree {'0' * 12}, not {merged['tree'][:12]}")

    def test_no_tree_stated(self, world, merged):
        world.serve_jobs(7, [job(GATE, "skipped"), job(JOB)])
        self.refused(world, "no job states a tested tree")

    def test_a_skipped_job_the_pr_run_never_ran(self, world, merged):
        world.serve_jobs(7, [job(GATE, "skipped"), job("lint", tree=merged["tree"])])
        self.refused(world, "no lint + test in the run")

    def test_the_ci_jobs_floor_still_holds(self, world, merged):
        world.hooks(HOOKS + 'CI_JOBS=("lint + test" "docs")\n')
        self.refused(world, "docs (not in the run)")

    def test_github_refusing_the_evidence_refuses_with_its_message(self, world, merged):
        self.refused(
            world, "API rate limit exceeded", FAKE_CI_PR_ERROR="API rate limit exceeded"
        )

    def test_github_refusing_a_pr_runs_jobs_refuses_with_its_message(
        self, world, merged
    ):
        self.refused(world, "API rate limit exceeded", FAKE_CI_JOBS_ERROR_ID="7")

    def test_a_pr_runs_jobs_that_arent_json_refuse(self, world, merged):
        (world.ci / "jobs-7.json").write_text("<html>busy</html>")
        self.refused(world, "not the JSON expected")

    def test_a_second_merge_check_that_failed_is_no_skip(self, world, merged):
        """CR 4567: every merge-check job passed, not just one."""
        skipped_push(world, job(GATE, "failure"))
        self.refused(world, "merge-check (failure)")
        assert not any("event=pull_request" in c for c in world.calls())

    @pytest.mark.parametrize("run_id", [1, 7])
    def test_jobs_past_the_first_page_are_never_read_as_absent(
        self, world, merged, run_id
    ):
        """CR 4568: a run of more than 100 jobs lists one page here; a job
        that ran or failed past it would go unseen, so it is refused."""
        path = world.ci / f"jobs-{run_id}.json"
        body = json.loads(path.read_text())
        body["total_count"] = 150
        path.write_text(json.dumps(body))
        self.refused(world, "150 jobs")

    @pytest.mark.parametrize("conclusion", ["failure", "cancelled"])
    def test_the_skip_shape_in_a_run_that_didnt_conclude_success(
        self, world, merged, conclusion
    ):
        world.ci_answers([push_run(merged["merge"], conclusion)])
        self.refused(world, f"run concluded {conclusion}")
        assert not any("event=pull_request" in c for c in world.calls())

    def test_a_failed_merge_check_is_refused_as_before(self, world, merged):
        world.serve_jobs(1, [job(GATE, "failure"), job(JOB, "skipped")])
        world.ci_answers([push_run(merged["merge"], "failure")])
        self.refused(world, "merge-check (failure)")
        assert not any("event=pull_request" in c for c in world.calls())
