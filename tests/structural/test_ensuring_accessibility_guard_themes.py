"""The browser tier sweeps every theme, with the page held still (#870).

power-map's axe sweep read the page as loaded, so it was green while its dark
theme failed 1.4.3 on 25 of 37 pages. The operator's picks on #870:

- a repo names its themes in an optional `a11y_themes` fixture, `{name:
  callable(page)}`; without it each page is swept once, as loaded;
- a site that names none and repaints when the OS asks for dark **fails**,
  since a second theme nobody named would read green.

A themes fixture can be wrong in ways that read green too, so the sweep also
fails on one theme named alone, on two that look the same on every page, on a
first theme that doesn't undo the others, and on an OS palette that looks like
none of the themes named (skills CR 5916).

axe misreads a page in motion, so each frame is held still before each scan.

This repo's venv has no Playwright, so the copied test runs against a stub of
its sync API, serving a site this file describes. What the page scripts do in
a real browser isn't judged here; that was measured by hand on Chromium.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
GUARD = REPO_ROOT / "skills" / "ensuring-accessibility" / "assets" / "guard"

# A site: `os_dark` repaints with the OS, to the look `os_look` names (dark);
# `bad` maps a look to its violations; `plain` lists URLs no theme touches;
# `late` answers an OS change only once a frame has painted, as a matchMedia
# listener does; `flicker` gives links another color at each load. A theme is
# set by `set:<look>` (outright) or `add:<look>` (a class left on; dark wins).
STUB = """\
import json, os

SITE = json.loads(os.environ["STUB_SITE"])


def log(*words):
    with open(os.environ["STUB_LOG"], "a") as f:
        f.write(" ".join(str(w) for w in words) + "\\n")


class Response:
    status = 200

    class request:
        redirected_from = None


class Page:
    def __init__(self):
        self.url, self.os, self.classes, self.steady = "", "light", [], False
        self.seen_os, self.loads = "light", 0
        self.frames = [self]

    def emulate_media(self, color_scheme):
        self.os = color_scheme
        if not SITE.get("late"):
            self.seen_os = color_scheme

    def goto(self, url):
        self.url, self.classes, self.steady = url, [], False
        self.seen_os = self.os
        self.loads += 1
        log("goto", url.rsplit("/", 1)[1], self.os)
        return Response

    def look(self):
        if self.url.rsplit("/", 1)[1] in SITE.get("plain", []):
            return "light"
        if self.classes:
            return "dark" if "dark" in self.classes else self.classes[-1]
        if SITE.get("os_dark") and self.seen_os == "dark":
            return SITE.get("os_look", "dark")
        return "light"

    def add_script_tag(self, content):
        pass

    def evaluate(self, js, arg=None):
        verb, _, look = js.partition(":")
        if verb == "set":
            self.classes = [look]
        elif verb == "add":
            self.classes.append(look)
        elif "axe.run" in js:
            log("scan", self.url.rsplit("/", 1)[1], self.look(), "steady" if self.steady else "moving")
            return [
                {"id": i, "impact": "serious", "help": "h", "helpUrl": "u", "nodes": ["#x"]}
                for i in SITE.get("bad", {}).get(self.look(), [])
            ]
        elif "window.axe" in js:
            return True
        elif "getAnimations" in js:
            self.steady = True
        elif "requestAnimationFrame" in js:
            self.seen_os = self.os
        elif "matchMedia" in js:
            return self.os == "dark"
        elif "getComputedStyle" in js:
            link = self.loads if SITE.get("flicker") else 0
            return {"body": self.look(), "a": link}
        else:
            raise AssertionError("the stub doesn't know " + js)


class Browser:
    def new_page(self, bypass_csp):
        return Page()

    def close(self):
        pass


class sync_playwright:
    class chromium:
        launch = staticmethod(Browser)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass
"""

CONFTEST = """\
import importlib.util
import sys
from pathlib import Path

import pytest

# The vendored axe isn't in this repo; its loading has its own tests.
spec = importlib.util.spec_from_file_location("_a11y_axe_check", Path(__file__).parent / "axe_check.py")
helper = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = helper
spec.loader.exec_module(helper)
helper.load_axe = lambda vendor: ("stub", "src")

@pytest.fixture
def a11y_urls():
    return ["/one", "/two"]

@pytest.fixture
def a11y_axe_tags():
    return ["wcag2aa"]

@pytest.fixture
def a11y_prepare_page():
    return lambda page: None

@pytest.fixture
def a11y_min_pages():
    return 2

@pytest.fixture
def a11y_base_url():
    return "http://h/"
"""

TOGGLE = {
    "light": 'lambda p: p.evaluate("set:light")',
    "dark": 'lambda p: p.evaluate("set:dark")',
}
OS = {
    "light": 'lambda p: p.emulate_media(color_scheme="light")',
    "dark": 'lambda p: p.emulate_media(color_scheme="dark")',
}


def _fixture(themes: dict) -> str:
    body = ", ".join(f"{k!r}: {v}" for k, v in themes.items())
    return f"\n@pytest.fixture\ndef a11y_themes():\n    return {{{body}}}\n"


def _sweep(tmp_path: Path, site: dict, fixture: str = ""):
    """The copied test over `site`: its result, and what the browser did."""
    proj = tmp_path / "proj"
    a11y = proj / "tests" / "a11y"
    a11y.mkdir(parents=True)
    for name in ("axe_check.py", "test_a11y_axe.py"):
        shutil.copy(GUARD / name, a11y / name)
    (a11y / "conftest.py").write_text(CONFTEST + fixture)
    (proj / "playwright").mkdir()
    (proj / "playwright" / "__init__.py").write_text("")
    (proj / "playwright" / "sync_api.py").write_text(STUB)
    log = tmp_path / "log"
    log.write_text("")
    base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env = nested_pytest_env(tmp_path, base)
    env.update(
        A11Y_TIERS="browser",
        PYTHONPATH=str(proj),
        STUB_SITE=json.dumps(site),
        STUB_LOG=str(log),
    )
    args = ["-q", "-p", "no:cacheprovider", "-p", "no:xdist", "tests/a11y"]
    r = subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=proj,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    return r, log.read_text().splitlines()


def _scans(log: list) -> list:
    return [line.split()[1:3] for line in log if line.startswith("scan ")]


class TestOneTheme:
    def test_a_conftest_without_the_fixture_sweeps_each_page_once(self, tmp_path):
        r, log = _sweep(tmp_path, {})
        assert r.returncode == 0, r.stdout
        assert _scans(log) == [["one", "light"], ["two", "light"]]

    def test_the_drafted_default_is_the_same(self, tmp_path):
        r, log = _sweep(tmp_path, {}, _fixture({}))
        assert r.returncode == 0, r.stdout
        assert _scans(log) == [["one", "light"], ["two", "light"]]

    def test_a_violation_names_the_page_and_no_theme(self, tmp_path):
        r, _ = _sweep(tmp_path, {"bad": {"light": ["color-contrast"]}})
        assert r.returncode == 1
        assert "1 axe violations on /one:" in r.stdout, r.stdout

    def test_a_site_that_goes_dark_with_the_os_must_name_its_themes(self, tmp_path):
        r, _ = _sweep(tmp_path, {"os_dark": True})
        assert r.returncode == 1, r.stdout
        assert "/one repaints when the OS asks for dark" in r.stdout, r.stdout
        assert "no theme is named" in r.stdout and "a11y_themes" in r.stdout

    def test_5920_every_page_is_checked_not_the_first(self, tmp_path):
        r, _ = _sweep(tmp_path, {"os_dark": True, "plain": ["one"]})
        assert r.returncode == 1
        assert "/two repaints" in r.stdout and "/one repaints" not in r.stdout

    def test_5921_content_that_changes_between_loads_is_no_theme(self, tmp_path):
        r, _ = _sweep(tmp_path, {"flicker": True})
        assert r.returncode == 0, r.stdout

    def test_5921_a_second_look_is_still_seen_behind_such_content(self, tmp_path):
        r, _ = _sweep(tmp_path, {"flicker": True, "os_dark": True})
        assert r.returncode == 1 and "/one repaints" in r.stdout, r.stdout

    def test_each_page_is_loaded_as_the_repo_set_it(self, tmp_path):
        """The dark load doesn't leak into the next page's sweep."""
        _, log = _sweep(tmp_path, {})
        assert [ln.split()[1:] for ln in log if ln.startswith("goto")] == [
            ["one", "light"],
            ["one", "dark"],
            ["two", "light"],
            ["two", "dark"],
        ]


class TestNamedThemes:
    def test_a_dark_only_contrast_failure_turns_the_sweep_red(self, tmp_path):
        site = {"bad": {"dark": ["color-contrast"]}}
        r, log = _sweep(tmp_path, site, _fixture(TOGGLE))
        assert r.returncode == 1, r.stdout
        assert "1 axe violations on /one [dark]:" in r.stdout, r.stdout
        assert "[light]" not in r.stdout
        assert _scans(log) == [
            ["one", "light"],
            ["one", "dark"],
            ["two", "light"],
            ["two", "dark"],
        ]

    def test_themes_the_os_sets_are_swept_too(self, tmp_path):
        r, log = _sweep(tmp_path, {"os_dark": True}, _fixture(OS))
        assert r.returncode == 0, r.stdout
        assert ["two", "light"] in _scans(log) and ["two", "dark"] in _scans(log)

    def test_every_scan_is_of_a_page_held_still(self, tmp_path):
        _, log = _sweep(tmp_path, {}, _fixture(TOGGLE))
        scans = [ln for ln in log if ln.startswith("scan ")]
        assert len(scans) == 4 and all(ln.endswith(" steady") for ln in scans), log

    def test_5916_an_os_palette_unlike_the_named_themes_is_unswept(self, tmp_path):
        """Two dark palettes, and only the toggled one named."""
        site = {"os_dark": True, "os_look": "os-dark"}
        r, _ = _sweep(tmp_path, site, _fixture(TOGGLE))
        assert r.returncode == 1, r.stdout
        assert "/one repaints when the OS asks for dark" in r.stdout
        assert "none of the themes named (light, dark) looks like it" in r.stdout

    def test_5916_an_os_palette_like_a_named_theme_is_swept(self, tmp_path):
        r, _ = _sweep(tmp_path, {"os_dark": True}, _fixture(TOGGLE))
        assert r.returncode == 0, r.stdout

    def test_5916_a_look_as_loaded_that_no_theme_has(self, tmp_path):
        themes = {k: v.replace("set:light", "set:sepia") for k, v in TOGGLE.items()}
        r, _ = _sweep(tmp_path, {}, _fixture(themes))
        assert r.returncode == 1 and "a look of its own as loaded" in r.stdout

    def test_5917_a_page_that_answers_the_os_from_a_listener(self, tmp_path):
        r, log = _sweep(tmp_path, {"os_dark": True, "late": True}, _fixture(OS))
        assert r.returncode == 0, r.stdout
        assert ["one", "dark"] in _scans(log) and ["two", "dark"] in _scans(log)

    def test_a_page_no_theme_touches_is_no_failure(self, tmp_path):
        r, _ = _sweep(tmp_path, {"plain": ["one"]}, _fixture(TOGGLE))
        assert r.returncode == 0, r.stdout


class TestAThemesFixtureThatIsWrong:
    def test_one_theme_named_alone(self, tmp_path):
        r, _ = _sweep(tmp_path, {}, _fixture({"dark": TOGGLE["dark"]}))
        assert r.returncode == 1 and "name the default theme too" in r.stdout

    def test_themes_that_all_look_the_same(self, tmp_path):
        """`emulate_media` on a site that only a class turns dark."""
        r, _ = _sweep(tmp_path, {}, _fixture(OS))
        assert r.returncode == 1
        assert "light and dark look the same on every page" in r.stdout, r.stdout

    def test_5922_one_of_three_that_sets_nothing(self, tmp_path):
        themes = {"light": TOGGLE["light"], "dark": "lambda p: None"}
        themes["contrast"] = 'lambda p: p.evaluate("set:contrast")'
        r, _ = _sweep(tmp_path, {}, _fixture(themes))
        assert r.returncode == 1
        assert "light and dark look the same on every page" in r.stdout, r.stdout

    def test_a_first_theme_that_sets_nothing(self, tmp_path):
        themes = {"light": "lambda p: None", "dark": OS["dark"]}
        r, _ = _sweep(tmp_path, {"os_dark": True}, _fixture(themes))
        assert r.returncode == 1
        assert "set again after dark, theme light looks different" in r.stdout

    def test_a_class_left_on(self, tmp_path):
        themes = {k: v.replace("set:", "add:") for k, v in TOGGLE.items()}
        r, _ = _sweep(tmp_path, {}, _fixture(themes))
        assert r.returncode == 1 and "must undo the others" in r.stdout, r.stdout

    def test_a_fixture_that_asks_for_one_that_does_not_exist(self, tmp_path):
        """Not "no fixture": reading it as one theme would hide the mistake."""
        broken = "\n@pytest.fixture\ndef a11y_themes(nope):\n    return {}\n"
        r, _ = _sweep(tmp_path, {}, broken)
        assert r.returncode == 1 and "fixture 'nope' not found" in r.stdout


def _js(text: str, start: str, end: str) -> str:
    """The code from `start` to `end`, on one line."""
    assert text.count(start) == 1, start
    code = text.split(start, 1)[1].split(end, 1)[0]
    return re.sub(r"\s+", " ", code).replace("(tag)", "tag").strip()


class TestTheNodeSpec:
    """`a11y-axe.spec.js` does the same, from `themes` in a11y-screens.json. No
    Node package is installed here, so what it does was measured by hand."""

    SPEC = (GUARD / "a11y-axe.spec.js").read_text()
    HELPER = (GUARD / "axe_check.py").read_text()

    def test_it_holds_the_page_still_the_same_way(self):
        start, end = "if (!window.__a11ySteady) {", "\n}"
        assert _js(self.SPEC, start, end) == _js(self.HELPER, start, end)

    def test_it_waits_for_a_listener_the_same_way(self):
        start, end = "=> {\n  requestAnimationFrame(", "1000)"
        assert _js(self.SPEC, start, end) == _js(self.HELPER, start, end)

    def test_it_reads_the_same_paint(self):
        start, end = "Object.fromEntries(", "}))"
        assert _js(self.SPEC, start, end) == _js(self.HELPER, start, end)

    def test_themes_are_optional_and_each_is_its_own_test(self):
        assert "config.themes ?? {}" in self.SPEC
        assert "[${themeName}]" in self.SPEC

    def test_5918_each_look_has_a_page_of_its_own(self):
        look = _js(self.SPEC, "async function look(", "\n}")
        assert "context.newPage()" in look and "page.close()" in look


class TestHeldStill:
    HELPER = (GUARD / "axe_check.py").read_text()

    def test_5919_an_endless_animation_is_paused_not_cancelled(self):
        assert "a.pause()" in self.HELPER and ".cancel()" not in self.HELPER

    def test_5923_what_an_inflight_region_hides_stays_hidden(self):
        assert ".htmx-request *" not in self.HELPER


def test_6316_a_skip_in_prepare_page_is_not_a_skipped_sweep(tmp_path):
    """#888: a login helper that skips left the whole tier green."""
    skipper = (
        "\n@pytest.fixture\ndef a11y_prepare_page():\n"
        "    return lambda page: pytest.skip('no test user')\n"
    )
    r, _ = _sweep(tmp_path, {}, skipper)
    assert r.returncode == 1 and "no test user" in r.stdout, r.stdout
