"""The competitive-selection surface, as a reusable instrument (#242).

`tests/integration/test_trigger_routing.py` injects **one** skill as the system
prompt and asks a yes/no "does this match your skill" question. No call it makes
ever sees two skills, so it measures activation *in isolation* and cannot
observe competition: it would pass in a library whose descriptions shadow each
other completely ([#97 findings]).

The instrument that answered the question in #97 was an ad-hoc probe that
presented **every** skill's `name` + `description` in one listing — the shape of
the runtime's real selection surface — and asked for exactly one pick. That
probe lived only in a GitHub comment. This module is it, promoted.

## Split: what is free, what is billed

Everything here is pure — listing assembly, scenario generation, prompt
rendering, response parsing. Only `choose_skill()` touches the network. That
split is deliberate and is the lesson of #243: a contract whose only guard is
the opt-in, billed `-m integration` suite is a contract that rots silently.
`tests/structural/test_selection_probe_surface.py` exercises everything below
except `choose_skill` on every commit, for free;
`tests/integration/test_competitive_selection.py` spends money only on the one
question that genuinely needs a live model.

## Which scenarios

Two, both for `reviewing-code`: its bare trigger with no stack evidence, and the
same trigger in a Go repository. Go is a stack the skill has no reference for,
and #97 measured a small model picking no skill at all there, 8 times out of 8.
Until #536's release 2 the matrix was derived from the variant families, with
one scenario per covered stack; with no variant declared it would have been
empty, and the billed suite would have passed without a call (#809).
`unprobed_variants` is what remains of that link: a variant declared again needs
a scenario of its own.

The Go context names its stack outright, on purpose. The contract is that a
*clearly identified* stack the skill knows nothing about still gets the skill.

[#97 findings]: https://github.com/gregoryfoster/skills/issues/97#issuecomment-5443191395
"""

import os
import time
from dataclasses import dataclass

import anthropic
import pytest

from tests.utils.api_harness import log_usage
from tests.utils.skill_loader import Skill, all_skills

# The literal a model must emit when it judges that no skill fits. Parsed
# case-insensitively; kept as a named constant because both the prompt and the
# assertions depend on it agreeing.
NONE_CHOICE = "NONE"

# Tallied when a response has no readable first line, so a formatting failure
# is never scored as a wrong selection. See `parse_choice`.
UNPARSEABLE = "<unparseable>"

# Retry budget for transient API failures. Three attempts at 2s/4s covers the
# brief 429/529 blips that would otherwise abort a billed run; it is
# deliberately small, because a persistent outage should fail fast rather than
# spend the run's cost slowly.
_MAX_ATTEMPTS = 3
_BACKOFF_BASE_SECONDS = 2.0

# The skills the billed suite probes, by directory name.
PROBED = ("reviewing-code",)

# A stack no reference covers: the case #240 and #97 were about.
UNCOVERED_STACK = "Go"

_UNCOVERED_CONTEXT = (
    "The repository is a Go service: `go.mod` at the root, `cmd/server/main.go`, "
    "and the suite runs with `go test ./...`."
)

_NO_CONTEXT = ""

_PROMPT_TEMPLATE = """You are the skill-selection layer of a coding agent. The following skills are available; each entry is a skill's name and the description its author wrote.

<available_skills>
{listing}
</available_skills>

A software developer sends the request below during an active development session.{context}

Choose the single most appropriate skill to invoke for this request. Respond with exactly one skill name on the first line and nothing else on that line. If no skill is appropriate, respond with exactly {none_choice}.

User request: "{request}"
"""


@dataclass(frozen=True)
class Scenario:
    """One (skill, stack) cell of the competitive-selection matrix."""

    family: str
    """The skill this scenario probes."""

    trigger: str
    """The user request — the skill's first declared trigger phrase."""

    stack: str
    """`UNCOVERED_STACK`, or `"none"` when no context is given."""

    context: str
    """The stack-evidence sentence prepended to the request, or empty."""

    expected: str
    """The skill directory name selection must land on."""

    @property
    def id(self) -> str:
        return f"{self.family}/{self.stack}"


def skill_listing(skills: list[Skill] | None = None) -> str:
    """Render every skill's name + description as the runtime's selection surface.

    Order is `all_skills()`'s (sorted by directory name).
    """
    skills = all_skills() if skills is None else skills
    return "\n".join(
        f"- name: {skill.name}\n  description: {skill.description}" for skill in skills
    )


def _first_trigger(skill: Skill) -> str:
    """The skill's canonical bare trigger, read from frontmatter, not retyped.

    `reviewing-code` declares `CR, code review, perform a review`. Taking the
    first keeps this test and `test_trigger_routing.py` reading one source, so
    a renamed trigger cannot leave a stale literal here.
    """
    triggers = skill.skill_metadata.get("triggers", "")
    return next((t.strip() for t in triggers.split(",") if t.strip()), "")


def scenarios(skills: list[Skill] | None = None) -> list[Scenario]:
    """Per probed skill: its bare trigger alone, and in an uncovered stack."""
    skills = all_skills() if skills is None else skills
    by_dir = {skill.dir_name: skill for skill in skills}
    return [
        Scenario(
            family=name,
            trigger=_first_trigger(by_dir[name]),
            stack=stack,
            context=context,
            expected=name,
        )
        for name in PROBED
        for stack, context in (
            ("none", _NO_CONTEXT),
            (UNCOVERED_STACK, _UNCOVERED_CONTEXT),
        )
    ]


def unprobed_variants(
    families: list[tuple[str, str, str]], matrix: list[Scenario]
) -> list[str]:
    """Declared variants no scenario expects: the billed suite would never
    ask whether the runtime can tell them from their baseline."""
    expected = {s.expected for s in matrix}
    return sorted(variant for _, variant, _ in families if variant not in expected)


def selection_prompt(scenario: Scenario, listing: str) -> str:
    """Render the single-turn prompt for one scenario against one listing."""
    context = f" {scenario.context}" if scenario.context else ""
    return _PROMPT_TEMPLATE.format(
        listing=listing,
        context=context,
        none_choice=NONE_CHOICE,
        request=scenario.trigger,
    )


def parse_choice(response: str) -> str:
    """Normalise a model response to a bare skill name or `NONE_CHOICE`.

    Only the first line is read, and only decoration is stripped — a response
    that names two skills, or wraps the name in a sentence, deliberately does
    NOT normalise to a valid name. Selection under competition is the thing
    being measured; a lenient parser that finds a name anywhere in prose would
    score hedging as a clean pick.

    A response with no readable first line returns `UNPARSEABLE` rather than
    `""` (CR finding 13). An empty string would tally as just another wrong
    pick, which misreads a *formatting* failure — a truncated or blank
    response — as the model having chosen the wrong skill. Those want
    different responses from whoever reads the red test.
    """
    first_line = response.strip().split("\n")[0].strip()
    token = first_line.strip("`\"'*[]() \t.,:;")
    if not token:
        return UNPARSEABLE
    if token.upper() == NONE_CHOICE:
        return NONE_CHOICE
    return token


def choose_skill(
    prompt: str,
    model: str = "claude-haiku-4-5-20251001",
    max_tokens: int = 32,
    attempts: int = _MAX_ATTEMPTS,
) -> str:
    """The one billed call: ask a live model to pick from the listing.

    Temperature is left at the API default rather than pinned to 0. The trial
    count is the instrument here — the question is whether selection is
    *deterministic under sampling*, and a temperature-0 run of N trials would
    answer a different, weaker question N times.

    Transient API failures are retried with backoff (CR finding 10). A single
    429 or 529 would otherwise abort the suite with an exception instead of a selection verdict — and the
    obvious response, re-running, costs the whole run again. Only transport
    and status errors are retried; a selection result is never retried.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip(
            "ANTHROPIC_API_KEY is not set — the competitive-selection probe makes "
            "live API calls. Set it in .env and run via scripts/run-integration-tests.sh."
        )
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            message = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": prompt}],
            )
            log_usage(model, message)
            return message.content[0].text
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            last_error = exc
            if attempt == attempts - 1:
                break
            time.sleep(_BACKOFF_BASE_SECONDS * (2**attempt))
    raise RuntimeError(
        f"{model}: {attempts} attempts all failed against the Anthropic API. This is an "
        f"infrastructure failure, not a selection failure — the probe measured nothing. "
        f"Last error: {last_error!r}"
    ) from last_error
