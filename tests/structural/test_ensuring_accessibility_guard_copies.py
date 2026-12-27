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

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.structural import test_python_lint as lint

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
    "test_a11y_interaction.py",
    "test_a11y_announce.py",
    "a11y-announce.mjs",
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


def _latest(name: str) -> int:
    """The newest version RELEASED records for an asset."""
    return max(v for n, v in RELEASED if n == name)


class TestAssets:
    def test_the_guard_directory_holds_exactly_the_planned_files(self):
        assert {
            p.name for p in GUARD.iterdir() if p.name != "__pycache__"
        } == COPIED | DRAFTED

    @pytest.mark.parametrize("name", sorted(COPIED))
    def test_each_copied_asset_names_itself_in_its_header(self, name):
        assert _header(GUARD / name) == (name, _latest(name))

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
            "a11y_themes",
            "a11y_interactions",
            "a11y_announce_headers",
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
            ["copy", "tests/a11y/a11y_html.py", "a11y_html.py", "v2", "v2", "current"]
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
            src.replace("axe_check.py v2", "axe_check.py v1", 1).encode(),
        )
        _add(
            repo,
            "b/axe_check.py",
            src.replace("axe_check.py v2", "axe_check.py v9", 1).encode(),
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

    def test_an_untracked_copy_is_named_and_not_compared(self, repo):
        """#887 point 1. `guard` runs this straight after copying the files,
        when git tracks none of them, and silence read as a pass."""
        _add(repo, "tests/a11y/axe_check.py", (GUARD / "axe_check.py").read_bytes())
        body = (GUARD / "a11y_html.py").read_bytes()
        for rel in ("tests/a11y/a11y_html.py", "tests/a11y/with space.py"):
            (repo / rel).write_bytes(body)
        r = _run(repo)
        assert [row[1] for row in _rows(r)] == ["tests/a11y/axe_check.py"]
        named = [x for x in r.stderr.splitlines() if "untracked copy" in x]
        assert [x.rsplit(": ", 1)[1] for x in named] == [
            "tests/a11y/a11y_html.py",
            "tests/a11y/with space.py",
        ]
        assert "git add -N" in r.stderr
        assert "no copy" not in r.stderr

    def test_only_untracked_copies_is_not_no_copy(self, repo):
        (repo / "loose.py").write_bytes((GUARD / "a11y_html.py").read_bytes())
        r = _run(repo)
        assert _rows(r) == []
        assert "untracked copy" in r.stderr and "no copy" not in r.stderr

    def test_an_untracked_file_that_only_mentions_the_header_is_not_named(self, repo):
        late = b"\n" * 6 + b"# ensuring-accessibility guard asset a11y_html.py v1\n"
        (repo / "notes.py").write_bytes(late)
        assert "untracked copy" not in _run(repo).stderr

    def test_an_ignored_copy_is_not_named(self, repo):
        _add(repo, ".gitignore", b"vendor/\n")
        (repo / "vendor").mkdir()
        (repo / "vendor" / "a.py").write_bytes((GUARD / "a11y_html.py").read_bytes())
        r = _run(repo)
        assert "untracked copy" not in r.stderr and "no copy" in r.stderr

    def test_intent_to_add_is_enough_to_compare(self, repo):
        (repo / "a11y_html.py").write_bytes((GUARD / "a11y_html.py").read_bytes())
        subprocess.run(
            ["git", "-C", str(repo), "add", "-N", "a11y_html.py"],
            check=True,
            env=_env(),
        )
        r = _run(repo)
        assert _rows(r)[0][-1] == "current" and r.stderr == ""

    def test_submodule_recurse_does_not_break_the_untracked_search(self, repo):
        # git refuses `grep --untracked` when the config asks it to recurse,
        # and a cohort repo vendors its skills as a submodule.
        _add(repo, "axe_check.py", (GUARD / "axe_check.py").read_bytes())
        (repo / "loose.py").write_bytes((GUARD / "a11y_html.py").read_bytes())
        subprocess.run(
            ["git", "-C", str(repo), "config", "submodule.recurse", "true"],
            check=True,
            env=_env(),
        )
        r = _run(repo)
        assert [row[1] for row in _rows(r)] == ["axe_check.py"]
        assert "untracked copy, not compared: loose.py" in r.stderr

    def test_untracked_copies_are_found_from_a_subdirectory(self, repo):
        (repo / "loose.py").write_bytes((GUARD / "a11y_html.py").read_bytes())
        (repo / "sub").mkdir()
        assert "untracked copy" in _run(repo / "sub").stderr

    def test_a_repo_with_no_copy_says_so_on_stderr(self, repo):
        _add(repo, "README.md", b"r\n")
        r = _run(repo)
        assert r.returncode == 0 and r.stdout == ""
        assert "no copy" in r.stderr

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


# CR 5346: the bytes of each released (name, version), append-only. Changing
# an asset without a new row fails here, so a consumer's unedited copy of the
# old bytes can't read as `modified`, "edited in the repo". To change one:
# bump the header's v<N>, then add the new row; never edit a row.
RELEASED = {
    (
        "a11y_html.py",
        1,
    ): "d51284808d9738ef1478c4a1290a4419a9495e1a69dc7f0fe54cd3df03659b78",
    (
        "test_a11y_static.py",
        1,
    ): "0ebbe986e61730f7a122d77821f3f41207e0478b92d737fb47a4388708aff89d",
    (
        "test_a11y_render.py",
        1,
    ): "25fa3a5d36b3c4c2d92efd42f5e4d349e532054dbfdaf88b7e9c0b9bd24cdd97",
    (
        "axe_check.py",
        1,
    ): "862bba2bf0b44f384fe9c79fbb50cb8bdb969716d22e90b97d795d4623e884ac",
    (
        "test_a11y_axe.py",
        1,
    ): "1c683c80dbc56dbd25810ecc40e991a86a180ffadd94be115203ebc946272ac6",
    (
        "test_a11y_cli.py",
        1,
    ): "0ce9f52f357a89b5c1852f26a1e5644ee72b5bdaa5f36decc6077a2ab6bf4098",
    (
        "a11y-gate.sh",
        1,
    ): "8ff20ca996e3d53e9f56162c352c26dfa2ef928f1d80756319ef6e784c9351ac",
    (
        "a11y-axe.spec.js",
        1,
    ): "f4117bfcfb9b42a2b59c2d1bff1c05c17cf5fd5498a07f64b0f40e98c95eb170",
    (
        "read-contract.sh",
        1,
    ): "ed673b67d480bcc73221b47bb6f3647bf156440386f7160fe46b9f1aa0e0f6a1",
    (
        "test_a11y_static.py",
        2,
    ): "519f5c63f9fbcd7e17ce063d76564b5d7cd948214333d9fbf2af2b268361b50b",
    (
        "axe_check.py",
        2,
    ): "361cb438a2b427a04a6071879baa1d4debeb5ad6d94a12480cdeb019aecd6aba",
    (
        "test_a11y_axe.py",
        2,
    ): "c8096d44a5fcf70c59e1d3d6729825a4a2aae7ab2d1919aee74d54cbfe0ff30f",
    (
        "test_a11y_cli.py",
        2,
    ): "9a3d801c36c302860915db34f97a35ae6916b62293a29b5cf0a289aa0e9065b2",
    (
        "a11y-axe.spec.js",
        2,
    ): "a4fcddc3f1281af99bfc12c991cfe51830b4194e22ae60c1690d38ca59f5f048",
    (
        "a11y_html.py",
        2,
    ): "afc7eea9a03eebe53736e1a798752532005b06a7bc6e98c4d8806484ae5ae699",
    (
        "test_a11y_interaction.py",
        1,
    ): "5e88b8b5ba3be1b4926421edd28305c5eefdb2ab59c7f08842f464d8bd7389ce",
    (
        "test_a11y_axe.py",
        3,
    ): "81992bad9015d4fbccd4f073675d44c7e3946412b5344bf05bf385442352335b",
    (
        "read-contract.sh",
        2,
    ): "405c10a1288ab01eed821be362180c170a2e00d035d9338b67030d8526e7b560",
    (
        "read-contract.sh",
        3,
    ): "dfc2ef151e69acabfd29772b70a62565e683a4656adf06bae6f3ada3f56afdb3",
    (
        "test_a11y_announce.py",
        1,
    ): "a3c3a82e9ce57782193fefb50e7781d7ec185069ade524344da8f8cecc68a7b0",
    (
        "a11y-announce.mjs",
        1,
    ): "b63be41ebc1d39eed3920a2202fbb31e3caf28ce840a78617bf851a1affa9d31",
}


class TestCodeReview:
    @pytest.mark.parametrize("name", sorted(COPIED | {"read-contract.sh"}))
    def test_5346_each_asset_matches_its_released_bytes(self, name):
        path = GUARD / name if name in COPIED else SKILL / "scripts" / name
        key = _header(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert key in RELEASED, f"{key} has no RELEASED row: add one"
        assert RELEASED[key] == digest, (
            f"{name} changed without a version bump: raise its header to "
            f"v{key[1] + 1} and add a RELEASED row (sha256 {digest})"
        )

    def test_5339_copied_python_passes_a_consumers_import_check(self):
        problem = lint._ruff_problem()
        if problem is not None:
            if lint._RUFF_REQUIRED:
                pytest.fail(problem)
            pytest.skip(problem)
        files = sorted(str(p) for p in GUARD.glob("*.py"))
        r = subprocess.run(
            [
                lint._RUFF_BIN,
                "check",
                "--isolated",
                "--select",
                "I,F,E,W,SIM,PTH",
                "--target-version",
                "py311",
                "--line-length",
                "100",
                *files,
            ],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stdout + r.stderr

    def test_5343_candidates_come_from_one_git_grep(self):
        assert 'git -C "$ROOT" grep -lzI' in SCRIPT.read_text()

    def test_5333_5335_the_browser_tier_bypasses_csp_and_refuses_redirects(self):
        src = (GUARD / "test_a11y_axe.py").read_text()
        assert "new_page(bypass_csp=True)" in src
        assert "redirected_from is not None" in src
        spec = (GUARD / "a11y-axe.spec.js").read_text()
        assert "redirectedFrom()" in spec

    def test_5341_the_spec_needs_no_es_module_project(self):
        spec = (GUARD / "a11y-axe.spec.js").read_text()
        assert "import.meta" not in spec
        assert "with { type: 'json' }" in spec
