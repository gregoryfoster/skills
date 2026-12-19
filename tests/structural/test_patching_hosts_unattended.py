"""patching-hosts: a standing approval that needs nobody present (#627, D2 and D3).

#627's measurement (2026-12-19): 19 of the 20 runs logged since 2026-11-01
rebooted. A standing line that says no-reboot, or no-datastore where the
knob declares a data store, refuses the bulk itself whenever the run may
reboot. And `--standing` took a backup unit's off-node object only typed.
So no standing line could patch a data-store host with nobody present.
Two limits fix that, each the owner's choice in the knob:

- **defer-reboot** (D2): the bulk runs when its run would reboot, the reboot
  chain refuses, and the run directory records the reboot as owed
  (`reboot-deferred`). A reboot owed past one period reads as
  `cadence:overdue`: the cadence counts windows from the oldest run that
  deferred one since the host last booted, so a standing bulk each week
  doesn't hide it. It can't stand beside no-reboot, which refuses the bulk
  instead.
- **offnode-log** (D3): `--standing` takes each backup unit's object name
  from its run's own log, as a plan's `offnode backup-log` does (#785).
  Without it the name stays typed.
"""

import json

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import DATASTORE, KNOB, TUE_1530, space
from tests.structural.test_patching_hosts_apply import Host as ApplyHost
from tests.structural.test_patching_hosts_apply import _ready as _apply_ready
from tests.structural.test_patching_hosts_cadence import WEEKLY_TUE, ClockHost, _epoch
from tests.structural.test_patching_hosts_knob import _read
from tests.structural.test_patching_hosts_offnode import NAME, PATTERN, _record
from tests.structural.test_patching_hosts_plan import _summary
from tests.structural.test_patching_hosts_reboot import Host as RebootHost
from tests.structural.test_patching_hosts_reboot import _ready as _reboot_ready
from tests.structural.test_patching_hosts_standing import (
    STANDING,
    _kinds,
    _quiet,
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


PG = "datastore postgres postgresql@16-main app\n"


@pytest.fixture
def host(tmp_path) -> ApplyHost:
    h = _apply_ready(ApplyHost(tmp_path))
    _summary(h)
    return h


def _standing(host, limits: str, extra: str = "") -> None:
    host.knob(KNOB + extra + STANDING.format(limits=limits))


@pytest.fixture
def owed_chain(tmp_path) -> RebootHost:
    """test_patching_hosts_standing's chain: a security-lane run whose bulk
    ran under the lane's standing line."""
    h = _reboot_ready(RebootHost(tmp_path))
    (h.run_dir / "dry-run").write_text("lane=security\n")
    (h.run_dir / "approval").write_text("standing security\n")
    return h


@pytest.fixture
def backed_up(tmp_path) -> ApplyHost:
    """test_patching_hosts_offnode's bulk: a host whose backup unit covered
    its datastore and ran since the recovery point began."""
    h = _apply_ready(ApplyHost(tmp_path))
    h.on(
        "dpkg",
        "--compare-versions *",
        script=(
            'a=$2 b=$4; [ "$a" != "$b" ] && '
            '[ "$(printf "%s\\n%s\\n" "$a" "$b" | sort -V | tail -n 1)" = "$a" ]; '
            "exit $?"
        ),
    )
    _summary(h)
    h.knob(
        DATASTORE
        + f"backup app-backup.timer postgresql@16-main:app,audit object={PATTERN}\n"
    )
    began = TUE_1530 - 3600
    h.show(
        "app-backup.service",
        Result="success",
        ExecMainStartTimestamp=f"@{began + 600}",
        ExecMainExitTimestamp=f"@{began + 720}",
    )
    return h


# --- the knob ----------------------------------------------------------------------


def test_the_knob_reads_both_limits(tmp_path):
    out = _read(
        tmp_path,
        "posture scheduled\n"
        "standing security no-datastore defer-reboot offnode-log 2099-01-01 r\n",
    )
    assert out["findings"] == [], out["findings"]
    [s] = out["standing"]
    assert (s["defer_reboot"], s["offnode_log"], s["no_datastore"]) == (
        True,
        True,
        True,
    )
    assert (s["review_by"], s["reason"], s["line"]) == ("2099-01-01", "r", 2)


def test_without_them_both_read_false(tmp_path):
    out = _read(tmp_path, "posture scheduled\nstanding security 2099-01-01 r\n")
    [s] = out["standing"]
    assert (s["defer_reboot"], s["offnode_log"]) == (False, False)


@pytest.mark.parametrize(
    "line",
    [
        # One refuses the bulk, the other defers the reboot: never both.
        "standing security no-reboot defer-reboot 2099-01-01 r",
        "standing security defer-reboot no-reboot 2099-01-01 r",
        # A limit after the date would read as reason (CR 2534).
        "standing security 2099-01-01 defer-reboot",
        "standing security 2099-01-01 a reason offnode-log",
    ],
    ids=["no-reboot-first", "defer-first", "defer-after-date", "offnode-after-date"],
)
def test_a_line_that_says_both_or_puts_one_after_the_date_is_malformed(tmp_path, line):
    out = _read(tmp_path, f"posture scheduled\n{line}\n")
    assert out["report_only"] is True
    assert any(f["line"] == 2 and f["kind"] == "malformed" for f in out["findings"])


# --- D2: the bulk under defer-reboot -------------------------------------------------


def test_the_bulk_runs_when_its_run_may_reboot_and_records_the_reboot_owed(host):
    # PID 1's map can't be read, so whether the run reboots is unknown:
    # no-reboot refuses this (test_patching_hosts_standing), defer-reboot
    # doesn't.
    _standing(host, "defer-reboot ")
    _quiet(host)
    (host.root / "proc" / "1" / "maps").unlink(missing_ok=True)
    host.pid1_maps.unlink(missing_ok=True)
    out = host.run("--standing")
    assert out["refused"] == [], out["refused"]
    kinds = _kinds(out)
    assert ("reboot", "host", True) in kinds
    assert all(inside for _, _, inside in kinds)
    [d] = [d for d in out["gate"]["standing"]["differences"] if d["kind"] == "reboot"]
    assert "defer-reboot" in d["detail"]
    owed = (host.run_dir / "reboot-deferred").read_text()
    assert owed.startswith("standing security line 6"), owed
    assert out["gate"]["standing"]["defer_reboot"] is True


def test_a_due_reboot_on_a_data_store_host_is_deferred_under_no_datastore(host):
    # CR 2553's case: the chain would stop the declared cluster, so
    # no-datastore alone refuses the bulk. With defer-reboot the reboot
    # waits, and the bulk runs.
    _standing(host, "no-datastore defer-reboot ", PG)
    _quiet(host)
    host.write("run/reboot-required", "*** System restart required ***\n")
    # No recovery point here: the bulk is refused for that alone, and the
    # standing line's own reading is what this reads.
    out = host.run("--standing", rc=3)
    kinds = _kinds(out)
    assert ("datastore", "host", False) not in kinds
    assert ("reboot", "host", True) in kinds
    assert out["gate"]["standing"]["inside"] is True
    assert not [r for r in out["refused"] if r.startswith("outside the standing")]


def test_a_run_that_doesnt_reboot_owes_nothing(host):
    _standing(host, "defer-reboot ")
    _quiet(host)
    out = host.run("--standing")
    assert out["refused"] == []
    assert not (host.run_dir / "reboot-deferred").exists()


def test_without_approve_it_writes_no_record(host):
    _standing(host, "defer-reboot ")
    _quiet(host)
    host.write("run/reboot-required", "*** System restart required ***\n")
    out = host.run("--standing", approve=False, rc=3)
    assert ("reboot", "host", True) in _kinds(out)
    assert not (host.run_dir / "reboot-deferred").exists()


def test_the_reboot_chain_refuses_under_defer_reboot(owed_chain):
    owed_chain.knob(
        owed_chain.knob_path.read_text() + STANDING.format(limits="defer-reboot ")
    )
    out = owed_chain.reboot("--standing", rc=3)
    assert any("defer-reboot" in r and "owed" in r for r in out["refused"]), out[
        "refused"
    ]
    assert not any(n == "systemd-run" for n, _, _ in owed_chain.calls())


def test_a_plan_or_session_still_takes_the_owed_reboot(owed_chain):
    owed_chain.knob(
        owed_chain.knob_path.read_text() + STANDING.format(limits="defer-reboot ")
    )
    (owed_chain.run_dir / "reboot-deferred").write_text("standing security line 9: x\n")
    out = owed_chain.reboot()
    assert out["refused"] == [], out["refused"]


# --- D2: the cadence counts an owed reboot -------------------------------------------


def _booted(h: ClockHost, iso: str) -> ClockHost:
    h.write("proc/stat", f"cpu  1 2 3\nbtime {_epoch(iso)}\n")
    return h


def _deferred(h: ClockHost, stamp: str) -> ClockHost:
    h.ran(stamp)
    (h.run_dir(stamp) / "reboot-deferred").write_text(
        "standing security line 4: the run reboots\n"
    )
    return h


def _overdue(out: dict) -> list[dict]:
    return [f for f in out["findings"] if f["id"] == "cadence:overdue"]


@pytest.mark.parametrize(
    "mode", [(), ("--cadence-only",)], ids=["full", "cadence-only"]
)
def test_a_reboot_owed_past_a_period_is_overdue(tmp_path, mode):
    # Two standing bulks a week apart, each deferring the reboot, and no
    # boot since the first: the 11-03 window opened more than 6 days after
    # it, so it counts, though a bulk ran in it.
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    _booted(h, "2026-10-20T00:00")
    _deferred(h, "20261027T060000Z")
    _deferred(h, "20261103T060000Z")
    out = h.at("2026-11-03T12:47").run(*mode)
    c = out["cadence"] if mode else out["updates"]["cadence"]
    assert c["last_run"] == "2026-11-03T06:00:00Z"
    assert c["reboot_owed_since"] == "2026-10-27T06:00:00Z"
    assert (c["periods_missed"], c["windows_missed"]) == (1, 1)
    [f] = _overdue(out)
    assert "reboot" in f["message"] and "2026-10-27T06:00:00Z" in f["message"]


def test_a_boot_since_the_deferral_settles_it(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    _booted(h, "2026-10-30T00:00")
    _deferred(h, "20261027T060000Z")
    _deferred(h, "20261103T060000Z")
    out = h.at("2026-11-03T12:47").run()
    c = out["updates"]["cadence"]
    # Owed again, since the newest bulk deferred one after the boot.
    assert c["reboot_owed_since"] == "2026-11-03T06:00:00Z"
    assert c["periods_missed"] == 0
    assert _overdue(out) == []


def test_one_deferral_within_its_period_isnt_overdue(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    _booted(h, "2026-10-20T00:00")
    _deferred(h, "20261103T060000Z")
    out = h.at("2026-11-03T12:47").run()
    assert out["updates"]["cadence"]["reboot_owed_since"] == "2026-11-03T06:00:00Z"
    assert _overdue(out) == []


def test_a_run_that_deferred_nothing_owes_nothing(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    _booted(h, "2026-10-20T00:00")
    h.ran("20261103T060000Z")
    out = h.at("2026-11-03T12:47").run()
    assert out["updates"]["cadence"]["reboot_owed_since"] is None


def test_an_unread_boot_time_leaves_the_reboot_owed(tmp_path):
    # Unknown is never "booted since": the deferral stands, and not_read
    # says why.
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    (h.root / "proc" / "stat").unlink()
    _deferred(h, "20261027T060000Z")
    _deferred(h, "20261103T060000Z")
    out = h.at("2026-11-03T12:47").run("--cadence-only")
    assert out["cadence"]["reboot_owed_since"] == "2026-10-27T06:00:00Z"
    assert any("boot" in n for n in out["not_read"]), out["not_read"]


def test_the_cadence_facts_carry_it(tmp_path):
    h = ClockHost(tmp_path).knob(WEEKLY_TUE)
    _booted(h, "2026-10-20T00:00")
    _deferred(h, "20261103T060000Z")
    facts = tmp_path / "facts"
    h.at("2026-11-03T12:47").run("--cadence-only", "--cadence-facts", str(facts))
    assert "reboot_owed_since=2026-11-03T06:00:00Z" in facts.read_text().splitlines()


# --- D3: offnode-log under a standing line -------------------------------------------


def _go(h, *args: str) -> dict:
    """The bulk's JSON whatever it exits: the selection here may sit outside
    the standing line's other limits, which these tests don't read."""
    try:
        h.run(*args)
    except AssertionError:
        pass
    return json.loads(h.result.stdout)


def _standing_bulk(backed_up, limits: str) -> None:
    backed_up.knob(backed_up.knob_path.read_text() + STANDING.format(limits=limits))


def test_offnode_log_takes_the_recorded_name(backed_up):
    _record(backed_up, f"object app-backup.service {NAME}")
    _standing_bulk(backed_up, "offnode-log ")
    out = _go(backed_up, "--standing")
    assert not any("object" in r or "offnode" in r for r in out["refused"]), out[
        "refused"
    ]
    rp = out["gate"]["recovery_point"]
    assert (rp["objects"], rp["offnode"]) == ([NAME], "standing")


def test_without_it_standing_keeps_the_typed_path(backed_up):
    _record(backed_up, f"object app-backup.service {NAME}")
    _standing_bulk(backed_up, "")
    out = _go(backed_up, "--standing")
    assert any("--offnode-object names were given" in r for r in out["refused"])
    out = _go(backed_up, "--standing", "--offnode-object", NAME)
    rp = out["gate"]["recovery_point"]
    assert (rp["objects"], rp["offnode"]) == ([NAME], "typed")


def test_under_it_a_unit_with_no_recorded_name_is_refused(backed_up):
    _record(backed_up)
    _standing_bulk(backed_up, "offnode-log ")
    out = _go(backed_up, "--standing", "--offnode-object", NAME)
    assert any("recorded no object name" in r for r in out["refused"]), out["refused"]


def test_under_it_a_typed_name_must_be_the_recorded_one(backed_up):
    _record(backed_up, f"object app-backup.service {NAME}")
    _standing_bulk(backed_up, "offnode-log ")
    out = _go(backed_up, "--standing", "--offnode-object", "gs://bucket/other.dump")
    assert any(
        "--offnode-object gs://bucket/other.dump isn't the name" in r
        for r in out["refused"]
    ), out["refused"]


def test_a_plan_doesnt_read_the_standing_lines_limit(backed_up):
    # offnode-log is the standing line's: a plan without offnode backup-log
    # still refuses, whatever the knob's standing line says.
    from tests.structural.test_patching_hosts_plan import HEAD, _plan, _section

    _record(backed_up, f"object app-backup.service {NAME}")
    _standing_bulk(backed_up, "offnode-log ")
    p = str(_plan(backed_up, HEAD + _section()))
    out = backed_up.run("--plan", p, rc=3)
    assert any("doesn't approve naming the object" in r for r in out["refused"])


def test_the_patch_due_check_names_the_owed_reboot(tmp_path):
    # Broker's Monday window, two standing bulks each deferring the reboot,
    # no boot since the first: the 11-30 window counts though a bulk ran in
    # it, and the alert says why.
    from tests.structural.test_patching_hosts_due import DueHost, _kind
    from tests.structural.test_patching_hosts_quiet_reading import (
        SIM_SEC,
        _quiet_host,
        _sim,
    )

    h = _quiet_host(DueHost(tmp_path))
    _booted(h, "2026-11-20T00:00")
    _deferred(h, "20261124T000000Z")
    _deferred(h, "20261201T000000Z")
    _sim(h, SIM_SEC)
    b = h.checkin("2026-12-01T05:01")
    assert _kind(b) == "missed"
    body = b["variables"]["body"]
    assert "reboot" in body and "2026-11-24T00:00:00Z" in body, body
    assert "no run since" not in body


def test_a_reboot_the_upgrade_itself_makes_due_is_recorded_owed(host):
    # CR 5266: the run read no reboot before the bulk, and the upgrade left
    # reboot-required. The standing chain refuses under defer-reboot all
    # the same, so the reboot is owed, and recorded.
    _standing(host, "defer-reboot ")
    _quiet(host)
    (host.root / "run").mkdir(parents=True, exist_ok=True)
    flag = host.root / "run" / "reboot-required"
    [case] = host.cases["unattended-upgrade"]
    host.cases["unattended-upgrade"] = [(*case[:4], f': > "{flag}"; ' + case[4])]
    out = host.run("--standing")
    assert out["refused"] == [], out["refused"]
    owed = (host.run_dir / "reboot-deferred").read_text()
    assert "reboot-required" in owed, owed
    assert any("owed" in n and "defer-reboot" in n for n in out["next"]), out["next"]


def test_a_bulk_that_fails_before_it_upgrades_owes_no_reboot(host):
    # CR 5267: the free-space gate fails the bulk before anything is held or
    # upgraded. A reboot-required already there was due before this run, and
    # no reboot is deferred by it: the run records none.
    _standing(host, "defer-reboot ")
    _quiet(host)
    host.write("run/reboot-required", "*** System restart required ***\n")
    space(host, free=1)
    out = host.run("--standing", rc=1)
    assert out["refused"] == [], out["refused"]
    assert not (host.run_dir / "reboot-deferred").exists()
    assert not any("owed" in n for n in out["next"]), out["next"]
