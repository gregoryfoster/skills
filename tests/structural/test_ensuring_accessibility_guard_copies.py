"""Guard's copies stay current: `check-copies.sh` and the header line (#790).

Release 2 decisions 1 and 9. Every file `guard` copies unedited carries, in
its first five lines, `ensuring-accessibility guard asset <name> v<N>`.
`check-copies.sh`, run by `audit`, finds each tracked copy in a repo by that
line and compares it with the skill's own file of that name, under
`assets/guard/` or, for `read-contract.sh`, `scripts/`:

    copy  <path>  <name>  v<copy>  v<skill>  current|modified|stale|newer|unknown

A copy at an older version is **stale**; at the same version but different
bytes it was edited, **modified**; a name the skill doesn't ship is
**unknown**. Without this, a copy rots silently, which is how power-map's
vendored axe stayed at 4.10.2 while the engine moved to 4.14.1.

The drafted files (`conftest.py.template`, `a11y-screens.json.template`) are
the repo's to edit, so they carry no header and are never compared.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "ensuring-accessibility"
GUARD = SKILL / "assets" / "guard"
SCRIPT = SKILL / "scripts" / "check-copies.sh"
HEADER = re.compile(r"ensuring-accessibility guard asset (\S+) v(\d+)$")

COPIED = {
    "a11y_html.py",
    "test_a11y_static.py",
    "test_a11y_render.py",
    "axe_check.py",
    "test_a11y_axe.py",
    "test_a11y_cli.py",
    "a11y-gate.sh",
    "a11y-axe.spec.js",
}
DRAFTED = {"conftest.py.template", "a11y-screens.json.template"}


def _header(path: Path):
    for line in path.read_text().splitlines()[:5]:
        m = HEADER.search(line)
        if m:
            return m.group(1), int(m.group(2))
    return None


class TestAssets:
    def test_the_guard_directory_holds_exactly_the_planned_files(self):
        assert {
            p.name for p in GUARD.iterdir() if p.name != "__pycache__"
        } == COPIED | DRAFTED

    @pytest.mark.parametrize("name", sorted(COPIED))
    def test_each_copied_asset_names_itself_in_its_header(self, name):
        assert _header(GUARD / name) == (name, 1)

    @pytest.mark.parametrize("name", sorted(DRAFTED))
    def test_a_drafted_file_carries_no_header(self, name):
        assert _header(GUARD / name) is None

    def test_the_conftest_draft_is_valid_python_that_fails_until_filled(self):
        src = (GUARD / "conftest.py.template").read_text()
        compile(src, "conftest.py", "exec")
        for fixture in (
            "a11y_template_paths",
            "a11y_static_allow",
            "a11y_urls",
            "a11y_request",
            "a11y_min_controls",
            "a11y_base_url",
            "a11y_min_pages",
            "a11y_axe_tags",
            "a11y_prepare_page",
            "a11y_cli_commands",
            "a11y_cli_skip",
        ):
            assert f"def {fixture}(" in src, fixture
        assert "pytest.fail(" in src


def _env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=_env())
    return repo


def _add(repo: Path, rel: str, body: bytes) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=_env())


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        env=_env(),
    )


def _rows(r) -> list:
    assert r.returncode == 0, r.stderr
    return [line.split("\t") for line in r.stdout.splitlines()]


class TestCheckCopies:
    def test_an_unedited_copy_is_current(self, repo):
        _add(repo, "tests/a11y/a11y_html.py", (GUARD / "a11y_html.py").read_bytes())
        assert _rows(_run(repo)) == [
            ["copy", "tests/a11y/a11y_html.py", "a11y_html.py", "v1", "v1", "current"]
        ]

    def test_read_contract_is_compared_with_the_skills_script(self, repo):
        body = (SKILL / "scripts" / "read-contract.sh").read_bytes()
        _add(repo, "scripts/a11y/read-contract.sh", body)
        assert _rows(_run(repo))[0][-1] == "current"

    def test_an_edited_copy_is_modified(self, repo):
        body = (GUARD / "a11y-gate.sh").read_bytes() + b"# local tweak\n"
        _add(repo, "scripts/a11y/a11y-gate.sh", body)
        assert _rows(_run(repo))[0][-1] == "modified"

    def test_an_older_version_is_stale_and_a_newer_one_is_newer(self, repo):
        src = (GUARD / "axe_check.py").read_text()
        _add(
            repo,
            "a/axe_check.py",
            src.replace("axe_check.py v1", "axe_check.py v0", 1).encode(),
        )
        _add(
            repo,
            "b/axe_check.py",
            src.replace("axe_check.py v1", "axe_check.py v9", 1).encode(),
        )
        assert sorted(row[-1] for row in _rows(_run(repo))) == ["newer", "stale"]

    def test_a_name_the_skill_does_not_ship_is_unknown(self, repo):
        _add(repo, "x.py", b"# ensuring-accessibility guard asset gone.py v1\n")
        assert _rows(_run(repo))[0][-1] == "unknown"

    def test_a_header_past_line_five_is_not_a_copy(self, repo):
        _add(
            repo,
            "x.py",
            b"\n" * 6 + b"# ensuring-accessibility guard asset a11y_html.py v1\n",
        )
        assert _rows(_run(repo)) == []

    def test_untracked_files_are_not_read(self, repo):
        (repo / "loose.py").write_bytes((GUARD / "a11y_html.py").read_bytes())
        assert _rows(_run(repo)) == []

    def test_a_repo_with_no_copy_prints_nothing(self, repo):
        _add(repo, "README.md", b"r\n")
        r = _run(repo)
        assert r.returncode == 0 and r.stdout == ""

    def test_it_follows_its_own_symlink_to_the_skill(self, repo, tmp_path):
        # Vendored skills are reached through a symlink chain (managing-skills).
        link_dir = tmp_path / "linked"
        link_dir.mkdir()
        (link_dir / "check-copies.sh").symlink_to(SCRIPT)
        _add(repo, "tests/a11y/a11y_html.py", (GUARD / "a11y_html.py").read_bytes())
        r = subprocess.run(
            ["bash", str(link_dir / "check-copies.sh")],
            cwd=repo,
            capture_output=True,
            text=True,
            env=_env(),
        )
        assert _rows(r)[0][-1] == "current"

    def test_help_unknown_argument_and_outside_a_repo(self, tmp_path):
        assert (
            subprocess.run(
                ["bash", str(SCRIPT), "--help"], capture_output=True
            ).returncode
            == 0
        )
        assert (
            subprocess.run(["bash", str(SCRIPT), "--x"], capture_output=True).returncode
            == 2
        )
        r = subprocess.run(
            ["bash", str(SCRIPT)], cwd=tmp_path, capture_output=True, env=_env()
        )
        assert r.returncode == 2

    def test_shutil_copy_keeps_the_copy_current(self, repo):
        dst = repo / "tests" / "a11y"
        dst.mkdir(parents=True)
        shutil.copy(GUARD / "test_a11y_cli.py", dst / "test_a11y_cli.py")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=_env())
        assert _rows(_run(repo))[0][-1] == "current"
