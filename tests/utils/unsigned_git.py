"""Fixture commits never sign, whatever the caller's git config says (#546).

The suite's fixture repos commit with the caller's git config, so they used to
inherit `commit.gpgsign=true` wherever the caller set it. In a cloud session
every fixture commit then went through the session's signing helper, which
leaked a file descriptor per call: five full runs exhausted it, and from then
on every commit in the session failed, the session's own included. Locally a
signing setup that prompts, or needs an agent, would stall the suite.

Why `HOME`, and not something narrower:

- `GIT_CONFIG_GLOBAL` / `GIT_CONFIG_*` never reach most fixtures: they scrub
  `GIT_*` from the environment they hand git (#189).
- A `-c commit.gpgsign=false` at each fixture commit misses the commits the
  scripts under test make themselves (install-hook, install-cadence,
  skills-submodule-update, ...), and there are over 200 sites in test code.
- `HOME` survives every scrub, and git reads `~/.gitconfig` after
  `$XDG_CONFIG_HOME/git/config`, so a value set there wins over both.

So `isolate` points `HOME` at a directory that mirrors the real one entry by
entry, through symlinks, so a test that reads `HOME` sees the same content.
Only `.gitconfig` differs: it includes the caller's own global config, then
turns signing off. If the caller set `GIT_CONFIG_GLOBAL`, that file is the one
included, and the variable is repointed at the new config, so a fixture that
does not scrub `GIT_*` gets the same answer as one that does.

It runs once per session tree: xdist workers and nested pytest runs inherit
the isolated `HOME` and the marker below, and leave both alone.

The mirror also carries a test identity, set after the include, and the real
global config is watched (#759). A throwaway identity, `t <t@e.x>`, once
replaced the workstation's own in `~/.gitconfig`, and a month of commits went
unattributed. A write through `git config --global` from inside the suite
lands in the mirror's `.gitconfig`, which `restore` removes. A fixture that
commits without an identity of its own gets the test one instead of the
caller's, so it no longer depends on whatever identity is ambient, and it
still commits on a Linux host with none (#667). `isolate` snapshots the real
files: `~/.gitconfig`, the XDG `git/config` (the mirror links `.config`
through) and a caller's `GIT_CONFIG_GLOBAL`. `changes` compares them at the
end, so a write that went around the mirror fails the session by name.

Two things #759 proposed are deliberately not done here:

- **`GIT_CONFIG_GLOBAL` stays unset unless the caller set it.** Most fixtures
  scrub `GIT_*`, so it would not reach them, and `HOME` already covers every
  child. Set always, it would override a test that hands git its own `HOME`
  with a `.gitconfig` in it without scrubbing.
- **No `GIT_CONFIG_NOSYSTEM`.** The system config is root's to write, so it
  is not this hazard, and a variable that scrubbed fixtures drop would make
  them read different config from the ones that keep it.
"""

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

MARKER = "SKILLS_TESTS_REAL_HOME"
UNSIGNED = """\
[commit]
\tgpgSign = false
[tag]
\tgpgSign = false
\tforceSignAnnotated = false
[push]
\tgpgSign = false
"""
# After the include, so it wins over the caller's own (#759).
IDENTITY_NAME = "skills-tests"
IDENTITY_EMAIL = "skills-tests@example.invalid"
IDENTITY = f"""\
[user]
\tname = {IDENTITY_NAME}
\temail = {IDENTITY_EMAIL}
"""


def _quoted(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass
class Isolation:
    root: Path
    saved: dict = field(default_factory=dict)  # name -> value, None if unset
    # The real global config files as they were: path -> snapshot (#759).
    watched: dict = field(default_factory=dict)


def _snapshot(path: Path) -> tuple:
    """What a file is, for a before/after comparison: absent, a link and its
    target, or a file's bytes. A link's target file is read through it."""
    try:
        link = os.readlink(path) if path.is_symlink() else None
    except OSError:
        link = None
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        data = None
    except OSError as err:
        data = f"unreadable: {err.strerror}"
    return (link, data)


def _watched_paths(real: Path, environ) -> list[Path]:
    xdg = environ.get("XDG_CONFIG_HOME") or str(real / ".config")
    paths = [real / ".gitconfig", Path(xdg) / "git" / "config"]
    if environ.get("GIT_CONFIG_GLOBAL"):
        paths.append(Path(environ["GIT_CONFIG_GLOBAL"]))
    return list(dict.fromkeys(paths))


def isolate(environ=os.environ) -> Isolation | None:
    """Point `environ`'s HOME at an unsigned mirror; None if nothing to do.

    Nothing to do means no HOME, or a parent session already isolated this
    one.
    """
    if MARKER in environ or not environ.get("HOME"):
        return None
    real = Path(environ["HOME"])
    source = environ.get("GIT_CONFIG_GLOBAL") or str(real / ".gitconfig")
    done = Isolation(Path(tempfile.mkdtemp(prefix="skills-tests-home-")))
    home = done.root / "home"
    home.mkdir()
    # A HOME it can't list mirrors nothing but still gets the unsigned config:
    # signing off matters more than a test reading HOME (CR 1588).
    try:
        entries = list(real.iterdir()) if real.is_dir() else []
    except OSError:
        entries = []
    for entry in entries:
        if entry.name != ".gitconfig":
            (home / entry.name).symlink_to(entry)
    # A missing include is silently skipped by git, which is the right answer
    # for a caller with no global config.
    (home / ".gitconfig").write_text(
        f"[include]\n\tpath = {_quoted(source)}\n" + UNSIGNED + IDENTITY
    )
    for path in _watched_paths(real, environ):
        done.watched[path] = _snapshot(path)
    for name in (MARKER, "HOME", "GIT_CONFIG_GLOBAL"):
        done.saved[name] = environ.get(name)
    environ[MARKER] = str(real)
    environ["HOME"] = str(home)
    if "GIT_CONFIG_GLOBAL" in environ:
        environ["GIT_CONFIG_GLOBAL"] = str(home / ".gitconfig")
    return done


def restore(done: Isolation | None, environ=os.environ) -> None:
    """Undo `isolate`: put the environment back, remove the mirror, never its
    targets."""
    if done is None:
        return
    for name, value in done.saved.items():
        if value is None:
            environ.pop(name, None)
        else:
            environ[name] = value
    # Unlink the mirror's own links first, so nothing below can follow one
    # into the real HOME; whatever a test created there goes with the root.
    home = done.root / "home"
    if home.is_dir():
        for entry in home.iterdir():
            if entry.is_symlink():
                entry.unlink()
    shutil.rmtree(done.root, ignore_errors=True)


def _identity(data: bytes) -> str:
    """`name <email>` as a config file's own text sets it, read by git."""
    with tempfile.NamedTemporaryFile(prefix="gitconfig-") as copy:
        copy.write(data)
        copy.flush()
        values = []
        for key in ("user.name", "user.email"):
            values.append(
                subprocess.run(
                    ["git", "config", "--file", copy.name, "--get", key],
                    capture_output=True,
                    text=True,
                    env={
                        k: v for k, v in os.environ.items() if not k.startswith("GIT_")
                    },
                ).stdout.strip()
                or "(unset)"
            )
    return f"{values[0]} <{values[1]}>"


def changes(done: Isolation | None) -> list[str]:
    """Lines naming each watched global config file the session changed, and
    where its old content was saved; empty when nothing changed (#759)."""
    if done is None:
        return []
    lines = []
    for path, before in done.watched.items():
        after = _snapshot(path)
        if after == before:
            continue
        (link0, data0), (link1, data1) = before, after
        if data0 is None:
            what = "created"
        elif data1 is None:
            what = "removed"
        elif link0 != link1:
            what = f"its link now points at {link1!r}, not {link0!r}"
        else:
            what = "its content changed"
        lines.append(f"{path}: {what}")
        if isinstance(data0, bytes):
            fd, saved = tempfile.mkstemp(prefix="gitconfig-before-tests-")
            with os.fdopen(fd, "wb") as out:
                out.write(data0)
            lines.append(f"  its content before the session is saved at {saved}")
            lines.append(f"  identity before: {_identity(data0)}")
        if isinstance(data1, bytes):
            lines.append(f"  identity now:    {_identity(data1)}")
    return lines
