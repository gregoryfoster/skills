"""`read-contract.sh` reads the contract `style` writes, and `audit` needs (#790).

The contract is a delimited block in the repo's `docs/ACCESSIBILITY.md`:

    <!-- a11y:contract -->
    - target: WCAG 2.2 AA
    - surface: jinja
    - exclude: scripts/dev/
    - guard: lint | commit | uv run pytest tests/test_templates_a11y.py
    <!-- /a11y:contract -->

It is the repo's a11y configuration (plan decision 3), so no `.skills/` knob
exists for any of it. Exit codes are the audit's precondition:

- 0 with one TSV line per entry, in document order;
- 3 when there is no doc or no block: `audit` stops and offers `style`;
- 2 when the block is there but can't be trusted, or the reader can't run.

A malformed block is never read as absent: an audit against half a contract
would report the guards it could parse as the whole set.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "ensuring-accessibility"
SCRIPT = SKILL / "scripts" / "read-contract.sh"
TEMPLATE = SKILL / "assets" / "ACCESSIBILITY.md.template"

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


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_clean_env(),
    )


def _doc(repo: Path, body: str, path: str = "docs/ACCESSIBILITY.md") -> None:
    p = repo / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body)


def _contract(*lines: str) -> str:
    return "# Accessibility\n\nProse.\n\n" + "\n".join([OPEN, *lines, CLOSE]) + "\n"


VALID = (
    "- target: WCAG 2.2 AA",
    "- surface: jinja",
    "- surface: htmx",
    "",
    "- exclude: scripts/dev/",
    "- include: scripts/dev/release.sh",
    "- guard: lint | commit | uv run pytest tests/test_a11y_lint.py",
    "- guard: browser | ship | uv run pytest -m browser tests/a11y/",
    "- manual: docs/ACCESSIBILITY.md#screen-reader-testing",
)


class TestValid:
    def test_prints_each_entry_in_document_order(self, repo):
        _doc(repo, _contract(*VALID))
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines() == [
            "target\tWCAG 2.2 AA",
            "surface\tjinja",
            "surface\thtmx",
            "exclude\tscripts/dev/",
            "include\tscripts/dev/release.sh",
            "guard\tlint\tcommit\tuv run pytest tests/test_a11y_lint.py",
            "guard\tbrowser\tship\tuv run pytest -m browser tests/a11y/",
            "manual\tdocs/ACCESSIBILITY.md#screen-reader-testing",
        ]

    @pytest.mark.parametrize(
        "tier",
        ["lint", "render", "browser", "interaction", "announce", "contrast", "other"],
    )
    def test_each_tier_the_docs_name_is_accepted(self, repo, tier):
        row = f"- guard: {tier} | ship | make {tier}"
        _doc(repo, _contract("- target: WCAG 2.2 AA", "- surface: jinja", row))
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert f"guard\t{tier}\tship\tmake {tier}" in r.stdout
        tooling = SCRIPT.parents[1] / "references" / "tooling.md"
        assert f"| `{tier}` |" in tooling.read_text()

    def test_a_pipe_inside_the_command_is_kept(self, repo):
        _doc(
            repo,
            _contract(
                "- target: WCAG 2.2 AA",
                "- surface: cli",
                "- guard: other | ci | bash scripts/check.sh | tee out.txt",
            ),
        )
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert "guard\tother\tci\tbash scripts/check.sh | tee out.txt" in r.stdout

    def test_surface_none_is_a_valid_answer(self, repo):
        _doc(repo, _contract("- target: WCAG 2.2 AA", "- surface: none"))
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert "surface\tnone" in r.stdout.splitlines()

    def test_trailing_whitespace_and_crlf_are_trimmed(self, repo):
        body = _contract("- target: WCAG 2.1 AA  ", "- surface: blade").replace(
            "\n", "\r\n"
        )
        _doc(repo, body)
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines()[:2] == ["target\tWCAG 2.1 AA", "surface\tblade"]

    def test_reads_from_the_repo_root_when_run_in_a_subdirectory(self, repo):
        _doc(repo, _contract("- target: WCAG 2.2 AA", "- surface: cli"))
        sub = repo / "src" / "pkg"
        sub.mkdir(parents=True)
        r = _run(sub)
        assert r.returncode == 0, r.stderr
        assert "target\tWCAG 2.2 AA" in r.stdout

    def test_doc_flag_reads_another_path(self, repo):
        _doc(repo, _contract("- target: WCAG 2.2 AA", "- surface: cli"), "a11y.md")
        r = _run(repo, "--doc", "a11y.md")
        assert r.returncode == 0, r.stderr
        assert "surface\tcli" in r.stdout

    def test_the_skills_template_is_a_valid_contract(self, repo):
        """`style` starts every doc from the template, so it must parse as-is."""
        _doc(repo, TEMPLATE.read_text())
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert r.stdout.startswith("target\tWCAG 2.2 AA\n")


class TestAbsent:
    def test_no_doc_is_exit_3_and_names_style(self, repo):
        r = _run(repo)
        assert r.returncode == 3
        assert r.stdout == ""
        assert "style" in r.stderr

    def test_a_doc_with_no_block_is_exit_3(self, repo):
        _doc(repo, "# Accessibility\n\nRules in prose only.\n")
        r = _run(repo)
        assert r.returncode == 3
        assert "style" in r.stderr

    def test_markers_inside_a_code_fence_are_not_a_block(self, repo):
        """The skill's own docs quote the block in fences; so may a repo's."""
        _doc(repo, "# A\n\n```markdown\n" + _contract(*VALID) + "```\n")
        r = _run(repo)
        assert r.returncode == 3


MALFORMED = {
    "unclosed": [OPEN, "- target: WCAG 2.2 AA", "- surface: jinja"],
    "two_blocks": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: jinja",
        CLOSE,
        OPEN,
        "- surface: cli",
        CLOSE,
    ],
    "close_before_open": [CLOSE, OPEN, "- target: WCAG 2.2 AA", CLOSE],
    "no_target": [OPEN, "- surface: jinja", CLOSE],
    "two_targets": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- target: WCAG 2.1 AA",
        "- surface: jinja",
        CLOSE,
    ],
    "bad_target": [OPEN, "- target: WCAG 3.0 AA", "- surface: jinja", CLOSE],
    "no_surface": [OPEN, "- target: WCAG 2.2 AA", CLOSE],
    "unknown_surface": [OPEN, "- target: WCAG 2.2 AA", "- surface: react", CLOSE],
    "unknown_key": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: jinja",
        "- cadence: weekly",
        CLOSE,
    ],
    "prose_line": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: jinja",
        "Some prose.",
        CLOSE,
    ],
    "bad_tier": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: jinja",
        "- guard: e2e | ship | make test",
        CLOSE,
    ],
    "bad_runs_at": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: jinja",
        "- guard: lint | nightly | make test",
        CLOSE,
    ],
    "guard_without_command": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: jinja",
        "- guard: lint | commit |",
        CLOSE,
    ],
    "absolute_path": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: cli",
        "- exclude: /etc/",
        CLOSE,
    ],
    "dotdot_path": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: cli",
        "- exclude: scripts/../bin/",
        CLOSE,
    ],
    "path_with_space": [
        OPEN,
        "- target: WCAG 2.2 AA",
        "- surface: cli",
        "- include: my scripts/",
        CLOSE,
    ],
    "empty_value": [OPEN, "- target: WCAG 2.2 AA", "- surface:", CLOSE],
}


class TestMalformed:
    @pytest.mark.parametrize("name", sorted(MALFORMED))
    def test_is_exit_2_with_a_reason(self, repo, name):
        _doc(repo, "# Accessibility\n\n" + "\n".join(MALFORMED[name]) + "\n")
        r = _run(repo)
        assert r.returncode == 2, (name, r.stdout, r.stderr)
        assert r.stdout == "", "a malformed block prints nothing a caller could use"
        assert "ERROR" in r.stderr

    def test_the_reason_names_the_line(self, repo):
        _doc(repo, "# A\n\n" + "\n".join(MALFORMED["bad_tier"]) + "\n")
        r = _run(repo)
        assert "line 6" in r.stderr, r.stderr


class TestInterface:
    def test_help(self, repo):
        r = _run(repo, "--help")
        assert r.returncode == 0
        assert "Usage" in r.stdout
        for code in ("0", "2", "3"):
            assert f"  {code}  " in r.stdout

    def test_an_unknown_argument_is_exit_2(self, repo):
        r = _run(repo, "--bogus")
        assert r.returncode == 2

    def test_outside_a_git_repo_is_exit_2(self, tmp_path):
        r = _run(tmp_path)
        assert r.returncode == 2

    def test_an_unreadable_doc_is_exit_2_not_absent(self, repo):
        """A doc that exists but can't be opened is not "no contract"."""
        (repo / "docs").mkdir()
        (repo / "docs" / "ACCESSIBILITY.md").mkdir()
        r = _run(repo)
        assert r.returncode == 2, (r.stdout, r.stderr)


class TestCodeReview:
    """CR 5317–5320, 5329, 5330, 5332 (#790): the review's reproductions."""

    def test_a_fence_inside_the_block_is_exit_2(self, repo):
        """A fenced line inside the block was skipped, so a guard vanished
        from a contract that still read exit 0."""
        _doc(
            repo,
            _contract(
                "- target: WCAG 2.2 AA",
                "```",
                "- guard: lint | commit | make lint",
                "```",
                "- surface: jinja",
            ),
        )
        r = _run(repo)
        assert r.returncode == 2, r.stdout
        assert "fence" in r.stderr

    def test_a_tilde_fence_holding_backticks_closes_on_tildes(self, repo):
        body = (
            "# A\n\n~~~markdown\n```python\n~~~\n\n"
            + _contract("- target: WCAG 2.2 AA", "- surface: cli").split("\n\n", 2)[2]
        )
        _doc(repo, body)
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert "surface\tcli" in r.stdout

    def test_a_longer_fence_holds_a_shorter_one_and_its_markers(self, repo):
        quoted = "\n".join([OPEN, "- target: WCAG 2.0 A", "- surface: none", CLOSE])
        body = "# A\n\n````\n```\n" + quoted + "\n```\n````\n\n"
        body += (
            "\n".join([OPEN, "- target: WCAG 2.2 AA", "- surface: html", CLOSE]) + "\n"
        )
        _doc(repo, body)
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines() == ["target\tWCAG 2.2 AA", "surface\thtml"]

    def test_a_marker_in_an_indented_code_block_is_not_a_marker(self, repo):
        _doc(repo, "# A\n\nExample:\n\n    " + OPEN + "\n    " + CLOSE + "\n")
        assert _run(repo).returncode == 3

    def test_a_utf8_bom_before_the_first_line_is_ignored(self, repo):
        body = "\ufeff" + "\n".join(
            [OPEN, "- target: WCAG 2.2 AA", "- surface: cli", CLOSE]
        )
        _doc(repo, body + "\n")
        r = _run(repo)
        assert r.returncode == 0, r.stderr

    @pytest.mark.parametrize(
        "path",
        [
            "./scripts/",
            "scripts//dev/",
            "scripts/./dev/",
            "*.min.js",
            "bin/[ab]",
            "x?.sh",
        ],
    )
    def test_a_path_no_tracked_file_could_have_is_exit_2(self, repo, path):
        _doc(
            repo,
            _contract("- target: WCAG 2.2 AA", "- surface: cli", f"- exclude: {path}"),
        )
        r = _run(repo)
        assert r.returncode == 2, (path, r.stdout)

    def test_surface_none_beside_another_surface_is_exit_2(self, repo):
        _doc(
            repo,
            _contract("- target: WCAG 2.2 AA", "- surface: none", "- surface: jinja"),
        )
        r = _run(repo)
        assert r.returncode == 2
        assert "none" in r.stderr

    @pytest.mark.parametrize("doc", ["/etc/passwd", "../elsewhere.md", "docs/../x.md"])
    def test_doc_must_be_repo_relative(self, repo, doc):
        assert _run(repo, "--doc", doc).returncode == 2

    @pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
    def test_a_doc_that_cannot_be_opened_is_exit_2(self, repo):
        _doc(repo, _contract("- target: WCAG 2.2 AA", "- surface: cli"))
        p = repo / "docs" / "ACCESSIBILITY.md"
        p.chmod(0)
        try:
            r = _run(repo)
        finally:
            p.chmod(0o644)
        assert r.returncode == 2, (r.stdout, r.stderr)
        assert r.stdout == ""


class TestTrigger:
    """Release 2 decision 7: `trigger:` names the paths whose change makes
    `a11y-gate.sh` run the contract's `ship` guards. Same grammar as
    `include`: literal and repo-relative, and a trailing `/` is a prefix."""

    def test_trigger_lines_print_in_document_order(self, repo):
        _doc(
            repo,
            _contract(
                "- target: WCAG 2.2 AA",
                "- surface: jinja",
                "- trigger: src/templates/",
                "- trigger: src/app/main.py",
            ),
        )
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines()[-2:] == [
            "trigger\tsrc/templates/",
            "trigger\tsrc/app/main.py",
        ]

    @pytest.mark.parametrize(
        "path", ["/abs/", "./src/", "src//x", "src/*.html", "a b/"]
    )
    def test_a_trigger_is_held_to_the_path_grammar(self, repo, path):
        _doc(
            repo,
            _contract(
                "- target: WCAG 2.2 AA", "- surface: jinja", f"- trigger: {path}"
            ),
        )
        r = _run(repo)
        assert r.returncode == 2, (path, r.stdout)
        assert "trigger" in r.stderr

    def test_help_documents_trigger(self, repo):
        r = _run(repo, "--help")
        assert "trigger" in r.stdout

    def test_the_script_carries_its_guard_asset_header(self):
        # guard copies read-contract.sh beside a11y-gate.sh (decision 7), and
        # check-copies.sh finds every copy by this line (decision 9).
        head = SCRIPT.read_text().splitlines()[:5]
        assert any(
            re.fullmatch(
                r"# ensuring-accessibility guard asset read-contract\.sh v\d+", h
            )
            for h in head
        ), head


BASE = ("- target: WCAG 2.2 AA", "- surface: jinja")


class TestDescopedChecks:
    """#888: a manual check can be descoped until an issue ships, one row per
    check, on the `manual:` key, which readers before v2 pass through."""

    def test_a_descoped_check_is_printed_in_columns(self, repo):
        row = "- manual: screen-reader | descoped until o/r.x#88 | the delete dialog"
        _doc(repo, _contract(*BASE, row))
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert (
            r.stdout.splitlines()[-1]
            == "manual\tscreen-reader\tdescoped\to/r.x#88\tthe delete dialog"
        )

    def test_a_pointer_and_several_descoped_checks_stand_together(self, repo):
        rows = (
            "- manual: docs/ACCESSIBILITY.md#manual-checks",
            "- manual: keyboard | descoped until o/r#1 | the menu",
            "- manual: screen-reader | descoped until o/r#1 | the menu",
        )
        _doc(repo, _contract(*BASE, *rows))
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert [x.split("\t")[1] for x in r.stdout.splitlines()[2:]] == [
            "docs/ACCESSIBILITY.md#manual-checks",
            "keyboard",
            "screen-reader",
        ]

    @pytest.mark.parametrize(
        ("row", "says"),
        [
            ("speech | descoped until o/r#1 | the menu", "check 'speech'"),
            ("keyboard | descoped | the menu", "descoped until <owner/repo#N>"),
            (
                "keyboard | descoped until #1 | the menu",
                "descoped until <owner/repo#N>",
            ),
            ("keyboard | descoped until o/r#1 |", "names nothing"),
            ("keyboard | descoped until o/r#1", "a descoped check is"),
            ("keyboard | descope until o/r#1 | the menu", "descoped until"),
            ("keyboard | later | the menu", "descoped until <owner/repo#N>"),
        ],
    )
    def test_a_malformed_one_is_refused_by_line(self, repo, row, says):
        _doc(repo, _contract(*BASE, f"- manual: {row}"))
        r = _run(repo)
        assert r.returncode == 2 and r.stdout == ""
        assert "line 8" in r.stderr and says in r.stderr, r.stderr

    @pytest.mark.parametrize(
        "text", ["docs/x.md | run quarterly", "ask Ann | or Bo | before a release"]
    )
    def test_6331_free_text_with_a_pipe_is_still_a_pointer(self, repo, text):
        """v1 printed these; only a row that means to descope is held to the form."""
        _doc(repo, _contract(*BASE, f"- manual: {text}"))
        r = _run(repo)
        assert r.returncode == 0, r.stderr
        assert r.stdout.splitlines()[-1] == f"manual\t{text}"

    def test_the_help_and_the_reference_name_the_same_checks(self):
        text = subprocess.run(
            ["bash", str(SCRIPT), "--help"], capture_output=True, text=True
        ).stdout
        named = re.search(r"^  check +(\S+)$", text, re.M)
        assert named, text
        doc = (SKILL / "references" / "manual-checks.md").read_text()
        for check in named.group(1).split("|"):
            assert f"`{check}`" in doc, check
