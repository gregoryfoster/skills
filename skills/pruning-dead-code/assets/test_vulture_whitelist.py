"""The vulture allowlist stays honest: every entry has a reason and still resolves.

Copied in by the pruning-dead-code skill's install mode. Copy it unedited: it
finds the allowlist itself, as each `.py` entry of `[tool.vulture] paths` in the
nearest `pyproject.toml` above this file (vulture treats a listed `.py` file as
a whitelist). Each top-level statement must be an import or an expression. Each
expression is one entry, in import form, for example:

    from mypkg.db import ULIDType

    ULIDType.process_bind_param  # SQLAlchemy TypeDecorator hook, called by the ORM

An entry fails when it:

- has no trailing `# <reason>`;
- keeps vulture's generated reason, `unused <kind> (<file>:<line>)`;
- uses `_.name`, which nothing can check for staleness (vulture matches
  names, so neither form is narrower: `A.hook` keeps `B.hook` alive too);
- is stale: running the file raises ImportError, AttributeError or NameError,
  so the symbol it keeps is gone and the entry can go too.
"""

from __future__ import annotations

import ast
import io
import re
import runpy
import tokenize
import tomllib
from pathlib import Path

import pytest

GENERATED = re.compile(r"^unused \w+ \(.+:\d+\)$")
# A lint or type pragma alone says nothing about why the entry stays.
PRAGMA = re.compile(r"^(noqa\b|type:|pyright:|fmt:)")


def _config() -> tuple[Path, dict] | None:
    for parent in Path(__file__).resolve().parents:
        pyproject = parent / "pyproject.toml"
        if pyproject.is_file():
            data = tomllib.loads(pyproject.read_text())
            vulture = data.get("tool", {}).get("vulture")
            if vulture is not None:
                return parent, vulture
    return None


def _allowlists() -> list[Path]:
    found = _config()
    if found is None:
        return []
    root, vulture = found
    return [root / p for p in vulture.get("paths", []) if p.endswith(".py")]


ALLOWLISTS = _allowlists()


def _comments(source: str) -> dict[int, str]:
    """Each line's comment, with any leading pragma comments dropped."""
    comments = {}
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.COMMENT:
            parts = [c.strip() for c in tok.string[1:].split("#")]
            reasons = [c for c in parts if c and not PRAGMA.match(c)]
            comments[tok.start[0]] = " # ".join(reasons)
    return comments


def _problems(path: Path) -> list[str]:
    source = path.read_text()
    tree = ast.parse(source, filename=str(path))
    comments = _comments(source)
    problems = []
    body = tree.body
    if ast.get_docstring(tree) is not None:
        body = body[1:]  # the module docstring is not an entry
    for stmt in body:
        where = f"{path.name}:{stmt.lineno}"
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            continue
        if not isinstance(stmt, ast.Expr):
            problems.append(f"{where}: not an import or an expression")
            continue
        if any(isinstance(n, ast.Name) and n.id == "_" for n in ast.walk(stmt)):
            problems.append(f"{where}: _.name cannot go stale; import the owner")
        reason = comments.get(stmt.end_lineno, "")
        if not reason:
            problems.append(f"{where}: no reason; add a trailing '# <why it stays>'")
        elif GENERATED.match(reason):
            problems.append(f"{where}: vulture's generated reason; say why it stays")
    return problems


@pytest.mark.skipif(not ALLOWLISTS, reason="no .py allowlist in [tool.vulture] paths")
@pytest.mark.parametrize("path", ALLOWLISTS, ids=lambda p: p.name)
def test_every_entry_has_a_reason(path: Path):
    assert path.is_file(), f"{path} is in [tool.vulture] paths but does not exist"
    problems = _problems(path)
    assert not problems, "\n".join(problems)


@pytest.mark.skipif(not ALLOWLISTS, reason="no .py allowlist in [tool.vulture] paths")
@pytest.mark.parametrize("path", ALLOWLISTS, ids=lambda p: p.name)
def test_every_entry_still_resolves(path: Path):
    assert path.is_file(), f"{path} is in [tool.vulture] paths but does not exist"
    try:
        runpy.run_path(str(path))
    except (ImportError, AttributeError, NameError) as exc:
        pytest.fail(
            f"{path.name}: a stale entry ({type(exc).__name__}: {exc}); "
            "the symbol is gone, so remove its line"
        )
