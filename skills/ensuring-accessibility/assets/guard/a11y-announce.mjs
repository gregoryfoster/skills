// ensuring-accessibility guard asset a11y-announce.mjs v1
// The page test_a11y_announce.py asks about: the repo's own, loaded in jsdom
// with its scripts and styles. It is not a test and judges nothing.
//
// One JSON object a line on stdin, one answer a line on stdout. The first line
// is {recorder, base, headers, loadMs, waitMs}. jsdom comes from the repo's own
// node_modules. Every request goes through a proxy here, which adds the repo's
// headers and fails a request when told to. It serves 127.0.0.1 only, and ends
// with stdin. Run it with `--experimental-vm-modules`: jsdom skips a page's
// module scripts, so they are run here.
import { createRequire } from "node:module";
import http from "node:http";
import path from "node:path";
import vm from "node:vm";
import { Worker } from "node:worker_threads";
import { createInterface } from "node:readline";

const OLDEST = 31; // earlier jsdoms skip @layer and @media, so hidden looks shown

class Problem extends Error {} // about the page or the scenario, for the report

const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const ask = async () => {
  const { value, done } = await lines.next();
  return done ? null : JSON.parse(value);
};
const answer = (data) => process.stdout.write(`${JSON.stringify(data)}\n`);

function loadJsdom() {
  let why;
  for (const from of [import.meta.url, path.join(process.cwd(), "x.js")]) {
    try {
      const require = createRequire(from);
      const { version } = require("jsdom/package.json");
      if (Number.parseInt(version, 10) < OLDEST)
        return { cannot: `jsdom is ${version}; this needs ${OLDEST} or later` };
      return { ...require("jsdom"), version };
    } catch (e) {
      why ??= e.message.split("\n")[0];
    }
  }
  return { cannot: `jsdom can't be loaded: ${why}` };
}

const setup = await ask();
const { cannot, CookieJar, JSDOM, VirtualConsole, version } = loadJsdom();
if (cannot) {
  answer({ cannot });
  process.exit(0);
}

// A page's endless loop would keep this alive after a pytest that was killed.
const watch = `const parent = process.ppid;
setInterval(() => {
  if (process.ppid !== parent) process.kill(process.pid, "SIGKILL");
}, 1000);`;
new Worker(watch, { eval: true }).unref();

// --- the proxy ----------------------------------------------------------------

const base = new URL(setup.base);
let opening = null; // the page being opened, waiting for its first answer
let failing = null; // {pattern, how}: "500" or "drop"

const named = Object.entries(setup.headers).map(([name, value]) => [name.toLowerCase(), value]);
const cookies = named.filter(([name]) => name === "cookie").flatMap(([, value]) => value.split(";"));
const added = Object.fromEntries(named.filter(([name]) => name !== "cookie"));

/** The page's headers, the repo's, and what a browser sends and jsdom doesn't. */
function sentWith(asked) {
  const known = {};
  if (!opening?.waiting) known["sec-fetch-site"] = "same-origin";
  if (!/^(GET|HEAD)$/.test(asked.method)) Object.assign(known, { origin, referer: `${origin}/` });
  return { ...known, ...asked.headers, ...added };
}

const proxy = http.createServer((asked, reply) => {
  if (failing?.pattern.test(origin + asked.url)) {
    if (failing.how === "drop") asked.socket.destroy();
    else reply.writeHead(500).end();
    return;
  }
  const host = base.hostname.replace(/^\[|\]$/g, ""); // an IPv6 address
  const to = { host, port: base.port || 80, path: asked.url, method: asked.method };
  const onward = http.request({ ...to, headers: sentWith(asked) }, (got) => {
    if (opening?.waiting && opening.path === asked.url) {
      opening.status = got.statusCode;
      opening.waiting = false;
    }
    const back = { ...got.headers };
    if (back.location) back.location = back.location.replace(base.origin, origin);
    reply.writeHead(got.statusCode, back);
    got.pipe(reply);
  });
  onward.on("error", () => asked.socket.destroy());
  asked.pipe(onward);
});
await new Promise((resolve) => proxy.listen(0, "127.0.0.1", resolve));
const origin = `http://127.0.0.1:${proxy.address().port}`;

/** A Playwright URL glob: `*` stops at a slash, `**` doesn't, `{a,b}` is either
 * and a backslash makes the next character plain. */
function globPattern(glob) {
  let whole = glob.replace(base.origin, origin);
  if (whole.startsWith("/")) whole = origin + whole;
  else if (!/^(\*|[a-z]+:)/i.test(whole)) whole = `${origin}${base.pathname.replace(/[^/]*$/, "")}${whole}`;
  const kinds = { "**": ".*", "*": "[^/]*", "{": "(?:", "}": ")", ",": "|" };
  let depth = 0;
  const source = whole.replace(/\\[\s\S]|\*\*|[\s\S]/g, (c) => {
    if (c === "{") depth += 1;
    if (c === "}") depth -= 1;
    if (c === "," && !depth) return c;
    return kinds[c] ?? c.replace(/^\\/, "").replace(/[.+?^$()|[\]\\*{}]/, "\\$&");
  });
  return new RegExp(`^${source}$`);
}

// --- what jsdom doesn't have --------------------------------------------------

function shown(el, win) {
  for (let e = el; e; e = e.parentElement) {
    if (win.getComputedStyle(e).display === "none") return false;
    const box = e.parentElement;
    if (box?.localName === "details" && !box.open && e.localName !== "summary") return false;
  }
  return win.getComputedStyle(el).visibility === "visible";
}

/** node's fetch, given what a page passes to its own. */
function lendFetch(win, jar) {
  const ours = (init = {}) => {
    const sent = { ...init };
    if (init.body instanceof win.FormData) {
      sent.body = new FormData();
      for (const [name, value] of init.body) sent.body.append(name, String(value));
    } else if (init.body instanceof win.URLSearchParams) {
      sent.body = new URLSearchParams(String(init.body));
    }
    if (init.signal && !(init.signal instanceof AbortSignal)) {
      const stop = new AbortController();
      if (init.signal.aborted) stop.abort();
      init.signal.addEventListener("abort", () => stop.abort());
      sent.signal = stop.signal;
    }
    return sent;
  };
  win.Request = class extends Request {
    constructor(input, init) {
      super(input instanceof Request ? input : new URL(String(input), win.location.href), ours(init));
    }
  };
  Object.assign(win, { Headers, Response });
  win.fetch = async (input, init) => {
    const asked = new win.Request(input, init);
    const held = await jar.getCookieString(asked.url);
    if (held) asked.headers.set("cookie", held);
    const got = await fetch(asked);
    for (const cookie of got.headers.getSetCookie()) await jar.setCookie(cookie, asked.url);
    return got;
  };
}

/** A browser takes focus from a control that is disabled, inert or hidden. jsdom
 * does it late or never, so a quick answer would hide the fault. */
function dropLostFocus(win) {
  const doc = win.document;
  const lost = (e) =>
    e.matches(":disabled") || e.closest("[inert]") || !e.checkVisibility({ visibilityProperty: true });
  new win.MutationObserver(() => {
    const e = doc.activeElement;
    if (e && e !== doc.body && lost(e)) e.blur();
  }).observe(doc, {
    subtree: true,
    attributes: true,
    attributeFilter: ["disabled", "inert", "hidden", "class", "style", "open"],
  });
}

function beforeParse(win, jar) {
  const nothing = () => {};
  win.Element.prototype.checkVisibility ??= function () {
    return shown(this, win);
  };
  if (!("innerText" in win.HTMLElement.prototype)) {
    const { get, set } = Object.getOwnPropertyDescriptor(win.Node.prototype, "textContent");
    Object.defineProperty(win.HTMLElement.prototype, "innerText", { get, set, configurable: true });
  }
  if (!("inert" in win.HTMLElement.prototype)) {
    Object.defineProperty(win.HTMLElement.prototype, "inert", {
      get() {
        return this.hasAttribute("inert");
      },
      set(on) {
        this.toggleAttribute("inert", Boolean(on));
      },
      configurable: true,
    });
  }
  win.Element.prototype.scrollIntoView ??= nothing;
  for (const name of ["scroll", "scrollTo", "scrollBy"]) win[name] = nothing;
  win.matchMedia ??= (media) => ({
    media,
    matches: false,
    addEventListener: nothing,
    removeEventListener: nothing,
    addListener: nothing,
    removeListener: nothing,
  });
  win.structuredClone ??= structuredClone;
  win.requestIdleCallback ??= (call) => win.setTimeout(call, 1);
  win.cancelIdleCallback ??= (id) => win.clearTimeout(id);
  win.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  // With no layout, all of the page is in view: say so once for each target.
  win.IntersectionObserver ??= class {
    constructor(call) {
      this.call = call;
    }
    observe(target) {
      const entry = { target, isIntersecting: true, intersectionRatio: 1 };
      win.setTimeout(() => this.call([entry], this), 0);
    }
    unobserve() {}
    disconnect() {
      this.call = nothing;
    }
    takeRecords() {
      return [];
    }
  };
  if (!win.fetch) lendFetch(win, jar);
  win.eval(setup.recorder);
  dropLostFocus(win);
}

// --- the page's module scripts ------------------------------------------------

function importMap(doc) {
  const written = doc.querySelector("script[type=importmap]")?.textContent;
  const imports = Object.entries(written ? (JSON.parse(written).imports ?? {}) : {});
  return (name, from) => {
    const near = imports.filter(([key]) => (key.endsWith("/") ? name.startsWith(key) : name === key));
    const [key, to] = near.sort((a, b) => b[0].length - a[0].length)[0] ?? [];
    const whole = key === undefined ? name : to + name.slice(key.length);
    const local = key !== undefined || /^(\.{0,2}\/|[a-z]+:)/i.test(name);
    if (!local) throw new Error(`no import map entry for ${name}`);
    return new URL(whole, key === undefined ? from : doc.baseURI).href;
  };
}

/** Run them in the page, in order. A browser does it before DOMContentLoaded,
 * and this is after, so a listener they add for that or for load is called. */
async function runModules(dom, notes) {
  const win = dom.window;
  const doc = win.document;
  const scripts = [...doc.querySelectorAll("script[type=module]")];
  if (!scripts.length) return;
  const missed = [];
  for (const target of [doc, win]) {
    const add = target.addEventListener;
    target.addEventListener = function (type, listener, ...rest) {
      const past = type === "DOMContentLoaded" || (type === "load" && target === win);
      if (past) missed.push([target, type, listener]);
      else add.call(target, type, listener, ...rest);
    };
  }
  const resolve = importMap(doc);
  const modules = new Map();
  const make = (source, url) =>
    new vm.SourceTextModule(source, {
      context: dom.getInternalVMContext(),
      identifier: url,
      initializeImportMeta: (meta) => {
        meta.url = url;
      },
      importModuleDynamically: async (name) => {
        const module = await link(await load(resolve(name, url)));
        await module.evaluate();
        return module;
      },
    });
  const read = async (url) => {
    const got = await win.fetch(url);
    if (!got.ok) throw new Error(`${url} answered ${got.status}`);
    return make(await got.text(), url);
  };
  const load = (url) => {
    if (!modules.has(url)) modules.set(url, read(url));
    return modules.get(url);
  };
  const link = async (module) => {
    if (module.status === "unlinked")
      await module.link((name, from) => load(resolve(name, from.identifier)));
    return module;
  };
  const said = win.__a11ySaid;
  for (const script of scripts) {
    try {
      const module = script.src ? await load(script.src) : make(script.textContent, doc.baseURI);
      await link(module);
      win.__a11yFlush();
      const before = said.length;
      await module.evaluate();
      // A browser runs it while the page loads, when nothing is announced yet.
      win.__a11yFlush();
      said.splice(before);
    } catch (e) {
      notes.push(`a module script failed: ${e.message}`);
    }
  }
  delete doc.addEventListener;
  delete win.addEventListener;
  for (const [target, type, listener] of missed) {
    const event = new win.Event(type);
    if (typeof listener === "function") listener.call(target, event);
    else listener.handleEvent(event);
  }
}

// --- the page -----------------------------------------------------------------

let page = null;

async function open({ url }) {
  page?.dom?.window.close();
  failing = null;
  const mine = { notes: [], unstyled: [], left: false, dom: null };
  page = mine;
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => {
    const said = e.message.split("\n")[0];
    if (e.type === "css-parsing") mine.unstyled.push({ said });
    else if (/^Could not load link/.test(said)) mine.unstyled.push({ said, url: e.url });
    else if (e.type !== "not-implemented") mine.notes.push(said);
    else if (/navigation|submit\(\)|requestSubmit/.test(said)) mine.left = true;
  });
  // As it is sent: a space or an accent in it is encoded.
  const whole = new URL(origin + base.pathname.replace(/\/$/, "") + url);
  opening = { path: whole.pathname + whole.search, status: null, waiting: true };
  const cookieJar = new CookieJar();
  for (const pair of cookies) await cookieJar.setCookie(`${pair.trim()}; Path=/`, origin);
  let slow;
  const late = new Promise((_, reject) => {
    const words = `${url} did not load in ${setup.loadMs / 1000} s`;
    slow = setTimeout(() => reject(new Problem(words)), setup.loadMs);
  });
  const load = async () => {
    mine.dom = await JSDOM.fromURL(whole.href, {
      runScripts: "dangerously", // the repo's own scripts, as its tests run them
      resources: "usable",
      pretendToBeVisual: true,
      virtualConsole,
      cookieJar,
      beforeParse: (win) => beforeParse(win, cookieJar),
    });
    const win = mine.dom.window;
    if (win.document.readyState !== "complete")
      await new Promise((resolve) => win.addEventListener("load", resolve, { once: true }));
    await runModules(mine.dom, mine.notes);
    // What the page put off until after its load runs before anyone could press.
    await new Promise((resolve) => setTimeout(resolve, 50));
  };
  try {
    await Promise.race([load(), late]);
  } catch (e) {
    if (e instanceof Problem || opening.status === null) throw new Problem(e.message);
    if (opening.status < 400) throw e; // else its status says it better
  } finally {
    clearTimeout(slow);
  }
  const links = [...(mine.dom?.window.document.querySelectorAll("link") ?? [])];
  for (const link of links)
    if (link.relList.contains("preload") && link.getAttribute("as") === "style" && link.onload)
      mine.unstyled.push({ said: `${link.href} comes by a preload, which jsdom doesn't load` });
  const spare = (link) => /^\s*print\s*$/i.test(link.media) || link.relList.contains("alternate");
  const matters = ({ url: at }) => !at || !links.some((link) => link.href === at && spare(link));
  return { status: opening.status, unstyled: mine.unstyled.filter(matters).map((x) => x.said) };
}

// Playwright's `role=` finds an element by these too, not only by `role`.
const text = "input:not([type]), input:is([type=text], [type=email], [type=tel], [type=url])";
const IMPLICIT = {
  button: "button, input:is([type=button], [type=submit], [type=reset], [type=image])",
  checkbox: "input[type=checkbox]",
  combobox: "select:not([multiple], [size])",
  dialog: "dialog",
  heading: "h1, h2, h3, h4, h5, h6",
  link: "a[href], area[href]",
  main: "main",
  navigation: "nav",
  radio: "input[type=radio]",
  searchbox: "input[type=search]",
  slider: "input[type=range]",
  spinbutton: "input[type=number]",
  textbox: `${text}, textarea`,
};

/** The words a name is made from: no hidden ones, and no field's own content. */
function words(node, win) {
  if (node.nodeType === 3) return node.data;
  if (node.nodeType !== 1 || node.getAttribute("aria-hidden") === "true") return "";
  if (node.matches("select, textarea, input, script, style") || !shown(node, win)) return "";
  if (node.localName === "img") return ` ${node.alt} `;
  const own = node.getAttribute("aria-label");
  const inner = own ?? [...node.childNodes].map((n) => words(n, win)).join("");
  const flows = win.getComputedStyle(node).display === "inline" && node.localName !== "br";
  return flows ? inner : ` ${inner} `;
}

function nameOf(el) {
  const win = page.dom.window;
  const tidy = (found) => (found ?? "").replace(/\s+/g, " ").trim();
  const said = (nodes) => tidy(nodes.map((n) => words(n, win)).join(" "));
  const by = (el.getAttribute("aria-labelledby") ?? "").split(/\s+/).filter(Boolean);
  const named = by.map((id) => win.document.getElementById(id)).filter(Boolean);
  const button = /^(button|submit|reset)$/.test(el.type) && el.localName === "input";
  return (
    said(named) ||
    tidy(el.getAttribute("aria-label")) ||
    (button && tidy(el.value)) ||
    said([...(el.labels ?? [])]) ||
    said([el]) ||
    tidy(el.getAttribute("alt")) ||
    tidy(el.title) ||
    tidy(el.getAttribute("placeholder"))
  );
}

const QUOTED = `"(?:[^"\\\\]|\\\\.)*"|'(?:[^'\\\\]|\\\\.)*'`;
const ROLE = new RegExp(`^role=(\\w+)(?:\\[name=(?:(${QUOTED})( i)?|/(.+)/([a-z]*))\\])?$`);
const PARTS = new RegExp(`>>|(?:${QUOTED}|(?!>>)[\\s\\S])+`, "g");

function find(root, part) {
  const role = ROLE.exec(part);
  if (!role) {
    try {
      if (!/^\w+=|^\/\//.test(part) || part.startsWith("css="))
        return [...root.querySelectorAll(part.replace(/^css=/, ""))];
    } catch {
      // not CSS: said below
    }
    throw new Problem(`${part}: write it as CSS, or as role=…[name=…]`);
  }
  const [, kind, quoted, loose, pattern, flags] = role;
  const exact = quoted?.slice(1, -1).replace(/\\(.)/g, "$1");
  const fits = (name) => {
    if (pattern !== undefined) return new RegExp(pattern, flags).test(name);
    if (loose) return name.toLowerCase() === exact.toLowerCase();
    return exact === undefined || name === exact;
  };
  const own = IMPLICIT[kind] ? `, ${IMPLICIT[kind]}` : "";
  return [...root.querySelectorAll(`[role=${kind}]${own}`)].filter((el) => {
    if ((el.getAttribute("role") ?? kind) !== kind || el.closest("[aria-hidden=true]")) return false;
    return el.checkVisibility({ visibilityProperty: true }) && fits(nameOf(el));
  });
}

function all(selector) {
  let found = [page.dom.window.document];
  const parts = selector.match(PARTS).filter((x) => x !== ">>");
  for (const part of parts.map((x) => x.trim())) {
    const nth = /^nth=(-?\d+)$/.exec(part);
    found = nth
      ? [found.at(Number(nth[1]))].filter(Boolean)
      : [...new Set(found.flatMap((root) => find(root, part)))];
  }
  return found;
}

const show = (el) => el.cloneNode(false).outerHTML.slice(0, 100);
const ROVING = ["toolbar", "menu", "menubar", "tablist", "listbox", "grid", "tree", "radiogroup"];

/** The one element, once it is there and shown: a page may fetch it late. */
async function control(selector) {
  const ready = ([el]) => el?.checkVisibility({ visibilityProperty: true });
  for (const end = Date.now() + setup.waitMs; !ready(all(selector)) && Date.now() < end; )
    await new Promise((resolve) => setTimeout(resolve, 50));
  const found = all(selector);
  if (found.length !== 1) throw new Problem(`${selector} matches ${found.length} elements`);
  const [el] = found;
  if (!ready(found)) throw new Problem(`${selector} is not shown`);
  // A summary takes focus in every browser, and not in jsdom.
  if (el.localName === "summary" && !el.hasAttribute("tabindex")) el.tabIndex = 0;
  return el;
}

function takeFocus(el, selector) {
  if (!el.closest("[inert]")) el.focus();
  if (el.ownerDocument.activeElement !== el)
    throw new Problem(`${selector} can't take focus (2.1.1)`);
  if (el.tabIndex < 0 && !el.closest(ROVING.map((r) => `[role=${r}]`).join()))
    throw new Problem(`Tab never reaches ${selector}: tabindex < 0 (2.1.1)`);
}

const CODES = { Enter: 13, " ": 32, Escape: 27, Tab: 9, ArrowLeft: 37, ArrowUp: 38 };
Object.assign(CODES, { ArrowRight: 39, ArrowDown: 40, Backspace: 8, Delete: 46 });

/** The events of one key. `act` is what a browser does unless the page stops it. */
function strike(el, key, held, act) {
  const { KeyboardEvent } = page.dom.window;
  const letter = key.length === 1;
  const code = /^[a-z]$/i.test(key) ? `Key${key.toUpperCase()}` : key === " " ? "Space" : key;
  const keyCode = CODES[key] ?? (letter ? key.toUpperCase().charCodeAt(0) : 0);
  const how = { key, code, bubbles: true, cancelable: true, ...held };
  const send = (type, number) => {
    const event = new KeyboardEvent(type, { ...how, keyCode: number, charCode: 0 });
    return !el.isConnected || el.dispatchEvent(event);
  };
  let go = send("keydown", keyCode);
  if (go && (letter || key === "Enter")) go = send("keypress", letter ? key.charCodeAt(0) : 13);
  if (go) act();
  send("keyup", keyCode);
}

const FIELD = "textarea, input:not([type]), input:not([type=button], [type=submit], [type=reset], " +
  "[type=image], [type=checkbox], [type=radio], [type=range], [type=color], [type=file], [type=hidden])";

function typeInto(el, typed) {
  const { InputEvent } = page.dom.window;
  if (!el.matches(FIELD)) throw new Problem(`${show(el)} takes no typing`);
  for (const key of typed) {
    if (key === "\n" && el.localName === "input") {
      strike(el, "Enter", {}, () => byDefault(el, "Enter"));
      continue;
    }
    strike(el, key === "\n" ? "Enter" : key, {}, () => {
      const full = el.maxLength >= 0 && el.value.length >= el.maxLength;
      if (el.readOnly || full) return;
      const input = { data: key, inputType: "insertText", bubbles: true };
      if (!el.dispatchEvent(new InputEvent("beforeinput", { ...input, cancelable: true }))) return;
      el.value += key;
      el.dispatchEvent(new InputEvent("input", input));
    });
  }
}

/** What a browser does with a key the page left alone. A note says when it does
 * more than this does. */
function byDefault(el, key) {
  const { Event } = page.dom.window;
  const button = el.matches("button, summary, input:is([type=button], [type=submit], [type=reset])");
  const box = el.matches("input:is([type=checkbox], [type=radio])");
  if (key === "Enter" && (button || el.matches("a[href]"))) return el.click();
  if (key === " " && (button || box)) return el.click();
  if (key === "Enter" && el.localName === "input" && el.form) {
    const fields = [...el.form.elements];
    const first = fields.find((e) => e.type === "submit" || e.type === "image");
    if (first) return first.click();
    // With no button to press for it, a browser submits a form of one field only.
    if (fields.filter((e) => e.localName === "input" && e.matches(FIELD)).length === 1)
      el.form.requestSubmit();
    return undefined;
  }
  const step = { ArrowDown: 1, ArrowUp: -1 }[key];
  if (el.localName === "select" && step) {
    if (!el.options[el.selectedIndex + step]) return undefined;
    el.selectedIndex += step;
    for (const name of ["input", "change"]) el.dispatchEvent(new Event(name, { bubbles: true }));
    return undefined;
  }
  if (key.length > 1 && !/^(Enter|Escape)$/.test(key))
    page.notes.push(`what a browser itself does with ${key} isn't done here`);
  return undefined;
}

async function press({ selector, key, type }) {
  const el = await control(selector);
  page.dom.window.__a11yFlush();
  page.dom.window.__a11ySaid.splice(0);
  page.left = false;
  takeFocus(el, selector);
  if (type) return typeInto(el, type);
  const parts = key === "+" ? [key] : key.split("+");
  const name = parts.pop().replace(/^Space$/, " ");
  const held = {};
  for (const part of parts) {
    const flag = { Control: "ctrlKey", Shift: "shiftKey", Alt: "altKey", Meta: "metaKey" }[part];
    if (!flag) throw new Problem(`${key} isn't a key this tier knows`);
    held[flag] = true;
  }
  if (name.length === 1 && name !== " " && !parts.length && el.matches(FIELD)) return typeInto(el, name);
  strike(el, name, held, () => {
    if (!parts.length) byDefault(el, name);
    else page.notes.push(`what a browser itself does with ${key} isn't done here`);
  });
  return undefined;
}

const DO = {
  open,
  press,
  said: () => ({ said: page.dom.window.__a11ySaid.splice(0) }),
  after: () => ({ left: page.left, notes: [...new Set(page.notes)].slice(0, 3) }),
  fail: ({ glob, pattern, flags, how }) => {
    failing = null;
    if (glob) failing = { pattern: globPattern(glob), how };
    if (pattern) failing = { pattern: new RegExp(pattern, flags), how };
  },
  focus: ({ selector }) => {
    const doc = page.dom.window.document;
    const e = doc.activeElement;
    if (!e || e === doc.body) return { on: false, el: "the page itself" };
    return { on: Boolean(all(selector)[0]?.contains(e)), el: show(e) };
  },
};

// A page's own uncaught rejection lands here, and must not end the run.
process.on("unhandledRejection", (e) => page?.notes.push(String(e?.message ?? e)));

answer({ jsdom: version });
for (let asked = await ask(); asked; asked = await ask()) {
  try {
    answer({ ...(await DO[asked.do](asked)) });
  } catch (e) {
    const known = e instanceof Problem;
    answer(known ? { problem: e.message } : { problem: `a11y-announce.mjs: ${e.stack}` });
  }
}
process.exit(0);
