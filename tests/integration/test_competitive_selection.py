"""Integration tests — competitive skill selection (#242).

`test_trigger_routing.py` asks each skill, in isolation, "does this request match
*your* skill?" — a question that cannot come out wrong no matter how badly the
library shadows itself. This file asks the question the runtime actually asks:
here is every skill, pick one.

One contract, in two scenarios: **`CR` selects `reviewing-code`**, with no stack
evidence and in a Go repository. Go is the case #97 measured failing. Haiku
picked NONE 8/8 there, because nothing on the selection surface said the skill
took a stack it doesn't name. #240 fixed that with a fallback clause on the
baseline; #536's release 2 replaced the clause with "one skill for every stack".
**This file is the only thing in the repo that can tell you whether that wording
works**: the structural guard checks that it is present, not that it functions.

Until that release the file also held one scenario per stack variant, and its
no-stack scenario could fail by picking a variant (#809). There are none now.

## Trial count and cost

Two scenarios × 5 Haiku trials, plus the Go scenario × 3 Sonnet trials: 13
calls, **$0.07 per full run** [measured 2026-12-30, #809: 36,310 input and 60
output tokens on Haiku 4.5, 10,947 and 18 on Sonnet 4.6], in 15 s. All 13 picked
`reviewing-code`. `SKILLS_API_USAGE_LOG` records the tokens. The listing
dominates the bill: every call carries all 22 descriptions, about 3,600 input
tokens, against 6 output tokens for a bare skill name. So the cost grows with
the library.

Five was chosen over #97's eight because the assertion is unanimity, and the
failure it guards against was total (8/8 and 0/8, never a near-miss): at that
effect size the marginal trials buy precision the assertion does not spend. The
distribution is printed regardless of outcome, so a *partial* failure — the
interesting new signal, and the one that would justify raising N — is visible
rather than merely a red test.

## Why a second tier at all, on one scenario only

The bulk is Haiku because Haiku is the tier that actually failed in #97; a
probe that only ran Sonnet would not have caught the original defect. But the
finding was specifically about *tier divergence* — Sonnet recovered on the
uncovered stack where Haiku did not. A Haiku-only suite cannot distinguish "the
description works" from "this model tier happens to cope", so the Go scenario
keeps a small Sonnet arm. The no-stack scenario was 8/8 on both tiers in #97, so
a second tier there would buy nothing.

The Haiku ID is pinned to #97's exact tier so a re-run is comparable with the
original measurement. Moving it is a deliberate re-baseline, not upkeep.

Run with:
    bash scripts/run-integration-tests.sh
    # or: pytest tests/integration/test_competitive_selection.py -m integration -s

`-s` surfaces the per-scenario distribution, which is the actual instrument —
a green run still tells you *how* green.
"""

import collections

import pytest

from tests.utils.selection_probe import (
    UNCOVERED_STACK,
    UNPARSEABLE,
    Scenario,
    choose_skill,
    parse_choice,
    scenarios,
    selection_prompt,
    skill_listing,
)

# The tier #97 measured failing, pinned so a re-run stays comparable with that
# measurement. `tests/utils/api_harness.py` no longer shares it: #578 moved the
# harness default to the current Haiku (`claude-haiku-5-5`), because the
# routing and gate suites guard the tier users get, while this one reproduces
# #97. Moving this pin is a deliberate re-baseline, as the docstring says.
_HAIKU = "claude-haiku-4-5-20251001"

# #97's second tier, kept only where the two diverged.
#
# Tracks the repo's current Sonnet (the ID `tests/benchmarks/test_quality.py`
# already uses) rather than pinning #97's exact `claude-sonnet-4-5-20250929`
# (CR finding 9). Pinning the original would keep the comparison like-for-like,
# but #242 asks this suite to run at growth checkpoints as a *regression guard*,
# and a guard aimed at a superseded tier passes green while the tier users
# actually get regresses. Reproducing #97 and detecting future drift are
# different jobs; this file does the second.
_SONNET = "claude-sonnet-4-6"

_HAIKU_TRIALS = 5
_SONNET_TRIALS = 3

_SCENARIOS = scenarios()
_UNCOVERED_SCENARIOS = [s for s in _SCENARIOS if s.stack == UNCOVERED_STACK]

# (scenario, model, trials) — the full billed matrix.
_TRIALS = [(s, _HAIKU, _HAIKU_TRIALS) for s in _SCENARIOS] + [
    (s, _SONNET, _SONNET_TRIALS) for s in _UNCOVERED_SCENARIOS
]


def _distribution(scenario: Scenario, model: str, trials: int) -> collections.Counter:
    """Sample `trials` independent selections and tally them.

    Each trial is a fresh single-turn request: no conversation state, so the
    trials are independent samples of the selection distribution rather than a
    model being asked the same question repeatedly in one context.
    """
    listing = skill_listing()
    prompt = selection_prompt(scenario, listing)
    picks = collections.Counter(
        parse_choice(choose_skill(prompt, model=model)) for _ in range(trials)
    )
    print(f"\n{scenario.id} @ {model}: {dict(picks)}")
    return picks


def _assert_unanimous(
    picks: collections.Counter, scenario: Scenario, model: str, note: str
) -> None:
    """Deterministic selection is the contract, so unanimity is the assertion.

    Any non-`expected` pick is reported with its count rather than a bare
    boolean — the difference between 1/5 and 5/5 wrong is the difference
    between sampling noise worth investigating and a shadowed description.
    """
    wrong = {name: n for name, n in picks.items() if name != scenario.expected}
    unparseable = picks.get(UNPARSEABLE, 0)
    diagnosis = (
        f"\n{unparseable}/{sum(picks.values())} response(s) had no readable first line. "
        "That is a formatting failure, not a selection failure — check max_tokens "
        "before concluding anything about the descriptions."
        if unparseable
        else ""
    )
    assert not wrong, (
        f"{scenario.id} @ {model}: expected {scenario.expected} on every trial, "
        f"got {dict(picks)}.\n{note}\n"
        f"Stack evidence given: {scenario.context or '(none)'}{diagnosis}\n"
        f"Do NOT fix this by editing a SKILL.md description to match the test — "
        f"the descriptions are what is under measurement."
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "scenario,model,trials",
    [t for t in _TRIALS if t[0].stack == "none"],
    ids=lambda v: v.id if isinstance(v, Scenario) else str(v),
)
def test_no_stack_context_selects_the_skill(
    scenario: Scenario, model: str, trials: int
) -> None:
    """A bare trigger with no stack evidence lands on the skill that declares it.

    #97 measured this passing 8/8 at both tiers. It is here because the
    description changes, and the cheapest way for new wording to backfire is to
    pull one kind of traffic in while pushing the bare trigger out.
    """
    picks = _distribution(scenario, model, trials)
    _assert_unanimous(
        picks,
        scenario,
        model,
        note="NONE means the skill stopped answering its own bare trigger.",
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "scenario,model,trials",
    [t for t in _TRIALS if t[0].stack == UNCOVERED_STACK],
    ids=lambda v: v.id if isinstance(v, Scenario) else str(v),
)
def test_an_uncovered_stack_selects_the_skill(
    scenario: Scenario, model: str, trials: int
) -> None:
    """#97: a Go project got `NONE` 8/8 at Haiku tier, and the skill 4/4 at
    Sonnet tier.

    A `NONE` here means the description does not say plainly enough that it
    covers a stack it has no reference for. That is a finding about the
    description, not about this test. Report it; do not relax this assertion.
    """
    picks = _distribution(scenario, model, trials)
    _assert_unanimous(
        picks,
        scenario,
        model,
        note=(
            "NONE is the exact #97 failure: a clearly identified stack the "
            f"skill has no reference for ({UNCOVERED_STACK}) got no skill."
        ),
    )
