"""patching-hosts: the AOF's base, recorded and read again after a restart (#733).

broker's 2026-12-01 run kept `redis-server` 7.0 installed beside Valkey 7.2
as its in-place engine rollback, and needed to know whether the run had
rewritten the AOF: a rewrite writes a new base, and once Valkey writes it,
7.0 can't load it ("Can't handle RDB format version 11", measured). Its
record compared `INFO persistence`'s `aof_rewrites`, a per-process counter
that resets with the process, so it read 0 either way.

The manifest's base line (`file <name> seq <n> type b`) is the durable
reading: a rewrite writes the next seq's base, and a restart, clean or
killed, keeps it (measured on noble's 7.0 and Valkey 7.2). So:

- the recovery point records each AOF datastore's base, read as root from
  `<dir>/<appenddirname>/<appendfilename>.manifest` with no login, as
  `aof-base redis <unit> <file> <seq>`, or `aof-base redis <unit> unknown`
  where it can't be read; a datastore under `appendonly no` gets no line;
- `probe.sh --post-boot` reads it again as its own check,
  `redis-aof:<unit>`: ok with the move named, unknown where either side
  can't be read, and never a failure, since a rewrite loses nothing;
- a held step that restarted one reads it again, records the base before
  and after, and says in `next` when it moved.
"""

import pytest

from tests.structural import test_patching_hosts_probe as _probe
from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import LOADED_READY, _ready, _redis_held
from tests.structural.test_patching_hosts_apply import Host as ApplyHost
from tests.structural.test_patching_hosts_recovery import Host as RecoverHost
from tests.structural.test_patching_hosts_recovery import _redis


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


# The probe file's `host`, bound by name, as its split files do (#538).
host = _probe.host

UNIT = "redis-server.service"


def _manifest(seq: int, name: str = "appendonly.aof", ext: str = "rdb") -> str:
    # As 7.0 and Valkey 7.2 write it (measured): the base, then the incr.
    return (
        f"file {name}.{seq}.base.{ext} seq {seq} type b\n"
        f"file {name}.{seq}.incr.aof seq {seq} type i\n"
    )


# --- the recovery point -----------------------------------------------------


def _recovering(tmp_path, conf: str, manifest: str | None, at: str = "appendonlydir"):
    host = _redis(_ready(RecoverHost(tmp_path)), conf=conf)
    data = host.tmp / "redis"
    if manifest is not None:
        (data / at).mkdir(parents=True, exist_ok=True)
        name = "appendonly.aof"
        for line in conf.splitlines():
            if line.startswith("appendfilename "):
                name = line.split()[1].strip('"')
        (data / at / f"{name}.manifest").write_text(manifest)
    return host, data


def test_the_record_holds_an_aof_datastores_manifest_base(tmp_path):
    host, data = _recovering(tmp_path, "", _manifest(3))
    (host.tmp / "redis.conf").write_text(f"appendonly yes\ndir {data}\n")
    out = host.recover()
    rec = host.record("recovery-point")
    assert f"persistence redis {UNIT} aof\n" in rec
    assert f"aof-base redis {UNIT} appendonly.aof.3.base.rdb 3\n" in rec
    [g] = out["gate"]["redis_persistence"]
    assert g["aof_base"] == "appendonly.aof.3.base.rdb 3"
    # And the bulk reads the record.
    out = host.run("--offnode-sha256", out["dumps"][0]["sha256"])
    assert not [r for r in out["refused"] if "isn't one apply.sh reads" in r], out[
        "refused"
    ]


def test_the_manifest_is_found_by_the_files_appenddirname_and_appendfilename(
    tmp_path,
):
    conf = 'appendonly yes\nappenddirname aofs\nappendfilename "app.aof"\n'
    host, data = _recovering(tmp_path, conf, _manifest(7, "app.aof", "aof"), "aofs")
    (host.tmp / "redis.conf").write_text(conf + f"dir {data}\n")
    host.recover()
    assert f"aof-base redis {UNIT} app.aof.7.base.aof 7\n" in host.record(
        "recovery-point"
    )


def test_the_units_own_arguments_set_the_manifests_place_over_the_file(tmp_path):
    host, data = _recovering(tmp_path, "", None)
    (data / "own").mkdir()
    (data / "own" / "own.aof.manifest").write_text(_manifest(4, "own.aof"))
    conf = host.tmp / "redis.conf"
    conf.write_text(f"appendonly yes\ndir {data}\nappenddirname elsewhere\n")
    host.cases["systemctl"] = [c for c in host.cases["systemctl"] if UNIT not in c[0]]
    host.show(
        UNIT,
        ExecStart=(
            f"{{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} "
            "--appenddirname own --appendfilename own.aof ; ignore_errors=no ; }"
        ),
        MainPID="4242",
    )
    host.recover()
    assert f"aof-base redis {UNIT} own.aof.4.base.rdb 4\n" in host.record(
        "recovery-point"
    )


@pytest.mark.parametrize(
    "manifest, relative",
    [
        (None, False),
        ("file appendonly.aof.1.incr.aof seq 1 type i\n", False),
        (_manifest(3), True),
        # A seq apply.sh's gate wouldn't read back (CR 3417).
        ("file a.base.rdb seq -3 type b\n", False),
    ],
    ids=["no-manifest", "no-base", "relative-dir", "negative-seq"],
)
def test_a_base_it_cant_read_is_recorded_as_unknown(tmp_path, manifest, relative):
    host, data = _recovering(tmp_path, "", manifest)
    d = "redis" if relative else str(data)
    (host.tmp / "redis.conf").write_text(f"appendonly yes\ndir {d}\n")
    out = host.recover()
    assert f"aof-base redis {UNIT} unknown\n" in host.record("recovery-point")
    [g] = out["gate"]["redis_persistence"]
    assert g["aof_base"] == "unknown"
    assert g["aof_base_why"]
    # Unreadable isn't a failure: the recovery point is taken.
    assert out["verdict"]["ok"] is True


def test_a_datastore_under_appendonly_no_gets_no_aof_base_line(tmp_path):
    host, data = _recovering(tmp_path, "", _manifest(3))
    (host.tmp / "redis.conf").write_text(f"appendonly no\ndir {data}\n")
    out = host.recover()
    assert "aof-base" not in host.record("recovery-point")
    [g] = out["gate"]["redis_persistence"]
    assert "aof_base" not in g


# --- after the boot ---------------------------------------------------------

RUN = "var/backups/patching-hosts-20261006T164500Z"


def _after_boot(
    host,
    recorded: str | None,
    now: str | None,
    conf: str = "appendonly yes\n",
) -> dict:
    host.knob("posture scheduled\ndatastore redis redis-server\n")
    host.write(
        "etc/redis/redis.conf",
        "port 6379\ndir /var/lib/redis\nlogfile /var/log/redis/redis-server.log\n"
        + conf,
    )
    host.write("var/log/redis/redis-server.log", "")
    host.show(
        UNIT,
        ExecStart="{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server /etc/redis/redis.conf ; }",
        MainPID="414",
    )
    rec = f"began 1\npersistence redis {UNIT} aof\n"
    if recorded is not None:
        rec += f"aof-base redis {UNIT} {recorded}\n"
    host.write(f"{RUN}/recovery-point", rec)
    if now is not None:
        host.write("var/lib/redis/appendonlydir/appendonly.aof.manifest", now)
    out = host.run("--post-boot", "--run", "/" + RUN)
    return out


def _aof_check(out: dict) -> dict | None:
    hits = [c for c in out["post_boot"] if c["check"] == f"redis-aof:{UNIT}"]
    assert len(hits) <= 1
    return hits[0] if hits else None


def test_post_boot_says_a_moved_base_is_a_rewrite_and_never_fails(host):
    out = _after_boot(host, "appendonly.aof.2.base.rdb 2", _manifest(3))
    c = _aof_check(out)
    assert c is not None
    assert c["ok"] is True
    assert "moved from appendonly.aof.2.base.rdb (seq 2)" in c["evidence"]
    assert "to appendonly.aof.3.base.rdb (seq 3)" in c["evidence"]
    assert "rewritten" in c["evidence"]
    assert "rollback" in c["evidence"]
    assert not [f for f in out["findings"] if "redis-aof" in f["id"]]


def test_post_boot_says_an_unmoved_base_plainly(host):
    out = _after_boot(host, "appendonly.aof.2.base.rdb 2", _manifest(2))
    c = _aof_check(out)
    assert c is not None
    assert c["ok"] is True
    assert "didn't move" in c["evidence"]
    assert "appendonly.aof.2.base.rdb (seq 2)" in c["evidence"]
    assert "moved from" not in c["evidence"]


@pytest.mark.parametrize(
    "recorded, now, said",
    [
        ("appendonly.aof.2.base.rdb 2", None, "couldn't be read"),
        ("unknown", _manifest(2), "the recovery point couldn't read"),
        (None, _manifest(2), "holds no AOF base of it"),
    ],
    ids=["manifest-unreadable", "recorded-unknown", "no-line"],
)
def test_post_boot_reads_unknown_where_either_side_cant_be_read(
    host, recorded, now, said
):
    out = _after_boot(host, recorded, now)
    c = _aof_check(out)
    assert c is not None
    assert c["ok"] is None
    assert said in c["evidence"]


def test_post_boot_gives_a_datastore_under_appendonly_no_no_aof_check(host):
    out = _after_boot(host, None, None, conf="appendonly no\n")
    assert _aof_check(out) is None


# --- a held step that restarted one ------------------------------------------


def _held(tmp_path, moved: bool, readable: bool = True) -> ApplyHost:
    host = _redis_held(_ready(ApplyHost(tmp_path)), LOADED_READY)
    data = host.tmp / "redis-data"
    (data / "appendonlydir").mkdir(parents=True)
    m = data / "appendonlydir" / "appendonly.aof.manifest"
    if readable:
        m.write_text(_manifest(2))
    conf = host.tmp / "redis.conf"
    conf.write_text(conf.read_text() + f"dir {data}\n")
    s = host.state
    after = _manifest(3) if moved else _manifest(2)
    write = f"printf '%s' '{after}' > \"{m}\"; " if readable else ""
    host.uu("All upgrades installed\n", before=f'{write}touch "{s}/upgraded"; ')
    return host


def test_a_held_step_that_restarted_one_notices_a_moved_base(tmp_path):
    out = _held(tmp_path, moved=True).run(step="postgres")
    [r] = out["redis"]
    assert r["restarted"] is True
    assert r["aof_base_before"] == "appendonly.aof.2.base.rdb 2"
    assert r["aof_base_after"] == "appendonly.aof.3.base.rdb 3"
    said = [n for n in out["next"] if "AOF's base moved" in n]
    assert len(said) == 1, out["next"]
    assert "rewritten" in said[0] and "rollback" in said[0]
    assert UNIT in said[0]
    # Not a failure.
    assert out["verdict"]["ok"] is True


def test_a_held_step_whose_base_didnt_move_stays_quiet(tmp_path):
    out = _held(tmp_path, moved=False).run(step="postgres")
    [r] = out["redis"]
    assert r["aof_base_before"] == r["aof_base_after"] == "appendonly.aof.2.base.rdb 2"
    assert not [n for n in out["next"] if "AOF" in n], out["next"]
    assert out["verdict"]["ok"] is True


def test_a_held_step_says_when_the_base_cant_be_read(tmp_path):
    out = _held(tmp_path, moved=False, readable=False).run(step="postgres")
    [r] = out["redis"]
    assert r["aof_base_before"] == r["aof_base_after"] == "unknown"
    assert [n for n in out["next"] if "AOF's base" in n and "couldn't" in n], out[
        "next"
    ]
    assert out["verdict"]["ok"] is True


def test_a_held_step_under_appendonly_no_reads_no_base(tmp_path):
    host = _held(tmp_path, moved=True)
    conf = host.tmp / "redis.conf"
    conf.write_text(conf.read_text().replace("appendonly yes", "appendonly no"))
    out = host.run(step="postgres")
    [r] = out["redis"]
    assert "aof_base_before" not in r and "aof_base_after" not in r
    assert not [n for n in out["next"] if "AOF" in n], out["next"]
