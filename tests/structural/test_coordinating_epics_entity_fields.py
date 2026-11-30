"""coordinating-epics: the field readers read a "·" an entity spells (#692).

#671 made the ref readers decode an HTML entity where GitHub does. The field
readers still read a line as written, so a " · " separator that arrives as an
entity was a field on GitHub and none to the editor. `- [x] #45 &#183; not
planned` renders as a ticked item with a " · not planned" field [measured, `gh
api markdown`, gfm, context gregoryfoster/skills, 2026-11-20 and 2026-11-30;
`&middot;` renders the same], and `item_state` counted it done, not disposed.

Read as GitHub shows them: `item_state`'s fields, the `note` op's last-field
check and `compact`'s kept disposition. Not decoded: a code span (GitHub shows
`&#183;` there as written, measured), an escaped "&", and a line's marker and
box (CR 2414). `note` and `compact` write the line's own text back, entity and
all, never the decoded form. `clean_title` turns an entity-spelled "·" into "-",
as it does a literal one.
"""

from __future__ import annotations

import importlib.util

import pytest

from tests.structural.coordinating_epics_rig import SCRIPTS, Rig, summary

REPO = "acme/widgets"
EPIC = 10


def _load():
    spec = importlib.util.spec_from_file_location(
        "_epic_edit", SCRIPTS / "_epic_edit.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ee = _load()


# ---------------------------------------------------------------- item_state


@pytest.mark.parametrize(
    "line, state",
    [
        ("- [x] #45 &#183; not planned", "disposed"),
        ("- [x] #45 &middot; not planned", "disposed"),
        ("- [x] #45 &#xB7; out of epic: moved", "disposed"),
        ("- [x] #45 &centerdot; not planned", "disposed"),
        ("- [x] #45&#32;&#183; not planned", "disposed"),
        ("- [x] #45 · not&#32;planned", "disposed"),
        ("- [x] #45 `&#183; not planned`", "done"),
        ("- [x] #45 \\&#183; not planned", "done"),
        ("- [x] #45&#183; not planned", "done"),
        ("- [ ] #45 &#183; not planned", "open"),
    ],
    ids=[
        "the-issues-line",
        "named",
        "hex",
        "centerdot",
        "an-entity-space-before-it",
        "an-entity-space-in-the-phrase",
        "in-a-code-span",
        "an-escaped-amp",
        "no-space-before-it",
        "open",
    ],
)
def test_692_item_state_reads_a_separator_an_entity_spells(line, state):
    """The issue's line, measured, is disposed. GitHub shows the code span's
    `&#183;` as written, and an escaped "&" starts no entity, so those two are
    done. A "·" with no space before it is text, spelled either way
    (CR 1488)."""
    assert ee.item_state(line) == state


def test_692_counts_read_it_too():
    lines = ["- [x] #45 &#183; not planned", "- [x] #46 done", "- [ ] #47 open"]
    assert ee.counts(lines) == {"open": 1, "done": 1, "disposed": 1}


@pytest.mark.parametrize(
    "line, fields",
    [
        ("- [x] #5 a &#183; b · c", ["b", "c"]),
        ("- [x] #5 a · not&#32;planned &middot; d", ["not&#32;planned", "d"]),
        ("- [x] #5 a `x &#183; y` &#183; z", ["z"]),
    ],
    ids=["mixed", "a-field-keeps-its-own-text", "code-holds-no-separator"],
)
def test_692_line_fields_are_the_lines_own_text(line, fields):
    """A field is a slice of the line as written: only the separator is read
    decoded, so a write that keeps a field keeps its entities."""
    assert [raw for raw, _ in ee.line_fields(line)] == fields


# ---------------------------------------------------------------- epic-edit.sh

BODY = """\
# Burn-down

- **Last check-in:** 2026-10-01T09:00Z

## Tier 1

- [x] #11 first thing &#183; not planned: superseded
- [ ] #12 second thing &#183; waiting on upstream
- [ ] #13 third thing &middot;
- [x] #14 fourth thing &#183; shipped

## Log

- 2026-10-01: created.
"""


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    r.issue(REPO, EPIC, body=BODY)
    for n in (11, 12, 13, 14):
        r.issue(REPO, n)
    res = r.edit(REPO, EPIC, [], "--adopt-live")
    assert res.returncode == 0, res.stderr
    return r


def test_692_the_summarys_counts_read_the_entity_separator(rig):
    res = rig.edit(REPO, EPIC, [{"op": "tick", "ref": "#12"}])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert s["counts_before"] == {"open": 2, "done": 1, "disposed": 1}
    assert s["counts_after"] == {"open": 1, "done": 2, "disposed": 1}


def test_692_a_note_already_there_behind_an_entity_separator_isnt_added_twice(rig):
    op = {"op": "note", "ref": "#12", "text": "waiting on upstream"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert "note already on #12's line" in res.stderr + res.stdout
    assert "- [ ] #12 second thing &#183; waiting on upstream\n" in rig.body(REPO, EPIC)


def test_692_a_note_after_a_trailing_entity_separator_takes_no_second(rig):
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#13", "text": "blocked"}])
    assert res.returncode == 0, res.stderr
    assert "- [ ] #13 third thing &middot; blocked\n" in rig.body(REPO, EPIC)


def test_692_a_note_keeps_the_lines_entities(rig):
    res = rig.edit(REPO, EPIC, [{"op": "note", "ref": "#14", "text": "live"}])
    assert res.returncode == 0, res.stderr
    assert "- [x] #14 fourth thing &#183; shipped · live\n" in rig.body(REPO, EPIC)


def test_692_a_note_led_by_an_entity_separator_takes_no_second(rig):
    """#405's rule for a note led by a "·", spelled as an entity."""
    op = {"op": "note", "ref": "#14", "text": "&#183; live"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert "- [x] #14 fourth thing &#183; shipped · live\n" in rig.body(REPO, EPIC)


def test_692_a_not_planned_note_after_an_entity_field_disposes(rig):
    op = {"op": "note", "ref": "#14", "text": "not planned"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    s = summary(res)
    assert (s["counts_before"]["disposed"], s["counts_after"]["disposed"]) == (1, 2)


def test_692_compact_keeps_a_disposition_an_entity_separates(rig):
    rig.comment(REPO, 11, 9001, body="**Coordinator record, acme/widgets#10**\n\nok")
    link = f"https://github.com/{REPO}/issues/11#issuecomment-9001"
    op = {"op": "compact", "ref": "#11", "link": link, "label": "record"}
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert (
        f"- [x] **#11** issue 11 · not planned: superseded · [record]({link})\n"
        in rig.body(REPO, EPIC)
    )
    s = summary(res)
    assert s["counts_after"] == s["counts_before"]


def test_692_compact_writes_a_kept_field_as_the_line_spells_it(tmp_path):
    r = Rig(tmp_path)
    r.issue(REPO, EPIC, body=BODY.replace("not planned: superseded", "not&#32;planned"))
    r.issue(REPO, 11)
    assert r.edit(REPO, EPIC, [], "--adopt-live").returncode == 0
    r.comment(REPO, 11, 9001, body="**Coordinator record, acme/widgets#10**\n\nok")
    link = f"https://github.com/{REPO}/issues/11#issuecomment-9001"
    res = r.edit(REPO, EPIC, [{"op": "compact", "ref": "#11", "link": link}])
    assert res.returncode == 0, res.stderr
    assert f"- [x] **#11** issue 11 · not&#32;planned · [verified]({link})\n" in r.body(
        REPO, EPIC
    )


# ---------------------------------------------------------------- clean_title


@pytest.mark.parametrize(
    "title, clean",
    [
        ("Cache &#183; not planned", "Cache - not planned"),
        ("Cache &middot; warm", "Cache - warm"),
        ("Cache `&#183;` warm", "Cache `&#183;` warm"),
    ],
    ids=["decimal", "named", "in-code-it-is-text"],
)
def test_692_clean_title_turns_an_entity_separator_into_a_dash(title, clean):
    """A title stands in the line as Markdown, where "&#183;" is a "·" that
    starts a field: "not planned" in it would dispose the item."""
    assert ee.clean_title(title, None, REPO) == clean


def test_692_compact_with_such_a_title_stays_done(rig):
    rig.issue(REPO, 14, title="Warm it &#183; not planned")
    rig.comment(REPO, 14, 9004, body="**Coordinator record, acme/widgets#10**\n\nok")
    link = f"https://github.com/{REPO}/issues/14#issuecomment-9004"
    res = rig.edit(REPO, EPIC, [{"op": "compact", "ref": "#14", "link": link}])
    assert res.returncode == 0, res.stderr
    assert f"- [x] **#14** Warm it - not planned · [verified]({link})\n" in rig.body(
        REPO, EPIC
    )
    s = summary(res)
    assert s["counts_after"] == s["counts_before"]


# ---------------------------------------------------------------- review

NOW = __import__("datetime").datetime(
    2026, 11, 30, tzinfo=__import__("datetime").timezone.utc
)


@pytest.mark.parametrize(
    "text, line",
    [
        ("&#32;&#183; x", "- [ ] #5 t · x"),
        ("&nbsp;· x", "- [ ] #5 t · x"),
        ("&#183;&#32;x", "- [ ] #5 t · x"),
        ("· &#32; x", "- [ ] #5 t · x"),
    ],
    ids=["entity-space-then-dot", "nbsp-then-dot", "dot-then-entity-space", "spaces"],
)
def test_cr2968_a_note_led_by_a_separator_after_an_entity_space_takes_no_second(
    text, line
):
    """ "&#32;&#183; x" was written after the editor's own " · ", and GitHub
    shows the two separators [measured: "t · &#32;&#183; x" renders
    "t ·  · x"]. The view is stripped of its white space first, then cut at
    the mapped index."""
    out, _, _ = ee.apply_ops(
        ["- [ ] #5 t"], [{"op": "note", "ref": "#5", "text": text}], REPO, NOW
    )
    assert out == [line]


def test_cr2968_a_note_that_is_only_a_separator_is_refused():
    with pytest.raises(ee.Refused, match="non-empty"):
        ee.apply_ops(
            ["- [ ] #5 t"],
            [{"op": "note", "ref": "#5", "text": "&#32;&#183;"}],
            REPO,
            NOW,
        )


@pytest.mark.parametrize(
    "line",
    [
        "- [x] #5 t &#183; not&nbsp;planned",
        "- [x] #5 t · not\xa0planned",
        "- [x] #5 t · not\tplanned",
        "- [x] #5 t · not  planned",
        "- [x] #5 t · out&nbsp;of&#32;epic: moved",
    ],
    ids=["nbsp-entity", "nbsp", "tab", "two-spaces", "out-of-epic"],
)
def test_cr2969_a_disposition_reads_through_any_white_space(line):
    """GitHub shows "not&nbsp;planned" as "not planned" after the field's "·"
    [measured], and a tab or two spaces render as one space."""
    assert ee.item_state(line) == "disposed"


@pytest.mark.parametrize(
    "title, clean",
    [
        ("Fix https://x.com/a&#183;b", "Fix https://x.com/a&#183;b"),
        ("Fix https://x.com/a·b", "Fix https://x.com/a·b"),
        ("See <https://x.com/a·b> · now", "See <https://x.com/a·b> - now"),
        (
            "See [a &#183; b](https://x.com/a&#183;b)",
            "See [a - b](https://x.com/a&#183;b)",
        ),
        ("Fix `a · b` &#183; c", "Fix `a - b` - c"),
    ],
    ids=[
        "entity-in-a-url",
        "literal-in-a-url",
        "angled",
        "a-links-text-and-target",
        "code",
    ],
)
def test_cr2971_clean_title_leaves_a_dot_in_a_url_as_written(title, clean):
    """GitHub shows a bare URL's entity as written and links its target with
    it ["https://x.com/a&#183;b" and "https://x.com/a·b", measured], so a dash
    there changes the target. A "·" in a URL has no white space before it,
    so it starts no field anyway. Link text is Markdown and is dashed; a
    literal "·" in code is dashed as the base dashed it, since the field
    readers split a literal one there."""
    assert ee.clean_title(title, None, REPO) == clean
