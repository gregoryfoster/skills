# Stack: WordPress with Blade (Bedrock, Sage 11)

Loaded when `detect-surface.sh` prints `surface blade`. This is
cannabis.observer-wordpress's stack: Bedrock, a Sage 11 theme rendering
Blade through Acorn, and Vite with Tailwind. Its own `docs/STYLE.md` § 5 is
the most complete practice in the cohort, and much of
[baseline.md](baseline.md) comes from it. This file adds what is specific to
WordPress and Blade, and how to guard it.

## What WordPress itself asks

- **Core's standard.** WordPress core, wordpress.org and official plugins
  must meet **WCAG 2.2 AA**
  ([handbook, 2026-10-14](https://developer.wordpress.org/coding-standards/wordpress-coding-standards/accessibility/)).
- **The `accessibility-ready` theme tag** was rewritten in May 2026 to 18
  requirements
  ([list](https://make.wordpress.org/themes/handbook/review/accessibility/required/)).
  - **The five new ones:** reflow, resize and text spacing; no unexpected
    change of context; accessible hover and focus content; an accessibility
    statement; and no requiring inaccessible plugins.
  - **How it's tested:** by hand. Use the list as the manual checklist for a
    theme, even one that never claims the tag. It cites no WCAG version, so it
    doesn't replace the contract's target.
- **Linting.** No PHPCS accessibility sniff exists. `@wordpress/eslint-plugin`
  (30.0.1) bundles jsx-a11y, which reaches block and editor JSX only, never
  Blade.

## Templates

| Rule | Criterion |
|---|---|
| **The page shell comes from WordPress**: `<html {!! get_language_attributes() !!}>` for `lang`, `wp_body_open()` right after `<body>`, then the skip link | 3.1.1, 2.4.1 |
| **`screen-reader-text` (or Tailwind's `sr-only`) is the one visually hidden class.** Core and plugins emit `screen-reader-text`, so the theme must style it, and make it visible on focus for skip links | 1.3.1, 2.4.1 |
| **One Blade component renders a field** (`<x-form.field>`): label, control, hint and error, wired with `for`/`id`, `aria-describedby` and `aria-invalid` | 1.3.1, 3.3.1 |
| **`{{ }}` escapes, `{!! !!}` doesn't.** Raw output inside an attribute is a finding unless it calls a WordPress function made for that attribute (`get_language_attributes()`) | 4.1.2 |
| **Repeated "Read more" links say what they lead to**: `Read more<span class="screen-reader-text"> about {{ $title }}</span>`, from the `excerpt_more` filter or the component | 2.4.4 |
| **Images keep their alt from the Media Library.** `the_post_thumbnail()` and `wp_get_attachment_image()` print the attachment's alt; a decorative one is `alt=""`, never no `alt`. A template that prints a thumbnail URL into its own `<img>` must print the alt itself | 1.1.1 |
| **Navigation keeps `aria-current`.** Core marks the current menu item's link; a custom walker must keep that, and a hand-built nav must add it | 1.3.1, 4.1.2 |
| **Icon fonts are hidden**: a Font Awesome `<i>` carries `aria-hidden="true"`, including any written by script. An icon-only control carries its own `aria-label` (wordpress #1454) | 1.1.1, 4.1.2 |
| **The search form has a label.** With `add_theme_support('html5', ['search-form'])`, `get_search_form()` prints one; a custom form needs its own | 1.3.1 |

## CSS and Tailwind

| Rule | Criterion |
|---|---|
| **Focus utilities never stand alone.** `outline-none` or `outline-hidden` only with a `focus-visible:` ring or outline in the same class list | 2.4.7 |
| **Motion goes through `motion-safe:` and `motion-reduce:`**, or a `prefers-reduced-motion` block for any transition over 100 ms | 2.2.2 |
| **Colour comes from tokens, never from a raw utility on text.** A `text-gray-400` on a white surface is how a palette rule gets bypassed | 1.4.3 |
| **Sticky chrome pads the scroll**: one `scroll-padding-top` on `html`, resolved from the admin bar plus the sticky header (wordpress #1543) | 2.4.11 |
| **Targets are 44×44 px**, with `min-h-11 min-w-11` or the component's own padding. Measure them in a browser test: axe's `target-size` holds only 24 px | 2.5.8 |
| **No horizontal scroll down to 320 CSS px**, which is 1.4.10's floor. wordpress tests down to 360 px today, which leaves a gap for `style` to name | 1.4.10 |

## Authored content

Editors write much of what a reader meets: headings, alt text, link text,
tables in posts. The theme can't fix it, but it can help:
- keep the block editor's heading levels below the template's `h1`;
- don't strip the alt field from custom blocks;
- say in the accessibility statement how to report a problem.

`audit` reports authored-content issues as findings for the content owner,
not as code changes.

## Guards

| Tier | Runs at | wordpress's shape |
|---|---|---|
| lint | commit | PHPUnit tests that scan every Blade template for one rule each, e.g. `DecorativeIconAriaHiddenTest`. Plus `@double-great/stylelint-a11y` (3.8.4) in the Vite CSS pipeline |
| contrast (tokens) | commit | PHPUnit over the palette, as authored (OKLCH or hex), converted to sRGB: WCAG ratio ≥ 4.5:1 for each foreground/background pair in each theme, and CIEDE2000 ≥ 12 between category colours (`tests/Support/ColorMath.php`) |
| contrast (painted) | manual: wordpress runs it locally (`dev.sh visual`), and neither CI nor pre-ship serves a site | a Playwright spec that scores every visible text against AA in light, OS dark and toggled dark, compositing backgrounds and opacity as the browser paints them (`tests/visual/contrast.spec.js`). It can't see `::before`/`::after` text, so pseudo-element labels need a token test |
| browser | ship | `@axe-core/playwright` (4.14.1) with the tags in [tooling.md](tooling.md), on each seeded screen of a running Bedrock site. wordpress doesn't run axe today. That's the gap `style` names, and `guard` installs `a11y-axe.spec.js` for it ([guard.md](guard.md)) |
| other | commit | a test pinning one structural rule, e.g. `StickyChromeScrollPaddingTest` (2.4.11), `HorizontalOverflowTest` (1.4.10) |

Node and Composer each check their own tree. The repo's gate runs both
(`shipping-work` detects `composer` and `npm`). The browser tier needs a
running site, so it is a ship-time or CI step, never a pre-commit hook.

## Stack-specific findings `audit` looks for

- `{!! !!}` in an attribute.
- An `<img>` built from a thumbnail URL with no `alt`.
- A custom nav walker that drops `aria-current`.
- `outline-none` with no `focus-visible:` partner.
- A raw colour utility on text.
- A "Read more" with no hidden context.
- An icon `<i>` without `aria-hidden`.
- No axe tier.
