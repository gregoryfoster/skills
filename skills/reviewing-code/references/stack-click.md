# Stack: Click

Loaded when `gather-context.sh`'s Stack section lists `framework click` or
`nested click <dir>` (click or typer is a dependency, and fastapi is not), after
[stack-python.md](stack-python.md).
These lines add to SKILL.md's, phase by phase. A dimension here that shares a
name with one in SKILL.md's Phase 2 replaces it; the rest add to the list.

## Phase 1

- Identify all files touched and their roles (Click command vs core lib vs test)
- Run targeted imports/scripts to catch obvious syntax errors before reporting

## Rationalization prevention

| Thought | Reality |
|---|---|
| "The new command works locally" | Verify it's registered on the project's Click entrypoint — an unregistered command never reaches a user. |
| "It's just a decorator order tweak" | Click decorator order changes parameter binding semantics. Treat ordering changes as behavior changes. |

## Phase 2: dimensions

- **Data integrity** — for CLIs that touch storage (archive, ingest, sync flows): schema constraints, migration safety, transactional boundaries, idempotent retries
- **Documentation** — do AGENTS.md, README.md, docstrings, and `--help` output reflect changes?
- **Robustness** — error handling, idempotency, graceful degradation; user-facing error messages distinguishable from stack traces
- **Click command correctness** — decorator order is meaningful (typical pattern: `@command` → `@pass_context` → custom `@click_option_*` decorators → `@click.option`); `ctx.invoke` used correctly for delegation; `ctx.obj` carries a typed binding (e.g., `ctx_obj: AppContext`) rather than an untyped dict
- **ParamType testability** — `convert()` is a ParamType's only conversion hook, so test a custom ParamType through it and mock what it reaches for (`ctx.obj` and its service accessors) rather than avoiding it; a pure ParamType needs no mocking at all. `callback` is not a ParamType attribute — it belongs to `Parameter`/`Option` (a post-conversion hook) and to `Command` (the decorated function), so it is *command* tests that skip conversion, by calling `command.callback(...)` with pre-built objects instead of going through option parsing.
- **Command registration** — newly added Click commands are registered in the project's entrypoint module (e.g., `src/<project>.py`). An unregistered command compiles, imports, and passes type checks but is invisible to users.
- **Cross-package boundary** — if a change crosses into a shared library (e.g., `../cannobserv/` consumed from `cli`), flag it for separate review of the library's consumers. Public-API changes in a shared library ripple.
- **Security** — no hardcoded credentials; secrets via env only; input validation at command boundaries (Click `type=` + a custom ParamType's `convert()`)

## Documentation sweep

If changes affect command surface, new flags, user-facing behavior, deployment, or `--help` output — flag missing documentation updates as numbered findings. Spot-check AGENTS.md and README for drift: file paths still valid, conventions still match the code, command inventory still complete, `--help` output still matches documented behavior.
