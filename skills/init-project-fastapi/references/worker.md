# A worker instead of a web API (`SERVICE_SHAPE=worker`)

For a service whose work isn't answering HTTP: a consumer, a poller, or a listener that FastAPI on uvicorn can't be, such as HTTP `CONNECT` ([#958](https://github.com/gregoryfoster/skills/issues/958)). It is one asyncio loop with no FastAPI, no uvicorn and no httpx, modelled on CannObserv/processor. Every phase runs as `SKILL.md` says, except as below.

## What it settles, at the parameter step

| Parameter | For a worker |
|---|---|
| `API_PORT` | The port of its `GET /health`, or `none`: no listener, and the deploy reads the `ready` record |
| `AUTH_STYLE`, `ADMIN_UI` | `none`. Both are FastAPI's, so refuse any other value |
| `SETTINGS_STYLE` | `pydantic-settings`. The entry point checks every setting before it starts, so refuse `os.environ` |
| `BIND` | `tailnet` needs a port: refuse it with `API_PORT=none` |
| `LAYOUT` | `single`. The copies below go in a root `src/`, so refuse `workspace` |

## Phase 3: `pyproject.toml`

- `dependencies`: leave out `fastapi` and `uvicorn[standard]`.
- `dev`: leave out `anyio` and `httpx`.
- Ruff's `select`: leave out `FAST`.

## Phase 4: `AGENTS.md`

With `API_PORT=none` there is no port to name, so edit the rendered file, and give the README and `docs/COMMANDS.md` none either:

- Drop "**Port … belongs to the release.** Never start a dev server on it."
- "Run on port `…` so the live service stays up" becomes "It runs beside the live service".
- "No production deployment yet. Run dev server on port …" ends "Run the dev server".

## Phases 5 and 5b: the source

No `src/api/`, and no `src/core/log_config.json`. In `src/core/logging.py`, leave out `ColorMessageFilter`, which only uvicorn's records need. Then copy:

```bash
cp "<SKILL_DIR>/assets/worker.py" src/worker.py
cp "<SKILL_DIR>/assets/liveness.py" src/core/liveness.py
cp "<SKILL_DIR>/assets/health.py" src/core/health.py
```

Add these fields to `Settings`, and import `PositiveFloat` and `SecretStr` from `pydantic`:

```python
    live_monitor_id: str | None = None  # the co-status monitor; None: no check-in
    live_interval_s: PositiveFloat = 60.0
    stale_after_s: PositiveFloat = 300.0  # longer than any one turn takes
    status_url: str = "http://status:9000"
    status_checkin_key: SecretStr | None = None  # the unit's LoadCredential=
```

**The entry point** is `python -m src.worker`. It checks its settings first, and exits 2 on a bad one, naming the setting and never its value. SIGTERM ends the loop after the turn in progress.

**`work_once()` is the project's to replace.** One turn takes one piece of work, or waits a few seconds for some. The liveness check-in stops when turns stop, so a turn has to end even when there is nothing to do.

**A listener has no turns.** Start it in `run()`, before `ready` is logged, on the same `host` as `/health`, and close it after the loop. The deploy takes `ready` as proof that it listens. Its `work_once()` has to prove the listener works, by connecting to it and getting an answer, not only that a timer fired.

With `DB_BACKED=yes`, `run()` calls `assert_database_safety()` first. The worker takes sessions from `get_session_factory()`, so `src/api/deps.py` isn't needed.

## Phase 6: the tests

```bash
cp "<SKILL_DIR>/assets/test-worker.py" tests/test_worker.py
cp "<SKILL_DIR>/assets/test-liveness.py" tests/core/test_liveness.py
```

- No `tests/api/`, no `tests/test_health.py`, and with `DB_BACKED=no` no `tests/conftest.py`.
- With `DB_BACKED=yes`, the conftest loses its `client` and `anyio_backend` fixtures, and the `httpx` and `src.api.deps` imports.
- `tests/core/test_logging.py` loses `LOG_CONFIG_PATH`, `ColorMessageFilter` and the four tests that use uvicorn's records or config. `ruff check` names the imports they leave unused:
  - `test_uvicorn_log_config_is_valid_and_shares_formatter`
  - `test_shared_formatter_renders_uvicorn_access_record`
  - `test_color_message_filter_strips_extra_at_the_record_source`
  - `test_log_config_handler_decides_from_its_own_stream`

## Phase 7b: the unit and the deploy

One long-running unit, `<PROJECT_NAME>-worker`, with `IMPORT_MODULES=(src.worker)`. Its `EXEC_START` is `python -m src.worker`, then `--host 127.0.0.1 --port <API_PORT>` when it has a port. Keep `service.tmpl`'s `ExecStart=` form. Then edit these lines of the rendered unit's service section:

```ini
Type=exec
# Exit 2 is an invalid setting, and no retry fixes one.
RestartPreventExitStatus=2
# SIGTERM to the worker alone. The default sends it to its children too, and
# kills the work it is finishing.
KillMode=mixed
# Longer than the longest turn. After it, SIGKILL.
TimeoutStopSec=60
# The check-in key. The fallback starts a worker without one: it logs an ERROR,
# and the monitor's silence pages.
LoadCredential=status_checkin_key:/etc/<PROJECT_NAME>/credentials/status_checkin_key
SetCredential=status_checkin_key:\n
```

Set `TimeoutStopSec=` on purpose. A deploy waits that long for the old process, and work cut off by SIGKILL has to be safe to repeat. Once the operator has made the monitor, add `Environment=LIVE_MONITOR_ID=<its id>` to the unit. **Never put it in the env file,** which a dev shell loads too: a dev worker would check in as live, and hide that live is dead.

**Whatever Phase 7b adds to "the API unit", this unit gets.** With `DB_BACKED=yes` that is the `database_url` credential, the `_ALLOW_PRODUCTION_DB` opt-in and, for a local Postgres, `postgresql.service` in `After=`.

**`verify`:** with a port, `verify_http_health http://127.0.0.1:<API_PORT>/health "$2"`. With none, [the `ready` record](../../deploying-releases/references/hook-contract.md#a-workers-ready-record).

## Phases 7d and 12

No allowlist entry for `ColorMessageFilter`. If coverage reads under 80, the `--no-cov` subset has `tests/test_worker.py` in place of `tests/test_health.py`.
