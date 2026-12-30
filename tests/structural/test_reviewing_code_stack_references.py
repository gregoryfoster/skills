"""The folded reviewing-code keeps each stack's review clauses (#536).

The fold moved the three stack variants' review prose into
`reviewing-code/references/`, word for word (decision 3). While the variants
still shipped, `test_every_variant_line_is_carried_or_decided` compared every
line; it passed for all three on `a4c2141f`, the commit before release 2 deleted
them. What stays is a pin on each clause a cohort repo's review relies on, in
the reference its stack loads. Which references load for which repo is
`test_reviewing_code_fold.py`'s.

It also pins the folded SKILL.md's own changes: one rule for tests during a
review (decision 2), the Scope detection that #549 left stale, and the Stack
section that tells the agent what to load.

No API calls.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.utils.skill_loader import SKILLS_DIR

SKILL = SKILLS_DIR / "reviewing-code"
REFS = SKILL / "references"


def _body(path: Path) -> str:
    return path.read_text().split("\n---\n", 1)[1]


def _ref(name: str) -> str:
    return (REFS / name).read_text()


# reference -> what it must keep saying. One phrase per review dimension or lint
# gate that a variant's own test pinned before the fold.
CLAUSES = {
    "stack-php.md": [
        "Bedrock conventions",
        "Sage 11 patterns",
        "$wpdb->prepare()",
        "pint --test",
    ],
    "stack-python.md": [
        "Datetime convention",
        "Pydantic v2 idioms",
        "uv run ruff check",
        "uv run ruff format --check",
    ],
    "stack-fastapi.md": [
        "TDD discipline",
        "API contract",
        "Logging convention",
        "get_logger(__name__)",
    ],
    "stack-click.md": [
        "Click command correctness",
        "ParamType testability",
        "Command registration",
        "Cross-package boundary",
    ],
}


@pytest.mark.parametrize(
    "name,clause", [(name, c) for name, cs in CLAUSES.items() for c in cs]
)
def test_the_stacks_clause_is_kept(name, clause):
    assert clause in _ref(name), f"references/{name} dropped {clause!r}"


def test_paramtype_advice_names_the_one_conversion_hook():
    """#208: Click's ParamType has no `callback`; `convert()` is the only
    conversion hook (verified against click 8.3.2). The dimension once told
    reviewers to prefer `ParamType.callback`, and so flagged conforming tests.
    A COMMAND's callback is the separate, real advice: it is what bypasses
    option parsing."""
    text = _ref("stack-click.md")
    assert "ParamType.callback" not in text
    assert "`convert()` is a ParamType's only conversion hook" in text
    assert "command.callback(" in text


def test_no_substitution_marker_ships():
    """The import target is detected, never filled in by hand."""
    for path in [SKILL / "SKILL.md", *sorted(REFS.glob("*.md"))]:
        assert "<PROJECT_PACKAGE>" not in path.read_text(), path.name


class TestDecidedReplacements:
    def test_deploy_artifacts_turns_on_the_knob(self):
        text = _ref("stack-service.md")
        assert "**Deploy artifacts**" in text
        assert "knob\tdeploy_command" in text or "`knob deploy_command`" in text
        assert "no unit runs the development checkout" in text
        assert "`OnFailure=` wiring intact" in text

    def test_logging_splits_between_service_and_fastapi(self):
        service, fastapi = _ref("stack-service.md"), _ref("stack-fastapi.md")
        assert "JOURNAL_STREAM" in service and "skills#500" in service
        assert "JOURNAL_STREAM" not in fastapi
        assert "`get_logger(__name__)` from `src.core.logging`" in fastapi

    def test_the_import_target_rule_names_the_gates_filter(self):
        text = _ref("stack-python.md")
        assert ".skills/import-targets" in text
        assert "auto-detected from `pyproject.toml`" in text
        assert "`src/<name>/`" in text


class TestFoldedSkillMd:
    @pytest.fixture(autouse=True)
    def _load(self):
        self.body = _body(SKILL / "SKILL.md")

    def test_no_full_suite_before_committing(self):
        assert "Before committing, run the test suite" not in self.body
        assert "run the tests the changes reach" in self.body

    def test_one_rule_for_tests_during_a_review(self):
        assert "**Tests during a review: targeted runs only.**" in self.body
        assert "no `-m`" in self.body

    def test_scope_detection_names_the_review_base(self):
        scope = self.body.split("## Scope detection", 1)[1].split("\n## ", 1)[0]
        assert "Uncommitted work" not in scope
        assert "merge base" in scope

    def test_the_stack_section_is_explained(self):
        assert "=== Stack ===" in self.body
        assert "`load`" in self.body

    @pytest.mark.parametrize(
        "name",
        [
            "stack-python.md",
            "stack-service.md",
            "stack-fastapi.md",
            "stack-click.md",
            "stack-php.md",
        ],
    )
    def test_every_reference_is_linked(self, name):
        assert f"](references/{name})" in self.body

    @pytest.mark.parametrize(
        "name",
        [
            "stack-python.md",
            "stack-service.md",
            "stack-fastapi.md",
            "stack-click.md",
            "stack-php.md",
        ],
    )
    def test_the_script_can_name_every_reference(self, name):
        assert (
            f"references/{name}"
            in (SKILL / "scripts" / "gather-context.sh").read_text()
        )
