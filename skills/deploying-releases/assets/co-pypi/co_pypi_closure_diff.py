# scripts/co_pypi_closure_diff.py — the co-pypi import-closure diff (deploying-releases).
# deploying-releases-co-pypi: version 5
# deploying-releases-co-pypi-sha256: ca77cce9af4a694b00aaa910079e1b8b82450e11cb40f1da29f04056eb81c1d9
"""Diff the import closure of a pin move: what the service loads, at two versions.

    bash scripts/co-pypi.sh uv run --no-project python scripts/co_pypi_wheels.py \\
        --dest /tmp/wheels --version OLD --version NEW PACKAGE [PACKAGE ...]
    uv run --no-project python scripts/co_pypi_closure_diff.py OLD NEW \\
        --wheels /tmp/wheels [--diff]

Installed by deploying-releases' ``install.sh --co-pypi`` beside the wrapper and
the wheel fetcher (gregoryfoster/skills#454, which records where it was lifted
from), and never edited here: an upgrade is a reviewable diff.

A pin move is safe when no module the service actually loads changed under it,
and a module list is not that set: an import of ``pkg.a.b`` runs ``pkg/__init__``
and ``pkg/a/__init__``, and whatever those import. So this walks the closure
from the repo's roots through every module of the named packages it reaches, and
compares the two versions file by file. The output is Markdown for the pin
comment: the file count at each version, one line per file that isn't
``identical``, the Requires-Dist delta, the closure's third-party imports, and
every place the walk could not see through. ``--diff`` adds the code of each
``changed`` file, which is private source: such a report opens with a warning,
and never goes in a public repo (version 5, #847).

**The walk.** Each version is walked on its own, so a module that joins or
leaves the closure shows as ``added`` or ``removed``, not ``changed``. Every
parent package is in. ``from pkg import name`` is a module edge when
``pkg/name`` is a module in the wheel. Every static import counts: under
``TYPE_CHECKING``, inside ``try/except ImportError``, in a function body.
``from pkg import *``, a root's or a package file's, also loads each name a
literal ``__all__`` in ``pkg`` lists, so those are followed as module edges.
Over-including is cheap and missing a module isn't.

**The verdicts.** ``identical`` (bytes), ``docstrings-only`` (ASTs equal with
module, class and function docstrings stripped; comments and formatting never
reach the AST), ``version-only`` (equal once ``__version__`` is masked too),
``changed``, and ``added`` / ``removed``.

**The packages** are distributions, as the fetcher takes them, and default to
the names ``pyproject.toml``'s ``[tool.uv.sources]`` pins to the co-pypi index.
A wheel's file name is the fetcher's (lowercase, each run of ``-_.`` an
underscore), and the import names it holds are read from its ``RECORD``.

**The roots** are ``--root`` flags, else ``.skills/closure_roots`` (one path per
line from the repo root; blank lines and ``#`` comments ignored), else ``src``
and ``scripts``, each skipped when absent. A root a flag or the knob names
must exist. The report names each root, and each root's star import, relative
to the repo.

**The limits** print with every report (``LIMITS``), and each one lists the
places it applies: dynamic imports, ``from pkg import *``, files that aren't
``.py``, and PEP 420 namespace packages.

It reads the wheels in place with ``zipfile`` and installs nothing, standard
library only, so ``uv run --no-project`` works. The wheel is what the venv
installs, so it's the wheel that's read, never the sdist.

Exit codes: ``0`` a report was written, whatever it found · ``2`` a usage error,
a ``pyproject.toml`` that does not parse, no package to diff, a missing root,
or a wheel missing from the directory or unreadable in it.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import re
import sys
import tomllib
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

INDEX_NAME = "co-pypi"
REPO = Path(__file__).resolve().parent.parent
DEFAULT_ROOTS = ("src", "scripts")
ROOTS_KNOB = ".skills/closure_roots"
# What the error messages tell you to run: the wheel fetcher, under the wrapper.
FETCH = "bash scripts/co-pypi.sh uv run --no-project python scripts/co_pypi_wheels.py"
LIMITS = (
    "_Limits: dynamic imports are listed, never followed; `import *` is followed"
    " through a literal `__all__` only; only `.py` files are compared as code;"
    " namespace packages count as resolved._"
)
# The first line of a report that holds a diff: the report is what gets pasted.
PRIVATE = "> **Contains private source** (`--diff`): don't post it in a public repo."


class MissingWheelError(Exception):
    """A wheel the diff needs isn't in the wheel directory, or can't be read."""


class PyprojectError(Exception):
    """pyproject.toml is there and does not parse."""


class RootError(Exception):
    """A root that was named doesn't exist, or there is no root at all."""


@dataclass(frozen=True)
class Wheels:
    """One version's files across the packages, and each one's Requires-Dist."""

    version: str
    files: dict[str, bytes]  # the .py files, by path in the wheel
    other: dict[str, bytes]  # every other file outside .dist-info/ and .data/
    tops: frozenset[str]  # the import names the wheels hold, from RECORD
    requires: dict[str, frozenset[str]]  # by distribution, as given


@dataclass(frozen=True)
class Edge:
    """A dotted name an import may load.

    ``definite`` is False for ``pkg.name`` out of ``from pkg import name``: a
    module only if the wheel has one, an attribute otherwise. A definite name
    with no file in the wheel is an import that fails. ``star`` marks
    ``from name import *``, which loads each name a literal ``__all__`` lists.
    """

    name: str
    definite: bool = True
    star: bool = False


@dataclass(frozen=True)
class Closure:
    """The files one version's walk reached, and where the walk stopped."""

    files: frozenset[str]
    third_party: frozenset[str]
    dynamic: tuple[tuple[str, int, str], ...]  # (path, line, call)
    unparsed: frozenset[str] = frozenset()  # in the closure, imports not followed
    unresolved: frozenset[str] = frozenset()  # definite imports with no file
    stars: tuple[tuple[str, int, str], ...] = ()  # (path, line, module)
    namespaces: frozenset[str] = frozenset()  # resolved as PEP 420 directories


def wheel_name(package: str, version: str) -> str:
    """The wheel spec's file name, as the fetcher writes it."""
    return f"{re.sub(r'[-_.]+', '_', package).lower()}-{version}-py3-none-any.whl"


def _fetch_advice(wheels: Path, version: str, packages: Sequence[str]) -> str:
    return f"{FETCH} --dest {wheels} --version {version} {' '.join(packages)}"


def import_names(record: str) -> set[str]:
    """The top-level import names a wheel's ``RECORD`` lists."""
    names = set()
    for line in record.splitlines():
        path = line.rsplit(",", 2)[0].strip('"')
        top = path.split("/", 1)[0]
        if not top or top.endswith((".dist-info", ".data")):
            continue
        if "/" in path:
            names.add(top)
        elif top.endswith(".py"):
            names.add(top.removesuffix(".py"))
    return names


def load_wheels(wheels: Path, packages: Sequence[str], version: str) -> Wheels:
    """Read every package's wheel at ``version``, in place."""
    missing = [p for p in packages if not (wheels / wheel_name(p, version)).is_file()]
    if missing:
        names = ", ".join(str(wheels / wheel_name(p, version)) for p in missing)
        advice = _fetch_advice(wheels, version, packages)
        raise MissingWheelError(f"missing: {names}. Fetch them first: {advice}")
    files: dict[str, bytes] = {}
    other: dict[str, bytes] = {}
    tops: set[str] = set()
    requires: dict[str, frozenset[str]] = {}
    for package in packages:
        path = wheels / wheel_name(package, version)
        refetch = f"Fetch it again: {_fetch_advice(wheels, version, [package])}"
        try:
            z = zipfile.ZipFile(path)
        except zipfile.BadZipFile as exc:
            # The fetch verifies each file's sha256, so this is a hand-placed file.
            raise MissingWheelError(f"not a readable wheel: {path}. {refetch}") from exc
        with z:
            names = z.namelist()
            records = [n for n in names if n.endswith(".dist-info/RECORD")]
            if len(records) != 1:
                raise MissingWheelError(f"no one RECORD in {path}. {refetch}")
            tops |= import_names(z.read(records[0]).decode())
            for name in names:
                if name.endswith(".dist-info/METADATA"):
                    lines = z.read(name).decode().splitlines()
                    requires[package] = frozenset(
                        line.removeprefix("Requires-Dist:").strip()
                        for line in lines
                        if line.startswith("Requires-Dist:")
                    )
                elif ".dist-info/" in name or ".data/" in name or name.endswith("/"):
                    continue
                elif name.endswith(".py"):
                    files[name] = z.read(name)
                else:
                    other[name] = z.read(name)
    return Wheels(version, files, other, frozenset(tops), requires)


def index_packages(pyproject: Path) -> list[str]:
    """The names ``[tool.uv.sources]`` pins to the co-pypi index, in order."""
    try:
        text = pyproject.read_text()
    except OSError:
        return []
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PyprojectError(f"{pyproject} does not parse: {exc}") from exc
    sources = data.get("tool", {}).get("uv", {}).get("sources", {})
    pinned = []
    for name, source in sources.items():
        entries = source if isinstance(source, list) else [source]
        indexes = [e.get("index") for e in entries if isinstance(e, dict)]
        if INDEX_NAME in indexes:
            pinned.append(name)
    return pinned


def resolve_roots(flags: Sequence[str] | None, repo: Path) -> tuple[list[Path], list]:
    """The roots, and a note for each default skipped: flags, knob, then defaults."""
    if flags:
        roots = [Path(r) for r in flags]
        named = "--root"
    elif (repo / ROOTS_KNOB).is_file():
        lines = (repo / ROOTS_KNOB).read_text().splitlines()
        wanted = [line.strip() for line in lines]
        roots = [repo / r for r in wanted if r and not r.startswith("#")]
        named = ROOTS_KNOB
    else:
        roots = [repo / r for r in DEFAULT_ROOTS if (repo / r).is_dir()]
        notes = [
            f"no {r}/ here; the default root is skipped"
            for r in DEFAULT_ROOTS
            if not (repo / r).is_dir()
        ]
        if not roots:
            raise RootError(
                f"no root: neither {' nor '.join(DEFAULT_ROOTS)} is in {repo};"
                f" name them in {ROOTS_KNOB} or with --root"
            )
        return roots, notes
    absent = [str(r) for r in roots if not r.is_dir()]
    if absent or not roots:
        raise RootError(f"no such root ({named}): {', '.join(absent) or 'none named'}")
    return roots, []


def _parse(source: bytes) -> ast.Module | None:
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def _from_import(target: str, node: ast.ImportFrom) -> list[Edge]:
    """``from target import a, b``: ``target`` for sure, each name maybe."""
    star = any(a.name == "*" for a in node.names)
    names = [a.name for a in node.names if a.name != "*"]
    maybe = [Edge(f"{target}.{name}", definite=False) for name in names]
    return [Edge(target, star=star), *maybe]


def _import_target(node: ast.ImportFrom, module: str, is_package: bool) -> str | None:
    """The absolute module ``from ... import`` names, relative ones resolved."""
    if not node.level:
        return node.module or ""
    package = module.split(".") if is_package else module.split(".")[:-1]
    if node.level - 1 >= len(package):  # past the top: Python raises
        return None
    base = package[: len(package) - (node.level - 1)]
    parts = base + ([node.module] if node.module else [])
    return ".".join(parts) if parts else None


def _imported_names(tree: ast.AST, module: str, is_package: bool) -> list[Edge]:
    """Every dotted name an import in ``tree`` might load, relative ones resolved."""
    names: list[Edge] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(Edge(alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            target = _import_target(node, module, is_package)
            if target is not None:
                names.extend(_from_import(target, node))
    return names


def _star_imports(tree: ast.AST, path: str, module: str, is_package: bool) -> list:
    """Each ``from pkg import *``: path, line and the module it names."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            target = _import_target(node, module, is_package)
            if target:
                found.append((path, node.lineno, target))
    return found


def _literal_all(tree: ast.Module) -> list[str]:
    """The names a module-level ``__all__`` of literal strings lists; else none."""
    names: list[str] = []
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        if isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
            continue
        value = node.value
        if not isinstance(value, (ast.List, ast.Tuple)):
            return []
        literal = [e for e in value.elts if isinstance(e, ast.Constant)]
        strings = [e.value for e in literal if isinstance(e.value, str)]
        if len(strings) < len(value.elts):
            return []
        names = names + strings if isinstance(node, ast.AugAssign) else strings
    return names


def root_stars(roots: Iterable[Path]) -> list:
    """Each absolute ``from pkg import *`` under the roots: path, line, module."""
    found = []
    for root in roots:
        for path in sorted(Path(root).rglob("*.py")):
            tree = _parse(path.read_bytes())
            for node in ast.walk(tree) if tree else ():
                if not isinstance(node, ast.ImportFrom) or node.level:
                    continue
                if node.module and any(a.name == "*" for a in node.names):
                    found.append((path, node.lineno, node.module))
    return found


def root_imports(roots: Iterable[Path]) -> list[Edge]:
    """The absolute imports of every ``.py`` under the roots: the walk's seeds.

    A root's relative imports name the root's own modules, never a package's.
    """
    seeds: list[Edge] = []
    for root in roots:
        for path in sorted(Path(root).rglob("*.py")):
            tree = _parse(path.read_bytes())
            if tree is None:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    seeds.extend(Edge(alias.name) for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    if node.module:
                        seeds.extend(_from_import(node.module, node))
    return seeds


def _module_file(files: dict[str, bytes], module: str) -> str | None:
    stem = module.replace(".", "/")
    for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
        if candidate in files:
            return candidate
    return None


def _is_directory(files: dict[str, bytes], module: str) -> bool:
    """A namespace package (PEP 420): a directory with no file to read."""
    stem = module.replace(".", "/") + "/"
    return any(path.startswith(stem) for path in files)


def _dynamic_calls(tree: ast.AST, path: str, source: bytes) -> list:
    """Each ``importlib.import_module`` / ``__import__`` call: path, line and source."""
    found = []
    text = source.decode(errors="replace")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        named = getattr(func, "id", None)
        name = func.attr if isinstance(func, ast.Attribute) else named
        if name in ("import_module", "__import__"):
            call = ast.get_source_segment(text, node) or name
            found.append((path, node.lineno, " ".join(call.split())))
    return found


def closure(files: dict[str, bytes], tops: Iterable[str], seeds: Iterable[Edge]):
    """Walk from the seeds through every module under the ``tops`` they reach."""
    tops = set(tops)
    seen: set[str] = set()
    third_party: set[str] = set()
    dynamic: list[tuple[str, int, str]] = []
    stars: list[tuple[str, int, str]] = []
    unparsed: set[str] = set()
    unresolved: set[str] = set()
    namespaces: set[str] = set()
    todo = list(seeds)
    while todo:
        edge = todo.pop()
        if edge.name.split(".")[0] not in tops:
            continue
        target = _module_file(files, edge.name)
        if edge.definite and target is None:
            if not _is_directory(files, edge.name):
                unresolved.add(edge.name)
        tree = _parse(files[target]) if edge.star and target else None
        if tree is not None:
            names = _literal_all(tree)
            todo.extend(Edge(f"{edge.name}.{n}", definite=False) for n in names)
        parts = edge.name.split(".")
        for depth in range(1, len(parts) + 1):
            module = ".".join(parts[:depth])
            path = _module_file(files, module)
            if path is None and _is_directory(files, module):
                namespaces.add(module)
            if path is None or path in seen:
                continue
            seen.add(path)
            tree = _parse(files[path])
            if tree is None:
                unparsed.add(path)
                continue
            is_package = path.endswith("/__init__.py")
            dynamic.extend(_dynamic_calls(tree, path, files[path]))
            stars.extend(_star_imports(tree, path, module, is_package))
            imported = _imported_names(tree, module, is_package)
            # Only a package file's imports are the closure's; a root's aren't.
            third_party.update(
                top
                for top in (e.name.split(".")[0] for e in imported)
                if top and top not in tops and top not in sys.stdlib_module_names
            )
            todo.extend(imported)
    return Closure(
        frozenset(seen),
        frozenset(third_party),
        tuple(sorted(dynamic)),
        frozenset(unparsed),
        frozenset(unresolved),
        tuple(sorted(stars)),
        frozenset(namespaces),
    )


class _Mask(ast.NodeTransformer):
    """Strip docstrings and, with ``version``, mask every ``__version__`` value."""

    def __init__(self, version: bool) -> None:
        self.version = version

    def _strip(self, node):
        self.generic_visit(node)
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
        return node

    visit_Module = visit_ClassDef = visit_FunctionDef = visit_AsyncFunctionDef = _strip

    def visit_Assign(self, node):
        named = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if self.version and "__version__" in named:
            node.value = ast.Constant(None)
        return node

    def visit_AnnAssign(self, node):
        target = node.target
        if self.version and isinstance(target, ast.Name) and target.id == "__version__":
            node.value = ast.Constant(None)
        return node


def _masked(source: bytes, version: bool) -> ast.Module | None:
    tree = _parse(source)
    return None if tree is None else _Mask(version).visit(tree)


def verdict(old: bytes | None, new: bytes | None) -> str:
    """One file's verdict between two versions."""
    if old is None:
        return "added"
    if new is None:
        return "removed"
    if old == new:
        return "identical"
    for version, label in ((False, "docstrings-only"), (True, "version-only")):
        a, b = _masked(old, version), _masked(new, version)
        if a is not None and b is not None and ast.dump(a) == ast.dump(b):
            return label
    return "changed"


def _code_diff(path: str, old: bytes, new: bytes) -> str:
    """A unified diff of the docstring-stripped code, so only code shows."""
    a, b = _masked(old, False), _masked(new, False)
    old_lines = (ast.unparse(a) if a else old.decode(errors="replace")).splitlines()
    new_lines = (ast.unparse(b) if b else new.decode(errors="replace")).splitlines()
    lines = difflib.unified_diff(old_lines, new_lines, f"a/{path}", f"b/{path}")
    body = "\n".join(line.rstrip("\n") for line in lines)
    return f"```diff\n{body}\n```"


def _ticked(names: Iterable[str]) -> str:
    return ", ".join(f"`{n}`" for n in sorted(names)) or "none"


def _sites(old_sites: list, new_sites: list, versions: tuple[str, str], fmt) -> list:
    """Each site once, keyed by file and call, not line: a site that only moved."""
    old = {(path, call): line for path, line, call in old_sites}
    new = {(path, call): line for path, line, call in new_sites}
    out = []
    for key in sorted(old.keys() | new.keys()):
        path, call = key
        only = ""
        if key not in old:
            only = f" ({versions[1]} only)"
        elif key not in new:
            only = f" ({versions[0]} only)"
        out.append(f"- {path}:{new.get(key, old.get(key))} `{fmt(call)}`{only}")
    return out


def build_report(
    old_version: str,
    new_version: str,
    *,
    roots: Sequence[Path],
    packages: Sequence[str],
    wheels: Path,
    show_diff: bool = False,
    repo: Path | None = None,
) -> str:
    """The Markdown report for one pin move; paths under ``repo`` print relative."""
    old = load_wheels(wheels, packages, old_version)
    new = load_wheels(wheels, packages, new_version)
    seeds = root_imports(roots)

    def shown(path: Path) -> str:
        if repo is not None and path.is_relative_to(repo):
            return str(path.relative_to(repo))
        return str(path)

    old_c = closure(old.files, old.tops, seeds)
    new_c = closure(new.files, new.tops, seeds)
    versions = (old_version, new_version)

    verdicts = {}
    for path in sorted(old_c.files | new_c.files):
        verdicts[path] = verdict(
            old.files.get(path) if path in old_c.files else None,
            new.files.get(path) if path in new_c.files else None,
        )
    moved = {p: v for p, v in verdicts.items() if v != "identical"}

    imports = _ticked(old.tops | new.tops)
    out = [
        f"## Import closure, {old_version} → {new_version}",
        "",
        f"Roots {', '.join(f'`{shown(Path(r))}`' for r in roots)};"
        f" packages {', '.join(f'`{p}`' for p in packages)} (imports {imports}).",
        "",
        f"{len(old_c.files)} files at {old_version}, {len(new_c.files)} at"
        f" {new_version}. {len(moved)} not identical:",
        "",
    ]
    out += [f"- `{v}` {p}" for p, v in moved.items()] or ["- none"]

    out += ["", "**Requires-Dist:**", ""]
    for package in packages:
        before = old.requires.get(package, frozenset())
        after = new.requires.get(package, frozenset())
        parts = [f"removed {_ticked(before - after)}"] if before - after else []
        parts += [f"added {_ticked(after - before)}"] if after - before else []
        out.append(f"- {package}: {'; '.join(parts) or 'unchanged'}")

    for version, c in ((old_version, old_c), (new_version, new_c)):
        found = [
            ("Unresolved imports", c.unresolved),
            ("Not parsed, imports not followed", c.unparsed),
            ("Namespace packages, counted as resolved", c.namespaces),
        ]
        for label, items in found:
            if items:
                out.append(f"\n**{label}** (at {version}): {_ticked(items)}.")

    third = _ticked(new_c.third_party)
    out += ["", f"**Third-party imports** (at {new_version}): {third}."]
    if old_c.third_party != new_c.third_party:
        out.append(f"At {old_version}: {_ticked(old_c.third_party)}.")

    dynamic = _sites(old_c.dynamic, new_c.dynamic, versions, lambda call: call)
    if dynamic:
        out += ["", "**Dynamic imports, not followed:**", ""] + dynamic
    rooted = [(shown(p), line, m) for p, line, m in root_stars(roots)]
    old_stars = [s for s in rooted if s[2].split(".")[0] in old.tops] + [*old_c.stars]
    new_stars = [s for s in rooted if s[2].split(".")[0] in new.tops] + [*new_c.stars]
    stars = _sites(old_stars, new_stars, versions, lambda m: f"from {m} import *")
    if stars:
        out += ["", "**`import *`, followed through a literal `__all__` only:**", ""]
        out += stars

    other = {}
    for path in sorted(old.other.keys() | new.other.keys()):
        v = verdict(old.other.get(path), new.other.get(path))
        if v != "identical":
            other[path] = "changed" if v not in ("added", "removed") else v
    if other:
        out += ["", "**Not `.py`, not compared as code:**", ""]
        out += [f"- `{v}` {p}" for p, v in other.items()]

    changed = [p for p, v in moved.items() if v == "changed"]
    if show_diff and changed:
        out = [PRIVATE, "", *out]
        for path in changed:
            code = _code_diff(path, old.files[path], new.files[path])
            out += ["", f"### {path}", "", code]
    out += ["", LIMITS]
    return "\n".join(out) + "\n"


def main(argv: Sequence[str] | None = None, *, repo: Path = REPO) -> int:
    parser = argparse.ArgumentParser(
        prog="co_pypi_closure_diff.py",
        description="Diff a pin move's import closure between two wheel versions.",
    )
    parser.add_argument("old", help="the version pinned now")
    parser.add_argument("new", help="the version to move to")
    parser.add_argument(
        "--root",
        action="append",
        help=f"repeatable; default {ROOTS_KNOB}, else {' and '.join(DEFAULT_ROOTS)}",
    )
    parser.add_argument(
        "--package",
        action="append",
        help="a distribution, repeatable; default: the names pinned to co-pypi",
    )
    parser.add_argument(
        "--wheels",
        required=True,
        help="the directory scripts/co_pypi_wheels.py --dest filled",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="add each changed file's code diff: private package source, for"
        " reading locally, never for a public repo",
    )
    args = parser.parse_args(argv)

    try:
        packages = args.package or index_packages(repo / "pyproject.toml")
    except PyprojectError as exc:
        print(exc, file=sys.stderr)
        return 2
    if not packages:
        print(
            "no package to diff: pass --package, or pin one to the co-pypi index"
            " in pyproject.toml's [tool.uv.sources]",
            file=sys.stderr,
        )
        return 2
    try:
        roots, notes = resolve_roots(args.root, repo)
    except RootError as exc:
        print(exc, file=sys.stderr)
        return 2
    for note in notes:
        print(note, file=sys.stderr)
    try:
        report = build_report(
            args.old,
            args.new,
            roots=roots,
            packages=packages,
            wheels=Path(args.wheels),
            show_diff=args.diff,
            repo=repo,
        )
    except MissingWheelError as exc:
        print(exc, file=sys.stderr)
        return 2
    sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
