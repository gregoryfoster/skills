"""A Python project one directory down reaches the review, and only it (#914).

`detect-stack.sh` reads the root's pyproject.toml, so a repo whose project
sits at `service/`, with nothing at the root, was reviewed without its
FastAPI reference and nothing said so. `detect-stack.sh --nested` adds one
`nested<TAB><name><TAB><dir>` line per finding, and `gather-context.sh` loads
from it. Three things are held here:

- **Only a repo with no root pyproject.toml is searched.** A client package
  beside a root project isn't what that repo serves.
- **Only the repo's own projects count**: tracked, not a submodule, not a
  dot-directory, not a directory named for vendored code.
- **The ship gate never asks.** Its checks run at the root, and its
  `Detected:` line sends the agent to a reference per `framework <name>`.

No API calls. The gate's and the review's tools are gate_fakes' fakes.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural.reviewing_code_fixtures import (
    FOLDED,
    clean_env,
    git,
    make_repo,
    run,
    stack,
)
from tests.utils.skill_loader import SKILLS_DIR

SCRIPT = SKILLS_DIR / "shipping-work" / "scripts" / "detect-stack.sh"
GATE = SKILLS_DIR / "shipping-work" / "scripts" / "pre-ship.sh"
DOC_CHECK = SKILLS_DIR / "shipping-work" / "scripts" / "doc-check.sh"

PYTHON = "references/stack-python.md"
FASTAPI = "references/stack-fastapi.md"
CLICK = "references/stack-click.md"


def _project(deps: str = "", tail: str = "") -> str:
    return f'[project]\nname = "svc"\ndependencies = [{deps}]\n{tail}'


FASTAPI_TOML = _project('"fastapi>=0.110"')
CLICK_TOML = _project('"click>=8"')


def _write(repo: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    return repo


def _track(repo: Path, files: dict[str, str]) -> None:
    _write(repo, files)
    git(repo, "add", "-A")


def _run(repo: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env={**clean_env(), **env},
    )


def _lines(repo: Path, *args: str, **env: str) -> list[str]:
    result = _run(repo, *args, **env)
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


class TestTheDetector:
    @pytest.mark.parametrize(
        ("files", "want"),
        [
            ({"pyproject.toml": FASTAPI_TOML}, ["fastapi"]),
            ({"pyproject.toml": CLICK_TOML}, ["click"]),
            (
                {"pyproject.toml": FASTAPI_TOML, "uv.lock": "version = 1\n"},
                ["uv", "fastapi"],
            ),
            ({"pyproject.toml": _project(tail="\n[tool.uv]\n")}, ["uv"]),
            ({"pyproject.toml": _project()}, []),
        ],
        ids=["fastapi", "click", "uv-lock", "tool-uv", "neither"],
    )
    def test_the_roots_rules_one_directory_down(self, repo, files, want):
        _track(repo, {f"service/{rel}": text for rel, text in files.items()})
        assert _lines(repo, "--nested") == [f"nested\t{n}\tservice" for n in want]

    def test_every_project_found_is_named(self, repo):
        _track(
            repo,
            {
                "api/pyproject.toml": FASTAPI_TOML,
                "my tool/pyproject.toml": CLICK_TOML,
            },
        )
        assert _lines(repo, "--nested") == [
            "nested\tfastapi\tapi",
            "nested\tclick\tmy tool",
        ]

    def test_a_directory_named_like_the_listers_last_record(self, repo):
        """git's status ends the listing as a `status N` record."""
        _track(repo, {"status 1/pyproject.toml": FASTAPI_TOML})
        assert _lines(repo, "--nested") == ["nested\tfastapi\tstatus 1"]

    def test_a_nested_uv_workspace_reads_its_members(self, repo):
        """#552's rule, from the project's own directory."""
        ws = '\n[tool.uv.workspace]\nmembers = ["packages/*"]\n'
        _track(
            repo,
            {
                "service/pyproject.toml": _project(tail=ws),
                "service/packages/api/pyproject.toml": FASTAPI_TOML,
            },
        )
        assert _lines(repo, "--nested") == [
            "nested\tuv\tservice",
            "nested\tfastapi\tservice",
        ]

    def test_one_projects_workspace_does_not_leak_into_the_next(self, repo):
        """Each directory is read afresh: `a`'s unreadable members say nothing
        about `b`."""
        ws = '\n[tool.uv.workspace]\nmembers = ["none/*"]\n'
        _track(
            repo,
            {
                "a/pyproject.toml": _project(tail=ws),
                "b/pyproject.toml": CLICK_TOML,
            },
        )
        result = _run(repo, "--nested")
        assert result.stdout.splitlines() == [
            "nested\tuv\ta",
            "nested\tundetermined\ta",
            "nested\tclick\tb",
        ]
        assert "undetermined" in result.stderr and " a/" in result.stderr

    @pytest.mark.parametrize("root", [FASTAPI_TOML, _project()])
    def test_a_root_pyproject_ends_the_search(self, repo, root):
        """A client package beside a root project isn't what the repo serves,
        even when the root names no framework."""
        _track(
            repo,
            {
                "pyproject.toml": root,
                "client/pyproject.toml": FASTAPI_TOML,
                "client/uv.lock": "version = 1\n",
            },
        )
        assert _lines(repo, "--nested") == _lines(repo)

    @pytest.mark.parametrize(
        "directory",
        [
            ".old",
            "a/b",
            "vendor",
            "vendored",
            "third_party",
            "third-party",
            "node_modules",
            "skills-vendor",
        ],
    )
    def test_a_directory_that_is_not_the_repos_project(self, repo, directory):
        _track(repo, {f"{directory}/pyproject.toml": FASTAPI_TOML})
        assert _lines(repo, "--nested") == []

    @pytest.mark.parametrize("ignored", [False, True], ids=["untracked", "ignored"])
    def test_a_project_git_does_not_track(self, repo, ignored):
        if ignored:
            _track(repo, {".gitignore": "service/\n"})
        _write(repo, {"service/pyproject.toml": FASTAPI_TOML})
        assert _lines(repo, "--nested") == []

    def test_a_tracked_project_missing_from_the_tree(self, repo):
        _track(repo, {"service/pyproject.toml": FASTAPI_TOML})
        (repo / "service" / "pyproject.toml").unlink()
        assert _lines(repo, "--nested") == []

    def test_a_submodule_is_its_own_repos_to_review(self, repo, tmp_path):
        src = tmp_path / "svc-src"
        src.mkdir()
        git(src, "init", "-q", "-b", "main")
        _track(src, {"pyproject.toml": FASTAPI_TOML})
        git(src, "commit", "-q", "-m", "state")
        git(
            repo,
            *("-c", "protocol.file.allow=always"),
            *("submodule", "add", "-q", str(src), "service"),
        )
        assert (repo / "service" / "pyproject.toml").is_file()
        assert _lines(repo, "--nested") == []

    @pytest.mark.parametrize(
        "setting",
        [
            "GIT_LITERAL_PATHSPECS",
            "GIT_GLOB_PATHSPECS",
            "GIT_NOGLOB_PATHSPECS",
            "GIT_ICASE_PATHSPECS",
        ],
    )
    def test_a_hooks_pathspec_setting_changes_nothing(self, repo, setting):
        """CR 1861, CR 2005: git exports these to the hooks it runs."""
        _track(
            repo,
            {
                "service/pyproject.toml": FASTAPI_TOML,
                "other/PYPROJECT.TOML": CLICK_TOML,
            },
        )
        assert _lines(repo, "--nested", **{setting: "1"}) == [
            "nested\tfastapi\tservice"
        ]

    def test_a_directory_name_cannot_forge_a_line(self, repo):
        """A newline or tab in a name stays inside its own line, quoted."""
        name = "x\nframework\tfastapi"
        _track(repo, {f"{name}/pyproject.toml": CLICK_TOML})
        (line,) = _lines(repo, "--nested")
        assert line.startswith("nested\tclick\t")
        assert line.count("\t") == 2

    def test_a_failing_listing_is_exit_2_not_none(self, repo, tmp_path):
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir()
        (fakebin / "git").write_text(
            '#!/bin/sh\ncase " $* " in *pyproject.toml*)'
            ' echo "fatal: index broken" >&2; exit 128;; esac\n'
            f'exec "{shutil.which("git")}" "$@"\n'
        )
        (fakebin / "git").chmod(0o755)
        path = f"{fakebin}{os.pathsep}{os.environ['PATH']}"
        result = _run(repo, "--nested", PATH=path)
        assert result.returncode == 2, result.stdout
        assert "git ls-files failed (exit 128)" in result.stderr
        assert _run(repo, PATH=path).returncode == 0

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
    def test_an_unreadable_project_is_exit_2_naming_it(self, repo):
        _track(repo, {"service/pyproject.toml": FASTAPI_TOML})
        toml = repo / "service" / "pyproject.toml"
        toml.chmod(0)
        try:
            result = _run(repo, "--nested")
        finally:
            toml.chmod(0o644)
        assert result.returncode == 2, result.stdout
        assert "service/pyproject.toml is not readable" in result.stderr

    def test_without_the_flag_nothing_is_printed(self, repo):
        """What every other reader of this script sees."""
        _track(
            repo,
            {
                "service/pyproject.toml": FASTAPI_TOML,
                "service/uv.lock": "version = 1\n",
            },
        )
        assert _lines(repo) == []

    def test_help_names_the_flag_and_its_line(self, tmp_path):
        result = _run(tmp_path, "--help")
        assert result.returncode == 0
        assert "[--nested]" in result.stdout
        assert "nested uv|fastapi|click|undetermined <dir>" in result.stdout


class TestTheReview:
    @staticmethod
    def _review(tmp_path: Path, extra: dict[str, str], shape: str = "none"):
        repo = make_repo(tmp_path, shape, extra=extra)
        r, calls = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        lines = stack(r.stdout)
        loads = [ln.split("\t", 1)[1] for ln in lines if ln.startswith("load\t")]
        return lines, loads, calls

    def test_a_nested_fastapi_project_loads_its_references(self, tmp_path):
        """#914's report."""
        lines, loads, calls = self._review(
            tmp_path,
            {
                "service/pyproject.toml": FASTAPI_TOML,
                "service/uv.lock": "version = 1\n",
            },
        )
        assert loads == [PYTHON, FASTAPI]
        assert "nested\tfastapi\tservice" in lines
        assert not any("nothing detected" in ln for ln in lines)
        # uv runs where the root is a uv project, and this one isn't.
        assert not [c for c in calls if c.startswith("uv ")], calls

    def test_each_framework_found_loads_once(self, tmp_path):
        lines, loads, _ = self._review(
            tmp_path,
            {
                "api/pyproject.toml": FASTAPI_TOML,
                "tool/pyproject.toml": CLICK_TOML,
                "web/pyproject.toml": FASTAPI_TOML,
            },
        )
        assert loads == [PYTHON, FASTAPI, CLICK]
        for want in ("fastapi\tapi", "click\ttool", "fastapi\tweb"):
            assert f"nested\t{want}" in lines

    @pytest.mark.parametrize("tail", ["\n[tool.uv]\n", "\n[tool.uv.workspace]\n"])
    def test_a_nested_uv_project_with_no_framework(self, tmp_path, tail):
        _, loads, _ = self._review(
            tmp_path, {"worker/pyproject.toml": _project(tail=tail)}
        )
        assert loads == [PYTHON]

    @pytest.mark.parametrize("shape", ["click", "uv-service"])
    def test_a_root_project_decides_alone(self, tmp_path, shape):
        """A FastAPI client one level down adds nothing beside a root."""
        lines, loads, _ = self._review(
            tmp_path, {"client/pyproject.toml": FASTAPI_TOML}, shape
        )
        assert FASTAPI not in loads
        assert not any(ln.startswith("nested") for ln in lines)

    def test_the_references_say_when_they_load(self):
        """Each says so in its first lines, and a `nested` line is a way in."""
        for ref, line in (
            ("stack-python.md", "`nested`"),
            ("stack-fastapi.md", "`nested fastapi <dir>`"),
            ("stack-click.md", "`nested click <dir>`"),
        ):
            text = (SKILLS_DIR / "reviewing-code" / "references" / ref).read_text()
            assert line in text.split("\n## ", 1)[0], ref


class TestTheGateIsUnchanged:
    """These held before #914 too: the gate runs a project at the root, and a
    nested one supplies its own scripts/pre-ship.sh."""

    NESTED = {
        "service/pyproject.toml": FASTAPI_TOML,
        "service/uv.lock": "version = 1\n",
    }

    def test_only_a_nested_project_is_still_no_toolchain(self, tmp_path):
        repo = make_repo(tmp_path, "none", extra=self.NESTED)
        r, calls = run(GATE, repo, tmp_path)
        assert r.returncode == 1, r.stdout + r.stderr
        assert "no toolchain detected" in r.stderr
        assert "scripts/pre-ship.sh" in r.stderr
        assert calls == []

    def test_detected_does_not_name_it(self, tmp_path):
        """SKILL.md opens references/stack-<name>.md for each `framework
        <name>` on this line."""
        npm = {"package.json": '{"scripts": {"lint:js": "true"}}\n'}
        repo = make_repo(tmp_path, "none", extra={**self.NESTED, **npm})
        r, calls = run(GATE, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "Detected: toolchain npm\n" in r.stdout
        assert not [c for c in calls if c.startswith("uv ")], calls

    def test_the_doc_check_keeps_the_generic_watch_list(self, tmp_path):
        """uv.lock is on the FastAPI list and not on the generic one."""
        repo = make_repo(tmp_path, "none", extra=self.NESTED)
        _write(repo, {"service/uv.lock": "version = 2\n"})
        git(repo, "commit", "-q", "-am", "lock")
        r = subprocess.run(
            ["bash", str(DOC_CHECK), "--base", "main"],
            cwd=repo,
            capture_output=True,
            text=True,
            env=clean_env(),
        )
        assert r.returncode == 0, r.stdout + r.stderr

    @pytest.mark.parametrize("script", [GATE, DOC_CHECK], ids=lambda p: p.name)
    def test_neither_asks_for_nested_projects(self, script):
        assert "--nested" not in script.read_text()
