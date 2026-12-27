# Tooling: what each tool catches and misses, and the guard tiers

Read by `style`, to recommend guards, and by `audit`, to judge the guards a
repo has. Versions are registry readings from 2026-12-18. Re-read the
registry before pinning, and pin exactly.

## The coverage ceiling

Deque's own study of about 300,000 issues found axe catches **57% of issues
by volume**. It counts issues, not criteria, and covers WCAG 2.0 and 2.1
([Deque](https://www.deque.com/blog/automated-testing-study-identifies-57-percent-of-digital-accessibility-issues)).

Two things follow:
- **The rest is manual** ([manual-checks.md](manual-checks.md)), and a green
  automated tier never closes that gap.
- **The top six failures on the web are all machine-detectable.** The WebAIM
  Million 2026 lists low contrast, missing alt, missing labels, empty links,
  empty buttons and missing `lang`
  ([WebAIM](https://webaim.org/projects/million/)). A repo with no automated
  tier is missing the cheap half.

## The tools

| Tool | Version, licence | Runs as | Catches | Misses, or why not |
|---|---|---|---|---|
| **axe-core** | 4.14.1, MPL-2.0 | script injected into a real page | most of WCAG 2.0/2.1 A/AA that a DOM can show: names, roles, contrast on flat backgrounds, `lang`, titles | `target-size` (2.5.8), its **only** WCAG 2.2 rule, is off unless tagged `wcag22aa` ([rules](https://github.com/dequelabs/axe-core/blob/develop/doc/rule-descriptions.md)). No rule for 2.4.11, 2.5.7, 3.2.6, 3.3.7, 3.3.8 |
| `@axe-core/playwright` | 4.14.1, MPL-2.0 | Node Playwright | as axe | as axe |
| axe-playwright-python | 0.1.10, MIT, Python ≥ 3.11 | pytest with Playwright for Python; bundles axe 4.14.1 | as axe, with no Node | the bundled axe moves with the package version; one `page.evaluate`, so **no iframe** is scanned; a `context` holding `True` or `None` becomes invalid JS (Python `repr()`); one maintainer ([source](https://github.com/pamelafox/axe-playwright-python/blob/main/axe_playwright_python/base.py)) |
| Vendored `axe.min.js` | the copy you pin | `page.add_script_tag`, from any Playwright | as axe; no package at all (power-map's shape, and `guard`'s: `fetch-axe.sh` plus `axe_check.py`, per frame) | updates are a re-fetch, checked against the registry's sha512 and the skill's sha256 |
| jsdom | 31.3.0, MIT, Node `^22.22.2 \|\| ^24.15.0 \|\| >=26` | Node, no browser; `guard`'s `test_a11y_announce.py` starts it | the text a swap gives a live region, on failure too, and where focus is | layout, dialogs, page loads. Before 31 it skips `@layer` and `@media` |
| `@guidepup/virtual-screen-reader` | 0.33.0, MIT | in jsdom, any runner | how a control is read: name, role, state | **declined for announcements** ([#888](https://github.com/gregoryfoster/skills/issues/888#issuecomment-8106762251)): it speaks a region that is hidden, and is silent about one that arrives with its text, so it passed a real fault and failed correct alerts. One maintainer |
| Orca with Firefox, driven by `@guidepup/guidepup` | Orca 51.2, Firefox 162.0.1, guidepup 0.41.1 (MIT, Node ≥ 24), Ubuntu 26.04 | a CI job, about 6 minutes | what one real screen reader says | **declined as a guard, kept on demand** ([#888](https://github.com/gregoryfoster/skills/issues/888#issuecomment-8125610240)): 6 of 42 trial jobs failed before hearing anything, and it never speaks that Firefox's `role="alert"`, which no repo can fix. It isn't NVDA, JAWS or VoiceOver. One maintainer. How to run it: [manual-checks.md](manual-checks.md) |
| Playwright aria snapshots | `toMatchAriaSnapshot` since 1.49; Python `to_match_aria_snapshot` | an assertion in a test | role, name, state and order of a subtree, held against regressions, which is good after an HTMX swap | only what you assert |
| pa11y / pa11y-ci | 10.0.0 / 5.0.0, LGPL-3.0, Node ≥ 22.13 | CLI against URLs | HTML_CodeSniffer by default, or axe | its axe is pinned to `~4.13`; its README never mentions 2.2 |
| html-validate | 11.30.0, MIT, Node `^22.22 \|\| >=24.8` | CLI on **rendered** HTML | the `html-validate:a11y` preset: missing labels, hidden focusable elements, WCAG H30/H32/H37/H63/H67/H71 | template source in its core. [`html-validate-blade`](https://github.com/Agnes-HQ/html-validate-templates) 0.1.1 (2026-11-18) transforms Blade, but it is weeks old with one maintainer, and lints only the first branch of a conditional |
| djlint | 1.54.9, GPL-3.0 | CLI on Jinja source (`--profile=jinja`) | H005 `lang`, H013 `img alt`, H016 `<title>`, H042 `label for` with no id, H045 iframe title, H046 positive tabindex, H047 aria-hidden on a focusable element, H048 unknown `aria-*`, H049 viewport zoom, H051 invalid role, H052 meta refresh, H053 duplicate id, H054 nested interactive, H055 invalid `lang`, H057 video captions ([rules](https://github.com/djlint/djLint/blob/v1.54.9/src/djlint/rules.yaml)) | control names; Blade; anything that needs a render |
| Nu HTML Checker | vnu-jar 26.12.17, MIT, Java ≥ 17 | CLI or Docker | markup validity, which still bears on 1.3.1 and 4.1.2 | a11y as such |
| `@double-great/stylelint-a11y` | 3.8.4, MIT | Stylelint | `media-prefers-reduced-motion`, `no-outline-none`, `selector-pseudo-class-focus` | everything outside CSS. The original `stylelint-a11y` is dead (last release 2020) |
| eslint-plugin-jsx-a11y | 6.10.2 | ESLint | JSX | not Blade, not Jinja. `@wordpress/eslint-plugin` 30.0.1 bundles it for block and editor code |
| IBM `accessibility-checker` | 4.0.36, Apache-2.0 | `npx achecker`, or a Node API | its own rule set, with baselines | a second engine at most; its 2.2 policy ID is unverified |
| Lighthouse | 13.9.1, Apache-2.0 | CLI or DevTools | an axe subset, as a weighted score | "can only detect a subset of issues"; a trend line, **never a gate** ([Chrome](https://developer.chrome.com/docs/lighthouse/accessibility/scoring)) |
| ANDI (US SSA) | free bookmarklet | one page, by hand | shows the name and description a screen reader would announce, element by element | not scriptable or exportable; a strict CSP blocks it ([SSA](https://www.ssa.gov/accessibility/andi/help/install.html)). A manual aid |
| WAVE | extension free; API billed per credit | browser | a visual overlay | the API is billed, so no skill run uses it |

For WordPress, no PHPCS accessibility sniff exists.

For contrast, WCAG 2's ratios are normative and APCA is not: WCAG 3's
contrast method is still undecided
([Roselli, Apr 2026](https://adrianroselli.com/2026/04/wcag3-contrast-as-of-april-2026.html)).

## The axe run every browser guard uses

```js
axe.run(document, {
  runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] },
  resultTypes: ['violations'],
})
```

- **Without `wcag22aa`, 2.5.8 is never checked.** An untagged `axe.run`
  leaves it off too, because the rule is disabled by default. (Strictly, a
  tag `runOnly` turns on any rule carrying a listed tag, so `wcag258` or
  `EN-301-549v4` would also run it, as would `rules: {'target-size':
  {enabled: true}}`; listing `wcag22aa` is the clear way.)
- **`best-practice` is a choice.** Keep it, but report those violations
  without a criterion.
- **A 2.1 AA contract** drops `wcag22aa`, and says so in the doc.

## The guard tiers

A contract's `guard:` lines name one of these. Cheapest first; each one
covers what the one before it can't.

| Tier | What it runs on | Typical runs-at | Example |
|---|---|---|---|
| `lint` | template or CSS source, no render | `commit` | `guard`'s `test_a11y_static.py` (names, icon-only controls, `title=`, `alt`, `<th scope>`); djlint; stylelint-a11y |
| `render` | rendered HTML from the app's test client, no browser | `commit` or `ship` | `guard`'s `test_a11y_render.py` over every GET route: names resolve, `id` references resolve (power-map does it with lxml) |
| `browser` | a real browser on every full page | `ship` | axe over each route in headless Chromium |
| `interaction` | states no route renders | `ship` | `guard`'s `test_a11y_interaction.py`: focus, Escape, Back, what a swap announces, 320 px, and axe on what is open |
| `announce` | swaps, in jsdom | `commit` or `ship` | `guard`'s `test_a11y_announce.py`, where no browser can run: one sentence per swap, on failure too, and focus kept |
| `contrast` | colour tokens, or painted pixels | `commit` (tokens), `ship` (pages) | a unit test over the palette; a Playwright pass that composites backgrounds |
| `other` | anything else | any | a CLI output test: `guard`'s `test_a11y_cli.py` (see [stack-cli.md](stack-cli.md)) |

Runs-at is where the guard actually runs: `commit` (pre-commit or the unit
tier), `ship` (the repo's `scripts/pre-ship.sh`), `ci`, or `manual` (only when
someone asks). A `manual` guard is a guard nobody runs. `audit` reports it.

**Wiring a ship-time tier** is power-map's pattern (its #740):
- a `scripts/pre-ship.sh` wrapper runs the tiers, then hands off to the
  vendored gate;
- the tiers run only when the diff touches a listed path (its
  `scripts/pre-ship-a11y-paths`: an entry ending in `/` is a prefix);
- an environment switch forces them to run.

A repo wraps the gate; it doesn't fork it.

## What never runs in a skill run

`audit` runs **only the guards the contract lists**: the repo's own
commands, in the repo's own environment. It does not:
- `npx` or `pip install` a scanner at run time. npm 11 runs unreviewed
  install scripts (skills#679), and a repo's gate checks only its own code;
- call a billed API (WAVE);
- point a scanner at a production URL.

When a repo has no tier where one would pay, the finding proposes a guard,
with the pin. It doesn't run one ad hoc.
