"""The co-pypi import-closure diff: what a pin move changes under the service.

``scripts/co_pypi_closure_diff.py`` reads the wheels ``scripts/co_pypi_wheels.py``
fetched and walks the import closure from the repo's roots at each version.
Copied in with deploying-releases' ``install.sh --co-pypi``
(gregoryfoster/skills#454); the repo owns it after.

The properties that matter are the traps a hand-built walk missed: a parent
package ``__init__`` reached only transitively, ``from pkg import submodule``,
relative imports, imports under ``TYPE_CHECKING``, and a module that joins the
closure between versions. And a verdict that tells a docstring or
``__version__`` edit from a code change.

The wheels are built here, laid out as a build backend lays them out (a
``RECORD`` and a ``METADATA`` in ``<name>-<version>.dist-info/``), so none of
this needs the index. The fetch-then-diff case runs the fetcher against a fake
opener and reads what it wrote. Two read the repo, as ``test_co_pypi.py`` does
for the pair: the diff matches its own sha256 marker, and the repo's ruff
excludes it.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import re
import subprocess
import sys
import tomllib
import urllib.error
import zipfile
from pathlib import Path

import pytest

NAME = "co_pypi_closure_diff.py"
FETCHER = "co_pypi_wheels.py"
HERE = Path(__file__).resolve().parent


def _script(name: str) -> Path:
    """Beside this test (the skill's assets) or in the repo's scripts/ (installed)."""
    return next(
        (p for p in (HERE / name, HERE.parent / "scripts" / name) if p.is_file()),
        HERE.parent / "scripts" / name,
    )


SCRIPT = _script(NAME)
MARK_SHA = "# deploying-releases-co-pypi-sha256: "
PACKAGES = ["co-core", "co-core-aio"]
FETCH = "bash scripts/co-pypi.sh uv run --no-project python scripts/co_pypi_wheels.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    # Registered first: a dataclass resolves its string annotations through it.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def cd():
    return _load(SCRIPT, "co_pypi_closure_diff_under_test")


def _wheel_bytes(dist: str, version: str, files: dict, requires=()) -> bytes:
    """A wheel as a build backend writes one: files, METADATA and RECORD."""
    stem = re.sub(r"[-_.]+", "_", dist).lower()
    info = f"{stem}-{version}.dist-info"
    meta = f"Metadata-Version: 2.1\nName: {dist}\nVersion: {version}\n"
    meta += "".join(f"Requires-Dist: {r}\n" for r in requires)
    entries = {
        **files,
        f"{info}/METADATA": meta,
        f"{info}/WHEEL": "Wheel-Version: 1.0\n",
    }
    record = "".join(f"{name},,\n" for name in entries) + f"{info}/RECORD,,\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, source in entries.items():
            z.writestr(name, source)
        z.writestr(f"{info}/RECORD", record)
    return buffer.getvalue()


def _wheel(wheels: Path, dist: str, version: str, files: dict, requires=()) -> Path:
    stem = re.sub(r"[-_.]+", "_", dist).lower()
    path = wheels / f"{stem}-{version}-py3-none-any.whl"
    path.write_bytes(_wheel_bytes(dist, version, files, requires))
    return path


def _core(version: str, *, v2: bool) -> dict:
    """A fake ``co_core`` carrying one of each trap, at either version."""
    changes = (
        '"""Models."""\n'
        "import json\n"
        "import pydantic\n"
        "from co_core.extract.canonical import canon\n"
        "from ..util import hashing\n"
        + ("from co_core.models import policy\n" if v2 else "import co_core.legacy\n")
        + "class State(pydantic.BaseModel):\n"
        "    host: str\n" + ("    generation: int | None = None\n" if v2 else "")
    )
    return {
        "co_core/__init__.py": f'"""Core."""\n__version__ = "{version}"\n',
        "co_core/models/__init__.py": "",
        "co_core/models/changes.py": changes,
        # In both wheels, imported only at v2: it joins the closure.
        "co_core/models/policy.py": "X = 1\n",
        # Imported only at v1: it leaves.
        "co_core/legacy.py": "Y = 2\n",
        # Reached only through changes.py's import of extract.canonical.
        "co_core/extract/__init__.py": "from . import config\n",
        "co_core/extract/canonical.py": "def canon(): pass\n",
        "co_core/extract/config.py": "Z = 3\n",
        "co_core/extract/unused.py": "W = 4\n",
        "co_core/util/__init__.py": "",
        "co_core/util/hashing.py": "def digest(): return 1\n",
        # Docstring changes at v2, code doesn't.
        "co_core/bus/__init__.py": (
            "from typing import TYPE_CHECKING\n"
            "from importlib import import_module\n"
            "CONST = 1\n"
            "if TYPE_CHECKING:\n"
            "    from co_core.bus.gcs import Store\n"
            "def __getattr__(name):\n"
            "    return getattr(import_module(f'{__name__}.gcs'), name)\n"
        ),
        "co_core/bus/streams.py": (
            f'"""Streams{" (now documented)" if v2 else ""}."""\n'
            "def group():\n"
            f'    """Group{" name" if v2 else ""}."""\n'
            "    return 1\n"
        ),
        "co_core/bus/gcs.py": "import google.cloud.storage\nclass Store: pass\n",
        "co_core/lazy.py": "",
        "co_core/guarded.py": "",
        # Not Python: compared by bytes, outside the walk.
        "co_core/schema.json": '{"v": 2}\n' if v2 else '{"v": 1}\n',
        "co_core/py.typed": "",
    }


def _aio(version: str) -> dict:
    return {
        "co_core_aio/__init__.py": (
            f'__version__ = "{version}"\n'
            "def connect():\n"
            "    import co_core.lazy\n"
            "try:\n"
            "    import co_core.guarded\n"
            "except ImportError:\n"
            "    pass\n"
        ),
    }


def _specs() -> list[tuple]:
    """``(dist, version, files, requires)`` for the two-version wheel directory."""
    core = ["pydantic>=2"]
    return [
        ("co-core", "1.0.0", _core("1.0.0", v2=False), core),
        ("co-core", "1.1.0", _core("1.1.0", v2=True), [*core, "httpx<1"]),
        ("co-core-aio", "1.0.0", _aio("1.0.0"), ["co-core<1.1,>=1.0"]),
        ("co-core-aio", "1.1.0", _aio("1.1.0"), ["co-core<1.2,>=1.1"]),
    ]


def _two_versions(wheels: Path) -> None:
    wheels.mkdir(exist_ok=True)
    for dist, version, files, requires in _specs():
        _wheel(wheels, dist, version, files, requires)


@pytest.fixture
def repo(tmp_path):
    """A repo with roots ``src`` and ``scripts`` and a two-version wheel directory."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        "import fastapi\n"
        "from co_core.models import changes\n"
        "from co_core.bus import streams, CONST\n"
        "from .sibling import thing\n"
    )
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "tool.py").write_text("import co_core_aio\n")
    _two_versions(tmp_path / "wheels")
    return tmp_path


def _closure(cd, repo: Path, version: str):
    wheels = cd.load_wheels(repo / "wheels", PACKAGES, version)
    seeds = cd.root_imports([repo / "src", repo / "scripts"])
    return cd.closure(wheels.files, wheels.tops, seeds)


def _files(**extra) -> dict:
    files = {**_core("1.0.0", v2=False), **_aio("1.0.0"), **extra}
    return {k: v.encode() for k, v in files.items() if k.endswith(".py")}


TOPS = {"co_core", "co_core_aio"}


# --- the wheels ----------------------------------------------------------------


def test_the_import_names_come_from_the_wheels_record(cd, tmp_path):
    """A distribution need not share its import name: RECORD says what it holds."""
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    files = {"acme/__init__.py": "", "acme/x.py": "", "acme_tool.py": ""}
    _wheel(wheels, "Acme.Lib", "2.0", files)
    loaded = cd.load_wheels(wheels, ["acme-lib"], "2.0")
    assert loaded.tops == {"acme", "acme_tool"}
    assert set(loaded.files) == set(files)


def test_a_wheel_without_a_record_is_not_readable(cd, tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    with zipfile.ZipFile(wheels / "co_core-1.0.0-py3-none-any.whl", "w") as z:
        z.writestr("co_core/__init__.py", "")
    with pytest.raises(cd.MissingWheelError, match="RECORD"):
        cd.load_wheels(wheels, ["co-core"], "1.0.0")


def test_a_missing_wheel_names_the_fetch(cd, repo):
    with pytest.raises(cd.MissingWheelError, match=FETCHER) as exc:
        cd.load_wheels(repo / "wheels", PACKAGES, "9.9.9")
    # The command to run, whole: the wrapper, this directory, the version, the packages.
    wanted = f"{FETCH} --dest {repo / 'wheels'} --version 9.9.9 co-core co-core-aio"
    assert wanted in str(exc.value)


def test_names_are_normalized_as_the_fetcher_writes_them(cd):
    assert cd.wheel_name("Co.Core--Sync", "1.0") == "co_core_sync-1.0-py3-none-any.whl"


# --- the walk -----------------------------------------------------------------


def test_root_imports_are_absolute_names_only(cd, repo):
    seeds = cd.root_imports([repo / "src"])
    assert cd.Edge("co_core.models") in seeds
    # `from co_core.bus import streams`: a module only if the wheel has one.
    assert cd.Edge("co_core.bus.streams", definite=False) in seeds
    assert not any(e.name.startswith(("sibling", ".")) for e in seeds)


def test_a_roots_star_import_is_a_star_edge_and_a_listed_site(cd, repo):
    (repo / "src" / "star.py").write_text("x = 1\nfrom co_core.extract import *\n")
    assert cd.Edge("co_core.extract", star=True) in cd.root_imports([repo / "src"])
    sites = cd.root_stars([repo / "src"])
    assert sites == [(repo / "src" / "star.py", 2, "co_core.extract")]


def test_every_parent_init_is_in_the_closure(cd, repo):
    files = _closure(cd, repo, "1.0.0").files
    assert {"co_core/__init__.py", "co_core/models/__init__.py"} <= files


def test_a_package_reached_only_transitively_brings_its_init_and_its_imports(cd, repo):
    files = _closure(cd, repo, "1.0.0").files
    assert "co_core/extract/__init__.py" in files
    assert "co_core/extract/canonical.py" in files
    # `from . import config` in the __init__:
    assert "co_core/extract/config.py" in files
    assert "co_core/extract/unused.py" not in files


def test_from_pkg_import_name_is_a_module_edge_only_when_name_is_a_module(cd, repo):
    files = _closure(cd, repo, "1.0.0").files
    assert "co_core/bus/streams.py" in files
    assert not any("CONST" in f for f in files)


def test_relative_imports_resolve_against_the_importing_package(cd, repo):
    assert "co_core/util/hashing.py" in _closure(cd, repo, "1.0.0").files


def test_type_checking_function_body_and_guarded_imports_all_count(cd, repo):
    files = _closure(cd, repo, "1.0.0").files
    assert "co_core/bus/gcs.py" in files  # under `if TYPE_CHECKING:`
    assert "co_core/lazy.py" in files  # inside a function body
    assert "co_core/guarded.py" in files  # inside try/except ImportError


def test_imports_cross_between_the_named_packages(cd, repo):
    assert "co_core_aio/__init__.py" in _closure(cd, repo, "1.0.0").files


def test_each_version_is_walked_separately(cd, repo):
    old, new = _closure(cd, repo, "1.0.0").files, _closure(cd, repo, "1.1.0").files
    assert "co_core/legacy.py" in old and "co_core/legacy.py" not in new
    assert "co_core/models/policy.py" in new and "co_core/models/policy.py" not in old


def test_third_party_imports_stop_the_walk_and_are_listed(cd, repo):
    third = _closure(cd, repo, "1.0.0").third_party
    assert third == {"google", "pydantic"}  # not json (stdlib), not fastapi (a root's)


def test_dynamic_imports_are_listed_not_followed(cd, repo):
    dynamic = _closure(cd, repo, "1.0.0").dynamic
    assert len(dynamic) == 1
    path, line, call = dynamic[0]
    assert (path, line) == ("co_core/bus/__init__.py", 7)
    assert call.startswith("import_module(")


def test_star_imports_are_listed_not_expanded(cd):
    files = _files()
    files["co_core/models/__init__.py"] = b"from co_core.util.hashing import *\n"
    c = cd.closure(files, TOPS, [cd.Edge("co_core.models")])
    assert c.stars == (("co_core/models/__init__.py", 1, "co_core.util.hashing"),)
    assert "co_core/util/hashing.py" in c.files  # the module itself is reached


def test_a_star_import_follows_the_literal_all_of_the_module_it_names(cd):
    files = _files()
    files["co_core/extract/__init__.py"] = b'__all__ = ["unused", "canon"]\n'
    c = cd.closure(files, TOPS, [cd.Edge("co_core.extract", star=True)])
    assert "co_core/extract/unused.py" in c.files  # a submodule `*` imports
    assert "co_core/extract/config.py" not in c.files  # not in __all__
    assert c.unresolved == frozenset()  # `canon`: an attribute, not a module


def test_a_package_files_star_import_follows_all_too(cd):
    files = _files()
    files["co_core/extract/__init__.py"] = b"__all__ = ('unused',)\n"
    files["co_core/models/__init__.py"] = b"from co_core.extract import *\n"
    c = cd.closure(files, TOPS, [cd.Edge("co_core.models")])
    assert "co_core/extract/unused.py" in c.files


def test_a_star_import_with_no_literal_all_follows_nothing_more(cd):
    files = _files()
    files["co_core/extract/__init__.py"] = b"__all__ = [n for n in ('unused',)]\n"
    c = cd.closure(files, TOPS, [cd.Edge("co_core.extract", star=True)])
    assert "co_core/extract/unused.py" not in c.files


def test_a_file_that_does_not_parse_is_listed(cd, repo):
    files = _files()
    files["co_core/util/hashing.py"] = b"def digest(:\n"
    c = cd.closure(files, TOPS, cd.root_imports([repo / "src"]))
    assert "co_core/util/hashing.py" in c.unparsed


def test_an_import_of_a_module_the_wheel_lacks_is_unresolved(cd):
    files = _files()
    del files["co_core/extract/canonical.py"]
    seeds = [cd.Edge("co_core.models.changes"), cd.Edge("co_core.gone")]
    c = cd.closure(files, TOPS, [*seeds, cd.Edge("co_core.bus.CONST", definite=False)])
    assert c.unresolved == frozenset({"co_core.extract.canonical", "co_core.gone"})


def test_nothing_is_unresolved_when_every_module_exists(cd, repo):
    assert _closure(cd, repo, "1.0.0").unresolved == frozenset()


def test_a_namespace_package_is_resolved_and_listed(cd):
    files = {
        "co_core/__init__.py": b"",
        "co_core/ns/mod.py": b"",
    }  # ns/ has no __init__
    c = cd.closure(files, TOPS, [cd.Edge("co_core.ns"), cd.Edge("co_core.ns.mod")])
    assert c.unresolved == frozenset()
    assert c.namespaces == frozenset({"co_core.ns"})
    assert c.files == frozenset({"co_core/__init__.py", "co_core/ns/mod.py"})


def test_a_relative_import_past_the_top_level_resolves_to_nothing(cd):
    files = {"co_core/__init__.py": b"", "co_core/x.py": b"from ..pydantic import B\n"}
    assert cd.closure(files, TOPS, [cd.Edge("co_core.x")]).third_party == frozenset()


# --- verdicts -----------------------------------------------------------------


def test_equal_bytes_are_identical(cd):
    assert cd.verdict(b"x = 1\n", b"x = 1\n") == "identical"


def test_docstrings_and_comments_alone_are_docstrings_only(cd):
    old = b'"""A."""\ndef f():\n    """B."""\n    return 1  # one\nclass C:\n    """D."""\n'
    new = b'"""A2."""\ndef f():\n    """B2."""\n    return 1  # two\nclass C:\n    """D2."""\n'
    assert cd.verdict(old, new) == "docstrings-only"


def test_a_docstring_that_is_the_whole_body_strips_cleanly(cd):
    old, new = b'def f():\n    """A."""\n', b'def f():\n    """B."""\n'
    assert cd.verdict(old, new) == "docstrings-only"


def test_a_version_bump_is_version_only_even_with_a_docstring_edit(cd):
    old = b'"""Core."""\n__version__ = "1.0.0"\n'
    new = b'"""Core, now longer."""\n__version__ = "1.1.0"\n'
    assert cd.verdict(old, new) == "version-only"


def test_anything_else_is_changed(cd):
    assert cd.verdict(b"x = 1\n", b"x = 2\n") == "changed"
    old, new = b'__version__ = "1"\nx = 1\n', b'__version__ = "2"\nx = 2\n'
    assert cd.verdict(old, new) == "changed"


def test_a_file_at_one_version_only_is_added_or_removed(cd):
    assert cd.verdict(None, b"x = 1\n") == "added"
    assert cd.verdict(b"x = 1\n", None) == "removed"


# --- the report ---------------------------------------------------------------


def _report(cd, where: Path, **kw) -> str:
    """1.0.0 → 1.1.0 from both roots; ``kw`` may pass build_report's ``repo``."""
    return cd.build_report(
        "1.0.0",
        "1.1.0",
        roots=[where / "src", where / "scripts"],
        packages=PACKAGES,
        wheels=where / "wheels",
        **kw,
    )


def _later(cd, repo: Path) -> str:
    """1.1.0 → 1.2.0, from ``src`` alone, after a test wrote the 1.2.0 wheels."""
    kw = {"roots": [repo / "src"], "packages": PACKAGES, "wheels": repo / "wheels"}
    return cd.build_report("1.1.0", "1.2.0", **kw)


def test_the_report_counts_and_lists_every_file_that_is_not_identical(cd, repo):
    report = _report(cd, repo)
    assert "15 files at 1.0.0, 15 at 1.1.0" in report
    for line in [
        "- `version-only` co_core/__init__.py",
        "- `version-only` co_core_aio/__init__.py",
        "- `docstrings-only` co_core/bus/streams.py",
        "- `changed` co_core/models/changes.py",
        "- `added` co_core/models/policy.py",
        "- `removed` co_core/legacy.py",
    ]:
        assert line in report
    assert "co_core/util/hashing.py" not in report  # identical files aren't listed


def test_the_report_names_the_distributions_and_their_imports(cd, repo):
    report = _report(cd, repo)
    imports = "(imports `co_core`, `co_core_aio`)"
    assert f"packages `co-core`, `co-core-aio` {imports}" in report


def test_the_report_gives_the_requires_dist_delta_per_package(cd, repo):
    report = _report(cd, repo)
    assert "- co-core: added `httpx<1`" in report
    removed, added = "`co-core<1.1,>=1.0`", "`co-core<1.2,>=1.1`"
    assert f"- co-core-aio: removed {removed}; added {added}" in report


def test_the_report_names_unresolved_and_unparsed_only_when_there_are_any(cd, repo):
    report = _report(cd, repo)
    assert "Unresolved" not in report and "Not parsed" not in report
    wh = repo / "wheels"
    files = _core("1.2.0", v2=True)
    del files["co_core/extract/canonical.py"]
    files["co_core/util/hashing.py"] = "def digest(:\n"
    _wheel(wh, "co-core", "1.2.0", files)
    _wheel(wh, "co-core-aio", "1.2.0", _aio("1.2.0"))
    report = _later(cd, repo)
    assert "**Unresolved imports** (at 1.2.0): `co_core.extract.canonical`." in report
    unparsed = "`co_core/util/hashing.py`"
    assert f"**Not parsed, imports not followed** (at 1.2.0): {unparsed}." in report


def test_the_report_lists_third_party_and_dynamic_imports(cd, repo):
    report = _report(cd, repo)
    assert "`google`, `pydantic`" in report
    assert "co_core/bus/__init__.py:7" in report


def test_a_dynamic_import_that_only_moved_lines_is_listed_once(cd, repo):
    wh = repo / "wheels"
    files = _core("1.2.0", v2=True)
    files["co_core/bus/__init__.py"] = "\n\n" + files["co_core/bus/__init__.py"]
    _wheel(wh, "co-core", "1.2.0", files)
    _wheel(wh, "co-core-aio", "1.2.0", _aio("1.2.0"))
    report = _later(cd, repo)
    sites = [line for line in report.splitlines() if "import_module" in line]
    assert sites == ["- co_core/bus/__init__.py:9 `import_module(f'{__name__}.gcs')`"]


def test_the_report_lists_star_imports_and_namespace_packages(cd, repo):
    wh = repo / "wheels"
    files = _core("1.2.0", v2=True)
    files["co_core/models/__init__.py"] = "from co_core.util.hashing import *\n"
    files["co_core/ns/mod.py"] = ""
    files["co_core/models/policy.py"] = "import co_core.ns.mod\nX = 1\n"
    _wheel(wh, "co-core", "1.2.0", files)
    _wheel(wh, "co-core-aio", "1.2.0", _aio("1.2.0"))
    report = _later(cd, repo)
    star = "`from co_core.util.hashing import *`"
    assert f"- co_core/models/__init__.py:1 {star}" in report
    namespaces = "**Namespace packages, counted as resolved**"
    assert f"{namespaces} (at 1.2.0): `co_core.ns`." in report


def test_the_report_lists_a_roots_star_import_and_follows_its_all(cd, repo):
    (repo / "src" / "star.py").write_text("from co_core.extract import *\n")
    wh = repo / "wheels"
    for version in ("1.2.0", "1.3.0"):
        files = _core(version, v2=True)
        files["co_core/extract/__init__.py"] = '__all__ = ["unused"]\n'
        files["co_core/extract/unused.py"] = f"W = {version!r}\n"
        _wheel(wh, "co-core", version, files)
        _wheel(wh, "co-core-aio", version, _aio(version))
    kw = {"roots": [repo / "src"], "packages": PACKAGES, "wheels": wh, "repo": repo}
    report = cd.build_report("1.2.0", "1.3.0", **kw)
    assert "- src/star.py:1 `from co_core.extract import *`" in report
    assert "- `changed` co_core/extract/unused.py" in report


def test_the_report_lists_non_python_files_that_differ(cd, repo):
    report = _report(cd, repo)
    assert "- `changed` co_core/schema.json" in report
    assert "py.typed" not in report  # equal bytes: not listed


def test_every_report_states_its_limits(cd, repo):
    assert _report(cd, repo).rstrip().endswith(cd.LIMITS)
    for limit in ("dynamic imports", "`import *`", "`.py`", "namespace"):
        assert limit in cd.LIMITS


def test_roots_are_reported_in_the_order_given(cd, repo):
    report = _report(cd, repo)
    assert report.index(str(repo / "src")) < report.index(str(repo / "scripts"))


def test_roots_are_reported_relative_to_the_repo(cd, repo):
    report = _report(cd, repo, repo=repo)
    assert "Roots `src`, `scripts`;" in report
    assert str(repo) not in report


def test_diff_adds_a_code_level_diff_of_each_changed_file_only(cd, repo):
    plain, with_diff = _report(cd, repo), _report(cd, repo, show_diff=True)
    assert "```diff" not in plain
    assert "+    generation: int | None = None" in with_diff
    assert "co_core/bus/streams.py" not in with_diff.split("```diff", 1)[1]
    assert "Models." not in with_diff  # docstrings never reach the diff


# --- the packages and the roots --------------------------------------------------

PYPROJECT = """[project]
name = "acme"
dependencies = ["co-core>=1", "co-core-aio>=1", "httpx"]

[[tool.uv.index]]
name = "co-pypi"
url = "https://pkg.example/acme/co-pypi/simple/"
explicit = true

[tool.uv.sources]
co-core = { index = "co-pypi" }
co-core-aio = [{ index = "co-pypi", marker = "sys_platform == 'linux'" }]
httpx = { git = "https://example.invalid/httpx" }
"""


def test_the_packages_default_to_the_names_pinned_to_the_index(cd, tmp_path):
    (tmp_path / "pyproject.toml").write_text(PYPROJECT)
    assert cd.index_packages(tmp_path / "pyproject.toml") == ["co-core", "co-core-aio"]


def test_no_pyproject_pins_nothing(cd, tmp_path):
    assert cd.index_packages(tmp_path / "absent.toml") == []


def test_a_pyproject_that_does_not_parse_is_an_error_not_no_pins(cd, tmp_path):
    (tmp_path / "pyproject.toml").write_text("[tool.uv.sources\n")
    with pytest.raises(cd.PyprojectError, match=r"pyproject\.toml"):
        cd.index_packages(tmp_path / "pyproject.toml")


def test_the_roots_default_to_src_and_scripts_that_exist(cd, tmp_path):
    (tmp_path / "src").mkdir()
    roots, notes = cd.resolve_roots(None, tmp_path)
    assert roots == [tmp_path / "src"]
    assert notes == ["no scripts/ here; the default root is skipped"]


def test_the_knob_names_the_roots(cd, tmp_path):
    for d in ("service/src", "service/scripts", "src"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / ".skills").mkdir()
    knob = "# this repo's own layout\n\nservice/src\n  service/scripts  \n"
    (tmp_path / ".skills" / "closure_roots").write_text(knob)
    roots, notes = cd.resolve_roots(None, tmp_path)
    assert roots == [tmp_path / "service/src", tmp_path / "service/scripts"]
    assert notes == []


def test_a_root_the_knob_names_must_exist(cd, tmp_path):
    (tmp_path / ".skills").mkdir()
    (tmp_path / ".skills" / "closure_roots").write_text("app\n")
    with pytest.raises(cd.RootError, match="app"):
        cd.resolve_roots(None, tmp_path)


def test_flags_outrank_the_knob(cd, tmp_path):
    (tmp_path / ".skills").mkdir()
    (tmp_path / ".skills" / "closure_roots").write_text("absent\n")
    (tmp_path / "lib").mkdir()
    roots, _ = cd.resolve_roots([str(tmp_path / "lib")], tmp_path)
    assert roots == [tmp_path / "lib"]
    with pytest.raises(cd.RootError, match="nope"):
        cd.resolve_roots([str(tmp_path / "nope")], tmp_path)


def test_no_root_at_all_is_an_error(cd, tmp_path):
    with pytest.raises(cd.RootError, match="src"):
        cd.resolve_roots(None, tmp_path)


# --- the command ------------------------------------------------------------------


def _main(cd, repo, *args):
    roots = ["--root", str(repo / "src"), "--root", str(repo / "scripts")]
    packages = ["--package", "co-core", "--package", "co_core_aio"]
    return cd.main(
        [*args, *roots, *packages, "--wheels", str(repo / "wheels")],
        repo=repo,
    )


def test_main_writes_the_report_and_exits_zero_whatever_it_found(cd, repo, capsys):
    assert _main(cd, repo, "1.0.0", "1.1.0") == 0
    assert "`changed` co_core/models/changes.py" in capsys.readouterr().out


def test_main_reads_the_packages_and_the_roots_from_the_repo(cd, repo, capsys):
    (repo / "pyproject.toml").write_text(PYPROJECT)
    argv = ["1.0.0", "1.1.0", "--wheels", str(repo / "wheels")]
    assert cd.main(argv, repo=repo) == 0
    out = capsys.readouterr().out
    assert "packages `co-core`, `co-core-aio`" in out
    assert "co_core_aio/__init__.py" in out  # reached from scripts/


def test_main_exits_two_with_no_package_to_diff(cd, repo, capsys):
    argv = ["1.0.0", "1.1.0", "--wheels", str(repo / "wheels")]
    assert cd.main(argv, repo=repo) == 2
    assert "--package" in capsys.readouterr().err


def test_main_exits_two_on_a_pyproject_that_does_not_parse(cd, repo, capsys):
    (repo / "pyproject.toml").write_text("[tool.uv.sources\n")
    argv = ["1.0.0", "1.1.0", "--wheels", str(repo / "wheels")]
    assert cd.main(argv, repo=repo) == 2
    err = capsys.readouterr().err
    assert "does not parse" in err and "--package" not in err


def test_main_reports_its_roots_relative_to_the_repo(cd, repo, capsys):
    assert _main(cd, repo, "1.0.0", "1.1.0") == 0
    assert "Roots `src`, `scripts`;" in capsys.readouterr().out


def test_main_exits_two_on_a_missing_wheel(cd, repo, capsys):
    assert _main(cd, repo, "1.0.0", "9.9.9") == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "co_core-9.9.9-py3-none-any.whl" in captured.err
    assert FETCH in captured.err


def test_main_exits_two_on_a_corrupt_wheel(cd, repo, capsys):
    (repo / "wheels" / "co_core-1.1.0-py3-none-any.whl").write_bytes(b"truncated")
    assert _main(cd, repo, "1.0.0", "1.1.0") == 2
    err = capsys.readouterr().err
    assert "co_core-1.1.0-py3-none-any.whl" in err
    assert f"{FETCH} --dest {repo / 'wheels'} --version 1.1.0 co-core" in err


def test_main_exits_two_on_a_missing_root(cd, repo, capsys):
    argv = ["1.0.0", "1.1.0", "--root", str(repo / "nope"), "--package", "co-core"]
    assert cd.main([*argv, "--wheels", str(repo / "wheels")], repo=repo) == 2
    assert "nope" in capsys.readouterr().err


def test_main_exits_two_on_a_usage_error(cd):
    with pytest.raises(SystemExit) as exc:
        cd.main(["1.0.0"])
    assert exc.value.code == 2


def test_the_wheel_directory_is_required(cd, repo, capsys):
    with pytest.raises(SystemExit) as exc:
        cd.main(["1.0.0", "1.1.0", "--root", str(repo / "src")], repo=repo)
    assert exc.value.code == 2
    assert "--wheels" in capsys.readouterr().err


def test_the_script_runs_as_a_command(tmp_path):
    script = [sys.executable, "-I", str(SCRIPT)]
    run = {"capture_output": True, "text": True}
    helped = subprocess.run([*script, "--help"], check=False, **run)
    assert helped.returncode == 0 and "--wheels" in helped.stdout


# --- fetch, then diff ------------------------------------------------------------


def test_the_diff_reads_what_the_fetcher_writes(cd, repo):
    """The one contract between the two: the file names, end to end."""
    fetcher = _load(_script(FETCHER), "co_pypi_wheels_beside_the_diff")
    index = "https://pkg.example/acme/co-pypi/simple/"
    pages, blobs = {}, {}
    for dist, version, files, requires in _specs():
        name = cd.wheel_name(dist, version)
        blobs[name] = _wheel_bytes(dist, version, files, requires)
        digest = hashlib.sha256(blobs[name]).hexdigest()
        link = f'<a href="{index}{dist}/{name}#sha256={digest}">{name}</a>'
        pages[f"{index}{dist}/"] = pages.get(f"{index}{dist}/", b"") + link.encode()

    def opener(request):
        url = request.full_url
        if url in pages:
            return io.BytesIO(pages[url])
        if url.rsplit("/", 1)[-1] in blobs:
            return io.BytesIO(blobs[url.rsplit("/", 1)[-1]])
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    dest = repo / "fetched"
    auth, versions = ("oauth2accesstoken", "fake-token"), ["1.0.0", "1.1.0"]
    fetcher.fetch_wheels(index, auth, PACKAGES, versions, dest, opener=opener)
    roots = [repo / "src", repo / "scripts"]
    kw = {"roots": roots, "packages": PACKAGES, "wheels": dest}
    fetched = cd.build_report("1.0.0", "1.1.0", **kw)
    assert fetched == _report(cd, repo).replace(str(repo / "wheels"), str(dest))


# --- the installed copy ------------------------------------------------------


def test_the_diff_is_the_installed_one_unedited():
    text = SCRIPT.read_text()
    match = re.search(rf"^{re.escape(MARK_SHA)}(\w+)$", text, flags=re.M)
    assert match, f"{NAME} has no co-pypi marker: run install.sh --co-pypi"
    zeroed = text.replace(match.group(0), MARK_SHA + "0" * 64, 1)
    assert hashlib.sha256(zeroed.encode()).hexdigest() == match.group(1), (
        f"{NAME} was edited by hand. Raise the change on gregoryfoster/skills, "
        "then reinstall with install.sh --co-pypi"
    )


def test_the_repos_ruff_leaves_the_diff_alone():
    """A `ruff --fix` or `ruff format` pass would edit the installed diff and
    break its marker, so the repo's ruff excludes it."""
    if SCRIPT.parent == HERE:
        pytest.skip("beside its test: the skill's own copy, in no consumer repo")
    pyproject = SCRIPT.parent.parent / "pyproject.toml"
    ruff = tomllib.loads(pyproject.read_text()).get("tool", {}).get("ruff")
    if ruff is None:
        pytest.skip("no [tool.ruff] in pyproject.toml")
    excluded = [*ruff.get("exclude", []), *ruff.get("extend-exclude", [])]
    advice = f'add "scripts/{NAME}" to [tool.ruff] extend-exclude'
    assert f"scripts/{NAME}" in excluded, advice


# --- built to travel ---------------------------------------------------------


def test_the_diff_is_no_one_repos():
    """No repo's name and no repo's packages: the defaults come from the repo."""
    text = SCRIPT.read_text().lower()
    for word in ("replicator", "co_core", "co-core"):
        assert word not in text, word


def test_the_diff_imports_the_standard_library_alone():
    """It runs under `uv run --no-project`: nothing to install, nothing resolved."""
    tree = ast.parse(SCRIPT.read_text())
    names = {
        alias.name if isinstance(node, ast.Import) else node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    tops = {name.split(".")[0] for name in names} - {"__future__", ""}
    assert tops <= set(sys.stdlib_module_names), tops - set(sys.stdlib_module_names)
