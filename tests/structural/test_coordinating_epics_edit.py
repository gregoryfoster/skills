"""coordinating-epics: epic-edit.sh refuses every write that once damaged an epic.

Each test is one failure a coordinator thread hit by hand (gregoryfoster/skills#348):
the body blanked by an empty file (archiver#300 finding 2), a failed assert that
still re-posted (third run 34, processor#24 F101), a foreign edit overwritten
(address-validator#272 47), a tick made elsewhere breaking the anchor (broker#80
147), counts typed by hand (seventh run 92), a wrong cross-repo link (watcher#348
F61), a fabricated comment id (processor#24 F134), and a write the exit code
called good (address-validator#272 48). A fake gh stands in for GitHub.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re

import pytest

from tests.structural.coordinating_epics_rig import SCRIPTS, Rig, summary

REPO = "acme/widgets"
EPIC = 10

BODY = """\
# Burn-down

- **Last check-in:** 2026-10-01T09:00Z
- **Last issue seen:** #14
- **Next:** #12

## Tier 1

- [ ] #11 first thing
- [ ] #12 second thing
- [ ] acme/gadgets#3 upstream fix

## Parked

| Issue | Trigger |
|---|---|
| #13 | when the SDK ships |

## Log

- 2026-10-01: created.
"""


def _load():
    spec = importlib.util.spec_from_file_location(
        "_epic_edit", SCRIPTS / "_epic_edit.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ee = _load()


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    r.issue(REPO, EPIC, body=BODY)
    for n in (11, 12, 13, 14):
        r.issue(REPO, n)
    return r


@pytest.fixture
def adopted(rig):
    res = rig.edit(REPO, EPIC, [], "--adopt-live")
    assert res.returncode == 0, res.stderr
    return rig


# ---------------------------------------------------------------- baseline


def test_no_baseline_is_refused_with_the_way_forward(rig):
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3
    assert "--adopt-live" in res.stderr
    assert rig.body(REPO, EPIC) == BODY


def test_adopting_saves_the_baseline_and_writes_nothing(adopted):
    assert (adopted.state_dir / "acme" / "widgets" / "10" / "last-written.md").is_file()
    assert "patches" not in adopted.load()


def test_lint_all_checks_a_created_body_an_empty_edit_never_touches(rig):
    """CR 291: the creation chain adopts with no ops, so only --lint-all reads the body."""
    bad = BODY.replace(
        "- [ ] #12 second thing", "- [ ] #12 after SUB2, see watcher#348"
    )
    rig.issue(REPO, EPIC, body=bad)
    res = rig.edit(REPO, EPIC, [], "--adopt-live", "--lint-all")
    assert res.returncode == 3, res.stderr
    assert "SUB2" in res.stderr and "watcher#348" in res.stderr
    assert not (rig.state_dir / "acme" / "widgets" / "10" / "last-written.md").exists()
    fix = [{"op": "set-line", "ref": "#12", "line": "- [ ] #12 after #13"}]
    res = rig.edit(REPO, EPIC, fix, "--adopt-live", "--lint-all")
    assert res.returncode == 0, res.stderr
    assert "- [ ] #12 after #13" in rig.body(REPO, EPIC)


def test_the_baseline_is_found_whatever_the_repos_casing(adopted):
    """CR 299: GitHub names are case-insensitive; a casing slip isn't "no baseline"."""
    res = adopted.edit("Acme/Widgets", EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr


def test_the_baseline_directory_is_named_in_lowercase(rig):
    """CR 314 (for 299): macOS ignores case, so only the name on disk shows it."""
    rig.issue(REPO, EPIC, body=BODY)
    assert rig.edit("Acme/Widgets", EPIC, [], "--adopt-live").returncode == 0
    assert [p.name for p in rig.state_dir.iterdir()] == ["acme"]
    assert [p.name for p in (rig.state_dir / "acme").iterdir()] == ["widgets"]


def test_repos_that_flatten_alike_keep_separate_baselines(rig):
    """CR 299: "a-b/c" and "a/b-c" were one directory."""
    for repo in ("a-b/c", "a/b-c"):
        rig.issue(repo, 1, body=f"- [ ] #2 in {repo}")
    assert rig.edit("a-b/c", 1, [], "--adopt-live").returncode == 0
    res = rig.edit("a/b-c", 1, [])
    assert res.returncode == 3 and "no baseline" in res.stderr


def test_an_empty_live_body_is_refused(rig):
    rig.issue(REPO, EPIC, body="")
    res = rig.edit(REPO, EPIC, [], "--adopt-live")
    assert res.returncode == 3
    assert "the live body is empty" in res.stderr


# ---------------------------------------------------------------- ticks


def test_tick_writes_reads_back_and_moves_the_baseline(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["written"] and s["readback"] == "matches"
    assert s["counts_before"] == {"open": 3, "done": 0, "disposed": 0}
    assert s["counts_after"] == {"open": 2, "done": 1, "disposed": 0}
    assert "- [x] #11 first thing" in adopted.body(REPO, EPIC)
    base = (
        adopted.state_dir / "acme" / "widgets" / "10" / "last-written.md"
    ).read_text()
    assert "- [x] #11" in base


def test_tick_is_idempotent(adopted):
    adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0
    s = summary(res)
    assert s.get("unchanged") and not s["written"]
    assert len(adopted.load()["patches"]) == 1


def test_a_cross_repo_ref_is_its_own_line(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "acme/gadgets#3"}])
    assert res.returncode == 0, res.stderr
    assert "- [x] acme/gadgets#3" in adopted.body(REPO, EPIC)
    assert "- [ ] #11" in adopted.body(REPO, EPIC)


def test_a_missing_anchor_writes_nothing(adopted):
    res = adopted.edit(
        REPO, EPIC, [{"op": "tick", "ref": "#11"}, {"op": "tick", "ref": "#99"}]
    )
    assert res.returncode == 3
    assert "#99" in res.stderr or "acme/widgets#99" in res.stderr
    assert "patches" not in adopted.load()


def test_tick_wants_a_checklist_item_not_a_table_row(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#13"}])
    assert res.returncode == 3
    assert "checklist item" in res.stderr


# ---------------------------------------------------------------- foreign edits


def test_a_foreign_tick_is_a_claim_until_accepted(adopted):
    adopted.issue(REPO, EPIC, body=BODY.replace("- [ ] #12", "- [x] #12"))
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3
    assert "acme/widgets#12" in res.stderr and "--accept-ticks" in res.stderr
    res = adopted.edit(
        REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--accept-ticks", "#12"
    )
    assert res.returncode == 0, res.stderr
    assert summary(res)["foreign_ticks"] == ["acme/widgets#12"]
    body = adopted.body(REPO, EPIC)
    assert "- [x] #11" in body and "- [x] #12" in body


def test_the_foreign_tick_refusal_prints_the_argument_to_pass(adopted):
    """#621 finding 4: "pass --accept-ticks" alone was taken as the bare flag,
    an argparse usage error. The refusal prints the whole argument."""
    body = BODY.replace("- [ ] #12", "- [x] #12").replace("- [ ] #11", "- [x] #11")
    adopted.issue(REPO, EPIC, body=body)
    res = adopted.edit(REPO, EPIC, [])
    assert res.returncode == 3, res.stderr
    assert "--accept-ticks 'acme/widgets#11,acme/widgets#12'" in res.stderr
    arg = re.search(r"--accept-ticks '([^']+)'", res.stderr).group(1)
    res = adopted.edit(REPO, EPIC, [], "--accept-ticks", arg)
    assert res.returncode == 0, res.stderr


def test_an_uppercase_foreign_tick_is_still_a_tick(adopted):
    """CR 254: GitHub's own UI writes [x], but [X] is a tick too."""
    adopted.issue(REPO, EPIC, body=BODY.replace("- [ ] #12", "- [X] #12"))
    res = adopted.edit(
        REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--accept-ticks", "#12"
    )
    assert res.returncode == 0, res.stderr
    assert summary(res)["foreign_ticks"] == ["acme/widgets#12"]


def test_accepting_a_tick_with_nothing_to_write_still_moves_the_baseline(adopted):
    """CR 295: or the same tick is a foreign claim again on every later run."""
    adopted.issue(REPO, EPIC, body=BODY.replace("- [ ] #12", "- [x] #12"))
    res = adopted.edit(REPO, EPIC, [], "--accept-ticks", "#12")
    assert res.returncode == 0 and summary(res).get("unchanged"), res.stderr
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr


def test_a_foreign_tick_with_a_reworded_line_is_an_edit_not_a_tick(adopted):
    """CR 295 (for 254): only a flip on an otherwise unchanged line is a tick."""
    adopted.issue(
        REPO, EPIC, body=BODY.replace("- [ ] #12 second thing", "- [x] #12 reworded")
    )
    res = adopted.edit(
        REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--accept-ticks", "#12"
    )
    assert res.returncode == 3 and "beyond box ticks" in res.stderr
    assert "+ - [x] #12 reworded" in res.stderr


def test_a_foreign_edit_beyond_ticks_is_refused_with_the_diff(adopted):
    adopted.issue(
        REPO, EPIC, body=BODY.replace("second thing", "second thing, rescoped")
    )
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3
    assert "+ - [ ] #12 second thing, rescoped" in res.stderr
    assert "patches" not in adopted.load()


def test_a_hard_line_break_survives_a_write(rig):
    """CR 244: the write is the live body with the ops applied, not a normalized copy."""
    rig.issue(
        REPO,
        EPIC,
        body=BODY.replace("# Burn-down\n", "# Burn-down\n\nIntro  \nsecond line\n"),
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert "Intro  \nsecond line" in body and "- [x] #11" in body


def test_trailing_whitespace_and_crlf_are_not_foreign_edits(adopted):
    adopted.issue(REPO, EPIC, body=BODY.rstrip("\n").replace("\n", "  \r\n"))
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr


# ---------------------------------------------------------------- operations


def test_header_injects_now(adopted):
    res = adopted.edit(
        REPO, EPIC, [{"op": "header", "field": "Last check-in", "value": "{now}"}]
    )
    assert res.returncode == 0, res.stderr
    assert re.search(
        r"- \*\*Last check-in:\*\* \d{4}-\d\d-\d\dT\d\d:\d\dZ$",
        adopted.body(REPO, EPIC),
        re.M,
    )


def test_the_header_takes_the_scans_time_and_watermark(adopted):
    """CR 248: Last check-in is when the scan looked, not when the write happened."""
    report = adopted.tmp / "scan.json"
    report.write_text(
        json.dumps(
            {
                "repo": REPO,
                "epic": EPIC,
                "now": "2026-10-14T18:03:27Z",
                "max_number": 13,
                "new_numbers": [],
                "updated_since": [],
            }
        )
    )
    ops = [
        {"op": "header", "field": "Last check-in", "value": "{checked}"},
        {"op": "header", "field": "Last issue seen", "value": "{last_seen}"},
    ]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 1 and "needs --scan" in res.stderr
    res = adopted.edit(REPO, EPIC, ops, "--scan", str(report))
    assert res.returncode == 0, res.stderr
    body = adopted.body(REPO, EPIC)
    assert "- **Last check-in:** 2026-10-14T18:03:27Z" in body
    assert "- **Last issue seen:** #13" in body
    flagged = adopted.tmp / "bool.json"
    flagged.write_text(
        json.dumps(
            {
                "repo": REPO,
                "epic": EPIC,
                "now": "2026-10-14T18:03:27Z",
                "max_number": True,
            }
        )
    )
    res = adopted.edit(REPO, EPIC, ops, "--scan", str(flagged))
    assert res.returncode == 1 and "max_number" in res.stderr  # CR 270
    other = adopted.tmp / "other.json"
    other.write_text(
        json.dumps(
            {"repo": REPO, "epic": 99, "now": "2026-10-14T18:03:27Z", "max_number": 1}
        )
    )
    res = adopted.edit(REPO, EPIC, ops, "--scan", str(other))
    assert res.returncode == 1 and "not a scan.sh report on this epic" in res.stderr


def test_an_empty_header_value_is_idempotent(adopted):
    """CR 251: the line is written without a trailing space, and once."""
    ops = [{"op": "header", "field": "Next", "value": ""}]
    assert summary(adopted.edit(REPO, EPIC, ops))["written"]
    assert "- **Next:**\n" in adopted.body(REPO, EPIC)
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0 and summary(res).get("unchanged")


def test_a_scans_new_issues_must_be_accounted_for_in_the_write(adopted):
    """CR 265: the report moves the watermark past them, so each is slotted or logged."""
    report = adopted.tmp / "scan.json"
    report.write_text(
        json.dumps(
            {
                "repo": REPO,
                "epic": EPIC,
                "now": "2026-10-14T18:03:27Z",
                "max_number": 14,
                "new_numbers": [
                    {"number": 14, "kind": "issue"},
                    {"number": 13, "kind": "pr"},
                ],
                "updated_since": [],
            }
        )
    )
    header = [{"op": "header", "field": "Last issue seen", "value": "{last_seen}"}]
    res = adopted.edit(REPO, EPIC, header, "--scan", str(report))
    assert res.returncode == 3 and "doesn't mention: #14" in res.stderr
    logged = header + [
        {"op": "log", "text": "{today}: 1 new (#14, out of epic). Next: #12."}
    ]
    res = adopted.edit(REPO, EPIC, logged, "--scan", str(report))
    assert res.returncode == 0, res.stderr


def _report(adopted, **fields):
    report = adopted.tmp / "scan.json"
    base = {
        "repo": REPO,
        "epic": EPIC,
        "now": "2026-10-14T18:03:27Z",
        "max_number": 14,
        "updated_since": [],
    }
    report.write_text(json.dumps({**base, **fields}))
    return str(report)


def test_an_issue_only_updated_since_shows_still_needs_accounting(adopted):
    """CR 276: a transfer keeps its old creation date, so the number walk can miss it."""
    report = _report(
        adopted,
        cursors={"watermark": 13},
        new_numbers=[],
        updated_since=[
            {"number": 14, "kind": "issue"},
            {"number": 12, "kind": "issue"},
        ],
    )
    ops = [{"op": "header", "field": "Last issue seen", "value": "{last_seen}"}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 3 and "doesn't mention: #14" in res.stderr
    # #5, below the watermark and nowhere in the body, needs no mention (CR 295).
    report = _report(
        adopted,
        cursors={"watermark": 13},
        new_numbers=[],
        updated_since=[{"number": 5, "kind": "issue"}, {"number": 14, "kind": "issue"}],
    )
    ops.append({"op": "log", "text": "{today}: #14 out of epic."})
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("flag", ["in_overlap", "recovered"])
def test_a_row_the_overlap_or_cross_check_brings_back_is_held_alike(adopted, flag):
    """#407 keeps CR 265's and CR 276's rule: a row above the old watermark
    must be mentioned, however the scan came to list it."""
    report = _report(
        adopted,
        cursors={"watermark": 13},
        new_numbers=[],
        updated_since=[{"number": 14, "kind": "issue", flag: True}],
    )
    ops = [{"op": "header", "field": "Last issue seen", "value": "{last_seen}"}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 3 and "doesn't mention: #14" in res.stderr
    ops.append({"op": "log", "text": "{today}: #14 out of epic."})
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 0, res.stderr


def test_with_no_watermark_an_old_issues_update_needs_no_mention(adopted):
    """CR 287: {last_seen} is refused, so nothing moves past #5; {checked} alone is fine."""
    report = _report(
        adopted,
        cursors={"watermark": None},
        new_numbers=None,
        updated_since=[{"number": 5, "kind": "issue"}],
    )
    ops = [{"op": "header", "field": "Last check-in", "value": "{checked}"}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize(
    "op",
    [
        {"op": "add-line", "section": "Tier 1", "line": "- **#14:** new follow-up"},
        {"op": "log", "text": "**{today}:** #14 out of epic"},
    ],
    ids=["bold-tier-line", "bold-log-line"],
)
def test_a_bold_led_line_still_mentions_its_ref(adopted, op):
    """CR 278: only the header's cursor lines are excluded."""
    report = _report(adopted, new_numbers=[{"number": 14, "kind": "issue"}])
    res = adopted.edit(REPO, EPIC, [op], "--scan", report)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("rows", [[15], "15", [{"number": "15"}]])
def test_a_malformed_report_row_is_a_usage_error(adopted, rows):
    """CR 282."""
    report = _report(adopted, new_numbers=rows)
    res = adopted.edit(REPO, EPIC, [], "--scan", report)
    assert res.returncode == 1 and "Traceback" not in res.stderr, res.stderr


@pytest.mark.parametrize("capped", ["listing updates", {"x": 1}])
def test_capped_must_be_a_list(adopted, capped):
    """CR 314 (for 302)."""
    report = _report(adopted, new_numbers=[], capped=capped)
    res = adopted.edit(REPO, EPIC, [], "--scan", report)
    assert res.returncode == 1 and "capped must be a list" in res.stderr, res.stderr


@pytest.mark.parametrize(
    "cursors", [{"watermark": "13"}, {"watermark": True}, ["x"], "abc"]
)
def test_malformed_report_cursors_are_a_usage_error(adopted, cursors):
    """CR 294."""
    report = _report(adopted, cursors=cursors, new_numbers=[])
    res = adopted.edit(REPO, EPIC, [], "--scan", report)
    assert res.returncode == 1 and "cursors must be" in res.stderr, res.stderr
    assert "Traceback" not in res.stderr


@pytest.mark.parametrize(
    "row",
    [{"number": 14, "kind": "pr"}, {"number": EPIC, "kind": "issue"}],
    ids=["a-pr", "the-epic-itself"],
)
def test_prs_and_the_epic_need_no_mention(adopted, row):
    """CR 285 (for 265): a PR isn't an issue to slot, and the epic is the body itself."""
    report = _report(adopted, new_numbers=[row])
    res = adopted.edit(
        REPO, EPIC, [{"op": "log", "text": "{today}: nothing new."}], "--scan", report
    )
    assert res.returncode == 0, res.stderr


def test_last_seen_needs_a_report_that_scanned_numbers(adopted):
    """CR 276: with new_numbers null, {last_seen} would set a watermark over unseen issues."""
    report = _report(adopted, new_numbers=None)
    ops = [{"op": "header", "field": "Last issue seen", "value": "{last_seen}"}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 1 and "scanned no numbers" in res.stderr


LEGACY = """\
Burn down the widget backlog.

## Tier 1

- [ ] #11 first thing
"""


def test_an_adopted_epic_comes_onto_the_template_without_a_hand_edit(rig):
    """CR 292: header adds a missing cursor line; add-section adds a section."""
    rig.issue(REPO, EPIC, body=LEGACY)
    ops = [
        {"op": "header", "field": "last check-in", "value": "{now}"},
        {"op": "header", "field": "Last issue seen", "value": "#14"},
        {
            "op": "add-section",
            "heading": "Order",
            "text": "Bugs first.",
            "before": "Tier 1",
        },
        {"op": "add-section", "heading": "Log", "text": "- [ ] #12 adopted"},
        {"op": "log", "text": "{today}: adopted."},
    ]
    res = rig.edit(REPO, EPIC, ops, "--adopt-live")
    assert res.returncode == 0, res.stderr
    assert summary(res)["counts_after"] == {"open": 2, "done": 0, "disposed": 0}
    body = rig.body(REPO, EPIC)
    assert re.fullmatch(
        r"Burn down the widget backlog\.\n\n"
        r"- \*\*Last check-in:\*\* \d{4}-\d\d-\d\dT\d\d:\d\dZ\n"
        r"- \*\*Last issue seen:\*\* #14\n\n"
        r"## Order\n\nBugs first\.\n\n## Tier 1\n\n- \[ \] #11 first thing\n\n"
        r"## Log\n\n- \[ \] #12 adopted\n- \d{4}-\d\d-\d\d: adopted\.\n",
        body,
    ), body
    again = [ops[1], ops[2]]
    res = rig.edit(REPO, EPIC, again)
    assert res.returncode == 0 and summary(res).get("unchanged"), res.stderr
    clash = [{"op": "add-section", "heading": "Order", "text": "Size first."}]
    assert rig.edit(REPO, EPIC, clash).returncode == 3


def test_add_section_before_a_subsection_takes_its_level(rig):
    """CR 305: a "##" before "### Tier 2" would end "## Tiers" there."""
    body = "## Tiers\n\n### Tier 1\n\n- [ ] #11 a\n\n### Tier 2\n\n- [ ] #12 b\n\n## Log\n\n- x\n"
    rig.issue(REPO, EPIC, body=body)
    ops = [
        {
            "op": "add-section",
            "heading": "Tier 1b",
            "text": "- [ ] #13 c",
            "before": "Tier 2",
        }
    ]
    res = rig.edit(REPO, EPIC, ops, "--adopt-live")
    assert res.returncode == 0, res.stderr
    assert "### Tier 1b\n\n- [ ] #13 c\n\n### Tier 2" in rig.body(REPO, EPIC)


@pytest.mark.parametrize(
    "body, heading",
    [
        ("# Tier 1\n\n- [ ] #11 a\n\n# Parked\n\n- #13 later\n", "# Log"),
        (BODY, "## Notes"),
        ("Intro only.\n", "## Notes"),
        (
            "Intro.\n\n## Children\n\n### Tier 1\n\n- [ ] #11 a\n\n### Tier 2\n\n- [ ] #12 b\n",
            "## Notes",
        ),
        ("# Burn-down\n\nIntro.\n", "## Notes"),
    ],
    ids=[
        "top-level-sections",
        "title-over-sections",
        "no-headings",
        "a-section-over-subsections",
        "a-lone-title",
    ],
)
def test_add_section_at_the_end_takes_the_sections_level(rig, body, heading):
    """CR 305: a "## Log" after "# Parked" would be Parked's, and replacing Parked deletes it."""
    rig.issue(REPO, EPIC, body=body)
    title = heading.lstrip("# ")
    ops = [{"op": "add-section", "heading": title, "text": "- 2026-10-14: adopted."}]
    res = rig.edit(REPO, EPIC, ops, "--adopt-live")
    assert res.returncode == 0, res.stderr
    assert rig.body(REPO, EPIC).endswith(f"\n{heading}\n\n- 2026-10-14: adopted.\n")


@pytest.mark.parametrize(
    "op",
    [
        {"op": "add-section", "heading": "Tier 2", "text": "- [ ] #11 copied"},
        {"op": "replace-section", "heading": "Log", "text": "- [ ] #11 copied"},
    ],
    ids=["add-section", "replace-section"],
)
def test_a_whole_section_cant_give_a_ref_a_second_line(adopted, op):
    """CR 307: two item lines for #11 make every later op on it ambiguous."""
    res = adopted.edit(REPO, EPIC, [op])
    assert res.returncode == 3 and "more than one line" in res.stderr, res.stderr
    assert "patches" not in adopted.load()


def test_moving_a_line_between_sections_in_one_call_is_fine(adopted):
    """CR 307: the count is compared, so a move keeps one line."""
    ops = [
        {
            "op": "replace-section",
            "heading": "Tier 1",
            "text": "- [ ] #12 second thing",
        },
        {"op": "add-section", "heading": "Tier 2", "text": "- [ ] #11 first thing"},
    ]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize(
    "body, want",
    [
        (
            BODY,
            "- **Next:** #12\n- **Last verified SHA:** abc1234\n\n## Tier 1",
        ),
        (
            "- **Next:** #12\n  - brief posted\n\n## Tier 1\n\n- [ ] #12 b\n",
            "- **Next:** #12\n  - brief posted\n- **Last verified SHA:** abc1234\n\n## Tier 1",
        ),
        (
            "**Goal:** ship\nthe widgets.\n\n## Tier 1\n\n- [ ] #12 b\n",
            "**Goal:** ship\nthe widgets.\n\n- **Last verified SHA:** abc1234\n\n## Tier 1",
        ),
        (
            "# Burn-down\n\nIntro.\n\n## Tier 1\n\n- [ ] #12 b\n",
            "# Burn-down\n\nIntro.\n\n- **Last verified SHA:** abc1234\n\n## Tier 1",
        ),
        (
            "Intro.\n\n## Children\n\n### Tier 1\n\n- [ ] #12 b\n",
            "Intro.\n\n- **Last verified SHA:** abc1234\n\n## Children",
        ),
        (
            "# Burn-down\n\nIntro.\n",
            "# Burn-down\n\nIntro.\n\n- **Last verified SHA:** abc1234\n",
        ),
        (
            "Intro.\n\n## Tier 1\n\n- [ ] #11 a\n  - **Next:** ask alice\n- [ ] #12 b\n",
            "Intro.\n\n- **Last verified SHA:** abc1234\n\n## Tier 1",
        ),
        (
            "- **#11:** first\n- **#12:** second\n\n## Log\n\n- x\n",
            "- **#12:** second\n\n- **Last verified SHA:** abc1234\n\n## Log",
        ),
        (
            "Intro.\n\n**Last check-in:** 2026-10-28T17:37Z\n\n"
            "- **Last issue seen:** #14\n- **Next:** #12\n\n## Tier 1\n\n- [ ] #12 b\n",
            "Intro.\n\n- **Last check-in:** 2026-10-28T17:37Z\n"
            "- **Last issue seen:** #14\n- **Next:** #12\n"
            "- **Last verified SHA:** abc1234\n\n## Tier 1",
        ),
        (
            "Intro.\n\n## Children\n\n- [ ] #12 b\n\n"
            "## Coordination\n\n**Last check-in:** 2026-10-15\n\nMore text.\n",
            "## Coordination\n\n- **Last check-in:** 2026-10-15\n"
            "- **Last verified SHA:** abc1234\n\nMore text.",
        ),
        (
            "Intro.\n\n**Last check-in:** 2026-10-15  \n**Next:** #12\n\n"
            "**Milestones**\n\n- **M1:** soak\n- **M2:** ship\n\n## Tier 1\n\n- [ ] #12 b\n",
            "Intro.\n\n- **Last check-in:** 2026-10-15\n- **Next:** #12\n"
            "- **Last verified SHA:** abc1234\n\n**Milestones**\n\n"
            "- **M1:** soak\n- **M2:** ship\n\n## Tier 1",
        ),
    ],
    ids=[
        "fields-under-a-title",
        "field-with-sub-bullets",
        "bold-led-paragraph",
        "title-no-fields",
        "a-section-over-subsections",
        "a-lone-title",
        "a-checklist-items-nested-field",
        "tier-lines-are-no-header",
        "a-paragraph-cursor-over-the-list",
        "a-paragraph-cursor-in-a-section",
        "a-paragraph-cursor-over-an-unrelated-list",
    ],
)
def test_a_new_header_line_joins_the_header_block(rig, body, want):
    """CR 308: never inside a paragraph, between a field and its sub-bullets, or above a title.

    #399: a paragraph cursor line anchors too, and becomes a list item first.
    """
    rig.issue(REPO, EPIC, body=body)
    ops = [{"op": "header", "field": "Last verified SHA", "value": "abc1234"}]
    res = rig.edit(REPO, EPIC, ops, "--adopt-live")
    assert res.returncode == 0, res.stderr
    assert want in rig.body(REPO, EPIC), rig.body(REPO, EPIC)


def _header(rig, body, ops):
    rig.issue(REPO, EPIC, body=body)
    return rig.edit(REPO, EPIC, ops, "--adopt-live")


def test_setting_a_paragraph_cursor_converges_the_header(rig):
    """#399 shape A, as CannObserv/broker#80 has it: one tight list, once."""
    body = (
        "Intro.\n\n**Last check-in:** 2026-10-28T17:37Z\n\n"
        "- **Last issue seen:** #14\n- **Next:** #12\n\n## Tier 1\n\n- [ ] #12 b\n"
    )
    ops = [{"op": "header", "field": "Last check-in", "value": "2026-10-29T09:00Z"}]
    res = _header(rig, body, ops)
    assert res.returncode == 0, res.stderr
    assert summary(res)["notes"] == [
        "op 1 (header): the header paragraph at line 3 became a list"
    ]
    assert rig.body(REPO, EPIC).startswith(
        "Intro.\n\n- **Last check-in:** 2026-10-29T09:00Z\n"
        "- **Last issue seen:** #14\n- **Next:** #12\n\n## Tier 1"
    ), rig.body(REPO, EPIC)
    res = rig.edit(REPO, EPIC, ops)
    assert res.returncode == 0 and summary(res).get("unchanged"), res.stderr


def test_any_header_op_converges_the_header(rig):
    """#399, finding 141: a header op on another field converges the paragraph too."""
    body = (
        "**Last check-in:** 2026-10-28\n\n- **Next:** #12\n\n## Tier 1\n\n- [ ] #12 b\n"
    )
    res = _header(rig, body, [{"op": "header", "field": "Next", "value": "#12"}])
    assert res.returncode == 0, res.stderr
    assert rig.body(REPO, EPIC).startswith(
        "- **Last check-in:** 2026-10-28\n- **Next:** #12\n\n## Tier 1"
    ), rig.body(REPO, EPIC)


def test_a_converged_paragraph_drops_its_hard_breaks(rig):
    """#399: two trailing spaces, or a "\\", would show in an item.

    An escaped "\\\\" is no break, and neither is a last line's "\\" (CR 938).
    """
    body = (
        "**Last check-in:** 2026-10-28  \n**Protocol:** gregoryfoster/skills#348\\\n"
        "**Path:** C:\\\\\n**Next:** #11\n**Last issue seen:** #14 \\\n\n"
        "## Tier 1\n\n- [ ] #12 b\n"
    )
    res = _header(rig, body, [{"op": "header", "field": "Next", "value": "#12"}])
    assert res.returncode == 0, res.stderr
    assert rig.body(REPO, EPIC).startswith(
        "- **Last check-in:** 2026-10-28\n- **Protocol:** gregoryfoster/skills#348\n"
        "- **Path:** C:\\\\\n- **Next:** #12\n- **Last issue seen:** #14 \\\n\n"
        "## Tier 1"
    ), rig.body(REPO, EPIC)


@pytest.mark.parametrize(
    "para, why",
    [
        ("**Last check-in:** 2026-10-28\nsee the log", "'see the log'"),
        ("**Last check-in:** 2026-10-28\n---", "the '---' under it"),
        ("**Last check-in:** 2026-10-28\n  **Next:** #12", "'**Next:** #12'"),
    ],
    ids=["a-plain-line", "a-setext-heading", "an-indented-field"],
)
def test_a_paragraph_that_cant_converge_stays_and_says_so(rig, para, why):
    """#399: no op rewrites a paragraph above the first heading (#413), so no refusal.

    The set still lands in place, and a new field goes right below the
    paragraph, not into some other list.
    """
    body = f"{para}\n\n- **M1:** soak\n\n## Tier 1\n\n- [ ] #12 b\n"
    ops = [
        {"op": "header", "field": "Last check-in", "value": "2026-10-29"},
        {"op": "header", "field": "Last verified SHA", "value": "abc1234"},
    ]
    res = _header(rig, body, ops)
    assert res.returncode == 0, res.stderr
    notes = summary(res)["notes"]
    assert len(notes) == 1 and why in notes[0] and "stays a paragraph" in notes[0]
    want = para.replace("2026-10-28", "2026-10-29")
    assert rig.body(REPO, EPIC).startswith(
        f"{want}\n\n- **Last verified SHA:** abc1234\n\n- **M1:** soak"
    ), rig.body(REPO, EPIC)


def test_a_paragraph_that_cant_converge_is_noted_once(rig):
    """CR 939: an op that moves the paragraph doesn't make a second header op note it again."""
    body = "## Tier 1\n\n- [ ] #11 a\n\n## Coordination\n\n**Last check-in:** 2026-10-28\nplain\n"
    ops = [
        {"op": "header", "field": "Last check-in", "value": "2026-10-29"},
        {"op": "add-line", "section": "Tier 1", "line": "- [ ] #12 b"},
        {"op": "header", "field": "Last check-in", "value": "2026-10-30"},
    ]
    res = _header(rig, body, ops)
    assert res.returncode == 0, res.stderr
    assert summary(res)["notes"] == [
        "op 1 (header): the paragraph holding '**Last check-in:**' stays a"
        " paragraph: 'plain' can't become a list item"
    ]


def test_an_unconvertible_paragraph_is_named_by_its_cursor_field(rig):
    """CR 945: not by a field line above it that no script reads."""
    body = "**Goal:** ship\n**Last check-in:** 2026-10-28\nplain\n\n## Tier 1\n\n- [ ] #11 a\n"
    ops = [{"op": "header", "field": "Last check-in", "value": "2026-10-29"}]
    res = _header(rig, body, ops)
    assert res.returncode == 0, res.stderr
    assert summary(res)["notes"] == [
        "op 1 (header): the paragraph holding '**Last check-in:**' stays a"
        " paragraph: 'plain' can't become a list item"
    ]


def test_an_unrelated_list_keeps_its_gap(rig):
    """#399: joining the cursors to the Milestones list was finding 140's defect."""
    body = (
        "**Last check-in:** 2026-10-28\n\n- **M1:** soak\n\n## Tier 1\n\n- [ ] #12 b\n"
    )
    ops = [{"op": "header", "field": "Next", "value": "#12"}]
    res = _header(rig, body, ops)
    assert res.returncode == 0, res.stderr
    assert rig.body(REPO, EPIC).startswith(
        "- **Last check-in:** 2026-10-28\n- **Next:** #12\n\n- **M1:** soak\n\n## Tier 1"
    ), rig.body(REPO, EPIC)


@pytest.mark.parametrize(
    "section, why, reversed_code",
    [
        ("Moved.", "0 '**Last check-in:**' lines remain", 0),
        ("**Last check-in:** 2026-10-01", "it reads '2026-10-01'", 0),
        (
            "**Last check-in:** 2026-10-29\n\n- **Last check-in:** 2026-10-29",
            "2 '**Last check-in:**' lines remain",
            3,
        ),
    ],
    ids=["deleted", "overwritten", "copied"],
)
def test_a_later_op_cant_undo_a_header_op(rig, section, why, reversed_code):
    """#399 shape D: replace-section after the header ops removed the cursors, exit 0."""
    body = (
        "Intro.\n\n## Coordination\n\n- **Last check-in:** 2026-10-15\n"
        "- **Next:** #12\n\n## Tier 1\n\n- [ ] #12 b\n"
    )
    ops = [
        {"op": "header", "field": "Last check-in", "value": "2026-10-29"},
        {"op": "replace-section", "heading": "Coordination", "text": section},
    ]
    res = _header(rig, body, ops)
    assert res.returncode == 3, res.stderr
    assert "op 1 (header) set Last check-in to '2026-10-29'" in res.stderr
    assert why in res.stderr and "section ops before header ops" in res.stderr
    assert not (rig.state_dir / "acme" / "widgets" / "10" / "last-written.md").exists()
    # Section first, as the refusal advises: the header op then sees the
    # result, and a copy is refused by the op's own count.
    res = _header(rig, body, ops[::-1])
    assert res.returncode == reversed_code, res.stderr
    if reversed_code:
        assert "want exactly one" in res.stderr
    else:
        assert "- **Last check-in:** 2026-10-29\n" in rig.body(REPO, EPIC)


def test_header_adds_only_a_cursor_field(adopted):
    """CR 292: a typo'd field would make a line no script reads."""
    ops = [{"op": "header", "field": "Last chek-in", "value": "x"}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 3 and "want exactly one" in res.stderr


@pytest.mark.parametrize(
    "fields, why",
    [
        ({"new_numbers": [], "capped": ["listing new numbers"]}, "page cap"),
        ({"new_numbers": [], "updated_since": None}, "no since"),
    ],
    ids=["number-walk-capped", "no-updated-since"],
)
def test_last_seen_needs_a_complete_report(adopted, fields, why):
    """CR 302: either gap lets the watermark move past an issue nobody saw."""
    report = _report(adopted, **fields)
    ops = [{"op": "header", "field": "Last issue seen", "value": "{last_seen}"}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 1 and why in res.stderr, res.stderr
    ops = [{"op": "header", "field": "Last check-in", "value": "{checked}"}]
    assert adopted.edit(REPO, EPIC, ops, "--scan", report).returncode == 0


@pytest.mark.parametrize(
    "capped, field, refused",
    [
        (["listing updates"], "Last check-in", True),
        (["listing updates"], "Last issue seen", True),
        (["reading new comments"], "Last check-in", True),
        (["reading the epic's new comments"], "Last check-in", True),
        (["reading new comments"], "Last issue seen", False),
    ],
)
def test_a_capped_updates_or_comments_listing_holds_the_cursors(
    adopted, capped, field, refused
):
    """CR 306: the cut-off rows are exactly the ones the next window would skip."""
    report = _report(adopted, new_numbers=[], capped=capped)
    value = "{checked}" if field == "Last check-in" else "{last_seen}"
    ops = [{"op": "header", "field": field, "value": value}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == (1 if refused else 0), res.stderr
    if refused:
        assert "page cap" in res.stderr


def test_log_appends_at_the_end_of_its_section_once(adopted):
    ops = [{"op": "log", "text": "{today}: #11 closed. No new issues. Next: #12."}]
    assert adopted.edit(REPO, EPIC, ops).returncode == 0
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0 and summary(res).get("unchanged")
    body = adopted.body(REPO, EPIC)
    assert body.count("#11 closed") == 1
    assert body.rstrip().endswith("Next: #12.")


def test_add_line_lands_in_its_section_and_refuses_a_duplicate_ref(adopted):
    res = adopted.edit(
        REPO,
        EPIC,
        [{"op": "add-line", "section": "Tier 1", "line": "- [ ] #14 a follow-up"}],
    )
    assert res.returncode == 0, res.stderr
    body = adopted.body(REPO, EPIC)
    # After the section's last line, before its trailing blank (CR 295).
    assert (
        "- [ ] acme/gadgets#3 upstream fix\n- [ ] #14 a follow-up\n\n## Parked" in body
    )
    assert summary(res)["counts_after"]["open"] == 4
    res = adopted.edit(
        REPO, EPIC, [{"op": "add-line", "section": "Tier 1", "line": "- [ ] #14 again"}]
    )
    assert res.returncode == 3 and "already has a line" in res.stderr


def test_add_line_after_a_ref_keeps_that_refs_sub_bullets(rig):
    """CR 250: the new item goes after #12's indented notes, not between them."""
    rig.issue(
        REPO,
        EPIC,
        body=BODY.replace(
            "- [ ] #12 second thing\n", "- [ ] #12 second thing\n  - verify on dev\n"
        ),
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(
        REPO,
        EPIC,
        [{"op": "add-line", "after_ref": "#12", "line": "- [ ] #14 follow-up"}],
    )
    assert res.returncode == 0, res.stderr
    assert (
        "- [ ] #12 second thing\n  - verify on dev\n- [ ] #14 follow-up\n"
        in rig.body(REPO, EPIC)
    )


def test_add_line_wont_add_a_third_line_for_an_ambiguous_ref(rig):
    """CR 252."""
    rig.issue(
        REPO,
        EPIC,
        body=BODY.replace(
            "- [ ] #12 second thing\n", "- [ ] #12 second thing\n- [ ] #12 again\n"
        ),
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(
        REPO, EPIC, [{"op": "add-line", "section": "Tier 1", "line": "- [ ] #12 third"}]
    )
    assert res.returncode == 3 and "ambiguous" in res.stderr


def test_add_line_after_a_ref_spans_blank_lines_in_its_block(rig):
    """CR 266: a blank line between sub-bullets doesn't end #12's block."""
    rig.issue(
        REPO,
        EPIC,
        body=BODY.replace(
            "- [ ] #12 second thing\n",
            "- [ ] #12 second thing\n  - sub a\n\n  - sub b\n",
        ),
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(
        REPO,
        EPIC,
        [{"op": "add-line", "after_ref": "#12", "line": "- [ ] #14 follow-up"}],
    )
    assert res.returncode == 0, res.stderr
    assert "  - sub a\n\n  - sub b\n- [ ] #14 follow-up\n" in rig.body(REPO, EPIC)


def test_add_line_without_a_ref_is_idempotent_despite_trailing_spaces(adopted):
    """CR 280."""
    assert (
        adopted.edit(
            REPO, EPIC, [{"op": "add-line", "section": "Tier 1", "line": "plain note"}]
        ).returncode
        == 0
    )
    res = adopted.edit(
        REPO, EPIC, [{"op": "add-line", "section": "Tier 1", "line": "plain note  "}]
    )
    assert res.returncode == 0 and summary(res).get("unchanged")
    assert adopted.body(REPO, EPIC).count("plain note") == 1


def test_a_paragraph_after_a_blank_line_needs_the_content_column(rig):
    """CR 283: " note" (one space) after a blank line isn't part of #12's item."""
    rig.issue(
        REPO,
        EPIC,
        body=BODY.replace(
            "- [ ] #12 second thing\n",
            "- [ ] #12 second thing\n  - sub\n\n not the item's\n",
        ),
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(
        REPO,
        EPIC,
        [{"op": "add-line", "after_ref": "#12", "line": "- [ ] #14 follow-up"}],
    )
    assert res.returncode == 0, res.stderr
    assert "  - sub\n- [ ] #14 follow-up\n\n not the item's\n" in rig.body(REPO, EPIC)


def test_a_tab_indented_sub_line_belongs_to_its_item(rig):
    """CR 285 (for 266): a tab counts as indentation."""
    rig.issue(
        REPO,
        EPIC,
        body=BODY.replace(
            "- [ ] #12 second thing\n", "- [ ] #12 second thing\n\tdetail\n"
        ),
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(
        REPO,
        EPIC,
        [{"op": "add-line", "after_ref": "#12", "line": "- [ ] #14 follow-up"}],
    )
    assert res.returncode == 0, res.stderr
    assert "\tdetail\n- [ ] #14 follow-up\n" in rig.body(REPO, EPIC)


def test_set_line_and_replace_section_keep_the_callers_hard_breaks(adopted):
    """CR 285 (for 274): caller text keeps its trailing spaces."""
    ops = [
        {"op": "set-line", "ref": "#12", "line": "- [ ] #12 two lines  "},
        {"op": "replace-section", "heading": "Parked", "text": "first  \nsecond"},
    ]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    body = adopted.body(REPO, EPIC)
    assert "- [ ] #12 two lines  \n" in body and "first  \nsecond" in body


def test_set_line_must_keep_its_ref(adopted):
    res = adopted.edit(
        REPO, EPIC, [{"op": "set-line", "ref": "#12", "line": "- [ ] #11 oops"}]
    )
    assert res.returncode == 3
    res = adopted.edit(
        REPO,
        EPIC,
        [
            {
                "op": "set-line",
                "ref": "#12",
                "line": "- [ ] #12 dependency met: smaller now",
            }
        ],
    )
    assert res.returncode == 0, res.stderr


def test_a_note_that_is_a_substring_of_the_line_is_still_added(adopted):
    """CR 253."""
    res = adopted.edit(REPO, EPIC, [{"op": "note", "ref": "#12", "text": "second"}])
    assert res.returncode == 0 and summary(res)["written"], res.stderr
    assert "- [ ] #12 second thing · second\n" in adopted.body(REPO, EPIC)
    res = adopted.edit(REPO, EPIC, [{"op": "note", "ref": "#12", "text": "second"}])
    assert summary(res).get("unchanged")


def test_a_note_equal_to_the_lines_last_word_is_still_added(adopted):
    """CR 339 (for #405): the last word isn't the last field, so "thing" is new.

    Before #405 the check was the line's end after a space, and read it as there.
    """
    op = {"op": "note", "ref": "#12", "text": "thing"}
    res = adopted.edit(REPO, EPIC, [op])
    assert res.returncode == 0 and summary(res)["written"], res.stderr
    assert "- [ ] #12 second thing · thing\n" in adopted.body(REPO, EPIC)
    assert summary(adopted.edit(REPO, EPIC, [op])).get("unchanged")


def test_a_note_starts_its_own_field_on_an_item_and_a_bullet(rig):
    """#405: a bare-space join ran the note into the line's last field."""
    rig.issue(
        REPO, EPIC, body=BODY.replace("- [ ] #12 second thing\n", "- #12 a bullet\n")
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    ops = [
        {"op": "note", "ref": "#11", "text": "Shipped 1a2b3c4..5d6e7f8."},
        {"op": "note", "ref": "#12", "text": "Decided: one PR."},
    ]
    res = rig.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    out = rig.body(REPO, EPIC)
    assert "- [ ] #11 first thing · Shipped 1a2b3c4..5d6e7f8.\n" in out
    assert "- #12 a bullet · Decided: one PR.\n" in out
    assert summary(rig.edit(REPO, EPIC, ops)).get("unchanged")


def test_a_note_equal_to_the_lines_last_field_reads_as_present(rig):
    """#405, for CR 253: the note is the last " · " field, so "S" on "· S" is there."""
    rig.issue(
        REPO, EPIC, body=BODY.replace("#12 second thing\n", "#12 second thing · S\n")
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#12", "text": "S"}])
    assert summary(res).get("unchanged"), res.stderr


def test_a_note_led_by_a_separator_gets_no_second_one(adopted):
    """#405: notes written before the editor added " · " led with it by hand."""
    led = {"op": "note", "ref": "#12", "text": "· Brief posted."}
    res = adopted.edit(REPO, EPIC, [led])
    assert res.returncode == 0, res.stderr
    assert "- [ ] #12 second thing · Brief posted.\n" in adopted.body(REPO, EPIC)
    for text in ("· Brief posted.", "Brief posted.", "·Brief posted."):
        op = {"op": "note", "ref": "#12", "text": text}
        assert summary(adopted.edit(REPO, EPIC, [op])).get("unchanged"), text


ITEM_12, ROW_13 = "- [ ] #12 second thing", "| #13 | when the SDK ships |"


@pytest.mark.parametrize(
    "ref, old, line, text, want",
    [
        ("#12", ITEM_12, "- [ ] #12 a ·", "later", "- [ ] #12 a · later"),
        # CR 340: both rules at once, where a doubled "· ·" would come from.
        ("#12", ITEM_12, "- [ ] #12 a ·", "· later", "- [ ] #12 a · later"),
        ("#13", ROW_13, "| #13 | sdk · |", "later", "| #13 | sdk · later |"),
        ("#13", ROW_13, "| #13 | |", "later", "| #13 | later |"),
    ],
)
def test_a_note_where_a_field_already_starts_takes_no_separator(
    rig, ref, old, line, text, want
):
    """#405: after a trailing separator, or in a row's empty last cell."""
    rig.issue(REPO, EPIC, body=BODY.replace(old + "\n", line + "\n"))
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    op = {"op": "note", "ref": ref, "text": text}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert "\n" + want + "\n" in rig.body(REPO, EPIC)
    assert summary(rig.edit(REPO, EPIC, [op])).get("unchanged")


def test_a_note_that_is_only_a_separator_is_refused(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "note", "ref": "#12", "text": " · "}])
    assert res.returncode == 3 and "non-empty" in res.stderr


def test_note_on_a_table_row_lands_inside_the_last_cell(adopted):
    """CR 286: GFM drops a cell past the header's count, so the note would vanish."""
    op = {"op": "note", "ref": "#13", "text": "(re-read {today})"}
    res = adopted.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert re.search(
        r"^\| #13 \| when the SDK ships · \(re-read \d{4}-\d\d-\d\d\) \|$",
        adopted.body(REPO, EPIC),
        re.M,
    )
    assert summary(adopted.edit(REPO, EPIC, [op])).get("unchanged")


def test_a_note_on_a_row_without_a_closing_pipe_ends_the_row(rig):
    rig.issue(
        REPO, EPIC, body=BODY.replace("| #13 | when the SDK ships |", "| #13 | sdk")
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#13", "text": "later"}])
    assert res.returncode == 0, res.stderr
    assert "\n| #13 | sdk · later\n" in rig.body(REPO, EPIC)


def test_a_row_ending_in_an_escaped_pipe_has_no_closing_pipe(rig):
    """CR 314 (for 286): "\\|" is cell text, so the note goes after it."""
    rig.issue(
        REPO, EPIC, body=BODY.replace("| #13 | when the SDK ships |", "| #13 | a \\|")
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#13", "text": "later"}])
    assert res.returncode == 0, res.stderr
    assert "\n| #13 | a \\| · later\n" in rig.body(REPO, EPIC)


def test_a_note_on_a_row_refuses_a_bare_pipe(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "note", "ref": "#13", "text": "a | b"}])
    assert res.returncode == 3 and "\\|" in res.stderr
    res = adopted.edit(REPO, EPIC, [{"op": "note", "ref": "#13", "text": "a \\| b"}])
    assert res.returncode == 0, res.stderr


def test_replace_section_counts_its_boxes(adopted):
    res = adopted.edit(
        REPO,
        EPIC,
        [
            {
                "op": "replace-section",
                "heading": "Tier 1",
                "text": "- [x] #11 done\n- [ ] #12 next",
            }
        ],
    )
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["counts_after"] == {"open": 1, "done": 1, "disposed": 0}
    assert "acme/gadgets#3" not in adopted.body(REPO, EPIC)


def test_adopt_live_with_ops_writes_on_the_adopted_body(rig):
    """CR 264: first use can adopt and edit in one call."""
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--adopt-live")
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["adopted_live"] and s["written"] and s["readback"] == "matches"
    base = (rig.state_dir / "acme" / "widgets" / "10" / "last-written.md").read_text()
    assert "- [x] #11" in base


def test_replace_section_at_the_end_of_the_body(adopted):
    """CR 264: the last section has no following heading; the edit stays idempotent."""
    ops = [
        {"op": "replace-section", "heading": "Log", "text": "- 2026-10-14: rewritten."}
    ]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    assert adopted.body(REPO, EPIC).endswith("## Log\n\n- 2026-10-14: rewritten.\n")
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0 and summary(res).get("unchanged")


# ---------------------------------------------------------------- the block model (#408, #413, #429)

# CannObserv/watcher#368's shape (#408): prose under "## Coordination", then
# three subsections, with the whole checklist under the last.
WATCHER = """\
# Watcher burn-down

- **Last check-in:** 2026-10-15T09:00Z

## Coordination

Old prose about the run.

### Child epics

- acme/gadgets#3 the SDK epic

### Cutover

Cut over after the soak.

### Issues

- [ ] #11 first thing
- [x] #12 second thing

## Log

- 2026-10-15: adopted.
"""


def _on(rig, body):
    rig.issue(REPO, EPIC, body=body)
    res = rig.edit(REPO, EPIC, [], "--adopt-live")
    assert res.returncode == 0, res.stderr
    return rig


def test_408_replace_section_refuses_a_span_holding_subsections(rig):
    """#408, verbatim: replacing only the Coordination prose would have deleted
    the checklist under ### Issues."""
    _on(rig, WATCHER)
    op = {"op": "replace-section", "heading": "Coordination", "text": "New prose."}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 3, res.stderr
    assert "'Child epics', 'Cutover', 'Issues'" in res.stderr
    assert '"scope": "tree"' in res.stderr
    assert rig.body(REPO, EPIC) == WATCHER and "patches" not in rig.load()


def test_408_scope_tree_replaces_the_whole_subtree(rig):
    _on(rig, WATCHER)
    text = "New prose.\n\n### Issues\n\n- [ ] #11 first thing\n- [x] #12 second thing"
    op = {"op": "replace-section", "heading": "Coordination", "text": text}
    res = rig.edit(REPO, EPIC, [dict(op, scope="tree")])
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert "## Coordination\n\nNew prose.\n\n### Issues\n\n- [ ] #11" in body
    assert "Cutover" not in body and "Old prose" not in body
    assert summary(res)["counts_after"] == summary(res)["counts_before"]


def test_408_a_leaf_section_and_the_other_section_ops_keep_their_meaning(rig):
    """The refusal is replace-section's alone: add-line, log and add-section
    still read a "##" span with its subsections."""
    _on(rig, WATCHER)
    ops = [
        {"op": "replace-section", "heading": "Cutover", "text": "Cut over now."},
        {"op": "add-line", "section": "Coordination", "line": "- [ ] #13 tail"},
        {"op": "log", "text": "2026-10-16: tidied."},
    ]
    res = rig.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert "### Cutover\n\nCut over now.\n\n### Issues" in body
    assert "- [x] #12 second thing\n- [ ] #13 tail\n\n## Log" in body


@pytest.mark.parametrize("scope", ["own", "Tree", ""])
def test_408_scope_takes_only_tree(adopted, scope):
    op = {"op": "replace-section", "heading": "Log", "text": "x", "scope": scope}
    res = adopted.edit(REPO, EPIC, [op])
    assert res.returncode == 1 and "scope" in res.stderr, res.stderr


# CannObserv/processor#24's shape (#413): a time in a heading, an intro that
# can't be reached, and #404's Tier 2 heading that outgrew its name.
PROCESSOR = """\
# Processor burn-down

The protocol is `burning-down-an-epic`, a draft.

- **Last check-in:** 2026-10-15T15:01Z
- **Next:** #12

## Tier 2 — editor defects this run meets

- [ ] #11 first thing

## Measured state (2026-10-15T15:01Z)

- 3 open, measured 2026-10-15T15:01Z.

## Log

- 2026-10-15: adopted.
"""


def test_413_rename_section_and_set_preamble_reach_the_frozen_text(rig):
    """#413, verbatim: the stale time in a heading, #404's Tier 2 name, and the
    intro that calls the protocol a draft."""
    _on(rig, PROCESSOR)
    ops = [
        {
            "op": "rename-section",
            "heading": "Measured state (2026-10-15T15:01Z)",
            "to": "Measured state",
        },
        {
            "op": "rename-section",
            "heading": "Tier 2 — editor defects this run meets",
            "to": "Tier 2 — editor and scanner defects",
        },
        {"op": "set-preamble", "text": "The protocol is the coordinating-epics skill."},
    ]
    res = rig.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert body.startswith(
        "# Processor burn-down\n\nThe protocol is the coordinating-epics skill.\n\n"
        "- **Last check-in:** 2026-10-15T15:01Z\n- **Next:** #12\n\n"
        "## Tier 2 — editor and scanner defects\n"
    ), body
    assert "\n## Measured state\n\n- 3 open" in body
    res = rig.edit(REPO, EPIC, ops)  # done once, the same ops change nothing
    assert res.returncode == 0 and summary(res).get("unchanged"), res.stderr


def test_413_rename_section_keeps_the_level_and_refuses_a_taken_name(rig):
    _on(rig, WATCHER)
    op = {"op": "rename-section", "heading": "Cutover", "to": "Issues"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 3 and "already a heading" in res.stderr, res.stderr
    op = {"op": "rename-section", "heading": "Cutover", "to": "Go-live"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert "\n### Go-live\n\nCut over" in rig.body(REPO, EPIC)
    op = {"op": "rename-section", "heading": "Nowhere", "to": "Else"}
    assert rig.edit(REPO, EPIC, [op]).returncode == 3
    op = {"op": "rename-section", "heading": "Log", "to": "watcher#348 log"}
    res = rig.edit(REPO, EPIC, [op])  # the new heading is a changed line: linted
    assert res.returncode == 3 and "short ref" in res.stderr, res.stderr


@pytest.mark.parametrize(
    "body, want",
    [
        (BODY, "# Burn-down\n\nNew intro.\n\n- **Last check-in:**"),
        ("Old intro.\n\n## Tier 1\n\n- [ ] #11 a\n", "New intro.\n\n## Tier 1\n"),
        (
            "# T\n\nOld.\n\n**Last check-in:** 2026-10-15\n\n## Tier 1\n\n- [ ] #11 a\n",
            "# T\n\nNew intro.\n\n**Last check-in:** 2026-10-15\n\n## Tier 1",
        ),
        (
            "# T\n\nOld.\n\n- **Status:** live\n- **Next:** #11\n\n## Tier 1\n\n- [ ] #11 a\n",
            "# T\n\nNew intro.\n\n- **Status:** live\n",
        ),
    ],
    ids=["title-then-header", "no-title", "paragraph-header", "header-list"],
)
def test_413_set_preamble_stops_at_the_header_or_the_first_section(rig, body, want):
    _on(rig, body)
    res = rig.edit(REPO, EPIC, [{"op": "set-preamble", "text": "New intro."}])
    assert res.returncode == 0, res.stderr
    assert rig.body(REPO, EPIC).startswith(want), rig.body(REPO, EPIC)


@pytest.mark.parametrize(
    "text, why",
    [
        ("Intro.\n\n- **Last check-in:** 2026-10-16", "cursor line"),
        ("Intro.\n\n## Tier 0", "heading"),
        ("Intro, see watcher#348.", "short ref"),
    ],
    ids=["cursor", "heading", "lint"],
)
def test_413_set_preamble_refuses_what_isnt_a_preamble(rig, text, why):
    _on(rig, PROCESSOR)
    res = rig.edit(REPO, EPIC, [{"op": "set-preamble", "text": text}])
    assert res.returncode == 3 and why in res.stderr, res.stderr
    assert rig.body(REPO, EPIC) == PROCESSOR


def test_413_an_empty_preamble_removes_it(rig):
    _on(rig, PROCESSOR)
    res = rig.edit(REPO, EPIC, [{"op": "set-preamble", "text": ""}])
    assert res.returncode == 0, res.stderr
    assert rig.body(REPO, EPIC).startswith(
        "# Processor burn-down\n\n- **Last check-in:**"
    )


# The private run in #428 (#429): a stale "Open: …" sub-bullet under a child.
SUBLINES = """\
# Burn-down

- **Last check-in:** 2026-10-17T09:00Z

## Tier 1

- [ ] #11 first thing
- [ ] #12 backups
  - Open: backup run due 2026-10-17
  - Open: restore drill
    - drill notes
  - [ ] verify the off-site copy
- [ ] #13 third thing

## Log

- 2026-10-17: adopted.
"""


def test_429_set_subline_changes_one_sub_bullet(rig):
    """#429, verbatim: its suggested op on its own example."""
    _on(rig, SUBLINES)
    op = {
        "op": "set-subline",
        "ref": "#12",
        "match": "Open: backup",
        "line": "  - Done: backup ran 2026-10-17",
    }
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert (
        "- [ ] #12 backups\n  - Done: backup ran 2026-10-17\n  - Open: restore" in body
    )
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0 and summary(res).get("unchanged"), res.stderr


def test_429_set_subline_refuses_zero_or_several_matches(rig):
    _on(rig, SUBLINES)
    base = {"op": "set-subline", "ref": "#12", "line": "  - x"}
    res = rig.edit(REPO, EPIC, [dict(base, match="Open:")])
    assert res.returncode == 3 and "2 sub-bullets" in res.stderr, res.stderr
    res = rig.edit(REPO, EPIC, [dict(base, match="Closed:")])
    assert res.returncode == 3 and "no sub-bullet" in res.stderr, res.stderr
    res = rig.edit(REPO, EPIC, [dict(base, ref="#11", match="Open:")])
    assert res.returncode == 3 and "no sub-bullet" in res.stderr, res.stderr


def test_429_an_empty_line_removes_the_sub_bullet_and_its_own_block(rig):
    _on(rig, SUBLINES)
    op = {"op": "set-subline", "ref": "#12", "match": "Open: restore", "line": ""}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert "restore" not in body and "drill notes" not in body
    assert "  - Open: backup run due 2026-10-17\n  - [ ] verify" in body


def test_429_a_boxed_sub_bullet_keeps_the_counts_right(rig):
    _on(rig, SUBLINES)
    op = {
        "op": "set-subline",
        "ref": "#12",
        "match": "verify the off-site",
        "line": "  - [x] verify the off-site copy",
    }
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert summary(res)["counts_after"] == {"open": 3, "done": 1, "disposed": 0}
    op = {"op": "set-subline", "ref": "#12", "match": "[x] verify", "line": ""}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert summary(res)["counts_after"] == {"open": 3, "done": 0, "disposed": 0}


@pytest.mark.parametrize(
    "line, why",
    [
        ("- Done: backup ran", "indented under"),
        ("  Done: backup ran", "sub-bullet"),
        ("  - Done, see watcher#348", "short ref"),
        ("  - a\n  - b", "one line"),
    ],
    ids=["not-indented", "not-a-bullet", "lint", "two-lines"],
)
def test_429_set_subline_refuses_a_line_that_isnt_a_sub_bullet(rig, line, why):
    _on(rig, SUBLINES)
    op = {"op": "set-subline", "ref": "#12", "match": "Open: backup", "line": line}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 3 and why in res.stderr, res.stderr
    assert rig.body(REPO, EPIC) == SUBLINES


# ---------------------------------------------------------------- log comments and compact lines (#654)

LOG_OP = {"op": "log-comment", "text": "{today}: #11 closed and live. No new issues."}


def _calls(rig, verb):
    """The indexes of the fake gh's calls using -X verb."""
    return [i for i, c in enumerate(rig.load()["calls"]) if verb in c]


def test_654_a_check_in_writes_the_body_then_posts_its_log_comment(adopted):
    """#654, verbatim: the log lives in comments, one per check-in, headed
    "**Check-in log, <date>**"; the body's ## Log is left alone."""
    ops = [
        {"op": "tick", "ref": "#11"},
        {"op": "header", "field": "Next", "value": "#12"},
        LOG_OP,
    ]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    st = adopted.load()
    today = _today()
    assert st["posts"] == [
        f"**Check-in log, {today}**\n\n{today}: #11 closed and live. No new issues."
    ]
    assert _calls(adopted, "PATCH")[-1] < _calls(adopted, "POST")[0]  # body first
    s = summary(res)
    assert s["written"] is True and s["readback"] == "matches"
    assert s["log_comments"] == [
        {
            "chars": len(st["posts"][0]),
            "posted": True,
            "url": st["repos"][REPO]["comments"][str(EPIC)][-1]["html_url"],
        }
    ]
    assert "#11 closed" not in adopted.body(REPO, EPIC)  # not in the body
    # The same call again, after an exit 0: a second check-in, so its entry
    # posts (#658). A re-run after an exit 5 finds its comment instead
    # (test_coordinating_epics_log_comments.py).
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    assert summary(res)["log_comments"][0]["posted"] is True
    assert len(adopted.load()["posts"]) == 2


def _today():
    import datetime as dt

    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def test_654_a_log_comment_alone_still_posts(adopted):
    """The body doesn't change, which used to return before anything else."""
    res = adopted.edit(REPO, EPIC, [LOG_OP])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s.get("unchanged") and s["log_comments"][0]["posted"] is True
    assert "patches" not in adopted.load() and len(adopted.load()["posts"]) == 1


def test_654_a_dry_run_prints_the_comment_and_posts_nothing(adopted):
    res = adopted.edit(REPO, EPIC, [LOG_OP], "--dry-run")
    assert res.returncode == 0, res.stderr
    assert f"**Check-in log, {_today()}**" in res.stderr
    assert summary(res)["log_comments"][0]["posted"] is False
    assert "posts" not in adopted.load()


def test_654_no_comment_posts_when_the_body_write_isnt_confirmed(adopted):
    adopted.set_flag("patch_noop", True)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}, LOG_OP])
    assert res.returncode == 4, res.stderr
    assert "posts" not in adopted.load()
    assert summary(res)["log_comments"][0]["posted"] is False
    assert "log comment" in res.stderr


def test_654_a_comment_that_fails_after_a_confirmed_write_is_exit_5(adopted):
    adopted.set_flag("fail_paths", {"POST": "HTTP 502: Bad Gateway"})
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}, LOG_OP])
    assert res.returncode == 5, res.stderr
    s = summary(res)
    assert s["written"] is True and s["readback"] == "matches"  # still confirmed
    assert s["log_comments"][0]["posted"] is False
    err = res.stderr.splitlines()
    at = next(i for i, ln in enumerate(err) if ln.startswith("ERROR the log comment"))
    assert "body write is confirmed" in err[at]
    assert err[at + 1] == "  gh's error: gh: HTTP 502: Bad Gateway"
    assert "- [x] #11" in adopted.body(REPO, EPIC)
    adopted.set_flag("fail_paths", {})
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}, LOG_OP])
    assert res.returncode == 0 and summary(res).get("unchanged"), res.stderr
    assert len(adopted.load()["posts"]) == 1


@pytest.mark.parametrize(
    "text, why",
    [
        ("x" * 65_520, "65,536"),
        ("{today}: see watcher#348", "short ref"),
        ("", "non-empty"),
    ],
    ids=["over-the-comment-cap", "lint", "empty"],
)
def test_654_a_log_comment_is_checked_before_anything_is_written(adopted, text, why):
    res = adopted.edit(
        REPO, EPIC, [{"op": "tick", "ref": "#11"}, {"op": "log-comment", "text": text}]
    )
    assert res.returncode == 3 and why in res.stderr, res.stderr
    assert "patches" not in adopted.load() and "posts" not in adopted.load()


def test_654_a_new_issue_named_only_in_the_log_comment_is_accounted_for(adopted):
    """The log comment is the log: naming a new issue there counts, as the
    in-body log line did (CR 265)."""
    report = _report(adopted, new_numbers=[{"number": 14, "kind": "issue"}])
    ops = [{"op": "log-comment", "text": "{today}: #14 is out of epic."}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 0, res.stderr


def test_654_log_comment_takes_a_date_for_a_moved_log(adopted):
    op = {"op": "log-comment", "text": "- 2026-10-01: created.", "date": "2026-10-01"}
    res = adopted.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert adopted.load()["posts"][0].startswith("**Check-in log, 2026-10-01**\n\n")
    bad = dict(op, date="**x**")
    assert adopted.edit(REPO, EPIC, [bad]).returncode == 1


# A ticked line as #654's epic held them before compaction: evidence in the
# line, and an indented sub-block.
VERBOSE = """\
# Burn-down

- **Last check-in:** 2026-11-14T09:00Z

## Tier 1

- [x] #11 first thing · Shipped 1a2b3c4, live 2026-11-01. CI green by job.
  - Residual: a flaky test, filed as #14.
  - [x] docs updated
- [x] #12 second thing · not planned: superseded by #13
- [ ] #13 third thing
- [x] acme/gadgets#3 upstream fix · merged upstream

## Log

- 2026-11-14: adopted.
"""


def _verified(rig, num, cid, repo=REPO):
    rig.comment(repo, num, cid, body="**Coordinator record, acme/widgets#10**\n\nok")
    return f"https://github.com/{repo}/issues/{num}#issuecomment-{cid}"


def test_654_compact_cuts_a_ticked_line_to_its_title_and_link(rig):
    """#654, verbatim: "- [x] **#N** <issue title> · [verified](<comment URL>)",
    the sub-block dropped and the title sanitized (" · ", a bare owner-repo#N,
    disposition words)."""
    _on(rig, VERBOSE)
    rig.issue(REPO, 11, title="Cache · warm it, as watcher#348 did, not planned")
    link = _verified(rig, 11, 9001)
    res = rig.edit(REPO, EPIC, [{"op": "compact", "ref": "#11", "link": link}])
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    want = (
        "- [x] **#11** Cache - warm it, as `watcher#348` did, not planned"
        f" · [verified]({link})\n- [x] #12"
    )
    assert want in body, body
    assert "Residual" not in body and "docs updated" not in body
    s = summary(res)
    assert s["counts_before"] == {"open": 1, "done": 3, "disposed": 1}
    assert s["counts_after"] == {"open": 1, "done": 2, "disposed": 1}
    res = rig.edit(REPO, EPIC, [{"op": "compact", "ref": "#11", "link": link}])
    assert res.returncode == 0 and summary(res).get("unchanged"), res.stderr


def test_654_compact_keeps_a_disposition_and_takes_a_record_label(rig):
    _on(rig, VERBOSE)
    link = _verified(rig, 12, 9002)
    op = {"op": "compact", "ref": "#12", "link": link, "label": "record"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert (
        f"- [x] **#12** issue 12 · not planned: superseded by #13 · [record]({link})"
        in rig.body(REPO, EPIC)
    )
    assert summary(res)["counts_after"] == summary(res)["counts_before"]


def test_654_compact_qualifies_a_cross_repo_titles_bare_refs(rig):
    _on(rig, VERBOSE)
    rig.issue("acme/gadgets", 3, title="Follow #5 upstream")
    link = _verified(rig, 3, 9003, repo="acme/gadgets")
    op = {"op": "compact", "ref": "acme/gadgets#3", "link": link}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert (
        f"- [x] **acme/gadgets#3** Follow acme/gadgets#5 upstream · [verified]({link})"
        in rig.body(REPO, EPIC)
    )


def test_654_compact_takes_a_given_title_without_asking_github(rig):
    _on(rig, VERBOSE)
    link = _verified(rig, 11, 9004)
    op = {"op": "compact", "ref": "#11", "link": link, "title": "Warm the cache"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert f"- [x] **#11** Warm the cache · [verified]({link})" in rig.body(REPO, EPIC)
    assert ["api", "repos/acme/widgets/issues/11"] not in rig.load()["calls"]


@pytest.mark.parametrize(
    "op, code, why",
    [
        ({"ref": "#13"}, 3, "isn't ticked"),
        (
            {
                "ref": "#11",
                "link": "https://github.com/acme/widgets/issues/12#issuecomment-9005",
            },
            3,
            "a comment on #11",
        ),
        ({"ref": "#11", "link": "https://example.com/x"}, 3, "a comment on #11"),
        ({"ref": "#11", "label": "done"}, 1, "label"),
    ],
    ids=["unticked", "another-issues-comment", "not-a-comment", "bad-label"],
)
def test_654_compact_refuses_what_it_cant_compact(rig, op, code, why):
    _on(rig, VERBOSE)
    link = _verified(rig, 11, 9006)
    res = rig.edit(REPO, EPIC, [dict({"op": "compact", "link": link}, **op)])
    assert res.returncode == code and why in res.stderr, res.stderr
    assert rig.body(REPO, EPIC) == VERBOSE


def test_compact_refuses_a_sub_block_holding_an_open_box(rig):
    """CR 2208: compact drops the sub-block and takes its boxes off the derived
    counts, so an open item under a ticked line would vanish with every check
    green. The recipe says to give it a line of its own first; the op refuses
    until that's done, and names the item."""
    body = VERBOSE.replace(
        "  - [x] docs updated\n", "  - [x] docs updated\n  - [ ] backfill the index\n"
    )
    _on(rig, body)
    link = _verified(rig, 11, 9007)
    res = rig.edit(REPO, EPIC, [{"op": "compact", "ref": "#11", "link": link}])
    assert res.returncode == 3, res.stderr
    assert "backfill the index" in res.stderr and "open" in res.stderr
    assert rig.body(REPO, EPIC) == body


def test_each_write_keeps_a_history_copy(adopted):
    """CR 264: the fallback when the baseline is lost is a local copy of each write."""
    adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    history = list(
        (adopted.state_dir / "acme" / "widgets" / "10" / "history").glob("*.md")
    )
    assert len(history) == 1
    assert history[0].read_text() == adopted.body(REPO, EPIC)


def test_dry_run_writes_nothing(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--dry-run")
    assert res.returncode == 0
    assert "+- [x] #11 first thing" in res.stderr
    assert "patches" not in adopted.load()


# ---------------------------------------------------------------- lint


@pytest.mark.parametrize(
    "line, why",
    [
        ("- [ ] SUB3 placeholder child", "SUBn"),
        ("- [ ] #14 waits on acme/gadgets#3, #4", "qualify it"),
        ("- [ ] #14 see #400", "highest number"),
        ("- [ ] #14 token ghp_" + "a" * 36, "secret"),
        ("- [ ] #14 at $NOW", "shell variable"),
        ("- [ ] #14 stamped {{when}}", "{{...}}"),
        ("- [ ] #14 waits on gadgets#3", "short ref"),
    ],
)
def test_lint_refuses_new_lines(adopted, line, why):
    res = adopted.edit(
        REPO, EPIC, [{"op": "add-line", "section": "Tier 1", "line": line}]
    )
    assert res.returncode == 3, res.stdout
    assert why in res.stderr
    assert "ghp_aaaa" not in res.stderr + res.stdout


def test_a_fenced_block_is_linted_for_secrets_only(adopted):
    """CR 290: a command in a fence renders as written."""
    text = '```bash\nbash x.sh --files "$FILES" # skills#348 ${{ matrix.py }} #999\n```'
    ops = [{"op": "replace-section", "heading": "Parked", "text": text}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    secret = "```\nexport T=ghp_" + "a" * 36 + "\n```"
    ops = [{"op": "replace-section", "heading": "Parked", "text": secret}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 3 and "secret" in res.stderr


@pytest.mark.parametrize(
    "line",
    [
        "- CI runs `${{ matrix.python }}`",
        "- the template's `{{ name }}` field",
        "- see `#999`",
        "- link form: `https://github.com/o/r/issues/5#issuecomment-123`",
    ],
)
def test_a_code_span_renders_as_written(adopted, line):
    """CR 290: like the shell-variable check, these read outside code spans only."""
    ops = [{"op": "add-line", "section": "Parked", "line": line}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize(
    "line",
    [
        "- run \\`make\\` first",
        "- slot `SUB3` after #12",
        "- slot `` SUB3 ` `` after #12",
        "- run \\\\\\`make\\` first",
    ],
)
def test_a_code_span_hides_no_leftover(adopted, line):
    """CR 290: a SUBn is a leftover anywhere. #402: \\` opens no span, so it is
    read outside one, past an escaped backslash too."""
    ops = [{"op": "add-line", "section": "Parked", "line": line}]
    assert adopted.edit(REPO, EPIC, ops).returncode == 3


# Each measured with gh api markdown (#402): what GitHub renders as code.
SPAN_SHAPES = [
    ("`App\\Tests\\`", ["`App\\Tests\\`"]),
    ("\\`make\\`", []),
    ("``a\\`b``", ["``a\\`b``"]),
    ("\\``x``", []),
    ("\\\\`x`", ["`x`"]),
    ("`` #5 ` ``", ["`` #5 ` ``"]),
    ("``x` #8", []),
    ("``x` #9 ` y`` #10", ["``x` #9 ` y``"]),
    ("`x``y` #11", ["`x``y`"]),
    ("`x` #12 `y\\` #13 `", ["`x`", "`y\\`"]),
    (
        "[t `x](https://github.com/o/r/issues/5) y`",
        ["`x](https://github.com/o/r/issues/5) y`"],
    ),
    ("```x`` #15 ```", ["```x`` #15 ```"]),
]


@pytest.mark.parametrize("text, spans", SPAN_SHAPES)
def test_code_spans_follow_commonmark(text, spans):
    """#402."""
    assert [text[s:e] for s, e in ee.code_spans(text)] == spans


@pytest.mark.parametrize(
    "line",
    [
        "- [ ] #14 the namespace `App\\Tests\\`",
        "- [ ] #14 quote ``a\\`b`` as is",
        "- [ ] #14 a ref ``#400 ` x`` is code",
        "- [ ] #14 a variable `` $NOW ` `` is code",
        "- [ ] #14 a placeholder `` {{when}} ` `` is code",
        "- [ ] #14 a link `` https://github.com/acme/widgets/issues/11#issuecomment-404 ` `` is code",
    ],
    ids=[
        "namespace",
        "escape-in-double",
        "ref",
        "variable",
        "placeholder",
        "comment-link",
    ],
)
def test_a_span_github_renders_as_code_is_read_as_code(adopted, line):
    """#402: one span model, at every check that skips spans."""
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr


# Each measured with gh api markdown (CR 328): which lines GitHub makes a table.
TABLE_SHAPES = [
    (
        [
            "T1",
            "| A | B |",
            "|---|---|",
            "| #5 `x | #6 y` |",
            "lazy `x | #7 y`",
            "- item `x | #8 y`",
        ],
        [False, True, True, True, True, False],
    ),
    (["A | B", "--- | ---", "#9 `x | #10 y`"], [True, True, True]),
    (["| A | B | C |", "|---|---|", "| `x | #11 y` |"], [False, False, False]),
    (["```", "| A | B |", "|---|---|", "```"], [False] * 4),
    (["para `x | #14 y` |"], [False]),
]


@pytest.mark.parametrize(
    "lines, rows",
    TABLE_SHAPES,
    ids=["rows-and-lazy", "no-outer-pipes", "cell-count", "fenced", "paragraph"],
)
def test_tables_follow_gfm(lines, rows):
    """CR 328."""
    assert ee.tabled(lines) == rows


@pytest.mark.parametrize(
    "line, ref, linked",
    [
        ("| #5 `x | #6 y` |", "#6", True),
        ("| `x \\| #13 y` | z |", "#13", False),
    ],
    ids=["span-across-a-pipe", "escaped-pipe"],
)
def test_a_table_rows_cells_are_read_apart(line, ref, linked):
    """CR 328: GFM splits cells before it finds spans; \\| stays in its cell."""
    assert (ref in ee.outside_code(line, row=True)) is linked


@pytest.mark.parametrize(
    "line, rc",
    [
        ("| #14 `x | #400 y` |", 3),
        ("| #14 `x \\| #400 y` |", 0),
    ],
    ids=["span-across-a-pipe", "escaped-pipe"],
)
def test_a_span_across_a_cells_pipe_hides_no_ref(adopted, line, rc):
    """CR 328: a row added under the Parked table is a row; GitHub links that #400."""
    ops = [{"op": "add-line", "section": "Parked", "line": line}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == rc, res.stderr
    assert rc == 0 or "#400 is above" in res.stderr


@pytest.mark.parametrize(
    "line, why",
    [
        ("- [ ] #14 waits on \\`#400\\`", "#400 is above"),
        ("- [ ] #14 at \\`$NOW\\`", "shell variable"),
        ("- [ ] #14 waits on ``x` gadgets#3", "short ref"),
    ],
    ids=["escaped-ref", "escaped-variable", "unclosed-double"],
)
def test_backticks_that_open_no_span_hide_nothing(adopted, line, why):
    """#402: GitHub renders these as text, so their contents are checked."""
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 3 and why in res.stderr, res.stderr


def test_a_bare_ref_after_this_repos_own_qualified_ref_is_fine(adopted):
    """CR 295: "acme/widgets#11, #12" is this repo's #12 either way."""
    line = "- [ ] #14 after acme/widgets#11, #12"
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    assert adopted.edit(REPO, EPIC, ops).returncode == 0


@pytest.mark.parametrize(
    "text, refs, short",
    [
        ("(M, pre-#12, x)", {"acme/widgets#12"}, False),
        ("non-#13", {"acme/widgets#13"}, False),
        ("ver.#11", {"acme/widgets#11"}, False),
        ("widgets#12", set(), True),
        ("x_#12", set(), True),
    ],
    ids=["hyphen", "non-hyphen", "dot", "short", "underscore"],
)
def test_a_ref_after_a_hyphen_or_dot_is_this_repos(text, refs, short):
    """#401, each row measured with gh api markdown: GitHub links pre-#348 as
    this repo's #348 and leaves widgets#348 plain."""
    assert ee.refs_in([text], REPO) == refs
    assert bool(ee.SHORT_REF_RE.search(ee.ref_text(ee.outside_code(text)))) is short


@pytest.mark.parametrize(
    "text, refs",
    [
        ("pre-other/repo#5", {"pre-other/repo#5"}),
        ("see x/#12", {"acme/widgets#12"}),
    ],
    ids=["owner-hyphen", "slash"],
)
def test_a_hyphen_in_an_owner_joins_it_and_a_slash_is_prose(text, refs):
    """#401, measured: a hyphen before owner/repo joins the owner, as GitHub reads
    it. GitHub links x/#12. REF_PAT didn't read it, so a URL's fragment couldn't
    read as a ref: CR 329's accepted limit. #691 lifted it: ref_text reads a URL
    as one mark, so a "/" outside one is prose, as a "-" is."""
    assert ee.refs_in([text], REPO) == refs


@pytest.mark.parametrize(
    "text, refs, short",
    [
        ("v.other/repo#5", {"other/repo#5"}, False),
        ("-other/repo#5", {"other/repo#5"}, False),
        ("éother/repo#5", {"other/repo#5"}, False),
        ("x_other/repo#5", set(), False),
        ("other/repé#12", {"acme/widgets#12"}, False),
        ("é#12", {"acme/widgets#12"}, False),
        ("日本#12", {"acme/widgets#12"}, False),
        ("widgeté#12", {"acme/widgets#12"}, False),
        ("éwidgets#12", set(), True),
        ("#12é", set(), False),
        ("#٥", set(), False),
        ("#1٥", set(), False),
        ("other/next.js#5", {"other/next.js#5"}, False),
        (
            "CannObserv/cannabis.observer-wordpress#5",
            {"cannobserv/cannabis.observer-wordpress#5"},
            False,
        ),
        ("https://github.com/v.other/repo/issues/5", set(), False),
        ("https://github.com/-other/repo/issues/5", set(), False),
        ("https://github.com/other/next.js/issues/5", {"other/next.js#5"}, False),
    ],
    ids=[
        "dot-before-owner",
        "hyphen-before-owner",
        "letter-before-owner",
        "underscore-before-owner",
        "letter-ends-name",
        "letter-before-hash",
        "cjk-before-hash",
        "word-then-letter",
        "letter-before-short",
        "letter-after-number",
        "arabic-indic-digit",
        "arabic-indic-after-digit",
        "dot-in-name",
        "dot-and-hyphen-in-name",
        "url-dot-owner",
        "url-hyphen-led-owner",
        "url-dot-in-name",
    ],
)
def test_an_owner_a_name_and_a_number_are_read_as_github_reads_them(text, refs, short):
    """#417, each row measured with gh api markdown against a real repo
    (cli/cli, vercel/next.js): an owner is ASCII letters, digits and inner
    hyphens, so v.o/r#5 and -o/r#5 link o/r#5; a name is ASCII, so o/ré#5
    links this repo's #5; only an ASCII letter, digit or _ before a ref joins
    it to a word, so é#5 links; #٥ links nothing, nor does #5é."""
    assert ee.refs_in([text], REPO) == refs
    assert bool(ee.SHORT_REF_RE.search(ee.ref_text(ee.outside_code(text)))) is short


@pytest.mark.parametrize("lead", ["v.", "-"], ids=["dot", "hyphen"])
def test_a_bare_ref_after_a_qualified_one_led_by_a_dot_or_hyphen_is_flagged(lead):
    """#417, measured: GitHub links v.cli/cli#1, #6 as cli/cli#1 and this repo's
    #6. The lint names the repo GitHub reads, not v.cli/cli."""
    ms = list(ee.BARE_AFTER_QUALIFIED_RE.finditer(f"{lead}other/repo#5, #12"))
    assert [(m.group("repo"), m.group("bare")) for m in ms] == [("other/repo", "#12")]


def test_a_comment_link_is_resolved_whatever_its_owner_reads_as():
    """CR 335: GitHub renders .../v.cli/cli/issues/1 as a plain link, so it is
    no ref (#417), but a comment link there still goes to the resolver, which
    reports it as not resolving."""
    url = "https://github.com/v.other/repo/issues/5#issuecomment-1"
    assert ee.refs_in([url], REPO) == set()
    assert ee.COMMENT_LINK_RE.search(url).group("repo") == "v.other/repo"


def test_a_line_holding_pre_n_can_be_ticked(adopted):
    """#401: the ref is correct, so ticking the line needs no rewording."""
    line = "- [ ] #14 last thing (M, pre-#12, non-#13)"
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    assert adopted.edit(REPO, EPIC, ops).returncode == 0
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#14"}], "--lint-all")
    assert res.returncode == 0, res.stderr
    assert "- [x] #14 last thing (M, pre-#12, non-#13)" in adopted.body(REPO, EPIC)


def test_a_ref_after_a_hyphen_is_checked_like_any_bare_ref(adopted):
    """#401: passing the short-ref lint, pre-#400 reaches the existence check."""
    line = "- [ ] #14 (M, pre-#400)"
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 3 and "#400 is above" in res.stderr, res.stderr
    assert "short ref" not in res.stderr


def test_a_fenced_comment_link_and_a_spanned_short_ref_are_text(adopted):
    """CR 314 (for 290): neither is resolved nor refused."""
    text = "```\nhttps://github.com/acme/widgets/issues/11#issuecomment-404\n```\n\n- see `watcher#348`"
    ops = [{"op": "replace-section", "heading": "Parked", "text": text}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr


def test_a_410_on_an_existence_check_is_a_finding_not_an_outage(adopted):
    """CR 314 (for 304): a deleted issue is gone, which is the lint's business."""
    adopted.set_flag("fail_paths", {"issues/99": "HTTP 410: Gone"})
    ops = [{"op": "add-line", "section": "Tier 1", "line": "- [ ] #99 x"}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 3 and "#99" in res.stderr, res.stderr


def test_a_transferred_issue_above_the_newest_created_is_not_refused(adopted):
    """CR 260: #20 exists, though the newest-created issue is #14."""
    adopted.issue(REPO, 20, created_at="2025-01-01T00:00:00Z")
    for n in (10, 11, 12, 13, 14):
        adopted.issue(REPO, n, created_at=f"2026-10-0{n - 9}T00:00:00Z")
    res = adopted.edit(
        REPO,
        EPIC,
        [{"op": "add-line", "section": "Tier 1", "line": "- [ ] #20 moved here"}],
    )
    assert res.returncode == 0, res.stderr


def test_a_shell_variable_inside_a_code_span_is_fine(adopted):
    res = adopted.edit(
        REPO,
        EPIC,
        [
            {
                "op": "add-line",
                "section": "Tier 1",
                "line": "- [ ] #14 reads `$XDG_STATE_HOME`",
            }
        ],
    )
    assert res.returncode == 0, res.stderr


def test_markdown_links_read_as_github_renders_them(adopted):
    """CR 247: a link to another repo's issue is that repo's ref; a doc anchor is no ref."""
    line = (
        "- [ ] #14 see [#400](https://github.com/other/repo/issues/400),"
        " [plan](docs/plan.md#2-steps) and [step](#3-rescan)"
    )
    res = adopted.edit(
        REPO, EPIC, [{"op": "add-line", "section": "Tier 1", "line": line}]
    )
    assert res.returncode == 0, res.stderr
    lines = ee.normalize(adopted.body(REPO, EPIC))
    assert ee.refs_in([line], REPO) == {"acme/widgets#14", "other/repo#400"}
    assert ee.line_ref(f"- [ ] [#12](https://github.com/{REPO}/issues/12) x", REPO) == (
        "item",
        "acme/widgets#12",
    )
    assert "acme/widgets#3" not in ee.refs_in(lines, REPO)


@pytest.mark.parametrize(
    "text, refs",
    [
        ("[x](docs/plan.md#2-steps 'T')", set()),
        ("[x](docs/plan.md#2-steps (T))", set()),
        ("[[#8] x](https://github.com/o/r/issues/8)", {"o/r#8"}),
        ("[w](https://en.wikipedia.org/wiki/C_(x)#3)", set()),
        ("[see #5](docs/a.md)", set()),
        ("![#6](img.png)", set()),
        ("[#9](<https://github.com/o/r/issues/9>)", {"o/r#9"}),
        ("https://github.com/o/r/issues/8", {"o/r#8"}),
        ("<https://github.com/o/r/pull/9>", {"o/r#9"}),
        (f"https://github.com/{REPO}/issues/12#issuecomment-1", {"acme/widgets#12"}),
        ("https://github.com/o/r/issues/8/files", set()),
    ],
    ids=[
        "single-title",
        "paren-title",
        "nested-text",
        "paren-target",
        "link-text",
        "image",
        "angled",
        "bare-url",
        "autolink",
        "comment-url",
        "not-an-issue-url",
    ],
)
def test_link_shapes_read_as_github_renders_them(text, refs):
    """CR 271."""
    assert ee.refs_in([f"see {text} here"], REPO) == refs


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/a/b/issues/5#issuecomment-1",
        "<https://github.com/a/b/issues/5#issuecomment-1>",
    ],
    ids=["bare", "angled"],
)
def test_a_url_with_a_fragment_still_qualifies_only_itself(adopted, url):
    """CR 311: the bare #6 after it is this repo's, whichever form the URL takes."""
    line = f"- [ ] #14 see {url}, #6"
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    res = adopted.edit(REPO, EPIC, ops, "--no-link-check")
    assert res.returncode == 3 and "bare #6 after a/b#" in res.stderr, res.stderr


@pytest.mark.parametrize(
    "line",
    [
        "- [ ] #14 upstream a/b#5 [design](docs/d.md), #12 next",
        "- [ ] #14 a/b#5 and [this note](https://example.com) #12",
        "- [ ] #14 a/b#5 [plan](x.md#2) / #12",
    ],
)
def test_a_dropped_link_doesnt_join_refs_across_it(adopted, line):
    """CR 277: the link between them is not a separator."""
    res = adopted.edit(
        REPO, EPIC, [{"op": "add-line", "section": "Tier 1", "line": line}]
    )
    assert res.returncode == 0, res.stderr


def test_a_comment_link_must_resolve_to_its_issue(adopted):
    adopted.comment(REPO, 12, 555, body="brief")
    good = f"https://github.com/{REPO}/issues/12#issuecomment-555"
    wrong = f"https://github.com/{REPO}/issues/11#issuecomment-555"
    made_up = f"https://github.com/{REPO}/issues/12#issuecomment-999"
    for url, ok in ((wrong, False), (made_up, False), (good, True)):
        res = adopted.edit(
            REPO, EPIC, [{"op": "note", "ref": "#12", "text": f"[brief]({url})"}]
        )
        assert (res.returncode == 0) is ok, (url, res.stderr)


@pytest.mark.parametrize(
    "lines, refs",
    [
        (["- #12 waits on `#13`"], {"acme/widgets#12"}),
        (["- #12 waits on `` `#13` ``"], {"acme/widgets#12"}),
        (["- [`#13`](https://github.com/other/repo/issues/5)"], {"other/repo#5"}),
        (["- [t `x](https://github.com/other/repo/issues/5) y`"], set()),
        (["- `[x](https://github.com/other/repo/issues/5)`"], set()),
        (["- see `https://github.com/other/repo/issues/5`"], set()),
        (["- \\`#13\\`"], {"acme/widgets#13"}),
        (
            ["| A | B |", "|---|---|", "| #12 `x | #13 y` |"],
            {"acme/widgets#12", "acme/widgets#13"},
        ),
        (["```", "#13", "```"], set()),
    ],
    ids=[
        "span",
        "double-span",
        "span-in-link-text",
        "span-outranks-a-link",
        "link-in-span",
        "url-in-span",
        "escaped-backticks",
        "span-across-a-cells-pipe",
        "fenced",
    ],
)
def test_the_ref_reader_counts_only_what_github_links(lines, refs):
    """#415, each row measured with gh api markdown: GitHub links no ref in a
    code span, so one quoted only in code doesn't list the issue (decided
    2026-10-15). Spans outrank links, and a table row's cells are read apart."""
    assert ee.refs_in(lines, REPO) == refs


W = {"acme/widgets#13"}


@pytest.mark.parametrize(
    "lines, refs",
    [
        (["para `x", "#13 y`"], set()),
        (["[see", "#13](docs/x.md)"], set()),
        (["- #12 waits `on", "  #13` x"], {"acme/widgets#12"}),
        (["- #12 waits `on", "#13` x"], {"acme/widgets#12"}),
        (["para `x", "    #13 y`"], set()),
        (["> q `x", "> #13 y`"], set()),
        (["> q `x", "#13 y`"], set()),
        (["para `x", "2. #13 y`"], set()),
        (["- a", "", "  b `x", "  #13 y`"], set()),
        (["para `x", "", "#13 y`"], W),
        (["- a `x", "- #13 y`"], W),
        (["- a `x", "  - #13 y`"], W),
        (["para `x", "- #13 y`"], W),
        (["1. a `x", "2. #13 y`"], W),
        (["para `x", "1. #13 y`"], W),
        (["# head `x", "#13 y`"], W),
        (["para `x", "> #13 y`"], W),
        (["para `x", "---", "#13 y`"], W),
        (["para `x", "===", "#13 y`"], W),
    ],
    ids=[
        "span-wraps",
        "link-text-wraps",
        "span-wraps-into-an-items-continuation",
        "span-wraps-into-a-lazy-line",
        "span-wraps-into-an-indented-line",
        "span-wraps-within-a-quote",
        "span-wraps-into-a-quotes-lazy-line",
        "an-ordinal-past-1-doesnt-break-a-paragraph",
        "span-wraps-in-an-items-second-paragraph",
        "blank-line",
        "next-item",
        "nested-item",
        "item-after-a-paragraph",
        "next-ordered-item",
        "ordinal-1-after-a-paragraph",
        "heading",
        "quote-after-a-paragraph",
        "thematic-break",
        "setext-underline",
    ],
)
def test_a_paragraph_is_read_whole_and_ends_where_github_ends_it(lines, refs):
    """CR 334, each row measured with gh api markdown: a span or a link's text
    wraps within a paragraph, so a ref there links nothing; past the paragraph's
    end it is text again."""
    assert ee.refs_in(lines, REPO) == refs


@pytest.mark.parametrize(
    "text, rc",
    [("`#14`", 3), ("`` `#14` ``", 3), ("#14", 0)],
    ids=["in-a-span", "in-a-double-span", "linked"],
)
def test_account_doesnt_count_a_ref_quoted_only_in_code(adopted, text, rc):
    """#415: GitHub links no ref in a code span, so the epic doesn't list #14."""
    ops = [{"op": "log", "text": f"{{today}}: {text} out of epic."}]
    res = adopted.edit(REPO, EPIC, ops, "--account")
    assert res.returncode == rc, res.stderr
    assert rc == 0 or summary(res)["unlisted"] == [14]


@pytest.mark.parametrize(
    "quoted", ["`#14`", "`` `#14` ``"], ids=["span", "double-span"]
)
def test_a_scans_new_issue_quoted_only_in_code_isnt_mentioned(adopted, quoted):
    """#415: the mention check reads the body as GitHub links it."""
    report = _report(adopted, new_numbers=[{"number": 14, "kind": "issue"}])
    ops = [{"op": "log", "text": f"{{today}}: 1 new ({quoted}, out of epic)."}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 3 and "doesn't mention: #14" in res.stderr


# ---------------------------------------------------------------- accounting, readback, infra


def test_a_child_listed_by_url_is_accounted_for(adopted):
    """CR 288: GitHub renders the URL as #14, so the epic lists it."""
    line = f"- [ ] https://github.com/{REPO}/issues/14 by url"
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    res = adopted.edit(REPO, EPIC, ops, "--account")
    assert res.returncode == 0, res.stderr


def test_account_names_open_issues_the_epic_misses(adopted):
    adopted.issue(REPO, 15)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--account")
    assert res.returncode == 3
    assert "#15" in res.stderr and "#14" in res.stderr
    assert summary(res)["unlisted"] == [14, 15]


def test_account_from_scopes_a_number_range(adopted):
    adopted.issue(REPO, 15)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--account", "15")
    assert res.returncode == 3
    assert summary(res)["unlisted"] == [15]


def test_an_edit_landing_during_the_run_refuses_the_write(adopted):
    """CR 258: the second fetch, just before the PATCH, sees the concurrent edit."""
    adopted.change_on_get(EPIC, 2, BODY.replace("second thing", "second thing, edited"))
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3 and "changed while this run" in res.stderr
    assert "patches" not in adopted.load()
    assert "second thing, edited" in adopted.body(REPO, EPIC)


def test_account_refuses_when_the_open_list_may_be_cut_off(
    adopted, monkeypatch, capsys
):
    """CR 259: at the listing's limit, an empty 'unlisted' proves nothing."""
    monkeypatch.setattr(ee, "ACCOUNT_LIMIT", 3)
    for k, v in adopted.env().items():
        monkeypatch.setenv(k, v)
    rc = ee.run(
        [
            "--repo",
            REPO,
            "--epic",
            str(EPIC),
            "--state-dir",
            str(adopted.state_dir),
            "--account",
        ]
    )
    assert rc == 3
    assert "may be cut off" in capsys.readouterr().err


def test_touched_lines_keep_their_hard_break(rig):
    """CR 274: note and header keep a line's trailing break; caller text keeps its own."""
    body = BODY.replace(
        "- [ ] #12 second thing\n", "- [ ] #12 second thing  \n"
    ).replace("- **Next:** #12\n", "- **Next:** #12  \n")
    rig.issue(REPO, EPIC, body=body)
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    ops = [
        {"op": "note", "ref": "#12", "text": "(re-read)"},
        {"op": "header", "field": "Next", "value": "#11"},
        {"op": "add-line", "section": "Tier 1", "line": "- [ ] #14 two lines  "},
    ]
    res = rig.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    out = rig.body(REPO, EPIC)
    assert "- [ ] #12 second thing · (re-read)  \n" in out
    assert "- **Next:** #11  \n" in out
    assert "- [ ] #14 two lines  \n" in out


def test_a_whitespace_only_edit_during_the_run_refuses_the_write(adopted):
    """CR 274: the compare-and-swap compares raw text."""
    adopted.change_on_get(EPIC, 2, BODY.replace("first thing\n", "first thing  \n"))
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#12"}])
    assert res.returncode == 3 and "changed while this run" in res.stderr


def test_a_write_the_read_back_contradicts_is_exit_4(adopted):
    """A PATCH gh calls good, read back as a third body: written, but not as sent."""
    base = (
        adopted.state_dir / "acme" / "widgets" / "10" / "last-written.md"
    ).read_text()
    # The host rewrites what it was sent: neither the body sent nor the old one.
    adopted.change_on_get(EPIC, 3, BODY.replace("first thing", "first thing!"))
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 4
    assert summary(res)["written"] is True
    assert summary(res)["readback"] == "differs"
    assert (
        "read back differs" in res.stderr and "baseline was not updated" in res.stderr
    )
    assert "--adopt-live" in res.stderr  # CR 313: every exit 4 gives the way forward
    assert (
        adopted.state_dir / "acme" / "widgets" / "10" / "last-written.md"
    ).read_text() == base


def test_an_accepted_patch_that_changed_nothing_is_not_written(adopted):
    """#653: the PATCH returned success and the body read back is the old one.

    Nothing landed, so "written" is false and the saved baseline still
    matches the live body: the way forward is a re-run, not --adopt-live.
    """
    adopted.set_flag("patch_noop", True)
    base = (
        adopted.state_dir / "acme" / "widgets" / "10" / "last-written.md"
    ).read_text()
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 4, res.stderr
    s = summary(res)
    assert s["written"] is False and s["readback"] == "unchanged"
    assert "nothing landed" in res.stderr and "still matches" in res.stderr
    assert "--adopt-live" not in res.stderr
    assert "size cap" not in res.stderr  # a small body: not the likely cause
    assert (
        adopted.state_dir / "acme" / "widgets" / "10" / "last-written.md"
    ).read_text() == base
    # The baseline held: the same edit goes through once the host takes it.
    adopted.set_flag("patch_noop", False)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr


def test_a_failed_read_back_after_the_write_still_says_written(adopted):
    """CR 300: fetch, compare-and-swap re-fetch, PATCH, then the read-back fails."""
    adopted.fail_on_get(EPIC, 3)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 4, res.stderr
    s = summary(res)
    assert s["written"] and s["readback"] == "failed"
    assert "the body was written" in res.stderr
    # #426: the cause after the line that ends on the action, not inside it.
    err = res.stderr.splitlines()
    at = next((i for i, ln in enumerate(err) if ln.startswith("ERROR ")), None)
    assert at is not None, res.stderr  # CR 359: show stderr, not StopIteration
    assert err[at].endswith("re-run with --adopt-live"), err[at]
    assert err[at + 1] == "  the read-back's error: gh: HTTP 502: Bad Gateway"


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_a_baseline_that_cant_be_saved_is_exit_4_not_2(adopted):
    """CR 300."""
    d = adopted.state_dir / "acme" / "widgets" / "10"
    d.chmod(0o500)
    try:
        res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    finally:
        d.chmod(0o700)
    assert res.returncode == 4, res.stderr
    s = summary(res)
    assert s["written"] and s["readback"] == "matches" and s["baseline"] == "not saved"


@pytest.mark.parametrize(
    "line, path",
    [
        ("- [ ] #99 x", "issues/99"),
        (
            f"- [ ] #14 see https://github.com/{REPO}/issues/11#issuecomment-555",
            "issues/comments/555",
        ),
    ],
    ids=["existence-check", "comment-link"],
)
def test_a_gh_outage_during_lint_is_exit_2_not_a_refusal(adopted, line, path):
    """CR 304: only a 404 says the ref is wrong; a 502 says nothing about it."""
    adopted.set_flag("fail_paths", {path: "HTTP 502: Bad Gateway"})
    ops = [{"op": "add-line", "section": "Tier 1", "line": line}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 2 and "502" in res.stderr, res.stderr
    assert "patches" not in adopted.load()


def test_a_patch_that_lands_despite_a_502_is_a_write(adopted):
    """CR 309: or the next run calls this tool's own tick a foreign one."""
    adopted.set_flag("patch_fails_after_apply", True)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr
    assert summary(res)["written"] is True
    # CR 355: gh's own words, not our header naming the deleted temp file.
    assert "it landed: gh: HTTP 502: Bad Gateway" in res.stderr, res.stderr
    assert "exited 1:" not in res.stderr and "epic-edit-" not in res.stderr
    adopted.set_flag("patch_fails_after_apply", False)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#12"}])
    assert res.returncode == 0, res.stderr


def test_a_multi_line_error_on_a_patch_that_landed_reads_as_one_warning(adopted):
    """CR 357: its continuation lines indented, as exit 4's causes are."""
    adopted.set_flag("patch_fails_after_apply", "HTTP 502: Bad Gateway\nhint: retry")
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr
    err = res.stderr.splitlines()
    at = next((i for i, ln in enumerate(err) if ln.startswith("WARNING gh")), None)
    assert at is not None, res.stderr
    assert err[at].endswith("it landed: gh: HTTP 502: Bad Gateway"), err[at]
    assert err[at + 1] == "    hint: retry", res.stderr


@pytest.mark.parametrize(
    "error, lines",
    [
        (
            "HTTP 502: Bad Gateway",
            ["ERROR writing the epic: gh: HTTP 502: Bad Gateway"],
        ),
        (
            "HTTP 403: Resource not accessible by integration\nhint: try gh auth refresh",
            [
                "ERROR writing the epic: gh: HTTP 403: Resource not accessible by integration",
                "    hint: try gh auth refresh",
            ],
        ),
        ("", ["ERROR writing the epic: gh exited 1 with no stderr"]),
    ],
    ids=["one-line", "cause-on-the-first-line", "no-stderr"],
)
def test_a_patch_that_failed_and_didnt_land_is_exit_2(adopted, error, lines):
    """CR 309: the body is unchanged, so nothing was written."""
    adopted.set_flag("fail_paths", {"PATCH": error})
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 2, res.stderr
    err = res.stderr.splitlines()
    at = next((i for i, ln in enumerate(err) if ln.startswith("ERROR ")), None)
    assert at is not None, res.stderr
    # CR 358, 360: gh's words, indented as exit 4's are; the temp file is gone.
    assert err[at : at + len(lines)] == lines, res.stderr
    assert "epic-edit-" not in res.stderr and "exited 1:" not in res.stderr
    assert adopted.body(REPO, EPIC) == BODY


# A failed PATCH's error, as the rig's gh prints it, and the lines exit 4 must
# show for it. The two-line one has its cause first and a hint last, the shape
# #410 measured; with no stderr, the last line was our own `… exited 1:` (#426).
PATCH_ERRORS = [
    ("HTTP 502: Bad Gateway", ["  the PATCH's error: gh: HTTP 502: Bad Gateway"]),
    (
        "HTTP 403: Resource not accessible by integration\nhint: try gh auth refresh",
        [
            "  the PATCH's error: gh: HTTP 403: Resource not accessible by integration",
            "    hint: try gh auth refresh",
        ],
    ),
    ("", ["  the PATCH's error: gh exited 1 with no stderr"]),
]
PATCH_ERROR_IDS = ["one-line", "cause-on-the-first-line", "no-stderr"]


def assert_exit_4_shows_the_whole_cause(res, lines):
    """The ERROR line ends on the action, and the cause follows it whole."""
    assert res.returncode == 4, res.stderr
    assert summary(res)["written"] == "unknown"
    err = res.stderr.splitlines()
    at = next(
        (i for i, ln in enumerate(err) if ln.startswith("ERROR the PATCH failed")),
        None,
    )
    assert at is not None, res.stderr  # CR 359: show stderr, not StopIteration
    assert err[at].endswith("re-run with --adopt-live"), err[at]
    assert err[at + 1 : at + 1 + len(lines)] == lines, res.stderr
    # Our header, and the temp file it names, which is gone by then.
    assert "exited 1:" not in res.stderr and "epic-edit-" not in res.stderr


@pytest.mark.parametrize("error, lines", PATCH_ERRORS, ids=PATCH_ERROR_IDS)
def test_a_failed_patch_and_a_third_body_is_exit_4_written_unknown(
    adopted, error, lines
):
    """CR 309: fetch, compare-and-swap re-fetch, failed PATCH, then a body nobody sent."""
    adopted.set_flag("fail_paths", {"PATCH": error})
    adopted.change_on_get(EPIC, 3, BODY + "\n- someone else's line\n")
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert_exit_4_shows_the_whole_cause(res, lines)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_a_history_copy_that_cant_be_saved_is_a_warning(adopted):
    """CR 314 (for 300): the baseline is what matters; the copy is a convenience."""
    hist = adopted.state_dir / "acme" / "widgets" / "10" / "history"
    hist.mkdir(parents=True, exist_ok=True)
    hist.chmod(0o500)
    try:
        res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    finally:
        hist.chmod(0o700)
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["readback"] == "matches" and s["history"].startswith("not saved")
    assert "WARNING history copy not saved" in res.stderr


WHITESPACE_ONLY = [{"op": "set-line", "ref": "#11", "line": "- [ ] #11 first thing  "}]


def test_a_failed_whitespace_only_patch_is_not_taken_for_landed(adopted):
    """CR 317: the unchanged body normalizes equal to the one sent."""
    adopted.set_flag("fail_paths", {"PATCH": "HTTP 502: Bad Gateway"})
    res = adopted.edit(REPO, EPIC, WHITESPACE_ONLY)
    assert res.returncode == 2, res.stderr
    base = adopted.state_dir / "acme" / "widgets" / "10" / "last-written.md"
    assert "first thing  " not in base.read_text()


def test_a_whitespace_only_patch_that_changed_nothing_is_exit_4(adopted):
    """CR 317: an accepted PATCH whose body reads back unchanged (#653: not written)."""
    adopted.set_flag("patch_noop", True)
    res = adopted.edit(REPO, EPIC, WHITESPACE_ONLY)
    assert res.returncode == 4, res.stderr
    assert summary(res)["readback"] == "unchanged"
    assert summary(res)["written"] is False


# ---------------------------------------------------------------- body size (#653)


def body_of(chars: int) -> str:
    """BODY with its log padded to exactly chars characters, as GitHub keeps it
    (no final newline), from entries holding no ref the lint would look up."""
    pad, n = [], 0
    while len(BODY) - 1 + sum(len(x) + 1 for x in pad) < chars - 60:
        n += 1
        pad.append(f"- 2026-09-{n % 28 + 1:02d}: check-in {n}. No new issues.")
    short = chars - (len(BODY) - 1 + sum(len(x) + 1 for x in pad)) - 1
    pad.append("- " + "x" * (short - 2))
    body = BODY + "\n".join(pad) + "\n"
    assert len(body) - 1 == chars, (len(body) - 1, chars)
    return body


def big(rig, chars: int):
    rig.issue(REPO, EPIC, body=body_of(chars))
    res = rig.edit(REPO, EPIC, [], "--adopt-live")
    assert res.returncode == 0, res.stderr
    return rig


def test_653_a_write_that_crosses_the_cap_is_refused_and_one_that_fits_lands(rig):
    """#653, verbatim: a 260,219-character body; a check-in adding about 2,100
    characters, which the host kept the old body for; the same edit with compact
    notes (net +650) landed at 260,870."""
    big(rig, 260_219)
    rig.set_flag("patch_noop", True)  # the host's silent keep, past its cap
    # About 2,100 characters with its " · " separator: 2,100 here.
    long_note = "Verified on the merge SHA: " + "e" * (2_100 - 3 - 27)
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#12", "text": long_note}])
    assert res.returncode == 3, res.stderr
    assert "patches" not in rig.load()  # refused before the PATCH, and the re-fetch
    s = summary(res)
    assert s["body"] == {"chars": 262_319, "limit": 262_144, "share": 1.001}
    assert "262,319 characters" in res.stderr and "262,144" in res.stderr
    assert "175 over" in res.stderr
    rig.set_flag("patch_noop", False)
    # "net +650" in the issue's words; its two sizes differ by 651.
    compact = "Verified on the merge SHA: " + "e" * (651 - 3 - 27)
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#12", "text": compact}])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["written"] is True and s["readback"] == "matches"
    assert s["body"]["chars"] == 260_870 == len(rig.body(REPO, EPIC).rstrip("\n"))
    assert "WARNING" in res.stderr and "99.5%" in res.stderr


def test_653_a_patch_the_host_keeps_near_the_limit_names_the_cap(rig):
    """The host's cap may sit below --body-limit: an accepted PATCH that kept the
    old body, on a body near the limit, names the size cap as the likely cause."""
    big(rig, 255_000)
    rig.set_flag("patch_noop", True)
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#12", "text": "x" * 2_000}])
    assert res.returncode == 4, res.stderr
    s = summary(res)
    assert s["written"] is False and s["readback"] == "unchanged"
    assert s["body"]["chars"] == 257_003
    assert "size cap" in res.stderr and "257,003 characters" in res.stderr
    assert "--adopt-live" not in res.stderr


def test_653_a_dry_run_reports_the_size_refusal(rig):
    big(rig, 262_000)
    res = rig.edit(
        REPO, EPIC, [{"op": "note", "ref": "#12", "text": "x" * 500}], "--dry-run"
    )
    assert res.returncode == 3 and "over" in res.stderr, res.stderr
    assert summary(res)["body"]["chars"] == 262_503


def test_653_every_summary_carries_the_body_size(adopted):
    chars = len(BODY) - 1
    want = {"chars": chars, "limit": 262_144, "share": round(chars / 262_144, 3)}
    res = adopted.edit(REPO, EPIC, [], "--dry-run")
    assert res.returncode == 0 and summary(res)["body"] == want, res.stderr
    res = adopted.edit(REPO, EPIC, [])
    assert summary(res)["unchanged"] and summary(res)["body"] == want
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#99"}])
    assert res.returncode == 3 and "body" not in summary(res)  # never built
    grow = [{"op": "note", "ref": "#11", "text": "x"}]
    res = adopted.edit(REPO, EPIC, grow, "--body-limit", "100")
    assert res.returncode == 3, res.stderr
    assert summary(res)["body"]["limit"] == 100
    assert "WARNING" not in adopted.edit(REPO, EPIC, [], "--dry-run").stderr


def test_653_the_warning_starts_past_85_percent(adopted):
    chars = len(BODY) - 1
    under, over = str(int(chars / 0.85) + 2), str(int(chars / 0.86))
    res = adopted.edit(REPO, EPIC, [], "--dry-run", "--body-limit", under)
    assert res.returncode == 0 and "WARNING" not in res.stderr, res.stderr
    res = adopted.edit(REPO, EPIC, [], "--dry-run", "--body-limit", over)
    assert res.returncode == 0 and "WARNING the body is" in res.stderr, res.stderr


def test_653_a_write_that_shrinks_a_body_over_the_limit_goes_through(adopted):
    """Making room must stay possible: the guard refuses growth past the limit."""
    res = adopted.edit(
        REPO,
        EPIC,
        [{"op": "replace-section", "heading": "Log", "text": "- moved to comments"}],
        "--body-limit",
        "100",
    )
    assert res.returncode == 0, res.stderr
    assert "WARNING" in res.stderr and summary(res)["body"]["share"] > 1


@pytest.mark.parametrize("value", ["0", "-5", "big"])
def test_653_a_bad_body_limit_is_usage(adopted, value):
    res = adopted.edit(REPO, EPIC, [], "--body-limit", value)
    assert res.returncode == 1, res.stderr
    assert "patches" not in adopted.load()


@pytest.mark.parametrize("error, lines", PATCH_ERRORS, ids=PATCH_ERROR_IDS)
def test_a_failed_patch_and_a_failed_re_read_is_written_unknown(adopted, error, lines):
    """CR 319: fetch, compare-and-swap re-fetch, failed PATCH, failed re-read."""
    adopted.set_flag("fail_paths", {"PATCH": error})
    adopted.fail_on_get(EPIC, 3)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert_exit_4_shows_the_whole_cause(
        res, [*lines, "  the read-back's error: gh: HTTP 502: Bad Gateway"]
    )
    assert "readback" not in summary(res) and "failed too" in res.stderr


def test_a_gh_failure_is_exit_2_and_shows_ghs_own_stderr(adopted):
    adopted.set_flag("fail_all", "HTTP 401: Bad credentials")
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 2
    assert "Bad credentials" in res.stderr


def test_counts_catch_a_transform_that_drops_a_line(adopted, monkeypatch, capsys):
    """The derived-count check is the backstop for a transform bug (seventh run 92)."""
    real = ee.apply_ops

    def lossy(*args):
        new, expect, notes = real(*args)
        return [ln for ln in new if "#12 second" not in ln], expect, notes

    monkeypatch.setattr(ee, "apply_ops", lossy)
    for k, v in adopted.env().items():
        monkeypatch.setenv(k, v)
    ops = adopted.tmp / "ops.json"
    ops.write_text('[{"op": "tick", "ref": "#11"}]')
    rc = ee.run(
        [
            "--repo",
            REPO,
            "--epic",
            str(EPIC),
            "--state-dir",
            str(adopted.state_dir),
            "--ops",
            str(ops),
        ]
    )
    assert rc == 3
    assert "checkbox counts" in capsys.readouterr().err
    assert "patches" not in adopted.load()


@pytest.mark.parametrize(
    "ops, args",
    [
        (None, ["--repo", "not-a-repo"]),
        (None, ["--repo", "../.."]),
        ('[{"op": "tick", "ref": 12}]', []),
        ('[{"op": "frobnicate"}]', []),
        ('[{"op": "add-line", "line": "- [ ] #14 x"}]', []),
        ('[{"op": "note", "ref": "#12"}]', []),
        ("not json", []),
        ('[{"op": "header", "field": "Next", "value": "{checked}"}]', []),
        ('[{"op": ["tick"]}]', []),
        ('[{"op": "tick", "ref": "twelve"}]', []),
        ('[{"op": "add-line", "line": "- x", "after_ref": "12"}]', []),
        ("[]", ["--repo", REPO, "--accept-ticks", "twelve"]),
    ],
    ids=[
        "bad-repo",
        "dot-dot-repo",
        "ref-not-a-string",
        "unknown-op",
        "add-line-no-anchor",
        "missing-field",
        "bad-json",
        "scan-placeholder-without-scan",
        "op-name-not-a-string",
        "ref-not-a-ref",
        "after-ref-not-a-ref",
        "accept-ticks-not-a-ref",
    ],
)
def test_usage_errors_exit_1_before_any_fetch(adopted, ops, args):
    """CR 249: 1 is usage, 2 is infrastructure, and a typo is not an outage."""
    base = ["--repo", REPO, "--epic", str(EPIC), "--state-dir", str(adopted.state_dir)]
    if args:
        base = args + ["--epic", str(EPIC)]
    calls = len(adopted.load().get("calls", []))
    res = adopted.run(
        "epic-edit.sh", *base, *(["--ops", "-"] if ops else []), stdin=ops
    )
    assert res.returncode == 1, (res.returncode, res.stderr)
    assert "Traceback" not in res.stderr
    assert len(adopted.load().get("calls", [])) == calls


# ---------------------------------------------------------------- pure functions


def test_boxes_inside_a_fence_are_not_counted():
    lines = ee.normalize("- [ ] #1 a\n```\n- [ ] #2 b\n```\n- [x] #3 c\n")
    assert ee.counts(lines) == {"open": 1, "done": 1, "disposed": 0}
    with pytest.raises(ee.Refused):
        ee.find_ref_line(lines, ee.key(None, 2, REPO), REPO, want_item=True)


@pytest.mark.parametrize(
    "body",
    [
        "````md\n```bash\n- [ ] #2 b\n```\n- [ ] #4 d\n````\n- [ ] #1 a\n",
        "```\n- [ ] #2 b\n```python\n- [ ] #4 d\n```\n- [ ] #1 a\n",
        "~~~\n- [ ] #2 b\n```\n- [ ] #4 d\n~~~\n- [ ] #1 a\n",
    ],
    ids=["longer-outer", "info-string-is-not-a-close", "tilde-outer"],
)
def test_fences_follow_commonmark(body):
    """CR 246: only #1 is outside every fence."""
    lines = ee.normalize(body)
    assert ee.counts(lines) == {"open": 1, "done": 0, "disposed": 0}
    assert (
        ee.find_ref_line(lines, ee.key(None, 1, REPO), REPO, want_item=True)
        == len(lines) - 1
    )


def test_a_backtick_fence_with_a_backtick_in_its_info_opens_nothing():
    """CR 295 (for 246): "```a`b" is an inline code span's text, not a fence."""
    lines = ee.normalize("```a`b\n- [ ] #1 a\n```\n- [ ] #2 b\n")
    assert ee.fenced(lines) == [False, False, True, True]
    assert ee.counts(lines) == {"open": 1, "done": 0, "disposed": 0}


@pytest.mark.parametrize(
    "line, text",
    [
        ("## Notes on C#", "Notes on C#"),
        ("## Log ##", "Log"),
        ("### Tier 1 — bugs", "Tier 1 — bugs"),
    ],
)
def test_heading_text_follows_commonmark(line, text):
    """CR 255."""
    assert ee.headings([line]) == [(0, line.index(" "), text)]


def test_two_items_for_one_ref_are_ambiguous():
    lines = ee.normalize("- [ ] #1 a\n- [ ] #1 b\n")
    with pytest.raises(ee.Refused, match="ambiguous"):
        ee.find_ref_line(lines, ee.key(None, 1, REPO), REPO)


def test_a_ref_inside_another_repos_ref_is_not_this_repos():
    assert ee.line_ref("- [ ] acme/gadgets#3 x", REPO) == ("item", "acme/gadgets#3")
    assert ee.refs_in(["see acme/gadgets#3"], REPO) == {"acme/gadgets#3"}


# ---------------------------------------------------------------- #518


def _state(rig):
    return rig.state_dir / "acme" / "widgets" / "10"


def test_a_write_records_its_body_hash_beside_the_baseline(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr
    lines = (_state(adopted) / "writes.jsonl").read_text().splitlines()
    records = [json.loads(ln) for ln in lines]
    assert [r["via"] for r in records] == ["adopt-live", "write"]
    base = (_state(adopted) / "last-written.md").read_bytes()
    assert records[-1]["sha256"] == hashlib.sha256(base).hexdigest()


def test_a_baseline_no_write_of_this_tool_produced_is_refused(adopted):
    """#518: another thread edited the epic, then saved its result as the
    coordinator's baseline, so the diff read clean."""
    foreign = BODY.replace("- [ ] #12 second thing", "- [ ] #12 rewritten elsewhere")
    adopted.issue(REPO, EPIC, body=foreign)
    (_state(adopted) / "last-written.md").write_text(foreign)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3, res.stderr
    assert "matches no body this tool wrote" in res.stderr
    assert "--adopt-live" in res.stderr
    assert "patches" not in adopted.load()


def test_a_baseline_from_before_the_record_is_refused_once(adopted):
    """A state directory from before #518 has no record: adopt once, on purpose."""
    (_state(adopted) / "writes.jsonl").unlink()
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3 and "predates" in res.stderr, res.stderr
    assert adopted.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr


def test_adopt_live_takes_a_hand_saved_baseline_on_purpose(adopted):
    (_state(adopted) / "last-written.md").write_text("anything")
    assert adopted.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr


def test_accepted_ticks_record_the_baseline_they_save(adopted):
    adopted.issue(REPO, EPIC, body=BODY.replace("- [ ] #11", "- [x] #11"))
    res = adopted.edit(REPO, EPIC, [], "--accept-ticks", "#11")
    assert res.returncode == 0, res.stderr
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#12"}])
    assert res.returncode == 0, res.stderr


def test_an_edit_since_the_last_write_is_reported_though_the_diff_is_clean(adopted):
    """#518: the edit history is read every run. An edit after this tool's
    last write that no write of it produced is named, by time: the operator,
    the coordinator and every implementer write as one account here."""
    adopted.set_flag("server_now", "2026-10-14T18:00:00Z")
    assert adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}]).returncode == 0
    body = adopted.body(REPO, EPIC)
    adopted.edit_elsewhere(EPIC, body + "\nstray\n", at="2026-10-14T18:20:00Z")
    adopted.edit_elsewhere(EPIC, body, at="2026-10-14T18:21:00Z")  # and back
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#12"}])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    # The revert's body hashes to this tool's write: content it wrote itself.
    assert [e["at"] for e in s["foreign_edits"]] == ["2026-10-14T18:20:00Z"]
    assert s["foreign_edits"][0]["editor"] == "gregoryfoster"
    assert "WARNING" in res.stderr and "edit history" in res.stderr


def test_this_tools_own_writes_arent_reported(adopted):
    adopted.set_flag("server_now", "2026-10-14T18:00:00Z")
    assert adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}]).returncode == 0
    adopted.set_flag("server_now", "2026-10-14T18:30:00Z")
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#12"}])
    assert res.returncode == 0, res.stderr
    res = adopted.edit(REPO, EPIC, [{"op": "untick", "ref": "#12"}], "--dry-run")
    assert summary(res)["foreign_edits"] == []


def test_a_fold_ending_on_this_tools_write_is_its_own_by_hash(adopted):
    """GitHub can fold several writes into one entry. Read at its latest time
    with the body it ends on, a fold ending on this tool's write is its own;
    an earlier foreign edit in it had to pass that write's own diff check."""
    adopted.set_flag("server_now", "2026-10-14T18:00:00Z")
    assert adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}]).returncode == 0
    st = adopted.load()
    edits = st["repos"][REPO]["edits"][str(EPIC)]
    edits[-1]["updatedAt"] = "2026-10-14T18:09:00Z"  # folded into a later time
    adopted.save()
    res = adopted.edit(REPO, EPIC, [], "--dry-run")
    assert summary(res)["foreign_edits"] == []


def test_a_fold_ending_on_a_foreign_edit_is_reported(adopted):
    adopted.set_flag("server_now", "2026-10-14T18:00:00Z")
    assert adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}]).returncode == 0
    st = adopted.load()
    edit = st["repos"][REPO]["edits"][str(EPIC)][-1]
    edit["updatedAt"] = "2026-10-14T18:09:00Z"
    edit["diff"] = edit["diff"] + "\nfolded in\n"
    adopted.save()
    res = adopted.edit(REPO, EPIC, [], "--dry-run")
    assert [e["at"] for e in summary(res)["foreign_edits"]] == ["2026-10-14T18:09:00Z"]


def test_a_hand_created_epic_adopted_then_written_reports_nothing(rig):
    """CR 1195: GitHub's first edit of a body adds a node for the body as
    created, editedAt its creation time and updatedAt the first edit's."""
    rig.issue(
        REPO, EPIC, created_at="2026-10-01T00:00:00Z", updated_at="2026-10-14T17:00:00Z"
    )
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    rig.set_flag("server_now", "2026-10-14T18:00:00Z")
    assert rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}]).returncode == 0
    edits = rig.load()["repos"][REPO]["edits"][str(EPIC)]
    assert [e["editedAt"] for e in edits] == [
        "2026-10-01T00:00:00Z",
        "2026-10-14T18:00:00Z",
    ]
    res = rig.edit(REPO, EPIC, [], "--dry-run")
    assert summary(res)["foreign_edits"] == [], res.stderr


def test_the_body_as_created_is_no_edit_though_auto_ticked_before_adoption(rig):
    """CR 1195: GitHub ticks a closed child's box with no history entry, so a
    body adopted after that differs from the one created. The created-body
    node is judged by its editedAt alone, the creation time, and is never
    reported; the hand edit that made it appear still is."""
    rig.issue(
        REPO, EPIC, created_at="2026-10-01T00:00:00Z", updated_at="2026-10-14T17:00:00Z"
    )
    rig.auto_edit(EPIC, BODY.replace("- [ ] #11", "- [x] #11"))
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    ticked = rig.body(REPO, EPIC)
    rig.edit_elsewhere(EPIC, ticked + "\nstray\n", at="2026-10-14T18:20:00Z")
    res = rig.edit(REPO, EPIC, [], "--dry-run")
    assert summary(res)["foreign_edits"] == [
        {"at": "2026-10-14T18:20:00Z", "editor": "gregoryfoster"}
    ], res.stderr


def test_an_unreadable_edit_history_is_a_warning(adopted):
    """A cloud session's proxy refuses GraphQL; the baseline checks still hold."""
    adopted.set_flag("graphql_error", "HTTP 403: GraphQL is not available")
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["edit_history"].startswith("unread") and "GraphQL" in s["edit_history"]
    assert "WARNING" in res.stderr


# ---------------------------------------------------------------- #519


def _close(rig):
    rig.issue(
        REPO,
        EPIC,
        state="closed",
        closed_at="2026-10-14T17:00:00Z",
        closed_by={"login": "implementer-bot"},
    )


def test_a_write_to_a_closed_epic_is_refused_naming_the_closer(adopted):
    """#519 (#502 F5): a final child's thread closed the epic, then the
    editor wrote to it without complaint."""
    _close(adopted)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3, res.stderr
    assert "closed" in res.stderr and "implementer-bot" in res.stderr
    assert "2026-10-14T17:00:00Z" in res.stderr and "--closed-ok" in res.stderr
    assert "patches" not in adopted.load()


def test_closed_ok_writes_to_a_closed_epic_and_says_who_closed_it(adopted):
    _close(adopted)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--closed-ok")
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["written"] and s["state"] == "closed"
    assert s["closed_by"] == "implementer-bot"
    assert s["closed_at"] == "2026-10-14T17:00:00Z"


def test_a_dry_run_on_a_closed_epic_works_and_reports_the_state(adopted):
    _close(adopted)
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--dry-run")
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["state"] == "closed" and s["closed_by"] == "implementer-bot"
    assert "--closed-ok" in res.stderr


def test_an_open_epic_reports_its_state(adopted):
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert summary(res)["state"] == "open"


def test_an_epic_closed_during_the_run_is_refused(adopted):
    """The compare-and-swap re-read checks the state too."""
    adopted.change_on_get(EPIC, 2, BODY)
    st = adopted.load()
    st["change_on_get"][str(EPIC)]["state"] = "closed"
    adopted.save()
    res = adopted.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3 and "closed" in res.stderr, res.stderr
    assert "patches" not in adopted.load()


def test_the_close_out_procedure_passes_closed_ok():
    text = (SCRIPTS.parent / "references" / "close-out.md").read_text()
    assert "--closed-ok" in text


def test_the_implementer_contract_says_never_close_the_epic():
    text = (SCRIPTS.parent / "references" / "hand-off.md").read_text()
    assert "never close the epic" in text.lower()


# ---------------------------------------------------------------- #528

NESTED = "Intro.\n\n## Tier 1\n\n- [ ] #11 a\n  - **Next:** ask alice\n- [ ] #12 b\n"


def test_a_header_op_adds_a_line_rather_than_rewrite_a_nested_sub_note(rig):
    """#528's repro: with no header Next, `header Next` rewrote #11's sub-note
    in place, exit 0, no note. Top-level lines only, as list_field reads."""
    res = _header(rig, NESTED, [{"op": "header", "field": "Next", "value": "#12"}])
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert "  - **Next:** ask alice\n" in body, body
    assert body.startswith("Intro.\n\n- **Next:** #12\n\n## Tier 1"), body
    notes = summary(res)["notes"]
    assert any("indented" in n and "line 6" in n for n in notes), notes


def test_a_header_op_sets_the_header_line_past_a_nested_sub_note(rig):
    """With a header Next too, the op found two lines and refused."""
    body = "- **Next:** #11\n\n" + NESTED
    res = _header(rig, body, [{"op": "header", "field": "Next", "value": "#12"}])
    assert res.returncode == 0, res.stderr
    out = rig.body(REPO, EPIC)
    assert out.startswith("- **Next:** #12\n") and "  - **Next:** ask alice" in out


def test_an_indented_header_list_is_noted_and_a_top_level_line_added(rig):
    """CommonMark lets a list sit 1-3 spaces in. Neither script reads such a
    line as the header's, so the op adds a top-level one and says why."""
    body = "  - **Last check-in:** 2026-10-01T09:00Z\n  - **Next:** #11\n\n## Tier 1\n\n- [ ] #11 a\n"
    res = _header(rig, body, [{"op": "header", "field": "Next", "value": "#12"}])
    assert res.returncode == 0, res.stderr
    out = rig.body(REPO, EPIC)
    assert "\n- **Next:** #12\n" in "\n" + out and "  - **Next:** #11" in out, out
    notes = summary(res)["notes"]
    assert any("indented" in n and "'**Next:**'" in n for n in notes), notes


def test_field_hits_reads_top_level_lines_only():
    lines = NESTED.splitlines()
    assert ee.field_hits(lines, "Next") == []
    assert ee.field_hits(["- **Next:** #1", "  - **Next:** x"], "next") == [0]
    assert ee.field_hits(["**Next:** #1"], "Next") == [0]  # a paragraph header too


# ---------------------------------------------------------------- #535

# #14 is named only in #11's indented sub-note: an item's note, not a cursor.
SUB_NOTED = BODY.replace(
    "- [ ] #11 first thing\n", "- [ ] #11 first thing\n  - **Next:** #14 ask alice\n"
)


def test_is_cursor_line_reads_a_top_level_line_only():
    """#535: as #528 made the header op and scan.sh read it."""
    assert ee.is_cursor_line("- **Next:** #12 x")
    assert ee.is_cursor_line("**Next:** #12 x")
    assert not ee.is_cursor_line("  - **Next:** #12 x")
    assert not ee.is_cursor_line("- [ ] #5 foo")


def test_a_new_issue_named_only_in_an_indented_next_sub_note_is_mentioned(rig):
    """#535: CR 265's check dropped the sub-note as a cursor line and refused."""
    rig.issue(REPO, EPIC, body=SUB_NOTED)
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    report = _report(rig, new_numbers=[{"number": 14, "kind": "issue"}])
    ops = [{"op": "header", "field": "Last issue seen", "value": "{last_seen}"}]
    res = rig.edit(REPO, EPIC, ops, "--scan", report)
    assert res.returncode == 0, res.stderr


def test_account_counts_an_issue_listed_only_in_an_indented_next_sub_note(rig):
    """#535: --account called #14 unlisted. The header's own Next still isn't
    a listing: #12 is held by its item, and the header line names no other."""
    rig.issue(REPO, EPIC, body=SUB_NOTED)
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--account")
    assert res.returncode == 0, res.stderr


def test_account_still_skips_a_top_level_next_line(rig):
    """#535 keeps the header's rule: "- **Next:** #14" lists nothing."""
    body = BODY.replace("- **Next:** #12\n", "- **Next:** #14\n")
    rig.issue(REPO, EPIC, body=body)
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}], "--account")
    assert res.returncode == 3 and summary(res)["unlisted"] == [14]


# ---------------------------------------------------------------- #403

ORDERED = """\
- **Next:** #447

## Order

- [x] 11. #446 shipped first
- [ ] 12. #447 then this
- [ ] 13) #448 a parenthesis ordinal

## Ordered tier

1. [ ] #348 an ordered task item
2) [x] #349 its sibling, ticked
"""


def _ordered(rig, body=ORDERED):
    """The epic set to body, its issues known to the rig, and adopted."""
    for n in (348, 349, 446, 447, 448):
        rig.issue(REPO, n)
    rig.issue(REPO, EPIC, body=body)
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0


@pytest.mark.parametrize(
    "line, want",
    [
        ("- [x] 12. #447 x", ("item", "acme/widgets#447")),
        ("- [ ] 13) #448 x", ("item", "acme/widgets#448")),
        ("- [ ] 12. **#447** x", ("item", "acme/widgets#447")),
        ("- [ ] 12. acme/gadgets#3 x", ("item", "acme/gadgets#3")),
        ("1. [ ] #348 x", ("item", "acme/widgets#348")),
        ("2) [x] #349 x", ("item", "acme/widgets#349")),
        ("  10. [ ] 4. #350 x", ("item", "acme/widgets#350")),
        ("- 12. #447 x", ("bullet", "acme/widgets#447")),
        # An ordinal needs whitespace after it, as CommonMark's ordered-list
        # marker does: GitHub links #5 in "1.#5", but nothing leads with it.
        ("- [ ] 1.#5 x", None),
        # A ref in code links nothing, and #415 holds that it lists nothing:
        # so a code-led line is no item, bullet or row either.
        ("- [ ] `#5` x", None),
        ("- `#5` x", None),
        ("| `#5` | x |", None),
        ("- [ ] 1234567890. #5 x", None),  # past CommonMark's nine digits
        ("1. #5 not a task item", None),  # ordered, but no box: not asked
    ],
)
def test_line_ref_reads_an_ordinal_and_an_ordered_marker(line, want):
    """#403, and its two For-#403 decisions (1.#5, a code-led line)."""
    assert ee.line_ref(line, REPO) == want


def test_an_ordered_task_item_is_counted_and_keeps_its_marker():
    lines = ORDERED.splitlines()
    assert ee.counts(lines) == {"open": 3, "done": 2, "disposed": 0}
    assert ee.set_box("1. [ ] #348 x", True) == "1. [x] #348 x"
    assert ee.set_box("2) [x] #349 x", False) == "2) [ ] #349 x"
    assert ee.set_box("  10. [ ] 4. #350 x", True) == "  10. [x] 4. #350 x"


@pytest.mark.parametrize(
    "ref, before, after",
    [
        ("#447", "- [ ] 12. #447 then this", "- [x] 12. #447 then this"),
        ("#448", "- [ ] 13) #448 a parenthesis", "- [x] 13) #448 a parenthesis"),
        ("#348", "1. [ ] #348 an ordered", "1. [x] #348 an ordered"),
    ],
)
def test_tick_finds_an_ordinal_led_or_ordered_item(rig, ref, before, after):
    """#403's repro: `tick #447` was refused, "no checklist item leads with it"."""
    _ordered(rig)
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": ref}])
    assert res.returncode == 0, res.stderr
    body = rig.body(REPO, EPIC)
    assert after in body and before not in body, body
    s = summary(res)
    assert s["counts_before"] == {"open": 3, "done": 2, "disposed": 0}
    assert s["counts_after"] == {"open": 2, "done": 3, "disposed": 0}


def test_a_note_lands_on_an_ordinal_led_item(rig):
    _ordered(rig)
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#447", "text": "ask bob"}])
    assert res.returncode == 0, res.stderr
    assert "- [ ] 12. #447 then this · ask bob\n" in rig.body(REPO, EPIC)


def test_a_foreign_tick_on_an_ordered_item_is_a_tick(rig):
    """foreign_changes reads GitHub's own tick, which keeps the "1." marker."""
    _ordered(rig)
    rig.issue(REPO, EPIC, body=ORDERED.replace("1. [ ] #348", "1. [x] #348"))
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#447"}])
    assert res.returncode == 3 and "--accept-ticks" in res.stderr, res.stderr
    res = rig.edit(
        REPO, EPIC, [{"op": "tick", "ref": "#447"}], "--accept-ticks", "#348"
    )
    assert res.returncode == 0, res.stderr
    assert summary(res)["foreign_ticks"] == ["acme/widgets#348"]


def test_a_code_led_item_is_refused_loudly_by_tick(rig):
    """The decision above, end to end: no silent tick of a line GitHub doesn't link."""
    rig.issue(REPO, EPIC, body="## Tier 1\n\n- [ ] `#11` first thing\n")
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#11"}])
    assert res.returncode == 3 and "no checklist item leads with it" in res.stderr


# ---------------------------------------------------------------- F177

DISPOSED = """\
## Tier 1

- [x] #11 shipped
- [x] #12 second thing · not planned: superseded by #14; reopen if the SDK ships
- [x] #13 third thing · Out of epic: moved to acme/gadgets
- [ ] #14 still open · not planned yet, ask alice
- [x] #15 a thing that was not planned at first, then shipped
"""


def test_a_ticked_disposition_is_counted_apart_from_done():
    """CannObserv/processor#24 F177 (via #475): a not-planned item could only
    be ticked, so it counted as done. A ticked item with a " · " field that
    starts "not planned" or "out of epic" is "disposed"; an open one is open,
    and the words anywhere else in the line are just text."""
    assert ee.counts(DISPOSED.splitlines()) == {"open": 1, "done": 2, "disposed": 2}


def test_ticking_a_disposed_item_moves_it_to_disposed(rig):
    body = DISPOSED.replace("- [x] #12", "- [ ] #12")
    rig.issue(REPO, EPIC, body=body)
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#12"}])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["counts_before"] == {"open": 2, "done": 2, "disposed": 1}
    assert s["counts_after"] == {"open": 1, "done": 2, "disposed": 2}


@pytest.mark.parametrize(
    "ops, after",
    [
        (
            [{"op": "note", "ref": "#11", "text": "not planned: dropped"}],
            {"open": 1, "done": 1, "disposed": 3},
        ),
        (
            [{"op": "untick", "ref": "#13"}],
            {"open": 2, "done": 2, "disposed": 1},
        ),
        (
            [{"op": "set-line", "ref": "#13", "line": "- [x] #13 third thing"}],
            {"open": 1, "done": 3, "disposed": 1},
        ),
        (
            [
                {
                    "op": "add-line",
                    "section": "Tier 1",
                    "line": "- [x] #16 x · out of epic",
                }
            ],
            {"open": 1, "done": 2, "disposed": 3},
        ),
    ],
    ids=["note", "untick", "set-line", "add-line"],
)
def test_each_op_moves_the_disposed_count_it_implies(rig, ops, after):
    """The derived counts still match what the ops imply, with the third bucket."""
    rig.issue(REPO, EPIC, body=DISPOSED)
    rig.issue(REPO, 16)
    assert rig.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    res = rig.edit(REPO, EPIC, ops)
    assert res.returncode == 0, res.stderr
    assert summary(res)["counts_after"] == after


@pytest.mark.parametrize(
    "line, state",
    [
        # CR 1488: a "·" with no space before it separates no field.
        ("- [x] #12 A·Not planned refactor", "done"),
        # CR 1489: the phrase is the field, or ends at punctuation.
        ("- [x] #12 shipped · out of epic follow-up #20 filed", "done"),
        ("- [x] #12 shipped · not planned yet, ask alice", "done"),
        ("- [x] #12 x · not planned", "disposed"),
        ("- [x] #12 x · Not planned: superseded", "disposed"),
        ("- [x] #12 x · out of epic (moved to acme/gadgets)", "disposed"),
        ("- [x] #12 x · **not planned** — see #14", "disposed"),
        ("- [x] #12 x · out of epic; reopen if asked", "disposed"),
    ],
)
def test_a_disposition_is_a_whole_field_not_a_prefix(line, state):
    assert ee.item_state(line) == state


def test_box_re_names_its_marker_a_marker():
    """CR 1493: the group holds "1." and "1)" now, not only bullets."""
    assert ee.BOX_RE.match("1. [ ] #5 x").group("marker") == "1."
    assert ee.BOX_RE.match("- [x] #5 x").group("marker") == "-"


def test_the_template_says_what_may_lead_an_item():
    """CR 1490: #403 lets an ordinal lead and stops a code span leading."""
    text = (SCRIPTS.parent / "assets" / "epic-template.md").read_text()
    item = next(ln for ln in text.splitlines() if "**Checklist items**" in ln)
    assert "12. #447" in item and "1. [ ]" in item, item
    assert "code span" in item, item
