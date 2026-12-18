"""maintaining-host-disk: the SKILL.md status line says who has adopted it (#541).

"Status: new" outlived the first adoption by days. The line now names who
has adopted the skill and what is still unproven, dated and sourced, so the
next reader can tell how stale it is. It names public repos only: a private
repo or a cohort host's name doesn't belong in a public skill (#541's brief).
"""

from __future__ import annotations

import re

from tests.structural import maintaining_host_disk_rig as rig

STATUS_RE = re.compile(r"^\*\*Status:.*$", re.M)


def _status() -> str:
    lines = STATUS_RE.findall((rig.SKILL / "SKILL.md").read_text())
    assert len(lines) == 1, lines
    return lines[0]


def test_the_status_line_is_no_longer_new():
    assert not _status().startswith("**Status: new.**"), _status()


def test_the_status_line_is_dated_and_names_its_roster():
    line = _status()
    assert re.search(r"\[read 20\d\d-\d\d-\d\d\]", line), line
    assert "issues/510" in line, "the roster is #510's per-host bump list"


def test_the_status_line_names_no_private_repo_or_host():
    line = _status()
    assert "provisioner" not in line.lower(), line
    # A cohort host is "co-<name>"; the public image co-image-base isn't one (CR 1494).
    assert not re.search(r"\bco-(?!image-base\b)[a-z]", line), line
    assert "still unproven" in line.lower(), line


def test_the_status_line_names_the_pinned_version():
    # #551: the pin moved to VERSION 4 while the line still told of hosts
    # taking VERSION 2 -> 3. The line moves with the pin, so it names it.
    # CR 1891: in its bold head — a later clause naming the pin would let a
    # head still claiming the old one pass.
    pin = (rig.SCRIPTS / "_pin.sh").read_text()
    version = re.search(r"^DISK_GC_VERSION=(\d+)$", pin, re.M)
    assert version, "_pin.sh sets DISK_GC_VERSION"
    line = _status()
    assert re.search(rf"^\*\*Status:[^*]*\bVERSION {version[1]}\b", line), line


def test_the_status_line_states_the_roster_not_a_sessions_access():
    # CR 1496: "couldn't be read" was the cloud session's reach, not the
    # repo's state. The private repo's bump issue is read, and stays unnamed.
    line = _status()
    assert "couldn't be read" not in line, line
    assert "one private repo" in line, line


def test_604_a_retirement_read_end_to_end_is_no_longer_unproven():
    # CannObserv/usa-wa#508 retired its own disk tooling end to end: the
    # retire check and the GC's report (part 1), then the old units gone and
    # both timers on in one change (part 2). The line cites both.
    line = _status()
    unproven = line.lower().split("still unproven", 1)[1]
    assert "retirement" not in unproven, line
    assert "usa-wa/issues/508#issuecomment-6669857450" in line, line
    assert "usa-wa/issues/508#issuecomment-6672116232" in line, line


def test_808_a_version_5_update_is_no_longer_unproven():
    # Four hosts took VERSION 5 through the skill after the line was read on
    # 2026-11-30: status 4 -> 5 and processor 3 -> 5 (2026-12-02),
    # address-validator 3 -> 5 (2026-12-03), broker 3 -> 5 (2026-12-18).
    line = _status()
    head = line.split("**", 2)[1]
    assert "no host has taken" not in head, line
    unproven = line.lower().split("still unproven", 1)[1]
    assert "version 5" not in unproven, line
    for record in (
        "status/issues/156",
        "processor/issues/158",
        "address-validator/issues/453",
        "broker/issues/194",
    ):
        assert record in line, record
