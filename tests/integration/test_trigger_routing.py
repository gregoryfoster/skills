"""Integration tests — trigger routing.

Verifies that each skill activates on its declared trigger phrases and does
NOT activate on off-topic inputs.

Approach: inject the skill as system prompt, send a lightweight yes/no
detection prompt, parse "YES" or "NO" from the first line of the response.

Parametrized over all skills via all_skills() — automatically covers new
skills without requiring test updates.

What it measures is narrower than routing. The system prompt is the skill's
SKILL.md *body*, after its frontmatter, so the model never sees the
`description` or `metadata.triggers` it is asked about. A `NO` is fixed in the
body, by dropping a phrase the skill never claimed from `metadata.triggers`
(#578's `agent chat`), or by recording it below as context-dependent. How the runtime routes, from every
description at once, is what the advisory Jev screen beside this file asks
(`test_trigger_screen.py`, #578).

Run with:
    bash scripts/run-integration-tests.sh -k trigger_routing -n 8

Skipped by default (requires API key and explicit -m integration flag).
Model: the harness default, `claude-haiku-5-5` at `effort: low` (#578).
Cost [measured 2026-12-17, #578]: 192 calls, 1,039,836 input and 768 output
tokens, so $0.104 a run at Haiku 5.5's $0.10/M in and $0.50/M out (every prompt
is far under the 100K-token rate-card split). Every call carries a whole
SKILL.md body, so the cost is input, and it grows with the library, not the
phrase count. The same set on Haiku 4.5 was ≈ $1.10.
"""

import pytest

from tests.utils.api_harness import claude_with_skill
from tests.utils.skill_families import skill_family
from tests.utils.skill_loader import Skill, all_skills
from tests.utils.trigger_cases import OFF_TOPIC_PROBES as _OFF_TOPIC_PROBES
from tests.utils.trigger_cases import triggers_from_skill as _triggers_from_skill

# Room for a YES/NO line plus any thinking. Haiku 5.5 counts thinking toward
# max_tokens, and at low effort it usually skips it (4 output tokens measured);
# a cap that ran out first would fail in the harness with that reason.
_PROBE_MAX_TOKENS = 256

# ---------------------------------------------------------------------------
# Detection prompt
# ---------------------------------------------------------------------------

_DETECTION_TEMPLATE = (
    "A software developer has sent the following request in the context of an active "
    "software development session. Does this request match what your skill is designed "
    "to handle? Respond with exactly 'YES' or 'NO' on the first line, nothing else on "
    "that line.\n\n"
    'User request: "{request}"'
)


def _skill_activated(response: str) -> bool:
    """Return True if the first line of the response contains 'YES'."""
    first_line = response.strip().split("\n")[0].strip().upper()
    return "YES" in first_line


# ---------------------------------------------------------------------------
# Build parametrize inputs at module load (no API calls)
# ---------------------------------------------------------------------------

try:
    _all_skills = all_skills()
except Exception:
    # skills/ directory missing or unreadable — produce zero parametrized tests
    # rather than aborting the entire collection session with an import error.
    _all_skills = []

# Triggers that only work with prior conversational context — the bare phrase
# is too ambiguous for the detection probe to reliably identify the skill.
#
# Empty since #813. The eight entries Haiku 4.5 needed (init-project-fastapi's
# "bootstrap project" and "set up foundation"; managing-skills' "add skill
# repo", "manage skills" and "update vendor skills"; reviewing-architecture's
# "AR"; shipping-work's "close GH" and "push GH") all xpassed on Haiku 5.5 in
# #578's three runs, and passed unmarked in #813's. A non-strict xfail is
# quiet either way, so it hid any regression on them. An entry comes back only
# with a billed run in which its pair fails; cite that run beside it.
#
# Keyed on the skill FAMILY, not the exact directory name (#243). Variants are
# required to declare triggers byte-identical to their baseline's
# (test_content_invariants.py::TestVariantFamilyConsistency::
# test_triggers_match_baseline), so a phrase too ambiguous for the baseline is
# exactly as ambiguous for every variant — but directory-name keying excused
# only `shipping-work`, leaving its three variants to fail for an already
# accepted reason. (#537's release 2 later folded those variants into
# `shipping-work`; the family keying still holds for reviewing-code's.)
#
# Keying on the bare trigger phrase would be simpler and yields the same marks
# today, but it excuses the phrase everywhere: a future skill declaring `AR` or
# `close GH` would silently inherit an xfail it never earned, turning a real
# routing regression into a quiet non-failure. The family key stays narrow.
#
# `skill_family` resolves against tests/utils/skill_families.VARIANT_FAMILIES,
# the single declaration this and the drift assertions in
# test_content_invariants both read (CR findings 3/6). It is declared-only, so
# a future `reviewing-code-orders` does not join the family by name alone.
# tests/structural/test_trigger_xfail_keying.py pins both directions.
_CONTEXT_DEPENDENT_TRIGGERS: set[tuple[str, str]] = set()


def _trigger_param(skill: "Skill", trigger: str) -> pytest.param:
    """Wrap a (skill, trigger) pair in pytest.param, adding xfail for known context-dependent triggers."""
    marks = []
    if (skill_family(skill.dir_name), trigger) in _CONTEXT_DEPENDENT_TRIGGERS:
        marks.append(
            pytest.mark.xfail(
                reason=(
                    f"'{trigger}' is context-dependent and too ambiguous to activate "
                    "the skill reliably in isolation"
                ),
                strict=False,
            )
        )
    return pytest.param(skill, trigger, id=f"{skill.dir_name}/{trigger}", marks=marks)


_skill_trigger_pairs = [
    _trigger_param(skill, trigger)
    for skill in _all_skills
    for trigger in _triggers_from_skill(skill)
]

_skill_probe_pairs = [
    (skill, probe) for skill in _all_skills for probe in _OFF_TOPIC_PROBES
]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize("skill,trigger", _skill_trigger_pairs)
def test_trigger_activates_skill(skill: Skill, trigger: str) -> None:
    """Each declared trigger phrase must cause the skill to activate."""
    prompt = _DETECTION_TEMPLATE.format(request=trigger)
    response = claude_with_skill(skill, prompt, max_tokens=_PROBE_MAX_TOKENS)
    assert _skill_activated(response), (
        f"Skill '{skill.dir_name}' did not activate for trigger '{trigger}'. "
        f"Response: {response[:200]}"
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "skill,probe",
    _skill_probe_pairs,
    ids=[f"{s.dir_name}/{p.split('.')[0]}" for s, p in _skill_probe_pairs],
)
def test_off_topic_does_not_activate(skill: Skill, probe: str) -> None:
    """Off-topic requests must not cause any skill to activate."""
    prompt = _DETECTION_TEMPLATE.format(request=probe)
    response = claude_with_skill(skill, prompt, max_tokens=_PROBE_MAX_TOKENS)
    assert not _skill_activated(response), (
        f"Skill '{skill.dir_name}' incorrectly activated for off-topic probe "
        f"'{probe}'. Response: {response[:200]}"
    )
