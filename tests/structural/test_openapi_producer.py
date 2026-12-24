"""#651 / #378 — `vendoring-openapi-client` has a producer's side.

A service that publishes a client of its own app has other steps than a consumer that
vendors one, and the last of them, the release tag, was in no skill. These hold the
texts together:

- SKILL.md asks which side the repo is on before it collects a consumer's parameters;
- `producer.md`'s CI step checks the PR's base, with the history the script needs;
- every generator command we ship treats a warning as a failure: the generator leaves out
  a route it can't model, and exits 0;
- the skills that route here name the tag.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

SKILLS = Path(__file__).resolve().parents[2] / "skills"
SKILL = SKILLS / "vendoring-openapi-client"
PRODUCER = SKILL / "references" / "producer.md"
INSTALL = SKILL / "references" / "install-by-tag.md"


def _fences(path: Path, language: str) -> list[str]:
    pattern = rf"^```{language}\n(.*?)^```$"
    return re.findall(pattern, path.read_text("utf-8"), re.M | re.S)


def _squeezed(path: Path) -> str:
    return " ".join(path.read_text("utf-8").split())


def test_the_side_is_settled_before_any_parameter_is_collected() -> None:
    body = (SKILL / "SKILL.md").read_text("utf-8")
    first = body.index("## Which side is this repo on?")
    section = body[first : body.index("\n## ", first + 1)]
    assert first < body.index("## Mode detection")
    assert "(references/producer.md)" in section
    assert "(references/install-by-tag.md)" in section


def test_the_description_reaches_a_producer() -> None:
    head = (SKILL / "SKILL.md").read_text("utf-8").split("---")[1]
    description = yaml.safe_load(head)["description"]
    assert "publishes" in description
    assert "git tag" in description


def _ci_steps() -> list[dict]:
    blocks = [b for b in _fences(PRODUCER, "yaml") if "sdk_tag.py check" in b]
    assert len(blocks) == 1, "producer.md shows the CI check once"
    return yaml.safe_load(blocks[0])


def test_the_ci_check_has_full_history() -> None:
    checkout = _ci_steps()[0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0


@pytest.mark.parametrize(
    ("pr_base", "push_base", "checked"),
    [
        ("a" * 40, "", "a" * 40),
        ("", "b" * 40, "b" * 40),
        ("", "0" * 40, None),
        ("", "", None),
    ],
    ids=["pull request", "push", "a new branch", "no base"],
)
def test_the_ci_check_reads_the_base(
    tmp_path: Path, pr_base: str, push_base: str, checked: str | None
) -> None:
    """The PR that bumps the version has to stay green, so never this run's head."""
    step = _ci_steps()[-1]
    assert step["env"]["PR_BASE"] == "${{ github.event.pull_request.base.sha }}"
    assert step["env"]["PUSH_BASE"] == "${{ github.event.before }}"
    stub = tmp_path / "python3"
    stub.write_text('#!/bin/sh\necho "ran $*"\n')
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    path = f"{tmp_path}{os.pathsep}{os.environ['PATH']}"
    env = {"PATH": path, "PR_BASE": pr_base, "PUSH_BASE": push_base}
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", step["run"]],
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    ran = f"ran scripts/sdk_tag.py check {checked}" if checked else None
    assert (ran in result.stdout) if ran else ("ran " not in result.stdout)


def test_the_ci_check_skips_a_push_to_a_feature_branch() -> None:
    """CR 6018: there `event.before` can hold the bump already, so its PR goes red."""
    condition = " ".join(_ci_steps()[-1]["if"].split())
    pushed = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert condition == f"github.event_name == 'pull_request' || ({pushed})"


def test_the_snapshot_and_its_test_share_one_renderer() -> None:
    dump = [b for b in _fences(PRODUCER, "python") if "def render()" in b]
    assert len(dump) == 1
    assert "json.dumps(app.openapi(), indent=2)" in dump[0]
    assert any("== render()" in b for b in _fences(PRODUCER, "python"))


GENERATES = [
    SKILL / "assets" / "check_client_drift.py",
    SKILL / "references" / "layouts.md",
]


@pytest.mark.parametrize("path", GENERATES, ids=lambda p: p.name)
def test_a_generator_warning_is_a_failure(path: Path) -> None:
    """On a route it can't model the generator warns, drops it and exits 0."""
    text = path.read_text("utf-8")
    commands = len(re.findall(r'openapi-python-client(?: |",\s*")generate\b', text))
    assert commands, f"{path.name} runs the generator"
    assert len(re.findall(r"--fail-on-warning(?=[\s\"\\])", text)) >= commands


def test_no_other_file_runs_the_generator() -> None:
    """A new command elsewhere has to join GENERATES."""
    found = {
        path
        for path in SKILL.rglob("*")
        if path.suffix in {".md", ".py", ".sh"}
        and re.search(r"uv run openapi-python-client generate", path.read_text("utf-8"))
    }
    assert found <= set(GENERATES)


def test_a_tag_install_keeps_no_sidecar() -> None:
    text = _squeezed(INSTALL)
    assert "`uv.lock` is the provenance record" in text
    assert "tag = " in text


def test_the_ship_flow_and_the_contract_check_name_the_tag() -> None:
    stack = SKILLS / "shipping-work" / "references" / "stack-fastapi.md"
    rows = [
        r for r in stack.read_text("utf-8").splitlines() if "Client release tag" in r
    ]
    assert len(rows) == 1
    assert "sdk_tag.py tag" in rows[0]
    fitness = SKILLS / "enforcing-architecture" / "references" / "fitness-functions.md"
    assert "vendoring-openapi-client/references/producer.md" in fitness.read_text(
        "utf-8"
    )


def test_the_host_check_does_not_exit_on_a_github_failure() -> None:
    """CR 6021: `fetch_live` ends the process, which would hide a drift it found."""
    text = PRODUCER.read_text("utf-8")
    host = " ".join(text[text.index("### Alternative: a daily check") :].split())
    assert "return instead of exiting" in host


def test_a_vendored_client_is_not_replaced_unasked() -> None:
    """CR 6023: someone who asked for a refresh didn't ask for another client."""
    text = _squeezed(SKILL / "SKILL.md")
    section = text[text.index("## Which side is this repo on?") :]
    section = section[: section.index("## Mode detection")]
    assert "already vendored here, offer the switch" in section


def test_the_scaffold_points_a_publishing_service_here() -> None:
    """#877: init-project-fastapi named this skill for a consumer only."""
    scaffold = SKILLS / "init-project-fastapi" / "SKILL.md"
    assert "](../vendoring-openapi-client/references/producer.md)" in (
        scaffold.read_text("utf-8")
    )
