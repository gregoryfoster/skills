"""`pr` mode: a closing keyword can't be retracted by editing a PR body (#565).

`references/pr-mode.md` § The PR pass invites a body edit "only if the scope
changed", and the likeliest change is an issue that failed the HARD-GATE after
the PR opened. Editing its `Closes #<n>` line out doesn't reliably unlink it:
GitHub kept the Development-sidebar link and closed the issue at the merge,
twice, in a consumer repo. A checklist imperative to a human ("Close #<n> once
they pass") closed one too, and neither a negation nor trailing punctuation
defeats the parser.

So the PR pass checks the body file before `gh pr create` and before any
body edit, and the post-merge pass checks that the merge closed nothing
outside the PR's `Closes` lines. Since #768 both are `pr-merge.sh`
subcommands (`check-body`, `post-merge`), not prose: an on-green ship ran
past the prose. Their behaviour is pinned in test_pr_merge_closing.py; this
file pins the pattern, the closer query, and what the reference tells the
agent.

The grep is pinned by behaviour, not by its text: it is lifted from the
script and run here, on the host's own `grep`, against the issue's cases.
That is what caught the issue's proposed pattern missing two forms GitHub also
honours, `owner/repo#<n>` and a full issue URL. Measured on BSD grep 2.6.0
(macOS `/usr/bin/grep`) and GNU grep 3.11: `\\b` works under `-E` on both.

No API calls. The `gh` fields the prose names were measured read-only against
this repo's own PR #178, whose body's "the tooling written to fix #167" put
#167 in its `closingIssuesReferences`. The closer query was run read-only on
2026-11-06 against issues 167, 101, 172 and 102, and named PRs 170, 106, 175
and 106: their `closedAt` trails `mergedAt` by one to two seconds, so a time
comparison was never the test (CR 1847).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests.utils.skill_loader import SKILLS_DIR

REF = SKILLS_DIR / "shipping-work" / "references" / "pr-mode.md"
SCRIPT = SKILLS_DIR / "shipping-work" / "scripts" / "pr-merge.sh"


def _text() -> str:
    return REF.read_text()


def _section(heading: str) -> str:
    text = _text()
    start = text.index(heading)
    nxt = text.find("\n## ", start + len(heading))
    return text[start : nxt if nxt != -1 else len(text)]


def _script_var(name: str) -> str:
    """The single-quoted value of `<name>='...'` in pr-merge.sh."""
    found = re.findall(rf"^{name}='([^']+)'$", SCRIPT.read_text(), re.M)
    assert len(found) == 1, f"expected one {name}='...' in {SCRIPT.name}: {found}"
    return found[0]


def _grep_pattern() -> str:
    """The closing-keyword pattern `check-body` and `post-merge` grep with."""
    return _script_var("CLOSING_ERE")


GREPS = [g for g in ("grep", "ggrep") if shutil.which(g)]

# The issue's own cases, verbatim in shape, with <n> as 12, then the two forms
# the proposed pattern missed.
MUST_HIT = [
    "Closes #12",
    "- [ ] Close #12 once they pass",
    "Closes #12?",
    "This doesn't close #12",
    "Fixes: #12",
    "fixed #12",
    "RESOLVES   #12",
    "Closes owner/repo#12",
    "Closes: owner/repo#12",
    "Closes https://github.com/owner/repo/issues/12",
]

# Not closing keywords to GitHub: `Refs`, a keyword not followed by the
# reference, and a word that merely contains one.
MUST_MISS = [
    "Refs #12",
    "closing #12",
    "See the close of #12 later",
    "enclosed #12",
    "prefixes #12",
]


@pytest.mark.parametrize("grep", GREPS)
@pytest.mark.parametrize("line", MUST_HIT)
def test_the_reference_grep_finds_every_closing_form(grep, line, tmp_path):
    body = tmp_path / "body.md"
    body.write_text(f"Summary.\n\n{line}\n")
    result = subprocess.run(
        [grep, "-niE", _grep_pattern(), str(body)], capture_output=True, text=True
    )
    assert result.returncode == 0, f"{grep} missed {line!r}: {result.stderr}"


@pytest.mark.parametrize("grep", GREPS)
@pytest.mark.parametrize("line", MUST_MISS)
def test_the_reference_grep_leaves_other_mentions_alone(grep, line, tmp_path):
    body = tmp_path / "body.md"
    body.write_text(f"Summary.\n\n{line}\n")
    result = subprocess.run(
        [grep, "-niE", _grep_pattern(), str(body)], capture_output=True, text=True
    )
    assert result.returncode == 1, f"{grep} flagged {line!r}: {result.stdout}"


def test_the_pr_pass_says_an_edit_cannot_retract_a_closing_keyword():
    pr_pass = _section("## The PR pass")
    assert "Development" in pr_pass, pr_pass
    assert re.search(r"cannot be retracted|can't be retracted", pr_pass), pr_pass
    assert re.search(r"[Bb]efore\s+`gh pr create`", pr_pass), pr_pass
    assert "closingIssuesReferences" in pr_pass, pr_pass


def test_the_pr_pass_runs_the_body_and_pr_checks_not_a_grep_by_hand():
    """#768: the prose grep was skipped on an on-green ship."""
    pr_pass = _section("## The PR pass")
    assert 'bash "<pr-merge.sh>" check-body <file>' in pr_pass, pr_pass
    assert 'bash "<pr-merge.sh>" check-pr <m>' in pr_pass, pr_pass
    assert "grep -niE" not in _text()
    assert "exactly `Closes #<n>`" in pr_pass, pr_pass


def _step3() -> str:
    post = _section("## The post-merge pass")
    return post.split("\n3. ", 1)[1].split("\n4. ", 1)[0]


def test_the_post_merge_pass_checks_nothing_else_was_closed():
    step3 = _step3()
    assert "reopen" in step3, step3
    assert 'bash "<pr-merge.sh>" post-merge <m>' in step3, step3


def test_the_post_merge_candidates_include_a_dropped_sidebar_link():
    """CR 1848: the PR pass says a link dropped in the Development sidebar is
    reopened by the post-merge pass, but `closingIssuesReferences` no longer
    lists it. The candidates include the issues closed around the merge (the
    search measured read-only against PR #106: 101, 102 and 104), now
    searched by `post-merge` itself."""
    script = SCRIPT.read_text()
    assert re.search(
        r'gh issue list --state closed [^\n]*--search "closed:\$CL_MERGED_AT\.\.\$CL_WINDOW_END"',
        script,
    ), "post-merge no longer searches the issues closed after the merge"
    assert "fromdateiso8601 + 300" in script
    assert "five minutes after `mergedAt`" in " ".join(_step3().split())
    assert "post-merge pass reopens it" in " ".join(_section("## The PR pass").split())


def test_the_post_merge_pass_asks_github_for_the_closer_and_compares_no_times():
    """CR 1847: "a second after `mergedAt`, measured" was wrong (one to two)."""
    step3 = _step3()
    assert "closedAt` is the merge's" not in step3, step3
    assert "a second after" not in step3, step3
    query = _script_var("CLOSER_QUERY")
    assert query.count("{") == query.count("}"), query
    assert "timelineItems(itemTypes:[CLOSED_EVENT]" in query, query
    assert "... on ClosedEvent{closer{" in query, query
    assert "... on PullRequest{number}" in query, query
    for var in ("$o", "$r", "$n"):
        assert var in query, (var, query)
    assert '-f query="$CLOSER_QUERY" -f o=' in SCRIPT.read_text()


def _closer_jq() -> tuple[str, str]:
    """`post-merge`'s closer query and its `--jq` filter."""
    return _script_var("CLOSER_QUERY"), _script_var("CLOSER_JQ")


# CR 1864: the query selected only `... on PullRequest{number}`, so a `Commit`
# closer (a commit message's keyword, landed on the default branch by the
# merge) printed an empty line and was dropped: the case the check exists for.
# A commit counts through the PR GitHub says brought it in. Measured read-only
# on 2026-11-06 against this repo: PR 175's branch commit 2025bca9 and its
# merge commit 2e1cf281 both list 175 in `associatedPullRequests`; #426's and
# #434's closers are commits pushed straight to main, which list none; #172's
# closer is PR 175; #470, closed by hand, has a null closer.
CLOSERS = {
    "pull request": ({"number": 175}, ["175"]),
    "commit the PR brought in": (
        {"associatedPullRequests": {"nodes": [{"number": 175}]}},
        ["175"],
    ),
    "commit pushed straight to the branch": (
        {"associatedPullRequests": {"nodes": []}},
        [],
    ),
    "manual close": (None, []),
}

# The filter's first line is the issue's state; a number that names a PR
# (`issueOrPullRequest` answers `{}` for it) prints nothing at all.


def test_the_closer_query_asks_a_commit_for_its_pr():
    query, _ = _closer_jq()
    assert "... on Commit{associatedPullRequests(" in query, query
    assert "issueOrPullRequest(number:$n){... on Issue{state " in query, query


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("case", sorted(CLOSERS))
def test_the_closer_filter_prints_the_pr_a_close_belongs_to(case):
    closer, expected = CLOSERS[case]
    _, jq = _closer_jq()
    issue = {"state": "CLOSED", "timelineItems": {"nodes": [{"closer": closer}]}}
    payload = {"data": {"repository": {"issueOrPullRequest": issue}}}
    result = subprocess.run(
        ["jq", "-r", jq],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["CLOSED", *expected], result.stdout


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_the_closer_filter_prints_nothing_for_a_pull_request_number():
    _, jq = _closer_jq()
    payload = {"data": {"repository": {"issueOrPullRequest": {}}}}
    result = subprocess.run(
        ["jq", "-r", jq], input=json.dumps(payload), capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "", result.stdout


def test_the_post_merge_pass_says_a_manual_close_is_not_this_prs():
    step3 = _step3()
    assert "manual close" in step3, step3


def test_the_refs_issues_close_after_the_reopen_check():
    """CR 1873: step 3 closed the `Refs` issues first, then reopened each kept
    issue not on a `Closes` line, so a `Refs` issue the merge closed through
    a retained sidebar link ended reopened though its deploy or check passed.
    The reopen check runs first; closing the `Refs` issues that passed comes
    last, so it stands."""
    step3 = _step3()
    reopen = step3.index("post-merge <m>")
    closes = [m.start() for m in re.finditer(r"[Cc]lose each `Refs` issue", step3)]
    assert closes, step3
    assert all(at > reopen for at in closes), step3
