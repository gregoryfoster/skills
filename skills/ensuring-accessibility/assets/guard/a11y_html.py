# ensuring-accessibility guard asset a11y_html.py v1
"""Accessible-name and reference checks over HTML, with the standard library.

Copied unedited by the ensuring-accessibility skill's `guard` mode; the
skill's `audit` mode also runs its own copy over any repo's templates. Two
entry points:

- `check_template(source)` reads raw Jinja, Blade or HTML template source;
- `check_document(html)` reads a rendered page or an HTMX fragment.

Rules (each finding names one):

- `control-name`: an `input` (not hidden), `select` or `textarea` needs a name
  from `aria-label`, `aria-labelledby`, a `<label for>` with text, or a
  wrapping `<label>` (which names only its first control, and none when it has
  its own `for`). A `placeholder` and a `title` are not names. Submit and reset
  inputs have a default name; a button input needs `value`, an image input
  `alt`.
- `icon-only-name`: a `button` or `a href` needs text, an `img` with `alt`, or
  `aria-label` / `aria-labelledby`. Text under `aria-hidden="true"` doesn't
  count; template output (`{{ }}`, `@lang(...)`) does.
- `img-alt`: an `img` needs an `alt` attribute; `alt=""` marks it decorative.
- `title-attr` (templates only): `title=` carries no information; an
  `iframe` is exempt, as `title` is its name.
- `dangling-ref` (full documents only): every `for`, `aria-labelledby` and
  `aria-describedby` id exists on the page. A fragment may point at its
  parent page, so a document with no `<html>` or `<body>` is exempt.

In template source, a tag built by template syntax outside a quoted value
(`<input {{ attrs }}>`, `<input @if($x) disabled @endif>`) and a control with a
templated `id` can't be judged, so they are **skipped** and counted, never
guessed. Template comments are blanked first, keeping line numbers.

Run `python3 a11y_html.py --help` for the command line.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser

VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "source",
    "track",
    "wbr",
}
LABELABLE = {"input", "select", "textarea", "button", "meter", "output", "progress"}
RAW_TEXT = {"script", "style"}
NAMELESS_INPUTS = {"hidden"}
DEFAULT_NAMED_INPUTS = {"submit", "reset"}
TEMPLATE_TEXT = re.compile(r"\{\{|\{%|\{!!|(^|[\s>])@[A-Za-z]")
TEMPLATE_IN_TAG = re.compile(r"\{\{|\{%|\{!!|\s@[A-Za-z]")
QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
COMMENTS = re.compile(r"\{#.*?#\}|\{\{--.*?--\}\}", re.DOTALL)
REF_ATTRS = ("aria-labelledby", "aria-describedby")


@dataclass
class Finding:
    rule: str
    line: int
    message: str


@dataclass
class Skipped:
    line: int
    reason: str


@dataclass
class Node:
    tag: str
    attrs: dict
    line: int
    parent: Node | None = None
    children: list = field(default_factory=list)
    templated: bool = False

    def attr(self, name: str) -> str | None:
        return self.attrs.get(name)

    def hidden(self) -> bool:
        return (self.attr("aria-hidden") or "").strip().lower() == "true"


class _Tree(HTMLParser):
    def __init__(self, template: bool):
        super().__init__(convert_charrefs=True)
        self.template = template
        self.root = Node("#root", {}, 0)
        self.stack = [self.root]
        self.raw = 0

    def handle_starttag(self, tag, attrs):
        text = self.get_starttag_text() or ""
        templated = self.template and bool(TEMPLATE_IN_TAG.search(QUOTED.sub("", text)))
        values = {k: ("" if v is None else v) for k, v in attrs}
        node = Node(tag, values, self.getpos()[0], self.stack[-1], templated=templated)
        self.stack[-1].children.append(node)
        if tag in RAW_TEXT:
            self.raw += 1
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break
        if tag in RAW_TEXT and self.raw:
            self.raw -= 1

    def handle_data(self, data):
        if not self.raw and data:
            self.stack[-1].children.append(data)


def _parse(source: str, template: bool) -> Node:
    if template:
        source = COMMENTS.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), source)
    tree = _Tree(template)
    tree.feed(source)
    tree.close()
    return tree.root


def _walk(node: Node):
    for child in node.children:
        if isinstance(child, Node):
            yield child
            yield from _walk(child)


def _text(node: Node) -> str:
    """Visible text: data, `img` alt, template output; not under aria-hidden."""
    parts = []
    for child in node.children:
        if isinstance(child, str):
            parts.append(child)
        elif not child.hidden():
            if child.tag == "img":
                parts.append(child.attr("alt") or "")
            elif child.tag not in RAW_TEXT:
                parts.append(_text(child))
    return " ".join(p for p in parts if p.strip())


def _is_control(node: Node) -> bool:
    if node.tag in ("select", "textarea"):
        return True
    if node.tag == "input":
        return (node.attr("type") or "text").lower() not in NAMELESS_INPUTS
    return False


def _labelled_by_wrap(root: Node) -> set:
    """The controls a wrapping `<label>` with no `for` names: its first one."""
    named = set()
    for label in _walk(root):
        if label.tag != "label" or label.attr("for") is not None:
            continue
        if not _text(label).strip():
            continue
        for d in _walk(label):
            if d.tag in LABELABLE:
                named.add(id(d))
                break
    return named


def _label_for_ids(root: Node) -> set:
    return {
        n.attr("for")
        for n in _walk(root)
        if n.tag == "label" and n.attr("for") and _text(n).strip()
    }


def _has_aria_name(node: Node) -> bool:
    return bool((node.attr("aria-label") or "").strip()) or bool(
        (node.attr("aria-labelledby") or "").strip()
    )


def _control_named(node: Node, for_ids: set, wrapped: set) -> bool:
    if _has_aria_name(node) or id(node) in wrapped:
        return True
    if node.attr("id") and node.attr("id") in for_ids:
        return True
    if node.tag == "input":
        kind = (node.attr("type") or "text").lower()
        if kind in DEFAULT_NAMED_INPUTS:
            return True
        if kind == "button":
            return bool((node.attr("value") or "").strip())
        if kind == "image":
            return bool((node.attr("alt") or "").strip())
    return False


def _check(root: Node, template: bool) -> tuple[list, list]:
    found, skipped = [], []
    for_ids = _label_for_ids(root)
    wrapped = _labelled_by_wrap(root)
    for n in _walk(root):
        tag = f"<{n.tag}>"
        if n.templated:
            if _is_control(n) or n.tag in ("button", "a", "img"):
                skipped.append(Skipped(n.line, f"{tag} is built by template syntax"))
            continue
        if _is_control(n):
            ident = n.attr("id") or ""
            if template and TEMPLATE_TEXT.search(ident) and not _has_aria_name(n):
                skipped.append(Skipped(n.line, f"{tag} has a templated id"))
            elif not _control_named(n, for_ids, wrapped):
                why = "; a placeholder is not a label" if n.attr("placeholder") else ""
                msg = f"{tag} has no accessible name{why}"
                found.append(Finding("control-name", n.line, msg))
        elif n.tag == "button" or (n.tag == "a" and n.attr("href") is not None):
            if not (_has_aria_name(n) or _text(n).strip()):
                msg = f"{tag} has no text or aria-label"
                found.append(Finding("icon-only-name", n.line, msg))
        if n.tag == "img" and n.attr("alt") is None:
            msg = '<img> has no alt (alt="" if decorative)'
            found.append(Finding("img-alt", n.line, msg))
        if template and "title" in n.attrs and n.tag not in ("iframe", "title"):
            msg = f"<{n.tag} title=> carries information"
            found.append(Finding("title-attr", n.line, msg))
    return found, skipped


def check_template(source: str) -> tuple[list, list]:
    """Findings and skipped tags in raw template source."""
    return _check(_parse(source, template=True), template=True)


def is_full_document(html: str) -> bool:
    root = _parse(html, template=False)
    return any(n.tag in ("html", "body") for n in _walk(root))


def check_document(html: str) -> list:
    """Findings in a rendered page; reference checks on full documents only."""
    root = _parse(html, template=False)
    found, _ = _check(root, template=False)
    if any(n.tag in ("html", "body") for n in _walk(root)):
        ids = {n.attr("id") for n in _walk(root) if n.attr("id")}
        for n in _walk(root):
            refs = []
            if n.tag == "label" and n.attr("for"):
                refs.append(("for", n.attr("for")))
            for attr in REF_ATTRS:
                refs += [(attr, ref) for ref in (n.attr(attr) or "").split()]
            for attr, ref in refs:
                if ref not in ids:
                    msg = f"'{ref}' in <{n.tag} {attr}> matches no id on the page"
                    found.append(Finding("dangling-ref", n.line, msg))
    return sorted(found, key=lambda f: f.line)


def count_controls(html: str) -> int:
    root = _parse(html, template=False)
    return sum(1 for n in _walk(root) if _is_control(n) or n.tag == "button")


USAGE = """\
Usage: python3 a11y_html.py (--template | --document) FILE... | --help

Checks each FILE and prints one tab-separated line per result:

  finding  <file>  <line>  <rule>  <message>
  skipped  <file>  <line>  <reason>        (--template only)

--template reads raw Jinja, Blade or HTML source; --document reads rendered
HTML. Exit 0: no finding. Exit 1: at least one finding. Exit 2: a bad
argument or an unreadable file (nothing is printed for it).
"""


def main(argv: list) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE, end="")
        return 0 if argv else 2
    mode, files = argv[0], argv[1:]
    if mode not in ("--template", "--document") or not files:
        print(USAGE, end="", file=sys.stderr)
        return 2
    rows, any_found = [], False
    for path in files:
        try:
            with open(path, encoding="utf-8") as f:
                source = f.read()
        except (OSError, UnicodeDecodeError) as e:
            print(f"ERROR: cannot read {path}: {e}", file=sys.stderr)
            return 2
        if mode == "--template":
            found, skipped = check_template(source)
        else:
            found, skipped = check_document(source), []
        any_found = any_found or bool(found)
        rows += [f"finding\t{path}\t{f.line}\t{f.rule}\t{f.message}" for f in found]
        rows += [f"skipped\t{path}\t{s.line}\t{s.reason}" for s in skipped]
    for row in rows:
        print(row)
    return 1 if any_found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
