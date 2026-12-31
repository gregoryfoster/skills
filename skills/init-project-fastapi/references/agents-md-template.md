# AGENTS.md template

Full `AGENTS.md` template for the `init-project-fastapi` skill (Phase 4). Adapt for the project. Replace `<PROJECT_NAME>`, `<PROJECT_DESCRIPTION>`, `<API_PORT>`, `<API_PORT_DEV>` (= `<API_PORT> + 1`) and `<PYTHON_VERSION>` ([`core-config-files.md`](core-config-files.md)) throughout.

Conditional blocks are gated on branch-point parameters, opened with `> Include when <PARAM>=<value>:` and closed with `> end include` — always both, so the block's extent is unambiguous. Conditions may be `AND`-joined (`> Include when A=x AND B=y:`), in which case every clause must hold. Drop the block when the condition is false; otherwise write the rendered contents (with placeholders substituted).

**`<DEV_SERVER>`** is the command that runs a checkout. `<port>` is `<API_PORT_DEV>`, or `<API_PORT>` when `DEPLOY_TARGET=none`:

| `SERVICE_SHAPE` | `BIND` | Command |
|---|---|---|
| `api` | `loopback` | `uv run uvicorn src.api.main:app --host 0.0.0.0 --port <port> --reload --log-config src/core/log_config.json` |
| `api` | `tailnet` | `scripts/tailnet_exec.sh uvicorn src.api.main:app --host TAILNET_HOST --port <port> --reload --log-config src/core/log_config.json` |
| `worker` | `loopback` | `uv run python -m src.worker --host 127.0.0.1 --port <port>`, or with no arguments when `API_PORT=none` |
| `worker` | `tailnet` | `scripts/tailnet_exec.sh python -m src.worker --host TAILNET_HOST --port <port>` |

The first binds `0.0.0.0` because exe.dev's HTTPS proxy reaches a dev server no other way.

```markdown
# <PROJECT_NAME> — Agent Guidelines

Be terse. Prefer fragments over full sentences. Skip filler and preamble. Sacrifice grammar for density. Lead with the answer or action.

## Project Overview

<PROJECT_DESCRIPTION>

## Development Methodology

TDD required. Red → Green → Refactor. No production code without a failing test first.

## Environment & Tooling

Python ≥<PYTHON_VERSION> (the host's own), uv, pytest, ruff. `ty` is available as a **non-gating** type checker (`uv run ty check`) — advisory only; no pre-commit or CI gate.

<!-- BEGIN socraticode-policy -->
## Code Exploration Policy

SocratiCode is the preferred semantic-search tool for this repo (once indexed; the artifact manifest lives in `.socraticodecontextartifacts.json`, and the index itself lives in the local Qdrant store + on-disk graph once `codebase_index` has run). Its MCP tools are **deferred** — schemas load only after a `ToolSearch` prefetch.

**Negative rule.** For broad semantic questions ("where is X", "how does Y work", "what depends on Z"), use SocratiCode MCP tools first. Reach for `grep`/`ripgrep` only on exact strings (error messages, log lines, known symbols). Reserve the Explore subagent for path-pattern walks (e.g. "all `*.py` under `src/api/routes/`"), not semantic search.

| Goal | Tool |
|------|------|
| Where is X defined / how does Y work / what files touch Z | `codebase_search` |
| Exact string/regex match (errors, log lines, known symbols) | `grep` / `rg` |
| Blast radius of changing/deleting a file or function | `codebase_impact` |
| What does an entry point actually do? | `codebase_flow` |
| Callers and callees of a function | `codebase_symbol` |
| Imports/dependents of a file | `codebase_graph_query` |
| Deployment topology, runbooks, design history | `codebase_context` / `codebase_context_search` |
| Current DB schema, allowed values, migrations | `codebase_search` or `alembic/versions/` — an unfiltered context search can answer from a superseded plan |

Prefetch query — run via `ToolSearch` at session start:

`select:mcp__plugin_socraticode_socraticode__codebase_search,mcp__plugin_socraticode_socraticode__codebase_symbol,mcp__plugin_socraticode_socraticode__codebase_symbols,mcp__plugin_socraticode_socraticode__codebase_flow,mcp__plugin_socraticode_socraticode__codebase_impact,mcp__plugin_socraticode_socraticode__codebase_graph_query,mcp__plugin_socraticode_socraticode__codebase_status,mcp__plugin_socraticode_socraticode__codebase_context,mcp__plugin_socraticode_socraticode__codebase_context_search`
<!-- END socraticode-policy -->

## Project Layout

​```
> Include when SERVICE_SHAPE=api:
src/api/        — FastAPI app (ASGI, routes, schemas); /api/v1/ versioned; /health, /ready root-level
src/api/main.py — App factory, lifespan, router registration
src/api/deps.py — FastAPI dependencies (DB session, auth)
> end include
> Include when SERVICE_SHAPE=worker:
src/worker.py   — Entry point: checks settings, then loops until SIGTERM; work_once() is one turn
src/core/liveness.py — Check-in to co-status, sent only while turns finish
src/core/health.py   — GET /health on asyncio, when the worker has a port
> end include
> Include when ADMIN_UI=htmx:
src/api/admin/  — Server-rendered admin surface (HTMX + Jinja2); /admin/ gated by trusted-proxy header
src/templates/  — Jinja2 templates (base.html + admin pages/partials)
src/static/     — Static assets; vendor/htmx.min.js is vendored (no CDN, no Node toolchain)
> end include
src/core/       — Shared domain logic, logging, config
src/core/logging.py  — configure_logging() + get_logger()
src/core/config.py   — Settings / env access (see Environment Variables)
> Include when DB_BACKED=yes:
src/core/database.py — Async engine + session factory
src/core/models.py   — SQLAlchemy declarative base + tables (or src/core/models/ package)
alembic/             — Database migrations
> end include
tests/          — Mirrors src/ structure; integration tests in `@pytest.mark.integration`
docs/           — Reference docs (COMMANDS, SKILLS); docs/plans/ holds implementation plans
> Include when DEPLOY_TARGET=releases:
deploy/         — systemd units; scripts/deploy.sh (installed, never edited) installs them
> end include
> Include when BIND=tailnet:
scripts/tailnet_exec.sh — Runs a program on this host's tailnet address, and no other
> end include
​```

## Infrastructure

**Single-VM setup.** Units run a read-only release of a CI-green `main` commit; only `scripts/deploy.sh` changes it (`DEPLOYMENT.md`) [DEPLOY_TARGET=releases].

| Service | Framework | Port | Managed by |
|---|---|---|---|
> Include when SERVICE_SHAPE=api:
| API (live) | FastAPI | <API_PORT> | `<PROJECT_NAME>-api.service` on `/srv/<PROJECT_NAME>/live` [DEPLOY_TARGET=releases] |
| API (dev) | FastAPI | <API_PORT_DEV> | manual uvicorn |
> end include
> Include when SERVICE_SHAPE=worker:
| Worker (live) | asyncio | <API_PORT> (`/health`), or none | `<PROJECT_NAME>-worker.service` on `/srv/<PROJECT_NAME>/live` [DEPLOY_TARGET=releases] |
| Worker (dev) | asyncio | <API_PORT_DEV>, or none | by hand |
> end include

> Include when SERVICE_SHAPE=api AND BIND=loopback:
`<API_PORT_DEV>` = `<API_PORT> + 1`. The exe.dev proxy transparently forwards ports 3000–9999; the dev server is reachable at `https://<PROJECT_NAME>.exe.xyz:<API_PORT_DEV>/`.
> end include
> Include when BIND=tailnet:
**Live and dev listen on this host's tailnet address alone**, through `scripts/tailnet_exec.sh`. Never start either on another. On a machine with no tailnet, set `TAILNET_BIND_HOST=127.0.0.1` for the one command.
> end include

## Server Lifecycle

> Include when DEPLOY_TARGET=releases:
**Port <API_PORT> belongs to the release.** Never start a dev server on it.

| Situation | Action |
|---|---|
| Merged to main, CI green | `scripts/deploy.sh` (`shipping-work` runs it) |
| Testing a worktree/branch | The dev server, below |
| Debugging the live service | `journalctl -u <PROJECT_NAME>-api -f` (a worker's unit is `<PROJECT_NAME>-worker`), `journalctl -t <PROJECT_NAME>-deploy` |
| After DB model changes [DB_BACKED=yes] | Commit the migration; the deploy applies it |

**Dev server workflow.** Run on port `<API_PORT_DEV>` so the live service stays up. Load env in the same command (§ Environment Variables):

​```bash
eval "$(sed -n 's/^#   //; /^load_env() [{]/,/^[}]/p' skills/shipping-work/scripts/pre-ship.sh)"
ENV_FILE=.env; [ -r "$ENV_FILE" ] || ENV_FILE="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.env"
load_env /etc/<PROJECT_NAME>/<PROJECT_NAME>.env; load_env "$ENV_FILE"
<DEV_SERVER>
​```
> end include

> Include when DEPLOY_TARGET=none:
No production deployment yet. Run dev server on port <API_PORT>:

​```bash
<DEV_SERVER>
​```
> end include

## Environment Variables

> Include when DEPLOY_TARGET=releases:
Two env files, loaded in order (later values override):

1. **`/etc/<PROJECT_NAME>/<PROJECT_NAME>.env`** — production settings, the only env file a unit loads. Secrets (`DATABASE_URL`, etc.) are files in root-only `/etc/<PROJECT_NAME>/credentials/`, passed by `LoadCredential=` (`DEPLOYMENT.md`).
2. **`.env`** (repo root, git-ignored) — dev/agent secrets (`GH_TOKEN`, `TEST_DATABASE_URL`). Never commit. Production never reads it.

For shell commands, **parse the files, never source them**: sourcing runs a file as shell code, so anything in it that isn't a plain `KEY=value` executes or expands. `load_env` exports what it loads, so keep secrets a shell doesn't need out of these files. Load them **in the same command as whatever needs them**: an agent's tool starts a fresh shell per call, so a function defined in one call is gone in the next. The first line defines `load_env` in place from the recipe in `skills/shipping-work/scripts/pre-ship.sh`'s header, which stays the only copy; the second picks the checkout's own `.env`, or from a linked worktree the primary checkout's, as the recipe's `ENV_FILE` lines do:

​```bash
eval "$(sed -n 's/^#   //; /^load_env() [{]/,/^[}]/p' skills/shipping-work/scripts/pre-ship.sh)"
ENV_FILE=.env; [ -r "$ENV_FILE" ] || ENV_FILE="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.env"
load_env /etc/<PROJECT_NAME>/<PROJECT_NAME>.env; load_env "$ENV_FILE"
​```
> end include

> Include when DEPLOY_TARGET=none:
**`.env`** (repo root, git-ignored): all secrets. Never commit. **Parse it, never source it**, in the same command as whatever needs it, since an agent's tool starts a fresh shell per call. The first line defines `load_env` in place from the recipe in `skills/shipping-work/scripts/pre-ship.sh`'s header; the second finds the primary checkout's `.env` from a linked worktree:

​```bash
eval "$(sed -n 's/^#   //; /^load_env() [{]/,/^[}]/p' skills/shipping-work/scripts/pre-ship.sh)"
ENV_FILE=.env; [ -r "$ENV_FILE" ] || ENV_FILE="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.env"
load_env "$ENV_FILE"
​```
> end include

Currently defined:
- `GH_TOKEN` — GitHub personal access token (used by `gh` CLI). The `using-github-cli` hook gives it to every Bash call, read inside the call so it never appears on a command line. Pass a cross-repo `GH_TOKEN_<REPO>` per call: `GH_TOKEN="$(bash skills/using-github-cli/scripts/env-value.sh GH_TOKEN_<REPO>)" gh …`. Check presence with `${GH_TOKEN:+set}`, never `${GH_TOKEN:-…}`.
> Include when DB_BACKED=yes:
- `DATABASE_URL` — PostgreSQL connection string
- `TEST_DATABASE_URL` — PostgreSQL connection string for the test database (name must end `_test`)
- `<PROJECT_UNDERSCORE_UPPER>_ALLOW_PRODUCTION_DB` — set to `1` only via `Environment=` in the production API unit (and the deploy's migration), **never in an env file** (systemd env files override `Environment=`, which would defeat the guard); the app refuses to boot against a non-`_dev`/`_test` database without it
> end include
> Include when AUTH_STYLE=header-token:
- `API_AUTH_TOKEN` — shared secret for `X-API-Key` on `/api/v1/*`; unset = all authed routes return 503 (fail-closed)
> end include
> Include when ADMIN_UI=htmx:
- `ADMIN_AUTH_HEADER` — name of the trusted-proxy identity header gating `/admin/*` (exe.dev pattern); unset = admin routes return 503 (fail-closed)
- `ADMIN_LOGIN_URL` — redirect target for unauthenticated admin requests (303 for browsers, `HX-Redirect` for htmx); unset = plain 401
> end include

The build id is the release's `REVISION` (`/health`'s `revision`; `dev` in a checkout).

## Common Commands

​```bash
# Install dependencies
uv sync
# [PRIVATE_INDEX=co-pypi] when uv must download a private file:
scripts/co-pypi.sh uv sync --locked
scripts/co-pypi.sh uv lock

# Load environment (required before running server, migrations, or gh), in the
# same command as what needs it (§ Environment Variables)
eval "$(sed -n 's/^#   //; /^load_env() [{]/,/^[}]/p' skills/shipping-work/scripts/pre-ship.sh)"
ENV_FILE=.env; [ -r "$ENV_FILE" ] || ENV_FILE="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/.env"
load_env /etc/<PROJECT_NAME>/<PROJECT_NAME>.env; load_env "$ENV_FILE"   # DEPLOY_TARGET=none: drop the /etc load

# Run tests
uv run pytest

# Run a subset of tests (skip the coverage gate, which measures all of src/)
uv run pytest --no-cov tests/path/to/test.py

# Run integration tests (requires PostgreSQL) [DB_BACKED=yes]
uv run pytest -m integration

# Run linter
uv run ruff check .

# Type check (advisory, non-gating; skills-vendor/ excluded)
uv run ty check

# Database migrations [DB_BACKED=yes]
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "description"

# Dev server
<DEV_SERVER>

# [DEPLOY_TARGET=releases] once CI is green; `scripts/deploy.sh <sha12>` rolls back
scripts/deploy.sh
​```

Full reference: `docs/COMMANDS.md`

## Agent Skills

Skills in `skills/` (agentskills.io) and `.claude/skills/` (Claude Code). Reference: `docs/SKILLS.md`

## Design & Planning

This project's preferences for `brainstorming` and `writing-plans`. Both are linked from `skills-vendor/`, never overridden; these override their defaults.

- **When:** an explicit "brainstorm" / "design this", a new feature, or ambiguous scope. A bug fix with an agreed cause, a directed task with no design ambiguity, or more work on an approved design needs no brainstorming.
- **Design doc:** `docs/plans/YYYY-MM-DD-<topic>-design.md` (or `.skills/plans_dir`), committed as `#<n> docs: add design doc for <topic>`. Goal, approved approach, key decisions with rationale, out of scope.
- **After approval:** `gh issue create` (summary, the design doc's path, scope), then `using-git-worktrees` for a feature branch.
- **Plan:** after a design, `writing-plans` isn't automatic (obra's `brainstorming` makes it the next step). Its own Phase 1 decides: multi-session work or work across subsystems gets a plan; otherwise straight to TDD.

## Conventions

**Commit Messages:**
​```
#<number> [type]: <description>      # with issue
[type]: <description>                # without issue
​```
Types: feat, fix, refactor, docs, test, chore

**Landing:** `main` takes no push. Work on a branch and open a PR (`.skills/merge_mode` is `pr`).

**Logging:**
​```python
from src.core.logging import get_logger
logger = get_logger(__name__)
​```
Entry points only: `configure_logging()` is called once, inside the FastAPI `lifespan`, or a worker's `main()`. Never in library modules.

The app's own records are JSON (an API's uvicorn lines too, via `--log-config src/core/log_config.json`), one object per line, keyed `{level, logger, message, timestamp}`.

**Date & Time:**
- All UTC
- ISO 8601: `YYYY-MM-DDTHH:MM:SS.ffffffZ` (timestamps), `YYYY-MM-DD` (dates)

**General:**
- No inline module imports; all at file top
- Docstrings for public modules, classes, functions
- Test structure mirrors source (`src/foo.py` → `tests/test_foo.py`)
- Explicit imports only
- Small, focused functions
```
