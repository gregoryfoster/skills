# Listening on the tailnet alone (`BIND=tailnet`)

For a service that other cohort hosts call. `loopback`, the default, is for one that only its own host reaches. With `tailnet`, the service and its dev server bind the host's Tailscale address and no other, so exe.dev's network, its HTTPS proxy and the internet can't reach either ([#958](https://github.com/gregoryfoster/skills/issues/958)). It works for `api`, and for a `worker` with a port. **Refuse it with `ADMIN_UI=htmx`,** whose identity header any tailnet host could then forge ([`admin-ui.md`](admin-ui.md)).

## The scripts (Phase 5)

```bash
mkdir -p scripts
cp "<SKILL_DIR>/assets/tailnet_bind.sh" "<SKILL_DIR>/assets/tailnet_exec.sh" scripts/
chmod +x scripts/tailnet_bind.sh scripts/tailnet_exec.sh
```

- **`tailnet_bind.sh`** prints the address. It waits up to 60 s for one, then fails. It never falls back to another address, and it refuses to choose between two in Tailscale's range, 100.64.0.0/10. So a host whose own network uses that range, as some carriers' and clouds' do, can't take `BIND=tailnet`.
- **`tailnet_exec.sh <program> … --host TAILNET_HOST …`** puts that address in the command and runs the venv's program. It refuses a command without `TAILNET_HOST`.

A step before the start could write the address to an env file instead. But a stale file could outlive a failed start, and the dev server has no unit.

## The unit (Phase 7b)

`EXEC_START` begins with the script, and `ExecStart=` runs it from `scripts/` in place of `.venv/bin/`:

```ini
ExecStart=/bin/sh -c 'exec "$$(pwd -P)/scripts/$$0" "$$@"' tailnet_exec.sh uvicorn src.api.main:app --host TAILNET_HOST --port <API_PORT> --log-config src/core/log_config.json
```

A worker's has `python -m src.worker --host TAILNET_HOST --port <API_PORT>` after `tailnet_exec.sh`. Two more edits, both in `[Unit]`:

- Add `tailscaled.service` to `After=`. It orders the start, and doesn't wait for an address.
- Set `StartLimitIntervalSec=900`. A start that finds no address takes 60 s, then `RestartSec=5`. Ten of those take 650 s, so the template's 300 s would never count ten, and the unit would retry forever.

**`verify`** asks the address the unit bound (`-worker.service` for a worker):

```bash
    <PROJECT_NAME>-api.service)
      local host
      host="$("$release/scripts/tailnet_bind.sh")"
      verify_http_health "http://$host:<API_PORT>/health" "$2"
      ;;
```

## The dev server (Phases 4 and 7)

`<DEV_SERVER>` in [`agents-md-template.md`](agents-md-template.md) is the same command on the dev port. Give `docs/COMMANDS.md` and the README that one too.

## The tests (Phase 6)

```bash
mkdir -p tests/deploy
cp "<SKILL_DIR>/assets/test-tailnet-bind.py" tests/deploy/test_tailnet_bind.py
```

It needs no tailnet, so CI runs it. With `DEPLOY_TARGET=none` there are no units: leave out `test_some_unit_listens`.

**`TAILNET_BIND_HOST` overrides the address,** for a test or a laptop with no tailnet. Set it for one command, never in a unit or an env file, where every start would bind it.
