"""What init-project-fastapi's tests share: its files, and HOST_RELEASE's table (#958)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "init-project-fastapi"
REFS = SKILL / "references"
CORE_CONFIG = REFS / "core-config-files.md"

_ROW = re.compile(r"^\| `(\d\d\.\d\d)` \| `(3\.\d+)` \| `(py3\d+)` \|$", re.M)

#: {Ubuntu release: (its python3, ruff's name for it)}, as core-config-files.md
#: tells the bootstrap.
HOST_RELEASES = {
    release: (version, tag)
    for release, version, tag in _ROW.findall(CORE_CONFIG.read_text())
}


def render(text: str, release: str) -> str:
    """*text* with HOST_RELEASE=*release*'s two placeholders filled in."""
    version, tag = HOST_RELEASES[release]
    return text.replace("<PYTHON_VERSION>", version).replace("<PYTHON_TAG>", tag)


def bash_blocks(text: str) -> list[str]:
    """The bodies of *text*'s bash fences, in order."""
    return re.findall(r"^```bash\n(.*?)^```", text, re.M | re.S)
