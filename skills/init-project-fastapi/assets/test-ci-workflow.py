"""Hold ci.yml to the rules every scaffolded workflow keeps, whatever it runs.

Written by init-project-fastapi under GITHUB_CI=yes and pre-commit
(skills#797). Under pre-commit, test_gate_workflow.py beside it pins the hooks
step to .pre-commit-config.yaml. These fail on:

- a job that lets uv re-resolve a stale uv.lock;
- a job with no timeout, or permissions beyond `contents: read` and co-pypi's
  `id-token: write` (merge-check may also read `actions`, and a job holding
  the local-gate attestation's `attest` step `statuses`);
- job names besides merge-check that differ from scripts/deploy_hooks.sh's
  CI_JOBS. A name too many makes deploy.sh refuse every deploy with "<name>
  (not in the run)". A name missing refuses nothing, as every job the run
  lists must still pass; what's lost is noticing that this job didn't run. The
  deploy core accepts a merge commit merge-check skipped on its tested tree
  since version 2 (skills#776);
- an image pulled from Docker Hub (skills#793), whether the workflow names it
  or scripts/ci_service.sh would pull it (skills#854);
- a scripts/ci_service.sh or scripts/ci_tested.sh edited by hand. One older
  than the vendored skill's warns, with the command that updates it. A script
  of the repo's own passes (skills#877);
- under a step-level attestation, a `tested tree` step that would state the
  tree on an attested run (skills#800).

Each guard stands alone: the helpers the two share are copied, not imported,
because a scaffold's tests have no package to import them from.

`yaml` is pre-commit's own dependency, and the dev group carries pre-commit
under every GITHUB_CI.
"""

import hashlib
import re
import shlex
import subprocess
import warnings
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
HOOKS = REPO / "scripts" / "deploy_hooks.sh"
# Starts a job's service container from a second registry when the first
# refuses the pull (skills#854).
SERVICE = REPO / "scripts" / "ci_service.sh"
VENDORED = "skills-vendor/*/skills/init-project-fastapi/assets"
# The scripts copied from the skill, each with words that every version of it
# has. They tell an edited copy whose marker is gone from a script of the
# repo's own, which is not held to the skill's. To keep an edited copy, put
# this in place of its marker lines, with the reason:
#   # init-project-fastapi-ci-tested: this repo's own, <reason>
COPIED = {
    "ci_service.sh": "gregoryfoster/skills#854",
    "ci_tested.sh": "skills#537 step 11",
}
# ci_tested.sh as it shipped before it had a marker: unedited, and old.
UNMARKED = {
    "98f62f2321b13f80dfcbedcec527be65f7c22389eaa6feb2e8218c940a9f65dd",
    "84861cd82c508c621ffe1e239423b8d2059aa86d476cdf9dbdc39692a20e6a90",
}

MERGE_CHECK = "merge-check"
# The local-gate attestation's step (shipping-work's attestation.md). On an
# attested pull request it skips the heavy tier, and the job still passes.
# merge-check's readers match the tree step by name, and a step skipped by its
# `if:` is still listed with its name evaluated (skills#800), so in a job
# holding it the tree step follows it and states no tree when attested.
# Keyed on `id: attest`, as attestation.md writes it. The job-level form, a
# heavy tier in its own job, needs no check: an attested skip concludes that
# job `skipped`, which every reader refuses. Its reading step has its own id.
ATTEST = "attest"
TREE_STEP = "tested tree "
ATTESTED_TREE = (
    "tested tree ${{ steps.attest.outputs.attested == 'yes'"
    " && 'attested' || steps.tree.outputs.sha }}"
)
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


def _asked_images() -> list[tuple[str, str]]:
    """Every `--image` a step gives ci_service.sh, as (where, image). An
    expression reads as `$EXPR`, which the script takes in a tag only. An image
    in a step's own `docker run` or `docker pull` isn't read."""
    found = []
    for job_id, job in _jobs().items():
        for step in job.get("steps", []):
            run = str(step.get("run", ""))
            if SERVICE.name not in run:
                continue
            run = re.sub(r"\$\{\{.*?\}\}", "$EXPR", run).replace("\\\n", " ")
            words = shlex.split(run, comments=True)
            images = [b for a, b in zip(words, words[1:]) if a == "--image"]
            found += [(f"{job_id}.{SERVICE.name}", image) for image in images or [""]]
    return found


def _run(step: dict) -> str:
    return " ".join(str(step.get("run", "")).split())


def _holds_attest(job: dict) -> bool:
    return any(step.get("id") == ATTEST for step in job.get("steps", []))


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
    pulled, refused = _images(), []
    for where, image in _asked_images():
        # The repo's own script says what it would pull, so an edit to its
        # registries is read too.
        asked = subprocess.run(
            ["bash", str(SERVICE), "--refs", image], capture_output=True, text=True
        )
        pulled += [(where, ref) for ref in asked.stdout.split()]
        if asked.returncode != 0:
            refused.append(f"{where}: {asked.stderr.strip()}")
    assert not refused, "; ".join(refused)
    hub = []
    for where, image in pulled:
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
        if _holds_attest(job):
            granted -= {("statuses", "read")}  # it reads gate/local
        assert granted <= allowed, f"{job_id}: grants {sorted(granted - allowed)}"


def test_job_names_are_the_deploy_gates_ci_jobs() -> None:
    """deploy.sh's ci_gate refuses a run missing any CI_JOBS name, so a name
    too many refuses every deploy. A name missing refuses nothing: the run's
    own jobs must still pass, but nobody notices this one not running.
    merge-check may be named or not: core version 2 reads its skip
    (skills#776)."""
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


def _version(text: str, mark: str) -> int:
    """A copied script's version; 0 for one from before it had a marker."""
    found = re.search(rf"(?m)^{mark}: version (\d+)$", text)
    return int(found[1]) if found else 0


@pytest.mark.parametrize("name", sorted(COPIED))
def test_a_copied_script_is_the_skills_own_and_current(name: str) -> None:
    """A copy is never edited here: the next one would drop the edit. A lag
    only warns, so a submodule bump's own pull request stays green, and it's
    seen only where skills-vendor/ is checked out."""
    script = REPO / "scripts" / name
    if not script.is_file():
        pytest.skip(f"no scripts/{name}: no job runs it")
    text = script.read_text(encoding="utf-8")
    mark = f"# init-project-fastapi-{script.stem.replace('_', '-')}"
    if re.search(rf"(?m)^{mark}: this repo's own, [^\s<]", text):
        pytest.skip(f"scripts/{name} is declared this repo's own")
    if mark not in text and COPIED[name] not in text:
        pytest.skip(f"scripts/{name} is not the skill's")
    line = re.compile(rf"(?m)^({mark}-sha256: )(.*)$")
    recorded = line.search(text)
    zeroed = line.sub(rf"\g<1>{'0' * 64}", text)
    digest = hashlib.sha256(zeroed.encode()).hexdigest()
    assert digest in UNMARKED or (recorded and recorded[2] == digest), (
        f"{name} was edited by hand: restore it from {VENDORED}/{name}, and raise "
        "the change on gregoryfoster/skills. To keep the edit, put this in place of any marker "
        f"lines it has: {mark}: this repo's own, <reason>"
    )
    mine = _version(text, mark)
    for path in sorted(REPO.glob(f"{VENDORED}/{name}")):
        theirs = _version(path.read_text(encoding="utf-8"), mark)
        if theirs > mine:
            has = f"is version {mine}" if mine else "has no version"
            warnings.warn(
                f"scripts/{name} {has}, the vendored skill's is version {theirs}: "
                f"cp {path.relative_to(REPO)} scripts/{name}",
                stacklevel=1,
            )


def test_an_attested_run_states_no_tested_tree() -> None:
    """An attested PR's run that stated its tree would count as tested with
    pytest skipped: its merge's push run would skip too, and the default suite
    and fail_under would run in no CI (skills#800)."""
    if not any(_holds_attest(job) for job in _jobs().values()):
        pytest.skip("no attest step: no step skips on an attestation")
    bad = []
    for job_id, job in _jobs().items():
        holds, seen = _holds_attest(job), False
        for step in job.get("steps", []):
            seen = seen or step.get("id") == ATTEST
            name = " ".join(str(step.get("name", "")).split())
            if not name.startswith(TREE_STEP):
                continue
            if not holds:
                bad.append(
                    f"{job_id}: '{name}' is in a job without the attest step:"
                    " state the tree only in the job holding it"
                )
            elif not seen:
                bad.append(f"{job_id}: '{name}' has no attest step before it")
            elif name != ATTESTED_TREE:
                bad.append(f"{job_id}: '{name}' doesn't state 'attested'")
            if "if" in step:
                bad.append(f"{job_id}: '{name}' has an if:, so a skip still states it")
    assert not bad, f"name it {ATTESTED_TREE}: {'; '.join(bad)}"
