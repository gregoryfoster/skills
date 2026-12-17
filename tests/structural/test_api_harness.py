"""The integration harness reads Haiku 5.5's replies correctly, offline (#578).

`tests/utils/api_harness.py` is exercised only by the billed integration suite,
so a harness bug shows up as a wall of wrong verdicts on a paid run. These tests
drive `claude_with_skill` through a fake client: no key, no network.

Pinned: the answer comes from text blocks by type (a Haiku 5.5 reply can begin
with a thinking block), a refusal and a reply with no text fail with their
reason instead of reading as "NO", a cut report fails only when the caller
needs it whole, and the default effort goes only with the default model.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.utils import api_harness
from tests.utils.api_harness import DEFAULT_EFFORT, DEFAULT_MODEL, claude_with_skill

SKILL = SimpleNamespace(body="You are a skill.")


def _block(kind: str, text: str = "") -> SimpleNamespace:
    if kind == "text":
        return SimpleNamespace(type="text", text=text)
    return SimpleNamespace(type=kind, thinking="", signature="sig")


def _reply(content, stop_reason="end_turn", output_tokens=4, **extra):
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        model=DEFAULT_MODEL,
        usage=SimpleNamespace(
            input_tokens=100,
            output_tokens=output_tokens,
            cache_creation_input_tokens=None,
            cache_read_input_tokens=None,
        ),
        **extra,
    )


@pytest.fixture
def fake(monkeypatch):
    """Patch anthropic.Anthropic; return the list of create() kwargs and a setter."""
    calls: list[dict] = []
    state = {"reply": _reply([_block("text", "YES")])}

    class _Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return state["reply"]

    class _Client:
        def __init__(self, **_):
            self.messages = _Messages()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.delenv(api_harness.USAGE_LOG_ENV, raising=False)
    monkeypatch.setattr(api_harness.anthropic, "Anthropic", _Client)

    def set_reply(reply):
        state["reply"] = reply

    return SimpleNamespace(calls=calls, set_reply=set_reply)


def test_the_answer_is_read_past_a_leading_thinking_block(fake):
    fake.set_reply(_reply([_block("thinking"), _block("text", "YES")]))
    assert claude_with_skill(SKILL, "q") == "YES"


def test_the_default_model_gets_the_default_effort(fake):
    claude_with_skill(SKILL, "q")
    assert fake.calls[0]["model"] == DEFAULT_MODEL
    assert fake.calls[0]["output_config"] == {"effort": DEFAULT_EFFORT}


def test_another_model_gets_no_effort_unless_named(fake):
    claude_with_skill(SKILL, "q", model="claude-haiku-4-5-20251001")
    assert "output_config" not in fake.calls[0]
    claude_with_skill(SKILL, "q", model="claude-sonnet-5-5", effort="high")
    assert fake.calls[1]["output_config"] == {"effort": "high"}


def test_effort_none_sends_none(fake):
    claude_with_skill(SKILL, "q", effort=None)
    assert "output_config" not in fake.calls[0]


def test_a_refusal_fails_with_its_reason(fake):
    fake.set_reply(_reply([], stop_reason="refusal"))
    with pytest.raises(pytest.fail.Exception, match="refused"):
        claude_with_skill(SKILL, "q")


def test_a_refusal_reads_stop_details_when_the_sdk_has_it(fake):
    fake.set_reply(_reply([], stop_reason="refusal", stop_details="cyber"))
    with pytest.raises(pytest.fail.Exception, match="cyber"):
        claude_with_skill(SKILL, "q")


@pytest.mark.parametrize("stop_reason", ["max_tokens", "end_turn"])
def test_a_reply_with_no_text_fails_instead_of_reading_as_no(fake, stop_reason):
    fake.set_reply(_reply([_block("thinking")], stop_reason=stop_reason))
    with pytest.raises(pytest.fail.Exception, match="wrote no text"):
        claude_with_skill(SKILL, "q")


def test_a_cut_report_passes_unless_the_caller_needs_it_whole(fake):
    fake.set_reply(
        _reply([_block("text", "## Report\n1. a")], stop_reason="max_tokens")
    )
    assert claude_with_skill(SKILL, "q").startswith("## Report")
    with pytest.raises(pytest.fail.Exception, match="cut at max_tokens"):
        claude_with_skill(SKILL, "q", require_complete=True)


def test_usage_is_logged_when_asked(fake, monkeypatch, tmp_path):
    log = tmp_path / "usage.jsonl"
    monkeypatch.setenv(api_harness.USAGE_LOG_ENV, str(log))
    claude_with_skill(SKILL, "q")
    claude_with_skill(SKILL, "q")
    lines = log.read_text().splitlines()
    assert len(lines) == 2
    assert '"input_tokens": 100' in lines[0]
    assert "test-key-not-real" not in log.read_text()
