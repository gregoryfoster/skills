"""patching-hosts' recovery point: `recovery-point.sh` (#313, plan step 6a).

In the step 0 round each data-store host's dump was taken by hand, as root
at mode 600 because a `>` from the session shell can't write under
/var/backups, and checked three ways: the pipeline's exit status, the
table of contents, and a full read, since a custom-format dump cut off after
its table of contents still lists. watcher's own backup regime stood in for
a dump. recovery-point.sh is that, as a script, writing the record apply.sh's
bulk reads.

What this file pins, against the plan's step 6a list:

- each dump's mode, 600, and that it's written as root, by root's own sh,
  with pg_dump running as postgres;
- the roles (`pg_dumpall --globals-only`) written at mode 600, recorded as
  `local`, and never asked for an off-node attestation;
- a dump that lists but fails a full read fails the gate, and nothing is
  recorded;
- each dump's sha256, printed for the owner's off-node copy, and recorded;
- the backup regime preferred where the knob declares one that succeeded,
  started now, and recorded in place of the dumps of the datastores its
  line names, and no others: the rest are dumped, and a line naming an
  undeclared datastore is refused (CR 194);
- the record it writes is one apply.sh's bulk accepts.

Beyond that list:

- a stated retention is required, and recorded;
- a dump that holds personal data is flagged in the record;
- Redis is reached at the address and port its own config file binds, or
  its unit's own arguments set over the file, as root, so a socket only
  redis and root can open is reached too, and its password, where the file
  sets one, never reaches an argv or the output;
- a run's filesystem with less free space than the data refuses: a full
  disk mid-dump can stop the data store it shares the disk with. Each
  filesystem it writes keeps SPACE_FLOOR_KIB, 131072 KiB, free besides, as
  every patch run's write does (CR 587);
- a BGSAVE Redis refuses fails at once, with Redis's reply;
- an attempt that fails leaves no record, not even an earlier attempt's;
- a Redis is dumped only where what redis-cli reaches is the unit's own
  process: its main PID listens at the address, as ss reads it as root,
  with no login (#379);
- a dump needs a login: where an aclfile or a user line sets the users,
  requirepass is never tried, the refusal names which (#458), and
  the knob's user logs in with its key file, which never reaches an argv;
  a refused login is tried once, and named.

Each case runs from a copy of the skill's scripts, with probe.sh replaced
by a stub, through the apply tests' host.
"""

import hashlib
import io
import json
import os
import subprocess
import tarfile

import pytest

from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.patching_hosts_rig import clean_env as _clean_env
from tests.structural.test_patching_hosts_apply import KNOB, TUE_1530, _changed, _ready
from tests.structural.test_patching_hosts_apply import Host as ApplyHost
from tests.structural.test_patching_hosts_probe_components import QUOTE_ROWS

RECOVER = SKILL / "scripts" / "recovery-point.sh"
RETAIN = "2026-10-29"
STAMP = "20260929T153000Z"
PG = KNOB + "datastore postgres postgresql@16-main app\n"
CLUSTER = (
    "16 main 5432 online postgres /var/lib/postgresql/16/main "
    "/var/log/postgresql/postgresql-16-main.log\n"
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


class Host(ApplyHost):
    STUBBED = (
        *ApplyHost.STUBBED,
        "pg_dump",
        "pg_dumpall",
        "pg_restore",
        "redis-check-rdb",
        "valkey-check-rdb",
        "sha256sum",
        "df",
        "stat",
    )
    FALLBACKS = {
        **ApplyHost.FALLBACKS,
        # runuser runs its command, after its options.
        "runuser": 'while [ "$#" -gt 0 ] && [ "$1" != -- ]; do shift; done; shift; exec "$@"',
        "sha256sum": (
            "for x in /usr/bin/sha256sum /sbin/sha256sum; do "
            '[ -x "$x" ] && exec "$x" "$@"; done; exec shasum -a 256 "$@"'
        ),
        "df": 'exec /bin/df "$@"',
        "stat": 'exec /usr/bin/stat "$@"',
    }

    def recover(self, *args: str, rc: int = 0, approve: bool = True) -> dict:
        self.cases["date"] = [("+%s", f"{self.clock}\n", 0, "", None)]
        cmd = ["bash", str(self.scripts / "recovery-point.sh")]
        cmd += ["--run", str(self.run_dir), "--config", str(self.knob_path)]
        cmd += ["--host", "web-1", "--today", "2026-09-29"]
        cmd += ["--retain-until", RETAIN]
        if approve:
            cmd.append("--approve")
        self.execute([*cmd, *args], rc)
        return json.loads(self.result.stdout)

    def dump_path(self, db: str = "app") -> str:
        return f"{self.run_dir}/postgresql@16-main-{db}-{STAMP}.dump"


def _postgres(host: Host) -> Host:
    host.knob(PG)
    host.on("pg_lsclusters", "-h", CLUSTER)
    host.on(
        "psql",
        "*-v db=app",
        script=f'cat > "{host.state}/psql.in"; echo 1048576; exit 0',
    )
    host.on("pg_dump", "-Fc -p 5432 -d app", "PGDMP app-data\n")
    host.on("pg_dumpall", "--globals-only -p 5432", "CREATE ROLE app;\n")
    host.on("pg_restore", "--list -- *", "")
    host.on("pg_restore", "-f /dev/null -- *", "")
    return host


@pytest.fixture
def host(tmp_path) -> Host:
    return _postgres(_ready(Host(tmp_path)))


def _sha(path) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


# --- the command line -------------------------------------------------------------


def test_help_names_the_gates_and_the_record():
    r = subprocess.run(
        ["bash", str(RECOVER), "--help"],
        capture_output=True,
        text=True,
        env=_clean_env(),
    )
    assert r.returncode == 0
    for word in (
        "--retain-until",
        "--personal-data",
        "pg_restore --list",
        "pg_restore -f /dev/null",
        "--globals-only",
        "BGSAVE",
        "tar -tf",
        "--qdrant-within",
        "  3  refused",
    ):
        assert word in r.stdout, word
    # CR 1644: wrapped to the file's own width, 80 at most.
    wide = [line for line in r.stdout.splitlines() if len(line) > 80]
    assert not wide, wide


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "--retain-until is required"),
        (["--retain-until", "next month"], "takes a date"),
        (["--retain-until", RETAIN, "--run", "rel/dir"], "absolute path"),
        (["--retain-until", RETAIN, "--redis-within", "0"], "--redis-within"),
        (["--retain-until", RETAIN, "--qdrant-within", "x"], "--qdrant-within"),
        (
            ["--retain-until", "2025-10-29", "--today", "2026-09-29"],
            "2025-10-29 is before today, 2026-09-29",
        ),
        (
            ["--retain-until", "2026-10-29", "--today", "2026-9-29"],
            "knob_load takes the date as YYYY-MM-DD",
        ),
    ],
)
def test_usage_errors_exit_2(args, message):
    r = subprocess.run(
        ["bash", str(RECOVER), *args], capture_output=True, text=True, env=_clean_env()
    )
    assert r.returncode == 2
    assert message in r.stderr


# --- refusals ---------------------------------------------------------------------


def test_without_approve_it_refuses_and_writes_nothing(host):
    out = host.recover(approve=False, rc=3)
    assert any("no --approve" in r for r in out["refused"])
    # The name reaches psql as a variable, in a query on stdin: psql never
    # substitutes one in -c's string.
    assert ":'db'" in (host.state / "psql.in").read_text()
    # The gate still reads, so the owner sees what would be dumped.
    assert out["gate"]["datastores"] == [
        {"datastore": "postgres postgresql@16-main.service app", "bytes": 1048576}
    ]
    assert not host.run_dir.exists()
    assert not host.calls("pg_dump")


@pytest.mark.parametrize(
    "setup, refused",
    [
        (lambda h: h.knob(KNOB), "declares no datastore"),
        (lambda h: h.knob(PG + "class ephemeral\n"), "report-only: class ephemeral"),
        (
            lambda h: h.knob(PG.replace("16-main", "15-main")),
            "the host has no cluster 15/main",
        ),
        (
            lambda h: h.knob(PG.replace("postgresql@16-main", "postgresql")),
            None,
        ),
        (lambda h: h.cases["psql"].clear(), "database app isn't in the cluster"),
        (
            lambda h: h.on(
                "df",
                "-Pk -- *",
                "Filesystem 1024-blocks Used Available\n/dev/vda1 10 9 1\n",
            ),
            "KiB free, and the data would take up to 1024 KiB",
        ),
    ],
    ids=[
        "no-datastore",
        "report-only",
        "no-such-cluster",
        "the-umbrella-unit-with-one-cluster",
        "no-such-database",
        "too-little-space",
    ],
)
def test_a_recovery_point_it_cant_take_is_refused(host, setup, refused):
    setup(host)
    if refused is None:
        assert host.recover()["verdict"]["ok"] is True
        return
    out = host.recover(rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert not host.calls("pg_dump")


def test_the_umbrella_unit_on_a_host_with_two_clusters_is_refused(host):
    host.knob(KNOB + "datastore postgres postgresql app\n")
    host.cases["pg_lsclusters"] = []
    host.on(
        "pg_lsclusters", "-h", CLUSTER + CLUSTER.replace("16 main 5432", "15 main 5433")
    )
    out = host.recover(rc=3)
    assert any("names no cluster, and the host has 2" in r for r in out["refused"])


def test_a_recovery_point_after_the_bulk_started_is_refused(host):
    host.run_dir.mkdir()
    host.run_dir.chmod(0o700)
    (host.run_dir / "holds").write_text("")
    out = host.recover(rc=3)
    assert any("bulk already started" in r for r in out["refused"])


@pytest.mark.parametrize(
    "name, refused",
    [
        ("billing", "--personal-data billing names no"),
        # Its dumps are per database, so it's flagged by database.
        ("postgresql@16-main", "--personal-data postgresql@16-main is a Postgres unit"),
    ],
)
def test_personal_data_must_name_a_declared_datastore(host, name, refused):
    out = host.recover("--personal-data", name, rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]


# --- the dumps --------------------------------------------------------------------


def test_a_dump_is_written_as_root_at_600_and_recorded_with_its_sha256(host):
    out = host.recover("--personal-data", "app")
    assert out["verdict"] == {"ok": True, "why": []}
    [d] = out["dumps"]
    path = host.dump_path()
    assert d["path"] == path
    assert (d["pg_dump_exit"], d["list_exit"], d["full_read_exit"]) == (0, 0, 0)
    assert d["mode"] == "0600"
    assert oct(host.run_dir.stat().st_mode & 0o777) == "0o700"
    assert open(path).read() == "PGDMP app-data\n"
    assert d["sha256"] == _sha(path)
    assert d["personal_data"] is True
    # pg_dump ran as postgres, under root's sh: the file was root's from
    # creation, never written through a session shell's `>`.
    runs = [a for _, a, _ in host.calls("runuser")]
    assert "-u postgres -- pg_dump -Fc -p 5432 -d app" in runs
    roles = f"{host.run_dir}/postgresql@16-main-globals-{STAMP}.sql"
    assert host.record("recovery-point") == (
        f"began {TUE_1530}\n"
        f"retain {RETAIN}\n"
        f"dump postgres postgresql@16-main.service app {d['sha256']} {path}\n"
        f"local {roles}\n"
        f"personal {path}\n"
    )
    assert oct((host.run_dir / "recovery-point").stat().st_mode & 0o777) == "0o600"


def test_the_roles_stay_on_the_node_at_600_and_are_never_attested(host):
    out = host.recover()
    [g] = out["local"]
    assert g["mode"] == "0600"
    assert g["path"].endswith(f"postgresql@16-main-globals-{STAMP}.sql")
    assert open(g["path"]).read() == "CREATE ROLE app;\n"
    # Recorded as local: apply.sh never asks for an attestation of it.
    assert f"local {g['path']}\n" in host.record("recovery-point")
    assert "globals" not in json.dumps(out["dumps"])
    assert not any("globals" in n for n in out["next"])


def test_the_copy_it_hands_over_can_read_a_root_only_dump(host):
    # notifier (#374): the dump and its directory are root's at 700/600, so
    # the owner's own scp can't read them. The hint streams it through sudo.
    out = host.recover()
    path = host.dump_path()
    name = path.rsplit("/", 1)[1]
    [copy] = [n for n in out["next"] if "sudo cat" in n]
    assert f"ssh <host> 'sudo cat {path}' > {name} && sha256sum {name}" in copy
    # A password-prompting sudo needs a terminal, and ssh -t's corrupts the
    # stream: say so, rather than let a mismatch blame the dump (CR 227).
    assert "without a password" in copy and "ssh -t" in copy
    assert not any("own scp" in n for n in out["next"])


def test_a_dump_that_lists_but_fails_a_full_read_records_nothing(host):
    # A custom-format dump written to a pipe puts its table of contents
    # first: cut off mid-data, it still lists.
    host.cases["pg_restore"] = [
        ("--list -- *", "", 0, "", None),
        (
            "-f /dev/null -- *",
            "",
            1,
            "pg_restore: error: could not read input file\n",
            None,
        ),
    ]
    out = host.recover(rc=1)
    [d] = out["dumps"]
    assert (d["list_exit"], d["full_read_exit"], d["ok"]) == (0, 1, False)
    assert d["sha256"] is None
    assert any("a full read fails" in w for w in out["verdict"]["why"])
    assert not (host.run_dir / "recovery-point").exists()
    assert out["next"][0].startswith("Nothing was recorded")


@pytest.mark.parametrize(
    "case, why",
    [
        ("unlistable", "pg_restore --list can't read the dump of app"),
        ("mode-644", "is mode 0644, not 0600"),
    ],
)
def test_a_dump_that_fails_another_gate_records_nothing(host, case, why):
    if case == "unlistable":
        host.cases["pg_restore"].insert(0, ("--list -- *", "", 1, "", None))
    else:
        # As stat would read it, on GNU or BSD.
        host.on("stat", "-c %a -- *.dump", "644\n")
    out = host.recover(rc=1)
    assert any(why in w for w in out["verdict"]["why"]), out["verdict"]
    assert out["dumps"][0]["sha256"] is None
    assert not (host.run_dir / "recovery-point").exists()


def test_a_dump_whose_pg_dump_failed_records_nothing(host):
    host.cases["pg_dump"] = [
        ("*", "PGDMP", 1, "pg_dump: error: connection lost\n", None)
    ]
    out = host.recover(rc=1)
    assert any("pg_dump of app" in w and "exited 1" in w for w in out["verdict"]["why"])
    assert out["dumps"][0]["list_exit"] is None
    assert not (host.run_dir / "recovery-point").exists()


def test_an_attempt_that_fails_leaves_no_earlier_record(host):
    host.recover()
    # Taken again, an hour later, and this time pg_dump fails.
    host.clock += 3600
    host.cases["pg_dump"] = [
        ("*", "PGDMP", 1, "pg_dump: error: connection lost\n", None)
    ]
    out = host.recover(rc=1)
    assert out["next"][0].startswith("Nothing was recorded, so apply.sh's bulk refuses")
    assert not (host.run_dir / "recovery-point").exists()


def test_the_bulk_accepts_the_record_it_writes(host):
    sha = host.recover("--personal-data", "app")["dumps"][0]["sha256"]
    out = host.run("--offnode-sha256", sha)
    assert out["refused"] == []
    rp = out["gate"]["recovery_point"]
    assert [d["attested"] for d in rp["dumps"]] == [True]
    assert rp["retain_until"] == RETAIN
    assert out["verdict"]["ok"] is True


# --- Redis ------------------------------------------------------------------------


def _redis(
    host: Host,
    conf: str = "",
    busy: bool = False,
    saved: int = 2000,
    check: int = 0,
    engine: str = "redis",
) -> Host:
    # Valkey (#706): Ubuntu's valkey-server, whose valkey-tools ships
    # valkey-cli and valkey-check-rdb, and no redis-cli.
    cli, server = f"{engine}-cli", f"{engine}-server"
    host.knob(KNOB + f"datastore redis {server}\n")
    rdb = host.tmp / "redis" / "dump.rdb"
    rdb.parent.mkdir()
    rdb.write_bytes(b"REDIS0011 data")
    conf_path = host.tmp / "redis.conf"
    conf_path.write_text(conf)
    host.show(
        f"{server}.service",
        ExecStart=f"{{ path=/usr/bin/{server} ; argv[]=/usr/bin/{server} {conf_path} ; ignore_errors=no ; }}",
        MainPID="4242",
    )
    # Its own, read from the socket with no login (#379).
    host.redis_listens()
    s = host.state
    auth = f'echo "${{REDISCLI_AUTH:-}}" >> "{s}/auth"; '
    host.on(
        cli,
        "* CONFIG GET dir",
        script=f'{auth}printf "dir\\n{rdb.parent}\\n"; exit 0',
    )
    host.on(
        cli,
        "* CONFIG GET dbfilename",
        script=f'{auth}printf "dbfilename\\ndump.rdb\\n"; exit 0',
    )
    host.on(cli, "* LASTSAVE", "1000\n")
    host.on(cli, "* BGSAVE", "Background saving started\n")
    info = (
        "rdb_bgsave_in_progress:1\r\n"
        if busy
        else f"rdb_bgsave_in_progress:0\r\nrdb_last_save_time:{saved}\r\n"
    )
    host.on(cli, "* INFO persistence", info + "rdb_last_bgsave_status:ok\r\n")
    host.on(f"{engine}-check-rdb", "*", "", rc=check)
    return host


def test_redis_is_saved_then_copied_at_600_and_recorded(tmp_path):
    host = _redis(_ready(Host(tmp_path)))
    out = host.recover()
    [d] = out["dumps"]
    path = f"{host.run_dir}/redis-server-{STAMP}.rdb"
    assert (d["path"], d["bgsave"], d["copy_exit"], d["check_exit"]) == (
        path,
        "ok",
        0,
        0,
    )
    assert d["mode"] == "0600"
    assert open(path, "rb").read() == b"REDIS0011 data"
    assert f"dump redis redis-server.service {_sha(path)} {path}\n" in host.record(
        "recovery-point"
    )
    # Its default address, with no config file to say otherwise.
    assert [a for _, a, _ in host.calls("redis-cli")][0].startswith(
        "-h 127.0.0.1 -p 6379 "
    )


@pytest.mark.parametrize(
    "conf, persistence",
    [
        ("appendonly yes\n", "aof"),
        ("", "rdb"),
        ('save ""\n', "none"),
        ("include /etc/redis/more.conf\n", "unknown"),
    ],
)
def test_the_record_says_how_each_redis_persists(tmp_path, conf, persistence):
    # #381: under appendonly yes an RDB file restores nothing unless it's
    # staged as the AOF's base.
    host = _redis(_ready(Host(tmp_path)), conf=conf)
    out = host.recover()
    [g] = out["gate"]["redis_persistence"]
    assert (g["unit"], g["persistence"]) == ("redis-server.service", persistence)
    # Under appendonly yes, the AOF's base too (#733): here its file sets no
    # dir, so it reads unknown.
    assert ("aof_base" in g) == (persistence == "aof")
    assert f"persistence redis redis-server.service {persistence}\n" in host.record(
        "recovery-point"
    )
    staged = [n for n in out["next"] if "staging it as the AOF's base" in n]
    assert len(staged) == (persistence == "aof")
    # And the bulk reads the record.
    out = host.run("--offnode-sha256", out["dumps"][0]["sha256"])
    assert not [r for r in out["refused"] if "isn't one apply.sh reads" in r], out[
        "refused"
    ]


def test_a_shipped_redis_is_recorded_too(host):
    _shipped(host, conf="appendonly yes\n")
    host.recover()
    assert "persistence redis redis-server.service aof\n" in host.record(
        "recovery-point"
    )


def test_a_redis_unit_is_flagged_with_or_without_its_suffix(tmp_path):
    host = _redis(_ready(Host(tmp_path)))
    host.knob(KNOB + "datastore redis redis-server.service\n")
    out = host.recover("--personal-data", "redis-server")
    [d] = out["dumps"]
    assert d["personal_data"] is True
    assert f"personal {d['path']}\n" in host.record("recovery-point")


def test_redis_is_reached_where_its_config_binds_and_its_password_stays_hidden(
    tmp_path,
):
    host = _redis(
        _ready(Host(tmp_path)),
        conf="bind 10.1.2.3 -::1\nport 6380\nrequirepass s3cret-pass\n",
    )
    out = host.recover()
    assert out["verdict"]["ok"] is True
    calls = [a for _, a, _ in host.calls("redis-cli")]
    assert calls and all(a.startswith("-h 10.1.2.3 -p 6380 ") for a in calls)
    # In redis-cli's environment, never its argv or the output.
    assert set((host.state / "auth").read_text().split()) == {"s3cret-pass"}
    assert "s3cret" not in host.log.read_text()
    assert "s3cret" not in host.result.stdout + host.result.stderr


def test_redis_is_reached_where_its_units_own_arguments_say(tmp_path):
    # A second Redis may share the file and set its own port: Redis takes
    # the unit's arguments over the file's, so its RDB file is another.
    host = _redis(_ready(Host(tmp_path)), conf="port 6379\n")
    conf = host.tmp / "redis.conf"
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if "redis-server.service" not in c[0]
    ]
    host.show(
        "redis-server.service",
        ExecStart=(
            f"{{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} "
            "--port 6391 --dir /var/lib/redis-cache ; ignore_errors=no ; }"
        ),
        MainPID="4242",
    )
    out = host.recover()
    assert out["verdict"]["ok"] is True
    calls = [a for _, a, _ in host.calls("redis-cli")]
    assert calls and all(a.startswith("-h 127.0.0.1 -p 6391 ") for a in calls)


@pytest.mark.parametrize(
    "line",
    [
        "requirepass {pw}",
        'requirepass "{pw}"',
        "requirepass '{pw}'",
        "requirepass {pw}   ",
    ],
    ids=["plain", "double-quoted", "single-quoted", "trailing-space"],
)
def test_the_password_is_read_as_redis_reads_it(tmp_path, line):
    # Measured on Redis 7.0: each form sets the same password.
    conf = "port 6380\n" + line.format(pw="s3cret-pass") + "\n"
    host = _redis(_ready(Host(tmp_path)), conf=conf)
    assert host.recover()["verdict"]["ok"] is True
    assert set((host.state / "auth").read_text().split("\n")) - {""} == {"s3cret-pass"}


@pytest.mark.parametrize(
    "listener, pid, why",
    [
        # --port ${VAR} reads as no port, and the fallback reaches another
        # Redis (measured on 7.0).
        (
            999,
            "4242",
            "127.0.0.1:6379 is process 999's (ss), and redis-server.service's main process is 4242",
        ),
        (None, "4242", "nothing listens at 127.0.0.1:6379 (ss)"),
        # Listening on another address: not the one redis-cli would reach.
        ("10.9.9.9", "4242", "nothing listens at 127.0.0.1:6379 (ss)"),
        (4242, "0", "redis-server.service has no main process"),
    ],
    ids=["another-redis", "no-redis", "another-address", "not-running"],
)
def test_a_redis_that_isnt_the_units_own_is_refused(tmp_path, listener, pid, why):
    host = _redis(_ready(Host(tmp_path)))
    if listener is None:
        host.cases["ss"] = []
        host.on("ss", "*", "")
    elif isinstance(listener, str):
        host.redis_listens(address=listener)
    else:
        host.redis_listens(pid=listener)
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if "redis-server.service" not in c[0]
    ]
    host.show("redis-server.service", MainPID=pid)
    out = host.recover(rc=3)
    assert any(why in r for r in out["refused"]), out["refused"]
    assert not [a for _, a, _ in host.calls("redis-cli") if a.endswith("BGSAVE")]


def test_a_key_is_read_in_any_case_after_leading_space(tmp_path):
    # Redis takes both (measured on 7.0).
    conf = "   PORT 6390\n\tRequirePass s3cret-pass\n"
    host = _redis(_ready(Host(tmp_path)), conf=conf)
    assert host.recover()["verdict"]["ok"] is True
    calls = [a for _, a, _ in host.calls("redis-cli")]
    assert calls and all(a.startswith("-h 127.0.0.1 -p 6390 ") for a in calls)
    assert set((host.state / "auth").read_text().split("\n")) - {""} == {"s3cret-pass"}


def test_redis_is_reached_as_root_so_a_root_only_socket_is_too(tmp_path):
    # unixsocketperm 700, as Ubuntu's redis.conf suggests: only redis and
    # root can open the socket.
    host = _redis(
        _ready(Host(tmp_path)),
        conf=(
            "port 6379\nunixsocket /run/redis/redis-server.sock\n"
            "unixsocketperm 700\nrequirepass s3cret-pass\n"
        ),
    )
    s = host.state
    host.cases["redis-cli"] = [
        c for c in host.cases["redis-cli"] if "LASTSAVE" not in c[0]
    ]
    host.on(
        "redis-cli",
        "* LASTSAVE",
        script=f'echo "${{STUB_USER:-}}" >> "{s}/users"; echo 1000; exit 0',
    )
    out = host.recover()
    assert out["verdict"]["ok"] is True
    calls = [a for _, a, _ in host.calls("redis-cli")]
    assert calls and all(
        a.startswith("-s /run/redis/redis-server.sock ") for a in calls
    )
    assert (s / "users").read_text().split() == ["root"]
    # Read by root's own sh: in redis-cli's environment, never an argv or
    # the output.
    assert set((s / "auth").read_text().split()) == {"s3cret-pass"}
    assert "s3cret" not in host.log.read_text()
    assert "s3cret" not in host.result.stdout + host.result.stderr


@pytest.mark.parametrize(
    "kw",
    [
        {"busy": True},
        # Done, but the save it reports is older than the request: not ours.
        {"saved": 900},
    ],
    ids=["still-saving", "an-old-save"],
)
def test_a_bgsave_that_doesnt_finish_records_nothing(tmp_path, kw):
    host = _redis(_ready(Host(tmp_path)), **kw)
    out = host.recover("--redis-within", "1", rc=1)
    assert any("didn't end ok (timeout)" in w for w in out["verdict"]["why"])
    assert not (host.run_dir / "recovery-point").exists()


def test_a_bgsave_redis_refuses_fails_at_once_with_its_reply(tmp_path):
    host = _redis(_ready(Host(tmp_path)))
    host.cases["redis-cli"] = [
        c for c in host.cases["redis-cli"] if "BGSAVE" not in c[0]
    ]
    host.on(
        "redis-cli",
        "* BGSAVE",
        "ERR Another child process is active (AOF?): can't BGSAVE right now.\n",
    )
    out = host.recover("--redis-within", "2", rc=1)
    assert out["dumps"][0]["bgsave"] == "refused"
    assert any(
        'BGSAVE answered "ERR Another child process is active' in w
        for w in out["verdict"]["why"]
    ), out["verdict"]
    # No wait for a save that isn't coming.
    assert not [
        a for _, a, _ in host.calls("redis-cli") if a.endswith("INFO persistence")
    ]
    assert not (host.run_dir / "recovery-point").exists()


# --- an ACL'd Redis (#379) -----------------------------------------------------
# broker's Redis runs an aclfile with default off, and its requirepass is a
# password nobody holds: each refused login is an ACL LOG entry.

ACL_CONF = "port 6379\naclfile /etc/redis/users.acl\nrequirepass nobodys\n"
# #458: host 6's Redis had no aclfile. Its redis.conf set requirepass, then
# an inline user line, and included a second file.
USER_CONF = (
    "port 6379\nrequirepass nobodys\nuser default on >other ~* +@all\n"
    "include /etc/redis/local.conf\n"
)


@pytest.mark.parametrize(
    "conf, cause, not_cause",
    [
        (ACL_CONF, "its aclfile sets the users", "user line"),
        (USER_CONF, "a user line in {conf} sets the users", "aclfile"),
    ],
    ids=["aclfile", "user-line"],
)
def test_an_acld_redis_with_no_user_isnt_dumped_and_no_login_is_tried(
    tmp_path, conf, cause, not_cause
):
    host = _redis(_ready(Host(tmp_path)), conf=conf)
    out = host.recover(rc=3)
    [why] = [r for r in out["refused"] if "redis-server" in r]
    assert "its dump needs a login, to BGSAVE" in why
    # The refusal names what it read: an owner who looks for an aclfile and
    # finds none has reason to distrust it (#458).
    assert cause.format(conf=host.tmp / "redis.conf") in why
    assert not_cause not in why
    assert "datastore redis <unit> <user> <key-file>" in why
    assert "or cover it with a backup line" in why
    assert host.calls("redis-cli") == []


def test_a_dump_logs_in_as_the_knobs_user_with_its_key_file(tmp_path):
    host = _redis(_ready(Host(tmp_path)), conf=ACL_CONF)
    key = host.tmp / "ops.key"
    key.write_text("ops-password\n")
    key.chmod(0o600)
    host.knob(KNOB + f"datastore redis redis-server ops {key}\n")
    out = host.recover()
    assert out["verdict"]["ok"] is True
    calls = [a for _, a, _ in host.calls("redis-cli")]
    assert calls and all(
        a.startswith("--user ops -h 127.0.0.1 -p 6379 ") for a in calls
    )
    assert set((host.state / "auth").read_text().split()) == {"ops-password"}
    assert "ops-password" not in host.log.read_text()
    assert "ops-password" not in host.result.stdout + host.result.stderr


def test_a_refused_login_is_named_and_tried_once(tmp_path):
    host = _redis(_ready(Host(tmp_path)), conf="port 6379\nrequirepass stale\n")
    host.cases["redis-cli"] = [
        c for c in host.cases["redis-cli"] if "CONFIG GET dir" not in c[0]
    ]
    # redis-cli exits 0: the failed AUTH on stderr, then NOAUTH on stdout
    # (measured on 7.0).
    host.on(
        "redis-cli",
        "* CONFIG GET dir",
        "NOAUTH Authentication required.\n",
        0,
        "AUTH failed: WRONGPASS invalid username-password pair or user is disabled.\n",
    )
    out = host.recover(rc=3)
    [why] = [r for r in out["refused"] if "redis-server" in r]
    assert (
        "refused CONFIG GET dir to the login as default, with its file's requirepass"
        " (AUTH failed: WRONGPASS" in why
    )
    assert "reaches no Redis" not in why
    assert len(host.calls("redis-cli")) == 1


def test_a_command_the_user_lacks_is_named(tmp_path):
    host = _redis(_ready(Host(tmp_path)), conf=ACL_CONF)
    key = host.tmp / "ops.key"
    key.write_text("ops-password\n")
    host.knob(KNOB + f"datastore redis redis-server ops {key}\n")
    host.cases["redis-cli"] = [
        c for c in host.cases["redis-cli"] if "BGSAVE" not in c[0]
    ]
    host.on(
        "redis-cli",
        "* BGSAVE",
        "NOPERM this user has no permissions to run the 'bgsave' command\n",
    )
    out = host.recover(rc=1)
    assert any(
        "refused BGSAVE to ops (NOPERM this user has no permissions" in w
        and "give that user the command in Redis's ACL" in w
        for w in out["verdict"]["why"]
    ), out["verdict"]
    assert not (host.run_dir / "recovery-point").exists()


def test_a_redis_without_ss_on_path_is_refused_up_front(tmp_path):
    # CR 239: ownership is read from the socket.
    host = _redis(_ready(Host(tmp_path)))
    host.absent("ss")
    out = host.recover(rc=3)
    assert "ss isn't on PATH, and the knob declares a Redis datastore" in out["refused"]
    assert not [a for _, a, _ in host.calls("redis-cli") if a.endswith("BGSAVE")]


# --- Valkey (#706) ----------------------------------------------------------------
# Ubuntu's valkey-server (7.2.14 in noble-updates) renames everything, its
# client too: valkey-tools ships valkey-cli and valkey-check-rdb, and no
# redis-cli or redis-check-rdb (measured). A host that removes redis-tools
# keeps its recovery point.


def test_a_valkey_is_saved_with_valkey_cli_and_needs_no_redis_cli(tmp_path):
    host = _redis(_ready(Host(tmp_path)), engine="valkey")
    host.absent("redis-cli", "redis-check-rdb")
    out = host.recover()
    [d] = out["dumps"]
    assert (d["bgsave"], d["copy_exit"], d["check_exit"]) == ("ok", 0, 0)
    assert d["path"] == f"{host.run_dir}/valkey-server-{STAMP}.rdb"
    calls = [a for _, a, _ in host.calls("valkey-cli")]
    assert any(a.endswith("BGSAVE") for a in calls)
    # Its RDB copy is checked by valkey-check-rdb, not skipped.
    assert host.calls("valkey-check-rdb")


def test_a_valkey_rdb_copy_valkey_check_rdb_cant_read_records_nothing(tmp_path):
    host = _redis(_ready(Host(tmp_path)), engine="valkey", check=1)
    host.absent("redis-cli", "redis-check-rdb")
    out = host.recover(rc=1)
    assert out["dumps"][0]["check_exit"] == 1
    assert any("valkey-check-rdb can't read" in w for w in out["verdict"]["why"])


def test_a_valkey_without_valkey_cli_is_refused_up_front(tmp_path):
    host = _redis(_ready(Host(tmp_path)), engine="valkey")
    host.absent("valkey-cli")
    out = host.recover(rc=3)
    assert (
        "valkey-cli isn't on PATH, and the knob declares a Redis datastore, "
        "valkey-server.service, which runs valkey-server" in out["refused"]
    )


# CR 2827: the server a unit runs, as systemd shows it. path= is what it
# executes: `ExecStart=@/usr/bin/valkey-server redis-server …` shows argv[0]
# as redis-server, and env names the server after its own options (all
# measured on noble's systemd 255).
@pytest.mark.parametrize(
    "exec_start",
    [
        "{ path=/usr/bin/valkey-server ; argv[]=redis-server {conf} ; ignore_errors=no ; }",
        "{ path=/usr/bin/env ; argv[]=/usr/bin/env -S valkey-server {conf} ; ignore_errors=no ; }",
        "{ path=/usr/bin/env ; argv[]=/usr/bin/env LANG=C valkey-server {conf} ; ignore_errors=no ; }",
        "{ path=valkey-server ; argv[]=valkey-server {conf} ; ignore_errors=no ; }",
    ],
    ids=["at", "env-option", "env-assignment", "bare"],
)
def test_the_server_a_unit_runs_is_read_from_its_path_and_through_env(
    tmp_path, exec_start
):
    host = _redis(_ready(Host(tmp_path)), engine="valkey")
    host.knob(KNOB + "datastore redis cache\n")
    conf = host.tmp / "redis.conf"
    host.show(
        "cache.service",
        ExecStart=exec_start.replace("{conf}", str(conf)),
        MainPID="4242",
    )
    host.absent("redis-cli", "redis-check-rdb")
    out = host.recover()
    assert out["dumps"][0]["bgsave"] == "ok"
    assert host.calls("valkey-cli")


def test_a_wrapper_it_cant_read_through_goes_by_the_units_name(tmp_path):
    # A wrapper script names no server, and outside a running system its
    # main process's binary can't be read: the unit's name decides.
    host = _redis(_ready(Host(tmp_path)), engine="valkey")
    host.knob(KNOB + "datastore redis valkey-cache\n")
    host.show(
        "valkey-cache.service",
        ExecStart="{ path=/usr/local/bin/start-cache ; argv[]=/usr/local/bin/start-cache ; ignore_errors=no ; }",
        MainPID="0",
    )
    host.absent("valkey-cli")
    out = host.recover(rc=3)
    assert any(r.startswith("valkey-cli isn't on PATH") for r in out["refused"])


def test_a_redis_still_takes_redis_cli_beside_valkey_tools(tmp_path):
    host = _redis(_ready(Host(tmp_path)))
    host.absent("valkey-cli")
    out = host.recover()
    assert out["dumps"][0]["bgsave"] == "ok"
    assert host.calls("valkey-cli") == []


# --- the backup regime ------------------------------------------------------------


def _regime(host: Host, last: str = "success", now: str = "success") -> Host:
    """app-backup.timer starts app-backup.service, whose last run ended in
    LAST; a start now ends in NOW."""
    host.knob(PG + "backup app-backup.timer postgresql@16-main\n")
    host.show("app-backup.timer", Triggers="app-backup.service")
    s = host.state
    state = s / "backup"
    state.write_text(
        f"LoadState=loaded\nResult={last}\nExecMainStartTimestamp=@{TUE_1530 - 86400}\n"
        f"ExecMainExitTimestamp=@{TUE_1530 - 86000}\n"
    )
    host.on("systemctl", "show*-- app-backup.service", script=f'cat "{state}"; exit 0')
    host.on(
        "systemctl",
        "start -- app-backup.service",
        script=(
            f'printf "LoadState=loaded\\nResult={now}\\nExecMainStartTimestamp=@{TUE_1530 + 5}\\n'
            f'ExecMainExitTimestamp=@{TUE_1530 + 65}\\n" > "{state}"; exit 0'
        ),
    )
    return host


def test_the_hosts_own_backup_regime_stands_in_for_the_dumps(host):
    _regime(host)
    out = host.recover()
    [b] = out["backup"]
    assert b["unit"] == "app-backup.service" and b["ok"] is True
    assert b["datastores"] == ["postgresql@16-main.service"]
    assert out["dumps"] is None
    assert not host.calls("pg_dump")
    # The roles still stay on the node.
    assert [g["ok"] for g in out["local"]] == [True]
    rec = host.record("recovery-point")
    assert "backup app-backup.service postgresql@16-main.service\n" in rec
    assert "dump " not in rec
    assert out["next"][0].startswith("Confirm the object app-backup.service wrote")
    # And the bulk takes it, with the object named.
    out = host.run("--offnode-object", "gs://bucket/app-1")
    assert out["refused"] == []
    assert out["gate"]["recovery_point"]["backups"][0]["ok"] is True


# --- the backup run's own log (#682) ----------------------------------------------
# watcher 2026-11-16: the object's name was in the unit's journal line from
# that run, but the script had just watched the unit succeed and showed none
# of it.
INVOCATION = "0123456789abcdef0123456789abcdef"


def _logged(
    host: Host, messages: list | str, rc: int = 0, invocation: str = INVOCATION
) -> Host:
    """The regime, whose run now has INVOCATION and logged MESSAGES, one
    journal entry each, as journalctl -o json prints them: a list of ints is
    a message as an array of its bytes. A str is journalctl's own output."""
    _regime(host)
    s = host.state / "backup"
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if c[0] != "start -- app-backup.service"
    ]
    host.on(
        "systemctl",
        "start -- app-backup.service",
        script=(
            f'printf "LoadState=loaded\\nResult=success\\nExecMainStartTimestamp=@{TUE_1530 + 5}\\n'
            f'ExecMainExitTimestamp=@{TUE_1530 + 65}\\nInvocationID={invocation}\\n" > "{s}"; exit 0'
        ),
    )
    out = (
        messages
        if isinstance(messages, str)
        else "".join(
            json.dumps({"__CURSOR": f"s=1;i={i}", "MESSAGE": m}) + "\n"
            for i, m in enumerate(messages)
        )
    )
    stderr = "Failed to open journal: Permission denied\n" if rc else ""
    host.on("journalctl", "--sync", "")
    host.on(
        "journalctl",
        f"*_SYSTEMD_INVOCATION_ID={INVOCATION}*",
        out,
        rc=rc,
        stderr=stderr,
    )
    return host


def _reads(host: Host) -> list[str]:
    return [a for _, a, _ in host.calls("journalctl") if "_SYSTEMD_INVOCATION_ID=" in a]


def test_the_backup_runs_own_log_is_shown_by_its_invocation(host):
    _logged(host, ["starting dump", "uploaded gs://bucket/app-20260929.dump (12 MB)"])
    out = host.recover()
    [b] = out["backup"]
    assert b["ok"] is True
    assert b["journal"] == {
        "invocation": INVOCATION,
        "lines": ["starting dump", "uploaded gs://bucket/app-20260929.dump (12 MB)"],
        "more": False,
        "not_read": None,
    }
    # On screen, where the owner reads the next line from.
    assert "uploaded gs://bucket/app-20260929.dump (12 MB)" in host.result.stderr
    first = out["next"][0]
    assert first.startswith("Confirm the object app-backup.service wrote")
    assert "backup[0].journal" in first
    assert "not proof that the object is off the node" in first
    assert "redacted by name only" in first
    # Only the lines from the run it watched, read as systemd keyed them.
    [args] = _reads(host)
    assert f"_SYSTEMD_INVOCATION_ID={INVOCATION}" in args.split()
    assert "UNIT=app-backup.service" not in args.split()


def test_the_journal_is_synced_before_the_run_is_read(host):
    # CR 2801: journald stores a stream's last line asynchronously, and a
    # oneshot's start returns when it exits.
    _logged(host, ["uploaded gs://bucket/app-1"])
    host.recover()
    calls = [a for _, a, _ in host.calls("journalctl")]
    sync = calls.index("--sync")
    assert sync < calls.index(_reads(host)[0])


def test_an_entry_is_one_line_and_more_counts_entries(host):
    # CR 2803: 20 entries, one of them two lines, are all shown, whole.
    msgs = [f"entry {i}" for i in range(1, 20)] + ["wrote\ngs://bucket/app-1\tdone"]
    _logged(host, msgs)
    j = host.recover()["backup"][0]["journal"]
    assert j["more"] is False and len(j["lines"]) == 20
    assert j["lines"][-1] == "wrote gs://bucket/app-1 done"


def test_a_long_log_keeps_its_last_entries_and_says_so(host):
    _logged(host, [f"line {i}" for i in range(1, 22)])
    [b] = host.recover()["backup"]
    j = b["journal"]
    assert j["more"] is True
    assert j["lines"] == [f"line {i}" for i in range(2, 22)]
    assert "line 1\n" not in host.result.stderr and "line 21\n" in host.result.stderr


def test_quotes_and_backslashes_read_as_written(host):
    _logged(host, ['said "done" to C:\\backups\\app', [0, 37, 92, 159, 146, 65]])
    j = host.recover()["backup"][0]["journal"]
    assert j["lines"] == ['said "done" to C:\\backups\\app', "%\\??A"]


# systemd 255.4's own output (ubuntu:24.04, a timer's oneshot), verbatim:
# the keys in a different order each entry, and a message holding a control
# byte or invalid UTF-8 as an array of its bytes (CR 2803).
REAL_255 = (
    '{"MESSAGE":"say \\"quoted\\" and back\\\\slash and a\\ttab here","_BOOT_ID":"55da67bb18cf4cfa9b30d0a888acf477","__CURSOR":"s=bd159c266b894b709c9060a15e905552;i=e70;b=55da67bb18cf4cfa9b30d0a888acf477;m=414308fe0d;t=660fc1faf451b;x=1453a1b65ebc684","__MONOTONIC_TIMESTAMP":"280297537037","__REALTIME_TIMESTAMP":"1795485839869211","__SEQNUM":"3696","__SEQNUM_ID":"bd159c266b894b709c9060a15e905552"}\n'
    '{"__MONOTONIC_TIMESTAMP":"280297537037","__SEQNUM_ID":"bd159c266b894b709c9060a15e905552","__REALTIME_TIMESTAMP":"1795485839869211","__SEQNUM":"3697","_BOOT_ID":"55da67bb18cf4cfa9b30d0a888acf477","MESSAGE":"unicode café ✓ and a / slash","__CURSOR":"s=bd159c266b894b709c9060a15e905552;i=e71;b=55da67bb18cf4cfa9b30d0a888acf477;m=414308fe0d;t=660fc1faf451b;x=b3477d4474c0b8bc"}\n'
    '{"__SEQNUM":"3698","_BOOT_ID":"55da67bb18cf4cfa9b30d0a888acf477","__REALTIME_TIMESTAMP":"1795485839869211","MESSAGE":[98,97,100,32,98,121,116,101,115,32,255,254,32,104,101,114,101],"__SEQNUM_ID":"bd159c266b894b709c9060a15e905552","__MONOTONIC_TIMESTAMP":"280297537037","__CURSOR":"s=bd159c266b894b709c9060a15e905552;i=e72;b=55da67bb18cf4cfa9b30d0a888acf477;m=414308fe0d;t=660fc1faf451b;x=460bc6b94ab5181d"}\n'
    '{"__SEQNUM":"3699","_BOOT_ID":"55da67bb18cf4cfa9b30d0a888acf477","__CURSOR":"s=bd159c266b894b709c9060a15e905552;i=e73;b=55da67bb18cf4cfa9b30d0a888acf477;m=414308fe0d;t=660fc1faf451b;x=c053b8b62f58ed32","__MONOTONIC_TIMESTAMP":"280297537037","__REALTIME_TIMESTAMP":"1795485839869211","MESSAGE":[97,110,32,101,115,99,97,112,101,32,27,91,51,49,109,114,101,100,27,91,48,109,32,115,101,113,117,101,110,99,101],"__SEQNUM_ID":"bd159c266b894b709c9060a15e905552"}\n'
    '{"MESSAGE":"+ export AWS_SECRET_ACCESS_KEY=abc123secret","__MONOTONIC_TIMESTAMP":"280297537037","__SEQNUM_ID":"bd159c266b894b709c9060a15e905552","_BOOT_ID":"55da67bb18cf4cfa9b30d0a888acf477","__SEQNUM":"3700","__CURSOR":"s=bd159c266b894b709c9060a15e905552;i=e74;b=55da67bb18cf4cfa9b30d0a888acf477;m=414308fe0d;t=660fc1faf451b;x=94b7637e0bf1b4d7","__REALTIME_TIMESTAMP":"1795485839869211"}\n'
    '{"__REALTIME_TIMESTAMP":"1795485839869211","_BOOT_ID":"55da67bb18cf4cfa9b30d0a888acf477","__MONOTONIC_TIMESTAMP":"280297537037","__CURSOR":"s=bd159c266b894b709c9060a15e905552;i=e75;b=55da67bb18cf4cfa9b30d0a888acf477;m=414308fe0d;t=660fc1faf451b;x=56e89034d65e9b4e","__SEQNUM_ID":"bd159c266b894b709c9060a15e905552","MESSAGE":"rclone copy /x https://user:pw@host.example/bucket","__SEQNUM":"3701"}\n'
    '{"__SEQNUM_ID":"bd159c266b894b709c9060a15e905552","__SEQNUM":"3702","_BOOT_ID":"55da67bb18cf4cfa9b30d0a888acf477","__REALTIME_TIMESTAMP":"1795485839869211","__CURSOR":"s=bd159c266b894b709c9060a15e905552;i=e76;b=55da67bb18cf4cfa9b30d0a888acf477;m=414308fe0d;t=660fc1faf451b;x=d4675d03856f1c7f","__MONOTONIC_TIMESTAMP":"280297537037","MESSAGE":"wrote object gs://bucket/app-20261124.tar.zst"}\n'
)


def test_systemd_255s_own_json_reads_as_the_unit_wrote_it(host):
    _logged(host, REAL_255)
    out = host.recover()
    j = out["backup"][0]["journal"]
    assert j["more"] is False
    assert j["lines"] == [
        'say "quoted" and back\\slash and a tab here',
        "unicode caf?? ??? and a / slash",
        "bad bytes ?? here",
        "an escape red sequence",
        "+ export AWS_SECRET_ACCESS_KEY=<redacted>",
        "rclone copy /x https://user:<redacted>@host.example/bucket",
        "wrote object gs://bucket/app-20261124.tar.zst",
    ]
    assert "abc123secret" not in host.result.stdout + host.result.stderr
    # A message over 4096 bytes is null without --all.
    assert "--all" in _reads(host)[0].split()


def test_a_long_message_is_decoded_redacted_then_cut(host):
    _logged(host, [[120] * 5000, "token=" + "s" * 3000 + " --password hunter2"])
    lines = host.recover()["backup"][0]["journal"]["lines"]
    assert lines[0] == "x" * 500
    assert lines[1] == "token=<redacted>"


def test_a_value_the_cap_cuts_is_redacted_from_what_s_left(host):
    # #710: a byte array is decoded to BJ_TAKE bytes, then redacted. A name
    # before the cap whose value crosses it has what's left redacted, and a
    # name past the cap is never seen, nor is its value.
    head = b"\x1b[1mtoken=" + b"s" * 1900 + b" --password "
    _logged(host, [list(head + b"zq9" * 40 + b" --secret=zq9 tail")])
    [line] = host.recover()["backup"][0]["journal"]["lines"]
    assert line == "token=<redacted> --password <redacted>"
    assert "zq9" not in host.result.stdout + host.result.stderr


def test_a_log_line_cant_put_an_escape_on_the_screen(host):
    _logged(host, ["\x1b[2Jcleared " + "x" * 600])
    [b] = host.recover()["backup"]
    [line] = b["journal"]["lines"]
    assert line.startswith("?[2Jcleared x") and len(line) <= 500
    assert "\x1b" not in host.result.stderr


SECRETS = ("abc123SECRET", "pw123", "deadbeefsig", "AKIAEXAMPLE")


def test_a_secret_the_run_logs_is_redacted_by_name(host):
    # CR 2796: a set -x script, rclone's URL, a presigned URL.
    _logged(
        host,
        [
            "+ export AWS_SECRET_ACCESS_KEY=abc123SECRET",
            "Transferred: https://backup:pw123@host.example/app/",
            "uploaded https://s3.example/b/o?X-Amz-Credential=AKIAEXAMPLE&X-Amz-Signature=deadbeefsig&x=1",
            "wrote gs://bucket/app-20260929.dump (12 MB)",
        ],
    )
    out = host.recover()
    lines = out["backup"][0]["journal"]["lines"]
    for secret in SECRETS:
        assert secret not in host.result.stdout and secret not in host.result.stderr
    assert lines[0] == "+ export AWS_SECRET_ACCESS_KEY=<redacted>"
    assert lines[1] == "Transferred: https://backup:<redacted>@host.example/app/"
    assert "X-Amz-Signature=<redacted>" in lines[2] and "&x=1" in lines[2]
    # A line with no secret reads as written.
    assert lines[3] == "wrote gs://bucket/app-20260929.dump (12 MB)"


def test_xtrace_quoting_and_run_on_names_are_redacted(host):
    # CR 2813: xtrace quotes a word whose value needs it, a quoted value
    # spans words, and an environment name runs its secret word on.
    _logged(
        host,
        [
            "+ export 'DB_PASSWORD=p@zq9!w0rd'",
            "+ PGPASSWORD=zq9 psql -h db",
            "run --password 'a zq9 c' --region us",
            "+ export DB_PASSWORD='x zq9' NEXT=1",
            "+ export MONKEY=banana NO_TOKEN=1",
        ],
    )
    lines = host.recover()["backup"][0]["journal"]["lines"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert lines == [
        "+ export 'DB_PASSWORD=<redacted>'",
        "+ PGPASSWORD=<redacted> psql -h db",
        "run --password <redacted> --region us",
        "+ export DB_PASSWORD=<redacted> NEXT=1",
        "+ export MONKEY=banana NO_TOKEN=1",
    ]


def test_a_byte_array_keeps_its_words_apart_and_drops_csi(host):
    # CR 2813: a tab or line break decoded as ? joined a name to the text
    # around it, and so did a colour sequence.
    _logged(
        host,
        [
            list(b"rclone\t--s3-secret-access-key\tzq9SEKRET"),
            list(b"\x1b[1m--password zq92\x1b[0m done"),
            list(b"a\x1bb \x1b[38;5;196mred\x1b[m\r\n"),
        ],
    )
    lines = host.recover()["backup"][0]["journal"]["lines"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert lines == [
        "rclone --s3-secret-access-key <redacted>",
        "--password <redacted> done",
        "a b red",
    ]


@pytest.mark.parametrize(
    "raw, shown",
    [
        # CR 2813's follow-up: a CSI takes only parameter bytes and a final
        # that can't start a name, so neither form eats a name's first byte.
        (b"\x1b[ --password=zq9", "--password=<redacted>"),
        (b"\x1b[password=zq9", "password=<redacted>"),
        (b"\x1b[--token zq9", "--token <redacted>"),
        # Any other escape or control byte is a space, never a join.
        (b"\x1b(B DB_PASSWORD=zq9", "(B DB_PASSWORD=<redacted>"),
        (b"a\x07DB_PASSWORD=zq9", "a DB_PASSWORD=<redacted>"),
        (b"\x1b[0mok\x1b[1;31m --secret=zq9\x1b[m", "ok --secret=<redacted>"),
    ],
)
def test_an_escape_never_eats_or_joins_a_name(host, raw, shown):
    _logged(host, [list(raw)])
    [line] = host.recover()["backup"][0]["journal"]["lines"]
    assert line == shown
    assert "zq9" not in host.result.stdout + host.result.stderr


@pytest.mark.parametrize("line, shown", QUOTE_ROWS)
def test_the_backup_log_tracks_a_value_s_quotes_as_a_shell_does(host, line, shown):
    # #707: the same table as live_args', as a set -x trace logs it.
    _logged(host, [line])
    [got] = host.recover()["backup"][0]["journal"]["lines"]
    assert got == shown
    assert "zq9" not in host.result.stdout + host.result.stderr


PEM = [
    "+ export 'SSH_PRIVATE_KEY=-----BEGIN PRIVATE KEY-----",
    "zq9AAAAB3NzaC1",
    "zq9bBBBB",
    "-----END PRIVATE KEY-----'",
]


def test_a_multi_line_secret_is_dropped_through_its_closing_quote(host):
    # CR 2816: set -x logs a value with line breaks one entry a line, and
    # each entry was redacted on its own, so the key's body showed. The
    # quote a line leaves open carries into the run's next entries: they're
    # dropped, marked once, through the one that closes it.
    _logged(host, ["++ cat k.pem", *PEM, "uploaded gs://bucket/app-1"])
    j = host.recover()["backup"][0]["journal"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert j["lines"] == [
        "++ cat k.pem",
        "+ export 'SSH_PRIVATE_KEY=<redacted> <...>",
        "uploaded gs://bucket/app-1",
    ]
    # CR 2837: an entry wasn't shown.
    assert j["more"] is True


def test_the_line_closing_a_secret_s_quote_shows_what_follows_it(host):
    _logged(host, [*PEM[:-1], PEM[-1] + " && echo zq-done"])
    lines = host.recover()["backup"][0]["journal"]["lines"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert lines == ["+ export 'SSH_PRIVATE_KEY=<redacted> <...>", "&& echo zq-done"]


def _past_cut(pad: int, lead: str = "+ export A=") -> list:
    # #718's table: the secret's quote opens PAD bytes into the entry.
    return [
        lead + "a" * pad + " 'KEY=-----BEGIN PRIVATE KEY-----",
        "zq9SECRETBODY",
        "-----END PRIVATE KEY-----'",
        "after",
    ]


@pytest.mark.parametrize("pad", [100, 2100, 30000])
@pytest.mark.parametrize("form", ["string", "bytes"])
def test_a_quote_opened_past_the_cut_still_drops_the_next_entries(host, pad, form):
    # #718: only the first BJ_TAKE bytes are redacted, so a quote opened
    # past them was never carried, and the key's body showed. The rest of a
    # cut entry is read for its quote state only.
    entries = _past_cut(pad)
    if form == "bytes":
        entries = [list(e.encode()) for e in entries]
    _logged(host, entries)
    j = host.recover()["backup"][0]["journal"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert "END PRIVATE" not in host.result.stdout + host.result.stderr
    assert j["lines"][-1] == "after" and len(j["lines"]) == 2
    assert j["more"] is True


def test_a_byte_array_is_read_for_quotes_to_its_bound_whatever_its_digits(host):
    # A byte is written as up to 3 digits and a separator ("120, "), so the
    # array is read to RS_SCAN_MAX values, not to 4 characters a value.
    first = "x" * 30000 + " 'KEY=-----BEGIN PRIVATE KEY-----"
    rest = ["zq9SECRETBODY", "-----END PRIVATE KEY-----'", "after"]
    _logged(host, [list(e.encode()) for e in [first, *rest]])
    j = host.recover()["backup"][0]["journal"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert j["lines"][-1] == "after" and len(j["lines"]) == 2


@pytest.mark.parametrize(
    "first",
    [
        # A quoted span that crosses the cut and closes past it: the scan
        # reads the entry from its start, as a shell does.
        "+ curl -d '" + "a" * 2100 + "' 'KEY=-----BEGIN PRIVATE KEY-----",
        # Prose's apostrophe before the cut: read from the cut too.
        "note: it's " + "a" * 2100 + " KEY='-----BEGIN PRIVATE KEY-----",
        # xtrace's '\'' inside a value stays inside it.
        "+ export B='it'\\''s " + "a" * 2100 + "' 'KEY=-----BEGIN PRIVATE KEY-----",
        # A JSON-escaped double quote, and $'..'.
        '+ printf "%s" "' + "a" * 2100 + "\" $'KEY=-----BEGIN PRIVATE KEY-----",
    ],
    ids=["crossing", "prose", "xtrace-escaped", "json-and-ansi-c"],
)
def test_the_quote_past_the_cut_is_read_as_a_shell_reads_it(host, first):
    _logged(host, [first, "zq9SECRETBODY", "-----END PRIVATE KEY-----'", "after"])
    j = host.recover()["backup"][0]["journal"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert j["lines"][-1] == "after" and len(j["lines"]) == 2


def test_a_benign_quote_past_the_cut_drops_entries_through_a_command(host):
    # #718's cost: past the cut, a quote is read with no name before it, so
    # a benign one drops the entries after it, marked, through the one that
    # closes it or the next line set -x starts.
    _logged(
        host,
        [
            "x" * 2100 + " it's done",
            "uploaded gs://bucket/app-1",
            "+ echo done",
            "after",
        ],
    )
    j = host.recover()["backup"][0]["journal"]
    assert j["lines"] == ["x" * 500, "+ echo done", "after"]
    assert j["more"] is True


def test_a_cut_entry_whose_quotes_close_drops_nothing(host):
    _logged(host, ["x" * 2100 + " 'a' \"b\" 'it'\\''s'", "uploaded gs://bucket/app-1"])
    j = host.recover()["backup"][0]["journal"]
    assert j["lines"] == ["x" * 500, "uploaded gs://bucket/app-1"]
    assert j["more"] is False


def test_a_secret_opened_before_the_last_entries_still_drops_its_body(host):
    # The entries shown are the last BJ_MAX the redaction left, read from a
    # wider window, so a key longer than BJ_MAX lines can't show its tail.
    body = [f"zq9{i:02}AAAA" for i in range(30)]
    _logged(host, [PEM[0], *body, PEM[-1], "uploaded gs://bucket/app-1"])
    j = host.recover()["backup"][0]["journal"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert j["lines"] == [
        "+ export 'SSH_PRIVATE_KEY=<redacted> <...>",
        "uploaded gs://bucket/app-1",
    ]


def test_an_xtrace_command_starts_from_no_quote(host):
    # CR 2834: an odd quote inside a program's own secret left a quote open,
    # and the key's opening quote then read as its close, showing the body.
    # A line set -x starts (+ , ++ ) begins a command: no quote is open.
    _logged(host, ["connecting --password=Ab'cd", "uploading", *PEM, "done"])
    j = host.recover()["backup"][0]["journal"]
    assert "zq9" not in host.result.stdout + host.result.stderr
    assert j["lines"] == [
        "connecting --password=<redacted> <...>",
        "+ export 'SSH_PRIVATE_KEY=<redacted> <...>",
        "done",
    ]
    assert j["more"] is True


@pytest.mark.parametrize(
    "line, shown",
    [
        # CR 2840 A: a log line's URL crosses a space only inside quotes, so
        # an option's value with an @ isn't read as a URL's userinfo.
        (
            "curl https://h --password=zq9@h/zq9b' after",
            "curl https://h --password=<redacted> <...>",
        ),
        (
            "see https://h and then mail me@x.org/foo",
            "see https://h and then mail me@x.org/foo",
        ),
        # C: a quote closed mid-word keeps the base's rule.
        ("--password 'zq9 zq9b';--token 'zq9c zq9d'", "--password <redacted>"),
    ],
)
def test_the_oracle_s_log_leaks_stay_redacted(host, line, shown):
    _logged(host, [line])
    [got] = host.recover()["backup"][0]["journal"]["lines"]
    assert got == shown
    assert "zq9" not in host.result.stdout + host.result.stderr


@pytest.mark.parametrize(
    "line, shown",
    [
        # #712's forms, as a set -x trace or a tool logs them.
        (
            "+ curl -sf -H 'Authorization: Bearer zq9' https://h/x",
            "+ curl -sf -H 'Authorization: Bearer <redacted>' https://h/x",
        ),
        (
            '+ curl -H "X-Api-Key: zq9" -d \'{"token": "zq9b"}\' https://h',
            '+ curl -H "X-Api-Key: <redacted>" -d \'{"token": "<redacted>"}\' https://h',
        ),
        (
            'config {"password": "zq9", "user": "u"}',
            'config {"password": "<redacted>", "user": "u"}',
        ),
        # A header with no quote runs to the line's end.
        (
            "request: Authorization: Bearer zq9 zq9b",
            "request: Authorization: Bearer <redacted>",
        ),
        ("vault: token: zq9 issued", "vault: token: <redacted> issued"),
        # Kept: a prompt, prose.
        ("Enter password:", "Enter password:"),
        (
            "rejected: missing Authorization header",
            "rejected: missing Authorization header",
        ),
        # CR 2867: glued to the colon. An unquoted header runs to the
        # line's end, its URL too.
        (
            "+ curl -fsS -H X-Api-Key:zq9 https://h/health",
            "+ curl -fsS -H X-Api-Key:<redacted>",
        ),
        (
            "+ curl -H 'Authorization:Bearer zq9' https://h",
            "+ curl -H 'Authorization:Bearer <redacted>' https://h",
        ),
        ("login password:zq9 ok", "login password:<redacted> ok"),
    ],
)
def test_the_backup_log_redacts_a_json_key_a_header_and_a_pair(host, line, shown):
    _logged(host, [line])
    [got] = host.recover()["backup"][0]["journal"]["lines"]
    assert got == shown
    assert "zq9" not in host.result.stdout + host.result.stderr


def test_a_byte_array_message_s_pairs_are_redacted_too(host):
    _logged(host, [list(b"\x1b[1mauth\x1b[0m Authorization: Bearer zq9")])
    [got] = host.recover()["backup"][0]["journal"]["lines"]
    assert got == "auth Authorization: Bearer <redacted>"
    assert "zq9" not in host.result.stdout + host.result.stderr


def test_a_unit_that_didnt_start_a_run_now_shows_no_lines(host):
    # CR 2803: its InvocationID is its last run's, and those lines aren't
    # this run's.
    _logged(host, ["uploaded gs://bucket/app-yesterday"])
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if c[0] != "start -- app-backup.service"
    ]
    host.on("systemctl", "start -- app-backup.service", "")
    (host.state / "backup").write_text(
        f"LoadState=loaded\nResult=success\nExecMainStartTimestamp=@{TUE_1530 - 86400}\n"
        f"ExecMainExitTimestamp=@{TUE_1530 - 86000}\nInvocationID={INVOCATION}\n"
    )
    out = host.recover(rc=1)
    j = out["backup"][0]["journal"]
    assert j["lines"] == [] and j["invocation"] is None
    assert "didn't start a run now" in j["not_read"]
    assert not _reads(host)
    assert "app-yesterday" not in host.result.stderr


FINISHED = "MESSAGE_ID=39f53479d3a045ac8e11786248231fbf"


@pytest.mark.parametrize(
    "ago, found", [(-60, True), (3600, False)], ids=["this-run", "older"]
)
def test_with_no_invocation_from_systemctl_pid_1s_finished_message_names_it(
    host, ago, found
):
    # A systemd 255 container: an unreferenced oneshot can show no
    # InvocationID, while PID 1's "Finished" message carries the one its
    # lines were written under. An older run's message isn't this run's.
    _logged(host, ["uploaded gs://bucket/app-1"], invocation="")
    t = (TUE_1530 - ago) * 10**6
    host.on(
        "journalctl",
        f"*{FINISHED}*",
        f"__CURSOR=s=1\n__REALTIME_TIMESTAMP={t}\nINVOCATION_ID={INVOCATION}\nMESSAGE=Finished app-backup.service.\n\n",
    )
    j = host.recover()["backup"][0]["journal"]
    [q] = [a for _, a, _ in host.calls("journalctl") if FINISHED in a]
    assert "_PID=1" in q.split() and "UNIT=app-backup.service" in q.split()
    if found:
        assert j["invocation"] == INVOCATION and j["lines"] == [
            "uploaded gs://bucket/app-1"
        ]
    else:
        assert j["invocation"] is None and not _reads(host)
        assert "no invocation ID" in j["not_read"]


@pytest.mark.parametrize(
    "rc, invocation, said",
    [
        (1, INVOCATION, "the journal couldn't be read (Failed to open journal"),
        (0, INVOCATION, "the journal holds no line from this run"),
        (0, "", "systemd gave the run no invocation ID"),
    ],
    ids=["unread", "empty", "no-invocation"],
)
def test_a_log_it_cant_read_is_said_and_the_step_still_stands(
    host, rc, invocation, said
):
    _logged(host, [], rc, invocation)
    out = host.recover()
    [b] = out["backup"]
    assert b["ok"] is True and out["verdict"]["ok"] is True
    assert b["journal"]["lines"] == [] and said in b["journal"]["not_read"]
    assert said in out["next"][0]
    if not invocation:
        assert not _reads(host)
        assert b["journal"]["invocation"] is None


def test_a_backup_unit_stands_in_only_for_the_datastores_it_names(host):
    # CR 194: a backup line names what it covers, and whatever none covers
    # is dumped: one unit that copies Postgres leaves Redis to a dump.
    _redis(host)
    _regime(host)
    host.knob(
        PG
        + "datastore redis redis-server\n"
        + "backup app-backup.timer postgresql@16-main\n"
    )
    out = host.recover()
    [b] = out["backup"]
    assert (b["ok"], b["datastores"]) == (True, ["postgresql@16-main.service"])
    assert [d["datastore"] for d in out["dumps"]] == ["redis redis-server.service"]
    assert not host.calls("pg_dump")
    rec = host.record("recovery-point")
    assert "backup app-backup.service postgresql@16-main.service\n" in rec
    assert "dump redis redis-server.service " in rec
    assert "dump postgres" not in rec


# --- a Redis a backup unit ships (#382) ------------------------------------------
# broker's backup ships dump.rdb as it stands, and Redis rewrites it only at
# a save point: without a save first, the recovery point would have been a
# 44-minute-old snapshot, attested as this run's.


def _shipped(
    host: Host, conf: str = "", line: str = "datastore redis redis-server\n"
) -> Host:
    _redis(host, conf=conf)
    _regime(host)
    host.knob(KNOB + line + "backup app-backup.timer redis-server\n")
    return host


def _starts(host: Host) -> list[str]:
    return [a for _, a, _ in host.calls("systemctl") if a.startswith("start ")]


def test_a_redis_a_backup_ships_is_saved_first(host):
    out = _shipped(host).recover()
    [b] = out["backup"]
    assert b["ok"] is True
    assert b["saved_first"] == [
        {"datastore": "redis redis-server.service", "bgsave": "ok", "how": "bgsave"}
    ]
    calls = [(n, a) for n, a, _ in host.calls() if n in ("redis-cli", "systemctl")]
    bgsave = calls.index(("redis-cli", "-h 127.0.0.1 -p 6379 BGSAVE"))
    assert bgsave < calls.index(("systemctl", "start -- app-backup.service"))
    assert out["dumps"] is None


def test_a_save_that_fails_starts_no_backup(host):
    _shipped(host)
    host.cases["redis-cli"] = [
        c for c in host.cases["redis-cli"] if "INFO persistence" not in c[0]
    ]
    host.on("redis-cli", "* INFO persistence", "rdb_bgsave_in_progress:1\r\n")
    out = host.recover("--redis-within", "1", rc=1)
    assert any(
        "didn't end ok (timeout) within 1 s, so the backup would ship an old snapshot"
        in w
        for w in out["verdict"]["why"]
    ), out["verdict"]
    assert _starts(host) == []
    assert not (host.run_dir / "recovery-point").exists()


def _rdb_age(host: Host, seconds: int) -> None:
    rdb = host.tmp / "redis" / "dump.rdb"
    os.utime(rdb, (host.clock - seconds, host.clock - seconds))


@pytest.mark.parametrize(
    "age, ok", [(120, True), (3600, False)], ids=["fresh", "stale"]
)
def test_with_no_login_the_rdb_files_own_time_must_be_recent(host, age, ok):
    _shipped(host, conf=ACL_CONF + f"dir {host.tmp / 'redis'}\n")
    _rdb_age(host, age)
    out = host.recover(rc=0 if ok else 1)
    # No login is tried, so nothing reaches ACL LOG.
    assert host.calls("redis-cli") == []
    [b] = out["backup"]
    [f] = b["saved_first"]
    assert (f["how"], f["rdb"]) == ("file", f"{host.tmp / 'redis'}/dump.rdb")
    if ok:
        assert b["ok"] is True
        assert _starts(host) == ["start -- app-backup.service"]
    else:
        assert any(
            "more than 600 s before this run began, and its backup ships it as it stands"
            in w
            and "SAVE it by hand" in w
            for w in out["verdict"]["why"]
        ), out["verdict"]
        assert _starts(host) == []


def test_with_no_login_and_no_dir_the_rdb_file_cant_be_found(host):
    _shipped(host, conf=ACL_CONF)
    out = host.recover(rc=1)
    assert any("sets no absolute dir" in w for w in out["verdict"]["why"]), out[
        "verdict"
    ]
    assert _starts(host) == []


def test_rdb_within_bounds_the_age_it_takes(host):
    _shipped(host, conf=ACL_CONF + f"dir {host.tmp / 'redis'}\n")
    _rdb_age(host, 3600)
    assert host.recover("--rdb-within", "7200")["backup"][0]["ok"] is True


@pytest.mark.parametrize(
    "lines",
    [
        "backup app-backup.timer postgresql@16-main\nbackup app-backup.service redis-server\n",
        "backup app-backup.timer postgresql@16-main\nbackup app-backup.timer redis-server\n",
    ],
    ids=["timer-and-its-service", "one-unit-twice"],
)
def test_one_backup_unit_on_two_lines_runs_once_for_both(host, lines):
    # CR 197: each line was its own run, and its own --offnode-object.
    _redis(host)
    _regime(host)
    host.knob(PG + "datastore redis redis-server\n" + lines)
    out = host.recover()
    [b] = out["backup"]
    assert b["datastores"] == ["postgresql@16-main.service", "redis-server.service"]
    starts = [a for _, a, _ in host.calls("systemctl") if a.startswith("start ")]
    assert starts == ["start -- app-backup.service"]
    assert out["dumps"] is None
    rec = host.record("recovery-point")
    assert rec.count("backup ") == 1
    assert (
        "backup app-backup.service postgresql@16-main.service redis-server.service\n"
        in rec
    )


def test_a_backup_line_naming_no_declared_datastore_is_refused(host):
    _regime(host)
    host.knob(PG + "backup app-backup.timer postgresql@15-main\n")
    out = host.recover(rc=3)
    assert any(
        "backup app-backup.timer (knob line" in r
        and "names postgresql@15-main.service, which no datastore line declares" in r
        for r in out["refused"]
    ), out["refused"]


# --- a backup that dumps some of a cluster's databases (#480) --------------------
# wslcb's backup unit dumps --database wslcb, and its knob declared wslcb and
# wslcb_test on the cluster that backup line covers: wslcb_test was declared
# and never dumped, by the backup or the recovery point.

TWO = KNOB + "datastore postgres postgresql@16-main app app_test\n"


def _two(host: Host, backup_line: str) -> Host:
    _regime(host)
    host.knob(TWO + backup_line)
    host.on(
        "psql",
        "*-v db=app_test",
        script=f'cat > "{host.state}/psql.in"; echo 2048; exit 0',
    )
    host.on("pg_dump", "-Fc -p 5432 -d app_test", "PGDMP app-test-data\n")
    return host


def test_a_backup_over_a_cluster_of_several_databases_must_say_which_it_takes(host):
    _two(host, "backup app-backup.timer postgresql@16-main\n")
    out = host.recover(rc=3)
    [r] = [r for r in out["refused"] if "#480" in r]
    assert "postgresql@16-main.service, whose datastore lines name app app_test" in r
    # The exact line to write, to be trimmed to the databases it dumps.
    assert "backup app-backup.timer postgresql@16-main:app,app_test" in r
    assert not host.calls("pg_dump")
    assert ("systemctl", "start -- app-backup.service") not in host.calls("systemctl")
    assert not (host.run_dir / "recovery-point").exists()


def test_a_backup_naming_its_databases_leaves_the_rest_to_a_dump(host):
    _two(host, "backup app-backup.timer postgresql@16-main:app\n")
    out = host.recover()
    [b] = out["backup"]
    assert (b["ok"], b["datastores"]) == (True, ["postgresql@16-main.service:app"])
    assert [d["datastore"] for d in out["dumps"]] == [
        "postgres postgresql@16-main.service app_test"
    ]
    assert [a for _, a, _ in host.calls("pg_dump")] == ["-Fc -p 5432 -d app_test"]
    rec = host.record("recovery-point")
    assert "backup app-backup.service postgresql@16-main.service:app\n" in rec
    assert "dump postgres postgresql@16-main.service app_test " in rec
    # The bulk takes it: app by the backup's object, app_test by its sha256.
    sha = out["dumps"][0]["sha256"]
    out = host.run("--offnode-object", "gs://bucket/app-1", "--offnode-sha256", sha)
    assert out["refused"] == []


def test_a_backup_naming_every_database_dumps_none(host):
    _two(host, "backup app-backup.timer postgresql@16-main:app,app_test\n")
    out = host.recover()
    assert out["backup"][0]["datastores"] == [
        "postgresql@16-main.service:app",
        "postgresql@16-main.service:app_test",
    ]
    assert out["dumps"] is None
    assert not host.calls("pg_dump")


@pytest.mark.parametrize(
    "line, refused",
    [
        (
            "backup app-backup.timer postgresql@16-main:app,audit\n",
            "names postgresql@16-main.service:audit, which no datastore postgres line declares",
        ),
        (
            "backup app-backup.timer redis-server:app\n",
            "names databases on redis-server.service, a redis datastore, which has none",
        ),
    ],
    ids=["undeclared-database", "not-postgres"],
)
def test_a_backup_naming_a_database_it_cant_cover_is_refused(host, line, refused):
    _two(host, line)
    host.knob(TWO + "datastore redis redis-server\n" + line)
    out = host.recover(rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert not (host.run_dir / "recovery-point").exists()


def test_dump_takes_dumps_even_with_a_backup_regime(host):
    _regime(host)
    out = host.recover("--dump")
    [b] = out["gate"]["backup_regime"]["backups"]
    assert (b["unit"], b["not_used"]) == ("app-backup.timer", "--dump")
    assert out["backup"] is None
    assert [d["ok"] for d in out["dumps"]] == [True]


def test_a_backup_regime_whose_last_run_failed_isnt_relied_on(host):
    _regime(host, last="exit-code")
    out = host.recover()
    assert (
        "ended in exit-code" in out["gate"]["backup_regime"]["backups"][0]["not_used"]
    )
    assert [d["ok"] for d in out["dumps"]] == [True]


# --- a backup regime after a boot (#459) -------------------------------------------
# A boot resets a unit's state to systemd's initial values: Result=success and
# no ExecMainExitTimestamp. host 6's second run of 2026-10-20 read that as
# "ended in success, so it isn't one to rely on", and dumped Postgres itself,
# though the journal held that morning's successful run.

DEACTIVATED = "7ad2d189f7e94e70a38c781354912448"  # "Deactivated successfully."
FAILED = "d9b373ed55a64feb8242e02dbe79a49c"  # "Failed with result '...'."
EXITED = "98e322203f7a4ed290d09fe03c09fe15"  # "Main process exited, ..."


def _entry(mid: str, ago: int, **fields: str) -> str:
    """One line of systemd's own journal for app-backup.service, AGO seconds
    before the clock."""
    return (
        json.dumps(
            {
                "__REALTIME_TIMESTAMP": str((TUE_1530 - ago) * 10**6),
                "MESSAGE_ID": mid,
                "UNIT": "app-backup.service",
                "_PID": "1",
                **fields,
            }
        )
        + "\n"
    )


def _booted(host: Host, journal: str = "", rc: int = 0) -> Host:
    """The regime, on a host booted since its last run: systemd's state for
    it is reset, and the journal, newest first, is JOURNAL."""
    _regime(host)
    (host.state / "backup").write_text(
        "LoadState=loaded\nResult=success\nExecMainStartTimestamp=\nExecMainExitTimestamp=\n"
    )
    stderr = "Failed to open journal: Permission denied\n" if rc else ""
    host.on("journalctl", "*UNIT=app-backup.service*", journal, rc=rc, stderr=stderr)
    return host


def _last_run_reads(host: Host) -> list:
    """The gate's reads of how the unit's last run ended (#459), not the
    reads of the run it starts (#682)."""
    return [
        c
        for c in host.calls("journalctl")
        if "--output-fields=MESSAGE_ID,UNIT_RESULT" in c[1]
    ]


def _regime_row(out: dict) -> dict:
    [b] = out["gate"]["backup_regime"]["backups"]
    return b


def test_after_a_boot_the_journal_says_the_regime_has_worked(host):
    _booted(host, _entry(DEACTIVATED, 7 * 3600) + _entry(DEACTIVATED, 31 * 3600))
    out = host.recover()
    b = _regime_row(out)
    assert (b["not_used"], b["last_run_from"]) == (None, "journal")
    assert out["backup"][0]["ok"] is True
    assert not host.calls("pg_dump")
    # Only systemd's own lines about the unit: a service can write any
    # MESSAGE_ID it likes, never _PID=1.
    [(_, args, _)] = _last_run_reads(host)
    assert "UNIT=app-backup.service" in args.split() and "_PID=1" in args.split()


@pytest.mark.parametrize(
    "journal, said",
    [
        (
            _entry(FAILED, 7 * 3600, UNIT_RESULT="exit-code")
            + _entry(EXITED, 7 * 3600 + 1, EXIT_CODE="exited", EXIT_STATUS="1")
            + _entry(DEACTIVATED, 31 * 3600),
            "and its last run before it, in the journal, ended in exit-code",
        ),
        (
            _entry(EXITED, 7 * 3600, EXIT_CODE="killed", EXIT_STATUS="TERM")
            + _entry(DEACTIVATED, 31 * 3600),
            "ended in code=killed, status=TERM",
        ),
    ],
    ids=["failed", "killed"],
)
def test_after_a_boot_a_last_run_that_failed_isnt_relied_on(host, journal, said):
    _booted(host, journal)
    out = host.recover()
    why = _regime_row(out)["not_used"]
    assert "since this boot (systemd's state resets at boot)" in why and said in why
    assert "ended in success" not in why
    assert [d["ok"] for d in out["dumps"]] == [True]


@pytest.mark.parametrize(
    "journal, rc, said",
    [
        ("", 0, "and the journal holds none of its runs"),
        # The process line of a run that exited 0 isn't a success: systemd's
        # "Deactivated successfully." is.
        (
            _entry(EXITED, 3600, EXIT_CODE="exited", EXIT_STATUS="0"),
            0,
            "and the journal holds none of its runs",
        ),
        ("", 1, "and its journal couldn't be read (Failed to open journal"),
    ],
    ids=["none", "exit-line-only", "unread"],
)
def test_after_a_boot_no_journal_record_isnt_a_run_to_rely_on(host, journal, rc, said):
    _booted(host, journal, rc)
    # A timer's last trigger alone says it started, not that it worked.
    host.cases["systemctl"].insert(
        0,
        (
            "show*-- app-backup.timer",
            f"Triggers=app-backup.service\nLastTriggerUSec=@{TUE_1530 - 3600}\n",
            0,
            "",
            None,
        ),
    )
    out = host.recover()
    why = _regime_row(out)["not_used"]
    assert why.startswith(
        "app-backup.service's last run isn't recorded since this boot (systemd's state resets at boot)"
    ), why
    assert said in why
    assert [d["ok"] for d in out["dumps"]] == [True]


def test_a_run_since_the_boot_is_read_from_systemd_not_the_journal(host):
    _regime(host)
    out = host.recover()
    assert _regime_row(out)["last_run_from"] == "systemd"
    # The journal is read for the run it starts (#682), never for the last.
    assert not _last_run_reads(host)


def test_an_rdb_copy_redis_check_rdb_cant_read_records_nothing(tmp_path):
    host = _redis(_ready(Host(tmp_path)), check=1)
    out = host.recover(rc=1)
    assert out["dumps"][0]["check_exit"] == 1
    assert any("redis-check-rdb can't read" in w for w in out["verdict"]["why"])
    assert not (host.run_dir / "recovery-point").exists()


def test_a_backup_start_that_runs_nothing_now_records_nothing(host):
    _regime(host)
    # The start returns, and the unit's last run is still yesterday's.
    host.cases["systemctl"].insert(0, ("start -- app-backup.service", "", 0, "", None))
    out = host.recover(rc=1)
    assert any("didn't start a run now" in w for w in out["verdict"]["why"])
    assert not (host.run_dir / "recovery-point").exists()


def test_a_backup_run_that_fails_now_records_nothing(host):
    _regime(host, now="exit-code")
    out = host.recover(rc=1)
    assert out["backup"][0]["ok"] is False
    assert any("Run again with --dump" in w for w in out["verdict"]["why"])
    assert not (host.run_dir / "recovery-point").exists()


def test_a_recovery_point_restarts_nothing(host):
    host.recover()
    assert _changed(host) == []


# --- Qdrant (#367) ------------------------------------------------------------------

QURL = "https://index.example.ts.net:6333"
SNAP = "full-snapshot-2026-10-08.snapshot"


def _tar(name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _first(
    host: Host,
    cmd: str,
    glob: str,
    out: str = "",
    rc: int = 0,
    script: str | None = None,
) -> None:
    """A case ahead of the ones _ready set, which answer anything."""
    host.cases[cmd].insert(0, (glob, out, rc, "", script))


def _qdrant(host: Host, running: str = "true", snapshot: bytes | None = None) -> Host:
    key = host.tmp / "qdrant.key"
    key.write_text("s3cret-key\n")
    key.chmod(0o600)
    host.knob(KNOB + f"datastore qdrant qdrant.service qdrant {QURL} {key}\n")
    storage = host.tmp / "qdrant-storage"
    storage.mkdir()
    (storage / "segment").write_bytes(b"x" * 4096)
    # What docker cp writes: a tar holding the snapshot, itself a tar.
    if snapshot is None:
        snapshot = _tar("collections/a/segment", b"vectors")
    outer = host.tmp / "outer.tar"
    outer.write_bytes(_tar(SNAP, snapshot))
    _first(host, "docker", "inspect -f {{.State.Running}} qdrant", f"{running}\n")
    docker_root = host.tmp / "docker-root"
    docker_root.mkdir(exist_ok=True)
    _first(host, "docker", "info --format {{.DockerRootDir}}", f"{docker_root}\n")
    _first(
        host, "docker", "inspect -f {{range .Config.Env}}*", "QDRANT__LOG_LEVEL=INFO\n"
    )
    _first(
        host,
        "docker",
        "inspect -f {{range .Mounts}}*",
        f"/tls /etc/tls\n/qdrant/storage {storage}\n",
    )
    _first(
        host,
        "docker",
        f"cp qdrant:/qdrant/snapshots/{SNAP} -",
        script=f'cat "{outer}"; exit 0',
    )
    # Each header file curl is handed is kept, to show where the key went.
    keep = f'for a; do case $a in @*) cat "${{a#@}}" >> "{host.state}/headers" ;; esac; done; '
    _first(
        host,
        "curl",
        f"* {QURL}/collections",
        script=keep
        + """echo '{"result":{"collections":[{"name":"b"},{"name":"a"}]},"status":"ok"}'; exit 0""",
    )
    for c, n in (("a", 10), ("b", 20)):
        _first(
            host,
            "curl",
            f"* {QURL}/collections/{c}/points/count",
            f'{{"result":{{"count":{n}}},"status":"ok"}}\n',
        )
    _first(
        host,
        "curl",
        f"*-X POST {QURL}/snapshots?wait=true",
        f'{{"result":{{"name":"{SNAP}","size":1}},"status":"ok"}}\n',
    )
    _first(
        host,
        "curl",
        f"*-X DELETE {QURL}/snapshots/{SNAP}?wait=true",
        '{"result":true}\n',
    )
    return host


def test_qdrant_is_counted_then_snapshotted_out_of_its_container_and_recorded(
    tmp_path,
):
    host = _qdrant(_ready(Host(tmp_path)))
    out = host.recover()
    [d] = out["dumps"]
    path = f"{host.run_dir}/qdrant-{STAMP}.snapshot"
    counts = f"{host.run_dir}/qdrant-counts-{STAMP}.txt"
    assert (d["path"], d["snapshot"], d["copy_exit"], d["tar_exit"]) == (
        path,
        SNAP,
        0,
        0,
    )
    assert d["mode"] == "0600"
    assert d["container_copy_deleted"] is True
    assert open(path, "rb").read() == _tar("collections/a/segment", b"vectors")
    assert open(counts).read() == "a 10\nb 20\n"
    record = host.record("recovery-point")
    assert f"dump qdrant qdrant.service {_sha(path)} {path}\n" in record
    assert f"counts qdrant qdrant.service {counts}\n" in record
    # The key reached curl in a header file, never in its arguments.
    assert "api-key: s3cret-key" in (host.state / "headers").read_text()
    assert not [a for _, a, _ in host.calls() if "s3cret" in a]
    gate = out["gate"]["datastores"][0]
    assert gate["snapshots_path"] == "/qdrant/snapshots"
    assert gate["bytes"] >= 4096


def test_the_bulk_accepts_a_qdrant_snapshot_once_attested(tmp_path):
    host = _qdrant(_ready(Host(tmp_path)))
    sha = host.recover()["dumps"][0]["sha256"]
    out = host.run(rc=3)
    assert any("isn't attested off the node" in r for r in out["refused"])
    out = host.run("--offnode-sha256", sha)
    assert out["refused"] == []
    assert (
        out["gate"]["recovery_point"]["dumps"][0]["datastore"]
        == "qdrant qdrant.service"
    )


@pytest.mark.parametrize(
    "setup, refused",
    [
        (lambda h: _qdrant(h, running="false"), "its container qdrant isn't running"),
        (
            lambda h: (
                _qdrant(h)
                .cases["curl"]
                .insert(0, (f"* {QURL}/collections", "", 7, "connection refused", None))
            ),
            "GET https://index.example.ts.net:6333/collections failed (exit 7",
        ),
    ],
)
def test_a_qdrant_it_cant_reach_is_refused(tmp_path, setup, refused):
    host = _ready(Host(tmp_path))
    setup(host)
    out = host.recover(rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert not (host.run_dir / "recovery-point").exists()


def test_a_qdrant_copy_that_isnt_a_tar_records_nothing(tmp_path):
    host = _qdrant(_ready(Host(tmp_path)), snapshot=b"not a tar archive at all" * 40)
    out = host.recover(rc=1)
    assert out["dumps"][0]["tar_exit"] != 0
    assert any("doesn't read as a tar" in w for w in out["verdict"]["why"])
    assert not (host.run_dir / "recovery-point").exists()


def test_a_qdrant_snapshot_counts_twice_where_dockers_root_shares_the_run_disk(
    tmp_path,
):
    # CR 219: the snapshot is written under Docker's root first, then
    # copied out.
    host = _qdrant(_ready(Host(tmp_path)))
    out = host.recover()
    space = out["gate"]["space"]
    assert space["docker_root"] == str(host.tmp / "docker-root")
    assert space["docker_root_shares_run_disk"] is True


def test_a_docker_root_on_another_disk_without_room_is_refused(tmp_path):
    host = _qdrant(_ready(Host(tmp_path)))
    root = host.tmp / "docker-root"
    _first(
        host,
        "df",
        f"-Pk -- {root}",
        "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
        "/dev/vdb 100 99 1 99% /var/lib/docker\n",
    )
    out = host.recover(rc=3)
    assert any(
        f"{root} has 1 KiB free" in r and "the snapshot is written there first" in r
        for r in out["refused"]
    ), out["refused"]
    assert out["gate"]["space"]["docker_root_shares_run_disk"] is False


# --- the floor (CR 587) ----------------------------------------------------------

FLOOR = 131072
DF_HEAD = "Filesystem 1024-blocks Used Available Capacity Mounted on\n"


@pytest.mark.parametrize("avail, ok", [(1024 + FLOOR, True), (1024 + FLOOR - 1, False)])
def test_the_run_disk_keeps_the_floor_besides_the_data(host, avail, ok):
    # The cluster's 1048576 bytes: 1024 KiB of dump, plus the floor.
    _first(host, "df", "-Pk -- *", DF_HEAD + f"/dev/vda1 9999999 1 {avail} 1% /\n")
    if ok:
        out = host.recover()
        assert out["refused"] == []
        assert out["gate"]["space"]["floor_kib"] == FLOOR
        return
    out = host.recover(rc=3)
    assert any(
        f"has {avail} KiB free" in r
        and "the data would take up to 1024 KiB" in r
        and f"{FLOOR} KiB kept free" in r
        for r in out["refused"]
    ), out["refused"]
    assert not host.calls("pg_dump")


@pytest.mark.parametrize("short", [0, 1])
def test_a_docker_root_on_another_disk_keeps_the_floor_besides_the_snapshot(
    tmp_path, short
):
    host = _qdrant(_ready(Host(tmp_path)))
    root = host.tmp / "docker-root"
    [ds] = [d for d in host.recover(approve=False, rc=3)["gate"]["datastores"]]
    snap = (ds["bytes"] + 1023) // 1024
    _first(
        host,
        "df",
        f"-Pk -- {root}",
        DF_HEAD + f"/dev/vdb 99999999 1 {snap + FLOOR - short} 1% /var/lib/docker\n",
    )
    if not short:
        assert host.recover()["refused"] == []
        return
    out = host.recover(rc=3)
    assert any(
        f"{root} has {snap + FLOOR - 1} KiB free" in r and f"{FLOOR} KiB kept free" in r
        for r in out["refused"]
    ), out["refused"]


def test_a_qdrant_snapshot_that_times_out_says_one_may_still_land_inside(tmp_path):
    # CR 223: curl gave up, and Qdrant may not have.
    host = _qdrant(_ready(Host(tmp_path)))
    _first(host, "curl", f"*-X POST {QURL}/snapshots?wait=true", "", rc=28)
    out = host.recover("--qdrant-within", "5", rc=1)
    assert any(
        "may still finish one inside qdrant, under /qdrant/snapshots" in w
        and f"GET {QURL}/snapshots" in w
        for w in out["verdict"]["why"]
    ), out["verdict"]["why"]
    assert not (host.run_dir / "recovery-point").exists()
