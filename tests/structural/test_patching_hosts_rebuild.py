"""patching-hosts: what a rebuild needs to move a host with a data store (#935).

An executor moves a host onto a new VM: the old one's recovery point is taken
twice, once for a rehearsal and once at the cutover, and `rebuild-restore`
runs from each. No bulk follows either one, so nothing downstream would
refuse a bad one. What this file pins:

- **the plan's section** says `rebuild` in place of a patch run's lines, and
  needs `offnode backup-log` beside it. One with both kinds is malformed,
  in any host's section;
- **`recovery-point.sh`** takes one for a covered host, and exits non-zero
  where it would dump (before anything is written, `--dump` too), or where
  no one object is named: at the gate for a `backup` line that can name
  none, and after the run for a log that didn't;
- **`apply.sh` and `reboot-chain.sh`** refuse the section, the bulk and a
  held step alike, and the bulk refuses a rebuild's record under any
  approval;
- **a rebuild's directory is no patch run's**: the cadence, `last_run`,
  `--post-boot`'s newest run and the patch-due check's facts are what they
  were before it, since the probe reads only `patching-hosts-2…`;
- **the knob's `rebuild-unit`, `rebuild-gate-close` and `rebuild-gate-open`**
  parse, print, and give their findings.

Patch plans are test_patching_hosts_plan.py's.
"""

import json
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import KNOB
from tests.structural.test_patching_hosts_apply import Host as ApplyHost
from tests.structural.test_patching_hosts_apply import _ready as _apply_ready
from tests.structural.test_patching_hosts_cadence import WEEKLY_TUE, ClockHost
from tests.structural.test_patching_hosts_knob import REBUILD, _kinds, _read
from tests.structural.test_patching_hosts_plan import (
    HEAD,
    PG_VERSIONS,
    _held_run,
    _plan,
    _section,
    _sha,
)
from tests.structural.test_patching_hosts_reboot import Host as RebootHost
from tests.structural.test_patching_hosts_reboot import _ready as _reboot_ready
from tests.structural.test_patching_hosts_recovery import (
    PG,
    RETAIN,
    _logged,
    _postgres,
    _redis,
)
from tests.structural.test_patching_hosts_recovery import Host as RecoveryHost
from tests.structural.test_patching_hosts_recovery import _ready as _recovery_ready


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


PLAN = HEAD + "[host web-1]\nrebuild\noffnode backup-log\n"
PATTERN = r"(app/[^[:space:]]+\.dump)"
NAME = "app/20260929T153010Z.dump"
BACKUP = f"backup app-backup.timer postgresql@16-main object={PATTERN}\n"


@pytest.fixture
def host(tmp_path) -> RecoveryHost:
    """Postgres, covered by a backup unit whose log names its object."""
    h = _logged(_postgres(_recovery_ready(RecoveryHost(tmp_path))), [f"wrote {NAME}"])
    h.knob(PG + BACKUP)
    return h


def _rebuild(host, *args: str, rc: int = 0, text: str = PLAN) -> dict:
    return host.recover("--plan", str(_plan(host, text)), *args, rc=rc)


def _started(host) -> list[str]:
    return [a for _, a, _ in host.calls("systemctl") if a.startswith("start ")]


# --- the recovery point --------------------------------------------------------------


def test_a_rebuild_section_approves_a_recovery_point_and_nothing_after_it(host):
    out = _rebuild(host)
    g = out["gate"]["plan"]
    assert (g["section"], g["covers"], g["why"]) == ("rebuild", True, None)
    assert (g["lane"], g["reboot"], g["envelope"]) == (None, None, None)
    assert out["recovery_point"]["approval"]["by"] == "plan"
    [b] = out["backup"]
    assert (b["unit"], b["object"], b["ok"]) == ("app-backup.service", NAME, True)
    assert out["dumps"] is None
    rec = host.record("recovery-point")
    assert "\nrebuild cycle-2026-09-29\n" in rec
    assert f"\nobject app-backup.service {NAME}\n" in rec
    # The roles, which a dump holds none of, still go to the node.
    assert [x["ok"] for x in out["local"]] == [True]
    # No bulk follows, so no window has to be open and nothing suggests one.
    assert out["window"] is None
    text = "\n".join(out["next"])
    assert f"the line app-backup.service {NAME} in REBUILD_OBJECTS" in text
    for word in ("apply.sh", "--offnode-object", "window", "steps file"):
        assert word not in text, word
    assert f"On {RETAIN}" in text and "delete" in text


def test_a_patch_runs_section_says_so_and_its_next_is_as_it_was(host):
    out = host.recover("--plan", str(_plan(host, HEAD + _section())))
    assert out["gate"]["plan"]["section"] == "patch"
    assert out["window"]["open"] is True
    assert any("apply.sh" in n and "--step bulk" in n for n in out["next"])
    assert "rebuild" not in host.record("recovery-point")


@pytest.mark.parametrize(
    "knob, args, why",
    [
        (PG, (), "no usable backup unit covers it"),
        (PG + BACKUP, ("--dump",), "--dump asks for one"),
        (
            KNOB
            + "datastore postgres postgresql@16-main app other\n"
            + BACKUP.replace("16-main ", "16-main:app "),
            (),
            "database other would be dumped",
        ),
    ],
    ids=["no-backup-line", "dump-asked-for", "one-database-left-out"],
)
def test_a_rebuild_that_would_dump_is_refused_with_nothing_written(
    host, knob, args, why
):
    host.knob(knob)
    out = _rebuild(host, *args, rc=3)
    assert any("would be dumped" in r and why in r for r in out["refused"]), out[
        "refused"
    ]
    assert not host.run_dir.exists()
    assert not _started(host) and not host.calls("pg_dump")
    assert out["window"] is None


def test_a_rebuild_whose_backup_last_failed_is_refused_not_dumped(host):
    s = host.state / "backup"
    s.write_text(s.read_text().replace("Result=success", "Result=exit-code"))
    out = _rebuild(host, rc=3)
    assert any("would be dumped" in r for r in out["refused"])
    assert not host.run_dir.exists()


def test_a_redis_a_rebuild_would_dump_is_refused_before_any_login(tmp_path):
    host = _redis(_recovery_ready(RecoveryHost(tmp_path)))
    out = _rebuild(host, rc=3)
    [why] = [r for r in out["refused"] if "would be dumped" in r]
    assert "datastore redis redis-server.service" in why
    assert not host.calls("redis-cli")


@pytest.mark.parametrize(
    "lines, why",
    [
        ("backup app-backup.timer postgresql@16-main\n", "has no object= pattern"),
        (
            BACKUP + "backup app-backup.service postgresql@16-main object=(other)\n",
            "declare different object= patterns",
        ),
    ],
    ids=["none", "two"],
)
def test_a_backup_line_that_can_name_no_object_is_refused_before_it_runs(
    host, lines, why
):
    host.knob(PG + lines)
    out = _rebuild(host, rc=3)
    assert any(why in r for r in out["refused"]), out["refused"]
    assert not host.run_dir.exists() and not _started(host)


@pytest.mark.parametrize(
    "log, why",
    [
        (["done"], "matched no line"),
        ([f"wrote {NAME}", "wrote app/other.dump"], "matched 2 different names"),
    ],
    ids=["none", "two"],
)
def test_a_run_whose_log_names_no_one_object_fails_and_records_nothing(
    tmp_path, log, why
):
    host = _logged(_postgres(_recovery_ready(RecoveryHost(tmp_path))), log)
    host.knob(PG + BACKUP)
    out = _rebuild(host, rc=1)
    assert out["verdict"]["ok"] is False
    assert any(why in w for w in out["verdict"]["why"]), out["verdict"]
    [b] = out["backup"]
    assert (b["object"], b["ok"]) == (None, False)
    assert why in b["object_not_found"]
    assert not (host.run_dir / "recovery-point").exists()
    assert "rebuild-restore has no object to take" in out["next"][0]
    assert out["window"] is None
    # A patch run still leaves the name to the bulk's own gate.
    host.run_dir = host.tmp / "patch"
    assert host.recover("--plan", str(_plan(host, HEAD + _section())))["verdict"]["ok"]


def test_a_failed_backup_never_offers_a_rebuild_a_dump(host):
    s = host.state / "backup"
    host.cases["systemctl"] = [
        c for c in host.cases["systemctl"] if c[0] != "start -- app-backup.service"
    ]
    host.on(
        "systemctl",
        "start -- app-backup.service",
        script=f'sed -i.bak s/Result=success/Result=exit-code/ "{s}"; exit 1',
    )
    out = _rebuild(host, rc=1)
    assert "--dump" not in json.dumps(out)


@pytest.mark.parametrize(
    "text, why",
    [
        (PLAN.replace("web-1", "web-2"), "has no [host web-1] section"),
        (
            PLAN.replace("2026-09-29T23:00:00Z", "2026-09-29T15:00:00Z"),
            "passed its not-after",
        ),
    ],
    ids=["another-host", "expired"],
)
def test_a_rebuild_plan_is_held_to_its_host_and_time(host, text, why):
    out = _rebuild(host, rc=3, text=text)
    assert any(why in r for r in out["refused"]), out["refused"]
    assert not host.run_dir.exists()


# --- the plan's grammar ----------------------------------------------------------------


@pytest.mark.parametrize(
    "text, why",
    [
        (HEAD + "[host web-1]\nrebuild\n", "needs offnode backup-log"),
        (HEAD + "[host web-1]\noffnode backup-log\n", "needs a lane line"),
        (PLAN + "rebuild\n", "says rebuild twice"),
        (PLAN.replace("rebuild\n", "rebuild now\n"), "rebuild stands alone"),
        (HEAD + "rebuild\n" + PLAN[len(HEAD) :], "belongs in a [host <name>] section"),
        *(
            (PLAN + line, f"says rebuild and {line.split()[0]}")
            for line in (
                "lane security\n",
                "reboot no\n",
                "envelope strict\n",
                "held postgres\n",
                "package libc6 2.39-0ubuntu8.6 security\n",
            )
        ),
        # Whichever comes first, and in another host's section too.
        (HEAD + _section() + "rebuild\n", "says rebuild and lane"),
        (
            PLAN + "[host web-2]\nlane security\nrebuild\n",
            "[host web-2] says rebuild and lane",
        ),
    ],
)
def test_a_malformed_rebuild_section_refuses_the_whole_plan(host, text, why):
    out = _rebuild(host, rc=3, text=text)
    [r] = [r for r in out["refused"] if "the plan is malformed" in r]
    assert why in r
    assert out["gate"]["plan"]["section"] is None
    assert not host.run_dir.exists()


def test_one_plan_may_hold_both_kinds_for_two_hosts(host):
    out = _rebuild(host, text=PLAN + _section(host="web-2"))
    assert out["gate"]["plan"]["section"] == "rebuild"
    host.run_dir = host.tmp / "patch"
    out = _rebuild(host, text=PLAN.replace("web-1", "web-2") + _section())
    assert out["gate"]["plan"]["section"] == "patch"


# --- the steps it doesn't approve ----------------------------------------------------------


REFUSES = "says rebuild: it approves the rebuild's recovery point, and no package"


@pytest.mark.parametrize("approve", [True, False], ids=["approved", "read-only"])
def test_the_bulk_refuses_a_rebuild_section(tmp_path, approve):
    host = _apply_ready(ApplyHost(tmp_path))
    out = host.run("--plan", str(_plan(host, PLAN)), rc=3, approve=approve)
    g = out["gate"]["plan"]
    assert (g["section"], g["covers"], g["inside"]) == ("rebuild", False, None)
    assert REFUSES in g["why"]
    assert any(REFUSES in r for r in out["refused"]) is approve
    assert host.holds() == [] and not host.calls("unattended-upgrade")


def test_a_held_step_refuses_a_rebuild_section(tmp_path):
    host = _apply_ready(ApplyHost(tmp_path))
    p = _plan(host, PLAN)
    # Even one its run's bulk is said to have run under.
    _held_run(host, p, f"plan {_sha(p)} cycle-2026-09-29\n", PG_VERSIONS)
    out = host.run("--plan", str(p), step="postgres", rc=3)
    assert any(REFUSES in r for r in out["refused"]), out["refused"]
    assert not host.calls("unattended-upgrade")


def test_the_reboot_chain_refuses_a_rebuild_section(tmp_path):
    host = _reboot_ready(RebootHost(tmp_path))
    p = _plan(host, PLAN)
    (host.run_dir / "approval").write_text(f"plan {_sha(p)} cycle-2026-09-29\n")
    out = host.reboot("--plan", str(p), rc=3)
    assert any(REFUSES in r for r in out["refused"]), out["refused"]
    assert out["gate"]["plan"]["section"] == "rebuild"
    assert not host.calls("systemd-run")


@pytest.mark.parametrize("by", ["session", "plan"])
def test_the_bulk_refuses_a_rebuilds_record_under_any_approval(host, by):
    _rebuild(host)
    args = ["--offnode-object", NAME]
    if by == "plan":
        text = HEAD + _section() + "offnode backup-log\n"
        args = ["--plan", str(_plan(host, text))]
    out = host.run(*args, rc=3)
    why = (
        f"{host.run_dir}'s recovery point was taken for a rebuild, under the plan "
        "cycle-2026-09-29: a patch run takes one of its own (references/rebuild.md)"
    )
    # The rig counts no dry run for a plan's envelope, a refusal of its own.
    assert [r for r in out["refused"] if "envelope" not in r] == [why]


# --- a directory of its own -----------------------------------------------------------------


def _default_run(host, *args: str) -> str:
    """The directory it would take with no --run, from a refused attempt: a
    taken one would write under the real /var/backups."""
    host.cases["date"] = [("+%s", f"{host.clock}\n", 0, "", None)]
    cmd = ["bash", str(host.scripts / "recovery-point.sh")]
    cmd += ["--config", str(host.knob_path), "--host", "web-1"]
    cmd += ["--today", "2026-09-29", "--retain-until", RETAIN]
    host.execute([*cmd, *args], 3)
    return json.loads(host.result.stdout)["recovery_point"]["run"]


def test_a_rebuilds_default_directory_is_named_apart(host):
    p = str(_plan(host, PLAN))
    assert (
        _default_run(host, "--plan", p)
        == "/var/backups/patching-hosts-rebuild-20260929T153000Z"
    )
    assert _default_run(host) == "/var/backups/patching-hosts-20260929T153000Z"


@pytest.mark.parametrize(
    "name",
    [
        "patching-hosts-20260929T153000Z",
        "patching-hosts-20260929T153000Z/",
        "patching-hosts-20260929T153000Z/rehearsal",
    ],
)
def test_a_rebuild_under_a_patch_runs_name_is_refused(host, name):
    host.run_dir = f"{host.tmp}/{name}"
    out = _rebuild(host, rc=3)
    assert any("is named as a patch run's directory" in r for r in out["refused"])
    assert not Path(host.run_dir).exists()


def test_a_patch_run_under_a_rebuilds_name_is_refused(host):
    host.run_dir = host.tmp / "patching-hosts-rebuild-20260929T153000Z"
    out = host.recover(rc=3)
    assert any("is named as a rebuild's directory" in r for r in out["refused"])
    # And the name a rebuild gives itself is one it takes.
    assert _rebuild(host)["verdict"]["ok"] is True


def test_the_cutover_never_writes_over_the_rehearsals_record(host):
    _rebuild(host)
    rec = host.record("recovery-point")
    out = _rebuild(host, rc=3)
    assert any("holds a recovery point already" in r for r in out["refused"])
    out = host.recover(rc=3)
    assert any("holds a rebuild's recovery point" in r for r in out["refused"])
    assert host.record("recovery-point") == rec


# --- the cadence ------------------------------------------------------------------------------


def _readings(tmp_path, rebuilds: tuple[str, ...]) -> tuple:
    """The cadence, its findings, and what the patch-due check reads, on a
    host whose last patch run was four weeks before, with rebuild
    directories beside it."""
    h = ClockHost(tmp_path).knob(WEEKLY_TUE).ran("20261006T070000Z")
    for name in rebuilds:
        d = h.root / "var" / "backups" / name
        d.mkdir(parents=True)
        (d / "recovery-point").write_text("began 1793700000\nrebuild move-1\n")
    out = h.at("2026-11-03T12:47").run()
    facts = tmp_path / "facts"
    h.run("--cadence-only", "--cadence-facts", str(facts))
    return (
        out["updates"]["cadence"],
        [f for f in out["findings"] if f["id"].startswith("cadence:")],
        facts.read_text(),
    )


def test_a_rebuilds_recovery_point_leaves_the_cadence_as_it_was(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    before = _readings(tmp_path / "a", ())
    after = _readings(
        tmp_path / "b",
        (
            "patching-hosts-rebuild-20261103T100000Z",
            "patching-hosts-rebuild-20261103T120000Z",
        ),
    )
    assert before[0]["last_run"] == "2026-10-06T07:00:00Z"
    assert before[0]["windows_missed"] == 4
    assert after == before


def test_post_boot_never_reads_a_rebuilds_directory_as_the_newest_run(tmp_path):
    h = ClockHost(tmp_path).knob("posture scheduled\n").at("2026-11-03T12:47")
    rebuild = h.root / "var" / "backups" / "patching-hosts-rebuild-20261103T120000Z"
    rebuild.mkdir(parents=True)
    assert h.run("--post-boot")["probe"]["run"] is None
    h.ran("20261006T070000Z")
    run = "/var/backups/patching-hosts-20261006T070000Z"
    assert h.run("--post-boot")["probe"]["run"] == run


# --- the knob ---------------------------------------------------------------------------------

NEW = (
    "rebuild-unit app-scrape.timer\n"
    "rebuild-unit app-sweep.timer # weekly\n"
    "rebuild-gate-close bash scripts/gate.sh close\n"
    "rebuild-gate-open bash scripts/gate.sh open\n"
)


def test_the_units_and_the_gate_read_with_their_lines(tmp_path):
    out = _read(tmp_path, REBUILD + NEW)
    assert out["findings"] == [] and out["report_only"] is False
    assert out["rebuild"]["unit"] == [
        {"unit": "app-scrape.timer", "line": 10},
        {"unit": "app-sweep.timer", "line": 11},
    ]
    assert out["rebuild"]["gate"] == {
        "close": {"value": "bash scripts/gate.sh close", "line": 12},
        "open": {"value": "bash scripts/gate.sh open", "line": 13},
    }


def test_the_units_combine_as_a_list_and_the_gate_as_one_value(tmp_path):
    out = _read(
        tmp_path,
        REBUILD
        + NEW
        + "[host web-1]\nrebuild-unit only.timer\nrebuild-gate-open bash other.sh\n",
    )
    assert out["findings"] == []
    assert [x["unit"] for x in out["rebuild"]["unit"]] == ["only.timer"]
    assert out["rebuild"]["gate"]["close"]["line"] == 12
    assert out["rebuild"]["gate"]["open"] == {"value": "bash other.sh", "line": 16}


@pytest.mark.parametrize(
    "line",
    [
        "rebuild-unit",
        "rebuild-unit a.timer b.timer",
        "rebuild-gate-close",
        "rebuild-leaves",
    ],
)
def test_a_new_line_that_doesnt_parse_is_malformed(tmp_path, line):
    out = _read(tmp_path, REBUILD + line + "\n")
    assert _kinds(out) == ["malformed"] and out["report_only"] is True


@pytest.mark.parametrize(
    "line, named",
    [
        ("service app-web.service", "service"),
        ("restarter app-web", "restarter"),
        ("backup app-web postgresql@16-main", "backup"),
    ],
)
@pytest.mark.parametrize("unit", ["app-web", "app-web.service"])
def test_a_unit_with_another_place_in_the_order_is_a_finding(
    tmp_path, line, named, unit
):
    text = REBUILD + "datastore postgres postgresql@16-main app\n" + line + "\n"
    text += "rebuild-leaves none\n"
    out = _read(tmp_path, text + f"rebuild-unit {unit}\n")
    [f] = out["findings"]
    assert (f["kind"], f["line"]) == ("rebuild-unit-named", 13)
    assert f"also named by {named} (line 11)" in f["message"]
    assert out["report_only"] is False
    # A timer isn't the service it starts.
    assert _read(tmp_path, text + "rebuild-unit app-web.timer\n")["findings"] == []


@pytest.mark.parametrize("half, other", [("close", "open"), ("open", "close")])
def test_one_gate_line_without_the_other_is_a_finding(tmp_path, half, other):
    out = _read(tmp_path, REBUILD + f"rebuild-gate-{half} bash gate.sh {half}\n")
    [f] = out["findings"]
    assert (f["kind"], f["line"]) == ("rebuild-gate-half", 10)
    assert f"rebuild-gate-{half} has no rebuild-gate-{other}" in f["message"]
    assert out["report_only"] is False


@pytest.mark.parametrize(
    "lines",
    [
        NEW,
        "rebuild-unit a.timer\n",
        "".join(NEW.splitlines(True)[2:]),
        "rebuild-leaves none\n",
        "rebuild-leaves logs\n",
    ],
)
def test_a_section_of_only_the_new_lines_is_incomplete(tmp_path, lines):
    out = _read(tmp_path, "posture scheduled\n" + lines)
    assert _kinds(out) == ["rebuild-incomplete"]
    assert "has no rebuild-image, rebuild-install" in out["findings"][0]["message"]


# --- what the last backup leaves out ----------------------------------------------------------

BACKED = (
    REBUILD
    + "datastore postgres postgresql@16-main app\n"
    + "backup app-backup.service postgresql@16-main\n"
)
LEFT = (
    "files under data/ changed in the last 10 minutes, and under old/ in the last day"
)


def test_what_the_backup_leaves_reads_as_text(tmp_path):
    out = _read(tmp_path, BACKED + f"rebuild-leaves {LEFT} # the archive settles\n")
    assert out["findings"] == [] and out["report_only"] is False
    assert out["rebuild"]["leaves"] == {"value": LEFT, "line": 12}


def test_the_most_specific_scope_says_what_is_left(tmp_path):
    text = BACKED + f"rebuild-leaves {LEFT}\n[host web-1]\nrebuild-leaves none\n"
    out = _read(tmp_path, text)
    assert out["findings"] == []
    assert out["rebuild"]["leaves"] == {"value": "none", "line": 14}


def test_a_host_with_a_backup_has_to_say_what_it_leaves(tmp_path):
    out = _read(tmp_path, BACKED)
    [f] = out["findings"]
    assert (f["kind"], f["line"]) == ("rebuild-incomplete", None)
    assert "has no rebuild-leaves:" in f["message"]
    assert "or none" in f["message"]
    assert out["rebuild"]["leaves"] == {"value": None, "line": None}
    assert out["report_only"] is False


def test_a_host_with_no_backup_isnt_asked(tmp_path):
    assert _read(tmp_path, REBUILD)["findings"] == []
    # Nor is one that only steps around another host's move.
    steps = "rebuild-step db stop bash a.sh\nrebuild-undo db stop bash b.sh\n"
    backed = "".join(BACKED.splitlines(True)[9:])
    out = _read(tmp_path, "posture scheduled\n" + backed + steps)
    assert out["findings"] == [] and out["rebuild"]["leaves"]["line"] is None


@pytest.mark.parametrize("backed", [True, False])
def test_something_left_and_nothing_to_ship_it_is_a_finding(tmp_path, backed):
    text = (BACKED if backed else REBUILD).replace(
        "rebuild-sync bash scripts/backup.sh --final\n", "rebuild-sync none\n"
    )
    out = _read(tmp_path, text + f"rebuild-leaves {LEFT}\n")
    [f] = out["findings"]
    assert (f["kind"], f["line"]) == ("rebuild-leaves-unshipped", 12 if backed else 10)
    assert "rebuild-sync none (line 9)" in f["message"]
    assert out["report_only"] is False
    # Nothing left is nothing to ship.
    assert _read(tmp_path, text + "rebuild-leaves none\n")["findings"] == []
