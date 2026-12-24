"""The guard's copied tests, run by a commit hook in a linked worktree (#869).

Git exports `GIT_DIR` to a hook in a linked worktree, and not in the primary
checkout. With `GIT_DIR` set and no `GIT_WORK_TREE`, `git rev-parse
--show-toplevel` answers the current directory, so a copied test that asked
from its own directory got `<worktree>/tests/a11y` as the repo root:
`test_a11y_cli.py` ran every command from there (exit 127), and
`test_a11y_static.py` found no template. Both failed at every commit made in a
linked worktree, which is where every cohort repo works.

`GIT_INDEX_FILE`, which a hook gets in both checkouts, is the other half: it
names the index being committed, so `ls-files` must still see it. `git commit
<path>` builds a temporary index, and only that one holds the commit's files.

Each case makes a real commit through a real pre-commit hook that runs the
copied tests with pytest from the checkout's root.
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
CHECKOUTS = ("primary", "linked")

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the pty case needs POSIX")

CONFTEST = """\
import pytest

@pytest.fixture
def a11y_template_paths():
    return ["templates/"]

@pytest.fixture
def a11y_static_allow():
    return {}

@pytest.fixture
def a11y_cli_commands():
    return {"tool": ["bash", "scripts/tool.sh"]}

@pytest.fixture
def a11y_cli_skip():
    return {}
"""

HOOK = """\
#!/bin/sh
echo "GIT_DIR=${{GIT_DIR-unset}} GIT_INDEX_FILE=${{GIT_INDEX_FILE-unset}}"
exec "{python}" -m pytest -q -p no:cacheprovider -p no:xdist {tests}
"""

GOOD = '<label for="q">Search</label><input id="q">\n'
BAD = '<input id="q">\n'


def _env(tmp: Path) -> dict:
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env = nested_pytest_env(tmp, base)
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    for who in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{who}_NAME"] = "t"
        env[f"GIT_{who}_EMAIL"] = "t@example.invalid"
    return env


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=_env(cwd.parent),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert not check or r.returncode == 0, r.stdout + r.stderr
    return r


def _checkout(tmp_path: Path, where: str, *tests: str) -> Path:
    """A repo with the copied tests committed and the hook on, and the
    checkout named: the primary one, or a linked worktree of it."""
    main = tmp_path / "main"
    a11y = main / "tests" / "a11y"
    a11y.mkdir(parents=True)
    for name in ("a11y_html.py", "test_a11y_static.py", "test_a11y_cli.py"):
        shutil.copy(GUARD / name, a11y / name)
    (a11y / "conftest.py").write_text(CONFTEST)
    (main / "scripts").mkdir()
    (main / "scripts" / "tool.sh").write_text("echo 'Usage: tool'\n")
    (main / "templates").mkdir()
    (main / "templates" / "base.html").write_text(GOOD)
    _git(main, "init", "-q", "-b", "main")
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "-m", "init")
    hook = main / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    paths = " ".join(f"tests/a11y/{t}" for t in tests)
    hook.write_text(HOOK.format(python=sys.executable, tests=paths))
    hook.chmod(0o755)
    if where == "primary":
        return main
    _git(main, "worktree", "add", "-q", "-b", "topic", str(tmp_path / "linked"))
    return tmp_path / "linked"


def _commit(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    r = _git(cwd, "commit", "-m", "x", *args, check=False)
    r.out = r.stdout + r.stderr
    return r


@pytest.mark.parametrize("where", CHECKOUTS)
@pytest.mark.parametrize("name", ["test_a11y_cli.py", "test_a11y_static.py"])
def test_a_copied_test_passes_in_the_commit_hook(tmp_path, where, name):
    co = _checkout(tmp_path, where, name)
    (co / "note.txt").write_text("x\n")
    _git(co, "add", "note.txt")
    r = _commit(co)
    assert r.returncode == 0, r.out
    assert "1 passed" in r.out, r.out
    # The rig is the condition reported: only the linked worktree's hook has it.
    assert ("GIT_DIR=unset" in r.out) == (where == "primary"), r.out


@pytest.mark.parametrize("where", CHECKOUTS)
def test_a_staged_template_is_swept_before_it_is_committed(tmp_path, where):
    co = _checkout(tmp_path, where, "test_a11y_static.py")
    (co / "templates" / "new.html").write_text(BAD)
    _git(co, "add", "templates/new.html")
    r = _commit(co)
    assert r.returncode != 0, r.out
    assert "templates/new.html:1 control-name" in r.out, r.out


@pytest.mark.parametrize("where", CHECKOUTS)
def test_the_index_read_is_the_one_being_committed(tmp_path, where):
    """`git commit <path>` commits from a temporary index holding HEAD plus
    that path. A template staged beside it isn't in this commit, so it isn't
    swept; one named by the commit is, though `.git/index` alone would say
    the same of both."""
    co = _checkout(tmp_path, where, "test_a11y_static.py")
    (co / "templates" / "later.html").write_text(BAD)
    (co / "note.txt").write_text("x\n")
    _git(co, "add", "templates/later.html", "note.txt")
    r = _commit(co, "note.txt")
    assert r.returncode == 0, r.out
    r = _commit(co, "templates/later.html")
    assert r.returncode != 0 and "templates/later.html:1" in r.out, r.out
