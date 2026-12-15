"""What measure-context.sh and merge-token-counts.sh print names this repo (#775).

#743 qualified the rendered cadence workflow, and #745 what curating-context
writes into an adopter plus the installer's own output. Two more scripts print
this repo's issue numbers in an adopter's terminal or agent session, where a
bare `#N` means that repo's own issue: each one's `--help`, and the INFO line a
scoped `--exact` run prints. Each ref is written `gregoryfoster/skills#N`.

Comments stay as they are: a reader opens them in `skills-vendor/`, where the
repo is plain. Every other line of either script can reach the terminal, so the
scan below covers a line added later as well as the ones #775 listed.
"""

from __future__ import annotations

import subprocess

import pytest

from tests.structural.test_cadence_rendered_refs import ANY_REF, BARE_REF
from tests.structural.test_policy_inside_docs_dir import (
    AT_ROOT,
    MEASURE,
    _clean_env,
    _CountStub,
    _repo,
)

UPSTREAM = "gregoryfoster/skills"
MERGE = MEASURE.parent / "merge-token-counts.sh"
SCRIPTS = {"measure-context.sh": MEASURE, "merge-token-counts.sh": MERGE}
# Refs #775 named in each --help, which must be kept, qualified, not dropped.
KEPT = {
    "measure-context.sh": (88, 145, 263, 273, 274, 277, 294, 296, 525),
    "merge-token-counts.sh": (237, 767),
}


def _unqualified(text: str) -> list[str]:
    """Lines citing an issue bare, or under any prefix but this repo's."""
    return [
        ln.strip()
        for ln in text.splitlines()
        if BARE_REF.search(ln)
        or any(m.group(1) != UPSTREAM for m in ANY_REF.finditer(ln))
    ]


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_help_names_this_repo_in_every_ref(name):
    r = subprocess.run(
        ["bash", str(SCRIPTS[name]), "--help"],
        capture_output=True,
        text=True,
        timeout=30,
        env=_clean_env(),
    )
    assert r.returncode == 0, r.stderr
    bad = _unqualified(r.stdout)
    assert not bad, (
        f"{len(bad)} line(s) of {name} --help cite an issue an adopter reads "
        f"as its own; write {UPSTREAM}#N:\n" + "\n".join(bad)
    )
    for n in KEPT[name]:
        assert f"{UPSTREAM}#{n}" in r.stdout, f"{name} --help lost its ref to #{n}"


def test_the_scoped_run_info_line_names_this_repo(tmp_path):
    """A scoped --exact run with no --calibrate prints why it anchored nothing."""
    repo = _repo(tmp_path, "scoped", "AGENTS.md")
    env = _clean_env()
    env["ANTHROPIC_API_KEY"] = "sk-ant-not-a-real-key"
    with _CountStub() as stub:
        env["ANTHROPIC_BASE_URL"] = stub.url
        r = subprocess.run(
            ["bash", str(MEASURE), "--exact", "--no-env-file", *AT_ROOT],
            capture_output=True,
            text=True,
            cwd=str(repo),
            env=env,
            timeout=60,
        )
    assert r.returncode == 0, r.stderr
    info = [ln for ln in r.stderr.splitlines() if ln.startswith("INFO scoped run: not")]
    assert len(info) == 1, r.stderr
    assert not _unqualified(info[0]), info
    assert f"{UPSTREAM}#263" in info[0] and f"{UPSTREAM}#294" in info[0], info


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_no_line_either_script_prints_cites_a_bare_ref(name):
    """A shell comment is this repo's own reading; any other line can print.

    Issue refs only, #775's scope: measure-context.sh's embedded Python
    cites review numbers in docstrings, which never print, and a `CR N` names
    no issue an adopter could open by mistake.
    """
    lines = SCRIPTS[name].read_text().splitlines()
    bad = [
        f"{i}: {ln.strip()}"
        for i, ln in enumerate(lines, 1)
        if not ln.lstrip().startswith("#") and _unqualified(ln)
    ]
    assert not bad, (
        f"{len(bad)} line(s) of {name} print a bare or foreign #N; "
        f"write {UPSTREAM}#N:\n" + "\n".join(bad)
    )
