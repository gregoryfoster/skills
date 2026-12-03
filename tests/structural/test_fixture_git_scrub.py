"""A fixture's git commands scrub every repo-local `GIT_*`, not only `GIT_DIR` (#725).

docs/STYLE.md's rule was "a repo-creating git command must scrub `GIT_DIR`"
(#189). An adopter's wrapper tests, run under a pre-commit hook, scrubbed
`GIT_DIR` and still wrote the real checkout's index: the hook had exported
`GIT_INDEX_FILE`, and the fixture's `git add` followed it. The commit then
failed with `invalid object ... Error building trees`.

Measured here with a real pre-commit hook in a throwaway repo, so a git that
changes what it exports turns this red instead of leaving the rule stale:

- `commit -a` from a main checkout exports an absolute `GIT_INDEX_FILE` and,
  on current git, no `GIT_DIR`, so a `GIT_DIR` scrub does nothing there;
- from a linked worktree both are exported, absolute.

`TestTheRulesScrubHoldsUnderAHook` runs a fixture inside that hook with the
variables docs/STYLE.md's template drops, then checks the outer commit landed
intact. `TestNoFixtureScrubsByName` refuses a fixture in tests/ that drops
`GIT_DIR` by name and leaves `GIT_INDEX_FILE` in place.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
STYLE = REPO_ROOT / "docs" / "STYLE.md"
HEADING = "## A repo-creating git command must scrub"


def _env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        env=_env(),
        capture_output=True,
        text=True,
        timeout=60,
    )


def _ok(repo: Path, *args: str) -> str:
    r = _git(repo, *args)
    assert r.returncode == 0, f"git {' '.join(args)}: {r.stderr}"
    return r.stdout


def _outer(tmp_path: Path, hook_body: str) -> Path:
    """A repo whose pre-commit hook runs `hook_body`, and a linked worktree."""
    repo = tmp_path / "outer"
    repo.mkdir()
    _ok(repo, "init", "-q")
    _ok(repo, "config", "user.email", "t@example.com")
    _ok(repo, "config", "user.name", "t")
    # The caller's global core.hooksPath would bypass .git/hooks.
    _ok(repo, "config", "core.hooksPath", str(repo / ".git" / "hooks"))
    (repo / "a.txt").write_text("base\n")
    _ok(repo, "add", "a.txt")
    _ok(repo, "commit", "-qm", "base")
    _ok(repo, "worktree", "add", "-q", str(tmp_path / "linked"))
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + hook_body)
    hook.chmod(0o755)
    return repo


def _commit_a(checkout: Path) -> subprocess.CompletedProcess:
    """`git commit -a`, as an operator types it, with nothing inherited."""
    (checkout / "a.txt").write_text(f"edited in {checkout.name}\n")
    return _git(checkout, "commit", "-qam", "edit")


CHECKOUTS = ["outer", "linked"]


class TestWhatACommitHookExports:
    @pytest.fixture
    def exported(self, tmp_path):
        out = tmp_path / "env"
        body = f'{{ env | grep "^GIT_" || true; echo ---; }} >>"{out}"\n'
        repo = _outer(tmp_path, body)

        def run(name: str) -> dict:
            out.write_text("")
            r = _commit_a(tmp_path / name)
            assert r.returncode == 0, r.stderr
            lines = out.read_text().split("---")[0].splitlines()
            return dict(line.split("=", 1) for line in lines if "=" in line)

        return run, repo

    def test_commit_a_from_the_main_checkout_exports_an_absolute_index(self, exported):
        run, _ = exported
        env = run("outer")
        assert os.path.isabs(env["GIT_INDEX_FILE"]), env
        # No GIT_DIR from a main checkout: a GIT_DIR-only scrub drops nothing.
        assert "GIT_DIR" not in env, env

    def test_a_linked_worktree_exports_both_absolute(self, exported):
        run, _ = exported
        env = run("linked")
        assert os.path.isabs(env["GIT_INDEX_FILE"]), env
        assert os.path.isabs(env["GIT_DIR"]), env

    def test_every_variable_it_exports_that_names_a_repo_is_local(self, exported):
        """git's own list covers what a hook hands down."""
        run, _ = exported
        local = set(
            subprocess.check_output(
                ["git", "rev-parse", "--local-env-vars"], env=_env(), text=True
            ).split()
        )
        for name in CHECKOUTS:
            env = run(name)
            for var in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
                if var in env:
                    assert var in local, var


def _template() -> str:
    text = STYLE.read_text()
    start = text.index(HEADING)
    section = text[start : text.index("\n## ", start + 1)]
    (block,) = re.findall(r"```sh\n(.*?)```", section, re.S)
    return block


def _scrubbed_names() -> list[str]:
    """What the rule's template drops: `-u NAME`s, or git's own list."""
    block = _template()
    names = re.findall(r"-u (GIT_\w+)", block)
    if "--local-env-vars" in block:
        names += subprocess.check_output(
            ["git", "rev-parse", "--local-env-vars"], env=_env(), text=True
        ).split()
    assert names, f"docs/STYLE.md's template drops nothing:\n{block}"
    return sorted(set(names))


class TestTheRulesScrubHoldsUnderAHook:
    """The adopter's fixture: a throwaway repo, `add`, `commit`, in a hook."""

    def _fixture_body(self, tmp_path: Path) -> str:
        unset = " ".join(f"-u {n}" for n in _scrubbed_names())
        fx = tmp_path / "fixture"
        return (
            f'fx="{fx}"; rm -rf "$fx"; mkdir -p "$fx"\n'
            'echo fixture >"$fx/f.txt"\n'
            f'env {unset} git -C "$fx" init -q\n'
            f'env {unset} git -C "$fx" add f.txt\n'
            f'env {unset} git -C "$fx" -c user.email=f@f -c user.name=f '
            "-c commit.gpgsign=false commit -qm fixture\n"
        )

    @pytest.mark.parametrize("checkout", CHECKOUTS)
    def test_the_outer_commit_lands_intact(self, tmp_path, checkout):
        repo = _outer(tmp_path, self._fixture_body(tmp_path))
        where = tmp_path / checkout
        r = _commit_a(where)
        assert r.returncode == 0, (
            f"the outer commit failed: the fixture, scrubbing only "
            f"{_scrubbed_names()}, wrote the real index.\n{r.stderr}"
        )
        files = _ok(where, "ls-tree", "-r", "--name-only", "HEAD").split()
        assert files == ["a.txt"], files
        assert _ok(where, "show", "HEAD:a.txt") == f"edited in {checkout}\n"
        assert _git(repo, "fsck", "--no-progress").returncode == 0
        assert _ok(where, "status", "--porcelain") == ""

    def test_the_template_itself_runs_in_the_hook(self, tmp_path):
        """The block as written, with `$tmpdir` set, under `commit -a`."""
        body = f'tmpdir="{tmp_path / "tmpl"}"; mkdir -p "$tmpdir"\n' + _template()
        _outer(tmp_path, body)
        r = _commit_a(tmp_path / "outer")
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "tmpl" / ".git").is_dir()


# A scrub that drops GIT_DIR by name: a Python tuple or list, a `.pop` or a
# shell `-u`. Each must also drop GIT_INDEX_FILE; the prefix form
# (`not k.startswith("GIT_")`) is the reference and never matches.
NAMED = re.compile(
    r"""not\ in\ [(\[][^)\]]*["']GIT_DIR["']   # k not in ("GIT_DIR", ...)
      | \.pop\(\s*["']GIT_DIR["']                # env.pop("GIT_DIR")
      | -u\ GIT_DIR\b[^\n]*                      # env -u GIT_DIR ...
    """,
    re.X,
)


def _statement(text: str, start: int) -> str:
    """From the match to the end of its logical line (a `\\` continues it)."""
    end = start
    while True:
        nl = text.find("\n", end)
        if nl == -1:
            return text[start:]
        if text[nl - 1] != "\\" and text.count("(", start, nl) <= text.count(
            ")", start, nl
        ):
            return text[start:nl]
        end = nl + 1


class TestNoFixtureScrubsByName:
    def test_tests_drop_the_index_with_git_dir(self):
        offenders = []
        for path in sorted((REPO_ROOT / "tests").rglob("*")):
            if path.suffix not in (".py", ".sh", ".bash", ".bats"):
                continue
            if path == Path(__file__) or "fixtures" in path.parts:
                continue
            text = path.read_text(errors="replace")
            for m in NAMED.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                if _in_docstring(text, m.start()):
                    continue
                if "GIT_INDEX_FILE" not in _statement(text, m.start()):
                    offenders.append(f"{path.relative_to(REPO_ROOT)}:{line}")
        assert not offenders, (
            "these scrub GIT_DIR by name and leave GIT_INDEX_FILE, which a "
            "commit hook exports (docs/STYLE.md, #725). Drop every GIT_*:\n  "
            + "\n  ".join(offenders)
        )

    def test_the_template_drops_the_index(self):
        assert "GIT_INDEX_FILE" in _scrubbed_names()


def _in_docstring(text: str, pos: int) -> bool:
    """Inside a triple-quoted string: an odd count of quotes before it."""
    return text.count('"""', 0, pos) % 2 == 1
