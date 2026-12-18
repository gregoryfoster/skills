"""init-project-fastapi's CI template, rendered, held to the readers it feeds
(#537 step 11).

`references/github-ci.md` carries the workflow and its splices. Each branch
point's render is checked against:

- `coordinating-epics`' `verify-ci.sh` (#724), which reads a skipped push run
  as green only when the skip is a gate output read negated, with the gate in
  `needs` (`_verify_ci.gates`), and the evidence a step named `tested tree
  <sha>`. Held here, so the template and the coordinator can't drift;
- the deploy core, which since version 2 accepts a skip on the same tested
  tree (#776): both `DEPLOY_TARGET`s render `merge-check`, and the jobs
  besides it are `CI_JOBS`;
- the guard assets, run on each render in a scratch repo as a scaffolded repo
  runs them: `test-ci-workflow.py` under both modes, and `test-gate-workflow.py`
  beside it under `pre-commit` (#797). A `yes` repo had no guard before;
- Docker Hub's auth outages (#793): the template pulls Postgres from ECR
  Public, and the guard refuses an image Docker's grammar resolves to Docker
  Hub.

No API calls.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.utils.nested_pytest import nested_pytest_env

yaml = pytest.importorskip("yaml")

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "skills" / "init-project-fastapi"
DOC = SKILL / "references" / "github-ci.md"
GUARD = SKILL / "assets" / "test-gate-workflow.py"
CI_GUARD = SKILL / "assets" / "test-ci-workflow.py"
READER = SKILL / "assets" / "ci_tested.sh"
VERIFY_CI = REPO / "skills" / "coordinating-epics" / "scripts" / "_verify_ci.py"

_spec = importlib.util.spec_from_file_location("_verify_ci_for_template", VERIFY_CI)
vc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vc)

GATE = "merge-check"
HOOKS_STEP = "uv run pre-commit run --all-files --show-diff-on-failure"
DEPLOYS = ["none", "releases"]
MODES = ["yes", "pre-commit"]
# What github-ci.md copies into tests/ci/ under each GITHUB_CI (#797).
COPIES = {
    "yes": {"test_ci_workflow.py": CI_GUARD},
    "pre-commit": {"test_ci_workflow.py": CI_GUARD, "test_gate_workflow.py": GUARD},
}


def _blocks() -> list[str]:
    return re.findall(r"```yaml\n(.*?)```", DOC.read_text(encoding="utf-8"), re.S)


def render(deploy: str, mode: str) -> dict:
    """The splices github-ci.md names, applied as written."""
    workflow, *rest = _blocks()
    doc = yaml.safe_load(workflow.replace("<PROJECT_UNDERSCORE>", "demo"))
    test = doc["jobs"]["test"]
    if mode == "pre-commit":
        (hooks,) = [b for b in rest if "pre-commit run" in b]
        (step,) = yaml.safe_load(hooks)
        ruff = [i for i, s in enumerate(test["steps"]) if "ruff" in str(s.get("run"))]
        assert len(ruff) == 2 and ruff[1] == ruff[0] + 1, "the two ruff steps"
        test["steps"][ruff[0] : ruff[1] + 1] = [step]
    # Both DEPLOY_TARGETs render the same workflow: the core reads the tested
    # tree since version 2 (#776), so `releases` keeps merge-check.
    assert deploy in DEPLOYS
    return doc


def _runs(job: dict) -> list[str]:
    return [" ".join(str(s.get("run", "")).split()) for s in job.get("steps", [])]


ALL = [(d, m) for d in DEPLOYS for m in MODES]


@pytest.mark.parametrize("deploy,mode", ALL)
def test_triggers_concurrency_timeouts_and_cache(deploy, mode):
    doc = render(deploy, mode)
    on = doc.get("on", doc.get(True))  # PyYAML reads a bare `on:` as True
    assert on["push"] == {"branches": ["main"]} and "pull_request" in on
    conc = doc["concurrency"]
    # CR 4369: GitHub cancels a group's pending run whatever cancel-in-progress
    # says, so a group shared by main's pushes drops the middle one of three.
    # A pull request groups on its branch; anything else on its own commit.
    assert conc["group"] == (
        "${{ github.workflow }}-"
        "${{ github.event_name == 'pull_request' && github.head_ref || github.sha }}"
    )
    # Cancel on a pull request only: a cancelled main commit has no verdict,
    # and deploy.sh refuses it.
    assert conc["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"
    assert doc["permissions"] == {"contents": "read"}
    for job_id, job in doc["jobs"].items():
        assert job.get("timeout-minutes"), f"{job_id}: no timeout-minutes"
        for step in job.get("steps", []):
            if str(step.get("uses", "")).startswith("astral-sh/setup-uv"):
                assert step["with"]["enable-cache"] is True
                assert step["with"]["prune-cache"] is False


@pytest.mark.parametrize("deploy,mode", ALL)
def test_the_skip_is_the_form_verify_ci_reads(deploy, mode):
    """#724: the gate's output read negated, the gate in needs."""
    doc = render(deploy, mode)
    gated, readers, inner = vc.gates(doc)
    assert gated == {"test": {GATE}} and readers == {"test"} and not inner
    gate = doc["jobs"][GATE]
    assert gate["if"] == "github.event_name == 'push'"
    assert "!cancelled()" in doc["jobs"]["test"]["if"]  # runs when the gate skips
    assert gate["outputs"]["tested"] == "${{ steps.rule.outputs.tested }}"
    assert gate["permissions"] == {"contents": "read", "actions": "read"}
    assert gate["steps"][0]["with"]["fetch-depth"] == 2
    (rule,) = [s for s in gate["steps"] if s.get("id") == "rule"]
    assert 'bash "$GITHUB_WORKSPACE/scripts/ci_tested.sh" "$GITHUB_SHA"' in rule["run"]
    assert 'tested=true" >> "$GITHUB_OUTPUT"' in rule["run"]


@pytest.mark.parametrize("deploy,mode", ALL)
def test_the_run_states_its_tree_where_both_readers_look(deploy, mode):
    test = render(deploy, mode)["jobs"]["test"]
    (read,) = [s for s in test["steps"] if s.get("id") == "tree"]
    assert "git rev-parse 'HEAD^{tree}'" in read["run"]
    named = [s for s in test["steps"] if str(s.get("name", "")).startswith("tested")]
    assert [s["name"] for s in named] == [
        vc.TREE_STEP + "${{ steps.tree.outputs.sha }}"
    ]
    assert 'TREE_STEP="tested tree"' in READER.read_text(encoding="utf-8")
    assert vc.TREE_STEP == "tested tree "


@pytest.mark.parametrize("mode", MODES)
def test_a_core_repo_renders_the_skip(mode):
    """#776: core version 2 accepts a skip on the tested tree, so `releases`
    renders merge-check too, and the jobs besides it are CI_JOBS."""
    doc = render("releases", mode)
    assert vc.gates(doc)[0] == {"test": {GATE}}
    names = {job.get("name", k) for k, job in doc["jobs"].items()}
    assert names == {GATE, "test"}
    assert "`CI_JOBS=(test)`" in (SKILL / "SKILL.md").read_text(encoding="utf-8")


def test_no_splice_drops_merge_check():
    """The splice that dropped merge-check under `releases` is gone, and
    ci_tested.sh is copied under both targets: merge-check runs it."""
    text = DOC.read_text(encoding="utf-8")
    assert "drop the `merge-check` job" not in text
    assert "until its CI gate reads the same evidence" not in text
    assert (
        "copy [`assets/ci_tested.sh`](../assets/ci_tested.sh) to `scripts/ci_tested.sh`"
        in text
    )
    assert "`DEPLOY_TARGET=none`: copy" not in text


@pytest.mark.parametrize("deploy", DEPLOYS)
def test_one_job_runs_lint_the_tripwire_and_pytest(deploy):
    doc = render(deploy, "yes")
    assert set(doc["jobs"]) - {GATE} == {"test"}
    runs = _runs(doc["jobs"]["test"])
    order = [
        "uv run ruff check .",
        "uv run alembic upgrade head",
        "uv run alembic check",
        "uv run pytest",
    ]
    assert [r for r in runs if r in order] == order
    hooks = _runs(render(deploy, "pre-commit")["jobs"]["test"])
    assert not any("ruff" in r for r in hooks)
    assert hooks.index(HOOKS_STEP) < hooks.index("uv run pytest")


PRE_COMMIT_CONFIG = """\
repos:
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.6.9
    hooks:
      - id: ruff
      - id: ruff-format
  - repo: local
    hooks:
      - id: lock
        name: lock
        entry: uv lock --check
        language: system
        pass_filenames: false
"""


def _guard(
    tmp_path: Path,
    doc: dict,
    ci_jobs: str | None,
    *,
    mode: str = "pre-commit",
    texts: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run the guards `mode` copies on `doc`. `texts` replaces a copy's text.
    A `yes` scratch repo has no .pre-commit-config.yaml: its guard must not
    need one."""
    root = tmp_path / "repo"
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(yaml.safe_dump(doc))
    if mode == "pre-commit":
        (root / ".pre-commit-config.yaml").write_text(PRE_COMMIT_CONFIG)
    (root / "tests" / "ci").mkdir(parents=True)
    (root / "tests" / "ci" / "__init__.py").write_text("")
    (root / "tests" / "__init__.py").write_text("")
    for name, asset in COPIES[mode].items():
        text = (texts or {}).get(name, asset.read_text(encoding="utf-8"))
        (root / "tests" / "ci" / name).write_text(text)
    if ci_jobs is not None:
        (root / "scripts").mkdir()
        (root / "scripts" / "deploy_hooks.sh").write_text(
            f"PROJECT=demo\nGITHUB_REPO=acme/demo\nCI_JOBS=({ci_jobs})\n"
        )
    env = nested_pytest_env(
        tmp_path,
        {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GATE_"))},
    )
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:randomly",
            "--rootdir",
            str(root),
            "tests/ci",
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("deploy,ci_jobs", [("none", None), ("releases", "test")])
def test_the_guards_pass_each_render(tmp_path, deploy, ci_jobs, mode):
    """The guards ship with the template: a scaffold's first CI run must pass
    them, which nothing checked before #537 step 11, nor under `yes` before
    #797."""
    r = _guard(tmp_path, render(deploy, mode), ci_jobs, mode=mode)
    assert r.returncode == 0, r.stdout + r.stderr


def _checks(asset: Path) -> set[str]:
    tree = ast.parse(asset.read_text(encoding="utf-8"))
    return {
        n.name
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
    }


def test_the_split_keeps_every_check_once():
    """#797 split one guard in two; neither file lost or doubled a check. The
    pre-commit file keeps only what reads the hooks step."""
    assert _checks(CI_GUARD) == {
        "test_every_job_asserts_the_lock",
        "test_no_image_is_pulled_from_docker_hub",
        "test_jobs_are_bounded_and_read_only",
        "test_job_names_are_the_deploy_gates_ci_jobs",
        "test_an_attested_run_states_no_tested_tree",  # #800
    }
    assert _checks(GUARD) == {
        "test_ci_runs_the_local_definition_after_provisioning_only",
        "test_no_hook_is_skipped",
        "test_every_local_system_hook_tool_is_provisioned",
    }


def _functions(asset: Path) -> dict[str, str]:
    text = asset.read_text(encoding="utf-8")
    return {
        n.name: ast.get_source_segment(text, n)
        for n in ast.parse(text).body
        if isinstance(n, ast.FunctionDef)
    }


def test_the_shared_helpers_stay_identical():
    """CR 4866: each guard copies the helpers it shares with the other, so a
    pre-commit repo's two files must read a step the same way."""
    ci, gate = _functions(CI_GUARD), _functions(GUARD)
    shared = ci.keys() & gate.keys()
    assert shared == {"_workflow", "_jobs", "_run"}
    for name in shared:
        assert ci[name] == gate[name], f"{name} differs between the two guards"


def test_the_docs_name_the_copies_per_mode():
    """github-ci.md copies what COPIES says; the report and the SKILL.md row
    name the same files per mode."""
    text = DOC.read_text(encoding="utf-8")
    for name, asset in COPIES["pre-commit"].items():
        link = f"[`assets/{asset.name}`](../assets/{asset.name})"
        assert f"{link} to `tests/ci/{name}`" in text, name
    assert "**The guard, under either mode**" in text
    report = (SKILL / "references" / "completion-report.md").read_text(encoding="utf-8")
    assert (
        "when yes: `.github/workflows/ci.yml`, `tests/ci/test_ci_workflow.py`; "
        "when pre-commit: also `tests/ci/test_gate_workflow.py`"
    ) in report
    (row,) = [
        line
        for line in (SKILL / "SKILL.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| `GITHUB_CI` |")
    ]
    assert "`tests/ci/test_ci_workflow.py`" in row
    assert "`test_gate_workflow.py` under `pre-commit`" in row


def test_the_skip_section_says_a_reopened_pr_needs_the_new_base():
    """#810: GitHub rebuilds refs/pull/N/merge after the base moves, and a
    reopen can fire first, so a PR open across merge-check's adoption gets
    the skip only from a run whose checkout line names the new base."""
    text = DOC.read_text(encoding="utf-8")
    section = text.split("## The merge-commit skip", 1)[1].split("\n## ", 1)[0]
    assert "reopen" in section
    assert "`HEAD is now at <sha> Merge <head> into <base>`" in section
    assert "#810" in section


def test_a_yes_render_with_an_unbounded_job_fails(tmp_path):
    doc = render("releases", "yes")
    del doc["jobs"]["test"]["timeout-minutes"]
    r = _guard(tmp_path, doc, "test", mode="yes")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "test: no timeout-minutes" in r.stdout


def test_a_pre_commit_render_without_its_hooks_step_still_fails(tmp_path):
    """The split keys the hooks checks on the mode, by which file is copied,
    never on whether the step is there: a missing step fails, not skips."""
    doc = render("releases", "pre-commit")
    steps = doc["jobs"]["test"]["steps"]
    steps.pop(_runs(doc["jobs"]["test"]).index(HOOKS_STEP))
    r = _guard(tmp_path, doc, "test")
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"expected exactly one `{HOOKS_STEP}`" in r.stdout


@pytest.mark.parametrize("ci_jobs", ["test", 'test "merge-check"'])
def test_the_guard_accepts_merge_check_beside_ci_jobs(tmp_path, ci_jobs):
    """Core version 2 deploys a skipped merge commit on the tested tree
    (#776): merge-check is no refusal, named in CI_JOBS or not."""
    r = _guard(tmp_path, render("releases", "pre-commit"), ci_jobs)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("mode", MODES)
def test_the_guard_still_refuses_ci_jobs_the_workflow_lacks(tmp_path, mode):
    r = _guard(tmp_path, render("releases", mode), 'test "lint"', mode=mode)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "CI_JOBS" in r.stdout


def test_the_guard_refuses_a_check_before_the_hooks(tmp_path):
    doc = render("releases", "pre-commit")
    steps = doc["jobs"]["test"]["steps"]
    steps.insert(_runs(doc["jobs"]["test"]).index(HOOKS_STEP), {"run": "uv run mypy ."})
    r = _guard(tmp_path, doc, "test")
    assert r.returncode == 1 and "a second gate" in r.stdout


# #793: Docker Hub's token service (auth.docker.io) failing fails every pull
# from it at "Initialize containers", before any step runs, so the commit gets
# no verdict. The template pulls Postgres from ECR Public, and the guard holds
# a scaffold to an image off Docker Hub.
ECR_POSTGRES = "public.ecr.aws/docker/library/postgres:16"

# Each resolves to Docker Hub by Docker's reference grammar, or can't be read.
HUB_IMAGES = {
    "pg_bare": "postgres:16",
    "pg_library": "library/postgres:16",
    "pg_user": "bitnami/postgresql:16",
    "pg_docker_io": "docker.io/library/postgres:16",
    "pg_index": "index.docker.io/library/postgres:16",
    "pg_registry1": "registry-1.docker.io/library/postgres:16",
    "pg_expr": "${{ matrix.image }}",
    "pg_expr_registry": "${{ matrix.registry }}/postgres:16",
}
OTHER_IMAGES = {
    "pg_ecr": ECR_POSTGRES,
    "pg_ghcr": "ghcr.io/acme/postgres:16",
    "pg_gcr_mirror": "mirror.gcr.io/library/postgres:16",
    "pg_local": "localhost:5000/postgres:16",
    "pg_port": "registry.example:5000/postgres",
    "pg_capital": "Registry/postgres:16",  # CR 4819: a capital names a registry
    "pg_unused": "",  # GitHub starts no service for an empty image
    # CR 4816: an expression past the registry leaves the registry readable.
    "pg_ecr_matrix": "public.ecr.aws/docker/library/postgres:${{ matrix.pg }}",
}


@pytest.mark.parametrize("deploy,mode", ALL)
def test_the_template_pulls_postgres_off_docker_hub(deploy, mode):
    test = render(deploy, mode)["jobs"]["test"]
    assert test["services"]["postgres"]["image"] == ECR_POSTGRES
    (block, *_) = _blocks()
    image_line = block.index(f"image: {ECR_POSTGRES}")
    assert "auth.docker.io" in block[:image_line], "a comment says why"
    assert "#793" in DOC.read_text(encoding="utf-8")


def _with_images(
    services: dict[str, str], *, container, docker_step: str | None, mode="yes"
):
    doc = render("releases", mode)
    test = doc["jobs"]["test"]
    test["services"].update({k: {"image": v} for k, v in services.items()})
    doc["jobs"]["probe"] = {
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 5,
        **({"container": container} if container else {}),
        "steps": [{"uses": f"docker://{docker_step}"}] if docker_step else [],
    }
    return doc


@pytest.mark.parametrize("mode", MODES)
def test_the_guard_refuses_every_image_from_docker_hub(tmp_path, mode):
    doc = _with_images(
        HUB_IMAGES, container="node:22", docker_step="alpine:3.20", mode=mode
    )
    r = _guard(tmp_path, doc, None, mode=mode)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Docker Hub" in r.stdout
    for name, image in HUB_IMAGES.items():
        assert f"test.services.{name}: {image}" in r.stdout, name
    assert "test.services.postgres:" not in r.stdout  # the template's own
    assert "probe.container: node:22" in r.stdout
    assert "probe.uses: alpine:3.20" in r.stdout
    for name in ("pg_expr", "pg_expr_registry"):
        assert f"{HUB_IMAGES[name]} (can't tell from the file)" in r.stdout, name


def test_the_guard_reads_a_container_mapping(tmp_path):
    doc = _with_images({}, container={"image": "python:3.13"}, docker_step=None)
    r = _guard(tmp_path, doc, None, mode="yes")
    assert r.returncode == 1 and "probe.container: python:3.13" in r.stdout


def test_the_guard_passes_images_off_docker_hub(tmp_path):
    doc = _with_images(
        OTHER_IMAGES,
        container={"image": "ghcr.io/acme/node:22"},
        docker_step="public.ecr.aws/docker/library/alpine:3.20",
    )
    r = _guard(tmp_path, doc, None, mode="yes")
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_guard_allows_a_docker_hub_image_the_repo_names(tmp_path):
    """A repo that wants Docker Hub says so in its own copy of the guard."""
    doc = _with_images({"pg_bare": "postgres:16"}, container=None, docker_step=None)
    guard = CI_GUARD.read_text(encoding="utf-8")
    assert "DOCKER_HUB_ALLOWED: set[str] = set()" in guard
    allowed = 'DOCKER_HUB_ALLOWED: set[str] = {"postgres:16"}'
    r = _guard(
        tmp_path,
        doc,
        None,
        mode="yes",
        texts={
            "test_ci_workflow.py": guard.replace(
                "DOCKER_HUB_ALLOWED: set[str] = set()", allowed
            )
        },
    )
    assert r.returncode == 0, r.stdout + r.stderr
