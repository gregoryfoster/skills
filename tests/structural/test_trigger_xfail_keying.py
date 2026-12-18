"""Structural pin on how test_trigger_routing keys its context-dependent xfails.

`tests/integration/test_trigger_routing.py` attaches a non-strict xfail to
trigger phrases too context-dependent to activate a skill in isolation. The
integration suite that consumes those marks is opt-in — it needs a live API
key and costs money — so nothing in the free, always-on gate noticed when the
keying went wrong (#243): the set was keyed on the exact skill directory name,
so `shipping-work/close GH` was excused while the three `shipping-work-*`
variants, which are *required* to declare byte-identical triggers
(TestVariantFamilyConsistency::test_triggers_match_baseline), were not. Six
parametrized cases failed for a reason that had already been accepted as
not-a-defect.

These tests inspect the collected marks without calling the API, so the
keying contract is checked on every commit. Two failure modes are pinned, and
they pull in opposite directions:

- under-application: a variant does not inherit its baseline's xfail;
- over-application: an unrelated skill inherits an xfail it never earned,
  which is what keying on the bare trigger phrase would have produced —
  it would silently excuse a future skill declaring a trigger like "AR".

Since #813 the live set is empty: Haiku 5.5 routes every former entry. The
keying tests run against a fixture entry instead, so the contract holds for
the next entry, and one test pins the live set's emptiness.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.utils.skill_families import (
    infer_variant_candidates,
    skill_family,
    undeclared_variant_candidates,
)


def _candidates_for(names, baselines=None, declared=None):
    """Run the detector's pure core over hypothetical names.

    `declared` defaults to empty rather than to the real declaration: these
    cases ask what the *inference* does with a name, so a name that happens to
    be declared today (`reviewing-code-python-click`) must not be skipped.
    """
    return infer_variant_candidates(
        names, baselines=baselines, declared={} if declared is None else declared
    )


_REPO_ROOT = Path(__file__).resolve().parents[2]
_ROUTING_PATH = _REPO_ROOT / "tests" / "integration" / "test_trigger_routing.py"


def _load_routing_module():
    """Import the integration module by path.

    `tests/integration/` is not a package (no `__init__.py`), so a normal
    `import tests.integration...` does not resolve. Loading by file path keeps
    that layout untouched — adding an `__init__.py` purely to satisfy this
    test would change how pytest collects the integration suite.
    """
    spec = importlib.util.spec_from_file_location(
        "_trigger_routing_under_test", _ROUTING_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def routing():
    return _load_routing_module()


@pytest.fixture(scope="module")
def marked_pairs(routing):
    """The set of (dir_name, trigger) pairs carrying an xfail mark."""
    pairs = set()
    for param in routing._skill_trigger_pairs:
        skill, trigger = param.values
        if any(m.name == "xfail" for m in param.marks):
            pairs.add((skill.dir_name, trigger))
    return pairs


@pytest.fixture(scope="module")
def declared(routing):
    """Every (dir_name, trigger) pair the skills tree actually declares."""
    return {
        (skill.dir_name, trigger)
        for skill in routing._all_skills
        for trigger in routing._triggers_from_skill(skill)
    }


def _family_members(routing, family: str) -> list[str]:
    """Skill dirs belonging to `family`: the baseline plus its `-<stack>` variants."""
    return [
        skill.dir_name
        for skill in routing._all_skills
        if skill.dir_name == family or skill.dir_name.startswith(family + "-")
    ]


class TestSkillFamilyResolution:
    """`skill_family` maps a directory name onto its baseline skill.

    Resolution is **declared-only** — it reads VARIANT_FAMILIES rather than
    inferring from the `<baseline>-<stack>` name shape (CR finding 6). The
    inference that used to do this job still exists, demoted to a detector in
    `undeclared_variant_candidates`; see TestTheDetectorCatchesStaleness.
    """

    # The examples use the reviewing-code family: #243 was found on
    # shipping-work's, which #537's release 2 folded into one skill.

    def test_a_baseline_resolves_to_itself(self):
        assert skill_family("reviewing-code") == "reviewing-code"

    @pytest.mark.parametrize(
        "variant",
        [
            "reviewing-code-php",
            "reviewing-code-python-click",
            "reviewing-code-python-fastapi",
        ],
    )
    def test_a_variant_resolves_to_its_baseline(self, variant):
        assert skill_family(variant) == "reviewing-code"

    def test_a_retired_variant_is_no_longer_a_family_member(self):
        """#537's release 2 deleted the shipping-work variants and their
        declarations, so the name no longer joins a family."""
        assert skill_family("shipping-work-php") == "shipping-work-php"

    def test_an_unrecognized_name_resolves_to_itself(self):
        assert skill_family("no-such-skill") == "no-such-skill"

    def test_a_lookalike_name_does_not_join_the_family(self):
        """`reviewing-code-orders` is not a variant just because it reads like one.

        This is the whole point of declaring membership. Under the previous
        name-inference resolver this returned `reviewing-code`, silently
        granting the family's xfails to a skill that never earned them and
        turning any real routing regression in it into a quiet pass.
        """
        assert skill_family("reviewing-code-orders") == "reviewing-code-orders"

    def test_the_routing_module_uses_the_shared_resolver(self, routing):
        """The integration module must not carry its own copy of this logic."""
        assert routing.skill_family is skill_family, (
            "test_trigger_routing should import skill_family from "
            "tests.utils.skill_families, not define its own — two encodings of "
            "one relation is what CR finding 3 removed."
        )


class TestTheDetectorCatchesStaleness:
    """Declaring membership is safe; forgetting to declare it must be loud.

    An explicit list alone would reintroduce exactly the staleness #243 was
    about. `undeclared_variant_candidates` keeps the name inference as a
    detector so an undeclared lookalike fails `test_naming.py` by name.
    """

    def test_the_tree_is_currently_fully_declared(self):
        assert undeclared_variant_candidates() == []

    def test_a_hyphen_boundary_is_required(self):
        """`reviewing-codex` must not be reported as an undeclared variant.

        Without the boundary a plain `startswith` flags any skill whose name
        merely begins with a baseline's.
        """
        assert not [name for name, _ in _candidates_for(["reviewing-codex"])], (
            "a hyphen boundary is required before a name counts as a candidate"
        )

    def test_a_lookalike_is_reported_as_undeclared(self):
        assert _candidates_for(["reviewing-code-orders"]) == [
            ("reviewing-code-orders", "reviewing-code")
        ]

    def test_the_longest_matching_baseline_wins(self):
        """With nested baselines the more specific family is the right one."""
        assert _candidates_for(
            ["reviewing-code-python-click"],
            baselines=["reviewing-code", "reviewing-code-python"],
        ) == [("reviewing-code-python-click", "reviewing-code-python")]


# A fixture entry for the keying tests (#813). The live set is empty since
# Haiku 5.5 routes all eight former entries, so a test reading it would pass
# on nothing. reviewing-code is the family that still declares variants, so
# its `CR` exercises both directions of the family key.
_FIXTURE_ENTRY = ("reviewing-code", "CR")


def _marked_under(routing, monkeypatch, entries) -> set[tuple[str, str]]:
    """The (dir_name, trigger) pairs `_trigger_param` marks under `entries`."""
    monkeypatch.setattr(routing, "_CONTEXT_DEPENDENT_TRIGGERS", set(entries))
    return {
        (skill.dir_name, trigger)
        for skill in routing._all_skills
        for trigger in routing._triggers_from_skill(skill)
        if any(m.name == "xfail" for m in routing._trigger_param(skill, trigger).marks)
    }


class TestContextDependentTriggerKeying:
    def test_the_live_set_marks_no_pair(self, routing, marked_pairs):
        """#813: every declared trigger can fail the routing check.

        Since #807 moved it to Haiku 5.5, all eight former entries xpass, and
        a non-strict xfail is quiet either way, so a regression on them could
        not fail. An entry comes back only with a billed run's evidence that
        its pair fails; update this test with it.
        """
        assert routing._CONTEXT_DEPENDENT_TRIGGERS == set()
        assert marked_pairs == set()

    def test_the_set_is_keyed_on_a_family_not_a_directory(self, routing):
        """Every entry names a real baseline skill declaring that trigger.

        A stale entry — a renamed skill, a trigger phrase that has since been
        reworded — is an xfail nobody will ever collect, and it hides the fact
        that the real pair is now failing unexcused. It vets the live set, so
        it holds for any future entry.
        """
        declared_by = {
            skill.dir_name: set(routing._triggers_from_skill(skill))
            for skill in routing._all_skills
        }
        for family, trigger in routing._CONTEXT_DEPENDENT_TRIGGERS | {_FIXTURE_ENTRY}:
            assert family in declared_by, (
                f"_CONTEXT_DEPENDENT_TRIGGERS names skill family {family!r}, "
                "which is not a skill directory"
            )
            assert trigger in declared_by[family], (
                f"{family} no longer declares the trigger {trigger!r} — "
                "remove or update the _CONTEXT_DEPENDENT_TRIGGERS entry"
            )

    def test_every_family_member_inherits_the_xfail(
        self, routing, monkeypatch, declared
    ):
        """The #243 regression: variants must inherit their baseline's xfail.

        Variant triggers are required to equal the baseline's byte for byte,
        so a trigger that is too ambiguous for the baseline is exactly as
        ambiguous for every variant.
        """
        marked = _marked_under(routing, monkeypatch, {_FIXTURE_ENTRY})
        family, trigger = _FIXTURE_ENTRY
        members = _family_members(routing, family)
        assert len(members) > 1, f"{family} declares no variant to inherit"
        missing = {
            (member, trigger)
            for member in members
            if (member, trigger) in declared and (member, trigger) not in marked
        }
        assert not missing, (
            "these family members declare a context-dependent trigger but did "
            f"not inherit its xfail: {sorted(missing)}"
        )

    def test_no_skill_outside_a_flagged_family_is_marked(self, routing, monkeypatch):
        """Over-application guard — the reason not to key on the bare phrase.

        Keying on the trigger string alone is simpler, but it would silently
        excuse any future skill that happens to declare the phrase, turning a
        real routing regression into a quiet non-failure. A lookalike name,
        `reviewing-code-orders`, declaring `CR` stays unmarked.
        """
        marked = _marked_under(routing, monkeypatch, {_FIXTURE_ENTRY})
        family, trigger = _FIXTURE_ENTRY
        allowed = {(member, trigger) for member in _family_members(routing, family)}
        assert marked <= allowed, (
            "xfail leaked onto pairs outside the declared families: "
            f"{sorted(marked - allowed)}"
        )
        lookalike = SimpleNamespace(dir_name="reviewing-code-orders")
        assert not routing._trigger_param(lookalike, trigger).marks

    def test_other_triggers_of_a_flagged_family_stay_unmarked(
        self, routing, monkeypatch
    ):
        """The key keeps its trigger dimension.

        With the family flagged for `CR` only, its other triggers must still
        be able to fail.
        """
        marked = _marked_under(routing, monkeypatch, {_FIXTURE_ENTRY})
        assert marked, "the fixture entry marked nothing"
        for trigger in ("code review", "perform a review"):
            assert ("reviewing-code", trigger) not in marked
