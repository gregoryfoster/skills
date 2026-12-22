"""patching-hosts: the hourly patch-due check (#625).

A `scheduled` host is patched only when someone starts its run, and
CannObserv/broker missed six weekly windows (2026-11-02 to 12-07) with only
a coordinator's session-scoped wake-up to see them. `patch-due.sh` runs
hourly from a unit, reads the cadence alone (`probe.sh --cadence-only`),
and checks in to a co-status monitor in status#51's shape, as the drift
check does (#641).

What this file pins (the operator's decisions, 2026-12-14):

- a quiet week never alerts, with a report installed or without one: when
  a window has closed with nothing on record after it, the check takes one
  full reading itself, the report's own, and a quiet one writes the quiet
  marker and checks in `ok`;
- a real miss alerts `missed` on the first check after the window closes,
  with no grace, and again each hour from what it settled, without another
  reading; a run clears it;
- in a window with no run yet is `due`, an `ok`;
- an excepted `cadence:overdue`, a freeze the owner declared, is `ok`;
- a reading that fails, or one that couldn't be taken, alerts
  `unreadable`, never `ok` and never silence, and the next hour reads again;
- no run on record settles as a closed window does, or alerts `no-run`;
- a host no longer `scheduled`, or with no weekday or `#N` window, alerts
  `knob`; `--test-alert` alerts `test` and reads nothing;
- every check-in carries every variable; an alert carries
  `metadata.fault`, its kind;
- the key reaches curl on stdin, never argv or the output; `--print`
  sends nothing and writes nothing.
"""

import json
import subprocess

import pytest

from tests.structural.patching_hosts_report_rig import KEY, ReportHost
from tests.structural.patching_hosts_rig import SKILL, clean_env, dispatcher
from tests.structural.test_patching_hosts_cadence import ClockHost, _epoch
from tests.structural.test_patching_hosts_quiet_reading import (
    SIM_SEC,
    _quiet_host,
    _set,
    _sim,
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


MONITOR = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
URL = "http://status.example:9000/api/v1/monitors"
BROKER = (
    "class production\nposture scheduled\ncadence weekly\nwindow Mon 23:00-05:00\n"
    f"[host web-1]\npatch-due {MONITOR} {URL}\n"
)
WITH_REPORT = (
    BROKER + "report web-1 http://inventory.example.ts.net:8000 /etc/inv/key\n"
)
QUIET = "var/lib/patching-hosts-report/quiet-reading"
SETTLED = "var/lib/patching-hosts-due/settled"
VARIABLES = {"kind", "host", "last_run", "window", "body"}


class DueHost(ReportHost, ClockHost):
    """A report host whose clock reads a set instant: `date +%s` for the
    probe, and the stamp the check dates a quiet reading by."""

    STUBBED = (*ReportHost.STUBBED, "date")
    FALLBACKS = {**ReportHost.FALLBACKS, **ClockHost.FALLBACKS}

    def __init__(self, tmp_path, knob: str = BROKER):
        super().__init__(tmp_path)
        self.knob(knob)
        for d in (QUIET, SETTLED):
            (self.root / d).parent.mkdir(parents=True, exist_ok=True)

    def at(self, iso: str) -> "DueHost":
        self.cases["date"] = [c for c in self.cases["date"] if c[0] != "+%s"]
        self.cases["date"] = [c for c in self.cases["date"] if "%Y%m%d" not in c[0]]
        e = _epoch(iso)
        self.on("date", "+%s", f"{e}\n")
        stamp = iso.replace("-", "").replace(":", "") + "00Z"
        self.on("date", "-u +%Y%m%dT%H%M%SZ", f"{stamp}\n")
        return self

    def due(self, *args: str, rc: int = 0, key: str | None = KEY, code: str = "202"):
        self._write_stubs()
        (self.curl_state / "codes").write_text(code + "\n")
        for f in ("body", "header"):
            (self.curl_state / f).unlink(missing_ok=True)
        cmd = [
            "bash",
            str(self.scripts / "patch-due.sh"),
            "--root",
            str(self.root),
            "--config",
            str(self.knob_path),
            "--host",
            "web-1",
            *args,
        ]
        env = clean_env()
        env["PATH"] = f"{self.bin}:{self._system_path()}"
        env["TMPDIR"] = str(self.tmpdir)
        env["STUB_LOG"] = str(self.log)
        env["STUB_CASES"] = str(self.tmp / "cases")
        env["CURL_STATE"] = str(self.curl_state)
        if key is not None:
            creds = self.tmp / "creds"
            creds.mkdir(exist_ok=True)
            (creds / "status-checkin-key").write_text(key + "\n")
            env["CREDENTIALS_DIRECTORY"] = str(creds)
        r = subprocess.run(
            cmd, capture_output=True, text=True, env=env, timeout=180, cwd=self.tmp
        )
        self.result = r
        assert r.returncode == rc, f"exit {r.returncode}\n{r.stdout}\n{r.stderr}"
        return r

    def checkin(self, iso: str, *args: str) -> dict:
        """The check at ISO, and the body co-status took."""
        self.at(iso).due(*args)
        return json.loads((self.curl_state / "body").read_text())

    def refreshes(self) -> int:
        """Full readings so far: each refreshes apt's lists once."""
        return sum(1 for c in self.calls("apt-get") if " update" in f" {c[1]}")


@pytest.fixture
def broker(tmp_path) -> DueHost:
    """Broker's knob, its last run #155's catch-up (Tue 2026-12-01), nothing
    pending: the week up to Mon 12-07 23:00 is a quiet one."""
    return _quiet_host(DueHost(tmp_path)).ran("20261201T214435Z")


def _kind(body: dict) -> str:
    return body["variables"]["kind"]


# --- a quiet week --------------------------------------------------------------


def test_a_quiet_week_without_a_report_never_alerts(broker):
    seen = []
    for iso in (
        "2026-12-07T22:00",
        "2026-12-08T02:00",
        "2026-12-08T05:01",
        "2026-12-08T06:01",
        "2026-12-08T12:01",
    ):
        b = broker.checkin(iso)
        seen.append((iso, b["status"], _kind(b)))
    assert [s[1] for s in seen] == ["ok"] * 5, seen
    assert [s[2] for s in seen] == ["ok", "due", "ok", "ok", "ok"], seen
    # One full reading, at the close; the marker it wrote settles the rest.
    assert broker.refreshes() == 1
    assert (broker.root / QUIET).read_text() == "20261208T050100Z\n"


def test_a_quiet_week_with_a_report_never_alerts(tmp_path):
    h = _quiet_host(DueHost(tmp_path, WITH_REPORT)).ran("20261201T214435Z")
    # The report's own quiet reading, the day before the window.
    h.write(QUIET, "20261207T114000Z\n")
    for iso in ("2026-12-08T05:01", "2026-12-08T06:01", "2026-12-08T12:01"):
        assert h.checkin(iso)["status"] == "ok", iso
    assert h.refreshes() == 1


def test_a_quiet_reading_after_the_close_needs_no_reading_of_its_own(tmp_path):
    h = _quiet_host(DueHost(tmp_path, WITH_REPORT)).ran("20261201T214435Z")
    h.write(QUIET, "20261208T114000Z\n")
    assert h.checkin("2026-12-08T12:01")["status"] == "ok"
    assert h.refreshes() == 0


# --- a real miss ---------------------------------------------------------------


def test_a_real_miss_alerts_at_the_first_check_after_the_close(broker):
    _sim(broker, SIM_SEC)
    assert _kind(broker.checkin("2026-12-08T02:00")) == "due"
    b = broker.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b), b["metadata"]) == (
        "alert",
        "missed",
        {"fault": "missed"},
    )
    assert "libc6" in b["variables"]["body"]
    assert "2026-12-07T23:00:00Z" in b["variables"]["body"]
    assert not (broker.root / QUIET).exists()
    assert (broker.root / SETTLED).exists()
    # The next hour says it again from what it settled, with no reading.
    b = broker.checkin("2026-12-08T06:01")
    assert (b["status"], _kind(b)) == ("alert", "missed")
    assert broker.refreshes() == 1


def test_a_run_clears_the_miss(broker):
    _sim(broker, SIM_SEC)
    assert _kind(broker.checkin("2026-12-08T05:01")) == "missed"
    broker.ran("20261208T150000Z")
    b = broker.checkin("2026-12-08T16:01")
    assert (b["status"], _kind(b)) == ("ok", "ok")
    assert "metadata" not in b


def test_the_next_window_missed_is_read_again(broker):
    _sim(broker, SIM_SEC)
    broker.checkin("2026-12-08T05:01")
    b = broker.checkin("2026-12-15T05:01")
    assert _kind(b) == "missed"
    assert broker.refreshes() == 2


def test_an_excepted_freeze_is_ok_and_named(tmp_path):
    knob = BROKER.replace(
        "[host web-1]",
        "exception cadence:overdue 2027-01-15 holiday freeze\n[host web-1]",
    )
    h = _sim(_quiet_host(DueHost(tmp_path, knob)), SIM_SEC).ran("20261201T214435Z")
    b = h.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b)) == ("ok", "ok")
    assert "2027-01-15" in b["variables"]["body"]
    assert "holiday freeze" in b["variables"]["body"]
    assert h.refreshes() == 0


def test_a_window_within_the_period_floor_isnt_due(tmp_path):
    # CR 4217: monthly with a plain weekday window, a run on 12-01: the
    # windows of 12-07 and 12-14 are open, and no run is due in either.
    knob = BROKER.replace("cadence weekly", "cadence monthly")
    h = _quiet_host(DueHost(tmp_path, knob)).ran("20261201T214435Z")
    for iso in ("2026-12-08T02:00", "2026-12-15T02:00"):
        b = h.checkin(iso)
        assert (b["status"], _kind(b)) == ("ok", "ok"), iso
    assert _kind(h.checkin("2027-01-05T02:00")) == "due"


# --- what can't be read --------------------------------------------------------


def test_a_cadence_reading_that_fails_alerts_unreadable(broker):
    (broker.scripts / "probe.sh").write_text(
        "#!/bin/bash\necho 'probe: something broke' >&2\nexit 1\n"
    )
    b = broker.checkin("2026-12-08T03:00")
    assert (b["status"], _kind(b), b["metadata"]) == (
        "alert",
        "unreadable",
        {"fault": "unreadable"},
    )
    assert "exited 1" in b["variables"]["body"]


def test_a_settling_reading_that_couldnt_be_taken_alerts_and_reads_again(broker):
    _set(broker, "needrestart", "*", rc=1, stderr="needrestart: broken")
    b = broker.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b)) == ("alert", "unreadable")
    assert "needrestart" in b["variables"]["body"]
    assert not (broker.root / SETTLED).exists()
    broker.checkin("2026-12-08T06:01")
    assert broker.refreshes() == 2


def test_a_settling_probe_that_exits_non_zero_alerts_unreadable(broker):
    # --refresh-into needs a running system: without one the probe exits 2.
    (broker.root / "run" / "systemd" / "system").rmdir()
    b = broker.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b)) == ("alert", "unreadable")


def test_a_quiet_marker_that_couldnt_be_written_settles_nothing(broker):
    # CR 4218: rp_quiet_marker says a failure and returns 0. With no marker,
    # the probe and the report still read the window missed, so the record
    # mustn't say quiet: the next hour reads again, and the body says why.
    (broker.root / QUIET).parent.rmdir()
    b = broker.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b)) == ("ok", "ok")
    assert "couldn't be written" in b["variables"]["body"]
    assert b["variables"]["last_run"] == "2026-12-01T21:44:35Z"
    assert not (broker.root / SETTLED).exists()
    broker.checkin("2026-12-08T06:01")
    assert broker.refreshes() == 2


def test_a_run_record_past_the_clock_makes_a_miss_unreadable(tmp_path):
    # CR 4219: the probe drops a run dated past its clock into not_read.
    # With it the only run, no-run's "no run directory" would be false.
    h = _sim(_quiet_host(DueHost(tmp_path)), SIM_SEC).ran("20270301T000000Z")
    b = h.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b), b["metadata"]) == (
        "alert",
        "unreadable",
        {"fault": "unreadable"},
    )
    assert "couldn't be counted" in b["variables"]["body"]


def test_a_record_not_read_is_named_in_an_ok_body(broker):
    broker.write("var/backups/patching-hosts-last-reading", "not a stamp\n")
    b = broker.checkin("2026-12-08T02:00")
    assert (b["status"], _kind(b)) == ("ok", "due")
    assert "1 run record couldn't be counted" in b["variables"]["body"]


# --- no run on record ----------------------------------------------------------


def test_no_run_on_record_settles_on_a_quiet_reading(tmp_path):
    h = _quiet_host(DueHost(tmp_path))
    b = h.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b)) == ("ok", "ok")
    assert (h.root / QUIET).exists()


def test_no_run_on_record_with_something_owed_alerts_no_run(tmp_path):
    h = _sim(_quiet_host(DueHost(tmp_path)), SIM_SEC)
    b = h.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b), b["metadata"]) == (
        "alert",
        "no-run",
        {"fault": "no-run"},
    )


def test_a_no_run_miss_is_read_again_when_the_next_window_closes(tmp_path):
    # CR 4216: with no run, windows_missed is empty, and a key of the last
    # run and the count alone never changed: the miss was quoted for good.
    h = _sim(_quiet_host(DueHost(tmp_path)), SIM_SEC)
    assert _kind(h.checkin("2026-12-08T05:01")) == "no-run"
    assert _kind(h.checkin("2026-12-08T06:01")) == "no-run"
    assert h.refreshes() == 1
    assert _kind(h.checkin("2026-12-15T05:01")) == "no-run"
    assert h.refreshes() == 2


def test_a_quiet_no_run_record_doesnt_outlast_its_window(tmp_path):
    h = _quiet_host(DueHost(tmp_path))
    assert _kind(h.checkin("2026-12-08T05:01")) == "ok"
    # The marker is gone, and something is owed now.
    (h.root / QUIET).unlink()
    _sim(h, SIM_SEC)
    b = h.checkin("2026-12-15T05:01")
    assert (b["status"], _kind(b)) == ("alert", "no-run")
    assert h.refreshes() == 2


# --- the knob ------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        ("posture scheduled", "posture automatic"),
        ("window Mon 23:00-05:00", "window 2026-12-20 01:00-05:00 one-off"),
    ],
    ids=["automatic", "dated-only"],
)
def test_a_knob_that_no_longer_says_when_a_run_is_due_alerts_knob(tmp_path, change):
    h = _quiet_host(DueHost(tmp_path, BROKER.replace(*change))).ran("20261201T214435Z")
    b = h.checkin("2026-12-08T05:01")
    assert (b["status"], _kind(b), b["metadata"]) == (
        "alert",
        "knob",
        {"fault": "knob"},
    )


def test_no_patch_due_line_refuses_and_sends_nothing(tmp_path):
    h = DueHost(tmp_path, "posture scheduled\nwindow Mon 23:00-05:00\n")
    r = h.at("2026-12-08T05:01").due(rc=2)
    assert "patch-due" in r.stderr
    assert h.calls("curl") == []


def test_a_test_alert_reads_nothing(broker):
    # CR 4220: a probe that fails would turn any reading into unreadable.
    (broker.scripts / "probe.sh").write_text("#!/bin/bash\nexit 1\n")
    b = broker.checkin("2026-12-08T05:01", "--test-alert")
    assert (b["status"], _kind(b), b["metadata"]) == (
        "alert",
        "test",
        {"fault": "test"},
    )
    assert broker.calls("apt-get") == []
    assert not (broker.root / QUIET).exists()


# --- the check-in --------------------------------------------------------------


def test_every_check_in_carries_every_variable(broker):
    for iso in ("2026-12-08T02:00", "2026-12-08T05:01"):
        b = broker.checkin(iso)
        assert set(b["variables"]) == VARIABLES, iso
        assert all(isinstance(v, str) for v in b["variables"].values())
    assert b["variables"]["host"] == "web-1"
    assert b["variables"]["window"] == "Mon 23:00-05:00"
    assert b["variables"]["last_run"] == "2026-12-08T05:01:00Z"


def test_the_check_in_goes_to_the_monitor_with_the_key_on_stdin(broker):
    r = broker.at("2026-12-08T05:01").due()
    assert (broker.curl_state / "urls").read_text().splitlines()[-1] == (
        f"{URL}/{MONITOR}/checkin"
    )
    assert f"X-API-Key: {KEY}" in (broker.curl_state / "header").read_text()
    for call in broker.calls("curl"):
        assert KEY not in "".join(call)
    assert KEY not in r.stdout + r.stderr
    assert "checked in ok (ok): HTTP 202" in r.stdout


def test_print_sends_nothing_and_writes_nothing(broker):
    r = broker.at("2026-12-08T05:01").due("--print", key=None)
    body = json.loads(r.stdout)
    assert (body["status"], _kind(body)) == ("ok", "ok")
    assert broker.calls("curl") == []
    assert not (broker.root / QUIET).exists()
    assert not (broker.root / SETTLED).exists()


def test_no_key_refuses(broker):
    r = broker.at("2026-12-08T05:01").due(rc=2, key=None)
    assert "status-checkin-key" in r.stderr
    assert broker.calls("curl") == []


def test_a_key_of_two_lines_refuses(broker):
    r = broker.at("2026-12-08T05:01").due(rc=2, key=f"{KEY}\nX-Other: 1")
    assert KEY not in r.stderr


@pytest.mark.parametrize("code", ["422", "500", "000", "302"])
def test_a_check_in_co_status_didnt_take_exits_1(broker, code):
    r = broker.at("2026-12-08T02:00").due(rc=1, code=code)
    assert "not taken" in r.stderr
    # One attempt: the next hour is the retry.
    assert len(broker.calls("curl")) == 1


def test_help_names_the_kinds_and_exit_codes():
    out = subprocess.run(
        ["bash", str(SKILL / "scripts" / "patch-due.sh"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for word in ("ok", "due", "missed", "no-run", "unreadable", "knob", "test"):
        assert word in out
    assert "--print" in out and "--test-alert" in out


# --- a run whose directory was deleted whole (#829) ------------------------------


def test_a_miss_names_upgrades_newer_than_the_last_run_on_record(broker):
    _sim(broker, SIM_SEC)
    broker.write(
        "var/log/dpkg.log",
        "2026-12-05 06:10:02 upgrade libc6:amd64 2.39-1 2.39-2\n",
    )
    b = broker.checkin("2026-12-08T05:01")
    # Still a miss: an upgrade by hand is logged the same.
    assert (b["status"], _kind(b)) == ("alert", "missed")
    for word in ("/var/log/dpkg.log", "2026-12-05", "deleted"):
        assert word in b["variables"]["body"], word


def test_a_miss_with_no_newer_upgrade_says_nothing_of_the_log(broker):
    _sim(broker, SIM_SEC)
    b = broker.checkin("2026-12-08T05:01")
    assert _kind(b) == "missed"
    assert "dpkg.log" not in b["variables"]["body"]
