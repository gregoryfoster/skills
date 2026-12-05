"""patching-hosts' daily report: `_report-lib.sh`'s builders and readers (#486).

Each one is driven here by crafted facts and stubbed tools, so every rule
of the contract has a case that holds it:

- a string is printable ASCII of at most 256 characters, taken whole: never
  cut or rewritten, so one that isn't is null;
- the pending set is all or nothing per field: a name the name pattern
  refuses nulls packages and candidates; a version or class, candidates;
  a unit or a mapped name, maps; each over its count cap the same;
- markers over 64 are null; skill's commit is 40 or 64 hex, both keys
  always present;
- the body's ladder drops maps, then candidates, then fails;
- the disk GC's hold reads as VERSION 5's `read_hold` reads sensor.json:
  held_since a finite number at or past 1970, alert_at and clear_at
  integers, or no hold at all;
- an epoch second prints as ISO 8601 UTC with its offset, as Python's does;
- Tailscale: null with no binary; otherwise systemctl's stdout as printed,
  Version and BackendState at the top, Self's HostName, DNSName (its dot
  dropped) and first IPv4, never a peer's; a key read twice is null;
- another program's read is bounded: a tailscale or a runtime's binary
  that blocks is a failed read, its fields null (CR 3326);
- runtimes in #486's 11-13 read order, each origin from the index that lists
  the installed version, dpkg where none does, binary for one no package
  owns; the index's o= where the pattern takes it, else the site apt-cache
  policy prints under that index, else unlabeled where it prints none
  (#747), never the index's URI.

Runs under the system's bash, 3.2 on macOS, with LC_ALL=C.
"""

import calendar
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env

LIB = SKILL / "scripts" / "_report-lib.sh"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


def _lib(tmp: Path, body: str, stubs: dict | None = None, facts: str | None = None):
    """Source the library and run BODY, with STUBS (name: shell script) first
    on PATH, and FACTS read as the probe's facts file."""
    bin_ = tmp / "bin"
    bin_.mkdir(exist_ok=True)
    for name, script in (stubs or {}).items():
        p = bin_ / name
        p.write_text("#!/bin/bash\n" + script + "\n")
        p.chmod(0o755)
    pre = ""
    if facts is not None:
        (tmp / "facts").write_text(facts)
        pre = f'rp_read_facts "{tmp / "facts"}"; '
    env = clean_env()
    env["PATH"] = f"{bin_}:{SYSTEM_PATH}"
    r = subprocess.run(
        ["bash", "-c", f'. "{LIB}"; {pre}{body}'],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp,
    )
    assert r.returncode == 0, r.stderr
    return r


def _json(tmp: Path, fn: str, **kw):
    r = _lib(
        tmp,
        f'{fn} OUT; printf "%s" "$OUT"; printf "\\n"; '
        'for n in ${RP_NOTES[@]+"${RP_NOTES[@]}"}; do echo "NOTE $n" >&2; done',
        **kw,
    )
    return json.loads(r.stdout), r.stderr


def _pending(tmp: Path, facts: str):
    r = _lib(
        tmp,
        'rp_pending_sets; rp_maps; printf "%s\\n%s\\n%s\\n" "$RP_PACKAGES" "$RP_CANDIDATES" "$RP_MAPS"; '
        'for n in ${RP_NOTES[@]+"${RP_NOTES[@]}"}; do echo "NOTE $n" >&2; done',
        facts=facts,
    )
    pk, cand, maps = (json.loads(x) for x in r.stdout.splitlines())
    return pk, cand, maps, r.stderr


BASE = "version=1\nlists_refreshed=1\nsim=1\nmaps=1\n"


# --- strings -------------------------------------------------------------------


@pytest.mark.parametrize(
    "value, ok",
    [
        ("a" * 256, True),
        ("a" * 257, False),
        ("café", False),
        ("tab\there", False),
        ("", True),
    ],
    ids=["256", "257", "non-ascii", "tab", "empty"],
)
def test_a_string_is_printable_ascii_of_at_most_256(value, ok):
    # Passed as an argument, so the value reaches bash byte for byte.
    env = clean_env()
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'. "{LIB}"; if rp_str_ok "$1"; then echo yes; else echo no; fi',
            "_",
            value,
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.stdout.strip() == ("yes" if ok else "no")


def test_a_string_the_contract_cant_carry_is_null_never_cut(tmp_path):
    r = subprocess.run(
        [
            "bash",
            "-c",
            f'. "{LIB}"; rp_strn J "$1" image_conf.source; printf "%s" "$J"; echo "${{RP_NOTES[0]}}" >&2',
            "_",
            "x" * 300,
        ],
        capture_output=True,
        text=True,
        env=clean_env(),
    )
    assert r.stdout == "null"
    assert "image_conf.source is null" in r.stderr
    assert "xxx" not in r.stderr


# --- the pending set -------------------------------------------------------------


def test_packages_by_class_and_candidates(tmp_path):
    pk, cand, maps, _ = _pending(
        tmp_path,
        BASE
        + "pkg=libc6 2.39-0ubuntu8.4 security\n"
        + "pkg=curl 8.5.0-2ubuntu10.6 updates\n"
        + "pkg=libgd3 2.3.3-13+deb.sury.org+1 third-party:LP-PPA-ondrej-php\n"
        + "pkg=python3-yaml 6.0.1-2ubuntu0.1 esm\n"
        + "pkg=fwupd 1.9.30-0ubuntu1 ubuntu-other\n"
        + "map=nginx.service libc6\nend=1\n",
    )
    assert pk == {
        "security": ["libc6"],
        "updates": ["curl"],
        "esm": ["python3-yaml"],
        "third_party": ["libgd3"],
        "ubuntu_other": ["fwupd"],
    }
    assert [c["name"] for c in cand] == [
        "libc6",
        "curl",
        "libgd3",
        "python3-yaml",
        "fwupd",
    ]
    assert cand[2] == {
        "name": "libgd3",
        "version": "2.3.3-13+deb.sury.org+1",
        "class": "third-party:LP-PPA-ondrej-php",
    }
    assert maps == [{"unit": "nginx.service", "packages": ["libc6"]}]


def test_nothing_pending_is_five_empty_lists_and_no_candidate(tmp_path):
    pk, cand, maps, _ = _pending(tmp_path, BASE + "end=1\n")
    assert pk == {
        k: [] for k in ("security", "updates", "esm", "third_party", "ubuntu_other")
    }
    assert cand == [] and maps == []


def test_an_unread_set_is_null_never_empty(tmp_path):
    pk, cand, maps, _ = _pending(tmp_path, "version=1\nlists_refreshed=1\nend=1\n")
    assert (pk, cand, maps) == (None, None, None)


@pytest.mark.parametrize(
    "line, packages_null",
    [
        ("pkg=Libc6 2.39 security", True),
        ("pkg=libc6 v2.39 security", False),
        ("pkg=libc6  security", False),
        ("pkg=libc6 2.39 third-party:PPA_for_PHP_(deprecated)", False),
        ("pkg=libc6 2.39 third-party:" + "a" * 65, False),
    ],
    ids=["name", "version", "no-version", "class-paren", "class-long"],
)
def test_a_pattern_failure_nulls_its_field_whole(tmp_path, line, packages_null):
    pk, cand, _, err = _pending(
        tmp_path, BASE + "pkg=curl 8.5.0 updates\n" + line + "\nend=1\n"
    )
    assert cand is None
    assert (pk is None) is packages_null
    assert "NOTE probe.pending." in err
    for value in ("Libc6", "v2.39", "deprecated", "aaaa"):
        assert value not in err


def test_candidates_are_null_from_lists_the_probe_didnt_fetch(tmp_path):
    pk, cand, _, err = _pending(
        tmp_path,
        BASE.replace("lists_refreshed=1", "lists_refreshed=0")
        + "pkg=libc6 2.39 security\nend=1\n",
    )
    assert pk["security"] == ["libc6"]
    assert cand is None
    assert "didn't read them against lists it fetched itself" in err


def test_over_2048_candidates_is_null_and_a_class_over_2048_nulls_both(tmp_path):
    many = "".join(f"pkg=p{i} 1.0 security\n" for i in range(2049))
    pk, cand, _, _ = _pending(tmp_path, BASE + many + "end=1\n")
    assert pk is None and cand is None
    split = "".join(
        f"pkg=p{i} 1.0 {'security' if i % 2 else 'updates'}\n" for i in range(2049)
    )
    pk, cand, _, _ = _pending(tmp_path, BASE + split + "end=1\n")
    assert len(pk["security"]) + len(pk["updates"]) == 2049
    assert cand is None


@pytest.mark.parametrize(
    "line",
    ["map=-bad.service libc6", "map=nginx.service Libc6", "map=a/b.service libc6"],
    ids=["unit-hyphen", "name", "unit-slash"],
)
def test_a_unit_or_name_the_pattern_refuses_nulls_maps(tmp_path, line):
    _, _, maps, err = _pending(
        tmp_path, BASE + "map=ok.service libc6\n" + line + "\nend=1\n"
    )
    assert maps is None
    assert "probe.pending.maps is null" in err


def test_over_256_units_is_null(tmp_path):
    units = "".join(f"map=u{i}.service libc6\n" for i in range(257))
    assert _pending(tmp_path, BASE + units + "end=1\n")[2] is None


# --- the probe object --------------------------------------------------------------


def test_markers_are_typed_and_over_64_is_null(tmp_path):
    facts = "version=1\nmarker=a b 1\nmarker=b b 0\nmarker=c b \nmarker=d n 7\nmarker=e n x\nmarker=f s text here\nmarker=g s \nend=1\n"
    out, _ = _json(tmp_path, "rp_markers", facts=facts)
    assert out == {
        "a": True,
        "b": False,
        "c": None,
        "d": 7,
        "e": None,
        "f": "text here",
        "g": None,
    }
    many = "".join(f"marker=m{i} b 1\n" for i in range(65))
    out, err = _json(tmp_path, "rp_markers", facts="version=1\n" + many + "end=1\n")
    assert out is None and "over 64" in err


@pytest.mark.parametrize(
    "commit, dirty, want",
    [
        ("ab" * 20, "0", {"commit": "ab" * 20, "dirty": False}),
        ("cd" * 32, "1", {"commit": "cd" * 32, "dirty": True}),
        ("ab" * 20 + "a", "", {"commit": None, "dirty": None}),
        ("AB" * 20, "x", {"commit": None, "dirty": None}),
        ("", "", {"commit": None, "dirty": None}),
    ],
    ids=["40", "64", "41", "upper", "unread"],
)
def test_skill_holds_both_keys_and_a_40_or_64_hex_commit(tmp_path, commit, dirty, want):
    out, _ = _json(
        tmp_path,
        "rp_skill",
        facts=f"skill_commit={commit}\nskill_dirty={dirty}\nend=1\n",
    )
    assert out == want


def test_probe_is_null_where_the_facts_didnt_finish(tmp_path):
    r = _lib(
        tmp_path, 'rp_probe P null null; printf "%s" "$P"', facts="version=1\nsim=1\n"
    )
    assert r.stdout == "null"


def test_the_body_drops_maps_then_candidates_then_fails(tmp_path):
    facts = BASE + "".join(
        f"pkg=package-{i:04d} 1.2.3-0ubuntu0.24.04.{i} security\n" for i in range(2000)
    )
    names = " ".join(f"package-{i:04d}" for i in range(2000))
    big_maps = "".join(f"map=unit-{u}.service {names}\n" for u in range(3))
    script = (
        "RP_VM=web-1 RP_READ_AT=2026-12-01T00:00:00+00:00 RP_HOSTNAME=web-1; "
        "rp_pending_sets; rp_maps; rc=0; rp_body B || rc=$?; "
        'printf "%s\\n%s\\n" "$rc" "$B"; for n in ${RP_NOTES[@]+"${RP_NOTES[@]}"}; do echo "NOTE $n" >&2; done'
    )
    r = _lib(tmp_path, script, facts=facts + "end=1\n")
    rc, body = r.stdout.split("\n", 1)
    out = json.loads(body)
    assert rc == "0"
    assert len(body.strip().encode()) <= 262144
    assert out["probe"]["pending"]["maps"] == []  # nothing mapped: no drop needed
    r = _lib(tmp_path, script, facts=facts + big_maps + "end=1\n")
    rc, body = r.stdout.split("\n", 1)
    out = json.loads(body)
    assert rc == "0"
    assert out["probe"]["pending"]["maps"] is None
    assert len(out["probe"]["pending"]["candidates"]) == 2000
    assert "probe.pending.maps is null: the body was over 262144 bytes" in r.stderr


# --- time -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "ts", [0, 951782400, 1709208000, 1764590400, 4102444799, 1735689599]
)
def test_an_epoch_second_prints_as_iso_8601_utc(tmp_path, ts):
    r = _lib(tmp_path, f'rp_iso T {ts}; printf "%s" "$T"')
    assert r.stdout == time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ts))


# --- the disk GC -------------------------------------------------------------------


GC_VERSION = "usr/local/lib/cannobserv/disk-gc/VERSION"
GC_SENSOR = "var/lib/cannobserv-disk-gc/sensor.json"


def _gc(tmp: Path, sensor: str | None, version: str | None = "5\n"):
    root = tmp / "root"
    if version is not None:
        (root / GC_VERSION).parent.mkdir(parents=True, exist_ok=True)
        (root / GC_VERSION).write_text(version)
    if sensor is not None:
        (root / GC_SENSOR).parent.mkdir(parents=True, exist_ok=True)
        (root / GC_SENSOR).write_text(sensor)
    out, _ = _json(
        tmp, f'rp_disk_gc_root() {{ rp_disk_gc "$1" "{root}"; }}; rp_disk_gc_root'
    )
    return out


HELD = calendar.timegm((2026, 11, 30, 8, 15, 0))


def test_no_gc_installed_is_null(tmp_path):
    assert _gc(tmp_path, None, version=None) is None


@pytest.mark.parametrize("indent", [None, 2], ids=["compact", "indented"])
def test_a_hold_reads_as_the_gc_reads_it(tmp_path, indent):
    doc = {"held_since": HELD + 0.25, "alert_at": 85, "clear_at": 80, "v": 5}
    out = _gc(tmp_path, json.dumps(doc, indent=indent))
    assert out == {
        "version": "5",
        "held_since": "2026-11-30T08:15:00+00:00",
        "alert_at": 85,
        "clear_at": 80,
    }


@pytest.mark.parametrize(
    "doc",
    [
        None,
        "not json",
        {"held_since": None, "alert_at": 85, "clear_at": 80},
        {"held_since": -5, "alert_at": 85, "clear_at": 80},
        {"held_since": True, "alert_at": 85, "clear_at": 80},
        {"held_since": "2026-11-30", "alert_at": 85, "clear_at": 80},
        {"held_since": HELD, "alert_at": 85.5, "clear_at": 80},
        {"held_since": HELD, "alert_at": True, "clear_at": 80},
        {"held_since": HELD, "clear_at": 80},
        {"held_since": HELD, "alert_at": "85", "clear_at": 80},
        {"held_since": 999999999999.5, "alert_at": 85, "clear_at": 80},
        {"held_since": 253402300800, "alert_at": 85, "clear_at": 80},
    ],
    ids=[
        "no-file",
        "garbage",
        "cleared",
        "negative",
        "bool",
        "string",
        "float-line",
        "bool-line",
        "no-alert",
        "string-line",
        "year-33658",
        "year-10000",
    ],
)
def test_anything_the_gc_wouldnt_take_is_no_hold(tmp_path, doc):
    text = None if doc is None else (doc if isinstance(doc, str) else json.dumps(doc))
    out = _gc(tmp_path, text)
    assert out == {
        "version": "5",
        "held_since": None,
        "alert_at": None,
        "clear_at": None,
    }


def test_the_last_second_of_9999_is_still_a_hold(tmp_path):
    # CR 3314: a five-digit year is past the contract's date pattern.
    doc = {"held_since": 253402300799, "alert_at": 85, "clear_at": 80}
    assert _gc(tmp_path, json.dumps(doc))["held_since"] == "9999-12-31T23:59:59+00:00"


def test_a_key_written_twice_is_no_hold(tmp_path):
    text = f'{{"held_since": {HELD}, "held_since": {HELD}, "alert_at": 85, "clear_at": 80}}'
    assert _gc(tmp_path, text)["held_since"] is None


# --- Tailscale --------------------------------------------------------------------


STATUS = {
    "Version": "1.90.6-t1a2b3c4d5-g0123456789",
    "TUN": True,
    "BackendState": "Running",
    "HaveNodeKey": True,
    "TailscaleIPs": ["100.64.0.9"],
    "Self": {
        "ID": "n1",
        "HostName": "web-1",
        "DNSName": "web-1.tail0000.ts.net.",
        "OS": "linux",
        "TailscaleIPs": ["fd7a:115c:a1e0::9", "100.101.102.103"],
        "Capabilities": ["https://tailscale.com/cap/is-admin"],
        "CapMap": {"https://tailscale.com/cap/file-sharing": None},
        "Online": True,
    },
    "Health": ["some health text"],
    "MagicDNSSuffix": "tail0000.ts.net",
    "CurrentTailnet": {"Name": "example.org", "MagicDNSSuffix": "tail0000.ts.net"},
    "Peer": {
        "nodekey:abc": {
            "HostName": "peer-1",
            "DNSName": "peer-1.tail0000.ts.net.",
            "TailscaleIPs": ["100.64.0.2"],
        }
    },
    "User": {"1": {"ID": 1, "LoginName": "someone@example.org"}},
}


def _ts(tmp: Path, status: str | None, rc: int = 0, enabled="enabled", active="active"):
    stubs = {
        "systemctl": f"case $1 in is-enabled) echo {enabled}; exit 1 ;; is-active) echo {active}; exit 3 ;; esac",
    }
    if status is not None:
        (tmp / "status.json").write_text(status)
        stubs["tailscale"] = f'cat "{tmp / "status.json"}"; exit {rc}'
    out, _ = _json(tmp, "rp_tailscale", stubs=stubs)
    return out


@pytest.mark.parametrize("indent", [2, "\t", None], ids=["spaces", "tabs", "compact"])
def test_tailscale_reads_its_own_node_never_a_peer(tmp_path, indent):
    out = _ts(tmp_path, json.dumps(STATUS, indent=indent))
    assert out == {
        "tailscaled_enabled": "enabled",
        "tailscaled_active": "active",
        "version": "1.90.6-t1a2b3c4d5-g0123456789",
        "backend_state": "Running",
        "host_name": "web-1",
        "dns_name": "web-1.tail0000.ts.net",
        "ipv4": "100.101.102.103",
    }


def test_no_tailscale_binary_is_null(tmp_path):
    assert _ts(tmp_path, None) is None


def test_a_stopped_daemon_reads_systemctl_alone(tmp_path):
    out = _ts(tmp_path, "", rc=1, enabled="disabled", active="inactive")
    assert out["tailscaled_enabled"] == "disabled"
    assert out["tailscaled_active"] == "inactive"
    assert all(
        out[k] is None
        for k in ("version", "backend_state", "host_name", "dns_name", "ipv4")
    )


def test_a_key_read_twice_or_escaped_is_null(tmp_path):
    text = json.dumps(STATUS, indent=2).replace(
        '"BackendState": "Running",',
        '"BackendState": "Running", "BackendState": "Stopped",',
    )
    text = text.replace('"HostName": "web-1"', '"HostName": "web\\"1"')
    out = _ts(tmp_path, text)
    assert out["backend_state"] is None
    assert out["host_name"] is None
    assert out["dns_name"] == "web-1.tail0000.ts.net"


# --- runtimes -------------------------------------------------------------------


NGINX_POLICY = """nginx:
  Installed: 1.24.0-2ubuntu7.5
  Candidate: 1.24.0-2ubuntu7.5
  Version table:
 *** 1.24.0-2ubuntu7.5 500
        500 http://archive.ubuntu.com/ubuntu noble-updates/main amd64 Packages
        500 http://security.ubuntu.com/ubuntu noble-security/main amd64 Packages
        100 /var/lib/dpkg/status
     1.24.0-2ubuntu7 500
        500 http://archive.ubuntu.com/ubuntu noble/main amd64 Packages
"""
PHP_POLICY = """php8.3-fpm:
  Installed: 8.3.14-1+ubuntu24.04.1+deb.sury.org+1
  Candidate: 8.3.14-1+ubuntu24.04.1+deb.sury.org+1
  Version table:
 *** 8.3.14-1+ubuntu24.04.1+deb.sury.org+1 500
        500 https://ppa.launchpadcontent.net/ondrej/php/ubuntu noble/main amd64 Packages
        100 /var/lib/dpkg/status
"""
SSL_POLICY = """libssl3t64:
  Installed: 3.0.13-0ubuntu3.4
  Candidate: 3.0.13-0ubuntu3.6
  Version table:
     3.0.13-0ubuntu3.6 500
        500 http://security.ubuntu.com/ubuntu noble-security/main amd64 Packages
 *** 3.0.13-0ubuntu3.4 100
        100 /var/lib/dpkg/status
"""
NODE_POLICY = """nodejs:
  Installed: 20.18.1-1nodesource1
  Candidate: 20.18.1-1nodesource1
  Version table:
 *** 20.18.1-1nodesource1 600
        600 https://deb.nodesource.com/node_20.x nodistro/main amd64 Packages
        100 /var/lib/dpkg/status
"""
ALL_POLICY = """Package files:
 100 /var/lib/dpkg/status
     release a=now
 500 http://archive.ubuntu.com/ubuntu noble-updates/main amd64 Packages
     release v=24.04,o=Ubuntu,a=noble-updates,n=noble,l=Ubuntu,c=main,b=amd64
     origin archive.ubuntu.com
 500 https://ppa.launchpadcontent.net/ondrej/php/ubuntu noble/main amd64 Packages
     release v=24.04,o=LP-PPA-ondrej-php,a=noble,n=noble,l=PPA for PHP,c=main,b=amd64
     origin ppa.launchpadcontent.net
 600 https://deb.nodesource.com/node_20.x nodistro/main amd64 Packages
     release o=. nodistro,a=nodistro,n=nodistro,l=. nodistro,c=main,b=amd64
     origin deb.nodesource.com
"""

DPKG = """
case "$*" in
  "-W -f \\${db:Status-Abbrev}\\t\\${Package}\\n php*-fpm") printf 'ii \\tphp8.1-fpm\\nii \\tphp8.3-fpm\\nrc \\tphp8.4-fpm\\n' ;;
  "-W -f \\${db:Status-Abbrev}\\t\\${Package}\\n php*-cli") printf 'ii \\tphp8.3-cli\\n' ;;
  *" php8.3-fpm") printf 'ii \\t8.3.14-1+ubuntu24.04.1+deb.sury.org+1\\n' ;;
  *" php8.1-fpm") printf 'ii \\t8.1.2-1ubuntu2.20\\n' ;;
  *" nginx") printf 'hi \\t1.24.0-2ubuntu7.5\\n' ;;
  *" libssl3t64") printf 'ii \\t3.0.13-0ubuntu3.4\\n' ;;
  *" nodejs") printf 'ii \\t20.18.1-1nodesource1\\n' ;;
  *) echo "dpkg-query: no packages found matching" >&2; exit 1 ;;
esac
"""
APT = f"""
for a; do last=$a; done
case $last in
  policy) cat <<'EOF'
{ALL_POLICY}EOF
  ;;
  nginx) cat <<'EOF'
{NGINX_POLICY}EOF
  ;;
  php8.3-fpm) cat <<'EOF'
{PHP_POLICY}EOF
  ;;
  libssl3t64) cat <<'EOF'
{SSL_POLICY}EOF
  ;;
  nodejs) cat <<'EOF'
{NODE_POLICY}EOF
  ;;
  *) exit 100 ;;
esac
"""


def test_runtimes_read_in_the_11_13_order_with_each_origin(tmp_path):
    out, _ = _json(
        tmp_path, "rp_runtimes", stubs={"dpkg-query": DPKG, "apt-cache": APT}
    )
    assert out == {
        # The newest installed fpm, never a removed one (rc).
        "php": {
            "version": "8.3.14-1+ubuntu24.04.1+deb.sury.org+1",
            "origin": "LP-PPA-ondrej-php",
        },
        # A held package (hi) counts.
        "nginx": {"version": "1.24.0-2ubuntu7.5", "origin": "Ubuntu"},
        # No index lists the installed version: behind on updates.
        "openssl": {"version": "3.0.13-0ubuntu3.4", "origin": "dpkg"},
        # NodeSource's o= is aptly's ". nodistro", which the pattern
        # refuses: its index's site stands in (#747).
        "node": {"version": "20.18.1-1nodesource1", "origin": "deb.nodesource.com"},
    }


def test_a_binary_no_package_owns_is_binary_by_its_own_version(tmp_path):
    stubs = {
        "dpkg-query": 'echo "dpkg-query: no path found matching pattern" >&2; exit 1',
        "node": "echo v22.12.0",
        "php": 'echo "PHP 8.3.6 (cli) (built: Apr 15 2024)"',
        "nginx": 'echo "nginx version: nginx/1.27.3" >&2',
        "openssl": 'echo "OpenSSL 3.4.0 22 Oct 2024 (Library: OpenSSL 3.4.0)"',
    }
    out, _ = _json(tmp_path, "rp_runtimes", stubs=stubs)
    assert out == {
        "php": {"version": "8.3.6", "origin": "binary"},
        "nginx": {"version": "1.27.3", "origin": "binary"},
        "openssl": {"version": "3.4.0", "origin": "binary"},
        "node": {"version": "22.12.0", "origin": "binary"},
    }


def test_a_binary_version_the_grammar_refuses_is_null_with_its_origin(tmp_path):
    stubs = {
        "dpkg-query": "exit 1",
        "node": "echo 'node: unknown'",
    }
    out, _ = _json(tmp_path, "rp_runtimes", stubs=stubs)
    assert out["node"] == {"version": None, "origin": "binary"}
    assert out["php"] is None


# timeout -k K N CMD..., as coreutils' behaves for one process: macOS has
# none, so the rig brings its own. The stubs exec, so the kill reaches the
# process that blocks.
TIMEOUT = """shift 2; n=$1; shift
"$@" & p=$!
( sleep "$n"; kill -TERM "$p" 2>/dev/null ) >/dev/null 2>&1 & w=$!
rc=0; wait "$p" || rc=$?
kill "$w" 2>/dev/null
[ "$rc" -ne 143 ] || exit 124
exit "$rc"
"""


def test_a_tailscale_that_blocks_is_a_failed_read(tmp_path):
    stubs = {
        "timeout": TIMEOUT,
        "systemctl": "case $1 in is-enabled) echo enabled ;; is-active) echo active ;; esac",
        "tailscale": "exec sleep 60",
    }
    t = time.monotonic()
    out, _ = _json(tmp_path, "RP_READ_TIMEOUT=1; rp_tailscale", stubs=stubs)
    assert time.monotonic() - t < 30
    assert out["tailscaled_active"] == "active"
    assert out["version"] is None and out["dns_name"] is None


def test_a_runtime_binary_that_blocks_has_no_version(tmp_path):
    stubs = {
        "timeout": TIMEOUT,
        "dpkg-query": "exit 1",
        "node": "exec sleep 60",
    }
    t = time.monotonic()
    out, _ = _json(tmp_path, "RP_READ_TIMEOUT=1; rp_runtimes", stubs=stubs)
    assert time.monotonic() - t < 30
    assert out["node"] == {"version": None, "origin": "binary"}


def test_a_policy_that_cant_be_read_is_a_failed_read_never_a_guess(tmp_path):
    out, err = _json(
        tmp_path, "rp_runtimes", stubs={"dpkg-query": DPKG, "apt-cache": "exit 100"}
    )
    assert out is None
    assert "runtimes is null" in err


def test_no_dpkg_query_is_a_failed_read(tmp_path):
    # A PATH of bash's own needs alone: a usr-merged /bin holds dpkg-query
    # (CR 3324), so the system's can't stand in for none.
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for tool in ("cat", "awk", "head", "tr"):
        for d in ("/usr/bin", "/bin"):
            if os.path.exists(f"{d}/{tool}"):
                (bin_ / tool).symlink_to(f"{d}/{tool}")
                break
    r = subprocess.run(
        ["/bin/bash", "-c", f'. "{LIB}"; rp_runtimes R; printf "%s" "$R"'],
        capture_output=True,
        text=True,
        env={**clean_env(), "PATH": str(bin_)},
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout == "null"


def test_an_index_with_no_release_line_is_unlabeled_never_the_next_ones(tmp_path):
    # A flat repo without a Release file prints no release line (CR 3316).
    policy = """local:
  Installed: 1.0
  Candidate: 1.0
  Version table:
 *** 1.0 500
        500 file:/opt/repo ./ Packages
        100 /var/lib/dpkg/status
"""
    plain = """Package files:
 500 file:/opt/repo ./ Packages
 500 https://ppa.launchpadcontent.net/ondrej/php/ubuntu noble/main amd64 Packages
     release v=24.04,o=LP-PPA-ondrej-php,a=noble,n=noble,c=main,b=amd64
     origin ppa.launchpadcontent.net
"""
    (tmp_path / "pkg").write_text(policy)
    (tmp_path / "all").write_text(plain)
    stubs = {
        "apt-cache": f'for a; do last=$a; done; case $last in policy) cat "{tmp_path / "all"}" ;; *) cat "{tmp_path / "pkg"}" ;; esac'
    }
    r = _lib(tmp_path, 'rp_origin O local; printf "%s" "$O"', stubs=stubs)
    assert r.stdout == "unlabeled"


def _origin(
    tmp: Path, index: str, lines: str, other: str = ""
) -> subprocess.CompletedProcess:
    """rp_origin for a package the INDEX lists, its plain policy giving
    LINES under INDEX (each line as apt indents it), OTHER after it."""
    policy = f"""demo:
  Installed: 1.0
  Candidate: 1.0
  Version table:
 *** 1.0 500
        500 {index}
        100 /var/lib/dpkg/status
"""
    plain = f"Package files:\n 100 /var/lib/dpkg/status\n     release a=now\n 500 {index}\n{lines}{other}"
    (tmp / "pkg").write_text(policy)
    (tmp / "all").write_text(plain)
    stubs = {
        "apt-cache": f'for a; do last=$a; done; case $last in policy) cat "{tmp / "all"}" ;; *) cat "{tmp / "pkg"}" ;; esac'
    }
    return _lib(tmp, 'rp_origin O demo; printf "%s" "$O"', stubs=stubs)


# apt-cache policy's own lines, as apt 2.8.4 printed them for local repos
# reached over http in ubuntu:24.04 (#747's container measurement,
# 2026-12-05): a Release whose Origin is ". nodistro", one with no Origin,
# and a flat repo. Each index's origin line is its URI's host alone.
NEXT = """ 500 https://ppa.launchpadcontent.net/ondrej/php/ubuntu noble/main amd64 Packages
     release v=24.04,o=LP-PPA-ondrej-php,a=noble,n=noble,c=main,b=amd64
     origin ppa.launchpadcontent.net
"""


def test_an_origin_the_pattern_refuses_falls_back_to_its_site(tmp_path):
    r = _origin(
        tmp_path,
        "http://127.0.0.1:8080/dotted nodistro/main arm64 Packages",
        "     release o=. nodistro,a=nodistro,n=nodistro,l=. nodistro,c=main,b=arm64\n"
        "     origin 127.0.0.1\n",
        NEXT,
    )
    assert r.stdout == "127.0.0.1"


def test_an_index_with_no_o_takes_its_site(tmp_path):
    r = _origin(
        tmp_path,
        "http://localhost:8080/noorig stable/main arm64 Packages",
        "     release a=stable,n=stable,c=main,b=arm64\n     origin localhost\n",
        NEXT,
    )
    assert r.stdout == "localhost"


def test_a_flat_repo_takes_its_site(tmp_path):
    r = _origin(
        tmp_path,
        "http://localhost:8080/flat ./ Packages",
        "     release c=\n     origin localhost\n",
        NEXT,
    )
    assert r.stdout == "localhost"


def test_an_origin_the_pattern_takes_wins_over_the_site(tmp_path):
    r = _origin(
        tmp_path,
        "http://localhost:8080/good stable/main arm64 Packages",
        "     release o=Good Origin,a=stable,n=stable,l=Good Origin,c=main,b=arm64\n"
        "     origin localhost\n",
        NEXT,
    )
    assert r.stdout == "Good Origin"


def test_the_site_is_never_the_uris_credential(tmp_path):
    # apt 2.8.4 printed neither line with the credential (#747), but the
    # fallback reads the origin line alone, so an apt that printed the URI
    # whole still sends only the host.
    r = _origin(
        tmp_path,
        "http://user:s3cretpass@deb.example.com:8080/node nodistro/main amd64 Packages",
        "     release o=. nodistro,a=nodistro,n=nodistro,c=main,b=amd64\n"
        "     origin deb.example.com\n",
        NEXT,
    )
    assert r.stdout == "deb.example.com"
    assert "s3cretpass" not in r.stdout + r.stderr
    assert "user" not in r.stdout


@pytest.mark.parametrize(
    "release, site, expected",
    [
        ("o=. nodistro,", "user:s3cretpass@deb.example.com", ". nodistro"),
        ("", "tok3n@deb.example.com", "unlabeled"),
    ],
    ids=["user-pass", "token"],
)
def test_a_credential_in_the_origin_line_is_refused_by_the_pattern(
    tmp_path, release, site, expected
):
    # CR 4020: apt prints none (#747's measurement), but were one there,
    # the pattern refuses its : and @: the o= goes on to be nulled, or it's
    # unlabeled, and the secret never reaches the value.
    r = _origin(
        tmp_path,
        "http://deb.example.com/node nodistro/main amd64 Packages",
        f"     release {release}a=nodistro,c=main,b=amd64\n     origin {site}\n",
        NEXT,
    )
    assert r.stdout == expected
    assert "s3cretpass" not in r.stdout and "tok3n" not in r.stdout


def test_a_site_the_pattern_refuses_leaves_the_origin_to_be_nulled(tmp_path):
    # An IPv6 host's colons: neither passes, so the o= goes on as read and
    # rp_runtime nulls runtimes, as it did before the fallback.
    r = _origin(
        tmp_path,
        "http://[fe80::1]/node nodistro/main amd64 Packages",
        "     release o=. nodistro,a=nodistro,n=nodistro,c=main,b=amd64\n     origin fe80::1\n",
        NEXT,
    )
    assert r.stdout == ". nodistro"


def test_an_empty_o_is_none(tmp_path):
    r = _origin(
        tmp_path, "file:/opt/repo ./ Packages", "     release o=,c=main\n", NEXT
    )
    assert r.stdout == "unlabeled"
    r = _origin(
        tmp_path,
        "http://localhost/r ./ Packages",
        "     release o=,c=main\n     origin localhost\n",
        NEXT,
    )
    assert r.stdout == "localhost"


def test_an_index_with_no_site_is_unlabeled(tmp_path):
    r = _origin(tmp_path, "file:/opt/repo ./ Packages", "     release c=\n", NEXT)
    assert r.stdout == "unlabeled"


def test_a_site_over_64_characters_is_refused(tmp_path):
    site = "a" * 60 + ".example.com"
    r = _origin(
        tmp_path,
        f"https://{site}/r stable/main amd64 Packages",
        f"     release a=stable,c=main,b=amd64\n     origin {site}\n",
        NEXT,
    )
    assert r.stdout == "unlabeled"


def test_runtimes_from_nodesource_survive_and_nothing_is_noted(tmp_path):
    out, err = _json(
        tmp_path, "rp_runtimes", stubs={"dpkg-query": DPKG, "apt-cache": APT}
    )
    assert out is not None and out["node"]["origin"] == "deb.nodesource.com"
    assert "runtimes is null" not in err


def test_apt_cache_never_writes_its_cache_files(tmp_path):
    # A root apt-cache would rewrite /var/cache/apt's from lists removed
    # moments later (CR 3315).
    r = _lib(tmp_path, 'printf "%s\\n" "${RP_APT_OPTS[@]}"')
    assert r.stdout.split() == [
        "-o",
        "Dir::Cache::pkgcache=",
        "-o",
        "Dir::Cache::srcpkgcache=",
    ]
