"""One pattern a page, for both tiers that listen to a swap (#888).

Each is a real way to write a swap that the `announce` tier once judged
differently from a browser (CR 6340-6354). `PAGES` maps a name to what the
scenario adds to `press: "#b"` and `says: "Saved"`, and `b`, the page's body,
where `#s` is an empty status line. The `announce` tests run them in jsdom, and
the same list goes through the `interaction` tier in Chromium, so the two can't
come to disagree without a test saying so. The two marked #927 were never judged
differently: they hold that a page may wait before it moves focus.
"""

SAY = "s.textContent='Saved'"
B = f'<button id="b" onclick="{SAY}">Save</button>'
POST = "fetch('/csrf', {method: 'POST'}).then(r => r.text()).then(t => { s.textContent = t; })"

MOVE = "setTimeout(() => { r.focus(); setTimeout(() => { s.textContent = 'Saved'; }, 300); }, 300);"


def _pager(after: str) -> dict:
    """The link pressed is in the region swapped, which then takes focus."""
    return {
        "focus": "#r",
        "request": "**/ok",
        "fails": "Failed",
        "b": '<div id="r" tabindex="-1" aria-label="Results"><a id="b" href="/other">'
        "Next</a></div><script>b.onclick = (e) => { e.preventDefault(); "
        "s.textContent = ''; fetch('/ok').then(got => { if (!got.ok) throw 0; "
        f"r.innerHTML = '<p>Page 2</p>'; {after} }})"
        ".catch(() => { s.textContent = 'Failed'; }); };</script>",
    }


def _named(selector: str, body: str) -> dict:
    return {"press": selector, "b": body}


def _button(script: str, **more) -> dict:
    return {"b": f'<button id="b" onclick="{script}">Save</button>', **more}


GOOD = {
    # 6348: the control, or the message, comes late.
    "lazy": {
        "b": "<div id='l'></div><script>setTimeout(() => { l.innerHTML = "
        "'<button id=b>Save</button>'; b.onclick = () => { s.textContent = 'Saved'; }; "
        "}, 300);</script>"
    },
    "in view": {
        "b": "<div id='l'>.</div><script>new IntersectionObserver((seen, o) => { "
        "if (!seen[0].isIntersecting) return; o.disconnect(); "
        "l.innerHTML = '<button id=b>Save</button>'; "
        "b.onclick = () => { s.textContent = 'Saved'; }; }).observe(l);</script>"
    },
    "said on load": {
        "b": B + "<script>s.textContent = '';"
        "addEventListener('DOMContentLoaded', () => setTimeout(() => "
        "{ s.textContent = 'Ready'; }));</script>"
    },
    # #927: focus is on the page itself for 300 ms, and the line comes 300 ms later.
    "focus waits too": _pager(MOVE),
    # 6349: the address holds what a browser encodes.
    "encoded": {"b": B + "<p>lodge hall, caf\u00e9, 'x'</p>"},
    "inner text": _button("s.innerText='Saved'"),
    # 6351, 6354: what a browser sends, and a page's own Request.
    "origin": _button(POST, says="Same origin"),
    "origin by XHR": _button(
        "const x = new XMLHttpRequest(); x.open('POST', '/csrf'); "
        "x.onload = () => { s.textContent = x.responseText; }; x.send();",
        says="Same origin",
    ),
    "request object": _button(
        "fetch(new Request('/echo', {method: 'POST', headers: {'X-Kind': 'k'}}))"
        ".then(r => r.text()).then(t => { s.textContent = t.split(',')[1]; })",
        says="k",
    ),
    "cookie from a fetch": _button(
        "fetch('/echo', {method: 'POST'}).then(() => "
        "fetch('/echo', {method: 'POST'})).then(r => r.text())"
        ".then(t => { s.textContent = t.includes('posted=1') ? 'Saved' : t; })"
    ),
    "redirect": _button(
        "fetch('/hop').then(r => { s.textContent = "
        "r.url.startsWith(location.origin) ? 'Saved' : r.url; })"
    ),
    # 6352: names as Playwright works them out.
    "label round a select": {
        **_named(
            'role=combobox[name="Kind"]',
            f'<label>Kind <select onkeydown="{SAY}"><option>One</select></label>',
        ),
    },
    "hidden words": _named(
        'role=button[name="Save"]',
        f'<button onclick="{SAY}">Save<span hidden> (busy)</span></button>',
    ),
    "block words": _named(
        'role=button[name="Save all"]',
        f'<button onclick="{SAY}"><div>Save</div><div>all</div></button>',
    ),
    "placeholder": _named(
        'role=textbox[name="Find"]', f'<input placeholder="Find" onkeydown="{SAY}">'
    ),
    "labelled by": _named(
        'role=button[name="Save row"]',
        f'<b id="t">Save row</b><button aria-labelledby="t" onclick="{SAY}">x</button>',
    ),
    "hidden twin": _named(
        'role=button[name="Save"]',
        f'<div hidden><button aria-label="Save">x</button></div><p aria-hidden="true"><button tabindex="-1">'
        f'Save</button></p><button onclick="{SAY}">Save</button>',
    ),
    "single quotes": _named("role=button[name='Save']", B),
    "any case": _named('role=button[name="save" i]', B),
    "arrows in a name": _named(
        'main >> role=button[name="Next >> last"]',
        f'<button onclick="{SAY}">Next >> last</button>',
    ),
    # 6353: keys.
    "enter after typing": {
        "type": "ab\n",
        "b": f'<form onsubmit="event.preventDefault(); {SAY}"><input id="b"></form>',
    },
    "key code": {
        "b": f'<button id="b" onkeydown="if (event.keyCode === 13) {SAY}">Save</button>'
    },
    "key press": {
        "b": f'<button id="b" onkeypress="if (event.code === \'Enter\') {SAY}">Save</button>'
    },
    "with control": {
        "key": "Control+Enter",
        "b": f'<textarea id="b" aria-label="Note" '
        f"onkeydown=\"if (event.ctrlKey && event.key === 'Enter') {SAY}\"></textarea>",
    },
    "one letter": {
        "key": "x",
        "b": f'<input id="b" aria-label="x" oninput="if (this.value === \'x\') {SAY}">',
    },
    # A typed box is full after the first try, so the page is loaded again.
    "typed, failed, typed again": {
        "type": "ab",
        "says": "Results for ab",
        "request": "**/ok?q=*",
        "fails": "Failed",
        "b": '<input id="b" aria-label="q"><script>let t; b.oninput = () => { '
        "clearTimeout(t); t = setTimeout(() => fetch('/ok?q=' + b.value)"
        ".then(r => { if (!r.ok) throw 0; s.textContent = 'Results for ' + b.value; })"
        ".catch(() => { s.textContent = 'Failed'; }), 100); };</script>",
    },
    "new window": {
        "b": f'<a id="b" href="/other" target="_blank" onclick="{SAY}">Save</a>'
    },
}

FAILS = "focus is on the page itself, not on"
# Each with what the report must say in jsdom. Chromium only has to fail it too.
BAD = {
    # 6340: it says "Saved" and is gone.
    "form not stopped": (
        {
            "press": "#b",
            "b": f'<form action="/other" onsubmit="{SAY}"><button id="b">Save</button></form>',
        },
        "loads another page",
    ),
    "reload": (_button(f"{SAY}; location.reload()"), "loads another page"),
    "link": (
        {"b": f'<a id="b" href="/other" onclick="{SAY}">Save</a>'},
        "loads another page",
    ),
    # 6341, 6344: focus is lost, however soon the control is back.
    "disabled while loading": (
        _button(
            "this.disabled = true; fetch('/ok').then(r => r.text()).then(t => "
            "{ this.disabled = false; s.textContent = t; })"
        ),
        FAILS,
    ),
    "fieldset disabled": (
        {
            "b": '<fieldset id="f"><button id="b" onclick="f.disabled = true; '
            f'{SAY}">Save</button></fieldset>'
        },
        FAILS,
    ),
    "made inert": (
        {
            "b": f'<div id="w"><button id="b" onclick="w.inert = true; {SAY}">'
            "Save</button></div>"
        },
        FAILS,
    ),
    "made invisible": (_button(f"this.style.visibility = 'hidden'; {SAY}"), FAILS),
    "already inert": (
        {"b": f"<div inert>{B}</div>"},
        "#b can't take focus",
    ),
    "focus leaves late": (
        _button(f"{SAY}; setTimeout(() => this.blur(), 1150)"),
        FAILS,
    ),
    # #927: and it stays there.
    "focus never follows": (
        _pager(SAY),
        "focus is on the page itself, not on #r",
    ),
    "focus lost on failure": (
        {
            "request": "**/ok",
            "fails": "Failed",
            "b": '<div id="w"><button id="b">Save</button></div><script>b.onclick = () => '
            "fetch('/ok').then(r => { if (!r.ok) throw 0; s.textContent = 'Saved'; })"
            ".catch(() => { w.innerHTML = '<button id=b>Save</button>'; "
            "s.textContent = 'Failed'; });</script>",
        },
        r"on a 500: focus is on the page itself",
    ),
    "not a tab stop": (
        {"b": f'<button id="b" tabindex="-1" onclick="{SAY}">Save</button>'},
        "Tab never reaches #b",
    ),
    # 6343: two fields and no button.
    "enter submits nothing": (
        {
            "b": f'<form onsubmit="event.preventDefault(); {SAY}">'
            '<input id="b" aria-label="a"><input aria-label="b"></form>'
        },
        "nothing was announced",
    ),
    # 6345: a browser runs it before anything is listening.
    "module banner": (
        {
            "press": None,
            "b": f'<script type="module">document.getElementById("s").{SAY[2:]}</script>',
        },
        "nothing was announced",
    ),
    # 6346: typing that a browser refuses.
    "read only": (
        {
            "type": "a",
            "b": f'<input id="b" aria-label="a" readonly oninput="{SAY}">',
        },
        "nothing was announced",
    ),
    "too long": (
        {
            "type": "abc",
            "b": '<input id="b" aria-label="a" maxlength="2" '
            f"oninput=\"if (this.value === 'abc') {SAY}\">",
        },
        "nothing was announced",
    ),
    "typing stopped": (
        {
            "type": "a",
            "b": '<input id="b" aria-label="a" onbeforeinput="event.preventDefault()" '
            f'oninput="{SAY}">',
        },
        "nothing was announced",
    ),
}


def scenario(name: str, page: dict) -> dict:
    made = {"name": name, "press": "#b", "says": "Saved", **page}
    made["url"] = "/page?b=" + made.pop("b").replace("&", "%26").replace(
        "+", "%2B"
    ).replace("#", "%23")
    if made["press"] is None:
        del made["press"]
    return made
