---
name: patching-hosts
description: Patches a Linux host's OS packages safely and records the run. It compares the host's actual update state against the posture its knob declares (automatic security-only upgrades, or a scheduled run at the host's cadence), measures the pending set by class (security, -updates, third-party, Ubuntu Pro/ESM, outside apt, language dependencies), then runs a gated apply in held steps with a recovery point, needrestart held to list mode, a detached in-guest reboot chain, and post-boot verification. Also reports dormant components and provisioning leftovers. Also installs the host's daily report to the cohort's inventory service, and an hourly patch-due check to co-status. Use when the user says "patch the host", "OS updates", "security updates", "apply updates", "unattended-upgrades", "needrestart", "is this host patched", "daily report", or "patch due".
compatibility: Designed for Claude Code or a similar harness with a Bash tool, on a Debian or Ubuntu host with apt, unattended-upgrades and needrestart, reached as a user with sudo. The first environment profile is exe.dev's exeuntu image (Ubuntu 24.04); other hosts use the generic apt path.
metadata:
  author: gregoryfoster
  version: "0.1"
  triggers: patch the host, OS updates, security updates, apply updates, unattended-upgrades, needrestart, is this host patched, daily report, patch due
---

# Patching Hosts

Gets a host's OS packages patched without surprising anyone: no unapproved restart, no lost data, no guess passed off as a measurement. Built from ten exe.dev hosts patched by hand in [#313](https://github.com/gregoryfoster/skills/issues/313)'s step 0 round, 2026-09-21 to 09-29.

**Status: in development.** Everything but owner notices is here; they land in a later step of [the plan](https://github.com/gregoryfoster/skills/blob/main/docs/plans/2026-09-25-patching-hosts-skill.md).

**Activation triggers:** "patch the host", "OS updates", "security updates", "apply updates", "unattended-upgrades", "needrestart", "is this host patched", "daily report", "patch due".

## The Iron Law

<!-- skill:required id=iron-law -->
```
NO APPLY, RESTART OR REBOOT WITHOUT THE OWNER'S APPROVAL: IN THE HOST'S OWN SESSION, BY AN APPROVED PLAN THAT COVERS THE HOST, OR BY THE HOST'S OWN STANDING APPROVAL
NO APPLY ON A HOST WITH A DATA STORE UNTIL ITS RECOVERY POINT HAS LEFT THE NODE
NO CLAIM ABOUT THE HOST THAT WASN'T READ ON THE HOST
```

A maintainer script's restart is still a restart. Nothing said in a chat channel counts as approval. A plan approved off the host counts only as `--plan`, and the knob's standing line only as `--standing`, each holding every step to what it approves ([executor.md](references/executor.md)). An absent setting is `unknown`, never its default. A host with no data store still records its before-versions, the rollback path; it just has nothing to dump.

## Rationalization prevention

| Thought | Reality |
|---|---|
| "The needrestart drop-in is in, so nothing will restart" | It governs the hook only. `postgresql-16` restarts its cluster, and `containerd` itself, from their own maintainer scripts. Hold them, and approve each step. |
| "Postgres isn't in the set, so it doesn't need a restart" | Its backends map libc6, libssl and libxml2. Read `/proc/*/maps`. |
| "`/health` is 200, so the database step is done" | A fail-open cache hides the outage, and a stale pool hides behind a green health check. Prove a real request, a new row, a cache hit. |
| "The first start after boot succeeded" | By luck, unless `critical-chain` shows its data store. Read the ordering. |
| "The journal is persistent; the config says so" | `systemd-journal-flush` can be masked. Look for files under `/var/log/journal`. |
| "0 security pending: the host is patched" | Not `universe`. Read `pro security-status`. |
| "The test passed" | Did it run? A host test can skip and still read green. Read the value directly. |
| "The plan was approved, so a host that moved since is covered" | The owner approved what the plan listed. Pass `--plan`: the gate reads the host again, and a held step, reboot or origin the plan didn't list stops it. |

## Script path resolution

The skill's `scripts/` directory ships inside the skill, not at the project root. Resolve each script once, and substitute the printed path wherever `<name.sh>` appears below ([#63](https://github.com/gregoryfoster/skills/issues/63), [#301](https://github.com/gregoryfoster/skills/issues/301)):

<!-- skill:required id=skill-scripts -->
```bash
N=patching-hosts
for S in read-knob.sh probe.sh recovery-point.sh apply.sh reboot-chain.sh prune-plan.sh prune.sh report.sh install-report.sh patch-due.sh install-due.sh; do SD=
  for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
    [ -f "$d/$S" ] && { SD="$d"; break; }
  done
  [ -n "$SD" ] || echo "$S not found in scripts/, .claude/skills/$N/scripts/, or ~/.claude/skills/$N/scripts/" >&2
  echo "<$S>=${SD:?}/$S"
done
```

## The run

1. **Read the host:** `bash "<probe.sh>" --refresh-into <scratch>` prints its environment, update channels, the pending set by class, impact and dormant components as JSON. It changes no host state except Ubuntu Pro's own log and lock, and what a dry run does; its lists go to the scratch directory. It reads as root through `sudo -n` where that asks no password (`probe.privilege`), unless `--no-sudo`. `--dry-run-into <scratch>`, always beside `--refresh-into` (#629), adds the exact security count while unattended-upgrades takes `-security` alone (`security_only`), but downloads the set as root, and the host's dpkg hooks run (#928): they can start packagekitd, and run a pending package's debconf `config` script. What it leaves to you is in `not_read`: [readings.md](references/readings.md).
2. **Compare against the posture** the knob declares ([knob.md](references/knob.md), [policy.md](references/policy.md)). The probe's `findings` are every deviation no unexpired exception covers, and `excepted` holds the rest. An expired exception is a finding. `bash "<read-knob.sh>" --host <name>` prints the knob alone, and whether the host is report-only.
3. **Propose, in the record:** what goes in, which steps are held, which restarts, the window, and why. Include the callers' notice when the knob names callers.
4. **The needrestart drop-in**: installed if absent (approval 1), and proven on every run with `sudo needrestart -m u -b -r l`.
5. **The recovery point**, off the node, where the knob declares a `datastore`: `bash "<recovery-point.sh>" --approve --retain-until <date>` prefers the host's own backup regime for those its `backup` line names, dumps the rest as root, and prints each dump's sha256 for the owner's off-node copy. A host with none skips it (it refuses) and runs the bulk without `--run`, which records the before-versions in a run directory it makes and prints. Then **the apply** in held steps. `bash "<apply.sh>" --approve --step bulk [--run <dir>] --dry-run <scratch>` is approval 2, and `--step <group> --run <dir>` runs each held group under its own approval 3(a). Until every gate in [run.md](references/run.md) passes, it changes nothing beyond apt's lists and the run's own downloads, and says why; a step that fails prints the abort branch and the holds it left. The maintenance lane adds `--lane maintenance` to the bulk and its dry run, and a bulletin's window `--lane origin:<origin>` ([policy.md](references/policy.md#two-lanes); a release announced ahead, or an `exposure:<origin>` finding: [its procedure](references/policy.md#a-pre-announced-security-release)). **Run each step in the background**, and read its JSON when it ends: one cut off at a foreground call's limit leaves the run stuck.
6. **The reboot**, when needrestart's list or `reboot-required` calls for one: a detached in-guest chain, approval 3(b). `bash "<reboot-chain.sh>" --run <dir>` prints the chain for the owner to read; with `--approve` it writes and launches it. Once its fire time has passed, run the `tail` its NEXT prints, rather than wait for the session to drop; then verify, in the background too: `bash "<probe.sh>" --post-boot` waits for the services to come up.
7. **Record** what happened and what's left pending, by class, from a last `--refresh-into` probe (a run with nothing pending also writes [the marker](references/run.md#a-run-with-nothing-pending) that dates it), then journal the run in the [process log](references/process-log.md): what the profile got wrong or lacked, the decisions, and the surprises. **Where the skill is vendored, never write into the copy:** draft the entry, and file it upstream as an issue, with the owner's approval.

Steps 4–7 in full, with each trap: [run.md](references/run.md), then [reboot-and-record.md](references/reboot-and-record.md). The probe's `environment.profile` names the environment profile the host matches, and its image generation. That profile holds the environment's quirks: which packages restart themselves, `/tmp`, clean-shutdown evidence. The one so far: [environments/exe-dev-exeuntu.md](references/environments/exe-dev-exeuntu.md).

**A dormant component** is pruned apart from the run, one stage at a time: disable, then remove, then purge, each after the last one's soak, and a savepoint lets the purge skip the remove. `bash "<prune-plan.sh>" --component <name> --out <file>` reads what it would take, for a component the probe names or any other apt package as `apt:<package>`; `bash "<prune.sh>" --stage <stage> --plan <file>` prints the stage's commands, and with `--approve` runs exactly those. The calendar, what each purge script deletes, and the traps: [pruning.md](references/pruning.md).

**The daily report** (#486): a host whose knob has a `report` line sends the inventory service a reading once a day, with no session. `bash "<install-report.sh>" --host <name>` installs its units and leaves the timer off; `bash "<report.sh>" --print` shows what it sends. The owner's steps, what it sends and what costs a host its plan: [report.md](references/report.md).

**The patch-due check** (#625): a scheduled host whose knob has a `patch-due` line checks in to a co-status monitor hourly, with no session: `ok`, `due` while a window is open, and an alert once a window closes with something owed and no run. It reads the cadence alone, and a closed window once, in full, so a quiet week never alerts. `bash "<install-due.sh>" --host <name>` installs its units and leaves the timer off; `bash "<patch-due.sh>" --print` shows what it would send. The owner's steps and the kinds: [due.md](references/due.md).

## Hosts no profile matches

With `environment.profile.name` null, the run is the same, but nothing a profile measured holds. Read it from the host instead:

- **The kernel is the host's.** A `linux-image-*` in the set takes effect only at a reboot, and `/run/reboot-required` and needrestart's kernel status say so. An exe.dev guest has no kernel of its own to update.
- **Which packages restart their own services is unmeasured.** Hold each data store's packages as their own step, and read needrestart's list after each step, not a profile's table.
- **The update channels are as found:** the timers, `APT::Periodic::Enable` through `apt-config`, and unattended-upgrades' origins. A stock Ubuntu host has its timers on and takes `-security`, but sets neither `APT::Periodic::Enable` nor `Automatic-Reboot`, and has no needrestart drop-in: under `automatic`, the probe reports each.
- **Clean-shutdown evidence** is the previous boot's own record: `Journal stopped`, and PID 1's shutdown lines where they're present. Judge PID 1's by their presence, never by the new boot's `environment.pid1_log_target`: a reload can move PID 1 off the journal (#684). On a volatile journal, it's the copy the reboot chain took.

A second host on the same environment is the time to write its profile under `references/environments/`, with every fact's source and date, and to teach the probe its markers.

## What the skill never does on its own

It never unmasks a timer, edits apt or needrestart config beyond the approved drop-in, removes a package outside an approved prune plan, restarts through the platform (a hard reset), or files an issue in another repo without approval. Reaching a posture is provisioning's job: the base image, or an owner-approved remedy.

## Detail Docs

- [references/readings.md](references/readings.md) — what to measure before proposing, and the mistake each reading prevents
- [references/pending-set.md](references/pending-set.md) — the readings of what's pending, by class
- [references/impact.md](references/impact.md) — the readings of what a run touches: mapped libraries, services, data stores, restarters, live arguments
- [references/run.md](references/run.md) — approvals, the gate, held steps
- [references/recovery-point.md](references/recovery-point.md) — the recovery point: each dump's gates, the record, its retention
- [references/downloads-and-space.md](references/downloads-and-space.md) — where the bulk's packages come from, a mirror that lags, and the space gate
- [references/reboot-and-record.md](references/reboot-and-record.md) — the reboot decision, the reboot chain, post-boot checks, the record
- [references/datastores.md](references/datastores.md) — Redis, Valkey and Qdrant: reaching each, its recovery point, the chain's stop, a restore, the checks after a restart
- [references/policy.md](references/policy.md) — the two postures, the two lanes, pending classes, exceptions, dormant components, owners
- [references/pruning.md](references/pruning.md) — pruning a dormant component: the calendar, the plan, the stages, and what a purge deletes
- [references/knob.md](references/knob.md) — the `.skills/patching-hosts` grammar
- [references/report.md](references/report.md) — the daily report: setting it up, what it sends, its answers and units
- [references/due.md](references/due.md) — the hourly patch-due check: what it reads and sends, turning it on, its units
- [references/executor.md](references/executor.md) — a fleet executor's plan, and a host's standing approval: what each step checks, the envelope and the limits, what's recorded
- [references/rebuild.md](references/rebuild.md) — moving a host onto a new VM: the plan's section, the restore's objects, the cutover's order, the skill's timers
- [references/environments/exe-dev-exeuntu.md](references/environments/exe-dev-exeuntu.md) — the exe.dev exeuntu profile
- [references/process-log.md](references/process-log.md) — one entry per run, the rules promoted from them, and how to add an entry

**Self-budget:** held to a **6,000-token ratchet (estimate and exact)** by `tests/structural/test_skill_self_budget.py`; both readings must clear it. Each `references/` doc is held to the 10,000-token per-doc budget.
