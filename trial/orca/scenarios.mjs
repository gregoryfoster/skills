// What is done, and what Orca is expected to say. `steps` are run in order; each
// is one of {load}, {focus}, {press}, {type}, {offline}, and is listened to until
// it goes quiet. `hears` patterns must each be spoken exactly once in that step,
// `never` not at all, and `silent` means nothing. A step with `ask` is one of the
// open questions on #888: it is recorded, not judged.

const page = (body) => `<!doctype html><html lang="en"><title>Trial</title><main>
<h1>Trial</h1>${body}</main></html>`;
const swap = (region, act, button = "Save") =>
  page(`<button id="b">${button}</button>${region}<script>
b.onclick = () => { ${act} };</script>`);
const LINE = '<p role="status" id="s"></p>';
const ROWS = "<table><tr><th scope=col>Name</th></tr><tr><td>LODGE HALL</td></tr><tr><td>GROVE CAFE</td></tr></table>";
const banner = (ms) => page(`<p role="status" id="s">Alias saved.</p><script>
const said = s.textContent; s.textContent = "";
setTimeout(() => { s.textContent = said; }, ${ms});</script>`);

const press = (more) => [{ focus: "#b" }, { press: "Enter", ...more }];

export const FIXTURES = {
  sentence: { html: swap(LINE, "s.textContent = '3 entities'"), steps: press({ hears: [/3 entities/] }) },
  "says nothing": { html: swap(LINE, ""), steps: press({ silent: true }) },
  "reads the table": {
    html: swap('<div aria-live="polite" id="s"></div>', `s.innerHTML = '${ROWS}'`),
    steps: press({ ask: "is a table in a live region read out" }),
  },
  "reads the rows": {
    html: swap('<div aria-live="polite" id="s"></div>', "s.innerHTML = '<p>LODGE HALL</p><p>GROVE CAFE</p>'"),
    steps: press({ hears: [/LODGE HALL/] }),
  },
  "hidden line": {
    html: swap('<p role="status" id="s" style="display: none"></p>', "s.textContent = '3 entities'"),
    steps: press({ never: [/3 entities/] }),
  },
  disclosure: {
    html: page(`<button id="b" aria-expanded="false" aria-controls="p">License Type All</button>
<div id="p" role="group" aria-label="License Type" hidden><label><input type="checkbox" id="c"> Retailer</label></div>
<script>b.onclick = () => { p.hidden = !p.hidden; b.setAttribute("aria-expanded", String(!p.hidden)); };</script>`),
    steps: [
      { focus: "#b", hears: [/License Type All.*collapsed/] },
      { press: "Enter", hears: [/expanded/] },
      { press: "Tab", hears: [/Retailer.*not checked/] },
      { press: "Space", hears: [/^checked|, checked/] },
    ],
  },
  dialog: {
    html: page(`<button id="b" aria-label="Delete Test substance">Delete</button>
<dialog id="d" aria-labelledby="t" aria-describedby="w"><h2 id="t">Delete Regulated Substance</h2>
<p id="w">This can't be undone.</p><button>Cancel</button></dialog>
<script>b.onclick = () => d.showModal();</script>`),
    steps: [
      { focus: "#b", hears: [/Delete Test substance/] },
      { press: "Enter", hears: [/Delete Regulated Substance/, /This can't be undone/] },
      { press: "Escape", hears: [/Delete Test substance/] },
    ],
  },

  // The second adopter's four questions.
  "banner, 200 ms": { html: banner(200), steps: [{ load: true, ask: 1 }] },
  "banner, 0 ms": { html: banner(0), steps: [{ load: true, ask: 1 }] },
  "banner, 100 ms": { html: banner(100), steps: [{ load: true, ask: 1 }] },
  "banner, 1000 ms": { html: banner(1000), steps: [{ load: true, ask: 1 }] },
  "banner, served": { html: page('<p role="status">Alias saved.</p>'), steps: [{ load: true, ask: 1 }] },
  "alert arrives": {
    html: swap("", `b.insertAdjacentHTML("afterend", '<p role="alert">That request failed.</p>')`),
    steps: press({ ask: 2 }),
  },
  "alert arrives empty": {
    html: swap("", `b.insertAdjacentHTML("afterend", '<p role="alert" id="s"></p>');
setTimeout(() => { s.textContent = "That request failed."; }, 200)`),
    steps: press({ ask: 2 }),
  },
  // Orca 51.2 passes over Firefox 162's alerts; do the words `aria-live` help?
  "alert arrives, aria-live": {
    html: swap("", `b.insertAdjacentHTML("afterend", '<p role="alert" aria-live="assertive">That request failed.</p>')`),
    steps: press({ ask: 2 }),
  },
  "alert filled, aria-live": {
    html: swap('<p role="alert" aria-live="assertive" id="s"></p>', "s.textContent = 'That request failed.'"),
    steps: press({ ask: 2 }),
  },
  "alert filled": {
    html: swap('<p role="alert" id="s"></p>', "s.textContent = 'That request failed.'"),
    steps: press({ ask: 2 }),
  },
  "status arrives": {
    html: swap("", `b.insertAdjacentHTML("afterend", '<p role="status">3 entities</p>')`),
    steps: press({ ask: 2 }),
  },
  "status replaced": {
    html: swap(LINE, `s.outerHTML = '<p role="status" id="s">3 entities</p>'`),
    steps: press({ ask: 2 }),
  },
  "again, emptied": {
    html: swap(LINE, "s.textContent = ''; setTimeout(() => { s.textContent = '3 entities'; }, 100)"),
    steps: [...press({ ask: 3 }), { press: "Enter", ask: 3 }],
  },
  "again, not emptied": {
    html: swap(LINE, "s.textContent = '3 entities'"),
    steps: [...press({ ask: 3 }), { press: "Enter", ask: 3 }],
  },
  "focus then line": {
    html: swap(`${LINE}<section id="r" tabindex="-1" aria-label="Search results">${ROWS}</section>`,
      "r.focus(); s.textContent = '60 records found, page 2 of 2'", "Next"),
    steps: press({ ask: 4 }),
    timed: true,
  },
  "focus, line later": {
    html: swap(`${LINE}<section id="r" tabindex="-1" aria-label="Search results">${ROWS}</section>`,
      "r.focus(); setTimeout(() => { s.textContent = '60 records found, page 2 of 2'; }, 300)", "Next"),
    steps: press({ ask: 4 }),
    timed: true,
  },
  "line then focus": {
    html: swap(`${LINE}<section id="r" tabindex="-1" aria-label="Search results">${ROWS}</section>`,
      "s.textContent = '60 records found, page 2 of 2'; setTimeout(() => r.focus(), 300)", "Next"),
    steps: press({ ask: 4 }),
    timed: true,
  },
};

const SUBSTANCES = "/admin/endorsements?section=substances";
const ENDORSEMENTS = "/admin/endorsements?section=endorsements";

// The checks CannObserv/wslcb-licensing-tracker#330 descoped to #888, on its own
// pages with its own seeded rows.
export const REAL = {
  "delete dialog": {
    url: SUBSTANCES,
    steps: [
      { focus: 'role=button[name="Delete Test substance"]', hears: [/Delete Test substance/] },
      { press: "Enter", hears: [/Delete Regulated Substance/] },
      { press: "Escape", hears: [/Delete Test substance/] },
    ],
  },
  "license type": {
    url: "/search",
    steps: [
      { focus: "#endorsement-toggle", hears: [/License Type.*collapsed/] },
      { press: "Enter", ask: "is it said to be open, when focus moves into it" },
      { press: "Tab", ask: "what each stop in the panel says" },
      { press: "Tab", ask: "what each stop in the panel says" },
      { press: "Tab", ask: "what each stop in the panel says" },
      { press: "Space", hears: [/checked/] },
    ],
  },
  "search, then Next": {
    url: "/search?q=filler",
    steps: [
      { focus: "role=link[name=/^Next/]", hears: [/Next/] },
      { press: "Enter", hears: [/60 records found/, /Search results/] },
    ],
    timed: true,
  },
  "typing in entities": {
    url: "/entities",
    steps: [{ focus: "input[name=q]" }, { type: "lodge", hears: [/\d+ entit(y|ies)/] }],
  },
  "search, offline": {
    url: "/search?q=filler",
    steps: [
      { focus: "role=link[name=/^Next/]" },
      { offline: true, press: "Enter", hears: [/That request failed/] },
    ],
  },
  "success banner": { url: `${ENDORSEMENTS}&flash=aliased`, steps: [{ load: true, hears: [/Alias saved/] }] },
  "error banner": {
    url: `${SUBSTANCES}&flash=substance_name_required`,
    steps: [{ load: true, hears: [/Substance name is required/] }],
  },
  rename: {
    url: ENDORSEMENTS,
    steps: [
      { focus: "summary:text-is('Rename') >> nth=0", hears: [/Rename/] },
      { press: "Enter", ask: "is the form read after its button" },
      { press: "Tab", hears: [/New name for/] },
    ],
  },
};
