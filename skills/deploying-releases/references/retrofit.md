# Retrofit mode: moving a repo's units off its checkout

For a repo whose units still run `/home/<user>/<repo>`, with a `BUILD_ID` git stamp, a main-checkout guard, or an `ExecStartPre=` that syncs. Seven cohort repos were in this state when #372 was planned (replicator, usa-wa, watcher, notifier, wslcb-licensing-tracker, power-map, address-validator); replicator goes first (replicator#151).

The work is mostly inventory and cutover, which a bootstrap never does. It lands in the repo's own tree under its own issue. Its decisions go in a design note from [assets/design-note.md.tmpl](../assets/design-note.md.tmpl), and the cutover runs in the host's own session with the operator.

## 1. Inventory

Record each in the design note; every one changes what the hooks or the units say.

- **Units and timers:** every `deploy/` unit, and what's installed in `/etc/systemd/system` that the repo doesn't have. Handler templates (`<repo>-failure-notify@.service`) carry their own `WorkingDirectory=` and are units like any other. The core handles services and timers named `<repo>` or `<repo>-*` (and `<repo>@*.service`), and skips every other file: a cutover would leave those running the checkout ([#841](https://github.com/gregoryfoster/skills/issues/841)). `--build-only` names each one. Settle each in the design note: one that runs the checkout takes the prefix (disable a renamed timer's old name at the cutover, change each `OnFailure=` that names a renamed handler, and a renamed long-running unit forces [two steps](#when-the-cutover-takes-two-steps)); one that doesn't, such as a docker sidecar, keeps its name, is installed by hand, and goes in `HOST_CONFIGS` so every deploy compares it.
- **Environment:** every `EnvironmentFile=`, and which secrets each unit actually reads. A repo `.env` drops out entirely, since units read `/etc/<repo>/` only. `/etc/<repo>/.env` may hold secrets: don't assume a settings-only file.
- **Written paths:** every path a unit writes under its `WorkingDirectory`. A release is read-only, so each moves to `StateDirectory=`, `/var/lib/<repo>` or `/run/<repo>`.
- **`ExecStartPre=` lines,** each classed as *deploy-time integrity* (moves into the build or `post_build_check`) or *runtime health* (stays, running from the release). A wheelhouse sync is neither: it is retired with the move to the co-pypi index ([#632](https://github.com/gregoryfoster/skills/issues/632)).
- **`uv` sources by kind** (registry, git, path, find-links), and how each resolves inside a `git archive`: a path source outside the repo doesn't, and a `.wheelhouse` lock is refused.
- **A co-pypi wrapper of the repo's own** (`scripts/co-pypi.sh`, `co_pypi_token.py`): replaced by `install.sh --co-pypi --replace`, the one copy every repo runs. A key that isn't at `/etc/<[project].name>/co-pypi-reader.json` is declared once, in `pyproject.toml`: `key = "/etc/<dir>/co-pypi-reader.json"` under `[tool.co-pypi]` ([#835](https://github.com/gregoryfoster/skills/issues/835)). `CO_PYPI_KEY` outranks it for one run, in place of the repo's own variable; its own tests go, as `tests/test_co_pypi.py` and this repo's suite cover the pair. The mint's own google-auth loader runs wherever google-auth is installed ([#788](https://github.com/gregoryfoster/skills/issues/788)). A repo whose dependencies bring it (a `google-cloud-*` client) runs it in its plain suite ([#806](https://github.com/gregoryfoster/skills/issues/806)). Elsewhere it skips by name: run `uv run --group co-pypi pytest tests/test_co_pypi.py` once before retiring a test that ran it. A wheel fetch of its own (a `wheels` subcommand on its wrapper, or its own `co_pypi_wheels.py`) gives way to `scripts/co_pypi_wheels.py` ([#652](https://github.com/gregoryfoster/skills/issues/652)). Delete the repo's own `tests/test_co_pypi_wheels.py` first, because the install never overwrites a test. A closure diff of its own gives way to `scripts/co_pypi_closure_diff.py` ([#454](https://github.com/gregoryfoster/skills/issues/454)) once a pin move has run both and their file counts and verdicts agree; a test that reads its own tree's counts stays the repo's.
- **Hand-run production steps** in AGENTS.md or CLAUDE.md, such as `alembic upgrade head` from the checkout.
- **Checkout guards in `src/`.** Removing the `ExecStartPre=` guard is not enough: grep `src/` for an in-process check of the branch, the checkout path or `.git`, which refuses every write when the code runs from a release (replicator).

## 2. Contract fallout

- **The build field** in the health endpoint changes source (`REVISION`, not git) and may change format. A repo with a changelog trigger or a vendored client owes a CHANGELOG entry and a regenerated client.
- **`Settings`** must read only the env files it can open. systemd exports a root-only `EnvironmentFile=` before switching user, and pydantic-settings raises on an `env_file` it can't read (observo#695).

## 3. Safety gaps the move exposes

- Alembic not asserting the database it is about to migrate is the configured one (CannObserv/status#15).
- No schema check, where `/ready` can't be added unauthenticated.
- The old main-checkout guard, which is **deleted, not ported**.
- **No start limit** on a long-running unit: `StartLimitIntervalSec=300` and `StartLimitBurst=10` in `[Unit]` (systemd ignores them in `[Service]`), or a crash loop restarts forever ([#644](https://github.com/gregoryfoster/skills/issues/644)).
- **`python` started through the link** (`/srv/<repo>/live/.venv/bin/python -m …`). Python takes `sys.prefix` from that path, so a process still draining after the switch imports the next release's packages. Start it as `assets/units/` do, `/bin/sh -c 'exec "$$(pwd -P)/.venv/bin/$$0" "$$@"' python -m …` with a `SyslogIdentifier=`, or through a venv entry point, whose shebang names the release ([#649](https://github.com/gregoryfoster/skills/issues/649)).
- **The oldest deployable commit.** A commit from before the move has no release shape and can never be a rollback target. Name it in the design note (observo's rollback drill went forward, back, forward on its first two releases).

## 4. The design note

From [assets/design-note.md.tmpl](../assets/design-note.md.tmpl), at `docs/plans/<date>-releases.md` in the repo. Its D-table answers broker#22's Q1–14. The core settles most of them, so a row says "as the core" unless the repo differs, and the note cites the pilot whose answer it adopts.

## 5. The cutover runbook

In the host's own session, with the operator. Each step is checked before the next. Before it, in the repo:

- **The units pass the skill's tests:** copy `assets/tests/test_deploy_contract.py` and `test_deploy_units.py` into `tests/deploy/`. They read the hooks file, so most repos need no edit; one whose `UNITS_DIR` holds more than units and host configs excludes the rest there. A dev unit loads [none of live's files](fresh.md#a-dev-unit).
- **The hooks run under the harness** ([hook-harness.md](hook-harness.md)): each `verify` and `migrate`, and each handler unit, passing and failing as the host will.
- **The migration unit reaches a database from its own sandbox,** on the host, before step 3 ([how](#the-migration-unit-in-its-own-sandbox)). Nothing above runs a unit.

1. **The operator's one-time steps** from the repo's `DEPLOYMENT.md`: the root, `/etc/<repo>/` and the credentials, and the service user when it is a dedicated one. A retrofit starts on `exedev` (D2), with the dedicated user as a named follow-up issue.
2. **Credential paths first.** Anything a unit reads from the old tree (a key under `~/<repo>`, a profile pointing at a checkout file) is *copied* to its new path before the deploy, or the first verify fails and switches back (observo#699). The old copy stays until the cleanup: the way back starts the old units.
3. **Deploy, in one run:** `scripts/deploy.sh` builds the release, migrates, switches `live`, installs the units, then restarts and verifies each. If the build fails there, it removes `live`, puts the old units back and proves them: exit 1, the service running from the checkout. It is the form only when every long-running unit in the release is already enabled on the host under the same name (`systemctl is-enabled <unit>`). Otherwise, [two steps](#when-the-cutover-takes-two-steps).
4. **Enable what is new:** the deploy names each new or renamed timer and doesn't enable it. Disable a renamed timer's old name first, or both run. `scripts/deploy.sh --verify <sha12>` then proves them, restarting every service of the target. If that fails, nothing is put back (exit 4): disable the new timer, and `--verify` again.
5. **Prove branch-switch invariance:** switch the checkout to another branch, restart a unit, and check its build id is unchanged.
6. **Drill a rollback:** deploy the previous build (`scripts/deploy.sh <sha12>`), then the current one again.

**What the way back needs.** It restores the unit files, not the checkout or the database:

- The old units start from the checkout as it is then. Keep what they use there (a guard script an `ExecStartPre=` calls, the venv, a key at its old path) until the cleanup.
- Don't install the release's units by hand first. The core then replaces nothing, so it has no old copy to put back: exit 4, service down.
- A migration stays applied, so it is expand-only.

### The migration unit in its own sandbox

The migration is the first unit a deploy starts, so a sandbox that breaks it stops the cutover ([#950](https://github.com/gregoryfoster/skills/issues/950)). Run it first against a test database, as a copy that `/run` forgets at the next boot. It needs the one-time steps and a build (`scripts/deploy.sh --build-only`), and touches no running unit. First write its two files, or it fails to start for want of them: `/etc/<repo>/test.env`, the settings file with nothing of production's database in it, and `/etc/<repo>/credentials/test_database_url`, the test database's DSN (`root`, `0600`).

```bash
P=<repo>; SHA=<sha12>; UNITS_DIR=deploy  # as in scripts/deploy_hooks.sh
U=/run/systemd/system/$P-migrate-try@.service
sudo install -m 644 "/srv/$P/releases/$SHA/$UNITS_DIR/$P-migrate@.service" "$U"
sudo install -d "$U.d"
# Each empty line clears the unit's own: without it, production's is loaded too.
printf '%s\n' '[Service]' \
  EnvironmentFile= "EnvironmentFile=/etc/$P/test.env" \
  LoadCredential= "LoadCredential=database_url:/etc/$P/credentials/test_database_url" \
  "SyslogIdentifier=$P-migrate-try" | sudo tee "$U.d/test-database.conf"
sudo systemctl daemon-reload
systemctl cat "$P-migrate-try@$SHA.service" | grep -E '^(Environment|EnvironmentFile|LoadCredential)='
```

Go on only if what follows the last empty line of each names the test database's files and no other. (`systemctl show` prints a credential as `[unprintable]`.) A unit that finds its DSN another way needs that overridden too.

```bash
sudo systemctl start "$P-migrate-try@$SHA.service"; echo "exit $?"
sudo journalctl -t "$P-migrate-try" -n 30
sudo rm -r "$U" "$U.d" && sudo systemctl daemon-reload
sudo systemctl reset-failed "$P-migrate-try@*"  # or a failed run leaves the host degraded
```

- **`Permission denied` on `~/.postgresql`** is `ProtectHome=yes` with a `User=` whose home is under `/home`, as `exedev`'s is. Set `ProtectHome=tmpfs` and `TemporaryFileSystem=/home:ro /root:ro /run/user:ro`, as the templates do.
- **Take both lines.** On systemd 255 (Ubuntu 24.04), `ProtectHome=tmpfs` alone leaves that empty `/home` writable: a write under `~` lands in memory and is gone at the stop, with no error. With the second line it fails as read-only, so settle each [written path](#1-inventory) first. Don't use `ReadOnlyPaths=/home` instead: it brings the real `/home` back into view.
- **`status=226/NAMESPACE`** is a `ReadWritePaths=` under `/home`, which isn't there to open. Move the path out; until then, `BindPaths=` brings that one directory back.
- **An exit 0 proves asyncpg connects, not that libpq kept TLS.** Under `yes`, psycopg and `pg_dump` go on without it unless the DSN says `sslmode=require`.
- It stands for each unit with the same `User=` and sandbox. A `DynamicUser=` unit has no home under `/home`, so `yes` is safe there.

### When the cutover takes two steps

When a long-running unit is new or renamed. A plain run would exit 0 having proved nothing of it: the new unit isn't enabled, so it is neither started nor verified, and the old one still runs the checkout. `ENABLE_NEW` doesn't help, since it enables only after the verify.

1. Write the way back first, because **a failed `--verify` puts nothing back** (exit 4, [#837](https://github.com/gregoryfoster/skills/issues/837)). The core never touches the renamed unit's old file, so for that unit it is `sudo systemctl disable --now <new>`, then `enable --now <old>`. A unit that kept its name is replaced by the next step, so copy its installed file aside now; its way back is to reinstall that copy, `daemon-reload` and restart.
2. `scripts/deploy.sh --no-restart` switches `live` and installs the units, and restarts nothing.
3. Swap each unit: `sudo systemctl disable --now <old>`, then `sudo systemctl enable --now <new>`.
4. `scripts/deploy.sh --verify <sha12>` restarts and proves every unit of the target. From core version 4 a plain re-run does too, since step 2 left the target [unproved](hook-contract.md#a-target-not-yet-proved): don't deploy between steps 2 and 3, or it proves only what is enabled by then.

## 6. Cleanup

- Remove what the way back kept: the old copies of the credentials, and a renamed unit's old files.
- Keep `.skills/worktree_venv` at `none`, or set it, and rewrite its reason, since no unit runs the checkout any more. The checkout's `.venv` still runs the repo's tests, hooks and operator scripts. Without the file, every new worktree links it: code run there can import the primary checkout's, and a `uv sync` there repoints the primary's `.venv` ([#853](https://github.com/gregoryfoster/skills/issues/853)).
- Set `.skills/deploy_command` to `setsid -w scripts/deploy.sh`.
- Rewrite any installed-unit parity test to compare with the **live release**, never the working tree, or it goes red on every merge not yet deployed (CannObserv/archiver#330).
- Remove the hand-run production steps from AGENTS.md, CLAUDE.md and the README.
- Retire any agent memory or doc line that says the checkout runs the timers.
- File the follow-ups the design note names: the dedicated user, and any unit left on the checkout on purpose (broker#22 Q11: a dev service that runs the dev tree is named, so it can't become a loophole).
