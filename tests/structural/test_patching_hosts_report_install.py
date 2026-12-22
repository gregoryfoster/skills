"""patching-hosts: the daily report's install (#486, the 12-01 amendment).

`install-report.sh` installs `patching-hosts-report.service` and `.timer`
from the repo's checkout, so an executor can carry the report through a
move: install on `<name>-next` in the rehearsal, turn the timer on only
after the cutover.

What this file pins, under `--root` (no systemctl):

- the units are fixed names, rendered with this checkout's report.sh, the
  knob, `--host` and the knob's key file: a `Type=oneshot` as root, with
  `LoadCredential=`, the sandbox #486 measured, and a daily timer with
  `RandomizedDelaySec=1h` and `Persistent=true`;
- it's idempotent: a second install writes nothing, and `--check` writes
  nothing and exits 1 only when a unit would change;
- it never enables the timer, and needs no key file, only says whether it's
  ready;
- it refuses a knob with no report line for the host, or one only in a glob
  section, a path a unit file can't hold as written, and a non-root run
  without `--root`;
- `--host` is pinned, so on `<name>-next` the knob's `[host <name>]` applies;
- the timer's time (#753) is the knob's `at HH:MM`, or `--at HH:MM` over it:
  `OnCalendar=` at that UTC time with a short fixed delay; with none, the
  bytes every install wrote before. `--check` reads a timer at another time
  as changed.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env, skill_copy

INSTALL = SKILL / "scripts" / "install-report.sh"
KNOB = (
    "class production\nposture automatic\n"
    "[host web-1]\nreport web-1 http://inventory.example.ts.net:8000 /etc/patching-hosts/inventory-key\n"
)
UNITS = "etc/systemd/system"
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
    assert out["changed"] == [
        "patching-hosts-report.service",
        "patching-hosts-report.timer",
    ]
    assert out["service"] == "patching-hosts-report.service"
    assert (out["host"], out["vm"]) == ("web-1", "web-1")
    assert out["timer_enabled"] is None


def test_the_install_never_enables_starts_or_stops_a_unit():
    # Under --root it calls no systemctl at all, so the claim is pinned on
    # the code that runs on a host (CR 3324): daemon-reload and is-enabled,
    # and enable only in the usage's advice to the owner.
    text = (SKILL / "scripts" / "install-report.sh").read_text() + (
        SKILL / "scripts" / "_unit-lib.sh"
    ).read_text()
    assert set(re.findall(r"systemctl ([a-z-]+)", text)) == {
        "daemon-reload",
        "is-enabled",
        "enable",
    }
    enables = [line.strip() for line in text.splitlines() if "systemctl enable" in line]
    assert enables == ["systemctl enable --now patching-hosts-report.timer"]


def test_every_doc_that_turns_the_timer_on_starts_it_too():
    # A plain enable waits for the next boot: a cutover that renames the VM
    # without one would send the manual start's reading, then none (CR 3325).
    docs = [SKILL / "SKILL.md", *sorted((SKILL / "references").rglob("*.md"))]
    found = []
    for doc in docs:
        for m in re.finditer(
            r"systemctl enable[^`]*patching-hosts-report\.timer", doc.read_text()
        ):
            found.append((doc.name, m.group(0)))
    assert found, "no doc turns the report's timer on"
    assert all("--now" in cmd for _, cmd in found), found


def _install_at(tmp_path, knob):
    knob.parent.mkdir(parents=True)
    knob.write_text(KNOB)
    return subprocess.run(
        [
            "bash",
            str(AT["scripts"] / INSTALL.name),
            "--host",
            "web-1",
            "--config",
            str(knob),
            "--root",
            str(tmp_path / "root"),
        ],
        capture_output=True,
        text=True,
        env=clean_env(),
    )


def test_a_path_with_an_ampersand_renders_whole(tmp_path):
    # Bash 5.2's patsub_replacement would turn & into the match (CR 3317).
    knob = tmp_path / "R&D" / ".skills" / "patching-hosts"
    r = _install_at(tmp_path, knob)
    assert r.returncode == 0, r.stderr
    assert f"--config {knob}" in _unit(tmp_path, "patching-hosts-report.service")


def test_a_dollar_in_a_path_refuses(tmp_path):
    # systemd expands $VAR in ExecStart= (CR 3321).
    r = _install_at(tmp_path, tmp_path / "a$b" / ".skills" / "patching-hosts")
    assert r.returncode == 2
    assert "can't hold this path" in r.stderr


def test_the_service_is_a_sandboxed_oneshot_with_its_key_as_a_credential(tmp_path):
    _install(tmp_path)
    svc = _unit(tmp_path, "patching-hosts-report.service")
    lines = svc.splitlines()
    knob = tmp_path / "repo" / ".skills" / "patching-hosts"
    report = AT["scripts"] / "report.sh"
    for want in (
        "Type=oneshot",
        "User=root",
        f"ExecStart=/bin/bash {report} --host web-1 --config {knob}",
        "LoadCredential=inventory-key:/etc/patching-hosts/inventory-key",
        "TimeoutStartSec=15min",
        "ProtectSystem=strict",
        "ProtectHome=read-only",
        "PrivateTmp=yes",
    ):
        assert want in lines, (want, svc)
    assert not re.search(r"@[A-Z_]+@", svc), svc


def test_the_timer_is_daily_spread_over_an_hour_and_catches_up(tmp_path):
    _install(tmp_path)
    lines = _unit(tmp_path, "patching-hosts-report.timer").splitlines()
    for want in (
        "OnCalendar=daily",
        "RandomizedDelaySec=1h",
        "Persistent=true",
        "WantedBy=timers.target",
    ):
        assert want in lines


def test_a_second_install_writes_nothing(tmp_path):
    _install(tmp_path)
    p = tmp_path / "root" / UNITS / "patching-hosts-report.service"
    os.utime(p, (1, 1))
    assert _out(_install(tmp_path))["changed"] == []
    assert p.stat().st_mtime == 1


def test_check_writes_nothing_and_says_what_differs(tmp_path):
    _install(tmp_path)
    assert _out(_install(tmp_path, "--check"))["changed"] == []
    p = tmp_path / "root" / UNITS / "patching-hosts-report.timer"
    p.write_text("[Timer]\nOnCalendar=hourly\n")
    r = _install(tmp_path, "--check", rc=1)
    assert _out(r)["changed"] == ["patching-hosts-report.timer"]
    assert p.read_text() == "[Timer]\nOnCalendar=hourly\n"


def test_a_moved_key_file_rewrites_the_service(tmp_path):
    _install(tmp_path)
    out = _out(
        _install(
            tmp_path,
            knob=KNOB.replace(
                "/etc/patching-hosts/inventory-key", "/etc/inventory/key"
            ),
        )
    )
    assert out["changed"] == ["patching-hosts-report.service"]
    assert "LoadCredential=inventory-key:/etc/inventory/key" in _unit(
        tmp_path, "patching-hosts-report.service"
    )


def test_no_key_file_is_said_and_never_refused(tmp_path):
    r = _install(tmp_path)
    assert _out(r)["key_file_ok"] is False
    assert "the key file isn't there yet" in r.stderr


def test_a_key_file_another_mode_isnt_ready(tmp_path):
    key = tmp_path / "root" / "etc" / "patching-hosts" / "inventory-key"
    key.parent.mkdir(parents=True)
    key.write_text("k\n")
    key.chmod(0o644)
    assert _out(_install(tmp_path))["key_file_ok"] is False


@pytest.mark.parametrize(
    "knob",
    [
        "class production\nposture automatic\n",
        KNOB.replace("[host web-1]", "[host web-*]"),
        KNOB.replace("[host web-1]", "[host db-1]"),
    ],
    ids=["no-line", "glob-section", "another-host"],
)
def test_no_report_line_for_the_host_refuses(tmp_path, knob):
    r = _install(tmp_path, knob=knob, rc=2)
    assert "no report line for web-1" in r.stderr
    assert not (tmp_path / "root" / UNITS).exists()


def test_the_host_is_pinned_whatever_the_hostname(tmp_path):
    # On <name>-next during a move, --host <name> keeps the knob's section.
    _install(tmp_path)
    assert "--host web-1 " in _unit(tmp_path, "patching-hosts-report.service")


def test_a_path_a_unit_file_cant_hold_refuses(tmp_path):
    knob = tmp_path / "my repo" / ".skills" / "patching-hosts"
    knob.parent.mkdir(parents=True)
    knob.write_text(KNOB)
    r = subprocess.run(
        [
            "bash",
            str(AT["scripts"] / INSTALL.name),
            "--host",
            "web-1",
            "--config",
            str(knob),
            "--root",
            str(tmp_path / "root"),
        ],
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert r.returncode == 2, r.stderr
    assert "can't hold this path" in r.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write /etc/systemd/system")
def test_a_non_root_install_without_root_refuses(tmp_path):
    r = _install(tmp_path, root=False, rc=2)
    assert "run as root" in r.stderr


# --- #753: the timer's time ---------------------------------------------------------

AT_KNOB = KNOB.replace("inventory-key\n", "inventory-key at 06:40\n")
AT_LINES = (
    "OnCalendar=*-*-* 06:40:00 UTC",
    "RandomizedDelaySec=5min",
    "FixedRandomDelay=yes",
    "Persistent=true",
)


def _timer(tmp: Path) -> list[str]:
    return _unit(tmp, "patching-hosts-report.timer").splitlines()


def test_the_knobs_time_renders_the_timer_at_it(tmp_path):
    out = _out(_install(tmp_path, knob=AT_KNOB))
    assert out["at"] == "06:40"
    lines = _timer(tmp_path)
    for want in AT_LINES:
        assert want in lines, lines
    assert "OnCalendar=daily" not in lines
    assert _out(_install(tmp_path, "--check", knob=AT_KNOB))["changed"] == []


def test_at_renders_the_timer_at_that_time_over_the_knobs(tmp_path):
    out = _out(_install(tmp_path, "--at", "21:05", knob=AT_KNOB))
    assert out["at"] == "21:05"
    assert "OnCalendar=*-*-* 21:05:00 UTC" in _timer(tmp_path)


def test_check_reports_a_timer_at_another_time_as_changed(tmp_path):
    _install(tmp_path, "--at", "06:40")
    assert _out(_install(tmp_path, "--check", "--at", "06:40"))["changed"] == []
    r = _install(tmp_path, "--check", "--at", "07:00", rc=1)
    assert _out(r)["changed"] == ["patching-hosts-report.timer"]
    # Without --at, the knob says daily: the timer at 06:40 differs too.
    r = _install(tmp_path, "--check", rc=1)
    assert _out(r)["changed"] == ["patching-hosts-report.timer"]
    assert "OnCalendar=*-*-* 06:40:00 UTC" in _timer(tmp_path)


def test_without_a_time_the_timer_is_the_bytes_it_always_was(tmp_path):
    out = _out(_install(tmp_path))
    assert out["at"] is None
    tmpl = (
        SKILL / "assets" / "report" / "patching-hosts-report.timer.tmpl"
    ).read_text()
    want = tmpl.replace("@SCHEDULE@", "OnCalendar=daily\nRandomizedDelaySec=1h")
    assert _unit(tmp_path, "patching-hosts-report.timer") == want


@pytest.mark.parametrize("value", ["6:40", "24:00", "06:40:00", "06h40", ""])
def test_at_refuses_anything_but_hh_mm(tmp_path, value):
    r = _install(tmp_path, "--at", value, rc=2)
    assert "--at takes HH:MM" in r.stderr
    assert not (tmp_path / "root" / UNITS).exists()
