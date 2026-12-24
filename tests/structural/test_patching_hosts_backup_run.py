"""patching-hosts: a backup run systemd keeps no state of (#862).

systemd unloads a finished oneshot that nothing references, such as one whose
timer isn't active, or that has none, and the run's times and invocation go
with it: `systemctl show` right after a `systemctl start` that worked reads
`Result=success` and nothing else. `recovery-point.sh` read that as a unit
that never ran, after it had written its object, and `apply.sh`'s bulk read
the same empty times again later.

What this file pins:

- the run is then read from PID 1's own journal lines: one invocation whose
  "Starting" is no older than the recovery point and whose "Deactivated
  successfully" follows. "Finished" proves nothing: systemd 255 gives the
  same message ID to a unit it skipped, for which `systemctl start` exits 0;
- an older run, a skipped one, one still going and one the journal can't show
  still fail, each saying which, and leave no record;
- the run's own log is read by the invocation those lines name, so no older
  run's lines are shown (CR 2803);
- the record's `ran` line carries the run to the bulk, which takes it only
  where systemd holds no times, and not where the journal's newest run failed.

The journal lines are systemd 255's own (Ubuntu 24.04, measured 2026-12-24),
cut to the fields the script asks for.
"""

import json

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import (
    BOTH,
    DATASTORE,
    _changed,
    _recovery,
)
from tests.structural.test_patching_hosts_recovery import (
    INVOCATION,
    TUE_1530,
    Host,
    _logged,
    _postgres,
    _reads,
    _ready,
)

OTHER = "f" * 32
STARTING = "7d4958e842da4a758f6c1cdc7b36dcc5"
DEACTIVATED = "7ad2d189f7e94e70a38c781354912448"
FINISHED = "39f53479d3a045ac8e11786248231fbf"
SKIPPED = "0e4284a0caca4bfc81c0bb6786972673"
FAILED = "d9b373ed55a64feb8242e02dbe79a49c"
EMPTY = (
    "LoadState=loaded\nResult=success\nExecMainStartTimestamp=\n"
    "ExecMainExitTimestamp=\nInvocationID=\n"
)
UNIT = "app-backup.service"


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


@pytest.fixture
def host(tmp_path) -> Host:
    return _postgres(_ready(Host(tmp_path)))


def _line(mid: str, at: int, inv: str = INVOCATION, **fields: str) -> str:
    """One of PID 1's lines about the unit, AT seconds after the clock."""
    return (
        json.dumps(
            {
                "__SEQNUM": "4388",
                "__REALTIME_TIMESTAMP": str((TUE_1530 + at) * 10**6 + 871574),
                "MESSAGE_ID": mid,
                "INVOCATION_ID": inv,
                **fields,
            },
            separators=(",", ":"),
        )
        + "\n"
    )


def _run(start: int, end: int, inv: str = INVOCATION) -> str:
    """A run that worked, newest first, as journalctl -r prints it."""
    return (
        _line(FINISHED, end, inv)
        + _line(DEACTIVATED, end, inv)
        + _line(STARTING, start, inv)
    )


OLDER = _run(-86400, -86000, OTHER)


def _unkept(host: Host, journal: str, rc: int = 0) -> Host:
    """The regime, whose unit systemd unloads as its run ends: JOURNAL is
    what PID 1 logged about it by then, newest first."""
    _logged(host, ["uploaded gs://bucket/app-1"])
    state = host.state / "backup"
    empty = host.state / "empty"
    empty.write_text(EMPTY)
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if c[0] != f"start -- {UNIT}"
    ]
    host.on(
        "systemctl", f"start -- {UNIT}", script=f'cat "{empty}" > "{state}"; exit 0'
    )
    host.on(
        "journalctl",
        f"*--output-fields=MESSAGE_ID,INVOCATION_ID UNIT={UNIT}*",
        journal,
        rc=rc,
        stderr="Failed to open journal: Permission denied\n" if rc else "",
    )
    return host


def _iso(at: int) -> str:
    import datetime

    t = datetime.datetime.fromtimestamp(TUE_1530 + at, datetime.UTC)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_run_systemd_kept_nothing_of_is_read_from_pid_1s_lines(host):
    _unkept(host, _run(5, 65) + OLDER)
    out = host.recover()
    [b] = out["backup"]
    assert (b["ok"], b["run_from"]) == (True, "journal")
    assert (b["started"], b["finished"]) == (_iso(5), _iso(65))
    # Its own log, by the invocation those lines name.
    assert b["journal"]["invocation"] == INVOCATION
    assert b["journal"]["lines"] == ["uploaded gs://bucket/app-1"]
    rec = host.record("recovery-point")
    assert f"backup {UNIT} postgresql@16-main.service\n" in rec
    assert f"ran {UNIT} {TUE_1530 + 5} {TUE_1530 + 65} {INVOCATION}\n" in rec
    assert not host.calls("pg_dump")


def test_only_pid_1s_lines_are_read_and_the_journal_is_synced_first(host):
    # A service may log any MESSAGE_ID it likes, never as _PID=1.
    _unkept(host, _run(5, 65))
    host.recover()
    calls = [a for _, a, _ in host.calls("journalctl")]
    [q] = [a for a in calls if "MESSAGE_ID,INVOCATION_ID" in a]
    assert "_PID=1" in q.split() and f"UNIT={UNIT}" in q.split()
    assert "--sync" in calls[: calls.index(q)]


def test_a_run_systemd_still_holds_is_read_from_systemd(host):
    _logged(host, ["uploaded gs://bucket/app-1"])
    out = host.recover()
    assert out["backup"][0]["run_from"] == "systemd"
    assert not [a for _, a, _ in host.calls("journalctl") if "INVOCATION_ID UNIT" in a]
    rec = host.record("recovery-point")
    assert f"ran {UNIT} {TUE_1530 + 5} {TUE_1530 + 65} {INVOCATION}\n" in rec


@pytest.mark.parametrize(
    "journal, rc, why",
    [
        # Only yesterday's run: this start ran nothing.
        (OLDER, 0, "didn't start a run now: its last run started"),
        ("", 0, "the journal holds no run of it"),
        ("", 1, "its journal couldn't be read (Failed to open journal"),
        # ExecCondition= false: systemd logs "Starting" and the "Finished"
        # message ID, and systemctl start exits 0.
        (
            _line(FINISHED, 5)
            + _line(SKIPPED, 5, UNIT_RESULT="exec-condition")
            + _line(STARTING, 5)
            + OLDER,
            0,
            "skipped",
        ),
        # A [Unit] condition unmet: "Finished", with an empty invocation.
        (_line(FINISHED, 5, "") + OLDER, 0, "skipped"),
        # A run already going when it was started is joined, not started.
        (_run(-60, 65), 0, "didn't start a run now: its last run started"),
        (_line(STARTING, 5) + OLDER, 0, "hasn't finished the run it started"),
        # Another run's end isn't this one's.
        (
            _line(DEACTIVATED, 6, OTHER) + _line(STARTING, 5),
            0,
            "hasn't finished the run it started",
        ),
    ],
    ids=[
        "older",
        "none",
        "unread",
        "exec-condition",
        "unit-condition",
        "joined",
        "unfinished",
        "another-end",
    ],
)
def test_what_isnt_a_whole_run_now_still_fails(host, journal, rc, why):
    _unkept(host, journal, rc)
    out = host.recover(rc=1)
    [b] = out["backup"]
    assert b["ok"] is False
    [said] = [w for w in out["verdict"]["why"] if UNIT in w]
    assert why in said, said
    assert "started never" not in said
    assert b["finished"] is None or "last run started" in why
    # A unit that hides PID 1's lines reads the same as one that didn't run.
    assert ("LogLevelMax=" in said) == ("last run started" in why)
    if why == "skipped":
        assert b["started"] is None
    assert not (host.run_dir / "recovery-point").exists()


@pytest.mark.parametrize("journal", [OLDER, _line(FINISHED, 5, "") + OLDER, ""])
def test_no_older_runs_lines_are_shown_as_this_runs(host, journal):
    _unkept(host, journal)
    out = host.recover(rc=1)
    j = out["backup"][0]["journal"]
    assert j["lines"] == [] and j["invocation"] is None
    assert not _reads(host)


# --- the bulk's reading of the same run ---------------------------------------------

BEGAN = TUE_1530 - 3600
RAN = f"ran {UNIT} {BEGAN + 5} {BEGAN + 65} {INVOCATION}"
OBJECT = ("--offnode-object", "gs://bucket/app-1")


def _bulk(host: Host, *lines: str, journal: str = "", rc: int = 0, **show: str) -> Host:
    host.knob(DATASTORE + "backup app-backup.timer postgresql@16-main:app,audit\n")
    _recovery(host, "backup app-backup " + BOTH, *lines, began=BEGAN)
    host.show(
        UNIT,
        **{
            "Result": "success",
            "ExecMainStartTimestamp": "",
            "ExecMainExitTimestamp": "",
            **show,
        },
    )
    host.on("journalctl", f"*UNIT={UNIT}*", journal, rc=rc)
    return host


@pytest.mark.parametrize(
    "journal, rc",
    [(_line(DEACTIVATED, -3500), 0), ("", 0), ("", 1)],
    ids=["worked", "volatile", "unread"],
)
def test_the_bulk_takes_the_recorded_run_where_systemd_holds_none(host, journal, rc):
    _bulk(host, RAN, journal=journal, rc=rc)
    out = host.run(*OBJECT)
    [b] = out["gate"]["recovery_point"]["backups"]
    assert (b["ok"], b["run_from"]) == (True, "record")
    assert b["started"] == _iso(-3595)


def test_the_bulk_refuses_where_a_later_run_failed(host):
    # Failed after the recovery point, and a boot reset systemd's state.
    _bulk(
        host,
        RAN,
        journal=_line(FAILED, -60, OTHER, UNIT_RESULT="exit-code")
        + _line(DEACTIVATED, -3500),
    )
    out = host.run(*OBJECT, rc=3)
    assert any(
        "newest run in the journal ended in exit-code" in r for r in out["refused"]
    )
    assert _changed(host) == []


@pytest.mark.parametrize(
    "lines, refused",
    [
        # A record from before the line was written.
        ([], "the recovery point records none"),
        ([RAN, RAN], "line 4 isn't one apply.sh reads"),
        ([f"ran other.service {BEGAN + 5} {BEGAN + 65}"], "line 3 isn't one"),
        ([f"ran {UNIT} {BEGAN + 5}"], "line 3 isn't one"),
        ([f"ran {UNIT} soon {BEGAN + 65}"], "line 3 isn't one"),
        ([f"ran {UNIT} {BEGAN + 5} {BEGAN + 65} nope"], "line 3 isn't one"),
        (
            [f"ran {UNIT} {BEGAN - 5} {BEGAN + 65}"],
            "hasn't started since the recovery point began",
        ),
        ([f"ran {UNIT} {BEGAN + 5} {BEGAN + 4}"], "hasn't finished the run"),
    ],
)
def test_a_record_without_a_whole_run_is_refused(host, lines, refused):
    _bulk(host, *lines)
    out = host.run(*OBJECT, rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert _changed(host) == []


def test_systemds_own_times_outrank_the_record(host):
    # The unit ran again and failed: systemd keeps a failed unit's state.
    _bulk(
        host,
        RAN,
        Result="exit-code",
        ExecMainStartTimestamp=f"@{BEGAN + 600}",
        ExecMainExitTimestamp=f"@{BEGAN + 660}",
    )
    out = host.run(*OBJECT, rc=3)
    assert any("ended in exit-code, not success" in r for r in out["refused"])
    [b] = out["gate"]["recovery_point"]["backups"]
    assert b["run_from"] == "systemd"


def test_the_bulk_takes_the_record_the_script_wrote(host):
    _unkept(host, _run(5, 65))
    host.recover()
    out = host.run(*OBJECT)
    [b] = out["gate"]["recovery_point"]["backups"]
    assert (b["ok"], b["run_from"]) == (True, "record")
