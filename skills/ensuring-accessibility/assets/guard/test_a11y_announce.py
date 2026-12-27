# ensuring-accessibility guard asset test_a11y_announce.py v1
"""What a swap announces, with no browser: the `announce` tier.

Copied unedited by the ensuring-accessibility skill's `guard` mode, with
`a11y-announce.mjs`, for a repo that can't run the `interaction` tier. That
tier checks all this and more, in a real browser. It runs only when
`A11Y_TIERS` names `announce`. Once asked for, a missing Node or jsdom, or a
skip in a fixture it uses, is an error.

It needs Node, and `jsdom` 31 or later in the repo's own `package.json`:
earlier ones don't read `@layer` or `@media`, so hidden text looks shown. Any
JS test runner will do, or none.

Fixtures: `a11y_base_url` (an http server that is up), `a11y_interactions`,
of which it reads `swaps`, and optionally `a11y_announce_headers`: a dict sent
with every request, such as a session cookie.

A swap has:

- `url`; `press`, its control, as CSS or `role=button[name="Save"]` (a whole
  name; `[name=/^Sav/]` matches part of one), with `>> nth=0` to pick one;
- `says`: the one sentence announced, a string or a compiled pattern. Anything
  else said within a second fails too, except `busy`, an interim message;
- `key` (Enter), or `type`, text to type instead;
- `focus`: where focus must end. Otherwise it stays on the control pressed;
- `request` (a URL glob, or a compiled pattern) and `fails` (the failure's
  sentence): the request is also failed by a 500, then tried again, and by a
  dropped connection.

With no `press`, `says` is a message the page shows as it loads. `before` and
`width` need a browser, so a scenario that has one fails here. A control or a
state has five seconds to appear, and a page 30 to load: `A11Y_WAIT_MS` and
`A11Y_LOAD_MS` change those on a slow host.

"Announced" means the text a live region is given, or that is revealed in it,
while it can be heard. It isn't speech: report a pass as "announcement guard
(jsdom)". A region that arrives already holding its text fails unless it's an
alert, since it may never be read. A stylesheet jsdom can't load or read
fails, one that a preload swaps in too, because what it hides would look shown.

Limits, all the interaction tier's to check instead:

- Nothing is laid out. The window is jsdom's, 1024 by 768, `@container` rules
  aren't applied, and every element counts as in view.
- A press that loads another page fails, and says so.
- Of what a browser does with a key, this does Enter, Space, typing, and the
  arrows on a `select`. The page's own key handlers get any key.
- An API jsdom lacks (`showModal()`, `showPopover()`, `animate()`) throws, and
  the failure names it.
- `nomodule` scripts run as well as modules, a `<link disabled>` applies, and
  `import()` works in a module only.
"""

import contextlib
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
TIER = "announce"
WAIT_MS = int(os.environ.get("A11Y_WAIT_MS", "5000"))  # for a state to be reached
LOAD_MS = int(os.environ.get("A11Y_LOAD_MS", "30000"))  # for a page to load
QUIET_MS = 1000  # after the sentence expected, for anything else said
STILL_MS = 100  # between two readings of something that should have settled
KEYS = {"name", "url", "press", "key", "type", "says", "busy", "focus"}
KEYS |= {"request", "fails"}

# The interaction tier's, unchanged. Runs before the page's own scripts.
# `__a11ySaid` gets an entry each time a live region is given text it can be
# heard saying. Mutations are gathered for 100 ms, so text written in steps is
# one entry. A region is silent when it is off, not rendered, inert, or behind
# a modal.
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


class PageError(Exception):
    """The page or the scenario can't do what was asked."""


class PageStopped(PageError):
    """It will answer nothing more: the later scenarios can't be run."""


class Page:
    """The page in Node: one question a line, one answer a line."""

    def __init__(self, node: str, base_url: str, headers: dict):
        script = str(HERE / "a11y-announce.mjs")
        self.process = subprocess.Popen(
            [node, "--experimental-vm-modules", "--no-warnings", script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )
        self.answers, self.errors = queue.Queue(), []
        self.readers = [
            threading.Thread(target=self._read, daemon=True),
            threading.Thread(target=self._read_errors, daemon=True),
        ]
        for reader in self.readers:
            reader.start()
        first = {"base": base_url, "headers": headers, "recorder": RECORDER}
        self.started = self._ask({**first, "loadMs": LOAD_MS, "waitMs": WAIT_MS})

    def _read(self) -> None:
        for line in self.process.stdout:
            self.answers.put(json.loads(line))
        self.answers.put(None)

    def _read_errors(self) -> None:
        self.errors.extend(self.process.stderr)

    def _ask(self, question: dict) -> dict:
        try:
            self.process.stdin.write(json.dumps(question) + "\n")
            self.process.stdin.flush()
            answer = self.answers.get(timeout=(LOAD_MS + WAIT_MS) / 1000 + 10)
        except BrokenPipeError:
            answer = None
        except queue.Empty:
            self.process.kill()
            raise PageStopped("the page's script never gave control back") from None
        if answer is None:
            self.readers[1].join(5)
            why = "".join(self.errors)[-800:]
            raise PageStopped(f"node stopped: {why}")
        return answer

    def ask(self, do: str, **details) -> dict:
        answer = self._ask({"do": do, **details})
        if "problem" in answer:
            raise PageError(answer["problem"])
        return answer

    def close(self) -> None:
        self.process.kill()
        self.process.wait()
        for reader in self.readers:
            reader.join(5)
        for pipe in (self.process.stdin, self.process.stdout, self.process.stderr):
            with contextlib.suppress(OSError):  # a question it never read
                pipe.close()


def _headers(request) -> dict:
    """`a11y_announce_headers`, or none for a conftest that doesn't define it."""
    try:
        return request.getfixturevalue("a11y_announce_headers") or {}
    except pytest.FixtureLookupError as e:
        if e.argname != "a11y_announce_headers":  # it asks for one that isn't there
            raise
        return {}


@pytest.fixture
def kit(request):
    """The page and the repo's fixtures."""
    asked = [t.strip() for t in os.environ.get("A11Y_TIERS", "").split(",")]
    if TIER not in asked:
        pytest.skip("set A11Y_TIERS=announce to run the announce tier")
    why = "the announce tier was asked for, and can't run"
    node = shutil.which("node")
    if not node:
        pytest.fail(f"{why}: node isn't on PATH", pytrace=False)
    try:
        interactions = request.getfixturevalue("a11y_interactions")
        base_url = request.getfixturevalue("a11y_base_url")
        headers = _headers(request)
    except pytest.skip.Exception as e:
        pytest.fail(f"{why}: {e}", pytrace=False)
    if not base_url.startswith("http://"):
        pytest.fail(f"{why}: {base_url} isn't an http:// address", pytrace=False)
    try:
        page = Page(node, base_url, headers)
    except PageStopped as e:
        pytest.fail(f"{why}: {e}", pytrace=False)
    try:
        if "cannot" in page.started:
            pytest.fail(f"{why}: {page.started['cannot']}", pytrace=False)
        yield SimpleNamespace(page=page, interactions=interactions)
    finally:
        page.close()


# --- the draft ----------------------------------------------------------------


def _bad_scenario(s: dict) -> str | None:
    """What is wrong with one scenario as written, or None."""
    for key in ("before", "width"):
        if key in s:
            return f"{key!r} needs a browser: leave it to the interaction tier"
    unknown = sorted(set(s) - KEYS)
    if unknown:
        return f"unknown key {unknown[0]!r}"
    if not s.get("url"):
        return "needs 'url'"
    if not (s.get("says") or s.get("fails")):
        return "needs 'says' or 'fails'"
    if s.get("fails") and not (s.get("request") and s.get("press")):
        return "'fails' needs 'request' and 'press'"
    if not isinstance(s.get("request", ""), (str, re.Pattern)):
        return "'request' is a URL glob or a compiled pattern"
    return None


def _swaps(k) -> list:
    """The scenarios. Skips on a sentence; fails on a draft that would check
    nothing, or that misspells a key."""
    where = "a11y_interactions (tests/a11y/conftest.py)"
    assert "swaps" in k.interactions, f"{where}: 'swaps' is missing"
    group = k.interactions["swaps"]
    if isinstance(group, str) and group.strip():
        pytest.skip(f"declared: {group}")
    empty = f"{where}: 'swaps' is empty: list its scenarios, or say why it has none"
    assert group and not isinstance(group, str), empty
    for i, s in enumerate(group):
        bad = _bad_scenario(s)
        assert not bad, f"{where}: swaps[{i}] {bad}"
    return group


# --- swaps --------------------------------------------------------------------


def _load(k, s: dict) -> list:
    """Open the scenario's page. A redirect or another status is a problem."""
    opened = k.page.ask("open", url=s["url"])
    if opened["status"] != 200:
        return [f"status {opened['status']}, not 200"]
    why = "so what it hides would look shown"
    return [f"{sheet}, {why}" for sheet in dict.fromkeys(opened["unstyled"])]


def _matches(want, text: str) -> bool:
    if want is None:
        return False
    return bool(want.fullmatch(text)) if isinstance(want, re.Pattern) else text == want


def _heard(k, want, busy=None) -> list:
    """Exactly one thing was announced, and it is `want`; `busy` may come too."""
    said = []
    for _ in range(WAIT_MS // STILL_MS):
        said += k.page.ask("said")["said"]
        if any(_matches(want, x["text"]) for x in said):
            time.sleep(QUIET_MS / 1000)
            said += k.page.ask("said")["said"]
            break
        time.sleep(STILL_MS / 1000)
    said = [x for x in said if not _matches(busy, x["text"])]
    shown = want.pattern if isinstance(want, re.Pattern) else want
    if not said:
        notes = "".join(f"; {n}" for n in k.page.ask("after")["notes"])
        return [f"nothing was announced; expected {shown!r} (4.1.3){notes}"]
    late = "arrived with its live region, so it may never be read (4.1.3)"
    problems = [f"{x['text'][:120]!r} {late}" for x in said if x["arrived"]]
    if len(said) != 1 or not _matches(want, said[0]["text"]):
        cut = [x["text"][:120] for x in said]
        only = f"expected only {shown!r}; an interim message goes in 'busy'"
        problems.append(f"announced {cut}, {only} (4.1.3)")
    return problems


def _focus_on(k, selector: str) -> dict:
    """Where focus is, once it has stayed on `selector` for three readings: a
    script may move it late, or away again. Where it is in the end, otherwise."""
    stayed = 0
    f = k.page.ask("focus", selector=selector)
    for _ in range(WAIT_MS // STILL_MS):
        stayed = stayed + 1 if f["on"] else 0
        if stayed == 3:
            break
        time.sleep(STILL_MS / 1000)
        f = k.page.ask("focus", selector=selector)
    return f


def _left(k) -> list:
    """A page that goes elsewhere takes its message with it, and its focus."""
    left = k.page.ask("after")["left"]
    return ["it loads another page, which this tier can't follow"] if left else []


def _swap(k, s: dict, want, focus: str | None = None) -> list:
    if not s.get("press"):
        return _heard(k, want, s.get("busy")) + _left(k)
    key, typed = s.get("key", "Enter"), s.get("type")
    k.page.ask("press", selector=s["press"], key=key, type=typed)
    problems = _heard(k, want, s.get("busy"))
    focus = focus or s["press"]
    f = _focus_on(k, focus)
    if not f["on"]:
        problems.append(f"focus is on {f['el']}, not on {focus} (2.4.3)")
    return problems + _left(k)


FAILURES = {"a 500": "500", "a dropped connection": "drop"}


def _fails(k, s: dict, how: str, again: bool) -> list:
    problems = _load(k, s)
    if problems:
        return problems
    asked = {"glob": s["request"]}
    if isinstance(s["request"], re.Pattern):
        flags = "i" if s["request"].flags & re.IGNORECASE else ""
        asked = {"pattern": s["request"].pattern, "flags": flags}
    k.page.ask("fail", **asked, how=FAILURES[how])
    problems = [f"on {how}: {p}" for p in _swap(k, s, s["fails"])]
    k.page.ask("fail")
    if again:
        found = _load(k, s) if s.get("type") else []  # a typed box is full
        found = found or _swap(k, s, s["says"], s.get("focus"))
        problems += [f"after {how}, tried again: {p}" for p in found]
    return problems


def _check(k, s: dict) -> list:
    problems = []
    if s.get("says"):
        problems = _load(k, s) or _swap(k, s, s["says"], s.get("focus"))
    for how in FAILURES if s.get("fails") else ():
        problems += _fails(k, s, how, again=bool(s.get("says")) and how == "a 500")
    return problems


def test_announcements(kit):
    problems = []
    for s in _swaps(kit):
        name, stopped = s.get("name") or s["url"], False
        try:
            found = _check(kit, s)
        except PageError as e:
            found, stopped = [str(e)], isinstance(e, PageStopped)
        problems += [f"{name}: {p}" for p in found]
        if stopped:
            problems.append(f"no scenario after {name!r} was run")
            break
    assert not problems, "\n" + "\n".join(dict.fromkeys(problems))
