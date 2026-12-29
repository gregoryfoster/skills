"""patching-hosts: a run directory deleted whole can't overstate the cadence
silently (#829).

A run directory is the run's record: the probe dates the last run by the
newest one. co-index's two were deleted whole with their recovery points, so
`last_run` read 2026-10-23 where the host had run on 2026-11-03 and 11-13,
and `cadence:overdue` counted 7 weeks. Nothing said the reading was suspect,
though `dpkg.log` held both runs' upgrades.

What this file pins:

- an overdue reading whose last run predates a newer `dpkg.log` upgrade batch
  says so, in the finding, in `cadence.newer_upgrades` and in the facts the
  patch-due check reads, from a cadence-only reading too;
- it never changes the count: an upgrade by hand is in dpkg.log as well;
- a run's own upgrades aren't newer than it: it's dated by its bulk's start,
  so only a batch more than a day after it counts;
- rotated logs are read, the newest that holds an upgrade answering;
- dpkg.log is read only when the cadence is overdue, and one that can't be
  read is said, never counted among the unread run records;
- recovery-point.sh's closing instruction and the docs say to keep the
  directory.
"""

import gzip

import pytest

from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.test_patching_hosts_cadence import WEEKLY_TUE, ClockHost
from tests.structural.test_patching_hosts_probe import _finding, _ids


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


LAST = "20261023T070000Z"
NOW = "2026-12-22T12:47"


def _batch(day: str, n: int, at: str = "06:10:02") -> str:
    """N upgrades on DAY, as dpkg logs each: startup, upgrade, status lines."""
    return "".join(
        f"{day} {at} startup archives unpack\n"
        f"{day} {at} upgrade lib{i}:amd64 1.0-{i} 1.1-{i}\n"
        f"{day} {at} status half-configured lib{i}:amd64 1.0-{i}\n"
        f"{day} {at} status installed lib{i}:amd64 1.1-{i}\n"
        for i in range(n)
    )


def _host(tmp_path) -> ClockHost:
    return ClockHost(tmp_path).knob(WEEKLY_TUE).ran(LAST).at(NOW)


def test_a_newer_upgrade_batch_is_said_and_changes_no_count(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    bare = _host(tmp_path / "a").run()["updates"]["cadence"]
    h = _host(tmp_path / "b")
    h.write("var/log/dpkg.log", _batch("2026-11-03", 2) + _batch("2026-11-13", 5))
    out = h.run()
    c = out["updates"]["cadence"]
    assert c["newer_upgrades"] == {
        "on": "2026-11-13",
        "packages": 5,
        "log": "/var/log/dpkg.log",
    }
    for key in ("last_run", "periods_missed", "windows_missed", "first_missed"):
        assert c[key] == bare[key], key
    m = _finding(out, "cadence:overdue")["message"]
    for word in ("/var/log/dpkg.log", "5 packages", "2026-11-13", "deleted"):
        assert word in m, word


def test_the_runs_own_upgrades_are_not_newer(tmp_path):
    # Its held steps, hours after the bulk's start that dates it.
    h = _host(tmp_path)
    h.write("var/log/dpkg.log", _batch("2026-10-23", 40, "13:30:00"))
    out = h.run()
    assert out["updates"]["cadence"]["newer_upgrades"] is None
    assert "dpkg.log" not in _finding(out, "cadence:overdue")["message"]


@pytest.mark.parametrize("name", ["dpkg.log.1", "dpkg.log.2.gz"])
def test_a_rotated_log_answers_where_the_newer_ones_hold_no_upgrade(tmp_path, name):
    h = _host(tmp_path)
    h.write("var/log/dpkg.log", "2026-12-02 06:00:00 install jq:amd64 <none> 1.7\n")
    text = _batch("2026-11-13", 3).encode()
    h.write(f"var/log/{name}", gzip.compress(text) if name.endswith("gz") else text)
    # Older still, and never the answer.
    h.write("var/log/dpkg.log.3.gz", gzip.compress(_batch("2026-10-30", 9).encode()))
    got = h.run()["updates"]["cadence"]["newer_upgrades"]
    assert got == {"on": "2026-11-13", "packages": 3, "log": f"/var/log/{name}"}


def test_rotations_are_read_in_number_order(tmp_path):
    # dpkg.log.10.gz sorts before dpkg.log.2.gz by name, and is older.
    h = _host(tmp_path)
    h.write("var/log/dpkg.log.10.gz", gzip.compress(_batch("2026-10-30", 9).encode()))
    h.write("var/log/dpkg.log.2.gz", gzip.compress(_batch("2026-11-13", 3).encode()))
    got = h.run()["updates"]["cadence"]["newer_upgrades"]
    assert (got["on"], got["packages"]) == ("2026-11-13", 3)


def test_a_cadence_only_reading_says_it_too_and_so_do_the_facts(tmp_path):
    h = _host(tmp_path)
    h.write("var/log/dpkg.log", _batch("2026-11-13", 5))
    facts = tmp_path / "facts"
    out = h.run("--cadence-only", "--cadence-facts", str(facts))
    assert out["cadence"]["newer_upgrades"]["on"] == "2026-11-13"
    assert "newer_upgrades=2026-11-13 5 /var/log/dpkg.log" in facts.read_text()


def test_one_package_is_one_package(tmp_path):
    h = _host(tmp_path)
    h.write("var/log/dpkg.log", _batch("2026-11-13", 1))
    assert "1 package upgraded" in _finding(h.run(), "cadence:overdue")["message"]


def test_on_time_reads_no_log(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).ran("20261215T070000Z")
    h.write("var/log/dpkg.log", _batch("2026-12-18", 5))
    out = h.at("2026-12-20T12:00").run()
    assert "cadence:overdue" not in _ids(out)
    assert out["updates"]["cadence"]["newer_upgrades"] is None


def test_a_log_past_the_clock_is_no_batch(tmp_path):
    h = _host(tmp_path)
    h.write("var/log/dpkg.log", _batch("2027-02-01", 5))
    assert h.run()["updates"]["cadence"]["newer_upgrades"] is None


def test_an_unreadable_log_is_said_and_is_no_unread_run_record(tmp_path):
    h = _host(tmp_path)
    h.write("var/log/dpkg.log.2.gz", b"not gzip")
    facts = tmp_path / "facts"
    out = h.run("--cadence-facts", str(facts))
    assert [n for n in out["not_read"] if "/var/log/dpkg.log.2.gz" in n]
    # patch-due reads not_read as run records that may clear the miss.
    assert "not_read=0" in facts.read_text().splitlines()


def test_no_doc_tells_the_owner_to_delete_the_run_directory():
    rp = (SKILL / "scripts" / "recovery-point.sh").read_text()
    assert "Delete every file in $run" not in rp
    said = [x for x in rp.splitlines() if "the retention stated here" in x]
    # A rebuild's is deleted whole: no probe dates a run by it (#935).
    [line] = [x for x in said if "it's no patch run's record" not in x]
    assert "keep the directory" in line
    # read_cadence reads it to know a reboot is still owed (CR 5375).
    assert '! -path \\"$run/reboot-deferred\\"' in line
    doc = (SKILL / "references" / "recovery-point.md").read_text()
    assert "keep the directory" in doc
