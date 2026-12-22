"""patching-hosts: the previous boot's journal, when the machine ID changed (#822).

`journalctl -b -1` reads only the directory named for the current
`/etc/machine-id`. A host whose ID was reset during its last life (cloud-init
does it on a fresh box) boots into a new, empty directory, so the shutdown's
record sits in the old one and `--post-boot` said it couldn't be read. Two
things pinned here:

- the chain records the journal journald has open, from its open files: at the
  shutdown `/etc/machine-id` can already hold the new ID, while journald still
  writes under the old one (measured on systemd 255);
- `--post-boot` reads that directory, where it ends just before this boot; else
  `-b -1` as before; else the newest other directory that ends just before this
  boot, whose missing `Journal stopped` is no failure, since nothing says the
  directory was this host's own (a clone carries its source's).
"""

import os

import pytest

from tests.structural import test_patching_hosts_probe as _probe
from tests.structural import test_patching_hosts_reboot as _reboot
from tests.structural.patching_hosts_rig import dispatcher


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


host = _probe.host

NOW, OLD, OTHER = "a" * 32, "b" * 32, "c" * 32
RUN = "var/backups/patching-hosts-20261006T164500Z"
NO_ENTRY = "No journal boot entry found from the specified boot offset (-1).\n"
STOPPED = "Shutting down.\nJournal stopped\n"
CURRENT_TAIL = "-b -1 -n 20 -q --no-pager -o cat"


@pytest.fixture
def changed(host):
    """A host that booted into directory NOW, and has no previous boot there."""
    host.write("etc/machine-id", NOW + "\n")
    host.write(f"var/log/journal/{NOW}/system.journal", "x")
    host.on("journalctl", "-b -1 *", "", rc=1, stderr=NO_ENTRY)
    host.boot = int((host.root / "proc/stat").read_text().split("btime ")[1].split()[0])
    return host


def _old(host, name: str, ends: int, tail: str = STOPPED) -> None:
    host.write(f"var/log/journal/{name}/system.journal", "x")
    d = f"-D {host.root}/var/log/journal/{name}"
    host.on("journalctl", f"{d} -n 1 *", f"{ends}.123456 web-1 systemd[1]: x\n")
    host.on("journalctl", f"{d} -b 0 *", tail)


def _chain_log(host, name: str) -> None:
    host.write(
        f"{RUN}/reboot-chain.log",
        "2026-10-06T16:46:01Z start\n"
        f"2026-10-06T16:46:48Z journald's open journal: /var/log/journal/{name}\n",
    )


def _checks(host) -> dict:
    return {c["check"]: c for c in host.run("--post-boot")["post_boot"]}


# --- after the boot ---------------------------------------------------------------


def test_the_directory_the_chain_recorded_is_read(changed):
    _old(changed, OLD, changed.boot - 20)
    _chain_log(changed, OLD)
    checks = _checks(changed)
    c = checks["shutdown:journal-stopped"]
    assert c["ok"] is True
    assert OLD in c["evidence"] and "chain" in c["evidence"]
    assert checks["shutdown:pid1-lines"]["ok"] is True
    assert OLD in checks["shutdown:pid1-lines"]["evidence"]


def test_the_chains_directory_with_no_stop_is_a_failure(changed):
    _old(changed, OLD, changed.boot - 20, "kernel: x\n")
    _chain_log(changed, OLD)
    assert _checks(changed)["shutdown:journal-stopped"]["ok"] is False


def test_the_chains_directory_outranks_a_previous_boot_under_the_new_id(host):
    # The new ID's directory can hold an older boot of its own.
    host.write("etc/machine-id", NOW + "\n")
    host.write(f"var/log/journal/{NOW}/system.journal", "x")
    host.on("journalctl", CURRENT_TAIL, "kernel: older\n")
    host.boot = int((host.root / "proc/stat").read_text().split("btime ")[1].split()[0])
    _old(host, OLD, host.boot - 20)
    _chain_log(host, OLD)
    assert _checks(host)["shutdown:journal-stopped"]["ok"] is True


def test_with_no_chain_the_directory_that_ends_at_this_boot_is_read(changed):
    _old(changed, OTHER, changed.boot - 90000)
    _old(changed, OLD, changed.boot - 20)
    c = _checks(changed)["shutdown:journal-stopped"]
    assert c["ok"] is True
    assert OLD in c["evidence"] and "machine ID" in c["evidence"]


def test_a_directory_nothing_ties_to_this_host_fails_nothing(changed):
    # A clone carries its source's journal, cut off where the disk was copied.
    _old(changed, OLD, changed.boot - 20, "kernel: x\n")
    out = changed.run("--post-boot")
    c = {c["check"]: c for c in out["post_boot"]}["shutdown:journal-stopped"]
    assert c["ok"] is None
    assert OLD in c["evidence"]
    assert not [f for f in out["findings"] if "journal-stopped" in f["id"]]


@pytest.mark.parametrize("chained", [True, False], ids=["chain", "no-chain"])
@pytest.mark.parametrize("ends", [-3700, 120], ids=["long-before", "after"])
def test_a_directory_that_doesnt_end_at_this_boot_isnt_the_previous_boot(
    changed, chained, ends
):
    _old(changed, OLD, changed.boot + ends)
    if chained:
        _chain_log(changed, OLD)
    checks = _checks(changed)
    c = checks["shutdown:journal-stopped"]
    assert c["ok"] is None
    assert "No journal boot entry" in c["evidence"]
    assert "ends within an hour" in c["evidence"]
    assert checks["shutdown:pid1-lines"]["ok"] is None


def test_a_name_that_is_no_machine_id_is_never_read(changed):
    _old(changed, "remote", changed.boot - 20)
    _chain_log(changed, "../../../etc")
    assert _checks(changed)["shutdown:journal-stopped"]["ok"] is None
    assert not [a for _, a, _ in changed.calls() if "remote" in a or "/etc -" in a]


def test_an_unchanged_machine_id_reads_as_before(host):
    host.write("etc/machine-id", NOW + "\n")
    host.write(f"var/log/journal/{NOW}/system.journal", "x")
    _chain_log(host, NOW)
    host.on("journalctl", CURRENT_TAIL, STOPPED)
    c = _checks(host)["shutdown:journal-stopped"]
    assert c["ok"] is True
    assert "persistent journal's previous boot" in c["evidence"]
    assert not [a for n, a, _ in host.calls() if n == "journalctl" and "-D" in a]


# --- the chain ----------------------------------------------------------------------


@pytest.fixture
def chain(tmp_path):
    return _reboot._ready(_reboot.Host(tmp_path))


def _fire(chain, *targets: str) -> str:
    """Run the chain with journald's open files as TARGETS."""
    chain.on("systemctl", "show -p MainPID --value systemd-journald.service", "77\n")
    chain.reboot()
    fd = chain.tmp / "proc/77/fd"
    fd.mkdir(parents=True)
    for i, t in enumerate(targets):
        os.symlink(t, fd / str(i))
    script = chain.run_dir / "reboot-chain.sh"
    text = script.read_text()
    assert text.count("PROC=/proc\n") == 1
    script.write_text(text.replace("PROC=/proc\n", f"PROC='{chain.tmp}/proc'\n"))
    r = chain.fire(_reboot._journals(chain))
    assert r.returncode == 0, r.stderr
    return chain.record("reboot-chain.log")


def test_the_chain_records_the_journal_journald_has_open(chain):
    log = _fire(
        chain,
        "/dev/null",
        f"/var/log/journal/{OLD}/user-1000.journal",
        f"/var/log/journal/{OLD}/system.journal",
    )
    assert f"journald's open journal: /var/log/journal/{OLD}\n" in log
    seq = chain.sequence()
    assert seq.index("journalctl --sync") < len(seq) - 1
    assert seq[-1] == "systemctl reboot"


def test_a_chain_that_cant_read_it_says_so_and_still_reboots(chain):
    log = _fire(chain, "/dev/null")
    assert "journald's open journal couldn't be read" in log
    assert chain.sequence()[-1] == "systemctl reboot"
