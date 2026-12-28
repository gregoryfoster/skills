# Stack: Python

Loaded for a Python repo: when `gather-context.sh`'s Stack section lists
`toolchain uv`, a Python framework (`framework fastapi`, `framework click` or
`undetermined framework`), a `nested` project, or `tracks alembic`.
These lines add to SKILL.md's, phase by phase. A dimension here that shares a
name with one in SKILL.md's Phase 2 replaces it; the rest add to the list.

## Phase 1: what `gather-context.sh` ran

With `toolchain uv` only: uv runs where uv manages the project, so a pip or
Poetry repo gets neither check, and its own lint and import commands stand in
for them below.

A `nested <name> <dir>` line means the root has no `pyproject.toml` and `<dir>`
has one. The script ran neither check for it: run them in `<dir>` yourself.

The script runs `uv run ruff check .` informationally (output captured; lint failures become Phase 3 findings, not gather-context errors) alongside the standard git diff/status output.

The import check runs beside it:

- `uv run python -c "import <PACKAGE>"` — the import target is auto-detected from `pyproject.toml` (`[project] name`, hyphens normalized to underscores). Auto-detection is a heuristic; if it picks the wrong package, the project should commit a `.skills/import-targets` file at the repo root (one package per line) which the script consumes instead.

A target named in `.skills/import-targets` always runs. A name guessed from
`[project] name` runs only when the tree has it as `<name>/` or `src/<name>/`,
as the ship gate filters it: most services package their code as `src`, and
importing a name that is nowhere in the repo tests the guess, not the
packaging. A guessed name the tree lacks is said, with the remedy. A resolver
that could not run is said too, as `(not run: …)`: report it as a finding.

## Rationalization prevention

| Thought | Reality |
|---|---|
| "Naive datetime is close enough" | ISO 8601 UTC only. Naive datetimes cause silent timezone drift in production. |

## Phase 2: dimensions

- **Convention compliance** — AGENTS.md patterns (logging, naming, style); `uv.lock` committed alongside `pyproject.toml`; ruff rule set
- **Pydantic v2 idioms** — `X | None` syntax over `Optional[X]`; mutable default footgun (use `Field(default_factory=list)` not `= []`); type hints on every signature; `model_config` not `Config` inner class
- **Datetime convention** — ISO 8601, UTC only; no naive datetimes; `datetime.now(timezone.utc)` not `datetime.now()`

When the Stack section lists `tracks alembic`:

- **Migration safety** — new alembic revisions are idempotent/replayable from empty (`upgrade head` on a fresh DB); model changes have a matching generated migration (`uv run alembic check` clean); no bare `create_all` reintroduced at startup

## Phase 3.5: the lint gate

- Run the lint/format gate against changed files and report any violations as findings:
  - `uv run ruff check .`
  - `uv run ruff format --check .`
- Lint/format violations are 🟡 by default, 🔴 if they signal a real bug (e.g., undefined name, unreachable code, unused import shadowing intent)
