"""What `check-seams.sh` says about an acknowledgement that matched no hit (#836).

`.skills/context-seams-ok` is one file for every sweep target, but a sweep
reads only the target it was given and that target's docs. Every unused entry
was reported as "the line each acknowledged has changed or gone; re-judge and
prune", so an `AGENTS.md` sweep of this repo advised pruning 120 live entries.

What this file pins, by what the sweep can actually say about the entry:

- **PATH reaches no file it read**: counted as not covered, never advised for
  pruning, and not listed.
- **PATH reaches no file any sweep could read** — deleted, archived, or a
  symlink, whose hits carry the resolved path: still listed to prune, or the
  entry would never expire.
- **PATH reaches a file it read, and the text is still there**: judged for
  another target that shares the file (a doc split's `--file` sweep), so it is
  listed with "don't prune on this run alone".
- **PATH reaches a file it read, and the text has gone**: listed to prune,
  unless a same-named file it didn't read still holds the text.
- **A duplicate of an entry that took the hit** is named as one, not as text
  that has gone.
- **No PATH**, or the `<class> <path> <line>` form: judged by whether the text
  still stands in any live file.
- **It prints when nothing was acknowledged**, which used to hide the block.
- **The counts and the exit code don't move**, whatever is unused.
- **This repo's own sweeps** advise pruning nothing that is live.

Keep this list current — it is the file's index.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SEAMS = ROOT / "skills" / "curating-context" / "scripts" / "check-seams.sh"
ACK = ".skills/context-seams-ok"

STALE = "matched nothing — the line each acknowledged has changed or gone"
STANDING = "matched no hit, but the text each names is still in a file this sweep read"
UNCOVERED = "not covered by this sweep"

OPS_ACK = "docs/OPS.md :: The short rules live in AGENTS.md\n"
SKILL_ACK = "skills/x/references/a.md :: Loaded from SKILL.md\n"


def _clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for k in ("CONTEXT_BUDGET", "CONTEXT_DOC_BUDGET", "CONTEXT_DOCS_DIR"):
        env.pop(k, None)
    return env


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_clean_env(),
    )


def _write(repo: Path, rel: str, text: str) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Two sweep targets that share one acknowledgement file: the policy file
    with docs/, and a skill with its own references."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _write(r, "AGENTS.md", "# Guide\n\n## Build\n\nRun make.\n")
    _write(r, "docs/OPS.md", "# Ops\n\nThe short rules live in AGENTS.md.\n")
    _write(r, "skills/x/SKILL.md", "# X\n\n## Steps\n\nRead a.md.\n")
    _write(
        r,
        "skills/x/references/a.md",
        "# A\n\nLoaded from SKILL.md when needed.\nThe schedule is in b.md.\n",
    )
    _write(r, "skills/x/references/b.md", "# B\n\nThe schedule.\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "base")
    return r


def _sweep(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SEAMS), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_clean_env(),
        timeout=60,
    )


def _sweep_skill(repo: Path, target: str = "SKILL.md") -> subprocess.CompletedProcess:
    return _sweep(
        repo, "--file", f"skills/x/{target}", "--docs-dir", "skills/x/references"
    )


def _count(out: str, phrase: str) -> int:
    m = re.search(r"^\s*(\d+) entry\(ies\) " + re.escape(phrase), out, re.M)
    return int(m.group(1)) if m else 0


class TestAnotherTargetsEntry:
    def test_it_is_counted_as_not_covered_and_not_listed(self, repo: Path):
        _write(repo, ACK, OPS_ACK + SKILL_ACK)
        r = _sweep(repo)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _count(r.stdout, UNCOVERED) == 1, r.stdout
        assert STALE not in r.stdout, r.stdout
        assert "Loaded from SKILL.md" not in r.stdout, r.stdout

    def test_it_holds_in_the_other_direction(self, repo: Path):
        _write(repo, ACK, OPS_ACK + SKILL_ACK)
        r = _sweep_skill(repo)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _count(r.stdout, UNCOVERED) == 1, r.stdout
        assert STALE not in r.stdout, r.stdout

    def test_it_prints_when_nothing_was_acknowledged(self, repo: Path):
        """The block sat inside the acknowledged section, so a sweep with no
        acks of its own said nothing about the file it had just read."""
        _write(repo, ACK, SKILL_ACK)
        r = _sweep(repo)
        assert r.returncode == 3, r.stdout + r.stderr
        assert "seams_acked: 0" in r.stdout
        assert _count(r.stdout, UNCOVERED) == 1, r.stdout

    def test_an_untracked_file_still_counts_as_in_the_repo(self, repo: Path):
        """By part of its path, which is how a PATH may be written."""
        _write(repo, "skills/y/references/new.md", "# New\n\nSee SKILL.md.\n")
        _write(repo, ACK, OPS_ACK + "y/references/new.md :: See SKILL.md\n")
        r = _sweep(repo)
        assert _count(r.stdout, UNCOVERED) == 1, r.stdout
        assert STALE not in r.stdout, r.stdout

    @pytest.mark.parametrize(
        "entry",
        [
            "Loaded from SKILL.md when needed",
            "skills/x/references/a.md Loaded from SKILL.md",
            "back-reference skills/x/references/a.md Loaded from SKILL.md",
        ],
    )
    def test_the_plain_form_is_judged_by_its_text(self, repo: Path, entry: str):
        """Live on the skill's sweep, so not "gone" on this one."""
        _write(repo, ACK, OPS_ACK + entry + "\n")
        assert "seams_acked: 1" in _sweep_skill(repo).stdout
        r = _sweep(repo)
        assert STALE not in r.stdout, r.stdout
        assert _count(r.stdout, UNCOVERED) == 1, r.stdout

    def test_a_file_git_does_not_list_is_found_by_its_full_path(self, repo: Path):
        """An ignored doc, or one inside a submodule: some sweep can read it."""
        _write(repo, ".gitignore", "gen/\n")
        _write(repo, "gen/n.md", "# N\n\nSee AGENTS.md here.\n")
        _write(repo, ACK, OPS_ACK + "gen/n.md :: See AGENTS.md here\n")
        r = _sweep(repo)
        assert STALE not in r.stdout, r.stdout
        assert _count(r.stdout, UNCOVERED) == 1, r.stdout

    def test_a_same_named_file_it_did_read_does_not_settle_it(self, repo: Path):
        """PATH is a substring, so the root's `docs/OPS.md` also reaches a
        package's own docs/OPS.md. That file lacking the text proves nothing."""
        _write(repo, "packages/api/AGENTS.md", "# API\n\nBuild it.\n")
        _write(repo, "packages/api/docs/OPS.md", "# Ops\n\nNothing here.\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "package")
        _write(repo, ACK, OPS_ACK)
        r = _sweep(
            repo, "--file", "packages/api/AGENTS.md", "--docs-dir", "packages/api/docs"
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert STALE not in r.stdout, r.stdout
        assert _count(r.stdout, UNCOVERED) == 1, r.stdout


class TestStillAdvisedForPruning:
    def test_a_line_that_changed_in_a_swept_doc(self, repo: Path):
        gone = "docs/OPS.md :: The long rules live in AGENTS.md"
        _write(repo, ACK, OPS_ACK + gone + "\n")
        r = _sweep(repo)
        assert _count(r.stdout, STALE) == 1, r.stdout
        assert gone in r.stdout, r.stdout
        assert UNCOVERED not in r.stdout and STANDING not in r.stdout, r.stdout

    def test_it_is_listed_when_nothing_was_acknowledged(self, repo: Path):
        _write(repo, ACK, "docs/OPS.md :: The long rules live in AGENTS.md\n")
        r = _sweep(repo)
        assert "seams_acked: 0" in r.stdout
        assert _count(r.stdout, STALE) == 1, r.stdout

    def test_a_doc_deleted_from_the_repo(self, repo: Path):
        """No sweep reads it, so "not covered" would be its answer for good."""
        _write(repo, ACK, OPS_ACK + SKILL_ACK)
        (repo / "skills/x/references/a.md").unlink()
        r = _sweep(repo)
        assert _count(r.stdout, STALE) == 1, r.stdout
        assert UNCOVERED not in r.stdout, r.stdout

    def test_a_line_that_changed_in_the_swept_file_itself(self, repo: Path):
        _write(repo, ACK, OPS_ACK + "AGENTS.md :: Run make twice.\n")
        r = _sweep(repo)
        assert _count(r.stdout, STALE) == 1, r.stdout
        assert UNCOVERED not in r.stdout, r.stdout

    def test_a_source_line_that_changed_once_the_source_sweep_opens(self, repo: Path):
        """Dormant while the source classes are shut; with them open the file
        was read, and the text wasn't in it."""
        _write(repo, "src/app.py", "# Reads AGENTS.md\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "source")
        _write(repo, ACK, OPS_ACK + "src/app.py :: Writes AGENTS.md\n")
        assert "dormant" in _sweep(repo).stdout
        _write(repo, "AGENTS.md", "# Guide\n\nRun make.\n")
        r = _sweep(repo)
        assert "swept 1 tracked source file(s)" in r.stdout, r.stdout
        assert _count(r.stdout, STALE) == 1, r.stdout
        assert UNCOVERED not in r.stdout, r.stdout

    def test_an_entry_with_no_path_whose_text_is_nowhere(self, repo: Path):
        _write(repo, ACK, OPS_ACK + "Loaded from GUIDE.md\n")
        r = _sweep(repo)
        assert _count(r.stdout, STALE) == 1, r.stdout

    def test_a_doc_moved_to_an_archival_directory(self, repo: Path):
        _write(repo, "docs/plans/p.md", "# P\n\nSee AGENTS.md first.\n")
        _write(repo, ACK, OPS_ACK + "docs/plans/p.md :: See AGENTS.md first\n")
        r = _sweep(repo)
        assert _count(r.stdout, STALE) == 1, r.stdout

    def test_a_symlink_whose_hits_carry_the_resolved_path(self, repo: Path):
        (repo / "CLAUDE.md").symlink_to("AGENTS.md")
        _write(repo, ACK, OPS_ACK + "CLAUDE.md :: Run make.\n")
        r = _sweep(repo)
        assert _count(r.stdout, STALE) == 1, r.stdout

    def test_a_duplicate_of_the_entry_that_took_the_hit(self, repo: Path):
        """Its line hasn't gone and its hit is real, so neither "changed or
        gone" nor another target's entry: one of the two should go."""
        dup = "docs/OPS.md :: short rules live"
        _write(repo, ACK, OPS_ACK + dup + "\n")
        r = _sweep(repo)
        assert _count(r.stdout, "duplicate") == 1, r.stdout
        assert dup in r.stdout
        assert STALE not in r.stdout and STANDING not in r.stdout, r.stdout


class TestTextStillThere:
    """Two targets can share a docs tree: a doc split is swept with --file on
    the split doc, and its acks sit in files the SKILL.md sweep also reads."""

    SPLIT_ACK = "skills/x/references/a.md :: The schedule is in b.md\n"

    def test_a_split_docs_entry_is_not_advised_for_pruning(self, repo: Path):
        _write(repo, ACK, SKILL_ACK + self.SPLIT_ACK)
        r = _sweep_skill(repo)
        assert r.returncode == 0, r.stdout + r.stderr
        assert STALE not in r.stdout, r.stdout
        assert _count(r.stdout, STANDING) == 1, r.stdout
        assert self.SPLIT_ACK.strip() in r.stdout, r.stdout

    def test_it_acknowledges_its_own_sweep(self, repo: Path):
        _write(repo, ACK, SKILL_ACK + self.SPLIT_ACK)
        r = _sweep_skill(repo, "references/b.md")
        assert r.returncode == 0, r.stdout + r.stderr
        assert "seams_acked: 1" in r.stdout
        assert _count(r.stdout, STANDING) == 1, r.stdout

    def test_a_source_line_still_there(self, repo: Path):
        """Read once the source sweep opens, and the entry was judged for a
        title that moved in an earlier interval."""
        ack = "src/app.py :: the release checklist is in a.md"
        _write(repo, "src/app.py", "# the release checklist is in a.md\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "source")
        _write(repo, ACK, OPS_ACK + ack + "\n")
        _write(repo, "AGENTS.md", "# Guide\n\nRun make.\n")
        r = _sweep(repo)
        assert "swept 1 tracked source file(s)" in r.stdout, r.stdout
        assert _count(r.stdout, STANDING) == 1, r.stdout
        assert ack in r.stdout

    def test_once_the_text_goes_it_is_stale(self, repo: Path):
        _write(repo, ACK, SKILL_ACK + self.SPLIT_ACK)
        _write(
            repo,
            "skills/x/references/a.md",
            "# A\n\nLoaded from SKILL.md when needed.\n",
        )
        r = _sweep_skill(repo)
        assert _count(r.stdout, STALE) == 1, r.stdout
        assert STANDING not in r.stdout, r.stdout


def test_the_counts_and_exit_code_ignore_unused_entries(repo: Path):
    def trailer(r: subprocess.CompletedProcess) -> list[str]:
        return [ln for ln in r.stdout.splitlines() if ln.startswith("seam")]

    _write(repo, ACK, OPS_ACK)
    before = _sweep(repo)
    _write(repo, ACK, OPS_ACK + SKILL_ACK + "docs/OPS.md :: gone\nno path\n")
    after = _sweep(repo)
    assert trailer(before) == trailer(after)
    assert before.returncode == after.returncode == 0


@pytest.mark.parametrize(
    ("target", "docs"),
    [
        ("AGENTS.md", "docs"),
        ("skills/curating-context/SKILL.md", "skills/curating-context/references"),
        (
            "skills/curating-context/references/cadence.md",
            "skills/curating-context/references",
        ),
        ("skills/init-socraticode/SKILL.md", "skills/init-socraticode/references"),
    ],
)
def test_this_repos_sweeps_advise_pruning_nothing_live(target: str, docs: str):
    """The measured case: 120, 110, 110 and 117 at f5274e93, none of them
    stale. Not a seam gate: a judged line may change, and the entry is then
    rightly listed. What must hold is that a listed entry's text has gone."""
    r = _sweep(ROOT, "--file", target, "--docs-dir", docs)
    assert r.returncode in (0, 3), r.stdout + r.stderr
    assert _count(r.stdout, UNCOVERED) > 0, r.stdout
    listed = r.stdout.partition(STALE)[2].partition("\n\n")[0].splitlines()[1:]
    entries = [
        ln.strip() for ln in (ROOT / ACK).read_text().splitlines() if " :: " in ln
    ]
    for shown in filter(None, map(str.strip, listed)):
        for entry in (e for e in entries if e.startswith(shown)):
            path, content = entry.split(" :: ", 1)
            doc = ROOT / path
            assert not (doc.is_file() and content in doc.read_text()), entry
