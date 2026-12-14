"""patching-hosts: the daily report dates a quiet week as a run (#749).

A `scheduled` host patched by a fleet executor read `cadence:overdue` after
every quiet week: the executor plans only hosts with something pending, so
with nothing pending no run happened, and nothing wrote the marker the
probe dates the last run by. The daily report already takes a
`--refresh-into` reading every day, as root, so it records a quiet one.

What this file pins:

- one definition, the probe's: `--report-facts` carries `quiet_reading=1`,
  or `0` with `quiet_reading_why`. Quiet is `posture scheduled`, lists that
  refreshed, a simulated set, nothing pending a lane takes (security,
  `-updates`, ESM, a followed origin by its key or site; a phased package
  apt defers here only under `phasing respect`), and no reboot due
  (`/run/reboot-required`, PID 1 mapping a deleted file, a service
  needrestart names, any of them unread);
- `ubuntu-other`, and an origin pinned, held or unnamed, leave it quiet;
- the report writes `/var/lib/patching-hosts-report/quiet-reading` (under
  `--root`) on that fact alone, from a probe that exited 0 and finished,
  whatever the push does; never with `--print`; the journal says written
  or why not; a missing directory, an old unit's, says re-install;
- the probe reads that marker beside the run marker, under the same rules,
  and names it in `last_run_from`;
- the unit's `StateDirectory=` is that directory, and it gains no
  `ReadWritePaths=`: `/var/backups` stays read-only to the report.
"""

import calendar
import json
import re
import time

import pytest

from tests.structural.patching_hosts_report_rig import KEY, ReportHost
from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.test_patching_hosts_cadence import WEEKLY_TUE, ClockHost
from tests.structural.test_patching_hosts_class_key import (
    DOCKER_INST,
    DOCKER_POLICY,
    NO_ORIGIN_POLICY,
    SURY_INST,
    VENDOR_INST,
)
from tests.structural.test_patching_hosts_probe import Host, _ids
from tests.structural.test_patching_hosts_probe_environment import OCI, _exe_dev


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


QUIET_MARKER = "var/lib/patching-hosts-report/quiet-reading"
SCHEDULED = "class production\nposture scheduled\n"
SEC = "Ubuntu:24.04/noble-security [amd64]"
UPD = "Ubuntu:24.04/noble-updates [amd64]"
SIM_SEC = f"Inst libc6 [2.39-0ubuntu8.4] (2.39-0ubuntu8.5 {SEC})\n"
SIM_UPD = f"Inst libsystemd0 [255.4-1ubuntu8.10] (255.4-1ubuntu8.11 {UPD})\n"
SIM_ESM = (
    "Inst libmagick++-6.q16-9t64 [8:6.9.12.98+dfsg1-5.2build2]"
    " (8:6.9.12.98+dfsg1-5.2ubuntu0.1~esm1 UbuntuESMApps:24.04/noble-apps-security [amd64])\n"
)
SIM_OTHER = (
    "Inst gh [2.45.0-1ubuntu0.1] (2.46.0-1 Ubuntu:24.04/noble-backports [amd64])\n"
)


def _set(h: Host, cmd: str, glob: str, stdout: str = "", rc: int = 0, **kw) -> Host:
    """Answer CMD's GLOB with this, ahead of every other case: the rig
    takes the first case that matches."""
    h.cases[cmd] = [c for c in h.cases[cmd] if c[0] != glob]
    h.on(cmd, glob, stdout, rc=rc, **kw)
    h.cases[cmd].insert(0, h.cases[cmd].pop())
    return h


def _quiet_host(h: Host) -> Host:
    """Nothing pending, no reboot due: PID 1 maps no deleted file, and
    needrestart answered with no service."""
    h.on("apt-get", "-s *dist-upgrade", "NOTE: This is only a simulation!\n")
    h.write("proc/1/maps", "7f00-7f01 r-xp 0 fd:01 1 /usr/lib/systemd/systemd\n")
    h.installed("needrestart")
    h.on("needrestart", "*", "NEEDRESTART-VER: 3.6\n")
    return h


def _facts(h: Host, *args: str, refresh: bool = True) -> dict:
    path = h.tmp / "facts"
    if refresh:
        args = (*h.refreshed(), *args)
    h.run("--report-facts", str(path), *args)
    lines = path.read_text().splitlines()
    assert lines[-1] == "end=1", lines
    out: dict = {}
    for line in lines:
        k, _, v = line.partition("=")
        out.setdefault(k, v)
    return out


@pytest.fixture
def quiet(tmp_path) -> Host:
    return _quiet_host(Host(tmp_path).knob(SCHEDULED))


def _sim(h: Host, sim: str) -> Host:
    return _set(
        h, "apt-get", "-s *dist-upgrade", f"NOTE: This is only a simulation!\n{sim}"
    )


# --- the probe's fact ----------------------------------------------------------


def test_a_scheduled_refreshed_reading_with_nothing_owed_is_quiet(quiet):
    f = _facts(quiet)
    assert f["quiet_reading"] == "1"
    assert "quiet_reading_why" not in f


def test_automatic_has_no_window_to_miss_so_is_never_quiet(tmp_path):
    h = _quiet_host(Host(tmp_path).knob("class production\nposture automatic\n"))
    f = _facts(h)
    assert f["quiet_reading"] == "0"
    assert "posture automatic" in f["quiet_reading_why"]


def test_a_reading_without_a_refresh_is_never_quiet(quiet):
    f = _facts(quiet, refresh=False)
    assert f["quiet_reading"] == "0"
    assert "refreshed" in f["quiet_reading_why"]


def test_a_refresh_that_failed_is_never_quiet(quiet):
    quiet.apt_update(failed_source=True)
    quiet.run(
        "--report-facts",
        str(quiet.tmp / "facts"),
        "--refresh-into",
        str(quiet.tmp / "fresh"),
    )
    lines = (quiet.tmp / "facts").read_text().splitlines()
    assert "lists_refreshed=0" in lines
    assert "quiet_reading=0" in lines


def test_a_set_the_simulation_couldnt_read_is_never_quiet(quiet):
    _set(quiet, "apt-get", "-s *dist-upgrade", rc=100, stderr="E: broken")
    f = _facts(quiet)
    assert f["quiet_reading"] == "0"
    assert "simulated" in f["quiet_reading_why"]


@pytest.mark.parametrize(
    "sim", [SIM_SEC, SIM_UPD, SIM_ESM], ids=["security", "updates", "esm"]
)
def test_a_package_a_lane_takes_is_not_quiet(quiet, sim):
    f = _facts(_sim(quiet, sim))
    assert f["quiet_reading"] == "0"
    assert f["quiet_reading_why"].startswith("1 pending that a lane takes: ")


def test_ubuntus_other_pockets_leave_it_quiet(quiet):
    f = _facts(_sim(quiet, SIM_OTHER))
    assert "pkg=gh 2.46.0-1 ubuntu-other" in (quiet.tmp / "facts").read_text()
    assert f["quiet_reading"] == "1"


@pytest.mark.parametrize(
    "line, is_quiet",
    [
        ("origin Docker follow", "0"),
        ("origin download.docker.com follow", "0"),
        ("origin Docker pin 2.4.2-2~ubuntu.24.04~noble", "1"),
        ("origin Docker hold the vendor's change freeze", "1"),
        ("", "1"),
    ],
    ids=["followed-by-key", "followed-by-site", "pinned", "held", "unnamed"],
)
def test_a_third_party_origin_counts_only_where_the_knob_follows_it(
    tmp_path, line, is_quiet
):
    h = _quiet_host(Host(tmp_path).knob(f"{SCHEDULED}{line}\n"))
    _sim(h, DOCKER_INST + "\n")
    h.on("apt-cache", "*policy", "Package files:\n" + DOCKER_POLICY)
    f = _facts(h)
    assert " third-party:Docker\n" in (h.tmp / "facts").read_text()
    assert f["quiet_reading"] == is_quiet, f.get("quiet_reading_why")


def test_a_followed_origins_package_counts_when_the_policy_is_unread(tmp_path):
    # CR 4016: unread, the class falls back to apt's Label text, which no
    # knob line names; whether the knob follows it can't be told.
    h = _quiet_host(Host(tmp_path).knob(f"{SCHEDULED}origin Docker follow\n"))
    _sim(h, DOCKER_INST + "\n")
    h.on("apt-cache", "*policy", rc=100, stderr="E: no cache")
    f = _facts(h)
    assert " third-party:Docker_CE\n" in (h.tmp / "facts").read_text()
    assert f["quiet_reading"] == "0"


def test_a_package_two_repos_print_alike_counts(tmp_path):
    # CR 4016: sury's and an Origin-less vendor's both print "noble", so
    # neither package can be keyed on its o=, and a followed sury may be
    # either.
    h = _quiet_host(
        Host(tmp_path).knob(f"{SCHEDULED}origin packages.sury.org follow\n")
    )
    _sim(h, f"{VENDOR_INST}\n{SURY_INST}\n")
    h.on("apt-cache", "*policy", "Package files:\n" + NO_ORIGIN_POLICY)
    f = _facts(h)
    assert " third-party:noble\n" in (h.tmp / "facts").read_text()
    assert f["quiet_reading"] == "0"
    assert f["quiet_reading_why"].startswith("2 pending")


def test_a_site_key_follows_only_the_o_its_site_serves(tmp_path):
    # CR 4017: the lanes' own rule. A dotted key is a site, mapped to the
    # o= names apt lists under it; Docker's packages aren't from
    # pkgs.tailscale.com.
    h = _quiet_host(
        Host(tmp_path).knob(f"{SCHEDULED}origin pkgs.tailscale.com follow\n")
    )
    _sim(h, DOCKER_INST + "\n")
    h.on("apt-cache", "*policy", "Package files:\n" + DOCKER_POLICY)
    assert _facts(h)["quiet_reading"] == "1"


def test_many_pending_name_five_then_an_ellipsis(quiet):
    sim = "".join(
        f"Inst lib{i} [1.0] (1.1 {SEC})\n" for i in ("a", "b", "c", "d", "e", "f", "g")
    )
    why = _facts(_sim(quiet, sim))["quiet_reading_why"]
    assert why == "7 pending that a lane takes: liba libb libc libd libe ..."


# Phasing (#686): apt defers libsystemd0 and udev on this machine.
WITH_PHASED = (
    f"Inst libsystemd0 [255.4-1ubuntu8.10] (255.4-1ubuntu8.11 {UPD})\n"
    f"Inst udev [255.4-1ubuntu8.10] (255.4-1ubuntu8.11 {UPD})\n"
)
WITHOUT_PHASED = (
    "The following upgrades have been deferred due to phasing:\n  libsystemd0 udev\n"
)
PHASED_POLICY = "".join(
    f"{n}:\n  Installed: 255.4-1ubuntu8.10\n  Candidate: 255.4-1ubuntu8.11\n"
    "  Version table:\n     255.4-1ubuntu8.11 500 (phased 10%)\n"
    "        500 http://archive.ubuntu.com/ubuntu noble-updates/main amd64 Packages\n"
    for n in ("libsystemd0", "udev")
)


@pytest.mark.parametrize(
    "phasing, policy_rc, is_quiet",
    [("respect", 0, "1"), ("ignore", 0, "0"), ("respect", 100, "0")],
    ids=["respect-deferred", "ignore-takes-them", "respect-unread"],
)
def test_a_phased_update_apt_defers_counts_only_where_a_lane_takes_it(
    tmp_path, phasing, policy_rc, is_quiet
):
    h = _quiet_host(Host(tmp_path).knob(f"{SCHEDULED}phasing {phasing}\n"))
    _set(h, "apt-get", "-s *dist-upgrade", WITHOUT_PHASED)
    _set(
        h, "apt-get", "-s *Always-Include-Phased-Updates=true*dist-upgrade", WITH_PHASED
    )
    h.on("apt-cache", "*policy libsystemd0*", PHASED_POLICY, rc=policy_rc)
    f = _facts(h)
    assert f["quiet_reading"] == is_quiet, f.get("quiet_reading_why")


@pytest.mark.parametrize(
    "case, why",
    [
        ("reboot-required", "/run/reboot-required"),
        ("pid1-deleted", "PID 1 maps 1 deleted files"),
        ("pid1-unread", "PID 1 maps a deleted file couldn't be read"),
        ("needrestart-service", "needrestart names tailscaled.service"),
        ("needrestart-unread", "needrestart didn't answer"),
    ],
)
def test_a_reboot_or_restart_due_is_not_a_quiet_week(quiet, case, why):
    if case == "reboot-required":
        quiet.write("run/reboot-required", "*** System restart required ***\n")
    elif case == "pid1-deleted":
        quiet.write(
            "proc/1/maps",
            "7f00-7f01 r-xp 0 fd:01 1 /usr/lib/systemd/libsystemd-shared.so (deleted)\n",
        )
    elif case == "pid1-unread":
        (quiet.root / "proc" / "1" / "maps").unlink()
    elif case == "needrestart-service":
        _set(
            quiet,
            "needrestart",
            "*",
            "NEEDRESTART-VER: 3.6\nNEEDRESTART-SVC: tailscaled.service\n",
        )
    else:
        _set(quiet, "needrestart", "*", "", rc=1)
    f = _facts(quiet)
    assert f["quiet_reading"] == "0"
    assert why in f["quiet_reading_why"]


@pytest.mark.parametrize(
    "ksta, exe_dev, is_quiet",
    [("3", False, "0"), ("2", False, "0"), ("1", False, "1"), ("3", True, "1")],
    ids=["kernel-pending", "abi-pending", "current", "exe-dev-ignores-it"],
)
def test_a_pending_kernel_is_a_reboot_due_off_exe_dev(quiet, ksta, exe_dev, is_quiet):
    # CR 4015: reboot-and-record.md's rule, KSTA 2 or 3, never on exe.dev.
    if exe_dev:
        _exe_dev(quiet).write("exe.dev/etc/image.conf", json.dumps(OCI))
    _set(quiet, "needrestart", "*", f"NEEDRESTART-VER: 3.6\nNEEDRESTART-KSTA: {ksta}\n")
    f = _facts(quiet)
    assert (f["profile"] == "exe-dev-exeuntu") is exe_dev
    assert f["quiet_reading"] == is_quiet, f.get("quiet_reading_why")
    if is_quiet == "0":
        assert f"kernel status is {ksta}" in f["quiet_reading_why"]


def test_the_probes_json_is_unchanged_by_the_fact(quiet):
    # The fact is the report's alone: the probe's JSON gains no key.
    out = quiet.run(*quiet.refreshed(), "--report-facts", str(quiet.tmp / "facts"))
    assert "quiet_reading" not in json.dumps(out)
    assert "quiet-reading" not in json.dumps(out)


# --- the probe reads the report's marker ---------------------------------------


def test_a_quiet_reading_newer_than_the_run_is_the_last_run(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).ran("20261006T070000Z")
    h.write(QUIET_MARKER, "20261102T163012Z\n")
    out = h.at("2026-11-03T04:00").run()
    c = out["updates"]["cadence"]
    assert c["last_run"] == "2026-11-02T16:30:12Z"
    assert c["last_run_from"] == "/" + QUIET_MARKER
    assert c["windows_missed"] == 0
    assert not [i for i in _ids(out) if i.startswith("cadence:")]


def test_a_window_missed_after_a_quiet_reading_is_overdue_at_once(tmp_path):
    # CR 4014: the last run 10-27, a quiet reading Monday 11-02, packages
    # that afternoon, and Tuesday's window missed. The period floor counts
    # from the run, never the quiet reading: otherwise a daily quiet
    # reading would push every miss a week out.
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).ran("20261027T070000Z")
    h.write(QUIET_MARKER, "20261102T060000Z\n")
    out = h.at("2026-11-04T00:30").run()
    c = out["updates"]["cadence"]
    assert (c["windows_missed"], c["first_missed"]) == (1, "2026-11-03T05:00:00Z")
    assert "cadence:overdue" in _ids(out)


def test_a_quiet_reading_after_the_window_shows_nothing_was_owed(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).ran("20261027T070000Z")
    h.write(QUIET_MARKER, "20261103T230000Z\n")
    out = h.at("2026-11-04T00:30").run()
    assert out["updates"]["cadence"]["windows_missed"] == 0
    assert "cadence:overdue" not in _ids(out)


def test_a_window_open_at_the_quiet_reading_isnt_counted(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).ran("20261006T070000Z")
    h.write(QUIET_MARKER, "20261103T070000Z\n")
    out = h.at("2026-11-03T12:00").run()
    assert out["updates"]["cadence"]["windows_missed"] == 0


def test_only_quiet_readings_count_windows_after_the_last(tmp_path):
    # No run on record, but a quiet reading: not no-run, and a window
    # closed since it is a miss.
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    h.write(QUIET_MARKER, "20261102T060000Z\n")
    out = h.at("2026-11-04T00:30").run()
    assert "cadence:no-run" not in _ids(out)
    assert out["updates"]["cadence"]["windows_missed"] == 1


def test_the_newer_of_the_two_markers_is_the_last_run(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).marker("20261102T090000Z\n")
    h.write(QUIET_MARKER, "20261020T090000Z\n")
    c = h.at("2026-11-03T12:47").run()["updates"]["cadence"]
    assert c["last_run_from"] == "/var/backups/patching-hosts-last-reading"


def test_a_quiet_reading_that_doesnt_parse_is_named_and_not_counted(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).ran("20261006T070000Z")
    h.write(QUIET_MARKER, "yesterday\n")
    out = h.at("2026-11-03T12:47").run()
    assert out["updates"]["cadence"]["windows_missed"] == 4
    assert [n for n in out["not_read"] if QUIET_MARKER in n and "UTC stamp" in n]


def test_overdue_and_no_run_name_the_quiet_reading(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    out = h.at("2026-11-03T12:47").run()
    assert (
        QUIET_MARKER
        in [f for f in out["findings"] if f["id"] == "cadence:no-run"][0]["message"]
    )
    h.ran("20261006T070000Z")
    out = h.at("2026-11-03T12:47").run()
    msg = [f for f in out["findings"] if f["id"] == "cadence:overdue"][0]["message"]
    assert QUIET_MARKER in msg and "patching-hosts-last-reading" in msg


# --- the report writes it ------------------------------------------------------

REPORT_KNOB = (
    "class production\nposture scheduled\n"
    "[host web-1]\nreport web-1 http://inventory.example.ts.net:8000 /etc/inventory/key\n"
)


def _report_host(tmp_path, state_dir: bool = True) -> ReportHost:
    h = ReportHost(tmp_path)
    h.knob(REPORT_KNOB)
    _quiet_host(h)
    if state_dir:
        (h.root / QUIET_MARKER).parent.mkdir(parents=True)
    return h


def _stamp_epoch(stamp: str) -> int:
    return calendar.timegm(time.strptime(stamp, "%Y%m%dT%H%M%SZ"))


@pytest.mark.parametrize(
    "codes, rc",
    [(["201"], 0), (["422"], 3), (["500", "000"], 4)],
    ids=["sent", "refused", "not-sent"],
)
def test_a_quiet_reading_writes_the_marker_whatever_the_push_does(tmp_path, codes, rc):
    h = _report_host(tmp_path).codes(*codes)
    before = int(time.time())
    r = h.report(send=True, rc=rc)
    marker = h.root / QUIET_MARKER
    stamp = marker.read_text()
    assert re.fullmatch(r"\d{8}T\d{6}Z\n", stamp), stamp
    # Taken before the probe started: never after the push.
    assert before - 1 <= _stamp_epoch(stamp.strip()) <= int(time.time())
    assert oct(marker.stat().st_mode & 0o777) == "0o644"
    assert f"quiet reading: written {marker} {stamp.strip()}" in r.stderr
    # The temp file went with the mv.
    assert sorted(p.name for p in marker.parent.iterdir()) == ["quiet-reading"]
    # And the report's body carries no new key.
    assert "quiet" not in (h.curl_state / "body").read_text()


def test_print_writes_nothing(tmp_path):
    h = _report_host(tmp_path)
    r = h.report()
    assert not (h.root / QUIET_MARKER).exists()
    assert "quiet reading" not in r.stderr


def test_a_reading_that_isnt_quiet_writes_nothing_and_says_why(tmp_path):
    h = _report_host(tmp_path).codes("201")
    _sim(h, SIM_SEC)
    r = h.report(send=True)
    assert not (h.root / QUIET_MARKER).exists()
    assert "quiet reading: not written: 1 pending that a lane takes: libc6" in r.stderr


def test_a_host_under_automatic_writes_nothing(tmp_path):
    h = _report_host(tmp_path).codes("201")
    h.knob(REPORT_KNOB.replace("posture scheduled", "posture automatic"))
    r = h.report(send=True)
    assert not (h.root / QUIET_MARKER).exists()
    assert "quiet reading: not written: posture automatic" in r.stderr


def test_a_probe_that_failed_writes_nothing(tmp_path):
    # --refresh-into needs a running system: without one the probe exits 2.
    h = _report_host(tmp_path).codes("201")
    (h.root / "run" / "systemd" / "system").rmdir()
    r = h.report(send=True)
    assert not (h.root / QUIET_MARKER).exists()
    assert "quiet reading: not written: probe.sh exited 2" in r.stderr


def test_an_old_unit_without_the_state_directory_says_reinstall(tmp_path):
    h = _report_host(tmp_path, state_dir=False).codes("201")
    r = h.report(send=True)
    assert not (h.root / QUIET_MARKER).exists()
    assert (
        "isn't there; re-install the units (install-report.sh or install-due.sh)"
        in r.stderr
    )


def test_the_key_never_reaches_the_marker_or_the_journal_line(tmp_path):
    h = _report_host(tmp_path).codes("201")
    r = h.report(send=True)
    assert KEY not in (h.root / QUIET_MARKER).read_text()
    assert KEY not in r.stderr


# A stand-in probe.sh, for what the real one can't be made to do: it
# records when it started, takes two seconds, and writes FACTS.
FAKE_PROBE = """#!/bin/bash
f=
while [ $# -gt 0 ]; do case $1 in --report-facts) f=$2; shift 2 ;; *) shift ;; esac; done
date +%s > "$CURL_STATE/probe-start"
sleep 2
cat > "$f" <<'FACTS'
"""


def _fake_probe(h: ReportHost, facts: str) -> ReportHost:
    (h.scripts / "probe.sh").write_text(FAKE_PROBE + facts + "FACTS\n")
    return h


def test_the_stamp_is_taken_before_the_probe_starts(tmp_path):
    # CR 4018: a stamp taken after the probe would post-date what it read.
    h = _fake_probe(_report_host(tmp_path), "version=1\nquiet_reading=1\nend=1\n")
    h.codes("201").report(send=True)
    start = int((h.curl_state / "probe-start").read_text())
    stamp = _stamp_epoch((h.root / QUIET_MARKER).read_text().strip())
    assert stamp <= start


def test_facts_that_didnt_finish_write_nothing(tmp_path):
    h = _fake_probe(_report_host(tmp_path), "version=1\nquiet_reading=1\n")
    r = h.codes("201").report(send=True)
    assert not (h.root / QUIET_MARKER).exists()
    assert "quiet reading: not written: probe.sh's facts didn't finish" in r.stderr


def test_a_write_that_fails_is_journalled_and_changes_no_exit(tmp_path):
    h = _report_host(tmp_path).codes("201")
    d = (h.root / QUIET_MARKER).parent
    d.chmod(0o555)
    try:
        r = h.report(send=True)
    finally:
        d.chmod(0o755)
    assert not (h.root / QUIET_MARKER).exists()
    assert f"quiet reading: not written: no temp file could be made in {d}" in r.stderr
    assert "sent: 201" in r.stdout


# --- one path, three places ----------------------------------------------------


def test_the_probe_the_report_and_the_unit_name_one_directory():
    probe = (SKILL / "scripts" / "probe.sh").read_text()
    lib = (SKILL / "scripts" / "_report-lib.sh").read_text()
    unit = (
        SKILL / "assets" / "report" / "patching-hosts-report.service.tmpl"
    ).read_text()
    assert f"QUIET_MARKER=/{QUIET_MARKER}\n" in probe
    assert f"RP_QUIET_MARKER=/{QUIET_MARKER}\n" in lib
    assert "\nStateDirectory=patching-hosts-report\n" in unit
    # /var/backups, and its recovery points, stay read-only to the report.
    assert "ReadWritePaths" not in unit
    assert "ProtectSystem=strict\n" in unit
