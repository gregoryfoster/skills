"""patching-hosts: the recovery point says where the window stands (#918).

`apply.sh` and `reboot-chain.sh` refuse outside a window. `recovery-point.sh`
doesn't, and didn't say so: on notifier, 2026-12-28, the approval came three
hours after the window had closed, the recovery point was taken and exited 0,
and the agent learned the window was gone from the timestamps.

What this file pins:

- it says it, and never refuses for it: a recovery point may be taken ahead
  of its window;
- NEXT has one line for each case: a window open, with when it closes; none
  open, with when the next opens and closes; none open or ahead. `window`
  gives the same as JSON;
- where the next opens more than 24 hours after this began, the line says to
  take another: the bulk refuses one that old (CR 6817);
- the clock is read as the script ends, not as it starts: a dump can take
  minutes, and a window can close under it. `--today`, which exceptions
  expire against, doesn't move it;
- windows that touch or overlap are given as one range. The gate still wants
  a step's whole span inside one of them, which apply.sh's latest start says;
- a fifth weekday's window is found however far ahead: up to 17 weeks;
- the windows are those of the knob the script loaded, a `--config` copy's;
- a refusal and a failure carry `window` too, since the owner who's asked to
  approve reads a refused run's JSON, and neither carries the line.
"""

import calendar

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import MIN, TUE_1530
from tests.structural.test_patching_hosts_recovery import (
    PG,
    RECOVER,
    Host,
    _postgres,
    _ready,
)

WEEKLY = "window Tue 15:00-21:00\n"
HOUR = 60 * MIN
OPEN = {
    "at": "2026-09-29T15:30:00Z",
    "open": True,
    "from": "2026-09-29T15:00:00Z",
    "to": "2026-09-29T21:00:00Z",
}


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


class Clocked(Host):
    """A host whose clock moves on by `dump_takes` while pg_dump runs."""

    dump_takes = 0

    def execute(self, cmd, rc=0, env_extra=None):
        if self.dump_takes:
            dumped = self.state / "dumped"
            end = self.clock + self.dump_takes
            self.cases["pg_dump"] = [
                ("*", "", 0, "", f'touch "{dumped}"; echo PGDMP; exit 0')
            ]
            self.cases["date"] = [
                (
                    "+%s",
                    "",
                    0,
                    "",
                    f'if [ -e "{dumped}" ]; then echo {end}; '
                    f"else echo {self.clock}; fi; exit 0",
                )
            ]
        return super().execute(cmd, rc, env_extra)


@pytest.fixture
def host(tmp_path) -> Clocked:
    return _postgres(_ready(Clocked(tmp_path)))


def _windows(host: Clocked, *lines: str) -> Clocked:
    assert WEEKLY in PG
    host.knob(PG.replace(WEEKLY, "".join(f"window {w}\n" for w in lines)))
    return host


def _said(out: dict) -> list[str]:
    return [n for n in out["next"] if "window is open" in n]


# --- the three cases ---------------------------------------------------------------


def test_a_window_open_says_when_it_closes(host):
    out = host.recover()
    assert out["window"] == OPEN
    [line] = _said(out)
    assert line.startswith(
        "A window is open now (2026-09-29T15:30:00Z), and closes at "
        "2026-09-29T21:00:00Z."
    )
    # Whether the bulk still fits is apply.sh's to say: this script sees no
    # dry run, so it has no span.
    assert "apply.sh without --approve" in line


def test_none_open_says_when_the_next_opens_and_closes(host):
    host.clock = TUE_1530 - 2 * HOUR
    out = host.recover()
    assert out["verdict"]["ok"] is True
    assert out["window"] == {
        "at": "2026-09-29T13:30:00Z",
        "open": False,
        "from": "2026-09-29T15:00:00Z",
        "to": "2026-09-29T21:00:00Z",
    }
    assert _said(out) == [
        "No window is open now (2026-09-29T13:30:00Z): the next opens at "
        "2026-09-29T15:00:00Z and closes at 2026-09-29T21:00:00Z, and the bulk "
        "refuses until it opens."
    ]


STALE = "this recovery point is more than 24 hours old"


def test_a_window_a_week_on_is_too_late_for_this_recovery_point(host):
    # CR 6817: a weekly host that just missed its window. The bulk that waits
    # for the next one refuses this recovery point by its age.
    host.clock = TUE_1530 + 6 * HOUR
    out = host.recover()
    assert out["window"]["from"] == "2026-10-06T15:00:00Z"
    [line] = _said(out)
    assert STALE in line and "take another" in line
    sha = out["dumps"][0]["sha256"]
    host.clock = TUE_1530 + 7 * 24 * HOUR
    refused = host.run("--offnode-sha256", sha, rc=3)["refused"]
    assert any("more than 24 hours ago" in r for r in refused)


@pytest.mark.parametrize("late, stale", [(0, False), (1, True)])
def test_its_age_counts_from_when_it_began(host, late, stale):
    # As the bulk counts it: from the start, however long the dump took.
    host.clock = TUE_1530 - 30 * MIN - 24 * HOUR - late
    host.dump_takes = 10 * MIN
    [line] = _said(host.recover())
    assert (STALE in line) is stale


@pytest.mark.parametrize(
    "lines",
    [("2026-09-29 12:00-15:00",), ()],
    ids=["a-dated-one-gone", "none-declared"],
)
def test_none_open_or_ahead_says_the_bulk_will_refuse(host, lines):
    out = _windows(host, *lines).recover()
    assert out["verdict"]["ok"] is True
    assert out["window"] == {
        "at": "2026-09-29T15:30:00Z",
        "open": False,
        "from": None,
        "to": None,
    }
    [line] = _said(out)
    assert line.startswith(
        "No window is open now (2026-09-29T15:30:00Z), and none is ahead: the "
        "bulk refuses until the knob has one"
    )


def test_the_line_comes_right_before_the_bulks_own(host):
    out = host.recover()
    [i] = [i for i, n in enumerate(out["next"]) if "--step bulk" in n]
    assert out["next"][i - 1] in _said(out)


# --- which clock, and which windows ------------------------------------------------


def test_a_window_that_closes_while_the_dump_runs_is_closed(host):
    _windows(host, "2026-09-29 15:00-15:40").dump_takes = 11 * MIN
    out = host.recover()
    assert out["window"]["at"] == "2026-09-29T15:41:00Z"
    assert (out["window"]["open"], out["window"]["to"]) == (False, None)
    assert "none is ahead" in _said(out)[0]
    # The record still dates from the start: the bulk ages it from there.
    assert host.record("recovery-point").startswith(f"began {TUE_1530}\n")


def test_a_window_that_opens_while_the_dump_runs_is_open(host):
    host.clock = TUE_1530 - 35 * MIN
    host.dump_takes = 10 * MIN
    out = host.recover()
    assert out["window"] == {**OPEN, "at": "2026-09-29T15:05:00Z"}


@pytest.mark.parametrize(
    "minutes, is_open",
    [(-31, False), (-30, True), (329, True), (330, False)],
    ids=["before", "as-it-opens", "last-minute", "as-it-closes"],
)
def test_both_edges(host, minutes, is_open):
    host.clock = TUE_1530 + minutes * MIN
    assert host.recover()["window"]["open"] is is_open


@pytest.mark.parametrize("today", ["2026-09-01", "2026-10-20"])
def test_today_doesnt_move_the_clock(host, today):
    assert host.recover("--today", today)["window"] == OPEN


@pytest.mark.parametrize("second", ["Tue 21:00-23:00", "Tue 20:00-23:00"])
def test_windows_that_touch_or_overlap_are_one(host, second):
    out = _windows(host, "Tue 15:00-21:00", second).recover()
    assert out["window"] == {**OPEN, "to": "2026-09-29T23:00:00Z"}


def test_a_fifth_weekday_seventeen_weeks_ahead_is_ahead(host):
    # The longest gap there is, over the calendar's 400 years. The knob does
    # have a window, so "none is ahead" would send the owner to add one.
    host.clock = calendar.timegm((2026, 12, 31, 13, 0, 0))
    out = _windows(host, "Thu#5 10:00-12:00").recover()
    assert out["window"]["from"] == "2027-04-29T10:00:00Z"
    assert "the next opens at 2027-04-29T10:00:00Z" in _said(out)[0]


def test_a_window_past_midnight_is_open_until_it_closes(host):
    host.clock = TUE_1530 + 9 * HOUR  # Wednesday 00:30
    out = _windows(host, "Tue 22:00-02:00").recover()
    assert out["window"] == {
        "at": "2026-09-30T00:30:00Z",
        "open": True,
        "from": "2026-09-29T22:00:00Z",
        "to": "2026-09-30T02:00:00Z",
    }


def test_its_the_windows_of_the_knob_it_loaded(host):
    # A one-off --config copy, beside the repo's own knob at the default path.
    own = host.tmp / ".skills" / "patching-hosts"
    own.parent.mkdir()
    own.write_text(PG)
    out = _windows(host, "2026-09-29 15:00-16:00").recover()
    assert out["recovery_point"]["knob"] == str(host.knob_path)
    assert out["window"]["to"] == "2026-09-29T16:00:00Z"


# --- a refusal, and a failure ------------------------------------------------------


def test_a_refusal_carries_the_window_and_never_for_it(host):
    host.clock = TUE_1530 - 2 * HOUR
    out = host.recover(approve=False, rc=3)
    assert out["window"]["open"] is False
    assert out["window"]["from"] == "2026-09-29T15:00:00Z"
    assert [r for r in out["refused"] if "window" in r] == []
    assert out["next"] == []


def test_a_failure_carries_the_window_and_no_line(host):
    host.cases["pg_dump"] = [("*", "PGDMP", 1, "connection lost\n", None)]
    out = host.recover(rc=1)
    assert out["window"] == OPEN
    assert _said(out) == []
    assert out["next"][0].startswith("Nothing was recorded")


def test_the_help_says_so():
    text = " ".join(RECOVER.read_text().split("\nUSAGE\n")[0].split())
    assert "It never refuses for the window" in text
    assert "local, verdict, window and next" in text
    assert "window {at, open, from, to}" in text
