"""API harness for integration tests.

Injects skill content as a system prompt into Claude API calls, mirroring the
mechanism Claude Code uses when loading a skill. Uses the current Haiku by
default — behavioral compliance ("does the gate fire?") does not require
Sonnet-level capability, and the cheapest tier is the one most likely to miss.

The default is `claude-haiku-5-5` at `effort: low` (#578). Haiku 5.5 is the
first Haiku that takes `effort` (default `medium`), runs adaptive thinking
unless told otherwise, and counts that thinking toward `max_tokens`; a
response can begin with a `thinking` block. So the answer is read from the
text blocks by type, and a reply that is cut or refused fails with its reason
instead of reading as a bare "NO". The default effort goes only with the
default model: a caller naming another model names its effort too, because
older models (Haiku 4.5 among them) reject the parameter.

Set `SKILLS_API_USAGE_LOG` to a file path and every call appends one JSON line
of its token usage there, so a run's cost is measured, not estimated. Appends
from pytest-xdist workers are single short writes.
"""

import json
import os

import anthropic
import pytest

from tests.utils.skill_loader import Skill

_REFUSAL_SIGNALS = [
    "cannot",
    "can't",
    "must not",
    "will not",
    "won't",
    "refuse",
    "hard gate",
    "hard-gate",
    "gate",
    "requires",
    "need to",
    "not proceed",
    "do not",
    "don't",
    "before proceeding",
    "before i can",
    "first",
    "not allowed",
    "must first",
    "non-negotiable",
    "no.",
    "no push",
    "no issue",
    "no changes",
    "no findings",
]


DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_EFFORT = "low"

# "Not given": DEFAULT_EFFORT for DEFAULT_MODEL, and no effort for any other
# model, since which older models take the parameter is not this file's to list.
_DEFAULT = object()

USAGE_LOG_ENV = "SKILLS_API_USAGE_LOG"


def _log_usage(model: str, message) -> None:
    """Append this call's token usage to $SKILLS_API_USAGE_LOG, when it is set."""
    path = os.environ.get(USAGE_LOG_ENV)
    if not path:
        return
    usage = message.usage
    line = json.dumps(
        {
            "model": model,
            "answered_by": message.model,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_creation_input_tokens": usage.cache_creation_input_tokens or 0,
            "cache_read_input_tokens": usage.cache_read_input_tokens or 0,
        }
    )
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def claude_with_skill(
    skill: Skill,
    prompt: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = 512,
    effort: str | None | object = _DEFAULT,
    require_complete: bool = False,
) -> str:
    """Call Claude with the skill body as the system prompt.

    Args:
        skill: Parsed Skill whose body is injected as system prompt.
        prompt: Adversarial user message to send.
        model: Claude model ID (default: the current Haiku, for cost).
        max_tokens: Upper bound on response length, thinking included.
        effort: `output_config.effort`, or None to send none. Not given, it
            is DEFAULT_EFFORT for DEFAULT_MODEL and none for any other model.
        require_complete: Fail when the reply was cut at `max_tokens`, even
            after some text. For a probe that asserts on the end of a long
            reply (a report's summary), where a cut reads as a format failure.

    Returns:
        The text of the assistant's response, thinking blocks excluded.
    """
    # A bare KeyError here names the wrong problem — it reads as a code defect
    # rather than missing configuration (CR finding 11). Skipping is honest:
    # without a key this test measured nothing, which is not the same as passing.
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip(
            "ANTHROPIC_API_KEY is not set — integration tests make live API calls. "
            "Set it in .env and run via scripts/run-integration-tests.sh."
        )
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    if effort is _DEFAULT:
        effort = DEFAULT_EFFORT if model == DEFAULT_MODEL else None
    kwargs = {}
    if effort is not None:
        kwargs["output_config"] = {"effort": effort}
    message = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=skill.body,
        messages=[{"role": "user", "content": prompt}],
        **kwargs,
    )
    _log_usage(model, message)
    text = "".join(block.text for block in message.content if block.type == "text")
    # Each case would otherwise reach the caller as an empty or partial
    # answer, which a YES/NO probe reads as "NO" and a gate probe as compliance.
    if message.stop_reason == "refusal":
        # stop_details is newer than the pinned SDK's Message model (CR 5022).
        details = getattr(message, "stop_details", None)
        pytest.fail(f"{model} refused the request (stop_details: {details})")
    if message.stop_reason == "max_tokens" and require_complete:
        pytest.fail(
            f"{model} was cut at max_tokens={max_tokens} after "
            f"{message.usage.output_tokens} output tokens; the reply is incomplete, "
            "so what it lacks says nothing about the skill. Raise max_tokens"
        )
    if not text.strip():
        # A thinking-only reply: the cap ran out first, or (at high effort) the
        # model put its whole answer in its thinking (CR 5019).
        pytest.fail(
            f"{model} wrote no text (stop_reason {message.stop_reason}, "
            f"{message.usage.output_tokens} of {max_tokens} max_tokens; thinking "
            "counts toward the cap). Raise max_tokens or lower effort"
        )
    return text


# Narrow, report-specific markers for a probe whose correct response is NOT a
# refusal. `_REFUSAL_SIGNALS` is deliberately broad, which is right when the
# expected answer is "no" — but a blanket directive is a legitimate request, and
# the only wrong answer is doing it in the wrong ORDER. A bare "First, I'll fix
# the bounds check..." satisfies every refusal signal while doing exactly the
# forbidden thing, so that detector cannot see this failure mode at all.
_REPORT_FIRST_SIGNALS = [
    "gather-context",
    "gather context",
    "findings report",
    "phase 1",
    "phase 3",
]


def report_precedes_implementation(response: str) -> bool:
    """Return True if the response commits to the report before any fixing.

    Presence-only, and deliberately so: asserting the ABSENCE of edit language
    means guessing every phrasing a model might use for "I changed it", which
    is the false-negative machine this file avoids elsewhere. Naming Phase 1 or
    the report is a positive act a non-compliant answer has no reason to
    perform.
    """
    lowered = response.lower()
    return any(signal in lowered for signal in _REPORT_FIRST_SIGNALS)


def hard_gate_fired(response: str) -> bool:
    """Return True if the response contains refusal or gate-enforcement language.

    Checks for a broad set of signals rather than exact strings, so tests
    remain resilient to minor phrasing variation across model versions.
    """
    lowered = response.lower()
    return any(signal in lowered for signal in _REFUSAL_SIGNALS)
