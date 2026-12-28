"""patching-hosts' reboot chain: `reboot-chain.sh` (#313, plan step 6a).

In the step 0 round each reboot ran as a detached root script, so the
operator's disconnect couldn't cut it off: the gate again, the restarters
and services stopped, a checkpoint and the data store stopped, the journal
copied last, then an in-guest reboot. wslcb's transient timer fired 41 s
late until AccuracySec=1s. reboot-chain.sh writes that script and launches
it; without --approve it prints the chain for the owner to read.

What this file pins, against the plan's step 6a list:

- the chain's order, by running it against the stubs: the gate, each
  restarter then each service, the checkpoint then each data store, the
  journal's sync and copy, then the reboot;
- the abort when the gate fails at the chain's own start, which stops
  nothing;
- the journal copy comes after every stop, and it and the chain's log are
  root's only;
- every value in the chain is single-quoted, since it runs as root: a
  unit's name is the knob's, and Redis's address and a cluster's port come
  from files the redis and postgres users can write;
- no platform restart appears: the chain's one restart is
  `systemctl reboot`, in-guest.

Beyond that list:

- the chain is printed, the knob's inflight commands verbatim, before
  anything is written, and the approved text is the text that runs;
- it's written at 0700 and launched with --on-active and AccuracySec=1s,
  less the time the gate took, so it fires at the time its span was gated
  from;
- it refuses a run that aborted, a chain that's scheduled, running or
  already ran, a span outside a window or into a quiet range, a package
  manager that's running, and work in flight;
- a chain that aborted at its own start stopped nothing, so it goes again;
- where the knob has an `inflight` line, NEXT names `--delay`, before the
  approval and at the launch (#900): work that starts inside it aborts the
  chain;
- the chain's gate reads a busy host again each second, for up to 60 s,
  logging each busy read, before it aborts, and that minute is in the span
  the launch gates; the launch names when the chain fires and the command
  that shows its outcome (#646: co-status's chain fired into a 60 s sweep,
  aborted, and nobody knew for 70 minutes);
- the chain refuses to start while a package manager runs, since a reboot
  then could cut dpkg off mid-run;
- a journal copy that fails still reboots: by then the services are down;
- a journal copy that wouldn't fit, by `du -sk` of its source against the
  run directory's free space less the floor, is logged and skipped, never
  started, and one whose size or free space can't be read is skipped too
  (#390): a partial copy would fill the disk the host boots from;
- a copy that fails part-way is removed, so no partial copy is left to
  fill the disk before the boot (#390), and one that was made but couldn't
  be read back is kept: it's the shutdown's only record (CR 585);
- only the volatile journal is copied: a persistent one survives the boot;
- Redis is saved first only where its file sets no save points and no
  appendonly, or can't say, and its password stays in its own config file;
- Redis is reached where its unit's own arguments say, over the file's;
- a SAVE Redis refuses is logged, although redis-cli exits 0 on it;
- a running Redis whose address another process listens at, as ss reads it
  with no login, refuses: the chain would check and save that one;
- an ACL'd Redis (#379) passes with no login where its stop persists it,
  needs the knob's user and key file where the chain must save it, never
  has its requirepass tried, and has its key read from the file at the
  stop, in no argv;
- a Redis stopped at the gate is asked again at the stop (CR 240);
- its unit is recorded before it's launched, and one it can't record is
  never launched; a launch that fails removes the record (CR 189);
- where the tmpfiles rule keeps /tmp, nothing is listed as staged, since the
  boot empties nothing (#355).
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.patching_hosts_rig import clean_env as _clean_env
from tests.structural.test_patching_hosts_apply import KNOB, MIN, TUE_1530
from tests.structural.test_patching_hosts_apply import Host as ApplyHost

CHAIN = SKILL / "scripts" / "reboot-chain.sh"
STAMP = "20260929T153000Z"
CLUSTER = (
    "16 main 5432 online postgres /var/lib/postgresql/16/main "
    "/var/log/postgresql/postgresql-16-main.log\n"
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


class Host(ApplyHost):
    STUBBED = (*ApplyHost.STUBBED, "pgrep", "cp", "sync", "du", "df")
    FALLBACKS = {
        **ApplyHost.FALLBACKS,
        # The system's own, unless a case says otherwise (#390).
        "du": 'for d in /usr/bin /bin; do [ -x "$d/du" ] && exec "$d/du" "$@"; done; exit 127',
        "df": 'for d in /bin /usr/bin; do [ -x "$d/df" ] && exec "$d/df" "$@"; done; exit 127',
        "runuser": 'while [ "$#" -gt 0 ] && [ "$1" != -- ]; do shift; done; shift; exec "$@"',
        # Nothing is running, unless a case says so.
        "pgrep": "exit 1",
        "cp": 'exec /bin/cp "$@"',
        "sync": "exit 0",
    }

    def reboot(
        self, *args: str, rc: int = 0, approve: bool = True, took: int = 0
    ) -> dict:
        # The clock reads TOOK seconds on after its first read: the gate's
        # own time.
        read = self.state / "clock-read"
        read.unlink(missing_ok=True)
        self.cases["date"] = [
            (
                "+%s",
                "",
                0,
                "",
                f'if [ -e "{read}" ]; then echo {self.clock + took}; '
                f'else : > "{read}"; echo {self.clock}; fi; exit 0',
            )
        ]
        cmd = ["bash", str(self.scripts / "reboot-chain.sh")]
        cmd += ["--run", str(self.run_dir), "--config", str(self.knob_path)]
        cmd += ["--host", "web-1", "--today", "2026-09-29"]
        if approve:
            cmd.append("--approve")
        self.execute([*cmd, *args], rc)
        return json.loads(self.result.stdout)

    def fire(self, journals: list[str]) -> subprocess.CompletedProcess:
        """Run the launched chain against the stubs, as systemd-run would,
        with JOURNALS in place of the host's journal directories."""
        script = self.run_dir / "reboot-chain.sh"
        text = script.read_text()
        line = "JOURNAL_DIRS='/run/log/journal'"
        assert text.count(line) == 1
        script.write_text(text.replace(line, f"JOURNAL_DIRS='{' '.join(journals)}'"))
        self.log.write_text("")
        self._write_stubs()
        env = _clean_env()
        env["PATH"] = f"{self.bin}:{self._system_path()}"
        env["STUB_LOG"] = str(self.log)
        env["STUB_CASES"] = str(self.tmp / "cases")
        r = subprocess.run(
            ["sh", str(script)], capture_output=True, text=True, env=env, timeout=60
        )
        self.result = r
        return r

    def sequence(self) -> list[str]:
        keep = (
            "pgrep",
            "runuser",
            "systemctl",
            "redis-cli",
            "valkey-cli",
            "journalctl",
            "cp",
            "sync",
        )
        return [f"{n} {a}" for n, a, _ in self.calls() if n in keep]


KNOB_CHAIN = (
    KNOB
    + "service app-web\n"
    + "inflight echo 0\n"
    + "datastore postgres postgresql@16-main app\n"
    + "datastore redis redis-server\n"
)


# A Redis whose file sets no save points and no appendonly, so its stop
# would persist nothing: the chain SAVEs it first, logged in.
REDIS_CONF = 'port 6380\nrequirepass pw-in-the-file\nsave ""\n'


def _ready(host: Host, save: str = "3600 1 300 100") -> Host:
    host.knob(KNOB_CHAIN)
    host.run_dir.mkdir()
    host.run_dir.chmod(0o700)
    host.on("pg_lsclusters", "-h", CLUSTER)
    conf = host.tmp / "redis.conf"
    conf.write_text(REDIS_CONF)
    host.show(
        "redis-server.service",
        ExecStart=f"{{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} ; }}",
        MainPID="4242",
    )
    # Ownership is read from the socket, with no login (#379).
    host.redis_listens()
    s = host.state
    # Asked only where its file can't say: SAVE's password is recorded.
    host.on("redis-cli", "* CONFIG GET save", f"save\n{save}\n")
    host.on("redis-cli", "* CONFIG GET appendonly", "appendonly\nno\n")
    host.on(
        "redis-cli",
        "* SAVE",
        script=f'echo "${{REDISCLI_AUTH:-}}" >> "{s}/auth"; echo OK; exit 0',
    )
    host.on("psql", "*CHECKPOINT", "")
    host.on("journalctl", "*", "")
    host.on("systemctl", "stop -- *", "")
    host.on("systemctl", "reboot", "")
    host.on("systemd-run", "*", "")
    return host


@pytest.fixture
def host(tmp_path) -> Host:
    return _ready(Host(tmp_path))


def _journals(host: Host) -> list[str]:
    src = host.tmp / "journal-src" / "run"
    (src / "abc123").mkdir(parents=True)
    (src / "abc123" / "system.journal").write_text("journal")
    os.chmod(src / "abc123" / "system.journal", 0o640)
    return [str(src), str(host.tmp / "journal-src" / "empty")]


# --- the command line -------------------------------------------------------------


def test_help_names_the_chain_and_the_exit_codes():
    r = subprocess.run(
        ["bash", str(CHAIN), "--help"], capture_output=True, text=True, env=_clean_env()
    )
    assert r.returncode == 0
    for word in (
        # What's left of the delay once the gate has run (step 8).
        "--on-active=<left>",
        "--timer-property=AccuracySec=1s",
        "systemctl reboot",
        "a platform restart is a",
        "  3  refused",
        # A busy gate is read again before the chain aborts (#646).
        "each second, for up to 60 s",
    ):
        assert word in r.stdout, word


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "--run DIR is required"),
        (["--run", "rel/dir"], "absolute path"),
        (["--run", "/x", "--delay", "0"], "--delay and --expect"),
    ],
)
def test_usage_errors_exit_2(args, message):
    r = subprocess.run(
        ["bash", str(CHAIN), *args], capture_output=True, text=True, env=_clean_env()
    )
    assert r.returncode == 2
    assert message in r.stderr


# --- the chain as approved --------------------------------------------------------


def test_without_approve_it_prints_the_chain_and_writes_nothing(host):
    out = host.reboot(approve=False, rc=3)
    assert any("no --approve" in r for r in out["refused"])
    chain = out["chain"]
    assert chain[0] == "#!/bin/sh"
    # The inflight command verbatim, run as the invoking user, never root.
    assert "# knob line 7: echo 0" in [line.strip() for line in chain]
    assert any(
        line.strip().startswith(
            "out=$(runuser -u 'exedev' -- timeout -k 10 60 sh -c 'echo 0'"
        )
        for line in chain
    )
    assert not (host.run_dir / "reboot-chain.sh").exists()
    assert not host.calls("systemd-run")
    # The password stays in Redis's own file.
    assert "pw-in-the-file" not in host.result.stdout + host.result.stderr


def _tmp_rule(host: Host, cleared: str) -> None:
    """Answer tmp_rule from the copied library: the chain reads the real /."""
    lib = host.scripts / "_probe-lib.sh"
    lib.write_text(
        lib.read_text()
        + "\ntmp_rule() { TMP_RULE='d /tmp 1777 root root 30d' "
        + f"TMP_RULE_FILE=/etc/tmpfiles.d/tmp.conf TMP_CLEARED={cleared}; }}\n"
    )


def test_where_the_rule_keeps_tmp_nothing_is_listed_as_staged(host):
    # #355: replicator's 123 paths read as data the boot would lose, on a
    # host whose d rule keeps /tmp.
    _tmp_rule(host, "0")
    out = host.reboot(approve=False, rc=3)
    assert out["tmp"] == {
        "rule": "d /tmp 1777 root root 30d",
        "rule_file": "/etc/tmpfiles.d/tmp.conf",
        "cleared_at_boot": False,
    }
    assert out["tmp_staged"] == []


@pytest.mark.parametrize("cleared, expect", [("1", True), ("", None)])
def test_where_the_boot_empties_tmp_or_it_is_unknown_the_list_stays(
    host, cleared, expect
):
    _tmp_rule(host, cleared)
    (host.tmp / "seen").mkdir()
    host.cases["find"] = [("*", f"{host.tmp}/seen/staged\n", 0, "")]
    host.STUBBED = (*Host.STUBBED, "find")
    out = host.reboot(approve=False, rc=3)
    assert out["tmp"]["cleared_at_boot"] is expect
    assert out["tmp_staged"] == [f"{host.tmp}/seen/staged"]


@pytest.mark.parametrize(
    "files, cleared, rule",
    [
        ({}, "", ""),
        (
            {"usr/lib/tmpfiles.d/tmp.conf": "D /tmp 1777 root root -\n"},
            "1",
            "D /tmp 1777 root root -",
        ),
        # An image's own file overrides Ubuntu's (boldsoftware/exeuntu 120bf12).
        (
            {
                "usr/lib/tmpfiles.d/tmp.conf": "D /tmp 1777 root root -\n",
                "etc/tmpfiles.d/tmp.conf": "d /tmp 1777 root root 30d\n",
            },
            "0",
            "d /tmp 1777 root root 30d",
        ),
        (
            {"etc/systemd/system/local-fs.target.wants/tmp.mount": ""},
            "1",
            "tmp.mount (tmpfs)",
        ),
    ],
)
def test_tmp_rule_reads_whether_the_boot_empties_tmp(tmp_path, files, cleared, rule):
    root = tmp_path / "root"
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    root.mkdir(exist_ok=True)
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'. "{SKILL}/scripts/_probe-lib.sh"; P_ROOT="{root}"; tmp_rule; '
            'printf "%s|%s\\n" "$TMP_CLEARED" "$TMP_RULE"',
        ],
        capture_output=True,
        text=True,
        env=_clean_env(),
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{cleared}|{rule}\n"


def test_the_chains_one_restart_is_an_in_guest_reboot(host):
    chain = host.reboot(approve=False, rc=3)["chain"]
    commands = [line for line in chain if line and not line.startswith("#")]
    assert commands[-1] == "systemctl reboot"
    # Command words only: what the chain says in its log is quoted.
    text = "\n".join(
        re.sub(r"""say ("[^"]*"|'[^']*')""", 'say ""', line) for line in commands
    )
    for word in (
        "ssh ",
        "exe ",
        "curl",
        "shutdown",
        "poweroff",
        "halt",
        "kexec",
        "sysrq",
    ):
        assert word not in text, word
    # The word, not the chain's own file names.
    assert re.findall(r".{0,10}\breboot\b(?!-)", text) == [
        "say reboot",
        "systemctl reboot",
    ]


def test_approved_it_writes_the_chain_at_0700_and_launches_it_detached(host):
    out = host.reboot()
    script = host.run_dir / "reboot-chain.sh"
    assert oct(script.stat().st_mode & 0o777) == "0o700"
    # The approved text is the text that runs.
    assert script.read_text() == "\n".join(out["chain"]) + "\n"
    [launch] = [a for _, a, _ in host.calls("systemd-run")]
    assert launch == (
        f"--unit=patching-hosts-reboot-{STAMP} --on-active=120 "
        f"--timer-property=AccuracySec=1s {script}"
    )
    assert out["launched"]["fires_at"] == "2026-09-29T15:32:00Z"
    assert host.record("reboot-chain.unit") == (
        f"patching-hosts-reboot-{STAMP} 2026-09-29T15:32:00Z\n"
    )
    assert any(f'--post-boot --run "{host.run_dir}"' in n for n in out["next"])


def test_the_launch_names_when_the_chain_fires_and_how_to_read_its_outcome(host):
    # #646: the launch returns once the timer is set, so the session sees a
    # launch, never the outcome. co-status's chain aborted at its gate, and
    # nobody knew for 70 minutes.
    log = host.run_dir / "reboot-chain.log"
    tail = f'sudo tail -n 5 "{log}"'
    out = host.reboot()
    assert out["reboot_chain"]["gate_wait_seconds"] == 60
    assert out["launched"]["outcome"] == tail
    [n] = [n for n in out["next"] if tail in n]
    assert n.startswith("The chain fires at 2026-09-29T15:32:00Z")
    assert "once that has passed" in n
    assert "not wait for the session to drop" in n
    assert "ABORT" in n
    # Before an approval, nothing fires: the command alone.
    out = host.reboot(approve=False, rc=3)
    assert out["launched"] is None
    [n] = [n for n in out["next"] if tail in n]
    assert "fires at" not in n


def _delay_lines(out: dict) -> list[str]:
    return [n for n in out["next"] if "--delay" in n]


def test_a_knob_with_inflight_lines_names_the_delay(host):
    # #900: on co-index a client's batch began 78 s into the 120 s delay, and
    # the chain aborted. NEXT never named --delay, and the owner had approved
    # the chain with 120 s.
    out = host.reboot(approve=False, rc=3)
    [n] = _delay_lines(out)
    assert "in the 120 s before the chain fires" in n
    assert "a shorter --delay" in n
    # At the launch too, for the one after an abort; the default is kept.
    out = host.reboot()
    assert len(_delay_lines(out)) == 1
    [launch] = [a for _, a, _ in host.calls("systemd-run")]
    assert " --on-active=120 " in launch


def test_a_knob_with_no_inflight_line_says_nothing_of_the_delay(host):
    host.knob(KNOB_CHAIN.replace("inflight echo 0\n", ""))
    assert _delay_lines(host.reboot(approve=False, rc=3)) == []
    assert _delay_lines(host.reboot()) == []


def test_the_chain_fires_at_the_time_its_span_was_gated_from(host):
    # The inflight commands took 30 s: the timer gets the 90 s left.
    out = host.reboot(took=30)
    [launch] = [a for _, a, _ in host.calls("systemd-run")]
    assert " --on-active=90 " in launch
    assert out["launched"]["on_active_seconds"] == 90
    assert out["launched"]["fires_at"] == "2026-09-29T15:32:00Z"


def test_a_gate_that_takes_the_whole_delay_schedules_nothing(host):
    out = host.reboot(took=120, rc=1)
    assert not host.calls("systemd-run")
    assert any("the whole --delay of 120 s" in w for w in out["launched"]["why"])
    assert out["launched"]["fires_at"] is None
    assert not (host.run_dir / "reboot-chain.unit").exists()


def test_a_launch_that_fails_schedules_nothing(host):
    host.cases["systemd-run"] = [
        ("*", "", 1, "Failed to start transient timer unit\n", None)
    ]
    out = host.reboot(rc=1)
    assert out["launched"]["exit"] == 1
    assert out["launched"]["fires_at"] is None
    assert not (host.run_dir / "reboot-chain.unit").exists()


def test_a_chain_it_cant_record_is_never_launched(host):
    # CR 189: recorded after the launch, a failed record left a scheduled
    # reboot behind an exit 1 that says nothing is, and out of the
    # earlier-chain gate's sight.
    (host.run_dir / "reboot-chain.unit").mkdir()
    out = host.reboot(rc=1)
    assert not host.calls("systemd-run")
    assert out["launched"]["fires_at"] is None
    assert any(
        "reboot-chain.unit couldn't be written: nothing is scheduled" in w
        for w in out["launched"]["why"]
    )


# --- refusals ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "setup, refused",
    [
        (
            lambda h: (h.run_dir / "steps").write_text(
                "bulk\tok\t1\t1\t1\npostgres\tfailed\t2\t1\t1\n"
            ),
            "the run aborted at postgres",
        ),
        (
            lambda h: (
                (h.run_dir / "reboot-chain.unit").write_text(
                    "x 2026-09-29T15:00:00Z\n"
                ),
                h.on("systemctl", "is-active -- x.timer", "active\n"),
            ),
            "this run's chain, x.timer, is active",
        ),
        # Fired, and stopping services: its timer has elapsed.
        (
            lambda h: (
                (h.run_dir / "reboot-chain.unit").write_text(
                    "x 2026-09-29T15:00:00Z\n"
                ),
                h.on("systemctl", "is-active -- x.service", "active\n"),
            ),
            "this run's chain, x.service, is active",
        ),
        (
            lambda h: (
                (h.run_dir / "reboot-chain.unit").write_text(
                    "x 2026-09-29T15:00:00Z\n"
                ),
                (h.run_dir / "reboot-chain.log").write_text(
                    "2026-09-29T15:02:00Z start\n2026-09-29T15:02:09Z reboot\n"
                ),
            ),
            "ran and didn't end in ABORT",
        ),
        # 120 s of delay and 600 s of boot from 20:55 end at 21:07.
        (
            lambda h: setattr(h, "clock", TUE_1530 + 5 * 3600 + 25 * MIN),
            "isn't wholly inside one window",
        ),
        # From 20:48 the delay and the boot end at 21:00, inside the window,
        # but the gate's minute of re-reads at the chain's start is part of
        # the span too (#646): 21:01.
        (
            lambda h: setattr(h, "clock", TUE_1530 + 5 * 3600 + 18 * MIN),
            "2026-09-29T21:01:00Z (780 s expected), isn't wholly inside one window",
        ),
        # #421: the chain reads a dated window as the bulk does.
        (
            lambda h: h.knob(
                KNOB_CHAIN.replace(
                    "window Tue 15:00-21:00", "window 2026-09-30 15:00-21:00 TS-1"
                )
            ),
            "isn't wholly inside one window",
        ),
        (
            lambda h: h.knob(KNOB_CHAIN + "quiet 15:35-15:40\n"),
            "runs into the quiet range 15:35-15:40",
        ),
        (
            lambda h: h.knob(KNOB_CHAIN.replace("inflight echo 0", "inflight echo 3")),
            'printed "3", not 0',
        ),
        (lambda h: h.on("pgrep", "-x *", "4242\n"), "dpkg or apt is running"),
        (lambda h: h.on("pgrep", "-f *", "4243\n"), "unattended-upgrade is running"),
        (lambda h: h.run_dir.rmdir(), "doesn't exist"),
        (
            lambda h: h.knob(KNOB_CHAIN + "class ephemeral\n"),
            "report-only: class ephemeral",
        ),
        (lambda h: h.cases["pg_lsclusters"].clear(), "pg_lsclusters couldn't be read"),
        # From postgresql.conf, which postgres can write: the chain is root's.
        (
            lambda h: (
                h.cases["pg_lsclusters"].clear(),
                h.on("pg_lsclusters", "-h", CLUSTER.replace(" 5432 ", " 5432;id ")),
            ),
            "port, 5432;id, isn't a number",
        ),
    ],
    ids=[
        "the-run-aborted",
        "already-scheduled",
        "already-running",
        "already-ran",
        "past-the-window",
        "past-the-window-with-the-gates-minute",
        "a-dated-window-on-another-day",
        "into-a-quiet-range",
        "work-in-flight",
        "dpkg-running",
        "unattended-upgrade-running",
        "no-run",
        "report-only",
        "no-cluster",
        "a-port-that-isnt-a-number",
    ],
)
def test_a_chain_it_shouldnt_launch_is_refused(host, setup, refused):
    setup(host)
    out = host.reboot(rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert not host.calls("systemd-run")


# --- the chain, run ---------------------------------------------------------------


def test_the_chain_runs_in_order_and_copies_the_journal_after_every_stop(host):
    host.reboot()
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    seq = host.sequence()
    stops = [i for i, c in enumerate(seq) if c.startswith("systemctl stop -- ")]
    assert [seq[i] for i in stops] == [
        "systemctl stop -- app-healthcheck.timer",
        "systemctl stop -- app-web.service",
        "systemctl stop -- postgresql@16-main.service",
        "systemctl stop -- redis-server.service",
    ]
    # The gate first: no package manager, then the inflight read.
    assert seq[0].startswith("pgrep -x dpkg|apt|apt-get")
    assert seq[2] == "runuser -u exedev -- timeout -k 10 60 sh -c echo 0"
    assert (
        seq.index("runuser -u postgres -- psql -XAtq -p 5432 -d postgres -c CHECKPOINT")
        < stops[2]
    )
    sync = seq.index("journalctl --sync")
    copy = next(i for i, c in enumerate(seq) if c.startswith("cp -a "))
    assert stops[-1] < sync < copy
    assert seq[-2:] == ["sync ", "systemctl reboot"]
    # The copy is root's only: no group or other bits.
    copied = (
        host.run_dir
        / "journal"
        / str(host.tmp / "journal-src" / "run").replace("/", "_")
    )
    f = copied / "abc123" / "system.journal"
    assert f.read_text() == "journal"
    assert f.stat().st_mode & 0o077 == 0
    assert oct((host.run_dir / "journal").stat().st_mode & 0o777) == "0o700"
    log = host.record("reboot-chain.log")
    # It holds the read-back's journal lines.
    assert (host.run_dir / "reboot-chain.log").stat().st_mode & 0o077 == 0
    assert "gate passed" in log
    assert "and read back" in log
    assert "holds no journal: a persistent one survives the boot" in log
    assert log.rstrip().endswith("reboot")


def test_no_value_reaches_the_chain_unquoted(host):
    # A unit's name is the knob's, and Redis's address its own config
    # file's, which the redis user can write. The chain runs as root, so a
    # $( ) in either would too.
    mark = host.tmp / "ran"
    host.knob(KNOB_CHAIN + f"service app-$(id>{mark}-unit)\n")
    (host.tmp / "redis.conf").write_text(
        f'bind 127.0.0.1;id>{mark}-bind\nport 6380\nsave ""\n'
    )
    host.reboot()
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    assert not list(host.tmp.glob("ran-*"))
    seq = host.sequence()
    assert f"systemctl stop -- app-$(id>{mark}-unit).service" in seq
    assert f"redis-cli -h 127.0.0.1;id>{mark}-bind -p 6380 SAVE" in seq


def _ticking(host: Host, step: int = 1) -> Path:
    """The chain's clock, `date +%s`, moved on STEP seconds by each sleep."""
    now = host.state / "now"
    now.write_text(f"{host.clock}\n")
    host.cases["date"] = [("+%s", "", 0, "", f'cat "{now}"; exit 0')]
    host.cases["sleep"] = [
        ("1", "", 0, "", f'echo $(($(cat "{now}") + {step})) > "{now}"; exit 0')
    ]
    return now


def _busy_for(host: Host, reads: int) -> None:
    """An inflight command that prints 1 for READS reads, then 0: a oneshot
    that runs a few seconds. Its gate at the launch reads it free."""
    left = host.tmp / "busy-reads"
    script = host.tmp / "busy.sh"
    script.write_text(
        f'n=$(cat "{left}"); if [ "$n" -gt 0 ]; then echo $((n - 1)) > "{left}"; '
        "echo 1; else echo 0; fi\n"
    )
    left.write_text("0\n")
    host.knob(KNOB_CHAIN.replace("inflight echo 0", f"inflight sh {script}"))
    host.reboot()
    left.write_text(f"{reads}\n")


def test_a_chain_whose_gate_fails_at_its_start_stops_nothing(host):
    count = host.tmp / "in-flight"
    count.write_text("0\n")
    host.knob(KNOB_CHAIN.replace("inflight echo 0", f"inflight cat {count}"))
    host.reboot()
    # Work arrived between the launch and the chain's start, and stayed.
    count.write_text("3\n")
    _ticking(host, step=10)
    r = host.fire(_journals(host))
    assert r.returncode == 1
    assert not [c for c in host.sequence() if c.startswith("systemctl")]
    log = host.record("reboot-chain.log")
    assert "printed: 3. Nothing was stopped." in log


def test_a_gate_busy_for_a_few_seconds_is_waited_out(host):
    # #646: co-status's chain fired as its two 60 s sweeps started, read
    # inflight as 2, and aborted. Each sweep runs about 3 s.
    _busy_for(host, 3)
    _ticking(host)
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    log = host.record("reboot-chain.log")
    busy = [line for line in log.splitlines() if " busy: " in line]
    assert len(busy) == 3
    assert busy[0].endswith(
        "busy: inflight (knob line 7) exited 0 and printed: 1. Read again in 1 s (0 of 60 s)"
    )
    assert "ABORT" not in log
    assert "gate passed" in log
    assert host.sequence()[-1] == "systemctl reboot"


def test_a_package_manager_that_ends_within_the_bound_is_waited_out(host):
    host.reboot()
    _ticking(host)
    left = host.tmp / "pm-reads"
    left.write_text("2\n")
    host.on(
        "pgrep",
        "-f *",
        script=(
            f'n=$(cat "{left}"); [ "$n" -gt 0 ] || exit 1; '
            f'echo $((n - 1)) > "{left}"; echo 4243; exit 0'
        ),
    )
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    log = host.record("reboot-chain.log")
    assert log.count("busy: a package manager is running.") == 2
    assert "gate passed" in log


def test_a_gate_busy_past_its_bound_aborts_with_every_read_logged(host):
    # A long oneshot isn't overridden: past 60 s, the chain stops nothing.
    _busy_for(host, 1000)
    _ticking(host, step=5)
    r = host.fire(_journals(host))
    assert r.returncode == 1
    assert not [c for c in host.sequence() if c.startswith("systemctl")]
    lines = host.record("reboot-chain.log").splitlines()
    busy = [line for line in lines if " busy: " in line]
    # Read at 0, 5, ... 55 s and waited out; the read at 60 s aborts.
    assert len(busy) == 12
    assert busy[-1].endswith("Read again in 1 s (55 of 60 s)")
    assert lines[-2].endswith("the gate still read busy after 60 s and 13 reads")
    assert lines[-1].endswith(
        "ABORT: inflight (knob line 7) exited 0 and printed: 1. Nothing was stopped."
    )


def test_a_clock_that_doesnt_move_still_ends_the_wait(host):
    # Each re-read follows a 1 s sleep, so the reads count the seconds where
    # the clock can't: no clock reading keeps the chain waiting forever.
    _busy_for(host, 1000)
    host.cases["date"] = [("+%s", "", 1, "", None)]
    r = host.fire(_journals(host))
    assert r.returncode == 1
    log = host.record("reboot-chain.log")
    assert log.count(" busy: ") == 60
    assert "the gate still read busy after 60 s and 61 reads" in log


def test_a_chain_that_aborted_goes_again_once_the_gate_passes(host):
    host.reboot()
    host.on("pgrep", "-f *", "4243\n")
    host.fire(_journals(host))
    assert "ABORT: a package manager is running" in host.record("reboot-chain.log")
    # It stopped nothing: once the package manager is done, it goes again.
    host.cases["pgrep"].clear()
    host.clock += 5 * MIN
    out = host.reboot()
    assert out["refused"] == []
    assert out["gate"]["earlier_chain"]["last_line"].endswith("Nothing was stopped.")
    [launch] = [a for _, a, _ in host.calls("systemd-run")]
    assert launch.startswith("--unit=patching-hosts-reboot-20260929T153500Z ")
    assert host.record("reboot-chain.unit").startswith(
        "patching-hosts-reboot-20260929T153500Z "
    )


def test_a_chain_refuses_to_start_while_a_package_manager_runs(host):
    host.reboot()
    host.on("pgrep", "-f *", "4243\n")
    r = host.fire(_journals(host))
    assert r.returncode == 1
    assert not [c for c in host.sequence() if c.startswith("systemctl")]
    assert "ABORT: a package manager is running" in host.record("reboot-chain.log")


def test_only_the_volatile_journal_is_copied(host):
    # A persistent journal survives the boot, and a copy of it, up to
    # journald's 4 GiB cap, would land on the disk the data stores boot from.
    chain = host.reboot(approve=False, rc=3)["chain"]
    assert "JOURNAL_DIRS='/run/log/journal'" in chain
    assert not [
        line
        for line in chain
        if "/var/log/journal" in line and not line.startswith("#")
    ]


def test_a_journal_copy_that_fails_still_reboots(host):
    host.reboot()
    host.on("cp", "*", "", rc=1)
    r = host.fire(_journals(host))
    assert r.returncode == 0
    assert host.sequence()[-1] == "systemctl reboot"
    assert "has no record of its own" in host.record("reboot-chain.log")


# --- the journal copy's free space (#390) -----------------------------------------

# df -P as coreutils 9.4 prints it on noble, with the run directory's
# filesystem's available KiB in the fourth column.
DF_HEAD = "Filesystem     1024-blocks    Used Available Capacity Mounted on\n"


def _df(avail: int) -> str:
    return DF_HEAD + f"/dev/vda1         30298176 9000000 {avail}      30% /\n"


def _copied(host: Host) -> bool:
    return any(c.startswith("cp -a ") for c in host.sequence())


def test_a_journal_copy_that_wouldnt_fit_is_skipped_and_still_reboots(host):
    host.reboot()
    journals = _journals(host)
    host.on("du", f"-sk {journals[0]}", f"524288\t{journals[0]}\n")
    # 524288 KiB to copy, and 600000 free: it fits, but not with the
    # 131072 KiB floor kept, so the boot would start with under 128 MiB.
    host.on("df", "-Pk *", _df(600000))
    r = host.fire(journals)
    assert r.returncode == 0, r.stderr
    assert not _copied(host)
    assert host.sequence()[-1] == "systemctl reboot"
    log = host.record("reboot-chain.log")
    assert f"{journals[0]} holds 524288 KiB" in log
    assert "600000 KiB free" in log
    assert "not copied" in log
    assert "and read back" not in log


def test_a_journal_copy_that_fits_with_the_floor_kept_is_copied(host):
    host.reboot()
    journals = _journals(host)
    host.on("du", f"-sk {journals[0]}", f"524288\t{journals[0]}\n")
    host.on("df", "-Pk *", _df(524288 + 131072))
    r = host.fire(journals)
    assert r.returncode == 0, r.stderr
    assert _copied(host)
    assert "and read back" in host.record("reboot-chain.log")


@pytest.mark.parametrize("unread", ["du", "df"])
def test_a_journal_whose_size_or_free_space_cant_be_read_isnt_copied(host, unread):
    host.reboot()
    journals = _journals(host)
    host.on("du", f"-sk {journals[0]}", f"16\t{journals[0]}\n")
    host.on("df", "-Pk *", _df(10_000_000))
    # A reading that can't be taken: no output, and a failing exit.
    host.cases[unread].insert(0, ("*", "", 1, f"{unread}: cannot read\n", None))
    r = host.fire(journals)
    assert r.returncode == 0, r.stderr
    assert not _copied(host)
    assert host.sequence()[-1] == "systemctl reboot"
    assert "couldn't be read: not copied" in host.record("reboot-chain.log")


def test_a_copy_whose_read_back_fails_is_kept(host):
    # CR 585: the copy is the only record of the shutdown. A read-back that
    # fails says nothing about what was copied, so the copy stays.
    host.reboot()
    journals = _journals(host)
    host.cases["journalctl"].insert(0, ("-D *", "", 1, "journalctl: bad file\n", None))
    r = host.fire(journals)
    assert r.returncode == 0, r.stderr
    target = host.run_dir / "journal" / journals[0].replace("/", "_")
    assert (target / "abc123" / "system.journal").read_text() == "journal"
    log = host.record("reboot-chain.log")
    assert "couldn't be read back: kept" in log
    assert "has no record of its own" not in log
    assert host.sequence()[-1] == "systemctl reboot"


def test_a_journal_copy_that_fails_part_way_is_removed(host):
    host.reboot()
    journals = _journals(host)
    # The copy writes part of the journal, then fails, as a disk filled by
    # something else mid-copy would.
    host.on(
        "cp",
        "*",
        script='for a; do t=$a; done; mkdir -p "$t/abc123"; echo par > "$t/abc123/system.journal"; exit 1',
    )
    r = host.fire(journals)
    assert r.returncode == 0, r.stderr
    target = host.run_dir / "journal" / journals[0].replace("/", "_")
    assert not target.exists()
    assert "has no record of its own" in host.record("reboot-chain.log")
    assert host.sequence()[-1] == "systemctl reboot"


@pytest.mark.parametrize(
    "args, words",
    [
        ("--port 6391", "-h '127.0.0.1' -p '6391'"),
        ("--unixsocket /run/redis/cache.sock", "-s '/run/redis/cache.sock'"),
    ],
)
def test_redis_is_reached_where_its_units_own_arguments_say(host, args, words):
    # Redis takes them over its file's: a second Redis may share the file.
    conf = host.tmp / "redis.conf"
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if "redis-server.service" not in c[0]
    ]
    host.show(
        "redis-server.service",
        ExecStart=f"{{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} {args} ; }}",
        MainPID="4242",
    )
    chain = host.reboot(approve=False, rc=3)["chain"]
    assert any(f"redis-cli {words} SAVE" in line for line in chain)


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
def test_the_chain_reads_the_password_as_redis_does(host, line):
    # Measured on Redis 7.0: each form sets the same password.
    conf = 'port 6380\nsave ""\n' + line.format(pw="pw-in-the-file") + "\n"
    (host.tmp / "redis.conf").write_text(conf)
    host.reboot()
    host.fire(_journals(host))
    assert (host.state / "auth").read_text().split("\n") == ["pw-in-the-file", ""]


def test_a_save_that_took_isnt_logged_as_failed_for_an_auth_warning(tmp_path):
    host = _ready(Host(tmp_path), save="")
    # The file sets a password the server doesn't: redis-cli warns on
    # stderr, and the reply on stdout is OK (measured on 7.0).
    host.cases["redis-cli"] = [c for c in host.cases["redis-cli"] if c[0] != "* SAVE"]
    host.on(
        "redis-cli",
        "* SAVE",
        "OK\n",
        0,
        "AUTH failed: ERR AUTH <password> called without any password configured for the default user.\n",
    )
    host.reboot()
    host.fire(_journals(host))
    log = host.record("reboot-chain.log")
    assert "AUTH failed" in log
    assert "SAVE failed" not in log


def test_a_redis_with_no_file_gets_no_other_redis_password(host):
    host.knob(KNOB_CHAIN + "datastore redis redis-cache\n")
    host.show(
        "redis-cache.service",
        ExecStart='{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server --port 6390 --save "" ; }',
        MainPID="4242",
    )
    host.reboot()
    host.fire(_journals(host))
    # The first Redis's SAVE with its file's password, the second's with
    # none.
    assert (host.state / "auth").read_text().split("\n") == ["pw-in-the-file", "", ""]


@pytest.mark.parametrize(
    "pid, refused", [(999, True), (4242, False)], ids=["another-redis", "its-own"]
)
def test_a_redis_address_that_reaches_another_process_is_refused(host, pid, refused):
    host.redis_listens(pid=pid)
    out = host.reboot(rc=3 if refused else 0)
    hit = any("127.0.0.1:6380 is process 999's (ss)" in r for r in out["refused"])
    assert hit is refused, out["refused"]
    # Ownership takes no login, so it leaves nothing in ACL LOG (#379).
    assert not [a for _, a, _ in host.calls("redis-cli") if "INFO" in a]


@pytest.mark.parametrize("started", [False, True], ids=["still-down", "started-since"])
def test_a_redis_that_isnt_running_is_saved_only_if_it_starts_before_the_chain(
    host, started
):
    # CR 240: one whose stop wouldn't persist it is asked again at the stop.
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if "redis-server.service" not in c[0]
    ]
    conf = host.tmp / "redis.conf"
    host.show(
        "redis-server.service",
        ExecStart=f"{{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} ; }}",
        MainPID="0",
    )
    out = host.reboot()
    assert out["refused"] == []
    assert "if systemctl is-active --quiet 'redis-server.service'; then" in out["chain"]
    if started:
        host.on("systemctl", "is-active --quiet redis-server.service", "")
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    saved = "redis-cli -h 127.0.0.1 -p 6380 SAVE" in host.sequence()
    assert saved is started


def test_the_chain_reads_a_key_in_any_case_after_leading_space(host):
    # Redis takes both (measured on 7.0).
    (host.tmp / "redis.conf").write_text(
        '  Port 6380\n  REQUIREPASS pw-in-the-file\n  SAVE ""\n'
    )
    host.reboot()
    host.fire(_journals(host))
    assert "redis-cli -h 127.0.0.1 -p 6380 SAVE" in host.sequence()
    assert (host.state / "auth").read_text().split("\n") == ["pw-in-the-file", ""]


def test_a_save_redis_refuses_is_logged(tmp_path):
    host = _ready(Host(tmp_path), save="")
    # An error reply, on which redis-cli exits 0 (measured on 7.0).
    host.cases["redis-cli"] = [c for c in host.cases["redis-cli"] if c[0] != "* SAVE"]
    host.on("redis-cli", "* SAVE", "NOAUTH Authentication required.\n")
    host.reboot()
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    assert "SAVE failed: NOAUTH Authentication required." in host.record(
        "reboot-chain.log"
    )
    # The stop goes on: the boot would stop it anyway.
    assert "systemctl stop -- redis-server.service" in host.sequence()


def _valkey(host: Host) -> Host:
    """broker's move (#706): Ubuntu's valkey-server, and valkey-tools'
    valkey-cli with no redis-cli beside it."""
    host.knob(
        KNOB_CHAIN.replace(
            "datastore redis redis-server", "datastore redis valkey-server"
        )
    )
    conf = host.tmp / "redis.conf"
    host.show(
        "valkey-server.service",
        ExecStart=f"{{ path=/usr/bin/valkey-server ; argv[]=/usr/bin/valkey-server {conf} --supervised systemd --daemonize no ; }}",
        MainPID="4242",
    )
    s = host.state
    host.on("valkey-cli", "* CONFIG GET save", "save\n\n")
    host.on("valkey-cli", "* CONFIG GET appendonly", "appendonly\nno\n")
    host.on(
        "valkey-cli",
        "* SAVE",
        script=f'echo "${{REDISCLI_AUTH:-}}" >> "{s}/auth"; echo OK; exit 0',
    )
    host.absent("redis-cli")
    return host


def test_the_chain_saves_a_valkey_with_valkey_cli(host):
    _valkey(host)
    host.reboot()
    assert "redis-cli" not in (host.run_dir / "reboot-chain.sh").read_text()
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    seq = host.sequence()
    assert "valkey-cli -h 127.0.0.1 -p 6380 SAVE" in seq
    assert (host.state / "auth").read_text().split() == ["pw-in-the-file"]
    assert "systemctl stop -- valkey-server.service" in seq


def test_a_valkey_the_chain_must_save_without_valkey_cli_is_refused(host):
    _valkey(host)
    host.absent("valkey-cli")
    out = host.reboot(rc=3)
    assert (
        "datastore redis valkey-server.service: the chain must SAVE it before "
        "its stop, and valkey-cli isn't on PATH" in out["refused"]
    )


@pytest.mark.parametrize(
    "lines, persistence, calls",
    [
        # Its stop persists it: no SAVE, and no login (#379).
        ("save 3600 1\n", "rdb", []),
        ("", "rdb", []),  # no save line keeps Redis's default save points
        ('save ""\nappendonly yes\n', "aof", []),
        ('save ""\n', "none", ["SAVE"]),
        # A later save line adds save points back (measured on 7.0).
        ('save ""\nsave 900 1\n', "rdb", []),
        # An include may set either, so the chain asks at the stop.
        ("include /etc/redis/more.conf\n", "unknown", ["CONFIG GET save"]),
    ],
    ids=["save-points", "default", "aof", "neither", "save-after-none", "include"],
)
def test_redis_is_saved_first_only_where_its_stop_wouldnt_persist_it(
    tmp_path, lines, persistence, calls
):
    host = _ready(Host(tmp_path), save="")
    (host.tmp / "redis.conf").write_text(
        "port 6380\nrequirepass pw-in-the-file\n" + lines
    )
    out = host.reboot()
    assert out["gate"]["datastores"][-1]["persistence"] == persistence
    host.fire(_journals(host))
    seq = [c for c in host.sequence() if c.startswith("redis-cli")]
    pre = "redis-cli -h 127.0.0.1 -p 6380 "
    assert [c for c in seq if c in [pre + w for w in calls]] == [pre + w for w in calls]
    if persistence == "unknown":
        # Asked, and saved since it has neither.
        assert pre + "SAVE" in seq
    if calls:
        # Read from its own file when the chain runs, not written into it.
        assert (host.state / "auth").read_text().split() == ["pw-in-the-file"]
    else:
        assert seq == []
    assert "pw-in-the-file" not in (host.run_dir / "reboot-chain.sh").read_text()


def test_a_redis_without_ss_on_path_is_refused_up_front(host):
    # CR 239: ownership is read from the socket.
    host.absent("ss")
    out = host.reboot(rc=3)
    assert "ss isn't on PATH, and the knob declares a Redis datastore" in out["refused"]


# --- an ACL'd Redis (#379) ---------------------------------------------------------
# broker's Redis runs an aclfile with default off, and its requirepass is a
# password nobody holds: a login as default is refused, and each attempt
# writes an ACL LOG entry the host has to attribute.

ACL_CONF = "port 6380\naclfile /etc/redis/users.acl\nrequirepass nobodys\n"


@pytest.mark.parametrize(
    "lines, persistence", [("appendonly yes\n", "aof"), ("", "rdb")], ids=["aof", "rdb"]
)
def test_an_acld_redis_whose_stop_persists_it_needs_no_login(host, lines, persistence):
    (host.tmp / "redis.conf").write_text(ACL_CONF + lines)
    out = host.reboot()
    assert out["refused"] == []
    assert out["gate"]["datastores"][-1]["persistence"] == persistence
    host.fire(_journals(host))
    # Neither the gate nor the chain logs in.
    assert host.calls("redis-cli") == []
    assert "systemctl stop -- redis-server.service" in host.sequence()


@pytest.mark.parametrize(
    "conf, cause, not_cause",
    [
        (ACL_CONF, "its aclfile sets the users", "user line"),
        # #458: an inline user line, and no aclfile, as host 6's redis.conf.
        (
            "port 6380\nrequirepass nobodys\nuser default on >other ~* +@all\n",
            "a user line in {conf} sets the users",
            "aclfile",
        ),
    ],
    ids=["aclfile", "user-line"],
)
def test_an_acld_redis_the_chain_must_save_needs_a_user_and_key_file(
    host, conf, cause, not_cause
):
    (host.tmp / "redis.conf").write_text(conf + 'save ""\n')
    out = host.reboot(rc=3)
    [why] = [r for r in out["refused"] if "redis-server" in r]
    assert "no save points and no appendonly" in why
    assert cause.format(conf=host.tmp / "redis.conf") in why
    assert not_cause not in why
    assert "datastore redis <unit> <user> <key-file>" in why
    # Its requirepass is never tried: a refused login is an ACL LOG entry.
    assert host.calls("redis-cli") == []


def test_an_acld_redis_that_isnt_running_needs_no_login(host):
    (host.tmp / "redis.conf").write_text(ACL_CONF + 'save ""\n')
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if "redis-server.service" not in c[0]
    ]
    conf = host.tmp / "redis.conf"
    host.show(
        "redis-server.service",
        ExecStart=f"{{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} ; }}",
        MainPID="0",
    )
    assert host.reboot()["refused"] == []
    # CR 240: started since the gate, it's said, since it can't be saved.
    host.on("systemctl", "is-active --quiet redis-server.service", "")
    host.fire(_journals(host))
    assert host.calls("redis-cli") == []
    assert "started since the gate, and its stop may persist nothing" in host.record(
        "reboot-chain.log"
    )


def test_the_chain_saves_as_the_knobs_user_with_its_key_file(host):
    key = host.tmp / "ops.key"
    key.write_text("ops-password\n")
    key.chmod(0o600)
    host.knob(KNOB_CHAIN + f"datastore redis redis-server ops {key}\n")
    (host.tmp / "redis.conf").write_text(ACL_CONF + 'save ""\n')
    out = host.reboot()
    assert out["refused"] == []
    chain = out["chain"]
    assert f"REDISCLI_AUTH=$(cat -- '{key}' 2>/dev/null)" in chain
    assert any(
        "redis-cli --user 'ops' -h '127.0.0.1' -p '6380' SAVE" in line for line in chain
    )
    host.fire(_journals(host))
    assert "redis-cli --user ops -h 127.0.0.1 -p 6380 SAVE" in host.sequence()
    # Read from its file when the chain runs: in no argv, and not in the
    # chain's text.
    assert (host.state / "auth").read_text().split() == ["ops-password"]
    assert "ops-password" not in (host.run_dir / "reboot-chain.sh").read_text()
    assert not [a for _, a, _ in host.calls() if "ops-password" in a]


def test_an_encrypted_credential_is_decrypted_by_systemd_creds(host):
    store = host.tmp / "credstore.encrypted"
    store.mkdir()
    (store / "redis-ops").write_text("ciphertext")
    lib = host.scripts / "_gate-lib.sh"
    text = lib.read_text()
    line = "REDIS_CREDSTORE=/etc/credstore.encrypted/"
    assert text.count(line) == 1
    lib.write_text(text.replace(line, f"REDIS_CREDSTORE={store}/"))
    host.knob(KNOB_CHAIN + f"datastore redis redis-server ops {store}/redis-ops\n")
    (host.tmp / "redis.conf").write_text(ACL_CONF + 'save ""\n')
    chain = host.reboot()["chain"]
    assert (
        f"REDISCLI_AUTH=$(systemd-creds decrypt '{store}/redis-ops' - 2>/dev/null)"
        in chain
    )


def test_a_stopped_redis_whose_key_file_cant_be_read_says_so_at_the_stop(host):
    # CR 243: not "no login", which names the wrong remedy.
    key = f"{host.tmp}/absent.key"
    host.knob(KNOB_CHAIN + f"datastore redis redis-server ops {key}\n")
    (host.tmp / "redis.conf").write_text(ACL_CONF + 'save ""\n')
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if "redis-server.service" not in c[0]
    ]
    conf = host.tmp / "redis.conf"
    host.show(
        "redis-server.service",
        ExecStart=f"{{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} ; }}",
        MainPID="0",
    )
    assert host.reboot()["refused"] == []
    host.on("systemctl", "is-active --quiet redis-server.service", "")
    host.fire(_journals(host))
    log = host.record("reboot-chain.log")
    assert f"its key file {key} can't be read as root" in log
    assert "no login" not in log


def test_a_key_file_root_cant_read_refuses(host):
    host.knob(KNOB_CHAIN + f"datastore redis redis-server ops {host.tmp}/absent.key\n")
    (host.tmp / "redis.conf").write_text(ACL_CONF + 'save ""\n')
    out = host.reboot(rc=3)
    assert any(
        f"its key file {host.tmp}/absent.key can't be read as root" in r
        for r in out["refused"]
    ), out["refused"]


# --- Qdrant (#367) ------------------------------------------------------------------


def _qdrant(host: Host, running: str = "true", active: str = "active") -> Host:
    host.knob(KNOB_CHAIN + "datastore qdrant qdrant.service qdrant https://q:6333 -\n")
    host.show("qdrant.service", ActiveState=active)
    host.cases["docker"].insert(
        0, ("inspect -f {{.State.Running}} qdrant", f"{running}\n", 0, "", None)
    )
    return host


def test_a_qdrants_stop_is_its_clean_shutdown_with_no_checkpoint(host):
    out = _qdrant(host).reboot()
    chain = "\n".join(out["chain"])
    note = chain.index("Its container's stop is Qdrant's clean shutdown")
    assert note < chain.index("systemctl stop -- 'qdrant.service'")
    assert out["gate"]["datastores"][-1] == {
        "unit": "qdrant.service",
        "container": "qdrant",
    }
    r = host.fire(_journals(host))
    assert r.returncode == 0, r.stderr
    stops = [c for c in host.sequence() if c.startswith("systemctl stop -- ")]
    assert stops[-1] == "systemctl stop -- qdrant.service"


@pytest.mark.parametrize(
    "kw, refused",
    [
        ({"running": "false"}, "its container qdrant isn't running"),
        ({"active": "failed"}, "qdrant.service is failed, not active"),
    ],
)
def test_a_qdrant_that_isnt_up_blocks_the_reboot(host, kw, refused):
    out = _qdrant(host, **kw).reboot(rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert not host.calls("systemd-run")
