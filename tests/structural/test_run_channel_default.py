"""#825 — a scheduled patch run opens no chat channel by default.

The callers' notice goes where it lasts, on an issue, and the answers come
back there. Three texts have to agree, or an agent opens a channel nobody
asked for and a person carries its URL to every session:

- `run.md`'s caller gate says a run opens none by default, and that the replies
  on the notice are read before the step and never approve one;
- `executor.md` says who tells the callers when the approval is a plan or a
  standing line, since no script checks it;
- `using-mayfly-chat` no longer offers a maintenance notice as its example of a
  broadcast, and says why no other delivery is built.
"""

from __future__ import annotations

import re
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent.parent / "skills"
RUN = SKILLS / "patching-hosts" / "references" / "run.md"
EXECUTOR = SKILLS / "patching-hosts" / "references" / "executor.md"
MAYFLY = SKILLS / "using-mayfly-chat" / "SKILL.md"
SECURITY = SKILLS / "using-mayfly-chat" / "references" / "security.md"


def _section(path: Path, heading: str) -> str:
    """The body under `heading`, up to the next heading of its level or above."""
    text = path.read_text(encoding="utf-8")
    level = len(heading) - len(heading.lstrip("#"))
    start = re.search(rf"^{re.escape(heading)}$", text, re.M)
    assert start, f"{path.name} has no section {heading!r}"
    rest = text[start.end() :]
    end = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return rest[: end.start()] if end else rest


def _caller_gate() -> str:
    gate = _section(RUN, "## Before each step: the gate")
    bullets = [b for b in gate.splitlines() if "each `caller` has been told" in b]
    assert len(bullets) == 1, "run.md's gate has one caller bullet"
    return bullets[0]


def test_the_caller_gate_opens_no_channel_by_default() -> None:
    gate = _caller_gate()
    assert "a run opens none by default" in gate
    assert "#825" in gate


def test_replies_on_the_notice_are_read_and_never_approve() -> None:
    gate = _caller_gate()
    assert "Read the replies on the notice right before the step" in gate
    assert "never approves one" in gate


def test_the_executor_page_says_who_tells_the_callers() -> None:
    notice = _section(EXECUTOR, "## The callers' notice")
    for needed in ("`caller`", "`records`", "window", "expected outage", "private"):
        assert needed in notice, needed
    assert "No script checks" in notice


def test_a_maintenance_notice_is_not_the_broadcast_example() -> None:
    broadcast = _section(MAYFLY, "### Broadcast")
    assert "such as a maintenance notice" not in broadcast
    assert "A maintenance notice isn't one" in broadcast


def test_the_missing_delivery_is_explained_where_the_skill_refuses_it() -> None:
    assert "(references/security.md#delivery-without-a-relay)" in _section(
        MAYFLY, "## Not in v1"
    )
    why = _section(SECURITY, "## Delivery without a relay")
    assert "#825" in why and "#871" in why
