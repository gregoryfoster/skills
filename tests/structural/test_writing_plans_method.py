"""`writing-plans` says who carries a plan out, in the message that asks for its
review (#341). Upstream's `writing-plans` asks the user to choose; ours named
no method, so "proceed" left it unsaid. The operator's pick: name the method
there, so one acknowledgment settles the plan and the method.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "skills" / "writing-plans" / "SKILL.md"


def _phase(n: int) -> str:
    text = SKILL.read_text(encoding="utf-8")
    m = re.search(rf"(?ms)^### Phase {n} .*?(?=^##)", text)
    assert m, f"no Phase {n}"
    return m[0]


def test_the_review_message_names_the_method():
    blocks = re.findall(r"(?ms)^```\n(.*?)^```", _phase(3))
    asks = [b for b in blocks if "Plan written: <plans-dir>/" in b]
    assert len(asks) == 2, "one message per method"
    assert "in this session unless you say otherwise" in asks[0]
    assert "I recommend a separate agent per step" in asks[1]
    assert "one-line pointer" not in _phase(3), "CR 6067: it is two lines"


def test_one_acknowledgment_settles_both():
    phase = _phase(3)
    assert "settles the plan and the method" in phase
    assert "no separate question" in phase
    assert "already named a method" in phase


def test_phase_4_says_what_each_method_means():
    phase = _phase(4)
    assert "**In this session:**" in phase and "**A separate agent per step:**" in phase
    assert "Merge each result back" in phase, "CR 6071: each had its own checkout"


def test_no_other_vendors_skill_is_needed():
    """The skill must work where no other vendor is linked."""
    text = SKILL.read_text(encoding="utf-8")
    for name in ("superpowers", "subagent-driven-development", "executing-plans"):
        assert name not in text, name
