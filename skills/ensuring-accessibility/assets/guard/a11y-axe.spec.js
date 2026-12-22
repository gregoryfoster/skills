// ensuring-accessibility guard asset a11y-axe.spec.js v1
//
// axe over a running site's screens with @axe-core/playwright: the `browser`
// tier for a Node Playwright project (release 2 decision 5). Copied unedited
// by the ensuring-accessibility skill's `guard` mode into the Playwright
// config's testDir, beside a11y-screens.json, which the repo fills:
//
//   { "tags": [...], "screens": { "<name>": "<path>" }, "minScreens": <n> }
//
// `tags` is the contract target's (`python3 axe_check.py --tags ...` drafts
// them). Paths resolve against the config's `use.baseURL`. Each screen must
// answer 200 without a redirect (a redirect usually lands on a login form),
// and fewer screens than minScreens fails as a vacuous sweep. The JSON is
// imported, not read from the module's own URL, so it loads in a CommonJS
// project as well as an ES-module one.
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import config from './a11y-screens.json' with { type: 'json' };

const screens = Object.entries(config.screens ?? {});

test('the sweep covers at least minScreens screens', () => {
  expect(screens.length, 'a11y-screens.json lists too few screens').toBeGreaterThanOrEqual(
    config.minScreens ?? 1,
  );
});

for (const [name, screenPath] of screens) {
  test(`axe: ${name}`, async ({ page }) => {
    const response = await page.goto(screenPath);
    expect(response?.status(), `${screenPath} did not answer 200`).toBe(200);
    expect(response?.request().redirectedFrom(), `${screenPath} redirected to ${page.url()}`)
      .toBeNull();
    const results = await new AxeBuilder({ page }).withTags(config.tags).analyze();
    const report = results.violations
      .map((v) => `[${v.impact}] ${v.id} — ${v.help} (${v.helpUrl})\n` +
        v.nodes.slice(0, 5).map((n) => `    at: ${n.target.join(' ')}`).join('\n'))
      .join('\n');
    expect(results.violations, `axe violations on ${screenPath}:\n${report}`).toEqual([]);
  });
}
