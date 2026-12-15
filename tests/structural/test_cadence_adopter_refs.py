"""What curating-context writes into an adopter names this repo in every issue ref (#745).

#743 qualified the rendered workflow. Three more texts carry this repo's issue
numbers into an adopting repo, where a bare `#N` means that repo's own issue:

- the note pair `install-cadence.sh` writes above the counts attribute in the
  adopter's `.gitattributes`, which is committed and read in place;
- the header `measure-context.sh --exact` writes atop the adopter's
  `.skills/context-token-counts`, which the weekly cadence commits;
- the installer's own output, `--help` included, which an agent reads in the
  adopter's checkout.

Each is written `gregoryfoster/skills#N`, the literal #743 chose. A re-install
finds its note by text, and stops at "unchanged" once the three attributes are
present, so an old note is rewritten in place there; `--uninstall` strips the
old text as well as the new.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tests.structural.test_cadence_merge_mode import (
    INSTALL_CADENCE,
    REPO_ROOT,
    _init,
    _install,
)
from tests.structural.test_cadence_rendered_refs import ANY_REF, BARE_CR, BARE_REF
from tests.structural.test_policy_inside_docs_dir import (
    AT_ROOT,
    MEASURE,
    _clean_env,
    _CountStub,
    _repo,
)

UPSTREAM = "gregoryfoster/skills"
CRON = ("--cron", "0 15 * * 1")
ADOPTER = "https://github.com/CannObserv/processor.git"
COUNTS = ".skills/context-token-counts"

# The note pair as every adopter installed before #745 carries it, byte for
# byte: what a re-install has to find and rewrite.
OLD_NOTE = (
    "# The per-file calibration merges per row (#237): on a collision each\n"
    "# path keeps the row whose bytes match the file in the tree.\n"
)
# The .gitattributes an install at 9bb431ac wrote, with a line of the
# adopter's own above it that every rewrite must keep.
BASE_INSTALL = (
    "*.png binary\n"
    "\n"
    "# Append-only telemetry: concurrent appends must union-merge, or a\n"
    "# scheduled measurement racing a human commit conflicts and is lost.\n"
    ".skills/context-metrics.jsonl merge=union\n"
    "\n"
    "# Calibration is regenerated, never reconciled: on a collision keep\n"
    "# the branch's copy and let the next --exact run recompute it.\n"
    ".skills/context-token-ratio merge=ours\n"
    "\n" + OLD_NOTE + ".skills/context-token-counts merge=context-counts\n"
)


def _bare(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if BARE_REF.search(ln)]


def _foreign(text: str) -> list[str]:
    return [
        ln.strip()
        for ln in text.splitlines()
        if any(m.group(1) != UPSTREAM for m in ANY_REF.finditer(ln))
    ]


def _installed(tmp_path: Path, name: str = "adopter") -> Path:
    repo = _init(tmp_path / name, ADOPTER)
    r = _install(repo, *CRON)
    assert r.returncode == 0, r.stdout + r.stderr
    return repo


def _base_installed(tmp_path: Path) -> Path:
    """An adopter as the base left it: its workflow and drivers installed, and
    the base's .gitattributes in place of the head's."""
    repo = _installed(tmp_path)
    (repo / ".gitattributes").write_text(BASE_INSTALL)
    return repo


def _notes(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if "per-file calibration merges" in ln]


class TestTheGitattributesNote:
    def test_an_install_writes_no_bare_ref(self, tmp_path):
        text = (_installed(tmp_path) / ".gitattributes").read_text()
        assert not _bare(text), _bare(text)
        assert not _foreign(text), _foreign(text)
        assert f"({UPSTREAM}#237)" in text, "the note lost its ref"

    def test_a_reinstall_rewrites_the_old_note_in_place(self, tmp_path):
        repo = _base_installed(tmp_path)
        r = _install(repo, *CRON)
        assert r.returncode == 0, r.stdout + r.stderr
        text = (repo / ".gitattributes").read_text()
        assert OLD_NOTE not in text, text
        assert len(_notes(text)) == 1, text
        assert not _bare(text), _bare(text)
        assert text.count("merge=context-counts") == 1, text
        assert text.startswith("*.png binary\n"), text
        # In place: the attribute still follows its note.
        assert re.search(
            r"\(gregoryfoster/skills#237\).*\n.*\n\.skills/context-token-counts", text
        ), text
        assert "#745" in r.stdout, "the rewrite was not reported"
        # The rewrite is the change to commit, so nothing calls the file
        # unchanged in the same breath (skills CR 4268).
        assert "unchanged: .gitattributes" not in r.stdout, r.stdout

    def test_a_second_reinstall_changes_nothing(self, tmp_path):
        repo = _base_installed(tmp_path)
        _install(repo, *CRON)
        once = (repo / ".gitattributes").read_text()
        r = _install(repo, *CRON)
        assert r.returncode == 0, r.stdout + r.stderr
        assert (repo / ".gitattributes").read_text() == once
        assert "#745" not in r.stdout, r.stdout

    def test_uninstall_after_the_reinstall_leaves_no_note(self, tmp_path):
        repo = _base_installed(tmp_path)
        _install(repo, *CRON)
        r = _install(repo, "--uninstall")
        assert r.returncode == 0, r.stdout + r.stderr
        text = (repo / ".gitattributes").read_text()
        assert text.strip() == "*.png binary", text

    def test_uninstall_strips_an_old_note_it_never_rewrote(self, tmp_path):
        repo = _base_installed(tmp_path)
        r = _install(repo, "--uninstall")
        assert r.returncode == 0, r.stdout + r.stderr
        text = (repo / ".gitattributes").read_text()
        assert text.strip() == "*.png binary", text

    def test_a_crlf_gitattributes_is_rewritten_and_stripped_too(self, tmp_path):
        """A .gitattributes checked out with CRLF endings: the note matchers
        compare the line without its CR, and a rewritten line keeps its ending
        (skills CR 4269)."""
        repo = _base_installed(tmp_path)
        ga = repo / ".gitattributes"
        ga.write_bytes(BASE_INSTALL.replace("\n", "\r\n").encode())
        r = _install(repo, *CRON)
        assert r.returncode == 0, r.stdout + r.stderr
        raw = ga.read_bytes()
        assert b"(#237)" not in raw, raw
        assert raw.count(b"per-file calibration merges") == 1, raw
        assert b"(gregoryfoster/skills#237): on a\r\n" in raw, raw
        r = _install(repo, "--uninstall")
        assert r.returncode == 0, r.stdout + r.stderr
        assert b"calibration" not in ga.read_bytes(), ga.read_bytes()

    def test_print_and_check_rewrite_nothing(self, tmp_path):
        repo = _base_installed(tmp_path)
        for args in (("--print", *CRON), ("--check",)):
            _install(repo, *args)
            assert (repo / ".gitattributes").read_text() == BASE_INSTALL, args

    def test_this_repos_gitattributes_is_the_installers(self, tmp_path):
        """Nothing held this repo's own copy to what the installer writes;
        every block the installer writes appears here, in order."""
        theirs = (_installed(tmp_path) / ".gitattributes").read_text().strip()
        ours = (REPO_ROOT / ".gitattributes").read_text()
        assert theirs in ours, (
            f"this repo's .gitattributes is not the install's:\n{theirs}"
        )


def test_the_counts_header_an_exact_run_writes_names_this_repo(tmp_path):
    repo = _repo(tmp_path, "header", "AGENTS.md")
    env = _clean_env()
    env["ANTHROPIC_API_KEY"] = "sk-ant-not-a-real-key"
    with _CountStub() as stub:
        env["ANTHROPIC_BASE_URL"] = stub.url
        r = subprocess.run(
            ["bash", str(MEASURE), "--exact", "--calibrate", "--no-env-file", *AT_ROOT],
            capture_output=True,
            text=True,
            cwd=str(repo),
            env=env,
            timeout=60,
        )
    assert r.returncode == 0, r.stderr
    header = [
        ln for ln in (repo / COUNTS).read_text().splitlines() if ln.startswith("#")
    ]
    assert header, "the run wrote no header"
    head = "\n".join(header)
    assert not _bare(head), _bare(head)
    assert not _foreign(head), _foreign(head)
    assert f"({UPSTREAM}#145)" in head, "the header lost its ref"


def test_no_line_the_installer_prints_cites_a_bare_ref():
    """The installer's output, `--help` included, is read in the adopter's
    checkout. A shell comment is this repo's own reading, and the rendered
    workflow is test_cadence_rendered_refs.py's; every other line of the
    script can reach the adopter's terminal. An `*_OLD=` assignment is the
    text an old install wrote, kept to be matched and rewritten, never
    printed. `_foreign` as well as `BARE_REF`: a `-` before the `#` is not a
    bare ref to `BARE_REF`, so `pre-#237` passed it (#775)."""
    lines = INSTALL_CADENCE.read_text().splitlines()
    bad = [
        f"{i}: {ln.strip()}"
        for i, ln in enumerate(lines, 1)
        if not ln.lstrip().startswith("#")
        and not re.match(r"[A-Z0-9_]+_OLD=", ln.lstrip())
        and (BARE_REF.search(ln) or _foreign(ln) or BARE_CR.search(ln))
    ]
    assert not bad, (
        f"{len(bad)} line(s) of install-cadence.sh print a bare #N or CR "
        f"number; write {UPSTREAM}#N or `skills CR NNNN`:\n" + "\n".join(bad)
    )
