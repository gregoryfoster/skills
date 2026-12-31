"""patching-hosts: the bulk's budget, by its dry run and by its size (#906).

#556 budgets the bulk at three times its dry run, or the knob's
`bulk-factor`. Of the 47 bulks the process log times against a dry run, 14
ran past three times it, host 6's 2026-12-28 run by 379 s: the ratio moves
with the dry run's own time, which a mirror's day sets, and a small bulk has
a fixed cost no ratio holds. Seconds per package are steadier.

What this file pins:

- without a `bulk-factor` line, the bulk's budget is the larger of three
  times its dry run and 90 s plus 7 s for each package it takes;
- a `bulk-factor` line is the owner's decision, and the whole budget: the
  per-package figure never raises it, `bulk-factor 3` included;
- the packages are the bulk's own, not those its held steps take;
- the refusal, `gate.run_span` and `starts` say the same figure;
- every bulk the log times fits the default, so a change to it is measured
  against them.
"""

import subprocess

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env, dispatcher
from tests.structural.test_patching_hosts_apply import KNOB, MIN, TUE_1530, _ready
from tests.structural.test_patching_hosts_apply import Host as ApplyHost
from tests.structural.test_patching_hosts_latest_start import WD, _probed, _starts

SCRIPTS = SKILL / "scripts"
# With no health line, the bulk's budget is its figure alone.
BARE = KNOB.replace("health curl -sf http://localhost:8000/health\n", "")


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


def _host(tmp_path, packages: int, wall: int, held: str = "", knob: str = BARE):
    h = _ready(ApplyHost(tmp_path))
    f = h.dry / "summary"
    f.write_text(f.read_text().replace("wall_seconds=540", f"wall_seconds={wall}"))
    names = " ".join(f"pkg{i}" for i in range(packages))
    (h.dry / "dry-run.log").write_text(
        f"Packages that will be upgraded: {names} {held}\n"
    )
    return h.knob(knob)


def _span(h, **kw) -> dict:
    return h.run(approve=False, rc=3, **kw)["gate"]["run_span"]


@pytest.mark.parametrize(
    "packages, wall, seconds, by",
    [
        (100, 100, 790, "packages"),  # 90 + 700, over 3 x 100
        (10, 100, 300, "factor"),  # 3 x 100, over 90 + 70
        (8, 24, 146, "packages"),  # co-processor's 128 s, 5.3 times its dry run
        (30, 100, 300, "factor"),  # equal, 90 + 210: the dry run's
    ],
    ids=["by-size", "by-dry-run", "small", "equal"],
)
def test_the_default_is_the_larger_of_the_two(tmp_path, packages, wall, seconds, by):
    r = _span(_host(tmp_path, packages, wall))
    assert r["bulk_seconds"] == seconds
    assert r["bulk_packages"] == packages
    assert r["bulk_budget_by"] == by
    assert r["bulk_factor"] == 3


@pytest.mark.parametrize(
    "line, seconds", [("3", 300), ("3.5", 350), ("1", 100), ("9", 900)]
)
def test_a_bulk_factor_line_is_the_whole_budget(tmp_path, line, seconds):
    # 100 packages would be 790 s: the owner's line isn't raised to it.
    r = _span(_host(tmp_path, 100, 100, knob=BARE + f"bulk-factor {line}\n"))
    assert r["bulk_seconds"] == seconds
    assert r["bulk_budget_by"] == "factor"


def test_what_the_held_steps_take_isnt_counted(tmp_path):
    r = _span(_host(tmp_path, 100, 100, held="postgresql-16 libpq5"))
    assert r["held_steps"] == ["postgres"]
    assert (r["bulk_packages"], r["bulk_seconds"]) == (100, 790)
    # The held step keeps the dry run's own time, 100 s, before the chain's.
    assert r["run_seconds"] == 790 + 100 + 780


def test_a_bulk_that_takes_nothing_keeps_the_fixed_part(tmp_path):
    # The three the log times ran 47, 49 and 90 s.
    r = _span(_host(tmp_path, 0, 20, held="postgresql-16 libpq5"))
    assert (r["bulk_packages"], r["bulk_seconds"]) == (0, 90)


def test_the_health_allowance_comes_on_top(tmp_path):
    assert _span(_host(tmp_path, 100, 100, knob=KNOB))["bulk_seconds"] == 1090


def test_the_refusal_and_the_starts_say_the_same_figure(tmp_path):
    h = _host(tmp_path, 100, 100)
    out = h.run(approve=False, rc=3)
    span = out["gate"]["run_span"]["run_seconds"]
    assert span == 790 + 780
    assert _starts(out)["bulk"]["expected_seconds"] == span
    # 20:40 leaves 1,200 s to the window's close: 3 times the dry run and
    # the chain would have fitted.
    h.clock = TUE_1530 + 5 * 60 * MIN + 10 * MIN
    [r] = [r for r in h.run(rc=3)["refused"] if "window" in r]
    assert r.startswith(
        "the run's span (the bulk at 90 s and 7 s for each of its 100 packages"
    )


@pytest.mark.parametrize(
    "packages, said",
    [
        (0, "at 90 s, taking no package itself, held steps postgres"),
        (1, "at 90 s and 7 s for its one package, held steps postgres"),
        (2, "at 90 s and 7 s for each of its 2 packages, held steps postgres"),
    ],
)
def test_the_refusal_counts_none_one_and_more(tmp_path, packages, said):
    h = _host(tmp_path, packages, 20, held="postgresql-16 libpq5")
    h.clock = TUE_1530 + 6 * 60 * MIN
    assert any(f"(the bulk {said}" in r for r in h.run(rc=3)["refused"])


def test_the_probe_counts_the_same(tmp_path):
    names = " ".join(f"pkg{i}" for i in range(100))
    d = _probed(tmp_path, *(f"window {w} 00:00-23:59" for w in WD), uu=names)
    assert d["starts"][0]["expected_seconds"] == 790 + 780


# Each bulk the process log times against its dry run, to 2026-12-31:
# packages, the bulk's seconds, the dry run's.
LOGGED = {
    "2026-10-06 replicator": (34, 172, 80),
    "2026-10-07 wslcb": (90, 410, 161),
    "2026-10-08 co-index": (35, 182, 73),
    "2026-10-09 notifier": (53, 301, 102),
    "2026-10-13 broker": (54, 327, 115),
    "2026-10-15 usa-wa": (100, 560, 181),
    "2026-10-20 host 6": (104, 629, 238),
    "2026-10-21 co-status": (88, 507, 176),
    "2026-10-23 co-index": (0, 49, 92),
    "2026-10-26 co-processor": (85, 534, 170),
    "2026-10-26 host 6": (37, 169, 57),
    "2026-10-26 notifier": (53, 396, 146),
    "2026-10-26 usa-wa": (0, 90, 47),
    "2026-10-28 broker": (0, 47, 94),
    "2026-10-30 host 11": (85, 611, 154),
    "2026-11-01 watcher": (94, 540, 182),
    "2026-11-03 co-index": (57, 342, 358),
    "2026-11-03 co-processor": (2, 29, 10),
    "2026-11-06 address-validator": (154, 926, 328),
    "2026-11-07 wslcb": (72, 345, 171),
    "2026-11-10 co-processor": (8, 128, 24),
    "2026-11-11 broker": (71, 452, 166),
    "2026-11-13 address-validator": (18, 113, 39),
    "2026-11-13 co-status": (36, 245, 78),
    "2026-11-13 co-index": (28, 211, 58),
    "2026-11-14 archiver": (130, 921, 289),
    "2026-11-14 power-map": (88, 511, 166),
    "2026-11-14 replicator": (88, 670, 192),
    "2026-11-16 watcher": (32, 300, 71),
    "2026-11-17 co-processor": (9, 48, 21),
    "2026-11-18 power-map": (89, 643, 193),
    "2026-11-20 address-validator": (28, 112, 51),
    "2026-11-20 wslcb": (47, 231, 87),
    "2026-11-24 co-processor": (17, 64, 26),
    "2026-11-26 broker": (51, 286, 89),
    "2026-12-01 broker": (44, 216, 70),
    "2026-12-16 address-validator": (167, 989, 413),
    "2026-12-19 host 15": (27, 167, 154),
    "2026-12-19 host 15, staging": (96, 813, 644),
    "2026-12-22 co-index": (198, 774, 337),
    "2026-12-23 wslcb": (173, 1026, 353),
    "2026-12-24 broker": (159, 450, 216),
    "2026-12-27 co-index": (15, 57, 20),
    "2026-12-28 host 6": (227, 1423, 348),
    "2026-12-28 notifier": (217, 826, 376),
    "2026-12-29 co-index": (4, 15, 9),
    "2026-12-31 co-status": (205, 695, 303),
}


def test_every_logged_bulk_fits_the_default():
    script = (
        "set -euo pipefail; export LC_ALL=C\n"
        f'for l in _knob-lib.sh _probe-lib.sh _span-lib.sh; do . "{SCRIPTS}/$l"; done\n'
        "knob_load /dev/null h 2026-12-28\n"
        'while read -r n d; do bulk_budget b "$d" "$n"; echo "$b"; done\n'
    )
    rows = "".join(f"{n} {d}\n" for n, _, d in LOGGED.values())
    r = subprocess.run(
        ["bash", "-c", script],
        input=rows,
        capture_output=True,
        text=True,
        env=clean_env(),
        timeout=60,
    )
    assert r.returncode == 0, r.stderr
    budgets = [int(x) for x in r.stdout.split()]
    assert len(budgets) == len(LOGGED) == 47
    past = {
        k: (took, b)
        for (k, (_, took, _)), b in zip(LOGGED.items(), budgets)
        if took > b
    }
    assert past == {}
    # Three times the dry run alone, as before.
    assert sum(took > 3 * d for _, took, d in LOGGED.values()) == 14
