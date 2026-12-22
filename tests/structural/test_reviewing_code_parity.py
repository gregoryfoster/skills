"""Parity: the folded gather-context.sh against each variant it replaces (#536).

The plan's harness (docs/plans/2026-12-16-reviewing-code-fold.md, "Fixture
repos"), in the shape of #537's `test_gate_parity.py`. For every fixture, run
the variant the cohort links for that shape (old) and the folded script
(new) over the same repo with the same fake tools, then compare:

- the sections each prints (`=== X ===` and the lines under it), and
- the tool calls each makes (ruff, an import, pytest, composer, php).

Every difference must be one listed in DECIDED, with the decision that made
it; a difference not listed fails, and so does a listed one that no longer
happens, so the table cannot outlive what it records. The resolver's own
`uv run --no-project python -c …` is an implementation detail of the import
check, not a check, and is left out of the call comparison.

Deleted with the variants in release 2.

No API calls.
"""

from __future__ import annotations

import pytest

from tests.structural.reviewing_code_fixtures import (
    FOLDED,
    make_repo,
    run,
    sections,
)
from tests.utils.skill_loader import SKILLS_DIR

# The baseline before the fold rewrote it in place (tests/fixtures/
# reviewing-code-fold/README.md): the old side for a repo with no stack.
FROZEN_BASELINE = (
    SKILLS_DIR.parent
    / "tests"
    / "fixtures"
    / "reviewing-code-fold"
    / "baseline-gather-context.sh"
)

OLD = {
    "fastapi": "reviewing-code-python-fastapi",
    "click": "reviewing-code-python-click",
    "php": "reviewing-code-php",
    "uv-service": "reviewing-code-python-fastapi",
    "uv-workspace": "reviewing-code-python-fastapi",
    "fastapi-pip": "reviewing-code-python-fastapi",
    "npm-alongside": "reviewing-code-python-fastapi",
    "none": "reviewing-code",
}

STACK = "the Stack section is new in every repo: it names what to load (plan, Approach)"
BRANCH = "the fold prints the Python variants' Branch section everywhere (plan, expected differences)"
IMPORT = (
    "every uv repo gets the import check, filtered as the gate filters it (#537 row 7)"
)
SHELL = "every review runs scripts/shellcheck.sh or says there is none (#477)"
NO_PYTEST = "no full suite at review time (decision 2)"

# fixture -> {("section+" | "section-" | "section~" | "call+" | "call-", name): why}
DECIDED: dict[str, dict[tuple[str, str], str]] = {
    "fastapi": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section+", "import check (informational)"): IMPORT,
    },
    "click": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section-", "pytest (informational)"): NO_PYTEST,
        ("call-", "uv run pytest tests/"): NO_PYTEST,
    },
    "php": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section+", "Branch"): BRANCH,
    },
    "uv-service": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section+", "import check (informational)"): IMPORT,
        ("call+", "uv run python -c import worker"): IMPORT,
    },
    "fastapi-pip": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section-", "ruff check (informational)"): (
            "uv runs only where uv manages the project (#537 row 1b): the "
            "variant ran `uv run ruff` in a repo uv does not own (CR 4716)"
        ),
        ("call-", "uv run ruff check ."): "the same (CR 4716)",
    },
    "uv-workspace": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section+", "import check (informational)"): IMPORT,
    },
    "npm-alongside": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section+", "import check (informational)"): IMPORT,
    },
    "none": {
        ("section+", "Stack"): STACK,
        ("section+", "shellcheck (informational)"): SHELL,
        ("section+", "Branch"): BRANCH,
    },
}


def _checks(calls: list[str]) -> list[str]:
    return [c for c in calls if "--no-project" not in c]


def _differences(old_out, old_calls, new_out, new_calls) -> set[tuple[str, str]]:
    old_s, new_s = sections(old_out), sections(new_out)
    diff: set[tuple[str, str]] = set()
    for name in old_s.keys() - new_s.keys():
        diff.add(("section-", name))
    for name in new_s.keys() - old_s.keys():
        diff.add(("section+", name))
    for name in old_s.keys() & new_s.keys():
        if old_s[name] != new_s[name]:
            diff.add(("section~", name))
    old_c, new_c = _checks(old_calls), _checks(new_calls)
    for c in set(old_c) - set(new_c):
        diff.add(("call-", c))
    for c in set(new_c) - set(old_c):
        diff.add(("call+", c))
    return diff


@pytest.mark.parametrize("shape", sorted(OLD))
def test_every_difference_is_decided(tmp_path, shape):
    repo = make_repo(tmp_path, shape)
    old_script = (
        FROZEN_BASELINE
        if OLD[shape] == "reviewing-code"
        else SKILLS_DIR / OLD[shape] / "scripts" / "gather-context.sh"
    )
    old, old_calls = run(old_script, repo, tmp_path, tag="old")
    new, new_calls = run(FOLDED, repo, tmp_path, tag="new")
    assert old.returncode == 0, old.stdout + old.stderr
    assert new.returncode == 0, new.stdout + new.stderr
    found = _differences(old.stdout, old_calls, new.stdout, new_calls)
    decided = set(DECIDED[shape])
    assert found - decided == set(), (
        f"{shape}: undecided differences from {OLD[shape]}: "
        f"{sorted(found - decided)}\n--- old\n{old.stdout}\n--- new\n{new.stdout}"
    )
    assert decided - found == set(), (
        f"{shape}: DECIDED lists differences that no longer happen: "
        f"{sorted(decided - found)}"
    )


def test_every_fixture_has_an_old_side_and_a_decision_table():
    assert set(OLD) == set(DECIDED)
    for shape, rows in DECIDED.items():
        for (kind, _), why in rows.items():
            assert kind in {"section+", "section-", "section~", "call+", "call-"}
            assert why.strip(), shape
