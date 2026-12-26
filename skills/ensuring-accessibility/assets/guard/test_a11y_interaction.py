# ensuring-accessibility guard asset test_a11y_interaction.py v1
"""Keyboard, focus and announcements in a real browser: the `interaction` tier.

Copied unedited by the ensuring-accessibility skill's `guard` mode, beside
`axe_check.py` and `vendor/`, so install the `browser` tier first. It runs only
when `A11Y_TIERS` names `interaction`. Once asked for, a missing Playwright, or
a skip in a fixture or callable it uses, is an error. (A skip in an autouse
fixture comes first and still skips: the gate calls that vacuous.)

It reads the axe tier's fixtures (`a11y_base_url`, `a11y_urls`,
`a11y_min_pages`, `a11y_axe_tags`, `a11y_prepare_page`, optional `a11y_themes`)
and one of its own, `a11y_interactions`: a dict with a key per group. A group
is a list of scenarios, or a sentence saying why the repo has none, and then
its test skips with that sentence. An empty list fails.

Every scenario may have `name`, `width` (window, 1280) and `before`, a
`callable(page)` run once the page has loaded. Selectors are Playwright's
(`#id`, `role=button[name="Delete Ann"]`, which matches the whole name;
`role=link[name=/^Next/]` matches part of one). By group:

- `modals`: `url`, `press` (its control), `panel` (what opens). Opened by
  `key` (Enter), it takes focus; Tab and Shift+Tab never reach the page behind;
  Escape closes it and focus returns to the control; axe passes while it's
  open, in every theme.
- `disclosures` (a menu, a dropdown, a filter): the same keys. Escape as above,
  unless `escape` is False (a `<details>`); if it stays open once focus has
  left it, it covers no control in focus, at `width` or, where its control is
  shown there, at 320 px; axe passes while it's open.
- `swaps`: `url`, `press`, `says`: the one sentence announced, a string or a
  compiled pattern. Anything else said within a second fails too, except
  `busy`, an interim message such as "Loading". `type` types text instead of
  pressing `key`. Focus must end on `focus`, or stay on the control pressed.
  With `request` (a URL glob) and `fails` (the failure's sentence), the request
  is also failed by a 500, then tried again, and by a dropped connection. So
  the swap really runs twice. With no `press`, `says` is a message the page
  shows as it loads.
- `states`: `url`, `status` (200), `headers`, `signed_out` (skips
  `a11y_prepare_page`), or `before` and the `shows` it leads to. axe passes.
- `sticky`: `url`, `height` (420): Tab through the page and back, and no
  control in focus is wholly hidden.
- `back`: no list. A modal or disclosure with `leave` (a link; one inside the
  panel works) is left by it, then Back, and must open again. A swap that
  changes the address is taken Back and must work again. When no scenario does
  either, the sentence goes here.

Every page in `a11y_urls` is also laid out 320 px wide. A state has five seconds
to appear; `A11Y_WAIT_MS` changes that on a slow host.

What "announced" means here: the text a live region is given, or that is
revealed in it, while it can be heard, read from the page. It isn't speech.
Changes within a tenth of a second count as one. A region that arrives already
holding its text fails unless it's an alert, since it may never be read.
Limits: shadow DOM and iframes aren't followed, and Playwright turns off the
browser's back-forward cache, so a page restored from it is never tried.
"""

import importlib.util
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
TIER = "interaction"
WAIT_MS = int(os.environ.get("A11Y_WAIT_MS", "5000"))  # for a state to be reached
LOAD_MS = 30_000  # for a page to load
QUIET_MS = 1000  # after the sentence expected, for anything else said
STILL_MS = 100  # between two readings of something that should have settled
CLOSE_MS = 1000  # for a panel to close itself once focus has left it
NARROW = 320  # px: 400% zoom of a 1280 px window (1.4.10)
STOPS = 2000  # Tab presses before a walk gives up
STUCK = 20  # Tab presses on one control: a date field takes several

COMMON = {"name", "url", "width", "before"}
KEYS = {
    "modals": {"press", "key", "panel", "leave"},
    "disclosures": {"press", "key", "panel", "leave", "escape"},
    "swaps": {"press", "key", "type", "says", "busy", "focus", "request", "fails"},
    "states": {"status", "headers", "signed_out", "shows"},
    "sticky": {"height"},
}
NEEDS = {"modals": ("url", "press", "panel"), "disclosures": ("url", "press", "panel")}

# Runs before the page's own scripts. `__a11ySaid` gets an entry each time a
# live region is given text it can be heard saying, from the page's load on.
# Mutations are gathered for 100 ms, so text written in steps is one entry.
# A region is silent when it is off, not rendered, inert, or behind a modal.
RECORDER = r"""
(() => {
  const LIVE = '[aria-live], [role=status], [role=alert], [role=log], output';
  const said = window.__a11ySaid = [];
  window.__a11yMoves = 0;
  const states = new WeakMap(), touched = new Map();
  let loaded = false, timer = 0;
  const role = r => r.getAttribute('role') || (r.localName === 'output' ? 'status' : '');
  const alerts = r => role(r) === 'alert' || r.getAttribute('aria-live') === 'assertive';
  const rendered = n => getComputedStyle(n).display !== 'contents'
    ? n.checkVisibility({visibilityProperty: true})
    : !n.parentElement || rendered(n.parentElement);
  const words = n => {
    if (n.nodeType === 3) return n.data;
    if (n.nodeType !== 1 || n.getAttribute('aria-hidden') === 'true' || !rendered(n)) return '';
    if (n.localName === 'img') return ` ${n.alt} `;
    const inner = [...n.childNodes].map(words).join('');
    const flows = /^(inline|contents)/.test(getComputedStyle(n).display) && n.localName !== 'br';
    return flows ? inner : ` ${inner} `;
  };
  const text = n => words(n).replace(/\s+/g, ' ').trim();
  const reachable = r => {
    const modal = [...document.querySelectorAll('dialog:modal')].pop();
    return r.getAttribute('aria-live') !== 'off' &&
      !r.closest('[inert], [aria-hidden=true]') && (!modal || modal.contains(r));
  };
  const flush = window.__a11yFlush = () => {
    clearTimeout(timer);
    timer = 0;
    for (const r of document.querySelectorAll(LIVE)) {
      const was = states.get(r), nodes = touched.get(r);
      const now = {shown: rendered(r), text: rendered(r) ? text(r) : ''};
      states.set(r, now);
      if (!loaded || !now.text || !reachable(r)) continue;
      if (!was || !was.shown) {
        said.push({text: now.text, arrived: !alerts(r)});
        continue;
      }
      if (!nodes && now.text === was.text) continue;
      const whole = r.getAttribute('aria-atomic') ?? String(['status', 'alert'].includes(role(r)));
      let heard = now.text;
      if (whole !== 'true' && nodes)
        heard = [...nodes].filter(n => n.isConnected).map(text).filter(Boolean).join(' ');
      else if (whole !== 'true' && now.text.length <= was.text.length) heard = '';
      if (heard) said.push({text: heard, arrived: false});
    }
    touched.clear();
  };
  new MutationObserver(records => {
    for (const m of records) {
      if (m.type === 'attributes') continue;
      window.__a11yMoves++;
      const at = m.target.nodeType === 1 ? m.target : m.target.parentElement;
      const region = at && !at.closest('[aria-hidden=true]') && at.closest(LIVE);
      const nodes = m.type === 'characterData' ? [m.target] : [...m.addedNodes];
      if (!region || ![...nodes, ...m.removedNodes].some(n => n.textContent.trim())) continue;
      if (!touched.has(region)) touched.set(region, new Set());
      for (const n of nodes) touched.get(region).add(n);
    }
    if (loaded && !timer) timer = setTimeout(flush, 100);
  }).observe(document, {
    subtree: true, childList: true, characterData: true, attributes: true,
    attributeFilter: ['hidden', 'class', 'style', 'aria-hidden', 'open'],
  });
  document.addEventListener('DOMContentLoaded', () => {
    flush();
    loaded = true;
    const sheet = new CSSStyleSheet();
    sheet.replaceSync('* { scroll-behavior: auto !important; }');
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  }, true);
})()
"""
# Read what has been said, without cutting a message still being written short;
# or first settle what is pending, before a new action.
TAKE = "() => window.__a11ySaid.splice(0)"
CLEAR = "() => { window.__a11yFlush(); return window.__a11ySaid.splice(0); }"

# Where focus is, and whether anything of it can be seen. A control under 2 px
# or fully transparent is one whose own styling shows focus elsewhere.
FOCUS = """
([panel, control]) => {
  const e = document.activeElement;
  if (!e || e === document.body || e === document.documentElement)
    return {at: 'body', el: 'the page itself', covered: false};
  const at = panel && panel.contains(e) ? 'panel'
    : control && control.contains(e) ? 'control' : 'page';
  const show = n => n.cloneNode(false).outerHTML.slice(0, 100);
  const own = [e, ...(e.labels || [])];
  const box = e.getBoundingClientRect();
  let reached = 0, over = null;
  for (const x of [0.1, 0.5, 0.9]) for (const y of [0.1, 0.5, 0.9]) {
    const hit = document.elementFromPoint(box.left + box.width * x, box.top + box.height * y);
    if (hit && (hit.contains(e) || own.some(o => o.contains(hit)))) reached++;
    else if (hit) over = hit;
  }
  const seen = box.width >= 2 && box.height >= 2 && getComputedStyle(e).opacity !== '0';
  const covered = !reached && !!over && seen;
  return {at, el: show(e), covered, over: over && show(over)};
}
"""
TO_TOP = "() => { scrollTo(0, 0); document.activeElement.blur(); }"
# For a walk: is this stop the last one again, or one from earlier in it?
VISIT = """
() => {
  const e = document.activeElement, w = window.__a11yWalk;
  const same = w.last === e, again = !same && w.seen.has(e);
  w.seen.add(e);
  w.last = e;
  return {same: same && e !== document.body && e.localName !== 'iframe', again};
}
"""
# A page whose root can't scroll sideways clips what doesn't fit; nothing here
# judges that. `body`'s overflow applies to the window when `html` sets none.
WIDER = """
() => {
  const root = document.documentElement, of = n => getComputedStyle(n).overflowX;
  const x = of(root) !== 'visible' ? of(root) : of(document.body);
  return /hidden|clip/.test(x) ? 0 : root.scrollWidth - root.clientWidth;
}
"""
# Not reached by Tab, unless a widget moves focus among its items by arrow keys.
OFF_TAB = """
e => e.tabIndex < 0 && !e.closest('[role=toolbar], [role=menu], [role=menubar], ' +
  '[role=tablist], [role=listbox], [role=grid], [role=tree], [role=radiogroup]')
"""


def _helper():
    name = "_a11y_axe_check"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / "axe_check.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _themes(request) -> dict:
    """`a11y_themes`, or none for a conftest that doesn't define it."""
    try:
        return request.getfixturevalue("a11y_themes") or {}
    except pytest.FixtureLookupError as e:
        if e.argname != "a11y_themes":  # it exists, and asks for one that doesn't
            raise
        return {}


@pytest.fixture
def kit(request):
    """A browser page with the recorder in it, and the repo's fixtures."""
    asked = [t.strip() for t in os.environ.get("A11Y_TIERS", "").split(",")]
    if TIER not in asked:
        pytest.skip("set A11Y_TIERS=interaction to run the interaction tier")
    names = [
        "interactions",
        "urls",
        "min_pages",
        "axe_tags",
        "prepare_page",
        "base_url",
    ]
    why = "the interaction tier was asked for, and can't run"
    try:
        from playwright import sync_api

        k = SimpleNamespace(**{n: request.getfixturevalue(f"a11y_{n}") for n in names})
        k.themes = _themes(request)
    except (pytest.skip.Exception, ImportError) as e:
        pytest.fail(f"{why}: {e}", pytrace=False)
    k.error, k.timeout = sync_api.Error, sync_api.TimeoutError
    k.helper = _helper()
    _, k.source = k.helper.load_axe(HERE / "vendor")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()

        def new_page(prepare=True):
            context = browser.new_context(base_url=k.base_url, bypass_csp=True)
            context.set_default_timeout(WAIT_MS)
            context.set_default_navigation_timeout(LOAD_MS)
            context.add_init_script(RECORDER)
            k.page, k.busy = context.new_page(), set()
            k.page.on("request", lambda r: k.busy.add(r))
            for done in ("requestfinished", "requestfailed"):
                k.page.on(done, lambda r: k.busy.discard(r))
            if prepare:
                k.prepare_page(k.page)

        k.new_page = new_page
        try:
            new_page()
        except pytest.skip.Exception as e:
            pytest.fail(f"{why}: {e}", pytrace=False)
        try:
            yield k
        finally:
            browser.close()


# --- the draft ----------------------------------------------------------------


def _bad_scenario(group: str, s: dict) -> str | None:
    """What is wrong with one scenario as written, or None."""
    unknown = sorted(set(s) - COMMON - KEYS[group])
    if unknown:
        return f"unknown key {unknown[0]!r}"
    for key in NEEDS.get(group, ("url",)):
        if not s.get(key):
            return f"needs {key!r}"
    if group == "states" and "before" in s and "shows" not in s:
        return "'before' needs 'shows', what the page then has"
    if group == "swaps":
        if not (s.get("says") or s.get("fails")):
            return "needs 'says' or 'fails'"
        if s.get("fails") and not (s.get("request") and s.get("press")):
            return "'fails' needs 'request' and 'press'"
    return None


def _group(k, name: str) -> list:
    """The group's scenarios. Skips on a sentence; fails on a draft that would
    check nothing, or that misspells a key."""
    where = "a11y_interactions (tests/a11y/conftest.py)"
    for other in k.interactions:
        assert other in KEYS or other == "back", f"{where}: {other!r} is not a group"
    assert name in k.interactions, f"{where}: {name!r} is missing"
    group = k.interactions[name]
    if isinstance(group, str) and group.strip():
        pytest.skip(f"declared: {group}")
    empty = f"{where}: {name!r} is empty: list its scenarios, or say why it has none"
    assert group and not isinstance(group, str), empty
    for i, s in enumerate(group):
        bad = _bad_scenario(name, s)
        assert not bad, f"{where}: {name}[{i}] {bad}"
    return group


def _check(k, scenarios, check) -> None:
    """Run `check` on each scenario and report every problem, so one broken
    scenario doesn't hide the next."""
    problems = []
    for s in scenarios:
        try:
            found = check(s)
        except k.error as e:
            # The first line alone ("Timeout 5000ms exceeded") names no control.
            lines = [line.strip(" -") for line in str(e).splitlines()]
            waiting = [x for x in lines if x.startswith("waiting")]
            found = [" ".join([lines[0], *waiting[:1]])]
        except pytest.skip.Exception as e:
            found = [f"the repo's own code skipped it: {e}"]
        problems += [f"{s.get('name') or s['url']}: {p}" for p in found]
    assert not problems, "\n" + "\n".join(dict.fromkeys(problems))


# --- driving the page ---------------------------------------------------------


def _load(k, s: dict, height: int = 720) -> list:
    """Open the scenario's page. A redirect or another status is a problem."""
    k.page.set_viewport_size({"width": s.get("width", 1280), "height": height})
    if "#" in s["url"]:  # else a second visit only moves within the page
        k.page.goto("about:blank")
    response = k.page.goto(k.base_url.rstrip("/") + s["url"])
    if response is None or response.request.redirected_from is not None:
        return [f"redirected to {k.page.url}"]
    if response.status != s.get("status", 200):
        return [f"status {response.status}, not {s.get('status', 200)}"]
    if s.get("before"):
        s["before"](k.page)
    return []


def _press(k, s: dict) -> None:
    control = k.page.locator(s["press"])
    if control.evaluate(OFF_TAB):
        raise k.error(f"Tab never reaches {s['press']}: tabindex < 0 (2.1.1)")
    if s.get("type"):
        control.press_sequentially(s["type"])
    else:
        control.press(s.get("key", "Enter"))


def _is(k, selector: str, state: str, within: int | None = None) -> bool:
    try:
        k.page.locator(selector).wait_for(state=state, timeout=within or WAIT_MS)
    except k.timeout:
        return False
    return True


def _focus(k, s: dict) -> dict:
    found = []
    for selector in (s.get("panel"), s.get("press")):
        there = selector and k.page.locator(selector).count()
        found.append(k.page.locator(selector).first.element_handle() if there else None)
    return k.page.evaluate(FOCUS, found)


def _focus_on(k, s: dict, at: str) -> dict:
    """Where focus is, once it is `at`: a script may wait for an animation
    before moving it, or move it away again, so it has to stay for three
    readings. Where it is when time runs out, otherwise."""
    stayed = 0
    f = _focus(k, s)
    for _ in range(WAIT_MS // STILL_MS):
        stayed = stayed + 1 if f["at"] == at else 0
        if stayed == 3:
            break
        k.page.wait_for_timeout(STILL_MS)
        f = _focus(k, s)
    return f


def _open(k, s: dict) -> list:
    """Load the page and open the panel from its control."""
    problems = _load(k, s)
    if problems:
        return problems
    if k.page.locator(s["panel"]).is_visible():
        return [f"{s['panel']} is already shown before {s['press']} is pressed"]
    _press(k, s)
    if not _is(k, s["panel"], "visible"):
        return [f"{s['press']} does not open {s['panel']} (2.1.1)"]
    return []


def _walk(k, s: dict, key: str):
    """Press `key` until focus is on a stop it has already been to."""
    k.page.evaluate("() => { window.__a11yWalk = {seen: new WeakSet(), last: null}; }")
    stuck = 0
    for _ in range(STOPS):
        k.page.keyboard.press(key)
        visit, f = k.page.evaluate(VISIT), _focus(k, s)
        if visit["again"]:
            return
        stuck = stuck + 1 if visit["same"] else 0
        if stuck == STUCK:
            raise k.error(f"{key} never leaves {f['el']} (2.1.2)")
        yield f
    raise k.error(f"{key} was pressed {STOPS} times and focus never came round")


def _scan(k, where: str, shows: str | None, reach) -> list:
    """axe on the page as it stands, in each theme. A theme that reloads the
    page undoes what was opened, so `reach` puts it back before the scan."""

    def in_state(name, set_theme):
        def set_and_reach(page):
            set_theme(page)
            if shows and not page.locator(shows).is_visible():
                reach()
                if not _is(k, shows, "visible"):
                    raise k.error(f"{shows} never showed again in theme {name}")

        return set_and_reach

    themes = {n: in_state(n, t) for n, t in k.themes.items()}
    return k.helper.theme_problems(k.page, where, k.source, k.axe_tags, themes)


# --- modals and disclosures ---------------------------------------------------


def _closes(k, s: dict, modal: bool) -> list:
    """Escape closes it, from where focus lands and from one Tab further in."""
    for step_in in (False, True):
        problems = _open(k, s)
        if problems:
            return problems
        if modal:
            _focus_on(k, s, "panel")
        if step_in:
            k.page.keyboard.press("Tab")
            if not modal and _focus(k, s)["at"] != "panel":
                return []  # the Tab left it, and `_covers` judges that
        k.page.keyboard.press("Escape")
        if not _is(k, s["panel"], "hidden"):
            return ["Escape does not close it" + (" from inside" if step_in else "")]
        f = _focus_on(k, s, "control")
        if f["at"] != "control":
            return [f"after Escape, focus is on {f['el']}, not its control (2.4.3)"]
    return []


def _scan_open(k, s: dict) -> list:
    # Last, on a page of its own: the scan turns transitions off, and a panel
    # that waits for one to end would then never close.
    where = "the page with it open"
    return _open(k, s) or _scan(k, where, s["panel"], lambda: _press(k, s))


def test_modals(kit):
    def check(s):
        problems = _open(kit, s)
        if problems:
            return problems
        f = _focus_on(kit, s, "panel")
        if f["at"] != "panel":
            problems.append(f"focus does not move into it, but is on {f['el']} (2.4.3)")
        for key in ("Tab", "Shift+Tab"):
            for f in _walk(kit, s, key):
                # Past the last stop focus is the browser's own: that's `body`.
                if f["at"] in ("page", "control"):
                    where = f"the page behind it: {f['el']}"
                    problems.append(f"{key} reaches {where} (2.4.3)")
                    break
        return problems + _closes(kit, s, modal=True) + _scan_open(kit, s)

    _check(kit, _group(kit, "modals"), check)


def _covers(k, s: dict) -> list:
    """Tab on past the panel: while it stays open, it hides no control."""
    problems = _open(k, s)
    if problems:
        return problems
    for f in _walk(k, s, "Tab"):
        if f["at"] != "page":
            continue
        if not k.page.locator(s["panel"]).is_visible():
            return []
        if f["covered"]:
            if _is(k, s["panel"], "hidden", CLOSE_MS):
                return []  # it closes itself, a moment after focus leaves
            return [f"left open, it covers the control in focus: {f['el']} (2.4.11)"]
    return []


def _narrow(k, s: dict) -> dict | None:
    """The scenario at 320 px, where a layout stacks and a panel covers more;
    None when it is that narrow already, or can't be reached there."""
    narrow = {**s, "width": NARROW}
    if s.get("width", 1280) <= NARROW:
        return None
    try:
        there = not _load(k, narrow) and k.page.locator(s["press"]).is_visible()
    except k.error:  # `before` uses a control the narrow layout hides
        return None
    return narrow if there else None


def test_disclosures(kit):
    def check(s):
        problems = _covers(kit, s)
        narrow = None if problems else _narrow(kit, s)
        if narrow:
            problems += [f"at {NARROW}px, {p}" for p in _covers(kit, narrow)]
        if s.get("escape", True):
            problems += _closes(kit, s, modal=False)
        return problems + _scan_open(kit, s)

    _check(kit, _group(kit, "disclosures"), check)


# --- swaps --------------------------------------------------------------------


def _matches(want, text: str) -> bool:
    if want is None:
        return False
    return bool(want.fullmatch(text)) if isinstance(want, re.Pattern) else text == want


def _heard(k, want, busy=None) -> list:
    """Exactly one thing was announced, and it is `want`; `busy` may come too."""
    said = []
    for _ in range(WAIT_MS // STILL_MS):
        said += k.page.evaluate(TAKE)
        if any(_matches(want, x["text"]) for x in said):
            k.page.wait_for_timeout(QUIET_MS)
            said += k.page.evaluate(TAKE)
            break
        k.page.wait_for_timeout(STILL_MS)
    said = [x for x in said if not _matches(busy, x["text"])]
    shown = want.pattern if isinstance(want, re.Pattern) else want
    if not said:
        return [f"nothing was announced; expected {shown!r} (4.1.3)"]
    problems = [
        f"{x['text'][:120]!r} arrived with its live region, so it may never be read (4.1.3)"
        for x in said
        if x["arrived"]
    ]
    if len(said) != 1 or not _matches(want, said[0]["text"]):
        cut = [x["text"][:120] for x in said]
        problems.append(
            f"announced {cut}, expected only {shown!r}; an interim message goes in 'busy' (4.1.3)"
        )
    return problems


def _swap(k, s: dict, want, focus: str | None = None) -> list:
    if not s.get("press"):
        return _heard(k, want, s.get("busy"))
    k.page.evaluate(CLEAR)
    _press(k, s)
    problems = _heard(k, want, s.get("busy"))
    focus = focus or s["press"]
    f = _focus_on(k, {"press": focus}, "control")
    if f["at"] != "control":
        problems.append(f"focus is on {f['el']}, not on {focus} (2.4.3)")
    return problems


FAILURES = {
    "a 500": lambda route: route.fulfill(status=500),
    "a dropped connection": lambda route: route.abort(),
}


def test_swaps(kit):
    def works(s):
        problems = _load(kit, s)
        if problems:
            return problems
        url = kit.page.url
        problems = _swap(kit, s, s["says"], s.get("focus"))
        if kit.page.url != url and isinstance(kit.interactions.get("back"), str):
            why = "drop the sentence in 'back'"
            problems.append(f"it changes the address, so Back applies: {why}")
        return problems

    def fails(s, how, again):
        problems = _load(kit, s)
        if problems:
            return problems
        kit.page.route(s["request"], FAILURES[how])
        try:
            problems = [f"on {how}: {p}" for p in _swap(kit, s, s["fails"])]
        finally:
            kit.page.unroute(s["request"])
        if again:
            found = _load(kit, s) if s.get("type") else []  # a typed box is full
            found = found or _swap(kit, s, s["says"], s.get("focus"))
            problems += [f"after {how}, tried again: {p}" for p in found]
        return problems

    def check(s):
        problems = works(s) if s.get("says") else []
        for how in FAILURES if s.get("fails") else ():
            problems += fails(s, how, again=s.get("says") and how == "a 500")
        return problems

    _check(kit, _group(kit, "swaps"), check)


# --- Back ---------------------------------------------------------------------


def _settle(k) -> None:
    """Wait until the page is loaded, no request is under way and nothing in it
    has changed for a moment: Back may reload it, or fetch what it shows."""
    seen = None
    for _ in range(WAIT_MS // (3 * STILL_MS)):
        k.page.wait_for_timeout(3 * STILL_MS)
        try:
            now = k.page.evaluate(
                "() => document.readyState === 'complete' &&"
                " [performance.timeOrigin, window.__a11yMoves]"
            )
        except k.error:  # the document went away under the question
            now = None
        streams = ("eventsource", "websocket")
        if any(r.resource_type not in streams for r in k.busy):
            now = None
        if now and now == seen:
            return
        seen = now


def _back(k, url: str) -> list:
    k.page.go_back()
    _settle(k)
    if k.page.url != url:
        return [f"Back went to {k.page.url}, not {url} (3.2.3)"]
    return []


def test_back(kit):
    declared = kit.interactions.get("back")
    groups = kit.interactions.items()
    lists = {n: g for n, g in groups if n in KEYS and isinstance(g, list)}
    opened = [
        {**s, "modal": n == "modals"}
        for n in ("modals", "disclosures")
        for s in lists.get(n, [])
        if s.get("leave")
    ]
    tried = list(opened)

    def left_by_a_link(s):
        problems = _load(kit, s)
        if problems:
            return problems
        url = kit.page.url
        link = kit.page.locator(s["leave"])
        if not link.is_visible():
            _press(kit, s)
        link.press("Enter")
        kit.page.wait_for_url(lambda now: now != url)
        _settle(kit)
        problems = _back(kit, url)
        if kit.page.locator(s["panel"]).is_visible():
            # Restored as it was left, open. Whether its script came back too
            # shows only when it is closed.
            if s["modal"]:
                kit.page.keyboard.press("Escape")
            else:
                _press(kit, s)
            if not _is(kit, s["panel"], "hidden"):
                return [
                    *problems,
                    f"after Back, {s['press']} does not close {s['panel']} (2.1.1)",
                ]
        _press(kit, s)
        if not _is(kit, s["panel"], "visible"):
            what = f"{s['press']} does not open {s['panel']}"
            problems.append(f"after Back, {what} (2.1.1)")
        return problems

    def swapped(s):
        problems = _load(kit, s)
        if problems:
            return problems
        url = kit.page.url
        _swap(kit, s, s["says"])  # test_swaps judges this one
        if kit.page.url == url:
            return []
        tried.append(s)
        problems = _back(kit, url)
        again = _swap(kit, s, s["says"], s.get("focus"))
        return problems + [f"after Back, {p}" for p in again]

    if isinstance(declared, str) and declared.strip():
        both = "a11y_interactions: 'back' says nothing goes Back, but a scenario has a 'leave'"
        assert not opened, both
        pytest.skip(f"declared: {declared}")
    _check(kit, opened, left_by_a_link)
    swaps = [s for s in lists.get("swaps", []) if s.get("press") and s.get("says")]
    _check(kit, swaps, swapped)
    assert tried, (
        "nothing goes Back: give a modal or disclosure a 'leave' link, or say why "
        "in a11y_interactions['back']"
    )


# --- states, sticky chrome and reflow -----------------------------------------


def test_states(kit):
    def check(s):
        kit.new_page(prepare=not s.get("signed_out"))
        kit.page.set_extra_http_headers(s.get("headers", {}))
        problems = _load(kit, s)
        if problems:
            return problems
        if s.get("shows") and not _is(kit, s["shows"], "visible"):
            return [f"{s['shows']} never showed"]
        again = s.get("before") or (lambda _page: None)
        return _scan(kit, s["url"], s.get("shows"), lambda: again(kit.page))

    _check(kit, _group(kit, "states"), check)


def test_sticky(kit):
    def check(s):
        problems = _load(kit, s, height=s.get("height", 420))
        if problems:
            return problems
        stops = 0
        for key in ("Tab", "Shift+Tab"):
            kit.page.evaluate(TO_TOP)
            for f in _walk(kit, {}, key):
                stops += f["at"] != "body"
                if f["covered"]:
                    problems.append(f"{f['el']} is hidden under {f['over']} (2.4.11)")
        if not stops:
            return ["nothing on the page takes focus"]
        more = [f"and {len(problems) - 5} more"] if len(problems) > 5 else []
        return problems[:5] + more

    _check(kit, _group(kit, "sticky"), check)


def test_reflow(kit):
    def check(s):
        problems = _load(kit, s)
        over = 0 if problems else kit.page.evaluate(WIDER)
        if over > 0:
            problems.append(f"scrolls sideways by {over}px at {NARROW}px wide (1.4.10)")
        return problems

    _check(kit, [{"url": url, "width": NARROW} for url in kit.urls], check)
    laid_out = len(kit.urls)
    floor = f"{laid_out} pages laid out, below the floor of {kit.min_pages}"
    assert laid_out >= kit.min_pages, floor
