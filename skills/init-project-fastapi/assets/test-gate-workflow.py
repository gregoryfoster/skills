"""Pin ci.yml's hooks step to the repo's own pre-commit definition.

Written by init-project-fastapi under GITHUB_CI=pre-commit (skills#598, from
CannObserv/power-map#761). CI runs `pre-commit run --all-files`, the definition
every commit runs, never a hand-copied job list: a list that drifts from
.pre-commit-config.yaml checks something other than what a commit checked, and
still shows green. Derived from the repo, so these fail when the two drift:

- a local `system` hook whose tool no step in the job running it provisions;
- a second gate command, a check run before it, or a `SKIP=`.

The hooks run first in their job; the drift tripwire and pytest follow them
(skills#537 step 11). A job with no hooks step fails here rather than skips:
this file is copied only under pre-commit. The rules every workflow keeps,
under GITHUB_CI=yes too, are test_ci_workflow.py's beside it (skills#797).

`yaml` is pre-commit's own dependency, so the dev group already carries it.
"""

import re
import shlex
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
PRE_COMMIT = REPO / ".pre-commit-config.yaml"

GATE = "uv run pre-commit run --all-files --show-diff-on-failure"
# A local hook's first entry word -> the step that puts it on the runner's PATH.
# A remote hook's tool is pre-commit's to install, so only local hooks map.
PROVIDERS = {
    "uv": "astral-sh/setup-uv",
    "npm": "actions/setup-node",
    "npx": "actions/setup-node",
}
# pre-commit 4.4 renamed `system` to `unsupported`; both mean "on the PATH".
SYSTEM = {"system", "unsupported"}
# What may run before the gate: installs, never a check. The WIF assert is
# PRIVATE_INDEX=co-pypi's step; the tree steps state what the run tests, for
# merge-check's rule (scripts/ci_tested.sh).
PROVISIONING = re.compile(r"^(uv sync( --[\w-]+( [\w.-]+)?)*|npm ci)$")
PROVISIONING_NAMES = {"Assert WIF is configured", "read the tested tree"}
TREE_STEP = "tested tree "


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _jobs() -> dict[str, dict]:
    return _workflow()["jobs"]


def _run(step: dict) -> str:
    return " ".join(str(step.get("run", "")).split())


def _gate() -> dict:
    """The one job whose steps run pre-commit."""
    gates = [
        job
        for job in _jobs().values()
        if any("pre-commit" in _run(step) for step in job.get("steps", []))
    ]
    assert len(gates) == 1, f"expected one job running pre-commit, found {len(gates)}"
    return gates[0]


def test_ci_runs_the_local_definition_after_provisioning_only() -> None:
    gate_runs = [
        _run(step)
        for job in _jobs().values()
        for step in job.get("steps", [])
        if "pre-commit" in _run(step)
    ]
    assert gate_runs == [GATE], f"expected exactly one `{GATE}`, found {gate_runs}"
    steps = _gate()["steps"]
    before = steps[: [_run(step) for step in steps].index(GATE)]
    checks = [
        _run(step)
        for step in before
        if "run" in step
        and not PROVISIONING.match(_run(step))
        and step.get("name") not in PROVISIONING_NAMES
        and not str(step.get("name", "")).startswith(TREE_STEP)
    ]
    assert not checks, f"not provisioning, so a second gate: {checks}"


def test_no_hook_is_skipped() -> None:
    """`SKIP=` is a second, hand-kept list of what CI leaves out."""
    assert not re.search(r"\bSKIP\b", WORKFLOW.read_text(encoding="utf-8"))


def test_every_local_system_hook_tool_is_provisioned() -> None:
    config = yaml.safe_load(PRE_COMMIT.read_text(encoding="utf-8"))
    uses = {str(step.get("uses", "")).split("@")[0] for step in _gate()["steps"]}
    missing = []
    for repo in config["repos"]:
        if repo["repo"] != "local":
            continue
        for hook in repo["hooks"]:
            if hook.get("language") not in SYSTEM:
                continue
            tool = shlex.split(hook["entry"])[0]
            if (REPO / tool).is_file():
                continue  # a script in this repo
            if PROVIDERS.get(tool) not in uses:
                step = PROVIDERS.get(tool, "a setup step, and a PROVIDERS entry")
                missing.append(f"{hook['id']}: `{tool}` needs {step}")
    assert not missing, "; ".join(missing)
