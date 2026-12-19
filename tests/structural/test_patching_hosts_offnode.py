"""patching-hosts: the object a backup unit wrote off the node, named from its
run's own log, and a plan that approves that (#785).

`apply.sh --offnode-object NAME` was typed after the owner confirmed the
object existed. An executor runs the bulk with no owner present, so it can't
type that confirmation. Two layers fix it:

- **the name:** a knob `backup` line may carry `object=<ERE>`, with one
  capture group. `recovery-point.sh` matches it against every redacted line
  it read from the run's own log, not only the 20 it keeps. One distinct
  name is `backup[].object`, and an `object <unit> <name>` line in the
  record the bulk reads. Anything else is null, with the reason in
  `backup[].object_not_found`, and no line;
- **the approval:** a plan section's `offnode backup-log`, at most once.
  Under `--approve --plan` with it, the bulk takes each backup unit's
  recorded name, refuses a unit with none, and refuses a typed name that
  isn't one of them. A plan without it refuses the bulk on a host whose
  recovery point recorded a backup unit, since no owner typed the name.
  A session keeps the typed path, and so does `--standing` unless its
  line says offnode-log (#627, test_patching_hosts_unattended.py).

`gate.recovery_point.offnode` says how the names were given (`plan`,
`standing`, `typed`, or null with no backup unit), and `gate.plan.offnode` what the plan
states (`backup-log` or null).
"""

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import (
    BOTH,
    DATASTORE,
    TUE_1530,
    _changed,
    _recovery,
)
from tests.structural.test_patching_hosts_apply import Host as ApplyHost
from tests.structural.test_patching_hosts_apply import _ready as _apply_ready
from tests.structural.test_patching_hosts_knob import _read
from tests.structural.test_patching_hosts_plan import HEAD, _plan, _section, _summary
from tests.structural.test_patching_hosts_recovery import PG, _logged, _postgres
from tests.structural.test_patching_hosts_recovery import Host as RecoveryHost
from tests.structural.test_patching_hosts_recovery import _ready as _recovery_ready


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


PATTERN = r"(gs://[^[:space:]]+\.dump)"
NAME = "gs://bucket/app-20260929.dump"
OFFNODE = "offnode backup-log\n"


# --- the knob ----------------------------------------------------------------------


def test_a_backup_lines_object_pattern_is_read_beside_what_it_covers(tmp_path):
    # Its colon would fail a cover token's shape: it's taken off first.
    out = _read(
        tmp_path,
        "posture scheduled\n"
        "datastore postgres postgresql@16-main app\n"
        f"backup app-backup.timer postgresql@16-main object={PATTERN}\n",
    )
    assert out["findings"] == [], out["findings"]
    assert out["backup"] == [
        {
            "unit": "app-backup.timer",
            "datastores": ["postgresql@16-main"],
            "object": PATTERN,
            "line": 3,
        }
    ]


def test_a_backup_line_without_one_has_a_null_object(tmp_path):
    out = _read(
        tmp_path,
        "posture scheduled\n"
        "datastore postgres postgresql@16-main app\n"
        "backup app-backup.timer postgresql@16-main\n",
    )
    assert out["backup"][0]["object"] is None


@pytest.mark.parametrize(
    "tokens",
    [
        "postgresql@16-main object=",
        "postgresql@16-main object=(gs://[a-z",
        "postgresql@16-main object=gs://bucket",
        "postgresql@16-main object=(gs)://(bucket)",
        "postgresql@16-main object=(a) object=(b)",
        # CR 4668: wrapped in a group these compile; alone they don't.
        "postgresql@16-main object=)(",
        "postgresql@16-main object=a)|(b",
        # A pattern is no datastore: a line still needs one.
        f"object={PATTERN}",
    ],
    ids=[
        "empty",
        "doesnt-compile",
        "no-group",
        "two-groups",
        "twice",
        "unbalanced",
        "unbalanced-alternation",
        "no-cover",
    ],
)
def test_an_object_pattern_that_cant_name_one_object_is_malformed(tmp_path, tokens):
    out = _read(
        tmp_path,
        "posture scheduled\n"
        "datastore postgres postgresql@16-main app\n"
        f"backup app-backup.timer {tokens}\n",
    )
    assert out["report_only"] is True
    assert any(f["line"] == 3 and f["kind"] == "malformed" for f in out["findings"]), (
        out["findings"]
    )


# --- the recovery point ------------------------------------------------------------


@pytest.fixture
def recovery(tmp_path) -> RecoveryHost:
    return _postgres(_recovery_ready(RecoveryHost(tmp_path)))


def _named(host: RecoveryHost, messages, pattern: str | None = PATTERN, **kw):
    _logged(host, messages, **kw)
    obj = f" object={pattern}" if pattern else ""
    host.knob(PG + f"backup app-backup.timer postgresql@16-main{obj}\n")
    return host


def test_the_recovery_point_names_the_object_from_the_runs_log(recovery):
    _named(recovery, ["starting dump", f"uploaded {NAME} (12 MB)"])
    out = recovery.recover()
    [b] = out["backup"]
    assert b["ok"] is True
    assert (b["object"], b["object_not_found"]) == (NAME, None)
    rec = recovery.record("recovery-point")
    assert f"object app-backup.service {NAME}\n" in rec
    assert rec.index("backup app-backup.service ") < rec.index("object ")
    # The owner reads the name in the next step, still to confirm it.
    first = out["next"][0]
    assert NAME in first and "offnode backup-log" in first


def test_it_reads_past_the_20_entries_it_keeps(recovery):
    # A chatty unit logs its object early: every scanned line is matched.
    msgs = ["starting", f"uploading to {NAME}"] + [f"chunk {i}" for i in range(30)]
    _named(recovery, msgs)
    b = recovery.recover()["backup"][0]
    assert b["journal"]["more"] is True
    assert not any(NAME in line for line in b["journal"]["lines"])
    assert b["object"] == NAME


def test_the_same_name_twice_is_one_object(recovery):
    _named(recovery, [f"uploading {NAME}", f"uploaded {NAME}"])
    assert recovery.recover()["backup"][0]["object"] == NAME


@pytest.mark.parametrize(
    "messages, pattern, rc, why",
    [
        (["uploaded nothing"], PATTERN, 0, "matched no line"),
        (
            [f"uploaded {NAME}", "uploaded gs://bucket/app-2.dump"],
            PATTERN,
            0,
            "matched 2 different names",
        ),
        ([f"uploaded {NAME}"], None, 0, "declares no object= pattern"),
        ([f"uploaded {NAME}"], PATTERN, 1, "the journal couldn't be read"),
    ],
    ids=["no-match", "two-names", "no-pattern", "log-unread"],
)
def test_without_one_name_the_object_is_null_and_says_why(
    recovery, messages, pattern, rc, why
):
    _named(recovery, messages, pattern, rc=rc)
    out = recovery.recover()
    [b] = out["backup"]
    # The run still stands: the name is a convenience, not the gate.
    assert b["ok"] is True
    assert b["object"] is None and why in b["object_not_found"]
    assert "\nobject " not in "\n" + recovery.record("recovery-point")


@pytest.mark.parametrize(
    "line, pattern",
    [
        (
            "+ export AWS_SECRET_ACCESS_KEY=abc123SECRET",
            "AWS_SECRET_ACCESS_KEY=([^[:space:]]+)",
        ),
        # CR 4666: a name redaction mangled isn't the object's either.
        (
            "uploaded https://s3.example/b/o.dump?X-Amz-Signature=abc123SECRET&x=1",
            "uploaded[[:space:]]+(https://[^[:space:]]+)",
        ),
    ],
    ids=["the-secret-itself", "a-signed-url"],
)
def test_a_name_redaction_touched_is_no_name(recovery, line, pattern):
    _named(recovery, [line], pattern=pattern)
    out = recovery.recover()
    assert "abc123SECRET" not in recovery.result.stdout
    rec = recovery.record("recovery-point")
    assert "abc123SECRET" not in rec
    [b] = out["backup"]
    assert b["object"] is None and "redacted" in b["object_not_found"]
    assert "\nobject " not in "\n" + rec


def test_a_log_longer_than_the_scan_names_no_object(recovery):
    # CR 4667: an earlier line, past the 200 read, could name another.
    _named(recovery, [f"chunk {i}" for i in range(210)] + [f"uploaded {NAME}"])
    b = recovery.recover()["backup"][0]
    assert b["object"] is None
    assert "longer than the 200 entries read" in b["object_not_found"]


def test_the_scan_is_200_entries(recovery):
    # CR 4669: the 201st entry read only says there are more.
    _named(recovery, [f"uploaded {NAME}"] + [f"chunk {i}" for i in range(200)])
    b = recovery.recover()["backup"][0]
    assert b["object"] is None


# --- the bulk ----------------------------------------------------------------------


@pytest.fixture
def bulk(tmp_path) -> ApplyHost:
    """A bulk under a plan, on a host whose backup unit covered its
    datastore and ran since the recovery point began."""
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


def _record(host: ApplyHost, *extra: str) -> None:
    _recovery(host, "backup app-backup " + BOTH, *extra)


def test_a_plan_with_offnode_takes_the_recorded_name(bulk):
    _record(bulk, f"object app-backup.service {NAME}")
    out = bulk.run("--plan", str(_plan(bulk, HEAD + _section() + OFFNODE)))
    assert out["refused"] == []
    rp = out["gate"]["recovery_point"]
    assert (rp["objects"], rp["offnode"]) == ([NAME], "plan")
    assert out["gate"]["plan"]["offnode"] == "backup-log"


def test_under_it_a_typed_name_must_be_the_recorded_one(bulk):
    _record(bulk, f"object app-backup.service {NAME}")
    p = str(_plan(bulk, HEAD + _section() + OFFNODE))
    out = bulk.run("--plan", p, "--offnode-object", "gs://bucket/other.dump", rc=3)
    assert any(
        "--offnode-object gs://bucket/other.dump isn't the name" in r
        for r in out["refused"]
    ), out["refused"]
    assert _changed(bulk) == []
    out = bulk.run("--plan", p, "--offnode-object", NAME)
    assert out["refused"] == []


def test_under_it_a_unit_with_no_recorded_name_is_refused(bulk):
    _record(bulk)
    p = str(_plan(bulk, HEAD + _section() + OFFNODE))
    out = bulk.run("--plan", p, "--offnode-object", NAME, rc=3)
    [r] = [r for r in out["refused"] if "recorded no object name" in r]
    assert r.startswith("backup unit app-backup.service's ")
    assert "object=" in r


def test_a_plan_without_offnode_refuses_a_bulk_with_a_backup_unit(bulk):
    # Even with a typed name: no owner is present under a plan to type it.
    _record(bulk, f"object app-backup.service {NAME}")
    p = str(_plan(bulk, HEAD + _section()))
    out = bulk.run("--plan", p, "--offnode-object", NAME, rc=3)
    assert any(
        "doesn't approve naming the object" in r and "offnode backup-log" in r
        for r in out["refused"]
    ), out["refused"]
    assert out["gate"]["plan"]["offnode"] is None
    # CR 4673: no name was given at all.
    assert out["gate"]["recovery_point"]["offnode"] is None
    assert _changed(bulk) == []


def test_an_older_shaped_plan_on_a_host_with_no_backup_unit_is_unchanged(bulk):
    bulk.knob(DATASTORE.replace(" audit\n", "\n"))
    sha = "a" * 64
    _recovery(
        bulk, f"dump postgres postgresql@16-main app {sha} /var/backups/app-1.dump"
    )
    out = bulk.run(
        "--plan", str(_plan(bulk, HEAD + _section())), "--offnode-sha256", sha
    )
    assert out["refused"] == []
    assert out["gate"]["recovery_point"]["offnode"] is None


def test_a_session_keeps_the_typed_path(bulk):
    # The recorded name changes nothing for a session: it types one a unit.
    _record(bulk, f"object app-backup.service {NAME}")
    out = bulk.run("--offnode-object", "gs://bucket/typed.dump")
    assert out["refused"] == []
    rp = out["gate"]["recovery_point"]
    assert (rp["objects"], rp["offnode"]) == (["gs://bucket/typed.dump"], "typed")
    out = bulk.run(rc=3)
    assert any("--offnode-object names were given" in r for r in out["refused"])


@pytest.mark.parametrize(
    "line",
    [
        f"object apt-daily.service {NAME}",
        f"object app-backup.service {NAME} extra",
        "object app-backup.service",
    ],
    ids=["unit-not-recorded", "extra-word", "no-name"],
)
def test_an_object_line_the_bulk_cant_place_is_refused(bulk, line):
    _record(bulk, line)
    out = bulk.run("--offnode-object", NAME, rc=3)
    assert any("line 3 isn't one apply.sh reads" in r for r in out["refused"]), out[
        "refused"
    ]


def test_two_object_lines_for_one_unit_are_refused(bulk):
    _record(
        bulk,
        f"object app-backup.service {NAME}",
        "object app-backup.service gs://bucket/app-2.dump",
    )
    out = bulk.run("--offnode-object", NAME, rc=3)
    assert any("line 4 isn't one apply.sh reads" in r for r in out["refused"])


# --- the plan ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, why",
    [
        (HEAD + _section() + OFFNODE + OFFNODE, "names its offnode twice"),
        (HEAD + _section() + "offnode typed\n", "offnode takes backup-log"),
        (HEAD + OFFNODE + _section(), "offnode belongs in a [host <name>] section"),
        (HEAD + _section() + "colour blue\n", "reboot, envelope, offnode, package"),
    ],
    ids=["twice", "bad-value", "outside-a-section", "listed"],
)
def test_a_malformed_offnode_line_makes_the_plan_malformed(bulk, text, why):
    _record(bulk, f"object app-backup.service {NAME}")
    out = bulk.run("--plan", str(_plan(bulk, text)), rc=3)
    [r] = [r for r in out["refused"] if r.startswith("the plan is malformed")]
    assert why in r


def test_another_hosts_offnode_line_isnt_this_ones(bulk):
    _record(bulk, f"object app-backup.service {NAME}")
    text = HEAD + _section() + _section(host="web-2") + OFFNODE
    out = bulk.run("--plan", str(_plan(bulk, text)), rc=3)
    assert out["gate"]["plan"]["offnode"] is None
    assert any("doesn't approve naming the object" in r for r in out["refused"])


# --- end to end --------------------------------------------------------------------


def test_an_executor_runs_the_recovery_point_and_the_bulk_with_no_typed_name(
    recovery,
):
    _named(recovery, [f"uploaded {NAME} (12 MB)"])
    p = str(_plan(recovery, HEAD + _section() + OFFNODE))
    out = recovery.recover("--plan", p)
    assert out["backup"][0]["object"] == NAME
    assert out["gate"]["plan"]["offnode"] == "backup-log"
    recovery.on(
        "dpkg",
        "--compare-versions *",
        script=(
            'a=$2 b=$4; [ "$a" != "$b" ] && '
            '[ "$(printf "%s\\n%s\\n" "$a" "$b" | sort -V | tail -n 1)" = "$a" ]; '
            "exit $?"
        ),
    )
    _summary(recovery)
    out = recovery.run("--plan", p)
    assert out["refused"] == [], out["refused"]
    rp = out["gate"]["recovery_point"]
    assert (rp["objects"], rp["offnode"]) == ([NAME], "plan")
