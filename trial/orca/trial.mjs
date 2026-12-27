// Orca with Firefox, driven by @guidepup/guidepup. One run of every scenario, as
// JSON: what was spoken at each step, and when. Nothing is ever retried.
//
//   xvfb-run dbus-run-session -- node trial.mjs --out run.json [--base URL] [--timed]
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import http from "node:http";
import fs from "node:fs";
import os from "node:os";
import { parseArgs } from "node:util";
import { FIXTURES, REAL } from "./scenarios.mjs";

const { values: args } = parseArgs({
  options: { out: { type: "string" }, base: { type: "string" }, timed: { type: "boolean" }, only: { type: "string" }, why: { type: "boolean" } },
});
const require = createRequire(import.meta.url);
const { orca, orcaKeyCodeCommands } = require("@guidepup/guidepup");
const { firefox } = require("playwright");
// guidepup's client logs each phrase and each stop as it comes. Its own capture
// closes after a second's quiet, and keeps no times.
const debug = createRequire(require.resolve("@guidepup/guidepup"))("debug");

const QUIET_MS = 2000; // a step is over when nothing was said for this long
const LONGEST_MS = 20000;
const events = [];
const log = [];
debug.enable(args.why ? "guidepup:OrcaClient,guidepup:startOrca" : "guidepup:OrcaClient"); // --why: Orca's own log
debug.log = (first, ...rest) => {
  const kind = /OrcaClient (speech|cancel)\b/.exec(first)?.[1];
  if (kind) events.push({ at: Date.now(), kind, text: String(rest[0] ?? "") });
  else log.push([first, ...rest].join(" ").slice(0, 300));
};
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function listen(act) {
  events.splice(0);
  const from = Date.now();
  await act();
  let last = Date.now();
  while (Date.now() - last < QUIET_MS && Date.now() - from < LONGEST_MS) {
    await sleep(50);
    last = Math.max(last, events.at(-1)?.at ?? 0);
  }
  return events.splice(0).map(({ at, kind, text }) => ({ ms: at - from, kind, text }));
}

function judge(step, said) {
  // Orca echoes the key itself: "return", "space", "tab", "escape".
  const echo = { Enter: "return" }[step.press] ?? step.press?.toLowerCase();
  const spoken = said.filter((e) => e.kind === "speech" && !e.text.startsWith("[cut"));
  const words = spoken.map((e) => e.text).filter((w) => w !== echo);
  const problems = [];
  if (step.silent && words.some(Boolean)) problems.push("spoke");
  // The same words may be in one utterance or several, so count where they start.
  for (const want of step.hears ?? []) {
    const times = words.filter((w) => want.test(w)).length;
    const across = times === 0 && want.test(words.join(", "));
    if (times !== 1 && !across) problems.push(`${want} spoken ${times} times`);
  }
  for (const not of step.never ?? []) if (words.some((w) => not.test(w))) problems.push(`${not} spoken`);
  return problems;
}

/** What the page itself saw since the last step, to tell a silent Orca from a
 * page where nothing happened. */
const saw = (page) =>
  page.evaluate(() => {
    const tidy = (e) => (e.getAttribute("aria-label") || e.textContent).trim().replace(/\s+/g, " ").slice(0, 80);
    const live = [...document.querySelectorAll("[role=status], [role=alert], [aria-live]")];
    const { keys = [], clicks = 0 } = window.trial ?? {};
    window.trial = { keys: [], clicks: 0 };
    return { keys, clicks, focus: tidy(document.activeElement), live: live.map(tidy).filter(Boolean) };
  });
const WATCH = () => {
  window.trial = { keys: [], clicks: 0 };
  addEventListener("keydown", (e) => window.trial.keys.push(e.key), true);
  addEventListener("click", () => window.trial.clicks++, true);
};

/** Orca follows the window in front, and there is no window manager to say which. */
async function bringForward(page) {
  const title = await page.title();
  for (let n = 0; n < 10; n++) {
    const said = await listen(() => orca.perform(orcaKeyCodeCommands.WhereAmIPresenter.PresentTitle));
    if (said.some((e) => e.text.includes(title))) return n;
    execFileSync("xdotool", ["key", "--clearmodifiers", "alt+Tab"]);
    await page.locator("body").click({ position: { x: 1, y: 1 } });
  }
  throw new Error(`Orca never named the window "${title}"`);
}

async function run(page, name, { url, html, steps }, base) {
  const at = html ? `${local}/${encodeURIComponent(name)}` : base + url;
  const result = { name, steps: [], problems: [] };
  const from = Date.now();
  try {
    await page.goto(`${local}/blank`);
    if (!steps[0].load) result.steps.push({ load: true, said: await listen(() => page.goto(at)) });
    for (const step of steps) {
      const said = await listen(async () => {
        if (step.offline) await page.route("**/search?*", (route) => route.abort());
        if (step.load) await page.goto(at);
        if (step.focus) await page.locator(step.focus).focus({ timeout: 5000 });
        if (step.press) await orca.press(step.press);
        for (const letter of step.type ?? "") {
          await orca.press(letter);
          await sleep(150);
        }
      });
      const problems = judge(step, said);
      const { hears, never, silent, ...did } = step;
      result.steps.push({ ...did, said, saw: await saw(page), problems });
      result.problems.push(...problems);
    }
  } catch (e) {
    result.problems.push(`error: ${e.message.split("\n")[0]}`);
  }
  await page.unrouteAll();
  return { ...result, ms: Date.now() - from };
}

const server = http.createServer((asked, reply) => {
  const name = decodeURIComponent(asked.url.slice(1));
  reply.writeHead(200, { "content-type": "text/html; charset=utf-8" });
  reply.end(FIXTURES[name]?.html ?? '<!doctype html><html lang="en"><title>Blank page</title><p>.</p></html>');
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const local = `http://127.0.0.1:${server.address().port}`;

const report = { started: new Date().toISOString(), timed: Boolean(args.timed), kernel: os.release(), node: process.version };
const from = Date.now();
let browser;
try {
  await orca.start();
  report.orca = orca.version;
  report.orcaMs = Date.now() - from;
  browser = await firefox.launch({ headless: false });
  report.firefox = browser.version();
  const page = await browser.newPage();
  await page.addInitScript(WATCH);
  await page.goto(`${local}/blank`);
  report.altTabs = await bringForward(page);
  report.readyMs = Date.now() - from;
  const only = args.only && new RegExp(args.only);
  const wanted = Object.entries(args.base ? REAL : FIXTURES).filter(
    ([name, s]) => (!args.timed || s.timed) && (!only || only.test(name)),
  );
  report.scenarios = [];
  for (const [name, scenario] of wanted) {
    const result = await run(page, name, scenario, args.base);
    report.scenarios.push(result);
    console.log(`${result.problems.length ? "FAIL" : "ok  "} ${name} (${result.ms} ms)`, ...result.problems);
    for (const step of result.steps)
      for (const e of step.said) console.log(`       ${String(e.ms).padStart(5)} ${e.kind === "speech" ? e.text : `<${e.kind}>`}`);
  }
} catch (e) {
  const chain = [];
  for (let at = e; at; at = at.cause) chain.push(at.message);
  report.broke = `${chain.join(" < ")}\n${e.stack}`;
  report.log = log.slice(-60);
  console.log(`BROKE ${report.broke}\n${report.log.join("\n")}`);
} finally {
  await browser?.close().catch(() => {});
  await orca.stop().catch(() => {});
  report.ms = Date.now() - from;
  fs.writeFileSync(args.out, JSON.stringify(report, null, 1));
}
// What Orca said is the finding, whatever it was. Only a trial that couldn't
// listen is a failed job: Orca never started, or a page or control was missing.
const broken = report.broke || report.scenarios.some((s) => s.problems.some((p) => p.startsWith("error:")));
process.exit(broken ? 1 : 0);
