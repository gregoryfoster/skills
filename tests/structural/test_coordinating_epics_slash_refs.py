"""coordinating-epics: a ref after a "/" is read where GitHub links it (#691).

`NOT_IN_WORD` put "/" among the characters that may not stand before a ref's
"#", which is right inside a URL and an under-read outside one. Now "/" goes,
and `ref_text` reads a URL GitHub autolinks as one neutral mark, as it already
read a Markdown link's, so a URL's fragment still names nothing.

Every rendering here was measured with `gh api markdown` (gfm mode, context
gregoryfoster/skills, 2026-11-20 and 2026-11-30). GitHub autolinks a bare
"http://", "https://" (any case) or lowercase "www." that no ASCII letter
stands before: "xhttps://" isn't one, "9https://" and "éhttps://" are. It runs
to white space or "<". In angle brackets it autolinks http(s) and mailto;
"<ftp://…>" renders as text, and the ref in it links.
"""

from __future__ import annotations

import importlib.util
import json

import pytest

from tests.structural.coordinating_epics_rig import SCRIPTS, Rig, summary

REPO = "acme/widgets"
EPIC = 10
H = REPO.lower()


def _load():
    spec = importlib.util.spec_from_file_location(
        "_epic_edit", SCRIPTS / "_epic_edit.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ee = _load()


def k(n: int, repo: str = H) -> str:
    return f"{repo}#{n}"


# ---------------------------------------------------------------- refs_in


@pytest.mark.parametrize(
    "line, refs",
    [
        ("word/#83", {k(83)}),
        ("/#82", {k(82)}),
        ("a/b/#84", {k(84)}),
        ("https://example.com/a/#100", set()),
    ],
    ids=["word-slash", "slash-alone", "a-path", "a-urls-fragment"],
)
def test_691_the_issues_table_reads_as_github_links_it(line, refs):
    assert ee.refs_in([line], REPO) == refs


@pytest.mark.parametrize(
    "line, refs",
    [
        ("www.example.com/a/#101 next", set()),
        ("see http://example.com/#102, #103", {k(103)}),
        ("<https://example.com/a/#104>", set()),
        ("<http://example.com/#16> #18", {k(18)}),
        ("<HTTP://x.com/#142>", set()),
        ("<mailto:a@b.c/#141>", set()),
        ("<https://example.com>#146", {k(146)}),
        ("x(https://example.com/#113)", set()),
        ("x:https://example.com/#114", set()),
        ('"https://example.com/#115"', set()),
        ("-https://example.com/#116", set()),
        ("_https://example.com/#143", set()),
        ("9https://example.com/#144", set()),
        ("éhttps://example.com/#132", set()),
        ("HTTPS://example.com/#120", set()),
        ("www.example.com#124", set()),
        ("https://example.com/a/(b)/#109", set()),
        ("see https://example.com/a,#145 b", set()),
        ("https://example.com/a&lt;#23", set()),
        ("https://example.com/a&#47;#119", set()),
    ],
    ids=[
        "www",
        "a-bare-ref-after-a-url",
        "angled",
        "a-ref-after-an-angled-url",
        "angled-upper-case",
        "angled-mailto",
        "a-ref-against-an-angled-url",
        "after-a-paren",
        "after-a-colon",
        "after-a-quote",
        "after-a-hyphen",
        "after-an-underscore",
        "after-a-digit",
        "after-a-non-ascii-letter",
        "upper-case-scheme",
        "www-fragment-with-no-slash",
        "parens-in-the-path",
        "a-comma-in-the-path",
        "an-entity-lt-in-the-path",
        "an-entity-slash-in-the-path",
    ],
)
def test_691_a_url_github_autolinks_holds_no_ref(line, refs):
    assert ee.refs_in([line], REPO) == refs


@pytest.mark.parametrize(
    "line, refs",
    [
        ("xhttps://example.com/#111", {k(111)}),
        ("WWW.example.com/#140", {k(140)}),
        ("ftp://example.com/#105", {k(105)}),
        ("<ftp://example.com/#12>", {k(12)}),
        ("example.com/#107", {k(107)}),
        ("mailto:a@b.c/#108", {k(108)}),
        ("../#7", {k(7)}),
        ("x/gregoryfoster/skills#5", {k(5, "gregoryfoster/skills")}),
        ("x/CannObserv/watcher#5, #6", {k(5, "cannobserv/watcher"), k(6)}),
        ("github.com/CannObserv/watcher#9", {k(9, "cannobserv/watcher")}),
    ],
    ids=[
        "after-a-letter-no-url",
        "upper-case-www-no-url",
        "ftp-no-url",
        "angled-ftp-no-url",
        "no-scheme-no-url",
        "bare-mailto-ends-before-the-slash",
        "dot-dot-slash",
        "a-qualified-ref-after-a-slash",
        "and-a-bare-one-after-it",
        "a-host-with-no-scheme",
    ],
)
def test_691_text_github_doesnt_autolink_holds_the_ref(line, refs):
    assert ee.refs_in([line], REPO) == refs


@pytest.mark.parametrize(
    "line",
    [
        "https://#126",
        "see https://exa_mple.com/#128",
        "see www.exa_mple.com/#129",
        "a https://github.com/CannObserv/watcher/issues/5/#14",
    ],
    ids=[
        "no-host",
        "underscore-in-the-host",
        "underscore-in-a-www-host",
        "an-issue-url-with-a-trailing-slash",
    ],
)
def test_691_a_url_github_refuses_to_autolink_is_an_accepted_under_read(line):
    """GitHub validates the host, so it links the ref in the first three, and
    links the issue in the last. The readers take any http(s) or www. run as
    a URL: an under-read, the direction the base erred in for every one."""
    assert ee.refs_in([line], REPO) == set()


def test_691_a_link_still_reads_as_before():
    lines = [
        "[s](#3-rescan) and [plan](docs/plan.md#2-steps) and [t](a/#4)",
        "https://github.com/cli/cli/issues/89#issuecomment-1, #6",
    ]
    assert ee.refs_in(lines, REPO) == {"cli/cli#89", k(6)}


# ---------------------------------------------------------------- the lint


def test_691_the_lint_reads_a_bare_ref_after_a_slash_and_a_qualified_one():
    problems = ee.lint(["see x/CannObserv/watcher#5, #6 too"], REPO, False, known={6})
    assert any("bare #6 after CannObserv/watcher#" in p for p in problems), problems


def test_691_a_www_url_with_a_fragment_isnt_a_short_ref():
    """It was: "www.example.com#124" read as a short ref that links nowhere.
    GitHub renders it as a link to www.example.com."""
    assert ee.lint(["see www.example.com#124 here"], REPO, False) == []


@pytest.fixture
def adopted(tmp_path):
    r = Rig(tmp_path)
    r.issue(
        REPO,
        EPIC,
        body="# Burn-down\n\n## Tier 1\n\n- [ ] #11 first\n\n## Log\n\n- created.\n",
    )
    r.issue(REPO, 11)
    res = r.edit(REPO, EPIC, [], "--adopt-live")
    assert res.returncode == 0, res.stderr
    return r


def test_691_account_counts_a_ref_after_a_slash(adopted):
    """The issue's first harm: an open issue whose only mention follows a "/"
    read as unlisted."""
    adopted.issue(REPO, 15)
    ops = [{"op": "log", "text": "{today}: see notes/#15 for the plan."}]
    res = adopted.edit(REPO, EPIC, ops, "--account")
    assert res.returncode == 0, res.stderr


def test_691_account_still_refuses_an_issue_named_only_in_a_urls_fragment(adopted):
    adopted.issue(REPO, 15)
    ops = [{"op": "log", "text": "{today}: see https://example.com/a/#15 here."}]
    res = adopted.edit(REPO, EPIC, ops, "--account")
    assert res.returncode == 3, res.stderr
    assert summary(res)["unlisted"] == [15]


def test_691_the_lint_refuses_a_number_past_the_highest_after_a_slash(adopted):
    """The issue's hazard, decided as CR 2417 was: the lint reads what GitHub
    renders, and GitHub links this repo's #9999 here."""
    ops = [{"op": "log", "text": "{today}: see x/#9999 here."}]
    res = adopted.edit(REPO, EPIC, ops)
    assert res.returncode == 3, res.stderr
    assert "#9999 is above" in res.stderr


def test_691_a_scans_new_issue_mentioned_after_a_slash_is_mentioned(adopted):
    adopted.issue(REPO, 15)
    report = adopted.tmp / "scan.json"
    report.write_text(
        json.dumps(
            {
                "repo": REPO,
                "epic": EPIC,
                "now": "2026-10-14T18:03:27Z",
                "max_number": 15,
                "updated_since": [],
                "new_numbers": [{"number": 15, "kind": "issue"}],
            }
        )
    )
    ops = [{"op": "log", "text": "{today}: filed notes/#15."}]
    res = adopted.edit(REPO, EPIC, ops, "--scan", str(report))
    assert res.returncode == 0, res.stderr


# ---------------------------------------------------------------- clean_title


@pytest.mark.parametrize(
    "title, clean",
    [
        ("Fix x/#148 thing", "Fix x/acme/gadgets#148 thing"),
        (
            "Fix https://example.com/a/#147 thing",
            "Fix https://example.com/a/#147 thing",
        ),
        ("See <https://example.com/a/#5> now", "See <https://example.com/a/#5> now"),
        ("See [doc](a/#5) now", "See [doc](a/#5) now"),
        ("See www.example.com#124 now", "See www.example.com#124 now"),
    ],
    ids=[
        "a-ref-after-a-slash",
        "a-urls-fragment",
        "angled",
        "a-link-target",
        "a-www-url-is-no-short-ref",
    ],
)
def test_691_clean_title_qualifies_a_ref_after_a_slash_but_no_url(title, clean):
    """A foreign title's bare ref is qualified where GitHub would link this
    repo's; a URL's fragment and a link's target are left as written."""
    assert ee.clean_title(title, "acme/gadgets", REPO) == clean


# ---------------------------------------------------------------- review


TABLE = ["| a | b |", "|---|---|"]


@pytest.mark.parametrize(
    "row, refs",
    [
        ("|https://example.com/x|#6|", {k(6)}),
        ("| #5 x |https://example.com/x|#6|", {k(5), k(6)}),
        ("|www.example.com/x|#7|", {k(7)}),
        ("| https://example.com/x\\|#8 |", set()),
    ],
    ids=["a-url-cell", "a-row-led-by-a-ref", "a-www-cell", "an-escaped-pipe"],
)
def test_cr2964_a_url_ends_at_a_rows_cell_pipe(row, refs):
    """GFM splits a row's cells before it reads a URL, so a bare URL ends at
    the pipe and the next cell's ref links [measured: "|https://example.com/x|
    #6|" as a body row links #6]. Outside a table the pipe is part of the URL
    ["see https://example.com/x|#6 ok" is one link, measured]. An escaped pipe
    splits no cell."""
    assert ee.refs_in([*TABLE, row], REPO) == refs
    assert ee.refs_in(["see https://example.com/x|#6 ok"], REPO) == set()


def test_cr2964_the_lint_reads_a_rows_cells_apart():
    problems = ee.lint(
        ["|https://example.com/x|CannObserv/watcher#5, #6|"],
        REPO,
        False,
        in_table=[True],
        known=frozenset({6}),
    )
    assert any("bare #6 after CannObserv/watcher#" in p for p in problems), problems


@pytest.mark.parametrize(
    "line, refs",
    [
        ("a.www.example.com/#5", {k(5)}),
        ("x-www.example.com/#5", {k(5)}),
        ("1www.example.com/#5", {k(5)}),
        ("[www.example.com/#5", {k(5)}),
        ('"www.example.com/#5', {k(5)}),
        (":www.example.com/#5", {k(5)}),
        ("éwww.example.com/#5", {k(5)}),
        ("<www.example.com/#5", {k(5)}),
        ("*www.example.com/#5*", set()),
        ("(www.example.com/#5)", set()),
        ("~www.example.com/#5~", set()),
        ("_www.example.com/#5_", set()),
        ("é www.example.com/#5", set()),
        ("x-https://example.com/#5", set()),
    ],
    ids=[
        "after-a-dot",
        "after-a-hyphen",
        "after-a-digit",
        "after-a-bracket",
        "after-a-quote",
        "after-a-colon",
        "after-a-non-ascii-letter",
        "after-an-angle",
        "after-a-star",
        "after-a-paren",
        "after-a-tilde",
        "after-an-underscore",
        "after-white-space",
        "https-after-a-hyphen-still-is",
    ],
)
def test_cr2966_www_autolinks_only_at_a_start_white_space_or_emphasis(line, refs):
    """GitHub autolinks "www." only at a line's start, after white space, or
    after "*", "_", "~" or "(" [each measured, 2026-11-30]; elsewhere it links
    the ref after it. The http(s) side is looser, as measured for #691."""
    assert ee.refs_in([line], REPO) == refs


def test_cr2966_a_foreign_titles_ref_after_such_a_www_is_qualified():
    """Left bare, it would link this repo's #5 in the line."""
    title = "a.www.example.com/#5 thing"
    assert ee.clean_title(title, "acme/gadgets", REPO) == (
        "a.www.example.com/acme/gadgets#5 thing"
    )
