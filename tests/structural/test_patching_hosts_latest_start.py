"""patching-hosts: the latest start of each step still to come (#856).

The gate refuses a step that would start too late, but only when the step is
run, so an approval could arrive after its window had closed: broker's first
took 19 minutes on 2026-12-23, with a start slot of about 10 minutes an hour.

What this file pins:

- `apply.sh` gives the start slots and the latest start of the bulk, each
  held step its selection reaches and the reboot, without `--approve`, and
  again after a green step for what's left; `probe.sh --dry-run-into` gives
  the same under `pending.dry_run.starts`;
- the gate itself takes a step at the printed second and refuses it a second
  later, for the bulk, a held step and the reboot chain: the slots ask the
  gate's own test, `span_at`, so there's no second rule to drift from it;
- the slots are every start the rule allows and no other, against a rule
  written again here in Python and asked minute by minute;
- a held step's time that leaves room for what follows it, which the gate
  doesn't ask for, is given beside its latest start;
- `apt-daily-upgrade.timer`'s range, which the gate refuses too, is no slot;
- no window, and no slot long enough, are said, with the span to plan for.
"""

import calendar
import subprocess
import time

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env, dispatcher
from tests.structural.test_patching_hosts_apply import (
    KNOB,
    MAPS,
    MIN,
    TUE_1530,
    _changed,
    _owners,
    _ready,
    _step4,
)
from tests.structural.test_patching_hosts_apply import QUIET as QUIET_UNITS
from tests.structural.test_patching_hosts_apply import Host as ApplyHost

SCRIPTS = SKILL / "scripts"
DAY = 86400
QUIET = "quiet *:00-*:07\n"
# With no health line, the bulk is 3 times its dry run. At 180 s: 540 s, a
# held step's 180 s and the chain's 780 s leave a slot in each hour.
SHORT = KNOB.replace("health curl -sf http://localhost:8000/health\n", "")


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


@pytest.fixture
def host(tmp_path) -> ApplyHost:
    h = _ready(ApplyHost(tmp_path))
    f = h.dry / "summary"
    f.write_text(f.read_text().replace("wall_seconds=540", "wall_seconds=180"))
    h.knob(SHORT)
    return h


def _epoch(iso: str) -> int:
    return calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))


def _starts(out: dict) -> dict:
    return {s["step"]: s for s in out["starts"]}


def _span_refusals(out: dict) -> list[str]:
    return [
        r
        for r in out["refused"]
        if "isn't wholly inside one window" in r
        or "quiet range" in r
        or "apt-daily-upgrade.timer can start" in r
    ]


# --- the printed time against the gate ----------------------------------------------


@pytest.mark.parametrize("knob", [SHORT, SHORT + QUIET], ids=["window", "quiet"])
def test_the_gate_takes_the_bulk_at_its_latest_start_and_not_after(host, knob):
    host.knob(knob)
    b = _starts(host.run(approve=False, rc=3))["bulk"]
    assert b["expected_seconds"] == 540 + 180 + 780
    late = _epoch(b["latest_start"])
    for s in (b["slots"][0], b["slots"][-1]):
        for edge in ("from", "to"):
            host.clock = _epoch(s[edge])
            assert _span_refusals(host.run(approve=False, rc=3)) == [], s
        host.clock = _epoch(s["to"]) + 1
        assert _span_refusals(host.run(approve=False, rc=3)), s
    host.clock = late + MIN
    out = host.run(rc=3)
    assert _span_refusals(out) and _changed(host) == []
    host.clock = late
    host.run()


def test_the_gate_takes_a_held_step_at_its_latest_start_and_not_after(host):
    host.knob(SHORT + QUIET)
    h = _starts(host.run())["postgres"]
    host.clock = _epoch(h["latest_start"]) + 1
    assert _span_refusals(host.run(step="postgres", rc=3))
    host.clock -= 1
    out = host.run(step="postgres")
    assert out["verdict"]["ok"] is True


def test_the_reboots_latest_start_is_the_chains_own(tmp_path):
    from tests.structural.test_patching_hosts_reboot import Host as ChainHost
    from tests.structural.test_patching_hosts_reboot import _ready as chain_ready

    # The chain's own gate, at the span apply.sh budgets for it.
    host = chain_ready(ChainHost(tmp_path))
    knob = "class production\nposture scheduled\nwindow Tue 15:00-21:00\n" + QUIET
    host.knob(knob)
    slots = _lib(knob, TUE_1530, 780)
    late = slots[-1][1]
    host.clock = late
    out = host.reboot(approve=False, rc=3)
    assert out["gate"]["span"]["expected_seconds"] == 780
    assert _span_refusals(out) == []
    host.clock = late + 1
    assert _span_refusals(host.reboot(approve=False, rc=3))


# --- the slots against a second reading of the rule -----------------------------------


def _lib(knob: str, now: int, seconds: int) -> list[tuple[int, int]]:
    """span_slots over KNOB, as the library finds them."""
    script = (
        "set -euo pipefail; export LC_ALL=C; f=$(mktemp); trap 'rm -f \"$f\"' EXIT\n"
        'cat >"$f"\n'
        f'for l in _knob-lib.sh _probe-lib.sh _span-lib.sh; do . "{SCRIPTS}/$l"; done\n'
        'knob_load "$f" h 2026-09-29; '
        f"windows_ahead {now}; span_slots {now} {seconds} || true\n"
        'for i in ${SL_FROM[@]+"${!SL_FROM[@]}"}; do echo "${SL_FROM[$i]} ${SL_TO[$i]}"; done\n'
    )
    r = subprocess.run(
        ["bash", "-c", script],
        input=knob,
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return [
        (int(a), int(b)) for a, b in (line.split() for line in r.stdout.splitlines())
    ]


WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _hm(s: str) -> int:
    return int(s[:2]) * 3600 + int(s[3:]) * 60


def _ranges(knob: str, kind: str) -> list[tuple[int, int]]:
    """Every occurrence of KIND in the three weeks around TUE_1530."""
    out = []
    day0 = TUE_1530 // DAY - 9
    for line in knob.splitlines():
        t = line.split()
        if not t or t[0] != kind:
            continue
        if kind == "window":
            when, span = t[1], t[2]
        else:
            when, span = (t[2] if len(t) > 2 else ""), t[1]
        for d in range(day0, day0 + 24):
            tm = time.gmtime(d * DAY)
            if when.startswith("20"):
                if when != time.strftime("%Y-%m-%d", tm):
                    continue
            elif when and WD[tm.tm_wday] != when.split("#")[0]:
                continue
            if "#" in when and (tm.tm_mday - 1) // 7 + 1 != int(when[-1]):
                continue
            hours = range(24) if span.startswith("*") else [None]
            for h in hours:
                a, b = (
                    (_hm(x) if h is None else h * 3600 + int(x[2:]) * 60)
                    for x in span.split("-")
                )
                if b <= a:
                    b += DAY if h is None else 3600
                out.append((d * DAY + a, d * DAY + b))
    return out


@pytest.mark.parametrize(
    "lines, seconds",
    [
        ("window Tue 15:00-21:00", 3600),
        ("window Tue 15:00-21:00\nquiet *:00-*:07", 2580),
        ("window Tue 15:00-21:00\nquiet *:50-*:05", 1200),
        # A slot one second long: 53 minutes of the hour is free.
        ("window Tue 15:00-21:00\nquiet *:00-*:07", 3180),
        ("window Tue 15:00-21:00\nquiet *:00-*:07", 3240),
        ("window Tue 22:00-04:00\nquiet 23:30-00:30\nquiet 02:00-02:10 Wed", 1800),
        # Overlapping windows: a span must be inside one, not their union.
        ("window Tue 15:00-18:00\nwindow Tue 17:00-20:00", 5400),
        ("window Tue 15:00-18:00\nwindow 2026-09-29 17:30-20:00", 10800),
        # Two windows that open together.
        ("window Tue 16:00-17:00\nwindow 2026-09-29 16:00-19:00", 5400),
        # The window open now has no slot left: the next one does.
        ("window Tue 15:00-16:00\nwindow Thu 10:00-14:00", 3600),
        ("window Tue 09:00-12:00", 3600),
        ("window Sun#1 22:00-03:00\nquiet 00:00-00:15", 3600),
        ("window 2026-09-28 10:00-12:00", 600),
        ("quiet 01:00-02:00", 600),
    ],
)
def test_the_slots_are_every_start_the_rule_allows(lines, seconds):
    knob = f"class production\nposture scheduled\n{lines}\n"
    windows, quiet = _ranges(knob, "window"), _ranges(knob, "quiet")

    def allowed(s: int) -> bool:
        e = s + seconds
        return any(a <= s and e <= b for a, b in windows) and not any(
            a < e and s < b for a, b in quiet
        )

    want = [s for s in range(TUE_1530, TUE_1530 + 14 * DAY, MIN) if allowed(s)]
    got = _lib(knob, TUE_1530, seconds)
    if not want:
        assert got == []
        return
    # The slots are those of the first window, or joined windows, with any.
    joined = []
    for a, b in sorted(windows):
        if joined and a <= joined[-1][1]:
            joined[-1][1] = max(b, joined[-1][1])
        else:
            joined.append([a, b])
    [[a, b]] = [w for w in joined if w[0] <= want[0] < w[1]]
    in_slots = [s for s in range(TUE_1530, b, MIN) if any(x <= s <= y for x, y in got)]
    assert in_slots == [s for s in want if a <= s < b]
    assert all(allowed(x) and allowed(y) for x, y in got)
    assert all(not allowed(y + 1) for _, y in got)


# --- what it says -----------------------------------------------------------------


def test_each_step_still_to_come_is_given_before_the_bulk(host):
    out = host.run(approve=False, rc=3)
    assert [s["step"] for s in out["starts"]] == ["bulk", "postgres", "reboot"]
    bulk, held, chain = out["starts"]
    # Until the bulk ends, what follows it is an estimate.
    assert [s["estimate"] for s in out["starts"]] == [False, True, True]
    close = TUE_1530 + 330 * MIN
    assert _epoch(bulk["latest_start"]) == close - 1500
    assert _epoch(held["latest_start"]) == close - 180
    assert _epoch(chain["latest_start"]) == close - 780
    # The bulk's span holds the rest already; a held step's doesn't.
    assert bulk["with_rest"] is None and chain["with_rest"] is None
    assert held["with_rest"]["expected_seconds"] == 960
    assert _epoch(held["with_rest"]["latest_start"]) == close - 960
    assert [s["say"] for s in out["starts"]] == out["next"]
    assert "to leave room for what follows it (reboot)" in held["say"]
    assert _changed(host) == [] and not host.run_dir.exists()


def test_after_a_step_whats_left_is_given_again(host):
    out = host.run()
    # PID 1's maps are absent, so the reboot is unknown, and budgeted for.
    assert [(s["step"], s["estimate"]) for s in out["starts"]] == [
        ("postgres", False),
        # The bulk's own refreshed lists hold a redis the dry run didn't count.
        ("redis", False),
        ("reboot", False),
    ]
    assert out["starts"][0]["say"] in out["next"]
    out = host.run(step="postgres")
    assert [s["step"] for s in out["starts"]] == ["redis", "reboot"]


def test_a_reboot_that_isnt_due_after_the_bulk_isnt_given(host):
    # Every map read, and none deleted. Then one is, by the bulk.
    host.pid1_maps.parent.mkdir(parents=True, exist_ok=True)
    host.pid1_maps.write_text(MAPS)
    _step4(_owners(host), QUIET_UNITS)
    assert _starts(host.run(approve=False, rc=3))["reboot"]["estimate"] is True
    out = host.run()
    assert list(_starts(out)) == ["postgres", "redis"]
    lib = (
        "7f0000000000-7f0000001000 r-xp 00000000 fe:01 9 /usr/lib/libc.so.6 (deleted)\n"
    )
    host.pid1_maps.write_text(MAPS + lib)
    out = host.run(step="postgres")
    assert list(_starts(out)) == ["redis", "reboot"]


def test_a_failed_step_gives_none(host):
    host.uu("Packages that will be upgraded: libc6\n", rc=1)
    out = host.run(rc=1)
    assert out["starts"] is None


def test_the_apt_timers_range_is_no_slot(host):
    base = TUE_1530 + 60 * MIN
    host.on("systemctl", "is-active -- apt-daily-upgrade.timer", "active\n")
    host.on("busctl", "get-property*RandomizedDelayUSec", f"t {3600 * 10**6}\n")
    host.on(
        "busctl",
        "get-property*TimersCalendar",
        f'a(sst) 1 "OnCalendar" "*-*-* 06:00:00" {base * 10**6}\n',
    )
    b = _starts(host.run(approve=False, rc=3))["bulk"]
    assert [(_epoch(s["from"]), _epoch(s["to"])) for s in b["slots"]] == [
        (TUE_1530, base - 1501),
        (base + 3601, TUE_1530 + 330 * MIN - 1500),
    ]
    for at, ok in ((base - 1501, True), (base - 1500, False), (base + 3601, True)):
        host.clock = at
        assert (_span_refusals(host.run(approve=False, rc=3)) == []) is ok


def test_no_window_ahead_says_how_long_one_must_be(host):
    host.knob(
        SHORT.replace("window Tue 15:00-21:00\n", "window 2026-09-28 10:00-12:00\n")
    )
    b = _starts(host.run(approve=False, rc=3))["bulk"]
    assert b["slots"] == [] and b["latest_start"] is None
    assert "no window is open or ahead, so set one of at least 1500 s" in b["say"]


def test_no_slot_long_enough_is_said(host):
    host.knob(SHORT + "quiet *:00-*:40\n")
    s = _starts(host.run(approve=False, rc=3))
    assert s["bulk"]["latest_start"] is None
    assert "no window open or ahead has a start slot long enough" in s["bulk"]["say"]
    # The reboot fits a slot the run doesn't.
    assert s["reboot"]["latest_start"]
    # A held step that fits alone, with no room for the reboot after it.
    host.knob(SHORT + "quiet *:00-*:45\n")
    h = _starts(host.run(approve=False, rc=3))["postgres"]
    assert h["latest_start"] and h["with_rest"]["latest_start"] is None
    assert "no start leaves room for what follows it (reboot)" in h["say"]


def test_a_line_names_a_few_slots_and_counts_the_rest(host):
    host.knob(SHORT.replace("window Tue 15:00-21:00", "window Tue 10:00-23:59") + QUIET)
    b = _starts(host.run(approve=False, rc=3))["bulk"]
    assert len(b["slots"]) == 9
    assert "in 9 start slots" in b["say"] and "and 3 more" in b["say"]
    assert b["say"].endswith(f"no later than {b['latest_start']}")


# --- the probe's dry run --------------------------------------------------------------


def _probed(tmp_path, *lines: str, uu: str = "libc6 postgresql-16", rc: int = 0):
    from tests.structural.test_patching_hosts_probe import Host as ProbeHost

    h = ProbeHost(tmp_path)
    h.knob("class production\nposture scheduled\n" + "".join(x + "\n" for x in lines))
    h.on(
        "unattended-upgrade",
        "--dry-run -d",
        f"Allowed origins are: o=Ubuntu,a=noble-security\n"
        f"Packages that will be upgraded: {uu}\n",
        rc=rc,
    )
    out = h.run(*h.refreshed(), "--dry-run-into", str(h.tmp / "dry"))
    return out["pending"]["dry_run"]


def test_the_dry_run_gives_the_same_starts(tmp_path):
    # It reads the clock itself, so a window every day always lies ahead.
    d = _probed(tmp_path, *(f"window {w} 00:00-23:59" for w in WD))
    assert [s["step"] for s in d["starts"]] == ["bulk", "postgres", "reboot"]
    bulk, held, chain = d["starts"]
    wall = d["wall_seconds"]
    # The bulk takes libc6: 90 s and 7 s outlast the stub's dry run (#906).
    assert bulk["expected_seconds"] == max(3 * wall, 97) + wall + 780
    assert held["expected_seconds"] == wall and chain["expected_seconds"] == 780
    late = time.gmtime(_epoch(chain["latest_start"]) + 780)
    assert (late.tm_hour, late.tm_min) == (23, 59)
    assert [s["estimate"] for s in d["starts"]] == [False, True, True]


def test_a_dry_run_that_failed_gives_none(tmp_path):
    assert _probed(tmp_path, "window Tue 00:00-23:59", rc=1)["starts"] is None
