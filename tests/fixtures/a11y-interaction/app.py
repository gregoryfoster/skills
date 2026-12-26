"""A small site with every state the `interaction` tier drives (#888).

`FAULTS`, a comma-separated list, puts old faults back one at a time. Each is
one an adopter really had, or one the asset says it catches:

    no_escape    the filter ignores Escape
    covers       the filter stays open when focus leaves, over the next link
    covers_320   the same, but it covers the link only in a narrow window
    leak         the dialog isn't modal, so Tab reaches the page behind
    no_return    closing the dialog leaves focus on <body>
    no_focus     the dialog opens and focus stays on its button
    contrast     a low-contrast line inside the open filter
    drop_focus   the swap replaces the button that was pressed
    silent       the swap announces nothing
    live_table   aria-live on the results, so the whole list is read out
    inserted     the status line is replaced by a new one, text and all
    hidden_line  the status line is display:none
    behind       the save inside the dialog is announced behind it
    fail_silent  a failed request says nothing
    no_retry     the button is dead after a failure
    late_banner  the banner is served with its text, which never changes
    back         a link swaps <body>, and Back restores it without listeners
    error_page   a low-contrast line on the 404 page
    signed_out   a low-contrast line only a signed-out reader sees
    sticky       no scroll padding, so the footer hides the focused link
    wide         a 500 px block

`/widgets` holds good widgets of the kinds a test tends to fail wrongly (a
dialog that waits for its animation, a menu that closes a moment late, text
that is unhidden or written in steps). Its own faults:

    shift_leak      Shift+Tab leaves the script-built dialog
    inner_escape    the dialog's field swallows Escape
    contrast_modal  a low-contrast line in that dialog
    dark_panel      a low-contrast line in the open tips, in the dark theme
    dead_menu       Back restores the phone menu open, with no listeners
    slow_dead_menu  the same, a second later
    late_table      a second region reads out a table after the first is done
    no_tab_stop     the tips button can't be reached by Tab

Run as a script it serves on $PORT.
"""

import http.server
import os
import time
import urllib.parse

FAULTS = sorted(filter(None, os.environ.get("FAULTS", "").split(",")))

HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{title}</title><meta name="viewport" content="width=device-width">
<style>
body {{ margin: 0; font: 16px sans-serif; color: #111; background: #fff; }}
html {{ scroll-behavior: smooth; scroll-padding-bottom: {pad}; }}
#panel {{ position: absolute; background: #fff; border: 1px solid #333;
  width: 300px; height: 160px; }}
#foot {{ position: sticky; bottom: 0; background: #eee; height: 60px; }}
{aside}
.sr {{ position: absolute; width: 1px; height: 1px; overflow: hidden; }}
.bad {{ color: #ccc; }}
a, button {{ display: inline-block; min-height: 24px; }}
</style></head><body>"""

LIST = """
<header><nav aria-label="Site"><a id="other" href="/other">Other page</a></nav></header>
<main id="main"><h1>List</h1>{wide}{account}
<div role="status" id="banner">{banner}</div>
<button id="toggle" aria-expanded="false" aria-controls="panel">Filter</button>
<div id="panel" role="group" aria-label="Filter" hidden>
  <label><input type="checkbox"> One</label><p{bad}>Pick one</p></div>
<div style="height: 150px"><a href="/r99">First</a></div>
<p id="status" role="status"{hidden}></p>
<div id="results" tabindex="-1"{live}><div id="wrap"><button id="next">Next page</button></div>
<ul>{rows}</ul></div>
<label for="q">Search</label> <input id="q">
<button id="del" aria-label="Delete Row 1">Delete</button>
<dialog id="dlg" aria-labelledby="dt"><h2 id="dt">Delete row</h2>
  <p id="dlg-status" role="status"></p>
  <button id="save">Save</button> <button id="cancel">Cancel</button></dialog>
</main><footer id="foot">Sticky footer</footer>
"""

WIDGETS = """
<header><button id="burger" aria-expanded="false">Menu</button>
<nav id="phone" aria-label="Phone" hidden><a id="away" href="/other">Other page</a></nav></header>
<main id="main"><h1>Widgets</h1>
<button id="ask">Ask</button>
<div id="modal" role="dialog" aria-modal="true" aria-label="Ask" hidden>
  <p{modal_bad}>Your name</p><input id="name" aria-label="Name"> <button id="ok">OK</button></div>
<button id="actions" aria-haspopup="menu" aria-expanded="false">Actions</button>
<div id="menu" role="menu" aria-label="Actions" hidden>
  <button role="menuitem" tabindex="-1">Edit</button></div>
<div><a href="/r1">After the menu</a></div>
<details id="more"><summary>More</summary><p>Some more</p></details>
<button id="tips" aria-expanded="false"{tab}>Tips</button>
<div id="tips-panel" hidden><a href="/tip">A tip</a><p id="tip">Mind the gap</p></div>
<label class="box"><input type="checkbox" id="box"><span class="tick"></span> Agree</label>
<button id="steps">Steps</button> <button id="load">Load</button>
<button id="reveal">Reveal</button> <button id="show">Show</button>
<p role="status" id="line"></p>
<p role="status" id="line2"><span style="display: contents"><b hidden>2 rows</b></span></p>
<p role="alert" id="gone" hidden>4 rows</p>
<div id="later" aria-live="polite"></div>
<div id="list" tabindex="-1">List</div>
</main>
"""

WIDGET_CSS = """<style>
#phone, #burger { display: none; }
@media (max-width: 600px) { #burger { display: inline-block; } #phone:not([hidden]) { display: block; } }
#modal { position: fixed; top: 100px; left: 50px; background: #fff; border: 1px solid #333; }
#menu:not([hidden]) { position: absolute; background: #fff; width: 300px; height: 100px; }
.box { position: relative; display: block; }
.box input { position: absolute; opacity: 0; width: 20px; height: 20px; margin: 0; }
.tick { position: relative; display: inline-block; width: 20px; height: 20px; background: #ddd; }
</style>"""

WIDGET_SCRIPT = """<script>
const F = new Set(%s), $ = id => document.getElementById(id);
const dark = localStorage.theme === 'dark';
if (dark) { document.documentElement.style.background = '#fff'; document.body.style.borderTop = '1px solid #000'; }
if (dark && F.has('dark_panel')) $('tip').className = 'bad';
const toggle = (b, p) => { p.hidden = !p.hidden; b.setAttribute('aria-expanded', String(!p.hidden)); };
function wire() {
  $('burger').onclick = () => toggle($('burger'), $('phone'));
  for (const e of [$('burger'), $('phone')]) e.addEventListener('keydown', ev => {
    if (ev.key === 'Escape' && !$('phone').hidden) { toggle($('burger'), $('phone')); $('burger').focus(); }
  });
}
wire();
// A script-built dialog: focus moves in after its animation, and back after another.
const modal = $('modal'), close = () => { modal.hidden = true; setTimeout(() => $('ask').focus(), 150); };
$('ask').onclick = () => { modal.hidden = false; setTimeout(() => $('name').focus(), 300); };
$('ok').onclick = close;
document.addEventListener('keydown', ev => {
  if (modal.hidden) return;
  if (ev.key === 'Escape') close();
  if (ev.key !== 'Tab' || (ev.shiftKey && F.has('shift_leak'))) return;
  ev.preventDefault();
  (document.activeElement === $('name') ? $('ok') : $('name')).focus();
});
if (F.has('inner_escape')) $('ok').addEventListener('keydown', ev => {
  if (ev.key === 'Escape') ev.stopPropagation();
});
// A menu button: opens on ArrowDown, and closes a moment after focus leaves.
const menu = $('menu'), item = menu.querySelector('button');
const shut = () => { menu.hidden = true; $('actions').setAttribute('aria-expanded', 'false'); };
$('actions').onkeydown = ev => {
  if (ev.key === 'ArrowDown') { menu.hidden = false; $('actions').setAttribute('aria-expanded', 'true'); item.focus(); }
};
menu.addEventListener('focusout', () => setTimeout(shut, 200));
menu.onkeydown = ev => { if (ev.key === 'Escape') { shut(); $('actions').focus(); } };
$('tips').onclick = () => toggle($('tips'), $('tips-panel'));
for (const e of [$('tips'), $('tips-panel')]) e.addEventListener('keydown', ev => {
  if (ev.key === 'Escape') { $('tips-panel').hidden = false; toggle($('tips'), $('tips-panel')); $('tips').focus(); }
});
$('steps').onclick = () => {
  $('line').innerHTML = '<span></span> <span></span>';
  $('line').children[0].textContent = '3';
  setTimeout(() => { $('line').children[1].textContent = 'rows'; }, 60);
};
$('load').onclick = () => {
  $('line').textContent = 'Loading';
  setTimeout(() => { $('line').textContent = '5 rows'; $('list').focus(); }, 600);
  if (F.has('late_table')) setTimeout(() => { $('later').textContent = 'A B C D'; }, 1200);
};
$('reveal').onclick = () => { $('gone').hidden = false; };
$('show').onclick = () => { $('line2').querySelector('b').hidden = false; };
if (F.has('dead_menu') || F.has('slow_dead_menu')) $('away').onclick = ev => {
  ev.preventDefault();
  const old = document.body.innerHTML;
  document.body.innerHTML = '<main><h1>Other</h1></main>';
  history.pushState({}, '', '/other');
  window.onpopstate = async () => {
    if (F.has('slow_dead_menu')) await fetch('/slow');
    document.body.innerHTML = old;
  };
};
</script></body></html>"""

SCRIPT = """<script>
const F = new Set(%s), $ = id => document.getElementById(id);
function wire() {
  const t = $('toggle'), p = $('panel'), d = $('dlg');
  const close = back => {
    p.hidden = true; t.setAttribute('aria-expanded', 'false'); if (back) t.focus();
  };
  t.onclick = () => { p.hidden = !p.hidden; t.setAttribute('aria-expanded', String(!p.hidden)); };
  if (!F.has('no_escape')) for (const e of [t, p])
    e.addEventListener('keydown', ev => { if (ev.key === 'Escape') close(true); });
  if (!F.has('covers') && !F.has('covers_320')) p.addEventListener('focusout', ev => {
    if (!p.contains(ev.relatedTarget) && ev.relatedTarget !== t) close(false);
  });
  $('del').onclick = () => {
    if (F.has('leak')) d.show(); else d.showModal();
    if (F.has('no_focus')) { d.close(); d.setAttribute('open', ''); $('del').focus(); }
  };
  $('cancel').onclick = () => d.close();
  $('save').onclick = () => { $(F.has('behind') ? 'status' : 'dlg-status').textContent = 'Saved'; };
  if (F.has('no_return')) d.addEventListener('close', () => setTimeout(() => document.activeElement.blur(), 120));
  $('q').oninput = ev => {
    clearTimeout(window.typing);
    window.typing = setTimeout(() => { $('status').textContent = 'Results for ' + ev.target.value; }, 150);
  };
  $('next').onclick = async () => {
    let r;
    try { r = await fetch('/data?p=2'); if (!r.ok) throw new Error(); } catch {
      if (F.has('no_retry')) $('next').onclick = null;
      if (F.has('fail_silent')) return;
      const a = document.createElement('p');
      a.setAttribute('role', 'alert');
      a.innerHTML = '<span aria-hidden="true">!</span> Failed: <b>try again</b>';
      $('main').append(a);
      return;
    }
    document.querySelectorAll('[role=alert]').forEach(a => a.remove());
    document.querySelector('#results ul').innerHTML = await r.text();
    if (F.has('drop_focus')) $('wrap').innerHTML = '<button id="next">Next page</button>';
    if (F.has('inserted')) $('status').outerHTML = '<p id="status" role="status">3 rows</p>';
    else if (!F.has('silent')) $('status').textContent = '3 rows';
    history.pushState({}, '', '/?p=2');
  };
}
wire();
if (location.search === '?flash=1' && !F.has('late_banner')) {
  const text = $('banner').textContent;
  $('banner').textContent = '';
  setTimeout(() => { $('banner').textContent = text; }, 200);
}
if (F.has('back')) {
  $('other').onclick = ev => {
    ev.preventDefault();
    const old = document.body.innerHTML;
    document.body.innerHTML = '<main><h1>Other</h1></main>';
    history.pushState({}, '', '/other');
    window.onpopstate = () => { document.body.innerHTML = old; };
  };
} else window.addEventListener('popstate', () => location.reload());
</script></body></html>"""


def _head(title: str, pad: str = "0") -> str:
    aside = "@media (min-width: 600px) { #panel { left: 500px; } }"
    aside = aside if "covers_320" in FAULTS else ""
    return HEAD.format(title=title, pad=pad, aside=aside)


def _list_page(query: str, signed_in: bool) -> str:
    bad = ' class="bad"'
    account = "<p>Signed in</p>"
    if not signed_in:
        account = f"<p{bad if 'signed_out' in FAULTS else ''}>Signed out</p>"
    body = LIST.format(
        wide='<div style="width: 500px">wide</div>' if "wide" in FAULTS else "",
        account=account,
        banner="Alias saved." if query == "flash=1" else "",
        bad=bad if "contrast" in FAULTS else "",
        hidden=' style="display: none"' if "hidden_line" in FAULTS else ' class="sr"',
        live=' aria-live="polite"' if "live_table" in FAULTS else "",
        rows="".join(f'<li><a href="/r{i}">Row {i}</a></li>' for i in range(40)),
    )
    pad = "0" if "sticky" in FAULTS else "70px"
    return _head("List", pad) + body + SCRIPT % FAULTS


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        status, where = 200, None
        if url.path == "/":
            signed_in = "user=1" in (self.headers.get("Cookie") or "")
            body = _list_page(url.query, signed_in)
        elif url.path == "/data":
            body = "".join(f'<li><a href="/{x}">{x}</a></li>' for x in "ABC")
        elif url.path == "/widgets":
            body = (
                _head("Widgets")
                + WIDGET_CSS
                + WIDGETS.format(
                    modal_bad=' class="bad"' if "contrast_modal" in FAULTS else "",
                    tab=' tabindex="-1"' if "no_tab_stop" in FAULTS else "",
                )
            )
            body += WIDGET_SCRIPT % FAULTS
        elif url.path == "/drawer":
            body = _head("Drawer").replace("body {", "body { overflow-x: hidden;", 1)
            body += '<main><h1>Drawer</h1></main><div style="width: 600px">x</div>'
        elif url.path == "/slow":
            time.sleep(1)
            body = "slow"
        elif url.path == "/admin":
            refused = self.headers.get("X-User") == "reader"
            status = 403 if refused else 200
            body = _head("Admin") + "<main><h1>Admin</h1></main></body></html>"
        elif url.path == "/moved":
            status, where, body = 302, "/other", ""
        elif url.path == "/other":
            body = _head("Other") + "<main><h1>Other</h1></main></body></html>"
        else:
            status = 404
            bad = ' class="bad"' if "error_page" in FAULTS else ""
            body = _head("Not found") + f"<main><h1>Not found</h1><p{bad}>No such page"
            body += "</p></main></body></html>"
        data = body.encode()
        self.send_response(status)
        if where:
            self.send_header("Location", where)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    address = ("127.0.0.1", int(os.environ["PORT"]))
    http.server.ThreadingHTTPServer(address, Handler).serve_forever()
