"""What every declared variant owes its baseline, and the check that finds one.

A variant is made by copying its baseline, so it inherits the baseline's
`description`, and the runtime selects on `name` + `description` alone. The
rules (docs/CONVENTIONS.md, "Variant selection surface"):

- its description differs from the baseline's, and claims no fallback role;
- its `compatibility` names its stack;
- its triggers and its Iron Law's first line equal the baseline's;
- the baseline says it is the fallback, naming the family. Without that, a Go
  project got no skill at all 8 times out of 8 on a small model (#240, #97).

No variant is declared since #536's release 2, so a test parametrized over
`VARIANT_FAMILIES` would be skipped as an empty parameter set and say nothing.
The rules are one function instead. It runs over the declared list, which binds
the next variant on the commit that declares it, and over made-up skills, which
show that each rule still fails when it is broken.

No API calls.
"""

import re
from types import SimpleNamespace

import pytest

from tests.utils.skill_families import (
    BASELINES,
    DETECTOR_BASELINES,
    FOLDED_SKILLS,
    VARIANT_FAMILIES,
    infer_variant_candidates,
    undeclared_variant_candidates,
)
from tests.utils.skill_loader import SKILLS_DIR, load_skill

# Meaning-bearing phrases rather than one exact sentence, so the clause can be
# reworded, and still fails if the idea is dropped.
FALLBACK_MARKERS = ("last resort", "no dedicated")


def _iron_law_first_line(body: str) -> str:
    m = re.search(r"## The Iron Law\s*\n+```\s*\n(.+?)\n", body)
    return m.group(1) if m else ""


def _triggers(skill) -> str:
    return (skill.skill_metadata.get("triggers") or "").strip()


def _claims_fallback(skill) -> bool:
    return any(m in skill.description.lower() for m in FALLBACK_MARKERS)


def family_problems(base, variant, stack: str) -> set[str]:
    """The rules `variant` or its baseline breaks, by name. Empty when none."""
    law = _iron_law_first_line(base.body)
    broken = {
        "description-is-the-baselines": variant.description == base.description,
        "variant-claims-the-fallback": _claims_fallback(variant),
        "compatibility-omits-the-stack": (
            stack.lower() not in variant.compatibility.lower()
        ),
        "triggers-differ": not _triggers(base) or _triggers(variant) != _triggers(base),
        "iron-law-differs": not law or _iron_law_first_line(variant.body) != law,
        "baseline-claims-no-fallback": not _claims_fallback(base),
        "fallback-omits-the-family": f"{base.name}-" not in base.description,
    }
    return {name for name, is_broken in broken.items() if is_broken}


def test_every_declared_family_keeps_the_rules():
    problems = {
        variant: found
        for base, variant, stack in VARIANT_FAMILIES
        if (
            found := family_problems(
                load_skill(SKILLS_DIR / base), load_skill(SKILLS_DIR / variant), stack
            )
        )
    }
    assert not problems, (
        f"declared variants that break a family rule: {problems}. See this "
        'file\'s docstring, and docs/CONVENTIONS.md, "Variant selection surface".'
    )


_BODY = "## The Iron Law\n\n```\nNO X WITHOUT Y\n```\n"


def _skill(**changes) -> SimpleNamespace:
    fields = {
        "name": "doing-x-go",
        "description": "Does x for Go projects.",
        "compatibility": "Requires Go.",
        "skill_metadata": {"triggers": "do x, x it"},
        "body": _BODY,
    }
    return SimpleNamespace(**{**fields, **changes})


def _baseline(**changes) -> SimpleNamespace:
    fields = {
        "name": "doing-x",
        "description": "Does x. The fallback of last resort: use it for any "
        "stack with no dedicated doing-x-* variant.",
        "compatibility": "",
    }
    return _skill(**{**fields, **changes})


class TestTheRulesFireOnAMadeUpFamily:
    def test_a_good_pair_breaks_none(self):
        assert family_problems(_baseline(), _skill(), "Go") == set()

    @pytest.mark.parametrize(
        "changes,rule",
        [
            (
                {"description": "Does x for Go; no dedicated skill beats it."},
                "variant-claims-the-fallback",
            ),
            ({"compatibility": "Requires git."}, "compatibility-omits-the-stack"),
            ({"skill_metadata": {"triggers": "do x"}}, "triggers-differ"),
            ({"skill_metadata": {}}, "triggers-differ"),
            ({"body": _BODY.replace("Y", "Z")}, "iron-law-differs"),
            ({"body": ""}, "iron-law-differs"),
        ],
    )
    def test_a_broken_variant_is_named(self, changes, rule):
        assert family_problems(_baseline(), _skill(**changes), "Go") == {rule}

    def test_a_copied_description_is_named(self):
        base = _baseline()
        found = family_problems(base, _skill(description=base.description), "Go")
        assert "description-is-the-baselines" in found

    @pytest.mark.parametrize(
        "description,rules",
        [
            ("Does x.", {"baseline-claims-no-fallback", "fallback-omits-the-family"}),
            ("Does x. The last resort.", {"fallback-omits-the-family"}),
        ],
    )
    def test_a_baseline_without_the_clause_is_named(self, description, rules):
        base = _baseline(description=description)
        assert family_problems(base, _skill(), "Go") == rules

    def test_a_baseline_with_no_law_or_triggers_is_no_match(self):
        """Two empty values are equal, and prove nothing."""
        base = _baseline(body="", skill_metadata={})
        variant = _skill(body="", skill_metadata={})
        assert family_problems(base, variant, "Go") == {
            "iron-law-differs",
            "triggers-differ",
        }


class TestTheDetectorOutlivesTheVariants:
    """#536: with no family declared, `BASELINES` is empty, and a detector
    that read it alone reported nothing for a new `reviewing-code-go`."""

    def test_every_folded_skill_ships_and_is_watched(self):
        for name in FOLDED_SKILLS:
            assert (SKILLS_DIR / name / "SKILL.md").is_file(), name
            assert name in DETECTOR_BASELINES
            assert name not in BASELINES, f"{name} has variants again: not folded"

    @pytest.mark.parametrize("folded", FOLDED_SKILLS)
    def test_a_new_stack_variant_is_reported(self, folded):
        """By the detector as `test_naming.py` calls it, with no argument but
        the names."""
        name = f"{folded}-go"
        assert infer_variant_candidates([folded, name]) == [(name, folded)]

    def test_a_directory_on_disk_is_reported(self, tmp_path, monkeypatch):
        """End to end: a made-up `reviewing-code-go` directory beside the real
        name, read the way the library is read."""
        for name in ("reviewing-code", "reviewing-code-go"):
            (tmp_path / name).mkdir()
            (tmp_path / name / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: x\n---\n\n# X\n"
            )
        monkeypatch.setattr("tests.utils.skill_loader.SKILLS_DIR", tmp_path)
        assert undeclared_variant_candidates() == [
            ("reviewing-code-go", "reviewing-code")
        ]
