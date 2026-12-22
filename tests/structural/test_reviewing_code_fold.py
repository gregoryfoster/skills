"""The folded reviewing-code detects the stack and says what to load (#536).

One `reviewing-code` replaces the three stack variants. Its
`gather-context.sh` runs its own byte-equal copy of `detect-stack.sh`
(decision 1), prints a `=== Stack ===` section naming what it found and each
reference to load, and runs each check where its toolchain is. What this file
pins, from the plan (docs/plans/2026-12-16-reviewing-code-fold.md):

- **Which references load, per repo shape.** Python clauses key on the uv
  toolchain, framework clauses on the framework, and the service clauses on a
  tracked systemd unit, not on FastAPI (decision 6): processor's shape, uv
  with units and no framework, loads the service reference.
- **Detection fails loudly.** A detector that is missing or fails stops the
  script with exit 2 before any section prints; a review never silently falls
  back to the baseline.
- **No full suite at review time** (decision 2): the folded script runs no
  pytest, whatever the stack.
- **The import check reports its resolver's failure** instead of swallowing
  it (the `done < <(…)` the click copy had at `gather-context.sh:191`), and
  filters a guessed target the way the ship gate does (#537 row 7).
- **It finds its helpers through a consumer's symlinks**, as pre-ship.sh does
  (CR 1865).
- **It runs the repo's own shell lint, or says there is none** (#477).

No API calls. The tools are gate_fakes' fakes.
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
    sections,
    stack,
)
from tests.utils.skill_loader import SKILLS_DIR

SKILL = SKILLS_DIR / "reviewing-code"

LOADS = {
    "fastapi": [
        "references/stack-python.md",
        "references/stack-service.md",
        "references/stack-fastapi.md",
    ],
    "click": ["references/stack-python.md", "references/stack-click.md"],
    "php": ["references/stack-php.md"],
    "uv-service": ["references/stack-python.md", "references/stack-service.md"],
    "uv-workspace": ["references/stack-python.md"],
    # CR 4716: the Python clauses key on a Python repo, not on uv.
    "fastapi-pip": ["references/stack-python.md", "references/stack-fastapi.md"],
    "npm-alongside": ["references/stack-python.md", "references/stack-fastapi.md"],
    "none": [],
}


def _loads(stdout: str) -> list[str]:
    return [ln.split("\t", 1)[1] for ln in stack(stdout) if ln.startswith("load\t")]


class TestTheStackSection:
    @pytest.mark.parametrize("shape", sorted(LOADS))
    def test_each_shape_loads_its_references(self, tmp_path, shape):
        repo = make_repo(tmp_path, shape)
        r, _ = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        assert _loads(r.stdout) == LOADS[shape], r.stdout

    @pytest.mark.parametrize("shape", sorted(LOADS))
    def test_every_named_reference_ships(self, tmp_path, shape):
        repo = make_repo(tmp_path, shape)
        r, _ = run(FOLDED, repo, tmp_path)
        for rel in _loads(r.stdout):
            assert (SKILL / rel).is_file(), rel

    def test_it_says_what_it_detected(self, tmp_path):
        repo = make_repo(tmp_path, "fastapi")
        r, _ = run(FOLDED, repo, tmp_path)
        lines = stack(r.stdout)
        for want in (
            "toolchain\tuv",
            "framework\tfastapi",
            "tracks\tsystemd-units",
            "tracks\talembic",
        ):
            assert want in lines, r.stdout

    def test_nothing_detected_says_so(self, tmp_path):
        repo = make_repo(tmp_path, "none")
        r, _ = run(FOLDED, repo, tmp_path)
        lines = stack(r.stdout)
        assert lines and all(not ln.startswith("load\t") for ln in lines)
        assert any("nothing detected" in ln for ln in lines), r.stdout

    def test_an_undetermined_framework_is_shown(self, tmp_path):
        repo = make_repo(tmp_path, "uv-workspace")
        r, _ = run(FOLDED, repo, tmp_path)
        assert "undetermined\tframework" in stack(r.stdout), r.stdout
        assert "undetermined" in r.stderr

    def test_a_unit_outside_deploy_counts(self, tmp_path):
        """Any tracked unit is a service, wherever it sits (decision 6)."""
        repo = make_repo(
            tmp_path, "click", extra={"systemd/clitool-sync.timer": "[Timer]\n"}
        )
        r, _ = run(FOLDED, repo, tmp_path)
        assert "references/stack-service.md" in _loads(r.stdout), r.stdout

    def test_an_untracked_unit_does_not(self, tmp_path):
        """A repo reviews only its own tracked code: a stray, untracked unit
        file is not a service."""
        repo = make_repo(tmp_path, "click")
        (repo / "scratch.service").write_text("[Unit]\n")
        r, _ = run(FOLDED, repo, tmp_path)
        assert "references/stack-service.md" not in _loads(r.stdout), r.stdout

    def test_the_deploy_command_knob_is_reported(self, tmp_path):
        """stack-service.md's Deploy-artifacts clause turns on it."""
        repo = make_repo(
            tmp_path,
            "uv-service",
            extra={".skills/deploy_command": "scripts/deploy.sh\n"},
        )
        r, _ = run(FOLDED, repo, tmp_path)
        assert "knob\tdeploy_command" in stack(r.stdout), r.stdout

    def test_the_deploy_command_knob_absent(self, tmp_path):
        repo = make_repo(tmp_path, "uv-service")
        r, _ = run(FOLDED, repo, tmp_path)
        assert "knob\tdeploy_command" not in stack(r.stdout), r.stdout


def test_a_tracked_alembic_ini_loads_the_python_clauses(tmp_path):
    """Migration safety lives in stack-python.md: an alembic.ini alone
    reaches it, whatever manages the project (CR 4716)."""
    repo = make_repo(tmp_path, "none", extra={"db/alembic.ini": "[alembic]\n"})
    r, _ = run(FOLDED, repo, tmp_path)
    assert "references/stack-python.md" in _loads(r.stdout), r.stdout


class TestDetectionFailsLoudly:
    def test_a_missing_detector_is_exit_2(self, tmp_path):
        lone = tmp_path / "lone"
        lone.mkdir()
        shutil.copy2(FOLDED, lone / "gather-context.sh")
        shutil.copy2(FOLDED.parent / "detect-import-targets.sh", lone)
        repo = make_repo(tmp_path, "fastapi")
        r, _ = run(lone / "gather-context.sh", repo, tmp_path)
        assert r.returncode == 2, r.stdout + r.stderr
        assert "detect-stack.sh" in r.stderr
        assert "=== Stack ===" not in r.stdout

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
    def test_a_failing_detector_is_exit_2(self, tmp_path):
        repo = make_repo(tmp_path, "fastapi")
        (repo / "pyproject.toml").chmod(0)
        try:
            r, _ = run(FOLDED, repo, tmp_path)
        finally:
            (repo / "pyproject.toml").chmod(0o644)
        assert r.returncode == 2, r.stdout + r.stderr
        assert "detect-stack.sh failed" in r.stderr
        assert "=== Stack ===" not in r.stdout


class TestNoFullSuiteAtReviewTime:
    @pytest.mark.parametrize("shape", ["click", "fastapi", "uv-service"])
    def test_no_pytest_runs(self, tmp_path, shape):
        repo = make_repo(tmp_path, shape)
        r, calls = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        assert not [c for c in calls if " pytest" in c], calls
        assert "pytest" not in sections(r.stdout).keys()


class TestTheImportCheck:
    def test_a_present_package_is_imported(self, tmp_path):
        repo = make_repo(tmp_path, "click")
        r, calls = run(FOLDED, repo, tmp_path)
        assert "uv run python -c import clitool" in calls, calls

    def test_a_guessed_name_the_tree_lacks_is_skipped_and_said(self, tmp_path):
        """The cohort's services package their code as `src`: importing the
        [project] name would test the guess, not the packaging."""
        repo = make_repo(tmp_path, "fastapi")
        r, calls = run(FOLDED, repo, tmp_path)
        assert not [c for c in calls if c.endswith("import svc")], calls
        body = " ".join(sections(r.stdout)["import check (informational)"])
        assert "No package named svc" in body, r.stdout

    def test_a_named_target_always_runs(self, tmp_path):
        repo = make_repo(tmp_path, "fastapi", extra={".skills/import-targets": "src\n"})
        r, calls = run(FOLDED, repo, tmp_path)
        assert "uv run python -c import src" in calls, calls

    def test_a_failing_resolver_is_reported_not_swallowed(self, tmp_path):
        """click's copy read the resolver through `done < <(…)`, so its exit 2
        vanished and the section said 'No import target detected'."""
        repo = make_repo(tmp_path, "click")
        broken = tmp_path / "broken-uv"
        broken.mkdir()
        real = tmp_path / "fakebin-run" / "uv"
        (broken / "uv").write_text(
            '#!/bin/sh\ncase "$*" in *--no-project*) exit 3 ;; esac\n'
            f'exec "{real}" "$@"\n'
        )
        (broken / "uv").chmod(0o755)
        r, calls = run(FOLDED, repo, tmp_path, path_prefix=broken)
        assert r.returncode == 0, r.stdout + r.stderr
        body = " ".join(sections(r.stdout)["import check (informational)"])
        assert "detect-import-targets.sh failed (exit 2)" in body, r.stdout
        assert "No import target" not in body

    def test_ruff_runs_in_a_uv_repo(self, tmp_path):
        repo = make_repo(tmp_path, "uv-service")
        r, calls = run(FOLDED, repo, tmp_path)
        assert "uv run ruff check ." in calls, calls

    @pytest.mark.parametrize("shape", ["none", "fastapi-pip"])
    def test_no_uv_check_runs_without_the_uv_toolchain(self, tmp_path, shape):
        """uv runs only where uv manages the project (#537 row 1b): a pip or
        Poetry repo would have `uv run` act on a project uv does not own."""
        repo = make_repo(tmp_path, shape)
        r, calls = run(FOLDED, repo, tmp_path)
        assert not [c for c in calls if c.startswith("uv ")], calls


class TestPhpChecks:
    def test_composer_and_php_lint_run_where_composer_is(self, tmp_path):
        repo = make_repo(tmp_path, "php")
        r, calls = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        assert calls.count("composer validate --no-check-publish") == 2, calls
        assert "php -l themes/site/functions.php" in calls, calls

    def test_not_elsewhere(self, tmp_path):
        repo = make_repo(tmp_path, "fastapi", extra={"tools/x.php": "<?php\n"})
        r, calls = run(FOLDED, repo, tmp_path)
        assert not [c for c in calls if c.startswith(("composer", "php"))], calls


SHELL_SECTION = "shellcheck (informational)"
NOT_CONFIGURED = "shellcheck: not configured (no scripts/shellcheck.sh)"


class TestTheShellLint:
    """#477: a review runs the repo's own `scripts/shellcheck.sh`, or says it
    has none. A deploy script's review once listed shellcheck as skipped only
    because its reviewer noticed; the silence is what this removes.

    Informational, like ruff: whatever the linter does, the script exits 0
    and what follows it still runs."""

    @staticmethod
    def _run(tmp_path, body: str, shape: str = "none"):
        repo = make_repo(
            tmp_path, shape, extra={"scripts/shellcheck.sh": "#!/bin/sh\n" + body}
        )
        r, _ = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        return repo, "\n".join(sections(r.stdout)[SHELL_SECTION])

    @pytest.mark.parametrize("shape", sorted(LOADS))
    def test_every_shape_without_one_says_so_and_passes(self, tmp_path, shape):
        repo = make_repo(tmp_path, shape)
        r, _ = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        assert sections(r.stdout)[SHELL_SECTION] == [NOT_CONFIGURED], r.stdout

    @pytest.mark.parametrize("shape", ["none", "uv-service", "php"])
    def test_a_repo_with_one_runs_it_whatever_the_stack(self, tmp_path, shape):
        _, body = self._run(tmp_path, 'echo "linted, args=$#"\n', shape)
        assert "linted, args=0" in body
        assert "shellcheck: passed" in body
        assert "not configured" not in body

    def test_it_runs_from_the_project_root(self, tmp_path):
        repo, body = self._run(tmp_path, "pwd -P\n")
        assert str(repo.resolve()) in body.splitlines()

    def test_findings_and_stderr_are_shown_with_the_exit(self, tmp_path):
        _, body = self._run(
            tmp_path, 'echo "SC2086: quote this"\necho "why" >&2\nexit 1\n'
        )
        assert "SC2086: quote this" in body
        assert "why" in body
        assert "scripts/shellcheck.sh exited 1" in body
        assert "passed" not in body

    def test_a_linter_that_cannot_run_is_not_a_pass(self, tmp_path):
        """Both cohort scripts end in `exec uv run … shellcheck`: with no uv
        that is a 127, which is neither clean nor a finding."""
        _, body = self._run(tmp_path, "exec no-such-tool-477\n")
        assert "scripts/shellcheck.sh exited 127" in body
        assert "passed" not in body

    def test_a_dangling_link_is_not_called_unconfigured(self, tmp_path):
        repo = make_repo(tmp_path, "none")
        (repo / "scripts").mkdir()
        (repo / "scripts" / "shellcheck.sh").symlink_to("gone.sh")
        r, _ = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        body = "\n".join(sections(r.stdout)[SHELL_SECTION])
        assert "not configured" not in body
        assert "scripts/shellcheck.sh exited" in body

    def test_it_reads_no_stdin(self, tmp_path):
        """A linter that reads stdin must see its end, not wait on the
        agent's shell."""
        _, body = self._run(tmp_path, 'cat\necho "read to the end"\n')
        assert "read to the end" in body

    def test_the_budget_block_still_runs_after_a_failure(self, tmp_path):
        repo = make_repo(
            tmp_path,
            "none",
            extra={
                "scripts/shellcheck.sh": "exit 1\n",
                "skills/curating-context/scripts/context-delta.sh": (
                    'echo "=== Context budget stub ==="\n'
                ),
            },
        )
        r, _ = run(FOLDED, repo, tmp_path)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "=== Context budget stub ===" in r.stdout, r.stdout

    def test_skill_md_says_what_to_do_with_it(self):
        body = (SKILL / "SKILL.md").read_text()
        verify = body.split("### Phase 3.5", 1)[1].split("\n### ", 1)[0]
        assert "`scripts/shellcheck.sh`" in verify
        assert "`shellcheck: not configured`" in verify
        assert "not a finding" in verify


def _no_uv_path(tmp_path: Path) -> str:
    shim = tmp_path / "no-uv-bin"
    shim.mkdir()
    for tool in (
        "bash",
        "git",
        "sort",
        "sed",
        "dirname",
        "cat",
        "grep",
        "mktemp",
        "rm",
        "readlink",
        "head",
        "printf",
    ):
        found = shutil.which(tool)
        if found:
            (shim / tool).symlink_to(found)
    assert shutil.which("uv", path=str(shim)) is None
    return str(shim)


def test_without_uv_the_budget_block_still_runs(tmp_path):
    """CR 1813, carried into the fold: no uv skips the uv checks, not the rest."""
    repo = make_repo(tmp_path, "click")
    stub = repo / "skills" / "curating-context" / "scripts" / "context-delta.sh"
    stub.parent.mkdir(parents=True)
    stub.write_text('echo "=== Context budget stub $* ==="\n')
    env = clean_env()
    env["HOME"] = str(tmp_path / "home")
    env["PATH"] = _no_uv_path(tmp_path)
    r = subprocess.run(
        ["bash", str(FOLDED)],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "uv not installed" in r.stdout, r.stdout
    assert "=== Context budget stub --base " in r.stdout, r.stdout


LAYOUTS = ["per-script", "dir-link prefix"]


def _linked(tmp_path: Path, layout: str) -> Path:
    """The folded script as a consumer runs it, with no helper beside the link
    (the layouts of test_gate_scripts_through_symlinks.py)."""
    name = "gather-context.sh"
    consumer = tmp_path / "consumer"
    scripts = consumer / "skills" / "reviewing-code" / "scripts"
    scripts.mkdir(parents=True)
    link = scripts / name
    if layout == "per-script":
        hop = consumer / "hop"
        hop.mkdir()
        (hop / name).symlink_to(SKILL / "scripts" / name)
        link.symlink_to(Path("..", "..", "..", "hop", name))
        runp = link
    else:
        vendored = consumer / "skills-vendor" / "o-r" / "skills"
        vendored.mkdir(parents=True)
        (vendored / "reviewing-code").symlink_to(SKILL)
        link.symlink_to(
            Path("..", "..", "..", "skills-vendor", "o-r", "skills")
            / "reviewing-code"
            / "scripts"
            / name
        )
        dot = consumer / ".claude" / "skills"
        dot.mkdir(parents=True)
        (dot / "reviewing-code").symlink_to(
            Path("..", "..", "skills", "reviewing-code")
        )
        decoy = consumer / ".claude" / "skills-vendor" / "o-r" / "skills"
        (decoy / "reviewing-code" / "scripts").mkdir(parents=True)
        runp = dot / "reviewing-code" / "scripts" / name
    assert runp.resolve() == (SKILL / "scripts" / name).resolve()
    assert not (runp.parent / "detect-stack.sh").exists()
    return runp


@pytest.mark.parametrize("layout", LAYOUTS)
def test_it_finds_its_helpers_through_symlinks(tmp_path, layout):
    repo = make_repo(tmp_path, "click")
    r, calls = run(_linked(tmp_path, layout), repo, tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "references/stack-click.md" in _loads(r.stdout), r.stdout
    assert "uv run python -c import clitool" in calls, calls


def test_the_fixture_repos_are_on_work(tmp_path):
    """Guards the fixtures themselves: one commit beyond main."""
    repo = make_repo(tmp_path, "none")
    assert git(repo, "rev-list", "--count", "main..work") == "1"
