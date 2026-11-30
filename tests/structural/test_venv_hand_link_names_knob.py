"""Every by-hand venv link in using-git-worktrees honours the knob (#723).

`.skills/worktree_venv` `none` stops `worktree-create.sh` linking the main
checkout's `.venv`, because a shared venv lets one checkout's tooling rewrite
another's environment. A worktree something else made (the Agent tool's
`isolation: "worktree"`) never runs that script, so the docs tell the agent to
link by hand. #614 taught the reference's command to read the knob; #723
found that SKILL.md's Phase 3 bullet and the reference's fallback for an
unresolved main checkout both said "link", with no word of `none`, and that
"Link, don't re-create" then read as forbidding the provisioning `none` needs.
CannObserv/status set `none` and an agent working from SKILL.md alone would
have brought the link back.

The rule: a paragraph or list item that tells the agent to link a `.venv` (a
bare "link"/"Link", or `ln -s`) names `.skills/worktree_venv` and `none`
within itself, so no hand path reads without the knob.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
UGW = REPO / "skills" / "using-git-worktrees"
DOCS = [UGW / "SKILL.md", *sorted((UGW / "references").glob("*.md"))]

# An instruction to link: the bare verb (not "links", "symlinks" or
# "linking", which describe what a script does or what a doc covers), or the
# command itself.
LINK = re.compile(r"\b[Ll]ink\b|\bln -s\b")


def _blocks(text: str) -> list[str]:
    """Paragraphs, list items and fenced blocks; headings dropped."""
    out: list[str] = []
    cur: list[str] = []
    fence = False

    def flush() -> None:
        if cur:
            out.append("\n".join(cur))
            cur.clear()

    for line in text.splitlines():
        if line.startswith("```"):
            if fence:
                cur.append(line)
                flush()
                fence = False
            else:
                flush()
                cur.append(line)
                fence = True
            continue
        if fence:
            cur.append(line)
            continue
        if not line.strip() or line.startswith("#"):
            flush()
            continue
        if re.match(r"\s{0,3}(?:[-*]|\d+\.)\s", line):
            flush()
        cur.append(line)
    flush()
    return out


def _hand_links() -> list[tuple[Path, str]]:
    return [
        (doc, b)
        for doc in DOCS
        for b in _blocks(doc.read_text())
        if ".venv" in b and LINK.search(b)
    ]


def test_the_docs_still_give_a_hand_link():
    """A vacuity guard: the rule below means nothing if the matcher stops
    finding the instructions it is about."""
    found = {doc.name for doc, _ in _hand_links()}
    assert {"SKILL.md", "main-checkout.md"} <= found, found


@pytest.mark.parametrize(
    "doc,block",
    _hand_links(),
    ids=lambda v: v.name if isinstance(v, Path) else v.split("\n", 1)[0][:50],
)
def test_every_hand_link_names_worktree_venv_and_none(doc: Path, block: str):
    missing = [w for w in ("worktree_venv", "none") if w not in block]
    assert not missing, (
        f"{doc.relative_to(REPO)}: a by-hand .venv link that never names "
        f"{' or '.join(missing)} (#723):\n{block}"
    )
