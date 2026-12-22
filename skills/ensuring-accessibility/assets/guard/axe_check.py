# ensuring-accessibility guard asset axe_check.py v1
"""Run a vendored, SHA-pinned axe-core in every frame of a Playwright page.

Copied unedited by the ensuring-accessibility skill's `guard` mode, beside
`vendor/axe-core-<version>.min.js`, which the skill's `fetch-axe.sh` wrote
after checking it against the npm registry's integrity and the sha256 below.

- `load_axe(vendor_dir)` returns `(version, source)` and refuses a file whose
  sha256 isn't pinned here, so a tampered or half-written copy can't run;
- `tags_for(target)` maps the contract's target to axe's `runOnly` tags, plus
  `best-practice`, which a tag `runOnly` would otherwise drop;
- `axe_violations(page, source, tags)` injects axe into each frame that lacks
  it and runs it there with `iframes: false`, so every frame is scanned once
  and labelled with its URL. A frame that can't be scanned is reported as
  `frame-not-scanned`, never passed;
- `axe_check(page, context, source, tags)` asserts no violation, with one
  `[impact] rule — help (url)` line and up to five `at:` selectors each.

Duck-typed against Playwright's sync API (`page.frames`, `frame.evaluate`,
`frame.add_script_tag`), so importing it needs no Playwright.
`python3 axe_check.py --tags "WCAG 2.2 AA"` prints a target's tags.
"""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

AXE_SHA256 = {
    "4.14.1": "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c",
}
TARGET = re.compile(r"^WCAG 2\.([012]) (A|AA|AAA)$")
FILE = re.compile(r"^axe-core-(.+)\.min\.js$")
HAS_AXE = "() => !!window.axe"
RUN = """
async (options) => {
  const r = await axe.run(document, options);
  return r.violations.map(v => ({
    id: v.id, impact: v.impact, help: v.help, helpUrl: v.helpUrl,
    nodes: v.nodes.map(n => n.target.join(' ')),
  }));
}
"""


def tags_for(target: str) -> list:
    """axe `runOnly` tags for a contract target such as `WCAG 2.2 AA`."""
    m = TARGET.match(target)
    if not m:
        raise ValueError(f"target {target!r} is not 'WCAG 2.<0|1|2> <A|AA|AAA>'")
    minor, level = int(m.group(1)), m.group(2)
    tags = ["wcag2a"]
    if level != "A":
        tags.append("wcag2aa")
    if level == "AAA":
        tags.append("wcag2aaa")
    if minor >= 1:
        tags.append("wcag21a")
        if level != "A":
            tags.append("wcag21aa")
    if minor >= 2 and level != "A":
        tags.append("wcag22aa")
    return [*tags, "best-practice"]


def load_axe(vendor_dir: Path, known: dict | None = None) -> tuple:
    """`(version, source)` of the one pinned axe file in `vendor_dir`."""
    known = AXE_SHA256 if known is None else known
    found = Path(vendor_dir).glob("axe-core-*.min.js")
    files = sorted(p for p in found if FILE.match(p.name))
    if len(files) != 1:
        names = [p.name for p in files]
        want = "exactly one axe-core-<version>.min.js"
        raise RuntimeError(f"need {want} in {vendor_dir}: {names}")
    version = FILE.match(files[0].name).group(1)
    data = files[0].read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if known.get(version) != digest:
        raise RuntimeError(
            f"{files[0]} has sha256 {digest}, which this helper doesn't pin for {version}; "
            "re-run the skill's fetch-axe.sh and copy the matching axe_check.py"
        )
    return version, data.decode("utf-8")


def axe_violations(page, source: str, tags: list) -> list:
    """Violations in every frame, each with a `frame` key naming its URL."""
    options = {
        "runOnly": {"type": "tag", "values": list(tags)},
        "resultTypes": ["violations"],
        "iframes": False,
    }
    found = []
    for frame in page.frames:
        try:
            if not frame.evaluate(HAS_AXE):
                frame.add_script_tag(content=source)
            result = frame.evaluate(RUN, options)
        except Exception as e:  # noqa: BLE001 - any failure leaves the frame unscanned
            result = [
                {
                    "id": "frame-not-scanned",
                    "impact": "serious",
                    "help": f"axe could not run in this frame: {e}",
                    "helpUrl": "",
                    "nodes": [],
                }
            ]
        found += [{**v, "frame": frame.url} for v in result]
    return found


def format_violations(context: str, violations: list) -> str:
    lines = [f"{len(violations)} axe violations on {context}:"]
    for v in violations:
        lines.append(f"  [{v['impact']}] {v['id']} — {v['help']} ({v['helpUrl']})")
        lines.append(f"    frame: {v['frame']}")
        lines += [f"    at: {node}" for node in v["nodes"][:5]]
    return "\n".join(lines)


def axe_check(page, context: str, source: str, tags: list) -> None:
    violations = axe_violations(page, source, tags)
    assert not violations, format_violations(context, violations)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--tags":
        try:
            print(" ".join(tags_for(sys.argv[2])))
        except ValueError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(2)
    else:
        print('Usage: python3 axe_check.py --tags "WCAG 2.2 AA"', file=sys.stderr)
        sys.exit(2)
