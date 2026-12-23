"""How `check-seams.sh` treats a dated journal (#838).

A journal entry under `process-log/<year>/` records what a file said on a day.
Its headings carry issue numbers by design and its prose names the policy file
as it then was, so it can't go stale, yet every new entry added hits that
somebody had to acknowledge. 28 of the 32 unjudged hits on one skill's sweep
were journal lines, and a new hit in a live reference hid behind them.

What this file pins:

- **Back-references and provenance headings in a journal aren't counted**, new
  or acknowledged, and the report says how many were left out, by class.
- **The same lines in a live reference are still reported**, including in
  `process-log.md`, the journal's root index, which says where rules live now.
- **Moved-title and duplicate-heading hits in a journal are still reported.**
- **Only `process-log/<4-digit year>/` is a journal**: a flat `process-log/`,
  another directory name, or a longer number is swept as before.
- **An entry that covers only left-out lines is listed as redundant**, so the
  report itself names what to prune, and says when not to: a moved title in a
  journal is still counted, by the sweep it was judged for.
- **This repo carries no acknowledgement for a journal line**, and the
  references say when the measure changed.

Keep this list current — it is the file's index.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
CURATING = ROOT / "skills" / "curating-context"
SEAMS = CURATING / "scripts" / "check-seams.sh"
ACK = ".skills/context-seams-ok"
REFS = "skills/x/references"
JOURNAL = f"{REFS}/process-log/2026/2026-11-14-repo.md"

HEADING = "## Session 2026-11-14 — owner/repo (#838 follow-up)"
BACK_REF = "At session time SKILL.md carried a tally."
ENTRY = f"# Entry\n\n{HEADING}\n\n{BACK_REF}\n"
LEFT_OUT = "journal hit(s) not counted"
REDUNDANT = "redundant — each covers only journal lines"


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
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _write(r, "skills/x/SKILL.md", "# X\n\n## Batch Launch Order\n\nRead a.md.\n")
    _write(r, f"{REFS}/a.md", "# A\n\nNothing to see.\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "base")
    return r


def _sweep(
    repo: Path, target: str = "skills/x/SKILL.md"
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SEAMS), "--file", target, "--docs-dir", REFS],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_clean_env(),
        timeout=60,
    )


def _trailer(r: subprocess.CompletedProcess) -> tuple[int, int]:
    def n(key: str) -> int:
        m = re.search(rf"^{key}: (\d+)$", r.stdout, re.M)
        assert m, r.stdout + r.stderr
        return int(m.group(1))

    return n("seams"), n("seams_acked")


class TestLeftOut:
    def test_a_new_entry_adds_no_hit_and_the_report_says_so(self, repo: Path):
        _write(repo, JOURNAL, ENTRY)
        r = _sweep(repo)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _trailer(r) == (0, 0), r.stdout
        assert f"2 {LEFT_OUT}" in r.stdout, r.stdout
        assert "1 back-reference" in r.stdout, r.stdout
        assert "1 provenance-heading" in r.stdout, r.stdout


class TestStillReported:
    @pytest.mark.parametrize(
        "rel",
        [
            "a.md",
            "process-log.md",
            "process-log/2026-11-14-repo.md",
            "process-log/20260/entry.md",
            "journal/2026/entry.md",
            "old-process-log/2026/entry.md",
        ],
    )
    def test_the_same_lines_outside_a_journal(self, repo: Path, rel: str):
        _write(repo, f"{REFS}/{rel}", ENTRY)
        r = _sweep(repo)
        assert r.returncode == 3, r.stdout + r.stderr
        assert _trailer(r) == (2, 0), r.stdout
        assert LEFT_OUT not in r.stdout, r.stdout

    def test_a_moved_title_in_a_journal(self, repo: Path):
        _write(repo, JOURNAL, "# Entry\n\nSee the Batch Launch Order section.\n")
        _write(repo, "skills/x/SKILL.md", "# X\n\nRead a.md.\n")
        r = _sweep(repo)
        assert _trailer(r) == (1, 0), r.stdout
        assert re.search(r"^  moved-title\s+" + re.escape(JOURNAL), r.stdout, re.M)

    def test_a_duplicate_heading_in_a_journal(self, repo: Path):
        _write(repo, JOURNAL, "# Entry\n\n## Lessons\n\nOne.\n\n## Lessons\n\nTwo.\n")
        r = _sweep(repo)
        assert _trailer(r) == (1, 0), r.stdout
        assert "duplicate-heading" in r.stdout


class TestRedundantEntries:
    def test_an_entry_for_a_left_out_line_is_listed_to_prune(self, repo: Path):
        _write(repo, JOURNAL, ENTRY)
        entry = f"{JOURNAL} :: {BACK_REF}"
        _write(repo, ACK, entry + "\n")
        r = _sweep(repo)
        assert _trailer(r) == (0, 0), r.stdout
        assert f"1 entry(ies) {REDUNDANT}" in r.stdout, r.stdout
        assert entry in r.stdout
        assert "matched no hit" not in r.stdout, r.stdout
        assert "matched nothing" not in r.stdout, r.stdout

    def test_a_moved_title_judgement_is_not_told_to_prune_outright(self, repo: Path):
        """A split's own sweep counts moved titles in a journal. Its entry can
        sit on a line that also names SKILL.md, and the SKILL.md sweep of the
        same run must not send it to be pruned."""
        line = "SKILL.md pointed at the Batch Launch Order section in a.md."
        _write(repo, f"{REFS}/a.md", "# A\n\n## Batch Launch Order\n\nOne.\n")
        _write(repo, JOURNAL, f"# Entry\n\n{line}\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "split base")
        _write(repo, f"{REFS}/a.md", "# A\n\nOne.\n")
        _write(repo, ACK, f"{JOURNAL} :: {line}\n")
        split = _sweep(repo, f"{REFS}/a.md")
        assert _trailer(split) == (0, 1), split.stdout
        r = _sweep(repo)
        assert f"1 entry(ies) {REDUNDANT}" in r.stdout, r.stdout
        said = " ".join(r.stdout.split())
        assert (
            "unless it was judged for a moved title, on another target's sweep "
            "or from an earlier base" in said
        ), r.stdout

    def test_an_entry_with_no_path_that_is_live_elsewhere(self, repo: Path):
        """A journal quoted a line that another skill's reference still has."""
        _write(repo, JOURNAL, ENTRY)
        _write(repo, "skills/y/references/b.md", f"# B\n\n{BACK_REF}\n")
        _write(repo, ACK, BACK_REF + "\n")
        r = _sweep(repo)
        assert REDUNDANT not in r.stdout, r.stdout
        assert "1 entry(ies) not covered by this sweep" in r.stdout, r.stdout

    def test_an_entry_that_still_takes_a_hit_is_not(self, repo: Path):
        """No PATH, so it covers the live line as well as the journal's."""
        _write(repo, JOURNAL, ENTRY)
        _write(repo, f"{REFS}/a.md", f"# A\n\n{BACK_REF}\n")
        _write(repo, ACK, BACK_REF + "\n")
        r = _sweep(repo)
        assert _trailer(r) == (0, 1), r.stdout
        assert REDUNDANT not in r.stdout, r.stdout


def test_this_repo_acknowledges_no_journal_line():
    entries = [
        ln
        for ln in (ROOT / ACK).read_text().splitlines()
        if not ln.startswith("#") and re.search(r"process-log/\d{4}/", ln)
    ]
    assert entries == []


def test_the_change_of_measure_is_documented():
    text = (CURATING / "references" / "seam-accounting.md").read_text()
    section = text.partition("## A journal isn't counted")[2].partition("\n## ")[0]
    assert "v1.33" in section and "process-log/<year>/" in section
    assert "seams_acked" in section
    telemetry = (CURATING / "references" / "telemetry.md").read_text()
    row = next(
        ln for ln in telemetry.splitlines() if ln.startswith("| `seams`, `seams_acked`")
    )
    assert "seam-accounting.md#a-journal-isnt-counted" in row
