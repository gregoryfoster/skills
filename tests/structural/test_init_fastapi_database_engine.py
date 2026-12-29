"""#922 — the FastAPI scaffold's engine checks a connection before using it.

`init-project-fastapi` scaffolded `create_async_engine(url, echo=False)`. A
Postgres restart closes every connection the pool holds, and that engine hands
one out untested, so the first request after the restart fails though the
database is back. Engines without the setting served 503s this way on three
cohort hosts during patch runs; notifier's was the scaffold's own call.

What this file pins:

- **The setting, not the word**: `database-scaffolding.md`'s
  `src/core/database.py` block parses, and its one `create_async_engine` call
  passes `pool_pre_ping=True`. The comment beside the call names the setting
  too, so a text search would pass with the argument gone.

Keep this list current — it is the file's index.
"""

import ast
import re
from pathlib import Path

import pytest

REFERENCE = (
    Path(__file__).resolve().parents[2]
    / "skills/init-project-fastapi/references/database-scaffolding.md"
)

DATABASE_BLOCK = re.compile(
    r"^## `src/core/database\.py`$(?:(?!^## ).)*?^```python\n(.*?)^```",
    re.MULTILINE | re.DOTALL,
)


def _database_module() -> str:
    """The `src/core/database.py` the reference tells an agent to write."""
    m = DATABASE_BLOCK.search(REFERENCE.read_text())
    assert m, f"no python block under `src/core/database.py` in {REFERENCE.name}"
    return m.group(1)


def _pre_ping_settings(source: str) -> list[bool]:
    """Per `create_async_engine` call: whether it passes a literal `pool_pre_ping=True`."""
    return [
        any(
            kw.arg == "pool_pre_ping"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value is True
            for kw in node.keywords
        )
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "create_async_engine"
    ]


class TestScaffoldedEngineChecksItsConnections:
    def test_the_engine_sets_pool_pre_ping(self):
        assert _pre_ping_settings(_database_module()) == [True], (
            "the scaffolded src/core/database.py must create one engine, with "
            "pool_pre_ping=True: without it the first request after a Postgres "
            "restart takes a dead connection and fails (#922)"
        )

    @pytest.mark.parametrize(
        "call",
        [
            "create_async_engine(url)  # pool_pre_ping=True",
            "create_async_engine(url, pool_pre_ping=False)",
        ],
    )
    def test_a_missing_or_false_setting_is_caught(self, call: str):
        assert _pre_ping_settings(call) == [False]
