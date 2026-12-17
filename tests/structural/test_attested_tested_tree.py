"""#800: an attested pull request's run never counts as tested.

The local-gate attestation (`shipping-work/references/attestation.md`) skips
a step-level heavy tier on an attested PR, and the job still concludes
`success`. merge-check's three readers (`ci_tested.sh`, `verify-ci.sh`, the
deploy core) match the step `tested tree <sha>` by name only. A step skipped
by its `if:` is still listed by the jobs API, with its name evaluated
(measured on gregoryfoster/skills run 50095909221, 2026-12-17). So the writer
renames the step, `tested tree attested`, and the readers stay as they are.

Checked here on github-ci.md's template rendered with attestation.md's
`attest` step and heavy tier spliced in, as an adopting repo writes them,
against the guard that ships with the template (`test-ci-workflow.py`). The
readers' side, the measured step list, is in `test_init_fastapi_ci_tested.py`.
"""

from __future__ import annotations

import re

import pytest

from tests.structural.test_init_fastapi_ci_template import (
    ALL,
    DOC,
    REPO,
    _guard,
    render,
)

yaml = pytest.importorskip("yaml")

ATTESTATION = REPO / "skills" / "shipping-work" / "references" / "attestation.md"
NAME = (
    "tested tree ${{ steps.attest.outputs.attested == 'yes'"
    " && 'attested' || steps.tree.outputs.sha }}"
)
TEMPLATE_NAME = "tested tree ${{ steps.tree.outputs.sha }}"


def _yaml_blocks(path) -> list[str]:
    return re.findall(r"```yaml\n(.*?)```", path.read_text(encoding="utf-8"), re.S)


def _attestation_steps() -> tuple[dict, dict]:
    """attestation.md's `attest` step and its heavy tier, as written."""
    (block,) = [b for b in _yaml_blocks(ATTESTATION) if "id: attest" in b]
    steps = yaml.safe_load(block)["jobs"]["test"]["steps"]
    (attest,) = [s for s in steps if s.get("id") == "attest"]
    (heavy,) = [s for s in steps if s.get("name") == "Heavy tier"]
    return attest, heavy


def _tree_step() -> dict:
    """github-ci.md's tree step for a job holding the attest step."""
    (block,) = [b for b in _yaml_blocks(DOC) if "steps.attest.outputs" in b]
    (step,) = yaml.safe_load(block)
    return step


def attested(deploy: str, mode: str) -> dict:
    """The template with the attestation: the template's tree step moves to
    just after `attest`, and the heavy tier replaces `uv run pytest`."""
    doc = render(deploy, mode)
    test = doc["jobs"]["test"]
    steps = [
        s for s in test["steps"] if not str(s.get("name", "")).startswith("tested tree")
    ]
    (i,) = [n for n, s in enumerate(steps) if s.get("run") == "uv run pytest"]
    attest, heavy = _attestation_steps()
    steps[i : i + 1] = [attest, _tree_step(), heavy]
    test["steps"] = steps
    test["permissions"] = {"contents": "read", "statuses": "read"}
    return doc


def _steps(doc: dict) -> list[dict]:
    return doc["jobs"]["test"]["steps"]


def _index(doc: dict, key: str, value: str) -> int:
    (i,) = [n for n, s in enumerate(_steps(doc)) if s.get(key) == value]
    return i


def test_the_tree_step_states_no_tree_when_attested():
    step = _tree_step()
    assert " ".join(step["name"].split()) == NAME
    assert "if" not in step, "a skipped step still states its tree (#800)"


@pytest.mark.parametrize("deploy,mode", ALL)
def test_the_attested_template_passes_the_guards(tmp_path, deploy, mode):
    ci_jobs = "test" if deploy == "releases" else None
    r = _guard(tmp_path, attested(deploy, mode), ci_jobs, mode=mode)
    assert r.returncode == 0, r.stdout + r.stderr


def _template_name(doc: dict) -> None:
    _steps(doc)[_index(doc, "name", NAME)]["name"] = TEMPLATE_NAME


def _skipped_under_the_heavy_tier(doc: dict) -> None:
    tree = _steps(doc)[_index(doc, "name", NAME)]
    tree["name"] = TEMPLATE_NAME
    tree["if"] = _attestation_steps()[1]["if"]


def _before_attest(doc: dict) -> None:
    steps = _steps(doc)
    tree = steps.pop(_index(doc, "name", NAME))
    steps.insert(_index(doc, "id", "attest"), tree)


def _in_a_job_without_attest(doc: dict) -> None:
    doc["jobs"]["lint"] = {
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 5,
        "steps": [
            {"uses": "actions/checkout@v4"},
            {"id": "tree", "run": "echo sha=x >> $GITHUB_OUTPUT"},
            {"name": TEMPLATE_NAME, "run": "true"},
        ],
    }


def _statuses_without_attest(doc: dict) -> None:
    doc["jobs"]["lint"] = {
        "runs-on": "ubuntu-latest",
        "timeout-minutes": 5,
        "permissions": {"contents": "read", "statuses": "read"},
        "steps": [{"uses": "actions/checkout@v4"}],
    }


REFUSALS = {
    "the template's name": (_template_name, "doesn't state 'attested'"),
    "skipped under the heavy tier's if": (_skipped_under_the_heavy_tier, "an if:"),
    "before the attest step": (_before_attest, "no attest step before it"),
    "in a job without attest": (
        _in_a_job_without_attest,
        "in a job without the attest",
    ),
    "statuses: read beside no attest": (_statuses_without_attest, "lint: grants"),
}


@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_the_guard_refuses_a_tree_an_attested_run_could_state(tmp_path, case):
    """Each is a run the three readers would count with its pytest skipped:
    the default suite and coverage's fail_under then run in no CI (#800)."""
    mutate, says = REFUSALS[case]
    doc = attested("releases", "yes")
    mutate(doc)
    r = _guard(tmp_path, doc, "test" if "lint" not in doc["jobs"] else None, mode="yes")
    assert r.returncode == 1, r.stdout + r.stderr
    assert says in r.stdout, r.stdout
