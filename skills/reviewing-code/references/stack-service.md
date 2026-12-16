# Stack: a service with systemd units

Loaded when `gather-context.sh`'s Stack section lists `tracks systemd-units`:
git tracks a `*.service` or `*.timer` file anywhere in the repo. It keys on
the units, not on the framework, because a worker with no web framework runs
units too.
These lines add to SKILL.md's, phase by phase. A dimension here that shares a
name with one in SKILL.md's Phase 2 replaces it; the rest add to the list.

## Phase 2: dimensions

- **Deploy artifacts** — when a tracked unit or `deploy/` changes: unit ordering (`After=`/`Before=`), `OnFailure=` wiring intact, bounded restarts (`StartLimit*`) preserved, `EnvironmentFile` precedence unchanged. Where the units run from turns on `.skills/deploy_command`:
  - With `knob deploy_command` in the Stack section, production runs releases that only the deploy command installs: no unit runs the development checkout, and no change asks for a hand migration or a `systemctl restart`, which would act outside the deploy's order and its rollback.
  - Without it, the checkout is the deployment: the units run it, and a change that needs a migration or a restart says so.
- **Journald priority** — flag a service whose WARNINGs land at journald priority 6 — no `<N>` prefix when its handler's stream is the journal (`JOURNAL_STREAM`), so `journalctl -p warning` finds nothing (skills#500)
