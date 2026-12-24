"""patching-hosts' gated apply: `apply.sh` (#313, plan step 6).

In the step 0 round every host was patched in the same shape by hand: a
recovery point off the node, a bulk step with the data-store and Docker
packages held, each held group under its own approval with its restarters
stopped, and needrestart held to list mode throughout. apply.sh is that
shape as a script, so each gate is checked rather than remembered.

What this file pins, against the plan's step 6 list:

- each refusal: no --approve, a report-only host, a span that starts inside
  a window but runs past its close, one that starts outside a quiet range
  but runs into it, an inflight count above 0, a missing or mismatched
  --offnode-sha256, one dump of two left unattested, and a backup unit whose
  last successful run predates the recovery point or that lacks
  --offnode-object. A refusal changes nothing;
- the before-versions, recorded root-only;
- the holds: the bulk holds each group's pending packages and never the
  owner's, a held step releases only its own, and `apt-mark showhold` ends
  equal to its recorded value;
- `NEEDRESTART_MODE=l` and `choom -n 0` around unattended-upgrade, even
  through a sudo that resets the environment;
- a failing verdict stops the run, its abort lists the run's own holds, and
  no held step follows it;
- no `systemctl unmask`, `enable` or `reboot`, and no `apt-get remove` or
  `purge`, in a whole run.

Beyond that list, from reading unattended-upgrade 2.9.1 in the exeuntu
image:

- a host whose Automatic-Reboot is true is refused: unattended-upgrade
  reboots by itself, takes no -o, and APT_CONFIG is read before apt.conf.d,
  so nothing passed to it could stop that;
- origins wider than -security are refused without an exception, since the
  security lane would apply them too;
- an unclean `dpkg --audit` before the step is refused;
- the bulk refreshes the host's own lists, which the probe's dry run never
  touches, and a refresh that fails holds nothing;
- exit 0 without "All upgrades installed" or "No packages found" isn't green.

From review (CR 99-124):

- a restarter that isn't a unit on the host is refused: is-active reads a
  missing unit as inactive (systemd 255), so it would never be stopped;
- a dry run that counted nothing, or began more than 24 hours ago, is
  refused, and so is a recovery point whose backup unit the knob doesn't
  declare, that covers a datastore it doesn't name, or that leaves one
  neither dumped nor covered (CR 194);
- an automatic apt run in progress, or a span that meets the range
  apt-daily-upgrade.timer can start in, is refused: that run's
  unattended-upgrade would hold the lock;
- a held step stops its restarters before it releases its group, and one
  that fails before its upgrade starts them again and can run again.

Plan step 8b, from wslcb-licensing-tracker's run: the bulk's span is the rest
of the run, the bulk at three times its dry run, each held step its
selection reaches, and the reboot chain wherever a kernel or a package
owning a file PID 1 maps makes a reboot certain, or PID 1's files can't be
read (#362). #365 widened the maps to what reboot-and-record.md's step 4
reboots for: dbus, logind, each user@ and each datastore unit, every
process in its cgroup.

#556: the factor is the knob's `bulk-factor`, 3 by default, which an owner
whose bulks run past three times their dry run raises for their host. A
fraction is rounded up to the second, and a malformed line makes the host
report-only.

#390, free space: each step is gated on what it writes, read from apt's
metadata (test_patching_hosts_space.py has the reckoning), against apt's
cache and / with a 131072 KiB floor, and against the disk GC's headroom line
where its config is there. A held step is refused before it changes
anything; the bulk, whose figures are right only once it has refreshed the
host's lists, fails after the refresh with nothing held or upgraded, and can
run again. An unreadable or malformed GC config stops a step, and its
absence leaves the space alone to gate.

Each case runs apply.sh from a copy of the skill's scripts, with probe.sh
replaced by a stub that logs its arguments, so the re-probe after a step
never reads the machine running the tests. `date +%s` answers a fixed time.
"""

import calendar
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.patching_hosts_rig import Host as RigHost
from tests.structural.patching_hosts_rig import clean_env as _clean_env
from tests.structural.test_patching_hosts_space import df_row

APPLY = SKILL / "scripts" / "apply.sh"
TODAY = "2026-09-29"
# Tuesday 2026-09-29, 15:30 UTC.
TUE_1530 = calendar.timegm((2026, 9, 29, 15, 30, 0))
MIN = 60
SHA_A = "a" * 64
SHA_B = "b" * 64

KNOB = """class production
posture scheduled
window Tue 15:00-21:00
health curl -sf http://localhost:8000/health
restarter app-healthcheck.timer
"""

SIMULATION = """NOTE: This is only a simulation!
Inst libc6 [2.39-0ubuntu8.5] (2.39-0ubuntu8.6 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [arm64])
Inst postgresql-16 [16.9-0ubuntu0.24.04.1] (16.10-0ubuntu0.24.04.1 Ubuntu:24.04/noble-security [arm64])
Inst libpq5 [16.9-0ubuntu0.24.04.1] (16.10-0ubuntu0.24.04.1 Ubuntu:24.04/noble-security [arm64])
Inst redis-server [5:7.0.15-1build2] (5:7.0.15-1ubuntu0.24.04.1 Ubuntu:24.04/noble-security [arm64])
Inst linux-libc-dev-new (6.8.0-85.85 Ubuntu:24.04/noble-security [arm64])
Conf libc6 (2.39-0ubuntu8.6 Ubuntu:24.04/noble-updates, Ubuntu:24.04/noble-security [arm64])
"""

STUB_PROBE = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${0%/*}/../probe-calls"
echo '{"probe": "stub"}'
"""


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


# apply.sh shows phased updates: unattended-upgrade takes them all (#354).
SIM_ARGS = "-s -o Dir::Log::Planner=/dev/null -o APT::Get::Always-Include-Phased-Updates=true dist-upgrade"
# A step's own change set, which its free-space gate sizes (#390).
SPACE_ARGS = "-s -o Dir::Log::Planner=/dev/null -o APT::Get::Always-Include-Phased-Updates=true install --only-upgrade "
SPACE_SIM = (
    "Inst libc6 [2.39-0ubuntu8.5] (2.39-0ubuntu8.6 Ubuntu:24.04/noble-updates, "
    "Ubuntu:24.04/noble-security [arm64])\n"
)
SPACE_SHOW = (
    "Package: libc6\nInstalled-Size: 12867\nArchitecture: arm64\n"
    "Version: 2.39-0ubuntu8.6\nSize: 2797364\n\n"
)
SPACE_DPKG = "libc6:arm64 12867\n"
# libc6's download, rounded up to KiB; its growth is 0, and its peak all of it.
SPACE_NEED = (2797364 + 1023) // 1024 + 12867 + 131072


class Host(RigHost):
    # The commands a run must never reach, stubbed so a call is seen, and
    # never the machine's own.
    NEVER = ("shutdown", "reboot", "poweroff", "halt", "systemd-run")
    STUBBED = (*RigHost.STUBBED, "date", "sleep", "busctl", "df", *NEVER)
    FALLBACKS = {
        **RigHost.FALLBACKS,
        "date": 'exec /bin/date "$@"',
        "sleep": "exit 0",
        # Plenty free, on one filesystem, unless a case says otherwise: a
        # fallback, so a case a test sets always wins (#390).
        "df": "printf '%s' '" + df_row(1000000, 10**8) + "'; exit 0",
    }

    def __init__(self, tmp_path: Path, **kw):
        super().__init__(tmp_path, **kw)
        self.scripts = tmp_path / "scripts"
        shutil.copytree(SKILL / "scripts", self.scripts)
        (self.scripts / "probe.sh").write_text(STUB_PROBE)
        # The processes' mapped files and the units' cgroups, from the
        # fixture root: PID 1's maps absent, the reboot is unknown, and the
        # bulk's span budgets for it (#362, #365).
        self.pid1_maps = self.root / "proc" / "1" / "maps"
        span_lib = self.scripts / "_span-lib.sh"
        text = span_lib.read_text()
        for line, path in (
            ("PROC_DIR=/proc", self.root / "proc"),
            ("CGROUP_DIR=/sys/fs/cgroup", self.root / "sys" / "fs" / "cgroup"),
            (
                "REBOOT_REQUIRED=/run/reboot-required",
                self.root / "run" / "reboot-required",
            ),
        ):
            assert text.count(f"\n{line}\n") == 1
            text = text.replace(f"\n{line}\n", f"\n{line.split('=')[0]}='{path}'\n")
        span_lib.write_text(text)
        # The disk GC's config, from a fixture: absent unless a test writes it.
        self.gc_conf = tmp_path / "disk-gc.conf"
        lib = self.scripts / "_probe-lib.sh"
        text = lib.read_text()
        line = "\nDISK_GC_CONF=/etc/cannobserv/disk-gc/disk-gc.conf\n"
        assert text.count(line) == 1
        lib.write_text(text.replace(line, f"\nDISK_GC_CONF='{self.gc_conf}'\n"))
        self.run_dir = tmp_path / "run"
        self.dry = tmp_path / "dry"
        self.dry.mkdir()
        (self.dry / "summary").write_text(
            f"began={TUE_1530 - 3600}\nexit=0\ncount=4\nwall_seconds=540\nsecurity_only=1\n"
            "lists_refreshed=1\n"
        )
        (self.dry / "dry-run.log").write_text(
            "Packages that will be upgraded: libc6 libxml2 libssl3t64 postgresql-16 libpq5\n"
        )
        self.state = tmp_path / "state"
        self.state.mkdir()
        self.clock = TUE_1530
        self.owner_holds: list[str] = []

    def unit(self, name: str, state: str = "active") -> "Host":
        """A unit whose state stop and start change, and is-active reads."""
        f = self.state / f"unit.{name}"
        f.write_text(state + "\n")
        self.show(name, LoadState="loaded")
        self.on(
            "systemctl",
            f"is-active -- {name}",
            script=f'cat "{f}"; [ "$(cat "{f}")" = active ]; exit $?',
        )
        self.on("systemctl", f"stop -- {name}", script=f'echo inactive > "{f}"; exit 0')
        self.on("systemctl", f"start -- {name}", script=f'echo active > "{f}"; exit 0')
        return self

    def uu(self, out: str, rc: int = 0, before: str = "") -> "Host":
        """unattended-upgrade -v: runs BEFORE, prints NEEDRESTART_MODE as it
        sees it, then OUT, and exits RC."""
        o = self.state / "uu.out"
        o.write_text(out)
        self.cases["unattended-upgrade"] = [
            (
                "-v",
                "",
                0,
                "",
                f'{before}echo "NEEDRESTART_MODE=${{NEEDRESTART_MODE:-}}"; cat "{o}"; exit {rc}',
            )
        ]
        return self

    def holds(self) -> list[str]:
        f = self.state / "holds"
        return sorted(set(f.read_text().split())) if f.exists() else []

    def run(
        self,
        *args: str,
        rc: int = 0,
        step: str = "bulk",
        approve: bool = True,
        dry: bool = True,
        env: dict | None = None,
    ) -> dict:
        holds = self.state / "holds"
        if not holds.exists():
            holds.write_text("".join(p + "\n" for p in self.owner_holds))
        self.cases["date"] = [("+%s", f"{self.clock}\n", 0, "", None)]
        cmd = ["bash", str(self.scripts / "apply.sh"), "--step", step]
        cmd += ["--run", str(self.run_dir), "--config", str(self.knob_path)]
        cmd += ["--host", "web-1", "--today", TODAY]
        if approve:
            cmd.append("--approve")
        if dry and step == "bulk":
            cmd += ["--dry-run", str(self.dry)]
        self.execute([*cmd, *args], rc, env)
        return json.loads(self.result.stdout)

    def record(self, name: str) -> str:
        return (self.run_dir / name).read_text()


def _ready(host: Host) -> Host:
    """A host a bulk goes green on: every reading answered, nothing in flight."""
    host.knob(KNOB)
    host.apt_config(Reboot="false")
    host.on(
        "apt-config",
        "dump",
        'Unattended-Upgrade::Allowed-Origins:: "${distro_id}:${distro_codename}";\n'
        'Unattended-Upgrade::Allowed-Origins:: "${distro_id}:${distro_codename}-security";\n',
    )
    host.on("dpkg", "--audit", "")
    host.apt_update()
    host.on("apt-get", SIM_ARGS, SIMULATION)
    host.on(
        "dpkg-query",
        "-W",
        "libc6\t2.39-0ubuntu8.5\npostgresql-16\t16.9-0ubuntu0.24.04.1\n",
    )
    host.on("apt-mark", "showauto", "libpq5\n")
    s = host.state
    host.on("apt-mark", "showhold", script=f'sort -u "{s}/holds"; exit 0')
    host.on(
        "apt-mark",
        "hold *",
        script=f'shift; for p; do echo "$p" >> "{s}/holds"; done; exit 0',
    )
    host.on(
        "apt-mark",
        "unhold *",
        script=(
            f'shift; for p; do grep -vxF "$p" "{s}/holds" > "{s}/h" || true; '
            f'mv "{s}/h" "{s}/holds"; done; exit 0'
        ),
    )
    host.uu("Packages that will be upgraded: libc6\nAll upgrades installed\n")
    host.on("curl", "*", "")
    host.unit("app-healthcheck.timer")
    host.on("apt-get", SPACE_ARGS + "*", SPACE_SIM)
    host.on("apt-cache", "show *", SPACE_SHOW)
    host.on(
        "dpkg-query", "-W -f ${Package}:${Architecture} ${Installed-Size}*", SPACE_DPKG
    )
    return host


def space(host: Host, free: int, used: int = 1000000, mount: str = "/") -> Host:
    """FREE KiB on one filesystem holding apt's cache and / (#390)."""
    host.cases["df"] = [("-Pk -- *", df_row(used, free, mount), 0, "", None)]
    return host


@pytest.fixture
def host(tmp_path) -> Host:
    return _ready(Host(tmp_path))


def _changed(host: Host) -> list[str]:
    """Every call that changes the host."""
    out = []
    for name, args, _ in host.calls():
        if (
            (name == "apt-get" and not args.startswith("-s "))
            or (name == "apt-mark" and args.split()[0] in ("hold", "unhold"))
            or name == "unattended-upgrade"
            or (name == "systemctl" and args.split()[0] in ("stop", "start"))
        ):
            out.append(f"{name} {args}")
    return out


# --- the command line -----------------------------------------------------------


def test_help_names_the_steps_the_refusals_and_the_exit_codes():
    r = subprocess.run(
        ["bash", str(APPLY), "--help"], capture_output=True, text=True, env=_clean_env()
    )
    assert r.returncode == 0
    for word in (
        "--approve",
        "--offnode-sha256",
        "--offnode-object",
        "NEEDRESTART_MODE=l choom -n 0",
        "Automatic-Reboot",
        "quiet",
        "inflight",
        "before-versions",
        "  3  refused",
    ):
        assert word in r.stdout, word


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "--step is required"),
        (["--step", "Bulk"], "--step takes bulk"),
        (["--step", "bulk", "--run", "rel/dir"], "absolute path"),
        (
            ["--step", "postgres", "--run", "/x", "--dry-run", "/d"],
            "belong to the bulk",
        ),
        (["--step", "postgres"], "needs --run"),
        (["--step", "bulk", "--offnode-sha256", "abc"], "64 hex digits"),
        (["--step", "bulk", "--health-within", "0"], "--health-within"),
        (["--step", "bulk", "--bogus"], "unknown argument"),
    ],
)
def test_usage_errors_exit_2(args, message):
    r = subprocess.run(
        ["bash", str(APPLY), *args], capture_output=True, text=True, env=_clean_env()
    )
    assert r.returncode == 2
    assert message in r.stderr


# --- refusals ---------------------------------------------------------------------


def test_without_approve_it_refuses_and_changes_nothing(host):
    out = host.run(approve=False, rc=3)
    assert any("no --approve" in r for r in out["refused"])
    # The gate still reads, so the operator sees it before asking the owner.
    assert out["gate"]["span"]["window"]["line"] == 3
    assert _changed(host) == []
    assert not host.run_dir.exists()
    assert out["verdict"] is None


@pytest.mark.parametrize(
    "knob, why",
    [
        (KNOB + "class ephemeral\n", "class ephemeral"),
        (KNOB.replace("posture scheduled\n", ""), "no posture line"),
        (KNOB + "window Tue 25:00-26:00\n", "a malformed line"),
        (KNOB + "bulk-factor 0.5\n", "a malformed line"),  # #556
        (None, "no knob"),
    ],
)
def test_a_report_only_host_is_refused(host, knob, why):
    if knob is None:
        host.knob_path.unlink()
    else:
        host.knob(knob)
    out = host.run(rc=3)
    assert any(r.startswith("report-only:") and why in r for r in out["refused"])
    assert _changed(host) == []


def test_a_span_that_starts_inside_a_window_but_runs_past_its_close_is_refused(host):
    # The run from 20:50 ends at 21:49: the bulk at three times its 540 s dry
    # run plus 300 s of health checks, the postgres step's 840 s, and the
    # reboot chain's 780 s, PID 1's files being unread (#362, #646).
    host.clock = TUE_1530 + 5 * 3600 + 20 * MIN
    out = host.run(rc=3)
    [r] = [r for r in out["refused"] if "window" in r]
    assert "2026-09-29T20:50:00Z to 2026-09-29T21:49:00Z" in r
    assert r.startswith("the run's span (the bulk at 3 times its dry run")
    assert out["gate"]["span"]["window"] is None
    assert _changed(host) == []


# --- #556: the bulk's factor ------------------------------------------------------


@pytest.mark.parametrize(
    "line, factor, bulk, run",
    [
        # The default: the bulk at 3 times its 540 s dry run plus 300 s of
        # health checks, then the postgres step's 840 s and the chain's 780 s.
        ("", 3, 1920, 3540),
        ("bulk-factor 4\n", 4, 2460, 4080),
        ("bulk-factor 2.5\n", 2.5, 1650, 3270),
        # Rounded up to the second: 540 times 3.33 is 1798.2.
        ("bulk-factor 3.33\n", 3.33, 2099, 3719),
        # CR 1941: hundredths with a leading zero are decimal, not octal
        # (bash reads a bare 09 as a bad octal): 540 times 2.09 is 1128.6.
        ("bulk-factor 2.09\n", 2.09, 1429, 3049),
    ],
    ids=["default", "4", "2.5", "rounded-up", "leading-zero"],
)
def test_the_bulks_span_takes_the_knobs_bulk_factor(host, line, factor, bulk, run):
    host.knob(KNOB + line)
    host.clock = TUE_1530 - 30 * MIN
    r = host.run()["gate"]["run_span"]
    assert r["bulk_factor"] == factor
    assert r["bulk_seconds"] == bulk
    assert r["run_seconds"] == run


@pytest.mark.parametrize(
    "line, start, end",
    [
        # From 20:00 the default span ends at 20:59, inside a window closing
        # at 21:00; at 4 times its dry run it ends at 21:08, past it.
        ("", "20:00", None),
        ("bulk-factor 4\n", "20:00", "21:08:00"),
        # From 20:05 the default ends at 21:04; at 2.5 times, 20:59:30.
        ("", "20:05", "21:04:00"),
        ("bulk-factor 2.5\n", "20:05", None),
    ],
    ids=["default-fits", "4-refused", "default-refused", "2.5-fits"],
)
def test_the_window_holds_the_span_the_bulk_factor_sets(host, line, start, end):
    host.knob(KNOB + line)
    hh, mm = (int(x) for x in start.split(":"))
    host.clock = calendar.timegm((2026, 9, 29, hh, mm, 0))
    out = host.run(rc=0 if end is None else 3)
    refused = [r for r in out["refused"] if "window" in r]
    if end is None:
        assert refused == []
        assert out["gate"]["span"]["window"]["line"] == 3
        return
    [r] = refused
    factor = line.split()[1] if line else "3"
    assert r.startswith(f"the run's span (the bulk at {factor} times its dry run")
    assert f"2026-09-29T{start}:00Z to 2026-09-29T{end}Z" in r
    assert _changed(host) == []


LIBC = "/usr/lib/x86_64-linux-gnu/libc.so.6"
LIBXML2 = "/usr/lib/x86_64-linux-gnu/libxml2.so.2.9.14"
LIBDBUS = "/usr/lib/x86_64-linux-gnu/libdbus-1.so.3.32.4"


def _maps(*paths: str) -> str:
    """A /proc/<pid>/maps of PATHS, with an anonymous mapping besides."""
    rows = [
        f"7f0{i}-7f1{i} r-xp 00000000 fd:01 123{i} {p}" for i, p in enumerate(paths)
    ]
    return "\n".join([*rows, "7f20-7f21 rw-p 00000000 00:00 0 [heap]"]) + "\n"


MAPS = _maps(LIBC)
# Each library's package, as dpkg-query -S answers it. A path it doesn't
# know is "no path found" and exit 1, and the others still print.
OWNERS = {LIBC: "libc6", LIBXML2: "libxml2", LIBDBUS: "libdbus-1-3"}
PG_UNIT = "postgresql@16-main.service"
PG_CGROUP = f"/system.slice/system-postgresql.slice/{PG_UNIT}"
UMBRELLA = "postgresql.service"
USER_UNIT = "user@1000.service"
USER_CGROUP = f"/user.slice/user-1000.slice/{USER_UNIT}"


def _owners(host: Host) -> Host:
    cases = " ".join(
        f'*/{Path(p).name}) echo "{o}:amd64: $f" ;;' for p, o in OWNERS.items()
    )
    host.on(
        "dpkg-query",
        "-S *",
        script=(
            "shift; rc=0; for f; do case $f in "
            + cases
            + ' *) echo "dpkg-query: no path found matching pattern $f" >&2; rc=1 ;; '
            "esac; done; exit $rc"
        ),
    )
    return host


def _step4(host: Host, units: dict) -> Host:
    """What reboot-and-record.md's step 4 reboots for beside PID 1 (#365).
    UNITS maps each unit to its ControlGroup ("" when it isn't running) and
    its processes: each PID's maps, None for a map root can't read, or
    "gone" for a process its cgroup lists that has since exited. user@
    units are the ones systemctl lists, and their processes sit in a child
    cgroup, as a user manager's do. So are the postgresql@ clusters, which
    Ubuntu's umbrella postgresql.service starts (CR 1640)."""
    for kind, what in (("user@", "User Manager"), ("postgresql@", "PostgreSQL")):
        listed = "".join(
            f"{u} loaded active running {what}\n" for u in units if u.startswith(kind)
        )
        host.on("systemctl", f"list-units*{kind}*", listed)
    for unit, (cgroup, procs) in units.items():
        host.on("systemctl", f"show*ControlGroup*-- {unit}", f"ControlGroup={cgroup}\n")
        if not cgroup:
            continue
        cg = host.root / "sys" / "fs" / "cgroup" / cgroup.lstrip("/")
        leaf = cg / "init.scope" if unit.startswith("user@") else cg
        leaf.mkdir(parents=True, exist_ok=True)
        if leaf != cg:
            (cg / "cgroup.procs").write_text("")
        (leaf / "cgroup.procs").write_text("".join(f"{p}\n" for p in procs))
        for pid, maps in procs.items():
            if maps == "gone":
                continue
            host.write(f"proc/{pid}/status", f"Name:\tp{pid}\n")
            if maps is not None:
                host.write(f"proc/{pid}/maps", maps)
    return host


# dbus and logind mapping libc alone, and no user@ running: what the PID 1
# cases read beside PID 1.
QUIET = {
    "dbus.service": ("/system.slice/dbus.service", {600: MAPS}),
    "systemd-logind.service": ("/system.slice/systemd-logind.service", {610: MAPS}),
}


@pytest.mark.parametrize(
    "selection, maps, reboot, why, seconds",
    [
        # libc6 owns a file PID 1 maps: the bulk, the postgres step and the
        # reboot chain.
        ("libc6 libxml2 postgresql-16", MAPS, True, "libc6, which owns", 3540),
        # Nothing PID 1 maps, and no held group: the bulk alone.
        ("libxml2 tzdata", MAPS, False, None, 1920),
        # PID 1's files unread: the reboot is budgeted for.
        ("libxml2 tzdata", None, None, "couldn't be read as root", 2700),
        # A kernel needs no maps.
        ("linux-image-6.8.0-45-generic", None, True, "a kernel", 2700),
    ],
)
def test_the_bulks_span_is_the_rest_of_the_run(
    host, selection, maps, reboot, why, seconds
):
    # #362: on wslcb the bulk ended at 23:18 in a window closing at 23:30, the
    # chain's 720 s couldn't fit, and the reboot slipped a day.
    (host.dry / "dry-run.log").write_text(
        f"Packages that will be upgraded: {selection}\n"
    )
    if maps is not None:
        host.pid1_maps.write_text(maps)
    _step4(_owners(host), QUIET)
    host.clock = TUE_1530 - 30 * MIN
    out = host.run()
    r = out["gate"]["run_span"]
    assert r["reboot"] is reboot
    if why:
        assert why in r["reboot_why"]
    assert r["run_seconds"] == seconds
    assert out["gate"]["span"]["expected_seconds"] == seconds


# The bulk alone, at 3 times its 540 s dry run plus 300 s of health checks,
# and that with the reboot chain's 780 s (#646).
BULK_ONLY, BULK_AND_CHAIN = 1920, 2700


@pytest.mark.parametrize(
    "selection, units, reboot, why",
    [
        # Watcher's case (process log 2026-09-29): PostgreSQL's backends map
        # libxml2, and PID 1 doesn't. The cluster's main process maps libc
        # alone, so its backends are read too, from the unit's cgroup.
        (
            "libxml2 tzdata",
            {PG_UNIT: (PG_CGROUP, {812: MAPS, 813: _maps(LIBC, LIBXML2)})},
            True,
            f"libxml2, which owns a file {PG_UNIT}'s processes map",
        ),
        # A library only the dbus daemon maps.
        (
            "libdbus-1-3 tzdata",
            {
                "dbus.service": (
                    "/system.slice/dbus.service",
                    {600: _maps(LIBC, LIBDBUS)},
                )
            },
            True,
            "libdbus-1-3, which owns a file dbus.service's processes map",
        ),
        # A user@ process whose maps root can't read: the chain is budgeted.
        (
            "libxml2 tzdata",
            {USER_UNIT: (USER_CGROUP, {1500: None})},
            None,
            f"{USER_UNIT}'s",
        ),
        # A unit that isn't running, and a process that exited after its
        # cgroup was read, map nothing.
        (
            "libxml2 tzdata",
            {PG_UNIT: ("", {}), USER_UNIT: (USER_CGROUP, {1500: "gone", 1501: MAPS})},
            False,
            None,
        ),
        # A map that decides it outweighs one that can't be read.
        (
            "libxml2 tzdata",
            {
                USER_UNIT: (USER_CGROUP, {1500: None}),
                PG_UNIT: (PG_CGROUP, {813: _maps(LIBXML2)}),
            },
            True,
            f"libxml2, which owns a file {PG_UNIT}'s processes map",
        ),
        # CR 1640: the knob names Ubuntu's umbrella, postgresql.service, an
        # active (exited) oneshot whose cgroup holds no process. Its
        # clusters' backends are the postgresql@ units'.
        (
            "libxml2 tzdata",
            {
                UMBRELLA: ("/system.slice/postgresql.service", {}),
                PG_UNIT: (PG_CGROUP, {812: MAPS, 813: _maps(LIBC, LIBXML2)}),
            },
            True,
            f"libxml2, which owns a file {PG_UNIT}'s processes map",
        ),
    ],
    ids=[
        "datastore-backend",
        "dbus-only",
        "user-unreadable",
        "not-running",
        "certain-over-unknown",
        "umbrella-unit",
    ],
)
def test_the_bulk_predicts_a_reboot_from_what_step_4_reboots_for(
    host, selection, units, reboot, why
):
    # #365: the prediction read PID 1's maps alone, while step 4 also reboots
    # for dbus, logind, user@ and each data store, so a library only they map
    # left the chain out of the bulk's span.
    ds = UMBRELLA if UMBRELLA in units else PG_UNIT
    host.knob(KNOB + f"datastore postgres {ds.removesuffix('.service')} app\n")
    _recovery(host, f"dump postgres {ds} app {SHA_A} /var/backups/app-1.dump")
    (host.dry / "dry-run.log").write_text(
        f"Packages that will be upgraded: {selection}\n"
    )
    host.pid1_maps.write_text(MAPS)
    _step4(_owners(host), {**QUIET, PG_UNIT: ("", {}), **units})
    host.clock = TUE_1530 - 30 * MIN
    out = host.run("--offnode-sha256", SHA_A)
    r = out["gate"]["run_span"]
    assert r["reboot"] is reboot, r["reboot_why"]
    if why:
        assert why in r["reboot_why"]
    assert r["run_seconds"] == (BULK_ONLY if reboot is False else BULK_AND_CHAIN)


def test_a_mapped_path_holding_a_space_is_looked_up_whole(host):
    # CR 2523: the owner lookup cut a mapped path at its first space, so
    # dpkg-query -S was asked about /opt/vendor, and the package that owns
    # the library PID 1 maps went unseen: no reboot, and no room for one.
    lib = "/opt/vendor app/lib/libvendor.so.2"
    host.knob(KNOB)
    (host.dry / "dry-run.log").write_text(
        "Packages that will be upgraded: vendorlib tzdata\n"
    )
    host.pid1_maps.write_text(MAPS + f"7f30-7f40 r-xp 00000000 fd:01 4560 {lib}\n")
    host.on(
        "dpkg-query",
        "-S *",
        script=(
            "shift; rc=0; for f; do case $f in "
            f'"{lib}") echo "vendorlib:amd64: $f" ;; '
            '*) echo "dpkg-query: no path found matching pattern $f" >&2; rc=1 ;; '
            "esac; done; exit $rc"
        ),
    )
    _step4(host, QUIET)
    host.clock = TUE_1530 - 30 * MIN
    r = host.run()["gate"]["run_span"]
    assert r["reboot"] is True, r["reboot_why"]
    assert r["reboot_why"] == "vendorlib, which owns a file PID 1 maps"


def test_a_mapped_path_dpkg_records_without_usr_finds_its_package(host):
    # #703: /proc reads /usr/sbin/ip, noble's dpkg records iproute2's
    # /sbin/ip, and dpkg-query -S exits 1 for the /usr path. stale_owner
    # retried it without /usr (CR 2777); the owner lookup here didn't, so
    # iproute2 never reached the reason.
    host.knob(KNOB)
    (host.dry / "dry-run.log").write_text(
        "Packages that will be upgraded: iproute2 tzdata\n"
    )
    host.pid1_maps.write_text(
        MAPS + "7f30-7f40 r-xp 00000000 fd:01 4560 /usr/sbin/ip (deleted)\n"
    )
    host.on(
        "dpkg-query",
        "-S *",
        script=(
            "shift; rc=0; for f; do case $f in "
            f'{LIBC}) echo "libc6:amd64: $f" ;; '
            '/sbin/ip) echo "iproute2: $f" ;; '
            '*) echo "dpkg-query: no path found matching pattern $f" >&2; rc=1 ;; '
            "esac; done; exit $rc"
        ),
    )
    _step4(host, QUIET)
    host.clock = TUE_1530 - 30 * MIN
    r = host.run()["gate"]["run_span"]
    assert r["reboot"] is True, r["reboot_why"]
    assert r["reboot_why"] == "iproute2, which owns a file PID 1 maps"


def test_a_locally_diverted_mapped_file_still_finds_its_package(host):
    # CR 2822: dpkg-query -S prints a local diversion's two lines before the
    # owner (dpkg 1.22, measured), and the lookup took "local diversion
    # from" for the owner, and the diverted-to path for one asked about.
    lib = "/usr/lib/x86_64-linux-gnu/libvendor.so.2"
    host.knob(KNOB)
    (host.dry / "dry-run.log").write_text(
        "Packages that will be upgraded: vendorlib tzdata\n"
    )
    host.pid1_maps.write_text(MAPS + f"7f30-7f40 r-xp 00000000 fd:01 4560 {lib}\n")
    host.on(
        "dpkg-query",
        "-S *",
        script=(
            "shift; rc=0; for f; do case $f in "
            f'{LIBC}) echo "libc6:amd64: $f" ;; '
            f'{lib}) echo "local diversion from: $f"; '
            'echo "local diversion to: $f.orig"; echo "vendorlib:amd64: $f" ;; '
            '*) echo "dpkg-query: no path found matching pattern $f" >&2; rc=1 ;; '
            "esac; done; exit $rc"
        ),
    )
    _step4(host, QUIET)
    host.clock = TUE_1530 - 30 * MIN
    r = host.run()["gate"]["run_span"]
    assert r["reboot"] is True, r["reboot_why"]
    assert r["reboot_why"] == "vendorlib, which owns a file PID 1 maps"


def test_an_owner_lookup_that_fails_past_not_found_is_unknown(host):
    # #703: the /usr retry is a second dpkg-query -S; its failure, past the
    # exit 1 of a path it doesn't know, leaves the prediction unknown, as
    # the first's does. Not deleted, so no reboot is already due (#655).
    host.knob(KNOB)
    (host.dry / "dry-run.log").write_text(
        "Packages that will be upgraded: iproute2 tzdata\n"
    )
    host.pid1_maps.write_text(
        MAPS + "7f30-7f40 r-xp 00000000 fd:01 4560 /usr/sbin/ip\n"
    )
    host.on(
        "dpkg-query",
        "-S *",
        script=(
            "shift; rc=0; for f; do case $f in "
            f'{LIBC}) echo "libc6:amd64: $f" ;; '
            '/sbin/ip) echo "dpkg-query: database locked" >&2; exit 2 ;; '
            '*) echo "dpkg-query: no path found matching pattern $f" >&2; rc=1 ;; '
            "esac; done; exit $rc"
        ),
    )
    _step4(host, QUIET)
    host.clock = TUE_1530 - 30 * MIN
    r = host.run()["gate"]["run_span"]
    assert r["reboot"] is None, r["reboot_why"]
    assert "dpkg-query -S" in r["reboot_why"]


def _deleted(*paths: str) -> str:
    """Rows of a /proc/<pid>/maps for PATHS, each deleted since it was mapped."""
    return "".join(
        f"7f3{i}-7f4{i} r-xp 00000000 fd:01 456{i} {p} (deleted)\n"
        for i, p in enumerate(paths)
    )


# What needrestart 3.6 doesn't count as a deleted mapping (noble's
# 3.6-7ubuntu4.6, its default blacklist_mappings, CR 2515): each pattern
# once, a /tmp file, a JNA temp, a mapping without x and one with inode 0.
PASSED_OVER = (
    _deleted(
        "/SYSV00000000",
        "/dev/zero",
        "/memfd:systemd-journald",
        "/[aio]",
        "/usr/lib/x86_64-linux-gnu/orcexec.AbC12",
        "/usr/lib/plasma/#123",
        "/var/cache/app/jna4711.tmp",
        "/tmp/ffiXyZ12",
        "/var/tmp/build.so",
        "/run/user/1000/lib.so",
    )
    + "7f60-7f61 r--p 00000000 fd:01 4580 /usr/lib/x86_64-linux-gnu/libz.so.1 (deleted)\n"
    + "7f62-7f63 r-xp 00000000 00:00 0 /usr/lib/x86_64-linux-gnu/libanon.so.1 (deleted)\n"
    + "7f64-7f65 r-xp 00000000 00:05 4590 /drm mm object (deleted)\n"
)

# Five libraries the security lane replaced on earlier days, still mapped:
# co-processor's PID 1 before its 2026-11-10 bulk (#620).
GONE = [f"/usr/lib/x86_64-linux-gnu/libgone{i}.so.1" for i in range(5)]


@pytest.mark.parametrize(
    "pid1, units, required, reboot, due, why",
    [
        # #655: PID 1 maps 5 deleted files before the bulk, and the
        # selection holds no kernel and nothing a step-4 process maps.
        (
            MAPS + _deleted(*GONE),
            {},
            False,
            True,
            True,
            "already due before the bulk: PID 1 maps 5 deleted files",
        ),
        # A data store's backend maps a deleted file.
        (
            MAPS,
            {PG_UNIT: (PG_CGROUP, {813: MAPS + _deleted(GONE[0])})},
            False,
            True,
            True,
            f"already due before the bulk: {PG_UNIT}'s processes map 1 deleted file",
        ),
        # An earlier upgrade left /run/reboot-required.
        (
            MAPS,
            {},
            True,
            True,
            True,
            "already due before the bulk: /run/reboot-required",
        ),
        # CR 2515: what needrestart 3.6's default blacklist_mappings pass
        # over, a mapping that isn't executable, and one with no inode,
        # mapped by dbus: step 4 reboots for dbus only when needrestart
        # lists it, so none is a reboot already due.
        (
            MAPS,
            {"dbus.service": ("/system.slice/dbus.service", {600: MAPS + PASSED_OVER})},
            False,
            False,
            False,
            None,
        ),
        # CR 2515: PID 1 is read raw, as step 4's grep -c '(deleted)' reads
        # it, so the memfd dbus may map counts on PID 1.
        (
            MAPS + _deleted("/memfd:systemd-journald"),
            {},
            False,
            True,
            True,
            "PID 1 maps 1 deleted file, /memfd:systemd-journald among them",
        ),
        # So does a deleted mapping that isn't executable.
        (
            MAPS + "7f50-7f51 r--p 00000000 fd:01 4570 /etc/ld.so.cache (deleted)\n",
            {},
            False,
            True,
            True,
            "PID 1 maps 1 deleted file, /etc/ld.so.cache among them",
        ),
        # A due reboot outweighs a map that can't be read.
        (
            MAPS + _deleted(*GONE),
            {USER_UNIT: (USER_CGROUP, {1500: None})},
            False,
            True,
            True,
            "already due before the bulk",
        ),
        # The selection's own reboot is named first; it isn't due before.
        (
            MAPS + _deleted(*GONE),
            {PG_UNIT: (PG_CGROUP, {813: _maps(LIBXML2)})},
            True,
            True,
            False,
            f"libxml2, which owns a file {PG_UNIT}'s processes map",
        ),
        # CR 2516: a path holding a space is still read whole, so its
        # "(deleted)" isn't lost.
        (
            MAPS,
            {
                "dbus.service": (
                    "/system.slice/dbus.service",
                    {600: MAPS + _deleted("/opt/vendor app/lib/libvendor.so.2")},
                )
            },
            False,
            True,
            True,
            "dbus.service's processes map 1 deleted file, "
            "/opt/vendor app/lib/libvendor.so.2 among them",
        ),
        # CR 2522: reboot-required beside a map root can't read, the
        # unknown path (predict_reboot's 2): due, for reboot-required.
        (
            MAPS,
            {USER_UNIT: (USER_CGROUP, {1500: None})},
            True,
            True,
            True,
            "already due before the bulk: /run/reboot-required",
        ),
        # CR 2522: a user@ process mapping a deleted library.
        (
            MAPS,
            {USER_UNIT: (USER_CGROUP, {1500: MAPS + _deleted(GONE[1])})},
            False,
            True,
            True,
            f"already due before the bulk: {USER_UNIT}'s processes map 1 deleted file",
        ),
    ],
    ids=[
        "pid-1-deleted",
        "datastore-deleted",
        "reboot-required",
        "needrestart-passes-over",
        "pid-1-raw",
        "pid-1-not-executable",
        "due-over-unknown",
        "predicted-first",
        "path-with-a-space",
        "reboot-required-over-unknown",
        "user-deleted",
    ],
)
def test_a_reboot_already_due_before_the_bulk_is_in_its_span(
    host, pid1, units, required, reboot, due, why
):
    # #655: the span counted the chain only where the bulk's selection made
    # a reboot certain, so on a host whose security lane ran between
    # attended runs, a window sized to the bulk refused the chain after it.
    host.knob(KNOB + "datastore postgres postgresql@16-main app\n")
    _recovery(host, f"dump postgres {PG_UNIT} app {SHA_A} /var/backups/app-1.dump")
    (host.dry / "dry-run.log").write_text(
        "Packages that will be upgraded: libxml2 tzdata\n"
    )
    host.pid1_maps.write_text(pid1)
    if required:
        host.write("run/reboot-required", "*** System restart required ***\n")
    _step4(_owners(host), {**QUIET, PG_UNIT: ("", {}), **units})
    host.clock = TUE_1530 - 30 * MIN
    out = host.run("--offnode-sha256", SHA_A)
    r = out["gate"]["run_span"]
    assert r["reboot"] is reboot, r["reboot_why"]
    assert r["reboot_due"] is due, r["reboot_why"]
    if why:
        assert why in r["reboot_why"]
    assert r["run_seconds"] == (BULK_AND_CHAIN if reboot else BULK_ONLY)
    assert out["gate"]["span"]["expected_seconds"] == r["run_seconds"]


def test_a_window_refusal_says_the_reboot_was_already_due(host):
    # CR 2520: from 20:20 the bulk alone ends at 20:52, inside the window
    # closing at 21:00, and its due reboot's chain takes the run to 21:05.
    (host.dry / "dry-run.log").write_text(
        "Packages that will be upgraded: libxml2 tzdata\n"
    )
    host.pid1_maps.write_text(MAPS + _deleted(*GONE))
    _step4(_owners(host), QUIET)
    host.clock = TUE_1530 + 4 * 3600 + 50 * MIN
    out = host.run(rc=3)
    [r] = [r for r in out["refused"] if "window" in r]
    assert r.startswith(
        "the run's span (the bulk at 3 times its dry run, and the reboot, already due)"
    ), r
    assert "2026-09-29T20:20:00Z to 2026-09-29T21:05:00Z" in r
    assert _changed(host) == []


@pytest.mark.parametrize(
    "units",
    [
        # PID 1 is never gone: its maps unread are unknown, as before #365,
        # though here even root finds no /proc/1.
        {},
        # Another process /proc doesn't show this user, as hidepid=2 hides
        # it, is gone only if root can't see it either: root's test -e
        # finds it (CR 1651).
        {"dbus.service": ("/system.slice/dbus.service", {600: "gone"})},
    ],
    ids=["pid-1", "hidden-process"],
)
def test_a_process_proc_hides_from_the_user_isnt_taken_as_exited(host, units):
    # CR 1643: the "exited since" check ran as the user, so under hidepid=2
    # an unread map was skipped as exited, PID 1's included. Otherwise PID 1
    # maps libc alone, so only the hidden process can leave it unknown.
    if units:
        host.pid1_maps.write_text(MAPS)
    else:
        shutil.rmtree(host.root / "proc" / "1")
    # Root's view of /proc: an external test, which the shell's own [ never
    # reaches, finds /proc/600 where the user's view has nothing. Anything
    # else it's asked goes to the system's test.
    host.STUBBED = (*host.STUBBED, "test")
    host.FALLBACKS = {
        **host.FALLBACKS,
        "test": 'for d in /bin /usr/bin; do [ -x "$d/test" ] && exec "$d/test" "$@"; done; exit 2',
    }
    host.cases["test"] = [("-e */proc/600", "", 0, "", None)]
    quiet = {u: ("", {}) for u in QUIET}
    _step4(_owners(host), {**quiet, **units})
    (host.dry / "dry-run.log").write_text("Packages that will be upgraded: libxml2\n")
    host.clock = TUE_1530 - 30 * MIN
    r = host.run()["gate"]["run_span"]
    assert r["reboot"] is None, r
    assert r["run_seconds"] == BULK_AND_CHAIN
    pid = "1" if not units else "600"
    assert f"/proc/{pid}/maps" in r["reboot_why"]


def test_a_bulk_whose_dry_run_left_no_log_is_refused(host):
    (host.dry / "dry-run.log").unlink()
    out = host.run(rc=3)
    assert any("dry-run.log is missing" in r for r in out["refused"])
    assert _changed(host) == []


def test_a_span_that_starts_outside_a_quiet_range_but_runs_into_it_is_refused(host):
    # The run's span is 15:30 to 16:28 (#362): the second range starts after.
    host.knob(KNOB + "quiet 15:40-16:00\nquiet 16:30-17:00\n")
    out = host.run(rc=3)
    [r] = [r for r in out["refused"] if "quiet" in r]
    assert "15:40-16:00 (line 6)" in r
    assert [q["line"] for q in out["gate"]["span"]["quiet_overlaps"]] == [6]
    assert _changed(host) == []


def test_a_quiet_range_on_another_weekday_doesnt_count(host):
    host.knob(KNOB + "quiet 15:40-16:00 Wed\n")
    assert host.run()["verdict"]["ok"] is True


@pytest.mark.parametrize(
    "window, clock",
    [
        # Opens Tuesday at 22:00 and closes Wednesday at 02:00.
        ("window Tue 22:00-02:00", TUE_1530 + 9 * 3600 + 30 * MIN),
        # Opens Sunday at 23:00, so a Monday 00:10 is in last week's: the
        # run's 58 minutes end at 01:08 (#362).
        ("window Sun 23:00-02:00", TUE_1530 - 39 * 3600 - 20 * MIN),
    ],
)
def test_a_window_that_wraps_past_midnight_holds_the_span(host, window, clock):
    host.knob(KNOB.replace("window Tue 15:00-21:00", window))
    host.clock = clock
    out = host.run()
    assert out["gate"]["span"]["window"]["line"] == 3


# #421: a week of the month, and a dated window. The run's span is 58 minutes
# (#362), so each clock below starts it where the whole of it fits, or not.
DAY = 86400
# Sundays from TUE_1530's week: the 4th of September, then October's 1st to 3rd.
SUN_27_SEP, SUN_4_OCT, SUN_11_OCT, SUN_18_OCT = (
    TUE_1530 + (n - 2) * DAY for n in (0, 7, 14, 21)
)


def _at(host: Host, clock: int) -> Host:
    """The host at another time, its dry run an hour before it."""
    host.clock = clock
    (host.dry / "summary").write_text(
        f"began={clock - 3600}\nexit=0\ncount=4\nwall_seconds=540\nsecurity_only=1\n"
        "lists_refreshed=1\n"
    )
    return host


def _window_refused(out: dict) -> bool:
    return any("isn't wholly inside one window" in r for r in out["refused"])


@pytest.mark.parametrize(
    "clock, holds",
    [
        (SUN_11_OCT, True),
        (SUN_4_OCT, False),
        (SUN_18_OCT, False),
        (SUN_27_SEP, False),
    ],
    ids=["2nd-sunday", "1st-sunday", "3rd-sunday", "4th-sunday"],
)
def test_a_week_of_the_month_opens_on_that_weeks_weekday_only(host, clock, holds):
    host.knob(KNOB.replace("window Tue 15:00-21:00", "window Sun#2 15:00-21:00"))
    out = _at(host, clock).run(rc=0 if holds else 3)
    assert _window_refused(out) is not holds
    if holds:
        w = out["gate"]["span"]["window"]
        assert (w["weekday"], w["week"], w["date"], w["line"]) == ("Sun", 2, None, 3)
    else:
        assert out["gate"]["span"]["window"] is None
        assert _changed(host) == []


def test_a_week_of_the_month_is_the_week_its_range_starts_in(host):
    # Opens the 2nd Sunday at 23:00 and closes the Monday after at 02:00: a
    # Monday 00:10 is inside it, though the 12th is in no 2nd week's Sunday.
    host.knob(KNOB.replace("window Tue 15:00-21:00", "window Sun#2 23:00-02:00"))
    out = _at(host, SUN_11_OCT + 8 * 3600 + 40 * MIN).run()
    assert out["gate"]["span"]["window"]["line"] == 3


@pytest.mark.parametrize(
    "window, clock, holds",
    [
        ("window 2026-09-29 15:00-21:00 TS-2026-013", TUE_1530, True),
        # The same times on another day, the next Tuesday's included.
        ("window 2026-09-30 15:00-21:00 TS-2026-013", TUE_1530, False),
        ("window 2026-09-29 15:00-21:00 TS-2026-013", TUE_1530 + 7 * DAY, False),
        # Opens the 28th at 23:00, closes the 29th at 02:00.
        ("window 2026-09-28 23:00-02:00", TUE_1530 - 15 * 3600 - 20 * MIN, True),
    ],
    ids=["its-date", "another-date", "a-week-later", "wraps-past-midnight"],
)
def test_a_dated_window_opens_on_its_date_only(host, window, clock, holds):
    # The weekday line goes, so only the dated one can hold the span.
    host.knob(KNOB.replace("window Tue 15:00-21:00", window))
    out = _at(host, clock).run(rc=0 if holds else 3)
    assert _window_refused(out) is not holds
    if holds:
        w = out["gate"]["span"]["window"]
        assert (w["date"], w["line"]) == (window.split()[1], 3)


def test_a_past_dated_window_beside_a_weekday_one_leaves_the_host_applying(host):
    host.knob(KNOB + "window 2026-09-01 15:00-21:00 TS-2026-001\n")
    out = host.run()
    assert out["verdict"]["ok"] is True
    assert out["gate"]["span"]["window"]["line"] == 3


def test_a_dry_run_that_counted_nothing_refuses(host):
    (host.dry / "summary").write_text("exit=0\ncount=\nwall_seconds=4\n")
    out = host.run(rc=3)
    assert any("counted nothing" in r for r in out["refused"])
    assert _changed(host) == []


# #629, address-validator 2026-11-13: on 167-hour-old lists the security
# lane's dry run counted 0 in 3 s, which passed this gate and set the bulk's
# budget at 9 s; the bulk took 18 packages in 113 s.
STALE = f"began={TUE_1530 - 3600}\nexit=0\ncount=0\nwall_seconds=3\nsecurity_only=1\n"


@pytest.mark.parametrize(
    "lists, refused",
    [
        (
            "lists_refreshed=0\nlists_age_hours=167\n",
            "the dry run counted against lists fetched 167 hours before it",
        ),
        (
            "lists_refreshed=0\nlists_age_hours=\n",
            "the dry run counted against lists whose age is unknown",
        ),
        (
            "",
            "doesn't say whether the lists it counted against were fresh: "
            "count again with this skill's probe.sh",
        ),
    ],
    ids=["stale", "age-unknown", "no-line"],
)
def test_a_dry_run_counted_against_stale_lists_refuses(host, lists, refused):
    (host.dry / "summary").write_text(STALE + lists)
    out = host.run(rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert any("--refresh-into DIR --dry-run-into DIR" in r for r in out["refused"])
    assert _changed(host) == []


@pytest.mark.parametrize(
    "lists",
    [
        "lists_refreshed=1\nlists_age_hours=\n",
        "lists_refreshed=0\nlists_age_hours=24\n",
    ],
    ids=["refreshed", "fetched-within-a-day"],
)
def test_a_dry_run_counted_against_fresh_lists_passes(host, lists):
    (host.dry / "summary").write_text(
        f"began={TUE_1530 - 3600}\nexit=0\ncount=4\nwall_seconds=540\nsecurity_only=1\n"
        + lists
    )
    out = host.run()
    assert out["verdict"]["ok"] is True, out["refused"]


@pytest.mark.parametrize(
    "began, refused",
    [
        (None, "doesn't say when the dry run began"),
        (TUE_1530 - 25 * 3600, "more than 24 hours ago"),
    ],
)
def test_a_dry_run_from_another_day_refuses(host, began, refused):
    summary = "exit=0\ncount=4\nwall_seconds=540\n"
    if began is not None:
        summary = f"began={began}\n" + summary
    (host.dry / "summary").write_text(summary)
    out = host.run(rc=3)
    assert any(refused in r for r in out["refused"])
    assert _changed(host) == []


def test_no_window_refuses(host):
    host.knob(KNOB.replace("window Tue 15:00-21:00\n", ""))
    out = host.run(rc=3)
    assert any("no window is declared" in r for r in out["refused"])


@pytest.mark.parametrize(
    "answer, said",
    [
        ({"stdout": "3\n"}, 'printed "3", not 0'),
        # One count per queue: the second isn't empty.
        ({"stdout": "0\n3\n"}, 'printed "0 3", not 0'),
        ({"stdout": "", "rc": 124}, "timed out after 60 s"),
    ],
)
def test_work_in_flight_refuses(host, answer, said):
    host.knob(KNOB + "inflight queue-depth\n")
    host.on("timeout", "*queue-depth", **answer)
    out = host.run(rc=3)
    assert any(said in r for r in out["refused"])
    assert out["gate"]["inflight"][0]["ok"] is False


def test_a_host_that_would_reboot_itself_is_refused(host):
    host.cases["apt-config"] = [c for c in host.cases["apt-config"] if c[0] != "shell*"]
    host.apt_config(Reboot="true")
    out = host.run(rc=3)
    assert any('Automatic-Reboot is "true"' in r for r in out["refused"])
    assert _changed(host) == []


def test_origins_wider_than_security_refuse_unless_excepted(host):
    host.on(
        "apt-config",
        "dump",
        'Unattended-Upgrade::Origins-Pattern:: "origin=Ubuntu,archive=noble-updates";\n',
    )
    host.cases["apt-config"].insert(0, host.cases["apt-config"].pop())
    out = host.run(rc=3)
    assert any("takes more than -security" in r for r in out["refused"])
    assert out["gate"]["unattended_upgrade"]["wider"] == [
        "origin=Ubuntu,archive=noble-updates"
    ]
    host.knob(KNOB + "exception uu:origins 2026-12-31 the owner takes -updates\n")
    assert host.run()["gate"]["unattended_upgrade"]["wider_excepted"] is True


@pytest.mark.parametrize(
    "entry",
    [
        # Every Ubuntu pocket carries the release's codename, -updates too.
        'Unattended-Upgrade::Origins-Pattern:: "origin=Ubuntu,codename=${distro_codename}";',
        # unattended-upgrade matches each field with fnmatch.
        'Unattended-Upgrade::Allowed-Origins:: "${distro_id}:*";',
        'Unattended-Upgrade::Origins-Pattern:: "origin=Ubuntu,archive=${distro_codename}*";',
    ],
)
def test_an_origin_that_takes_every_pocket_is_wider_than_security(host, entry):
    host.cases["apt-config"] = [c for c in host.cases["apt-config"] if c[0] != "dump"]
    host.on("apt-config", "dump", entry + "\n")
    out = host.run(rc=3)
    assert any("takes more than -security" in r for r in out["refused"])
    assert out["gate"]["unattended_upgrade"]["wider"] == [entry.split('"')[1]]


def test_an_unclean_dpkg_audit_refuses(host):
    host.cases["dpkg"] = []
    host.on("dpkg", "--audit", "The following packages are only half configured:\n")
    out = host.run(rc=3)
    assert any("half configured" in r for r in out["refused"])
    assert _changed(host) == []


@pytest.mark.parametrize(
    "unit, state",
    [("apt-daily-upgrade.service", "activating"), ("apt-daily.service", "active")],
)
def test_an_automatic_apt_run_in_progress_refuses(host, unit, state):
    host.on("systemctl", f"is-active -- {unit}", f"{state}\n")
    out = host.run(rc=3)
    assert any(
        r.startswith(f"{unit} is {state}: an automatic apt run") for r in out["refused"]
    )
    assert out["gate"]["apt"]["running"] == [unit]
    assert _changed(host) == []


@pytest.mark.parametrize(
    "base, delay, state, refused",
    [
        # 15:00 plus up to an hour meets the run's 15:30 to 16:28 (#362),
        # wherever this draw fell: the next reload draws again.
        (-30 * MIN, 3600, "active", True),
        (10 * MIN, 0, "active", True),
        (-90 * MIN, 3600, "active", False),
        (70 * MIN, 0, "active", False),
        # A stopped timer still reports its calendar times.
        (-30 * MIN, 3600, "inactive", False),
    ],
)
def test_the_apt_upgrade_timer_mustnt_be_able_to_start_inside_the_span(
    host, base, delay, state, refused
):
    # The span runs from 15:30 to 15:44: 540 s of dry run and 300 s of health
    # checks. busctl gives the calendar time and the delay in microseconds.
    usec = (TUE_1530 + base) * 1_000_000
    host.on("systemctl", "is-active -- apt-daily-upgrade.timer", f"{state}\n")
    host.on("busctl", "get-property*RandomizedDelayUSec", f"t {delay * 1_000_000}\n")
    host.on(
        "busctl",
        "get-property*TimersCalendar",
        f'a(sst) 1 "OnCalendar" "*-*-* 06:00:00" {usec}\n',
    )
    out = host.run(rc=3 if refused else 0)
    assert any("apt-daily-upgrade.timer can start" in r for r in out["refused"]) is (
        refused
    )
    if state == "active":
        [w] = out["gate"]["apt"]["upgrade_timer"]
        assert calendar.timegm(time.strptime(w["from"], "%Y-%m-%dT%H:%M:%SZ")) == (
            TUE_1530 + base
        )
        assert calendar.timegm(time.strptime(w["to"], "%Y-%m-%dT%H:%M:%SZ")) == (
            TUE_1530 + base + delay
        )
    else:
        assert out["gate"]["apt"]["upgrade_timer"] == []


@pytest.mark.parametrize(
    "which, refused",
    [
        ("shell*", "apt-config couldn't be read"),
        ("dump", "apt-config dump couldn't be read"),
    ],
)
def test_an_apt_config_that_cant_be_read_refuses(host, which, refused):
    host.cases["apt-config"].insert(0, (which, "", 1, "", None))
    out = host.run(rc=3)
    assert any(refused in r for r in out["refused"])
    assert _changed(host) == []


def test_knob_commands_never_run_as_root(host):
    # Root with no invoking user: nobody to run the health check as.
    out = host.run(rc=3, env={"STUB_USER": "root"})
    assert any("never run as root" in r for r in out["refused"])
    assert not host.calls("curl")


# --- the recovery point -----------------------------------------------------------

DATASTORE = KNOB + "datastore postgres postgresql@16-main app audit\n"
# #480: a backup over both of its databases, as the knob and the record spell it.
BOTH = "postgresql@16-main:app postgresql@16-main:audit"


def _recovery(host: Host, *lines: str, began: int | None = None) -> None:
    host.run_dir.mkdir()
    host.run_dir.chmod(0o700)
    began = TUE_1530 - 3600 if began is None else began
    (host.run_dir / "recovery-point").write_text(
        f"began {began}\n" + "".join(line + "\n" for line in lines)
    )


def test_a_datastore_without_a_recovery_point_is_refused(host):
    host.knob(DATASTORE)
    out = host.run(rc=3)
    assert any("holds no recovery point" in r for r in out["refused"])


def test_every_dump_must_be_attested_off_the_node(host):
    host.knob(DATASTORE)
    _recovery(
        host,
        f"dump postgres postgresql@16-main app {SHA_A} /var/backups/app-1.dump",
        f"dump postgres postgresql@16-main audit {SHA_B} /var/backups/audit-1.dump",
        "local /var/backups/globals-1.sql",
    )
    # None attested, then one of two.
    out = host.run(rc=3)
    assert len([r for r in out["refused"] if "isn't attested" in r]) == 2
    out = host.run("--offnode-sha256", SHA_A.upper(), rc=3)
    [r] = [r for r in out["refused"] if "isn't attested" in r]
    assert "/var/backups/audit-1.dump" in r
    # The expected value never appears: the owner types it from their copy.
    assert SHA_B not in host.result.stdout + host.result.stderr
    assert _changed(host) == []
    out = host.run("--offnode-sha256", SHA_A, "--offnode-sha256", SHA_B)
    assert [d["attested"] for d in out["gate"]["recovery_point"]["dumps"]] == [
        True,
        True,
    ]


def test_a_mismatched_sha256_attests_nothing(host):
    host.knob(DATASTORE.replace(" audit\n", "\n"))
    _recovery(
        host, f"dump postgres postgresql@16-main app {SHA_A} /var/backups/app-1.dump"
    )
    out = host.run("--offnode-sha256", "c" * 64, rc=3)
    assert any("isn't attested" in r for r in out["refused"])
    assert any("matches no dump" in r for r in out["refused"])


def test_a_database_the_recovery_point_missed_is_refused(host):
    host.knob(DATASTORE)
    _recovery(
        host, f"dump postgres postgresql@16-main app {SHA_A} /var/backups/app-1.dump"
    )
    out = host.run("--offnode-sha256", SHA_A, rc=3)
    [r] = [r for r in out["refused"] if "no dump of" in r]
    assert "postgres postgresql@16-main.service audit" in r


def test_a_unit_is_the_same_with_its_suffix_or_without(host):
    host.knob(
        KNOB
        + "datastore postgres postgresql@16-main app\n"
        + "datastore redis redis-server.service\n"
    )
    _recovery(
        host,
        f"dump postgres postgresql@16-main.service app {SHA_A} /var/backups/app-1.dump",
        f"dump redis redis-server {SHA_B} /var/backups/redis-1.rdb",
    )
    out = host.run("--offnode-sha256", SHA_A, "--offnode-sha256", SHA_B)
    assert [d["datastore"] for d in out["gate"]["recovery_point"]["dumps"]] == [
        "postgres postgresql@16-main.service app",
        "redis redis-server.service",
    ]


def test_a_recovery_point_from_another_day_is_refused(host):
    host.knob(DATASTORE.replace(" audit\n", "\n"))
    _recovery(
        host,
        f"dump postgres postgresql@16-main app {SHA_A} /var/backups/app-1.dump",
        began=TUE_1530 - 25 * 3600,
    )
    out = host.run("--offnode-sha256", SHA_A, rc=3)
    assert any("more than 24 hours ago" in r for r in out["refused"])


@pytest.mark.parametrize(
    "started, objects, refused",
    [
        (
            -2 * 3600,
            ["s3://bucket/app-1"],
            "hasn't started since the recovery point began",
        ),
        # Begun before the recovery point, though it finished after: it read
        # the data as it stood then.
        (-MIN, ["s3://bucket/app-1"], "hasn't started since the recovery point began"),
        (10 * MIN, [], "--offnode-object names were given"),
        (10 * MIN, ["s3://bucket/app-1"], None),
    ],
)
def test_a_backup_unit_must_have_run_since_the_recovery_point(
    host, started, objects, refused
):
    # Declared by its timer: the record names the service it starts.
    host.knob(DATASTORE + "backup app-backup.timer postgresql@16-main:app,audit\n")
    began = TUE_1530 - 3600
    _recovery(host, "backup app-backup " + BOTH, began=began)
    host.show(
        "app-backup.service",
        Result="success",
        ExecMainStartTimestamp=f"@{began + started}",
        ExecMainExitTimestamp=f"@{began + started + 120}",
    )
    args = [a for o in objects for a in ("--offnode-object", o)]
    if refused:
        out = host.run(*args, rc=3)
        assert any(refused in r for r in out["refused"])
        assert _changed(host) == []
    else:
        out = host.run(*args)
        assert out["gate"]["recovery_point"]["backups"][0]["ok"] is True


@pytest.mark.parametrize(
    "result, ran, refused",
    [
        # Started since, but its exit is the run before's.
        ("success", -60, "hasn't finished the run it started"),
        ("exit-code", 120, "ended in exit-code, not success"),
    ],
)
def test_a_backup_unit_must_have_finished_and_succeeded(host, result, ran, refused):
    host.knob(DATASTORE + "backup app-backup postgresql@16-main:app,audit\n")
    began = TUE_1530 - 3600
    _recovery(host, "backup app-backup " + BOTH, began=began)
    host.show(
        "app-backup.service",
        Result=result,
        ExecMainStartTimestamp=f"@{began + 10 * MIN}",
        ExecMainExitTimestamp=f"@{began + 10 * MIN + ran}",
    )
    out = host.run("--offnode-object", "s3://bucket/app-1", rc=3)
    assert any(refused in r for r in out["refused"])
    assert out["gate"]["recovery_point"]["backups"][0]["ok"] is False


def test_a_backup_unit_the_knob_doesnt_declare_stands_in_for_nothing(host):
    # Any unit that ran since the recovery point began would otherwise waive
    # every dump.
    host.knob(DATASTORE + "backup app-backup postgresql@16-main:app,audit\n")
    began = TUE_1530 - 3600
    _recovery(host, "backup apt-daily " + BOTH, began=began)
    host.show(
        "apt-daily.service",
        Result="success",
        ExecMainStartTimestamp=f"@{began + 10 * MIN}",
        ExecMainExitTimestamp=f"@{began + 12 * MIN}",
    )
    out = host.run("--offnode-object", "s3://bucket/app-1", rc=3)
    [r] = [r for r in out["refused"] if "isn't one the knob declares" in r]
    assert r.startswith("backup unit apt-daily.service ")
    assert out["gate"]["recovery_point"]["backups"][0]["declared"] is False


@pytest.mark.parametrize(
    "knob_line, record_line, refused",
    [
        # The knob binds the unit to Postgres; Redis has nothing.
        (
            "backup app-backup postgresql@16-main:app,audit",
            "backup app-backup " + BOTH,
            "no dump of redis redis-server.service, and no backup unit covered"
            " redis-server.service",
        ),
        # The record says it covered Redis too; its line doesn't.
        (
            "backup app-backup postgresql@16-main:app,audit",
            "backup app-backup " + BOTH + " redis-server",
            "is recorded as covering redis-server.service, which its backup line"
            " doesn't name",
        ),
        # A record from before backup lines named their datastores.
        (
            "backup app-backup postgresql@16-main:app,audit redis-server",
            "backup app-backup",
            "isn't one apply.sh reads",
        ),
        # #480: the record and the knob agree, and the knob doesn't say which
        # of the cluster's two databases the backup takes.
        (
            "backup app-backup postgresql@16-main redis-server",
            "backup app-backup postgresql@16-main redis-server",
            "covers postgresql@16-main.service, whose datastore lines name app audit",
        ),
        # #480: it takes app; audit has neither a dump nor a backup.
        (
            "backup app-backup postgresql@16-main:app redis-server",
            "backup app-backup postgresql@16-main:app redis-server",
            "no dump of postgres postgresql@16-main.service audit, and no backup"
            " unit covered",
        ),
        # #480: a record from before the knob named the databases claims the
        # whole cluster.
        (
            "backup app-backup postgresql@16-main:app,audit redis-server",
            "backup app-backup postgresql@16-main redis-server",
            "is recorded as covering postgresql@16-main.service, which its backup"
            " line doesn't name",
        ),
    ],
    ids=[
        "uncovered",
        "over-claimed",
        "unbound-record",
        "whole-cluster",
        "one-of-two",
        "cluster-record",
    ],
)
def test_a_backup_unit_stands_in_only_for_what_its_line_names(
    host, knob_line, record_line, refused
):
    # CR 194: any backup unit used to waive every datastore's dump.
    host.knob(DATASTORE + "datastore redis redis-server\n" + knob_line + "\n")
    began = TUE_1530 - 3600
    _recovery(host, record_line, began=began)
    host.show(
        "app-backup.service",
        Result="success",
        ExecMainStartTimestamp=f"@{began + 10 * MIN}",
        ExecMainExitTimestamp=f"@{began + 12 * MIN}",
    )
    out = host.run("--offnode-object", "s3://bucket/app-1", rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert _changed(host) == []


def test_an_attestation_with_no_datastore_is_refused(host):
    out = host.run("--offnode-sha256", SHA_A, rc=3)
    assert any("declares no datastore" in r for r in out["refused"])


# --- every other refusal -----------------------------------------------------------


def _summary(text: str):
    """A dry run's summary, begun an hour before the clock."""

    def write(h: Host) -> None:
        (h.dry / "summary").write_text(f"began={TUE_1530 - 3600}\n{text}")

    return write


def _no_origin(h: Host) -> None:
    h.cases["apt-config"] = [c for c in h.cases["apt-config"] if c[0] != "dump"]
    h.on("apt-config", "dump", "")


def _run_dir(mode: int):
    def make(h: Host) -> None:
        h.run_dir.mkdir()
        h.run_dir.chmod(mode)

    return make


def _record(*lines: str):
    """A datastore, and a recovery point of exactly LINES."""

    def write(h: Host) -> None:
        h.knob(DATASTORE)
        _run_dir(0o700)(h)
        (h.run_dir / "recovery-point").write_text("".join(x + "\n" for x in lines))

    return write


@pytest.mark.parametrize(
    "setup, kw, refused",
    [
        (lambda h: setattr(h, "sudo", False), {}, "no root: run apply.sh as root"),
        (lambda h: h.absent("choom"), {}, "choom isn't on PATH"),
        (
            lambda h: h.absent("unattended-upgrade"),
            {},
            "unattended-upgrade isn't on PATH",
        ),
        (lambda h: h.absent("apt-config"), {}, "apt-config isn't on PATH"),
        (lambda h: h.knob(KNOB + "hold nginx bulk\n"), {}, "names a hold step bulk"),
        (_no_origin, {}, "takes no origin"),
        (_run_dir(0o755), {}, "is mode 0755, not 0700"),
        (lambda h: None, {"dry": False}, "no --dry-run DIR"),
        (lambda h: (h.dry / "summary").unlink(), {}, "summary is missing"),
        (
            _summary("exit=100\ncount=\nwall_seconds=3\n"),
            {},
            "the dry run exited 100",
        ),
        (_summary("exit=0\ncount=4\n"), {}, "holds no wall time"),
        (
            _record(
                f"began {TUE_1530 - 3600}", "dump postgres postgresql@16-main app x /x"
            ),
            {},
            "line 2 isn't one apply.sh reads",
        ),
        (
            _record(f"dump postgres postgresql@16-main app {SHA_A} /x"),
            {},
            "has no began line",
        ),
        (lambda h: None, {"step": "nginx"}, "no hold step nginx for this host"),
    ],
    ids=[
        "no-root",
        "no-choom",
        "no-unattended-upgrade",
        "no-apt-config",
        "a-hold-step-named-bulk",
        "no-origin",
        "a-run-dir-not-0700",
        "no-dry-run",
        "no-summary",
        "a-dry-run-that-failed",
        "no-wall-time",
        "a-record-line-it-cant-read",
        "no-began-line",
        "a-held-step-the-host-doesnt-have",
    ],
)
def test_every_other_refusal_changes_nothing(host, setup, kw, refused):
    setup(host)
    out = host.run(rc=3, **kw)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert _changed(host) == []


def test_a_held_step_the_bulk_held_nothing_for_is_refused(host):
    # nginx wasn't pending at the bulk, so its group holds nothing.
    host.knob(KNOB + "hold nginx web\n")
    host.run()
    out = host.run(step="web", rc=3)
    assert any("the run holds nothing for web" in r for r in out["refused"])


# --- free space (#390) -----------------------------------------------------------


def test_help_says_what_the_free_space_gate_checks():
    r = subprocess.run(
        ["bash", str(APPLY), "--help"], capture_output=True, text=True, env=_clean_env()
    )
    text = " ".join(r.stdout.split())
    for words in (
        "131072 KiB free",
        "/etc/cannobserv/disk-gc/disk-gc.conf",
        "alert_at_percent",
        "gate.space",
        "a bulk that wouldn't fit",
    ):
        assert words in text, words


def test_the_bulk_sizes_what_it_takes_and_records_it_in_the_gate(host):
    out = host.run()
    assert out["verdict"]["ok"] is True
    # The dry run's selection, less what a hold group takes: postgresql-16 is
    # the postgres step's.
    sizes = [a for _, a, _ in host.calls("apt-get") if a.startswith(SPACE_ARGS)]
    assert sizes == [SPACE_ARGS + "libc6 libxml2 libssl3t64"]
    space_ = out["gate"]["space"]
    assert space_["peak_kib"] == 12867
    assert space_["floor_kib"] == 131072
    assert space_["filesystems"] == [
        {
            "mount": "/",
            "paths": ["/var/cache/apt/archives", "/"],
            "free_kib": 10**8,
            "need_kib": SPACE_NEED,
        }
    ]
    assert space_["headroom"] is None
    # After the refresh: the host's own lists, which the figures come from.
    seq = [f"{n} {a}" for n, a, _ in host.calls("apt-get")]
    assert seq.index("apt-get update --error-on=any") < seq.index("apt-get " + sizes[0])


def test_a_bulk_that_wouldnt_fit_holds_nothing_upgrades_nothing_and_can_run_again(
    host,
):
    space(host, free=SPACE_NEED - 1)
    out = host.run(rc=1)
    assert any(
        f"the bulk needs {SPACE_NEED} KiB free on /" in w for w in out["verdict"]["why"]
    ), out["verdict"]["why"]
    assert out["abort"]["instructions"] == [
        "Nothing was held or upgraded: fix what failed, then run this step again."
    ]
    assert not [a for _, a, _ in host.calls("apt-mark") if a.startswith("hold")]
    assert not host.calls("unattended-upgrade")
    assert not (host.run_dir / "holds").exists()
    space(host, free=SPACE_NEED)
    assert host.run()["verdict"]["ok"] is True


def test_a_held_step_that_wouldnt_fit_is_refused_and_changes_nothing(host):
    host.run()
    host.log.write_text("")
    space(host, free=SPACE_NEED - 1)
    out = host.run(step="postgres", rc=3)
    assert any(
        f"step postgres needs {SPACE_NEED} KiB free on /" in r for r in out["refused"]
    ), out["refused"]
    assert _changed(host) == []
    # It sizes its own group, as the bulk held it.
    sizes = [a for _, a, _ in host.calls("apt-get") if a.startswith(SPACE_ARGS)]
    assert sizes == [SPACE_ARGS + "postgresql-16 libpq5"]
    space(host, free=SPACE_NEED)
    assert host.run(step="postgres")["verdict"]["ok"] is True


def test_a_step_whose_sizes_cant_be_read_is_refused(host):
    host.run()
    host.log.write_text("")
    host.cases["apt-cache"].insert(0, ("show *", "", 100, "E: no such version\n", None))
    out = host.run(step="postgres", rc=3)
    assert any(
        "the sizes step postgres would write couldn't be read" in r
        and "apt-cache show exited 100" in r
        for r in out["refused"]
    ), out["refused"]
    assert _changed(host) == []


def test_a_held_step_whose_free_space_cant_be_read_is_refused(host):
    host.run()
    host.log.write_text("")
    host.cases["df"] = [("*", "", 1, "df: cannot read\n", None)]
    out = host.run(step="postgres", rc=3)
    assert any("couldn't be read (df -Pk)" in r for r in out["refused"])
    assert _changed(host) == []


# The disk GC's config: absent, the space alone is gated (every test above).
# 80% of / used today, at 8000000 KiB of 10000000.


def test_a_step_that_would_cross_the_gcs_headroom_line_is_refused(host):
    host.run()
    host.log.write_text("")
    host.gc_conf.write_text("[sensor]\nalert_at_percent = 80\n")
    space(host, free=2000000, used=8000000)
    out = host.run(step="postgres", rc=3)
    assert any(
        "step postgres would take / to 81% used" in r
        and f"alert_at_percent of 80 ({host.gc_conf})" in r
        for r in out["refused"]
    ), out["refused"]
    assert out["gate"]["space"]["headroom"]["alert_at_percent"] == 80
    assert _changed(host) == []


def test_a_step_under_the_gcs_headroom_line_runs(host):
    host.run()
    host.log.write_text("")
    host.gc_conf.write_text("[gc]\ntiers = uv\n[sensor]\nalert_at_percent = 85\n")
    space(host, free=2000000, used=8000000)
    out = host.run(step="postgres")
    assert out["verdict"]["ok"] is True
    assert out["gate"]["space"]["headroom"]["projected_percent"] == 81


def test_a_bulk_that_would_cross_the_gcs_headroom_line_holds_nothing(host):
    host.gc_conf.write_text("[sensor]\nalert_at_percent = 80\n")
    space(host, free=2000000, used=8000000)
    out = host.run(rc=1)
    assert any("the bulk would take / to 81% used" in w for w in out["verdict"]["why"])
    assert not [a for _, a, _ in host.calls("apt-mark") if a.startswith("hold")]
    assert not host.calls("unattended-upgrade")


@pytest.mark.parametrize(
    "conf, why",
    [
        ("[sensor]\nalert_at_percent = 80 # tighter\n", "alert_at_percent is"),
        ("alert_at_percent = 80\n", "before any [section] header"),
        (None, "it isn't a regular file"),
    ],
    ids=["a-malformed-value", "no-section", "unreadable"],
)
def test_a_gc_config_that_cant_be_read_refuses_a_step(host, conf, why):
    host.run()
    host.log.write_text("")
    if conf is None:
        host.gc_conf.mkdir()
    else:
        host.gc_conf.write_text(conf)
    out = host.run(step="postgres", rc=3)
    assert any(
        r.startswith(f"{host.gc_conf}: ") and why in r for r in out["refused"]
    ), out["refused"]
    assert _changed(host) == []


@pytest.mark.skipif(
    os.geteuid() == 0,
    reason="chmod 000 does not restrict root, so the unreadable file is readable",
)
def test_a_gc_config_the_step_cant_read_refuses_it(tmp_path):
    host = _ready(Host(tmp_path))
    host.run()
    host.log.write_text("")
    host.gc_conf.write_text("[sensor]\n")
    host.gc_conf.chmod(0)
    out = host.run(step="postgres", rc=3)
    assert any("it couldn't be read" in r for r in out["refused"]), out["refused"]


# --- the bulk ---------------------------------------------------------------------


def test_the_bulk_records_the_before_versions_root_only(host):
    out = host.run()
    assert out["verdict"]["ok"] is True
    assert oct(host.run_dir.stat().st_mode & 0o777) == "0o700"
    for name in (
        "before-versions",
        "before-showhold",
        "before-showauto",
        "holds",
        "steps",
    ):
        assert oct((host.run_dir / name).stat().st_mode & 0o777) == "0o600", name
    assert "postgresql-16\t16.9-0ubuntu0.24.04.1" in host.record("before-versions")
    assert host.record("before-showauto") == "libpq5\n"
    # Recorded before anything was held.
    calls = [f"{n} {a}" for n, a, _ in host.calls()]
    assert calls.index("dpkg-query -W") < calls.index(
        next(c for c in calls if c.startswith("apt-mark hold"))
    )


def test_the_bulk_holds_each_groups_pending_packages_and_never_the_owners(host):
    host.owner_holds = ["libpq5"]
    out = host.run()
    assert out["holds"]["placed"] == {
        "postgres": ["postgresql-16"],
        "redis": ["redis-server"],
    }
    assert out["holds"]["owner"] == ["libpq5"]
    [hold] = [a for n, a, _ in host.calls("apt-mark") if a.startswith("hold")]
    assert hold == "hold postgresql-16 redis-server"
    assert host.record("holds") == "postgres postgresql-16\nredis redis-server\n"
    # The lists were refreshed first, then the bulk ran with the holds on.
    changed = _changed(host)
    assert changed[0] == "apt-get update --error-on=any"
    assert changed.index("apt-mark hold postgresql-16 redis-server") < changed.index(
        "unattended-upgrade -v"
    )
    apply = host.scripts.resolve() / "apply.sh"
    assert out["next"][:2] == [
        f'bash "{apply}" --approve --step postgres --run "{host.run_dir}": approval 3(a), a restart',
        f'bash "{apply}" --approve --step redis --run "{host.run_dir}": approval 3(a), a restart',
    ]


# --- a hold group's package the lane can't take (#488) ------------------------------
# host 6's security lane selected 37 packages, none in a hold group, but
# -updates had a newer containerd: the bulk held it, which the lane could
# never take, and releasing it took a held step that upgraded nothing.

PG_LATER = "16.10-0ubuntu0.24.04.1"
REDIS_LATER = "5:7.0.15-1ubuntu0.24.04.1"
CTRD_NOW = "1.7.28-0ubuntu1~24.04.1"
CONTAINERD = (
    f"Inst containerd [1.7.27-0ubuntu1~24.04.1] ({CTRD_NOW} "
    "Ubuntu:24.04/noble-updates [arm64])\n"
)


def _containerd_pending(host: Host, containerd: str = CTRD_NOW) -> Host:
    """containerd pending from -updates, and a dry run that counted every
    hold group's candidate, containerd's at CONTAINERD."""
    host.cases["apt-get"].insert(0, (SIM_ARGS, SIMULATION + CONTAINERD, 0, "", None))
    with (host.dry / "summary").open("a") as f:
        f.write(
            f"held_versions=postgresql-16={PG_LATER} libpq5={PG_LATER} "
            f"redis-server={REDIS_LATER} containerd={containerd}\n"
        )
    return host


def test_the_bulk_holds_only_what_the_lanes_selection_takes(host):
    out = _containerd_pending(host).run()
    assert out["holds"]["placed"] == {"postgres": ["postgresql-16", "libpq5"]}
    [hold] = [a for n, a, _ in host.calls("apt-mark") if a.startswith("hold")]
    assert hold == "hold postgresql-16 libpq5"
    # The span it was gated on counted the same steps.
    assert out["gate"]["run_span"]["held_steps"] == ["postgres"]
    assert not [n for n in out["next"] if "--step docker" in n or "--step redis" in n]


def test_a_candidate_that_moved_since_the_dry_run_is_still_held(host):
    # The dry run can't say whether the lane takes a release it never saw:
    # held, as before, rather than taken unheld by the bulk.
    out = _containerd_pending(host, containerd="1.7.27-0ubuntu1~24.04.2").run()
    assert out["holds"]["placed"]["docker"] == ["containerd"]
    assert "redis" not in out["holds"]["placed"]


CTRD_BEFORE = "1.7.27-0ubuntu1~24.04.1"


@pytest.mark.parametrize("after, taken", [(CTRD_BEFORE, False), (CTRD_NOW, True)])
def test_a_package_left_unheld_that_the_bulk_took_anyway_fails_it(host, after, taken):
    # CR 894: the narrowing's limit, made loud. A -security release behind an
    # unchanged, newer -updates candidate is outside the dry run's selection
    # and didn't move, so it's left unheld, and the bulk can still take it,
    # with none of its held step's protections. It can't be undone; it
    # fails the bulk, naming it, so the run takes the abort branch.
    _containerd_pending(host)
    host.cases["dpkg-query"].insert(
        0,
        (
            "-W",
            "libc6\t2.39-0ubuntu8.5\npostgresql-16\t16.9-0ubuntu0.24.04.1\n"
            f"containerd\t{CTRD_BEFORE}\n",
            0,
            "",
            None,
        ),
    )
    host.cases["dpkg-query"].insert(
        0, ("-W redis-server containerd", f"containerd\t{after}\n", 0, "", None)
    )
    out = host.run(rc=1 if taken else 0)
    assert out["holds"]["not_in_lane"] == ["redis-server", "containerd"]
    assert out["holds"]["taken_unheld"] == (["containerd"] if taken else [])
    why = [w for w in out["verdict"]["why"] if "containerd" in w]
    if taken:
        [w] = why
        assert f"unattended-upgrade took containerd ({CTRD_BEFORE} to {after})" in w
        assert "a docker package" in w and "held step" in w
        assert out["abort"]["instructions"][0].startswith("Stop: no further held step")
    else:
        assert why == [] and out["verdict"]["ok"] is True


@pytest.mark.parametrize("sudo", [True, "reset"])
def test_needrestart_mode_and_choom_reach_unattended_upgrade(tmp_path, sudo):
    host = _ready(Host(tmp_path, sudo=sudo))
    out = host.run()
    assert "NEEDRESTART_MODE=l\n" in host.record("bulk.log")
    # GNU time, where it's there, sits between them to read max RSS.
    [choom] = [a for _, a, _ in host.calls("choom")]
    assert choom.startswith("-n 0 -- ")
    assert choom.endswith(" unattended-upgrade -v")
    assert out["upgrade"]["upgraded"] == ["libc6"]
    assert out["upgrade"]["all_installed"] is True
    assert out["upgrade"]["max_rss_kib"] == 2048


def test_the_bulk_reprobes_into_the_run(host):
    host.run()
    assert (
        (host.tmp / "probe-calls")
        .read_text()
        .startswith(f"--config {host.knob_path} --host web-1 --today {TODAY}")
    )
    assert json.loads(host.record("probe-after-bulk.json")) == {"probe": "stub"}
    assert json.loads(host.result.stdout)["reprobe"]["error"] is None
    assert (
        oct((host.run_dir / "probe-after-bulk.json").stat().st_mode & 0o777) == "0o600"
    )


def test_a_reprobe_that_fails_says_why(host):
    (host.scripts / "probe.sh").write_text(
        '#!/usr/bin/env bash\necho "probe: reading" >&2\n'
        'echo "ERROR the probe broke" >&2\nexit 2\n'
    )
    out = host.run()
    # Never part of the verdict.
    assert out["verdict"]["ok"] is True
    assert out["reprobe"]["exit"] == 2
    assert out["reprobe"]["error"] == "ERROR the probe broke"
    assert "probe: reading\nERROR the probe broke\n" == host.record(
        "probe-after-bulk.err"
    )
    err = host.run_dir / "probe-after-bulk.err"
    assert oct(err.stat().st_mode & 0o777) == "0o600"


def test_lists_that_wont_refresh_hold_nothing_and_the_bulk_can_run_again(host):
    green = host.cases["apt-get"]
    host.cases["apt-get"] = [("update*", "", 100, "", None), *green]
    out = host.run(rc=1)
    assert out["abort"]["instructions"] == [
        "Nothing was held or upgraded: fix what failed, then run this step again."
    ]
    assert not [a for _, a, _ in host.calls("apt-mark") if a.startswith("hold")]
    host.cases["apt-get"] = green
    assert host.run()["verdict"]["ok"] is True


def _without_update(host: Host) -> Host:
    host.cases["apt-get"] = [
        c for c in host.cases["apt-get"] if not c[0].startswith("update")
    ]
    return host


def test_the_bulks_update_fails_on_any_source_that_fails(host):
    # #542: apt-get update exits 0 when one source fails, and leaves that
    # source's lists as they were: the bulk would upgrade against them.
    _without_update(host).apt_update(failed_source=True)
    out = host.run(rc=1)
    why = out["verdict"]["why"]
    assert any("apt-get update failed" in w for w in why), why
    assert out["abort"]["instructions"] == [
        "Nothing was held or upgraded: fix what failed, then run this step again."
    ]
    assert not [a for _, a, _ in host.calls("apt-mark") if a.startswith("hold")]
    assert "--error-on=any" in _updates(host)[0].split()
    assert "Failed to fetch" in host.record("apt-get-update.log")


def test_a_bulk_whose_sources_all_fetch_runs_with_error_on_any(host):
    assert host.run()["verdict"]["ok"] is True
    assert [u.split() for u in _updates(host)] == [["update", "--error-on=any"]]


def _updates(host: Host) -> list[str]:
    return [a for _, a, _ in host.calls("apt-get") if a.split()[:1] == ["update"]]


@pytest.mark.parametrize(
    "cmd, glob, why, held",
    [
        ("apt-get", SIM_ARGS, "apt-get -s dist-upgrade failed", False),
        ("dpkg-query", "-W", "the before-versions couldn't be recorded", False),
        ("apt-mark", "showauto", "apt-mark showauto couldn't be recorded", False),
        ("apt-mark", "hold *", "apt-mark hold failed", True),
    ],
)
def test_a_bulk_that_fails_before_its_upgrade_says_what_it_left(
    host, cmd, glob, why, held
):
    host.cases[cmd].insert(0, (glob, "", 1, "", None))
    out = host.run(rc=1)
    assert any(why in w for w in out["verdict"]["why"])
    assert not host.calls("unattended-upgrade")
    if held:
        # The holds were on record before apt-mark ran: the run is over.
        assert "bulk\tfailed\t" in host.record("steps")
    else:
        assert out["abort"]["instructions"] == [
            "Nothing was held or upgraded: fix what failed, then run this step again."
        ]
        assert not (host.run_dir / "holds").exists()


def test_a_bulk_that_already_started_is_refused(host):
    host.run()
    out = host.run(rc=3)
    assert any("bulk already started" in r for r in out["refused"])


# --- the verdict and the abort ------------------------------------------------------


@pytest.mark.parametrize(
    "uu, rc, audit, why",
    [
        ("Installing the upgrades failed!\n", 1, "", "unattended-upgrade exited 1"),
        (
            "Packages that will be upgraded: libc6\n",
            0,
            "",
            'neither "All upgrades installed"',
        ),
        (
            "All upgrades installed\n",
            0,
            "The following packages are in a mess:\n",
            "dpkg --audit isn't clean after the step",
        ),
    ],
)
def test_a_failing_verdict_stops_the_run_and_lists_its_holds(host, uu, rc, audit, why):
    # Clean before the step, then not.
    host.cases["dpkg"] = [
        (
            "--audit",
            "",
            0,
            "",
            f'if [ -e "{host.state}/ran" ]; then printf %s "{audit}"; fi; exit 0',
        )
    ]
    host.uu(uu, rc, before=f'touch "{host.state}/ran"; ')
    out = host.run(rc=1)
    assert out["verdict"]["ok"] is False
    assert any(why in w for w in out["verdict"]["why"])
    # Read past GNU time's status line on a failed run.
    assert out["upgrade"]["max_rss_kib"] == 2048
    # In the simulation's order.
    assert out["abort"]["holds_left"] == [
        {"step": "postgres", "package": "postgresql-16"},
        {"step": "postgres", "package": "libpq5"},
        {"step": "redis", "package": "redis-server"},
    ]
    assert any("exception held:<package>" in i for i in out["abort"]["instructions"])
    assert out["next"] == []
    # No held step follows an abort.
    out = host.run(step="postgres", rc=3)
    assert any("the run aborted at bulk" in r for r in out["refused"])


def test_a_hold_that_didnt_take_stops_the_bulk_before_it_upgrades(host):
    # apt-mark exits 0 having held only the first package.
    s = host.state
    host.cases["apt-mark"] = [
        ("hold *", "", 0, "", f'echo "$2" >> "{s}/holds"; exit 0'),
        *host.cases["apt-mark"],
    ]
    out = host.run(rc=1)
    [why] = out["verdict"]["why"]
    assert "not held: libpq5 redis-server" in why
    assert not host.calls("unattended-upgrade")
    assert out["abort"]["holds_left"] == [
        {"step": "postgres", "package": "postgresql-16"}
    ]


def test_a_hold_that_took_nothing_leaves_nothing_held(host):
    # showhold reads empty: no hold is left to release or declare.
    host.cases["apt-mark"].insert(0, ("hold *", "", 0, "", "exit 0"))
    out = host.run(rc=1)
    assert out["abort"]["holds_left"] == []


def test_a_release_that_didnt_take_is_still_left(host):
    # apt-mark exits 0, and the group stays held.
    host.run()
    host.cases["apt-mark"].insert(0, ("unhold *", "", 0, "", "exit 0"))
    out = host.run(step="postgres", rc=1)
    assert any("held besides" in w for w in out["verdict"]["why"])
    assert [h["package"] for h in out["abort"]["holds_left"]] == [
        "postgresql-16",
        "libpq5",
        "redis-server",
    ]


def test_a_step_its_record_cant_hold_isnt_green(host):
    # A directory where the steps file goes, as a full disk would refuse it.
    host.run_dir.mkdir()
    host.run_dir.chmod(0o700)
    (host.run_dir / "steps").mkdir()
    out = host.run(rc=1)
    assert out["verdict"]["ok"] is False
    assert any("steps couldn't be written" in w for w in out["verdict"]["why"])
    assert [h["package"] for h in out["abort"]["holds_left"]] == [
        "postgresql-16",
        "libpq5",
        "redis-server",
    ]


def test_nothing_to_upgrade_is_green(host):
    host.uu(
        "No packages found that can be upgraded unattended and no pending auto-removals\n"
    )
    out = host.run()
    assert out["verdict"]["ok"] is True
    assert out["upgrade"]["nothing_to_do"] is True


# --- held steps -------------------------------------------------------------------


def test_a_held_step_needs_a_green_bulk(host):
    out = host.run(step="postgres", rc=3)
    assert any("holds no bulk step" in r for r in out["refused"])


@pytest.mark.parametrize(
    "case, refused",
    [
        ("steps-unreadable", "steps couldn't be read"),
        ("no-bulk-line", "the run's bulk isn't green"),
        ("holds-unreadable", "holds couldn't be read"),
        ("no-before-showhold", "before-showhold couldn't be read"),
        ("no-wall-time", "dry-run holds no wall time"),
    ],
)
def test_a_held_step_refuses_a_run_whose_records_it_cant_read(host, case, refused):
    host.run()
    d = host.run_dir
    if case == "steps-unreadable":
        (d / "steps").unlink()
        (d / "steps").mkdir()
    elif case == "no-bulk-line":
        (d / "steps").write_text("redis\tok\t1\t1\t1\n")
    elif case == "holds-unreadable":
        (d / "holds").unlink()
        (d / "holds").mkdir()
    elif case == "no-before-showhold":
        (d / "before-showhold").unlink()
    else:
        (d / "dry-run").write_text("exit=0\ncount=4\n")
    out = host.run(step="postgres", rc=3)
    assert any(refused in r for r in out["refused"]), out["refused"]
    assert not [a for _, a, _ in host.calls("apt-mark") if a.startswith("unhold")]


def test_held_steps_release_only_their_own_holds_and_showhold_ends_as_recorded(host):
    host.owner_holds = ["nginx"]
    host.run()
    assert host.holds() == ["libpq5", "nginx", "postgresql-16", "redis-server"]
    out = host.run(step="postgres")
    assert out["holds"]["released"] == ["postgresql-16", "libpq5"]
    assert host.holds() == ["nginx", "redis-server"]
    assert out["next"][0].startswith(
        f'bash "{host.scripts.resolve() / "apply.sh"}" --approve --step redis'
    )
    out = host.run(step="redis")
    assert out["verdict"]["ok"] is True
    assert host.holds() == ["nginx"]
    # The reboot's latest start first, its maps being unread (#856).
    assert [s["step"] for s in out["starts"]] == ["reboot"]
    assert out["next"] == [
        out["starts"][0]["say"],
        "the reboot decision: reboot-and-record.md section 4",
    ]
    unholds = [a for _, a, _ in host.calls("apt-mark") if a.startswith("unhold")]
    assert unholds == ["unhold postgresql-16 libpq5", "unhold redis-server"]
    assert not [a for _, a, _ in host.calls("apt-mark") if "nginx" in a]
    out = host.run(step="redis", rc=3)
    assert any("already ran" in r for r in out["refused"])


def test_a_held_step_stops_its_restarters_around_the_restart_and_polls_health(host):
    host.run()
    out = host.run(step="postgres")
    changed = _changed(host)
    # Stopped, then released, then upgraded, then started again.
    i = changed.index("systemctl stop -- app-healthcheck.timer")
    assert changed[i + 1 : i + 4] == [
        "apt-mark unhold postgresql-16 libpq5",
        "unattended-upgrade -v",
        "systemctl start -- app-healthcheck.timer",
    ]
    assert out["restarters"] == [
        {"unit": "app-healthcheck.timer", "before": "active", "left_stopped": False}
    ]
    assert out["health"]["passed"] is True
    assert out["health"]["polls"] == 2
    log = host.record("postgres-health.log").splitlines()
    assert len(log) == 2
    assert all(line.endswith(" line 4 exit 0") for line in log)
    assert all(line[:4] == "2026" for line in log)


RECOVERY = "recovery curl -sf -X POST http://localhost:8000/api/v2/validate\n"
PG_LINE = "datastore postgres postgresql@16-main app\n"


def _posts(host: Host) -> list[int]:
    return [
        i for i, (n, a, _) in enumerate(host.calls()) if n == "curl" and "POST" in a
    ]


def _ds_held(
    host: Host,
    extra: str = PG_LINE,
    unit: str = "postgresql@16-main.service",
    restarts: bool = True,
) -> Host:
    """After a green bulk: the knob declares a datastore and a recovery line,
    and the held step's upgrade restarts UNIT, or restarts nothing. The bulk
    runs under the knob already set; its output is host.bulk."""
    host.bulk = host.run()
    host.knob(KNOB + extra + RECOVERY)
    (host.run_dir / "recovery-point").write_text("began 1\n")
    s = host.state
    host.cases["systemctl"].insert(
        0,
        (
            f"show*-- {unit}",
            "",
            0,
            "",
            f'if [ -e "{s}/upgraded" ]; then echo ActiveEnterTimestamp=@200; '
            "else echo ActiveEnterTimestamp=@100; fi; exit 0",
        ),
    )
    if restarts:
        host.uu("All upgrades installed\n", before=f'touch "{s}/upgraded"; ')
    return host


def test_a_held_step_proves_recovery_once_after_its_health_checks(host):
    # #423: a recovery line runs around a data-store step, and never in the
    # bulk or the gate.
    host.knob(KNOB + RECOVERY)
    _ds_held(host)
    assert not _posts(host)
    assert host.bulk["recovery"] is None
    out = host.run(step="postgres")
    [post] = _posts(host)
    polls = [
        i for i, (n, a, _) in enumerate(host.calls()) if n == "curl" and "POST" not in a
    ]
    assert post > max(polls)
    assert out["recovery"] == {
        "declared": 1,
        "restarted": ["postgresql@16-main.service"],
        "unread": [],
        "checks": [
            {
                "command": RECOVERY.split(" ", 1)[1].strip(),
                "line": 7,
                "exit": 0,
            }
        ],
        "passed": True,
    }
    assert out["verdict"]["ok"] is True


def test_a_held_step_that_restarts_no_datastore_runs_no_recovery_line(host):
    # CR 1294: a docker or tailscale step, one that restarted no declared
    # data store, makes no real request and writes no row.
    out = _ds_held(host, restarts=False).run(step="postgres")
    assert not _posts(host)
    rec = out["recovery"]
    assert (rec["restarted"], rec["checks"], rec["passed"]) == ([], [], None)
    assert "restarted no declared data store" in rec["skipped"]
    assert out["verdict"]["ok"] is True


def test_a_step_that_restarts_a_qdrant_container_through_dockerd_runs_recovery(host):
    # CR 1294: a docker step restarts the container, not its unit.
    s = host.state
    _ds_held(
        host,
        extra="datastore qdrant qdrant.service qdrant https://q.example:6333 -\n",
        unit="qdrant.service",
        restarts=False,
    )
    host.cases["docker"].insert(
        0,
        (
            "inspect *qdrant",
            "",
            0,
            "",
            f'if [ -e "{s}/upgraded" ]; then echo 2026-10-30T02:00:00Z; '
            "else echo 2026-10-30T01:00:00Z; fi; exit 0",
        ),
    )
    host.uu(
        "All upgrades installed\n",
        before=f'touch "{s}/restarted-dockerd" "{s}/upgraded"; ',
    )
    host.cases["systemctl"].insert(
        0, ("show*-- qdrant.service", "ActiveEnterTimestamp=@100\n", 0, "", None)
    )
    out = host.run(step="postgres")
    assert len(_posts(host)) == 1
    assert out["recovery"]["restarted"] == ["container:qdrant"]


def test_a_held_step_whose_datastores_start_cant_be_read_still_proves_recovery(host):
    # Unread is never "didn't restart": the proof runs, and says why.
    _ds_held(host)
    host.cases["systemctl"].insert(
        0, ("show*-- postgresql@16-main.service", "", 1, "", None)
    )
    out = host.run(step="postgres")
    assert len(_posts(host)) == 1
    assert out["recovery"]["unread"] == ["postgresql@16-main.service"]


def test_a_failed_recovery_check_fails_the_held_step(host):
    _ds_held(host)
    host.cases["curl"].insert(0, ("-sf -X POST*", "", 22, "", None))
    out = host.run(step="postgres", rc=1)
    assert out["recovery"]["passed"] is False
    assert any("recovery check on knob line 7" in w for w in out["verdict"]["why"])
    assert out["abort"]["restarters_stopped"] == ["app-healthcheck.timer"]


def test_a_recovery_line_never_runs_as_root(host):
    host.knob(
        KNOB.replace("health curl -sf http://localhost:8000/health\n", "") + RECOVERY
    )
    out = host.run(rc=3, env={"STUB_USER": "root"})
    assert any("never run as root" in r for r in out["refused"])


def test_a_restart_the_health_checks_never_pass_leaves_the_restarters_stopped(host):
    host.run()
    host.cases["curl"] = []
    host.on("curl", "*", "", rc=7)
    out = host.run("--health-within", "1", step="postgres", rc=1)
    assert out["health"]["passed"] is False
    assert any("didn't pass twice in a row" in w for w in out["verdict"]["why"])
    assert out["abort"]["restarters_stopped"] == ["app-healthcheck.timer"]
    assert "systemctl start -- app-healthcheck.timer" not in _changed(host)
    assert [h["package"] for h in out["abort"]["holds_left"]] == ["redis-server"]


@pytest.mark.parametrize("fails", ["stop", "unhold"])
def test_a_held_step_that_fails_before_its_upgrade_can_run_again(host, fails):
    # Two restarters: the second won't stop, or the release fails after both
    # have. Either way nothing was upgraded, so the step isn't recorded, the
    # restarters it stopped start again, and the group stays held.
    host.knob(KNOB + "restarter app-watchdog.service\n")
    host.unit("app-watchdog.service")
    host.run()
    green = (list(host.cases["systemctl"]), list(host.cases["apt-mark"]))
    if fails == "stop":
        host.cases["systemctl"].insert(
            0, ("stop -- app-watchdog.service", "", 1, "", None)
        )
    else:
        host.cases["apt-mark"].insert(0, ("unhold *", "", 100, "", None))
    out = host.run(step="postgres", rc=1)
    assert not host.calls("unattended-upgrade")[1:]
    assert out["holds"]["released"] == []
    if fails == "stop":
        assert not [a for _, a, _ in host.calls("apt-mark") if a.startswith("unhold")]
    assert "postgres" not in host.record("steps")
    assert host.holds() == ["libpq5", "postgresql-16", "redis-server"]
    assert out["abort"]["instructions"][0].startswith("Nothing was upgraded")
    assert [h["package"] for h in out["abort"]["holds_left"]] == [
        "postgresql-16",
        "libpq5",
        "redis-server",
    ]
    assert out["abort"]["restarters_stopped"] == []
    assert (host.state / "unit.app-healthcheck.timer").read_text() == "active\n"
    # Once it's fixed, the same step runs.
    host.cases["systemctl"], host.cases["apt-mark"] = green
    assert host.run(step="postgres")["verdict"]["ok"] is True


@pytest.mark.parametrize(
    "rc, why",
    [
        (1, "systemctl start app-healthcheck.timer failed"),
        # start exits 0, and the timer stays inactive.
        (0, "restarter app-healthcheck.timer is inactive after its start"),
    ],
)
def test_a_restarter_that_doesnt_come_back_fails_the_step(host, rc, why):
    host.run()
    host.cases["systemctl"].insert(
        0, ("start -- app-healthcheck.timer", "", rc, "", None)
    )
    out = host.run(step="postgres", rc=1)
    assert any(why in w for w in out["verdict"]["why"])
    assert out["abort"]["restarters_stopped"] == ["app-healthcheck.timer"]


@pytest.mark.parametrize("state, refused", [("active", True), ("inactive", False)])
def test_no_step_runs_into_the_runs_scheduled_reboot(host, state, refused):
    host.run()
    unit = "patching-hosts-reboot-20260929T153000Z"
    (host.run_dir / "reboot-chain.unit").write_text(f"{unit} 2026-09-29T15:32:00Z\n")
    host.on("systemctl", f"is-active -- {unit}.timer", f"{state}\n")
    out = host.run(step="postgres", rc=3 if refused else 0)
    assert any(
        f"reboot chain, {unit}.timer, is active" in r for r in out["refused"]
    ) is (refused)


def test_no_step_runs_while_the_runs_reboot_chain_does(host):
    host.run()
    unit = "patching-hosts-reboot-20260929T153000Z"
    (host.run_dir / "reboot-chain.unit").write_text(f"{unit} 2026-09-29T15:32:00Z\n")
    # Its timer has fired, and the chain is stopping services.
    host.on("systemctl", f"is-active -- {unit}.service", "active\n")
    out = host.run(step="postgres", rc=3)
    assert any(f"reboot chain, {unit}.service, is active" in r for r in out["refused"])


def test_a_restarter_the_host_doesnt_have_is_refused(host):
    # Misspelled: is-active reads it as inactive, and it would never stop.
    host.knob(KNOB.replace("app-healthcheck.timer", "app-healthchek.timer"))
    host.on("systemctl", "is-active -- app-healthchek.timer", "inactive\n", rc=4)
    host.show("app-healthchek.timer", LoadState="not-found")
    out = host.run(rc=3)
    [r] = [r for r in out["refused"] if "restarter" in r]
    assert "app-healthchek.timer (line 5) isn't a unit on this host" in r


def test_a_restarter_stopped_before_the_step_stays_stopped(host):
    host.unit("app-healthcheck.timer", "inactive")
    host.run()
    out = host.run(step="postgres")
    assert not [c for c in _changed(host) if c.startswith("systemctl")]
    assert out["restarters"][0]["before"] == "inactive"


# --- what it never does -------------------------------------------------------------


def test_a_whole_run_never_unmasks_enables_reboots_removes_or_purges(host):
    host.run()
    host.run(step="postgres")
    host.run(step="redis")
    for name, args, _ in host.calls():
        words = args.split()
        if name == "systemctl":
            assert words[0] in (
                "is-active",
                "stop",
                "start",
                "show",
                # The user@ units, whose maps the reboot's prediction reads (#365).
                "list-units",
            ), args
        if name == "apt-get":
            assert words[0] in ("update", "-s"), args
        if name == "apt-mark":
            assert words[0] in ("hold", "unhold", "showhold", "showauto"), args
        if name == "busctl":
            assert words[0] == "get-property", args
        assert name not in (*Host.NEVER, "needrestart"), name
    assert host.holds() == []


# --- a held version against the dry run's (#383) ------------------------------------
# broker's dry run counted tailscale 1.102.4 twice; the bulk's list refresh
# found 1.104.1, and the held step installed it, recorded by name alone.

PG_NOW = "16.10-0ubuntu0.24.04.1"
REDIS_NOW = "5:7.0.15-1ubuntu0.24.04.1"


def _counted(host: Host, held: str | None) -> Host:
    line = "" if held is None else f"held_versions={held}\n"
    (host.dry / "summary").write_text(
        f"began={TUE_1530 - 3600}\nexit=0\ncount=4\nwall_seconds=540\nsecurity_only=1\n"
        f"lists_refreshed=1\n{line}"
    )
    return host


def test_the_security_lane_records_held_versions_and_compares_none(host):
    # CR 238: the simulation's candidate is the newest from any pocket, and
    # the security lane takes the -security version (usa-wa), so a moved
    # candidate there names a version the step won't install.
    _counted(
        host,
        f"postgresql-16={PG_NOW} libpq5={PG_NOW} redis-server=5:7.0.15-1ubuntu0.24.04.0",
    )
    out = host.run()
    assert out["verdict"]["ok"] is True
    versions = {v["package"]: v for v in out["holds"]["versions"]}
    assert versions["redis-server"]["candidate"] == REDIS_NOW
    assert versions["redis-server"]["dry_run"] == "5:7.0.15-1ubuntu0.24.04.0"
    assert (
        "takes each package's -security version"
        in out["holds"]["versions_not_compared"]
    )
    assert out["verdict"]["version_moved"] == []
    # "<package> <version> <class>", the class the dry run read, or ? (CR 2543).
    assert f"redis-server {REDIS_NOW} " in host.record("hold-versions")
    newer = "16.11-0ubuntu0.24.04.1"
    host.cases["dpkg-query"].insert(
        0,
        (
            "-W postgresql-16 libpq5",
            f"postgresql-16\t{newer}\nlibpq5:arm64\t{PG_NOW}\n",
            0,
            "",
            None,
        ),
    )
    out = host.run(step="postgres")
    assert out["installed"][0]["version"] == newer
    assert out["verdict"]["version_moved"] == []


# --- Redis after a held step (#380) -------------------------------------------------
# noble's redis-server postinst restarts it: its own log says whether the
# process before shut down cleanly, and whether this one loaded its data.

REDIS_LOG_BEFORE = (
    "100:C 12 Oct 2026 00:00:00.000 # oO0OoO0OoO0Oo Redis is starting oO0OoO0OoO0Oo\n"
    "100:M 13 Oct 2026 04:17:26.829 # Redis is now ready to exit, bye bye...\n"
    "414:C 13 Oct 2026 04:17:27.000 # oO0OoO0OoO0Oo Redis is starting oO0OoO0OoO0Oo\n"
)


def _redis_held(host: Host, after: str, restarts: bool = True) -> Host:
    """After a green bulk: a Redis the knob declares, logging to a file, and
    an upgrade that restarts it, or doesn't."""
    host.run()
    host.knob(KNOB + "datastore redis redis-server\n")
    (host.run_dir / "recovery-point").write_text("began 1\n")
    log = host.tmp / "redis-server.log"
    log.write_text(REDIS_LOG_BEFORE + after)
    conf = host.tmp / "redis.conf"
    conf.write_text(f"appendonly yes\nlogfile {log}\n")
    s = host.state
    host.cases["systemctl"].insert(
        0,
        (
            "show*-- redis-server.service",
            "",
            0,
            "",
            f'if [ -e "{s}/upgraded" ]; then t=@200; else t=@100; fi; '
            f'printf "ActiveEnterTimestamp=%s\\nMainPID=414\\n'
            f'ExecStart={{ path=/usr/bin/redis-server ; argv[]=/usr/bin/redis-server {conf} ; }}\\n" "$t"; exit 0',
        ),
    )
    if restarts:
        host.uu("All upgrades installed\n", before=f'touch "{s}/upgraded"; ')
    return host


LOADED_READY = (
    "414:M 13 Oct 2026 04:17:27.300 * DB loaded from base file appendonly.aof.3.base.rdb: 0.014 seconds\n"
    "414:M 13 Oct 2026 04:17:27.346 * Ready to accept connections tcp\n"
)


def test_a_held_step_that_restarts_a_redis_reads_its_log(host):
    out = _redis_held(host, LOADED_READY).run(step="postgres")
    [r] = out["redis"]
    assert (r["unit"], r["restarted"], r["ok"], r["attempts"]) == (
        "redis-server.service",
        True,
        True,
        1,
    )
    assert "logged a clean shutdown" in r["evidence"]
    assert out["verdict"]["ok"] is True
    # The dry run, the health checks, then its log, as long again.
    assert out["gate"]["span"]["expected_seconds"] == 540 + 300 + 300


def test_a_held_step_whose_redis_found_no_aof_fails(host):
    lost = (
        "414:M 13 Oct 2026 04:17:27.300 * Creating AOF base file appendonly.aof.1.base.rdb on server start\n"
        "414:M 13 Oct 2026 04:17:27.346 * Ready to accept connections tcp\n"
    )
    out = _redis_held(host, lost).run(step="postgres", rc=1)
    assert any(
        "redis-server.service after the step: process 414 found no AOF at its start"
        in w
        for w in out["verdict"]["why"]
    ), out["verdict"]


def test_a_held_step_that_didnt_restart_a_redis_doesnt_read_its_log(host):
    out = _redis_held(host, "", restarts=False).run(step="postgres")
    assert out["redis"] == [{"unit": "redis-server.service", "restarted": False}]
    assert out["verdict"]["ok"] is True


# --- Qdrant (#367) ------------------------------------------------------------------

QURL = "https://q.example:6333"


def _qdrant_held(host: Host, now: dict[str, int], restarts: bool = True) -> Host:
    """After a green bulk: a Qdrant the knob declares, its recovery point's
    counts in the run, and an upgrade that restarts it, or doesn't."""
    host.run()
    host.knob(KNOB + f"datastore qdrant qdrant.service qdrant {QURL} -\n")
    counts = host.run_dir / "qdrant-counts.txt"
    counts.write_text("a 10\nb 20\n")
    (host.run_dir / "recovery-point").write_text(
        f"began 1\ncounts qdrant qdrant.service {counts}\n"
    )
    s = host.state
    host.cases["systemctl"].insert(
        0,
        (
            "show*-- qdrant.service",
            "",
            0,
            "",
            f'if [ -e "{s}/upgraded" ]; then echo ActiveEnterTimestamp=@200; '
            "else echo ActiveEnterTimestamp=@100; fi; exit 0",
        ),
    )
    if restarts:
        host.uu("All upgrades installed\n", before=f'touch "{s}/upgraded"; ')
    names = ",".join(f'{{"name":"{c}"}}' for c in now)
    host.cases["curl"].insert(
        0,
        (
            f"* {QURL}/collections",
            f'{{"result":{{"collections":[{names}]}}}}\n',
            0,
            "",
            None,
        ),
    )
    for c, n in now.items():
        host.cases["curl"].insert(
            0,
            (
                f"* {QURL}/collections/{c}/points/count",
                f'{{"result":{{"count":{n}}}}}\n',
                0,
                "",
                None,
            ),
        )
    return host


def test_a_held_step_that_restarts_a_qdrant_checks_its_counts(host):
    out = _qdrant_held(host, {"a": 12, "b": 20}).run(step="postgres")
    [q] = out["qdrant"]
    assert (q["unit"], q["restarted"], q["ok"]) == ("qdrant.service", True, True)
    assert "1 counts moved" in q["evidence"]
    assert out["verdict"]["ok"] is True
    # CR 218: the dry run, the health checks, then the counts, as long again.
    assert out["gate"]["span"]["expected_seconds"] == 540 + 300 + 300


def test_a_held_step_waits_for_a_restarted_qdrant_to_answer(host):
    # CR 218: Qdrant loads its collections before it serves its API.
    _qdrant_held(host, {"a": 10, "b": 20})
    n = host.state / "collections-asked"
    host.cases["curl"].insert(
        0,
        (
            f"* {QURL}/collections",
            "",
            0,
            "",
            f'echo x >> "{n}"; if [ "$(wc -l < "{n}")" -lt 3 ]; then exit 7; fi; '
            """echo '{"result":{"collections":[{"name":"a"},{"name":"b"}]}}'; exit 0""",
        ),
    )
    out = host.run(step="postgres")
    [q] = out["qdrant"]
    assert (q["ok"], q["attempts"]) == (True, 3)
    assert out["verdict"]["ok"] is True


def test_a_held_step_that_empties_a_qdrant_collection_fails(host):
    out = _qdrant_held(host, {"a": 0, "b": 20}).run(
        "--health-within", "2", step="postgres", rc=1
    )
    assert out["qdrant"][0]["attempts"] == 2
    assert out["qdrant"][0]["ok"] is False
    assert any(
        "qdrant.service after the step, asked 2 times in " in w
        and "lost against" in w
        and "a (emptied; it held 10)" in w
        for w in out["verdict"]["why"]
    )


def test_a_held_step_that_didnt_restart_a_qdrant_doesnt_count_it(host):
    out = _qdrant_held(host, {"a": 10, "b": 20}, restarts=False).run(step="postgres")
    assert out["qdrant"] == [{"unit": "qdrant.service", "restarted": False}]
    assert not [a for _, a, _ in host.calls("curl") if "points/count" in a]


def test_a_qdrant_whose_start_cant_be_read_is_unknown_not_unrestarted(host):
    # CR 222: two unread start times compare equal.
    _qdrant_held(host, {"a": 10, "b": 20})
    host.cases["systemctl"].insert(0, ("show*-- qdrant.service", "", 1, "", None))
    out = host.run(step="postgres")
    assert out["qdrant"] == [{"unit": "qdrant.service", "restarted": None}]
    assert any("whether qdrant.service restarted" in n for n in out["next"])


def test_a_qdrant_that_answers_slowly_is_asked_only_as_long_as_the_span_budgets(host):
    # CR 226: an attempt can take far longer than a second.
    _qdrant_held(host, {"a": 10, "b": 20})
    host.cases["curl"].insert(
        0, (f"* {QURL}/collections", "", 0, "", "/bin/sleep 2; exit 28")
    )
    out = host.run("--health-within", "3", step="postgres", rc=1)
    [q] = out["qdrant"]
    # The attempt cap is 3, and the time bound stops it first: after the
    # second attempt, or the first when a loaded machine stretches it past
    # 3 s. Never a fixed count, which a busy run made flaky (CR 230).
    assert q["ok"] is False and 1 <= q["attempts"] < 3
