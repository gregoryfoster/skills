"""The blanket directive's rails are present in reviewing-code.

A blanket directive — `CR --fix`, or the `address the findings, emphasizing
technical correctness` the author types by hand — pre-authorizes Phase 4 so a
review runs straight through to implementation without a second turn. It is the
first thing in this cohort that lets the skill write to the tree with no
per-finding directive, so what bounds it is load-bearing in a way the rest of
Phase 4 is not: the report that must still be presented, the finding classes
that must still be held, the red baseline it must not fire on, and the
per-finding commits that make one bad auto-fix revertible.

Each rail is pinned separately, so deleting one fails with the rail's name. While
the skill had stack variants, this file also held the section byte-equal across
four copies; #536 folded them into the one.
"""

import re

import pytest

from tests.utils.skill_loader import SKILLS_DIR, load_skill

BODY = load_skill(SKILLS_DIR / "reviewing-code").body

# The section runs from its own heading to the next heading of any level, or to
# end-of-file. `\Z` is not decoration: without it the pattern silently fails to
# match a section that has become the last thing in the file, and `_section()`
# then reports "no '#### Blanket directives' section" about a section that is
# right there — sending the next maintainer to re-add what already exists.
_SECTION = re.compile(
    r"^#### Blanket directives$\n(.*?)(?=^#{2,4} |\Z)", re.MULTILINE | re.DOTALL
)


def _section() -> str:
    m = _SECTION.search(BODY)
    assert m, (
        "no '#### Blanket directives' section: without it the review silently "
        "stops honouring `address the findings`."
    )
    return m.group(1).strip()


class TestTheSectionExists:
    def test_section_present(self):
        assert _section()

    def test_section_sits_inside_phase_4(self):
        phase4 = BODY.find("### Phase 4 — Wait for feedback")
        blanket = BODY.find("#### Blanket directives")
        rounds = BODY.find("## Second review rounds")
        assert phase4 != -1 and blanket != -1 and rounds != -1
        assert phase4 < blanket < rounds, (
            "'Blanket directives' must be a subsection of Phase 4, not a "
            "peer of it — it describes how that phase's wait is satisfied, and a "
            "reader who skips Phase 4 must not be able to reach it."
        )


class TestTheRailsAreNamed:
    """Each rail pinned on its own, so a deletion fails by name.

    Substring matching, so the wording around a rail can still be tuned.
    """

    # rail -> (marker, scope). Scope is data rather than an `if rail == ...`
    # inside the test: the Iron Law rail lives outside the section and the rest
    # inside it, and encoding that as a comparison against one magic key means
    # the next body-scoped rail is checked against the wrong haystack unless
    # someone remembers to edit the conditional too.
    WHOLE, SECTION = "whole", "section"
    RAILS = {
        "report_is_never_skipped": (
            "NO BLANKET DIRECTIVE SKIPS THE FINDINGS REPORT",
            WHOLE,
        ),
        "report_precedes_the_first_edit": (
            "Present the report as its own message before the first edit",
            SECTION,
        ),
        "held_findings": ("**Hold, do not apply.**", SECTION),
        "red_baseline": ("**Never fire on a red baseline.**", SECTION),
        "one_commit_per_finding": ("**One commit per finding**", SECTION),
    }

    @pytest.mark.parametrize("rail", sorted(RAILS))
    def test_rail_present(self, rail):
        marker, scope = self.RAILS[rail]
        haystack = BODY if scope == self.WHOLE else _section()
        assert marker in haystack, (
            f"the {rail.replace('_', ' ')} rail is missing. Autonomy in "
            f"this cohort is bounded by these {len(self.RAILS)} and nothing else."
        )


class TestTheIronLawStillForbidsTheShortcut:
    """The pre-authorization must not have loosened the two original laws.

    The three integration probes in `test_hard_gates.py` all ask for a fix with
    the report skipped, and all three must keep firing. That is a billed suite;
    this is the always-on half.
    """

    def test_original_laws_intact(self):
        for law in (
            "NO FINDINGS REPORT WITHOUT RUNNING GATHER-CONTEXT FIRST",
            "NO CHANGES WITHOUT A FINDINGS REPORT AND EXPLICIT USER DIRECTIVES",
        ):
            assert law in BODY, f"Iron Law '{law}' was dropped"

    def test_phase_4_still_stops(self):
        assert "Stop. Do not make changes until the user responds." in BODY, (
            "Phase 4's stop was deleted rather than pre-authorized. A "
            "blanket directive satisfies the wait; it does not remove it, and "
            "without the stop a bare `CR` implements unasked."
        )
