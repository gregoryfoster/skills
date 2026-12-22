---
title: A stack-detecting accessibility skill with style, audit and design-review modes (#790)
date: 2026-12-19
status: accepted
---

# `ensuring-accessibility`: one a11y skill for every stack the cohort runs

Issue [#790](https://github.com/gregoryfoster/skills/issues/790), #516 Rank C4.
Base `origin/main` at `9e356990`. The brief, with corrections, is on #790
([brief](https://github.com/gregoryfoster/skills/issues/790#issuecomment-7859820860),
[corrections](https://github.com/gregoryfoster/skills/issues/790#issuecomment-7861964368)).

## Problem

Six cohort repos render HTML. Each repo that has an a11y practice built it on
its own, and two have nothing written down:

| Repo | Templates | Rules written in | Automated guards |
|---|---|---|---|
| power-map | 242 Jinja2, HTMX | `docs/ACCESSIBILITY.md` | four tiers; axe-core 4.10.2 |
| cannabis.observer-wordpress | 139 Blade | `docs/STYLE.md` § 5 | Playwright contrast gate; PHPUnit token contrast |
| archiver | 77 Jinja2, HTMX | `docs/STYLE.md` § Accessibility | template tripwires; no axe |
| observo | 37 Jinja2, HTMX | none found | none found |
| wslcb-licensing-tracker | 24 Jinja2, HTMX | `docs/STYLE.md` § Accessibility Rules | none found |
| address-validator | 19 Jinja2 | `docs/STYLE.md` § Accessibility | none found |

Every repo that names a target names WCAG 2.1 AA.

The lessons don't travel. A rule one repo learned the hard way stays in that
repo, such as:
- power-map's "a list region is not a live region" (#971);
- wordpress's `inert` for closed surfaces (#1587).

No issue gets an a11y pass before it's built. The CLIs and shell scripts have
no guidance at all.

## Research

Sources were read on 2026-12-18. Registry versions were queried that day.

### The standard

**WCAG 2.2:**
- **Status.** A W3C Recommendation since 5 Oct 2023; the current dated
  version is 12 Dec 2024 ([TR/WCAG22](https://www.w3.org/TR/WCAG22/)). It is
  also ISO/IEC 40500:2025
  ([W3C, 2025-10-21](https://www.w3.org/WAI/news/2025-10-21/wcag22-iso)).
- **What's new over 2.1**
  ([W3C](https://www.w3.org/WAI/standards-guidelines/wcag/new-in-22/)):
  - six AA criteria:
    - 2.4.11 Focus Not Obscured
    - 2.5.7 Dragging Movements
    - 2.5.8 Target Size (Minimum)
    - 3.3.8 Accessible Authentication
    - 3.2.6 Consistent Help (Level A)
    - 3.3.7 Redundant Entry (Level A)
  - 4.1.1 Parsing is removed.
- **What that means.** Meeting 2.2 AA meets 2.1 AA, apart from 4.1.1, which
  only a policy pinned to 2.0 or 2.1 still asks for.

**WCAG 3.0** is a Working Draft (Sept 2026), "not expected to be a completed
W3C standard for a few more years", and won't supersede 2.x for years after
that ([W3C](https://www.w3.org/WAI/WCAG3)). It's not a target.

**The legal floor is still 2.1 AA:**
- **US ADA Title II** adopts 2.1 AA. An interim final rule of 20 Apr 2026
  moved its compliance dates:
  - entities of 50,000 or more: to 26 Apr 2027;
  - smaller entities: to 26 Apr 2028

  ([Federal Register 2026-07663](https://www.federalregister.gov/documents/2026/04/20/2026-07663/extension-of-compliance-dates-for-nondiscrimination-on-the-basis-of-disability-accessibility-of-web)).
- **Section 508** still incorporates WCAG 2.0 A and AA
  ([section508.gov](https://www.section508.gov/develop/applicability-conformance/)).
- **The European Accessibility Act** has applied since 28 June 2025.
  - Its cited standard, EN 301 549 v3.2.1, is built on 2.1.
  - v4.1.1, built on 2.2 AA, was published on 2 Sep 2026. It isn't cited in
    the Official Journal yet
    ([DWT](https://www.dwt.com/insights/2026/09/european-accessibility-act-ict-standards-update)).

**WordPress core** requires 2.2 AA of core, wordpress.org and official
plugins
([handbook, updated 2026-10-14](https://developer.wordpress.org/coding-standards/wordpress-coding-standards/accessibility/)).

**The accessibility-ready theme tag** was rewritten in May 2026 to 18
requirements, and testing it is manual
([make.wordpress.org](https://make.wordpress.org/themes/handbook/review/accessibility/required/)).

**ARIA:**
- ARIA in HTML became a Recommendation on 7 Apr 2026. It is the normative
  list of which ARIA each element may carry.
- The APG's first rule: "No ARIA is better than bad ARIA"
  ([APG](https://www.w3.org/WAI/ARIA/apg/practices/read-me-first/)).
- The WebAIM Million 2026 found 59.1 errors per page on pages that use ARIA,
  against 42 on pages that don't. That's a correlation, not proof of cause
  ([WebAIM](https://webaim.org/projects/million/)).

### Automated tools: what each can and can't catch

| Tool | Version, licence | Runs as | Catches | Can't |
|---|---|---|---|---|
| axe-core | 4.14.1, MPL-2.0 | injected into a browser page | 57% of issues by volume, per Deque's own 2021 study of ~300k issues ([Deque](https://www.deque.com/blog/automated-testing-study-identifies-57-percent-of-digital-accessibility-issues)) | its only 2.2 rule, `target-size`, is **off unless tagged `wcag22aa`** ([rules](https://github.com/dequelabs/axe-core/blob/develop/doc/rule-descriptions.md)); nothing for 2.4.11, 2.5.7, 3.2.6, 3.3.7, 3.3.8 |
| `@axe-core/playwright` | 4.14.1, MPL-2.0 | Node Playwright | as axe | as axe |
| axe-playwright-python | 0.1.10, MIT, Python ≥ 3.11, bundles axe 4.14.1 | pytest + Playwright for Python | as axe, with no Node | as axe |
| Playwright aria snapshots | `toMatchAriaSnapshot` since 1.49; Python `to_match_aria_snapshot` | test assertion | roles, names, states and order, held as a regression guard (useful after an HTMX swap) | anything not asserted |
| pa11y / pa11y-ci | 10.0.0 / 5.0.0, LGPL-3.0, Node ≥ 22.13 | CLI against URLs | HTML_CodeSniffer (default) and axe runners | its axe is pinned to `~4.13`, and its README never mentions 2.2 ([pa11y](https://github.com/pa11y/pa11y)) |
| Lighthouse | 13.9.1, Apache-2.0 | CLI or DevTools | an axe subset, as a weighted score | "can only detect a subset of issues"; trend only, not a gate ([Chrome](https://developer.chrome.com/docs/lighthouse/accessibility/scoring)) |
| IBM accessibility-checker | 4.0.36, Apache-2.0 | `npx achecker`, or a Node API | its own rule set, with baselines | its 2.2 policy ID is unverified |
| WAVE | extension free; API billed per credit | browser / paid API | visual overlay of errors | the API is billed, so it's out |
| ANDI (US SSA) | free bookmarklet | one page, by hand | shows the accessible name and description a screen reader would announce | not scriptable or exportable; a strict CSP blocks it ([SSA](https://www.ssa.gov/accessibility/andi/help/install.html)) |
| html-validate | 11.29.0, MIT | CLI on rendered HTML | `html-validate:a11y` preset: missing labels, hidden focusable elements, WCAG H30/H32/H37/H63/H67/H71 ([rules](https://html-validate.org/rules/)) | Jinja and Blade source; run it on output |
| djlint | 1.54.9, GPL-3.0 | CLI on Jinja source | a shallow list: `lang`, `img alt`, `<title>`, iframe title, aria-hidden on a focusable element, viewport zoom ([linter](https://www.djlint.com/docs/linter/)) | anything needing render or runtime |
| Nu HTML Checker | vnu-jar 26.12.17, MIT, Java ≥ 17 | CLI / Docker | validity, which still bears on 1.3.1 and 4.1.2 | a11y as such |
| `@double-great/stylelint-a11y` | 3.8.4, MIT (the maintained fork; `stylelint-a11y` died in 2020) | Stylelint | missing `prefers-reduced-motion`, `outline: none`, a `:hover` with no `:focus` | anything outside CSS |
| eslint-plugin-jsx-a11y; `@wordpress/eslint-plugin` | 6.10.2; 30.0.1 | ESLint | JSX only: block or editor code | Blade, Jinja |

For WordPress, no PHPCS accessibility sniff was found.

Contrast:
- WCAG 2's ratios (1.4.3, 1.4.11) are normative.
- APCA isn't: WCAG 3's contrast method is still undecided as of Apr 2026
  ([Roselli](https://adrianroselli.com/2026/04/wcag3-contrast-as-of-april-2026.html)).

### What automation misses

The WebAIM Million 2026 found detectable failures on 95.9% of home pages. The
top six are all machine-detectable, so any gate should catch them:

| Failure | Share of home pages |
|---|---|
| low-contrast text | 83.9% |
| missing alt | 53.1% |
| missing form labels | 51% |
| empty links | 46.3% |
| empty buttons | 30.6% |
| missing `lang` | 13.5% |

What stays manual:
- **A keyboard walk:** order, traps, visible focus, and focus under sticky
  chrome (2.4.11, whose W3C failure test F110 is manual tabbing).
- **Screen-reader passes.** WebAIM's survey #11 (2026, n=1,780) puts the
  primary desktop reader at JAWS 55.0%, NVDA 32.9% and VoiceOver 6.5%. NVDA
  with Firefox or Chrome and VoiceOver with Safari are the free pair
  ([survey 11](https://webaim.org/projects/screenreadersurvey11/)).
- **Zoom and text:** 400% reflow (1.4.10), text spacing (1.4.12), and reduced
  motion.
- **Text quality:** whether alt text, link text and error messages are good.
  Tools only see that they are missing.
- **The four 2.2 criteria no tool tests:** 2.5.7, 3.2.6, 3.3.7 and 3.3.8.
- **HTMX:** focus and announcements after each swap.

### HTMX

htmx publishes no accessibility guidance, and `hx-boost`'s docs say nothing
about focus or announcements.

Wagtail's 2025 study found htmx sites below the HTTP Archive median on
`link-name`, `heading-order` and `aria-allowed-role`, partly from people
copying the docs' own examples
([Wagtail](https://wagtail.org/blog/htmx-accessibility-gaps-data-and-recommendations/)).
Its advice:
- avoid `hx-boost`;
- don't swap the element that holds focus;
- use `hx-preserve` or morphing;
- use proven dialog and tab patterns.

A live region must already be in the DOM before its text changes
([MDN](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/ARIA_Live_Regions)).
power-map's out-of-band status line (#971) reached the same rule on its own.

### CLIs

The research on CLIs:
- **The finding.** CHI '21's "Accessibility of Command Line Interfaces" (12
  developers who use screen readers) found that CLI output is unstructured
  text. Users scan it line by line, and tables and long scrolling output are
  the hardest to use
  ([Google Research](https://research.google/pubs/accessibility-of-command-line-interfaces/)).
- **GitHub CLI 2.72** (May 2025) responded with three changes
  ([GitHub](https://github.blog/changelog/2025-05-01-improved-accessibility-features-in-github-cli)):
  - static text in place of redrawing spinners;
  - a prompter that doesn't redraw;
  - only the 16 ANSI colours, so the terminal theme sets the contrast.
- **The conventions:**
  - [NO_COLOR](https://no-color.org/): any non-empty value turns colour off;
  - [clig.dev](https://clig.dev/): no colour when the stream isn't a TTY or
    `TERM=dumb`, no animation when it isn't a TTY, `--plain` and `--json`
    output, data on stdout and messages on stderr;
  - WCAG 1.4.1, applied to software through WCAG2ICT: never colour alone.
- **No scanner exists.** The CLI stack gets a checklist, plus a few
  grep-shaped checks.

## What the cohort's practice teaches

**What generalises from power-map:**
- **Guards in tiers, cheapest first:**
  - a static template lint in the unit tier;
  - an lxml sweep over every rendered route;
  - axe over every full page;
  - axe after each interaction that reaches a state no route renders (modals,
    edit rows).

  Each tier covers what the one before can't.
- **Routes are enumerated, not hand-picked.** A new route is swept
  automatically, and a route that can't be filled fails instead of being
  skipped.
- **No tier passes vacuously:**
  - a coverage floor;
  - exit 2 when Playwright is missing (#450);
  - an unreachable DB reported as infrastructure, not as an a11y finding (#744).
- **The engine is pinned:** axe-core vendored, its SHA-256 checked at import,
  one pin for the tier, and no Node.
- **A rule is a guard:** each documented rule names the test that holds it.
- **The checks run at the gate, not on a timer** (#740). The tiers run from
  `scripts/pre-ship.sh` when the diff touches a listed path
  (`scripts/pre-ship-a11y-paths`).
- **Some rules are worth making cohort-wide:**
  - no `title` attribute;
  - row-action buttons disambiguated by an `aria-label`;
  - a placeholder is not a label;
  - state is shown in text, never by colour alone;
  - focus is trapped in a modal and restored when it closes;
  - a list region is not a live region;
  - `aria-busy` on the swap target;
  - a skip link, `:focus-visible` and reduced motion.
- **A manual screen-reader checklist**, keyed to the kinds of change that need
  it.

**What's specific to power-map:**
- the admin route table and seed data;
- the Postgres test DB lock;
- the Chromium crash retry for its kernel (#436);
- the `btn--sm` / `*_row.html` naming its lint keys on;
- the `__pmCloseModal` globals.

**wordpress adds what power-map lacks:**
- contrast as a token invariant, tested in PHPUnit and in every theme;
- 2.4.11 held by one `scroll-padding-top` rule and a test;
- 44 px targets;
- `inert` for closed surfaces;
- a test that hides decorative icons.

**archiver, address-validator and wslcb** keep a STYLE.md section, with few
guards or none.

**A gap the skill can name for power-map later:**
- Its axe run passes no tags, so `target-size` (2.5.8) never runs.
- Its 4.10.2 pin is four minors behind 4.14.1.
- That's a note for its adoption issue, not for this set.

## Approach

**The shape.** One skill, `ensuring-accessibility`, with three modes. Like
`reviewing-code` (#536), it detects the stack and loads one reference per
surface it finds.

**Detection.** It is two scripts:
- `detect-stack.sh`, a byte-equal copy held by `test_content_invariants.py`,
  says how to run things;
- a new `detect-surface.sh` says what the repo puts in front of a person:
  - Jinja or Blade templates, with their counts;
  - HTMX;
  - a Click or bash CLI;
  - the a11y tooling already present;
  - where the a11y rules already live.

**The doc is the configuration.** `style` writes `docs/ACCESSIBILITY.md` with
a delimited contract block. It holds three things:
- the conformance target;
- the surfaces in scope;
- one row per guard: the rule, its tier, its command and where it runs.

**The modes:**
- **`audit`** reads that contract through `read-contract.sh` and stops when
  it's missing. That's how "requires style first" is enforced.
- **`design-review`** reads the same doc for a pass over issues. Without the
  doc, it falls back to the baseline in the references and says so.

**How findings are handled.** Every finding uses `reviewing-code`'s numbered
format and its fix / stet / GH directives. Nothing is filed or amended without
a directive.

## Decisions (settled 2026-12-21: all eight as recommended)

The operator took every recommendation on 2026-12-21 and answered the open
questions:
- **Shell scripts are in scope by default.** `scripts/*.sh` counts. The
  contract carries `include:` and `exclude:` paths to change that per repo.
- **`GH` findings are labelled `a11y`.**
- **Token contrast is a baseline rule.** wordpress's token-contrast tests
  become a rule for every repo with design tokens, so the cohort baseline gets
  its own reference, `baseline.md`, which makes seven references, not six.

The steps assume all of this.

1. **Name: `ensuring-accessibility`** (recommended).
   - It's in gerund form, as `AGENTS.md` requires, and it covers all three
     modes.
   - `reviewing-accessibility` would read as one more `reviewing-*` skill.
     Those carry the review preflight, gate-script bindings and the
     `reviewing-code*` test patterns this skill doesn't share.
   - `auditing-accessibility` names one mode out of three.
   - The triggers: "a11y", "accessibility", "WCAG", "a11y style", "a11y
     audit", "accessibility design review".

2. **Target: WCAG 2.2 AA, written into each repo's contract, not a knob**
   (recommended).
   - It is the current Recommendation and an ISO standard. WordPress core
     requires it, and EN 301 549 v4.1.1 builds on it.
   - It covers the 2.1 AA legal floor (Title II, EAA via v3.2.1), apart from
     4.1.1.
   - A repo on 2.1 gets the six 2.2 criteria as `style` findings, each one
     stet-able. A 4.1.1 note goes in only where a 508 or 2.0 obligation
     applies.
   - The alternative: default to 2.1 AA, which every cohort repo states today.
     Rejected: it would teach the older standard to new repos.

3. **Modes, their outputs, and where each one writes** (recommended as listed;
   pick per row):

   | Mode | Input | Output | Writes to | Gate |
   |---|---|---|---|---|
   | `style` | the repo, its existing a11y prose, guards and tests, the stack references | `docs/ACCESSIBILITY.md`, created or updated, with the contract block; plus a numbered gap report against the target and the cohort baseline | the doc, on the working branch. Rules that already live in `STYLE.md` stay there and are linked from the doc, not moved | none; the doc is reviewed like any change |
   | `audit` | the contract (required), the repo's tree or a diff, its guards | runs each contract guard and records pass, fail or not run (never "not run" counted as a pass); checks each guard is real (path exists, ran more than zero checks); reviews templates against the doc's rules and the stack checklist; prints a scoped manual checklist | a numbered findings report. `fix` commits the change; `GH` files one issue per finding in the audited repo, citing the WCAG criterion, the doc's rule and `file:line`, and proposing the guard that would have caught it | `read-contract.sh` exit 3 stops it and offers `style` |
   | `design-review` | one or more issue numbers, or an epic's children | per issue: which surfaces it touches, the doc's rules and WCAG criteria that apply, proposed done-when lines (each naming its guard tier, or "manual"), and the manual checks | one comment per issue. The body is changed only on an explicit `amend` | none in release 1 (decision 7) |

   - **`audit` runs only what the repo carries.** It doesn't `npx` a scanner
     at run time:
     - power-map's tiers need its DB and lock;
     - npm 11 runs unreviewed install scripts (#679);
     - a repo's gate checks only its own code.

     A repo with no browser tier gets a finding that proposes one.

4. **Detection: copy `detect-stack.sh`, and add `detect-surface.sh`**
   (recommended).
   - `detect-stack.sh` can't tell power-map from notifier (correction 5).
   - The surface probe answers only what it can't. It prints TSV:
     - `surface jinja <n>`, `surface blade <n>`, `surface htmx`;
     - `surface cli click`, `surface cli bash <n>`;
     - `tooling axe-core <path>`, `tooling playwright`, `tooling html-validate`;
     - `doc <path>`.
   - It has `--help`, exit 2 on a failed probe, and red tests over fixture
     repos.
   - The alternative: the probe alone, with no copy. It would lose the
     toolchain line that tells `audit` how to run a guard (`uv run`,
     `composer`, `npm`).

5. **Stack references: one per surface, not per framework** (recommended).
   - **`stack-jinja.md`** covers FastAPI or Starlette with Jinja2 and HTMX:
     five repos. It carries:
     - HTMX swap, focus and live-region rules;
     - the lxml render tier;
     - Python Playwright with axe.
   - **`stack-blade.md`** covers WordPress, Bedrock and Sage 11. It carries:
     - the WordPress handbook and the accessibility-ready list;
     - Playwright contrast, and token contrast in PHPUnit;
     - `@axe-core/playwright` and stylelint-a11y.
   - **`stack-cli.md`** covers Click and bash/macOS CLIs. It carries:
     - NO_COLOR, `TERM=dumb` and TTY gating;
     - no colour-only status;
     - no redraws off a TTY;
     - 16-colour output;
     - `--json` and `--plain`;
     - a VoiceOver-and-Terminal check.

   The shared references:
   - `standards.md`: the 2.2 AA criteria, with what's new and the legal floor;
   - `tooling.md`: the table above;
   - `manual-checks.md`.

   A stack with no surface (notifier, broker, status…): the skill says
   "nothing a person reads" and writes nothing. A repo can also scope a
   detected surface out in its contract, for example dev-only `scripts/`, and
   `audit` respects that.

   Naming them `stack-fastapi.md` and `stack-php.md`, as the other skills do,
   would be wrong here. FastAPI doesn't mean a UI, and the a11y rules belong
   to the template engine, not to the language.

6. **Periodic scans (`audit`'s knob): defer it; release 1 has no knob**
   (recommended).
   - **The evidence.** power-map ran this weekly from #369 until #740 retired
     it on 2026-10-31.
     - Every journaled run since 2026-09 was green.
     - Its one late alert was infrastructure.
     - The operator chose the gate, so a regression is caught "before it
       lands".
   - **What release 1 does instead.** `style` recommends power-map's gate
     wiring: a repo `pre-ship.sh` wrapper plus a paths list, and the contract
     records where each guard runs.
   - **The options:**
     - (a) defer, and revisit if a repo with no gate wants it (recommended);
     - (b) in release 2, a `.skills/accessibility-audit` knob with the
       grammar `off|weekly|monthly`, rendered into a GitHub Actions workflow
       the way `curating-context`'s `install-cadence.sh` does, running only
       the guards that need no DB;
     - (c) build (b) now.

7. **Design-review integration (its knob): on demand in release 1, with
   templates the repo owns** (recommended).
   - `style` offers an accessibility block for the repo's issue and PR
     templates. Those are the repo's own files, so they need no knob.
   - Deferred: a `.skills/accessibility-design-review` knob (`off|ui-paths`)
     that `writing-plans` and `coordinating-epics` would read, to run
     `design-review` when a plan or brief touches a UI path. That changes two
     other skills, which makes it a set of its own.
   - Rejected: a hook that fires on every issue view. It would be noise.

8. **Release 1 ships the three modes, with no knob and no vendored engine**
   (recommended).
   - **In release 1:**
     - `SKILL.md`, under the 6,000-token ratchet;
     - the three scripts: the `detect-stack.sh` copy, `detect-surface.sh`
       and `read-contract.sh`;
     - six references, each under 10,000 tokens;
     - `assets/ACCESSIBILITY.md.template`, holding the contract block;
     - the tests;
     - a README row.
     - No `docs/KNOBS.md` row, because no knob ships.
   - **Deferred to release 2:**
     - **A `guard` mode** that installs the tiers. For Jinja: the lxml render
       sweep, plus axe through axe-playwright-python or a vendored,
       SHA-pinned axe, with the tags set to `wcag2a, wcag2aa, wcag21a,
       wcag21aa, wcag22aa`. For Blade: `@axe-core/playwright` and
       stylelint-a11y. For both: djlint or html-validate.
     - The periodic knob (decision 6).
     - The design-review knob (decision 7).
     - A grep-shaped static scanner for templates and shell scripts.
   - **Cohort adoption issues** for the six UI repos are filed after the
     merge, on the operator's go.

## Steps (release 1, after the picks)

1. **Red tests first, in their own files:**
   - `test_ensuring_accessibility_surface.py`, over fixture repos: Jinja with
     HTMX; Blade; Click; bash scripts; FastAPI with no UI; mixed; and a
     failed probe;
   - `test_ensuring_accessibility_contract.py`: contract present, missing
     (exit 3) and malformed (exit 2);
   - the copy added to the byte-equal set in `test_content_invariants.py`.

   Run them and watch them fail.
2. **The scripts:**
   - `detect-surface.sh` and `read-contract.sh`, with `--help`,
     `set -euo pipefail`, TSV on stdout and clean under shellcheck;
   - copy in `detect-stack.sh`.

   The tests go green.
3. **The references and the template:**
   - `standards.md`, `baseline.md`, `tooling.md`, `manual-checks.md`,
     `stack-jinja.md`, `stack-blade.md` and `stack-cli.md`;
   - `assets/ACCESSIBILITY.md.template`.

   Each reference is linked from `SKILL.md` and under its budget.
4. **`SKILL.md`:**
   - the modes, the script resolution block, and an Iron Law: no audit
     without a contract, no issue and no amendment without a directive;
   - the findings format;
   - a self-budget line.

   `skills-ref validate` passes.
5. **The README row.**
6. **The gate.** `bash scripts/pre-ship.sh` passes. Then a CR round in CR
   5316–5365, with the fixes committed.
7. **The PR.** On the operator's go: push, open the PR, merge with the
   co-author trailer kept, and post the wrap-up on #790 and #516.

## Tradeoffs / alternatives

**Rejected:**
- **A variant per stack** (`ensuring-accessibility-php`…): #536 and #537
  folded that shape away.
- **A `.skills/` knob naming the doc's path:** a fixed path means `audit`
  always finds it, and the existing `STYLE.md` sections are linked, not moved.
- **Running axe or pa11y ad hoc in `audit`:** it needs a served app, often a
  DB, and an npm install at run time (decision 3).
- **Copying power-map's tiers into each repo now:** that's release 2's
  `guard` mode, once the contract format has been used for real.

## Open questions / risks

- **`audit`'s review step is judgment.** Its findings will vary by model. The
  contract's rule list and the stack checklist bound what it checks.
- **The shell surface will fire on most repos**, because nearly all have
  `scripts/*.sh`. That is intended (settled 2026-12-21). A repo scopes paths
  out with `exclude:` and back in with `include:`.
