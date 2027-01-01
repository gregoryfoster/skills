"""The service binds this host's tailnet address and no other, in dev as well.

Copied in by init-project-fastapi (BIND=tailnet); the repo owns it after. It
reads the units from scripts/deploy_hooks.sh's UNITS_DIR, and needs no tailnet.

- tailnet_bind.sh prints the address the kernel holds as this host's own, never
  a peer's, and exits 1 with nothing on stdout when none comes.
- It never asks a netlink client: a sandbox can kill one without a word
  (CannObserv/observo#479).
- tailnet_exec.sh puts that address in the command, runs the release's own
  program by its physical path (gregoryfoster/skills#649), and refuses a command
  that names no address.
- Every live or dev service with a --host or --port goes through it, and nothing
  the repo tells people to run binds another address.
- No unit or env file sets the override the tests use.
- A unit that waits out the address on every start still reaches its cap on
  restarts.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BIND = REPO / "scripts" / "tailnet_bind.sh"
EXEC = REPO / "scripts" / "tailnet_exec.sh"
HOOKS = REPO / "scripts" / "deploy_hooks.sh"
_HOOKS_TEXT = HOOKS.read_text() if HOOKS.exists() else ""
_SET = re.findall(r"^UNITS_DIR=[\"']?([\w./-]+)", _HOOKS_TEXT, re.M)
UNITS_DIR = REPO / (_SET[-1] if _SET else "deploy")
UNITS = sorted(UNITS_DIR.glob("*.service"))
#: Other ways to name an address: gunicorn's, IPv6's "any", uvicorn's variable.
OTHER_WAYS = re.compile(r"--bind\b|\[::\]|\bUVICORN_HOST=")
#: What people and agents are told to run.
DOCS = [
    REPO / "AGENTS.md",
    REPO / "README.md",
    REPO / "docs" / "COMMANDS.md",
    REPO / "DEPLOYMENT.md",
]

#: A host with a tailnet address, a peer's route, a container bridge, a private
#: network's address and one in 100.0.0.0/8 that isn't Tailscale's.
FIB_TRIE = """\
Main:
  +-- 0.0.0.0/0 3 0 5
     |-- 100.90.1.1
        /32 link UNICAST
Local:
  +-- 0.0.0.0/0 3 0 5
     |-- 10.100.0.4
        /32 host LOCAL
     |-- 100.20.0.5
        /32 host LOCAL
     |-- 100.101.102.103
        /32 host LOCAL
     |-- 127.0.0.1
        /32 host LOCAL
     |-- 172.17.0.1
        /32 host LOCAL
"""


def code(path: Path) -> str:
    """Its lines but the comments, which name what it refuses to do."""
    lines = path.read_text().splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def run(argv: list[str], cwd: Path = REPO, **env: str) -> subprocess.CompletedProcess:
    kept = {k: v for k, v in os.environ.items() if not k.startswith("TAILNET_")}
    return subprocess.run(
        argv,
        cwd=cwd,
        env={**kept, **env},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def bind(tmp_path: Path, table: str) -> subprocess.CompletedProcess:
    trie = tmp_path / "fib_trie"
    trie.write_text(table)
    return run([str(BIND)], TAILNET_FIB_TRIE=str(trie), TAILNET_WAIT_SECONDS="0")


def test_it_prints_this_hosts_own_tailnet_address(tmp_path):
    result = bind(tmp_path, FIB_TRIE)
    assert (result.returncode, result.stdout) == (0, "100.101.102.103\n"), result.stderr


def test_no_address_is_an_error_and_never_another_address(tmp_path):
    result = bind(tmp_path, FIB_TRIE.replace("100.101.102.103", "10.42.0.7"))
    assert (result.returncode, result.stdout) == (1, "")
    assert "no Tailscale address" in result.stderr


def test_two_addresses_in_the_range_are_refused(tmp_path):
    """The other may be a carrier's or a cloud's, which isn't the tailnet."""
    result = bind(tmp_path, FIB_TRIE.replace("10.100.0.4", "100.64.0.9"))
    assert (result.returncode, result.stdout) == (1, "")
    assert "100.64.0.9 100.101.102.103" in result.stderr


def test_one_address_listed_twice_is_one(tmp_path):
    """The kernel lists it under Main and Local when they share a table."""
    result = bind(tmp_path, FIB_TRIE + FIB_TRIE)
    assert (result.returncode, result.stdout) == (0, "100.101.102.103\n"), result.stderr


def test_it_reads_proc_and_asks_no_netlink_client():
    assert "/proc/net/fib_trie" in code(BIND)
    netlink = r"\bip (-\d |a|route)|\bifconfig\b|\btailscale ip\b"
    assert not re.search(netlink, code(BIND))


@pytest.fixture
def release(tmp_path) -> Path:
    """live, a link to releases/r1, with both scripts and a program that reports."""
    made = tmp_path / "releases" / "r1"
    (made / "scripts").mkdir(parents=True)
    (made / ".venv" / "bin").mkdir(parents=True)
    for script in (BIND, EXEC):
        shutil.copy2(script, made / "scripts" / script.name)
    program = made / ".venv" / "bin" / "serve"
    program.write_text('#!/bin/sh\necho "$0 $*"\n')
    program.chmod(0o755)
    (tmp_path / "live").symlink_to(made)
    return tmp_path / "live"


def test_the_address_goes_in_and_the_releases_own_program_runs(release):
    script = str(release / "scripts" / "tailnet_exec.sh")  # through the link
    argv = [script, "serve", "--host", "TAILNET_HOST", "--port", "1"]
    result = run(argv, cwd=release, TAILNET_BIND_HOST="100.64.1.2")
    assert result.returncode == 0, result.stderr
    program = release.resolve() / ".venv" / "bin" / "serve"
    assert result.stdout == f"{program} --host 100.64.1.2 --port 1\n"


def test_a_command_that_names_no_address_is_refused(release):
    argv = ["scripts/tailnet_exec.sh", "serve", "--port", "1"]
    result = run(argv, cwd=release, TAILNET_BIND_HOST="100.64.1.2")
    assert (result.returncode, result.stdout) == (2, "")


def test_no_address_starts_nothing(release, tmp_path):
    trie = tmp_path / "fib_trie"
    trie.write_text("Local:\n")
    argv = ["scripts/tailnet_exec.sh", "serve", "--host", "TAILNET_HOST"]
    env = {"TAILNET_FIB_TRIE": str(trie), "TAILNET_WAIT_SECONDS": "0"}
    result = run(argv, cwd=release, **env)
    assert (result.returncode, result.stdout) == (1, "")


@pytest.mark.parametrize("path", UNITS, ids=lambda p: p.name)
def test_a_unit_that_listens_goes_through_the_script(path):
    for line in re.findall(r"^ExecStart=(.*)$", path.read_text(), flags=re.M):
        if re.search(r"--(host|port|bind)\b| -b ", line):
            assert "tailnet_exec.sh" in line and "--host TAILNET_HOST" in line, line
            assert "/scripts/" in line, f"{line}: the script isn't in the venv's bin/"


def test_some_unit_listens():
    assert any("tailnet_exec.sh" in path.read_text() for path in UNITS)


@pytest.mark.parametrize("path", [*UNITS, *DOCS], ids=lambda p: p.name)
def test_nothing_says_to_bind_another_address(path):
    if not path.exists():
        pytest.skip(f"no {path.name}")
    for found in re.findall(r"--host[ =](\S+)", path.read_text()):
        assert found.strip("`") == "TAILNET_HOST", f"{path.name}: --host {found}"
    assert "0.0.0.0" not in path.read_text()
    assert not OTHER_WAYS.search(path.read_text())


def test_no_unit_or_env_file_sets_the_override():
    for path in [p for p in UNITS_DIR.rglob("*") if p.is_file()]:
        assert "TAILNET_BIND_HOST=" not in path.read_text(), path.name


@pytest.mark.parametrize("path", UNITS, ids=lambda p: p.name)
def test_slow_failures_still_reach_the_cap(path):
    """Each failed start takes the whole wait, then RestartSec=. A window shorter
    than all of them never counts enough, and the unit retries forever."""
    text = path.read_text()
    if "tailnet_exec.sh" not in text:
        pytest.skip("doesn't listen")
    found = dict(re.findall(r"^(StartLimit\w+|RestartSec)=(\d+)$", text, flags=re.M))
    wait = int(re.search(r"TAILNET_WAIT_SECONDS:-(\d+)", BIND.read_text()).group(1))
    slowest = int(found["StartLimitBurst"]) * (wait + int(found["RestartSec"]))
    assert int(found["StartLimitIntervalSec"]) > slowest
