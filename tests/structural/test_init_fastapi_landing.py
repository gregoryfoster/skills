"""The bootstrap leaves `main` and other people's issues alone (#958).

It committed as `#1`, pushed to `main`, then commented on and closed issue 1,
whatever that was. On CannObserv/proxy that is the open design issue. These
tests run landing.md's own commands on a clone of a local bare repo, with a
stand-in `gh` that records each call: nothing here reaches GitHub.

- A repo with a LICENSE commit, and one with no commit, both end with the
  scaffold on a branch and one PR. `main` gains nothing but, on the empty repo,
  its one empty commit.
- The number is the one `gh issue create` returned, and no call names issue 1.
- The body the PR opens with passes shipping-work's own keyword check.
- No instruction in the skill closes or comments on an issue, pushes to `main`,
  or rebases onto unrelated history.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import clean_env
from tests.structural.init_fastapi_rig import REFS, ROOT, SKILL, bash_blocks

LANDING = REFS / "landing.md"
SHIPPING = ROOT / "skills" / "shipping-work"
CONFIGURE = SKILL / "scripts" / "configure-remote.sh"

FAKE_GH = """#!/bin/sh
printf '%s\\n' "$*" >> "$GH_LOG"
case "$1 $2" in
  "issue create") echo "https://github.com/acme/widget/issues/7" ;;
  "pr create") echo "https://github.com/acme/widget/pull/8" ;;
  *) echo "unexpected: gh $*" >&2; exit 9 ;;
esac
"""


class Repo:
    """A bare origin, a clone of it, and the stand-in gh."""

    def __init__(self, tmp: Path, *, files: dict[str, str]):
        self.tmp, self.origin, self.clone = tmp, tmp / "origin.git", tmp / "clone"
        self.log = tmp / "gh.log"
        self.log.touch()
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        self.env = clean_env(
            {
                "PATH": f"{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin",
                "HOME": str(tmp),
                "GH_LOG": str(self.log),
                "GIT_CONFIG_GLOBAL": str(tmp / "gitconfig"),
                "GIT_CONFIG_NOSYSTEM": "1",
            }
        )
        (tmp / "gitconfig").write_text(
            "[user]\n\tname = T\n\temail = t@example.com\n[init]\n\tdefaultBranch = main\n"
            "[commit]\n\tgpgsign = false\n"
        )
        self.git(tmp, "init", "-q", "--bare", str(self.origin))
        if files:
            seed = tmp / "seed"
            self.git(tmp, "clone", "-q", str(self.origin), str(seed))
            for name, text in files.items():
                (seed / name).write_text(text)
            self.git(seed, "add", "-A")
            self.git(seed, "commit", "-q", "-m", "Initial commit")
            self.git(seed, "push", "-q", "origin", "HEAD:main")
        self.git(tmp, "clone", "-q", str(self.origin), str(self.clone))

    def git(self, cwd: Path, *args: str) -> str:
        done = subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def bash(self, script: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-c", script],
            cwd=self.clone,
            env=self.env,
            capture_output=True,
            text=True,
        )

    def run(self, block: str, **values: str) -> str:
        for key, value in values.items():
            block = block.replace(f"<{key}>", value)
        assert not re.search(r"<[A-Z_]{3,}>", block), block
        done = self.bash(block)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout


def section(heading: str) -> list[str]:
    text = LANDING.read_text()
    assert text.count(f"\n## {heading}") == 1, heading
    return bash_blocks(text.split(f"\n## {heading}", 1)[1].split("\n## ", 1)[0])


def bootstrap(repo: Repo) -> str:
    """Every command of landing.md but the clone, in order. Returns the issue."""
    _, branch = section("Start (Phase 2)")
    repo.run(branch)
    # The rest of the bootstrap: a scaffold, with shipping-work linked in.
    (repo.clone / "pyproject.toml").write_text("[project]\n")
    (repo.clone / "skills").mkdir()
    (repo.clone / "skills" / "shipping-work").symlink_to(SHIPPING)

    body = repo.tmp / "issue.md"
    body.write_text("The scaffold.\n")
    opened, commit = section("The issue and the commit (Phase 13)")
    out = repo.run(opened, ISSUE_BODY_FILE=str(body))
    issue = re.fullmatch(r"ISSUE=(\d+)", out.strip()).group(1)
    repo.run(commit.replace("<the key components, one per line>", "x"), ISSUE=issue)
    (push,) = section("Push (Phase 14)")
    repo.run(push)
    pr_body = repo.tmp / "pr.md"
    pr_body.write_text(f"The scaffold.\n\nCloses #{issue}\n")
    (pr,) = section("The pull request (Phase 15)")
    repo.run(pr, ISSUE=issue, PR_BODY_FILE=str(pr_body))
    return issue


@pytest.fixture(params=["license", "empty"])
def repo(request, tmp_path: Path) -> Repo:
    files = {"LICENSE": "MIT\n"} if request.param == "license" else {}
    made = Repo(tmp_path, files=files)
    made.kind = request.param
    return made


def test_it_ends_in_a_pr_and_leaves_main_alone(repo: Repo):
    before = repo.git(repo.origin, "for-each-ref", "--format=%(objectname)")
    issue = bootstrap(repo)
    assert issue == "7"

    log = repo.git(repo.origin, "log", "--format=%s", "main").splitlines()
    if repo.kind == "license":
        assert repo.git(repo.origin, "rev-parse", "main") == before
        assert log == ["Initial commit"]
    else:
        assert log == ["chore: start the repository"]
        assert repo.git(repo.origin, "ls-tree", "main") == ""
    branch = repo.git(
        repo.origin, "log", "--format=%s", "main..chore/foundation"
    ).splitlines()
    assert branch == ["#7 feat: set up project foundation"]
    files = repo.git(repo.origin, "ls-tree", "--name-only", "chore/foundation")
    assert "pyproject.toml" in files
    assert ("LICENSE" in files) == (repo.kind == "license")


def test_no_call_names_an_issue_it_did_not_open(repo: Repo):
    bootstrap(repo)
    calls = repo.log.read_text().splitlines()
    assert [" ".join(c.split()[:2]) for c in calls] == ["issue create", "pr create"]
    assert "--base main --head chore/foundation" in calls[1]
    assert not re.search(r"#1\b", "\n".join(calls))


def test_an_aborted_runs_branch_is_reused(tmp_path: Path):
    repo = Repo(tmp_path, files={"LICENSE": "MIT\n"})
    _, branch = section("Start (Phase 2)")
    repo.run(branch)
    (repo.clone / "half.txt").write_text("x")
    repo.git(repo.clone, "add", "-A")
    repo.git(repo.clone, "commit", "-q", "-m", "half")
    head = repo.git(repo.clone, "rev-parse", "HEAD")
    repo.git(repo.clone, "switch", "-q", "main")
    repo.run(branch)
    assert repo.git(repo.clone, "rev-parse", "HEAD") == head


def test_an_empty_clone_on_master_still_starts_main(tmp_path: Path):
    repo = Repo(tmp_path, files={})
    repo.git(repo.clone, "switch", "-q", "--orphan", "master")
    _, branch = section("Start (Phase 2)")
    repo.run(branch)
    heads = repo.git(repo.origin, "for-each-ref", "--format=%(refname)")
    assert heads == "refs/heads/main"


def test_another_default_branch_stops_it(tmp_path: Path):
    repo = Repo(tmp_path, files={"LICENSE": "MIT\n"})
    repo.git(repo.origin, "branch", "-m", "main", "master")
    repo.git(repo.clone, "fetch", "-q", "--prune", "origin")
    _, branch = section("Start (Phase 2)")
    done = repo.bash(branch)
    assert done.returncode == 1
    assert "no main" in done.stderr


def test_the_commit_refuses_another_branch(tmp_path: Path):
    repo = Repo(tmp_path, files={"LICENSE": "MIT\n"})
    _, commit = section("The issue and the commit (Phase 13)")
    (repo.clone / "x").write_text("x")
    assert repo.bash(commit.replace("<ISSUE>", "7")).returncode != 0
    assert repo.git(repo.clone, "log", "--format=%s") == "Initial commit"


def test_configure_remote_needs_a_clone_and_writes_nothing_without_one(tmp_path: Path):
    env = clean_env({"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    work = tmp_path / "work"
    work.mkdir()
    subprocess.run(["git", "init", "-q", str(work)], env=env, check=True)
    done = subprocess.run(
        ["bash", str(CONFIGURE), "widget", "acme"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1
    assert "gh repo clone acme/widget" in done.stderr
    assert not (tmp_path / ".ssh").exists()


def test_the_ruleset_is_json_and_needs_no_check_that_skips_on_a_pr():
    (fence,) = re.findall(r"^```json\n(.*?)^```", LANDING.read_text(), re.M | re.S)
    rules = {r["type"]: r.get("parameters", {}) for r in json.loads(fence)["rules"]}
    assert {"deletion", "non_fast_forward", "pull_request"} <= set(rules)
    checks = rules["required_status_checks"]["required_status_checks"]
    assert checks == [{"context": "test"}]
    assert rules["pull_request"]["allowed_merge_methods"] == ["merge"]


def test_the_submodule_refresh_opens_a_pr_too():
    phase = (SKILL / "SKILL.md").read_text().split("### Phase 8", 1)[1]
    assert "Write `pr` to `.skills/merge_mode`" in phase.split("### Phase 9", 1)[0]


STALE = [
    r"gh issue (close|comment)",
    r"allow-unrelated-histories",
    r"git push (-u )?origin main",
    r'-m "#1\b',
    r"#1 closed",
]


@pytest.mark.parametrize("pattern", STALE)
def test_no_stale_instruction_is_left(pattern):
    for path in [SKILL / "SKILL.md", *sorted(REFS.rglob("*.md"))]:
        text = path.read_text()
        if path == LANDING:  # the one push to main: an empty repo's first commit
            text = text.replace("  git push -u origin main\nfi\n", "fi\n")
        found = re.search(pattern, text)
        assert not found, f"{path.name}: {found.group(0)!r}"


def test_no_reference_leaves_a_note_in_the_issue():
    """CR 7434: ISSUE may be someone's own, so every note goes to the PR."""
    pattern = re.compile(r"\b(?:in|to|on) the (?:bootstrap )?(?:GH |GitHub )?issue\b")
    for path in sorted(REFS.glob("*.md")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            note = "note" in line.lower() or "recorded" in line
            assert not (note and pattern.search(line)), f"{path.name}:{n}: {line[:120]}"
