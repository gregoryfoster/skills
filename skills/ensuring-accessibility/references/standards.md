# The standard: WCAG 2.2 AA, and the legal floor under it

Read by every mode. Sources were read on 2026-12-18.

## The target

Every contract states one target. The skill recommends **WCAG 2.2 AA**:
- it is the current W3C Recommendation (5 Oct 2023; dated version 12 Dec
  2024, [TR/WCAG22](https://www.w3.org/TR/WCAG22/));
- it is ISO/IEC 40500:2025
  ([W3C](https://www.w3.org/WAI/news/2025-10-21/wcag22-iso));
- WordPress core requires it
  ([handbook](https://developer.wordpress.org/coding-standards/wordpress-coding-standards/accessibility/));
- EN 301 549 v4.1.1 (Sep 2026) builds on it.

Meeting 2.2 AA meets 2.1 AA, apart from 4.1.1 Parsing, which 2.2 removed.
WCAG 3.0 is a Working Draft and won't replace 2.x for years
([W3C](https://www.w3.org/WAI/WCAG3)). It is never a target.

## The legal floor

The laws still cite earlier versions:

| Driver | Cites | Applies from |
|---|---|---|
| US ADA Title II (state and local government) | WCAG 2.1 AA | 26 Apr 2027 (50,000 or more people), 26 Apr 2028 (smaller), as moved by the interim final rule of 20 Apr 2026 ([Federal Register](https://www.federalregister.gov/documents/2026/04/20/2026-07663/extension-of-compliance-dates-for-nondiscrimination-on-the-basis-of-disability-accessibility-of-web)) |
| Section 508 (US federal) | WCAG 2.0 A and AA | in force since 2018 ([section508.gov](https://www.section508.gov/develop/applicability-conformance/)) |
| European Accessibility Act | EN 301 549 v3.2.1, built on WCAG 2.1 | 28 June 2025. v4.1.1, built on 2.2 AA, isn't cited in the Official Journal yet |

So a repo meeting 2.2 AA meets each of these. The one exception: a project
held to Section 508 or to 2.0 still reports 4.1.1. Name that in the contract's
prose when it applies.

## Moving a repo from 2.1 AA to 2.2 AA

`style` raises each criterion below as a finding of its own, so each one can
be stet-ed:

| Criterion | Level | What the repo has to show | Automatable |
|---|---|---|---|
| 2.4.11 Focus Not Obscured (Minimum) | AA | sticky headers, footers and banners never cover the focused element; one `scroll-padding-top` rule is the usual fix | no; tab through it (W3C failure F110) |
| 2.5.7 Dragging Movements | AA | every drag has a single-pointer alternative (buttons, a menu) | no |
| 2.5.8 Target Size (Minimum) | AA | targets are at least 24×24 CSS px, or spaced so a 24 px circle doesn't overlap another. The cohort's own rule is 44×44 | axe `target-size`, **only with the `wcag22aa` tag** |
| 3.2.6 Consistent Help | A | help links and contact details sit in the same relative place on each page | no |
| 3.3.7 Redundant Entry | A | nothing the user already entered in a process is asked for again, unless it's re-entered for security | no |
| 3.3.8 Accessible Authentication (Minimum) | AA | login needs no cognitive test: paste and password managers work, and there's no puzzle CAPTCHA without an alternative | no |

## The A and AA criteria, and what a tool can see

Automatable: **yes** means an axe rule covers it; **partly** means a rule
covers part of it and the rest is manual; **no** means manual only. A "yes"
still leaves cases the rule can't see. The rule IDs are axe-core 4.14's.

| Criterion | Level | Automatable |
|---|---|---|
| 1.1.1 Non-text Content | A | partly: `image-alt` and others see that a name is missing, not whether it's right |
| 1.2.1–1.2.3 Prerecorded audio and video | A | partly: `video-caption`; the quality is manual |
| 1.2.4 Captions (Live), 1.2.5 Audio Description | AA | no |
| 1.3.1 Info and Relationships | A | partly: `label`, `list`, table rules |
| 1.3.2 Meaningful Sequence, 1.3.3 Sensory Characteristics | A | no |
| 1.3.4 Orientation | AA | partly: `css-orientation-lock` is experimental |
| 1.3.5 Identify Input Purpose | AA | partly: `autocomplete-valid` |
| 1.4.1 Use of Color | A | partly: `link-in-text-block` |
| 1.4.2 Audio Control | A | partly: `no-autoplay-audio` |
| 1.4.3 Contrast (Minimum) | AA | yes: `color-contrast`; gradients, images and pseudo-elements need review |
| 1.4.4 Resize Text | AA | partly: `meta-viewport` |
| 1.4.5 Images of Text | AA | no |
| 1.4.10 Reflow | AA | no rule; the interaction guard lays each page out at 320 CSS px (400% zoom) |
| 1.4.11 Non-text Contrast | AA | no rule; a token test can hold it (see [baseline.md](baseline.md)) |
| 1.4.12 Text Spacing | AA | partly: `avoid-inline-spacing` |
| 1.4.13 Content on Hover or Focus | AA | no |
| 2.1.1 Keyboard | A | partly: `scrollable-region-focusable` |
| 2.1.2 No Keyboard Trap, 2.1.4 Character Key Shortcuts | A | no |
| 2.2.1 Timing Adjustable | A | partly: `meta-refresh` |
| 2.2.2 Pause, Stop, Hide | A | partly: `blink`, `marquee` |
| 2.3.1 Three Flashes | A | no |
| 2.4.1 Bypass Blocks | A | partly: `bypass` |
| 2.4.2 Page Titled | A | yes: `document-title` |
| 2.4.3 Focus Order | A | no |
| 2.4.4 Link Purpose (In Context) | A | partly: `link-name` sees an empty link, not a vague one |
| 2.4.5 Multiple Ways, 2.4.6 Headings and Labels | AA | no |
| 2.4.7 Focus Visible | AA | no rule; stylelint's `no-outline-none` catches the usual cause |
| 2.4.11 Focus Not Obscured (Minimum) | AA | no rule; the interaction guard tabs through |
| 2.5.1 Pointer Gestures, 2.5.2 Pointer Cancellation | A | no |
| 2.5.3 Label in Name | A | partly: `label-content-name-mismatch` |
| 2.5.4 Motion Actuation | A | no |
| 2.5.7 Dragging Movements | AA | no |
| 2.5.8 Target Size (Minimum) | AA | yes, once tagged `wcag22aa` |
| 3.1.1 Language of Page | A | yes: `html-has-lang`, `html-lang-valid` |
| 3.1.2 Language of Parts | AA | partly: `valid-lang` |
| 3.2.1 On Focus, 3.2.2 On Input | A | no |
| 3.2.3 Consistent Navigation, 3.2.4 Consistent Identification | AA | no |
| 3.2.6 Consistent Help | A | no |
| 3.3.1 Error Identification, 3.3.2 Labels or Instructions | A | partly: `label`, `select-name` |
| 3.3.3 Error Suggestion, 3.3.4 Error Prevention | AA | no |
| 3.3.7 Redundant Entry | A | no |
| 3.3.8 Accessible Authentication (Minimum) | AA | no |
| 4.1.2 Name, Role, Value | A | yes, mostly: `button-name`, the `aria-*` rules, `nested-interactive` |
| 4.1.3 Status Messages | AA | no rule; the interaction guard, or the announce guard where no browser can run, holds the text a live region is given. How it's spoken is manual |

Some axe rules are **best practices, not WCAG**: `region`,
`landmark-one-main`, `heading-order`, `empty-heading`, `aria-allowed-role`. A
finding from one of these cites the rule, not a criterion.

## ARIA

- **ARIA in HTML**, a W3C Recommendation since 7 Apr 2026, is the normative
  list of which `role` and `aria-*` each element may carry. Cite it when a
  finding says an attribute is not allowed there.
- **The APG's first rule:** "No ARIA is better than bad ARIA"
  ([APG](https://www.w3.org/WAI/ARIA/apg/practices/read-me-first/)). A role
  is a promise: `role="button"` on a `div` means implementing Enter, Space and
  focus yourself. Prefer the native element.
- **What the data shows.** In the WebAIM Million 2026, pages with ARIA
  averaged 59.1 errors, against 42 without it
  ([WebAIM](https://webaim.org/projects/million/)). That's correlation, not
  proof of cause, but it is a reason to read every `role=` in a diff.

## Text-based interfaces

WCAG applies to software through WCAG2ICT. For a CLI, the criteria that bite
are:
- 1.4.1, colour alone;
- 1.3.1, structure the output can carry;
- 2.2.2, moving content (spinners);
- 3.3.1 and 3.3.3, error messages.

[stack-cli.md](stack-cli.md) turns these into rules.
