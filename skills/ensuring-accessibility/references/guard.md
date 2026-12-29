# Guard: installing the tiers a contract is missing

`guard` mode's detail (#790 release 2). It installs automated a11y tiers into
a repo as a reviewable diff: files that are the same in every repo are
**copied unedited** from `assets/guard/`, the repo's own knowledge is
**drafted once** into a conftest or JSON file the repo then owns, and each
installed tier is **recorded** as a `guard:` row in the contract, so `audit`
runs it from then on.

Everything here is built from power-map's tiers (`tests/api/admin/`, read
2026-12-21), cannabis.observer-wordpress's Playwright suite and
wslcb-licensing-tracker's opened-states tests, generalised.

## What each tier installs

Paths are the defaults. A Python repo's copies go in `tests/a11y/`, and a
Node Playwright repo's go in its config's `testDir`.

| Tier (contract) | Copied unedited | Drafted | Dependency | Row runs at |
|---|---|---|---|---|
| lint | `a11y_html.py`, `test_a11y_static.py` | `a11y_template_paths`, `a11y_static_allow` | none (stdlib) | commit |
| render | `a11y_html.py`, `test_a11y_render.py` | `a11y_urls`, `a11y_request`, `a11y_min_controls` | none; the repo's own test client | commit, or ship when pages need a database |
| browser (Python) | `axe_check.py`, `test_a11y_axe.py`, `vendor/axe-core-4.14.1.min.js` via `fetch-axe.sh` | `a11y_base_url`, `a11y_axe_tags`, `a11y_prepare_page`, `a11y_min_pages`, `a11y_themes` | `playwright==1.66.1`, plus `playwright install chromium` | ship |
| interaction (Python) | `test_a11y_interaction.py`, beside the browser tier's files | `a11y_interactions` | the browser tier's | ship, or ci |
| announce (Python) | `test_a11y_announce.py`, `a11y-announce.mjs` | `a11y_base_url`, the `swaps` of `a11y_interactions`, `a11y_announce_headers` | `jsdom@31.3.0` in the repo's `package.json`, and Node ≥ 22.22.2 (24: ≥ 24.15) | commit, or ship |
| browser (Blade, Node) | `a11y-axe.spec.js` | `a11y-screens.json` | `@axe-core/playwright@4.14.1`, `@playwright/test@1.66.1` (Node ≥ 22.12) | ship, or manual where no site is served |
| other (CLI) | `test_a11y_cli.py` | `a11y_cli_commands`, `a11y_cli_skip` | none (stdlib, POSIX) | commit |
| (the gate) | `a11y-gate.sh`, plus `read-contract.sh` from `scripts/` | `trigger:` rows | none | ship, from the repo's `scripts/pre-ship.sh` |

The drafted fixtures all live in one `tests/a11y/conftest.py`, started from
[conftest.py.template](../assets/guard/conftest.py.template). Delete the
fixtures of a tier you don't install. A Blade repo starts from
[a11y-screens.json.template](../assets/guard/a11y-screens.json.template).

**Tags.** Draft `a11y_axe_tags`, or the JSON's `tags`, with
`python3 <assets>/axe_check.py --tags "<the contract's target>"`. For 2.2 AA
that prints `wcag2a wcag2aa wcag21a wcag21aa wcag22aa best-practice`. The
last tag keeps axe's best-practice rules, which power-map's untagged run
catches and a tag `runOnly` would drop. `wcag22aa` is what turns on
`target-size` ([tooling.md](tooling.md)).

**djlint** (Jinja only) is offered beside the lint tier as its own row, never
copied: `djlint --lint --profile=jinja <dir>` at 1.54.9. It lints style as
well as a11y. A repo adopting it for a11y lists the codes it doesn't want
under `[tool.djlint] ignore`. Its a11y codes are in
[stack-jinja.md](stack-jinja.md).

## Drafting the repo's part

- **`a11y_template_paths`:** the template directories `detect-surface.sh`
  counted, minus what the contract excludes.
- **`a11y_urls`:** every page a person reaches. For FastAPI, start from the
  app's GET routes with no path parameters, enumerated as
  [stack-jinja.md](stack-jinja.md) says: on 0.137 or later a plain walk of
  `app.routes` misses every included router. Fill parametrised ones from a
  seeded fixture, as power-map's `param_values` does. Never list a
  production URL.
- **`a11y_request`:** the repo's own test client with redirects off. Add the
  auth and `HX-Request` headers an HTMX-only route needs. When pages need a
  database, have this fixture skip unless `A11Y_TIERS` names `render`, so the
  default suite stays fast, and record the row at `ship` with
  `A11Y_TIERS=render` in its command.
- **`a11y_base_url`:** the template starts uvicorn on a free port and waits
  for any HTTP answer. Change the app path; `A11Y_BASE_URL` points it at a
  server that is already up. The browser bypasses the app's
  Content-Security-Policy, as axe's own bindings do, because axe goes in as an
  inline script. A page that redirects fails: log in through
  `a11y_prepare_page`, never by letting a protected URL land on the login
  form.
- **`a11y_themes`**, or the JSON's `themes`: every theme a person can have,
  the default included (#870). power-map's light-only sweep was green while
  its dark theme failed 1.4.3 on 25 of 37 pages. Grep the CSS and scripts for
  `prefers-color-scheme`, `data-theme` and `.dark` to see how the repo
  switches, and set each theme as its own toggle does: a class, an attribute,
  or the OS (`page.emulate_media`, or the JSON's `colorScheme`). A repo with
  both an OS palette and a toggled one has two dark palettes to name, unless
  they paint alike. With one theme, leave it empty: nothing changes. Each page
  is also loaded with the OS asking for the other scheme. The sweep fails when:
  - a page, as loaded or as the OS repaints it, has a look nobody swept;
  - one theme is named alone, or two look the same on every page (a theme that
    only follows the OS, or "system", needs no name of its own);
  - in Python, the first theme set again after the others looks different.
- **Floors** (`a11y_min_controls`, `a11y_min_pages`, `minScreens`): the
  template fails until they're set. After the directives, run the tier once
  and set each floor to the count it reported, once the list is known to hold
  a page from every router: a floor set too early keeps the miss. power-map's
  floors (250 controls, 20 pages) are what keep a sweep that rendered less
  from passing.
- **`a11y_interactions`:** what a person operates: which control opens what,
  and the sentence each swap announces. The copied test's docstring has every
  key. To find them, grep the templates for `<dialog`, `aria-expanded`,
  `<details`, `aria-haspopup`, `hx-get`, `hx-post`, `role="status"`,
  `role="alert"` and `sticky`.
  - **A group with nothing in it takes a sentence** saying why. The test skips
    and shows it, and `audit` checks that it's still true.
  - **`says` is the exact sentence,** so silence fails and so does reading out
    the table. Use a compiled pattern where a count varies, and `busy` for a
    "Loading" that comes first.
  - **Seed what it opens.** A scenario that submits a change changes the seed
    for the next one, and one with `fails` submits twice: prefer a GET, or a
    row of its own.
  - **Reach any other state through `states`,** with `before` and `shows`: an
    inline edit row, a filled typeahead, a merge mode.
- **The `announce` tier, only where no browser can run** (#888): a small host, or
  a repo with no Playwright. It holds the swap rules in jsdom: one sentence,
  on failure too, and focus kept. A repo with the interaction tier already has
  them, so don't install both.
  - **Draft `a11y_interactions` with `swaps` alone,** each `press` as CSS or
    `role=…[name=…]`, and none with `before` or `width`.
  - **`a11y_base_url` needs a server.** When the tests patch the app's queries in
    their own process, serve from that process too, inside the patches:
    `threading.Thread(target=uvicorn.Server(config).run, daemon=True)`.
  - **`a11y_announce_headers`** signs in, with a cookie or a proxy's header.
  - **`jsdom` is the repo's own `devDependency`,** from its lockfile. Any JS runner
    will do, or none.
- **`a11y_cli_commands`:** the in-scope shell commands that answer `--help`,
  as `{name: [argv]}`. `[project.scripts]` entries are found without it.

axe reads each page held still, in both engines: transitions off, a finite
animation at its end, an endless one paused where it is most opaque, and a
region htmx dims while its request is in flight at full opacity. Motion and
that dimming gave power-map false `color-contrast` failures.

## Contract rows

```
- trigger: src/templates/
- trigger: src/app/main.py
- trigger: tests/a11y/
- trigger: scripts/a11y/
- guard: lint | commit | uv run pytest tests/a11y/test_a11y_static.py
- guard: render | commit | uv run pytest tests/a11y/test_a11y_render.py
- guard: browser | ship | A11Y_TIERS=browser uv run pytest tests/a11y/test_a11y_axe.py
- guard: interaction | ship | A11Y_TIERS=interaction uv run pytest tests/a11y/test_a11y_interaction.py
- guard: announce | commit | A11Y_TIERS=announce uv run pytest tests/a11y/test_a11y_announce.py
- guard: other | commit | uv run pytest tests/a11y/test_a11y_cli.py
```

**A coverage floor fails these commands,** because one tier run alone covers
little of the app. Where the repo's pytest sets one (`--cov-fail-under`, or
`fail_under` with `--cov` in `addopts`), add `--no-cov` to each pytest row:
`uv run pytest --no-cov tests/a11y/test_a11y_static.py`. Leave it out
elsewhere: with no `pytest-cov` installed it's an unknown argument.

The `trigger:` rows draft from the surface paths, the app entry point, the
tier directories and the vendored axe. A contract with no `trigger:` runs
the ship guards on every change.

## Wiring the gate

`a11y-gate.sh` runs every `ship` row when a change touches a `trigger:`
path, and reads each tier's verdict. A pytest guard is read from a JUnit
report the gate adds through `PYTEST_ADDOPTS`, so a quiet `-qq` can't hide
its counts; anything else from its exit and output:
- nothing passed (all skipped, none collected) is **vacuous**. The browser,
  interaction and announce tiers error instead of skipping once `A11Y_TIERS` names them, so a
  CI job that runs `pytest` without this gate goes red too (#888). One gap: a
  skip raised in the repo's own autouse fixture comes first, and still skips;
- errors with no failure, or a Playwright `webServer` that never started, is
  **infra**, exit 2.

`PRE_SHIP_A11Y=on` forces a run, and `PRE_SHIP_A11Y_BASE` names the base.
Its `--help` has the rest.

Call it from the repo's `scripts/pre-ship.sh` wrapper, before the wrapper
`exec`s the vendored gate. A repo with no wrapper writes one from the recipe
in the comment block at the top of `shipping-work`'s `pre-ship.sh`. A repo
with no gate at all records the rows at `ci` or `manual` instead, and `style`
reports that as a finding.

## Keeping copies current

Every copied file carries `ensuring-accessibility guard asset <name> v<N>`
in its first five lines. `audit` runs `check-copies.sh`, which reports each
copy as one of:
- `current`;
- `modified`: edited in the repo;
- `stale`: an older version;
- `newer`: the skill is behind;
- `unknown`.

It compares only files git tracks. Right after `guard` copies them none is
tracked, so it names each on stderr as an untracked copy: `git add -N` them
and run it again. A repo with no copy at all is told so there too.

A repo that copied a tier before #869 reads `stale`, `v1` against `v2`, for
`test_a11y_cli.py`, `test_a11y_static.py`, `axe_check.py`, `test_a11y_axe.py`
and `a11y-axe.spec.js`. `axe_check.py` and `test_a11y_axe.py` go together.
At v1:
- the first two fail in a commit hook in a linked worktree, where git exports
  `GIT_DIR` ([#869](https://github.com/gregoryfoster/skills/issues/869)). A
  conftest that clears `GIT_*` for that should stop: it also drops
  `GIT_INDEX_FILE`, which names the index being committed;
- `test_a11y_cli.py` can miss a command's last output on a busy host, and
  pass.

A repo that copied `test_a11y_axe.py` before
[#888](https://github.com/gregoryfoster/skills/issues/888) reads `stale`, at `v3`
now. Before v3, asking for the tier with no Playwright, or with a conftest that
skips for want of a database, skipped to green. `read-contract.sh` is at `v3`:
v1 prints a descoped row as plain text, unchecked, and v1 and v2 refuse an
`announce` row (exit 2). Re-copy it before you add one.

A repo that copied `a11y_html.py` before
[#887](https://github.com/gregoryfoster/skills/issues/887) reads `stale`, `v1`
against `v2`. v2 adds `th-scope`: every `<th>` in a template with no `scope`
fails the lint tier. Fix the headers in the same change as the copy, or allow
one in `a11y_static_allow` with its reason. The render tier doesn't check it, so
a table that Python or a Markdown library writes isn't seen.
v2 also passes ruff's `SIM` and `PTH` rules, so an ignore a repo added for
SIM102 or PTH123 can go.

Each copy that isn't `current` is a 🟡 finding that proposes re-running
`guard` for that tier. Edits a repo needs belong in its conftest, which
carries no header.

An axe bump is a skill release. It updates the sha256 in both `fetch-axe.sh`
and `axe_check.py`, and every repo re-runs `fetch-axe.sh` and re-copies the
helper. 4.13 and 4.14 each moved results (ElementInternals,
`label-content-name-mismatch` on by default, `color-contrast` stacking), so
treat a bump as a baseline re-check.

## Known limits

- **The stdlib parser reads source, not a browser's DOM.** A tag built by
  template syntax (`<input {{ attrs }}>`, a Blade `@if` inside a tag) and a
  control with a templated `id` are skipped and counted, and a label that
  sits across an `{% include %}` isn't seen. The render tier, on real
  output, closes most of that gap.
- **A sweep sees only the states its data makes.** wslcb-licensing-tracker's
  seeded pages passed axe, then the live site failed contrast in a state the
  seed never made. Seed the states that change a colour or add a control: an
  empty list, an error, a disabled or selected row, a very long value. The
  render tier also accepts only a 200, so an error page needs a small test of
  the repo's own around `check_document`. After a deploy, a signed-out axe run
  on the live site is worth the operator's time. It's a manual check: no
  skill run or guard scans production.
- **The interaction tier reads the page, not speech.** It holds that a live
  region was given one sentence while it could be heard. What a screen reader
  then says is [manual-checks.md](manual-checks.md)'s. It has no Node sibling,
  so a Blade repo writes its own. A `panel` has to be hidden when closed: one
  slid off screen still counts as shown, so name something inside it that
  isn't. A page wider than 320 px fails even for a map or a data table, which
  1.4.10 excepts: put it in a box that scrolls by itself. One whose `body` hides
  its overflow passes, and may be clipped. Focus is accepted once it has stayed
  put for 200 ms, so a page that drops it later than that passes (#937).
- **The announce tier sees less than a browser.** jsdom lays nothing out: its
  window is 1024 by 768, `@container` rules aren't applied, and 320 px, sticky
  chrome and covered focus go unseen. It fails, with the reason, a press that
  loads another page, an API jsdom lacks (`showModal()`, `showPopover()`), and a
  key whose own effect it doesn't do. The copied test's docstring has the list.
  The page's own scripts run, modules too, and one from a CDN is fetched from
  there. Before jsdom 31, `@layer` and `@media` are skipped and hidden text looks
  shown, so an older one is refused. Report it as "announcement guard (jsdom)".
- **`--help` is a narrow probe of a CLI.** It proves the colour switch, not
  every message. [stack-cli.md](stack-cli.md)'s rules still apply in review.
- **A button that script fills in reads as unnamed** to the template lint
  (power-map: all 8 of its findings). Give it a starting `aria-label`, or
  allow it in `a11y_static_allow` with that reason.
- **Both Python browser tiers drive Playwright's sync API.** A repo whose fixtures are
  async keeps its own helper, as power-map does, and takes from here the
  pinned axe, the tags, the themes and the hold-still rules.
- **`a11y-gate.sh` reads only `trigger:` rows.** A repo whose wrapper already
  has a path list keeps it, runs its ship guards from there, and installs
  neither the gate nor the rows: two lists would drift.
- **Looks are compared by the first of each common tag** (`PAINT`): a palette
  that repaints only, say, `.card` isn't seen as a second look. Nor is one
  reached only by a toggle and never named: `style` looks for it.
- **Neither engine composites contrast.** wordpress's
  `tests/visual/contrast-probe.js` does: it scores gradients, opacity stacks
  and dark themes that axe's `color-contrast` returns as incomplete. A
  repo with themes names them for the browser tier, and adopts that pattern
  too, as a `contrast` row of its own, for what axe can't score.
