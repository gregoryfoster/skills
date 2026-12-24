"""patching-hosts: the point counts of a Qdrant a backup unit covers (#848).

`recovery-point.sh` counted a Qdrant's collections only when it dumped it
(#367). Under a `backup` line it started the unit and recorded no counts, so
both readers of them, `apply.sh`'s held step and `probe.sh --post-boot`,
left the check after a restart to be done by hand: adopting an off-node
backup, which the skill prefers, weakened it.

What this file pins:

- a covered Qdrant is counted before its backup unit starts, into the same
  0600 file and the same `counts qdrant` line a dump's go in, with no Docker
  call and no snapshot; `backup[].counted_first` says so;
- the order for a unit covering several stores: every Qdrant counted, every
  Redis saved, then one start. A Qdrant two units cover is counted once;
- a count that can't be read, or a file that can't be written, starts no
  unit and leaves no record;
- the gate refuses, before anything is written, where a covered Qdrant's
  key file or API can't be read, as it does for a dump;
- the bulk takes the record, typed and under a plan, and both readers fail
  on a collection gone or emptied, from a record the script itself wrote.
"""

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_offnode import OFFNODE
from tests.structural.test_patching_hosts_plan import HEAD, _plan, _section, _summary
from tests.structural.test_patching_hosts_probe_components import Host as ProbeHost
from tests.structural.test_patching_hosts_recovery import (
    KNOB,
    QURL,
    STAMP,
    TUE_1530,
    Host,
    _first,
    _logged,
    _qdrant,
    _ready,
    _redis,
    _starts,
)

UNIT = "qdrant.service"
QURL2 = "https://second.example.ts.net:6333"
OBJECT = "2026-12-27T063000Z.snapshot"
PATTERN = r"uploaded:[[:space:]]gs://[^/]+/([^[:space:]]+\.snapshot)"
RUN = "var/backups/patching-hosts-20260929T153000Z"


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


def _line(host: Host) -> str:
    return f"datastore qdrant {UNIT} qdrant {QURL} {host.tmp / 'qdrant.key'}\n"


@pytest.fixture
def host(tmp_path) -> Host:
    """A Qdrant that app-backup.service covers, whose run logs its object."""
    h = _qdrant(_ready(Host(tmp_path)))
    _logged(h, [f"backup uploaded: gs://bucket/{OBJECT}"])
    h.knob(KNOB + _line(h) + f"backup app-backup.timer {UNIT} object={PATTERN}\n")
    return h


def _counts(host: Host, unit: str = "qdrant") -> str:
    return f"{host.run_dir}/{unit}-counts-{STAMP}.txt"


def _asked(host: Host) -> list[str]:
    """What the run did, in order, each call by what it asked for."""
    said = []
    for name, args, _ in host.calls():
        if name == "curl" and args.endswith("/points/count"):
            said.append("count " + args.split(" ")[-1])
        elif name == "redis-cli" and args.endswith(" BGSAVE"):
            said.append("bgsave")
        elif name == "systemctl" and args.startswith("start "):
            said.append(args)
    return said


def _no_record(host: Host) -> bool:
    return not (host.run_dir / "recovery-point").exists()


# --- the counts --------------------------------------------------------------------


def test_a_covered_qdrant_is_counted_before_its_backup_starts(host):
    out = host.recover()
    [b] = out["backup"]
    assert b["ok"] is True
    assert b["counted_first"] == [
        {
            "datastore": f"qdrant {UNIT}",
            "counts": _counts(host),
            "collections": 2,
            "mode": "0600",
            "ok": True,
        }
    ]
    assert open(_counts(host)).read() == "a 10\nb 20\n"
    rec = host.record("recovery-point")
    assert f"counts qdrant {UNIT} {_counts(host)}\n" in rec
    assert f"backup app-backup.service {UNIT}\n" in rec
    assert "dump " not in rec
    assert _asked(host) == [
        f"count {QURL}/collections/a/points/count",
        f"count {QURL}/collections/b/points/count",
        "start -- app-backup.service",
    ]


def test_counting_it_takes_no_snapshot_and_asks_docker_nothing(host):
    out = host.recover()
    assert out["dumps"] is None
    assert host.calls("docker") == []
    assert not [a for _, a, _ in host.calls("curl") if "snapshots" in a]
    assert "api-key: s3cret-key" in (host.state / "headers").read_text()
    assert not [a for _, a, _ in host.calls() if "s3cret" in a]


def test_a_backup_that_covers_no_qdrant_says_nothing_of_counts(tmp_path):
    h = _redis(_ready(Host(tmp_path)))
    _logged(h, ["done"])
    h.knob(
        KNOB + "datastore redis redis-server\nbackup app-backup.timer redis-server\n"
    )
    assert "counted_first" not in h.recover()["backup"][0]


def test_a_unit_over_a_qdrant_and_a_redis_counts_then_saves_then_starts(tmp_path):
    h = _redis(_qdrant(_ready(Host(tmp_path))))
    _logged(h, ["done"])
    # The line names the Redis first: the order is the script's, not its.
    h.knob(
        KNOB
        + "datastore redis redis-server\n"
        + _line(h)
        + f"backup app-backup.timer redis-server {UNIT}\n"
    )
    [b] = h.recover()["backup"]
    assert (len(b["counted_first"]), len(b["saved_first"])) == (1, 1)
    assert _asked(h) == [
        f"count {QURL}/collections/a/points/count",
        f"count {QURL}/collections/b/points/count",
        "bgsave",
        "start -- app-backup.service",
    ]


def _second(host: Host) -> str:
    _first(
        host,
        "curl",
        f"* {QURL2}/collections",
        '{"result":{"collections":[{"name":"z"}]}}\n',
    )
    _first(
        host,
        "curl",
        f"* {QURL2}/collections/z/points/count",
        '{"result":{"count":7}}\n',
    )
    return f"datastore qdrant second.service second {QURL2} -\n"


def test_a_unit_over_two_qdrants_counts_both(host):
    line = _second(host)
    host.knob(
        KNOB + _line(host) + line + f"backup app-backup.timer {UNIT} second.service\n"
    )
    [b] = host.recover()["backup"]
    assert [c["collections"] for c in b["counted_first"]] == [2, 1]
    rec = host.record("recovery-point")
    assert f"counts qdrant {UNIT} {_counts(host)}\n" in rec
    assert f"counts qdrant second.service {_counts(host, 'second')}\n" in rec
    assert open(_counts(host, "second")).read() == "z 7\n"
    assert _asked(host)[-1] == "start -- app-backup.service"


def test_a_qdrant_two_units_cover_is_counted_once(host):
    state = host.state / "other"
    show = "LoadState=loaded\\nResult=success\\n"
    state.write_text(
        "LoadState=loaded\nResult=success\n"
        f"ExecMainStartTimestamp=@{TUE_1530 - 90}\n"
        f"ExecMainExitTimestamp=@{TUE_1530 - 80}\n"
    )
    _first(host, "systemctl", "show*-- other.service", script=f'cat "{state}"; exit 0')
    _first(
        host,
        "systemctl",
        "start -- other.service",
        script=(
            f'printf "{show}ExecMainStartTimestamp=@{TUE_1530 + 70}\\n'
            f'ExecMainExitTimestamp=@{TUE_1530 + 90}\\n" > "{state}"; exit 0'
        ),
    )
    host.knob(
        KNOB
        + _line(host)
        + f"backup app-backup.timer {UNIT}\nbackup other.service {UNIT}\n"
    )
    first, second = host.recover()["backup"]
    assert len(first["counted_first"]) == 1
    assert "counted_first" not in second
    assert host.record("recovery-point").count("counts qdrant ") == 1
    assert len([a for a in _asked(host) if a.startswith("count ")]) == 2


# --- what stops it -----------------------------------------------------------------


def test_a_count_that_cant_be_read_starts_no_backup(host):
    _first(host, "curl", f"* {QURL}/collections/b/points/count", "", rc=22)
    out = host.recover(rc=1)
    assert any(
        f"{UNIT}'s counts couldn't be taken: counting b's points failed (exit 22" in w
        for w in out["verdict"]["why"]
    ), out["verdict"]
    [b] = out["backup"]
    assert b["ok"] is False
    assert b["counted_first"][0]["ok"] is False
    # Where the files it did write are.
    assert "backup[].counted_first" in out["next"][0]
    assert _starts(host) == []
    assert _no_record(host)


def test_a_counts_file_that_cant_be_written_starts_no_backup(host):
    host.run_dir.mkdir(mode=0o700)
    (host.run_dir / f"qdrant-counts-{STAMP}.txt").mkdir()
    out = host.recover(rc=1)
    assert any("couldn't be written to" in w for w in out["verdict"]["why"]), out[
        "verdict"
    ]
    assert _starts(host) == []
    assert _no_record(host)


def test_a_failed_count_still_names_a_failed_save(tmp_path):
    # One attempt names every problem, as two failed saves already did.
    h = _redis(_qdrant(_ready(Host(tmp_path))))
    _logged(h, ["done"])
    h.knob(
        KNOB
        + "datastore redis redis-server\n"
        + _line(h)
        + f"backup app-backup.timer redis-server {UNIT}\n"
    )
    _first(h, "curl", f"* {QURL}/collections/b/points/count", "", rc=22)
    _first(h, "redis-cli", "* BGSAVE", "ERR no\n")
    why = h.recover(rc=1)["verdict"]["why"]
    assert any("counts couldn't be taken" in w for w in why), why
    assert any("Redis started no save" in w for w in why), why
    assert _starts(h) == []


@pytest.mark.parametrize("approve", [True, False], ids=["approved", "rehearsal"])
@pytest.mark.parametrize("broken", ["key", "api"])
def test_the_gate_refuses_a_covered_qdrant_it_cant_read(host, broken, approve):
    # As for a dump: before anything is written, so an earlier record stays.
    host.run_dir.mkdir(mode=0o700)
    (host.run_dir / "recovery-point").write_text("began 1\n")
    if broken == "key":
        (host.tmp / "qdrant.key").unlink()
        said = f"datastore qdrant {UNIT}: its key file "
    else:
        _first(host, "curl", f"* {QURL}/collections", "", rc=7)
        said = f"datastore qdrant {UNIT}: GET {QURL}/collections failed (exit 7"
    out = host.recover(rc=3, approve=approve)
    assert any(r.startswith(said) for r in out["refused"]), out["refused"]
    assert host.record("recovery-point") == "began 1\n"
    assert _starts(host) == []


# --- what reads the record ---------------------------------------------------------


def _bulk_ready(host: Host) -> None:
    host.on(
        "dpkg",
        "--compare-versions *",
        script=(
            'a=$2 b=$4; [ "$a" != "$b" ] && '
            '[ "$(printf "%s\\n%s\\n" "$a" "$b" | sort -V | tail -n 1)" = "$a" ]; '
            "exit $?"
        ),
    )
    _summary(host)


def test_the_bulk_takes_a_record_with_backup_and_counts_lines(host):
    host.recover()
    assert "\ncounts qdrant " in host.record("recovery-point")
    out = host.run("--offnode-object", OBJECT)
    assert out["refused"] == []
    rp = out["gate"]["recovery_point"]
    assert (rp["dumps"], rp["offnode"]) == ([], "typed")


def test_so_does_the_bulk_under_a_plan(host):
    p = str(_plan(host, HEAD + _section() + OFFNODE))
    host.recover("--plan", p)
    assert "\ncounts qdrant " in host.record("recovery-point")
    _bulk_ready(host)
    out = host.run("--plan", p)
    assert out["refused"] == [], out["refused"]
    rp = out["gate"]["recovery_point"]
    assert (rp["objects"], rp["offnode"]) == ([OBJECT], "plan")


LOSSES = [
    ([("a", 12), ("b", 20)], True, "1 counts moved"),
    ([("b", 20)], False, "a (gone; it held 10)"),
    ([("a", 0), ("b", 20)], False, "a (emptied; it held 10)"),
]


def _collections(now: list[tuple[str, int]]) -> list[tuple[str, str]]:
    names = ",".join(f'{{"name":"{c}"}}' for c, _ in now)
    return [
        (f"* {QURL}/collections", f'{{"result":{{"collections":[{names}]}}}}\n'),
        *(
            (
                f"* {QURL}/collections/{c}/points/count",
                f'{{"result":{{"count":{n}}}}}\n',
            )
            for c, n in now
        ),
    ]


@pytest.mark.parametrize("now, ok, said", LOSSES, ids=["moved", "gone", "emptied"])
def test_a_held_step_that_restarts_it_checks_those_counts(host, now, ok, said):
    host.recover()
    assert host.run("--offnode-object", OBJECT)["verdict"]["ok"] is True
    up = host.state / "upgraded"
    _first(
        host,
        "systemctl",
        f"show*-- {UNIT}",
        script=(
            f'if [ -e "{up}" ]; then echo ActiveEnterTimestamp=@200; '
            "else echo ActiveEnterTimestamp=@100; fi; exit 0"
        ),
    )
    host.uu("All upgrades installed\n", before=f'touch "{up}"; ')
    for glob, answer in _collections(now):
        _first(host, "curl", glob, answer)
    # apply.sh counts whole seconds, so a budget of 1 can be spent by a clock
    # tick during the first health poll, before the second it needs. A loss is
    # asked for once per second of it, with sleep stubbed.
    out = host.run("--health-within", "10", step="postgres", rc=0 if ok else 1)
    [q] = out["qdrant"]
    assert (q["restarted"], q["ok"]) == (True, ok)
    assert said in q["evidence"]
    assert out["verdict"]["ok"] is ok


@pytest.mark.parametrize("now, ok, said", LOSSES, ids=["moved", "gone", "emptied"])
def test_post_boot_checks_those_counts(host, tmp_path_factory, now, ok, said):
    host.recover()
    rec = host.record("recovery-point").replace(str(host.run_dir), "/" + RUN)
    probe = ProbeHost(tmp_path_factory.mktemp("probe"))
    probe.knob(f"posture scheduled\ndatastore qdrant {UNIT} qdrant {QURL} -\n")
    probe.write(f"{RUN}/recovery-point", rec)
    probe.write(f"{RUN}/qdrant-counts-{STAMP}.txt", open(_counts(host)).read())
    for glob, answer in _collections(now):
        probe.cases["curl"].insert(0, (glob, answer, 0, "", None))
    checks = probe.run("--post-boot", "--run", "/" + RUN)["post_boot"]
    c = {c["check"]: c for c in checks}[f"qdrant:{UNIT}"]
    assert c["ok"] is ok
    assert said in c["evidence"]


def test_post_boot_blames_no_backup_unit_for_missing_counts(tmp_path_factory):
    probe = ProbeHost(tmp_path_factory.mktemp("probe"))
    probe.knob(f"posture scheduled\ndatastore qdrant {UNIT} qdrant {QURL} -\n")
    probe.write(f"{RUN}/recovery-point", f"began 1\nbackup app-backup {UNIT}\n")
    checks = probe.run("--post-boot", "--run", "/" + RUN)["post_boot"]
    c = {c["check"]: c for c in checks}[f"qdrant:{UNIT}"]
    assert c["ok"] is None
    assert "holds no counts of it" in c["evidence"]
    assert "older version of the skill" in c["evidence"]
    assert "before its datastore line" in c["evidence"]
