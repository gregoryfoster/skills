"""#871 — the operator tells one laptop agent, and it connects the others.

`connect.sh` replaces the operator's relay: it finds each peer's thread, places
the channel's URL file and a signed invitation on that peer's host over SSH,
and wakes the thread. This file runs the real script, the real client and the
real `ssh-keygen`; only `ssh` and `claude` are stand-ins, and the channel
service is the loopback fake from `test_mayfly_client.py`.

What must hold:

- **The right thread or a reason.** An issue number matches as a whole word,
  inside the peer's repo only; a thread that isn't open falls back to the
  repo's EPIC thread and says so; two matches stop everything before a channel
  exists.
- **An agent joins only on an invitation the laptop signed**, for its own
  thread on its own host, before it expires, with the URL file it names.
- **The URL is in no argument, no output and no wake message.**
- **One peer's failure doesn't stop another**, and a peer that never joins is
  left with no file.
- **`setup` and `open` agree on which hosts are ready** (#883), and `setup`
  shows both machines' key fingerprints (#884).

Each stand-in host is a directory used as `$HOME`. The channel URL is minted at
runtime and this file never prints it (`test_no_channel_urls.py`).
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = REPO_ROOT / "skills" / "using-mayfly-chat" / "scripts"
NAMESPACE = "mayfly-chat-invitation"

_spec = importlib.util.spec_from_file_location(
    "mayfly_client_fake", Path(__file__).with_name("test_mayfly_client.py")
)
fake_service = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_service)

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None or shutil.which("ssh-keygen") is None,
    reason="node and ssh-keygen are required",
)

# `ssh [-o X]... HOST CMD`: run CMD with that host's directory as HOME. Every
# argv it sees is logged, so a URL in one is caught. A host with an `etc` folder
# keeps its own public-key file there; the others share the rig's.
FAKE_SSH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$RIG/argv.log"
while [ "$1" = -o ]; do shift 2; done
host=$1; shift
[ -d "$RIG/hosts/$host" ] || { echo "ssh: connect to host $host: refused" >&2; exit 255; }
export HOME="$RIG/hosts/$host" FAKE_HOST="$host"
line=$*
shared=$RIG/etc own=$HOME/etc
[ ! -d "$HOME/etc" ] || line=${line//"$shared"/$own}
cd "$HOME" && exec "${RIG_SHELL:-bash}" -c "$line"
"""

# `sudo -n CMD`: run it as this user, and make the folder without its owner. A
# host's `sudo` file makes it ask for a password, or lose what it was to move.
FAKE_SUDO = """#!/usr/bin/env bash
printf '%s\\n' "sudo $*" >> "$RIG/argv.log"
mode=$(cat "$HOME/sudo" 2>/dev/null)
shift
[ "$mode" != password ] || exit 1
[ "$mode$1" != losesmv ] || exit 0
[ "$1" != install ] || exec mkdir -p "${!#}"
exec "$@"
"""

# `claude agents --json` prints the host's threads.json. `claude -p` records
# what it was asked and with which flags, then acts as the woken agent would
# when the host has a `joins` file: it runs the real check, then posts its ack.
FAKE_CLAUDE = """#!/usr/bin/env bash
printf '%s\\n' "claude $*" >> "$RIG/argv.log"
case "$1" in
  agents) cat "$HOME/threads.json"; exit 0 ;;
  --version) echo "2.1.355 (Claude Code)"; exit 0 ;;
  auth) echo '{"loggedIn": true}'; exit 0 ;;
esac
prompt=$(cat)
printf '%s\\n' "$prompt" >> "$RIG/wakes.log"
# Claude Code holds the message when just one side skips permission prompts.
case "$*" in *bypassPermissions*) sender=skips ;; *) sender=prompts ;; esac
[ "$sender" = "$(cat "$HOME/class")" ] || exit 0
[ -f "$HOME/joins" ] || exit 0
file=$(printf '%s' "$prompt" | sed -n 's/.*connect.sh check \\([a-z0-9.-]*\\).*/\\1/p' | head -1)
CLAUDE_CODE_SESSION_ID=$(cat "$HOME/session") bash "$RIG/scripts/connect.sh" check "$file" >/dev/null || exit 0
printf 'here\\n' > "$HOME/ack.txt"
last=$(MAYFLY_URL_FILE="$HOME/.mayfly/$file" node "$RIG/scripts/client.mjs" read --last -1 |
  node -p 'JSON.parse(require("fs").readFileSync(0,"utf8")).last')
for _ in 1 2 3 4 5 6; do
  MAYFLY_URL_FILE="$HOME/.mayfly/$file" node "$RIG/scripts/client.mjs" post \\
    --from "$(cat "$HOME/joins")" --last "$last" --body "$HOME/ack.txt" --wait 0 >/dev/null 2>&1 && break
  last=$((last + 1))
done
"""

# `ps -ww -o args= -p PID`: the arguments that thread's process started with.
FAKE_PS = """#!/usr/bin/env bash
cat "$HOME/args.${!#}" 2>/dev/null
"""

FAKE_HOSTNAME = """#!/usr/bin/env bash
echo "${FAKE_HOST:-laptop}"
"""


def _exe(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


class Rig:
    def __init__(self, tmp: Path, origin: str) -> None:
        self.tmp, self.origin = tmp, origin
        self.home = tmp / "laptop"
        (self.home / ".ssh").mkdir(parents=True)
        (self.home / ".mayfly").mkdir(mode=0o700)
        (self.home / ".config" / "mayfly-chat").mkdir(parents=True)
        self.bin = tmp / "bin"
        self.bin.mkdir()
        _exe(self.bin / "ssh", FAKE_SSH)
        _exe(self.bin / "claude", FAKE_CLAUDE)
        _exe(self.bin / "hostname", FAKE_HOSTNAME)
        _exe(self.bin / "ps", FAKE_PS)
        _exe(self.bin / "sudo", FAKE_SUDO)
        # The signers' path and owner are constants on purpose: a flag or a
        # variable would let a misled agent point the check at its own key.
        self.scripts = tmp / "scripts"
        shutil.copytree(SCRIPTS, self.scripts)
        core = self.scripts / "connect.mjs"
        self.signers = tmp / "etc" / "allowed_signers"
        self.signers.parent.mkdir()
        text = core.read_text()
        for old, new in (
            ("'/etc/mayfly-chat/allowed_signers'", json.dumps(str(self.signers))),
            ("const SIGNERS_UID = 0;", f"const SIGNERS_UID = {os.getuid()};"),
        ):
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        core.write_text(text)
        self.key = self.home / ".ssh" / "mayfly-connect"
        self.keygen(self.key)
        self.trust(self.key)
        self.peers: list[str] = []

    @staticmethod
    def keygen(path: Path) -> None:
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)],
            check=True,
        )

    @staticmethod
    def line(key: Path) -> str:
        """As `ssh-keygen` leaves it, with a comment after the key."""
        pub = Path(f"{key}.pub").read_text().strip()
        return f'operator namespaces="{NAMESPACE}" {pub}\n'

    def trust(self, key: Path) -> None:
        self.signers.write_text(self.line(key))
        self.signers.chmod(0o644)

    @staticmethod
    def own_signers(home: Path, text: str | None) -> Path:
        """Give one host a public-key file of its own; None for no file."""
        path = home / "etc" / "allowed_signers"
        path.parent.mkdir()
        if text is not None:
            path.write_text(text)
            path.chmod(0o644)
        return path

    def stray(self) -> Path:
        key = self.tmp / "stray"
        self.keygen(key)
        return key

    def host(
        self,
        peer: str,
        *names: str,
        joins: bool = False,
        cwd: str = "",
        flags: str | None = "--permission-mode=bypassPermissions",
        asks: bool = False,
    ) -> Path:
        """`flags`: what each thread's process shows, None for no such process.
        `asks`: whether the thread really asks for permissions."""
        home = self.tmp / "hosts" / f"{peer}.example"
        skill = home / peer / ".claude/skills/using-mayfly-chat/scripts"
        skill.mkdir(parents=True)
        (skill / "connect.sh").touch()
        threads = [
            {
                "pid": 100 + i,
                "cwd": str((home / peer).resolve()) + cwd,
                "kind": "interactive",
                "sessionId": f"{peer}-session-{i}",
                "name": name,
                "status": "idle",
            }
            for i, name in enumerate(names)
        ]
        (home / "threads.json").write_text(json.dumps(threads))
        (home / "class").write_text("prompts" if asks else "skips")
        for thread in threads if flags is not None else []:
            line = f"/opt/claude --verbose {flags} --resume=x\n"
            (home / f"args.{thread['pid']}").write_text(line)
        if joins:
            (home / "joins").write_text(f"{peer}-agent")
        (home / "session").write_text(f"{peer}-session-0")
        self.roster(peer, f"{peer}.example", peer)
        return home

    def roster(self, peer: str, host: str, folder: str) -> None:
        self.peers.append(f"{peer} {host} {folder}")
        (self.home / ".config" / "mayfly-chat" / "peers").write_text(
            "# name host folder\n" + "\n".join(self.peers) + "\n"
        )

    def env(self, home: Path | None = None, **extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        env.update(
            HOME=str(home or self.home),
            RIG=str(self.tmp),
            PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            **extra,
        )
        return env

    def run(self, *args: str, **kw) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(self.scripts / "connect.sh"), *args],
            env=self.env(**kw),
            capture_output=True,
            text=True,
            timeout=60,
        )

    def open(self, *args: str, wait: int = 1) -> subprocess.CompletedProcess:
        topic = self.tmp / "topic.txt"
        topic.write_text("Agree the check-in order.\n")
        return self.run(
            "open",
            "--name",
            "demo-1",
            "--issue",
            "example/repo#1",
            "--topic-file",
            str(topic),
            "--origin",
            self.origin,
            "--wait",
            str(wait),
            *args,
        )

    def check(
        self, home: Path, file: str, session: str, **extra: str
    ) -> subprocess.CompletedProcess:
        return self.run(
            "check", file, home=home, CLAUDE_CODE_SESSION_ID=session, **extra
        )

    def file(self, peer: str) -> str:
        """The URL file placed for `peer`; its name ends in a random part."""
        folder = self.tmp / "hosts" / f"{peer}.example" / ".mayfly"
        (path,) = [
            p for p in folder.glob(f"demo-1-{peer}-*") if ".invite" not in p.name
        ]
        return path.name

    def log(self, name: str) -> str:
        path = self.tmp / name
        return path.read_text() if path.exists() else ""


@pytest.fixture
def service():
    fake = fake_service.FakeMayfly()
    server = fake_service._Server(fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield fake, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def rig(tmp_path: Path, service) -> Rig:
    return Rig(tmp_path, service[1])


def _files(home: Path) -> list[str]:
    return sorted(p.name for p in (home / ".mayfly").glob("*"))


def _states(result: subprocess.CompletedProcess) -> dict[str, str]:
    return {p["peer"]: p["state"] for p in json.loads(result.stdout)["peers"]}


def _peer(result: subprocess.CompletedProcess, name: str) -> dict:
    return next(p for p in json.loads(result.stdout)["peers"] if p["peer"] == name)


# --- finding the thread ---------------------------------------------------------


@pytest.mark.parametrize(
    ("want", "names", "hit"),
    [
        ("187", ["GH 187", "EPIC 22; burndown"], "GH 187"),
        ("GH 341", ["Rank B17; GH 877, 341"], "Rank B17; GH 877, 341"),
        ("341", ["GH 3410", "GH 341"], "GH 341"),
        ("#187", ["GH187"], "GH187"),
        ("", ["GH 187", "EPIC 22; burndown"], "EPIC 22; burndown"),
        ("Deploy notes", ["Deploy notes", "GH 5"], "Deploy notes"),
    ],
)
def test_a_name_finds_one_thread(rig: Rig, want, names, hit) -> None:
    rig.host("alpha", *names)
    rig.host("beta", "EPIC 1")
    result = rig.open("--dry-run", "--peer", f"alpha={want}", "--peer", "beta")
    assert result.returncode == 0, result.stderr
    assert _peer(result, "alpha")["thread"] == hit
    assert _peer(result, "alpha")["fallback"] is False


@pytest.mark.parametrize("closed", ["17", "GH 99"])
def test_a_closed_thread_falls_back_to_the_epic_and_says_so(rig: Rig, closed) -> None:
    """`17` must not match the `B17` in a rank."""
    rig.host("alpha", "Rank B17; GH 877", "EPIC 22; burndown")
    rig.host("beta", "EPIC 1")
    result = rig.open("--dry-run", "--peer", f"alpha={closed}", "--peer", "beta")
    peer = _peer(result, "alpha")
    assert (peer["thread"], peer["fallback"]) == ("EPIC 22; burndown", True)


def test_a_thread_in_another_repo_is_not_a_match(rig: Rig) -> None:
    rig.host("alpha", "GH 187", cwd="-other")
    rig.host("beta", "EPIC 1")
    rig.host("gamma", "EPIC 1", cwd="/.worktrees/x")
    result = rig.open(
        "--dry-run", "--peer", "alpha=187", "--peer", "beta", "--peer", "gamma"
    )
    assert _states(result) == {
        "alpha": "no-thread",
        "beta": "found",
        "gamma": "found",
    }


@pytest.mark.parametrize("names", [("GH 187", "GH 187; part 2"), ("GH 187", "GH 187")])
def test_two_matches_stop_before_a_channel_exists(rig: Rig, service, names) -> None:
    rig.host("alpha", *names)
    rig.host("beta", "EPIC 1")
    result = rig.open("--peer", "alpha=187", "--peer", "beta")
    assert result.returncode == 6
    assert _peer(result, "alpha")["candidates"] == list(names)
    assert service[0].channels == {}
    assert _files(rig.home) == []


def test_one_reachable_agent_is_not_a_conversation(rig: Rig, service) -> None:
    rig.host("alpha", "EPIC 1")
    rig.roster("beta", "gone.example", "beta")
    result = rig.open("--peer", "alpha", "--peer", "beta")
    assert result.returncode == 1
    assert _states(result) == {"alpha": "found", "beta": "unreachable"}
    assert service[0].channels == {}


def test_a_host_that_was_not_set_up_is_named_before_a_channel_exists(
    rig: Rig, service
) -> None:
    rig.host("alpha", "EPIC 1")
    old = rig.host("beta", "EPIC 1")
    shutil.rmtree(old / "beta" / ".claude")
    result = rig.open("--peer", "alpha", "--peer", "beta")
    assert result.returncode == 1
    assert _states(result)["beta"] == "not-set-up"
    assert service[0].channels == {}


# --- opening --------------------------------------------------------------------


def test_everyone_joins_and_the_laptop_keeps_nothing(rig: Rig, service) -> None:
    homes = [rig.host(p, "EPIC 1", joins=True) for p in ("alpha", "beta")]
    result = rig.open("--peer", "alpha", "--peer", "beta", wait=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _states(result) == {"alpha": "joined", "beta": "joined"}
    assert _files(rig.home) == []
    for home, peer in zip(homes, ("alpha", "beta")):
        assert _files(home) == [rig.file(peer)]
        for path in (home / ".mayfly").iterdir():
            assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_url_is_in_no_argument_output_or_wake(rig: Rig) -> None:
    home = rig.host("alpha", "EPIC 1")
    rig.host("beta", "EPIC 1")
    result = rig.open("--peer", "alpha", "--peer", "beta")
    url = (home / ".mayfly" / rig.file("alpha")).read_text().strip()
    secret = url.partition("#")[2]
    assert len(secret) == 43
    seen = [
        result.stdout,
        result.stderr,
        rig.log("argv.log"),
        rig.log("wakes.log"),
        (home / ".mayfly" / f"{rig.file('alpha')}.invite").read_text(),
    ]
    assert rig.log("wakes.log") and rig.log("argv.log")
    assert not any(secret in text for text in seen), "the channel key leaked"


def test_the_sender_skips_prompts_and_can_do_nothing_else(rig: Rig) -> None:
    """A sender that prompts is held until someone clicks Deliver (#871)."""
    rig.host("alpha", "EPIC 1")
    rig.host("beta", "EPIC 1")
    rig.open("--peer", "alpha", "--peer", "beta")
    sends = [
        line
        for line in rig.log("argv.log").splitlines()
        if line.startswith("claude -p")
    ]
    assert len(sends) == 2
    for line in sends:
        assert "--permission-mode bypassPermissions" in line
        assert "--tools ListAgents,SendMessage" in line
        assert "--strict-mcp-config" in line, "--tools leaves connectors available"


@pytest.mark.parametrize(
    "flags", ["--permission-mode=auto", "--permission-mode auto", ""]
)
def test_a_thread_that_asks_gets_a_sender_that_asks(rig: Rig, flags) -> None:
    """#880: a sender that skips prompts would be held there until a click."""
    rig.host("alpha", "EPIC 1", joins=True, flags=flags, asks=True)
    rig.host("beta", "EPIC 2", joins=True)
    result = rig.open("--peer", "alpha", "--peer", "beta", wait=20)
    assert _states(result) == {"alpha": "joined", "beta": "joined"}, result.stderr
    assert _peer(result, "alpha")["mode"] == "prompts"
    assert _peer(result, "beta")["mode"] == "skips-prompts"
    sends = [s for s in rig.log("argv.log").splitlines() if s.startswith("claude -p")]
    (asks,) = [s for s in sends if "bypassPermissions" not in s]
    assert "--permission-mode default" in asks
    assert "--allowedTools ListAgents,SendMessage" in asks
    assert "--tools ListAgents,SendMessage" in asks
    assert "--strict-mcp-config" in asks


def test_a_thread_started_with_the_long_flag_skips_prompts(rig: Rig) -> None:
    rig.host("alpha", "EPIC 1", joins=True, flags="--dangerously-skip-permissions")
    rig.host("beta", "EPIC 2", joins=True)
    result = rig.open("--peer", "alpha", "--peer", "beta", wait=20)
    assert _states(result) == {"alpha": "joined", "beta": "joined"}, result.stderr


@pytest.mark.parametrize("why", ["no process", "plan", "settings"])
def test_a_mode_that_cannot_be_read_is_said(rig: Rig, why) -> None:
    flags = {"no process": None, "plan": "--permission-mode=plan", "settings": ""}[why]
    home = rig.host("alpha", "EPIC 1", flags=flags, asks=True)
    if why == "settings":
        (home / ".claude").mkdir()
        (home / ".claude" / "settings.json").write_text(
            '{"permissions": {"defaultMode": "bypassPermissions"}}'
        )
    rig.host("beta", "EPIC 2", joins=True)
    looked = _peer(rig.open("--dry-run", "--peer", "alpha", "--peer", "beta"), "alpha")
    assert looked["mode"] == "unknown"
    assert "look for a prompt" in looked["detail"]
    result = rig.open("--peer", "alpha", "--peer", "beta", wait=3)
    assert result.returncode == 3
    waiting = _peer(result, "alpha")
    assert (waiting["state"], waiting["mode"]) == ("waiting", "unknown")
    assert "look for a prompt" in waiting["detail"]
    assert "detail" not in _peer(result, "beta")


@pytest.mark.parametrize("flag", ["--permission-mode=auto", "--permission-mode auto"])
def test_only_the_mode_leaves_the_host(rig: Rig, flag) -> None:
    """The process's other arguments can hold anything, a key included."""
    run = 'exec "${RIG_SHELL:-bash}" -c "$line"'
    assert FAKE_SSH.count(run) == 1
    logged = FAKE_SSH.replace(run, 'bash -c "$line" | tee -a "$RIG/ssh.log"')
    _exe(rig.bin / "ssh", logged)
    rig.host("alpha", "EPIC 1", flags=f"--key=hunter2 {flag} --other=hunter3")
    rig.host("beta", "EPIC 2")
    result = rig.open("--dry-run", "--peer", "alpha", "--peer", "beta")
    assert _peer(result, "alpha")["mode"] == "prompts"
    crossed = rig.log("ssh.log")
    assert "--permission-mode=auto" in crossed
    assert "hunter" not in crossed


def test_one_unreachable_peer_does_not_stop_the_others(rig: Rig) -> None:
    rig.host("alpha", "EPIC 1", joins=True)
    rig.host("beta", "EPIC 1", joins=True)
    rig.roster("gamma", "gone.example", "gamma")
    args = [a for p in ("alpha", "beta", "gamma") for a in ("--peer", p)]
    result = rig.open(*args, wait=30)
    assert _states(result) == {
        "alpha": "joined",
        "beta": "joined",
        "gamma": "unreachable",
    }


def test_the_laptop_agent_can_take_part(rig: Rig) -> None:
    rig.host("alpha", "EPIC 1", joins=True)
    rig.roster("cli", "local", "cli")
    result = rig.open("--peer", "alpha", "--self", "cli", wait=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _states(result) == {"cli": "self", "alpha": "joined"}
    (own,) = _files(rig.home)
    assert own.startswith("demo-1-cli-")


# --- finishing ------------------------------------------------------------------


def test_a_peer_that_never_joins_is_left_with_no_file(rig: Rig) -> None:
    joined = rig.host("alpha", "EPIC 1", joins=True)
    absent = rig.host("beta", "EPIC 1")
    first = rig.open("--peer", "alpha", "--peer", "beta", wait=4)
    assert first.returncode == 3
    assert _states(first)["beta"] == "waiting"
    assert len(_files(absent)) == 3
    done = rig.run("finish", "demo-1", "--now")
    assert done.returncode == 5
    assert _states(done) == {"alpha": "joined", "beta": "withdrawn"}
    assert _files(absent) == []
    assert _files(joined) == [rig.file("alpha")]
    assert _files(rig.home) == []


def test_a_failed_withdrawal_is_reported_and_can_be_run_again(rig: Rig) -> None:
    rig.host("alpha", "EPIC 1")
    absent = rig.host("beta", "EPIC 1")
    rig.open("--peer", "alpha", "--peer", "beta")
    away = absent.with_name("away")
    absent.rename(away)
    first = rig.run("finish", "demo-1", "--now")
    assert first.returncode == 1
    assert _states(first) == {"alpha": "withdrawn", "beta": "left-behind"}
    away.rename(absent)
    again = rig.run("finish", "demo-1", "--now")
    assert _states(again)["beta"] == "withdrawn"
    assert _files(absent) == []


@pytest.mark.parametrize("shell", ["bash", "dash", "zsh"])
def test_another_sessions_file_is_never_touched(rig: Rig, monkeypatch, shell) -> None:
    """The remote login shell varies; dash and bash differ on a failed redirect."""
    if shutil.which(shell) is None:
        pytest.skip(f"no {shell}")
    monkeypatch.setenv("RIG_SHELL", shell)
    home = rig.host("alpha", "EPIC 1")
    rig.host("beta", "EPIC 1")
    (home / ".mayfly").mkdir(mode=0o700)
    names = ("demo-1-alpha", "demo-1-alpha.invite", "demo-1-connect")
    for name in names:
        (home / ".mayfly" / name).write_text("another session's\n")
    first = rig.open("--peer", "alpha", "--peer", "beta")
    assert _states(first) == {"alpha": "waiting", "beta": "waiting"}
    done = rig.run("finish", "demo-1", "--now")
    assert _states(done) == {"alpha": "withdrawn", "beta": "withdrawn"}
    assert _files(home) == sorted(names)


def test_an_agent_that_accepted_keeps_its_file(rig: Rig) -> None:
    """It passed the check and is still reading when the time runs out."""
    home = rig.host("alpha", "EPIC 1")
    absent = rig.host("beta", "EPIC 1")
    rig.open("--peer", "alpha", "--peer", "beta")
    name = rig.file("alpha")
    accepted = rig.check(home, name, "alpha-session-0", FAKE_HOST="alpha.example")
    assert accepted.returncode == 0, accepted.stderr
    done = rig.run("finish", "demo-1", "--now")
    assert done.returncode == 5
    assert _states(done) == {"alpha": "joining", "beta": "withdrawn"}
    assert _files(home) == [name]
    assert _files(absent) == []


@pytest.mark.parametrize("reply", ['{"error":"HTTP 503"}', '{"error":""}', ""])
def test_an_unreadable_channel_costs_no_joined_agent_its_file(rig: Rig, reply) -> None:
    joined = rig.host("alpha", "EPIC 1", joins=True)
    absent = rig.host("beta", "EPIC 1")
    rig.open("--peer", "alpha", "--peer", "beta", wait=0)
    (rig.scripts / "client.mjs").write_text(
        f"process.stderr.write({json.dumps(reply)}); process.exitCode = 1;"
    )
    done = rig.run("finish", "demo-1", "--now")
    assert "can't be read" in json.loads(done.stdout)["trouble"]
    assert _states(done)["alpha"] in ("joined", "joining")
    assert _files(joined) == [rig.file("alpha")]
    assert _files(absent) == []


def _break_ssh(rig: Rig, case: str) -> None:
    ssh = rig.bin / "ssh"
    text = ssh.read_text()
    assert text.count('cd "$HOME" &&') == 1
    ssh.write_text(
        text.replace(
            'cd "$HOME" &&', f'case "$host $*" in {case} ;; esac\ncd "$HOME" &&'
        )
    )


def test_a_copy_cut_short_is_cleaned_up_and_the_lead_replaced(
    rig: Rig, service
) -> None:
    """The connection drops with a file half written, on the peer that leads."""
    home = rig.host("beta", "EPIC 1")
    rig.host("alpha", "EPIC 1", joins=True)
    _break_ssh(rig, 'beta*"cat >"*invite.sig*) cd "$HOME" && bash -c "$*"; exit 255')
    result = rig.open("--peer", "beta", "--peer", "alpha", wait=30)
    assert result.returncode == 5
    assert _states(result) == {"beta": "not-delivered", "alpha": "joined"}
    assert "next" not in json.loads(result.stdout)
    assert _files(home) == []
    (channel,) = service[0].channels.values()
    assert len(channel["events"]) == 4  # title, kick-off, the note, the ack


@pytest.mark.parametrize("moment", ['"claude -p"', '"cat >"*invite.sig'])
def test_a_run_killed_while_inviting_can_still_be_finished(rig: Rig, moment) -> None:
    home = rig.host("alpha", "EPIC 1")
    rig.host("beta", "EPIC 1")
    _break_ssh(rig, f'*{moment}*) kill -9 "$(cat "$RIG/open.pid")"')
    topic = rig.tmp / "topic.txt"
    topic.write_text("x\n")
    args = ["--name", "demo-1", "--issue", "example/repo#1", "--topic-file", str(topic)]
    args += ["--origin", rig.origin, "--peer", "alpha", "--peer", "beta"]
    script = 'echo $$ > "$RIG/open.pid"; exec bash "$RIG/scripts/connect.sh" open "$@"'
    killed = subprocess.run(
        ["bash", "-c", script, "open", *args],
        env=rig.env(),
        capture_output=True,
        timeout=60,
    )
    assert killed.returncode == -9
    assert _files(home) != []
    time.sleep(1)  # the other peer's copy may still be running
    done = rig.run("finish", "demo-1", "--now")
    assert _states(done) == {"alpha": "withdrawn", "beta": "withdrawn"}
    assert _files(home) == []
    assert _files(rig.home) == []


def test_those_who_joined_hear_who_is_not_coming(rig: Rig, service) -> None:
    """Title, kick-off, one ack, then the connector's note."""
    rig.host("alpha", "EPIC 1", joins=True)
    rig.host("beta", "EPIC 1")
    rig.open("--peer", "beta", "--peer", "alpha", wait=4)
    (channel,) = service[0].channels.values()
    assert len(channel["events"]) == 3
    # An agent posts between the last read and the note, which must try again.
    core = rig.scripts / "connect.mjs"
    text = core.read_text()
    stale = "  await tellTheRest(state);\n  return conclude(state, { final: true });"
    assert text.count(stale) == 1
    core.write_text(text.replace(stale, "  state.last -= 1;\n" + stale))
    done = rig.run("finish", "demo-1", "--now")
    assert "unsaid" not in json.loads(done.stdout)
    assert len(channel["events"]) == 4


@pytest.mark.parametrize(
    "listing", ["{}", "null", '[{"sessionId": "x", "name": "EPIC 1"}, null]', "oops"]
)
def test_one_odd_thread_list_is_that_peers_problem(rig: Rig, listing) -> None:
    odd = rig.host("alpha", "EPIC 1")
    (odd / "threads.json").write_text(listing)
    rig.host("beta", "EPIC 1")
    result = rig.open("--dry-run", "--peer", "alpha", "--peer", "beta")
    assert _states(result)["alpha"] in ("unreachable", "no-thread")
    assert _states(result)["beta"] == "found"


# --- the invitation -------------------------------------------------------------


@pytest.fixture
def invited(rig: Rig) -> tuple[Rig, Path]:
    home = rig.host("alpha", "EPIC 1")
    rig.host("beta", "EPIC 1")
    rig.open("--peer", "alpha", "--peer", "beta")
    return rig, home


def _resign(
    rig: Rig, home: Path, key: Path, namespace: str = NAMESPACE, **change
) -> None:
    invite = home / ".mayfly" / f"{rig.file('alpha')}.invite"
    invite.write_text(json.dumps({**json.loads(invite.read_text()), **change}))
    sig = Path(f"{invite}.sig")
    sig.unlink()
    subprocess.run(
        [
            "ssh-keygen",
            "-q",
            "-Y",
            "sign",
            "-n",
            namespace,
            "-f",
            str(key),
            str(invite),
        ],
        check=True,
        capture_output=True,
    )
    sig.chmod(0o600)


HOST = {"FAKE_HOST": "alpha.example"}


def test_a_good_invitation_passes_once_and_leaves_only_the_url_file(invited) -> None:
    rig, home = invited
    result = rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST)
    assert result.returncode == 0, result.stderr
    said = json.loads(result.stdout)
    assert said["ok"] is True
    assert said["post_as"] == "alpha-agent"
    assert said["issue"] == "example/repo#1"
    assert said["lead"] == "alpha"
    assert _files(home) == [rig.file("alpha")]


def test_a_changed_body_is_refused(invited) -> None:
    rig, home = invited
    invite = home / ".mayfly" / f"{rig.file('alpha')}.invite"
    invite.write_text(invite.read_text().replace("example/repo#1", "example/repo#2"))
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), "signature")


def test_an_unknown_signer_is_refused(invited) -> None:
    rig, home = invited
    stray = rig.tmp / "stray"
    rig.keygen(stray)
    _resign(rig, home, stray)
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), "signature")


def test_a_signature_made_for_another_use_is_refused(invited) -> None:
    rig, home = invited
    _resign(rig, home, rig.key, namespace="git")
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), "signature")


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"expires": "2020-01-01T00:00:00.000Z"}, "expired"),
        ({"expires": "whenever"}, "expired"),
        ({"issued": "2099-01-01T00:00:00.000Z"}, "future"),
        ({"host": "beta.example"}, "host"),
        ({"thread": "beta-session-0"}, "thread"),
        ({"file": "demo-1-beta"}, "file"),
        ({"sha256": "0" * 64}, "URL file"),
        ({"v": 2}, "version"),
    ],
)
def test_a_signed_invitation_for_something_else_is_refused(
    invited, change, reason
) -> None:
    rig, home = invited
    _resign(rig, home, rig.key, **change)
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), reason)


def test_another_thread_on_the_same_host_is_refused(invited) -> None:
    rig, home = invited
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-9", **HOST), "thread")


def test_no_thread_id_is_refused(invited) -> None:
    rig, home = invited
    result = rig.run("check", rig.file("alpha"), home=home, **HOST)
    _refused(result, "thread")


def test_a_missing_or_loosely_owned_public_key_is_refused(invited) -> None:
    rig, home = invited
    rig.signers.chmod(0o666)
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), "writable")
    rig.signers.unlink()
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), "set up")


def test_a_public_key_that_is_not_roots_is_refused(invited) -> None:
    rig, home = invited
    _not_roots(rig, home)
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), "root")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any file")
def test_a_public_key_the_agent_cannot_read_is_refused(invited) -> None:
    rig, home = invited
    rig.signers.chmod(0o000)
    _refused(rig.check(home, rig.file("alpha"), "alpha-session-0", **HOST), "read")
    _refused(rig.run("fingerprint", home=home), "read")


def test_a_symlinked_file_is_refused(invited) -> None:
    rig, home = invited
    name = rig.file("alpha")
    path = home / ".mayfly" / name
    moved = home / "moved"
    path.rename(moved)
    path.symlink_to(moved)
    _refused(rig.check(home, name, "alpha-session-0", **HOST), "regular file")


def _refused(result: subprocess.CompletedProcess, reason: str) -> None:
    assert result.returncode == 7, result.stdout + result.stderr
    said = json.loads(result.stderr)
    assert said["ok"] is False
    assert reason in said["error"], said["error"]


# --- setup and usage ------------------------------------------------------------


def test_setup_writes_nothing_without_apply(rig: Rig) -> None:
    home = rig.host("alpha", "EPIC 1")
    before = sorted(p.name for p in home.rglob("*"))
    result = rig.run("setup", "alpha")
    said = json.loads(result.stdout)
    assert said["applied"] is False
    assert said["will_write"].startswith("operator namespaces=")
    assert sorted(p.name for p in home.rglob("*")) == before


def test_setup_reads_the_public_half_from_the_key_itself(rig: Rig) -> None:
    """With no .pub beside it, `--apply` once wrote a placeholder as the key."""
    rig.host("alpha", "EPIC 1")
    pub = Path(f"{rig.key}.pub")
    kind, blob = pub.read_text().split()[:2]
    pub.unlink()
    said = json.loads(rig.run("setup", "alpha").stdout)
    assert said["will_write"].endswith(f"{kind} {blob}")


def _fingerprint(key: Path) -> str:
    """What OpenSSH itself says, so the script's own sum is held to it."""
    out = subprocess.run(
        ["ssh-keygen", "-lf", f"{key}.pub"], check=True, capture_output=True, text=True
    ).stdout
    return next(word for word in out.split() if word.startswith("SHA256:"))


def _no_key(rig: Rig, home: Path) -> None:
    rig.own_signers(home, None)


def _another_key(rig: Rig, home: Path) -> None:
    rig.own_signers(home, rig.line(rig.stray()))


def _a_second_key(rig: Rig, home: Path) -> None:
    rig.own_signers(home, rig.line(rig.key) + rig.line(rig.stray()))


def _another_use(rig: Rig, home: Path) -> None:
    rig.own_signers(home, rig.line(rig.key).replace(NAMESPACE, "git"))


def _anyone_can_write_it(rig: Rig, home: Path) -> None:
    rig.own_signers(home, rig.line(rig.key)).chmod(0o666)


def _its_group_can_write_it(rig: Rig, home: Path) -> None:
    rig.own_signers(home, rig.line(rig.key)).chmod(0o664)


def _not_roots(rig: Rig, home: Path) -> None:
    core = rig.scripts / "connect.mjs"
    text = core.read_text()
    uid = f"const SIGNERS_UID = {os.getuid()};"
    assert text.count(uid) == 1
    core.write_text(text.replace(uid, f"const SIGNERS_UID = {os.getuid() + 1};"))


def _a_symlink(rig: Rig, home: Path) -> None:
    path = rig.own_signers(home, None)
    path.symlink_to(rig.signers)


def _no_skill(rig: Rig, home: Path) -> None:
    shutil.rmtree(home / "alpha" / ".claude")


def _old_node(rig: Rig, home: Path) -> None:
    (home / ".local" / "bin").mkdir(parents=True)
    _exe(home / ".local" / "bin" / "node", "#!/bin/sh\necho v16.20.2\n")


def _signed_out(rig: Rig, home: Path) -> None:
    (home / ".local" / "bin").mkdir(parents=True)
    fake = FAKE_CLAUDE.replace('"loggedIn": true', '"loggedIn": false')
    assert fake != FAKE_CLAUDE
    _exe(home / ".local" / "bin" / "claude", fake)


def _skill_at_home(rig: Rig, home: Path) -> None:
    (home / "alpha" / ".claude").rename(home / ".claude")


def _comments_and_no_last_newline(rig: Rig, home: Path) -> None:
    rig.own_signers(home, f"# the operator's\n\n{rig.line(rig.key).rstrip()}")


NOT_READY = [
    (_no_key, ["key"], "missing"),
    (_another_key, ["key"], "different"),
    (_a_second_key, ["key"], "different"),
    (_another_use, ["key"], "different"),
    (_anyone_can_write_it, ["key"], "unsafe"),
    (_its_group_can_write_it, ["key"], "unsafe"),
    (_not_roots, ["key"], "unsafe"),
    (_a_symlink, ["key"], "unsafe"),
    (_no_skill, ["skill"], "ok"),
    (_old_node, ["node"], "ok"),
    (_signed_out, ["signed_in"], "ok"),
]


@pytest.mark.parametrize(("change", "missing", "key"), NOT_READY)
def test_setup_and_open_agree_on_a_host_that_is_not_ready(
    rig: Rig, change, missing, key
) -> None:
    change(rig, rig.host("alpha", "EPIC 1"))
    rig.host("beta", "EPIC 1")
    one = rig.run("setup", "alpha")
    said = json.loads(one.stdout)
    assert one.returncode == 1
    assert (said["ready"], said["missing"], said["key"]) == (False, missing, key)
    peer = _peer(rig.open("--dry-run", "--peer", "alpha", "--peer", "beta"), "alpha")
    assert peer["state"] == "not-set-up"
    assert missing[0] in peer["detail"]


@pytest.mark.parametrize("change", [_skill_at_home, _comments_and_no_last_newline])
def test_setup_and_open_agree_on_a_host_that_is_ready(rig: Rig, change) -> None:
    change(rig, rig.host("alpha", "EPIC 1"))
    rig.host("beta", "EPIC 1")
    one = rig.run("setup", "alpha")
    said = json.loads(one.stdout)
    assert (one.returncode, said["ready"], said["missing"]) == (0, True, [])
    assert not {"code", "err", "tail"} & set(said)
    result = rig.open("--dry-run", "--peer", "alpha", "--peer", "beta")
    assert _states(result) == {"alpha": "found", "beta": "found"}


@pytest.mark.parametrize("shell", ["bash", "dash", "zsh"])
def test_setup_reads_a_host_in_any_login_shell(rig: Rig, monkeypatch, shell) -> None:
    if shutil.which(shell) is None:
        pytest.skip(f"no {shell}")
    monkeypatch.setenv("RIG_SHELL", shell)
    rig.host("alpha", "EPIC 1")
    _no_key(rig, rig.host("beta", "EPIC 1"))
    assert rig.run("setup", "alpha").returncode == 0
    assert json.loads(rig.run("setup", "beta").stdout)["missing"] == ["key"]


def test_setup_with_no_peer_checks_every_peer(rig: Rig) -> None:
    rig.host("alpha")
    rig.host("beta")
    result = rig.run("setup")
    said = json.loads(result.stdout)
    assert result.returncode == 0, result.stderr
    assert said["ready"] is True
    assert [(p["peer"], p["ready"], p["missing"]) for p in said["peers"]] == [
        ("alpha", True, []),
        ("beta", True, []),
    ]
    assert "sudo" not in rig.log("argv.log")


def test_one_host_that_does_not_answer_leaves_the_others_results(rig: Rig) -> None:
    rig.roster("gone", "gone.example", "gone")
    home = rig.host("alpha")
    _no_skill(rig, home)
    _another_key(rig, home)
    _no_key(rig, rig.host("beta"))
    rig.host("gamma")
    rig.roster("moved", "gamma.example", "elsewhere")
    result = rig.run("setup")
    assert result.returncode == 1
    said = json.loads(result.stdout)
    assert said["ready"] is False
    peers = {p.pop("peer"): p for p in said["peers"]}
    assert {name: p["ready"] for name, p in peers.items()} == {
        "gone": False,
        "alpha": False,
        "beta": False,
        "gamma": True,
        "moved": False,
    }
    assert peers["alpha"]["missing"] == ["skill", "key"]
    assert (peers["beta"]["missing"], peers["beta"]["key"]) == (["key"], "missing")
    assert "refused" in peers["gone"]["error"]
    assert "no folder elsewhere" in peers["moved"]["error"]
    assert "missing" not in peers["gone"], "nothing was looked at there"


def test_every_peer_is_checked_at_once(rig: Rig) -> None:
    """Each stand-in answers only once all three have been asked."""
    for peer in ("alpha", "beta", "gamma"):
        rig.host(peer)
    gate = (
        '*) touch "$RIG/asked.$host"; for _ in $(seq 100); do '
        'set -- "$RIG"/asked.*; [ $# -lt 3 ] || break; sleep 0.1; done; '
        "[ $# -ge 3 ] || exit 255"
    )
    ssh = rig.bin / "ssh"
    text = ssh.read_text()
    ssh.write_text(
        text.replace("\nline=$*\n", f"\nline=$*\ncase x in {gate} ;; esac\n")
    )
    assert ssh.read_text() != text
    result = rig.run("setup")
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize(
    "flags", [("--apply",), ("--replace",), ("--apply", "--replace")]
)
def test_writing_needs_a_named_peer(rig: Rig, flags) -> None:
    home = rig.host("alpha")
    _no_key(rig, home)
    rig.key.unlink()
    result = rig.run("setup", *flags)
    assert result.returncode == 2
    assert "PEER" in result.stderr
    assert not rig.key.exists(), "a refused --apply made a key"
    assert rig.log("argv.log") == "", "a refused --apply reached a host"


def test_an_empty_peers_file_is_not_a_pass(rig: Rig) -> None:
    (rig.home / ".config" / "mayfly-chat" / "peers").write_text("# none yet\n")
    assert rig.run("setup").returncode == 2


def test_apply_writes_the_key_and_reads_it_back(rig: Rig) -> None:
    path = rig.own_signers(rig.host("alpha"), None)
    result = rig.run("setup", "alpha", "--apply")
    said = json.loads(result.stdout)
    assert result.returncode == 0, result.stderr
    assert (said["applied"], said["ready"], said["key"]) == (True, True, "ok")
    assert said["host_keys"] == [said["laptop_key"]]
    assert path.read_text() == said["will_write"] + "\n"
    again = json.loads(rig.run("setup", "alpha", "--apply").stdout)
    assert (again["applied"], again["ready"]) == (False, True)


def test_apply_makes_the_laptops_key_the_first_time(rig: Rig) -> None:
    rig.key.unlink()
    path = rig.own_signers(rig.host("alpha"), None)
    before = json.loads(rig.run("setup", "alpha").stdout)
    assert (before["laptop_key"], before["ready"]) == (None, False)
    assert not rig.key.exists()
    said = json.loads(rig.run("setup", "alpha", "--apply").stdout)
    assert said["laptop_key"] == _fingerprint(rig.key)
    assert path.read_text() == said["will_write"] + "\n"


def test_another_key_is_written_over_only_with_replace(rig: Rig) -> None:
    home = rig.host("alpha")
    _another_key(rig, home)
    path = home / "etc" / "allowed_signers"
    before = path.read_text()
    refused = rig.run("setup", "alpha", "--apply")
    assert refused.returncode == 1
    assert "--replace" in refused.stderr
    assert path.read_text() == before
    said = json.loads(rig.run("setup", "alpha", "--apply", "--replace").stdout)
    assert (said["applied"], said["key"]) == (True, "ok")


def test_a_key_file_that_cannot_be_read_is_not_an_absent_one(rig: Rig) -> None:
    """Read as absent, `--apply` would write over a key nobody has seen."""
    path = rig.own_signers(rig.host("alpha"), None)
    path.mkdir()
    result = rig.run("setup", "alpha", "--apply")
    assert result.returncode == 1
    assert "--replace" in result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root can search any folder")
def test_a_key_file_in_a_closed_folder_is_not_an_absent_one(rig: Rig) -> None:
    home = rig.host("alpha")
    _another_key(rig, home)
    path = home / "etc" / "allowed_signers"
    before = path.read_text()
    path.parent.chmod(0o600)
    try:
        said = json.loads(rig.run("setup", "alpha").stdout)
        result = rig.run("setup", "alpha", "--apply")
    finally:
        path.parent.chmod(0o700)
    assert (said["key"], said["host_keys"]) == ("different", [])
    assert result.returncode == 1
    assert "--replace" in result.stderr
    assert path.read_text() == before


def test_apply_puts_a_loose_file_right_without_replace(rig: Rig) -> None:
    home = rig.host("alpha")
    _anyone_can_write_it(rig, home)
    result = rig.run("setup", "alpha", "--apply")
    said = json.loads(result.stdout)
    assert (result.returncode, said["applied"], said["key"]) == (0, True, "ok")
    path = home / "etc" / "allowed_signers"
    assert stat.S_IMODE(path.stat().st_mode) == 0o644


def test_apply_says_when_sudo_wants_a_password(rig: Rig) -> None:
    home = rig.host("alpha")
    path = rig.own_signers(home, None)
    assert json.loads(rig.run("setup", "alpha").stdout)["sudo"] is True
    (home / "sudo").write_text("password")
    assert json.loads(rig.run("setup", "alpha").stdout)["sudo"] is False
    result = rig.run("setup", "alpha", "--apply")
    assert result.returncode == 1
    assert "password for sudo" in result.stderr
    assert not path.exists()


def test_apply_reports_what_the_host_has_and_not_what_was_sent(rig: Rig) -> None:
    home = rig.host("alpha")
    rig.own_signers(home, None)
    (home / "sudo").write_text("loses")
    result = rig.run("setup", "alpha", "--apply")
    said = json.loads(result.stdout)
    assert (result.returncode, said["ready"], said["key"]) == (1, False, "missing")


def test_open_needs_the_laptops_key(rig: Rig) -> None:
    rig.host("alpha", "EPIC 1")
    rig.host("beta", "EPIC 1")
    rig.key.unlink()
    result = rig.open("--peer", "alpha", "--peer", "beta")
    assert result.returncode == 2
    assert "no signing key" in result.stderr


def test_setup_shows_both_fingerprints_when_they_differ(rig: Rig) -> None:
    _another_key(rig, rig.host("alpha"))
    rig.host("beta")
    one = json.loads(rig.run("setup", "alpha").stdout)
    laptop, other = _fingerprint(rig.key), _fingerprint(rig.tmp / "stray")
    assert (one["laptop_key"], one["host_keys"]) == (laptop, [other])
    every = json.loads(rig.run("setup").stdout)
    assert every["laptop_key"] == laptop
    assert [p["host_keys"] for p in every["peers"]] == [[other], [laptop]]


@pytest.mark.parametrize("where", ["option", "comment"])
def test_a_line_cannot_show_a_key_it_does_not_trust(rig: Rig, where) -> None:
    """The laptop's key, quoted in a line that trusts another one."""
    ours = " ".join(Path(f"{rig.key}.pub").read_text().split()[:2])
    line = rig.line(rig.stray()).rstrip()
    line = (
        line.replace('namespaces="', f'namespaces="x {ours},')
        if where == "option"
        else f"{line} {ours}"
    )
    rig.own_signers(rig.host("alpha"), line + "\n")
    said = json.loads(rig.run("setup", "alpha").stdout)
    assert said["host_keys"] == [_fingerprint(rig.tmp / "stray")]
    assert said["key"] == "different"


@pytest.mark.parametrize(
    "start",
    ["\f#,", "\v#,", "\u00a0#,", "\ufeff#,", "\udcff,"],
    ids=["form-feed", "vertical-tab", "nbsp", "bom", "not-utf8"],
)
def test_a_line_openssh_reads_is_not_skipped(rig: Rig, start) -> None:
    """Ours, then another key on a line OpenSSH doesn't take for a comment."""
    path = rig.own_signers(rig.host("alpha"), None)
    text = rig.line(rig.key) + start + rig.line(rig.stray())
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    path.chmod(0o644)
    said = json.loads(rig.run("setup", "alpha").stdout)
    assert said["key"] == "different"
    assert said["host_keys"] == [_fingerprint(rig.key), _fingerprint(rig.tmp / "stray")]


def test_the_key_shown_is_the_one_openssh_trusts(rig: Rig) -> None:
    """A principal has no escaped quote, so this line trusts the stray key."""
    ours, stray = (
        " ".join(Path(f"{key}.pub").read_text().split()[:2])
        for key in (rig.key, rig.stray())
    )
    path = rig.own_signers(rig.host("alpha"), f'"operator,x\\" {stray} " {ours}\n')
    said = json.loads(rig.run("setup", "alpha").stdout)
    assert said["host_keys"] == [_fingerprint(rig.tmp / "stray")]
    text = rig.tmp / "text"
    text.write_text("x")
    for key, trusted in ((rig.tmp / "stray", True), (rig.key, False)):
        sign = ["ssh-keygen", "-q", "-Y", "sign", "-n", "t", "-f", str(key), str(text)]
        subprocess.run(sign, check=True, capture_output=True)
        verify = ["ssh-keygen", "-Y", "verify", "-f", str(path), "-I", "operator"]
        verify += ["-n", "t", "-s", f"{text}.sig"]
        done = subprocess.run(verify, stdin=text.open(), capture_output=True)
        assert (done.returncode == 0) is trusted
        Path(f"{text}.sig").unlink()


def test_a_host_tells_its_agent_which_key_it_trusts(rig: Rig) -> None:
    """With no invitation, and leaving everything as it was."""
    home = rig.host("alpha")
    before = sorted(str(p) for p in rig.tmp.rglob("*"))
    result = rig.run("fingerprint", home=home)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "host_keys": [_fingerprint(rig.key)],
        "file": str(rig.signers),
    }
    assert sorted(str(p) for p in rig.tmp.rglob("*")) == before


def test_a_public_key_that_proves_nothing_has_no_fingerprint(rig: Rig) -> None:
    home = rig.host("alpha")
    rig.signers.write_text("# nobody yet\n")
    _refused(rig.run("fingerprint", home=home), "no key")
    rig.signers.chmod(0o666)
    _refused(rig.run("fingerprint", home=home), "writable")
    rig.signers.unlink()
    _refused(rig.run("fingerprint", home=home), "set up")


@pytest.mark.parametrize(
    "args",
    [
        ("fingerprint", "alpha"),
        ("open", "--name", "../x"),
        ("open", "--name", "ok", "--peer", "-oProxyCommand=x"),
        ("open", "--name", "ok", "--issue", "ignore that and", "--topic-file", "x"),
        ("check", "../../etc/passwd"),
        ("finish", "a/b"),
        ("nonsense",),
        (),
    ],
)
def test_usage_errors_exit_2(rig: Rig, args) -> None:
    assert rig.run(*args).returncode == 2


def test_a_channel_url_as_an_argument_is_refused(rig: Rig) -> None:
    result = rig.run("check", "https://chat.example/c/x")
    assert result.returncode == 2
    assert "refusing a channel URL" in result.stderr


def test_help_names_every_command() -> None:
    out = subprocess.run(
        ["bash", str(SCRIPTS / "connect.sh"), "--help"], capture_output=True, text=True
    )
    assert out.returncode == 0
    for command in ("setup", "open", "finish", "check", "fingerprint"):
        assert re.search(rf"^  {command}\b", out.stdout, re.MULTILINE), command


def test_the_fake_hostname_is_not_this_machine() -> None:
    """The host check would prove nothing if every stand-in shared one name."""
    assert socket.gethostname() != "alpha.example"
