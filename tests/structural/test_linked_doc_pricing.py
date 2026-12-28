"""A doc the policy file links outside the docs dir is priced like any other (#895).

`measure-context.sh` inventoried `--docs-dir` and nothing else. A runbook the
policy file sends an agent to from somewhere else was counted in `links.refs`
and never priced: no `docs[]` row, so no `over_budget` for the weekly report, no
row in the review's budget block, and silence from the write guard. CannObserv's
broker had a `deploy/README.md` at 28,977 tokens against a 10,000 budget that no
surface reported.

One rule, in `_context-lib.sh`, read by all of them. What it leaves out is as
much of the rule as what it takes in, because each exclusion is a file some
repo links today:

- a **changelog** grows by design, and an agent reads the top of it;
- a **vendored** file, one inside a submodule whether linked directly or
  through a `skills/<name>` symlink, isn't the repo's to split;
- an **archival** file is a dated snapshot, as it is under the docs dir.

And it follows the *root* policy file only. A run scoped by `--file` or
`--docs-dir` measures one corner, and a SKILL.md links other skills' files.

No API calls: every path here uses the offline estimate.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPTS = (
    Path(__file__).resolve().parents[2] / "skills" / "curating-context" / "scripts"
)
MEASURE = SCRIPTS / "measure-context.sh"
GUARD = SCRIPTS / "context-budget-guard.sh"
DELTA = SCRIPTS / "context-delta.sh"
INSTALL_CADENCE = SCRIPTS / "install-cadence.sh"

# The library's default divisor, 2.70 bytes per token.
BPT_X100 = 270

POLICY = (
    "# P\n\n"
    "Deploys: [the runbook](deploy/README.md#roll-back). Start at the\n"
    "[readme](README.md), then [the changes](CHANGELOG.md).\n\n"
    "Shipping: [PR mode](skills/shipping/references/pr-mode.md).\n"
    "Design: [the plan](service/plans/2026-01-01-plan.md).\n\n"
    "## Detail Docs\n\n"
    "- [docs/A.md](docs/A.md) — a\n"
)


def _env() -> dict:
    """No inherited git state, context knob or credential."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("GIT_", "CONTEXT_", "CTX_", "ANTHROPIC_"))
    }


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.email=t@example.com",
            "-c",
            "user.name=t",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        check=True,
        capture_output=True,
        env=_env(),
    )


def _sized(path: Path, tokens: int) -> None:
    """A file the offline estimator prices at exactly `tokens`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x" * (-(-tokens * BPT_X100 // 100) - 1) + "\n")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """One linked file of every kind the rule has to tell apart, all far over
    the per-doc budget but `docs/A.md` and the README."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "AGENTS.md").write_text(POLICY)
    _sized(repo / "docs" / "A.md", 100)
    _sized(repo / "deploy" / "README.md", 12000)
    _sized(repo / "README.md", 9500)
    _sized(repo / "CHANGELOG.md", 50000)
    _sized(repo / "service" / "plans" / "2026-01-01-plan.md", 20000)
    _sized(repo / "deploy" / "UNLINKED.md", 20000)
    # A populated submodule is a directory whose `.git` is a FILE. Built by
    # hand: `git submodule add` from a local path needs protocol.file.allow,
    # and the rule reads the marker, not the index.
    vendored = repo / "skills-vendor" / "lib" / "shipping"
    _sized(vendored / "references" / "pr-mode.md", 20000)
    (repo / "skills-vendor" / "lib" / ".git").write_text("gitdir: ../../nowhere\n")
    (repo / "skills").mkdir()
    (repo / "skills" / "shipping").symlink_to("../skills-vendor/lib/shipping")
    _git(
        repo,
        "add",
        "AGENTS.md",
        "docs",
        "deploy",
        "README.md",
        "CHANGELOG.md",
        "service",
        "skills",
    )
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def _measure(repo: Path, *args: str) -> dict:
    r = subprocess.run(
        ["bash", str(MEASURE), "--no-write", "--no-env-file", *args],
        capture_output=True,
        text=True,
        cwd=str(repo),
        env=_env(),
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _rows(data: dict) -> dict:
    return {d["path"]: d for d in data["docs"]}


def _guard(repo: Path, rel: str) -> str | None:
    r = subprocess.run(
        ["bash", str(GUARD)],
        input=json.dumps({"tool_input": {"file_path": str(repo / rel)}}),
        capture_output=True,
        text=True,
        cwd=str(repo),
        env=_env(),
        timeout=30,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["systemMessage"] if r.stdout.strip() else None


def _delta(repo: Path) -> dict:
    r = subprocess.run(
        ["bash", str(DELTA)],
        capture_output=True,
        text=True,
        cwd=str(repo),
        env=_env(),
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return {
        p[0]: " ".join(p[4:])
        for p in (line.split() for line in r.stdout.splitlines())
        if len(p) >= 5 and p[0].endswith(".md")
    }


PRICED = {"docs/A.md", "deploy/README.md", "README.md"}


class TestTheMeasurement:
    def test_it_prices_what_the_policy_file_links_and_nothing_else(self, repo: Path):
        rows = _rows(_measure(repo))
        assert set(rows) == PRICED
        assert rows["deploy/README.md"]["over_budget"] is True
        assert rows["deploy/README.md"]["budget"] == 10000
        assert rows["README.md"]["near_budget"] is True

    def test_a_linked_doc_is_neither_an_orphan_nor_unindexed(self, repo: Path):
        links = _measure(repo)["links"]
        assert links["orphans"] == []
        assert links["unindexed"] == []

    def test_the_totals_count_it(self, repo: Path):
        data = _measure(repo)
        policy = data["policy"]["tokens"]
        assert data["totals"]["files_docs"] == 3
        assert data["totals"]["tokens_docs"] == 100 + 12000 + 9500
        assert data["totals"]["tokens_live"] == policy + 100 + 12000 + 9500

    def test_its_own_links_are_not_walked(self, repo: Path):
        """Pricing only. A root README's links are not part of the curated
        surface: its dead ones stay unreported, and what it links is not priced
        for being linked there."""
        with (repo / "README.md").open("a") as f:
            f.write("\n\n[gone](src/gone.py) and [more](deploy/UNLINKED.md)\n")
        data = _measure(repo)
        assert data["links"]["dead"] == []
        assert set(_rows(data)) == PRICED

    def test_two_spellings_of_one_file_are_one_row(self, repo: Path):
        (repo / "GUIDE.md").symlink_to("deploy/README.md")
        with (repo / "AGENTS.md").open("a") as f:
            f.write("\n[guide](GUIDE.md) and [again](./deploy/README.md)\n")
        paths = [d["path"] for d in _measure(repo)["docs"]]
        assert sorted(paths) == sorted(PRICED)

    def test_a_link_back_to_the_policy_file_is_not_a_doc(self, repo: Path):
        (repo / "CLAUDE.md").symlink_to("AGENTS.md")
        with (repo / "AGENTS.md").open("a") as f:
            f.write("\n[this](AGENTS.md) is also [that](CLAUDE.md)\n")
        assert set(_rows(_measure(repo))) == PRICED

    def test_a_second_root_policy_file_is_not_a_doc(self, repo: Path):
        """The guard and the delta hold a root CLAUDE.md to the policy budget,
        so the measurement must not price it against the per-doc one."""
        _sized(repo / "CLAUDE.md", 11000)
        with (repo / "AGENTS.md").open("a") as f:
            f.write("\n[Claude's own](CLAUDE.md)\n")
        assert set(_rows(_measure(repo))) == PRICED

    @pytest.mark.parametrize("name", ["CHANGELOG.md", "changelog.md", "Changelog.md"])
    def test_a_changelog_anywhere_is_left_out(self, repo: Path, name: str):
        _sized(repo / "pkg" / name, 20000)
        with (repo / "AGENTS.md").open("a") as f:
            f.write(f"\n[changes](pkg/{name})\n")
        assert set(_rows(_measure(repo))) == PRICED

    def test_a_link_shown_as_code_is_not_a_link(self, repo: Path):
        with (repo / "AGENTS.md").open("a") as f:
            f.write("\nWrite `[x](deploy/UNLINKED.md)` like that.\n")
        assert set(_rows(_measure(repo))) == PRICED

    def test_a_glob_in_a_link_is_prose_not_a_pattern(self, repo: Path):
        """Dropped as `links.refs` drops it, and never expanded to a file."""
        with (repo / "AGENTS.md").open("a") as f:
            f.write("\n[any of them](deploy/*.md)\n")
        assert set(_rows(_measure(repo))) == PRICED

    def test_a_link_out_of_the_repo_is_not_folded_back_in(self, repo: Path):
        _sized(repo / "GUIDE.md", 11000)
        with (repo / "AGENTS.md").open("a") as f:
            f.write("\n[the sibling's](../GUIDE.md)\n")
        assert set(_rows(_measure(repo))) == PRICED

    def test_a_missing_docs_dir_does_not_hide_it(self, repo: Path):
        (repo / "docs" / "A.md").unlink()
        (repo / "docs").rmdir()
        assert set(_rows(_measure(repo))) == PRICED - {"docs/A.md"}

    @pytest.mark.parametrize(
        "scope",
        [("--docs-dir", "docs"), ("--file", "AGENTS.md")],
        ids=["docs-dir", "file"],
    )
    def test_a_scoped_run_prices_its_own_corner(self, repo: Path, scope: tuple):
        assert set(_rows(_measure(repo, *scope))) == {"docs/A.md"}

    def test_the_docs_dir_knob_does_not_scope_the_run(self, repo: Path):
        (repo / ".skills").mkdir()
        (repo / ".skills" / "context-docs-dir").write_text("deploy\n")
        rows = _rows(_measure(repo))
        assert set(rows) == PRICED | {"deploy/UNLINKED.md"}


class TestTheWriteGuard:
    def test_it_speaks_for_a_linked_doc_that_grew_past_budget(self, repo: Path):
        _sized(repo / "deploy" / "README.md", 12500)
        msg = _guard(repo, "deploy/README.md")
        assert msg and "deploy/README.md is now ~12500 tokens, 2500 over" in msg

    def test_it_is_silent_when_a_doc_already_over_gets_smaller(self, repo: Path):
        """Two repos are over the day they update. Trimming is the fix, so the
        trim is never what gets flagged."""
        _sized(repo / "deploy" / "README.md", 11000)
        assert _guard(repo, "deploy/README.md") is None

    @pytest.mark.parametrize(
        "rel",
        [
            "CHANGELOG.md",
            "deploy/UNLINKED.md",
            "service/plans/2026-01-01-plan.md",
            "skills/shipping/references/pr-mode.md",
        ],
    )
    def test_it_ignores_what_the_measurement_leaves_out(self, repo: Path, rel: str):
        _sized(repo / rel, 60000)
        assert _guard(repo, rel) is None


class TestTheReviewDelta:
    def test_a_linked_doc_gets_a_row(self, repo: Path):
        _sized(repo / "deploy" / "README.md", 12500)
        _sized(repo / "README.md", 9000)
        assert _delta(repo) == {
            "deploy/README.md": "OVER by 2500",
            "README.md": "NEAR (1000 headroom)",
        }

    def test_what_the_measurement_leaves_out_gets_none(self, repo: Path):
        for rel in (
            "CHANGELOG.md",
            "deploy/UNLINKED.md",
            "service/plans/2026-01-01-plan.md",
        ):
            _sized(repo / rel, 60000)
        assert _delta(repo) == {}

    def test_a_deleted_one_reports_what_it_freed(self, repo: Path):
        """The branch that deletes a doc usually drops its link too, so the
        link is read from the base as well."""
        (repo / "deploy" / "README.md").unlink()
        policy = (repo / "AGENTS.md").read_text()
        (repo / "AGENTS.md").write_text(
            policy.replace("[the runbook](deploy/README.md#roll-back)", "gone")
        )
        assert _delta(repo)["deploy/README.md"] == "deleted (freed 12000)"


class TestTheCadence:
    def test_the_installed_report_warns_with_no_re_render(
        self, repo: Path, tmp_path: Path
    ):
        """The rendered step already reads every `docs[]` row (#273), so an
        installed workflow reports a linked doc once the scripts update."""
        yaml = pytest.importorskip("yaml")
        rendered = subprocess.run(
            ["bash", str(INSTALL_CADENCE), "--print"],
            capture_output=True,
            text=True,
            cwd=str(repo),
            env=_env(),
            timeout=30,
        ).stdout
        steps = yaml.safe_load(rendered)["jobs"]["measure"]["steps"]
        step = next(s["run"] for s in steps if s.get("name") == "Report drift")
        ctx = tmp_path / "ctx.json"
        ctx.write_text(json.dumps(_measure(repo)))
        out = subprocess.run(
            ["bash", "-e", "-c", step.replace("/tmp/ctx.json", str(ctx))],
            capture_output=True,
            text=True,
            env=_env(),
            timeout=30,
        ).stdout
        assert "::warning::deploy/README.md is ~12000 tokens against a 10000" in out
        assert "::notice::README.md is approaching its budget" in out
        assert "CHANGELOG" not in out
