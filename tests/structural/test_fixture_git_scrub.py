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

import importlib.util
import os
import re
import shutil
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
            # --no-verify: a global core.hooksPath hook must not fail it (CR 3571).
            f'env {unset} git -C "$fx" -c user.email=f@f -c user.name=f '
            "commit -q --no-verify -m fixture\n"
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

    @pytest.mark.parametrize("checkout", CHECKOUTS)
    def test_the_template_itself_runs_in_the_hook(self, tmp_path, checkout):
        """The block as written, with `$tmpdir` set, under `commit -a`. The
        linked worktree is the case a scrub-less template fails (CR 3564)."""
        body = f'tmpdir="{tmp_path / "tmpl"}"; mkdir -p "$tmpdir"\n' + _template()
        repo = _outer(tmp_path, body)
        r = _commit_a(tmp_path / checkout)
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "tmpl" / ".git").is_dir()
        email = _git(repo, "config", "--local", "user.email").stdout.strip()
        assert email == "t@example.com", "the template configured the outer repo"

    def test_the_template_passes_shellcheck(self, tmp_path):
        """Copied into skills/*/scripts/, it must pass TestShellcheck (CR 3566)."""
        if shutil.which("shellcheck") is None:
            pytest.skip("shellcheck not installed")
        script = "#!/usr/bin/env bash\ntmpdir=$1\n" + _template()
        r = subprocess.run(
            ["shellcheck", "--severity=style", "-"],
            input=script,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r.returncode == 0, r.stdout


# A scrub that drops GIT_DIR by name, in the shapes a fixture writes it. It
# is a tripwire for tests/, not a proof: a git call that scrubs nothing at
# all never matches. The prefix form (`not k.startswith("GIT_")`) is the
# reference and never matches.
_Q = r"""["']GIT_DIR["']"""
NAMED = re.compile(
    rf"""\bin\s*[(\[{{][^)\]}}]*{_Q}      # (not) in ("GIT_DIR", ...), [..], {{..}}
      | !=\s*{_Q}                             # k != "GIT_DIR"
      | \.pop\(\s*{_Q}                         # env.pop("GIT_DIR")
      | \bdel\s+\w+\[\s*{_Q}                   # del env["GIT_DIR"]
      | -u\s+GIT_DIR\b                         # env -u GIT_DIR
      | ["']-u["']\s*,\s*{_Q}                  # ["env", "-u", "GIT_DIR"]
      | \bunset\b[^\n]*\bGIT_DIR\b              # unset GIT_DIR
    """,
    re.X,
)
NEAR = 3  # lines either side that may drop GIT_INDEX_FILE with it


def _offending_lines(text: str, python: bool) -> list[int]:
    """1-based lines that drop GIT_DIR by name with no GIT_INDEX_FILE near."""
    lines = text.splitlines()
    out, quote = [], None
    for i, line in enumerate(lines):
        code = line.strip()
        in_doc = quote is not None
        if python:
            for q in ('"""', "'''"):
                if quote in (None, q) and code.count(q) % 2 == 1:
                    quote = None if quote == q else q
            if in_doc or code.startswith(('"""', "'''")):
                continue
        if code.startswith("#") or not NAMED.search(line):
            continue
        window = lines[max(0, i - NEAR) : i + NEAR + 1]
        if not any("GIT_INDEX_FILE" in w for w in window):
            out.append(i + 1)
    return out


SHAPES = [
    ('env = {k: v for k, v in e.items() if k not in ("GIT_DIR", "X")}', True),
    ('env = {k: v for k, v in e.items() if k not in {"GIT_DIR", "X"}}', True),
    ('run(["env", "-u", "GIT_DIR", "git", "init"])', True),
    ('del env["GIT_DIR"]', True),
    ('env.pop("GIT_DIR", None)', True),
    ('env = {k: v for k, v in e.items() if k != "GIT_DIR"}', True),
    ('for k in ("GIT_DIR", "GIT_WORK_TREE"):\n    env.pop(k)', True),
    ("unset GIT_DIR GIT_WORK_TREE", True),
    ("env -u GIT_INDEX_FILE -u GIT_DIR git init", False),
    ('env.pop("GIT_DIR", None)\nenv.pop("GIT_INDEX_FILE", None)', False),
    ("# env -u GIT_DIR is not enough", False),
    ('"""\nenv -u GIT_DIR, the old rule\n"""', False),
    ("'''\nenv -u GIT_DIR, the old rule\n'''", False),
    ('env = {k: v for k, v in e.items() if not k.startswith("GIT_")}', False),
    ('env["GIT_DIR"] = gitdir', False),
]


class TestNoFixtureScrubsByName:
    @pytest.mark.parametrize("snippet,flagged", SHAPES)
    def test_the_scan_reads_each_shape(self, snippet, flagged):
        assert bool(_offending_lines(snippet, python=True)) is flagged, snippet

    def test_tests_drop_the_index_with_git_dir(self):
        offenders = []
        for path in sorted((REPO_ROOT / "tests").rglob("*")):
            if path.suffix not in (".py", ".sh", ".bash", ".bats"):
                continue
            if path == Path(__file__) or "fixtures" in path.parts:
                continue
            text = path.read_text(errors="replace")
            for n in _offending_lines(text, python=path.suffix == ".py"):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{n}")
        assert not offenders, (
            "these scrub GIT_DIR by name and leave GIT_INDEX_FILE, which a "
            "commit hook exports (docs/STYLE.md, #725). Drop every GIT_*:\n  "
            + "\n  ".join(offenders)
        )

    def test_the_template_drops_the_index(self):
        assert "GIT_INDEX_FILE" in _scrubbed_names()


# --- Scripts that read another checkout (#740) -------------------------------
#
# Under a hook, a script asking git about another checkout (the primary, a
# candidate root) must not answer from the hook's index. Each scrub that drops
# GIT_DIR by name drops GIT_INDEX_FILE with it.

SCRIPT_DIRS = ["skills/*/scripts", "scripts", ".claude/hooks"]
TYPESAFE = [
    REPO_ROOT / "scripts" / "_typesafe.py",
    REPO_ROOT / "skills" / "coordinating-epics" / "scripts" / "_typesafe.py",
    REPO_ROOT / "skills" / "curating-context" / "scripts" / "_typesafe.py",
]


class TestNoScriptKeepsTheIndex:
    def test_scripts_drop_the_index_with_git_dir(self):
        offenders = []
        for pattern in SCRIPT_DIRS:
            for top in sorted(REPO_ROOT.glob(pattern)):
                for path in sorted(top.rglob("*")):
                    if not path.is_file() or path.suffix not in ("", ".py", ".sh"):
                        continue
                    try:
                        text = path.read_text()
                    except UnicodeDecodeError:
                        continue
                    for n in _offending_lines(text, python=path.suffix == ".py"):
                        offenders.append(f"{path.relative_to(REPO_ROOT)}:{n}")
        assert not offenders, (
            "these drop GIT_DIR by name and keep GIT_INDEX_FILE, so under a "
            "hook a read of another checkout consults the hook's index (#740):"
            "\n  " + "\n  ".join(offenders)
        )

    @pytest.mark.parametrize(
        "path", TYPESAFE, ids=lambda p: str(p.relative_to(REPO_ROOT))
    )
    def test_typesafe_git_answers_from_the_checkout_it_names(
        self, path, tmp_path, monkeypatch
    ):
        """`_git` asks the primary checkout; an inherited index is not its.

        `_typesafe` sends only `rev-parse`, `worktree list` and `config`, which
        read no index, so this pins the scrub with `ls-files` rather than a
        failure anyone saw (CR 3575)."""
        repo = tmp_path / "repo"
        repo.mkdir()
        _ok(repo, "init", "-q")
        (repo / "a.txt").write_text("a\n")
        _ok(repo, "add", "a.txt")
        foreign = tmp_path / "foreign-index"
        foreign.write_bytes(b"not an index")
        spec = importlib.util.spec_from_file_location(f"_ts_{id(path)}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setenv("GIT_INDEX_FILE", str(foreign))
        r = module._git(["ls-files", "--error-unmatch", "a.txt"], str(repo))
        assert r is not None and r[0] == 0, r
