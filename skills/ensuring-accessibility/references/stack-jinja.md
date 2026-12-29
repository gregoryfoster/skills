# Stack: server-rendered Jinja2, with or without HTMX

Loaded when `detect-surface.sh` prints `surface jinja`; its HTMX section
applies when it also prints `surface htmx`. This is the stack of power-map,
archiver, observo, wslcb-licensing-tracker and address-validator: FastAPI or
Starlette rendering Jinja2, with HTMX for partial updates. The rules in
[baseline.md](baseline.md) apply in full. This file adds what is specific to
the stack, and how to guard it in a uv project.

## Templates

| Rule | Criterion |
|---|---|
| **The base template carries the page shell once**: `<html lang="…">`, a `<title>` block every page fills, a skip link to `#main-content`, and one `<main id="main-content">` with `<header>`, `<nav>` and `<footer>` landmarks | 3.1.1, 2.4.2, 2.4.1, 1.3.1 |
| **One macro renders a field**: label, control, hint, error. It wires `for`/`id`, `aria-describedby` (hint and error ids) and `aria-invalid` once, so no template hand-wires them. A field built outside the macro is where a missing label comes from | 1.3.1, 3.3.1 |
| **Ids rendered in a loop are namespaced** by the row's key (`hint-{{ row.id }}`), or two open rows collide and `aria-describedby` points at the wrong one | 1.3.1, 4.1.2 |
| **An attribute built from data stays escaped**: `aria-label="Edit {{ person.name }}"` with autoescape on. A `|safe` inside an attribute is a finding | 4.1.2 |
| **An empty value has a fallback** in a name: `{{ org.name or '(unnamed)' }}`, never an empty `aria-label` (an empty label names nothing) | 4.1.2 |
| **A fragment template doesn't assume its page.** A partial rendered for an HTMX swap must be valid where it lands. An `id` it points at must exist in the page that receives it | 1.3.1 |

## HTMX

htmx publishes no accessibility guidance. `hx-boost`'s docs say nothing about
focus, titles or announcements
([hx-boost](https://htmx.org/attributes/hx-boost/)). Wagtail's 2025 study
found htmx sites below the web's median on link names, heading order and
allowed roles, partly because people copied the docs' examples
([Wagtail](https://wagtail.org/blog/htmx-accessibility-gaps-data-and-recommendations/)).
The cohort's rules:

| Rule | Criterion |
|---|---|
| **Avoid `hx-boost` for navigation.** A boosted page swap doesn't move screen-reader position or announce the new page. htmx already updates `document.title` from the response's `<title>` (unless `htmx.config.ignoreTitle`). If a repo keeps it: on `htmx:afterSettle` of a boosted request, move focus to the new page's `h1` or main region, after the wait in *Never swap the element that holds focus*, since the pressed link went with the old page. The wait is inferred here: only a pager was measured | 2.4.3, 4.1.3 |
| **Removing `hx-boost` isn't enough by itself.** Two more things replace the page without a load, and with it every listener bound to its elements: a form or link with its own `hx-target="body"`, and Back, which puts htmx's saved copy of `<body>` in place. Make the first a plain form or link. For the second, set `historyCacheSize: 0` and `refreshOnHistoryMiss: true` in the `htmx-config` meta tag, and Back loads the page (address-validator #500). That also stops htmx keeping page content in the browser's storage: `localStorage` up to 2.0.4, `sessionStorage` from 2.0.5 | 2.4.3, 4.1.3 |
| **Never swap the element that holds focus.** Swap its container's contents instead, and keep the trigger outside the target; or put focus back on purpose. If the pressed control went with the swap (`detail.requestConfig.elt.isConnected` is false) and focus is on `<body>`, move focus 300 ms after `htmx:afterSettle` and write the status line 300 ms after that. A `keydown` ends the first wait by moving focus at once, and a new request cancels both ([baseline.md](baseline.md); [a working version](https://github.com/CannObserv/wslcb-licensing-tracker/blob/6a4dda164214541fa3c9236e2b6b54ddf6dcbc78/static/js/htmx-status.js)). A heading button that re-renders keeps its `id`, so focus can be restored by id (power-map #936) | 2.4.3 |
| **A list region is not a live region** (power-map #971). Keep one `role="status"` line outside the swapped region, and update its *text* out of band with `hx-swap-oob` on an inner node, not by replacing the region element. A region that is re-inserted may not be announced | 4.1.3 |
| **Live regions whose whole content is the message stay live**: the flash region, an inline validation status | 4.1.3 |
| **`aria-busy` on the swap target**: set on `htmx:beforeRequest`, cleared on `htmx:afterSettle`, once in the base template | 4.1.3 |
| **Errors are announced.** By default htmx doesn't swap a 4xx or 5xx response, so a failed save is silent. Handle `htmx:responseError` (or configure response handling) to put the message in the page's `role="status"` line. One screen reader never spoke a `role="alert"` ([baseline.md](baseline.md)) | 3.3.1, 4.1.3 |
| **An `hx-indicator` spinner has text**: visually hidden "Loading…", or rely on `aria-busy` and keep the spinner `aria-hidden` | 1.1.1 |
| **Modals inserted by a swap manage their own focus**: capture `document.activeElement` before moving focus, trap Tab, close on Escape, restore on close ([baseline.md](baseline.md)). Prefer a native `<dialog>` with `showModal()`, which gives the trap and Escape for free | 2.1.2, 2.4.3 |
| **Tabs, menus and comboboxes follow the APG pattern** ([APG](https://www.w3.org/WAI/ARIA/apg/patterns/)). Don't copy htmx's own examples; htmx#1431, which asked for them to be fixed, was closed on 6 Sep 2026 as "no longer relevant" | 4.1.2 |

htmx 4.0 was released on 28 Aug 2026, but npm `latest` stays on 2.x until
early 2027. No htmx 4 accessibility notes exist yet. Re-check these rules
when a repo moves.

## Guards, in a uv project

Cheapest first. Each tier is a pytest file. Mark the expensive ones and run
them from the repo's `scripts/pre-ship.sh` (see [tooling.md](tooling.md),
*Wiring a ship-time tier*).

**lint** (`runs-at: commit`), a plain pytest over the template files. It needs
no app and no browser. Scan for:
- `title=` (not `data-title=`);
- row partials whose action buttons have no `aria-label`;
- `<input>`, `<select>` and `<textarea>` with no `aria-label`,
  `aria-labelledby`, `id` targeted by a `<label for>`, or wrapping `<label>`;
- a `<th>` with no `scope`;
- a placeholder that says "(optional)" with no `aria-describedby`.

A lint is a heuristic per file: keep its known blind spots in its docstring.
`guard` installs this tier as `test_a11y_static.py` over the stdlib
`a11y_html.py` ([guard.md](guard.md)). `djlint --profile=jinja` (1.54.9)
adds fifteen a11y codes, from `lang` and `alt` to duplicate ids and nested
interactive elements ([tooling.md](tooling.md)), and lints style too.

**render** (`runs-at: commit` or `ship`):
- **Fetching.** The app's own test client (`httpx.AsyncClient` with
  `ASGITransport`) fetches **every GET route, enumerated from the app** as
  below. Path parameters are filled from one seeded row per entity, and a
  route that can't be filled fails rather than being skipped.
- **Checking.** A parser (lxml in power-map, the stdlib in `guard`'s
  `a11y_html.py`) then checks the resolved HTML: every control has a
  name, through real label ancestry; every `for`, `aria-labelledby` and
  `aria-describedby` resolves, on full documents only (a doctype, `<html>`
  or `<body>`). A fragment may point at its page.
- **Floors.** Hold a floor on how many routes ran and how many controls
  were checked. A floor set from a sweep that already missed a router keeps
  the miss, so first check that the list holds a page from every router the
  app includes, and keep that check as a test.

**Enumerating the routes.** From 0.137.0 (June 2026), FastAPI keeps an
included router as one entry in `app.routes`, so walking that list misses
every page in it, silently. `iter_route_contexts` walks them all, and came in
0.137.2:

| FastAPI | Walk |
|---|---|
| up to 0.136 | `app.routes` |
| 0.137.0, 0.137.1 | neither works: upgrade |
| 0.137.2 or later | `iter_route_contexts(app.routes)` |

```python
from fastapi.routing import iter_route_contexts

routes = iter_route_contexts(app.routes)
pages = sorted({r.path for r in routes if "GET" in (getattr(r, "methods", None) or ())})
```

Neither one enters a mounted sub-app: list its pages by hand.
`app.openapi()["paths"]` is no substitute, since a page is often
`include_in_schema=False`.

**browser** (`runs-at: ship`):
- **The session.** Playwright for Python against a live uvicorn on an
  ephemeral port, in a `browser` dependency group. On each full-page route,
  run axe with the tags in [tooling.md](tooling.md).
- **Two ways to load axe**, both pinned:
  - a vendored `axe.min.js`, injected with `page.add_script_tag`, its
    SHA-256 checked at import (power-map's shape, and what `guard`
    installs, run per frame);
  - `axe-playwright-python==0.1.10`, which bundles axe 4.14.1 and needs
    Python ≥ 3.11, but scans no iframe and has one maintainer.

**interaction** (`runs-at: ship`):
- **What it drives.** Playwright opens each state no route renders: a modal,
  an inline edit row, a swapped list, an error. `guard` installs it as
  `test_a11y_interaction.py`, driven by the repo's own list of scenarios
  ([guard.md](guard.md)).
- **What it checks.** Keyboard, focus, Back and axe on that state. A repo can add
  `expect(locator).to_match_aria_snapshot(...)` to hold the subtree's roles
  and names.
- **The announcement test.** Fire a list swap, then assert that live regions
  were given one sentence and nothing else. Fail the request two ways, an error
  status and a dropped connection: htmx raises `htmx:responseError` for one and
  `htmx:sendError` for the other. On a host with no browser, `guard`'s `announce`
  tier runs this test in jsdom, with htmx loaded.
- **To find the pressed control after a swap,** read `detail.requestConfig.elt`.
  htmx overwrites `detail.elt` on every event, so a focus fix that reads it does
  nothing, silently (wslcb-licensing-tracker #330).

**contrast** (`runs-at: commit`): a pytest that parses the CSS custom
properties (`:root` and each theme's selector) and asserts each declared
pair's WCAG ratio ([baseline.md](baseline.md)). It needs no browser.

**Keeping the browser tiers honest** (power-map #450, #744):
- **`uv sync` prunes groups.** `uv sync` is exact: it removes every group it
  wasn't asked for, so a bare `uv sync` uninstalls Playwright and
  `pytest.importorskip` turns the tier into a few green skips. When the tier
  is asked for and Playwright is missing, exit non-zero.
- **The browser must be there.** Check Chromium is installed
  (`playwright install chromium`) before the run, not by catching the skip.
- **Infrastructure is not a finding.** A shared test database means one run
  at a time (a lock), and a database that can't be reached is
  infrastructure, never an a11y result.
- **Retry crashes once, nothing else.** Retry a navigation once, on a fresh
  page, for renderer crashes only. Never retry a violation.

## Stack-specific findings `audit` looks for

- A field rendered without the field macro.
- `{{ … | safe }}` inside an attribute.
- An `id` in a loop with no row key.
- A swap target that holds focus.
- `hx-swap-oob` replacing a live region element.
- A response-error path with no announcement.
- A handler that moves focus and writes the status line in the same moment.
- Focus moved at the swap, on `htmx:afterSwap` or by a script in the response,
  when the target held the pressed control ([baseline.md](baseline.md)).
- `hx-boost` with no title or focus handling.
- A browser tier with no `wcag22aa` tag, or an engine pin four or more minor
  versions behind.
