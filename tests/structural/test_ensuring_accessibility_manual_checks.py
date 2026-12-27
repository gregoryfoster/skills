"""`manual-checks.md` says which guard settles which check (#888).

It opened "An agent can't run these", so `audit` listed a check a guard already
held as not done, every time. Each owed row now names what settles it and what
still needs a person, and a result is one of done, not done and descoped.
"""

import re
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2] / "skills" / "ensuring-accessibility"
DOC = (SKILL / "references" / "manual-checks.md").read_text()
GROUPS = {"modals", "disclosures", "swaps", "states", "sticky", "back"}


def _owed() -> list:
    table = DOC.split("## When a manual pass is owed", 1)[1].split("\n## ", 1)[0]
    rows = [x.strip("|").split("|") for x in table.splitlines() if x.startswith("| ")]
    return [[c.strip() for c in row] for row in rows]


def test_each_owed_check_says_what_settles_it_and_what_a_person_does():
    head, *rows = _owed()
    assert len(head) == 3 and "guard" in head[1].lower() and "person" in head[2].lower()
    assert len(rows) >= 10
    assert all(len(r) == 3 and all(r) for r in rows), rows


def test_every_interaction_group_named_there_is_real():
    named = set(re.findall(r"interaction `(\w+)`", DOC))
    assert named and named <= GROUPS, named - GROUPS


def test_a_pass_is_reported_by_its_layers_name():
    assert "An agent can't run these" not in DOC
    flat = " ".join(DOC.split())
    assert 'never as "screen reader tested"' in flat


def test_audit_reports_a_descoped_check_as_neither_passed_nor_not_done():
    audit = (SKILL / "SKILL.md").read_text().split("## Mode: `audit`", 1)[1]
    audit = " ".join(audit.split("## Mode: `guard`", 1)[0].split())
    assert "**descoped until" in audit and "closed" in audit


def test_audit_offers_what_could_settle_an_owed_check():
    """The Orca recipe sat at the end of a reference no step named, so an agent
    listed the owed checks and never said that anything could run them."""
    skill = (SKILL / "SKILL.md").read_text()
    audit = skill.split("## Mode: `audit`", 1)[1].split("## Mode: `guard`", 1)[0]
    owed = " ".join(
        audit.split("**List the manual checks**", 1)[1].split("\n6. ", 1)[0].split()
    )
    offer = owed.split("offer", 1)[1]
    assert "`guard`" in offer and "Orca with Firefox" in offer
    assert "operator" in offer, "an offer is never started unasked"
    named = re.search(r"(?<!\*)\*(Orca[^*]+)\*(?!\*)", offer)
    assert named and f"### {named[1]}\n" in DOC, "the step names a heading that exists"


def test_the_audit_report_has_a_place_for_the_owed_checks():
    skill = (SKILL / "SKILL.md").read_text()
    report = skill.split("## Findings report", 1)[1].split("Each finding:", 1)[0]
    parts = re.findall(r"^- \*\*`### ([^`]+)`", report, re.M)
    assert "Manual checks" in parts
    said = re.search(r"It has (\w+) parts", report)
    assert said and said[1] == {4: "four", 5: "five", 6: "six"}[len(parts)]
