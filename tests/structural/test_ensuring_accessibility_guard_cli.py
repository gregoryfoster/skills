"""The CLI tier: `test_a11y_cli.py`, copied unedited (#790 release 2).

Decision 6. For each `[project.scripts]` entry, and each command the drafted
conftest lists, it runs `--help` twice:

- **piped** (not a terminal, colour-capable `TERM`): no `\\x1b[` and no `\\r`,
  since a redraw off a terminal is noise in a log or a screen reader;
- **under a pty with `NO_COLOR=1`**: no `\\x1b[`. Click 8.5.1 doesn't read
  `NO_COLOR` (its `should_strip_ansi` checks isatty only), so a Click CLI that
  styles its help fails here until it passes `color=False` (#790
  correction 5).

Each case is exercised in a throwaway project: a command that colours
unconditionally fails both, one that honours `NO_COLOR` and the terminal
passes, and a project with no command at all fails rather than passing empty.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
GUARD = REPO_ROOT / "skills" / "ensuring-accessibility" / "assets" / "guard"

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the pty case needs POSIX")

ALWAYS = """\
import sys
print("\\x1b[1mUsage:\\x1b[0m tool [OPTIONS]")
"""

POLITE = """\
import os, sys
color = sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
print(("\\x1b[1mUsage:\\x1b[0m" if color else "Usage:") + " tool [OPTIONS]")
"""

TTY_ONLY = """\
import sys
print(("\\x1b[1mUsage:\\x1b[0m" if sys.stdout.isatty() else "Usage:") + " tool [OPTIONS]")
"""

REDRAW = """\
import sys
sys.stdout.write("working...\\rdone      \\n")
"""

CONFTEST = """\
import sys
import pytest

@pytest.fixture
def a11y_cli_commands():
    return {COMMANDS}

@pytest.fixture
def a11y_cli_skip():
    return {SKIP}
"""


def _project(
    tmp_path: Path, tools: dict, scripts: dict | None = None, skip=None
) -> Path:
    proj = tmp_path / "proj"
    a11y = proj / "tests" / "a11y"
    a11y.mkdir(parents=True)
    shutil.copy(GUARD / "test_a11y_cli.py", a11y / "test_a11y_cli.py")
    commands = {}
    for name, body in tools.items():
        (proj / f"{name}.py").write_text(body)
        commands[name] = [sys.executable, str(proj / f"{name}.py")]
    conf = CONFTEST.replace("{COMMANDS}", repr(commands)).replace(
        "{SKIP}", repr(skip or {})
    )
    (a11y / "conftest.py").write_text(conf)
    lines = ["[project]", 'name = "proj"', 'version = "0"']
    if scripts:
        lines += ["", "[project.scripts]"] + [
            f'{k} = "{v}"' for k, v in scripts.items()
        ]
    (proj / "pyproject.toml").write_text("\n".join(lines) + "\n")
    return proj


def _pytest(proj: Path) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env = nested_pytest_env(proj.parent, base)
    for k in ("NO_COLOR", "FORCE_COLOR", "CLICOLOR_FORCE"):
        env.pop(k, None)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:xdist",
            "tests/a11y/test_a11y_cli.py",
        ],
        cwd=proj,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def test_a_command_that_honours_no_color_and_the_terminal_passes(tmp_path):
    r = _pytest(_project(tmp_path, {"polite": POLITE}))
    assert r.returncode == 0, r.stdout + r.stderr


def test_unconditional_colour_fails_both_cases(tmp_path):
    r = _pytest(_project(tmp_path, {"always": ALWAYS}))
    assert r.returncode == 1
    assert "always: piped" in r.stdout and "always: NO_COLOR under a pty" in r.stdout


def test_colour_on_a_terminal_that_ignores_no_color_fails_the_pty_case(tmp_path):
    r = _pytest(_project(tmp_path, {"ttyonly": TTY_ONLY}))
    assert r.returncode == 1
    assert "ttyonly: NO_COLOR under a pty" in r.stdout
    assert "ttyonly: piped" not in r.stdout


def test_a_carriage_return_redraw_off_a_terminal_fails(tmp_path):
    r = _pytest(_project(tmp_path, {"redraw": REDRAW}))
    assert r.returncode == 1 and "redraw: piped" in r.stdout and "\\r" in r.stdout


def test_project_scripts_are_found_and_run(tmp_path):
    proj = _project(tmp_path, {}, scripts={"mytool": "mytool_mod:main"})
    (proj / "mytool_mod.py").write_text(
        "def main():\n    print('\\x1b[31mred\\x1b[0m')\n    return 0\n"
    )
    r = _pytest(proj)
    assert r.returncode == 1 and "mytool: piped" in r.stdout


def test_a_skipped_script_needs_a_reason_and_is_not_run(tmp_path):
    proj = _project(
        tmp_path,
        {"polite": POLITE},
        scripts={"mytool": "mytool_mod:main"},
        skip={"mytool": "a daemon with no --help (#9)"},
    )
    (proj / "mytool_mod.py").write_text("def main():\n    print('\\x1b[31m')\n")
    r = _pytest(proj)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_command_that_does_not_answer_help_fails(tmp_path):
    r = _pytest(_project(tmp_path, {"broken": "import sys\nsys.exit(3)\n"}))
    assert r.returncode == 1 and "broken" in r.stdout and "exit 3" in r.stdout


def test_no_command_at_all_fails_rather_than_passing_empty(tmp_path):
    r = _pytest(_project(tmp_path, {}))
    assert r.returncode == 1 and "no command" in r.stdout
