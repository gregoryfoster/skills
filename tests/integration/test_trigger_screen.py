"""Advisory screen: how TypeSafe's Jev routes each declared trigger phrase (#578).

`test_trigger_routing.py` asks Claude, one skill body at a time, whether a
phrase is that skill's job. The runtime routes differently: it picks one skill
from every skill's `name` and `description` at once. This file asks Jev that
question per phrase, a Choice over the descriptions plus a `none` option, and a
Noul on whether the bare phrase names a specific task with no prior context. It
covers the same phrases (`tests/utils/trigger_cases.py`), asked once per variant
family.

**It never fails.** No TypeSafe step changes a verdict (docs/CONVENTIONS.md,
"TypeSafe client convention"). The test passes whatever Jev says, and writes the
flags for a person to read:

  misroute   the Choice picked another family (or a skill, for an off-topic probe)
  unsure     the right family, at confidence below UNSURE_BELOW

The Choice's agreement is measured by `scripts/typesafe-eval.py` over the set
`python -m tests.utils.trigger_cases --emit-set` writes; UNSURE_BELOW is an
unmeasured starting point.

The Noul is reported as a ranking, never a flag. It has no labels, and on its
first run (2026-12-17, #578) it did not separate: 98 of 112 declared phrases
scored below 0.5, `code review` among them. The least specific phrases are
listed for a person to weigh as candidates for the billed check's
context-dependent list; no threshold is claimed.

**It skips loudly** without the opt-in (`TYPESAFE_OPT_IN=on`, which
`run-integration-tests.sh` exports from `.env`) or without `TYPESAFE_API_KEY`:
the skip names which. The phrases and descriptions it sends are this repo's own
public text.

Run with:
    bash scripts/run-integration-tests.sh -k trigger_screen -s
    # TRIGGER_SCREEN_REPORT=/path/report.md writes the flags as markdown too.

Cost [measured 2026-12-17, #578]: 114 phrases, 438,935 input tokens on
jev-1.13.0, so $0.018 a run at $0.042/M. Jev bills input only.
"""

from __future__ import annotations

import importlib.util
import io
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.utils.skill_families import skill_family
from tests.utils.trigger_cases import (
    NO_SKILL,
    ScreenCase,
    route_question,
    screen_cases,
    specific_question,
)

CLIENT = Path(__file__).resolve().parents[2] / "scripts" / "_typesafe.py"
REPORT_ENV = "TRIGGER_SCREEN_REPORT"

UNSURE_BELOW = 0.5

# How many of the lowest-Noul phrases the report lists.
_LEAST_SPECIFIC = 12

# Concurrent requests. The client retries 429 and 5xx within its own budget.
_WORKERS = 8


def _load_client():
    spec = importlib.util.spec_from_file_location("_typesafe", CLIENT)
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    return ts


def flags(case: ScreenCase, routed: str, confidence: float) -> list[str]:
    """The advisory flags for one answer; empty when Jev agrees with the declaration."""
    got = routed if routed == NO_SKILL else skill_family(routed)
    if got != case.expected:
        return ["misroute"]
    if confidence < UNSURE_BELOW:
        return ["unsure"]
    return []


def render(rows: list[dict], tokens: int, model: str) -> str:
    """Markdown: the flagged phrases, then the least specific declared ones."""
    flagged = [r for r in rows if r["flags"]]
    lines = [
        f"## Jev trigger screen ({model}), advisory",
        "",
        f"{len(rows)} phrases, {len(flagged)} flagged; {tokens:,} input tokens.",
        "",
        "| expected | phrase | routed to | confidence | specific (noul) | flags |",
        "|---|---|---|---|---|---|",
    ]
    for r in sorted(flagged, key=lambda r: (r["expected"], r["phrase"])):
        lines.append(
            f"| {r['expected']} | {r['phrase']} | {r['routed']} | "
            f"{r['confidence']:.2f} | {r['noul']:.2f} | {', '.join(r['flags'])} |"
        )
    declared = [r for r in rows if r["expected"] != NO_SKILL]
    lowest = sorted(declared, key=lambda r: r["noul"])[:_LEAST_SPECIFIC]
    lines += [
        "",
        "Least specific with no prior context (lowest Noul; a ranking, "
        "not a verdict): "
        + ", ".join(f"`{r['phrase']}` {r['noul']:.2f}" for r in lowest),
    ]
    return "\n".join(lines) + "\n"


@pytest.mark.integration
def test_jev_trigger_screen():
    ts = _load_client()
    err = io.StringIO()
    try:
        # The real opt-in, read as the client reads it: this repo commits no
        # .skills/typesafe, so a run opts in with TYPESAFE_OPT_IN=on.
        client = ts.connect(stderr=err)
    except ts.Skipped as s:
        pytest.skip(f"advisory Jev screen not run: {s.line}")

    route = route_question()
    questions = {"route": route, "specific": specific_question()}
    cases = screen_cases()

    def ask(case: ScreenCase) -> dict:
        reply = client.ask(case.phrase, questions)
        a = reply["answers"]
        return {
            "expected": case.expected,
            "phrase": case.phrase,
            "routed": a["route"]["choice"],
            "confidence": float(a["route"]["confidence"]),
            "noul": float(a["specific"]["noul"]),
            "tokens": int((reply.get("usage") or {}).get("input_tokens", 0)),
            "model": reply.get("model", "?"),
        }

    try:
        with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
            rows = list(pool.map(ask, cases))
    except ts.TypeSafeError as e:
        # Advisory: a failure is reported, never a red suite.
        pytest.skip(f"advisory Jev screen failed, not run to the end: {e}")
    except (KeyError, TypeError, ValueError) as e:
        # The client checks each answer is present, not its fields (CR 5016).
        pytest.skip(f"advisory Jev screen got an answer it can't read: {e!r}")

    for row, case in zip(rows, cases):
        row["flags"] = flags(case, row["routed"], row["confidence"])
    tokens = sum(r["tokens"] for r in rows)
    models = sorted({r["model"] for r in rows})
    report = render(rows, tokens, ", ".join(models))
    print("\n" + report)
    if os.environ.get(REPORT_ENV):
        try:
            Path(os.environ[REPORT_ENV]).write_text(report, encoding="utf-8")
        except OSError as e:
            # The report is already on stdout; a bad path is no verdict.
            print(f"{REPORT_ENV}: not written: {e}")
    # No assertion, by design (CR 5016): the screen's findings are advisory,
    # and pool.map has already returned one row per case or raised.
