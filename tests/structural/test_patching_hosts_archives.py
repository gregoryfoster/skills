"""The run's own archive directory, filled from the dry run (#818).

An image's `docker-clean` empties apt's cache after every dpkg run, and
unattended-upgrade installs in small steps, so each later step fetched its
packages again. A mirror address that lagged then left the set
half-installed. What this file pins:

- **the bulk fills /var/cache/apt/patching-hosts before it holds anything**:
  emptied, then the dry run's downloads, then whatever they lack, through
  `unattended-upgrade --download-only`;
- **a .deb is reused only at the sha256 the refreshed index gives it**: apt
  checks a file already in its archives by size alone (2.8.4), and the dry
  run's directory is the session user's. One that doesn't match is named, and
  fetched instead;
- **a .deb that won't download fails the bulk with nothing held**, naming the
  package and the address that refused it. --download-only exits 0 then, and
  when the fetch itself raises (2.9.1), so its log is what says so;
- **every step reads the directory from the run's lane.conf**, the security
  lane's too, and it's emptied once no hold is left to take from it;
- **the space gate sizes the held steps' downloads with the bulk's**, and a
  held step's own as nothing once they're there;
- **where the host's apt takes another directory, the bulk runs as before**,
  and says so;
- **an address that lags is named** wherever a log records one: the dry run,
  the fetch, and a failed install step.

The log lines are noble's own (apt 2.8.4, unattended-upgrades 2.9.1,
2026-12-23), from a local mirror that answers 404. Keep this list current: it
is the file's index.
"""

import hashlib
import json

import pytest

from tests.structural.patching_hosts_rig import SKILL, dispatcher
from tests.structural.test_patching_hosts_apply import (
    SPACE_ARGS,
    SPACE_SHOW,
    _changed,
    _ready,
)
from tests.structural.test_patching_hosts_apply import Host as ApplyHost

LIB = SKILL / "scripts" / "_probe-lib.sh"
LIBC = "libc6_2.39-0ubuntu8.6_arm64.deb"
PG = "postgresql-16_16.10-0ubuntu0.24.04.1_arm64.deb"
LIBC_DEB = b"libc6 as the archive ships it"
PG_DEB = b"postgresql-16 as the archive ships it"
SHA = {n: hashlib.sha256(b).hexdigest() for n, b in ((LIBC, LIBC_DEB), (PG, PG_DEB))}
PROGRESS_404 = (
    "\rGet:1 http://mirror.test/ubuntu noble-security/main arm64 libssl3t64 arm64 3.0 [201 kB]\n"
    "\rErr http://mirror.test/ubuntu noble-security/main arm64 libc6 arm64 2.39        \n"
    "\r  404  Not Found [IP: 91.189.91.82 80]                                 \n"
    "\rFetched 602 kB in 0s (0 B/s)                                         \n"
    "fetch.run() result: 0\n"
)


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


def _stanza(name: str, version: str, size: int, sha: str = "") -> str:
    return (
        f"Package: {name}\nInstalled-Size: 12867\nArchitecture: arm64\n"
        f"Version: {version}\nSize: {size}\n"
        + (f"SHA256: {sha}\n" if sha else "")
        + "\n"
    )


SHOW = _stanza("libc6", "2.39-0ubuntu8.6", len(LIBC_DEB), SHA[LIBC])
SHOW += _stanza("postgresql-16", "16.10-0ubuntu0.24.04.1", len(PG_DEB), SHA[PG])
SIM = "Inst libc6 [2.39-0ubuntu8.5] (2.39-0ubuntu8.6 Ubuntu:24.04/noble-security [arm64])\n"
PG_SIM = "Inst postgresql-16 [16.9] (16.10-0ubuntu0.24.04.1 Ubuntu:24.04/noble-security [arm64])\n"


class Host(ApplyHost):
    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.archives = tmp_path / "archives"
        lib = self.scripts / "_probe-lib.sh"
        text = lib.read_text()
        line = "\nARCHIVES=/var/cache/apt/patching-hosts\n"
        assert text.count(line) == 1
        lib.write_text(text.replace(line, f"\nARCHIVES='{self.archives}'\n"))
        self.downloaded = self.dry / "archives"
        self.downloaded.mkdir()

    def fetches(
        self, log: str = "fetch.run() result: 0\n", rc: int = 0, does: str = ""
    ):
        """`--download-only` runs DOES, prints LOG and exits RC. The install,
        `-v`, first records the archives and the APT_CONFIG it sees."""
        out = self.state / "fetch.out"
        out.write_text(log)
        seen = self.state / "seen"
        rows = [
            r for r in self.cases["unattended-upgrade"] if r[0] != "--download-only*"
        ]
        glob, o, code, err, script = rows[0]
        look = f'{{ ls "{self.archives}" 2>/dev/null; cat "${{APT_CONFIG:-/dev/null}}"; }} > "{seen}"; '
        if "seen" not in script:
            rows[0] = (glob, o, code, err, look + script)
        rows.insert(
            0,
            ("--download-only*", "", 0, "", f'{does}cat "{out}"; exit {rc}'),
        )
        self.cases["unattended-upgrade"] = rows
        return self

    def answers(self, out: str, rc: int = 0) -> None:
        """What apt-config says apt's archive directory is, ahead of the
        rig's answer to every other `shell`."""
        ask = "shell A Dir::Cache::archives/d"
        rows = [r for r in self.cases["apt-config"] if r[0] != ask]
        self.cases["apt-config"] = [(ask, out, rc, "", None), *rows]

    def seen(self) -> list[str]:
        return (self.state / "seen").read_text().splitlines()

    def debs(self) -> list[str]:
        return sorted(p.name for p in self.archives.glob("*.deb"))


@pytest.fixture
def host(tmp_path) -> Host:
    h = _ready(Host(tmp_path))
    h.answers(f"A='{h.archives}/'\n")
    h.cases["apt-get"] = [r for r in h.cases["apt-get"] if r[0] != SPACE_ARGS + "*"]
    h.on("apt-get", SPACE_ARGS + "*postgresql-16*", SIM + PG_SIM)
    h.on("apt-get", SPACE_ARGS + "*", SIM)
    h.cases["apt-cache"] = [("show *", SHOW, 0, "", None)]
    h.fetches()
    (h.downloaded / LIBC).write_bytes(LIBC_DEB)
    (h.downloaded / PG).write_bytes(PG_DEB)
    return h


# --- the bulk ------------------------------------------------------------------


def test_the_bulk_installs_from_the_dry_runs_downloads(host):
    out = host.run()
    assert out["verdict"]["ok"] is True
    a = out["archives"]
    assert (a["dir"], a["reused"], a["fetched"]) == (str(host.archives), 2, 0)
    assert (a["not_reused"], a["why"]) == ([], None)
    # In the security lane, which has no file of its own otherwise.
    assert LIBC in host.seen()
    assert f'Dir::Cache::archives "{host.archives}/";' in host.seen()
    # The dry run's own copies stay: the bulk may run again.
    assert (host.downloaded / LIBC).exists()


def test_it_fetches_the_rest_before_it_holds_anything(host):
    (host.downloaded / PG).unlink()
    host.fetches(does=f'printf x > "{host.archives}/{PG}"; ')
    out = host.run()
    assert (out["archives"]["reused"], out["archives"]["fetched"]) == (1, 1)
    calls = _changed(host)
    order = [
        next(i for i, c in enumerate(calls) if c.startswith(p))
        for p in (
            "apt-get update",
            "unattended-upgrade --download-only",
            "apt-mark hold",
            "unattended-upgrade -v",
        )
    ]
    assert order == sorted(order), calls


@pytest.mark.parametrize(
    "damage",
    [LIBC_DEB[:-1] + b"X", LIBC_DEB[:5], LIBC_DEB + b"junk"],
    ids=["same size", "cut short", "too long"],
)
def test_a_download_whose_hash_isnt_the_indexs_is_never_reused(host, damage):
    (host.downloaded / LIBC).write_bytes(damage)
    out = host.run()
    assert out["archives"]["reused"] == 1
    assert out["archives"]["not_reused"] == [LIBC]
    assert LIBC not in host.seen()
    assert not (host.archives / ".taking").exists()


def test_a_download_the_refreshed_index_doesnt_list_stays_out(host):
    # Superseded since the dry run: the index offers another version.
    old = "libc6_2.39-0ubuntu8.5_arm64.deb"
    (host.downloaded / LIBC).rename(host.downloaded / old)
    out = host.run()
    assert out["archives"]["reused"] == 1
    assert old not in host.seen()


def test_the_version_the_security_lane_takes_is_reused_behind_a_newer_one(host):
    # apt's candidate is -updates' newer build; the dry run took -security's.
    newer = SIM.replace("(2.39-0ubuntu8.6", "(2.39-0ubuntu8.7")
    host.cases["apt-get"] = [
        r for r in host.cases["apt-get"] if not r[0].startswith(SPACE_ARGS)
    ]
    host.on("apt-get", SPACE_ARGS + "*", newer)
    host.cases["apt-cache"] = [
        ("show *", _stanza("libc6", "2.39-0ubuntu8.7", 9, "0" * 64) + SHOW, 0, "", None)
    ]
    out = host.run()
    assert out["archives"]["reused"] == 2
    assert LIBC in host.seen()


def test_a_deb_that_wont_download_fails_the_bulk_with_nothing_held(host):
    # unattended-upgrade --download-only exits 0 all the same (2.9.1).
    (host.downloaded / LIBC).unlink()
    host.fetches(PROGRESS_404)
    out = host.run(rc=1)
    why = " ".join(out["verdict"]["why"])
    assert "libc6 (404 Not Found [IP: 91.189.91.82 80]) didn't download" in why
    assert "nothing was held or upgraded" in why
    calls = _changed(host)
    assert not any(c.startswith(("apt-mark", "unattended-upgrade -v")) for c in calls)
    # Not recorded as a step, so it can run again.
    assert not (host.run_dir / "steps").exists()
    host.fetches()
    assert host.run()["verdict"]["ok"] is True


def test_a_bulk_run_again_starts_the_security_lanes_file_afresh(host):
    # A first try may have written a phased blacklist this one doesn't need.
    host.run_dir.mkdir(mode=0o700)
    (host.run_dir / "lane.conf").write_text(
        'Unattended-Upgrade::Package-Blacklist {\n  "^libc6$";\n};\n'
    )
    host.run()
    assert host.record("lane.conf") == f'Dir::Cache::archives "{host.archives}/";\n'


def test_a_fetch_that_fails_without_naming_a_deb_fails_the_bulk_too(host):
    host.fetches("Lock could not be acquired\n", rc=1)
    out = host.run(rc=1)
    assert "--download-only exited 1" in " ".join(out["verdict"]["why"])
    assert host.holds() == []


@pytest.mark.parametrize(
    "log",
    [
        "GetArchives() failed: E:Internal Error\nfetch.run() result: 0\n",
        "fetch.run() result: E:Unable to lock the download directory\n",
        "",
    ],
    ids=["get-archives", "fetch-run", "nothing-logged"],
)
def test_a_fetch_that_didnt_run_fails_the_bulk_though_it_exits_0(host, log):
    # unattended-upgrade logs what either call raises, then exits 0 (2.9.1).
    host.fetches(log)
    out = host.run(rc=1)
    why = " ".join(out["verdict"]["why"])
    assert "didn't log a completed fetch" in why
    assert "Nothing was held or upgraded" in why
    assert host.holds() == []


def test_an_earlier_runs_leftovers_are_emptied_first(host):
    (host.archives / "partial").mkdir(parents=True)
    (host.archives / "stale_1.0_all.deb").write_text("x")
    (host.archives / "partial" / "half_1.0_all.deb").write_text("x")
    host.run()
    assert "stale_1.0_all.deb" not in host.seen()
    assert list((host.archives / "partial").iterdir()) == []


def test_a_hash_list_that_cant_be_read_reuses_nothing_and_says_so(host):
    # The gate's reading answers, the archives' doesn't.
    host.cases["apt-cache"] = [
        (
            "show *=*",
            SHOW,
            0,
            "",
            None,
        ),
        ("show *", "", 100, "E: no cache\n", None),
    ]
    out = host.run()
    assert out["verdict"]["ok"] is True
    assert out["archives"]["reused"] == 0
    assert "E: no cache" in out["archives"]["why"]


# --- a host whose apt takes another directory ------------------------------------


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (("A='/srv/debs/'\n", 0), "sets Dir::Cache::archives ('/srv/debs/')"),
        (("", 100), "apt-config couldn't say"),
    ],
)
def test_a_host_that_overrides_the_directory_runs_as_before(host, answer, why):
    host.answers(*answer)
    out = host.run()
    assert out["verdict"]["ok"] is True
    assert out["archives"]["dir"] is None
    assert why in out["archives"]["why"]
    assert not host.archives.exists()
    assert not any(
        "--download-only" in a for _, a, _ in host.calls("unattended-upgrade")
    )
    assert not (host.run_dir / "lane.conf").exists()


# --- the held steps ----------------------------------------------------------------


def test_a_held_step_installs_from_them_and_the_last_one_empties_them(host):
    host.run()
    assert PG in host.debs()
    host.log.write_text("")
    out = host.run(step="postgres")
    assert out["verdict"]["ok"] is True
    assert PG in host.seen()
    assert f'Dir::Cache::archives "{host.archives}/";' in host.seen()
    # Fetched before the holds: a held step downloads nothing of its own.
    assert not any(
        "--download-only" in a for _, a, _ in host.calls("unattended-upgrade")
    )
    # redis-server is still held, so what's there for it stays.
    assert PG in host.debs()
    assert host.run(step="redis")["verdict"]["ok"] is True
    assert host.debs() == []


def test_a_bulk_that_holds_nothing_empties_them(host):
    host.cases["apt-get"] = [
        r
        if r[0]
        != "-s -o Dir::Log::Planner=/dev/null -o APT::Get::Always-Include-Phased-Updates=true dist-upgrade"
        else (r[0], SIM, 0, "", None)
        for r in host.cases["apt-get"]
    ]
    host.run()
    assert host.holds() == []
    assert LIBC in host.seen()
    assert host.debs() == []


def test_a_failed_bulk_leaves_them(host):
    host.uu(
        "Exception: Failed to fetch http://mirror.test/ubuntu/pool/libc6_2.39_arm64.deb 404  Not Found [IP: 91.189.91.83 80]\n",
        rc=1,
    )
    host.fetches()
    out = host.run(rc=1)
    why = " ".join(out["verdict"]["why"])
    assert "It couldn't download libc6 (404 Not Found [IP: 91.189.91.83 80])" in why
    assert LIBC in host.debs()


def test_a_held_step_remakes_a_directory_that_went(host):
    host.run()
    for p in host.archives.glob("*.deb"):
        p.unlink()
    (host.archives / "partial").rmdir()
    # Without partial/, every download fails (noble, 2026-10-01).
    host.uu(
        "Packages that will be upgraded: postgresql-16\nAll upgrades installed\n",
        before=f'[ -d "{host.archives}/partial" ] || exit 9; ',
    )
    assert host.run(step="postgres")["verdict"]["ok"] is True


# --- the space gate -----------------------------------------------------------------


def test_the_bulks_download_counts_its_held_steps(host):
    space = host.run()["gate"]["space"]
    assert space["download_kib"] == (len(LIBC_DEB) + len(PG_DEB) + 1023) // 1024
    asked = [a for _, a, _ in host.calls("apt-get") if a.startswith(SPACE_ARGS)]
    assert any("libc6" in a and "postgresql-16" in a for a in asked)


def test_a_held_step_whose_debs_are_there_downloads_nothing(host):
    host.run()
    assert host.run(step="postgres")["gate"]["space"]["download_kib"] == 0


def test_the_figures_without_a_directory_are_the_steps_own(host):
    host.answers("", 100)
    host.cases["apt-cache"] = [("show *", SPACE_SHOW, 0, "", None)]
    space = host.run()["gate"]["space"]
    assert space["download_kib"] == (2797364 + 1023) // 1024


# --- the address that refused -------------------------------------------------------

ERR = "404 Not Found [IP: 127.0.0.1 80]"


@pytest.mark.parametrize(
    ("log", "said"),
    [
        (PROGRESS_404, "libc6 (404 Not Found [IP: 91.189.91.82 80])"),
        (
            "An error occurred: 404  Not Found [IP: 127.0.0.1 80]\n"
            "An error occurred: 404  Not Found [IP: 127.0.0.1 80]\n"
            "The URI http://mirror.test/ubuntu/pool/demo-c_2.0_all.deb failed to download, aborting\n"
            "The URI http://mirror.test/ubuntu/pool/demo-c_2.0_all.deb failed to download, aborting\n",
            f"demo-c ({ERR})",
        ),
        (
            "Exception: Failed to fetch http://mirror.test/ubuntu/pool/demo-b_2.0_all.deb 404  Not Found [IP: 127.0.0.1 80]\n",
            f"demo-b ({ERR})",
        ),
        (
            "Checking: demo-a ([<Origin component:'main'>])\nAll upgrades installed\n"
            "dpkg: Err on the side of caution\n",
            "",
        ),
        ("", ""),
    ],
    ids=["progress", "before installing", "between steps", "none", "empty"],
)
def test_a_logs_failed_downloads_are_named_with_their_address(
    tmp_path, host, log, said
):
    f = tmp_path / "uu.log"
    f.write_text(log)
    script = (
        f'. "{LIB}"; probe_init "{tmp_path}"; trap \'rm -rf "$P_TMP"\' EXIT; '
        f'fetch_failures v "$(cat "{f}")"; o=""; jadds o v "$v"; printf \'{{%s}}\\n\' "$o"'
    )
    assert host.execute(["bash", "-c", script])["v"] == said
    assert json.loads(host.result.stdout)
