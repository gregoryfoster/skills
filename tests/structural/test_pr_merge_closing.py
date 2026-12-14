"""`pr-merge.sh`: the closing-keyword guards are steps, not prose (#768).

`pr-mode.md` carried three guards against a merge closing an issue it
shouldn't: a keyword grep over the PR body file, a check that
`closingIssuesReferences` is exactly the `Closes` issues, and a post-merge
reopen. All three were prose, and an on-green ship ran past every one:
CannObserv/wslcb-licensing-tracker PR #288's body opened "Refs #287 …
**Close #287 by hand once they're done.**", GitHub linked #287, the merge
closed it, and it stayed closed. So each guard is now a `pr-merge.sh`
subcommand that refuses or acts:

- `check-body <file>`: exit 5 on any closing-keyword hit that isn't a whole
  `Closes #N` line;
- `check-pr <pr>`, and `merge` before the wait and again just before the
  merge: exit 5 when `closingIssuesReferences` differs from the body's
  `Closes #N` lines, either way;
- `post-merge <pr>`: reopens, with a comment, each issue this PR closed
  that no `Closes #N` line declares, and prints each issue's state.

The fake `gh` and the `World` are test_pr_merge.py's.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.structural.test_pr_merge import World, _merged_line

# CannObserv/wslcb-licensing-tracker PR #288's opening line, as merged.
WSLCB_288 = (
    "Refs #287. Not `Closes`: the cadence-PR proof (≈ Fri 12-18), the first "
    "Dependabot and refresh PRs under CI, and the ruleset change are still to "
    "come. **Close #287 by hand once they're done.**\n\n## Summary\n\nStuff.\n"
)
MERGED_AT = "2026-12-13T21:50:00Z"


@pytest.fixture
def world(tmp_path: Path) -> World:
    if shutil.which("jq") is None:
        pytest.skip("the fake gh applies --jq with jq")
    return World(tmp_path)


def _body(world: World, text: str):
    path = world.root / "body.md"
    path.write_text(text)
    return world.run("check-body", str(path))


def _reopens(world: World) -> list[str]:
    return [c for c in world.calls() if c.startswith("gh\tissue\treopen")]


# --- check-body ------------------------------------------------------------


def test_check_body_refuses_the_wslcb_288_body(world):
    result = _body(world, WSLCB_288)
    assert result.returncode == 5, (result.returncode, result.stdout, result.stderr)
    assert "stray\t1\t" in result.stdout, result.stdout
    assert "Close #287 by hand" in result.stdout


def test_check_body_passes_closes_lines_and_lists_them(world):
    result = _body(world, "Summary.\n\nCloses #12\nCloses #13\r\nRefs #14\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["closes\t12", "closes\t13"]


@pytest.mark.parametrize(
    "line",
    [
        "This doesn't close #12",
        "- [ ] Close #12 once they pass",
        "Closes #12, #13",
        "Closes #12?",
        "Fixes: owner/repo#12",
        "resolves https://github.com/o/r/issues/12",
        "  Closes #12",
    ],
)
def test_check_body_refuses_every_keyword_that_is_not_a_closes_line(world, line):
    result = _body(world, f"Summary.\n\n{line}\n")
    assert result.returncode == 5, (line, result.stdout, result.stderr)
    assert "stray\t3\t" in result.stdout, result.stdout


def test_check_body_without_a_readable_file_is_no_verdict(world):
    result = world.run("check-body", str(world.root / "absent.md"))
    assert result.returncode == 2, result.stderr


# --- before the merge ------------------------------------------------------


def test_the_wslcb_288_pr_is_refused_before_the_wait(world):
    world.closing(refs=[287], body=WSLCB_288)
    result = world.merge()
    assert result.returncode == 5, (result.returncode, result.stderr)
    assert world.merges() == []
    assert "#287" in result.stderr, result.stderr
    assert not [c for c in world.calls() if "check-runs" in c], "waited before refusing"


def test_declared_closes_that_github_lists_merge(world):
    world.closing(refs=[12, 13], body="Closes #12\nCloses #13\n")
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert _merged_line(result)[0] == "merged"


def test_a_declared_close_github_does_not_list_is_refused(world):
    world.closing(refs=[], body="Closes #12\n")
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert world.merges() == []
    assert "#12" in result.stderr, result.stderr


def test_another_repositorys_issue_is_refused(world):
    world.closing(refs=[12, "x/y#12"], body="Closes #12\n")
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert "x/y#12" in result.stderr, result.stderr


def test_a_link_added_during_the_wait_is_refused_before_the_merge(world):
    world.closing(refs=[12], body="Closes #12\n", n=1)
    world.closing(refs=[12, 99], body="Closes #12\n", n=2)
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert world.merges() == []
    assert "#99" in result.stderr, result.stderr


def test_a_gh_that_cannot_read_the_links_is_no_verdict_never_a_skip(world):
    world.fail("closing", 'Unknown JSON field: "closingIssuesReferences"')
    result = world.merge()
    assert result.returncode == 2, result.stderr
    assert world.merges() == []
    assert "closingIssuesReferences" in result.stderr


def test_check_pr_answers_without_merging(world):
    world.closing(refs=[287], body=WSLCB_288)
    result = world.run("check-pr", "42")
    assert result.returncode == 5, result.stderr
    world.closing(refs=[12], body="Closes #12\n")
    result = world.run("check-pr", "42")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["closes\t12"]
    assert world.merges() == []


# --- after the merge -------------------------------------------------------


def _merged(world: World, refs, body, search=()):
    world.closing(refs=refs, body=body, state="MERGED", merged_at=MERGED_AT)
    world.answer("issues-closed", [{"number": n} for n in search])


def test_post_merge_reopens_the_wslcb_288_issue(world):
    _merged(world, [287], WSLCB_288)
    world.issue(287, closer={"number": 42})
    result = world.run("post-merge", "42")
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert "reopened\t287" in result.stdout.splitlines(), result.stdout
    reopens = _reopens(world)
    assert len(reopens) == 1 and reopens[0].startswith(
        "gh\tissue\treopen\t287\t--comment"
    ), reopens


def test_post_merge_leaves_declared_closes_closed(world):
    _merged(world, [12], "Closes #12\n")
    world.issue(12, closer={"number": 42})
    result = world.run("post-merge", "42")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["closed\t12"]
    assert _reopens(world) == []


def test_post_merge_says_a_declared_issue_the_merge_left_open(world):
    _merged(world, [], "Closes #12\n")
    world.issue(12, state="OPEN")
    result = world.run("post-merge", "42")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["open\t12"]


def test_post_merge_finds_a_dropped_sidebar_link_through_the_search(world):
    _merged(world, [], "Summary.\n", search=[55])
    world.issue(55, closer={"number": 42})
    result = world.run("post-merge", "42")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["reopened\t55"]
    search = [c for c in world.calls() if c.startswith("gh\tissue\tlist")]
    assert search and f"closed:{MERGED_AT}..2026-12-13T21:55:00Z" in search[0], search


def test_post_merge_counts_a_commit_the_pr_brought_in(world):
    _merged(world, [], "Summary.\n", search=[56])
    world.issue(56, closer={"associatedPullRequests": {"nodes": [{"number": 42}]}})
    result = world.run("post-merge", "42")
    assert result.stdout.splitlines() == ["reopened\t56"], result.stderr


@pytest.mark.parametrize(
    "closer",
    [None, {"number": 41}, {"associatedPullRequests": {"nodes": []}}],
    ids=["manual", "another PR", "a commit pushed straight to the branch"],
)
def test_post_merge_leaves_an_issue_this_pr_did_not_close(world, closer):
    _merged(world, [], "Summary.\n", search=[57])
    world.issue(57, closer=closer)
    result = world.run("post-merge", "42")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == []
    assert _reopens(world) == []


def test_post_merge_refuses_a_pr_that_has_not_merged(world):
    world.closing(refs=[12], body="Closes #12\n", state="OPEN")
    result = world.run("post-merge", "42")
    assert result.returncode == 5, result.stderr
    assert _reopens(world) == []


def test_a_failed_reopen_is_no_verdict(world):
    _merged(world, [287], WSLCB_288)
    world.issue(287, closer={"number": 42})
    world.fail("reopen", "HTTP 403: Resource not accessible")
    result = world.run("post-merge", "42")
    assert result.returncode == 2, result.stderr
    assert "HTTP 403" in result.stderr


def test_a_failed_closer_read_is_no_verdict(world):
    _merged(world, [12], "Closes #12\n")
    world.fail("issue-12", "GraphQL: rate limited")
    result = world.run("post-merge", "42")
    assert result.returncode == 2, result.stderr


# --- CR 4169: a number that names nothing ----------------------------------


def test_post_merge_skips_a_number_that_names_nothing(world):
    _merged(world, [12], "Closes #12\n\nThis fixes #9999 too.\n")
    world.issue(12, closer={"number": 42})
    (world.dir / "issue-9999.failout").write_text(
        '{"data":{"repository":{"issueOrPullRequest":null}},"errors":[{"type":'
        '"NOT_FOUND","path":["repository","issueOrPullRequest"],"message":"x"}]}'
    )
    result = world.run("post-merge", "42")
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert result.stdout.splitlines() == ["closed\t12"]
    assert "#9999 names no issue" in result.stderr, result.stderr


def test_post_merge_still_stops_on_another_graphql_error(world):
    _merged(world, [12], "Closes #12\n")
    (world.dir / "issue-12.failout").write_text(
        '{"errors":[{"type":"RATE_LIMITED","message":"slow down"}]}'
    )
    result = world.run("post-merge", "42")
    assert result.returncode == 2, result.stderr


# --- CR 4170: closes the body can't see ------------------------------------


def test_a_commit_message_that_closes_an_undeclared_issue_is_refused(world):
    world.closing(refs=[12], body="Closes #12\n")
    world.commits("fix: #77 — a typo", "feat: the thing (#12)")
    result = world.merge()
    assert result.returncode == 5, (result.returncode, result.stderr)
    assert world.merges() == []
    assert "#77" in result.stderr and "commit messages" in result.stderr
    assert world.run("check-pr", "42").returncode == 5


def test_a_commit_that_closes_a_declared_issue_merges(world):
    world.closing(refs=[12], body="Closes #12\n")
    world.commits("feat: the thing\n\nCloses #12")
    result = world.merge()
    assert result.returncode == 0, result.stderr


def test_a_subject_that_closes_an_undeclared_issue_is_refused(world):
    result = world.merge("--subject", "release: fixes #5")
    assert result.returncode == 5, (result.returncode, result.stderr)
    assert world.merges() == []
    assert "subject" in result.stderr


def test_a_rendered_title_that_closes_an_undeclared_issue_is_refused(world):
    from tests.structural.test_pr_merge import _pr

    world.answer("pr", _pr(title="Fix #5 crash"))
    (world.root / ".skills").mkdir()
    (world.root / ".skills" / "pr_merge_subject").write_text("{title} (#{number})\n")
    result = world.merge()
    assert result.returncode == 5, (result.returncode, result.stderr)
    assert world.merges() == []


def test_the_reopen_comment_names_commits_too(world):
    _merged(world, [287], WSLCB_288)
    world.issue(287, closer={"number": 42})
    world.run("post-merge", "42")
    reopen = [c for c in world.calls() if c.startswith("gh\tissue\treopen")][0]
    assert "one of its commits" in reopen, reopen
