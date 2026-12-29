"""deploying-releases' drift check, its host half: the host against the live release (#741).

Version 2 of ``assets/drift/deploy_drift.py`` compares a host's installed units,
their drop-ins and the repo's ``host_configs`` with the live release, by a copy
of the core's rules (decision 1). This file holds:

- **the copy equal to the core**: the core's own bash functions, cut from
  ``assets/deploy.sh`` and run over the same unit sets as the module's Python,
  must agree on every unit's target, the live set, what a deploy would install,
  the units in no release and the host configs that differ. A rule changed in
  one copy and not the other fails here. The core needs bash 4.4 (``[-1]``, empty arrays under ``-u``), so
  on macOS's 3.2 this skips loudly, and ``GNUBIN_REQUIRED=1`` fails it;
- **the findings**: a live unit missing, differing or carrying a drop-in the
  release doesn't own is a ``unit`` fault (decision 3: the four directories it
  named, the administrator's ``/usr/local/lib/systemd/system`` and each dash
  prefix's, CR 4323, one finding per drop-in, CR 4329); a dev unit is never
  compared (4); a ``host_configs`` file
  missing, differing or unreadable is a ``host_config`` fault (5); a unit in no
  release is named, never a fault;
- **the mark** (#925): the core's ``live.unproved`` is an ``unproved`` fault that
  names live's build and the command that proves it; dev's is not read;
- **the verdict**: one fault key by precedence, ``unstamped`` > ``off_main`` >
  ``unproved`` > ``unit`` > ``lag`` > ``host_config``, and a host finding sent
  when GitHub is silent (2).

Host paths are read under the module's ``HOST``, a tmp tree here. Portable
apart from the differential test: no host tools beyond python.
"""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.deploying_releases_rig import CORE, _cannot_run
from tests.structural.test_deploying_releases_drift import LIVE, config, drift

ROOT = "/srv/acme"


def unit(workdir: str | None = f"{ROOT}/live", extra: str = "") -> str:
    """A service file; *workdir* ``None`` for none."""
    wd = "" if workdir is None else f"WorkingDirectory={workdir}\n"
    return f"[Service]\nType=oneshot\n{wd}ExecStart=/bin/true\n{extra}"


TIMER = "[Timer]\nOnUnitActiveSec=1h\n"
#: The drift unit, as the template runs the module: what names the project.
DRIFT_UNIT = (
    f"[Service]\nWorkingDirectory={ROOT}/live\nExecStart=/bin/sh -c "
    """'exec "$$(pwd -P)/.venv/bin/$$0" "$$@"' python scripts/deploy_drift.py\n"""
)


class Box:
    """A live release's ``deploy/`` and a host tree whose installed units match it."""

    def __init__(self, tmp: Path, monkeypatch) -> None:
        self.release = tmp / "release"
        self.units = self.release / "deploy"
        self.units.mkdir(parents=True)
        self.host = tmp / "host"
        self.unit_dir = self.host / "etc" / "systemd" / "system"
        self.unit_dir.mkdir(parents=True)
        monkeypatch.setattr(drift, "HOST", self.host)
        self.ship("acme-drift.service", DRIFT_UNIT)
        self.ship("acme-drift.timer", TIMER)
        self.ship("acme-api.service", unit())

    def ship(self, name: str, text: str, *, installed: str | None = "same") -> None:
        """A unit in the release; installed the same, as *installed*, or not (None)."""
        (self.units / name).write_text(text)
        if installed is not None:
            self.put(
                f"/etc/systemd/system/{name}",
                text if installed == "same" else installed,
            )

    def put(self, host_path: str, text: str) -> Path:
        path = self.host / host_path.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def report(self, live: str = LIVE, **table) -> drift.HostReport:
        return drift.host_drift(self.release, config(**table), live)

    def faults(self, **table) -> list[tuple[str, str]]:
        return list(self.report(**table).findings)


@pytest.fixture
def box(tmp_path, monkeypatch) -> Box:
    return Box(tmp_path, monkeypatch)


def only(findings: list[tuple[str, str]], kind: str) -> str:
    (found,) = findings
    assert found[0] == kind, found
    return found[1]


# --- the table ---------------------------------------------------------------


class TestTheTable:
    def test_the_defaults(self):
        c = config()
        assert (c.units_dir, c.host_configs) == ("deploy", ())

    def test_host_configs_split_at_the_first_equals(self):
        c = config(
            host_configs=["sysctl.d/60-acme.conf=/etc/sysctl.d/60-acme.conf", "a=/b=c"]
        )
        assert c.host_configs == (
            ("sysctl.d/60-acme.conf", "/etc/sysctl.d/60-acme.conf"),
            ("a", "/b=c"),
        )

    def test_units_dir_is_normalized(self):
        assert config(units_dir="units/").units_dir == "units"

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("units_dir", "../deploy"),
            ("units_dir", "/etc/systemd/system"),
            ("units_dir", ""),
            ("units_dir", 3),
            ("host_configs", "a=/etc/a"),
            ("host_configs", ["a"]),
            ("host_configs", ["a=etc/a"]),
            ("host_configs", ["../a=/etc/a"]),
            ("host_configs", ["=/etc/a"]),
            ("host_configs", ["a=/etc/../root/a"]),
            ("host_configs", [3]),
            ("host_configs", ["a=/home/u/a"]),
            ("host_configs", ["a=/root/a"]),
            ("host_configs", ["a=/run/user/1000/a"]),
        ],
    )
    def test_a_wrong_value_is_named(self, key, value):
        with pytest.raises(drift.ConfigError, match=key):
            config(**{key: value})


# --- the findings ------------------------------------------------------------


class TestUnits:
    def test_a_host_that_matches_has_nothing_to_say(self, box):
        assert box.report() == drift.HostReport()

    def test_a_live_unit_that_differs_is_a_unit_fault(self, box):
        box.put("/etc/systemd/system/acme-api.service", unit(extra="Nice=5\n"))
        text = only(box.faults(), "unit")
        assert (
            "installed acme-api.service differs from the live release's deploy/" in text
        )
        assert f"scripts/deploy.sh {LIVE} puts the release's back" in text

    def test_a_live_unit_not_installed_is_a_unit_fault(self, box):
        box.ship("acme-sweep.service", unit(), installed=None)
        text = only(box.faults(), "unit")
        assert (
            text
            == f"acme-sweep.service is not installed: scripts/deploy.sh {LIVE} installs it"
        )

    def test_an_unstamped_live_names_no_build(self, box):
        box.ship("acme-sweep.service", unit(), installed=None)
        assert "scripts/deploy.sh <sha12>" in only(
            box.report(live="dev").findings, "unit"
        )

    @pytest.mark.parametrize("workdir", [f"-{ROOT}/live", None])
    def test_live_is_the_cores_live(self, box, workdir):
        """``-`` dropped as the core drops it; a unit under no target goes with live."""
        box.ship("acme-sweep.service", unit(workdir), installed="changed")
        assert "acme-sweep.service" in only(box.faults(), "unit")

    def test_a_timer_goes_with_its_service(self, box):
        box.ship("acme-api.timer", TIMER, installed="changed")
        assert "acme-api.timer" in only(box.faults(), "unit")

    @pytest.mark.parametrize(
        "name", ["acme-dev.service", "acme-dev.timer", "other.service", "acmex.service"]
    )
    def test_a_dev_unit_or_anothers_is_never_compared(self, box, name):
        """Dev runs another build, so its units differ legitimately (status does this)."""
        box.ship("acme-dev.service", unit(f"{ROOT}/dev"), installed="changed")
        box.ship(
            name, unit(f"{ROOT}/dev") if "dev" in name else unit(), installed="changed"
        )
        assert box.faults() == []

    def test_a_unit_in_no_release_is_named_never_a_fault(self, box):
        box.put("/etc/systemd/system/acme-old.service", unit())
        box.put("/etc/systemd/system/tailscaled.service", unit())
        report = box.report()
        assert report.findings == ()
        assert report.notes == (
            "acme-old.service is installed but not in the live release's deploy/; it keeps running",
        )

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a 0000 file")
    def test_an_installed_unit_it_cannot_read_is_a_unit_fault(self, box):
        path = box.unit_dir / "acme-api.service"
        path.chmod(0)
        try:
            assert "cannot read installed acme-api.service" in only(
                box.faults(), "unit"
            )
        finally:
            path.chmod(0o644)

    def test_no_drift_unit_in_units_dir_is_a_unit_fault(self, box):
        """A wrong units_dir reads nothing: never an ok."""
        assert "is units_dir right?" in only(box.faults(units_dir="units"), "unit")

    def test_no_unit_on_live_is_a_unit_fault(self, box):
        for path in box.units.iterdir():
            path.write_text(path.read_text().replace(f"{ROOT}/live", f"{ROOT}/dev"))
        assert f"runs {ROOT}/live" in only(box.faults(), "unit")

    def test_units_dir_is_read_under_the_release(self, box):
        shutil.move(box.units, box.release / "units")
        assert box.report(units_dir="units") == drift.HostReport()


class TestUnproved:
    """The core's mark on a live it hasn't proved (#909) is a fault (#925)."""

    BUILD, OLD = "b" * 12, "a" * 12

    @pytest.fixture
    def root(self, box) -> Path:
        """``/srv/acme`` with live on BUILD. No release is there: a link's
        target may be pruned, so nothing may follow one."""
        root = box.host / "srv" / "acme"
        root.mkdir(parents=True)
        (root / "live").symlink_to(f"releases/{self.BUILD}")
        return root

    def test_a_host_that_matches_with_the_mark_is_an_unproved_fault(self, box, root):
        assert box.report() == drift.HostReport()
        (root / "live.unproved").symlink_to(f"releases/{self.OLD}")
        assert only(box.faults(), "unproved") == (
            f"no deploy has proved live on {self.BUILD} (the last build proved there: "
            f"{self.OLD}), so its services may be down or on an older build: "
            f"scripts/deploy.sh --target live --verify {self.BUILD} restarts and proves them"
        )

    def test_a_mark_that_names_no_build_says_none_was(self, box, root):
        """The core's ``none``: a first deploy, with nothing proved before it."""
        (root / "live.unproved").symlink_to("none")
        assert "(the last build proved there: none)" in only(box.faults(), "unproved")

    def test_the_command_names_the_links_build_not_the_running_checks(self, box, root):
        """A deploy that ends between the check's start and its host half leaves
        LIVE, the check's own release, the old build: never one to switch to."""
        (root / "live.unproved").symlink_to(f"releases/{LIVE}")
        text = only(box.faults(), "unproved")
        assert f"--verify {self.BUILD} " in text and f"--verify {LIVE}" not in text

    @pytest.mark.parametrize(("live", "want"), [(LIVE, LIVE), ("dev", "<sha12>")])
    def test_a_live_link_that_names_no_build_falls_back(self, box, root, live, want):
        (root / "live").unlink()
        (root / "live").symlink_to("elsewhere")
        (root / "live.unproved").symlink_to("none")
        (found,) = box.report(live=live).findings
        assert f"--verify {want} " in found[1]

    def test_dev_unproved_is_not_read(self, box, root):
        (root / "dev.unproved").symlink_to("none")
        assert box.report() == drift.HostReport()

    def test_what_is_not_a_link_is_no_mark(self, box, root):
        """As the core's ``-L``."""
        (root / "live.unproved").write_text("")
        assert box.report() == drift.HostReport()

    def test_a_deploy_in_progress_is_not_one(self, box, root):
        """The core marks live, switches, and removes the mark under its lock."""
        (root / "live.unproved").symlink_to(f"releases/{self.OLD}")
        fd = _hold(root)
        try:
            assert box.faults() == []
        finally:
            os.close(fd)

    def test_it_is_read_with_no_unit_on_live(self, box, root):
        """The mark needs the project's name only, so a wrong units_dir or a
        release with no live unit doesn't hide it."""
        (root / "live.unproved").symlink_to("none")
        for path in box.units.iterdir():
            path.write_text(path.read_text().replace(f"{ROOT}/live", f"{ROOT}/dev"))
        assert [kind for kind, _ in box.faults()] == ["unproved", "unit"]


class TestDropIns:
    """``systemctl edit`` leaves the unit byte-identical: only its drop-in says so."""

    @pytest.mark.parametrize(
        "directory",
        [
            "/etc/systemd/system",
            "/etc/systemd/system.control",
            "/run/systemd/system",
            "/run/systemd/system.control",
            "/usr/local/lib/systemd/system",
        ],
    )
    def test_an_unowned_drop_in_on_a_live_unit_is_a_unit_fault(self, box, directory):
        box.put(f"{directory}/acme-api.service.d/override.conf", "[Service]\nNice=5\n")
        assert only(box.faults(), "unit") == (
            f"acme-api.service carries {directory}/acme-api.service.d/override.conf, "
            "which the release doesn't: remove it and systemctl daemon-reload, or put it in the release"
        )

    @pytest.mark.parametrize("instance", ["acme@.service.d", "acme@one.service.d"])
    def test_a_templates_and_its_instances_drop_ins_count(self, box, instance):
        box.ship("acme@.service", unit())
        box.put(f"/etc/systemd/system/{instance}/override.conf", "[Service]\n")
        assert f"/etc/systemd/system/{instance}/override.conf" in only(
            box.faults(), "unit"
        )

    @pytest.mark.parametrize(
        "path",
        [
            "/etc/systemd/system/acme-dev.service.d/override.conf",
            "/etc/systemd/system/tailscaled.service.d/memory.conf",
            "/etc/systemd/system/acme-api.service.d/notes.txt",
            "/etc/systemd/system/acme-api.service.d/.hidden.conf",
            "/etc/systemd/system/service.d/all.conf",
            "/usr/lib/systemd/system/acme-api.service.d/vendor.conf",
            "/run/systemd/transient/acme-api.service.d/x.conf",
        ],
    )
    def test_what_is_not_a_live_units_drop_in_is_not_read(self, box, path):
        box.ship("acme-dev.service", unit(f"{ROOT}/dev"))
        box.put(path, "[Service]\n")
        assert box.faults() == []

    def test_a_drop_in_the_release_owns_is_compared_as_a_host_config(self, box):
        """replicator's tailscaled.service.d/memory.conf, on a live unit here."""
        dest = "/etc/systemd/system/acme-api.service.d/memory.conf"
        table = {"host_configs": [f"memory.conf={dest}"]}
        (box.units / "memory.conf").write_text("[Service]\nMemoryMax=1G\n")
        box.put(dest, "[Service]\nMemoryMax=1G\n")
        assert box.faults(**table) == []
        box.put(dest, "[Service]\nMemoryMax=2G\n")
        assert "differs from" in only(box.faults(**table), "host_config")

    @pytest.mark.skipif(os.geteuid() == 0, reason="root lists a 0000 directory")
    def test_a_drop_in_directory_it_cannot_list_is_a_unit_fault(self, box):
        path = box.put("/etc/systemd/system/acme-api.service.d/override.conf", "")
        path.parent.chmod(0)
        try:
            assert "cannot list /etc/systemd/system/acme-api.service.d" in only(
                box.faults(), "unit"
            )
        finally:
            path.parent.chmod(0o755)


@pytest.mark.parametrize(
    ("name", "dirs"),
    [
        ("acme.service", ["acme.service.d"]),
        ("acme-api.service", ["acme-.service.d", "acme-api.service.d"]),
        (
            "acme-api-x.timer",
            ["acme-.timer.d", "acme-api-.timer.d", "acme-api-x.timer.d"],
        ),
        ("acme@.service", ["acme@*.service.d"]),
        ("acme-x@.service", ["acme-.service.d", "acme-x@*.service.d"]),
        (
            "acme-x@one.service",
            ["acme-.service.d", "acme-x@.service.d", "acme-x@one.service.d"],
        ),
    ],
)
def test_systemd_reads_a_units_dash_prefixes_too(name, dirs):
    """CR 4323: acme-.service.d/ changes every acme-*.service, so it is read."""
    assert drift.drop_in_dirs(name) == dirs


def test_a_dash_prefix_drop_in_is_a_fault_on_every_live_unit_it_reaches(box):
    box.put(
        "/etc/systemd/system/acme-.service.d/env.conf", "[Service]\nEnvironment=X=1\n"
    )
    assert only(box.faults(), "unit").startswith(
        "acme-api.service, acme-drift.service carry /etc/systemd/system/acme-.service.d/env.conf"
    )


class TestTheProject:
    def test_another_drift_unit_is_not_the_checks(self, box):
        """CR 4322: vendoring-openapi-client's <consumer>-<producer>-live-drift.service."""
        box.ship("acme-power-map-live-drift.service", unit())
        assert box.report() == drift.HostReport()

    def test_two_units_that_run_the_check_name_no_project(self, box):
        box.ship("acme-old-drift.service", DRIFT_UNIT)
        assert "is units_dir right?" in only(box.faults(), "unit")


def _hold(root: Path) -> int:
    """The core's lock: flock -n on the root directory itself."""
    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(root, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


class TestTheDeployLock:
    """CR 4328: mid-deploy the link and the units disagree for seconds."""

    def test_a_deploy_in_progress_defers_the_host_to_the_next_run(self, box):
        box.put("/etc/systemd/system/acme-api.service", unit(extra="Nice=5\n"))
        fd = _hold(box.host / "srv" / "acme")
        try:
            report = box.report()
        finally:
            os.close(fd)
        assert report == drift.HostReport(
            notes=("a deploy holds /srv/acme: the host is read next run",)
        )
        assert only(box.faults(), "unit").startswith(
            "installed acme-api.service differs"
        )

    def test_the_check_lets_go_of_the_lock(self, box):
        (box.host / "srv" / "acme").mkdir(parents=True)
        box.report()
        os.close(_hold(box.host / "srv" / "acme"))  # raises if the check still held it


@pytest.mark.skipif(os.geteuid() == 0, reason="root stats through a 0000 directory")
def test_an_entry_it_cannot_stat_is_no_crash(box):
    """CR 4324: Path.is_file raises EACCES before 3.14; ProtectHome hides /home."""
    hidden = box.host / "home" / "u"
    hidden.mkdir(parents=True)
    (hidden / "x.service").write_text(unit())
    for name in ("acme-linked.service", "tailscaled.service"):
        (box.unit_dir / name).symlink_to(hidden / "x.service")
    hidden.chmod(0)
    try:
        assert box.report() == drift.HostReport()
    finally:
        hidden.chmod(0o755)


class TestHostConfigs:
    REL, DEST = "sysctl.d/60-acme.conf", "/etc/sysctl.d/60-acme.conf"

    @pytest.fixture
    def table(self, box) -> dict:
        (box.units / "sysctl.d").mkdir()
        (box.units / self.REL).write_text("vm.swappiness = 10\n")
        box.put(self.DEST, "vm.swappiness = 10\n")
        return {"host_configs": [f"{self.REL}={self.DEST}"]}

    def test_one_that_matches_has_nothing_to_say(self, box, table):
        assert box.faults(**table) == []

    def test_one_that_differs_is_a_host_config_fault(self, box, table):
        box.put(self.DEST, "vm.swappiness = 60\n")
        assert only(box.faults(**table), "host_config") == (
            f"host config deploy/{self.REL} differs from {self.DEST}; "
            "install it by hand (DEPLOYMENT.md)"
        )

    def test_one_not_installed_is_a_host_config_fault(self, box, table):
        (box.host / self.DEST.lstrip("/")).unlink()
        assert "is not installed at" in only(box.faults(**table), "host_config")

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a 0000 file")
    def test_one_it_cannot_read_says_so(self, box, table):
        """Never ok, never a difference: root 0600 is Permission denied to the unit."""
        path = box.host / self.DEST.lstrip("/")
        path.chmod(0)
        try:
            assert only(box.faults(**table), "host_config").startswith(
                f"can't read {self.DEST} (Permission denied): drop it from host_configs"
            )
        finally:
            path.chmod(0o644)

    @pytest.mark.parametrize("shape", ["a file above it", "a link loop"])
    def test_a_path_that_cannot_exist_is_not_installed(self, box, table, shape):
        """CR 4327: as the core's -e, never "make it world-readable"."""
        dest = box.host / self.DEST.lstrip("/")
        dest.unlink()
        if shape == "a link loop":
            dest.symlink_to(dest)
        else:
            dest.parent.rmdir()
            dest.parent.write_text("")
        assert "is not installed at" in only(box.faults(**table), "host_config")

    def test_one_the_release_lacks_is_skipped_as_the_core_skips_it(self, box, table):
        (box.units / self.REL).unlink()
        (box.host / self.DEST.lstrip("/")).unlink()
        assert box.faults(**table) == []


# --- the verdict -------------------------------------------------------------


def github(kind: str) -> drift.Verdict:
    return drift.Verdict(kind, f"github says {kind}", LIVE, "c0ffee")


P, U, H = ("unproved", "p"), ("unit", "u"), ("host_config", "h")


class TestCombine:
    @pytest.mark.parametrize(
        ("kind", "findings", "want"),
        [
            ("ok", [], "ok"),
            ("ok", [H], "host_config"),
            ("ok", [H, U], "unit"),
            ("lag", [H], "lag"),
            ("lag", [U], "unit"),
            ("off_main", [U], "off_main"),
            ("unstamped", [U, H], "unstamped"),
            ("silent", [], "silent"),
            ("silent", [H], "host_config"),
            ("silent", [U, H], "unit"),
            ("ok", [P], "unproved"),
            ("lag", [P, U], "unproved"),
            ("off_main", [P], "off_main"),
            ("unstamped", [P], "unstamped"),
            ("silent", [P], "unproved"),
        ],
    )
    def test_one_fault_key_by_precedence(self, kind, findings, want):
        verdict = drift.combine(github(kind), drift.HostReport(tuple(findings)))
        assert verdict.kind == want
        assert verdict.metadata() == (
            None if want in ("ok", "silent") else {"fault": want}
        )

    def test_the_faults_findings_lead_and_every_finding_is_named(self):
        report = drift.HostReport((H, U, ("unit", "u2")), ("a note",))
        verdict = drift.combine(github("ok"), report)
        assert verdict.body == "u; u2; github says ok; h; a note"
        assert verdict.variables()["host"] == "h; u; u2"
        assert (verdict.live, verdict.main) == (LIVE, "c0ffee")

    def test_a_host_finding_is_sent_when_github_is_silent(self):
        verdict = drift.combine(github("silent"), drift.HostReport((H,)))
        assert verdict.status == "alert"
        assert "github says silent" in verdict.body

    def test_a_note_alone_changes_nothing(self):
        verdict = drift.combine(github("silent"), drift.HostReport((), ("a note",)))
        assert verdict.status is None

    @pytest.mark.parametrize("findings", [[], [U], [H]])
    def test_githubs_clock_is_kept(self, findings):
        """Whatever the fault, the clock is GitHub's: the host has none (#787)."""
        lag = drift.Verdict(
            "lag", "github says lag", LIVE, "c0ffee", clock="walk_limit"
        )
        verdict = drift.combine(lag, drift.HostReport(tuple(findings)))
        assert verdict.clock == "walk_limit"
        assert verdict.variables()["clock"] == "walk_limit"


# --- the copy, held equal to the core (decision 1) ---------------------------

PROJECT_UNITS = {
    "acme-drift.service": unit(),
    "acme-api.service": unit(),
    "acme-probe.service": unit(f"-{ROOT}/live"),
    "acme-probe.timer": TIMER,
    "acme-dev.service": unit(f"{ROOT}/dev"),
    "acme-dev.timer": TIMER,
    "acme-plain.service": unit(None),
    "acme-twice.service": unit(f"{ROOT}/dev") + f"WorkingDirectory={ROOT}/live\n",
    "acme-spaced.service": f"WorkingDirectory=   {ROOT}/live\n",
    "acme-trailing.service": f"WorkingDirectory={ROOT}/live \n",
    "acme-crlf.service": f"[Service]\r\nWorkingDirectory={ROOT}/live\r\n",
    "acme-var.service": unit("/var/lib/acme"),
    "acme-livex.service": unit(f"{ROOT}/livex"),
    "acme-orphan.timer": TIMER,
    "acme@.service": unit(),
    "acme.service": unit(),
    "acme.timer": TIMER,
    "acme-.service": unit(),
    "other.service": unit(),
    "acmex.service": unit(),
    "acme-api.service.bak": unit(),
    "README.md": "units\n",
}
SETS = {
    "mixed": PROJECT_UNITS,
    "home is dev": {
        "acme-drift.service": unit(f"{ROOT}/dev"),
        "acme-plain.service": unit(None),
        "acme-plain.timer": TIMER,
    },
    "no target": {
        "acme-drift.service": unit("/var/lib/acme"),
        "acme-plain.service": unit(None),
    },
}
#: Installed on the host: the release's own (None), something else, or absent.
INSTALLED = {
    "acme-api.service": None,
    "acme-probe.service": unit(),
    "acme-plain.service": unit(f"{ROOT}/live"),
    "acme-twice.service": None,
    "acme.service": unit(None),
    "acme-dev.service": unit(),
    "acme-spaced.service": None,
    "acme-crlf.service": unit(),
    "acme-old.service": unit(),
    "acme-old.timer": TIMER,
    "acme-gone@.service": unit(),
    "other-host.service": unit(),
}
CONFIGS = {
    # rel: (in the release, on the host); None for absent
    "sysctl.d/60-acme.conf": ("a\n", "a\n"),
    "apt/acme.pref": ("a\n", "b\n"),
    "needrestart/acme.conf": ("a\n", None),
    "absent.conf": (None, "a\n"),
    "link.conf": ("a\n", "->dangling"),
    "drop/memory.conf": ("a\n", "a\n"),
}


def _dest(rel: str) -> str:
    return f"/etc/acme-host/{rel}"


def _world(tmp: Path, units: dict[str, str]) -> tuple[Path, Path]:
    release, host = tmp / "release", tmp / "host"
    (release / "deploy").mkdir(parents=True)
    (release / "deploy" / "acme-dir.service").mkdir()  # not a file: no unit
    unit_dir = host / "etc" / "systemd" / "system"
    unit_dir.mkdir(parents=True)
    for name, text in units.items():
        (release / "deploy" / name).write_bytes(text.encode())
    for name, text in INSTALLED.items():
        source = release / "deploy" / name
        if text is not None:
            (unit_dir / name).write_text(text)
        elif source.is_file():
            shutil.copy(source, unit_dir / name)
    for rel, (ours, theirs) in CONFIGS.items():
        if ours is not None:
            (release / "deploy" / rel).parent.mkdir(parents=True, exist_ok=True)
            (release / "deploy" / rel).write_text(ours)
        dest = host / _dest(rel).lstrip("/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if theirs == "->dangling":
            dest.symlink_to(host / "nowhere")
        elif theirs is not None:
            dest.write_text(theirs)
    return release, host


def _bash() -> str:
    bash = shutil.which("bash")
    probe = subprocess.run(
        [bash or "bash", "-c", 'echo "${BASH_VERSINFO[0]} ${BASH_VERSINFO[1]}"'],
        capture_output=True,
        text=True,
    )
    version = tuple(int(n) for n in probe.stdout.split() or (0, 0))
    if bash is None or probe.returncode != 0 or version < (4, 4):
        have = ".".join(map(str, version))
        _cannot_run(f"the core's rules need bash 4.4, and this bash is {have}")
    return bash


def _cut(start: str, end: str | None = None) -> str:
    """The core's lines from *start* to the line before *end*, or to its function's ``}``."""
    lines = CORE.read_text().splitlines()
    (i,) = [n for n, line in enumerate(lines) if line.startswith(start)]
    stop = (lambda line: line.startswith(end)) if end else (lambda line: line == "}")
    j = next(n for n in range(i + 1, len(lines)) if stop(lines[n]))
    return "\n".join(lines[i : j if end else j + 1])


def _rules() -> str:
    """The name rule, and the target rules up to the installs. Between them the
    core has --build-only's exit, which is no rule."""
    return (
        _cut("is_unit_name() {")
        + "\n"
        + _cut("units_of() {", "enabled_when_verified() {")
    )


HARNESS = """
set -uo pipefail
die() { echo "DIE $*"; exit 0; }
note() { echo "NOTE $*"; }
say() { :; }
sudo() { :; }
systemctl() { :; }
PROJECT=acme ROOT=/srv/acme UNITS_DIR=deploy build=b only_target=""
release=$1 work=$2 HOST=$3
UNIT_DIR="$HOST/etc/systemd/system"
ENABLE_NEW=() DERIVED_CONFIGS=() no_restart=0
HOST_CONFIGS=(@CONFIGS@)
@RULES@
@FUNCTIONS@
while read -r name; do echo "TARGET $name $(target_of "$release/$UNITS_DIR" "$name")"; done < <(units_of)
echo "HOME $home_target"
units_for live | sed 's/^/LIVE /'
install_units live >/dev/null 2>&1 || true
for path in "$work/live/units"/*; do [[ -f "$path" ]] && echo "CHANGED $(basename "$path")"; done
sed 's/^/ADDED /' "$work/live/units.added"
note_units_not_in_release
compare_host_configs ""
"""


def _core_says(tmp: Path, release: Path, host: Path) -> list[str]:
    configs = " ".join(f'"{rel}={_dest(rel)}"' for rel in CONFIGS)
    functions = "\n".join(
        _cut(f"{name}() {{")
        for name in (
            "enabled_when_verified",
            "can_enable",
            "run_by_timer",
            "unit_type",
            "units_unlike",
            "install_units",
            "note_units_not_in_release",
            "compare_host_configs",
        )
    )
    script = (
        HARNESS.replace("@CONFIGS@", configs)
        .replace("@RULES@", _rules())
        .replace("@FUNCTIONS@", functions)
    )
    (tmp / "work").mkdir()
    result = subprocess.run(
        [_bash(), "-c", script, "core", str(release), str(tmp / "work"), str(host)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # Which units are left over is the shared rule; what the core advises about
    # each is its own (test_deploying_releases_unit_advice.py).
    lines = result.stdout.splitlines()
    return sorted(
        re.sub(r"(is installed but not in b's deploy/).*", r"\1", x) for x in lines
    )


def _module_says(release: Path, host: Path, monkeypatch) -> list[str]:
    monkeypatch.setattr(drift, "HOST", host)
    units = release / "deploy"
    names = drift.units_of(units, "acme")
    home = drift.home_target(units, "acme", ROOT)
    if home is None:
        return ["DIE"]
    said = [f"TARGET {n} {drift.target_of(units, n, ROOT)}" for n in names]
    said.append(f"HOME {home}")
    for name in drift.live_units(units, "acme", ROOT):
        said.append(f"LIVE {name}")
        state, _ = drift.compare_file(units / name, host / drift.UNIT_DIR / name)
        said += {"differs": [f"CHANGED {name}"], "missing": [f"ADDED {name}"]}.get(
            state, []
        )
    said += [
        f"NOTE {n} is installed but not in b's deploy/"
        for n in drift.leftovers(units, "acme")
    ]
    for rel in CONFIGS:
        if not (units / rel).is_file():
            continue
        dest = host / _dest(rel).lstrip("/")
        state, _ = drift.compare_file(units / rel, dest)
        if state == "missing":
            said.append(
                f"NOTE host config deploy/{rel} is not installed at {dest}; "
                "install it by hand (DEPLOYMENT.md)"
            )
        elif state == "differs":
            said.append(
                f"NOTE host config deploy/{rel} differs from {dest}; install it by hand (DEPLOYMENT.md)"
            )
    return sorted(said)


@pytest.mark.parametrize("name", sorted(SETS))
def test_the_module_reads_units_as_the_core_does(tmp_path, monkeypatch, name):
    release, host = _world(tmp_path, SETS[name])
    core = _core_says(tmp_path, release, host)
    if core and core[0].startswith("DIE"):
        core = ["DIE"]
    assert _module_says(release, host, monkeypatch) == core


def test_the_mixed_set_reaches_every_outcome(tmp_path, monkeypatch):
    """Each outcome the differential compares is reached, or a rule could
    differ unexercised and the comparison still pass."""
    said = " ".join(_module_says(*_world(tmp_path, PROJECT_UNITS), monkeypatch))
    for outcome in (
        " live",
        " dev",
        " none",
        "HOME live",
        "LIVE acme-plain.service",  # under no target, so with live
        "CHANGED acme-crlf.service",
        "ADDED acme@.service",
        "acme-old.service is installed but not",
        "apt/acme.pref differs",
        "needrestart/acme.conf is not installed",
        "link.conf is not installed",
    ):
        assert outcome in said, outcome


@pytest.mark.parametrize(
    "name",
    [
        "is_unit_name",
        "units_of",
        "workdir_of",
        "target_of",
        "units_for",
        "install_units",
        "note_units_not_in_release",
        "compare_host_configs",
    ],
)
def test_the_cut_finds_each_function(name):
    """A renamed or moved core function fails here first, naming itself."""
    cut = _rules()
    assert f"\n{name}() {{" in f"\n{cut}\n{_cut(name + '() {')}"
