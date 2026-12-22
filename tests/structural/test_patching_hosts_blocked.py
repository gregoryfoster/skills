"""patching-hosts: a package apt can't upgrade as things stand (#819).

A followed origin's new release needed a library the host's own pins never
take. `apt-get -s dist-upgrade` answers that by removing the packages, so:

- a clean rebuild that depends on one of them (an extension's) had a `Remv`
  line and no `Inst`: it counted as nothing pending, though every lane takes
  it;
- a package that upgrades only because others are removed (`-common`) had an
  `Inst` line: it counted as pending, though no lane takes it.

What a lane can take is what `apt-get -s --with-new-pkgs upgrade` installs:
the same set `unattended-upgrade --dry-run` selected, measured on noble (apt
2.8.3, 2026-12-22) with the package graph below, whose apt output this file
copies. What this file pins:

- where `dist-upgrade` removes something, the pending set is `upgrade`'s; where
  it doesn't, no second simulation runs;
- each other package apt keeps back is in `pending.blocked`, with its candidate,
  its class and apt's own reason, less the owner's holds; one finding names
  them;
- `pending.removals` keeps only what doesn't upgrade cleanly;
- the daily report's facts carry the clean ones and none of the blocked (D1, D2
  on #819), and a dry run writes a `select=` line for each clean one;
- the phasing split compares like with like;
- a one-origin dry run counts the origin's blocked packages in `origin_left`;
- a package `upgrade` keeps back only for a Recommends apt can't install is in
  the set, since unattended-upgrade takes it (CR 5366);
- one whose candidate is stuck and that apt can install at an older release of
  another class says so, and a hold group's is held where the dry run selected
  it (CR 5367);
- `apply.sh` expands its hold groups from the same set, so a held group's
  clean rebuild is held and never taken by the bulk under approval 2, and it
  fails closed where that set can't be read.
"""

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_apply import KNOB, SIM_ARGS
from tests.structural.test_patching_hosts_lane import _lane
from tests.structural.test_patching_hosts_probe import Host, _finding, _ids


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


SURY = "deb.sury.org"
CLS = f"third-party:{SURY}"
SITE = "packages.sury.org"
OLD, NEW = "8.4.28-1", "8.4.29-1"
STUCK = [
    "php8.4",
    "php8.4-cli",
    "php8.4-common",
    "php8.4-fpm",
    "php8.4-mysql",
    "php8.4-opcache",
]
CLEAN = ["php8.4-igbinary", "php8.4-redis"]
INST_LIBC = (
    "Inst libc6 [2.39-0ubuntu8.3] "
    "(2.39-0ubuntu8.4 Ubuntu:24.04/noble-security [arm64])\n"
)
INST_CLEAN = (
    "Inst php8.4-igbinary [3.2.16-7] (3.2.16-8 noble [arm64])\n"
    "Inst php8.4-redis [6.3.0-4] (6.3.0-5 noble [arm64])\n"
)
DIST = (
    "NOTE: This is only a simulation!\n"
    "The following packages will be REMOVED:\n"
    "  php8.4 php8.4-cli php8.4-fpm php8.4-igbinary php8.4-opcache php8.4-redis\n"
    "The following packages will be upgraded:\n"
    "  libc6 php8.4-common php8.4-mysql\n"
    + INST_LIBC
    + f"Remv php8.4 [{OLD}]\n"
    + "Remv php8.4-igbinary [3.2.16-7]\n"
    + "Remv php8.4-redis [6.3.0-4]\n"
    + f"Remv php8.4-fpm [{OLD}]\n"
    + f"Remv php8.4-cli [{OLD}]\n"
    + f"Remv php8.4-opcache [{OLD}]\n"
    + f"Inst php8.4-mysql [{OLD}] ({NEW} noble [arm64]) []\n"
    + f"Inst php8.4-common [{OLD}] ({NEW} noble [arm64])\n"
)
UPGRADE = (
    "NOTE: This is only a simulation!\n"
    "The following packages have been kept back:\n"
    "  php8.4 php8.4-cli php8.4-common php8.4-fpm php8.4-mysql\n"
    "  php8.4-opcache\n"
    "The following packages will be upgraded:\n"
    "  libc6 php8.4-igbinary php8.4-redis\n" + INST_LIBC + INST_CLEAN
)
UNMET = "The following packages have unmet dependencies:\n"
PCRE = "libpcre2-8-0 (>= 10.47) but 10.42-4ubuntu2.2 is to be installed"
FPM = (
    UNMET
    + f" php8.4-fpm : Depends: php8.4-opcache (= {NEW}) but it is not going to be installed\n"
    + f"              Depends: php8.4-cli (= {NEW}) but it is not going to be installed\n"
    + f"              Depends: {PCRE}\n"
)
REASONS = {
    "php8.4": (100, FPM),
    "php8.4-fpm": (100, FPM),
    "php8.4-cli": (
        100,
        UNMET
        + f" php8.4-cli : Depends: php8.4-opcache (= {NEW}) but it is not going to be installed\n"
        + f"              Depends: {PCRE}\n",
    ),
    "php8.4-opcache": (100, UNMET + f" php8.4-opcache : Depends: {PCRE}\n"),
    "php8.4-common": (0, DIST),
    "php8.4-mysql": (0, DIST),
}
POLICY = (
    f" 500 https://{SITE}/php noble/main arm64 Packages\n"
    f"     release o={SURY},a=noble,n=noble,c=main,b=arm64\n"
    f"     origin {SITE}\n"
    " 500 http://ports.ubuntu.com/ubuntu-ports noble-security/main arm64 Packages\n"
    "     release v=24.04,o=Ubuntu,a=noble-security,n=noble,l=Ubuntu,c=main,b=arm64\n"
    "     origin ports.ubuntu.com\n"
)


def _versions(name: str, old: str = OLD, new: str = NEW) -> str:
    """apt-cache policy NAME, as noble's apt prints it."""
    return (
        f"{name}:\n  Installed: {old}\n  Candidate: {new}\n  Version table:\n"
        f"     {new} 600\n"
        f"        500 https://{SITE}/php noble/main arm64 Packages\n"
        f" *** {old} 100\n"
        "        100 /var/lib/dpkg/status\n"
    )


def _sims(h, dist: str = DIST, upgrade: str = UPGRADE):
    h.on("apt-get", "-s *dist-upgrade", dist)
    h.on("apt-get", "-s *--with-new-pkgs upgrade", upgrade)
    for name, (rc, text) in REASONS.items():
        h.on(
            "apt-get",
            f"-s *install --only-upgrade {name}",
            text,
            rc,
            "E: Unable to correct problems, you have held broken packages.\n"
            if rc
            else "",
        )
    h.on("apt-cache", "*policy", POLICY)
    h.on("apt-cache", "*policy php8.4 *", "".join(_versions(p) for p in STUCK))
    return h


def _php(tmp_path, knob: str = "", dist: str = DIST, upgrade: str = UPGRADE) -> Host:
    h = Host(tmp_path).knob(
        f"class production\nposture scheduled\norigin {SITE} follow\n{knob}"
    )
    h.on("apt-mark", "showhold", "")
    return _sims(h, dist, upgrade)


# --- the pending set ----------------------------------------------------------------


def test_the_pending_set_is_what_a_lane_can_take(tmp_path):
    p = _php(tmp_path).run()["pending"]
    assert p["packages"]["third_party"] == CLEAN
    assert p["packages"]["security"] == ["libc6"]
    assert p["by_class"]["third_party"] == {SURY: 2}


def test_removals_keep_only_what_doesnt_upgrade_cleanly(tmp_path):
    p = _php(tmp_path).run()["pending"]
    assert p["removals"] == ["php8.4", "php8.4-fpm", "php8.4-cli", "php8.4-opcache"]


def test_each_stuck_package_has_its_candidate_class_and_apts_reason(tmp_path):
    p = _php(tmp_path).run()["pending"]
    got = {b["package"]: b for b in p["blocked"]}
    assert list(got) == STUCK
    assert {(b["candidate"], b["class"]) for b in got.values()} == {(NEW, CLS)}
    # The library, not the derivative "not going to be installed" lines.
    for name in ("php8.4", "php8.4-fpm", "php8.4-cli", "php8.4-opcache"):
        assert got[name]["why"].endswith(f"Depends: {PCRE}"), got[name]
    assert got["php8.4-common"]["why"].startswith("apt would remove php8.4 ")


def test_one_finding_names_them(tmp_path):
    f = _finding(_php(tmp_path).run(), "pending:blocked")
    assert f["kind"] == "deviation"
    for word in ("6 packages", "php8.4-common", PCRE, "pending.blocked"):
        assert word in f["message"], word


def test_with_nothing_removed_no_second_simulation_runs(tmp_path):
    h = _php(tmp_path, dist="NOTE: x\n" + INST_LIBC + INST_CLEAN)
    out = h.run()
    assert out["pending"]["blocked"] == []
    assert out["pending"]["removals"] == []
    assert "pending:blocked" not in _ids(out)
    sims = [a for _, a, _ in h.calls("apt-get") if a.startswith("-s ")]
    assert len(sims) == 1, sims


def test_one_stuck_with_nothing_else_broken_is_named_too(tmp_path):
    # Kept back only: apt prints no Inst line for it, and no Remv.
    dist = (
        "The following packages have been kept back:\n  php8.4-opcache\n"
        "0 upgraded, 0 newly installed, 0 to remove and 1 not upgraded.\n"
    )
    h = _php(tmp_path, dist=dist)
    h.on("apt-cache", "*policy php8.4-opcache", _versions("php8.4-opcache"))
    [b] = h.run()["pending"]["blocked"]
    assert (b["package"], b["candidate"], b["class"]) == ("php8.4-opcache", NEW, CLS)
    assert PCRE in b["why"]


def test_an_owners_hold_is_no_blocked_package(tmp_path):
    h = _php(tmp_path)
    h.cases["apt-mark"].insert(0, ("showhold", "php8.4-cli\n", 0, "", None))
    names = [b["package"] for b in h.run()["pending"]["blocked"]]
    assert names == [p for p in STUCK if p != "php8.4-cli"]


def test_an_upgrade_simulation_that_fails_leaves_the_set_unread(tmp_path):
    h = _php(tmp_path)
    h.cases["apt-get"].insert(
        0, ("-s *--with-new-pkgs upgrade", "", 100, "E: broken", None)
    )
    out = h.run()
    f = _finding(out, "pending:simulate")
    assert f["kind"] == "unknown" and "E: broken" in f["message"]
    assert out["pending"]["by_class"] is None


# --- what the review found (CR 5366-5374) --------------------------------------------
# Each shape is apt 2.8.3's own output on noble, 2026-12-22.

INST_XDEBUG = "Inst php8.4-xdebug [3.4-1] (3.4-2 noble [arm64])\n"
NOREC = UPGRADE + INST_XDEBUG
KEPT_XDEBUG = UPGRADE.replace(
    "  php8.4-opcache\n", "  php8.4-opcache php8.4-xdebug\n", 1
)


def _recommends(h):
    """php8.4-xdebug's new version recommends a package apt can't install: apt's
    own upgrade keeps it back, and unattended-upgrade takes it."""
    h.cases["apt-get"][:0] = [
        ("-s *--no-install-recommends --with-new-pkgs upgrade", NOREC, 0, "", None),
        ("-s *--with-new-pkgs upgrade", KEPT_XDEBUG, 0, "", None),
    ]
    return h


def test_a_package_kept_back_for_a_recommends_alone_is_pending(tmp_path):
    p = _recommends(_php(tmp_path)).run()["pending"]
    assert p["packages"]["third_party"] == [*CLEAN, "php8.4-xdebug"]
    assert [b["package"] for b in p["blocked"]] == STUCK


def test_an_or_group_is_no_cause_and_ends_nothing(tmp_path):
    h = _php(tmp_path)
    text = (
        UNMET
        + " php8.4-cli : Depends: alta (>= 9) but it is not installable or\n"
        + "                       altb (>= 9) but 1 is to be installed\n"
        + "              Recommends: altc (>= 9) but 1 is to be installed\n"
        + f"              Depends: {PCRE}\n"
    )
    h.cases["apt-get"].insert(
        0, ("-s *install --only-upgrade php8.4-cli", text, 100, "E: x\n", None)
    )
    got = {b["package"]: b["why"] for b in h.run()["pending"]["blocked"]}
    assert got["php8.4-cli"] == f"php8.4-cli Depends: {PCRE}"


def test_an_or_group_alone_is_given_whole(tmp_path):
    h = _php(tmp_path)
    text = (
        UNMET
        + " php8.4-cli : Depends: alta (>= 9) but it is not installable or\n"
        + "                       altb (>= 9) but 1 is to be installed\n"
        + "E: Unable to correct problems\n"
    )
    h.cases["apt-get"].insert(
        0, ("-s *install --only-upgrade php8.4-cli", text, 100, "E: x\n", None)
    )
    got = {b["package"]: b["why"] for b in h.run()["pending"]["blocked"]}
    assert got["php8.4-cli"] == (
        "php8.4-cli Depends: alta (>= 9) but it is not installable or "
        "altb (>= 9) but 1 is to be installed"
    )


UPD = " 500 http://ports.ubuntu.com/ubuntu-ports noble-updates/main arm64 Packages\n"
UPD_POLICY = (
    UPD
    + "     release v=24.04,o=Ubuntu,a=noble-updates,n=noble,l=Ubuntu,c=main,b=arm64\n"
    "     origin ports.ubuntu.com\n"
)
CURL_POLICY = (
    "curl:\n  Installed: 8.5-1\n  Candidate: 8.5-3\n  Version table:\n"
    "     8.5-3 500\n"
    "        500 http://ports.ubuntu.com/ubuntu-ports noble-updates/main arm64 Packages\n"
    "     8.5-2 500\n"
    "        500 http://ports.ubuntu.com/ubuntu-ports noble-security/main arm64 Packages\n"
    " *** 8.5-1 100\n        100 /var/lib/dpkg/status\n"
)
CURL_KEPT = "The following packages have been kept back:\n  curl\n"


def _older(tmp_path, remv: str = ""):
    h = Host(tmp_path).knob("class production\nposture automatic\n")
    h.on("apt-mark", "showhold", "")
    h.on("apt-get", "-s *dist-upgrade", CURL_KEPT)
    h.on(
        "apt-get",
        "-s *install --only-upgrade curl",
        UNMET + " curl : Depends: libx (>= 2) but 1 is to be installed\n",
        100,
        "E: x\n",
    )
    h.on(
        "apt-get",
        "-s *install --only-upgrade curl=8.5-2",
        remv + "Inst curl [8.5-1] (8.5-2 Ubuntu:24.04/noble-security [arm64])\n",
    )
    h.on("apt-cache", "*policy", POLICY + UPD_POLICY)
    h.on("apt-cache", "*policy curl", CURL_POLICY)
    return h


def test_an_older_release_a_lane_takes_is_named(tmp_path):
    out = _older(tmp_path).run()
    [b] = out["pending"]["blocked"]
    assert (b["candidate"], b["class"], b["older_release"]) == (
        "8.5-3",
        "updates",
        "8.5-2",
    )
    m = _finding(out, "pending:blocked")["message"]
    assert "at that version" in m and "curl 8.5-2" in m and "--dry-run-into" in m


def test_an_older_release_that_would_remove_a_package_isnt(tmp_path):
    out = _older(tmp_path, "Remv git [1]\n").run()
    [b] = out["pending"]["blocked"]
    assert b["older_release"] is None
    assert "8.5-2" not in _finding(out, "pending:blocked")["message"]


def test_the_same_origins_older_release_is_no_lanes(tmp_path):
    # A repo that keeps every release: unattended-upgrade takes its candidate or
    # nothing, so the one between is never offered.
    h = _php(tmp_path)
    more = _versions("php8.4-cli").replace(
        " *** ",
        f"     8.4.28-9 600\n        500 https://{SITE}/php noble/main arm64 Packages\n *** ",
    )
    h.cases["apt-cache"].insert(
        0,
        (
            "*policy php8.4 *",
            "".join(more if p == "php8.4-cli" else _versions(p) for p in STUCK),
            0,
            "",
            None,
        ),
    )
    out = h.run()
    assert {b["older_release"] for b in out["pending"]["blocked"]} == {None}
    assert not [a for _, a, _ in h.calls("apt-get") if a.endswith("=8.4.28-9")]


def test_a_repo_with_no_origin_keys_a_blocked_package_as_a_pending_one(tmp_path):
    h = _php(tmp_path)
    h.cases["apt-cache"].insert(
        0, ("*policy", POLICY.replace(f"o={SURY},", "l=Example,"), 0, "", None)
    )
    got = {b["class"] for b in h.run()["pending"]["blocked"]}
    assert got == {"third-party:Example"}


# --- what reads it ------------------------------------------------------------------


def test_the_reports_facts_carry_the_clean_ones_alone(tmp_path):
    h = _php(tmp_path)
    for name in ("igbinary", "opcache"):
        h.on("dpkg-query", f"*-L php8.4-{name}", f"/usr/lib/php/20240924/{name}.so\n")
    h.write(
        "proc/700/maps",
        "7f00-7f01 r-xp 0 fd:01 1 /usr/lib/php/20240924/igbinary.so\n"
        "7f02-7f03 r-xp 0 fd:01 2 /usr/lib/php/20240924/opcache.so\n",
    )
    h.write("proc/700/cgroup", "0::/system.slice/php8.4-fpm.service\n")
    facts = h.tmp / "facts"
    out = h.run("--report-facts", str(facts))
    lines = facts.read_text().splitlines()
    assert [x for x in lines if x.startswith("pkg=")] == [
        "pkg=libc6 2.39-0ubuntu8.4 security",
        f"pkg=php8.4-igbinary 3.2.16-8 {CLS}",
        f"pkg=php8.4-redis 6.3.0-5 {CLS}",
    ]
    assert [x for x in lines if x.startswith("map=")] == [
        "map=php8.4-fpm.service php8.4-igbinary"
    ]
    assert not [x for x in lines if "blocked" in x or "opcache" in x]
    [unit] = out["impact"]["maps"]["units"]
    assert unit["packages"] == ["php8.4-igbinary"]


def _dry(h: Host, selected: str, *args: str) -> tuple[dict, list[str]]:
    h.on(
        "unattended-upgrade",
        "--dry-run -d",
        f"Packages that will be upgraded: {selected}\n",
    )
    lists = f"{SITE}_php_dists_noble_InRelease"
    out = h.run(*h.refreshed(lists), "--dry-run-into", str(h.tmp / "dry"), *args)
    assert (h.tmp / "dry" / "summary").exists(), [
        f["message"] for f in out["findings"] if "dry-run" in f["id"]
    ]
    return out, (h.tmp / "dry" / "summary").read_text().splitlines()


def test_a_dry_run_counts_a_clean_rebuild_as_known(tmp_path):
    out, summary = _dry(
        _php(tmp_path), "libc6 " + " ".join(CLEAN), "--lane", "maintenance"
    )
    assert out["pending"]["dry_run"]["unlisted"] == []
    assert f"select=php8.4-igbinary 3.2.16-8 {CLS}" in summary
    assert f"select=php8.4-redis 6.3.0-5 {CLS}" in summary


def test_a_one_origin_dry_run_counts_the_blocked_as_left(tmp_path):
    out, summary = _dry(_php(tmp_path), " ".join(CLEAN), "--lane", f"origin:{SITE}")
    assert out["pending"]["dry_run"]["origin_left"] == STUCK
    assert "origin_left=" + " ".join(STUCK) in summary


def test_one_the_dry_run_selected_isnt_left(tmp_path):
    # Kept back at its candidate, and taken all the same.
    out, _ = _dry(
        _php(tmp_path), " ".join([*CLEAN, "php8.4-cli"]), "--lane", f"origin:{SITE}"
    )
    left = [p for p in STUCK if p != "php8.4-cli"]
    assert out["pending"]["dry_run"]["origin_left"] == left


def test_the_dry_runs_download_is_sized_from_that_set(tmp_path):
    # dist-upgrade downloads nothing for a package it would remove.
    h = _php(tmp_path)
    _dry(h, "libc6 " + " ".join(CLEAN), "--lane", "maintenance")
    [sized] = [a for _, a, _ in h.calls("apt-get") if "--print-uris" in a]
    assert sized.endswith(" install --only-upgrade libc6 " + " ".join(CLEAN)), sized


def test_the_phasing_split_compares_like_with_like(tmp_path):
    # An -updates package dist-upgrade would remove isn't "deferred".
    upd = "Inst tmux [3.4-1] (3.4-1ubuntu0.1 Ubuntu:24.04/noble-updates [arm64])\n"
    h = _php(tmp_path, dist=DIST + "Remv tmux [3.4-1]\n", upgrade=UPGRADE + upd)
    tmux = _versions("tmux", "3.4-1", "3.4-1ubuntu0.1").replace(
        "3.4-1ubuntu0.1 600", "3.4-1ubuntu0.1 500 (phased 50%)"
    )
    h.on("apt-cache", "*policy libc6 *", tmux)
    phasing = h.run()["pending"]["phasing"]
    assert phasing["deferred"] == []
    assert phasing["in_phase"] == ["tmux"]


# --- apply.sh's hold groups -----------------------------------------------------------

UPGRADE_ARGS = SIM_ARGS.replace("dist-upgrade", "--with-new-pkgs upgrade")


def _php_lane(tmp_path):
    host = _lane(tmp_path, KNOB + f"origin {SITE} follow\nhold php8.4* php\n")
    host.cases["apt-get"][:0] = [
        (SIM_ARGS, DIST, 0, "", None),
        (UPGRADE_ARGS, UPGRADE, 0, "", None),
    ]
    host.on("apt-cache", "policy", POLICY)
    return host


def test_a_hold_group_holds_the_clean_rebuild_dist_upgrade_removes(tmp_path):
    out = _php_lane(tmp_path).run("--lane", "maintenance")
    assert out["holds"]["placed"] == {"php": CLEAN}, out


def test_a_hold_group_holds_one_kept_back_for_a_recommends(tmp_path):
    host = _php_lane(tmp_path)
    norec = UPGRADE_ARGS.replace("--with-new", "--no-install-recommends --with-new")
    host.cases["apt-get"][:0] = [
        (norec, NOREC, 0, "", None),
        (UPGRADE_ARGS, KEPT_XDEBUG, 0, "", None),
    ]
    out = host.run("--lane", "maintenance")
    assert out["holds"]["placed"] == {"php": [*CLEAN, "php8.4-xdebug"]}, out


def test_a_hold_group_holds_one_the_dry_run_took_at_an_older_release(tmp_path):
    host = _php_lane(tmp_path)
    log = host.dry / "dry-run.log"
    lines = log.read_text().splitlines()
    assert any("Packages that will be upgraded:" in x for x in lines)
    log.write_text(
        "".join(
            f"{x} php8.4-cli\n" if "that will be upgraded:" in x else f"{x}\n"
            for x in lines
        )
    )
    out = host.run("--lane", "maintenance")
    assert "php8.4-cli" in out["holds"]["placed"]["php"], out


def test_a_bulk_that_cant_read_that_set_holds_and_upgrades_nothing(tmp_path):
    host = _php_lane(tmp_path)
    host.cases["apt-get"][1] = (UPGRADE_ARGS, "", 100, "E: broken", None)
    out = host.run("--lane", "maintenance", rc=1)
    assert out["verdict"]["ok"] is False
    assert any(
        "--with-new-pkgs upgrade failed" in w and "nothing was held" in w
        for w in out["verdict"]["why"]
    ), out["verdict"]
    assert not host.calls("unattended-upgrade")
