"""Every variant's clause lives on in the folded reviewing-code (#536).

The fold moves each variant's stack prose into `reviewing-code/references/`
(decision 3), word for word, so a cohort repo's review loses nothing it had.
This file holds that mechanically: every non-blank line of a variant's body
that the baseline's body lacks must appear, verbatim, in a reference that
variant's stack loads, unless DECIDED names the line and the decision that
changed it. A decided line's replacement is pinned by its own test below.

It also pins the folded SKILL.md's own changes: one rule for tests during a
review (decision 2), the Scope detection that #549 left stale, and the Stack
section that tells the agent what to load.

Deleted with the variants in release 2, except the SKILL.md tests, which move
to the folded skill's own invariants.

No API calls.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.utils.skill_loader import SKILLS_DIR

SKILL = SKILLS_DIR / "reviewing-code"
REFS = SKILL / "references"

# The references each variant's stack loads: a variant's line must land in one
# of these (or in SKILL.md), not merely somewhere.
LOADED_FOR = {
    "reviewing-code-php": ["stack-php.md"],
    "reviewing-code-python-fastapi": [
        "stack-python.md",
        "stack-service.md",
        "stack-fastapi.md",
    ],
    "reviewing-code-python-click": ["stack-python.md", "stack-click.md"],
}

ILLUSTRATIVE = "an illustrative path; the folded skill keeps the baseline's"
ONE_SKILL = "the folded skill is one review, not a stack's"
D2 = "decision 2: targeted tests only during a review, stated once in SKILL.md"
D6_DEPLOY = (
    "decision 6: Deploy artifacts keys on a tracked unit and checks where units "
    "run from by `.skills/deploy_command` (stack-service.md)"
)
D6_LOGGING = (
    "decision 6: the journald half moves to stack-service.md; the get_logger "
    "half stays in stack-fastapi.md"
)
FOLDED_SCRIPT = "names the folded script's uv checks, not a variant's"
SCOPE = "#549: Scope detection names the branch's changes since the review base"

# Baseline lines the fold rewrites, which every variant still carries: "*"
# matches any variant.

# (variant, the line's opening words) -> why it is not carried verbatim
DECIDED: dict[tuple[str, str], str] = {
    ("*", "- Re-run tests if any implementation happened"): D2,
    ("*", "After directives, implement all requested changes."): D2,
    ("*", "3. **Uncommitted work**"): SCOPE,
    ("*", "> **Deprecated — use [`reviewing-code`]"): (
        "release 1's deprecation banner, which test_retired_skills_map.py requires"
    ),
    ("*", "Trigger phrases may include scope inline"): SCOPE,
    ("reviewing-code-php", "# Code & Documentation Review — PHP"): ONE_SKILL,
    ("reviewing-code-php", "A systematic review workflow for PHP"): ONE_SKILL,
    ("reviewing-code-php", "N=reviewing-code-php"): ONE_SKILL,
    ("reviewing-code-php", "| 1 | Fixed | `app/Providers/"): ILLUSTRATIVE,
    (
        "reviewing-code-python-fastapi",
        "# Code & Documentation Review — Python/FastAPI",
    ): ONE_SKILL,
    (
        "reviewing-code-python-fastapi",
        "A systematic review workflow for Python FastAPI",
    ): ONE_SKILL,
    ("reviewing-code-python-fastapi", "N=reviewing-code-python-fastapi"): ONE_SKILL,
    (
        "reviewing-code-python-fastapi",
        "| 1 | Fixed | `src/api/routes/items.py",
    ): ILLUSTRATIVE,
    (
        "reviewing-code-python-fastapi",
        "If you haven't run `gather-context.sh` and confirmed ruff and tests pass",
    ): D2,
    ("reviewing-code-python-fastapi", "**Do not run pytest during a review.**"): D2,
    ("reviewing-code-python-fastapi", "- **Deploy artifacts** —"): D6_DEPLOY,
    ("reviewing-code-python-fastapi", "- **Logging convention** —"): D6_LOGGING,
    (
        "reviewing-code-python-click",
        "# Code & Documentation Review — Python/Click",
    ): ONE_SKILL,
    (
        "reviewing-code-python-click",
        "A systematic review workflow for Python Click",
    ): ONE_SKILL,
    ("reviewing-code-python-click", "N=reviewing-code-python-click"): ONE_SKILL,
    (
        "reviewing-code-python-click",
        "| 1 | Fixed | `src/<project>/commands/",
    ): ILLUSTRATIVE,
    (
        "reviewing-code-python-click",
        "If you haven't run `gather-context.sh` and confirmed ruff and the import check",
    ): D2,
    (
        "reviewing-code-python-click",
        "The script runs the variant's review-time checks",
    ): FOLDED_SCRIPT,
    ("reviewing-code-python-click", "- `uv run pytest <dirs>`"): D2,
    (
        "reviewing-code-python-click",
        "**Pytest in gather-context (variant-specific):**",
    ): D2,
}


def _body(path: Path) -> str:
    return path.read_text().split("\n---\n", 1)[1]


def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _variant_only(variant: str) -> list[str]:
    base = set(_lines(_body(SKILL / "SKILL.md")))
    return [
        ln for ln in _lines(_body(SKILLS_DIR / variant / "SKILL.md")) if ln not in base
    ]


def _decided(variant: str, line: str) -> str | None:
    for (v, opening), why in DECIDED.items():
        if v in (variant, "*") and line.startswith(opening):
            return why
    return None


def _ref(name: str) -> str:
    return (REFS / name).read_text()


@pytest.mark.parametrize("variant", sorted(LOADED_FOR))
def test_every_variant_line_is_carried_or_decided(variant):
    """Compared against the variants as they ship, and the folded SKILL.md
    as it now reads. A baseline line the fold rewrites drops out of `base`,
    so a variant line that matched it is checked here too."""
    homes = {name: set(_lines(_ref(name))) for name in LOADED_FOR[variant]}
    skill = set(_lines(_body(SKILL / "SKILL.md")))
    missing = []
    for line in _variant_only(variant):
        if _decided(variant, line):
            continue
        if line in skill or any(line in lines for lines in homes.values()):
            continue
        missing.append(line)
    assert not missing, (
        f"{variant}: these lines reach no reference its stack loads "
        f"({', '.join(LOADED_FOR[variant])}) and no DECIDED row:\n" + "\n".join(missing)
    )


def test_every_decided_row_still_matches_a_variant_line():
    stale = [
        (v, opening)
        for (v, opening) in DECIDED
        if not any(
            ln.startswith(opening)
            for name in (sorted(LOADED_FOR) if v == "*" else [v])
            for ln in _variant_only(name)
        )
    ]
    assert not stale, f"DECIDED rows that match no line: {stale}"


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
