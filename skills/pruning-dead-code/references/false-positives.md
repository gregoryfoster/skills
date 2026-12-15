# False positives, by framework

vulture matches names. A symbol that something calls in a way vulture can't see
reads as unused. That covers code that is:

- reached by a decorator;
- called back by a framework;
- looked up with `getattr`;
- named as a string in config.

Each section below names the pattern and its fix. There are two kinds of fix:

- **`ignore_decorators`** in `[tool.vulture]`, when the whole class of symbol is
  registered by a decorator;
- **an allowlist entry**, in import form with its reason, when the symbol is
  one of a few.

Prefer the narrowest fix. An `ignore_decorators` pattern that is too broad hides
the real dead routes too.

## FastAPI routes and handlers

FastAPI calls route functions through the decorator, so nothing calls them by
name. Routers aren't always named `router`: `@health_router.get` and
`@app.get` both occur. So match the method, not the object:

```toml
ignore_decorators = ["@*.get", "@*.post", "@*.put", "@*.patch", "@*.delete", "@*.head", "@*.options", "@*.websocket", "@*.exception_handler", "@*.middleware", "@*.on_event"]
```

A dependency passed only as `Depends(get_db)` is a use: the name appears.
Lifespan handlers passed as `lifespan=lifespan` are uses too.

## Click and Typer commands

A command is reached through its group's registration, not by name:

```toml
ignore_decorators = ["@*.command", "@*.group", "@click.command", "@click.group", "@*.callback"]
```

A command added with `cli.add_command(sync)` is a use, since the name appears.

## Pydantic

- `@field_validator`, `@model_validator`, `@computed_field`,
  `@field_serializer` and `@model_serializer` methods are called by Pydantic:
  add `"@field_validator", "@model_validator", "@computed_field",
  "@field_serializer", "@model_serializer"` (and `@validator` /
  `@root_validator` on v1).
- Fields are `unused variable` findings, which the filter already drops.
- `model_config` is an unused variable too, so it's dropped as well.

## SQLAlchemy `TypeDecorator` hooks

`process_bind_param`, `process_result_value`, `process_literal_param` and
`load_dialect_impl` are called by the ORM. They're few, so allowlist each one
with its reason:

```python
from mypkg.db.ulid import ULIDType

ULIDType.process_bind_param  # SQLAlchemy TypeDecorator hook, called by the ORM
ULIDType.process_result_value  # SQLAlchemy TypeDecorator hook, called by the ORM
```

`__tablename__` and mapped columns are variables, so they're dropped.

## Names written as dotted-path text in config

The logging `dictConfig` `"()"` key, uvicorn's `--log-config` JSON, a
`"class": "mypkg.logging.JsonFormatter"` entry, and Celery or entry-point
strings all name a symbol as text. vulture never sees that as a use. Allowlist
it and name the file in the reason:

```python
from mypkg.logging import ColorMessageFilter

ColorMessageFilter  # named as a string in src/core/log_config.json "()"
```

This is a real usa-wa case: `ColorMessageFilter`, referenced only from
`log_config.json`.

## `[project.scripts]` entry points

`mypkg-sync = "mypkg.cli:main"` calls `main` by text. Allowlist each entry point
with the reason `[project.scripts] mypkg-sync`.

## Test-support modules under `src`

Fixtures, factories and fakes that ship inside the package for the tests'
use have callers only in tests. A caller in tests isn't a caller in production,
so these modules read as dead. Put them in `[tool.vulture] exclude`, for
example `exclude = ["src/mypkg/testing/"]`, rather than allowlisting each
symbol.

## Others that come up

- **Dunder methods** (`__enter__`, `__repr__`, `__eq__`) are whitelisted by
  vulture itself.
- **`__all__` re-exports** count as uses.
- **Abstract methods and protocol members** are called through the base class.
  Allowlist them on the concrete class, with the reason "implements
  `<Protocol>.<method>`".
- **Signal or event handlers** registered with a decorator take the
  decorator's pattern in `ignore_decorators`. Handlers registered by a call
  such as `connect(handler)` are already uses.
