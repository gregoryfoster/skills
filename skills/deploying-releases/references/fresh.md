# Fresh mode: a new repo on releases from its first commit

What `init-project-fastapi` delegates when `DEPLOY_TARGET=releases`, and what a new repo does by hand otherwise. Nothing here touches a host: the operator's one-time steps are in the `DEPLOYMENT.md` this writes, and run in the host's own session.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `PROJECT` | the repo's name | The unit prefix, the service user, `/srv/<PROJECT>`, `/etc/<PROJECT>` |
| `GITHUB_REPO` | `<org>/<PROJECT>` | For the CI gate; `CI=none` when the repo has no CI |
| The units | one API service | Each long-running unit: its name and `ExecStart` (the venv's entry point). Each oneshot: its name, module and interval |
| `DEV_TARGET` | none | A dev unit for each that should have one, named `<unit>-dev`, on `/srv/<PROJECT>/dev`, with its own env file and credentials (step 3); "none" means no dev unit at all |
| `DB` | none | Alembic: the `migrate` hook (as the deploy user, or through `<PROJECT>-migrate@.service` from `migrate@.tmpl` when it can't read the DSN, and [dev's own](#a-dev-units-migration) beside it under `DEV_TARGET`) and a single-head `post_build_check` |
| `DRIFT` | yes | The drift check: `install.sh --drift`, its tables and units ([drift.md](drift.md)). It ships before its monitor exists, with its timer off |
| `PRIVATE_INDEX` | no | co-pypi: `install.sh --co-pypi`, then `UV_WRAPPER=scripts/co-pypi.sh` ([#632](https://github.com/gregoryfoster/skills/issues/632)) |

## Steps

1. **Install the core and the hooks template:** `bash "<install.sh>"` (resolved as SKILL.md shows). Under `PRIVATE_INDEX=co-pypi`, also `bash "<install.sh>" --co-pypi`: the wrapper, its minter, the wheel fetcher and the closure diff, with a test for each tool ([pin-moves.md](pin-moves.md)). Under `DRIFT`, also `bash "<install.sh>" --drift`.
2. **Fill in `scripts/deploy_hooks.sh`.** `PROJECT`, `GITHUB_REPO`, `PYTHON` (the host's own: `/usr/bin/python3.12` on Ubuntu 24.04, `/usr/bin/python3.14` on 26.04, and `requires-python` must admit it), `CI_JOBS` (the job names `ci.yml` runs on a push to `main`), `CI_AUTH` (`token` on a cohort host, which shares GitHub's anonymous 60 requests an hour: [hook-contract.md](hook-contract.md#asking-github)), `IMPORT_MODULES` (the app's entry modules), `UV_WRAPPER` when the index is private. Delete each hook the repo doesn't need. Write `verify` for each unit:
   - an HTTP service: `verify_http_health http://127.0.0.1:<port>/health "$2"`, where `/health` reports `revision` read from `REVISION` (`dev` when absent);
   - a oneshot on a timer: `verify_next_tick "$1" "$2" "<its summary message>"`, or `verify_forced_run` when a forced run is safe;
   - a worker with no port: its [ready record](hook-contract.md#a-workers-ready-record), or the heartbeat another unit reports, or return 2 for the core's restart check;
   - `<PROJECT>-drift.service`: return 2. Its exit code is GitHub's state, not the build's.
3. **Render the units** from `assets/units/` into `deploy/`: `service.tmpl` for each long-running unit, `oneshot.tmpl` and `timer.tmpl` for each scheduled one, `migrate@.tmpl` under `DB` when the deploy user can't read the DSN (it runs `src.core.schema_state`), and `drift.service.tmpl` and `drift.timer.tmpl` under `DRIFT`. Substitute `<PROJECT>`, `<NAME>`, `<EXEC_START>` (relative to the venv's `bin/`, such as `uvicorn src.api.main:app --host 127.0.0.1 --port 8000`), `<MODULE>` and `<INTERVAL>`. A dev unit is the same file with `-dev` in its name and [these lines its own](#a-dev-unit). `ExecStart=` names no target: it execs the release the working directory resolved, since `python` started through the link would import the next release's packages while it drains ([#649](https://github.com/gregoryfoster/skills/issues/649)).
4. **Copy the tests:** `assets/tests/test_deploy_contract.py` and `test_deploy_units.py` into `tests/deploy/`. They read the hooks file, so they need no editing, and they must pass before the first commit. To run the hooks themselves through the core, `bash "<install.sh>" --harness` adds `tests/deploy/test_deploy_hooks.py`, which needs a fake per verify helper ([hook-harness.md](hook-harness.md)).
5. **Write `DEPLOYMENT.md`** from `assets/DEPLOYMENT.md.tmpl`, substituting `<PROJECT>`, and link it from the README.
6. **Under `DRIFT`, fill in its two tables** and ruff's `extend-exclude` in `pyproject.toml` ([drift.md](drift.md#install), steps 2 and 4). Leave `monitor` out until the operator has made one, and never name `<PROJECT>-drift.timer` in `ENABLE_NEW` before that: with no monitor, every run exits 1, and the host shows a failed unit each hour.
7. **Set `.skills/deploy_command`** to `setsid -w scripts/deploy.sh`: its own session, so a dropped shell doesn't stop a deploy halfway, and it still waits for the exit code ([deploy-command.md](../../shipping-work/references/deploy-command.md#the-knob)).
8. **The app side,** which `init-project-fastapi`'s references own:
   - `get_build_id()` reads `REVISION` from the release root and is `dev` without it, and `/health` reports it as `revision`, the field `verify_http_health` reads.
   - `Settings` opens no env file, so a root-only `EnvironmentFile=` (exported by systemd before the user switch) can't raise. A repo whose `Settings` does open one filters to the readable ones first (observo's `readable_env_files()`, observo#695). Secrets also come from `$CREDENTIALS_DIRECTORY`, the unit's `LoadCredential=`.
   - Under `DB`, `alembic/env.py` runs `assert_database_safety()` before an online migration, and `python -m src.core.schema_state` answers the `migrate` hook: exit 0 for current or ahead (skip), 3 for behind (upgrade), 2 for an error (refuse).

## A dev unit

It runs the same code as live, and shares nothing that live reads, writes or connects to ([#852](https://github.com/gregoryfoster/skills/issues/852)):

- `WorkingDirectory=/srv/<PROJECT>/dev`;
- `EnvironmentFile=/etc/<PROJECT>/dev.env`, naming the dev database;
- its own source for each `LoadCredential=`, such as `/etc/<PROJECT>/credentials/dev_database_url`;
- `RuntimeDirectory=<PROJECT>-dev`, and `/run/<PROJECT>-dev/build-id` in the `ExecStartPre=` that writes it, and its own `StateDirectory=` where live has one;
- no `OOMScoreAdjust=`, which is there to put live behind everything else;
- its own port in `ExecStart=`, and that port's URL in the hooks' `verify`: on live's, live would answer for it.

`test_deploy_units.py` fails a dev unit that loads any file a live unit loads, a `-` prefix or not. A `releases/%i` migration counts as live's unless its name ends in `-dev`. The test doesn't check the last three. To share one on purpose, say why on the line above it, in the dev unit:

```ini
# shared with live: feature flags only, no database or key
EnvironmentFile=/etc/<PROJECT>/flags.env
```

### A dev unit's migration

With `DB` too, dev migrates its own database, before live's turn ([#858](https://github.com/gregoryfoster/skills/issues/858)). Through a unit, that is a second render of `migrate@.tmpl`, saved as `<PROJECT>-migrate-dev@.service`, with these lines its own:

- `EnvironmentFile=/etc/<PROJECT>/dev.env`;
- `LoadCredential=database_url:/etc/<PROJECT>/credentials/dev_database_url`;
- `SyslogIdentifier=<PROJECT>-migrate-dev`;
- no production opt-in, where live's has one.

The template's `migrate` example picks the unit by the hook's `<target>`, and refuses the deploy when the release has none for it. A hook that migrates as the deploy user picks the database by `<target>` in the same way. If dev has no database of its own, return 0 for `dev` first.

## What it does not do

- Run a deploy. The first deploy, and enabling each unit, is the operator's, after `DEPLOYMENT.md`'s one-time steps.
- Write a sudoers file, a user or anything under `/srv` or `/etc`.
- Create the drift check's co-status monitor or key, or enable its timer: those are the operator's, in that order ([drift.md](drift.md#the-operators-prerequisites)).
