"""patching-hosts: an after reading splits its pending set by run (#721).

2026-11-26 broker's after reading came 15.6 h after the reboot, and counted
10 security updates as pending, the same as packages a run had missed. All
10 were published after the bulk. An after reading that names its run
(--refresh-into DIR --run RUN, the prep commit P of #718's corrections) now
splits each class's count, beside it and never in place of it:

- left_by_run: still pending at the version the run left installed (its
  before-versions), and pending in the run's own probe after its bulk
  (probe-after-bulk.json, against the bulk's lists), or held by the run;
- published_since: every other pending package. Either the run upgraded it
  and a newer candidate has come since, or it wasn't pending against the
  bulk's lists.

published_since is a notice, never a finding. Without a run, or with a run
directory holding no bulk line, the output is as it was.
"""

import json

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_probe import SIMULATION, SKILL, Host

RUN = "var/backups/patching-hosts-20261126T000500Z"
SIM = "-s *dist-upgrade"
CLASSES = ("security_lower_bound", "updates", "esm_visible", "ubuntu_other")

# What the bulk left: libxml2 and the two postgres packages (held back by
# nothing, failed by nothing: simply still pending against its lists).
AFTER_BULK = (
    "NOTE: This is only a simulation!\n"
    "Inst libxml2 [2.9.14+dfsg-1.3ubuntu3] (2.9.14+dfsg-1.3ubuntu3.1 Ubuntu:24.04/noble-security [amd64])\n"
    "Inst postgresql-16 [16.4-0ubuntu0.24.04.1] (16.6-0ubuntu0.24.04.1 Ubuntu:24.04/noble-security [amd64])\n"
    "Inst libpq5 [16.4-0ubuntu0.24.04.1] (16.6-0ubuntu0.24.04.1 Ubuntu:24.04/noble-security [amd64])\n"
)

# Before the run. The bulk took libc6 from 8.2 to 8.3, and 8.4 has come
# since; everything else is where it was.
BEFORE = (
    "libc6:amd64\t2.39-0ubuntu8.2\n"
    "libxml2\t2.9.14+dfsg-1.3ubuntu3\n"
    "tzdata\t2024a-3ubuntu1\n"
    "tailscale\t1.74.0\n"
    "postgresql-16\t16.4-0ubuntu0.24.04.1\n"
    "libpq5\t16.4-0ubuntu0.24.04.1\n"
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


@pytest.fixture
def host(tmp_path) -> Host:
    return Host(tmp_path).knob("class production\nposture automatic\n")


def _simulate(host: Host, out: str) -> None:
    host.cases["apt-get"] = [c for c in host.cases["apt-get"] if c[0] != SIM]
    host.on("apt-get", SIM, out)


def _after(host: Host, *extra: str) -> dict:
    return host.run(*host.refreshed(), "--no-language", *extra)


def _after_bulk(host: Host, sim: str) -> str:
    """The run's own probe after its bulk: a real probe's output, as apply.sh
    writes it (without --refresh-into, against the bulk's lists)."""
    _simulate(host, sim)
    host.run()
    return host.result.stdout


def _run_dir(host: Host, bulk_at: int, after_bulk: str | None, holds: str = "") -> None:
    host.write(f"{RUN}/steps", f"bulk\tok\t{bulk_at}\t286\t265000\n")
    host.write(f"{RUN}/before-versions", BEFORE)
    if holds:
        host.write(f"{RUN}/holds", holds)
    if after_bulk is not None:
        host.write(f"{RUN}/probe-after-bulk.json", after_bulk)


def test_without_a_run_the_counts_read_as_today(host):
    _simulate(host, SIMULATION)
    out = _after(host)
    assert set(out["pending"]["by_class"]) == {*CLASSES, "third_party", "passed_over"}
    assert "since_run" not in out["pending"]


def test_a_run_directory_with_no_bulk_line_reads_as_no_run(host):
    _simulate(host, SIMULATION)
    plain = _after(host)
    host.write(f"{RUN}/steps", "")
    host.write(f"{RUN}/before-versions", BEFORE)
    out = _after(host, "--run", "/" + RUN)
    assert out["pending"]["by_class"] == plain["pending"]["by_class"]
    assert "since_run" not in out["pending"]
    assert [f["id"] for f in out["findings"]] == [f["id"] for f in plain["findings"]]


def test_what_the_bulk_left_and_what_came_since_are_split(host):
    after_bulk = _after_bulk(host, AFTER_BULK)
    # tailscale: held by the run for its own step, which hasn't run, so the
    # bulk's probe didn't count it, and it's still the run's.
    _run_dir(host, host.now - 15 * 3600, after_bulk, holds="tailscale tailscale\n")
    _simulate(host, SIMULATION)
    out = _after(host, "--run", "/" + RUN)
    bc = out["pending"]["by_class"]
    # The counts as they read without the run, untouched.
    assert bc["security_lower_bound"] == 4
    assert bc["updates"] == 1
    assert bc["third_party"] == {"Tailscale": 1}
    assert bc["left_by_run"] == {
        "security_lower_bound": 3,
        "updates": 0,
        "esm_visible": 0,
        "ubuntu_other": 0,
        "third_party": {"Tailscale": 1},
    }
    # libc6: the bulk upgraded it, and 8.4 is newer. tzdata: not pending
    # against the bulk's lists.
    assert bc["published_since"] == {
        "security_lower_bound": 1,
        "updates": 1,
        "esm_visible": 0,
        "ubuntu_other": 0,
        "third_party": {},
    }
    for k in CLASSES:
        assert bc["left_by_run"][k] + bc["published_since"][k] == bc[k]
    since = out["pending"]["since_run"]
    assert since["read_from"] == f"/{RUN}/probe-after-bulk.json"
    assert since["not_split"] is None
    assert since["bulk_started"].endswith("Z")
    assert since["notice"].startswith(
        "2 published since the bulk at " + since["bulk_started"]
    )
    assert "the next run takes them" in since["notice"]


def test_published_since_is_a_notice_never_a_finding(host):
    _simulate(host, SIMULATION)
    plain = _after(host)
    _run_dir(host, host.now - 15 * 3600, _after_bulk(host, AFTER_BULK))
    _simulate(host, SIMULATION)
    out = _after(host, "--run", "/" + RUN)
    assert out["pending"]["by_class"]["published_since"]["updates"] == 1
    assert [f["id"] for f in out["findings"]] == [f["id"] for f in plain["findings"]]


def test_a_reading_at_the_bulks_own_state_left_everything_to_the_run(host):
    # Nothing upgraded, nothing new: the probe after the bulk read the same
    # pending set, so all of it is the run's and nothing came since.
    host.write(f"{RUN}/before-versions", "")
    after_bulk = _after_bulk(host, SIMULATION)
    _run_dir(host, host.now - 3600, after_bulk)
    host.write(
        f"{RUN}/before-versions",
        "libc6:amd64\t2.39-0ubuntu8.3\nlibxml2\t2.9.14+dfsg-1.3ubuntu3\n"
        "tzdata\t2024a-3ubuntu1\ntailscale\t1.74.0\n"
        "postgresql-16\t16.4-0ubuntu0.24.04.1\nlibpq5\t16.4-0ubuntu0.24.04.1\n",
    )
    _simulate(host, SIMULATION)
    bc = _after(host, "--run", "/" + RUN)["pending"]["by_class"]
    assert bc["published_since"] == {
        "security_lower_bound": 0,
        "updates": 0,
        "esm_visible": 0,
        "ubuntu_other": 0,
        "third_party": {},
    }
    assert bc["left_by_run"]["security_lower_bound"] == 4
    assert bc["left_by_run"]["third_party"] == {"Tailscale": 1}


def test_a_quiet_reading_has_no_notice(host):
    _run_dir(host, host.now - 3600, _after_bulk(host, AFTER_BULK))
    _simulate(host, AFTER_BULK)
    since = _after(host, "--run", "/" + RUN)["pending"]["since_run"]
    assert since["notice"] is None


@pytest.mark.parametrize("after_bulk", [None, "{}\n", ""])
def test_without_the_bulks_own_probe_the_split_isnt_made(host, after_bulk):
    # The run aborted before apply.sh's probe after the bulk, or that probe
    # failed: what the bulk left can't be told from what came since.
    _run_dir(host, host.now - 3600, after_bulk)
    _simulate(host, SIMULATION)
    out = _after(host, "--run", "/" + RUN)
    bc = out["pending"]["by_class"]
    assert bc["security_lower_bound"] == 4
    assert bc["left_by_run"] is None and bc["published_since"] is None
    since = out["pending"]["since_run"]
    assert since["notice"] is None
    assert "probe-after-bulk.json" in since["not_split"]


def test_the_security_pockets_last_change_corroborates_in_the_notice(host):
    # Its InRelease's mtime is the archive's Last-Modified: one time for the
    # whole pocket, so it's named beside the count, never used to make it.
    _run_dir(host, host.now - 15 * 3600, _after_bulk(host, AFTER_BULK))
    _simulate(host, SIMULATION)
    out = _after(host, "--run", "/" + RUN)
    assert out["pending"]["by_class"]["published_since"]["security_lower_bound"] == 1
    assert (
        "The security pocket last changed at 20"
        in out["pending"]["since_run"]["notice"]
    )


def test_with_no_security_published_since_the_pocket_isnt_named(host):
    # Only tzdata, from -updates, which has no Last-Modified read.
    _run_dir(host, host.now - 15 * 3600, _after_bulk(host, AFTER_BULK))
    _simulate(
        host,
        AFTER_BULK
        + "Inst tzdata [2024a-3ubuntu1] (2024b-0ubuntu0.24.04 Ubuntu:24.04/noble-updates [all])\n",
    )
    notice = _after(host, "--run", "/" + RUN)["pending"]["since_run"]["notice"]
    assert notice.startswith("1 published since the bulk at ")
    assert "security pocket" not in notice


def test_the_split_reads_the_bulks_probe_as_apply_sh_writes_it(host):
    # The after-bulk reading is a real probe's JSON: parse it as JSON here,
    # so a change to its pending.packages shape fails this test first.
    raw = _after_bulk(host, AFTER_BULK)
    pk = json.loads(raw)["pending"]["packages"]
    assert pk["security"] == ["libxml2", "postgresql-16", "libpq5"]


def test_the_docs_say_how_to_read_a_late_after_reading():
    refs = SKILL / "references"
    s7 = (refs / "reboot-and-record.md").read_text().split("## 7. The record")[1]
    assert "**A late after reading is read by its split**" in s7
    assert "`by_class.left_by_run` as 0" in s7
    pending = (refs / "pending-set.md").read_text()
    for key in (
        "`by_class.left_by_run`",
        "`by_class.published_since`",
        "`since_run.notice`",
    ):
        assert key in pending
