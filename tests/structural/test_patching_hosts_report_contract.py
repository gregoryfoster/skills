"""patching-hosts' daily report: the contract asset and its fixture reports (#486).

The skill can't import the inventory service's model, so it ships the
contract as `assets/report/contract.schema.json` (JSON Schema 2020-12),
copied from the service's table on #486 (issuecomment-7314948327,
-7315482995 and -7326789228), and fixture reports beside it:

- `fixtures/*.json` are report.sh's own output on fixture hosts, which must
  pass: a minimal host (its probe failed, nothing else installed), a full
  one, and one whose candidates a class pattern nulls. Each regenerates here
  byte for byte, with read_at pinned by --print --read-at;
- `fixtures/*.invalid.json` are mutations of the full one, one per refusal
  class, which must fail: the service's gate globs both through its vendored
  checkout, and checks each direction (its agent, 2026-12-01T14:48:02Z).

What JSON Schema can't say is checked here too: a strict parse (no NaN or
infinity), an integer that's never a float (1.0), and the 262,144-byte body.

Run with PATCHING_HOSTS_REGEN_FIXTURES=1 to rewrite the fixtures after a
change that moves them; review the diff before committing it.
"""

import json
import os
from pathlib import Path

import jsonschema
import pytest

from tests.structural.patching_hosts_report_rig import FIXTURES, SCHEMA, ReportHost
from tests.structural.patching_hosts_rig import dispatcher
from tests.structural.test_patching_hosts_class_key import (
    ONDREJ_INST,
    POLICY,
    UBUNTU_INST,
)
from tests.structural.test_patching_hosts_probe_environment import OCI, _exe_dev
from tests.structural.test_patching_hosts_report_lib import (
    ALL_POLICY,
    NGINX_POLICY,
    STATUS,
)

REGEN = os.environ.get("PATCHING_HOSTS_REGEN_FIXTURES") == "1"
MAX_BODY = 262144
COMMIT = "5e1f" * 10
DF = (
    "Filesystem       1B-blocks        Used   Available Use% Mounted on\n"
    "/dev/vda    41918889984 20959444992 20942667776  50% /\n"
)
SENSOR = '{"held_since": 1764490500.75, "alert_at": 85, "clear_at": 80, "v": 5}'


@pytest.fixture(scope="module", autouse=True)
def _dispatcher(tmp_path_factory):
    with dispatcher(tmp_path_factory):
        yield


# --- the schema, with the contract's integers --------------------------------------


def _int(checker, value):
    # The contract's int: never a bool, never a float such as 1.0.
    return isinstance(value, int) and not isinstance(value, bool)


VALIDATOR = jsonschema.validators.extend(
    jsonschema.Draft202012Validator,
    type_checker=jsonschema.Draft202012Validator.TYPE_CHECKER.redefine("integer", _int),
)


def _no_constant(name):
    raise ValueError(f"{name} isn't JSON the contract takes")


def violations(text: str) -> list[str]:
    """Every reason the service would refuse TEXT, or none."""
    if len(text.encode()) > MAX_BODY:
        return [f"over {MAX_BODY} bytes"]
    try:
        doc = json.loads(text, parse_constant=_no_constant)
    except ValueError as e:
        return [str(e)]
    schema = json.loads(SCHEMA.read_text())
    return [
        f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message}"
        for e in VALIDATOR(schema).iter_errors(doc)
    ]


def test_the_schema_is_valid_json_schema():
    jsonschema.Draft202012Validator.check_schema(json.loads(SCHEMA.read_text()))


# --- the fixture hosts --------------------------------------------------------------


def minimal_host(tmp: Path) -> ReportHost:
    """Its probe failed (no running system), and nothing else is there."""
    h = ReportHost(tmp, live=False)
    h.on("df", "-B1 /", rc=1)
    return h


def full_host(tmp: Path) -> ReportHost:
    """An exe.dev host with every field read."""
    h = ReportHost(tmp, commit=COMMIT)
    oci = json.loads(json.dumps(OCI))
    oci["config"]["Labels"]["org.opencontainers.image.ref.name"] = "main"
    _exe_dev(h).write("exe.dev/etc/image.conf", json.dumps(oci))
    h.write("proc/sys/kernel/osrelease", "6.12.41\n")
    h.write("run/reboot-required", "*** System restart required ***\n")
    h.write(
        "proc/1/maps",
        "7f00-7f01 r-xp 0 fd:01 1 /usr/lib/systemd/libsystemd-shared.so (deleted)\n",
    )
    h.on(
        "apt-get",
        "-s *dist-upgrade",
        "\n".join(
            (
                UBUNTU_INST,
                ONDREJ_INST,
                "Inst curl [8.5.0-2ubuntu10.5] (8.5.0-2ubuntu10.6 Ubuntu:24.04/noble-updates [arm64])",
            )
        )
        + "\n",
    )
    h.on("apt-cache", "*policy", POLICY + ALL_POLICY.split("\n", 1)[1])
    h.on("apt-cache", "*policy nginx", NGINX_POLICY)
    h.on("dpkg-query", "*-L libc6", "/usr/lib/aarch64-linux-gnu/libc.so.6\n")
    # The format reaches dpkg-query with its escapes as written: \\t, not a tab.
    h.on(
        "dpkg-query",
        "*-W -f ${db:Status-Abbrev}\\t${Version}\\n nginx",
        "ii \t1.24.0-2ubuntu7.5\n",
    )
    h.write(
        "proc/555/maps",
        "7f00-7f01 r-xp 0 fd:01 1 /usr/lib/aarch64-linux-gnu/libc.so.6\n",
    )
    h.write("proc/555/cgroup", "0::/system.slice/nginx.service\n")
    h.present("tailscale")
    h.on("tailscale", "status --json --peers=false", json.dumps(STATUS, indent=2))
    h.on("systemctl", "is-enabled tailscaled", "enabled\n")
    h.on("systemctl", "is-active tailscaled", "active\n")
    h.write("usr/local/lib/cannobserv/disk-gc/VERSION", "5\n")
    h.write("var/lib/cannobserv-disk-gc/sensor.json", SENSOR)
    h.on("df", "-B1 /", DF)
    return h


def nulled_host(tmp: Path) -> ReportHost:
    """A Label the class pattern refuses nulls candidates; Tailscale is
    installed with its daemon stopped; the GC holds nothing."""
    h = ReportHost(tmp)
    h.on("apt-get", "-s *dist-upgrade", ONDREJ_INST + "\n" + UBUNTU_INST + "\n")
    h.present("tailscale")
    h.on("tailscale", "status*", rc=1, stderr="failed to connect to local tailscaled")
    h.on("systemctl", "is-enabled tailscaled", "disabled\n", rc=1)
    h.on("systemctl", "is-active tailscaled", "inactive\n", rc=3)
    h.write("usr/local/lib/cannobserv/disk-gc/VERSION", "5\n")
    h.write(
        "var/lib/cannobserv-disk-gc/sensor.json",
        '{"held_since": null, "alert_at": 85, "clear_at": 80, "v": 5}',
    )
    h.on("df", "-B1 /", DF)
    return h


HOSTS = {"minimal": minimal_host, "full": full_host, "nulled": nulled_host}


def _generated(tmp: Path, name: str) -> str:
    h = HOSTS[name](tmp)
    out = h.report().stdout
    if os.geteuid() == 0:
        # As root the probe reads as root, not through the rig's sudo.
        out = out.replace('"privilege": "root"', '"privilege": "sudo"')
    return out


@pytest.mark.parametrize("name", sorted(HOSTS))
def test_each_fixture_is_report_sh_s_own_output(tmp_path, name):
    path = FIXTURES / f"{name}.json"
    out = _generated(tmp_path, name)
    if REGEN:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(out)
    assert path.read_text() == out, (
        f"{path.name} isn't what report.sh prints now: rerun with "
        "PATCHING_HOSTS_REGEN_FIXTURES=1 and review the diff"
    )


@pytest.mark.parametrize("name", sorted(HOSTS))
def test_each_fixture_passes_the_contract(name):
    assert violations((FIXTURES / f"{name}.json").read_text()) == []


def test_the_full_fixture_reads_every_field():
    doc = json.loads((FIXTURES / "full.json").read_text())
    assert doc["image_conf"]["ref_name"] == "main"
    assert doc["tailscale"]["dns_name"] == "web-1.tail0000.ts.net"
    assert doc["probe"]["probe"]["skill"] == {"commit": COMMIT, "dirty": None}
    pending = doc["probe"]["pending"]
    assert pending["reboot_required"] is True
    assert pending["lists_refreshed"] is True
    assert {c["class"] for c in pending["candidates"]} == {
        "security",
        "updates",
        "third-party:LP-PPA-ondrej-php",
    }
    assert pending["maps"] == [{"unit": "nginx.service", "packages": ["libc6"]}]
    assert doc["disk_gc"] == {
        "version": "5",
        "held_since": "2025-11-30T08:15:00+00:00",
        "alert_at": 85,
        "clear_at": 80,
    }
    assert doc["runtimes"]["nginx"] == {
        "version": "1.24.0-2ubuntu7.5",
        "origin": "Ubuntu",
    }
    assert doc["disk"] == {"size_bytes": 41918889984, "used_bytes": 20959444992}


def test_the_nulled_fixture_nulls_what_it_must():
    doc = json.loads((FIXTURES / "nulled.json").read_text())
    assert doc["probe"]["pending"]["candidates"] is None
    assert doc["probe"]["pending"]["packages"]["third_party"] == ["libgd3"]
    assert doc["tailscale"]["tailscaled_active"] == "inactive"
    assert doc["tailscale"]["version"] is None
    assert doc["disk_gc"]["held_since"] is None


def test_the_minimal_fixture_is_its_required_keys_mostly_null():
    doc = json.loads((FIXTURES / "minimal.json").read_text())
    assert doc["probe"] is None and doc["tailscale"] is None and doc["disk_gc"] is None
    assert doc["runtimes"] == {
        "php": None,
        "nginx": None,
        "openssl": None,
        "node": None,
    }


# --- the invalid fixtures ------------------------------------------------------------


def _set(doc: dict, path: str, value):
    *parents, last = path.split(".")
    for p in parents:
        doc = doc[int(p)] if isinstance(doc, list) else doc[p]
    if isinstance(doc, list):
        doc[int(last)] = value
    else:
        doc[last] = value


def _del(doc: dict, path: str):
    *parents, last = path.split(".")
    for p in parents:
        doc = doc[p]
    del doc[last]


def _mutate(fn):
    def run(full: dict) -> str:
        doc = json.loads(json.dumps(full))
        out = fn(doc)
        return out if isinstance(out, str) else json.dumps(doc)

    return run


MUTATIONS = {
    "unknown-key": _mutate(lambda d: _set(d, "extra", 1)),
    "unknown-key-in-pending": _mutate(lambda d: _set(d, "probe.pending.by_class", {})),
    "string-257": _mutate(lambda d: _set(d, "hostname", "h" * 257)),
    "string-nul": _mutate(lambda d: _set(d, "hostname", "web\u00001")),
    "schema-2": _mutate(lambda d: _set(d, "schema", 2)),
    "nan": _mutate(
        lambda d: json.dumps(d).replace(
            '"pid1_deleted_maps": 1', '"pid1_deleted_maps": NaN'
        )
    ),
    "int-as-float": _mutate(lambda d: _set(d, "disk_gc.alert_at", 85.0)),
    "read-at-no-offset": _mutate(lambda d: _set(d, "read_at", "2026-12-01T12:00:00")),
    "runtime-version": _mutate(lambda d: _set(d, "runtimes.nginx.version", "v1.24")),
    "runtime-origin": _mutate(
        lambda d: _set(d, "runtimes.nginx.origin", "http://archive.ubuntu.com")
    ),
    "candidate-version": _mutate(
        lambda d: _set(d, "probe.pending.candidates.0.version", "latest")
    ),
    "candidate-class": _mutate(
        lambda d: _set(
            d,
            "probe.pending.candidates.0.class",
            "third-party:PPA_for_PHP_(deprecated)",
        )
    ),
    "candidates-2049": _mutate(
        lambda d: _set(
            d,
            "probe.pending.candidates",
            [
                {"name": f"p{i}", "version": "1.0", "class": "security"}
                for i in range(2049)
            ],
        )
    ),
    "packages-missing": _mutate(lambda d: _del(d, "probe.pending.packages")),
    "unit-pattern": _mutate(
        lambda d: _set(d, "probe.pending.maps.0.unit", "/system.slice/nginx.service")
    ),
    "skill-missing-dirty": _mutate(lambda d: _del(d, "probe.probe.skill.dirty")),
    "skill-commit-41": _mutate(lambda d: _set(d, "probe.probe.skill.commit", "a" * 41)),
    "skill-sibling": _mutate(
        lambda d: _set(d, "probe.skill", {"commit": COMMIT, "dirty": None})
    ),
    "run-path": _mutate(
        lambda d: _set(
            d, "probe.probe.run", "/var/backups/patching-hosts-20261201T000000Z"
        )
    ),
    "vm-missing": _mutate(lambda d: _del(d, "vm")),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_invalid_fixture_is_its_mutation_and_fails(name):
    full = json.loads((FIXTURES / "full.json").read_text())
    text = MUTATIONS[name](full) + "\n"
    path = FIXTURES / f"{name}.invalid.json"
    if REGEN:
        path.write_text(text)
    assert path.read_text() == text, (
        f"{path.name} drifted: rerun with PATCHING_HOSTS_REGEN_FIXTURES=1"
    )
    assert violations(text), f"{name} passed the contract"


def test_every_fixture_file_is_one_this_file_makes():
    made = {f"{n}.json" for n in HOSTS} | {f"{n}.invalid.json" for n in MUTATIONS}
    assert {p.name for p in FIXTURES.iterdir()} == made


def test_a_64_hex_commit_passes():
    full = json.loads((FIXTURES / "full.json").read_text())
    full["probe"]["probe"]["skill"]["commit"] = "c" * 64
    assert violations(json.dumps(full)) == []


def test_a_body_over_the_cap_fails():
    full = json.loads((FIXTURES / "full.json").read_text())
    full["probe"]["pending"]["maps"] = [
        {"unit": f"u{u}.service", "packages": [f"package-{i:05d}" for i in range(2048)]}
        for u in range(10)
    ]
    assert violations(json.dumps(full)) == [f"over {MAX_BODY} bytes"]
