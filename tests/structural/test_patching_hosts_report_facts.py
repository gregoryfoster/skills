"""patching-hosts: the probe's facts for the daily report (#486).

`probe.sh --report-facts FILE` writes, once the reading is done, the facts
the daily report sends, one `KEY=VALUE` per line. `report.sh` builds its
allowlisted object from those lines alone, and never parses the probe's
JSON, which carries cmdlines, apt URIs and findings.

What this file pins:

- each pending package is one `pkg=<name> <version> <class>` line, its
  version off the same `Inst` line and its class `inst_class`'s: the repo's
  Origin (#695), never apt's Label;
- a set the simulation didn't read has no `sim=1` and no `pkg=` line, so the
  report reads it as unread, never as nothing pending;
- `maps=1` and a `map=<unit> <package>...` line per unit, the unit and its
  packages alone: never a PID or a path;
- the profile's markers, typed (`b`, `n`, `s`), and image.conf's five labels,
  `source` and `ref_name` among them;
- the probe block's facts, the skill's commit, the lists' refresh, the
  reboot and PID 1's deleted maps;
- the file's last line is `end=1`; it's refused with `--post-boot`, and a
  value that reads as an option is refused, as `--refresh-into`'s is.
"""

import json

import pytest

from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_class_key import (
    DOCKER_INST,
    ONDREJ_INST,
    POLICY,
    UBUNTU_INST,
)
from tests.structural.test_patching_hosts_probe import Host
from tests.structural.test_patching_hosts_probe_components import SIMULATION
from tests.structural.test_patching_hosts_probe_environment import OCI, _exe_dev


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


@pytest.fixture
def host(tmp_path) -> Host:
    return Host(tmp_path).knob("class production\nposture automatic\n")


def _facts(host: Host, *args: str) -> list[str]:
    path = host.tmp / "facts"
    host.run("--report-facts", str(path), *args)
    lines = path.read_text().splitlines()
    assert lines[-1] == "end=1", lines
    return lines


def _values(lines: list[str], key: str) -> list[str]:
    return [line.split("=", 1)[1] for line in lines if line.split("=", 1)[0] == key]


def test_each_pending_package_is_its_name_candidate_and_origin_class(host):
    sim = "\n".join((ONDREJ_INST, DOCKER_INST, UBUNTU_INST)) + "\n"
    host.on("apt-get", "-s *dist-upgrade", f"NOTE: This is only a simulation!\n{sim}")
    host.on("apt-cache", "*policy", POLICY)
    lines = _facts(host)
    assert _values(lines, "sim") == ["1"]
    assert _values(lines, "pkg") == [
        "libgd3 2.3.3-13+ubuntu24.04.1+deb.sury.org+1 third-party:LP-PPA-ondrej-php",
        "containerd.io 2.4.2-4~ubuntu.24.04~noble third-party:Docker",
        "libc6 2.39-0ubuntu8.4 security",
    ]


def test_an_inst_line_with_no_installed_version_reads_its_candidate(host):
    # A new package the upgrade pulls in has no "[<old>]".
    host.on(
        "apt-get",
        "-s *dist-upgrade",
        "Inst linux-image-6.8.0-90 (6.8.0-90.91 Ubuntu:24.04/noble-security [arm64])\n",
    )
    host.on("apt-cache", "*policy", POLICY)
    assert _values(_facts(host), "pkg") == ["linux-image-6.8.0-90 6.8.0-90.91 security"]


def test_a_set_the_simulation_couldnt_read_has_no_sim_and_no_package(host):
    host.on("apt-get", "-s *dist-upgrade", rc=100, stderr="E: broken")
    lines = _facts(host)
    assert _values(lines, "sim") == []
    assert _values(lines, "pkg") == []
    # So maps is unread too, never an empty set.
    assert _values(lines, "maps") == []


def test_nothing_pending_is_a_read_set_with_no_package(host):
    host.on("apt-get", "-s *dist-upgrade", "NOTE: This is only a simulation!\n")
    lines = _facts(host)
    assert _values(lines, "sim") == ["1"]
    assert _values(lines, "pkg") == []
    assert _values(lines, "maps") == ["1"]
    assert _values(lines, "map") == []


def test_a_unit_mapping_a_pending_library_is_its_name_and_packages(host):
    host.on("apt-get", "-s *dist-upgrade", SIMULATION)
    host.on(
        "dpkg-query",
        "*-L libc6",
        "/usr/lib/x86_64-linux-gnu\n/usr/lib/x86_64-linux-gnu/libc.so.6\n",
    )
    host.on(
        "dpkg-query", "*-L libxml2", "/usr/lib/x86_64-linux-gnu/libxml2.so.2.9.14\n"
    )
    host.write(
        "proc/555/maps",
        "7f00-7f01 r-xp 0 fd:01 1 /usr/lib/x86_64-linux-gnu/libc.so.6\n"
        "7f02-7f03 r-xp 0 fd:01 2 /usr/lib/x86_64-linux-gnu/libxml2.so.2.9.14\n",
    )
    host.write("proc/555/cgroup", "0::/system.slice/postgresql@16-main.service\n")
    lines = _facts(host)
    assert _values(lines, "maps") == ["1"]
    assert _values(lines, "map") == ["postgresql@16-main.service libc6 libxml2"]
    # No PID, and no path, anywhere in the file. skill_commit is the
    # checkout's HEAD, a hash that can hold "555" by chance (0729982d's did).
    text = "\n".join(ln for ln in lines if not ln.startswith("skill_commit="))
    assert "555" not in text
    assert "/usr/lib" not in text


def test_the_probe_block_skill_lists_and_reboot_are_facts(host):
    host.write("run/reboot-required", "*** System restart required ***\n")
    path = host.tmp / "facts"
    out = host.run("--report-facts", str(path))
    lines = path.read_text().splitlines()
    assert _values(lines, "version") == ["1"]
    # The JSON's own probe block, as the rig's sudo stub reads it.
    assert _values(lines, "privilege") == [out["probe"]["privilege"]]
    assert _values(lines, "live") == ["1"]
    assert _values(lines, "lists_refreshed") == ["0"]
    assert _values(lines, "reboot_required") == ["1"]
    # Outside a checkout, the skill's commit is unread: an empty value.
    assert len(_values(lines, "skill_commit")) == 1
    assert len(_values(lines, "skill_dirty")) == 1


def test_a_refresh_is_a_fact(host):
    lines = _facts(host, *host.refreshed())
    assert _values(lines, "lists_refreshed") == ["1"]


def test_an_exe_dev_host_writes_its_markers_typed_and_its_five_labels(host):
    oci = json.loads(json.dumps(OCI))
    oci["config"]["Labels"]["org.opencontainers.image.ref.name"] = "main"
    _exe_dev(host).write("exe.dev/etc/image.conf", json.dumps(oci))
    host.write("proc/sys/kernel/osrelease", "6.12.41\n")
    lines = _facts(host)
    assert _values(lines, "profile") == ["exe-dev-exeuntu"]
    markers = dict(v.split(" ", 1) for v in _values(lines, "marker"))
    assert markers["exe_init_cmdline"] == "b 1"
    assert markers["kernel"] == "s 6.12.41"
    assert markers["linux_image_packages"].startswith("n")
    assert len(markers) == 8
    assert _values(lines, "image_conf") == ["1"]
    labels = dict(v.split(" ", 1) for v in _values(lines, "image"))
    assert labels == {
        "created": oci["config"]["Labels"]["org.opencontainers.image.created"],
        "revision": oci["config"]["Labels"]["org.opencontainers.image.revision"],
        "version": oci["config"]["Labels"]["org.opencontainers.image.version"],
        "source": "https://github.com/boldsoftware/exe",
        "ref_name": "main",
    }


def test_a_host_no_profile_matches_reads_no_image_conf(host):
    lines = _facts(host)
    assert _values(lines, "image_conf") == ["0"]
    assert _values(lines, "profile") == [""]


def test_the_facts_are_refused_with_post_boot(host):
    r = host.run("--post-boot", "--report-facts", str(host.tmp / "f"), rc=2)
    assert "--report-facts" in r.stderr
    assert not (host.tmp / "f").exists()


def test_a_facts_file_that_reads_as_an_option_is_refused(host):
    r = host.run("--report-facts", "--no-language", rc=2)
    assert "--report-facts takes a file" in r.stderr
