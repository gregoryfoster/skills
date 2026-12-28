"""patching-hosts: the recovery point holds for work in flight (#900).

`apply.sh` and `reboot-chain.sh` read the knob's `inflight` lines right
before they act. `recovery-point.sh` didn't, and didn't say so: on co-index,
2026-12-26, a client began indexing between the approval and the step, and
only a wait written by hand held it.

What this file pins:

- work in flight refuses the recovery point, with nothing written, dumped,
  counted, saved or started, whichever way the data would leave;
- it's read once, last in the gate, so its reading is the freshest that can
  still refuse, and never after the backup unit starts: several hosts'
  `inflight` lines count that unit itself, which would read as busy;
- without `--approve` the reading shows under `gate.inflight`, as the rest
  of the gate does;
- root with no invoking user has nobody to run an `inflight` line as, so it
  refuses, as the bulk after it would, under a plan or a standing line too.
  A knob with only `health` or `recovery` lines doesn't refuse it: this
  script runs neither;
- a public record of a backup run: both the log's heading and NEXT say to
  keep the log out of it, after a run that failed too. An upload error can
  hold a bucket's name with no gs:// in front (CannObserv/index#93), and
  redaction is by a secret's name only.
"""

import pytest

from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.test_patching_hosts_backup_counts import UNIT, _line
from tests.structural.test_patching_hosts_offnode import NAME, PATTERN
from tests.structural.test_patching_hosts_recovery import (
    KNOB,
    PG,
    Host,
    _logged,
    _postgres,
    _qdrant,
    _ready,
    _redis,
    _regime,
)

INFLIGHT = "inflight queue-depth\n"
BACKUP = "backup app-backup.timer postgresql@16-main\n"


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


@pytest.fixture
def host(tmp_path) -> Host:
    return _postgres(_ready(Host(tmp_path)))


def _depth(host: Host, stdout: str = "0\n", rc: int = 0) -> Host:
    host.on("timeout", "*queue-depth", stdout, rc=rc)
    return host


def _asked(host: Host) -> list[str]:
    """Each inflight read, and each call that takes the data or starts what
    does, in order."""
    said = []
    for name, args, _ in host.calls():
        if name == "timeout" and args.endswith("queue-depth"):
            said.append("inflight")
        elif name == "pg_dump" or (name == "redis-cli" and args.endswith(" BGSAVE")):
            said.append(name)
        elif name == "curl" and ("/points/count" in args or "/snapshots" in args):
            said.append(name)
        elif name == "systemctl" and args.startswith("start "):
            said.append(args)
    return said


# --- the gate ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer, said",
    [
        ({"stdout": "3\n"}, 'printed "3", not 0'),
        ({"stdout": "0\n3\n"}, 'printed "0 3", not 0'),
        ({"stdout": "", "rc": 124}, "timed out after 60 s"),
        ({"stdout": "0\n", "rc": 1}, "exited 1, so whether work is in flight"),
    ],
)
def test_work_in_flight_refuses_and_writes_nothing(host, answer, said):
    host.knob(PG + INFLIGHT)
    _depth(host, **answer)
    out = host.recover(rc=3)
    assert any(said in r for r in out["refused"]), out["refused"]
    assert out["gate"]["inflight"][0]["ok"] is False
    assert _asked(host) == ["inflight"]
    assert not host.run_dir.exists()


def test_with_nothing_in_flight_its_read_once_then_the_dump_is_taken(host):
    host.knob(PG + INFLIGHT)
    _depth(host)
    out = host.recover()
    assert out["verdict"]["ok"] is True
    [row] = out["gate"]["inflight"]
    assert (row["command"], row["printed"], row["ok"]) == ("queue-depth", "0", True)
    assert _asked(host) == ["inflight", "pg_dump"]


def test_a_backup_unit_isnt_started_on_work_in_flight(host):
    _regime(host)
    host.knob(PG + BACKUP + INFLIGHT)
    _depth(host, "1\n")
    out = host.recover(rc=3)
    assert out["backup"] is None
    assert _asked(host) == ["inflight"]


def test_its_never_read_once_the_backup_unit_has_started(host):
    # status, archiver and usa-wa count their own backup unit as in flight.
    _regime(host)
    host.knob(PG + BACKUP + INFLIGHT)
    _depth(host)
    assert host.recover()["backup"][0]["ok"] is True
    assert _asked(host) == ["inflight", "start -- app-backup.service"]


def test_a_covered_qdrant_and_redis_wait_for_it_too(tmp_path):
    h = _redis(_qdrant(_ready(Host(tmp_path))))
    _logged(h, ["done"])
    h.knob(
        KNOB
        + "datastore redis redis-server\n"
        + _line(h)
        + f"backup app-backup.timer redis-server {UNIT}\n"
        + INFLIGHT
    )
    _depth(h, "201\n")
    h.recover(rc=3)
    assert _asked(h) == ["inflight"]


def test_its_the_last_thing_the_gate_reads(host):
    # A database's size, a storage's du or a Qdrant's API can take a while:
    # work that starts meanwhile is seen.
    host.knob(PG + INFLIGHT)
    _depth(host, "1\n")
    host.recover(rc=3)
    names = [
        "inflight" if n == "timeout" and a.endswith("queue-depth") else n
        for n, a, _ in host.calls()
    ]
    assert "psql" in names and "df" in names
    assert not {"psql", "df", "pg_lsclusters", "systemctl"} & set(
        names[names.index("inflight") :]
    )


@pytest.mark.parametrize("printed, ok", [("0\n", True), ("7\n", False)])
def test_without_approve_the_reading_still_shows(host, printed, ok):
    host.knob(PG + INFLIGHT)
    _depth(host, printed)
    out = host.recover(approve=False, rc=3)
    assert out["gate"]["inflight"][0]["ok"] is ok
    assert any("no --approve" in r for r in out["refused"])
    assert len(out["refused"]) == (1 if ok else 2)


def test_a_knob_with_no_inflight_line_reads_none(host):
    out = host.recover()
    assert out["gate"]["inflight"] == []


# --- who it runs as ----------------------------------------------------------------


def _as_root(host: Host, *args: str, rc: int) -> dict:
    run = host.execute
    host.execute = lambda cmd, rc=0: run(cmd, rc, {"STUB_USER": "root"})
    return host.recover(*args, rc=rc)


def test_root_with_no_invoking_user_refuses_an_inflight_line(host):
    host.knob(PG + INFLIGHT)
    _depth(host)
    out = _as_root(host, rc=3)
    [why] = out["refused"]
    assert "never run as root" in why
    assert "recovery-point.sh through sudo from your own account" in why
    assert out["gate"]["inflight"] is None
    assert _asked(host) == []


def test_a_standing_line_run_as_root_refuses_it_too(host):
    host.knob(PG + INFLIGHT + "standing security 2026-12-31 weekly security\n")
    _depth(host)
    out = _as_root(host, "--standing", rc=3)
    [why] = out["refused"]
    assert "never run as root" in why


def test_a_health_or_recovery_line_alone_doesnt_refuse_root(host):
    # KNOB has a health line, which only the bulk runs.
    host.knob(PG + "recovery app-check\n")
    assert "health " in PG
    assert _as_root(host, rc=0)["verdict"]["ok"] is True


# --- a public record of a backup run -----------------------------------------------


@pytest.mark.parametrize("pattern", ["", f" object={PATTERN}"])
def test_next_says_what_a_public_record_takes(host, pattern):
    _logged(host, [f"uploaded {NAME} (12 MB)"])
    host.knob(PG + BACKUP.rstrip("\n") + pattern + "\n")
    out = host.recover()
    first = out["next"][0]
    assert "In a public record, put only the counts and backup[0].object" in first
    assert "where its name holds no bucket" in first
    assert "keep it out of a public record" in host.result.stderr


def test_a_failed_runs_log_is_kept_out_of_a_public_record_too(host):
    _logged(host, ["upload failed: 404 POST /upload/b/private-bucket/o"])
    start = "start -- app-backup.service"
    host.cases["systemctl"] = [
        (*c[:4], c[4].replace("Result=success", "Result=exit-code"))
        if c[0] == start
        else c
        for c in host.cases["systemctl"]
    ]
    out = host.recover(rc=1)
    assert "private-bucket" in out["backup"][0]["journal"]["lines"][0]
    first = out["next"][0]
    assert first.startswith("Nothing was recorded")
    assert "Keep backup[].journal out of a public record" in first


def test_a_failure_with_no_backup_run_says_nothing_of_a_log(host):
    host.cases["pg_restore"].clear()
    out = host.recover(rc=1)
    assert "journal" not in out["next"][0]


# --- the docs ----------------------------------------------------------------------


def test_help_and_the_docs_say_the_recovery_point_is_gated():
    refs = SKILL / "references"
    script = (SKILL / "scripts" / "recovery-point.sh").read_text()
    usage = " ".join(script.split("USAGE", 2)[1].split())
    assert "when an inflight command prints anything but 0, or exits non-zero" in usage
    assert "recovery-point.sh" in (refs / "run.md").read_text().split("## 1. ")[0]
    [row] = [
        line
        for line in (refs / "knob.md").read_text().splitlines()
        if line.startswith("| `inflight ")
    ]
    assert "before the recovery point" in row
    s2 = (refs / "run.md").read_text().split("## 2. ")[1].split("\n## 3. ")[0]
    assert "a public record takes only the counts and `backup[].object`" in s2
