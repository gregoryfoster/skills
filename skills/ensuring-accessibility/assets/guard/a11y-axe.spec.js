// ensuring-accessibility guard asset a11y-axe.spec.js v2
//
// axe over a running site's screens with @axe-core/playwright: the `browser`
// tier for a Node Playwright project (release 2 decision 5). Copied unedited
// by the ensuring-accessibility skill's `guard` mode into the Playwright
// config's testDir, beside a11y-screens.json, which the repo fills:
//
//   { "tags": [...], "screens": { "<name>": "<path>" }, "minScreens": <n>,
//     "themes": { "<name>": { "colorScheme": "dark", "script": "<js>" } } }
//
// `tags` is the contract target's (`python3 axe_check.py --tags ...` drafts
// them). Paths resolve against the config's `use.baseURL`. Each screen must
// answer 200 without a redirect (a redirect usually lands on a login form),
// and fewer screens than minScreens fails as a vacuous sweep. The JSON is
// imported, not read from the module's own URL, so it loads in a CommonJS
// project as well as an ES-module one.
//
// `themes` is optional: every theme a person can have, the default included.
// Each screen is swept once in each. `colorScheme` is what the OS asks for,
// set before the page loads; `script` runs in the loaded page, to set a class
// or an attribute. Without `themes` each screen is swept once, as loaded.
// Either way a screen that has a look nobody swept, as loaded or with the OS
// asking for light or dark, fails, and so do two themes that look the same on
// every screen. The page is held still while axe reads it.
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import config from './a11y-screens.json' with { type: 'json' };

const screens = Object.entries(config.screens ?? {});
const themes = Object.entries(config.themes ?? {});

// As axe_check.py's STEADY, which says why.
const steady = () => {
  if (!window.__a11ySteady) {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(
      '*, *::before, *::after { transition: none !important; }' +
      '.htmx-request { opacity: 1 !important; }');
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    window.__a11ySteady = true;
  }
  for (const a of document.getAnimations()) {
    try { a.finish(); continue; } catch { /* endless: held below */ }
    try {
      const { target, pseudoElement } = a.effect;
      const { delay, duration } = a.effect.getComputedTiming();
      const opacityAt = (part) => {
        a.currentTime = delay + part * duration;
        return Number(getComputedStyle(target, pseudoElement).opacity);
      };
      a.pause();
      const half = opacityAt(0.5);
      if (opacityAt(0) < half) opacityAt(0.5);
    } catch { /* no time to set, e.g. one driven by scrolling */ }
  }
};

// As axe_check.py's SETTLE: a page may answer a theme change from a listener.
const settle = () => new Promise((done) => {
  requestAnimationFrame(() => requestAnimationFrame(() => done()));
  setTimeout(done, 1000);
});

// As axe_check.py's PAINT: the colors of the first of each of these tags.
const paint = () => Object.fromEntries(
  ['html', 'body', 'header', 'nav', 'main', 'footer', 'section', 'article',
   'h1', 'h2', 'p', 'li', 'a', 'label', 'button', 'input', 'select', 'table', 'th'].map((tag) => {
    const el = document.querySelector(tag);
    if (!el) return [tag, null];
    const s = getComputedStyle(el);
    return [tag, [s.color, s.backgroundColor, s.backgroundImage, s.borderTopColor].join(' ')];
  }));

async function load(page, screenPath, theme = {}) {
  if (theme.colorScheme) await page.emulateMedia({ colorScheme: theme.colorScheme });
  const response = await page.goto(screenPath);
  expect(response?.status(), `${screenPath} did not answer 200`).toBe(200);
  expect(response?.request().redirectedFrom(), `${screenPath} redirected to ${page.url()}`)
    .toBeNull();
  if (theme.script) {
    await page.evaluate(theme.script);
    await page.evaluate(settle);
  }
  for (const frame of page.frames()) await frame.evaluate(steady);
}

// A page of its own, so no theme is left on for the next look.
async function look(context, screenPath, theme) {
  const page = await context.newPage();
  await load(page, screenPath, theme);
  const seen = await page.evaluate(paint);
  await page.close();
  return seen;
}

const same = (a, b, tags = Object.keys(a)) => tags.every((tag) => a[tag] === b[tag]);

test('the sweep covers at least minScreens screens', () => {
  expect(screens.length, 'a11y-screens.json lists too few screens').toBeGreaterThanOrEqual(
    config.minScreens ?? 1,
  );
});

const swept = themes.length ? themes : [['as loaded', {}]];

test('themes names every theme, each one different', async ({ context }) => {
  expect(themes.length, 'themes names only one: name the default theme too').not.toBe(1);
  for (const [name, theme] of themes) {
    const keys = Object.keys(theme);
    expect(keys.length, `theme ${name} sets nothing`).toBeGreaterThan(0);
    expect(['colorScheme', 'script'], `theme ${name} has an unknown key`)
      .toEqual(expect.arrayContaining(keys));
  }
  test.setTimeout(30_000 + 5_000 * screens.length * themes.length);
  let alike = themes.flatMap(([a], i) => themes.slice(i + 1).map(([b]) => [a, b]));
  for (const [, screenPath] of screens) {
    if (!alike.length) break;
    const seen = {};
    for (const [name, theme] of themes) seen[name] = await look(context, screenPath, theme);
    alike = alike.filter(([a, b]) => same(seen[a], seen[b]));
  }
  expect(alike, 'these look the same on every screen, so one of each pair is not being set, ' +
    'or is the other under a second name').toEqual([]);
});

for (const [name, screenPath] of screens) {
  test(`every look is swept: ${name}`, async ({ context }) => {
    test.setTimeout(30_000 + 5_000 * swept.length);
    const looks = [];
    for (const [, theme] of swept) looks.push(await look(context, screenPath, theme));
    let again = null;
    for (const [when, os] of [
      ['as loaded', {}],
      ['when the OS asks for light', { colorScheme: 'light' }],
      ['when the OS asks for dark', { colorScheme: 'dark' }],
    ]) {
      const seen = await look(context, screenPath, os);
      if (looks.some((had) => same(seen, had))) continue;
      // Content can change between loads: count only what reads the same twice.
      if (!again) {
        again = [];
        for (const [, theme] of swept) again.push(await look(context, screenPath, theme));
      }
      const stable = Object.keys(seen).filter((tag) =>
        looks.every((had, i) => had[tag] === again[i][tag]));
      expect(looks.some((had) => same(seen, had, stable)),
        `${screenPath} has a look nobody swept ${when}: name every theme under "themes" in ` +
        'a11y-screens.json').toBe(true);
    }
  });
}

for (const [name, screenPath] of screens) {
  for (const [themeName, theme] of themes.length ? themes : [[null, {}]]) {
    const where = themeName === null ? screenPath : `${screenPath} [${themeName}]`;
    test(`axe: ${name}${themeName === null ? '' : ` [${themeName}]`}`, async ({ page }) => {
      await load(page, screenPath, theme);
      const results = await new AxeBuilder({ page }).withTags(config.tags).analyze();
      const report = results.violations
        .map((v) => `[${v.impact}] ${v.id} — ${v.help} (${v.helpUrl})\n` +
          v.nodes.slice(0, 5).map((n) => `    at: ${n.target.join(' ')}`).join('\n'))
        .join('\n');
      expect(results.violations, `axe violations on ${where}:\n${report}`).toEqual([]);
    });
  }
}
