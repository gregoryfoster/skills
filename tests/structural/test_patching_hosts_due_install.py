"""patching-hosts: the patch-due check's install (#625).

`install-due.sh` installs `patching-hosts-due.service` and `.timer` from
the repo's checkout, as `install-report.sh` installs the daily report's,
over the same `_unit-lib.sh`.

What this file pins, under `--root` (no systemctl):

- the units are fixed names, rendered with this checkout's patch-due.sh,
  the knob, `--host` and the knob's key file: a `Type=oneshot` as root,
  the key as the `status-checkin-key` credential the drift check names
  (#641), the report's sandbox, and two state directories: the quiet
  marker's, on a host with no report too, and the check's own;
- the timer is processor#118's: hourly at :00:30, on the second, five
  minutes after a boot, and no catch-up of a missed hour;
- it's idempotent: a second install writes nothing, and `--check` writes
  nothing and exits 1 only when a unit would change;
- it never enables the timer, and needs no key file, only says whether
  it's ready;
- it refuses a knob with no patch-due line for the host, a host whose
  posture isn't scheduled, one with no weekday or `#N` window, a path a
  unit file can't hold, and a non-root run without `--root`.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env, skill_copy

INSTALL = SKILL / "scripts" / "install-due.sh"
MONITOR = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
KNOB = (
    "class production\nposture scheduled\nwindow Mon 23:00-05:00\n"
    f"[host web-1]\npatch-due {MONITOR}\n"
)
UNITS = "etc/systemd/system"
SERVICE = "patching-hosts-due.service"
TIMER = "patching-hosts-due.timer"
# The skill as the tests install it: a copy outside this checkout.
AT: dict[str, Path] = {}


@pytest.fixture(scope="module", autouse=True)
def _outside_a_worktree(tmp_path_factory):
    AT["scripts"] = skill_copy(tmp_path_factory) / "scripts"
    yield
    AT.clear()


def _install(tmp: Path, *args: str, knob: str = KNOB, rc: int = 0, root: bool = True):
    knob_path = tmp / "repo" / ".skills" / "patching-hosts"
    knob_path.parent.mkdir(parents=True, exist_ok=True)
    knob_path.write_text(knob)
    cmd = [
        "bash",
        str(AT["scripts"] / INSTALL.name),
        "--host",
        "web-1",
        "--config",
        str(knob_path),
    ]
    if root:
        cmd += ["--root", str(tmp / "root")]
    r = subprocess.run(
        [*cmd, *args], capture_output=True, text=True, env=clean_env(), cwd=tmp
    )
    assert r.returncode == rc, f"exit {r.returncode}\n{r.stdout}\n{r.stderr}"
    return r


def _out(r) -> dict:
    return json.loads(r.stdout)


def _unit(tmp: Path, name: str) -> str:
    return (tmp / "root" / UNITS / name).read_text()


def test_the_first_install_writes_both_units_and_leaves_the_timer_off(tmp_path):
    out = _out(_install(tmp_path))
    assert out["changed"] == [SERVICE, TIMER]
    assert (out["service"], out["timer"]) == (SERVICE, TIMER)
    assert (out["host"], out["monitor"]) == ("web-1", MONITOR)
    assert out["key_file"] == "/etc/patching-hosts/status-checkin.key"
    assert out["timer_enabled"] is None


def test_the_install_never_enables_starts_or_stops_a_unit():
    text = INSTALL.read_text() + (SKILL / "scripts" / "_unit-lib.sh").read_text()
    assert set(re.findall(r"systemctl ([a-z-]+)", text)) == {
        "daemon-reload",
        "is-enabled",
        "enable",
    }
    enables = [line.strip() for line in text.splitlines() if "systemctl enable" in line]
    assert enables == ["systemctl enable --now patching-hosts-due.timer"]


def test_every_doc_that_turns_the_timer_on_starts_it_too():
    docs = [SKILL / "SKILL.md", *sorted((SKILL / "references").rglob("*.md"))]
    found = [
        (doc.name, m.group(0))
        for doc in docs
        for m in re.finditer(
            r"systemctl enable[^`]*patching-hosts-due\.timer", doc.read_text()
        )
    ]
    assert found, "no doc turns the patch-due timer on"
    assert all("--now" in cmd for _, cmd in found), found


def test_the_service_is_a_sandboxed_root_oneshot_with_its_key_as_a_credential(
    tmp_path,
):
    _install(tmp_path)
    svc = _unit(tmp_path, SERVICE)
    knob = tmp_path / "repo" / ".skills" / "patching-hosts"
    due = AT["scripts"] / "patch-due.sh"
    assert "\nType=oneshot\n" in svc
    assert "\nUser=root\n" in svc
    assert f"\nExecStart=/bin/bash {due} --host web-1 --config {knob}\n" in svc
    assert (
        "\nLoadCredential=status-checkin-key:/etc/patching-hosts/status-checkin.key\n"
        in svc
    )
    for line in (
        "ProtectSystem=strict",
        "ProtectHome=read-only",
        "PrivateTmp=yes",
        "StateDirectory=patching-hosts-report patching-hosts-due",
        "TimeoutStartSec=15min",
    ):
        assert f"\n{line}\n" in svc, line
    assert "ReadWritePaths" not in svc
    assert "@" not in svc.replace("@KEY", "")


def test_the_timer_is_hourly_on_the_second_after_the_hour(tmp_path):
    _install(tmp_path)
    tmr = _unit(tmp_path, TIMER)
    for line in (
        "OnCalendar=*-*-* *:00:30",
        "AccuracySec=1s",
        "OnBootSec=5min",
        "WantedBy=timers.target",
    ):
        assert f"\n{line}\n" in tmr, line
    assert "Persistent" not in tmr
    assert "RandomizedDelaySec" not in tmr


def test_a_second_install_writes_nothing(tmp_path):
    _install(tmp_path)
    before = _unit(tmp_path, SERVICE), _unit(tmp_path, TIMER)
    assert _out(_install(tmp_path))["changed"] == []
    assert (_unit(tmp_path, SERVICE), _unit(tmp_path, TIMER)) == before


def test_check_writes_nothing_and_says_what_differs(tmp_path):
    assert _out(_install(tmp_path, "--check", rc=1))["changed"] == [SERVICE, TIMER]
    assert not (tmp_path / "root" / UNITS / SERVICE).exists()
    _install(tmp_path)
    assert _out(_install(tmp_path, "--check"))["changed"] == []
    (tmp_path / "root" / UNITS / TIMER).write_text("edited by hand\n")
    assert _out(_install(tmp_path, "--check", rc=1))["changed"] == [TIMER]
    assert _unit(tmp_path, TIMER) == "edited by hand\n"


def test_a_key_file_in_the_line_rewrites_the_service(tmp_path):
    _install(tmp_path)
    knob = KNOB.replace(MONITOR, f"{MONITOR} /etc/status/key")
    assert _out(_install(tmp_path, knob=knob))["changed"] == [SERVICE]
    assert "\nLoadCredential=status-checkin-key:/etc/status/key\n" in _unit(
        tmp_path, SERVICE
    )


def test_no_key_file_is_said_and_never_refused(tmp_path):
    r = _install(tmp_path)
    assert _out(r)["key_file_ok"] is False
    assert "key file" in r.stderr


@pytest.mark.parametrize(
    "knob",
    [
        "posture scheduled\nwindow Mon 23:00-05:00\n",
        f"posture scheduled\n[host web-*]\npatch-due {MONITOR}\n",
        f"posture scheduled\n[host db-1]\npatch-due {MONITOR}\n",
    ],
    ids=["none", "glob", "other-host"],
)
def test_no_patch_due_line_for_the_host_refuses(tmp_path, knob):
    r = _install(tmp_path, knob=knob, rc=2)
    assert "patch-due" in r.stderr
    assert not (tmp_path / "root" / UNITS).exists()


@pytest.mark.parametrize("posture", ["automatic", None])
def test_a_host_that_isnt_scheduled_refuses(tmp_path, posture):
    knob = KNOB.replace(
        "posture scheduled\n", f"posture {posture}\n" if posture else ""
    )
    r = _install(tmp_path, knob=knob, rc=2)
    assert "scheduled" in r.stderr
    assert not (tmp_path / "root" / UNITS).exists()


@pytest.mark.parametrize(
    "windows",
    ["window 2026-12-20 01:00-05:00 one-off\n", ""],
    ids=["dated-only", "none"],
)
def test_a_host_with_no_weekday_or_week_window_refuses(tmp_path, windows):
    # CR 4221: the check would alert knob every hour from the first one.
    r = _install(tmp_path, knob=KNOB.replace("window Mon 23:00-05:00\n", windows), rc=2)
    assert "weekday or #N window" in r.stderr
    assert not (tmp_path / "root" / UNITS / SERVICE).exists()


def test_a_path_a_unit_file_cant_hold_refuses(tmp_path):
    knob = KNOB.replace(MONITOR, f"{MONITOR} /etc/status$HOME/key")
    r = _install(tmp_path, knob=knob, rc=2)
    assert "can't hold" in r.stderr


def test_a_non_root_install_without_root_refuses(tmp_path):
    import os

    if os.geteuid() == 0:
        pytest.skip("runs as root")
    r = _install(tmp_path, root=False, rc=2)
    assert "run as root" in r.stderr


def test_help_says_it_never_enables_and_how_to():
    out = subprocess.run(
        ["bash", str(INSTALL), "--help"], capture_output=True, text=True, check=True
    ).stdout
    assert "systemctl enable --now patching-hosts-due.timer" in out
    assert "--check" in out
