"""`pr-merge.sh`: a `pr`-mode ship carried through the merge on green CI (#760).

`pr` mode stopped at "PR open, awaiting review". Where nobody reviews and the
operator merges on green, that left the wait, the merge, the pull, the deploy
and the cleanup to be typed by hand, past every gate the skill runs.
`.skills/pr_merge` = `on-green` opts in, and `pr-merge.sh merge` is the one
place the merge happens. Each of its stop conditions is pinned here, by exit
code and by gh never being asked to merge:

- **no checks** (exit 3): a path-filtered workflow can run nothing, and
  nothing tested is not green;
- **red** (exit 1), a check run or a commit status;
- **timeout** (exit 4), checks still pending;
- **head moved** (exit 5), before the wait or during it;
- **approvals required** (exit 5), by a ruleset, code-owner review, or the
  PR's own review decision;
- **a merge method the rules don't allow** (exit 5), and none allowed at all.

Plus the other refusals #760 names (draft, behind, conflicting, blocked, a
merge queue), the knob's grammar, read from the primary checkout, and
`requires-pr`, which tells a `direct` repo its push will be refused.

No network. `gh` is a fake that records each call and answers from canned
JSON, applying the script's own `--jq` filters with jq, so the filters are
under test too. Every git call scrubs the inherited `GIT_*` variables (#189,
#725).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.utils.skill_loader import SKILLS_DIR

SCRIPT = SKILLS_DIR / "shipping-work" / "scripts" / "pr-merge.sh"
SHA = "a" * 40
OTHER = "b" * 40
MERGE_SHA = "c" * 40
BASH = shutil.which("bash") or "bash"

# The fake answers each kind of call from <dir>/<key>.json, or from
# <key>.<n>.json on its n-th call (the last numbered file repeats), so a test
# can script a sequence of polls. <key>.fail makes that call fail as gh does.
FAKE_GH = r"""#!/usr/bin/env bash
set -euo pipefail
d=$FAKE_GH_DIR
{ printf 'gh'; for a in "$@"; do printf '\t%s' "$a"; done; printf '\n'; } >>"$d/calls.log"
filter=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  if [ "${args[$i]}" = --jq ]; then filter=${args[$((i + 1))]}; fi
done
answer() {
  local key=$1 n file
  if [ -e "$d/$key.fail" ]; then cat "$d/$key.fail" >&2; exit 1; fi
  # As gh answers a GraphQL error: the raw response on stdout, then exit 1.
  if [ -e "$d/$key.failout" ]; then cat "$d/$key.failout"; echo "gh: GraphQL error" >&2; exit 1; fi
  n=$(($(cat "$d/$key.count" 2>/dev/null || echo 0) + 1))
  echo "$n" >"$d/$key.count"
  file="$d/$key.json"
  while [ "$n" -gt 0 ]; do
    if [ -e "$d/$key.$n.json" ]; then file="$d/$key.$n.json"; break; fi
    n=$((n - 1))
  done
  [ -e "$file" ] || { echo "fake gh: no answer for $key" >&2; exit 97; }
  if [ -n "$filter" ]; then jq -r "$filter" "$file"; else cat "$file"; fi
}
case "$1 ${2:-}" in
  "repo view") answer repo ;;
  "pr view")
    case " $* " in
      *closingIssuesReferences*) answer closing ;;
      *" commits "*) answer commits ;;
      *)
        if [ -e "$d/merged" ]; then answer pr-merged; else answer pr; fi ;;
    esac ;;
  "pr merge")
    if [ -e "$d/merge.fail" ]; then cat "$d/merge.fail" >&2; exit 1; fi
    touch "$d/merged"; echo "Merged pull request #$3" ;;
  "issue list") answer issues-closed ;;
  "issue reopen")
    if [ -e "$d/reopen.fail" ]; then cat "$d/reopen.fail" >&2; exit 1; fi
    echo "Reopened issue #$3" ;;
  api*)
    case $2 in
      graphql)
        n=""
        for a in "$@"; do case $a in n=*) n=${a#n=} ;; esac; done
        answer "issue-$n" ;;
      */rules/branches/*) answer rules ;;
      */branches/*) answer branch ;;
      */check-runs* | */status*)
        # Per SHA when the test scripted that SHA (`checks-<sha>`), else one
        # answer for every SHA.
        key=checks
        case $2 in */status*) key=status ;; esac
        s=${2#*/commits/}
        s=${s%%/*}
        if compgen -G "$d/$key-$s*.json" >/dev/null; then answer "$key-$s"; else answer "$key"; fi ;;
      */rulesets/*) id=${2##*/rulesets/}; answer "ruleset-${id%%\?*}" ;;
      *) echo "fake gh: unexpected api $2" >&2; exit 97 ;;
    esac ;;
  *) echo "fake gh: unexpected call $*" >&2; exit 97 ;;
esac
"""


def _env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["LC_ALL"] = "C"
    env.update(extra or {})
    return env


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_env(),
    ).stdout.strip()


def _pr(**over) -> dict:
    pr = {
        "state": "OPEN",
        "isDraft": False,
        "headRefOid": SHA,
        "baseRefName": "main",
        "mergeable": "MERGEABLE",
        "mergeStateStatus": "CLEAN",
        "reviewDecision": "",
        "mergeCommit": None,
        "title": "Add a thing & more: with spaces",
    }
    pr.update(over)
    return pr


def _run(name: str, conclusion: str | None = "success", status: str = "completed"):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "html_url": f"https://github.com/o/r/actions/runs/1/job/{len(name)}",
    }


def _status(context: str, state: str = "success") -> dict:
    return {"context": context, "state": state, "target_url": None}


def _pr_rule(approvals=0, owners=False, methods=("merge",), ruleset=7) -> dict:
    params = {
        "required_approving_review_count": approvals,
        "require_code_owner_review": owners,
    }
    if methods is not None:
        params["allowed_merge_methods"] = list(methods)
    return {"type": "pull_request", "ruleset_id": ruleset, "parameters": params}


class World:
    def __init__(self, root: Path):
        self.root = root
        self.dir = root / "gh"
        self.dir.mkdir()
        self.bin = root / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        # The root is the checkout a ship runs in: `merge` reads the subject
        # template from the primary checkout (#762).
        _git(root, "init", "-q", "-b", "main")
        self.repo(merge=True, squash=True, rebase=True)
        self.answer("pr", _pr())
        self.answer("pr-merged", _pr(state="MERGED", mergeCommit={"oid": MERGE_SHA}))
        self.answer("rules", [])
        self.checks([_run("Tests")])
        self.statuses([])
        self.closing()
        self.commits()
        self.answer("issues-closed", [])

    def commits(self, *messages: str) -> None:
        """The PR's commits, each `headline\n\nbody`."""
        commits = []
        for m in messages:
            head, _, body = m.partition("\n\n")
            commits.append({"messageHeadline": head, "messageBody": body})
        self.answer("commits", {"commits": commits})

    def closing(self, refs=(), body="", state="OPEN", merged_at=None, n=None):
        """What the PR's body declares and GitHub will close (or closed)."""
        self.answer(
            "closing",
            {
                "state": state,
                "mergedAt": merged_at,
                "body": body,
                "closingIssuesReferences": [
                    {"number": r, "repository": {"name": "r", "owner": {"login": "o"}}}
                    if isinstance(r, int)
                    else {
                        "number": int(r.split("#")[1]),
                        "repository": {
                            "name": r.split("#")[0].split("/")[1],
                            "owner": {"login": r.split("#")[0].split("/")[0]},
                        },
                    }
                    for r in refs
                ],
            },
            n,
        )

    def issue(self, number: int, state="CLOSED", closer=None) -> None:
        """An issue as the closer query sees it; `closer` as GitHub nests it."""
        nodes = [] if state == "OPEN" and closer is None else [{"closer": closer}]
        self.answer(
            "issue-" + str(number),
            {
                "data": {
                    "repository": {
                        "issueOrPullRequest": {
                            "state": state,
                            "timelineItems": {"nodes": nodes},
                        }
                    }
                }
            },
        )

    def answer(self, key: str, body, n: int | None = None) -> None:
        name = f"{key}.{n}.json" if n else f"{key}.json"
        (self.dir / name).write_text(json.dumps(body))

    def repo(self, merge=True, squash=True, rebase=True, auto_delete=False):
        self.answer(
            "repo",
            {
                "nameWithOwner": "o/r",
                "mergeCommitAllowed": merge,
                "squashMergeAllowed": squash,
                "rebaseMergeAllowed": rebase,
                "deleteBranchOnMerge": auto_delete,
                "defaultBranchRef": {"name": "main"},
            },
        )

    def checks(self, runs, n: int | None = None, sha: str = "") -> None:
        key = f"checks-{sha}" if sha else "checks"
        self.answer(key, {"total_count": len(runs), "check_runs": runs}, n)

    def statuses(self, statuses, n: int | None = None, sha: str = "") -> None:
        key = f"status-{sha}" if sha else "status"
        self.answer(key, {"state": "x", "statuses": statuses}, n)

    def tip(self, sha: str, n: int | None = None) -> None:
        """The default branch's tip, as `gh api .../branches/<b>` answers."""
        self.answer("branch", {"name": "main", "commit": {"sha": sha}}, n)

    def fail(self, key: str, message: str) -> None:
        (self.dir / f"{key}.fail").write_text(message + "\n")

    def calls(self) -> list[str]:
        log = self.dir / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def merges(self) -> list[str]:
        return [c for c in self.calls() if c.startswith("gh\tpr\tmerge")]

    def run(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        env = _env(
            {
                "FAKE_GH_DIR": str(self.dir),
                "PATH": f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            }
        )
        return subprocess.run(
            [BASH, str(SCRIPT), *args],
            cwd=cwd or self.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def merge(self, *extra: str, pr: str = "42", sha: str = SHA):
        fast = ["--interval", "0", "--settle", "0", "--timeout", "30"]
        return self.run("merge", pr, sha, *fast, *extra)


@pytest.fixture
def world(tmp_path: Path) -> World:
    if shutil.which("jq") is None:
        pytest.skip("the fake gh applies --jq with jq")
    return World(tmp_path)


def _merged_line(result) -> list[str]:
    return result.stdout.splitlines()[-1].split("\t")


# --- the merge -------------------------------------------------------------


def test_green_merges_the_waited_on_head_with_the_allowed_method(world):
    world.answer("rules", [_pr_rule(methods=["merge"])])
    world.statuses([_status("gate/local")])
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert world.merges() == [f"gh\tpr\tmerge\t42\t--merge\t--match-head-commit\t{SHA}"]
    assert _merged_line(result) == ["merged", "merge", MERGE_SHA, "false"]
    assert "check\tsuccess\tTests\t" in result.stdout
    assert "status\tsuccess\tgate/local\t" in result.stdout


def test_skipped_and_neutral_count_as_green(world):
    world.checks([_run("Tests", "skipped"), _run("Lint", "neutral")])
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert len(world.merges()) == 1


def test_pending_checks_are_waited_on_then_merged(world):
    world.checks([_run("Tests", None, "in_progress")], n=1)
    world.checks([_run("Tests", None, "queued")], n=2)
    world.checks([_run("Tests")], n=3)
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert "waiting on 1 of 1" in result.stderr
    assert len(world.merges()) == 1


def test_green_must_hold_twice_so_a_late_workflow_is_seen(world):
    """A second workflow that registers after the first went green is red:
    one green poll is not enough to merge on."""
    world.checks([_run("Tests")], n=1)
    world.checks([_run("Tests"), _run("Docs", "failure")], n=2)
    result = world.merge()
    assert result.returncode == 1
    assert world.merges() == []


@pytest.mark.parametrize(
    "conclusion", ["failure", "cancelled", "timed_out", "action_required"]
)
def test_a_red_check_run_stops_the_ship(world, conclusion):
    world.checks([_run("Tests"), _run("Build", conclusion)])
    result = world.merge()
    assert result.returncode == 1, result.stderr
    assert f"check\t{conclusion}\tBuild\thttps://" in result.stdout
    assert world.merges() == []


@pytest.mark.parametrize("state", ["failure", "error"])
def test_a_red_commit_status_stops_the_ship(world, state):
    world.statuses([_status("ci/external", state)])
    result = world.merge()
    assert result.returncode == 1
    assert world.merges() == []


def test_no_checks_at_all_is_not_green(world):
    world.checks([])
    result = world.merge()
    assert result.returncode == 3, result.stderr
    assert "--allow-no-checks" in result.stderr
    assert world.merges() == []


def test_no_checks_merges_once_the_user_allowed_it(world):
    world.checks([])
    result = world.merge("--allow-no-checks")
    assert result.returncode == 0, result.stderr
    assert len(world.merges()) == 1


def test_a_check_that_appears_within_settle_is_waited_on(world):
    """--settle is how long nothing may be seen before exit 3; a first check
    arriving inside it is waited on, not reported as none."""
    world.checks([], n=1)
    world.checks([_run("Tests")], n=2)
    result = world.run(
        "merge", "42", SHA, "--interval", "0", "--settle", "5", "--timeout", "30"
    )
    assert result.returncode == 0, result.stderr


def test_pending_past_the_timeout_stops_and_merges_nothing(world):
    world.checks([_run("Tests", None, "in_progress")])
    result = world.run(
        "merge", "42", SHA, "--interval", "0", "--settle", "0", "--timeout", "0"
    )
    assert result.returncode == 4, result.stderr
    assert "Run again to resume" in result.stderr
    assert world.merges() == []


def test_a_pending_commit_status_is_waited_on_too(world):
    world.statuses([_status("ci/external", "pending")], n=1)
    world.statuses([_status("ci/external")], n=3)
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert "waiting on 1 of 2" in result.stderr
    status_reads = [c for c in world.calls() if "/status" in c]
    assert len(status_reads) >= 4, "two pending polls, then green twice"


def test_a_head_that_is_not_the_pushed_sha_is_refused_before_the_wait(world):
    world.answer("pr", _pr(headRefOid=OTHER))
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert OTHER in result.stderr and SHA in result.stderr
    assert not any("check-runs" in c for c in world.calls())
    assert world.merges() == []


def test_a_head_that_moves_during_the_wait_is_refused(world):
    world.answer("pr", _pr(), n=1)
    world.answer("pr", _pr(headRefOid=OTHER), n=2)
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert "not " + SHA in result.stderr
    assert world.merges() == []


def test_the_merge_names_the_head_so_github_refuses_a_late_push(world):
    world.merge()
    (merge,) = world.merges()
    assert merge.endswith(f"\t--match-head-commit\t{SHA}")


@pytest.mark.parametrize(
    "rule, why",
    [
        (_pr_rule(approvals=1), "1 approving review"),
        (_pr_rule(owners=True), "code-owner review"),
    ],
)
def test_rules_that_need_an_approval_are_refused_before_the_wait(world, rule, why):
    world.answer("rules", [rule])
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert why in result.stderr
    assert not any("check-runs" in c for c in world.calls())
    assert world.merges() == []


@pytest.mark.parametrize("decision", ["REVIEW_REQUIRED", "CHANGES_REQUESTED"])
def test_a_review_decision_that_wants_a_reviewer_is_refused(world, decision):
    world.answer("pr", _pr(reviewDecision=decision))
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert decision in result.stderr
    assert world.merges() == []


def test_a_method_the_rules_do_not_allow_is_refused(world):
    world.answer("rules", [_pr_rule(methods=["squash"])])
    result = world.merge("--method", "merge")
    assert result.returncode == 5, result.stderr
    assert "--method merge is not allowed on main" in result.stderr
    assert world.merges() == []


def test_the_default_method_is_one_the_rules_allow(world):
    world.answer("rules", [_pr_rule(methods=["squash", "rebase"])])
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert "\t--squash\t" in world.merges()[0]


def test_the_repository_settings_narrow_the_rules(world):
    world.answer("rules", [_pr_rule(methods=None)])
    world.repo(merge=False, squash=False, rebase=True)
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert "\t--rebase\t" in world.merges()[0]


def test_two_rulesets_allow_only_what_both_allow(world):
    world.answer(
        "rules",
        [_pr_rule(methods=["merge", "squash"]), _pr_rule(methods=["merge"], ruleset=8)],
    )
    world.merge()
    assert "\t--merge\t" in world.merges()[0]


def test_no_method_allowed_by_both_is_refused(world):
    world.answer("rules", [_pr_rule(methods=["merge"])])
    world.repo(merge=False, squash=True, rebase=True)
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert "no merge method is allowed" in result.stderr
    assert world.merges() == []


def test_a_merge_queue_is_refused(world):
    world.answer("rules", [{"type": "merge_queue", "ruleset_id": 9, "parameters": {}}])
    result = world.merge()
    assert result.returncode == 5
    assert "merge queue" in result.stderr


@pytest.mark.parametrize(
    "over, needle",
    [
        ({"isDraft": True}, "draft"),
        ({"state": "CLOSED"}, "CLOSED"),
        ({"mergeStateStatus": "BEHIND"}, "behind"),
        ({"mergeStateStatus": "DIRTY"}, "conflicts"),
        ({"mergeable": "CONFLICTING", "mergeStateStatus": "DIRTY"}, "conflicts"),
        ({"mergeStateStatus": "BLOCKED"}, "BLOCKED"),
    ],
)
def test_a_pr_github_would_not_merge_cleanly_is_refused(world, over, needle):
    world.answer("pr", _pr(**over))
    result = world.merge()
    assert result.returncode == 5, result.stderr
    assert needle in result.stderr
    assert world.merges() == []


def test_blocked_just_after_green_is_waited_on_within_settle(world):
    """A required check that just went green can leave GitHub's merge state
    BLOCKED for a moment: refused only once it has held for --settle."""
    world.answer("pr", _pr(mergeStateStatus="BLOCKED"), n=1)
    world.answer("pr", _pr(), n=3)
    result = world.run(
        "merge", "42", SHA, "--interval", "0", "--settle", "1", "--timeout", "30"
    )
    assert result.returncode == 0, result.stderr
    assert len(world.merges()) == 1


def test_blocked_that_holds_past_settle_is_refused(world):
    world.answer("pr", _pr(mergeStateStatus="BLOCKED"))
    result = world.run(
        "merge", "42", SHA, "--interval", "0", "--settle", "1", "--timeout", "30"
    )
    assert result.returncode == 5, result.stderr
    assert "BLOCKED with every check green" in result.stderr
    assert world.merges() == []


def test_unknown_mergeability_is_waited_on_not_refused(world):
    world.answer("pr", _pr(mergeable="UNKNOWN", mergeStateStatus="UNKNOWN"), n=1)
    world.answer("pr", _pr(), n=3)
    result = world.merge()
    assert result.returncode == 0, result.stderr


def test_an_already_merged_pr_at_the_sha_is_not_merged_again(world):
    world.answer("pr", _pr(state="MERGED", mergeCommit={"oid": MERGE_SHA}))
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert _merged_line(result) == ["merged", "-", MERGE_SHA, "false"]
    assert world.merges() == []


def test_the_merged_line_says_whether_github_deletes_the_branch(world):
    world.repo(auto_delete=True)
    result = world.merge()
    assert _merged_line(result)[-1] == "true"


@pytest.mark.parametrize("key", ["checks", "status", "rules", "pr", "repo"])
def test_a_failed_gh_read_is_no_verdict_and_says_ghs_reason(world, key):
    world.fail(key, "gh: HTTP 502: Bad Gateway")
    result = world.merge()
    assert result.returncode == 2, result.stderr
    assert "HTTP 502" in result.stderr
    assert world.merges() == []


def test_a_failed_merge_is_no_verdict(world):
    (world.dir / "merge.fail").write_text("GraphQL: Head branch was modified\n")
    result = world.merge()
    assert result.returncode == 2
    assert "Head branch was modified" in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["merge"],
        ["merge", "42"],
        ["merge", "x", SHA],
        ["merge", "42", "abc"],
        ["merge", "42", SHA.upper()],
        ["merge", "42", SHA, "--timeout", "soon"],
        ["merge", "42", SHA, "--method", "fast-forward"],
        ["merge", "42", SHA, "--bogus"],
        ["bogus"],
    ],
)
def test_a_bad_argument_is_exit_2_and_calls_nothing(world, args):
    result = world.run(*args)
    assert result.returncode == 2, result.stdout
    assert world.merges() == []


def test_help_names_every_exit_code():
    result = subprocess.run(
        [BASH, str(SCRIPT), "--help"], capture_output=True, text=True, env=_env()
    )
    assert result.returncode == 0
    for code in "012345":
        assert f"\n  {code}  " in result.stdout, code


# --- requires-pr ------------------------------------------------------------


@pytest.mark.parametrize(
    "rules, bypass, word",
    [
        ([], None, "none"),
        ([{"type": "deletion", "ruleset_id": 3, "parameters": {}}], None, "none"),
        ([_pr_rule()], "never", "required"),
        ([_pr_rule()], "pull_requests_only", "required"),
        ([_pr_rule()], "always", "bypassable"),
        ([_pr_rule()], "exempt", "bypassable"),
    ],
)
def test_requires_pr_reads_the_rulesets_bypass(world, rules, bypass, word):
    world.answer("rules", rules)
    if bypass:
        world.answer("ruleset-7", {"id": 7, "current_user_can_bypass": bypass})
    result = world.run("requires-pr")
    assert result.returncode == 0, result.stderr
    assert result.stdout == word + "\n"
    assert any("rules/branches/main" in c for c in world.calls())


def test_requires_pr_with_an_unreadable_ruleset_is_no_answer(world):
    world.answer("rules", [_pr_rule()])
    world.fail("ruleset-7", "gh: Not Found (HTTP 404)")
    result = world.run("requires-pr")
    assert result.returncode == 2 and result.stdout == ""


# --- the knob ---------------------------------------------------------------


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "proj"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@example.com")
    _git(r, "config", "user.name", "t")
    (r / "a").write_text("a\n")
    _git(r, "add", "a")
    _git(r, "commit", "-qm", "a")
    return r


def _mode(cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [BASH, str(SCRIPT), "mode"],
        cwd=cwd,
        env=_env(),
        capture_output=True,
        text=True,
        timeout=60,
    )


def _knob(repo: Path, text: str) -> None:
    (repo / ".skills").mkdir(exist_ok=True)
    (repo / ".skills" / "pr_merge").write_text(text)


def test_an_absent_knob_is_review(repo):
    result = _mode(repo)
    assert (result.returncode, result.stdout) == (0, "review\n"), result.stderr


@pytest.mark.parametrize(
    "text, word",
    [
        ("on-green\n", "on-green"),
        ("review\n", "review"),
        ("# merge when CI is green\n\non-green\r\n", "on-green"),
        ("on-green", "on-green"),
    ],
)
def test_a_usable_knob_is_its_word(repo, text, word):
    _knob(repo, text)
    result = _mode(repo)
    assert (result.returncode, result.stdout) == (0, word + "\n"), result.stderr


@pytest.mark.parametrize(
    "text", ["", "# only a comment\n", "on_green\n", "on-green review\n", "ON-GREEN\n"]
)
def test_an_unusable_knob_is_exit_2_never_a_mode(repo, text):
    _knob(repo, text)
    result = _mode(repo)
    assert result.returncode == 2 and result.stdout == "", result.stdout
    assert "pr_merge" in result.stderr


def test_a_directory_in_the_knobs_place_is_exit_2(repo):
    (repo / ".skills" / "pr_merge").mkdir(parents=True)
    result = _mode(repo)
    assert result.returncode == 2 and result.stdout == ""


def test_the_knob_is_read_from_the_primary_checkout(repo, tmp_path):
    """An untracked knob exists only in the primary; a linked worktree, where
    a ship's PR pass runs, must still read it."""
    _knob(repo, "on-green\n")
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", "-b", "feat", str(linked))
    result = _mode(linked)
    assert (result.returncode, result.stdout) == (0, "on-green\n"), result.stderr


def test_the_mode_works_through_a_per_script_symlink(repo, tmp_path):
    """A consumer links scripts one by one (CR 1841): the link's directory has
    no _command-knob.sh, the target's does."""
    links = tmp_path / "links"
    links.mkdir()
    (links / "pr-merge.sh").symlink_to(SCRIPT)
    _knob(repo, "on-green\n")
    result = subprocess.run(
        [BASH, str(links / "pr-merge.sh"), "mode"],
        cwd=repo,
        env=_env(),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert (result.returncode, result.stdout) == (0, "on-green\n"), result.stderr


def test_a_failed_merge_says_whether_it_merged_is_unknown(world):
    """A merge can fail after GitHub took it (a dropped connection): the
    message says the state is unknown and that a re-run answers."""
    (world.dir / "merge.fail").write_text("gh: connection reset\n")
    result = world.merge()
    assert result.returncode == 2
    assert "whether it merged is unknown" in result.stderr
    assert "answers 0 if it did merge" in result.stderr


def test_a_pr_merged_by_someone_else_during_the_wait_is_not_merged_again(world):
    """The operator can merge by hand while the script waits: at the SHA,
    that is a merge, reported as one, and gh is never asked to merge."""
    world.answer("pr", _pr(), n=1)
    world.answer("pr", _pr(state="MERGED", mergeCommit={"oid": MERGE_SHA}), n=2)
    result = world.merge()
    assert result.returncode == 0, result.stderr
    assert "merged by someone else during the wait" in result.stderr
    assert _merged_line(result) == ["merged", "-", MERGE_SHA, "false"]
    assert world.merges() == []
