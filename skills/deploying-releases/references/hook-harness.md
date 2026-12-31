# The hook harness: a consumer's hooks through its own core

The core is tested once, in this skill's repo. A consumer's own hooks are not: a `verify` that never returns 0, a `migrate` that fails, or a `build_extra` that leaves no artifact all wait for a real deploy to switch back. The harness runs them through the consumer's installed `scripts/deploy.sh`, on a throwaway world built from the consumer's own tree ([#640](https://github.com/gregoryfoster/skills/issues/640)).

## Installing it

`bash "<install.sh>" --harness` (resolved as SKILL.md shows), from the consumer's root:

- `tests/deploy/deploy_harness.py`: the harness. Installed, never edited: line 2 is its version, line 3 the sha256 of the file with that digest zeroed. `--harness --check` reports it as the core's `--check` does.
- `tests/deploy/test_deploy_hooks.py`: written once, the repo's after. It checks the harness's marker, then runs three starter cases: a deploy of `main` verifies, a service that dies on the new build switches back with exit 1, and a retrofit's first deploy that fails puts the checkout's units back ([#837](https://github.com/gregoryfoster/skills/issues/837)). A repo that already has the file adds the third by hand, from `assets/harness/test_deploy_hooks.py`.

Exclude the harness from the repo's ruff, as `install.sh` says on every run until `[tool.ruff]`'s `extend-exclude` lists `tests/deploy/deploy_harness.py`: a `--fix` or format pass would otherwise edit it, and its marker test would fail.

It is a copy, never imported from `skills-vendor/`: a repo's gate checks only its own code, and a submodule bump must not change what it passes. One mode per run: `--harness` with `--co-pypi` exits 2.

## What it builds

`Harness(repo, tmp_path)`:

1. Reads `PROJECT`, `SERVICE_DIR`, `UNITS_DIR`, `CI`, `CI_JOBS` and `UV_WRAPPER` by sourcing `scripts/deploy_hooks.sh`, as `test_deploy_units.py` does.
2. Commits the repo's working tree (tracked and untracked, nothing ignored, no submodule) to a temporary origin and clones it. `/srv/<PROJECT>` in each file under `UNITS_DIR` becomes the harness's root, so a unit's `WorkingDirectory=` is a target there. `UV_WRAPPER` becomes a pass-through.
3. Installs every unit as the tree has it, enables each one with `[Install]`, and starts each enabled long-running service: the host after the operator's one-time steps.
4. Stubs `uv`, `sudo`, `systemctl`, `journalctl`, `stat`, `curl`, `gh`, `getent`, `logger` and the release venv's `python` on `PATH`. Each records its call; root is a ledger of what root owns. `sudo -n -u <user>` runs as the caller.

The CI gate answers one green push run whose jobs are `CI_JOBS`, unless `ci_answers()` says otherwise. From version 2 ([#845](https://github.com/gregoryfoster/skills/issues/845)), each deploy is handed a stand-in `DEPLOY_GITHUB_TOKEN` and never the caller's own GitHub tokens, so `CI_AUTH=token` deploys in a CI job that has none. `deploy(DEPLOY_GITHUB_TOKEN="")` plays a shell without one. A repo needs version 2 only when it sets `CI_AUTH=token`; `install.sh --harness` takes the diff, and its tests stay as they are.

## What a consumer writes

A few lines per hook. Register the fake each verify helper needs in the `harness` fixture:

| The hook calls | Register |
|---|---|
| `verify_http_health <url> "$2"` | `h.health(url, "<p>-api.service")`, plus `field="build_id"` when `/health` reports that. It answers only while that unit is active |
| `verify_http_health <url> "$2" '<jq>'` | `h.health(url, unit, body={...})`, the body the endpoint really answers ([below](#a-health-body)) |
| `verify_next_tick "$1" "$2" "<message>"` | `h.journal("<p>-probe.service", "<message>")` |
| `verify_forced_run "$1" "$2" <file> <jq>` | `h.forced_run("<p>-backup.service", file)` |
| `verify_started_on`, or `return 2` | nothing |

Then, per case, a world and an outcome:

```python
def test_a_failing_migration_refuses(harness):
    assert harness.deploy().returncode == 0
    before = harness.target("live")
    harness.push()                                   # a new build on origin/main
    result = harness.deploy(FAKE_START_FAIL="acme-migrate@*")
    assert result.returncode == 1 and "migrate failed" in result.stderr
    assert harness.target("live") == before
```

`push({path: text})` commits files on `main` (`None` deletes one). `deploy(*args, **fake)` returns the run; each keyword also reaches the hooks' environment, such as a state file's path. `build(sha)`, `target(name)`, `installed(unit)`, `enabled()`, `calls()` and `reset_log()` read the world back. `uninstall(unit)` plays a unit the deploy adds.

### A health body

From version 3 ([#852](https://github.com/gregoryfoster/skills/issues/852)), `body` is the whole answer, and `h.BUILD` as a value, at any depth, is the build the unit serves. Give each endpoint what it really answers, so a hook that asks `/ready` for a build it doesn't name fails here too:

```python
health = {"status": "ok", "data": {"build": h.BUILD, "environment": "production"}}
h.health(f"{base}/health", unit, body=health)
h.health(f"{base}/ready", unit, body={"status": "ready", "db": True})
```

A URL takes one `body`: a second call for it is refused. `h.health_on(build, url, body)` answers otherwise on one build, and `None` refuses the connection. The build before it still answers, so the deploy switches back onto it with exit 1:

```python
assert h.deploy().returncode == 0                    # a build to switch back to
build = h.build(h.push())
h.health_on(build, f"{base}/ready", None)            # up, but not ready
assert h.deploy().returncode == 1
```

An install from version 1 or 2 changes no test: `field=` and every `FAKE_HEALTH_*` keyword work as before, and `FAKE_HEALTH_STALE_ON` misreports the build inside a body too. A repo that replaced or wrapped the harness's `curl` to get a body can drop that.

Each `FAKE_*` keyword plays one failure for one run:

| Keyword | Plays |
|---|---|
| `FAKE_SYNC_FAIL`, `FAKE_COMPILE_FAIL`, `FAKE_BROKEN_VENV` | a build that fails |
| `FAKE_CI_ERROR` | GitHub refusing, with that message |
| `FAKE_DIES_ON=<build>`, `FAKE_RESTART_FAIL=<units>` | a service dying, or a restart failing |
| `FAKE_START_FAIL=<globs>` | a `systemctl start` failing (a `migrate@` oneshot) |
| `FAKE_RUN_FAIL_ON`, `FAKE_TICK_FAIL_ON` | a forced run, or a tick, failing on a build |
| `FAKE_HEALTH_DOWN`, `FAKE_HEALTH_STALE_ON` | health unreachable, or misreporting a build |
| `FAKE_INACTIVE=<units>` | a stopped timer |

A command a hook runs that the harness doesn't stub is the host's own. `h.stub(name, script)` replaces it: `npm` for a `build_extra`, or `fake-python` for a `post_build_check` that reads the venv's output.

## Running it

Linux only, as the core is: GNU coreutils, util-linux `flock`, `jq`, `git` and bash 4. Elsewhere each case skips and names what didn't run. Set `GNUBIN_REQUIRED=1` in a Linux CI job, which makes the skip a failure. The core refuses root, so run as a user that isn't root.

## What it is not

- **The core's own test.** The 70 behaviour tests stay in this skill's repo (`tests/structural/test_deploying_releases_core.py`). The harness plays the same stubs against the consumer's units.
- **A host.** No unit runs, so no `User=` or sandbox is tried: a unit whose `ProtectHome=` hides what it needs passes here ([run it on the host](retrofit.md#the-migration-unit-in-its-own-sandbox)). A service "runs" the release its `WorkingDirectory=` resolves to, and the verify helpers read that back.
