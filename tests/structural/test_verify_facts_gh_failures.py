"""`verify-facts.sh --issues` says why gh couldn't answer (#755).

It ran `gh issue view … 2>/dev/null || true`, so a missing or bad GH_TOKEN, or
a gh below v2.78.0 (whose `issue view` asks for the removed `projectCards`
field, cli/cli#11514), made every reference UNVERIFIABLE with the same
"gh could not resolve it" as a genuinely unknown issue, and nothing said why.

Now it asks REST (`gh api repos/<o>/<r>/issues/<n>`), which answers alike at
every gh version, and reads gh's exit code and stderr:
- no token, or one GitHub refuses (401), or a spent rate limit, would fail
  for every reference: it is printed once on stderr, gh is asked nothing
  more, and every row says "not checked" and why;
- a 404, a 410 or any other failure is about one reference, and its row says
  which.

`gh` is a fake on PATH: GH_MODE picks how it fails, and it logs every call.
The stderr shapes are gh 2.105.0's, measured 2026-12-12.
"""

import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
VERIFY = ROOT / "skills" / "curating-context" / "scripts" / "verify-facts.sh"
CURRENT = "gregoryfoster/skills"

FAKE_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >>"$GH_LOG"
case "${GH_MODE:-ok}" in
  noauth)
    printf '%s\\n' 'To get started with GitHub CLI, please run:  gh auth login' >&2
    exit 4 ;;
  badtoken) echo 'gh: Bad credentials (HTTP 401)' >&2; exit 1 ;;
  ratelimit)
    echo 'gh: API rate limit exceeded for user ID 1. (HTTP 403)' >&2; exit 1 ;;
esac
if [ "$1 $2" = "repo view" ]; then echo "$GH_REPO_VIEW"; exit 0; fi
# gh below v2.78.0: `issue view` fails on every issue; REST still answers.
if [ "$1 $2" = "issue view" ]; then
  echo "GraphQL: Projects (classic) is being deprecated ... (repository.issue.projectCards)" >&2
  exit 1
fi
[ "$1" = api ] || exit 9
path="${2#repos/}"
num="${path##*/}" repo="${path%/issues/*}"
[ "$repo" != "{owner}/{repo}" ] || repo="$GH_REPO_VIEW"
case "$repo#$num" in
  gregoryfoster/skills#1) echo open ;;
  gregoryfoster/skills#2) echo closed ;;
  gregoryfoster/skills#3) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
  gregoryfoster/skills#4) echo 'gh: This issue was deleted (HTTP 410)' >&2; exit 1 ;;
  gregoryfoster/skills#5) echo 'gh: Server Error (HTTP 502)' >&2; exit 1 ;;
  CannObserv/watcher#9) echo open ;;
  *) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
esac
"""

POLICY = "# P\n\nOpen #1, closed #2, and CannObserv/watcher#9.\n"


def _clean_env() -> dict:
    """STYLE.md § 'A repo-creating git command must scrub GIT_*'."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _path_without_gh(tmp_path: Path) -> str:
    """A PATH holding every tool on this one except gh.

    Not just `/usr/bin:/bin`: GitHub's Ubuntu runners install gh there.
    """
    farm = tmp_path / "nogh"
    farm.mkdir()
    for d in os.environ["PATH"].split(os.pathsep):
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            dest = farm / name
            src = os.path.join(d, name)
            if name == "gh" or dest.exists() or dest.is_symlink():
                continue
            if os.path.isfile(src) and os.access(src, os.X_OK):
                dest.symlink_to(src)
    return str(farm)


def _run(
    tmp_path: Path, policy: str, *args: str, mode: str = "ok"
) -> tuple[dict[str, tuple[str, str]], list[str], str]:
    """({claim: (verdict, evidence)}, gh calls, stderr).

    mode "missing" puts no gh on PATH at all.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(
        ["git", "-C", str(repo), "init", "-q"],
        check=True,
        capture_output=True,
        env=_clean_env(),
    )
    (repo / "AGENTS.md").write_text(policy)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "gh.log"
    env = _clean_env()
    env.update(
        PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
        GH_LOG=str(log),
        GH_MODE=mode,
        GH_REPO_VIEW=CURRENT,
    )
    if mode == "missing":
        env["PATH"] = _path_without_gh(tmp_path)
    r = subprocess.run(
        [shutil.which("bash") or "bash", str(VERIFY), "--issues", *args],
        capture_output=True,
        text=True,
        cwd=str(repo),
        env=env,
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    rows = {}
    for row in r.stdout.splitlines():
        fields = row.split("\t")
        assert len(fields) == 5, row
        verdict, cls, _loc, claim, evidence = fields
        if cls == "issue":
            rows[claim] = (verdict, evidence)
    calls = log.read_text().splitlines() if log.exists() else []
    return rows, calls, r.stderr


class TestEveryGhVersionAnswers:
    def test_rest_answers_where_issue_view_would_fail(self, tmp_path: Path):
        """The fake's `issue view` fails as gh below v2.78.0 does."""
        rows, calls, err = _run(tmp_path, POLICY, "--repo", CURRENT)
        assert rows == {
            "#1": ("TRUE", "open"),
            "#2": (
                "TRUE",
                "closed — check whether the prose still describes it as pending",
            ),
            "CannObserv/watcher#9": ("TRUE", "open"),
        }, rows
        assert not any(c.startswith("issue view") for c in calls), calls
        assert "WARN" not in err, err

    def test_a_bare_reference_without_repo_uses_gh_inference(self, tmp_path: Path):
        rows, calls, _ = _run(tmp_path, "# P\n\nSee #1.\n")
        assert rows == {"#1": ("TRUE", "open")}, rows
        assert calls == ["api repos/{owner}/{repo}/issues/1 --jq .state"], calls


class TestAFailureForEveryReferenceIsSaidOnce:
    def _assert_stopped(self, rows, calls, err, reason: str) -> None:
        assert set(rows) == {"#1", "#2", "CannObserv/watcher#9"}, rows
        for verdict, evidence in rows.values():
            assert verdict == "UNVERIFIABLE"
            assert evidence.startswith("not checked: ") and reason in evidence
        assert err.count("WARN") == 1 and reason in err, err
        assert len(calls) == 1, "gh was asked again after it said why it can't"

    def test_no_token(self, tmp_path: Path):
        rows, calls, err = _run(tmp_path, POLICY, "--repo", CURRENT, mode="noauth")
        self._assert_stopped(rows, calls, err, "not authenticated")

    def test_a_token_github_refuses(self, tmp_path: Path):
        rows, calls, err = _run(tmp_path, POLICY, "--repo", CURRENT, mode="badtoken")
        self._assert_stopped(rows, calls, err, "not authenticated")

    def test_a_spent_rate_limit(self, tmp_path: Path):
        rows, calls, err = _run(tmp_path, POLICY, "--repo", CURRENT, mode="ratelimit")
        self._assert_stopped(rows, calls, err, "rate limit")

    def test_no_gh_at_all(self, tmp_path: Path):
        """CR 4136: it warned and wrote no issue rows, so the TSV read as one
        whose files reference no issue, and stale-issue-prose.sh then said to
        run --issues, which had just run. Now each reference has its row."""
        rows, calls, err = _run(
            tmp_path,
            POLICY + "\nAnd skills#1, read with no --repo.\n",
            mode="missing",
        )
        assert set(rows) == {"#1", "#2", "CannObserv/watcher#9", "skills#1"}, rows
        for verdict, evidence in rows.values():
            assert verdict == "UNVERIFIABLE"
            assert evidence == "not checked: gh is not installed (see using-github-cli)"
        assert err.count("WARN") == 1 and "not installed" in err, err
        assert calls == [], calls

    def test_found_while_naming_the_repo(self, tmp_path: Path):
        """With no --repo, a short reference asks `gh repo view` first; when
        that fails for want of a token, the row says so, not "can't tell"."""
        rows, calls, err = _run(tmp_path, "# P\n\nSee skills#1.\n", mode="noauth")
        assert rows["skills#1"][0] == "UNVERIFIABLE", rows
        assert "not authenticated" in rows["skills#1"][1], rows
        assert err.count("WARN") == 1, err


class TestAFailureForOneReferenceIsItsOwn:
    def test_each_says_what_happened(self, tmp_path: Path):
        rows, calls, err = _run(
            tmp_path, "# P\n\nSee #1, #3, #4 and #5.\n", "--repo", CURRENT
        )
        assert rows["#1"] == ("TRUE", "open"), rows
        assert rows["#3"][0] == "UNVERIFIABLE"
        assert rows["#3"][1] == (
            f"no issue or PR by that number in {CURRENT} that this token can"
            " see (missing, private, or another repo's number written bare)"
        ), rows
        assert rows["#4"] == ("UNVERIFIABLE", "deleted (HTTP 410)"), rows
        assert rows["#5"][0] == "UNVERIFIABLE"
        assert "HTTP 502" in rows["#5"][1], rows
        assert len(calls) == 4, calls
        assert "WARN" not in err, err

    def test_a_404_is_worded_by_what_the_reference_names(self, tmp_path: Path):
        """CR 4137: only a bare #N can be another repo's number; a reference
        that names its repo can't be, so its row doesn't send the reader
        looking there. A bare #N with no --repo names no repo but this one."""
        rows, _, _ = _run(tmp_path, "# P\n\nSee #3 and CannObserv/watcher#10.\n")
        assert rows["CannObserv/watcher#10"] == (
            "UNVERIFIABLE",
            "no issue or PR by that number in CannObserv/watcher that this"
            " token can see (missing or private)",
        ), rows
        assert rows["#3"] == (
            "UNVERIFIABLE",
            "no issue or PR by that number in this repo that this token can"
            " see (missing, private, or another repo's number written bare)",
        ), rows
