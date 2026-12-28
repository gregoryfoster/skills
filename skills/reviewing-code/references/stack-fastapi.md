# Stack: FastAPI

Loaded when `gather-context.sh`'s Stack section lists `framework fastapi` or
`nested fastapi <dir>`, after [stack-python.md](stack-python.md).
These lines add to SKILL.md's, phase by phase. A dimension here that shares a
name with one in SKILL.md's Phase 2 replaces it; the rest add to the list.

## Phase 1

- Identify all files touched and their roles (route handler vs model vs core infra vs test)
- Check the live app if UI changes are involved (browser screenshot of `/docs` if OpenAPI changed)
- Run targeted imports/scripts to catch obvious syntax errors before reporting

## Rationalization prevention

| Thought | Reality |
|---|---|
| "Pydantic model is internal, breaking changes are fine" | API contract leaks through OpenAPI and consumers. Flag breaking changes explicitly. |

## Phase 2: dimensions

- **Data integrity** — schema constraints, migration safety, transactional boundaries
- **Documentation** — do AGENTS.md, README.md, docstrings, and OpenAPI descriptions reflect changes?
- **Robustness** — error handling, idempotency, graceful degradation; FastAPI exception handlers cover new failure modes; **no blocking calls in async handlers** (sync httpx, `time.sleep`, `open()`, subprocess — the ruff `ASYNC` rules catch most, but flag any that slip through)
- **TDD discipline** — red commit present before green commit (`git log --oneline` evidence of failing-test-first commits); new behavior has corresponding tests
- **API contract** — Pydantic model changes flagged as breaking vs. non-breaking (field renames, removed fields, tightened validation = breaking; added optional fields = non-breaking); field names, types, validation, defaults reviewed for consistency
- **Generated-code drift** — when a change touches an OpenAPI spec, a vendored spec snapshot, or models a generated client consumes: was the client regenerated? Stale vendored clients shipped real bugs (archiver #66)
- **Version lockstep** — `pyproject.toml` version vs any mirrored version (package.json, CHANGELOG, hardcoded FastAPI `version=`) still agree
- **Logging convention** — `get_logger(__name__)` from `src.core.logging`; `configure_logging()` only at entry points (project entrypoint module, never in library code)
- **Security** — no hardcoded credentials; secrets via env only; input validation at the route boundary

A service's units and its journald priorities are
[stack-service.md](stack-service.md)'s, loaded when the repo tracks a unit.

## Phase 3.5

- `FAST`/`ASYNC` rule findings are 🟡 minimum — a blocking call in an async handler (`ASYNC2xx`) that sits on a hot path is 🔴

## Documentation sweep

If changes affect schema, new APIs, user-facing behavior, deployment, or route inventory — flag missing documentation updates as numbered findings. Spot-check AGENTS.md and README for drift: file paths still valid, conventions still match the code, route table still complete, OpenAPI descriptions still match field semantics.
