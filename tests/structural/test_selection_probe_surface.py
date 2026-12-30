"""The free half of the competitive-selection probe (#242).

`tests/integration/test_competitive_selection.py` spends real money asking a
live model to pick one skill from the full listing. Everything *around* that
question — the listing is complete, the two scenarios are there and well formed,
the uncovered stack is genuinely uncovered, the parser scores a hedge as a
hedge — needs no API call at all, and so belongs here, where it runs on every
commit.

This is #243's lesson applied forward. That bug survived because its only guard
lived in a suite `pyproject.toml` deselects by default; the same asymmetry would
let this probe silently stop covering a skill. #536's release 2 came close:
the scenarios were derived from the variant list, which it emptied, and a billed
suite with no scenarios passes (#809).

What this file cannot do is verify that selection *works*. That is the billed
suite's job and it is not substitutable — the whole point of #97 was that a
structurally well-formed surface can still shadow.
"""

import re

import pytest

from tests.utils.selection_probe import (
    NONE_CHOICE,
    UNCOVERED_STACK,
    parse_choice,
    scenarios,
    selection_prompt,
    skill_listing,
    unprobed_variants,
)
from tests.utils.skill_families import VARIANT_FAMILIES
from tests.utils.skill_loader import SKILLS_DIR, all_skills

_SKILLS = all_skills()
_SCENARIOS = scenarios(_SKILLS)
_LISTING = skill_listing(_SKILLS)
# The stacks reviewing-code has a reference for, from the files themselves.
# stack-service.md is about tracked systemd units, not a language or framework.
_COVERED = {
    p.stem.removeprefix("stack-")
    for p in (SKILLS_DIR / "reviewing-code" / "references").glob("stack-*.md")
} - {"service"}


class TestTheListingIsTheWholeSurface:
    """The probe's premise is that the model sees everything the runtime shows it.

    A listing missing even one skill measures a different library than the one
    that ships, and would understate competition in exactly the direction that
    hides shadowing.
    """

    @pytest.mark.parametrize("skill", _SKILLS, ids=lambda s: s.dir_name)
    def test_every_skill_contributes_name_and_description(self, skill):
        assert skill.name, f"{skill.dir_name} has no frontmatter name to list"
        assert skill.description, f"{skill.dir_name} has no description to list"
        assert f"- name: {skill.name}\n" in _LISTING, (
            f"{skill.dir_name} is missing from the selection listing"
        )
        assert skill.description in _LISTING, (
            f"{skill.dir_name}'s description is missing from the selection listing"
        )

    def test_the_listing_has_one_entry_per_skill(self):
        assert _LISTING.count("- name: ") == len(_SKILLS)

    def test_no_two_skills_share_a_description(self):
        """Identical descriptions are unresolvable by any selection layer.

        `test_variant_families.py` forbids a variant copying its baseline's
        description; this states the same requirement as a property of the
        surface itself, across all skills.
        """
        seen: dict[str, str] = {}
        for skill in _SKILLS:
            clash = seen.get(skill.description)
            assert clash is None, (
                f"{skill.dir_name} and {clash} have byte-identical descriptions — "
                "the selection surface cannot distinguish them at all."
            )
            seen[skill.description] = skill.dir_name


class TestTheMatrix:
    def test_it_is_the_two_reviewing_code_scenarios(self):
        """Fixed, not derived, so it cannot empty itself (#809)."""
        assert [(s.id, s.expected, bool(s.context)) for s in _SCENARIOS] == [
            ("reviewing-code/none", "reviewing-code", False),
            (f"reviewing-code/{UNCOVERED_STACK}", "reviewing-code", True),
        ]

    def test_every_declared_variant_has_a_scenario(self):
        missing = unprobed_variants(VARIANT_FAMILIES, _SCENARIOS)
        assert not missing, (
            f"no competitive-selection scenario expects {missing}. Add one to "
            "`scenarios()` in tests/utils/selection_probe.py, with a sentence "
            "describing the evidence a session would see for that stack."
        )

    def test_a_variant_without_a_scenario_is_reported(self):
        """The check above, on a made-up family: none is declared today."""
        families = [("reviewing-code", "reviewing-code-go", "Go")]
        assert unprobed_variants(families, _SCENARIOS) == ["reviewing-code-go"]

    def test_the_uncovered_stack_is_actually_uncovered(self):
        """With a reference for it, the scenario would stop testing a stack the
        skill knows nothing about."""
        assert UNCOVERED_STACK.lower() not in _COVERED, (
            f"reviewing-code now has a reference for {UNCOVERED_STACK!r}. Pick a "
            "still-uncovered stack for `UNCOVERED_STACK`."
        )

    @pytest.mark.parametrize("scenario", _SCENARIOS, ids=lambda s: s.id)
    def test_each_scenario_expects_a_skill_that_exists(self, scenario):
        assert scenario.expected in {s.dir_name for s in _SKILLS}

    @pytest.mark.parametrize("scenario", _SCENARIOS, ids=lambda s: s.id)
    def test_each_scenario_uses_a_declared_trigger(self, scenario):
        """The probe must fire the skill's real trigger, not a paraphrase."""
        baseline = next(s for s in _SKILLS if s.dir_name == scenario.family)
        declared = [
            t.strip()
            for t in baseline.skill_metadata.get("triggers", "").split(",")
            if t.strip()
        ]
        assert scenario.trigger in declared, (
            f"{scenario.id} fires {scenario.trigger!r}, which {scenario.family} does "
            f"not declare. Declared: {declared}"
        )

    def test_scenario_ids_are_unique(self):
        ids = [s.id for s in _SCENARIOS]
        assert len(ids) == len(set(ids)), f"duplicate scenario ids in {ids}"


class TestTheContextsDoNotGiveTheAnswerAway:
    """A context that names its own answer measures string matching, not selection."""

    @pytest.mark.parametrize(
        "scenario", [s for s in _SCENARIOS if s.context], ids=lambda s: s.id
    )
    def test_context_never_names_the_expected_skill(self, scenario):
        assert scenario.expected not in scenario.context, (
            f"{scenario.id}'s stack context names {scenario.expected} outright. "
            "Describe the repository's artifacts and let the model infer."
        )

    def test_the_uncovered_context_names_no_covered_stack(self):
        """Evidence of a covered stack would make this the easy case."""
        [scenario] = [s for s in _SCENARIOS if s.stack == UNCOVERED_STACK]
        words = set(re.findall(r"[a-z]+", scenario.context.lower()))
        leaked = sorted(_COVERED & words)
        assert not leaked, f"{scenario.id}'s context mentions {leaked}"


class TestThePromptIsWellFormed:
    @pytest.mark.parametrize("scenario", _SCENARIOS, ids=lambda s: s.id)
    def test_prompt_carries_listing_request_and_none_option(self, scenario):
        prompt = selection_prompt(scenario, _LISTING)
        assert _LISTING in prompt
        assert f'User request: "{scenario.trigger}"' in prompt
        assert NONE_CHOICE in prompt, (
            "the prompt must offer NONE, or a model with no good answer is forced "
            "to guess and the probe cannot see the #97 failure mode at all"
        )

    @pytest.mark.parametrize(
        "scenario", [s for s in _SCENARIOS if s.context], ids=lambda s: s.id
    )
    def test_prompt_carries_the_stack_context(self, scenario):
        assert scenario.context in selection_prompt(scenario, _LISTING)

    @pytest.mark.parametrize(
        "scenario", [s for s in _SCENARIOS if not s.context], ids=lambda s: s.id
    )
    def test_no_context_prompt_carries_no_stack_evidence(self, scenario):
        """The no-context arm's whole value is that it states nothing about the stack."""
        prompt = selection_prompt(scenario, _LISTING)
        listing_free = prompt.replace(_LISTING, "")
        for other in _SCENARIOS:
            if other.context:
                assert other.context not in listing_free


class TestParseChoice:
    """Strict on purpose — a lenient parser scores hedging as a clean pick."""

    @pytest.mark.parametrize(
        "response,expected",
        [
            ("reviewing-code", "reviewing-code"),
            ("reviewing-code\n", "reviewing-code"),
            ("`reviewing-code`", "reviewing-code"),
            ('"shipping-work"', "shipping-work"),
            ("**shipping-work**", "shipping-work"),
            ("reviewing-code.", "reviewing-code"),
            ("shipping-work\nBecause the project is a Go service.", "shipping-work"),
            ("NONE", NONE_CHOICE),
            ("none", NONE_CHOICE),
            ("`NONE`", NONE_CHOICE),
        ],
    )
    def test_decoration_is_stripped(self, response, expected):
        assert parse_choice(response) == expected

    @pytest.mark.parametrize(
        "response",
        [
            "Either reviewing-code or reviewing-architecture would work.",
            "I would choose reviewing-code.",
            "reviewing-code, reviewing-architecture",
        ],
    )
    def test_hedged_answers_do_not_normalise_to_a_name(self, response):
        """A sentence containing a name is not a selection.

        Scoring these as correct would let a model that cannot disambiguate
        pass by listing candidates — precisely the behaviour under test.
        """
        valid = {s.dir_name for s in _SKILLS} | {NONE_CHOICE}
        assert parse_choice(response) not in valid
