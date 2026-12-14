"""patching-hosts' probe: a cadence reading alone, cheap enough to take hourly (#625).

The patch-due check reads `cadence:overdue` every hour, with no session. A
full probe reading costs about 12 s and 105 MB (#486's measurement), and
needs none of apt, needrestart or the environment to say when the last run
was: `read_cadence` reads the knob, the run directories and two markers.

What this file pins:

- `--cadence-only` prints the same `cadence` object as the full probe's
  `updates.cadence`, and the same `cadence:*` findings and exceptions, on
  every case below; its `not_read` is a part of the full one's;
- it calls no apt, dpkg, needrestart, systemctl or journalctl;
- it refuses every option that reads more than the cadence;
- `cadence` names the weekday or `#N` window open now, `window_opened` and
  `window_closes`, null outside one, and under `automatic`;
- `--cadence-facts FILE` writes the reading as KEY=VALUE lines, the shape
  `--report-facts` has, for a script that reads no JSON: the same from a
  cadence-only reading as from a full one;
- `--report-facts` says `quiet_reading_unread=1` when a reading isn't quiet
  because something couldn't be read, never because something is owed: the
  check reads again on the one, and alerts on the other.
"""

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_cadence import WEEKLY_TUE, ClockHost
from tests.structural.test_patching_hosts_probe import _ids
from tests.structural.test_patching_hosts_quiet_reading import (
    SCHEDULED,
    SIM_SEC,
    _facts,
    _quiet_host,
    _set,
    _sim,
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


BROKER = "posture scheduled\ncadence weekly\nwindow Mon 23:00-05:00\n"
QUIET = "var/lib/patching-hosts-report/quiet-reading"
REVIEW = "2027-03-01"


def _cadence_ids(out: dict, key: str) -> list[dict]:
    return [f for f in out[key] if f["id"].startswith("cadence:")]


# Each case: a knob, what's on disk, and the probe's clock.
CASES = {
    "overdue": (WEEKLY_TUE, [("ran", "20261006T070000Z")], "2026-11-03T12:47"),
    "in-window": (
        "posture scheduled\nwindow Tue 15:00-21:00\n",
        [("ran", "20261027T160000Z")],
        "2026-11-03T20:00",
    ),
    "no-run": (WEEKLY_TUE, [], "2026-11-03T12:47"),
    "marker": (
        WEEKLY_TUE,
        [("ran", "20261006T070000Z"), ("marker", "20261102T090000Z\n")],
        "2026-11-03T08:00",
    ),
    "bad-marker": (
        WEEKLY_TUE,
        [("ran", "20261006T070000Z"), ("marker", "yesterday\n")],
        "2026-11-03T12:47",
    ),
    "quiet": (BROKER, [("quiet", "20261208T114000Z\n")], "2026-12-08T13:00"),
    "broker-open": (BROKER, [("ran", "20261201T214435Z")], "2026-12-08T02:00"),
    "broker-missed": (BROKER, [("ran", "20261201T214435Z")], "2026-12-08T05:00"),
    "monthly": (
        "posture scheduled\ncadence monthly\nwindow Sun#2 08:00-12:00\n",
        [("ran", "20260913T090000Z")],
        "2026-11-09T13:00",
    ),
    "excepted": (
        WEEKLY_TUE + f"exception cadence:overdue {REVIEW} a freeze the owner chose\n",
        [("ran", "20261006T070000Z")],
        "2026-11-03T12:47",
    ),
    "off-window": (
        WEEKLY_TUE,
        [
            ("ran", "20261021T120000Z"),
            ("ran", "20261028T120000Z"),
        ],
        "2026-11-03T12:47",
    ),
    "automatic": (
        "posture automatic\nwindow Tue 05:00-10:00\n",
        [],
        "2026-11-03T06:00",
    ),
    "dated-only": (
        "posture scheduled\nwindow 2026-11-03 05:00-10:00 bulletin\n",
        [],
        "2026-11-03T06:00",
    ),
}


def _clock(path) -> ClockHost:
    """A ClockHost in PATH, made first: a case may take two."""
    path.mkdir(parents=True, exist_ok=True)
    return ClockHost(path)


def _now(h: ClockHost, iso: str) -> ClockHost:
    """H's clock moved to ISO: at() adds a case, and the first one wins."""
    h.cases["date"] = [c for c in h.cases["date"] if c[0] != "+%s"]
    return h.at(iso)


def _host(tmp_path, case: str) -> ClockHost:
    knob, disk, now = CASES[case]
    h = _clock(tmp_path).knob(knob)
    for what, value in disk:
        if what == "ran":
            h.ran(value)
        elif what == "marker":
            h.marker(value)
        else:
            h.write(QUIET, value)
    return h.at(now)


# --- one reading, two ways -----------------------------------------------------


@pytest.mark.parametrize("case", sorted(CASES))
def test_cadence_only_reads_what_the_full_probe_reads(tmp_path, case):
    full = _host(tmp_path / "full", case).run()
    h = _host(tmp_path / "only", case)
    only = h.run("--cadence-only")
    assert only["cadence"] == full["updates"]["cadence"]
    for key in ("findings", "excepted"):
        assert _cadence_ids(only, key) == _cadence_ids(full, key)
        assert [f for f in only[key] if not f["id"].startswith("cadence:")] == []
    assert set(only["not_read"]) <= set(full["not_read"])
    assert only["probe"]["mode"] == "cadence-only"
    assert only["knob"]["posture"]["value"] in ("scheduled", "automatic")


def test_cadence_only_asks_apt_dpkg_and_systemd_nothing(tmp_path):
    h = _host(tmp_path, "overdue")
    h.run("--cadence-only")
    for name in (
        "apt-get",
        "apt-cache",
        "apt-config",
        "dpkg-query",
        "needrestart",
        "systemctl",
        "journalctl",
        "pro",
        "docker",
    ):
        assert h.calls(name) == [], name


def test_cadence_only_has_no_other_top_level_reading(tmp_path):
    out = _host(tmp_path, "overdue").run("--cadence-only")
    assert list(out) == [
        "probe",
        "knob",
        "cadence",
        "findings",
        "excepted",
        "not_read",
    ]


@pytest.mark.parametrize(
    "extra",
    [
        ["--refresh-into", "lists"],
        ["--dry-run-into", "dry"],
        ["--post-boot"],
        ["--report-facts", "facts"],
        ["--run", "/var/backups/patching-hosts-20261006T070000Z"],
    ],
    ids=["refresh", "dry-run", "post-boot", "report-facts", "run"],
)
def test_cadence_only_refuses_what_reads_more(tmp_path, extra):
    h = _host(tmp_path, "overdue")
    r = h.run("--cadence-only", *extra, rc=2)
    assert "--cadence-only" in r.stderr


def test_help_names_the_cadence_only_mode_and_its_facts():
    import subprocess

    from tests.structural.patching_hosts_rig import SKILL

    out = subprocess.run(
        ["bash", str(SKILL / "scripts" / "probe.sh"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "--cadence-only" in out
    assert "--cadence-facts FILE" in out


# --- the window open now -------------------------------------------------------


def test_a_window_that_wraps_past_midnight_is_open_from_the_day_before(tmp_path):
    c = _host(tmp_path, "broker-open").run("--cadence-only")["cadence"]
    assert c["window_opened"] == "2026-12-07T23:00:00Z"
    assert c["window_closes"] == "2026-12-08T05:00:00Z"


def test_outside_every_window_none_is_open(tmp_path):
    c = _host(tmp_path, "broker-missed").run("--cadence-only")["cadence"]
    assert (c["window_opened"], c["window_closes"]) == (None, None)


def test_a_week_of_the_month_window_is_open_only_in_its_week(tmp_path):
    knob = "posture scheduled\ncadence monthly\nwindow Sun#2 08:00-12:00\n"
    h = _clock(tmp_path / "in").knob(knob).ran("20261011T090000Z")
    c = h.at("2026-11-08T09:00").run("--cadence-only")["cadence"]
    assert c["window_opened"] == "2026-11-08T08:00:00Z"
    h = _clock(tmp_path / "out").knob(knob).ran("20261011T090000Z")
    c = h.at("2026-11-01T09:00").run("--cadence-only")["cadence"]
    assert c["window_opened"] is None


def test_a_dated_window_and_automatic_open_no_cadence_window(tmp_path):
    for case in ("dated-only", "automatic"):
        c = _host(tmp_path / case, case).run("--cadence-only")["cadence"]
        assert (c["window_opened"], c["window_closes"]) == (None, None), case


# --- the facts a script reads --------------------------------------------------


def _cfacts(h: ClockHost, *args: str) -> dict:
    path = h.tmp / "cadence-facts"
    h.run("--cadence-facts", str(path), *args)
    lines = path.read_text().splitlines()
    assert lines[0] == "version=1", lines
    assert lines[-1] == "end=1", lines
    out: dict = {}
    for line in lines:
        k, _, v = line.partition("=")
        assert k not in out, f"{k} twice"
        out[k] = v
    return out


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_facts_are_the_same_from_either_reading(tmp_path, case):
    full = _cfacts(_host(tmp_path / "full", case))
    only = _cfacts(_host(tmp_path / "only", case), "--cadence-only")
    assert only == full


def test_an_overdue_reading_says_so_with_its_counts(tmp_path):
    f = _cfacts(_host(tmp_path, "overdue"), "--cadence-only")
    assert f["posture"] == "scheduled"
    assert f["cadence"] == "weekly"
    assert f["overdue"] == "1"
    assert f["excepted"] == "0"
    assert f["no_run"] == "0"
    assert f["periods_missed"] == "4"
    assert f["windows_missed"] == "4"
    assert f["last_run"] == "2026-10-06T07:00:00Z"
    assert f["last_run_from"] == "/var/backups/patching-hosts-20261006T070000Z"
    assert f["first_missed"] == "2026-10-13T05:00:00Z"
    assert f["windows"] == "Tue 05:00-10:00"
    assert f["due"] == "0"
    assert f["unchecked_why"] == ""


def test_an_excepted_overdue_names_its_review_date(tmp_path):
    f = _cfacts(_host(tmp_path, "excepted"), "--cadence-only")
    assert (f["overdue"], f["excepted"]) == ("1", "1")
    assert f["review_by"] == REVIEW
    assert f["reason"] == "a freeze the owner chose"


def test_no_run_on_record_says_no_run(tmp_path):
    f = _cfacts(_host(tmp_path, "no-run"), "--cadence-only")
    assert (f["no_run"], f["overdue"], f["last_run"]) == ("1", "0", "")
    assert f["unchecked_why"] == "no run on record"


def test_in_a_window_with_no_run_since_it_opened_is_due(tmp_path):
    f = _cfacts(_host(tmp_path, "broker-open"), "--cadence-only")
    assert (f["due"], f["overdue"]) == ("1", "0")
    assert f["window_opened"] == "2026-12-07T23:00:00Z"
    assert f["window_closes"] == "2026-12-08T05:00:00Z"


def test_a_run_since_the_window_opened_isnt_due(tmp_path):
    h = ClockHost(tmp_path).knob(BROKER).ran("20261207T231500Z")
    f = _cfacts(h.at("2026-12-08T02:00"), "--cadence-only")
    assert (f["due"], f["overdue"]) == ("0", "0")


def test_a_window_within_the_period_floor_isnt_due(tmp_path):
    # CR 4217: a window counts toward due as a closed one counts toward
    # cadence:overdue, a period's floor past the last run. Monthly with a
    # plain weekday window: a run on 12-01 isn't due again until a window
    # opens 31 days on.
    knob = "posture scheduled\ncadence monthly\nwindow Mon 23:00-05:00\n"
    h = _clock(tmp_path / "m").knob(knob).ran("20261201T214435Z")
    for iso in ("2026-12-08T02:00", "2026-12-15T02:00"):
        f = _cfacts(_now(h, iso), "--cadence-only")
        assert f["due"] == "0", iso
        assert f["window_opened"] != "", iso
    f = _cfacts(_now(h, "2027-01-05T02:00"), "--cadence-only")
    assert f["due"] == "1"
    assert f["window_opened"] == "2027-01-04T23:00:00Z"


def test_a_second_window_in_the_week_of_a_run_isnt_due(tmp_path):
    knob = BROKER.replace(
        "window Mon 23:00-05:00\n",
        "window Mon 23:00-05:00\nwindow Wed 23:00-05:00\n",
    )
    h = _clock(tmp_path / "w").knob(knob).ran("20261207T233000Z")
    f = _cfacts(_now(h, "2026-12-10T01:00"), "--cadence-only")
    assert (f["due"], f["window_opened"]) == ("0", "2026-12-09T23:00:00Z")
    f = _cfacts(_now(h, "2026-12-15T01:00"), "--cadence-only")
    assert (f["due"], f["window_opened"]) == ("1", "2026-12-14T23:00:00Z")


def test_the_last_window_closed_is_a_fact(tmp_path):
    # CR 4216: what the patch-due check keys a settled reading on, so a
    # no-run host, whose windows_missed is empty, is read again each window.
    h = _clock(tmp_path / "c").knob(BROKER)
    for iso, want in (
        ("2026-12-08T02:00", "2026-11-30T23:00:00Z"),
        ("2026-12-08T05:00", "2026-12-07T23:00:00Z"),
        ("2026-12-14T12:00", "2026-12-07T23:00:00Z"),
        ("2026-12-15T05:01", "2026-12-14T23:00:00Z"),
    ):
        assert _cfacts(_now(h, iso), "--cadence-only")["last_closed"] == want, iso


def test_a_week_of_the_month_window_closed_months_back_is_found(tmp_path):
    knob = "posture scheduled\ncadence monthly\nwindow Sun#5 08:00-12:00\n"
    h = _clock(tmp_path / "n").knob(knob)
    # Sun#5 2026-11-29; none in December, so it's still the last on 12-30.
    f = _cfacts(_now(h, "2026-12-30T12:00"), "--cadence-only")
    assert f["last_closed"] == "2026-11-29T08:00:00Z"


def test_no_window_to_close_leaves_last_closed_empty(tmp_path):
    for case in ("dated-only", "automatic"):
        f = _cfacts(_host(tmp_path / case, case), "--cadence-only")
        assert f["last_closed"] == "", case


def test_automatic_says_why_it_isnt_checked(tmp_path):
    f = _cfacts(_host(tmp_path, "automatic"), "--cadence-only")
    assert f["posture"] == "automatic"
    assert f["unchecked_why"].startswith("posture automatic")
    assert (f["overdue"], f["no_run"], f["due"]) == ("0", "0", "0")


def test_a_marker_that_isnt_read_is_counted_in_the_facts(tmp_path):
    f = _cfacts(_host(tmp_path, "bad-marker"), "--cadence-only")
    assert int(f["not_read"]) >= 1


def test_off_window_is_a_fact(tmp_path):
    f = _cfacts(_host(tmp_path, "off-window"), "--cadence-only")
    assert f["off_window"] == "1"
    assert "cadence:off-window" in _ids(_host(tmp_path / "j", "off-window").run())


def test_the_cadence_facts_are_refused_after_a_reboot(tmp_path):
    h = _host(tmp_path, "overdue")
    r = h.run("--cadence-facts", str(h.tmp / "f"), "--post-boot", rc=2)
    assert "--cadence-facts" in r.stderr


def test_a_facts_file_that_reads_as_an_option_is_refused(tmp_path):
    h = _host(tmp_path, "overdue")
    r = h.run("--cadence-only", "--cadence-facts", "--today", rc=2)
    assert "--cadence-facts takes a file" in r.stderr


# --- unread is not owed --------------------------------------------------------


@pytest.fixture
def quiet(tmp_path):
    return _quiet_host(ClockHost(tmp_path).knob(SCHEDULED))


def test_a_quiet_reading_has_no_unread_fact(quiet):
    f = _facts(quiet)
    assert f["quiet_reading"] == "1"
    assert "quiet_reading_unread" not in f


def test_something_owed_is_not_unread(quiet):
    _sim(quiet, SIM_SEC)
    f = _facts(quiet)
    assert f["quiet_reading"] == "0"
    assert "quiet_reading_unread" not in f


def test_a_reading_with_no_refresh_is_unread(quiet):
    f = _facts(quiet, refresh=False)
    assert f["quiet_reading_unread"] == "1"


def test_a_simulation_that_failed_is_unread(quiet):
    _set(quiet, "apt-get", "-s *dist-upgrade", rc=100, stderr="E: broken")
    f = _facts(quiet)
    assert (f["quiet_reading"], f["quiet_reading_unread"]) == ("0", "1")


def test_needrestart_that_didnt_answer_is_unread(quiet):
    _set(quiet, "needrestart", "*", rc=1, stderr="needrestart: broken")
    f = _facts(quiet)
    assert (f["quiet_reading"], f["quiet_reading_unread"]) == ("0", "1")


def test_a_reboot_due_is_owed_not_unread(quiet):
    quiet.write("run/reboot-required", "*** System restart required ***\n")
    f = _facts(quiet)
    assert f["quiet_reading"] == "0"
    assert "quiet_reading_unread" not in f


def test_automatic_is_neither_quiet_nor_unread(tmp_path):
    h = _quiet_host(ClockHost(tmp_path).knob("class production\nposture automatic\n"))
    f = _facts(h)
    assert f["quiet_reading"] == "0"
    assert "quiet_reading_unread" not in f
