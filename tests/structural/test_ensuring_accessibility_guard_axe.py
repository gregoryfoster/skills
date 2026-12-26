"""The browser tier's engine: `fetch-axe.sh` and `axe_check.py` (#790 release 2).

Decision 4 settled a vendored axe-core, pinned by SHA, run by our own helper
rather than axe-playwright-python 0.1.10. That package injects with one
`page.evaluate`, so it never scans an iframe, and builds its JS context with
Python `repr()` (#790 correction 4).

- `fetch-axe.sh` runs once, in `guard`, and is the only step that touches
  the network. It checks the npm tarball against the registry's
  `dist.integrity` (sha512), then `axe.min.js` against the sha256 the skill
  pins for the version, and writes nothing on any mismatch. Here it reads a
  registry on disk through `--registry file://…`.
- `axe_check.py` is copied unedited. It refuses a vendored file whose sha256
  it doesn't pin, runs axe per frame with the contract target's tags plus
  `best-practice` (power-map's untagged run catches those; a tag `runOnly`
  would drop them), and formats violations as power-map does.

No browser is needed: the page and its frames are fakes with Playwright's
sync surface (`frames`, `evaluate`, `add_script_tag`).
"""

import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "ensuring-accessibility"
FETCH = SKILL / "scripts" / "fetch-axe.sh"
GUARD = SKILL / "assets" / "guard"
HELPER = GUARD / "axe_check.py"
PINNED = "4.14.1"
PINNED_SHA = "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c"


def _load():
    spec = importlib.util.spec_from_file_location("axe_check_under_test", HELPER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ax():
    return _load()


def _registry(
    root: Path, version: str, body: bytes, bad_integrity: bool = False
) -> str:
    """Lay out `<root>/axe-core/<version>` metadata and its tarball."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("package/axe.min.js")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    tgz = buf.getvalue()
    (root / "axe-core" / "-").mkdir(parents=True, exist_ok=True)
    tball = root / "axe-core" / "-" / f"axe-core-{version}.tgz"
    tball.write_bytes(tgz)
    digest = hashlib.sha512(tgz if not bad_integrity else tgz + b"x").digest()
    meta = {
        "version": version,
        "dist": {
            "tarball": tball.as_uri(),
            "integrity": "sha512-" + base64.b64encode(digest).decode(),
        },
    }
    (root / "axe-core" / version).write_text(json.dumps(meta))
    return root.as_uri()


def _fetch(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(FETCH), *args], capture_output=True, text=True)


class TestFetch:
    BODY = b"/* not really axe */\n"

    def test_an_unpinned_version_needs_an_expected_sha256(self, tmp_path):
        reg = _registry(tmp_path / "reg", "0.0.1", self.BODY)
        r = _fetch(
            "--version", "0.0.1", "--dest", str(tmp_path / "v"), "--registry", reg
        )
        assert r.returncode == 2 and "--expect-sha256" in r.stderr
        assert not (tmp_path / "v").exists()

    def test_writes_the_file_and_prints_tsv(self, tmp_path):
        reg = _registry(tmp_path / "reg", "0.0.1", self.BODY)
        sha = hashlib.sha256(self.BODY).hexdigest()
        dest = tmp_path / "vendor"
        r = _fetch(
            "--version",
            "0.0.1",
            "--dest",
            str(dest),
            "--registry",
            reg,
            "--expect-sha256",
            sha,
        )
        assert r.returncode == 0, r.stderr
        out = dest / "axe-core-0.0.1.min.js"
        assert out.read_bytes() == self.BODY
        assert r.stdout == f"axe\t0.0.1\t{out}\t{sha}\n"

    def test_a_tarball_failing_the_registry_integrity_is_refused(self, tmp_path):
        reg = _registry(tmp_path / "reg", "0.0.1", self.BODY, bad_integrity=True)
        sha = hashlib.sha256(self.BODY).hexdigest()
        r = _fetch(
            "--version",
            "0.0.1",
            "--dest",
            str(tmp_path / "v"),
            "--registry",
            reg,
            "--expect-sha256",
            sha,
        )
        assert r.returncode == 3 and "integrity" in r.stderr
        assert not (tmp_path / "v" / "axe-core-0.0.1.min.js").exists()

    def test_a_file_failing_the_sha256_is_refused(self, tmp_path):
        reg = _registry(tmp_path / "reg", "0.0.1", self.BODY)
        r = _fetch(
            "--version",
            "0.0.1",
            "--dest",
            str(tmp_path / "v"),
            "--registry",
            reg,
            "--expect-sha256",
            "0" * 64,
        )
        assert r.returncode == 3 and "sha256" in r.stderr
        assert not (tmp_path / "v" / "axe-core-0.0.1.min.js").exists()

    def test_the_pinned_version_holds_its_own_sha256(self, tmp_path):
        # A registry serving other bytes as 4.14.1 passes its own integrity
        # check, and the skill's pin still refuses it.
        reg = _registry(tmp_path / "reg", PINNED, self.BODY)
        r = _fetch("--dest", str(tmp_path / "v"), "--registry", reg)
        assert r.returncode == 3 and "sha256" in r.stderr

    def test_a_pinned_version_takes_no_override(self, tmp_path):
        reg = _registry(tmp_path / "reg", PINNED, self.BODY)
        sha = hashlib.sha256(self.BODY).hexdigest()
        r = _fetch(
            "--dest", str(tmp_path / "v"), "--registry", reg, "--expect-sha256", sha
        )
        assert r.returncode == 2 and "pinned" in r.stderr

    def test_an_unreachable_registry_is_exit_2(self, tmp_path):
        r = _fetch(
            "--dest", str(tmp_path / "v"), "--registry", (tmp_path / "none").as_uri()
        )
        assert r.returncode == 2

    def test_help_and_a_missing_dest(self, tmp_path):
        assert _fetch("--help").returncode == 0
        assert _fetch().returncode == 2

    def test_the_default_version_is_the_pin(self):
        r = _fetch("--help")
        assert PINNED in r.stdout


class TestPins:
    def test_the_script_and_the_helper_pin_the_same_sha256(self, ax):
        pins = dict(
            re.findall(
                r"^\s*([0-9][0-9.]*)\)\s*echo\s+([0-9a-f]{64})", FETCH.read_text(), re.M
            )
        )
        assert pins == {PINNED: PINNED_SHA}
        assert ax.AXE_SHA256 == pins


class TestTags:
    @pytest.mark.parametrize(
        ("target", "tags"),
        [
            ("WCAG 2.2 AA", ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]),
            ("WCAG 2.1 AA", ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]),
            ("WCAG 2.0 AA", ["wcag2a", "wcag2aa"]),
            ("WCAG 2.2 A", ["wcag2a", "wcag21a"]),
            (
                "WCAG 2.2 AAA",
                ["wcag2a", "wcag2aa", "wcag2aaa", "wcag21a", "wcag21aa", "wcag22aa"],
            ),
        ],
    )
    def test_tags_follow_the_target_plus_best_practice(self, ax, target, tags):
        assert ax.tags_for(target) == [*tags, "best-practice"]

    def test_a_malformed_target_is_refused(self, ax):
        with pytest.raises(ValueError):
            ax.tags_for("WCAG 3 AA")

    def test_the_cli_prints_tags_for_guard_to_draft(self):
        r = subprocess.run(
            [sys.executable, str(HELPER), "--tags", "WCAG 2.2 AA"],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout.split() == [
            "wcag2a",
            "wcag2aa",
            "wcag21a",
            "wcag21aa",
            "wcag22aa",
            "best-practice",
        ]


class TestLoad:
    def test_an_unpinned_file_is_refused(self, ax, tmp_path):
        (tmp_path / f"axe-core-{PINNED}.min.js").write_text("tampered")
        with pytest.raises(RuntimeError, match="sha256"):
            ax.load_axe(tmp_path)

    def test_a_pinned_file_loads(self, ax, tmp_path):
        (tmp_path / "axe-core-9.9.9.min.js").write_text("ok")
        known = {"9.9.9": hashlib.sha256(b"ok").hexdigest()}
        assert ax.load_axe(tmp_path, known=known) == ("9.9.9", "ok")

    @pytest.mark.parametrize(
        "names", [[], ["axe-core-1.0.0.min.js", "axe-core-2.0.0.min.js"]]
    )
    def test_none_or_two_files_is_refused(self, ax, tmp_path, names):
        for n in names:
            (tmp_path / n).write_text("x")
        with pytest.raises(RuntimeError):
            ax.load_axe(tmp_path)


class FakeFrame:
    def __init__(self, url, violations=(), error=None):
        self.url = url
        self.violations = list(violations)
        self.error = error
        self.has_axe = False
        self.injected = 0
        self.options = None

    def evaluate(self, js, arg=None):
        if "window.axe" in js and arg is None:
            return self.has_axe
        if self.error:
            raise self.error
        self.options = arg
        return self.violations

    def add_script_tag(self, content=None):
        self.injected += 1
        self.has_axe = True


class FakePage:
    def __init__(self, frames):
        self.frames = frames


V = {
    "id": "button-name",
    "impact": "critical",
    "help": "Buttons must have discernible text",
    "helpUrl": "https://dequeuniversity.com/rules/axe/4.14/button-name",
    "nodes": ["#close", "#open"],
}


class TestRun:
    def test_every_frame_is_scanned_with_the_tags(self, ax):
        top, child = FakeFrame("https://h/"), FakeFrame("https://h/embed", [V])
        found = ax.axe_violations(
            FakePage([top, child]), "src", ["wcag2a", "best-practice"]
        )
        assert top.injected == 1 and child.injected == 1
        assert top.options == {
            "runOnly": {"type": "tag", "values": ["wcag2a", "best-practice"]},
            "resultTypes": ["violations"],
            "iframes": False,
        }
        assert [(v["id"], v["frame"]) for v in found] == [
            ("button-name", "https://h/embed")
        ]

    def test_axe_already_present_is_not_injected_again(self, ax):
        f = FakeFrame("https://h/")
        f.has_axe = True
        ax.axe_violations(FakePage([f]), "src", ["wcag2a"])
        assert f.injected == 0

    def test_a_frame_that_cannot_be_scanned_is_a_violation_not_a_pass(self, ax):
        f = FakeFrame("https://h/x", error=RuntimeError("detached"))
        found = ax.axe_violations(FakePage([f]), "src", ["wcag2a"])
        assert [v["id"] for v in found] == ["frame-not-scanned"]

    def test_axe_check_fails_with_a_readable_report(self, ax):
        page = FakePage([FakeFrame("https://h/", [V])])
        with pytest.raises(AssertionError) as e:
            ax.axe_check(page, "/admin", "src", ["wcag2a"])
        msg = str(e.value)
        assert (
            "/admin" in msg and "[critical] button-name" in msg and "at: #close" in msg
        )

    def test_axe_check_passes_clean(self, ax):
        ax.axe_check(FakePage([FakeFrame("https://h/")]), "/", "src", ["wcag2a"])


class TestCopiedAxeTest:
    def _project(self, tmp_path):
        proj = tmp_path / "proj"
        a11y = proj / "tests" / "a11y"
        a11y.mkdir(parents=True)
        for name in ("axe_check.py", "test_a11y_axe.py"):
            shutil.copy(GUARD / name, a11y / name)
        return proj

    def _pytest(self, proj, extra_env):
        base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env = nested_pytest_env(proj.parent, base)
        env.pop("A11Y_TIERS", None)
        env.update(extra_env)
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-rs",
                "-p",
                "no:cacheprovider",
                "-p",
                "no:xdist",
                "tests/a11y/test_a11y_axe.py",
            ],
            cwd=proj,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_it_skips_unless_the_browser_tier_is_asked_for(self, tmp_path):
        r = self._pytest(self._project(tmp_path), {})
        assert r.returncode == 0, r.stdout + r.stderr
        assert "skipped" in r.stdout and "A11Y_TIERS" in r.stdout

    def test_asked_for_without_playwright_it_errors_naming_it(self, tmp_path):
        """#888: a skip here left a plain `pytest` command in CI green."""
        shim = tmp_path / "shim" / "playwright"
        shim.mkdir(parents=True)
        (shim / "__init__.py").write_text("raise ImportError('no playwright here')\n")
        env = {"A11Y_TIERS": "browser", "PYTHONPATH": str(shim.parent)}
        r = self._pytest(self._project(tmp_path), env)
        assert r.returncode == 1 and "1 error" in r.stdout, r.stdout + r.stderr
        assert "no playwright here" in r.stdout

    def test_asked_for_a_skip_in_the_repos_setup_is_an_error(self, tmp_path):
        proj = self._project(tmp_path)
        (proj / "tests" / "a11y" / "conftest.py").write_text(
            "import pytest\n\n@pytest.fixture\ndef a11y_urls():\n"
            "    pytest.skip('the test database URL is not set')\n"
        )
        shim = tmp_path / "shim" / "playwright"
        shim.mkdir(parents=True)
        (shim / "__init__.py").write_text("")
        (shim / "sync_api.py").write_text("")
        env = {"A11Y_TIERS": "browser", "PYTHONPATH": str(shim.parent)}
        r = self._pytest(proj, env)
        assert r.returncode == 1 and "1 error" in r.stdout, r.stdout + r.stderr
        assert "the test database URL is not set" in r.stdout

    def test_6316_a_space_in_the_tier_list_still_asks_for_it(self, tmp_path):
        env = {"A11Y_TIERS": "render, browser"}
        r = self._pytest(self._project(tmp_path), env)
        assert r.returncode == 1 and "error" in r.stdout, r.stdout


class TestBladeSpec:
    SPEC = GUARD / "a11y-axe.spec.js"

    def test_it_reads_tags_and_screens_from_the_repos_json(self):
        src = self.SPEC.read_text()
        assert "@axe-core/playwright" in src
        assert "a11y-screens.json" in src
        assert re.search(r"withTags\(\s*config\.tags\s*\)", src)
        assert "minScreens" in src

    def test_the_screens_template_drafts_the_22_aa_tags(self, ax):
        data = json.loads((GUARD / "a11y-screens.json.template").read_text())
        assert data["tags"] == ax.tags_for("WCAG 2.2 AA")

    def test_guard_md_names_the_node_floor(self):
        assert self._node_floor() == (22, 12)

    @staticmethod
    def _node_floor():
        # The spec's own dependency sets the floor: @axe-core/playwright
        # 4.14.1 declares node >=22.12.0. A node below it (Ubuntu 24.04
        # packages 18.19) can't run the spec at all, so it can't judge it.
        doc = (SKILL / "references" / "guard.md").read_text()
        m = re.search(r"\(Node ≥ (\d+)\.(\d+)\)", doc)
        assert m, "guard.md's tier table names no Node floor"
        return int(m.group(1)), int(m.group(2))

    @pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
    def test_it_parses_as_a_module(self, tmp_path):
        out = subprocess.run(["node", "--version"], capture_output=True, text=True)
        have = tuple(int(p) for p in out.stdout.strip().lstrip("v").split(".")[:2])
        floor = self._node_floor()
        if have < floor:
            pytest.skip(f"node {out.stdout.strip()} is below the spec's floor {floor}")
        copy = tmp_path / "spec.mjs"
        copy.write_text(self.SPEC.read_text())
        r = subprocess.run(
            ["node", "--check", str(copy)], capture_output=True, text=True
        )
        assert r.returncode == 0, r.stderr
