"""Every workflow a skill templates pins its actions by SHA, one SHA per action (#960).

`init-project-fastapi`'s CI template said `checkout@v4` and `setup-uv@v5` long
after both had moved, since Dependabot moves an adopter's copy and never ours.
A tag can also be moved by whoever controls it, and `setup-uv` has published no
major tag since v8. So each template names a commit, with its version beside
it, as `curating-context`'s has since #675.

One SHA per action is what keeps them from drifting apart again. This repo's
own Dependabot moves `checkout` in `context-cadence.yml`, which
`test_cadence_checkout_pin.py` holds the cadence template to, and this holds
the rest to that one.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USES = re.compile(r"^\s*(?:- )?uses: ([\w.-]+/[\w./-]+)@(.+)$", re.M)
KINDS = {".md", ".yml", ".yaml", ".tmpl"}
PINNED = re.compile(r"[0-9a-f]{40} # v\d+\.\d+\.\d+")


def uses() -> list[tuple[str, str, str]]:
    """(where, action, ref) for each `uses:` in a skill's docs and templates."""
    return [
        (str(path.relative_to(ROOT)), action, ref.strip())
        for path in sorted((ROOT / "skills").rglob("*"))
        if path.suffix in KINDS and path.is_file()
        for action, ref in USES.findall(path.read_text())
    ]


def test_the_templates_are_read():
    found = {(Path(where).name, action) for where, action, _ in uses()}
    for name, action in (
        ("github-ci.md", "actions/checkout"),
        ("github-ci.md", "astral-sh/setup-uv"),
        ("private-index.md", "google-github-actions/auth"),
        ("ci-drift-job.md", "astral-sh/setup-uv"),
        ("workflow.md", "actions/checkout"),
    ):
        assert (name, action) in found, (name, action)


def test_each_is_a_commit_with_its_version_beside_it():
    loose = [f"{w}: {a}@{r}" for w, a, r in uses() if not PINNED.fullmatch(r)]
    assert not loose, "pin by SHA, `@<sha40> # vX.Y.Z`:\n" + "\n".join(loose)


def test_one_action_has_one_pin():
    pins: dict[str, dict[str, list[str]]] = {}
    for where, action, ref in uses():
        pins.setdefault(action, {}).setdefault(ref, []).append(where)
    split = {action: refs for action, refs in pins.items() if len(refs) > 1}
    assert not split, f"raise every copy together: {split}"
