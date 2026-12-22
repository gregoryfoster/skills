"""`detect-surface.sh` says what a repo puts in front of a person (#790).

`detect-stack.sh` answers toolchain and framework. FastAPI doesn't mean a UI:
notifier, replicator, status and watcher declare it and render no HTML (#790
correction 5). So this probe answers only what that one can't (plan
decision 4), as TSV:

    contract  present|absent
    scope     include|exclude  <path>     the contract's rules, applied
    surface   jinja|blade|html|htmx|shell|python-cli  <count>
    tooling   <name>  <evidence path>
    doc       <path>  <heading>

Scope (settled 2026-12-21): every tracked file counts except those under a
`tests`, `test`, `fixtures`, `__fixtures__`, `vendor`, `node_modules` or
`docs` segment, so `scripts/*.sh` is in by default. The contract's `exclude:`
takes a path out and `include:` puts one back, whichever rule removed it.
Tooling and docs ignore scope: power-map's axe pin lives under `tests/`.
"""

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "ensuring-accessibility"
SCRIPT = SKILL / "scripts" / "detect-surface.sh"

OPEN = "<!-- a11y:contract -->"
CLOSE = "<!-- /a11y:contract -->"


def _clean_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=_clean_env())
    return repo


def _write(repo: Path, files: dict) -> None:
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=_clean_env())


def _run(cwd: Path, *args: str, script: Path = SCRIPT) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(script), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=_clean_env(),
    )


def _lines(r: subprocess.CompletedProcess) -> list:
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def _surfaces(r: subprocess.CompletedProcess) -> dict:
    out = {}
    for line in _lines(r):
        f = line.split("\t")
        if f[0] == "surface":
            out[f[1]] = int(f[2])
    return out


def _contract(*lines: str) -> str:
    return "# Accessibility\n\n" + "\n".join([OPEN, *lines, CLOSE]) + "\n"


HX = '<button hx-get="/rows" hx-target="#rows">More</button>\n'


class TestSurfaces:
    def test_jinja_templates_and_htmx(self, repo):
        _write(
            repo,
            {
                "src/app/templates/base.html": "<html lang='en'></html>\n",
                "src/app/templates/list.html": HX,
                "src/app/templates/mail.txt.j2": "Hi\n",
            },
        )
        assert _surfaces(_run(repo)) == {"jinja": 3, "htmx": 1}

    def test_blade_is_not_also_html(self, repo):
        _write(
            repo,
            {
                "themes/t/resources/views/a.blade.php": "<div></div>\n",
                "themes/t/resources/views/b.blade.php": '<a data-hx-get="/x">x</a>\n',
            },
        )
        assert _surfaces(_run(repo)) == {"blade": 2, "htmx": 1}

    def test_html_outside_templates(self, repo):
        _write(repo, {"public/index.html": "<html></html>\n"})
        assert _surfaces(_run(repo)) == {"html": 1}

    def test_shell_scripts_count_by_default(self, repo):
        _write(
            repo,
            {
                "scripts/run.sh": "#!/usr/bin/env bash\n",
                ".claude/hooks/start.sh": "#!/usr/bin/env bash\n",
                "lib/x.bash": "f() { :; }\n",
            },
        )
        assert _surfaces(_run(repo)) == {"shell": 3}

    def test_an_extensionless_script_in_bin_counts_by_its_shebang(self, repo):
        _write(
            repo,
            {
                "bin/tool": "#!/usr/bin/env bash\necho hi\n",
                "bin/zt": "#!/bin/zsh\n",
                "bin/data": "not a script\n",
                "bin/tool.py": "#!/usr/bin/env python3\n",
            },
        )
        assert _surfaces(_run(repo)) == {"shell": 2}

    def test_python_cli_entry_points(self, repo):
        _write(
            repo,
            {
                "pyproject.toml": (
                    '[project]\nname = "x"\ndependencies = ["click"]\n\n'
                    "[project.scripts]\n"
                    'co = "x.cli:main"\n'
                    '"co-admin" = "x.admin:main"\n\n'
                    "[tool.ruff]\nline-length = 88\n"
                ),
            },
        )
        assert _surfaces(_run(repo)) == {"python-cli": 2}

    def test_a_service_with_no_ui_has_no_surface(self, repo):
        _write(
            repo,
            {
                "pyproject.toml": '[project]\nname = "svc"\ndependencies = ["fastapi"]\n',
                "src/svc/main.py": "app = None\n",
            },
        )
        r = _run(repo)
        assert _surfaces(r) == {}
        assert _lines(r) == ["contract\tabsent"]

    def test_test_fixtures_vendor_and_docs_are_not_a_surface(self, repo):
        _write(
            repo,
            {
                "tests/fixtures/page.html": "<html></html>\n",
                "tests/helpers.sh": "#!/bin/bash\n",
                "test/x.sh": "#!/bin/bash\n",
                "vendor/lib/a.html": "<p></p>\n",
                "docs/research/chart.html": "<p></p>\n",
                "web/__fixtures__/b.html": "<p></p>\n",
            },
        )
        assert _surfaces(_run(repo)) == {}

    def test_an_untracked_file_is_not_counted(self, repo):
        _write(repo, {"scripts/a.sh": "#!/bin/bash\n"})
        (repo / "scripts" / "b.sh").write_text("#!/bin/bash\n")
        assert _surfaces(_run(repo)) == {"shell": 1}

    def test_a_non_ascii_path_is_counted(self, repo):
        _write(repo, {"templates/café.html": "<p></p>\n"})
        assert _surfaces(_run(repo)) == {"jinja": 1}


class TestScope:
    def test_exclude_takes_a_prefix_out(self, repo):
        _write(
            repo,
            {
                "scripts/dev/seed.sh": "#!/bin/bash\n",
                "scripts/dev/reset.sh": "#!/bin/bash\n",
                "scripts/release.sh": "#!/bin/bash\n",
                "docs/ACCESSIBILITY.md": _contract(
                    "- target: WCAG 2.2 AA",
                    "- surface: cli",
                    "- exclude: scripts/dev/",
                ),
            },
        )
        r = _run(repo)
        assert _surfaces(r) == {"shell": 1}
        assert "contract\tpresent" in _lines(r)
        assert "scope\texclude\tscripts/dev/" in _lines(r)

    def test_exclude_takes_an_exact_path_out(self, repo):
        _write(
            repo,
            {
                "scripts/a.sh": "#!/bin/bash\n",
                "scripts/b.sh": "#!/bin/bash\n",
                "docs/ACCESSIBILITY.md": _contract(
                    "- target: WCAG 2.2 AA", "- surface: cli", "- exclude: scripts/a.sh"
                ),
            },
        )
        assert _surfaces(_run(repo)) == {"shell": 1}

    def test_a_prefix_matches_whole_segments_only(self, repo):
        _write(
            repo,
            {
                "scripts/a.sh": "#!/bin/bash\n",
                "scripts-old/b.sh": "#!/bin/bash\n",
                "docs/ACCESSIBILITY.md": _contract(
                    "- target: WCAG 2.2 AA", "- surface: cli", "- exclude: scripts/"
                ),
            },
        )
        assert _surfaces(_run(repo)) == {"shell": 1}

    def test_include_puts_back_what_an_exclude_took(self, repo):
        _write(
            repo,
            {
                "scripts/a.sh": "#!/bin/bash\n",
                "scripts/release.sh": "#!/bin/bash\n",
                "docs/ACCESSIBILITY.md": _contract(
                    "- target: WCAG 2.2 AA",
                    "- surface: cli",
                    "- exclude: scripts/",
                    "- include: scripts/release.sh",
                ),
            },
        )
        r = _run(repo)
        assert _surfaces(r) == {"shell": 1}
        assert "scope\tinclude\tscripts/release.sh" in _lines(r)

    def test_include_puts_back_a_default_skipped_path(self, repo):
        _write(
            repo,
            {
                "docs/site/index.html": "<html></html>\n",
                "docs/ACCESSIBILITY.md": _contract(
                    "- target: WCAG 2.2 AA", "- surface: html", "- include: docs/site/"
                ),
            },
        )
        assert _surfaces(_run(repo)) == {"html": 1}

    def test_an_included_directory_finds_extensionless_scripts(self, repo):
        _write(
            repo,
            {
                "tools/deploy": "#!/usr/bin/env bash\n",
                "tools/README": "notes\n",
                "docs/ACCESSIBILITY.md": _contract(
                    "- target: WCAG 2.2 AA", "- surface: cli", "- include: tools/"
                ),
            },
        )
        assert _surfaces(_run(repo)) == {"shell": 1}

    def test_a_malformed_contract_stops_the_probe(self, repo):
        """Unscoped counts would silently ignore the repo's exclusions."""
        _write(
            repo,
            {
                "scripts/a.sh": "#!/bin/bash\n",
                "docs/ACCESSIBILITY.md": _contract("- surface: cli"),
            },
        )
        r = _run(repo)
        assert r.returncode == 2
        assert r.stdout == ""
        assert "target" in r.stderr


class TestTooling:
    def test_a_vendored_axe_under_tests_is_found(self, repo):
        _write(repo, {"tests/vendor/axe-core-4.10.2.min.js": "/* axe */\n"})
        assert "tooling\taxe-core\ttests/vendor/axe-core-4.10.2.min.js" in _lines(
            _run(repo)
        )

    def test_node_packages(self, repo):
        _write(
            repo,
            {
                "package.json": (
                    '{"devDependencies": {"@axe-core/playwright": "4.14.1",'
                    ' "@playwright/test": "1.57.0", "pa11y-ci": "5.0.0",'
                    ' "html-validate": "11.29.0",'
                    ' "@double-great/stylelint-a11y": "3.8.4"}}\n'
                ),
            },
        )
        lines = _lines(_run(repo))
        for name in (
            "axe-core",
            "playwright",
            "pa11y",
            "html-validate",
            "stylelint-a11y",
        ):
            assert f"tooling\t{name}\tpackage.json" in lines, (name, lines)

    def test_python_packages(self, repo):
        _write(
            repo,
            {
                "pyproject.toml": (
                    '[project]\nname = "x"\n\n[dependency-groups]\n'
                    'browser = ["pytest-playwright>=0.10", "axe-playwright-python==0.1.10"]\n'
                    'dev = ["djlint==1.54.9"]\n'
                ),
            },
        )
        lines = _lines(_run(repo))
        for name in ("playwright", "axe-playwright-python", "djlint"):
            assert f"tooling\t{name}\tpyproject.toml" in lines, (name, lines)

    def test_no_tooling_prints_no_tooling_line(self, repo):
        _write(repo, {"templates/a.html": "<p></p>\n"})
        assert not [x for x in _lines(_run(repo)) if x.startswith("tooling")]


class TestDocs:
    def test_the_contract_doc_and_a11y_headings_elsewhere(self, repo):
        _write(
            repo,
            {
                "docs/ACCESSIBILITY.md": "# Accessibility\n\nNo block yet.\n",
                "docs/STYLE.md": "# Style\n\n## Accessibility — WCAG 2.1 AA\n\n- x\n",
                "docs/style/forms.md": "# Forms\n\n### A11y notes\n",
                "README.md": "# Readme\n\n## WCAG target\n",
                "docs/plans/2026-01-01-a11y.md": "# Plan\n\n## Accessibility\n",
            },
        )
        lines = _lines(_run(repo))
        assert "contract\tabsent" in lines
        assert "doc\tdocs/ACCESSIBILITY.md\tAccessibility" in lines
        assert "doc\tdocs/STYLE.md\tAccessibility — WCAG 2.1 AA" in lines
        assert "doc\tdocs/style/forms.md\tA11y notes" in lines
        assert "doc\tREADME.md\tWCAG target" in lines
        assert not [x for x in lines if "docs/plans/" in x], (
            "dated prose isn't the rules"
        )

    def test_a_heading_inside_a_code_fence_is_not_a_doc(self, repo):
        _write(repo, {"docs/X.md": "# X\n\n```\n## Accessibility\n```\n"})
        assert not [x for x in _lines(_run(repo)) if x.startswith("doc")]


class TestInterface:
    def test_help(self, repo):
        r = _run(repo, "--help")
        assert r.returncode == 0
        assert "Usage" in r.stdout
        assert "  0  " in r.stdout and "  2  " in r.stdout

    def test_an_unknown_argument_is_exit_2(self, repo):
        assert _run(repo, "--bogus").returncode == 2

    def test_outside_a_git_repo_is_exit_2(self, tmp_path):
        assert _run(tmp_path).returncode == 2

    def test_runs_from_a_subdirectory(self, repo):
        _write(repo, {"scripts/a.sh": "#!/bin/bash\n", "src/x/y.py": ""})
        assert _surfaces(_run(repo / "src" / "x")) == {"shell": 1}

    def test_a_per_script_symlink_still_finds_read_contract(self, repo, tmp_path):
        """A consumer may link each script on its own (the per-file vendoring
        shape), so the probe finds its helper through the link's target."""
        linkdir = tmp_path / "links"
        linkdir.mkdir()
        (linkdir / "detect-surface.sh").symlink_to(SCRIPT)
        _write(
            repo,
            {
                "scripts/a.sh": "#!/bin/bash\n",
                "docs/ACCESSIBILITY.md": _contract(
                    "- target: WCAG 2.2 AA", "- surface: cli", "- exclude: scripts/"
                ),
            },
        )
        r = _run(repo, script=linkdir / "detect-surface.sh")
        assert _surfaces(r) == {}
        assert "contract\tpresent" in _lines(r)

    def test_read_contract_missing_beside_it_is_exit_2(self, repo, tmp_path):
        lone = tmp_path / "lone"
        lone.mkdir()
        copy = lone / "detect-surface.sh"
        copy.write_bytes(SCRIPT.read_bytes())
        _write(repo, {"scripts/a.sh": "#!/bin/bash\n"})
        r = _run(repo, script=copy)
        assert r.returncode == 2
        assert "read-contract.sh" in r.stderr
