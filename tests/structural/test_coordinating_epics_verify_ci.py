"""coordinating-epics: verify-ci.sh reports CI by job, never by workflow (#394).

The first three tests are #394's own reproduction, from its "Why": the three
ways coordinators got CI verification wrong. A workflow-level green read as a
pass while a required job hadn't run; `conclusion` read before `status` was
`completed`; a scheduled job failing on `main`, unseen for about ten weeks. A
fake gh stands in for GitHub's REST API.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "skills" / "coordinating-epics" / "scripts" / "verify-ci.sh"
REPO = "acme/widgets"
SHA = "a" * 40
BASE = "b" * 40
TIP = "c" * 40


def _yaml_reachable() -> bool:
    """What the wrapper needs: a python3 that imports yaml, or uv."""
    py = shutil.which("python3")
    if (
        py
        and subprocess.run([py, "-c", "import yaml"], capture_output=True).returncode
        == 0
    ):
        return True
    return shutil.which("uv") is not None


pytestmark = pytest.mark.skipif(
    not _yaml_reachable(),
    reason="verify-ci.sh needs python3 with PyYAML, or uv to supply it; neither is here",
)

FAKE_GH = r"""#!__PYTHON__
import json, os, re, sys
from urllib.parse import parse_qs, urlsplit
path = os.environ["FAKE_GH_STATE"]
st = json.load(open(path))
args = sys.argv[1:]
st.setdefault("calls", []).append(args)
def out(obj):
    json.dump(st, open(path, "w"))
    print(json.dumps(obj))
    sys.exit(0)
def fail(msg="HTTP 404: Not Found"):
    json.dump(st, open(path, "w"))
    print(msg, file=sys.stderr)
    sys.exit(1)
if st.get("fail_all"):
    fail(st["fail_all"])
if args[0] != "api":
    fail("unsupported")
u = urlsplit(args[1])
q = {k: v[0] for k, v in parse_qs(u.query).items()}
p = u.path.split("/")[3:]  # after repos/OWNER/REPO
page, per = int(q.get("page", 1)), int(q.get("per_page", 30))
def paged(key, rows):
    out({key: rows[(page - 1) * per : page * per]})
def seq(name, k):
    # The n-th read of k gets the n-th entry; the last one repeats.
    reads = st.setdefault("reads", {})
    n = reads[name + k] = reads.get(name + k, 0) + (1 if page == 1 else 0)
    entries = st[name].get(k, [[]])
    return entries[min(n, len(entries)) - 1]
if p == []:
    out({"default_branch": "main"})
if p[:1] == ["commits"] and len(p) == 2:
    sha = p[1]
    c = st["commits"].get(sha)
    if c is None:
        fail("HTTP 404: Not Found\nNo commit found for SHA: " + sha)
    out({"sha": sha, "parents": [{"sha": x} for x in c.get("parents", [])],
         "commit": {"message": c.get("message", "a change"),
                    "tree": {"sha": c.get("tree", "f" * 40)}}})
if p[:1] == ["compare"]:
    # GitHub's compare lists 300 files at most, on page 1; later pages are
    # empty (CR 2262).
    files = [{"filename": f} for f in st["files"][:300]]
    out({"files": files if page == 1 else []})
# The workflows at ?ref=: one commit's own, when the state holds them (CR 3171).
wfs = st.get("workflows_at", {}).get(q.get("ref"), st["workflows"])
if p[:3] == ["contents", ".github", "workflows"] and len(p) == 3:
    out([{"type": "file", "path": ".github/workflows/" + n} for n in wfs])
if p[:3] == ["contents", ".github", "workflows"]:
    text = wfs[p[3]]
    out({"content": __import__("base64").b64encode(text.encode()).decode()})
if p == ["actions", "runs"]:
    paged("workflow_runs", st["runs"].get(q["head_sha"], []))
if p[:1] == ["commits"] and p[2:] == ["pulls"]:
    if st.get("fail_pulls"):
        fail(st["fail_pulls"])
    out(st.get("pulls", {}).get(p[1], []) if page == 1 else [])
if p[:1] == ["commits"] and p[2:] == ["check-runs"]:
    paged("check_runs", seq("checks", p[1]))
if p[:1] == ["branches"]:
    out({"commit": {"sha": st["tip"]}})
if p == ["actions", "workflows"]:
    paged("workflows", st.get("active", []))
if p[:2] == ["actions", "workflows"] and p[3:] == ["runs"]:
    latest = st.get("latest", {}).get(p[2])
    if not isinstance(latest, list):  # one run, or a branch's runs newest first
        latest = [latest] if latest else []
    paged("workflow_runs", latest)
if p[:2] == ["actions", "runs"] and p[3:] == ["jobs"]:
    paged("jobs", seq("jobs", p[2]))
fail()
"""

CI = """\
name: CI
on:
  push:
    branches: [main]
    paths-ignore: ["docs/**", "**.md"]
jobs:
  lint:
    runs-on: ubuntu-latest
    steps: [{run: "true"}]
  test:
    name: Tests
    strategy: {matrix: {py: ["3.11", "3.12"]}}
    runs-on: ubuntu-latest
    steps: [{run: "true"}]
  deploy:
    if: github.ref == 'refs/heads/main'
    needs: [lint]
    runs-on: ubuntu-latest
    steps: [{run: "true"}]
  smoke:
    needs: [deploy]
    runs-on: ubuntu-latest
    steps: [{run: "true"}]
"""

NIGHTLY = """\
name: nightly
on:
  schedule: [{cron: "0 3 * * *"}]
jobs:
  e2e:
    runs-on: ubuntu-latest
    steps: [{run: "true"}]
"""


def check(name, status="completed", conclusion="success", suite=1, sha=SHA):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "check_suite": {"id": suite},
        "head_sha": sha,
        "html_url": f"https://github.com/{REPO}/actions/runs/1/job/{abs(hash(name))}",
    }


def run_of(path, suite=1, event="push", sha=SHA, rid=100, branch="main", repo=REPO):
    return {
        "id": rid,
        "path": path,
        "check_suite_id": suite,
        "event": event,
        "head_sha": sha,
        "head_branch": branch,
        "head_repository": {"full_name": repo},
    }


GREEN = [
    check("lint"),
    check("Tests (3.11)"),
    check("Tests (3.12)"),
    check("deploy"),
    check("smoke"),
]


class Rig:
    def __init__(self, tmp: Path):
        self.bin = tmp / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(FAKE_GH.replace("__PYTHON__", sys.executable))
        gh.chmod(0o755)
        self.path = tmp / "gh-state.json"
        self.state = {
            "commits": {SHA: {"parents": [BASE]}},
            "files": ["src/app.py"],
            "workflows": {"ci.yml": CI},
            "runs": {SHA: [run_of(".github/workflows/ci.yml")]},
            "checks": {SHA: [GREEN]},
            "tip": SHA,
            "active": [
                {"id": 7, "path": ".github/workflows/ci.yml", "state": "active"}
            ],
            "latest": {"7": run_of(".github/workflows/ci.yml", rid=100)},
            "jobs": {"100": [GREEN]},
        }

    def run(self, *args: str) -> subprocess.CompletedProcess:
        self.path.write_text(json.dumps(self.state))
        env = {k: v for k, v in __import__("os").environ.items() if k != "GH_TOKEN"}
        env["PATH"] = f"{self.bin}:{env.get('PATH', '')}"
        env["FAKE_GH_STATE"] = str(self.path)
        return subprocess.run(
            ["bash", str(SCRIPT), "--repo", REPO, "--sha", SHA, *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=120,
        )


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def report(res) -> dict:
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def rows(rep, target="sha"):
    return {r["job"]: r for r in rep["rows"] if r["target"] == target}


# ---------------------------------------------------------------- #394, verbatim


def test_394_a_workflow_level_green_with_a_required_job_unrun_is_not_green(rig):
    """#394: "They read a workflow-level green as a pass while a required job
    hadn't run." Every check run that exists passed; `lint` never ran."""
    rig.state["checks"][SHA] = [[c for c in GREEN if c["name"] != "lint"]]
    rep = report(rig.run())
    assert rep["missing"] == [{"workflow": ".github/workflows/ci.yml", "job": "lint"}]
    assert rep["verdict"] == "incomplete"
    assert "sha: .github/workflows/ci.yml / lint never ran" in rep["because"]


def test_394_conclusion_is_read_only_once_status_is_completed(rig):
    """#394: "They read `conclusion` before `status` was `completed`." GitHub
    can hold a stale conclusion on a re-run in progress."""
    rig.state["checks"][SHA] = [
        [check("lint", status="in_progress", conclusion="success")] + GREEN[1:]
    ]
    rep = report(rig.run())
    assert rows(rep)["lint"]["status"] == "in_progress"
    assert rows(rep)["lint"]["conclusion"] is None
    assert rep["verdict"] == "pending"


def test_394_a_scheduled_job_failing_on_main_is_red(rig):
    """#394: "They missed a scheduled job that was failing on `main`." It ran
    on an older commit, so the SHA's own check runs never show it."""
    rig.state["workflows"]["nightly.yml"] = NIGHTLY
    rig.state["active"].append(
        {"id": 8, "path": ".github/workflows/nightly.yml", "state": "active"}
    )
    rig.state["latest"]["8"] = run_of(
        ".github/workflows/nightly.yml", event="schedule", sha=BASE, rid=200
    )
    rig.state["jobs"]["200"] = [[check("e2e", conclusion="failure", sha=BASE)]]
    rep = report(rig.run())
    e2e = rows(rep, "main-latest")["e2e"]
    assert (e2e["event"], e2e["conclusion"], e2e["sha"]) == (
        "schedule",
        "failure",
        BASE,
    )
    assert rep["verdict"] == "red"
    assert rep["missing"] == []  # a schedule-only workflow isn't expected on push


# ---------------------------------------------------------------- expectations


def test_all_jobs_passing_is_green_and_each_row_says_whether_it_was_expected(rig):
    rep = report(rig.run())
    assert rep["verdict"] == "green" and rep["because"] == []
    got = {k: v["expected"] for k, v in rows(rep).items()}
    assert got == {
        "lint": True,
        "Tests (3.11)": True,
        "Tests (3.12)": True,
        "deploy": "conditional",
        "smoke": "conditional",  # needs a conditional job
    }
    assert all(r["expected"] is None for r in rep["rows"] if r["target"] != "sha")


def test_a_conditional_job_that_didnt_run_is_never_missing(rig):
    rig.state["checks"][SHA] = [
        [c for c in GREEN if c["name"] not in ("deploy", "smoke")]
    ]
    rep = report(rig.run())
    assert rep["missing"] == [] and rep["verdict"] == "green"


@pytest.mark.parametrize(
    "files, ran",
    [
        (["docs/guide.md"], False),
        (["README.md"], False),
        (["docs/guide.md", "src/app.py"], True),
    ],
    ids=["docs-only-skips", "root-md-skips", "one-code-file-runs"],
)
def test_paths_ignore_decides_whether_jobs_are_expected(rig, files, ran):
    rig.state["files"] = files
    rig.state["checks"][SHA] = [[]]
    rig.state["runs"][SHA] = []
    rep = report(rig.run())
    assert bool(rep["missing"]) is ran
    assert rep["verdict"] == ("incomplete" if ran else "green")


def test_a_paths_filter_and_a_leading_double_star_matching_the_root(rig):
    """auditing-ci-cost trap 6: a leading **/ matches zero directories."""
    rig.state["workflows"]["ci.yml"] = CI.replace(
        'paths-ignore: ["docs/**", "**.md"]',
        'paths: ["**/pyproject.toml", "src/**", "!src/vendor/**"]',
    )
    for files, ran in (
        (["pyproject.toml"], True),
        (["src/vendor/x.py"], False),
        (["docs/a.md"], False),
    ):
        rig.state["files"] = files
        rig.state["checks"][SHA] = [[]]
        assert bool(report(rig.run())["missing"]) is ran, files


@pytest.mark.parametrize(
    "on",
    [
        "push",
        "[push, pull_request]",
        "{push: {branches: [release]}}",
        "{push: {tags: ['v*']}}",
    ],
)
def test_the_push_trigger_in_each_form(rig, on):
    wf = (
        "name: CI\non: "
        + on
        + "\njobs:\n  lint:\n    runs-on: x\n    steps: [{run: 'true'}]\n"
    )
    rig.state["workflows"]["ci.yml"] = wf
    rig.state["checks"][SHA] = [[]]
    expected = "release" not in on and "tags" not in on
    assert bool(report(rig.run())["missing"]) is expected


def test_skip_ci_in_the_head_commit_expects_nothing(rig):
    rig.state["commits"][SHA]["message"] = "docs: typo [skip ci]"
    rig.state["checks"][SHA] = [[]]
    rep = report(rig.run())
    assert rep["missing"] == [] and any("skip CI" in w for w in rep["warnings"])


def test_a_name_holding_an_expression_matches_by_its_literal_prefix(rig):
    rig.state["workflows"]["ci.yml"] = CI.replace(
        "name: Tests", "name: Tests on ${{ matrix.py }}"
    )
    rig.state["checks"][SHA] = [[check("lint"), check("Tests on 3.11")]]
    rep = report(rig.run())
    assert rows(rep)["Tests on 3.11"]["expected"] is True and rep["missing"] == []
    rig.state["workflows"]["ci.yml"] = CI.replace(
        "name: Tests", "name: ${{ matrix.py }}"
    )
    rep = report(rig.run())
    assert rep["unmatched"] == [
        {"workflow": ".github/workflows/ci.yml", "job": "${{ matrix.py }}"}
    ]
    assert rep["verdict"] == "incomplete"


def test_a_reusable_workflows_jobs_match_as_caller_slash_callee(rig):
    rig.state["checks"][SHA] = [GREEN + [check("lint / ruff")]]
    assert rows(report(rig.run()))["lint / ruff"]["expected"] is True


def test_a_check_run_from_another_app_is_a_row_with_no_workflow(rig):
    rig.state["checks"][SHA] = [GREEN + [check("codecov", suite=99)]]
    row = rows(report(rig.run()))["codecov"]
    assert row["workflow"] is None and row["expected"] is False


def test_the_tip_is_read_when_it_isnt_the_sha(rig):
    rig.state["tip"] = TIP
    rig.state["checks"][TIP] = [[check("lint", conclusion="failure", sha=TIP)]]
    rep = report(rig.run())
    assert (
        rep["main_sha"] == TIP and rows(rep, "main")["lint"]["conclusion"] == "failure"
    )
    assert rep["verdict"] == "red"
    assert any(b.startswith("main: ") for b in rep["because"])


def test_over_300_changed_files_makes_a_filtered_workflow_conditional(rig):
    """GitHub's compare stops at 300 files, so 300 read means 300 or more
    (CR 2262): the fake lists 301 and returns 300, as GitHub does."""
    rig.state["files"] = [f"src/f{i}.py" for i in range(301)]
    rig.state["checks"][SHA] = [[]]
    rep = report(rig.run())
    assert rep["missing"] == [] and rep["changed_files"] == 300
    assert any("300 or more" in w and "first 300" in w for w in rep["warnings"])


def test_base_defaults_to_the_first_parent_and_can_be_given(rig):
    assert report(rig.run())["base"] == BASE
    other = "d" * 40
    assert report(rig.run("--base", other))["base"] == other


# ---------------------------------------------------------------- waiting


def test_wait_reads_again_until_nothing_is_pending(rig):
    rig.state["checks"][SHA] = [
        [check("lint", status="queued", conclusion=None)] + GREEN[1:],
        GREEN,
    ]
    rep = report(rig.run("--wait", "30", "--interval", "1"))
    assert rep["verdict"] == "green"
    state = json.loads(rig.path.read_text())
    assert state["reads"]["checks" + SHA] == 2


def test_wait_is_bounded_and_says_so(rig):
    rig.state["checks"][SHA] = [
        [check("lint", status="queued", conclusion=None)] + GREEN[1:]
    ]
    rep = report(rig.run("--wait", "1", "--interval", "1"))
    assert rep["verdict"] == "pending"
    assert "still pending after --wait 1" in rep["warnings"]


def test_the_default_reads_once(rig):
    rig.state["checks"][SHA] = [
        [check("lint", status="queued", conclusion=None)] + GREEN[1:]
    ]
    report(rig.run())
    assert json.loads(rig.path.read_text())["reads"]["checks" + SHA] == 1


# ---------------------------------------------------------------- failures


def test_a_gh_failure_is_exit_2_and_shows_ghs_own_stderr(rig):
    """A gate script keeps gh's whole stderr, not its last line (#398, #410)."""
    rig.state["fail_all"] = "HTTP 401: Bad credentials\nhint: run gh auth login"
    res = rig.run()
    assert res.returncode == 2 and res.stdout == ""
    assert "Bad credentials" in res.stderr and "hint: run gh auth login" in res.stderr


def test_a_404_names_the_token_to_try(rig):
    rig.state["fail_all"] = "HTTP 404: Not Found"
    res = rig.run()
    assert (
        res.returncode == 2 and "check which token reaches acme/widgets" in res.stderr
    )


@pytest.mark.parametrize(
    "args",
    [["--sha", "not-a-sha"], ["--wait", "-1"], ["--repo", "nope"], ["--interval", "0"]],
)
def test_usage_errors_are_exit_1_and_read_nothing(rig, args):
    res = rig.run(*args)
    assert res.returncode == 1, res.stderr
    assert not rig.path.exists() or "calls" not in json.loads(rig.path.read_text())


# ---------------------------------------------------------------- CR 2242–2246


def test_cr_2242_tags_ignore_alone_doesnt_trigger_on_a_branch_push(rig):
    wf = "name: CI\non: {push: {tags-ignore: ['v*']}}\njobs:\n  lint:\n    runs-on: x\n"
    rig.state["workflows"]["ci.yml"] = wf
    rig.state["checks"][SHA] = [[]]
    assert report(rig.run())["missing"] == []


def test_cr_2243_a_pull_request_run_doesnt_stand_for_the_push(rig):
    rig.state["runs"][SHA] = [run_of(".github/workflows/ci.yml", event="pull_request")]
    rep = report(rig.run())
    assert {m["job"] for m in rep["missing"]} == {"lint", "Tests"}
    assert rows(rep)["lint"]["expected"] is False


def test_cr_2244_a_root_commits_filtered_workflow_is_conditional(rig):
    rig.state["commits"][SHA]["parents"] = []
    rig.state["checks"][SHA] = [[]]
    rep = report(rig.run())
    assert rep["base"] is None and rep["changed_files"] is None
    assert rep["missing"] == [] and any("no parent" in w for w in rep["warnings"])


def test_cr_2245_a_queued_run_with_no_jobs_yet_is_pending(rig):
    rig.state["latest"]["7"] = dict(run_of(".github/workflows/ci.yml"), status="queued")
    rig.state["jobs"]["100"] = [[]]
    rep = report(rig.run())
    row = rows(rep, "main-latest")["(no jobs yet)"]
    assert row["status"] == "queued" and rep["verdict"] == "pending"


def test_cr_2246_wait_doesnt_re_read_for_a_name_it_cant_match(rig):
    rig.state["workflows"]["ci.yml"] = CI.replace(
        "name: Tests", "name: ${{ matrix.py }}"
    )
    rep = report(rig.run("--wait", "30", "--interval", "1"))
    assert rep["verdict"] == "incomplete"
    assert json.loads(rig.path.read_text())["reads"]["checks" + SHA] == 1


def test_cr_2258_a_push_run_on_another_branch_doesnt_stand_for_the_branchs(rig):
    """The child's feature branch ran green on the SHA, then was
    fast-forwarded to main before main's push run existed: main's jobs never
    ran, so nothing on the SHA counts for them."""
    rig.state["runs"][SHA] = [run_of(".github/workflows/ci.yml", branch="feat")]
    rep = report(rig.run())
    assert {m["job"] for m in rep["missing"]} == {"lint", "Tests"}
    assert rep["verdict"] == "incomplete"
    assert rows(rep)["lint"]["branch"] == "feat"
    assert rows(rep)["lint"]["expected"] is False


def test_cr_2259_a_fork_prs_run_from_its_own_main_isnt_mains_latest(rig):
    """GitHub's branch= filter matches head_branch, which a fork's pull
    request from its own `main` carries: its passing run must not hide the
    nightly failing on this repo's main."""
    rig.state["workflows"]["nightly.yml"] = NIGHTLY
    rig.state["active"].append(
        {"id": 8, "path": ".github/workflows/nightly.yml", "state": "active"}
    )
    fork = dict(
        run_of(".github/workflows/nightly.yml", event="pull_request", rid=300),
        head_repository={"full_name": "stranger/widgets"},
    )
    own_pr = run_of(".github/workflows/nightly.yml", event="pull_request", rid=250)
    nightly = run_of(
        ".github/workflows/nightly.yml", event="schedule", sha=BASE, rid=200
    )
    rig.state["latest"]["8"] = [fork, own_pr, nightly]
    rig.state["jobs"]["300"] = [[check("e2e")]]
    rig.state["jobs"]["250"] = [[check("e2e")]]
    rig.state["jobs"]["200"] = [[check("e2e", conclusion="failure", sha=BASE)]]
    rep = report(rig.run())
    assert rows(rep, "main-latest")["e2e"]["conclusion"] == "failure"
    assert rep["verdict"] == "red"


def test_cr_2259_no_run_of_its_own_on_the_branch_is_a_warning(rig):
    fork = dict(
        run_of(".github/workflows/ci.yml", event="pull_request", rid=300),
        head_repository={"full_name": "stranger/widgets"},
    )
    rig.state["latest"]["7"] = [fork]
    rig.state["jobs"]["300"] = [[check("lint", conclusion="failure")]]
    rep = report(rig.run())
    assert rows(rep, "main-latest") == {}
    assert rep["verdict"] == "green"
    assert any("ci.yml" in w and "no run of its own" in w for w in rep["warnings"])


def test_cr_2260_a_scheduled_run_a_newer_one_superseded_doesnt_hold_red(rig):
    """Scheduled runs are created on the tip, so every nightly suite stays on
    an idle tip: an old failure, passed since, must not keep it red."""
    nightly = ".github/workflows/nightly.yml"
    rig.state["runs"][SHA] = [
        run_of(".github/workflows/ci.yml"),
        run_of(nightly, suite=3, event="schedule", rid=102),
        run_of(nightly, suite=2, event="schedule", rid=101),
    ]
    rig.state["checks"][SHA] = [
        GREEN + [check("e2e", suite=3), check("e2e", conclusion="failure", suite=2)]
    ]
    rep = report(rig.run())
    assert rep["verdict"] == "green", rep["because"]
    e2e = [r for r in rep["rows"] if r["job"] == "e2e"]
    assert sorted((r["conclusion"], r["superseded"]) for r in e2e) == [
        ("failure", True),
        ("success", False),
    ]


def test_cr_2261_more_check_runs_than_it_reads_says_what_to_do(rig):
    """An idle tip passes 2000 check runs in days; there is no range to
    narrow, so the error names the way out."""
    rig.state["checks"][SHA] = [GREEN * 401]
    res = rig.run()
    assert res.returncode == 2
    assert "narrow the range" not in res.stderr
    assert "by hand" in res.stderr and "#394" in res.stderr


def test_cr_2263_a_disabled_workflows_jobs_arent_expected(rig):
    """A workflow disabled on GitHub never runs, so its push jobs would read
    as never ran at every check-in, and every --wait would run out."""
    rig.state["workflows"]["old.yml"] = "on: push\njobs:\n  t:\n    runs-on: x\n"
    rig.state["active"].append(
        {"id": 9, "path": ".github/workflows/old.yml", "state": "disabled_manually"}
    )
    rep = report(rig.run())
    assert rep["missing"] == [] and rep["verdict"] == "green", rep["because"]
    assert any("old.yml" in w and "disabled_manually" in w for w in rep["warnings"])


DEPENDABOT = "dynamic/dependabot/dependabot-updates"


def test_dependabots_update_job_is_a_row_never_the_verdict(rig):
    """The operator's decision (#394, 2026-11-15): Dependabot's own update
    job failing turned both read-only live checks red, though the child's CI
    was green. It stays in rows, marked advisory, and a warning names it."""
    rig.state["active"].append({"id": 11, "path": DEPENDABOT, "state": "active"})
    rig.state["latest"]["11"] = run_of(DEPENDABOT, event="dynamic", rid=400)
    rig.state["jobs"]["400"] = [[check("Dependabot", conclusion="failure")]]
    rep = report(rig.run())
    row = rows(rep, "main-latest")["Dependabot"]
    assert row["advisory"] is True and row["conclusion"] == "failure"
    assert rep["verdict"] == "green", rep["because"]
    assert any(DEPENDABOT in w and "not judged" in w for w in rep["warnings"])
    assert rows(rep, "main-latest")["lint"]["advisory"] is False


def test_dependabots_update_job_pending_doesnt_hold_the_verdict(rig):
    rig.state["active"].append({"id": 11, "path": DEPENDABOT, "state": "active"})
    rig.state["latest"]["11"] = run_of(DEPENDABOT, event="dynamic", rid=400)
    rig.state["jobs"]["400"] = [
        [check("Dependabot", status="in_progress", conclusion=None)]
    ]
    rep = report(rig.run("--wait", "30", "--interval", "1"))
    assert rep["verdict"] == "green"
    assert json.loads(rig.path.read_text())["reads"]["checks" + SHA] == 1


def test_another_dynamic_workflow_still_counts(rig):
    """Only Dependabot's update job was decided; Dependabot's dependency graph
    and any other managed run still turn the verdict."""
    path = "dynamic/dependabot/update-graph"
    rig.state["active"].append({"id": 12, "path": path, "state": "active"})
    rig.state["latest"]["12"] = run_of(path, event="dynamic", rid=401)
    rig.state["jobs"]["401"] = [[check("submit", conclusion="failure")]]
    rep = report(rig.run())
    assert rep["verdict"] == "red"
    assert rows(rep, "main-latest")["submit"]["advisory"] is False


# ---------------------------------------------------------------- #724

HEAD = "e" * 40  # the merged PR's head, M^2
TREE = "1" * 40  # the merge commit's tree
IF_UNTESTED = "${{ !cancelled() && needs.merge-check.outputs.tested != 'true' }}"
GATED = f"""\
name: CI
on:
  push: {{branches: [main]}}
  pull_request: {{branches: [main]}}
jobs:
  merge-check:
    if: github.event_name == 'push'
    runs-on: x
    outputs: {{tested: "${{{{ steps.rule.outputs.tested }}}}"}}
    steps: [{{run: "true"}}]
  lint:
    needs: merge-check
    if: {IF_UNTESTED}
    runs-on: x
    steps: [{{run: "true"}}]
  test:
    needs: merge-check
    if: {IF_UNTESTED}
    runs-on: x
    steps: [{{run: "true"}}]
  browser:
    needs: merge-check
    if: {IF_UNTESTED}
    runs-on: x
    steps: [{{run: "true"}}]
"""
CI_WF = ".github/workflows/ci.yml"


def tree_step(tree=TREE):
    return {"name": f"tested tree {tree}", "status": "completed"}


def pr_run(rid=500, conclusion="success", repo=REPO, sha=HEAD):
    return dict(
        run_of(CI_WF, event="pull_request", sha=sha, rid=rid, branch="feat", repo=repo),
        status="completed",
        conclusion=conclusion,
        html_url=f"https://github.com/{REPO}/actions/runs/{rid}",
    )


def pr_jobs(tree=TREE, test="success"):
    return [
        check("merge-check", conclusion="skipped", sha=HEAD),
        dict(check("lint", sha=HEAD), steps=[tree_step(tree)]),
        check("test", conclusion=test, sha=HEAD),
        check("browser", sha=HEAD),
    ]


def push_skipped(sha=SHA, test="skipped"):
    return [
        check("merge-check", sha=sha),
        check("lint", conclusion="skipped", sha=sha),
        check("test", conclusion=test, sha=sha),
        check("browser", conclusion="skipped", sha=sha),
    ]


@pytest.fixture
def gated(rig):
    """archiver's shape (#537 step 11): a merge whose push run's merge-check
    passed and whose lint, test and browser were skipped on its output."""
    rig.state["workflows"]["ci.yml"] = GATED
    rig.state["commits"][SHA] = {"parents": [BASE, HEAD], "tree": TREE}
    rig.state["checks"][SHA] = [push_skipped()]
    rig.state["jobs"]["100"] = [push_skipped()]
    rig.state["runs"][HEAD] = [pr_run()]
    rig.state["jobs"]["500"] = [pr_jobs()]
    return rig


def test_724_archivers_shape_with_no_pr_run_is_not_green(gated):
    """The false green #724 reports: every job skipped, nothing read."""
    gated.state["runs"][HEAD] = []
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]
    (skip,) = rep["skips"]
    assert (skip["gate"], skip["skipped"], skip["evidence"]) == (
        "merge-check",
        ["browser", "lint", "test"],
        None,
    )
    assert "no passing pull_request run" in rep["because"][0]


def test_724_a_pr_run_re_run_to_red_after_the_merge_is_not_green(gated):
    gated.state["runs"][HEAD] = [pr_run(conclusion="failure")]
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]


def test_724_archivers_shape_with_the_pr_run_and_its_tree_is_green_naming_it(gated):
    rep = report(gated.run())
    assert rep["verdict"] == "green", rep["because"]
    assert rep["skips"][0]["evidence"]["kind"] == "tested-tree"
    (why,) = rep["because"]
    assert "pull_request run 500" in why and "tested tree 111111111111" in why
    assert "/actions/runs/500" in why


@pytest.mark.parametrize(
    "jobs, said",
    [
        (pr_jobs(tree="2" * 40), "tested tree 222222222222, not 111111111111"),
        ([j for j in pr_jobs() if j["name"] != "browser"], "no browser in the run"),
        (pr_jobs(test="failure"), "jobs test (failure)"),
        (
            [
                check("lint", sha=HEAD),
                check("test", sha=HEAD),
                check("browser", sha=HEAD),
            ],
            "no job states a tested tree",
        ),
    ],
    ids=["base-moved", "job-absent", "job-red", "no-tree-step"],
)
def test_724_a_pr_run_that_doesnt_prove_the_tree_is_not_evidence(gated, jobs, said):
    gated.state["runs"][HEAD] = [dict(pr_run(), conclusion="success")]
    gated.state["jobs"]["500"] = [jobs]
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence"
    assert said in rep["because"][0], rep["because"]


def test_724_a_fork_prs_run_isnt_evidence(gated):
    gated.state["runs"][HEAD] = [pr_run(repo="stranger/widgets")]
    assert report(gated.run())["verdict"] == "skipped-on-evidence"


def test_724_some_jobs_skipped_and_others_run_behind_one_gate_is_never_green(gated):
    """#724 point 1: anything but all skipped, with evidence, is not a pass,
    though the PR run here would prove the tree."""
    gated.state["checks"][SHA] = [push_skipped(test="success")]
    gated.state["jobs"]["100"] = [push_skipped(test="success")]
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence"
    assert rep["skips"][0]["ran"] == ["test"]
    assert "never a pass" in rep["because"][0]


def test_724_a_direct_push_with_a_gate_skip_is_not_green(gated):
    gated.state["commits"][SHA] = {"parents": [BASE], "tree": TREE}
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence"
    assert "isn't a merge" in rep["because"][0]


def test_724_a_gate_that_failed_is_red_not_a_skip(gated):
    gated.state["checks"][SHA] = [
        [check("merge-check", conclusion="failure")] + push_skipped()[1:]
    ]
    rep = report(gated.run())
    assert rep["verdict"] == "red"


def test_724_a_plain_conditional_skip_stays_green(rig):
    """deploy's `if:` reads the ref, no job's output: as green as before."""
    rig.state["checks"][SHA] = [
        GREEN[:3]
        + [check("deploy", conclusion="skipped"), check("smoke", conclusion="skipped")]
    ]
    rep = report(rig.run())
    assert rep["verdict"] == "green" and rep["because"] == [] and rep["skips"] == []


def test_724_the_same_job_passing_on_the_same_commit_is_evidence(rig):
    """broker's shape: pytest skipped on an attested push, and passing on the
    same commit in the day's scheduled run."""
    rig.state["workflows"]["ci.yml"] = """\
name: CI
on: {push: {branches: [main]}, schedule: [{cron: "0 6 * * *"}]}
jobs:
  test:
    name: lint + test
    runs-on: x
    outputs: {attested: x}
  pytest:
    needs: test
    if: >-
      (needs.test.outputs.attested != 'yes'
      || github.event_name != 'push') && !cancelled()
    runs-on: x
"""
    rig.state["runs"][SHA] = [
        run_of(CI_WF),
        run_of(CI_WF, suite=2, event="schedule", rid=101),
    ]
    push = [check("lint + test"), check("pytest", conclusion="skipped")]
    sched = [check("lint + test", suite=2), check("pytest", suite=2)]
    rig.state["checks"][SHA] = [push + sched]
    rig.state["jobs"]["100"] = [push]
    rep = report(rig.run())
    assert rep["verdict"] == "green", rep["because"]
    assert rep["skips"][0]["evidence"]["kind"] == "same-commit"
    assert "schedule run 101" in rep["because"][0]
    # Without the scheduled pass, it's a gate's skip with nothing read.
    rig.state["checks"][SHA] = [push]
    rep = report(rig.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]


def test_724_a_job_needing_a_gated_job_is_skipped_with_it(rig):
    """cannobserv's shape: a tag's publish run reused a tested build, so
    `checks` (reading publish's output) and `publish-after-checks` (needing
    it) were skipped. Its evidence isn't read here: never green by name."""
    rig.state["workflows"]["publish.yml"] = """\
on: {push: {tags: ["v*"]}}
jobs:
  publish:
    runs-on: x
    outputs: {reused: x}
  checks:
    needs: publish
    if: ${{ needs['publish'].outputs.reused != 'true' }}
    uses: ./.github/workflows/ci.yml
  publish-after-checks:
    needs: checks
    runs-on: x
"""
    tag = run_of(".github/workflows/publish.yml", suite=2, rid=102, branch="v1.0.0")
    rig.state["runs"][SHA] = [run_of(CI_WF), tag]
    rig.state["commits"][SHA] = {"parents": [BASE, HEAD], "tree": TREE}
    rig.state["checks"][SHA] = [
        GREEN
        + [
            check("publish", suite=2),
            check("checks", conclusion="skipped", suite=2),
            check("publish-after-checks", conclusion="skipped", suite=2),
        ]
    ]
    rep = report(rig.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]
    (skip,) = rep["skips"]
    assert (skip["branch"], skip["gate"], skip["skipped"]) == (
        "v1.0.0",
        "publish",
        ["checks", "publish-after-checks"],
    )


def test_724_the_tips_merge_is_read_once_though_two_targets_show_it(gated):
    """The child is an older commit; main's tip is the merge, read as "main"
    and as "main-latest", one skip, its evidence read from the tip's commit."""
    gated.state["commits"][SHA] = {"parents": [BASE]}
    gated.state["checks"][SHA] = [GREEN]
    gated.state["workflows"]["ci.yml"] = GATED
    gated.state["tip"] = TIP
    gated.state["commits"][TIP] = {"parents": [SHA, HEAD], "tree": TREE}
    gated.state["runs"][TIP] = [run_of(CI_WF, sha=TIP, rid=103)]
    gated.state["checks"][TIP] = [push_skipped(sha=TIP)]
    gated.state["latest"]["7"] = run_of(CI_WF, sha=TIP, rid=103)
    gated.state["jobs"]["103"] = [push_skipped(sha=TIP)]
    rep = report(gated.run())
    (skip,) = rep["skips"]
    assert skip["target"] == "main" and skip["sha"] == TIP
    assert rep["verdict"] == "green", rep["because"]


# ---------------------------------------------------------------- CR 3164–3171


def gated_wf(jobs: str) -> str:
    return "name: CI\non: {push: {branches: [main]}}\njobs:\n" + jobs


def one_run(rig, checks, wf=None):
    if wf is not None:
        rig.state["workflows"]["ci.yml"] = wf
    rig.state["checks"][SHA] = [checks]
    rig.state["jobs"]["100"] = [checks]


@pytest.mark.parametrize(
    "jobs, checks",
    [
        (
            # release-please: publish runs only when a release was created.
            """\
  release-please:
    runs-on: x
  publish:
    needs: release-please
    if: ${{ needs.release-please.outputs.release_created }}
    runs-on: x
""",
            [check("release-please"), check("publish", conclusion="skipped")],
        ),
        (
            # paths-filter: backend changed, frontend didn't.
            """\
  changes:
    runs-on: x
  backend:
    needs: changes
    if: needs.changes.outputs.backend == 'true'
    runs-on: x
  frontend:
    needs: changes
    if: needs.changes.outputs.frontend == 'true'
    runs-on: x
""",
            [
                check("changes"),
                check("backend"),
                check("frontend", conclusion="skipped"),
            ],
        ),
    ],
    ids=["release-please", "paths-filter"],
)
def test_cr_3164_a_job_run_when_an_output_is_set_is_conditional(rig, jobs, checks):
    """Skipped because it wasn't needed, not because the work was proven
    elsewhere: an un-negated read of the output stays green."""
    one_run(rig, checks, gated_wf(jobs))
    rep = report(rig.run())
    assert rep["verdict"] == "green" and rep["skips"] == [], rep["because"]


def test_cr_3165_a_dependent_skipped_by_its_own_if_isnt_the_gates(gated):
    """archiver's shape on a direct push: merge-check said untested, every job
    ran, and a tag-only deploy after test skipped by its own `if:`; and a
    note job run only when tested, skipped."""
    gated.state["workflows"]["ci.yml"] = (
        GATED
        + """\
  deploy:
    needs: test
    if: github.ref_type == 'tag'
    runs-on: x
  note:
    needs: merge-check
    if: needs.merge-check.outputs.tested == 'true'
    runs-on: x
"""
    )
    ran = [check("merge-check"), check("lint"), check("test"), check("browser")]
    skipped = [check(n, conclusion="skipped") for n in ("deploy", "note")]
    one_run(gated, ran + skipped)
    rep = report(gated.run())
    assert rep["verdict"] == "green" and rep["skips"] == [], rep["because"]


def test_cr_3166_a_job_reading_two_gates_is_judged_on_each(gated):
    """changes runs on pull requests only, so it's skipped on the push; the
    skip still rests on merge-check's output, which succeeded."""
    gated.state["workflows"]["ci.yml"] = gated_wf("""\
  changes:
    if: github.event_name == 'pull_request'
    runs-on: x
  merge-check:
    runs-on: x
  test:
    needs: [changes, merge-check]
    if: ${{ !cancelled() && needs.changes.outputs.py != 'false' && needs.merge-check.outputs.tested != 'true' }}
    runs-on: x
""")
    one_run(
        gated,
        [
            check("changes", conclusion="skipped"),
            check("merge-check"),
            check("test", conclusion="skipped"),
        ],
    )
    gated.state["runs"][HEAD] = []
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]
    assert [(s["gate"], s["skipped"]) for s in rep["skips"]] == [
        ("merge-check", ["test"])
    ]


@pytest.mark.parametrize(
    "ref",
    [
        "needs.merge-check['outputs'].tested",
        "needs['merge-check']['outputs']['tested']",
        "needs.Merge-Check.outputs.tested",
        "NEEDS.merge-check.OUTPUTS.tested",
    ],
)
def test_cr_3167_each_form_of_an_output_reference_is_read(gated, ref):
    gated.state["workflows"]["ci.yml"] = GATED.replace(
        "needs.merge-check.outputs.tested", ref
    )
    gated.state["runs"][HEAD] = []
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]


SUITE = """\
on: {workflow_call: {inputs: {tested: {type: string}}}}
jobs:
  lint:
    if: inputs.tested != 'true'
    runs-on: x
  test:
    if: inputs.tested != 'true'
    runs-on: x
  deploy:
    if: github.ref_type == 'tag'
    runs-on: x
"""


def test_cr_3168_a_gates_output_passed_to_a_reusable_workflow_is_read(gated):
    """The output reaches the called workflow's jobs through `with:`: a false
    green before CR 3168."""
    gated.state["workflows"]["ci.yml"] = gated_wf("""\
  merge-check:
    runs-on: x
  suite:
    needs: merge-check
    uses: ./.github/workflows/suite.yml
    with: {tested: "${{ needs.merge-check.outputs.tested }}"}
""")
    gated.state["workflows"]["suite.yml"] = SUITE
    skipped = [check(f"suite / {n}", conclusion="skipped") for n in ("lint", "test")]
    one_run(
        gated,
        [check("merge-check")]
        + skipped
        + [check("suite / deploy", conclusion="skipped")],
    )
    gated.state["runs"][HEAD] = []
    rep = report(gated.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]
    assert rep["skips"][0]["skipped"] == ["suite / lint", "suite / test"]


def test_cr_3168_a_gated_caller_that_ran_isnt_skipped_by_an_inner_job(gated):
    """The caller reads the gate itself and ran; deploy inside skipped by its
    own `if:`, which isn't the caller's skip, nor a partial run."""
    gated.state["workflows"]["ci.yml"] = gated_wf("""\
  merge-check:
    runs-on: x
  suite:
    needs: merge-check
    if: needs.merge-check.outputs.tested != 'true'
    uses: ./.github/workflows/suite.yml
""")
    gated.state["workflows"]["suite.yml"] = SUITE.replace("inputs.tested", "'x'")
    one_run(
        gated,
        [
            check("merge-check"),
            check("suite / lint"),
            check("suite / test"),
            check("suite / deploy", conclusion="skipped"),
        ],
    )
    rep = report(gated.run())
    assert rep["verdict"] == "green" and rep["skips"] == [], rep["because"]


BROKERISH = gated_wf("""\
  gate:
    runs-on: x
  pytest:
    needs: gate
    if: needs.gate.outputs.attested != 'yes'
    strategy: {matrix: {py: ["3.11", "3.12"]}}
    runs-on: x
""")


@pytest.mark.parametrize(
    "event, legs, green",
    [
        ("schedule", ["success", "success"], True),
        ("schedule", ["success", "neutral"], False),
        ("pull_request_target", ["success", "success"], False),
    ],
    ids=["every-leg-passed", "one-leg-not-passed", "a-strangers-pr-run"],
)
def test_cr_3169_a_same_commit_pass_is_every_leg_of_an_own_run(rig, event, legs, green):
    rig.state["workflows"]["ci.yml"] = BROKERISH
    rig.state["runs"][SHA] = [
        run_of(CI_WF),
        run_of(CI_WF, suite=2, event=event, rid=101),
    ]
    push = [check("gate"), check("pytest", conclusion="skipped")]
    other = [check("gate", suite=2)] + [
        check(f"pytest ({py})", conclusion=c, suite=2)
        for py, c in zip(("3.11", "3.12"), legs)
    ]
    rig.state["checks"][SHA] = [push + other]
    rig.state["jobs"]["100"] = [push]
    rep = report(rig.run())
    assert (rep["verdict"] == "green") is green, rep["because"]


def test_cr_3171_a_skip_on_main_latest_reads_its_own_commits_workflows(rig):
    """The nightly's latest run is on an older commit, whose workflow had a
    gate the child's commit dropped: that run is judged by its own file."""
    rig.state["workflows"]["nightly.yml"] = NIGHTLY
    rig.state["commits"][BASE] = {"parents": []}
    rig.state["workflows_at"] = {
        BASE: dict(
            rig.state["workflows"],
            **{
                "nightly.yml": """\
on: {schedule: [{cron: "0 3 * * *"}]}
jobs:
  fresh:
    runs-on: x
  e2e:
    needs: fresh
    if: needs.fresh.outputs.ran_today != 'true'
    runs-on: x
"""
            },
        )
    }
    rig.state["active"].append(
        {"id": 8, "path": ".github/workflows/nightly.yml", "state": "active"}
    )
    rig.state["latest"]["8"] = run_of(
        ".github/workflows/nightly.yml", event="schedule", sha=BASE, rid=200
    )
    rig.state["jobs"]["200"] = [
        [check("fresh", sha=BASE), check("e2e", conclusion="skipped", sha=BASE)]
    ]
    rep = report(rig.run())
    assert rep["verdict"] == "skipped-on-evidence", rep["because"]
    (skip,) = rep["skips"]
    assert (skip["target"], skip["sha"], skip["gate"]) == ("main-latest", BASE, "fresh")


# ---------------------------------------------------------------- #863

LANDED = "9" * 40  # the commit the merge put on main
ON_BOTH = """\
name: CI
on:
  push: {branches: [main]}
  pull_request: {branches: [main]}
jobs:
  gate:
    runs-on: x
  attest:
    runs-on: x
  test:
    needs: attest
    if: needs.attest.outputs.attested != 'true'
    runs-on: x
"""
ON_PUSH = """\
name: Deploy
on: {push: {branches: [main]}}
jobs:
  ship:
    runs-on: x
"""


def pull(merged=True, base="main", landed=LANDED, head=SHA, number=492):
    return {
        "number": number,
        "html_url": f"https://github.com/{REPO}/pull/{number}",
        "merged_at": "2026-12-18T17:52:48Z" if merged else None,
        "merge_commit_sha": landed,
        "head": {"sha": head, "ref": "feat"},
        "base": {"sha": BASE, "ref": base},
    }


@pytest.fixture
def pr_head(rig):
    """address-validator f46626b's shape: a merged pull request's head, whose
    only run is the pull_request one, while main's tip is a later commit."""
    ran = [check("gate"), check("attest"), check("test")]
    rig.state["workflows"] = {"ci.yml": ON_BOTH}
    rig.state["runs"] = {
        SHA: [run_of(CI_WF, event="pull_request", branch="feat")],
        TIP: [run_of(CI_WF, sha=TIP, rid=300)],
    }
    rig.state["checks"] = {SHA: [ran], TIP: [[dict(c, head_sha=TIP) for c in ran]]}
    rig.state["tip"] = TIP
    rig.state["latest"]["7"] = run_of(CI_WF, sha=TIP, rid=300)
    rig.state["jobs"]["300"] = [[dict(c, head_sha=TIP) for c in ran]]
    rig.state["pulls"] = {SHA: [pull()]}
    return rig


def test_863_a_merged_prs_head_is_judged_by_its_pull_request_run(pr_head):
    """The issue's own command: `gate` passed there, and was "never ran"."""
    rep = report(pr_head.run())
    assert rep["verdict"] == "green", rep["because"]
    assert rep["missing"] == []
    assert rows(rep)["gate"]["expected"] is True
    assert rows(rep)["test"]["expected"] == "conditional"
    assert not any("never ran" in b for b in rep["because"])
    assert rep["pull_request"] == {
        "number": 492,
        "url": f"https://github.com/{REPO}/pull/492",
        "head_branch": "feat",
        "base": "main",
        "judged_by": "pull_request",
        "landed": LANDED,
        "push_only": [],
    }


def test_863_the_landed_commit_is_named_as_the_next_to_check(pr_head):
    """On green too: the pull_request run says nothing about main's push run."""
    (line,) = report(pr_head.run())["because"]
    assert LANDED in line and "next" in line and "pull request 492" in line
    assert "#492" not in line, "a bare ref would link the pasting repo's own issue"


def test_863_a_job_with_no_run_at_all_on_a_merged_prs_head_never_ran(pr_head):
    pr_head.state["checks"][SHA] = [[check("attest"), check("test")]]
    rep = report(pr_head.run())
    assert rep["verdict"] == "incomplete"
    assert rep["missing"] == [{"workflow": CI_WF, "job": "gate"}]
    assert f"sha: {CI_WF} / gate never ran" in rep["because"]
    assert any(LANDED in b for b in rep["because"])


def test_863_a_red_pull_request_run_is_red(pr_head):
    pr_head.state["checks"][SHA] = [[check("gate", conclusion="failure")]]
    assert report(pr_head.run())["verdict"] == "red"


def test_863_an_unmerged_prs_head_stays_incomplete_and_says_what_ran(pr_head):
    """merge_commit_sha is GitHub's test merge while a PR is open: never named."""
    pr_head.state["pulls"][SHA] = [pull(merged=False)]
    rep = report(pr_head.run())
    assert rep["verdict"] == "incomplete"
    assert {m["job"] for m in rep["missing"]} == {"gate", "attest"}
    line = next(b for b in rep["because"] if " / gate " in b)
    assert "never ran" not in line
    assert "no push run on main" in line
    assert "pull_request run on feat" in line and "success" in line
    assert "isn't merged into main" in " ".join(rep["because"])
    assert LANDED not in json.dumps(rep)
    assert rep["pull_request"]["judged_by"] == "push"
    assert rep["pull_request"]["landed"] is None


def test_863_a_pr_merged_into_another_branch_is_read_strictly(pr_head):
    """A stacked PR's head: its base isn't the branch asked about."""
    pr_head.state["pulls"][SHA] = [pull(base="feat-1")]
    assert report(pr_head.run())["verdict"] == "incomplete"


def test_863_a_job_that_passed_with_no_pr_at_all_says_which_event_ran_it(pr_head):
    pr_head.state["pulls"] = {}
    pr_head.state["runs"][SHA] = [run_of(CI_WF, event="workflow_dispatch")]
    rep = report(pr_head.run())
    assert rep["verdict"] == "incomplete" and rep["pull_request"] is None
    line = next(b for b in rep["because"] if " / gate " in b)
    assert "workflow_dispatch run on main" in line and "never ran" not in line


@pytest.mark.parametrize("landed", [SHA, None])
def test_863_a_fast_forwarded_head_is_what_main_was_pushed(pr_head, landed):
    """The landed commit is the head itself, so main's push run is owed on it."""
    pr_head.state["pulls"][SHA] = [pull(landed=landed)]
    assert report(pr_head.run())["verdict"] == "incomplete"


def test_863_a_commit_with_a_push_run_on_main_is_read_strictly(pr_head):
    """It was pushed to main itself, so its pull_request run doesn't stand in."""
    pr_head.state["runs"][SHA].append(run_of(CI_WF, suite=2, rid=101))
    pr_head.state["checks"][SHA] = [
        [check("gate"), check("attest"), check("attest", suite=2)]
    ]
    rep = report(pr_head.run())
    assert rep["verdict"] == "incomplete"
    assert [m["job"] for m in rep["missing"]] == ["gate"]
    assert rep["pull_request"]["judged_by"] == "push"


def test_863_a_landed_commit_whose_listing_names_its_pr_is_read_strictly(rig):
    """GitHub lists the PR for the commit it landed as, too: not its head."""
    rig.state["pulls"] = {SHA: [pull(landed=SHA, head=HEAD)]}
    rig.state["checks"][SHA] = [[c for c in GREEN if c["name"] != "lint"]]
    rep = report(rig.run())
    assert rep["verdict"] == "incomplete" and rep["pull_request"] is None


def test_863_a_push_only_job_isnt_owed_on_the_head_and_is_named(pr_head):
    pr_head.state["workflows"]["deploy.yml"] = ON_PUSH
    rep = report(pr_head.run())
    assert rep["verdict"] == "green", rep["because"]
    only = {"workflow": ".github/workflows/deploy.yml", "job": "ship"}
    assert rep["pull_request"]["push_only"] == [only]
    assert any("ship" in b and LANDED in b for b in rep["because"])


def test_863_a_head_whose_run_judged_no_job_is_incomplete(pr_head):
    """CI on push only: green here would rest on nothing."""
    pr_head.state["workflows"] = {"deploy.yml": ON_PUSH}
    pr_head.state["runs"][SHA], pr_head.state["checks"][SHA] = [], [[]]
    rep = report(pr_head.run())
    assert rep["verdict"] == "incomplete" and rep["missing"] == []
    judged, landed = rep["because"]
    assert "no job ran for pull request 492" in judged
    assert LANDED in landed and "ship" in landed


def test_cr_5816_a_head_with_no_run_isnt_green_when_every_job_is_conditional(pr_head):
    """archiver's shape: each job has its own `if:`, so none is ever missing.
    A workflow that ran leaves a row for each, skipped or not."""
    pr_head.state["workflows"]["ci.yml"] = GATED
    pr_head.state["runs"][SHA], pr_head.state["checks"][SHA] = [], [[]]
    rep = report(pr_head.run())
    assert rep["verdict"] == "incomplete" and rep["missing"] == []
    assert "no job ran for pull request 492" in rep["because"][0]


def test_cr_5816_a_docs_only_prs_head_owes_nothing(pr_head):
    """As the strict reading has it: a filter that keeps CI off is no gap."""
    pr_head.state["workflows"]["ci.yml"] = GATED.replace(
        "{branches: [main]}", "{branches: [main], paths-ignore: ['docs/**']}"
    )
    pr_head.state["files"] = ["docs/a.md"]
    pr_head.state["runs"][SHA], pr_head.state["checks"][SHA] = [], [[]]
    assert report(pr_head.run())["verdict"] == "green"


def test_863_a_pull_request_only_workflows_job_is_owed_on_the_head(pr_head):
    """power-map's shape: main's merge commits have no check runs at all."""
    pr_head.state["workflows"]["ci.yml"] = ON_BOTH.replace(
        "  push: {branches: [main]}\n", ""
    )
    assert report(pr_head.run())["verdict"] == "green"
    pr_head.state["checks"][SHA] = [[check("attest"), check("test")]]
    rep = report(pr_head.run())
    assert [m["job"] for m in rep["missing"]] == ["gate"]


def test_863_the_prs_whole_diff_decides_its_path_filters(pr_head):
    """GitHub filters a pull_request on the diff from its base, not on the
    head's own first parent."""
    pr_head.state["commits"][SHA]["parents"] = ["d" * 40]
    pr_head.state["workflows"]["ci.yml"] = ON_BOTH.replace(
        "pull_request: {branches: [main]}",
        "pull_request: {branches: [main], paths: ['src/**']}",
    )
    rep = report(pr_head.run())
    assert rep["base"] == BASE and rep["verdict"] == "green"
    pr_head.state["files"] = ["docs/a.md"]
    pr_head.state["checks"][SHA] = [[]]
    rep = report(pr_head.run())
    assert rep["missing"] == [], "the filter keeps the workflow off this PR"


@pytest.mark.parametrize(
    "types, owed", [("[opened, synchronize]", True), ("[labeled]", False)]
)
def test_863_a_pull_request_types_filter_decides_whether_a_job_is_owed(
    pr_head, types, owed
):
    pr_head.state["workflows"]["ci.yml"] = ON_BOTH.replace(
        "pull_request: {branches: [main]}", f"pull_request: {{types: {types}}}"
    )
    pr_head.state["checks"][SHA] = [[check("attest"), check("test")]]
    rep = report(pr_head.run())
    assert ([m["job"] for m in rep["missing"]] == ["gate"]) is owed


@pytest.mark.parametrize("code", ["403: Resource not accessible", "404: Not Found"])
def test_863_a_token_that_cant_read_pulls_warns_and_reads_strictly(pr_head, code):
    pr_head.state["fail_pulls"] = f"HTTP {code}"
    rep = report(pr_head.run())
    assert rep["verdict"] == "incomplete" and rep["pull_request"] is None
    assert any("pull request" in w and "token" in w for w in rep["warnings"])


def test_863_any_other_gh_failure_on_the_pulls_read_is_still_exit_2(pr_head):
    pr_head.state["fail_pulls"] = "HTTP 502: Bad Gateway"
    assert pr_head.run().returncode == 2


def test_863_help_says_what_a_prs_head_gets(rig):
    text = " ".join(rig.run("--help").stdout.split())
    assert "head of a pull request merged into --branch" in text
    assert "the one to check next" in text
