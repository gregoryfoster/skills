"""What init-project-fastapi's tests share: its files, and HOST_RELEASE's table (#958)."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "init-project-fastapi"
REFS = SKILL / "references"
CORE_CONFIG = REFS / "core-config-files.md"

_ROW = re.compile(
    r"^\| `(\d\d\.\d\d)` \| `(3\.\d+)` \| `(py3\d+)` \| `(ubuntu-[\d.]+)` \| `(\d+)` \|$",
    re.M,
)


class Release(NamedTuple):
    """A row: each of HOST_RELEASE's placeholders, in the table's order."""

    python: str
    tag: str
    runner: str
    postgres: str


#: {Ubuntu release: its row}, as core-config-files.md tells the bootstrap.
HOST_RELEASES = {
    release: Release(*row) for release, *row in _ROW.findall(CORE_CONFIG.read_text())
}


def render(text: str, release: str) -> str:
    """*text* with HOST_RELEASE=*release*'s placeholders filled in."""
    row = HOST_RELEASES[release]
    for name, value in {
        "<PYTHON_VERSION>": row.python,
        "<PYTHON_TAG>": row.tag,
        "<CI_RUNNER>": row.runner,
        "<POSTGRES_MAJOR>": row.postgres,
    }.items():
        text = text.replace(name, value)
    return text


def bash_blocks(text: str) -> list[str]:
    """The bodies of *text*'s bash fences, in order."""
    return re.findall(r"^```bash\n(.*?)^```", text, re.M | re.S)


def fences(name: str, lang: str, after: str = "") -> list[str]:
    """The *lang* fences of reference *name*, from the text *after* on."""
    text = (REFS / name).read_text()
    if after:
        assert after in text, f"{name} has no {after!r}"
        text = text.split(after, 1)[1]
    return re.findall(rf"^```{lang}\n(.*?)^```", text, re.M | re.S)


def without_defs(source: str, names: list[str]) -> str:
    """*source* without these top-level functions and classes, decorators too."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    found = {node.name: node for node in tree.body if isinstance(node, kinds)}
    missing = sorted(set(names) - set(found))
    assert not missing, f"not defined there: {missing}"
    for node in sorted((found[n] for n in names), key=lambda n: -n.lineno):
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        del lines[first - 1 : node.end_lineno]
    return "".join(lines)


def dev_servers() -> dict[tuple[str, str], str]:
    """agents-md-template.md's <DEV_SERVER>, by (SERVICE_SHAPE, BIND)."""
    text = (REFS / "agents-md-template.md").read_text()
    row = r"^\| `(api|worker)` \| `(loopback|tailnet)` \| `([^`]+)`"
    return {(s, b): command for s, b, command in re.findall(row, text, re.M)}


def agents_md(**choices: str) -> str:
    """AGENTS.md as the template renders it for *choices*, over the defaults."""
    values = {
        "SERVICE_SHAPE": "api",
        "BIND": "loopback",
        "DEPLOY_TARGET": "releases",
        "DB_BACKED": "yes",
        "AUTH_STYLE": "header-token",
        "ADMIN_UI": "none",
        "PRIVATE_INDEX": "no",
        **choices,
    }
    text = (REFS / "agents-md-template.md").read_text()
    # The template's own fences start with a zero-width space, to nest.
    body = text.split("```markdown\n", 1)[1].rsplit("\n```", 1)[0]
    out, keep, open_block = [], True, False
    for line in body.replace("\u200b", "").splitlines():
        if found := re.fullmatch(r"> Include when (.+):", line):
            assert not open_block, f"a block inside a block: {line}"
            clauses = [c.split("=") for c in found[1].split(" AND ")]
            keep, open_block = all(values[k] == v for k, v in clauses), True
        elif line == "> end include":
            assert open_block, "an end with no block"
            keep, open_block = True, False
        elif keep:
            out.append(line)
    assert not open_block, "a block with no end"
    command = dev_servers()[values["SERVICE_SHAPE"], values["BIND"]]
    return "\n".join(out).replace("<DEV_SERVER>", command) + "\n"
