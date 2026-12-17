"""init-project-fastapi's `assets/ci_tested.sh`: the tested-tree rule a
scaffold's merge-check job applies (#537 step 11, from archiver#460).

A real git repo holds a merge commit; a fake `curl` on PATH answers GitHub's
runs and jobs lists from files. Each job shape is also put to
`coordinating-epics`' `_verify_ci.tree_verdict` (#724) and to the deploy
core's `TREE_VERDICT` (#776): the three readers must agree, or a coordinator
or a deploy reads a skipped push run differently from the job that skipped
it. The core's verdict is a jq program in `deploying-releases/assets/deploy.sh`,
run here as the core runs it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
READER = REPO / "skills" / "init-project-fastapi" / "assets" / "ci_tested.sh"
VERIFY_CI = REPO / "skills" / "coordinating-epics" / "scripts" / "_verify_ci.py"
CORE = REPO / "skills" / "deploying-releases" / "assets" / "deploy.sh"
SLUG = "acme/demo"
TOKEN = "ghs_not_a_real_token"

pytestmark = pytest.mark.skipif(
    shutil.which("jq") is None, reason="ci_tested.sh needs jq, as GitHub's runners have"
)

FAKE_CURL = r"""#!/usr/bin/env python3
import json, os, sys
state = os.environ["FAKE_STATE"]
log = os.path.join(state, "calls.jsonl")
args = sys.argv[1:]
headers = []
for i, a in enumerate(args):
    if a == "-H" and args[i + 1].startswith("@"):
        headers.append(open(args[i + 1][1:]).read())
with open(log, "a") as fh:
    fh.write(json.dumps({"argv": args, "files": headers}) + "\n")
url = args[-1]
path = url.split("/repos/acme/demo/", 1)[-1]
key = "runs" if "/runs?" in path and "/jobs" not in path else path.split("/")[2]
f = os.path.join(state, key + ".json")
if not os.path.exists(f):
    print(json.dumps({"message": "Not Found"}))
    sys.exit(22)
print(open(f).read())
"""


def _git(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@example.invalid",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@example.invalid",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
    )
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def rig(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a").write_text("1\n")
    _git(repo, "add", "a")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "checkout", "-qb", "topic")
    (repo / "b").write_text("2\n")
    _git(repo, "add", "b")
    _git(repo, "commit", "-qm", "head")
    head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge", "topic")
    state = tmp_path / "state"
    state.mkdir()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "curl").write_text(FAKE_CURL)
    (bin_ / "curl").chmod(0o755)
    return {
        "repo": repo,
        "state": state,
        "bin": bin_,
        "merge": _git(repo, "rev-parse", "HEAD"),
        "tree": _git(repo, "rev-parse", "HEAD^{tree}"),
        "head": head,
    }


def _run(rig, *args: str, token: bool = False, repo_env: bool = True):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PATH"] = f"{rig['bin']}{os.pathsep}{env['PATH']}"
    env["FAKE_STATE"] = str(rig["state"])
    env["CI_TESTED_API"] = "https://api.example.invalid"
    env.pop("CI_TESTED_TOKEN", None)
    env.pop("GITHUB_REPOSITORY", None)
    if repo_env:
        env["GITHUB_REPOSITORY"] = SLUG
    if token:
        env["CI_TESTED_TOKEN"] = TOKEN
    return subprocess.run(
        ["bash", str(READER), *args],
        cwd=rig["repo"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _pr_run(rig, run_id=7, **over) -> dict:
    run = {
        "id": run_id,
        "html_url": f"https://github.com/{SLUG}/actions/runs/{run_id}",
        "event": "pull_request",
        "head_sha": rig["head"],
        "head_repository": {"full_name": SLUG},
        "status": "completed",
        "conclusion": "success",
        "created_at": "2026-12-15T00:00:00Z",
    }
    run.update(over)
    return run


def _job(name, conclusion="success", tree=None) -> dict:
    steps = [{"name": "Set up job"}]
    if tree:
        steps.append({"name": f"tested tree {tree}"})
    return {
        "name": name,
        "conclusion": conclusion,
        "status": "completed",
        "steps": steps,
    }


def _serve(rig, runs: list[dict], jobs: dict[int, list[dict]]) -> None:
    (rig["state"] / "runs.json").write_text(json.dumps({"workflow_runs": runs}))
    for run_id, js in jobs.items():
        (rig["state"] / f"{run_id}.json").write_text(json.dumps({"jobs": js}))


def _calls(rig) -> list[dict]:
    path = rig["state"] / "calls.jsonl"
    return (
        [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    )


def test_help_needs_no_repo():
    r = subprocess.run(["bash", str(READER), "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "Usage:" in r.stdout


def test_a_direct_push_runs_in_full(rig):
    r = _run(rig, rig["head"])
    assert r.returncode == 1 and "not a merge" in r.stderr
    assert _calls(rig) == []


def test_no_repo_is_no_answer(rig):
    r = _run(rig, rig["merge"], repo_env=False)
    assert r.returncode == 2 and "--repo" in r.stderr


def test_github_not_answering_is_no_answer(rig):
    r = _run(rig, rig["merge"])
    assert r.returncode == 2 and "did not answer" in r.stderr


def test_the_tested_tree_is_the_evidence(rig):
    _serve(
        rig,
        [_pr_run(rig)],
        {7: [_job("merge-check", "skipped"), _job("test", tree=rig["tree"])]},
    )
    r = _run(rig, rig["merge"])
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {
        "id": 7,
        "html_url": f"https://github.com/{SLUG}/actions/runs/7",
        "tree": rig["tree"],
    }
    (runs, _) = [c["argv"][-1] for c in _calls(rig)]
    assert f"/repos/{SLUG}/actions/workflows/ci.yml/runs?head_sha={rig['head']}" in runs
    assert "event=pull_request" in runs


def test_the_token_goes_in_a_file_never_argv(rig):
    _serve(
        rig,
        [_pr_run(rig)],
        {7: [_job("merge-check", "skipped"), _job("test", tree=rig["tree"])]},
    )
    assert _run(rig, rig["merge"], token=True).returncode == 0
    for call in _calls(rig):
        assert TOKEN not in " ".join(call["argv"])
        assert call["files"] == [f"Authorization: Bearer {TOKEN}\n"]


def test_options_name_the_repo_workflow_and_gate(rig):
    _serve(
        rig,
        [_pr_run(rig)],
        {7: [_job("gatekeeper", "skipped"), _job("test", tree=rig["tree"])]},
    )
    r = _run(
        rig,
        "--repo",
        SLUG,
        "--workflow",
        "build.yml",
        "--gate",
        "gatekeeper",
        rig["merge"],
        repo_env=False,
    )
    assert r.returncode == 0, r.stderr
    assert "/actions/workflows/build.yml/runs?" in _calls(rig)[0]["argv"][-1]


@pytest.mark.parametrize(
    "over,said",
    [
        (
            {"head_repository": {"full_name": "fork/demo"}},
            "no passing pull_request run",
        ),
        ({"conclusion": "failure"}, "no passing pull_request run"),
        ({"head_sha": "f" * 40}, "no passing pull_request run"),
        ({"status": "in_progress", "conclusion": None}, "no passing pull_request run"),
    ],
)
def test_a_run_that_isnt_the_prs_own_pass_is_not_evidence(rig, over, said):
    _serve(rig, [_pr_run(rig, **over)], {7: [_job("test", tree=rig["tree"])]})
    r = _run(rig, rig["merge"])
    assert r.returncode == 1 and said in r.stderr


def _verify_ci():
    spec = importlib.util.spec_from_file_location("_verify_ci_for_reader", VERIFY_CI)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Each shape of a pull_request run's jobs: (jobs, tested?). `T` is the merge's
# tree, filled in per test.
SHAPES = {
    "the tree on the test job": (
        [("merge-check", "skipped", None), ("test", "success", "T")],
        True,
    ),
    "the tree on any job": (
        [
            ("merge-check", "skipped", None),
            ("lint", "success", "T"),
            ("test", "success", None),
        ],
        True,
    ),
    "another tree": (
        [("merge-check", "skipped", None), ("test", "success", "0" * 40)],
        False,
    ),
    "no tree stated": (
        [("merge-check", "skipped", None), ("test", "success", None)],
        False,
    ),
    "a job failed": (
        [
            ("merge-check", "skipped", None),
            ("lint", "failure", None),
            ("test", "success", "T"),
        ],
        False,
    ),
    "a job skipped": (
        [
            ("merge-check", "skipped", None),
            ("browser", "skipped", None),
            ("test", "success", "T"),
        ],
        False,
    ),
    "the gate ran": (
        [("merge-check", "success", None), ("test", "success", "T")],
        True,
    ),
    "the gate failed": (
        [("merge-check", "failure", None), ("test", "success", "T")],
        False,
    ),
    "only the gate": ([("merge-check", "skipped", None)], False),
    # #800: the attested form of the tree step states no tree.
    "an attested run": (
        [("merge-check", "skipped", None), ("test", "success", "attested")],
        False,
    ),
}


def core_verdict(jobs: list[dict], skipped: list[str], tree: str) -> str:
    """The deploy core's TREE_VERDICT, read out of deploy.sh and run with the
    arguments its ci_gate passes: "ok", or why the run isn't the evidence."""
    m = re.search(
        r"^TREE_VERDICT='(.*?)'$", CORE.read_text(encoding="utf-8"), re.S | re.M
    )
    assert m, "deploy.sh has no TREE_VERDICT='...' (#776)"
    r = subprocess.run(
        [
            "jq",
            "-r",
            "--arg",
            "gate",
            "merge-check",
            "--argjson",
            "skipped",
            json.dumps(skipped),
            "--arg",
            "tree",
            tree,
            m.group(1),
        ],
        input=json.dumps({"jobs": jobs}),
        capture_output=True,
        text=True,
        check=True,
    )
    return r.stdout.strip()


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_the_reader_verify_ci_and_the_deploy_core_agree(rig, shape):
    spec, tested = SHAPES[shape]
    jobs = [_job(n, c, rig["tree"] if t == "T" else t) for n, c, t in spec]
    _serve(rig, [_pr_run(rig)], {7: jobs})
    r = _run(rig, rig["merge"])
    assert r.returncode == (0 if tested else 1), r.stderr
    verdict = _verify_ci().tree_verdict(
        jobs, {"gate": "merge-check", "skipped": ["test"]}, rig["tree"]
    )
    assert (verdict is None) == tested, verdict
    core = core_verdict(jobs, ["test"], rig["tree"])
    assert (core == "ok") == tested, core


# #800: the attested job of gregoryfoster/skills run 50095909221 (2026-12-17),
# as the jobs API listed its steps, the probe's tree replaced by the rig's.
# A step skipped by its `if:` is still listed, its name evaluated.
def _probe_steps(tree: str) -> list[dict]:
    return [
        {"number": 1, "name": "Set up job", "conclusion": "success"},
        {"number": 2, "name": "Run actions/checkout@v4", "conclusion": "success"},
        {"number": 3, "name": "read the tested tree", "conclusion": "success"},
        {"number": 4, "name": "attest (simulated yes)", "conclusion": "success"},
        {"number": 5, "name": f"tested tree {tree}", "conclusion": "skipped"},
        {"number": 6, "name": "tested tree attested", "conclusion": "success"},
        {"number": 7, "name": "heavy tier", "conclusion": "skipped"},
        {"number": 19, "name": "Complete job", "conclusion": "success"},
    ]


@pytest.mark.parametrize("kept,tested", [(5, True), (6, False)])
def test_800_a_skipped_tree_step_counts_so_an_attested_run_renames_it(
    rig, kept, tested
):
    """The readers match the step by name, never by its conclusion: a tree
    step skipped under the attestation's `if:` (step 5) still counts, in all
    three. So the writer renames it (step 6), and the readers and core version
    2 stay as they are."""
    steps = [
        s
        for s in _probe_steps(rig["tree"])
        if s["number"] == kept or not s["name"].startswith("tested tree")
    ]
    test = {"name": "test", "conclusion": "success", "status": "completed"}
    jobs = [_job("merge-check", "skipped"), {**test, "steps": steps}]
    _serve(rig, [_pr_run(rig)], {7: jobs})
    r = _run(rig, rig["merge"])
    assert r.returncode == (0 if tested else 1), r.stderr
    assert tested or f"tested tree attested, not {rig['tree'][:12]}" in r.stderr
    verdict = _verify_ci().tree_verdict(
        jobs, {"gate": "merge-check", "skipped": ["test"]}, rig["tree"]
    )
    assert (verdict is None) == tested, verdict
    core = core_verdict(jobs, ["test"], rig["tree"])
    assert (core == "ok") == tested, core


def test_the_core_needs_a_job_besides_the_gate_as_the_reader_does(rig):
    """CR 4569: ci_tested.sh's "no job besides merge-check ran", which the
    core's skipped list doesn't otherwise imply when it's empty."""
    jobs = [_job("merge-check", "success", rig["tree"])]
    assert core_verdict(jobs, [], rig["tree"]) == "no job besides merge-check ran"


@pytest.mark.parametrize(
    "name,matched",
    [("test", True), ("test (3.12)", True), ("test / unit", True), ("tests", False)],
)
def test_the_core_finds_a_skipped_job_as_verify_ci_does(rig, name, matched):
    """verify-ci's runs_as: the job's name, a matrix leg or a reusable
    workflow's inner job."""
    jobs = [_job("merge-check", "skipped"), _job(name, tree=rig["tree"])]
    core = core_verdict(jobs, ["test"], rig["tree"])
    assert (core == "ok") == matched, core
    assert _verify_ci().runs_as(name, "test", True) == matched


def test_the_newest_three_passing_runs_are_read(rig):
    runs = [
        _pr_run(rig, run_id=i, created_at=f"2026-12-1{i}T00:00:00Z")
        for i in range(1, 6)
    ]
    jobs = {i: [_job("test", tree="0" * 40)] for i in range(1, 6)}
    jobs[1] = [_job("test", tree=rig["tree"])]  # the oldest: past the three read
    _serve(rig, runs, jobs)
    r = _run(rig, rig["merge"])
    assert r.returncode == 1
    read = [c["argv"][-1].rsplit("/runs/", 1)[-1] for c in _calls(rig)[1:]]
    assert read == ["5/jobs?per_page=100", "4/jobs?per_page=100", "3/jobs?per_page=100"]
