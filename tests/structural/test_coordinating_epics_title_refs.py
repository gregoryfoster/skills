"""coordinating-epics: clean_title reads a ref an entity spells in a title (#693).

`clean_title` makes an issue's title safe to stand in a checklist line (#654):
in another repo's title it qualifies a bare `#N`, and it puts a short
`name#N`, which links nowhere, in a code span. It matched the title as
written, so an entity-spelled `#` got past it, and worse: the base rewrote the
entity itself, turning "Fix &#35;7 thing" into "Fix &acme/gadgets#35;7 thing",
which GitHub links as the child repo's issue 35.

Measured with `gh api markdown` (gfm, context gregoryfoster/skills,
2026-11-20 and 2026-11-30): "Fix &#35;7 thing" links this repo's #7;
"Fix &CannObserv/watcher#35;7 thing" links CannObserv/watcher#35;
"name&#35;7" renders as the plain text "name#7"; and "`&#35;7`" shows
`&#35;7` as written, linking nothing. An escape is no fix: "\\&#35;7" renders
the text "&#35;7", and GitHub then links #35 in it. So a ref an entity spells,
in any title, goes into a code span as written, and reads in the line as it
does on its own issue.
"""

from __future__ import annotations

import importlib.util

import pytest

from tests.structural.coordinating_epics_rig import SCRIPTS, Rig

REPO = "acme/widgets"
EPIC = 10
CHILD = "acme/gadgets"


def _load():
    spec = importlib.util.spec_from_file_location(
        "_epic_edit", SCRIPTS / "_epic_edit.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ee = _load()


@pytest.mark.parametrize(
    "title, clean",
    [
        ("Fix &#35;7 thing", "Fix `&#35;7` thing"),
        ("Fix &#x23;7 thing", "Fix `&#x23;7` thing"),
        ("Fix &num;7 thing", "Fix `&num;7` thing"),
        ("Fix #5&#52; thing", "Fix `#5&#52;` thing"),
        ("Fix CannObserv/watcher&#35;7", "Fix CannObserv/watcher&#35;7"),
        ("name&#35;7 x", "`name&#35;7` x"),
        ("&#97;#7 a", "`&#97;#7` a"),
        ("x&#47;#7 path", "x&#47;acme/gadgets#7 path"),
        ("Fix #7 and &#35;8", "Fix acme/gadgets#7 and `&#35;8`"),
    ],
    ids=[
        "the-issues-title",
        "hex",
        "named",
        "a-digit-an-entity-spells",
        "a-qualified-ref",
        "the-short-ref-half",
        "a-letter-an-entity-spells-makes-a-short-ref",
        "an-entity-slash-before-a-plain-ref",
        "plain-and-entity-together",
    ],
)
def test_693_a_foreign_titles_entity_ref_goes_in_a_code_span(title, clean):
    """A ref whose own text an entity spells is written as code where its
    plain form would be rewritten. A qualified one already links its repo's
    issue, spelled either way, so it stays. A plain ref with an entity only
    before it is qualified as before: GitHub reads "x/acme/gadgets#7" as that
    issue (#691)."""
    assert ee.clean_title(title, CHILD, REPO) == clean


@pytest.mark.parametrize(
    "title, clean",
    [
        ("Fix &#35;7 thing", "Fix &#35;7 thing"),
        ("name&#35;7 x", "`name&#35;7` x"),
    ],
    ids=["a-hash-is-this-repos-anyway", "the-short-ref-half"],
)
def test_693_an_own_titles_short_ref_an_entity_spells_goes_in_a_code_span(title, clean):
    """In the host's own title a bare #7 links the host's #7 whichever way it
    is spelled, as a plain one does. A short ref links nowhere either way, and
    the lint refuses one as written or spelled."""
    assert ee.clean_title(title, None, REPO) == clean


def test_693_a_ref_already_in_a_titles_code_span_is_left_as_written():
    """GitHub links no ref in code, so there is nothing to qualify. The base
    rewrote "`#5`" to "`acme/gadgets#5`", changing the code's text."""
    assert ee.clean_title("Fix `#5` and `n#6`", CHILD, REPO) == "Fix `#5` and `n#6`"


def test_693_the_written_line_names_only_its_subject():
    title = ee.clean_title("Fix &#35;7 thing", CHILD, REPO)
    line = f"- [x] **{CHILD}#3** {title} · [verified](https://example.com/)"
    assert ee.refs_in([line], REPO) == {f"{CHILD}#3"}


BODY = """\
# Burn-down

- **Last check-in:** 2026-10-01T09:00Z

## Tier 1

- [x] #11 first thing
- [x] acme/gadgets#3 upstream fix · merged upstream

## Log

- 2026-10-01: created.
"""


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    r.issue(REPO, EPIC, body=BODY)
    r.issue(REPO, 11)
    r.issue(CHILD, 3)
    res = r.edit(REPO, EPIC, [], "--adopt-live")
    assert res.returncode == 0, res.stderr
    return r


def _record(rig, repo, num, cid):
    rig.comment(repo, num, cid, body="**Coordinator record, acme/widgets#10**\n\nok")
    return f"https://github.com/{repo}/issues/{num}#issuecomment-{cid}"


def test_693_compact_writes_a_foreign_titles_entity_ref_as_code(rig):
    """The issue's red test, verbatim."""
    link = _record(rig, CHILD, 3, 9003)
    op = {
        "op": "compact",
        "ref": f"{CHILD}#3",
        "link": link,
        "title": "Fix &#35;7 thing",
    }
    res = rig.edit(REPO, EPIC, [op])
    assert res.returncode == 0, res.stderr
    assert f"- [x] **{CHILD}#3** Fix `&#35;7` thing · [verified]({link})\n" in rig.body(
        REPO, EPIC
    )


def test_693_compact_writes_an_own_titles_short_ref_an_entity_spells_as_code(rig):
    """The lint reads the line decoded, so the base wrote "name&#35;7" and then
    refused its own line as a short ref that links nowhere."""
    rig.issue(REPO, 11, title="Bump name&#35;7 pin")
    link = _record(rig, REPO, 11, 9011)
    res = rig.edit(REPO, EPIC, [{"op": "compact", "ref": "#11", "link": link}])
    assert res.returncode == 0, res.stderr
    assert f"- [x] **#11** Bump `name&#35;7` pin · [verified]({link})\n" in rig.body(
        REPO, EPIC
    )


# ---------------------------------------------------------------- review


@pytest.mark.parametrize(
    "title, child, clean",
    [
        (
            "Run `pip install https://x.com/p.whl pkg#1`",
            CHILD,
            "Run `pip install https://x.com/p.whl pkg#1`",
        ),
        (
            "Run `pip install https://x.com/p.whl pkg#1`",
            None,
            "Run `pip install https://x.com/p.whl pkg#1`",
        ),
        ("`see https://x.com #5`", CHILD, "`see https://x.com #5`"),
        (
            "`curl https://x.com` then #5",
            CHILD,
            "`curl https://x.com` then acme/gadgets#5",
        ),
        ("[a `b](u) c` #5", CHILD, "[a `b](u) c` acme/gadgets#5"),
    ],
    ids=[
        "a-url-in-code-foreign",
        "a-url-in-code-own",
        "a-ref-in-code-after-a-url",
        "a-ref-after-code-holding-a-url",
        "code-outranks-a-links-brackets",
    ],
)
def test_cr2965_a_titles_code_span_is_opaque_to_links_and_urls(title, child, clean):
    """A title was split at URL and link boundaries before its code spans were
    found, so a span holding a URL broke apart: a short ref in it got nested
    backticks, and a foreign ref in it was qualified inside the code. GitHub
    renders each of these titles' code spans whole, and links the #5 after
    "[a `b](u) c`" [measured]: a span opened first outranks a link's
    brackets."""
    assert ee.clean_title(title, child, REPO) == clean


def test_cr2967_shown_maps_an_escapes_two_characters_each_to_its_own():
    view, pos = ee.shown("a\\#b&#183;c")
    assert view == "a\\#b·c"
    assert pos == [0, 1, 2, 3, 4, 10, 11]


def test_cr2967_a_foreign_titles_ref_after_an_escaped_hash_is_qualified():
    """GitHub links "\\#5" as this repo's #5, and "\\CannObserv/watcher#5" as
    watcher's [both measured]. Mapped to the backslash, the ref's own text
    looked entity-spelled and went into a code span; the base qualified it."""
    assert ee.clean_title("fix \\#5 now", CHILD, REPO) == "fix \\acme/gadgets#5 now"
