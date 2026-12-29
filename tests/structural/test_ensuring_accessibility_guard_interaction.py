"""The `interaction` tier: `test_a11y_interaction.py`, run for real (#888).

The tier was named in `tooling.md` and `baseline.md` with nothing behind it, so
two adopters descoped their keyboard and swap checks. The operator settled the
shape on #888: the copied test holds what is the same in every repo, and one
drafted fixture, `a11y_interactions`, says which control opens what and what a
swap should say.

What it checks (focus, Escape, Back, what a live region is given) exists only
in a real browser, so this runs the copied test in Chromium over the site in
`tests/fixtures/a11y-interaction/app.py`. Each old fault is put back alone and
must turn its own test red, with a message that names it.

Without Playwright or its Chromium these skip, saying how to install them;
`A11Y_BROWSER_REQUIRED=1` makes that a failure. The tests of an empty or
misspelt draft need no browser verdict but run the same way.
"""

import functools
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "ensuring-accessibility"
GUARD = SKILL / "assets" / "guard"
SITE = REPO_ROOT / "tests" / "fixtures" / "a11y-interaction" / "app.py"
ASSET = "test_a11y_interaction.py"
HOW = (
    "Install it with `pip install -r requirements-test.txt && playwright install "
    "chromium`. Set A11Y_BROWSER_REQUIRED=1 to make this a failure."
)

TESTS = {
    "test_modals",
    "test_disclosures",
    "test_swaps",
    "test_states",
    "test_sticky",
    "test_back",
    "test_reflow",
}

CONFTEST = """\
import os, re, socket, subprocess, sys, time, urllib.request
import pytest


@pytest.fixture(scope="module")
def a11y_base_url():
    if os.environ.get("NO_DATABASE"):
        pytest.skip("the test database URL is not set")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "PORT": str(port)}
    server = subprocess.Popen([sys.executable, os.environ["SITE"]], env=env)
    url = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            urllib.request.urlopen(url + "/other").close()
            break
        except OSError:
            time.sleep(0.05)
    yield url
    server.terminate()
    server.wait()


@pytest.fixture
def a11y_urls():
    return ["/", "/other"]


@pytest.fixture
def a11y_min_pages():
    return int(os.environ.get("MIN_PAGES", "2"))


@pytest.fixture
def a11y_axe_tags():
    return ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]


@pytest.fixture
def a11y_prepare_page(a11y_base_url):
    cookie = {"name": "user", "value": "1", "url": a11y_base_url}
    return lambda page: page.context.add_cookies([cookie])
"""

DRAFT = """
@pytest.fixture
def a11y_interactions():
    return {
        "modals": [
            {
                "name": "delete dialog",
                "url": "/",
                "press": "#del",
                "panel": 'role=dialog[name="Delete row"]',
            },
        ],
        "disclosures": [
            {
                "name": "filter",
                "url": "/",
                "press": "#toggle",
                "panel": 'role=group[name="Filter"]',
                "leave": "#other",
            },
        ],
        "swaps": [
            {
                "name": "paging",
                "url": "/",
                "press": "#next",
                "says": "3 rows",
                "request": "**/data*",
                "fails": "Failed: try again",
            },
            {
                "name": "search",
                "url": "/",
                "press": "#q",
                "type": "lodge",
                "says": re.compile("Results for lodge"),
            },
            {
                "name": "save in the dialog",
                "url": "/",
                "before": lambda page: page.locator("#del").press("Enter"),
                "press": "#save",
                "says": "Saved",
            },
            {"name": "banner", "url": "/?flash=1", "says": "Alias saved."},
        ],
        "states": [
            {"url": "/nope", "status": 404},
            {"url": "/", "signed_out": True},
            {
                "name": "filter open",
                "url": "/",
                "before": lambda page: page.locator("#toggle").press("Enter"),
                "shows": "#panel",
            },
        ],
        "sticky": [{"url": "/", "height": 420}],
    }
"""


# Good widgets that a test tends to fail wrongly, and every key a scenario takes.
WIDGETS = """
@pytest.fixture
def a11y_themes():
    def theme(name):
        def set_it(page):
            page.evaluate("name => { localStorage.theme = name; }", name)
            page.reload()
        return set_it

    return {"light": theme("light"), "dark": theme("dark")}


@pytest.fixture
def a11y_urls():
    return ["/widgets", "/drawer"]


@pytest.fixture
def a11y_interactions():
    w = "/widgets"
    return {
        "modals": [{"name": "ask", "url": w, "press": "#ask", "panel": "#modal"}],
        "disclosures": [
            {
                "name": "phone menu",
                "url": w,
                "width": 320,
                "press": "#burger",
                "panel": "#phone",
                "leave": "#away",
            },
            {
                "name": "actions",
                "url": w,
                "press": "#actions",
                "key": "ArrowDown",
                "panel": "#menu",
            },
            {
                "name": "more",
                "url": w,
                "press": "#more summary",
                "panel": "#more p",
                "escape": False,
            },
            {"name": "tips", "url": w, "press": "#tips", "panel": "#tips-panel"},
        ],
        "swaps": [
            {"name": "steps", "url": w + "#x", "press": "#steps", "says": "3 rows"},
            {
                "name": "load",
                "url": w,
                "press": "#load",
                "busy": "Loading",
                "says": "5 rows",
                "focus": "#list",
            },
            {"name": "reveal", "url": w, "press": "#reveal", "says": "4 rows"},
            {"name": "show", "url": w, "press": "#show", "says": "2 rows"},
        ],
        "states": [{"url": "/admin", "status": 403, "headers": {"X-User": "reader"}}],
        "sticky": [{"url": w}],
    }
"""


@functools.lru_cache(maxsize=1)
def _browser_problem() -> str | None:
    """Why the real browser can't run here, or None."""
    code = (
        "from playwright.sync_api import sync_playwright\n"
        "with sync_playwright() as p:\n    p.chromium.launch().close()\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    if r.returncode == 0:
        return None
    return f"Playwright's Chromium can't start here. {HOW}\n{r.stderr[-400:]}"


@pytest.fixture
def browser():
    problem = _browser_problem()
    if problem and os.environ.get("A11Y_BROWSER_REQUIRED", "") not in ("", "0"):
        pytest.fail(problem)
    if problem:
        pytest.skip(problem)


@pytest.fixture
def vendor():
    """Real axe, when it has been fetched once; else a stub that finds nothing.

    The suite makes no network call, so only a run with A11Y_AXE_VENDOR set
    (a directory `fetch-axe.sh --dest` filled) judges the axe half."""
    real = os.environ.get("A11Y_AXE_VENDOR")
    return Path(real) if real else None


STUB_AXE = """\
window.axe = { run: async () => {
  const low = [...document.querySelectorAll('.bad')].filter(e => e.checkVisibility());
  return { violations: low.length ? [{ id: 'color-contrast', impact: 'serious',
    help: 'low contrast', helpUrl: '', nodes: [{ target: ['.bad'] }] }] : [] };
} };
"""


def _project(tmp_path: Path, vendor: Path | None, draft: str) -> Path:
    a11y = tmp_path / "proj" / "tests" / "a11y"
    (a11y / "vendor").mkdir(parents=True)
    helper = (GUARD / "axe_check.py").read_text()
    if vendor:
        for f in vendor.glob("axe-core-*.min.js"):
            shutil.copy(f, a11y / "vendor")
    else:
        import hashlib

        (a11y / "vendor" / "axe-core-4.14.1.min.js").write_text(STUB_AXE)
        sha = hashlib.sha256(STUB_AXE.encode()).hexdigest()
        helper = re.sub(r'("4\.14\.1": ")[0-9a-f]{64}', rf"\g<1>{sha}", helper)
    (a11y / "axe_check.py").write_text(helper)
    shutil.copy(GUARD / ASSET, a11y / ASSET)
    (a11y / "conftest.py").write_text(CONFTEST + draft)
    return a11y.parents[1]


@pytest.fixture
def tier(tmp_path, vendor):
    """Runs the copied test: `tier(only, faults=…, draft=…, **env)`."""

    def run(only: str = "", faults: str = "", draft: str = DRAFT, **extra):
        proj = _project(tmp_path, vendor, textwrap.dedent(draft))
        base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env = nested_pytest_env(tmp_path, base)
        env.update(A11Y_TIERS="interaction", FAULTS=faults, SITE=str(SITE))
        env.update(extra)
        args = ["-q", "-rs", "--tb=short", "-p", "no:cacheprovider", "-p", "no:xdist"]
        target = f"tests/a11y/{ASSET}" + (f"::{only}" if only else "")
        return subprocess.run(
            [sys.executable, "-m", "pytest", *args, target],
            cwd=proj,
            capture_output=True,
            text=True,
            env=env,
        )

    return run


@pytest.mark.usefixtures("browser")
class TestInABrowser:
    def test_the_clean_site_passes_every_test(self, tier):
        r = tier()
        assert r.returncode == 0, r.stdout
        assert f"{len(TESTS)} passed" in r.stdout and "skipped" not in r.stdout

    @pytest.mark.parametrize(
        ("fault", "only", "says"),
        [
            ("no_escape", "test_disclosures", "filter: Escape does not close it"),
            (
                "covers",
                "test_disclosures",
                r"it covers the control in focus: <a.*2\.4\.11",
            ),
            (
                "covers_320",
                "test_disclosures",
                r"at 320px, left open, it covers the control in focus",
            ),
            ("contrast", "test_disclosures", r"filter: 1 axe violations.*open"),
            ("leak", "test_modals", "Tab reaches the page behind it"),
            ("no_return", "test_modals", "after Escape, focus is on the page itself"),
            ("no_focus", "test_modals", "focus does not move into it"),
            (
                "drop_focus",
                "test_swaps",
                r"focus is on the page itself, not on #next.*2\.4\.3",
            ),
            ("silent", "test_swaps", r"nothing was announced.*'3 rows'.*4\.1\.3"),
            ("live_table", "test_swaps", r"announced .*A B C.*3 rows.*expected only"),
            ("inserted", "test_swaps", "'3 rows' arrived with its live region"),
            ("hidden_line", "test_swaps", "paging: .*nothing was announced"),
            ("behind", "test_swaps", "save in the dialog: nothing was announced"),
            ("late_banner", "test_swaps", "banner: nothing was announced"),
            (
                "fail_silent",
                "test_swaps",
                r"(?s)on a 500: nothing was.*on a dropped connection: nothing was",
            ),
            (
                "drop_silent",
                "test_swaps",
                r"paging: on a dropped connection: nothing was",
            ),
            ("no_retry", "test_swaps", "tried again: nothing was announced"),
            ("back", "test_back", "filter: after Back, #toggle does not open"),
            ("error_page", "test_states", "/nope: 1 axe violations"),
            ("signed_out", "test_states", "/: 1 axe violations"),
            ("contrast", "test_states", "filter open: 1 axe violations"),
            ("sticky", "test_sticky", r"<a href=.* is hidden under <footer.*2\.4\.11"),
            ("wide", "test_reflow", r"/: scrolls sideways by \d+px at 320px.*1\.4\.10"),
        ],
    )
    def test_an_old_fault_put_back_turns_it_red(self, tier, fault, only, says):
        # Most faults are a silence, waited out in full: a short wait here, and
        # the asset's own in the clean run, which must reach every state.
        r = tier(only, faults=fault, A11Y_WAIT_MS="1500")
        assert r.returncode == 1 and "1 failed" in r.stdout, r.stdout
        assert re.search(says, r.stdout), r.stdout

    @pytest.mark.parametrize("only", sorted(TESTS))
    def test_good_widgets_pass(self, tier, only):
        """CR 6318-6335: each kind here once failed a page that works."""
        r = tier(only, draft=WIDGETS)
        assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout

    @pytest.mark.parametrize(
        ("fault", "only", "says"),
        [
            ("shift_leak", "test_modals", r"Shift\+Tab reaches the page behind it"),
            ("inner_escape", "test_modals", "ask: Escape does not close it"),
            ("contrast_modal", "test_modals", "ask: 1 axe violations"),
            ("dark_panel", "test_disclosures", r"tips: 1 axe violations.*\[dark\]"),
            ("dead_menu", "test_back", "phone menu: after Back, #burger does not"),
            ("slow_dead_menu", "test_back", "phone menu: after Back, #burger does not"),
            ("late_table", "test_swaps", "load: announced .*A B C D"),
            ("no_tab_stop", "test_disclosures", r"tips: .*Tab never reaches.*2\.1\.1"),
        ],
    )
    def test_a_fault_in_a_widget_turns_it_red(self, tier, fault, only, says):
        r = tier(only, faults=fault, draft=WIDGETS)
        assert r.returncode == 1 and "1 failed" in r.stdout, r.stdout
        assert re.search(says, r.stdout), r.stdout

    def test_6322_an_interim_message_has_to_be_declared(self, tier):
        draft = WIDGETS.replace('"busy": "Loading",', "")
        r = tier("test_swaps", draft=draft)
        assert r.returncode == 1, r.stdout
        assert "load: announced ['Loading', '5 rows']" in r.stdout, r.stdout
        assert "'busy'" in r.stdout

    def test_6323_a_typed_search_can_fail_and_be_tried_again(self, tier):
        draft = DRAFT.replace(
            '"says": re.compile("Results for lodge"),',
            '"says": "Results for lodge", "request": "**/none", '
            '"fails": "Results for lodge",',
        )
        r = tier("test_swaps", draft=draft)
        assert r.returncode == 0, r.stdout

    def test_6333_a_base_url_with_a_path_keeps_it(self, tier):
        draft = DRAFT + (
            "\n@pytest.fixture\ndef a11y_base_url():\n    return os.environ['BASE']\n"
        )
        r = tier("test_reflow", draft=draft, BASE="http://127.0.0.1:9/app")
        assert "127.0.0.1:9/app/other" in r.stdout, r.stdout

    def test_6334_a_sentence_for_back_that_a_swap_disproves(self, tier):
        draft = DRAFT.replace('"leave": "#other",', "").replace(
            '"sticky": [', '"back": "nothing goes Back", "sticky": ['
        )
        r = tier("test_swaps", draft=draft)
        assert r.returncode == 1 and "changes the address" in r.stdout, r.stdout

    def test_one_broken_scenario_does_not_hide_the_next(self, tier):
        draft = DRAFT.replace('"press": "#del",\n', '"press": "#gone",\n', 1).replace(
            '"modals": [',
            '"modals": [{"name": "second", "url": "/", "press": "#del", "panel": "#nope"},',
        )
        r = tier("test_modals", draft=draft, A11Y_WAIT_MS="1500")
        assert r.returncode == 1, r.stdout
        assert "second: " in r.stdout and "delete dialog: " in r.stdout
        assert "#gone" in r.stdout, "the control that wasn't there goes unnamed"

    def test_a_redirect_is_not_the_page_named(self, tier):
        draft = DRAFT.replace('"/nope", "status": 404', '"/moved"')
        r = tier("test_states", draft=draft)
        assert r.returncode == 1 and "/moved: redirected to" in r.stdout, r.stdout

    def test_a_panel_open_before_the_press_proves_nothing(self, tier):
        draft = DRAFT.replace("""'role=group[name="Filter"]'""", "'#main'")
        r = tier("test_disclosures", draft=draft)
        assert r.returncode == 1 and "already shown" in r.stdout, r.stdout

    def test_fewer_pages_than_the_floor_fails(self, tier):
        r = tier("test_reflow", MIN_PAGES="3")
        assert r.returncode == 1 and "below the floor of 3" in r.stdout, r.stdout


REASONS = """
@pytest.fixture
def a11y_interactions():
    return {
        "modals": "no page opens a dialog",
        "disclosures": "no menus",
        "swaps": "no page swaps content",
        "states": "the sweep reaches every state",
        "sticky": "nothing is sticky",
        "back": "no scripted navigation",
    }
"""


@pytest.mark.usefixtures("browser")
class TestAnEmptyRunFails:
    """The second adopter's first run skipped everything, and looked fine."""

    def test_a_setup_skip_is_an_error_once_the_tier_is_asked_for(self, tier):
        r = tier(NO_DATABASE="1")
        assert r.returncode == 1 and f"{len(TESTS)} errors" in r.stdout, r.stdout
        assert "the test database URL is not set" in r.stdout

    @pytest.mark.parametrize("where", ["prepare", "before"])
    def test_6316_a_skip_in_the_repos_own_callables_fails(self, tier, where):
        skipper = "lambda page: pytest.skip('no test user')"
        draft = DRAFT.replace('"url": "/",', f'"url": "/", "before": {skipper},', 1)
        if where == "prepare":
            draft = DRAFT + (
                f"\n@pytest.fixture\ndef a11y_prepare_page():\n    return {skipper}\n"
            )
        r = tier("test_modals", draft=draft)
        assert r.returncode == 1 and "no test user" in r.stdout, r.stdout
        assert "skipped" not in r.stdout.splitlines()[-1]

    def test_6316_a_space_in_the_tier_list_still_asks_for_it(self, tier):
        r = tier("test_reflow", A11Y_TIERS="browser, interaction")
        assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout

    def test_a_group_with_a_reason_skips_and_shows_it(self, tier):
        r = tier(draft=REASONS)
        assert r.returncode == 0 and "1 passed, 6 skipped" in r.stdout, r.stdout
        assert "declared: no page opens a dialog" in r.stdout

    @pytest.mark.parametrize(
        ("old", "new", "only", "says"),
        [
            ('"no menus"', "[]", "test_disclosures", "'disclosures' is empty"),
            ('"no menus"', '" "', "test_disclosures", "'disclosures' is empty"),
            (
                '"modals": "no page',
                '"modal": "no page',
                "test_modals",
                "'modal' is not a group",
            ),
            (
                '"modals": "no page opens a dialog",',
                "",
                "test_modals",
                "'modals' is missing",
            ),
            (
                '"no page swaps content"',
                '[{"url": "/", "press": "#next", "say": "3 rows"}]',
                "test_swaps",
                "unknown key 'say'",
            ),
            (
                '"no page swaps content"',
                '[{"url": "/", "press": "#next"}]',
                "test_swaps",
                "needs 'says' or 'fails'",
            ),
            (
                '"no page swaps content"',
                '[{"url": "/", "press": "#next", "fails": "x"}]',
                "test_swaps",
                "'fails' needs 'request' and 'press'",
            ),
            ('"no menus"', '[{"url": "/"}]', "test_disclosures", "needs 'press'"),
            (
                '"the sweep reaches every state"',
                '[{"url": "/", "before": print}]',
                "test_states",
                "'before' needs 'shows'",
            ),
        ],
    )
    def test_a_draft_that_checks_nothing_fails(self, tier, old, new, only, says):
        assert old in REASONS
        r = tier(only, draft=REASONS.replace(old, new, 1))
        assert r.returncode == 1 and says in r.stdout, r.stdout

    def test_back_that_nothing_tries_needs_a_reason(self, tier):
        draft = REASONS.replace('        "back": "no scripted navigation",\n', "")
        r = tier("test_back", draft=draft)
        assert r.returncode == 1 and "nothing goes Back" in r.stdout, r.stdout

    def test_back_can_not_be_both_tried_and_declared_absent(self, tier):
        draft = DRAFT.replace('"sticky": [', '"back": "none", "sticky": [')
        r = tier("test_back", draft=draft)
        assert r.returncode == 1 and "has a 'leave'" in r.stdout, r.stdout


class Clock:
    """A page whose time passes only when the guard waits, so what it catches
    doesn't depend on how busy the machine is (#937)."""

    def __init__(self, answer):
        self.now, self.answer = 0, answer

    def wait_for_timeout(self, ms):
        self.now += ms

    def locator(self, _selector):
        return SimpleNamespace(count=lambda: 0)

    def evaluate(self, _script, _arg=None):
        return self.answer(self)


class TestHowLongTheGuardWaits:
    """The site's faults happen at once, so these hold the waits themselves:
    a fault that comes later, and the limit `guard.md` states."""

    @pytest.fixture
    def guard(self, monkeypatch):
        monkeypatch.delenv("A11Y_WAIT_MS", raising=False)
        spec = importlib.util.spec_from_file_location("_a11y_tier", GUARD / ASSET)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    @pytest.mark.parametrize(
        ("leaves", "ends"),
        [(50, "body"), (150, "body"), (200, "body"), (201, "control")],
    )
    def test_focus_that_moves_away_again(self, guard, leaves, ends):
        page = Clock(lambda c: {"at": "control" if c.now < leaves else "body"})
        found = guard._focus_on(SimpleNamespace(page=page), {}, "control")
        assert found["at"] == ends

    @pytest.mark.parametrize(("then", "caught"), [(100, 1), (1000, 1), (1001, 0)])
    def test_something_else_said_after_the_sentence(self, guard, then, caught):
        due = [(0, "5 rows"), (then, "A B C D")]

        def take(clock):
            said = [text for at, text in due if at <= clock.now]
            due[:] = [x for x in due if x[0] > clock.now]
            return [{"text": text, "arrived": False} for text in said]

        problems = guard._heard(SimpleNamespace(page=Clock(take)), "5 rows")
        assert len(problems) == caught, problems

    def test_guard_md_states_the_limit(self, guard):
        doc = " ".join((SKILL / "references" / "guard.md").read_text().split())
        assert f"stayed put for {2 * guard.STILL_MS} ms" in doc


class TestWithoutABrowser:
    def test_not_asked_for_it_skips_and_starts_nothing(self, tier):
        r = tier(A11Y_TIERS="browser", NO_DATABASE="1")
        assert r.returncode == 0 and f"{len(TESTS)} skipped" in r.stdout, r.stdout
        assert "A11Y_TIERS=interaction" in r.stdout

    def test_asked_for_without_playwright_it_errors(self, tier, tmp_path):
        shim = tmp_path / "shim" / "playwright"
        shim.mkdir(parents=True)
        (shim / "__init__.py").write_text("raise ImportError('no playwright here')\n")
        r = tier(PYTHONPATH=str(shim.parent))
        assert r.returncode == 1 and "errors" in r.stdout, r.stdout
        assert "no playwright here" in r.stdout

    def test_the_draft_names_every_group_and_fails_until_filled(self):
        src = (GUARD / "conftest.py.template").read_text()
        body = src.split("def a11y_interactions(", 1)[1].split("\n@pytest", 1)[0]
        assert "pytest.fail(" in body
        for group in ("modals", "disclosures", "swaps", "states", "sticky", "back"):
            assert f'"{group}"' in body, group

    def test_guard_md_lists_the_tier_and_its_row(self):
        doc = (SKILL / "references" / "guard.md").read_text()
        assert re.search(rf"^\| interaction .*`{ASSET}`.*a11y_interactions", doc, re.M)
        assert (
            "- guard: interaction | ship | A11Y_TIERS=interaction "
            f"uv run pytest tests/a11y/{ASSET}"
        ) in doc
