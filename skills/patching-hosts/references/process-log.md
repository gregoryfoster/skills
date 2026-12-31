# Process Log — patching-hosts

What each run of the [`patching-hosts`](../SKILL.md) skill taught it, one entry per run. An entry records:
- the environment the probe detected, or that none matched;
- what the readings and the probe showed;
- what the profile got wrong or lacked;
- the decisions made, and why;
- what surprised the run.

Runs are appended in date order. A pattern that recurs is promoted, and listed under "Rules promoted into the skill" with the runs it came from. **It goes to one of two places.** A pattern that recurs on the same environment goes into that environment's profile (`environments/<id>.md`). A pattern that recurs across environments, or that every run needs, goes into the core: `SKILL.md` or the reference that owns the step.

**A profile fact goes stale.** Each one carries the date and host it was measured on. A run that contradicts one records the contradiction here, rather than trusting the profile.

**This file is the root of the index.** Each run is its own entry file under `process-log/<year>/`, named `<date>-<host>.md`. Each year's rows live in that year's own index, `process-log/<year>/index.md`. Journaling a run means two things: write the entry file, and add one row to that year's index. See "Adding an entry" at the foot of this file.

## Years

- **2026** — [run index](process-log/2026/index.md)

---

## Rules promoted into the skill

Which runs each rule came from, wherever it now lives. The 2026 entries are the step 0 round of [#313](https://github.com/gregoryfoster/skills/issues/313): ten exe.dev hosts were patched by hand, before the scripts existed, and their rules were written into the skill as it was built.

- **An absent setting is not a reading:** a default reported as a state is a finding, and the honest output is `unknown` ([readings.md](readings.md)). From 2026-09-21 broker and 2026-09-22 archiver.
- **The needrestart drop-in goes in before the apply, with `NEEDRESTART_MODE=l` kept too.** It's proven with `needrestart -m u -b -r l`, and never without `-r l` ([run.md](run.md) §1). From 2026-09-26 broker, 2026-09-26 archiver, and 2026-09-29 address-validator, which read it in the source.
- **The reboot is decided from needrestart's list taken after the whole run, and `reboot-required`; on exe.dev, never from a kernel** ([reboot-and-record.md](reboot-and-record.md) §4). From 2026-09-26 broker, 2026-09-26 archiver and 2026-09-27 power-map, and since on 2026-11-24 co-processor, where PID 1 had re-executed and mapped nothing, and 2026-12-27 co-index, where it mapped nothing after glibc was replaced.
- **A data store restarts when its processes map a patched library,** even when its own package isn't in the set ([impact.md](impact.md), the "which processes map a library in the set" row, and the profile). From 2026-09-29 watcher, every Postgres host since, and 2026-12-01 broker, whose Valkey mapped `libssl3t64` from `-updates`.
- **The apply's verdict comes from the exit code, `All upgrades installed` and `dpkg --audit`,** never from counting `Failed` lines ([run.md](run.md) §3, `apply.sh`). From 2026-09-28 host 6 and 2026-09-28 replicator.
- **The security count comes from the dry run's own selection,** not from `apt list --upgradable | grep -security` (`probe.sh --dry-run-into`). From 2026-09-26 usa-wa.
- **A data store's packages and a container runtime's major bump are held, and applied as their own steps** (the knob's hold groups, `apply.sh`). From 2026-09-26 usa-wa, 2026-09-27 power-map and 2026-09-28 host 6.
- **Which packages restart themselves, whatever needrestart says,** is a per-package table in the profile. From 2026-09-28 host 6, 2026-09-28 replicator, 2026-09-29 address-validator and 2026-09-29 wslcb-licensing-tracker.
- **The reboot is in-guest, and run as a detached root script;** its timer has `AccuracySec=1s` (`reboot-chain.sh`, [reboot-and-record.md](reboot-and-record.md) §5). From 2026-09-26 broker and 2026-09-29 wslcb-licensing-tracker.
- **Read where the journal actually is, not its `Storage=` setting.** Shutdown evidence on a volatile journal is a copy taken last in the chain ([readings.md](readings.md), the profile). From 2026-09-27 power-map, 2026-09-29 address-validator and 2026-09-29 wslcb-licensing-tracker.
- **Every in-host automatic restarter is stopped for a data-store restart, and proven running again** (the knob's `restarter`). From 2026-09-29 wslcb-licensing-tracker.
- **Nothing in flight, read right before each stop and inside the reboot chain** (the knob's `inflight`). From 2026-09-28 host 6 and 2026-09-29 watcher. **Since read before the recovery point too** (#900), from 2026-12-27 co-index.
- **A launched chain can abort at its own gate, on work that began inside its delay:** read its outcome once it has fired, and weigh a shorter `--delay` where the knob has an `inflight` line ([reboot-and-record.md](reboot-and-record.md) §5). From 2026-11-13 co-status and 2026-12-27 co-index.
- **The recovery point:**
  - it prefers the host's own backup regime (2026-09-29 watcher);
  - each dump is attested off the node;
  - a pipe into a file must not mask the dump's own failure (2026-09-28 notifier);
  - it has a stated retention (2026-09-29 address-validator) (`recovery-point.sh`, [recovery-point.md](recovery-point.md));
  - it says whether a window is open, and never refuses for one (#918, 2026-12-28 notifier).
- **A connection pooled before a Postgres restart can serve a 503 after Postgres is ready,** where the engine has no `pool_pre_ping` ([run.md](run.md) §3). From 2026-09-29 address-validator, 2026-12-16 address-validator, 2026-12-23 wslcb-licensing-tracker and 2026-12-28 notifier. 2026-12-31 co-status, whose engine has it, had none.
- **A `pin` origin moved by hand goes after the last held step and before the reboot,** and no gate, `starts` or `steps` line covers it (#952, [run.md](run.md#before-each-step-the-gate)). From 2026-11-13 co-status and 2026-12-31 co-status for its place, and 2026-10-23 co-status, a bulletin's run with no bulk, for the missing gate and record.
- **What's left pending is reported by class,** Ubuntu Pro/ESM included, and the apply's auto-removals apart from its upgrades ([policy.md](policy.md), `apply.sh`). From 2026-09-29 address-validator and 2026-09-29 wslcb-licensing-tracker.
- **`dormant` needs 30 days of evidence, from a named source** ([policy.md](policy.md)), and a prune covers groups and memberships ([pruning.md](pruning.md)). From 2026-09-28 notifier, 2026-09-28 host 6 and 2026-09-29 watcher.
- **The session's OOM score is read directly, up the chain to PID 1,** never from a test that can skip (the profile). From 2026-09-28 notifier, 2026-09-28 replicator, 2026-09-29 watcher and 2026-09-29 address-validator.
- **A creation-time setup script is re-delivered at every boot,** so the remedy is to revoke its key (the profile). From 2026-09-28 replicator and 2026-09-29 watcher.
- **Before a reboot, list anything staged under `/tmp`, and read a daemon's live arguments from `/proc/<pid>/cmdline`** (the profile, [impact.md](impact.md)). From 2026-09-29 wslcb-licensing-tracker.
- **Set a one-off window when the approval arrives, not ahead of it,** with a dated `window` line or a `--config` copy of the knob ([run.md](run.md), the gate). From 2026-10-15 usa-wa, 2026-10-26 usa-wa, 2026-10-26 host 6, 2026-10-30 host 11, 2026-11-01 watcher, 2026-11-03 co-processor, 2026-11-06 address-validator, 2026-11-10 co-processor, 2026-11-11 broker, 2026-11-13 address-validator, 2026-11-17 co-processor, 2026-11-26 broker, 2026-12-28 host 6 and 2026-12-28 notifier, and 2026-10-28 broker for the callers' latency.
- **A missed `scheduled` window is a `cadence:overdue` finding,** dated from a run directory's bulk line or reboot chain, or the marker a run with no bulk record writes, never from the records (`probe.sh`, [readings.md](readings.md#what-updates-this-host)). It makes the miss visible wherever the probe runs; starting the run stays a person's. From 2026-11-03 co-processor and 2026-11-07 wslcb-licensing-tracker; it then found 2026-11-11 broker, 2026-11-13 co-status, 2026-11-14 replicator and 2026-11-16 watcher.
- **`cadence:overdue` counts periods, not windows:** a run the day after its weekday window moves the next counted window a week on, so a host that keeps running a day late reads on time ([readings.md](readings.md#how-the-cadence-is-counted)). From 2026-11-13 address-validator and 2026-11-20 address-validator. **Since reported** (#708): when the last two bulks both started outside every weekday and `#N` window, that's `cadence:off-window`.
- **The platform kernel can change at any reboot,** in-guest ones included (the profile). From 2026-10-20 host 6, 2026-10-21 co-status, 2026-10-26 notifier and 2026-10-26 co-processor, and since on 2026-11-10 co-processor, 2026-11-13 co-status, the three 2026-11-14 runs and 2026-11-16 watcher.
- **Tailscale's auto-update goes off on the node as well as for the tailnet** (the profile's [Tailscale page](environments/exe-dev-tailscale.md)). From 2026-10-06 replicator, 2026-10-21 co-status and 2026-10-26 co-processor, and again on 2026-11-14 power-map and 2026-11-14 archiver, where a control-plane push upgraded the node.
- **Three times the dry run is typical for the bulk, not a ceiling:** the default budget is 90 s and 7 s a package where that's longer (#906), and a host may set its own `bulk-factor` ([run.md](run.md#before-each-step-the-gate), [knob.md](knob.md), #556). From 2026-10-30 host 11 (4.0×), 2026-11-10 co-processor (5.3×), 2026-11-13 co-status (3.1×), 2026-11-14 replicator (3.5×) and 2026-11-16 watcher (4.2×, after 3.0× on its last run), and since 2026-11-26 broker (3.2×), 2026-12-01 broker (3.1×) and 2026-12-28 host 6 (4.09×, whose seconds per package held steadier than its ratio). 2026-11-03 co-index ran 0.96×, the only bulk under its dry run, 3.64× on its next run and 2.30× on 2026-12-22; 2026-12-19 host 15 ran 1.08×, and 1.26× on its staging twin.
- **A dry run counts only against fresh lists, in every lane**: fetched in that run, or by the host within a day (`probe.sh --refresh-into DIR --dry-run-into DIR`, `apply.sh`'s gate, [run.md](run.md), #493, #629). From 2026-10-21 co-status, 2026-10-28 broker, 2026-11-13 address-validator and 2026-11-14 replicator, and 2026-12-01 broker, where a refresh counted 42 security against a five-day-old reading's 10.
- **A one-origin bulk whose every package is held says it takes nothing,** and names the held steps that will (`probe.sh`'s summary, `apply.sh`'s JSON, #607). From 2026-10-23 co-index, 2026-10-26 usa-wa and 2026-10-28 broker.
- **The after reading is the last `--refresh-into` probe, whatever the run did:** a release published mid-run shows only there ([reboot-and-record.md](reboot-and-record.md) §7). From 2026-10-20 host 6, 2026-11-03 co-index and 2026-11-11 broker, and 2026-11-26 broker, read 15.6 h after the reboot, where a late reading counted what was published since as pending.

---
## Adding an entry

**First: is this skill vendored here?** Where the host repo consumes it as a git submodule, the entry does **not** go in the vendored copy. Draft it in the host repo, and file it upstream as an issue against this repo, with the owner's approval, as for any issue in another repo; this repo adds the entry. Writing it in place leaves the host reporting a modified submodule. This is the same rule as `orchestrating-issue-backlog`'s log.

**Second: is the host's repo private?** This log is public. Where it is, the entry names no identifier of the host's own:
- not its repo, issues, units, paths, databases or routes;
- nothing that would let a reader find it.

Call it "host N" and describe the mechanism instead ("the app fails every job in flight at boot"). Check before drafting: a landed entry stays in git history.

**Third: is anything still pending?** **An entry that lists pending security updates lands only after they're applied.** It records counts and package families ("PostgreSQL 16", "a major `docker.io` bump"), never versions, and so does an environment note under `environments/` (#610). A published version that's still pending tells a reader what the host is exposed to. This is the same rule as a run's own record ([reboot-and-record.md](reboot-and-record.md) §7).

1. Write `process-log/<year>/<date>-<host>.md`, opening with a `## Session <date> — <host>` heading. Date it by when the run closed, in UTC: the day its record was final, as its issue closed. watcher's run was on 2026-09-28 UTC, and its entry is 2026-09-29. Date a reading taken without a run by the day it was taken. Create the directory for a new year.
2. Add one row to `process-log/<year>/index.md`. Link the date cell to the entry as a bare filename, since the index sits beside its entries. For a new year, create its index from the previous year's, and add it to the Years list above.
3. Add a bulk timed against a dry run to `LOGGED` in `tests/structural/test_patching_hosts_bulk_budget.py`: its packages, its seconds and the dry run's. The default budget is tested against each one (#906), so a bulk past it fails there, and says the figures need another look.

**Keep the row to a headline of about 400 bytes,** and put the detail in the entry. A year's index is bound by the 10,000-token per-doc budget, and every run that year appends to it.
