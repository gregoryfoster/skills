"""patching-hosts: which directives an install changes (#849).

`install-due.sh --check` exited 1 on broker after a skill bump whose timer
differed in four lines of comments, and nothing said so: `changed` names a
unit whose bytes differ. Both of that template's changes since it shipped
were in comments alone. Both installers go through `_unit-lib.sh`, so both
now say, under `directives`, what differs in each unit `changed` names.

What this file pins, for both installers:

- names of the directives that differ, `[]` where only comments or blank
  lines do, `null` where the unit isn't installed, `{}` with nothing changed;
- `changed` and the exit code are as they were: 1 on any difference;
- names only, never a value: a unit edited by hand may hold a secret, and a
  wrapped base64 one ends in `=`, as an assignment's name does. So a name is
  printed only where the rendered unit has it, and is `?` otherwise;
- a line that's no directive is a difference (`?`), never "none", and so is
  a carriage return or a NUL, which systemd ends a line at: a directive
  after one sits inside a comment to anything that reads lines by LF.
"""

import json
import subprocess
from pathlib import Path

import pytest

from tests.structural.patching_hosts_rig import SKILL, clean_env, skill_copy

UNITS = "etc/systemd/system"
KNOBS = {
    "due": (
        "class production\nposture scheduled\nwindow Mon 23:00-05:00\n"
        "[host web-1]\npatch-due 01ARZ3NDEKTSV4RRFFQ69G5FAV\n"
    ),
    "report": (
        "class production\nposture automatic\n[host web-1]\n"
        "report web-1 https://inventory.example/api /etc/patching-hosts/key\n"
    ),
}
AT: dict[str, Path] = {}


@pytest.fixture(scope="module", autouse=True)
def _outside_a_worktree(tmp_path_factory):
    AT["scripts"] = skill_copy(tmp_path_factory) / "scripts"
    yield
    AT.clear()


class Installed:
    def __init__(self, tmp: Path, job: str):
        self.tmp, self.job = tmp, job
        self.service = f"patching-hosts-{job}.service"
        self.timer = f"patching-hosts-{job}.timer"
        self.knob = tmp / "repo" / ".skills" / "patching-hosts"
        self.knob.parent.mkdir(parents=True)
        self.knob.write_text(KNOBS[job])

    def __call__(self, *args: str, rc: int = 0) -> dict:
        cmd = ["bash", str(AT["scripts"] / f"install-{self.job}.sh")]
        cmd += ["--host", "web-1", "--config", str(self.knob)]
        cmd += ["--root", str(self.tmp / "root"), *args]
        r = subprocess.run(
            cmd, capture_output=True, text=True, env=clean_env(), cwd=self.tmp
        )
        assert r.returncode == rc, f"exit {r.returncode}\n{r.stdout}\n{r.stderr}"
        self.stderr = r.stderr
        return json.loads(r.stdout)

    def edit(self, unit: str, old: str, new: str) -> None:
        p = self.tmp / "root" / UNITS / unit
        text = p.read_text()
        assert old in text
        p.write_text(text.replace(old, new, 1))


@pytest.fixture(params=["due", "report"])
def install(tmp_path, request) -> Installed:
    return Installed(tmp_path, request.param)


def test_a_unit_not_installed_is_null_and_nothing_changed_is_empty(install):
    both = {install.service: None, install.timer: None}
    assert install("--check", rc=1)["directives"] == both
    assert install()["directives"] == both
    assert install("--check")["directives"] == {}
    assert install()["directives"] == {}


@pytest.mark.parametrize(
    "old, new",
    [
        ("[Timer]\n", "# an older comment\n[Timer]\n"),
        ("[Timer]\n", "\n\n; another\n[Timer]\n"),
        ("[Timer]\n", "[Timer]\n   # indented\n"),
        ("WantedBy=timers.target", "WantedBy = timers.target  "),
        ("WantedBy=timers.target", "WantedBy=\\\n# inside\ntimers.target"),
    ],
    ids=["comment", "blank-and-semicolon", "indented", "spaces", "continued"],
)
def test_comments_alone_change_no_directive(install, old, new):
    install()
    install.edit(install.timer, old, new)
    out = install("--check", rc=1)
    assert out["changed"] == [install.timer]
    assert out["directives"] == {install.timer: []}
    assert "only comments" in install.stderr
    # An install says the same of what it wrote.
    assert install()["directives"] == {install.timer: []}
    assert install("--check")["changed"] == []


@pytest.mark.parametrize(
    "old, new, names",
    [
        ("\nOnCalendar=", "\nOnCalendar=Mon ", ["Timer.OnCalendar"]),
        ("WantedBy=timers.target", "", ["Install.WantedBy"]),
        ("[Timer]\n", "[Timer]\nOnCalendar=\n", ["Timer.OnCalendar"]),
        ("[Install]\n", "[Service]\n", ["?", "Install.WantedBy"]),
        ("[Timer]\n", "[Timer]\nhunter2\n", ["Timer.?"]),
        ("[Timer]\n", "[Timer]\nhunter2 x=1\n", ["Timer.?"]),
        ("[Timer]\n", "[Timer]\nUnit=hunter2.service\n", ["Timer.?"]),
        ("[Timer]\n", "[Timer]\nhunter2=\n", ["Timer.?"]),
        ("[Timer]\n", "[hunter2]\nA=b\n[Timer]\n", ["?"]),
        ("[Timer]\n", "# x\rOnCalendar=hourly\n[Timer]\n", ["?"]),
        ("[Timer]\n", "# x\0OnCalendar=hourly\n[Timer]\n", ["?"]),
        ("[Timer]\n", "[Timer]\n#x \\\nUnit=hunter2.service\n", ["Timer.?"]),
    ],
    ids=[
        "value",
        "gone",
        "reset-first",
        "section",
        "no-directive",
        "odd-name",
        "added",
        "padded-secret",
        "section-secret",
        "after-a-carriage-return",
        "after-a-nul",
        "after-a-comments-backslash",
    ],
)
def test_a_directive_that_differs_is_named_without_its_value(install, old, new, names):
    install()
    install.edit(install.timer, old, new)
    out = install("--check", rc=1)
    assert out["changed"] == [install.timer]
    assert sorted(out["directives"][install.timer]) == sorted(names)
    assert "only comments" not in install.stderr
    assert "hunter2" not in json.dumps(out) + install.stderr


def test_a_continued_line_keeps_the_space_systemd_joins_it_with(install):
    # `--host \` then `web-1` is one thing; `--config=\` then a path is two
    # arguments to systemd, and one in the unit it's compared with.
    install.knob = install.knob.with_name("a=b")
    install.knob.write_text(KNOBS[install.job])
    install()
    install.edit(install.service, "/a=b", "/a=\\\nb")
    out = install("--check", rc=1)
    assert out["directives"] == {install.service: ["Service.ExecStart"]}


def test_a_masked_unit_isnt_called_uninstalled(install):
    install()
    p = install.tmp / "root" / UNITS / install.timer
    p.unlink()
    p.symlink_to("/dev/null")
    names = install("--check", rc=1)["directives"][install.timer]
    assert "Timer.OnCalendar" in names


def test_each_unit_says_its_own(install):
    install()
    install.edit(install.timer, "[Timer]\n", "# x\n[Timer]\n")
    install.edit(install.service, "PrivateTmp=yes", "PrivateTmp=no")
    out = install("--check", rc=1)
    assert out["directives"] == {
        install.service: ["Service.PrivateTmp"],
        install.timer: [],
    }
    assert "only comments" not in install.stderr


def test_a_unit_edited_past_recognition_is_never_none(install):
    install()
    (install.tmp / "root" / UNITS / install.timer).write_text("edited by hand\n")
    names = install("--check", rc=1)["directives"][install.timer]
    assert "?" in names and "Timer.OnCalendar" in names


@pytest.mark.parametrize("job", ["due", "report"])
def test_help_names_directives(job):
    script = SKILL / "scripts" / f"install-{job}.sh"
    out = subprocess.run(
        ["bash", str(script), "--help"], capture_output=True, text=True, check=True
    ).stdout
    assert "directives" in out
