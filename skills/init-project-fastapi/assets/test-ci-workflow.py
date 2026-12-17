"""Hold ci.yml to the rules every scaffolded workflow keeps, whatever it runs.

Written by init-project-fastapi under GITHUB_CI=yes and pre-commit
(skills#797). Under pre-commit, test_gate_workflow.py beside it pins the hooks
step to .pre-commit-config.yaml. These fail on:

- a job that lets uv re-resolve a stale uv.lock;
- a job with no timeout, or permissions beyond `contents: read` and co-pypi's
  `id-token: write` (merge-check may also read `actions`);
- job names besides merge-check that differ from scripts/deploy_hooks.sh's
  CI_JOBS, which makes deploy.sh refuse every deploy with "<name> (not in
  the run)". The deploy core accepts a merge commit merge-check skipped on
  its tested tree since version 2 (skills#776);
- an image pulled from Docker Hub (skills#793).

Each guard stands alone: the helpers the two share are copied, not imported,
because a scaffold's tests have no package to import them from.

`yaml` is pre-commit's own dependency, and the dev group carries pre-commit
under every GITHUB_CI.
"""

import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
HOOKS = REPO / "scripts" / "deploy_hooks.sh"

MERGE_CHECK = "merge-check"
# When Docker Hub's token service, auth.docker.io, fails, every pull from Docker
# Hub fails at "Initialize containers", before any step runs, and the commit
# has no verdict for deploy.sh to read (skills#793). Credentials don't help:
# they ask the same service. Pull from another registry: for an Official
# Image, public.ecr.aws/docker/library/<name> serves the same one.
DOCKER_HUB = {
    "docker.io",
    "index.docker.io",
    "registry-1.docker.io",
    "registry.hub.docker.com",
}
# An image this repo pulls from Docker Hub on purpose, the reason beside it.
DOCKER_HUB_ALLOWED: set[str] = set()
HUB_ADVICE = (
    "pulled from Docker Hub, whose auth outages fail the job before any step "
    "runs; use another registry or name it in DOCKER_HUB_ALLOWED"
)


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _jobs() -> dict[str, dict]:
    return _workflow()["jobs"]


def _registry(image: str) -> str:
    """Where an image is pulled from, by Docker's reference grammar: the first
    component names a registry only with a `.`, `:` or capital in it, or as
    `localhost` (distribution/reference's splitDockerDomain)."""
    first, slash, _ = image.partition("/")
    named = "." in first or ":" in first or first != first.lower()
    if slash and (named or first == "localhost"):
        return first
    return "docker.io"


def _images() -> list[tuple[str, str]]:
    """Every image a job pulls before its steps run: container, services and
    `docker://` steps, as (where, image)."""
    found = []
    for job_id, job in _jobs().items():
        container = job.get("container")
        if container:
            image = container.get("image") if isinstance(container, dict) else container
            found.append((f"{job_id}.container", image))
        for svc_id, svc in (job.get("services") or {}).items():
            image = svc.get("image") if isinstance(svc, dict) else svc
            found.append((f"{job_id}.services.{svc_id}", image))
        for step in job.get("steps", []):
            uses = str(step.get("uses", ""))
            if uses.startswith("docker://"):
                found.append((f"{job_id}.uses", uses.removeprefix("docker://")))
    # GitHub starts no service, and pulls nothing, for an empty image.
    return [(where, str(image)) for where, image in found if image]


def _run(step: dict) -> str:
    return " ".join(str(step.get("run", "")).split())


@pytest.mark.parametrize("job_id", sorted(_jobs()))
def test_every_job_asserts_the_lock(job_id: str) -> None:
    """UV_LOCKED=1 fails on a stale uv.lock. `uv sync --frozen` doesn't: it
    installs the stale lock, and the next `uv run` silently re-locks."""
    job = _jobs()[job_id]
    if not any(_run(step).startswith("uv ") for step in job.get("steps", [])):
        return
    env = {**(_workflow().get("env") or {}), **(job.get("env") or {})}
    assert str(env.get("UV_LOCKED")) == "1", f"{job_id}: set UV_LOCKED: '1'"


def _unreadable(image: str) -> bool:
    """An expression where the registry is named: nothing in the file says
    where it pulls from. One past the first `/` leaves the registry readable."""
    return "${{" in image.partition("/")[0]


def _from_docker_hub(image: str) -> bool:
    if image in DOCKER_HUB_ALLOWED:
        return False
    return _unreadable(image) or _registry(image) in DOCKER_HUB


def test_no_image_is_pulled_from_docker_hub() -> None:
    hub = []
    for where, image in _images():
        if _from_docker_hub(image):
            unread = " (can't tell from the file)" if _unreadable(image) else ""
            hub.append(f"{where}: {image}{unread}")
    assert not hub, f"{HUB_ADVICE}: {'; '.join(hub)}"


def test_jobs_are_bounded_and_read_only() -> None:
    assert _workflow().get("permissions") == {"contents": "read"}
    allowed = {("contents", "read"), ("id-token", "write")}  # id-token: co-pypi
    for job_id, job in _jobs().items():
        assert job.get("timeout-minutes"), f"{job_id}: no timeout-minutes"
        granted = set((job.get("permissions") or {}).items())
        if job.get("name", job_id) == MERGE_CHECK:
            granted -= {("actions", "read")}  # it reads the PR run's jobs
        assert granted <= allowed, f"{job_id}: grants {sorted(granted - allowed)}"


def test_job_names_are_the_deploy_gates_ci_jobs() -> None:
    """deploy.sh's ci_gate refuses a run missing any CI_JOBS name. merge-check
    may be named or not: core version 2 reads its skip (skills#776)."""
    if not HOOKS.is_file():
        pytest.skip("no scripts/deploy_hooks.sh: nothing deploys on CI's verdict")
    # GitHub Actions exports CI=true: unset it, or a hooks file without CI= reads it.
    script = (
        'unset CI CI_WORKFLOW CI_JOBS; source "$1"; '
        'printf "%s\\n" "${CI:-github}" "${CI_WORKFLOW:-ci.yml}" "${CI_JOBS[@]}"'
    )
    ci, workflow, *ci_jobs = subprocess.run(
        ["bash", "-c", script, "_", str(HOOKS)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    if ci == "none":
        pytest.skip("CI=none in deploy_hooks.sh: deploys don't ask CI")
    assert workflow == WORKFLOW.name, f"CI_WORKFLOW is {workflow}, not {WORKFLOW.name}"
    names = {job.get("name", job_id) for job_id, job in _jobs().items()}
    work, named = names - {MERGE_CHECK}, set(ci_jobs) - {MERGE_CHECK}
    assert named == work, f"CI_JOBS {sorted(ci_jobs)}, jobs {sorted(names)}"
