"""The `announce` tier: `test_a11y_announce.py` and its page in Node (#888).

For a repo with no browser. The issue proposed `@guidepup/virtual-screen-reader`
for it, and a trial declined that: it speaks a region nobody can hear
(`display: none`, `aria-hidden`), and is silent about any region that arrives
with its text, so it failed correct error alerts. The interaction tier's own
recorder, run in jsdom, got all of those right.

So the asset is that recorder, word for word, with a page to run it in. These
run the copied pair over the interaction tier's fixture site, and each old
fault, put back alone, must turn it red with a message that names it.

They need Node and what `tests/fixtures/a11y-announce/` pins, and skip without
either, saying how to install it; `A11Y_JSDOM_REQUIRED=1` makes that a failure.
An independent review (CR 6340-6359) compared the tier with Chromium page by
page; `a11y_announce_pages.py` keeps those pages, and both tiers must agree.
"""

import ast
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from tests.structural import a11y_announce_pages as pages
from tests.structural import test_ensuring_accessibility_guard_interaction as chromium
from tests.utils.nested_pytest import nested_pytest_env

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "ensuring-accessibility"
GUARD = SKILL / "assets" / "guard"
SITE = REPO_ROOT / "tests" / "fixtures" / "a11y-interaction" / "app.py"
PINNED = Path("tests") / "fixtures" / "a11y-announce"
ASSET = "test_a11y_announce.py"
PAGE = "a11y-announce.mjs"

CONFTEST = """\
import os, re, socket, subprocess, sys, time, urllib.request
import pytest


@pytest.fixture(scope="module")
def a11y_base_url():
    if os.environ.get("NO_DATABASE"):
        pytest.skip("the test database URL is not set")
    if os.environ.get("BASE"):
        yield os.environ["BASE"]
        return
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
def a11y_interactions():
    return {"swaps": SWAPS}


"""

# The interaction tier's own draft, less the scenario that needs a browser.
SWAPS = """
SWAPS = [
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
    {"name": "banner", "url": "/?flash=1", "says": "Alias saved."},
]
"""

WIDGETS = """
w = "/widgets"
SWAPS = [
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
]
"""

CONTROLS = """
u = "/jsdom"
SWAPS = [
    {"name": "select", "url": u, "press": "role=combobox[name=\\"Kind\\"]",
     "key": "ArrowDown", "says": "Kind Two"},
    {"name": "field", "url": u, "press": "#word", "says": "Found by button"},
    {"name": "button", "url": u, "press": "role=button[name=/^find p/i]",
     "says": "Found by button"},
    {"name": "box", "url": u, "press": "role=checkbox[name=\\"Agree\\"]",
     "key": "Space", "says": "Agreed"},
    {"name": "summary", "url": u, "press": "details >> summary",
     "says": "More shown"},
    {"name": "second", "url": u,
     "press": "role=button[name=\\"Act\\"] >> nth=1", "says": "Act 1"},
    {"name": "last", "url": u, "press": "css=ul >> .act >> nth=-1", "says": "Act 1"},
    {"name": "post", "url": u, "press": "#post",
     "says": "word=x, k, user=1; seen=1"},
    {"name": "stop", "url": u, "press": "#stop", "says": "Stopped"},
    {"name": "module", "url": u, "press": "#mod", "says": "Module"},
    {"name": "lazy", "url": u, "press": "#lazy", "says": "Lazy more /mod/main.js"},
]


@pytest.fixture
def a11y_announce_headers():
    return {"Cookie": "user=1"}
"""


def _one(**scenario) -> str:
    """A draft of one scenario on the controls page."""
    return f"SWAPS = [{ {'url': '/jsdom', **scenario}!r}]"


def _draft(wanted: dict) -> str:
    """The pages of `a11y_announce_pages`, as a list of scenarios."""
    return f"SWAPS = {[pages.scenario(n, p) for n, p in wanted.items()]!r}\n"


BAD = {name: page for name, (page, _) in pages.BAD.items()}
# Four at a time in each process: one browser or one Node serves them all.
BATCHES = [slice(i, None, 4) for i in range(4)]


def _batch(wanted: dict, which: slice) -> dict:
    return dict(list(wanted.items())[which])


def _pinned() -> Path | None:
    """The installed jsdom: this checkout's, or the main checkout's when this is
    a linked worktree, which inherits no `node_modules`."""
    r = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    roots = [REPO_ROOT, *([Path(r.stdout.strip()).parent] if r.stdout else [])]
    places = [root / PINNED / "node_modules" for root in roots]
    return next(
        (
            p
            for p in places
            if all((p / x / "package.json").exists() for x in ("jsdom", "htmx.org"))
        ),
        None,
    )


@functools.lru_cache(maxsize=1)
def _problem() -> str | None:
    """Why the page can't run here, or None."""
    how = f"Install it with `npm ci --ignore-scripts --prefix {PINNED}`."
    if not shutil.which("node"):
        return "node isn't on PATH"
    if not _pinned():
        return f"jsdom isn't installed. {how}"
    code = "require(process.argv[1])"
    args = ["node", "-e", code, str(_pinned() / "jsdom")]
    r = subprocess.run(args, capture_output=True, text=True)
    return f"jsdom can't be loaded: {r.stderr[-400:]}" if r.returncode else None


@pytest.fixture
def jsdom() -> Path:
    problem = _problem()
    if problem and os.environ.get("A11Y_JSDOM_REQUIRED", "") not in ("", "0"):
        pytest.fail(problem)
    if problem:
        pytest.skip(f"{problem} Set A11Y_JSDOM_REQUIRED=1 to make this a failure.")
    return _pinned()


@pytest.fixture
def tier(tmp_path):
    """Runs the copied test: `tier(draft, faults=…, modules=…, **env)`."""

    def run(draft: str = SWAPS, faults: str = "", modules: Path | None = None, **extra):
        proj = tmp_path / "proj"
        a11y = proj / "tests" / "a11y"
        a11y.mkdir(parents=True)
        for name in (ASSET, PAGE):
            shutil.copy(GUARD / name, a11y)
        (a11y / "conftest.py").write_text(CONFTEST + textwrap.dedent(draft))
        (proj / "pyproject.toml").write_text("[tool.pytest.ini_options]\n")
        if modules:
            (proj / "node_modules").symlink_to(modules)
        base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env = nested_pytest_env(tmp_path, base)
        env.update(A11Y_TIERS="announce", FAULTS=faults, SITE=str(SITE))
        if modules:
            env["HTMX"] = str(modules / "htmx.org" / "dist" / "htmx.min.js")
        env.update(extra)
        args = ["-q", "-rs", "--tb=short", "-p", "no:cacheprovider", "-p", "no:xdist"]
        return subprocess.run(
            [sys.executable, "-m", "pytest", *args, f"tests/a11y/{ASSET}"],
            cwd=proj,
            capture_output=True,
            text=True,
            env=env,
        )

    return run


def _red(r, says: str) -> None:
    assert r.returncode == 1 and "1 failed" in r.stdout, r.stdout + r.stderr
    assert re.search(says, r.stdout), r.stdout


class TestInJsdom:
    @pytest.mark.parametrize("draft", [SWAPS, WIDGETS, CONTROLS])
    def test_a_good_page_passes(self, tier, jsdom, draft):
        r = tier(draft, modules=jsdom)
        assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout

    @pytest.mark.parametrize(
        ("fault", "says"),
        [
            ("silent", r"paging: nothing was announced.*'3 rows'.*4\.1\.3"),
            ("live_table", r"paging: announced .*A B C.*expected only '3 rows'"),
            ("inserted", "paging: '3 rows' arrived with its live region"),
            ("hidden_line", "paging: nothing was announced"),
            ("late_banner", "banner: nothing was announced"),
            ("drop_focus", r"focus is on the page itself, not on #next.*2\.4\.3"),
            (
                "fail_silent",
                r"(?s)on a 500: nothing was.*on a dropped connection: nothing was",
            ),
            ("drop_silent", r"paging: on a dropped connection: nothing was"),
            ("no_retry", "after a 500, tried again: nothing was announced"),
        ],
    )
    def test_an_old_fault_put_back_turns_it_red(self, tier, jsdom, fault, says):
        _red(tier(faults=fault, modules=jsdom, A11Y_WAIT_MS="1500"), says)

    @pytest.mark.parametrize("which", BATCHES, ids=str)
    def test_6348_6354_a_page_a_browser_passes_passes(self, tier, jsdom, which):
        r = tier(_draft(_batch(pages.GOOD, which)), modules=jsdom)
        assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout

    @pytest.mark.parametrize("which", BATCHES, ids=str)
    def test_6340_6346_a_page_a_browser_fails_fails(self, tier, jsdom, which):
        wanted = _batch(BAD, which)
        r = tier(_draft(wanted), modules=jsdom, A11Y_WAIT_MS="1500")
        for name in wanted:
            _red(r, f"{re.escape(name)}: .*{pages.BAD[name][1]}")

    @pytest.mark.parametrize(
        ("press", "says"),
        [("#b", "Refused"), ("#slow", "Refused"), ("#oob", "Refused")],
    )
    def test_real_htmx_is_heard(self, tier, jsdom, press, says):
        """A 500 and a dropped connection raise different events, so each has a
        sentence of its own here: one taken for the other can't pass."""
        glob = "**/oob" if press == "#oob" else "**/ok"
        one = {"url": "/htmx", "press": press, "says": "Saved", "request": glob}
        r = tier(
            f"SWAPS = [{ {**one, 'fails': 'Refused'}!r}]",
            modules=jsdom,
            A11Y_WAIT_MS="1500",
        )
        _red(r, "on a dropped connection: announced .'No answer'.")
        assert "on a 500: announced" not in r.stdout
        assert "on a 500: nothing" not in r.stdout
        lost = "focus is on the page itself, not on #slow"
        assert (lost in r.stdout) == (press == "#slow"), r.stdout

    def test_6342_the_window_is_the_size_the_docs_say(self, tier, jsdom):
        script = "matchMedia('(width: 1024px)').matches && innerWidth === 1024"
        page = pages.scenario(
            "size",
            {
                "b": f'<button id="b" onclick="if ({script}) {pages.SAY}">Save</button>'
                "<style>@media (min-width: 1100px) { #s { display: none } }</style>"
            },
        )
        r = tier(f"SWAPS = [{page!r}]", modules=jsdom)
        assert r.returncode == 0, r.stdout
        assert "1024 by 768" in (GUARD / ASSET).read_text()

    @pytest.mark.parametrize(
        ("request_", "ok"),
        [
            ("**/ok?a=1", True),
            ("/ok?*", True),
            ("ok?a=*", True),
            ("**/{no,ok}?a=1", True),
            ("**/ok{,\\?*}", True),
            (re.compile(r"/OK\?a", re.I), True),
            ("*/ok?a=1", False),
            ("**/ok", False),
        ],
        ids=repr,
    )
    def test_6355_a_request_is_named_as_in_playwright(self, tier, jsdom, request_, ok):
        page = pages.scenario(
            "glob",
            {
                "b": '<button id="b">Save</button><script>b.onclick = () => '
                "fetch('/ok?a=1').then(r => { s.textContent = r.ok ? 'Saved' : 'Failed'; })"
                ".catch(() => { s.textContent = 'Failed'; });</script>"
            },
        )
        del page["says"]
        draft = f"SWAPS = [{ {**page, 'fails': 'Failed'}!r}]\n"
        given = repr(request_)
        draft += f"SWAPS[0]['request'] = {given}\n"
        r = tier(draft, modules=jsdom, A11Y_WAIT_MS="1500")
        assert (r.returncode == 0) == ok, r.stdout
        if not ok:
            _red(r, "announced .'Saved'., expected only 'Failed'")

    def test_6353_a_key_it_does_not_do_is_named(self, tier, jsdom):
        page = {
            "key": "Tab",
            "b": f'<input id="b" aria-label="a" onblur="{pages.SAY}">',
        }
        r = tier(_draft({"tab": page}), modules=jsdom, A11Y_WAIT_MS="600")
        _red(r, "nothing was announced.*what a browser itself does with Tab isn't done")

    def test_6355_a_print_stylesheet_that_is_missing_hides_nothing(self, tier, jsdom):
        link = '<link rel="stylesheet" media="print" href="/none.css">'
        r = tier(_draft({"print": {"b": link + pages.B}}), modules=jsdom)
        assert r.returncode == 0, r.stdout

    def test_6355_a_header_cookie_is_the_pages_own(self, tier, jsdom):
        read = "s.textContent = document.cookie"
        page = {"b": f'<button id="b" onclick="{read}">x</button>', "says": "a=1; b=2"}
        headers = (
            "\n@pytest.fixture\ndef a11y_announce_headers():\n"
            "    return {'cookie': 'a=1; b=2'}\n"
        )
        r = tier(_draft({"cookie": page}) + headers, modules=jsdom)
        assert r.returncode == 0, r.stdout

    def test_a_press_waits_for_what_the_page_put_off(self, tier, jsdom):
        """The press came within a millisecond of the load on Linux, and the
        page's own late line then wrote over the answer."""
        late = "setTimeout(() => { s.textContent = 'Ready'; }, 20)"
        page = {
            "b": f"{pages.B}<script>addEventListener('load', () => {late});</script>"
        }
        r = tier(_draft({"late": page}), modules=jsdom)
        assert r.returncode == 0, r.stdout

    def test_a_stylesheet_that_comes_by_a_preload_is_refused(self, tier, jsdom):
        """jsdom never loads it, so what it hides would look shown."""
        link = """<link rel="preload" as="style" href="/style.css" """
        link += """onload="this.rel='stylesheet'">"""
        r = tier(_draft({"preload": {"b": link + pages.B}}), modules=jsdom)
        _red(r, r"/style\.css comes by a preload.*would look shown")

    def test_the_repos_headers_are_sent(self, tier, jsdom):
        headers = (
            "\n@pytest.fixture\ndef a11y_announce_headers():\n"
            "    return {'X-User': 'reader'}\n"
        )
        draft = 'SWAPS = [{"url": "/admin", "says": "a"}]\n' + headers
        _red(tier(draft, modules=jsdom), "/admin.*403")

    def test_a_page_that_never_loads_is_said(self, tier, jsdom):
        r = tier(
            'SWAPS = [{"url": "/slow", "says": "a"}]', modules=jsdom, A11Y_LOAD_MS="300"
        )
        _red(r, r"/slow did not load in 0\.3 s")

    def test_a_table_read_out_late_turns_it_red(self, tier, jsdom):
        r = tier(WIDGETS, faults="late_table", modules=jsdom)
        _red(r, "load: announced .*A B C D")

    @pytest.mark.parametrize(
        ("fault", "says"),
        [
            ("layer_hidden", "nothing was announced"),
            ("media_hidden", "nothing was announced"),
            ("no_css", r"Could not load link: .*style\.css.*would look shown"),
            ("bad_css", "Could not parse CSS stylesheet.*would look shown"),
            ("throws", r"nothing was announced.*Uncaught.*no such row"),
            ("rejects", r"nothing was announced.*never caught"),
        ],
    )
    def test_a_page_that_can_not_be_heard_turns_it_red(self, tier, jsdom, fault, says):
        draft = _one(press="#stop", says="Stopped")
        _red(tier(draft, faults=fault, modules=jsdom, A11Y_WAIT_MS="1000"), says)

    @pytest.mark.parametrize(
        ("scenario", "says"),
        [
            ({"press": "#nope"}, "#nope matches 0 elements"),
            ({"press": ".act"}, r"\.act matches 2 elements"),
            ({"press": "button[hidden]"}, "is not shown"),
            ({"press": "#off"}, r"#off can't take focus \(2\.1\.1\)"),
            ({"press": "h1"}, r"h1 can't take focus \(2\.1\.1\)"),
            ({"press": "text=Stop"}, "text=Stop: write it as CSS, or as role="),
            ({"press": "li:has-text('a')"}, "write it as CSS, or as role="),
            ({"press": "h1", "url": "/moved"}, "status 302, not 200"),
            ({"press": "h1", "url": "/nope"}, "status 404, not 200"),
            ({"press": "#away"}, "nothing was announced.*loads another page"),
            ({"press": "#stop", "focus": "#away"}, "focus is on <button.*not on #away"),
        ],
    )
    def test_a_scenario_it_can_not_do_says_why(self, tier, jsdom, scenario, says):
        draft = _one(**{"says": "Stopped", **scenario})
        _red(tier(draft, modules=jsdom, A11Y_WAIT_MS="600"), says)

    def test_a_module_that_is_not_there_is_named(self, tier, jsdom):
        draft = _one(press="#lazy", says="Lazy more /mod/main.js")
        r = tier(draft, faults="no_module", modules=jsdom, A11Y_WAIT_MS="600")
        _red(r, r"nothing was announced.*a module script failed: .*answered 404")

    def test_a_form_that_loads_another_page_says_so(self, tier, jsdom):
        draft = _one(press="#word", says="Found by button")
        r = tier(draft, faults="whole_page", modules=jsdom, A11Y_WAIT_MS="600")
        _red(r, "it loads another page, which this tier can't follow")

    def test_a_script_that_never_ends_is_stopped(self, tier, jsdom):
        r = tier(
            _one(name="first", press="#stop", says="Stopped")[:-1]
            + ', {"url": "/", "says": "a"}]',
            faults="spins",
            modules=jsdom,
            A11Y_LOAD_MS="1500",
            A11Y_WAIT_MS="500",
        )
        _red(r, "first: the page's script never gave control back")
        assert "no scenario after 'first' was run" in r.stdout

    def test_6356_node_ends_when_a_killed_run_leaves_it_spinning(self, jsdom, tmp_path):
        """Its own loop can't see stdin close while a page's script runs."""
        shutil.copy(GUARD / PAGE, tmp_path)
        (tmp_path / "node_modules").symlink_to(jsdom)
        start = {"base": "http://127.0.0.1:9", "headers": {}, "loadMs": 1, "waitMs": 1}
        start["recorder"] = ""
        parent = (
            "import json, subprocess, sys\n"
            "node = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE,"
            " stdout=subprocess.PIPE, text=True)\n"
            f"node.stdin.write({json.dumps(start)!r} + chr(10)); node.stdin.flush()\n"
            "node.stdout.readline(); print(node.pid, flush=True); sys.stdin.read()\n"
        )
        spin = "data:text/javascript,setTimeout(()=>{for(;;);},700)"
        node = ["node", "--import", spin, str(tmp_path / PAGE)]
        run = subprocess.Popen(
            [sys.executable, "-c", parent, *node],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        pid = int(run.stdout.readline())
        time.sleep(1)
        run.kill()
        run.communicate()
        for _ in range(100):
            time.sleep(0.1)
            if subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode:
                return
        os.kill(pid, 9)
        pytest.fail("node was still running ten seconds after its parent died")

    def test_a_server_that_is_down_is_said(self, tier, jsdom):
        r = tier(modules=jsdom, BASE="http://127.0.0.1:9")
        _red(r, "paging: ")

    def test_a_base_url_with_a_path_keeps_it(self, tier, jsdom):
        draft = 'SWAPS = [{"url": "/x", "says": "a"}]'
        r = tier(draft, modules=jsdom, BASE="http://127.0.0.1:9/app")
        _red(r, "127.0.0.1:[0-9]+/app/x|/x: ")

    def test_an_older_jsdom_is_refused(self, tier, tmp_path, jsdom):
        """24 to 30 skip `@layer`, so a hidden status line would pass."""
        old = tmp_path / "old" / "jsdom"
        old.mkdir(parents=True)
        (old / "package.json").write_text('{"name": "jsdom", "version": "30.1.3"}')
        r = tier(modules=old.parent)
        assert r.returncode == 1 and "31 or later" in r.stdout, r.stdout


class TestAskedFor:
    """Without the tier's name it skips; once named, nothing skips to green."""

    def test_it_skips_unless_its_tier_is_named(self, tier):
        r = tier(A11Y_TIERS="interaction, render")
        assert r.returncode == 0 and "1 skipped" in r.stdout, r.stdout

    @pytest.mark.skipif(not shutil.which("node"), reason="node isn't on PATH")
    def test_a_missing_jsdom_is_an_error(self, tier):
        r = tier(NODE_PATH="")
        assert r.returncode == 1 and "jsdom can't be loaded" in r.stdout, r.stdout

    def test_a_missing_node_is_an_error(self, tier, tmp_path):
        r = tier(PATH=str(tmp_path))
        assert r.returncode == 1 and "node isn't on PATH" in r.stdout, r.stdout

    @pytest.mark.skipif(not shutil.which("node"), reason="node isn't on PATH")
    def test_a_fixture_that_skips_is_an_error(self, tier):
        r = tier(NO_DATABASE="1")
        assert r.returncode == 1 and "can't run: " in r.stdout, r.stdout
        assert "the test database URL is not set" in r.stdout

    @pytest.mark.parametrize(
        ("draft", "says"),
        [
            ("SWAPS = []", "'swaps' is empty"),
            ("SWAPS = ' '", "'swaps' is empty"),
            (_one(say="x", press="#stop"), "unknown key 'say'"),
            (_one(press="#stop"), "needs 'says' or 'fails'"),
            (_one(press="#stop", fails="x"), "'fails' needs 'request' and 'press'"),
            (_one(press="#stop", says="x", width=320), "'width' needs a browser"),
            (_one(press="#stop", says="x", before=1), "'before' needs a browser"),
        ],
    )
    def test_a_draft_that_checks_nothing_fails(self, tier, jsdom, draft, says):
        _red(tier(draft, modules=jsdom, BASE="http://127.0.0.1:9"), says)

    def test_a_declared_reason_skips_and_is_shown(self, tier, jsdom):
        r = tier("SWAPS = 'no htmx here'", modules=jsdom, BASE="http://127.0.0.1:9")
        assert r.returncode == 0 and "declared: no htmx here" in r.stdout, r.stdout


class TestAgainstChromium:
    """The same pages through the interaction tier: the two must agree."""

    @pytest.fixture
    def swaps(self, tmp_path):
        problem = chromium._browser_problem()
        if problem and os.environ.get("A11Y_BROWSER_REQUIRED", "") not in ("", "0"):
            pytest.fail(problem)
        if problem:
            pytest.skip(problem)

        def run(wanted: dict, **extra):
            fixture = (
                "\n@pytest.fixture\ndef a11y_interactions():\n"
                "    return {'swaps': SWAPS, 'back': 'none'}\n"
            )
            proj = chromium._project(tmp_path, None, _draft(wanted) + fixture)
            base = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env = nested_pytest_env(tmp_path, base)
            env.update(A11Y_TIERS="interaction", FAULTS="", SITE=str(SITE), **extra)
            target = f"tests/a11y/{chromium.ASSET}::test_swaps"
            args = ["-q", "--tb=short", "-p", "no:cacheprovider", "-p", "no:xdist"]
            return subprocess.run(
                [sys.executable, "-m", "pytest", *args, target],
                cwd=proj,
                capture_output=True,
                text=True,
                env=env,
            )

        return run

    @pytest.mark.parametrize("which", BATCHES, ids=str)
    def test_it_passes_the_good_pages(self, swaps, which):
        r = swaps(_batch(pages.GOOD, which))
        assert r.returncode == 0 and "1 passed" in r.stdout, r.stdout

    @pytest.mark.parametrize("which", BATCHES, ids=str)
    def test_it_fails_the_bad_pages(self, swaps, which):
        wanted = _batch(BAD, which)
        r = swaps(wanted, A11Y_WAIT_MS="1500")
        assert r.returncode == 1, r.stdout
        missed = [
            n for n in wanted if not re.search(f"^E +{re.escape(n)}: ", r.stdout, re.M)
        ]
        assert not missed, r.stdout


def _constant(name: str, path: Path) -> str:
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f"no {name} in {path.name}")


def test_both_tiers_listen_with_the_same_recorder():
    """A rule fixed in one and not the other would make a repo's two tiers
    disagree about the same page. Changing it is a new version of both."""
    here = _constant("RECORDER", GUARD / ASSET)
    assert here == _constant("RECORDER", GUARD / "test_a11y_interaction.py")


def test_the_page_script_never_installs_or_runs_anything():
    """`tooling.md`: nothing is fetched or run through npx in a skill run."""
    source = (GUARD / PAGE).read_text()
    assert not re.search(r"child_process|npx|npm |execSync|spawn", source)
    assert 'proxy.listen(0, "127.0.0.1"' in source  # and nobody else can reach it
