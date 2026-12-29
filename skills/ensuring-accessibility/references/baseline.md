# The cohort baseline: rules learned in the cohort's own repos

Read by `style`, as the gap report's second yardstick after the target, and
by `audit` and `design-review` when the repo's doc is silent on a point.
These rules come from power-map's `docs/ACCESSIBILITY.md` and from
cannabis.observer-wordpress's `docs/STYLE.md` § 5. Each one is there because
a real defect taught it. The repo's issue is named where there is one.

Each rule names the criterion it serves and the cheapest guard that holds it.
The tiers are [tooling.md](tooling.md)'s: lint, render, browser, interaction,
announce, contrast. It is the cheapest guard that *can* hold the rule, not a promise
that one is installed: [guard.md](guard.md) says what `guard`'s copies check.
A rule with no guard is a rule an unrelated commit can undo.

## Every surface that renders HTML

### Names

| Rule | Criterion | Cheapest guard |
|---|---|---|
| **Every form control has a programmatic name**: a `<label for>`, a wrapping `<label>`, `aria-label` or `aria-labelledby`. A `placeholder` is not a label, and `<select>` can't have one | 1.3.1, 4.1.2 | render (resolve label ancestry and `id` references in the rendered DOM), then browser (`label`, `select-name`) |
| **Repeated controls are disambiguated.** Row actions such as "Edit" and "Delete" repeated down a table carry `aria-label="Edit <the row's name>"`, keeping the visible word in the name. One editable row at a time (Save/Cancel) doesn't need it | 2.4.6, 2.5.3 | lint over the row partials |
| **No `title` attribute carries information.** Its tooltip is invisible to keyboard and touch users and read inconsistently. Use visible text, a visually hidden span, or `aria-label`. (`data-title` is fine.) | 1.3.1, 4.1.2 | lint: no `title=` in templates |
| **Icon-only buttons and links carry `aria-label`.** Decorative icons and emoji get `aria-hidden="true"`, including any written by script (wordpress #1454) | 1.1.1, 4.1.2 | lint, then browser (`button-name`, `link-name`) |
| **Every `aria-labelledby`, `aria-describedby` and `<label for>` resolves to an `id` on the page.** An HTMX fragment may point at its parent page, so check full documents only | 1.3.1 | render |
| **Hints and errors are tied to their field** with `aria-describedby`; an invalid field has `aria-invalid="true"`. An optional field says so to assistive tech as well as in the placeholder | 1.3.1, 3.3.1 | lint, then manual |

### State, colour and contrast

| Rule | Criterion | Cheapest guard |
|---|---|---|
| **State is shown in text, never by colour or icon alone.** A badge carries its word ("Archived"); row styling only repeats it. An icon-only marker has an accessible name | 1.4.1 | lint for badges with no text, then manual |
| **Design tokens hold contrast as an invariant** (settled 2026-12-21). When a repo defines colour tokens (CSS custom properties, a Tailwind theme, a palette file), a unit test computes WCAG 2 contrast for every foreground/background pair the design uses, in every theme (light, dark, OS dark): ≥ 4.5:1 for text, ≥ 3:1 for large text and UI components. A palette that tells categories apart by colour also checks the pairs differ, for example CIEDE2000 ≥ 12 (wordpress `ColorMath.php`) | 1.4.3, 1.4.11 | contrast, as a unit test over the token source, so a palette change fails before any page renders |
| **Rendered contrast is checked too**, because tokens don't see opacity, layering or pseudo-elements. wordpress composites each visible text's background as painted, in every theme (`tests/visual/contrast.spec.js`); axe's `color-contrast` covers single-colour backgrounds | 1.4.3 | browser |
| **Muted text has a floor.** One token is the lightest allowed, and nothing goes lighter | 1.4.3 | contrast |

**What a contrast pass looks at.** Body text is the part that usually passes.
address-validator's first pass missed several of the rest, and found them at
`guard` or in code review. In every theme, measure each of these:
- placeholder text, muted text, and text on a badge or a coloured row (4.5:1);
- the border that shows where a field is, when nothing else does (3:1);
- the checked, selected and current states: the ring, fill or underline that
  marks them, against what is next to it (3:1);
- the focus ring, against what it is drawn on (3:1);
- chart lines, sparklines and meter bars that carry a value (3:1).

### Focus and keyboard

| Rule | Criterion | Cheapest guard |
|---|---|---|
| **Focus is always visible**: `:focus-visible` with a solid outline and offset. `outline: none` only alongside its replacement | 2.4.7 | stylelint `no-outline-none`, then manual |
| **Focus is never hidden under sticky chrome**: one `scroll-padding-top` on `html`, covering every sticky bar, and no per-anchor `scroll-margin-top` on top of it (wordpress #1543) | 2.4.11 | a test pinning the rule, then a manual tab-through |
| **A skip link** is the first focusable element and targets the main landmark | 2.4.1 | lint (the base template's first link targets `#main-content`), then interaction (the first Tab lands on it). axe's `bypass` passes on any heading or landmark, so it can't hold this rule |
| **Modals trap focus and give it back.** On open, focus moves into the modal. Tab and Shift-Tab cycle inside it, Escape closes it, and on close focus returns to the element that opened it. The modal has a name | 2.1.2, 2.4.3, 4.1.2 | interaction: axe on the open state, plus a keyboard test |
| **A closed surface takes no Tab.** A collapsed or off-canvas panel is `inert` (with no `aria-hidden` beside it), or `[hidden]` when nothing animates. Script lifts `inert` before moving focus in (wordpress #1587) | 2.4.3 | interaction |
| **Targets are at least 44×44 CSS px** (the cohort's own rule; WCAG 2.2's minimum is 24×24) | 2.5.8 | interaction: measure each control's bounding box. axe's `target-size` (tagged `wcag22aa`) holds only the 24 px minimum |

### Motion, structure and language

| Rule | Criterion | Cheapest guard |
|---|---|---|
| **Reduced motion is honoured.** Every animation and any transition over 100 ms collapses under `prefers-reduced-motion: reduce` | 2.3.3 (AAA), 2.2.2 | stylelint `media-prefers-reduced-motion` |
| **One `h1`, and an outline with no skipped levels.** A visually hidden `h1` is fine | 1.3.1, 2.4.6 | browser (`heading-order` is a best practice) |
| **`<html lang>` is set** in the base template | 3.1.1 | lint |
| **Tables use `<th scope>`**, a table with one header row included. That is stricter than WCAG, which lets a table whose headers are its first row or column go without ([H63](https://www.w3.org/WAI/WCAG22/Techniques/html/H63)): there, report the finding as "baseline", not 1.3.1. A sortable header's label is a `<button>` inside the `<th>`, with `aria-sort` on the active column only and never `aria-sort="none"` (power-map #895) | 1.3.1, 4.1.2 | lint (`th-scope`) for the scope; manual for the sort |
| **No reflow break down to 320 CSS px**: no horizontal scroll at any width. wordpress pins its own floor, at 360 px, with a test (#1322). Visually hidden text can cause it: `sr-only` is `position: absolute`, so a scrolling table wrapper clips it only if the wrapper is positioned (`relative`). Without that, the text of a far column widens the page | 1.4.10 | interaction: every page at a 320 px viewport, then manual zoom |

### Content swapped in without a page load

These apply to HTMX, fetch-and-replace, and any JS that rewrites the DOM.
[stack-jinja.md](stack-jinja.md) has the HTMX detail.

| Rule | Criterion | Cheapest guard |
|---|---|---|
| **A list region is not a live region.** A swapped table would be read whole. Keep one `role="status"` line outside the swapped region, and rewrite its text ("Showing 26–50 of 120.") on each swap (power-map #971) | 4.1.3 | announce, interaction: a swap announces one sentence |
| **A live region exists before its text changes.** Update the text of a stable node; don't insert a new region. A message served with the page is no change either: empty it on load and put it back 200 ms later. Orca with Firefox read it after 100 ms or more, and never at 0 ([#888](https://github.com/gregoryfoster/skills/issues/888#issuecomment-8125610240)) | 4.1.3 | announce, interaction; manual for a served message |
| **Prefer the `role="status"` line already on the page for a failure too.** A `role="alert"` conforms, so report one as "baseline", not 4.1.3. But Orca 51.2 with Firefox 162 never spoke a `role="alert"`, filled later or inserted. Adding `aria-live="assertive"` got a filled one read, but VoiceOver on iOS then says it twice ([MDN](https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Guides/Live_regions)) | 4.1.3 | manual: the guards accept an alert |
| **When a change also moves focus, move focus first and write the line a moment later.** Orca read both at 300 ms, the one gap tried, on a page whose pressed button stays. In the same moment, or with the line first, the line was lost | 4.1.3 | manual: the guards see the text, not the timing |
| **When the change removes the focused element, focus waits too:** move it 300 ms after the change, and write the line 300 ms after that. The usual case is a pager, whose pressed link is inside the region that is swapped and then takes focus. Orca read the region's name and the line 228 times of 228 that way, 74 of 90 with only the line delayed, and 0 of 213 with focus moved at the swap or just before it ([#927](https://github.com/gregoryfoster/skills/issues/927)). Until then focus is on `<body>`, where Tab starts from the top of the page, so any key press ends the wait by moving focus at once. A new request cancels both waits, and focus stays with someone who has already moved it. Heard on one page with one gap, in Orca 51.2 with Firefox 162.0.1; the key press was tested in Chromium. NVDA, JAWS and VoiceOver weren't tried | 2.4.3, 4.1.3 | manual: the guards see where focus ends, not when it moved |
| **The swap target is `aria-busy="true"` while a request is in flight**, set and cleared once, globally | 4.1.3 | lint on the base template |
| **Never swap the element that has focus**, or put focus back deliberately after the swap | 2.4.3 | announce, interaction |

## Every surface: the guard discipline

These lessons are about the tests themselves (power-map #450, #744, #436):

- **A guard never passes vacuously.**
  - Count what it checked, and fail below a floor.
  - A browser tier with no browser exits non-zero; it doesn't skip to green.
- **Infrastructure is not a finding.** An unreachable database or a crashed
  renderer is reported as infrastructure, never filed as an a11y regression.
- **Routes are enumerated from the app,** not hand-picked. A new route is
  swept automatically, and one the sweep can't fill fails. Check that the
  enumeration sees every router: on FastAPI 0.137 or later a walk of
  `app.routes` doesn't ([stack-jinja.md](stack-jinja.md)).
- **The engine is pinned and verified:** one version, one place, with its
  hash checked where it's vendored.
- **Guards run at the gate,** keyed on a paths list, not on a timer (#740).
- **Each rule names its guard,** in the doc.

## Manual, on the kinds of change that need it

A screen-reader pass before merging any change that adds or restructures:
- forms;
- tables and rows;
- modals;
- badges;
- live regions.

A change to copy or style alone doesn't need one. The checklist is in
[manual-checks.md](manual-checks.md).
