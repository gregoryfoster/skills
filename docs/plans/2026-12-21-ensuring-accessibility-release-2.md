---
title: ensuring-accessibility release 2 — guard mode, and design-review without a knob (#790)
date: 2026-12-21
status: accepted
---

# `ensuring-accessibility` release 2: a `guard` mode that installs the tiers

Issue [#790](https://github.com/gregoryfoster/skills/issues/790), #516 Rank C4.
Release 1 shipped as PR #828 = `742817fd`. Its plan,
[2026-12-19-ensuring-accessibility.md](2026-12-19-ensuring-accessibility.md),
deferred four items to here:
- a `guard` mode;
- the periodic knob (decision 6);
- the design-review knob (decision 7);
- a grep-shaped static scanner.

Base `origin/main` = `742817fd`. Topic `orchestrate/wave8-a11y-r2`. CR 5333–5365
(the rest of C4's block).

## Problem

Release 1 *names* missing guards. `style` writes the contract, and `audit` runs
only what the contract lists. Of the six repos with a UI, only power-map has
automated tiers, and they were built by hand over months:

| Tier | What it does | Size |
|---|---|---|
| Static lint | Regex over the templates | 260 lines |
| Render | lxml over every admin route, through the app on a seeded Postgres | 155 + 137 lines |
| axe full-page | A vendored, SHA-pinned axe 4.10.2 | 126 + 80 lines |
| axe interaction | Six scripted states | 156 lines |
| Gate wrapper | Runs the two slow tiers only when a change touches a path in `scripts/pre-ship-a11y-paths` | 346 lines |

The other repos:
- **cannabis.observer-wordpress:** no axe at all. A Playwright contrast probe
  and a token contrast test in Pest. Its rendered tiers run only locally,
  against the Lima VM; neither CI nor pre-ship runs them.
- **archiver, observo, wslcb-licensing-tracker, address-validator:** no a11y
  tier. Only incidental `aria-*` asserts.

So the finding release 1's `style` will raise most often is "no guard holds
this rule". Without a mode that installs one, each repo rebuilds power-map's
tiers alone.

## Research (2026-12-21, sources in the comment on #790)

**Versions:**
- axe-core 4.14.1 (2026-11-16) is still the latest.
- `@axe-core/playwright` 4.14.1 needs Node ≥ 22.12.
- axe-playwright-python 0.1.10 (2026-11-30) bundles a byte-identical axe
  4.14.1.
- playwright 1.66.1 (npm and PyPI).
- pa11y 10 pins axe `~4.13`.
- html-validate is **11.30.0** (2026-12-20). `tooling.md` says 11.29.0.
- djlint 1.54.9.
- @double-great/stylelint-a11y 3.8.4.
- Lighthouse 13.9.1.

**axe and the WCAG 2.2 tags:**
- **`target-size` is still `enabled:false`.** A tag `runOnly` turns on any rule
  that carries a listed tag, so `wcag258` or `EN-301-549v4` would also run it,
  not `wcag22aa` alone. There is no `wcag22a` tag.
- **A tag `runOnly` drops the best-practice rules** unless `best-practice` is
  listed. power-map runs axe untagged, so it gets best-practice but never
  `target-size`.
- **4.13 and 4.14 changed results:**
  - ElementInternals support;
  - `label-content-name-mismatch` on by default;
  - `color-contrast` stacking.

  A pin bump is a baseline re-check, not a free upgrade.

**axe-playwright-python 0.1.10:**
- It injects with one `page.evaluate`, so it skips iframes.
- It builds the JS `context` with Python `repr()`, so `True` or `None` makes
  invalid JS.
- It has a single maintainer.
- No better-maintained Python binding exists. `axe-core-python` stopped in 2022.

**Static template linters:**
- **djlint 1.54.9:**
  - It covers more a11y than `tooling.md` credits: H005, H013, H016, H042,
    H045–H049, H051–H055 and H057.
  - It lints Jinja but **not Blade**.
- **curlylint** is dormant: its last release was in 2022.
- **`html-validate-blade` 0.1.1** (2026-11-18) exists, but is 5 weeks old with
  a single maintainer. html-validate's core can't parse template source.

**CLI:**
- Click 8.5.1 does **not** read `NO_COLOR`. `should_strip_ansi` checks isatty
  only. Rich does read it.
- No maintained CLI-a11y test tool exists, so a guard asserts the behaviour
  directly.

**Cohort code (read-only).** Parts of power-map's tiers are generic:
- `axe.py`: the SHA check, the `axe.run` call and the violation formatter.
- `a11y.py`: accessible names resolved through real ancestry, and dangling
  `for`, `aria-labelledby` and `aria-describedby` references on full
  documents.
- The wrapper's skeleton: the paths list, the changed-path set, the forced run,
  and verdict classification. A vacuous pass is a failure; a setup error with no
  failed test is infrastructure.

The repo-specific parts stay in the repo: the routes, the seed, the live server
and the six interaction states.

## Approach

Add a fourth mode, **`guard`**. It installs the tiers that a repo's contract
says are missing, as a reviewable diff. It never runs them, and never pushes.

The pieces that are the same in every repo are **copied unedited**, from
`assets/guard/`, the way `pruning-dead-code` copies `test_vulture_whitelist.py`.
The pieces that are the repo's own are **drafted once** into a fixtures file the
repo then owns:
- the URLs to sweep;
- the client or live server;
- the floors.

Each install appends `guard:` rows to the contract, so `audit` runs them from
then on. Design-review needs no knob, because the contract is the opt-in.

## Decisions

**Settled 2026-12-21: all eleven as recommended** ("proceed on all eleven as
recommended; build release 2"). Two details changed in the build:
- decisions 2 and 3 are one module, `a11y_html.py`, with a template entry and
  a document entry, rather than two files;
- the copied tests read their paths and tags from the drafted conftest, not
  from the contract, which would mean copying `detect-surface.sh`'s scoping
  too. `guard` drafts the conftest from the contract.

1. **Guard's shape: copy what is generic, draft what is the repo's, record it
   in the contract** (recommended).
   - **Copied, unedited** into `tests/a11y/` (Python) or the directory named by
     the Playwright config's `testDir` (npm). Each file carries a header line,
     `ensuring-accessibility guard asset <name> v<N>`.
   - **Drafted once:** `tests/a11y/conftest.py`, holding `a11y_urls`, the
     client or live-server fixture and the floors. The guard fills it from the
     routes it can see, and the repo edits it.
   - **Recorded:** one `guard: tier | runs-at | command` row per installed tier.
   - Dev dependencies are added through the repo's own tool (`uv add --group`,
     `npm i -D`), at pinned versions.
   - **Rejected:** a generator that renders a test per repo. Copies that
     diverge can't be checked against the skill (decision 9).

2. **Static tier: one stdlib scanner, copied and also run by `audit`**
   (recommended). This is release 1's "grep-shaped static scanner".
   - **`a11y_static.py`:** `html.parser` over raw template source, which
     tolerates `{{ }}`, `{% %}` and `@directives` as text. It checks the cohort
     rules djlint lacks:
     - a control needs an accessible name (`aria-label`, `aria-labelledby`,
       `<label for>`, or a wrapping label);
     - an icon-only button or link needs a name;
     - a `placeholder` is not a label;
     - `title=` is not a name.

     It works on Jinja, Blade and HTML alike.
   - **`test_a11y_static.py`:** the copied test. It reads the contract's
     surface scope and fails with `path:line` per offence. `runs-at commit`.
   - **`audit` runs the skill's own copy** with `python3` over the surface, in
     any repo, Blade included, so a PHP repo gets the scan without pytest.
   - **djlint** is offered beside it for Jinja repos, at 1.54.9 with the a11y
     codes above, as a second `lint` row. It is not copied.
   - **Alternatives:**
     - (b) djlint only. It has no Blade support and no control-name rule.
     - (c) `html-validate-blade`. It is too young to pin a gate on.

3. **Render tier: a stdlib port of power-map's checker, not lxml**
   (recommended).
   - **`a11y_html.py`:** power-map's `a11y.py` checks, on `html.parser` with a
     small tree:
     - accessible names through ancestry;
     - dangling id references on full documents only, so HTMX fragments are
       exempt;
     - a control count.
   - **`test_a11y_render.py`:** GETs each URL in `a11y_urls` through the
     repo's client. It requires a 200 with no redirect, and fails below the
     control floor, which is power-map's vacuous-pass guard. `runs-at ship` when
     it needs a DB, otherwise `commit`.
   - **Why stdlib:** no new dependency in the repo. This repo's test
     environment has neither lxml nor Playwright, so an lxml asset could not be
     tested here.
   - **Alternative:** copy power-map's lxml version, adding lxml to both test
     environments.

4. **Browser tier for Python: a vendored, SHA-pinned axe 4.14.1 with our own
   helper** (recommended).
   - **`fetch-axe.sh <version> <dest>`:**
     1. Downloads the npm tarball.
     2. Checks it against the registry's `dist.integrity`, a sha512.
     3. Extracts `axe.min.js`.
     4. Checks that file against the sha256 the skill pins for the version,
        and refuses on any mismatch.

     It runs only in `guard`, once, with the network. Nothing is fetched at test
     time.
   - **`axe_check.py`:** power-map's `axe.py`, generalised:
     - it verifies the SHA at import;
     - its `runOnly` tags come from the contract's target. 2.2 AA gives
       `wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa`, plus `best-practice`,
       which keeps what power-map's untagged run catches;
     - it walks frames;
     - it formats violations as power-map does.
   - **`test_a11y_axe.py`:** sweeps `a11y_urls` on the repo's `live_server`
     fixture. It skips with a reason when Playwright is absent, and `audit`
     already counts a skip as not run. `runs-at ship`.
   - **The repo adds Playwright 1.66.1** in a dependency group.
   - **Alternative:** depend on axe-playwright-python 0.1.10. It is simpler,
     but has the frames and `repr()` gaps, a single maintainer, and an axe
     version that moves with the package.

5. **Blade: an `@axe-core/playwright` spec template; the contrast probe stays
   wordpress's** (recommended).
   - **`a11y-axe.spec.js`:** a copied spec using `@axe-core/playwright` 4.14.1
     with the same tags. It reads its screens from a JSON file the repo fills.
   - **Its guard row is `runs-at manual`** wherever CI serves no site, which is
     wordpress today, and `audit` lists it as owed.
   - wordpress's contrast probe is cited in `stack-blade.md` as the pattern, not
     copied. Its compositing is tied to that theme's scopes.
   - **Alternative:** no Blade guard in release 2. wordpress already has Pest
     scans and a contrast probe.

6. **CLI tier: a copied pytest that checks each command's colour handling**
   (recommended).
   - **`test_a11y_cli.py`:** for each `[project.scripts]` entry, and each shell
     command in the contract's scope that answers `--help`, it runs `--help`
     twice:
     - piped, then asserts no `\x1b[` and no `\r`;
     - under a pty (stdlib `pty`, POSIX) with `NO_COLOR=1`, then asserts no
       `\x1b[`.
   - Click repos will fail the pty case until they pass `color=False` under
     `NO_COLOR`, which is the finding `stack-cli.md` already gives. `runs-at
     commit`.
   - **Alternative:** the piped case only. Click already passes it, so it would
     hold nothing new.

7. **Gate wiring: a copied `a11y-gate.sh` that runs the contract's `ship`
   guards when a change touches a `trigger:` path** (recommended).
   - **A new contract key, `trigger: <path>`.** The grammar is the same as
     `include`. An entry ending in `/` is a directory prefix.
   - **What the script ports** from power-map's wrapper:
     - the changed-path set: merge-base to `HEAD`, plus the working tree, plus
       untracked files;
     - `PRE_SHIP_A11Y=on` to force a run;
     - running anyway when the change can't be measured;
     - per-tier verdicts. A vacuous pass is a failure. Setup errors without a
       failed test are infrastructure, exit 2.
   - **A repo's `scripts/pre-ship.sh` wrapper** calls it before the vendored
     gate.
   - **`read-contract.sh`** learns `trigger`, and `guard` copies it beside the
     gate script. A byte-equal check in this repo holds that copy.
   - **Alternative:** power-map's separate paths file. The contract already
     holds the scope, and a second list drifts.

8. **Design-review: no knob. The contract is the opt-in** (recommended).
   - **The change:** one sentence each, in `writing-plans` Phase 2 and in
     `coordinating-epics`' hand-off brief. When the repo has
     `docs/ACCESSIBILITY.md` with an `a11y:contract` block and the work changes
     what a person reads (a template, a page, CLI output), run
     `ensuring-accessibility` in `design-review` mode and fold its done-when
     lines in.
   - **No script and no new `.skills/` file**, so `docs/KNOBS.md` gets no row.
   - **Budgets:** both skills stay well under 6,000 (2,872 and 4,891 tokens
     today).
   - **Alternative:** release 1's deferred `.skills/accessibility-design-review`
     knob (`off|ui-paths`). It is a second opt-in beside the contract, and a
     second list of UI paths.

9. **Keeping copies current: `audit` compares them** (recommended).
   - Every copied asset carries its header version. `audit` reports any copy
     whose version is older than the skill's, or whose body differs at the same
     version, as a 🟡 finding that proposes re-running `guard`.
   - **Alternative:** nothing. The copies rot silently, which is what the
     vendored axe 4.10.2 has done in power-map.

10. **Periodic scans: still deferred** (recommended).
    - The evidence hasn't changed. power-map's weekly run (#369 to #740) was
      green throughout.
    - The one repo whose rendered tiers no gate runs, wordpress, has no
      CI-served site, so a schedule couldn't run them either.
    - **Alternative:** the `.skills/accessibility-audit` knob (`off|weekly|monthly`)
      from release 1's decision 6(b).

11. **One PR, built in this order, with the corrections folded in**
    (recommended):
    1. Red tests.
    2. The `trigger:` key.
    3. The static scanner.
    4. The render checker.
    5. `fetch-axe.sh` and `axe_check.py`.
    6. The CLI test.
    7. `a11y-gate.sh`.
    8. The Blade spec.
    9. Guard mode in `SKILL.md`, and `references/guard.md`.
    10. The two design-review sentences.
    11. The README row update.

    **Alternative:** split the design-review sentences into a second PR.

## Steps

1. **Red tests first, in their own files:**
   - `test_ensuring_accessibility_guard_static.py` and `…_guard_render.py`:
     fixture templates and HTML, positive and negative per rule.
   - `…_guard_axe.py`: `fetch-axe.sh` against a local fixture tarball through
     a registry URL override, covering integrity and sha256 mismatches. Also
     `axe_check.py` with a fake page object, so no browser is needed.
   - `…_guard_cli.py`: fixture commands with and without colour handling.
   - `…_guard_gate.sh` behaviour: fixture repos with a contract, covering
     trigger hit, miss, forced and vacuous runs, and setup-error
     classification.
   - The contract tests extended for `trigger`.
   - The copy invariants: `read-contract.sh` and asset header versions.
2. **The scripts and assets**, until the tests are green. shellcheck clean,
   `--help`, TSV on stdout.
3. **`SKILL.md`:** the `guard` mode procedure, the Iron Law extended (no
   install without a contract and a directive), and the budget held. The detail
   goes in **`references/guard.md`**.
4. **The release 1 corrections** in `tooling.md`, `stack-jinja.md` and
   `stack-cli.md`.
5. **The two design-review sentences** and their anchors.
6. **The gate.** `bash scripts/pre-ship.sh`, then a CR round in 5333–5365.
7. **The PR**, on the operator's go: push, open it, merge keeping the trailer,
   and post wrap-ups on #790 and #516.

## Tradeoffs and risks

- **The stdlib parser is not a browser parser.** Template syntax inside a tag
  (`<input {{ attrs }}>`) hides attributes from it, and real ancestry stops at
  an `{% include %}`. Both are false-negative risks, not false positives. The
  scanner skips a tag whose attribute list holds template syntax, and says so.
- **The copied conftest is a draft.** The URLs and fixtures are the repo's
  knowledge, and the guard can only propose them. The floors (power-map's
  ≥ 250 controls and ≥ 20 pages) keep an empty sweep from passing.
- **`fetch-axe.sh` needs the network once.** Two checks bound what it writes:
  the registry integrity and the skill's own sha256.
- **Bumping axe moves baselines** (4.13 and 4.14). A pin bump is a skill
  release with its sha256, and `audit` names the stale copy.
- **No cohort repo is touched.** Adoption issues come after the merge, on the
  operator's go.
