"""The bootstrap names the host's steps, each with an owner and a doc (#959).

It ended at a pull request and never mentioned the host, so each new VM was set
up from memory and from its neighbours' runbooks. `host-setup.md` is a list of
links: it repeats no step, so what can go wrong is a row with no owner, a row
that points nowhere, a pair of steps in an order that fails, or a key path
that isn't the one its unit loads. Each is held here. `test_relative_links.py`
holds the links themselves.
"""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from tests.structural.init_fastapi_rig import REFS, ROOT, SKILL

TEXT = (REFS / "host-setup.md").read_text()
PHASE = (SKILL / "SKILL.md").read_text().split("### Phase 15b", 1)[1]
PHASE = PHASE.split("### Phase 16", 1)[0]
REPORT = (REFS / "completion-report.md").read_text()
TEMPLATE = ROOT / "skills/deploying-releases/assets/DEPLOYMENT.md.tmpl"
OWNERS = {"operator", "host", "repo"}


def rows() -> dict[int, dict[str, str]]:
    """Each numbered row, by its table's headings."""
    found: dict[int, dict[str, str]] = {}
    heads: list[str] = []
    for line in TEXT.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if line.startswith("| # |"):
            heads = cells
        elif re.match(r"\| \d+ \|", line):
            assert len(cells) == len(heads), line
            number = int(cells[0])
            assert number not in found, line
            found[number] = dict(zip(heads, cells, strict=True))
    return found


ROWS = rows()


def step(words: str) -> int:
    """The one row whose step or check says `words`."""
    (number,) = [
        n for n, row in ROWS.items() if words in row.get("Step", row.get("Check", ""))
    ]
    return number


def test_the_steps_are_numbered_in_order():
    assert list(ROWS) == list(range(1, len(ROWS) + 1))
    assert len(ROWS) > 20


@pytest.mark.parametrize("number", ROWS)
def test_each_step_has_an_owner_and_a_doc(number):
    row = ROWS[number]
    assert row["Who"] in OWNERS
    where = row["Where"]
    linked = re.search(r"\]\([^)]+\)", where)
    private = "private repo: ask" in where or "private one, ask" in where
    assert linked or private or "`DEPLOYMENT.md`" in where, where


@pytest.mark.parametrize(
    ("first", "then"),
    [
        ("The tailnet tag", "A join key"),  # a node takes its tag as it registers
        ("A join key", "The VM,"),
        ("`.skills/patching-hosts`", "The first patch run"),  # no window, no apply
        ("Disk cleanup", "The first patch run"),  # whose floor is its line
        ("Its user,", "The first deploy"),
        ("A co-status tenant", "Drift:"),
        ("The first deploy", "Drift:"),
        ("The first deploy", "Patch due"),  # its scripts come in the release
    ],
)
def test_a_step_comes_after_what_it_needs(first, then):
    assert step(first) < step(then)


def test_the_deployment_steps_it_names_are_those():
    template = TEMPLATE.read_text()
    steps = dict(re.findall(r"^(\d)\. (.+)$", template, re.M))
    assert list(steps) == ["1", "2", "3", "4", "5", "6"]
    assert "steps 1 to 4" in ROWS[step("Its user,")]["Where"]
    assert "step 5" in ROWS[step("The first deploy")]["Where"]
    assert steps["5"].startswith("The first deploy")
    assert "step 6" in ROWS[step("Drift:")]["Where"]
    assert steps["6"].startswith("The drift check")


def test_with_no_deploy_it_says_which_steps_wait():
    (line,) = [ln for ln in TEXT.splitlines() if "`DEPLOY_TARGET=none`" in ln]
    waiting = [n for n, row in ROWS.items() if "`DEPLOYMENT.md`" in row["Where"]]
    assert "steps {}, {} and {} wait".format(*waiting) in line


def test_each_key_path_is_the_one_its_doc_gives():
    keyed = {n: row for n, row in ROWS.items() if row.get("Key file")}
    assert len(keyed) == 5
    for row in keyed.values():
        path = row["Key file"].strip("`")
        docs = [
            (REFS / link.split("#")[0]).resolve().read_text()
            for link in re.findall(r"\]\(([^)]+)\)", row["Where"])
            if not link.startswith("http")
        ]
        spelled = (path, path.replace("<PROJECT_NAME>", "<p>"))
        assert any(s in doc for s in spelled for doc in docs), path


def test_it_repeats_no_steps():
    """Its one code block is the line no other doc has."""
    assert re.findall(r"^```", TEXT, re.M) == ["```", "```"]
    assert "sudo " not in TEXT


def test_the_inflight_line_reads_as_the_knob_takes_it(tmp_path):
    (line,) = re.findall(r"^inflight .+$", TEXT, re.M)
    knob = tmp_path / "patching-hosts"
    knob.write_text(f"posture scheduled\n{line.replace('<API_PORT>', '8000')}\n")
    script = ROOT / "skills/patching-hosts/scripts/read-knob.sh"
    result = subprocess.run(
        ["bash", str(script), "--config", str(knob), "--host", "h"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    read = json.loads(result.stdout)
    command = line.split(" ", 1)[1].replace("<API_PORT>", "8000")
    assert json.dumps(command) in json.dumps(read["inflight"]), read
    assert not read.get("findings"), read


@pytest.mark.parametrize(
    ("ss", "printed", "ok"),
    [("exit 0", "0", True), ("echo a; echo b", "2", True), ("exit 1", "", False)],
    ids=["idle", "two-open", "ss-fails"],
)
def test_the_inflight_line_never_reads_a_failure_as_idle(tmp_path, ss, printed, ok):
    """`ss | wc -l` printed 0 with no `ss` at all, and a reboot cuts what's open
    (CR 7452)."""
    (line,) = re.findall(r"^inflight (.+)$", TEXT, re.M)
    stub = tmp_path / "ss"
    stub.write_text(f"#!/bin/sh\n{ss}\n")
    stub.chmod(0o755)
    result = subprocess.run(
        ["sh", "-c", line.replace("<API_PORT>", "8000")],
        capture_output=True,
        text=True,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        timeout=30,
    )
    assert (result.stdout.strip(), result.returncode == 0) == (printed, ok)


def test_the_phase_points_to_it_and_does_none_of_it():
    assert "](references/host-setup.md)" in PHASE
    assert "Do none of it here." in PHASE


def test_the_report_lists_every_step_as_still_to_do():
    spans = re.findall(r"\*\*To do:\*\* .*?steps (\d+) to (\d+)", REPORT)
    covered = [n for a, b in spans for n in range(int(a), int(b) + 1)]
    assert covered == list(ROWS)
