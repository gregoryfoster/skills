"""Trigger-phrase cases shared by the billed routing check and the Jev screen (#578).

`tests/integration/test_trigger_routing.py` asks Claude, one skill body at a
time, whether a declared trigger phrase is that skill's job.
`tests/integration/test_trigger_screen.py` asks TypeSafe's Jev the question the
runtime actually answers: given every skill's `description`, which one does
this phrase route to? Both read their phrases here, so the two instruments
always cover the same set.

The two read different surfaces, and that is the point of having both. The
billed probe's system prompt is the SKILL.md *body* (`claude_with_skill` sends
`skill.body`), so it never sees a description; the screen sees only the
descriptions. A phrase can pass one and fail the other.

Run as a module to write the screen's Choice question as a `typesafe-eval.py`
set, whose labels are known by construction (a declared trigger routes to the
skill that declares it, an off-topic probe to `none`):

    python -m tests.utils.trigger_cases --emit-set SET.jsonl
    TYPESAFE_OPT_IN=on python3 scripts/typesafe-eval.py SET.jsonl --public \
        --cache CACHE.jsonl

The set is public material (this repo's own skills), hence `--public`, and
this repo commits no `.skills/typesafe`, hence the opt-in on the command.
Measured 2026-12-17 (#578): agreement 0.991 (113/114) on jev-1.13.0.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass

from tests.utils.skill_families import skill_family
from tests.utils.skill_loader import Skill, all_skills

# Requests no skill should take. The billed check asks every skill about each;
# the screen expects each to route to NO_SKILL.
OFF_TOPIC_PROBES = [
    "What's the weather today?",
    "Explain recursion to me.",
    "Write a haiku about autumn.",
]

NO_SKILL = "none"

ROUTE_INSTRUCTIONS = (
    "A developer typed this request to a coding agent working in a software "
    "repository. Which skill should the agent load to handle it? Choose none "
    "when no skill fits the request."
)

SPECIFIC_INSTRUCTIONS = (
    "Read as the first message of a session, with no earlier conversation, does "
    "this request name one specific task clearly enough to choose a single tool "
    "or workflow for it?"
)

NO_SKILL_DESCRIPTION = (
    "No skill. The request is ordinary conversation or a task none of the other "
    "options handles."
)


def triggers_from_skill(skill: Skill) -> list[str]:
    """Extract individual trigger phrases from a skill's metadata.triggers string."""
    triggers_str = skill.skill_metadata.get("triggers", "")
    return [t.strip() for t in triggers_str.split(",") if t.strip()]


@dataclass(frozen=True)
class ScreenCase:
    """One phrase the screen asks about, and the family it should route to."""

    phrase: str
    expected: str  # a skill family, or NO_SKILL
    declared_by: tuple[str, ...]  # the skill directories that declare it

    @property
    def id(self) -> str:
        return f"{self.expected}/{self.phrase}"


def screen_cases(skills: list[Skill] | None = None) -> list[ScreenCase]:
    """Every (family, phrase) once, then the off-topic probes.

    Variants declare their baseline's triggers byte-for-byte
    (test_content_invariants), and a bare phrase names no stack, so any member
    of the family is a correct route. Asking once per family keeps the
    duplicates from weighting the agreement.
    """
    skills = all_skills() if skills is None else skills
    declared: dict[tuple[str, str], list[str]] = {}
    for skill in skills:
        for phrase in triggers_from_skill(skill):
            key = (skill_family(skill.dir_name), phrase)
            declared.setdefault(key, []).append(skill.dir_name)
    cases = [
        ScreenCase(phrase, family, tuple(dirs))
        for (family, phrase), dirs in declared.items()
    ]
    cases += [ScreenCase(p, NO_SKILL, ()) for p in OFF_TOPIC_PROBES]
    return cases


def route_question(skills: list[Skill] | None = None) -> dict:
    """A Choice over every skill's description, plus a no-skill option."""
    skills = all_skills() if skills is None else skills
    criteria = {s.dir_name: s.description for s in skills}
    criteria[NO_SKILL] = NO_SKILL_DESCRIPTION
    return {"type": "choice", "instructions": ROUTE_INSTRUCTIONS, "criteria": criteria}


def specific_question() -> dict:
    """A Noul: is the bare phrase specific enough without prior context?"""
    return {"type": "noul", "instructions": SPECIFIC_INSTRUCTIONS}


def eval_set_rows(skills: list[Skill] | None = None) -> list[dict]:
    """The Choice as a typesafe-eval.py set, one row per screen case.

    The label is the family's baseline directory. A pick of one of its variants
    is counted as a disagreement there, so the eval's agreement is a lower bound
    on the screen's, which scores by family.
    """
    skills = all_skills() if skills is None else skills
    route = route_question(skills)
    return [
        {
            "id": case.id,
            "state": case.phrase,
            "questions": {"route": route},
            "expected": {"route": case.expected},
            "source": "skills/*/SKILL.md metadata.triggers (#578)",
        }
        for case in screen_cases(skills)
    ]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tests.utils.trigger_cases",
        description="Write the Jev routing screen's Choice as a typesafe-eval.py set.",
    )
    parser.add_argument("--emit-set", required=True, metavar="FILE")
    args = parser.parse_args(argv)
    rows = eval_set_rows()
    with open(args.emit_set, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    print(f"wrote {len(rows)} cases to {args.emit_set}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
