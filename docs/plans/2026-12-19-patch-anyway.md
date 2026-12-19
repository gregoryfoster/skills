---
title: patching-hosts — runs that happen without the operator (#627, with #799)
date: 2026-12-19
status: approved
---

# patching-hosts — runs that happen without the operator (#627, with #799)

## Problem

Under `posture scheduled`, a run happens only when someone approves it inside a window. #627 asked for runs that happen anyway. Since then, three things have shipped: #673's fleet executor, #625's patch-due check and #486's daily report. The [2026-11-20 rescope](https://github.com/gregoryfoster/skills/issues/627#issuecomment-7042692013) left four things open:
- ask 4, the Dependabot batch;
- class 6, language dependencies;
- every host outside an executor's scope;
- a flexible window.

This plan measures that scope, then decides what applies each class, and when.

## What was measured (read-only, 2026-12-19)

Sources: each host repo's committed knob and its history, its issues, this repo's process log, CannObserv/provisioner#157, #304 and #311, and co-status's monitor issues. The columns cover 2026-11-20 to 12-18. "Overdue" counts `cadence:overdue` periods at the worst point, by the knob's rule: a window counts once it opens more than 6 days after the last run.

| Host | Data store | Executor | Runs | Windows passed, no run | Overdue | Who flagged the misses | patch-due |
|---|---|---|---|---|---|---|---|
| co-processor | — | **in**, 12-08 | 11-24, 12-01, 12-09, 12-15 | 0 (12-08 dropped, re-run 12-09) | 0 | — | own check; #625's pending (processor#199) |
| co-replicator | — | **in**, 12-08 | 12-09, 12-15; none 11-14 → 12-09 | daily windows, ~3 weeks | 3 (inferred) | none found | live (status#198) |
| address-validator | postgres | out: #316, blocked by #315 | 12-16 catch-up | 3 | 3 | a session, 12-16 | live 12-19 (status#211) |
| archiver | postgres | out | none | 4 | 4 | sessions (archiver#503), 3 of 4 | none |
| broker | valkey | out | 11-25, 12-01 (dated) | 4 | 2 | the coordinator's monitor, each (broker#140) | monitor disabled (status#199) |
| co-index | qdrant | out | none | 12 (Tue–Thu) | 4* | a session, 12-15 | monitor disabled (status#207) |
| notifier | postgres | out | none since 10-26 | 8 (Tue/Wed) | 7 | **nobody** | none |
| observo | postgres, redis | out: private knob (provisioner#259) | none since 10-26 | 4 | 7 | **nobody** | none |
| power-map | — | out: not onboarded | none since 11-18 | 4 | 4 | a session, 12-17 | none |
| co-provisioner | postgres, redis | out: by hand (provisioner#166) | none since 10-30 | 4 | 7 | **nobody** | none |
| co-status | postgres | out | none since 11-13 | 4 | 4 | the coordinator's check-ins (status#71), each | none |
| usa-wa | postgres | out | none since 10-26 | 8 (Tue/Wed) | 7† | **nobody** | none |
| watcher | postgres | out | none since 11-16 | 4 | 4 | the idle wake (watcher#394); the operator skipped 11-23 and 11-30 | none |
| wslcb-licensing-tracker | postgres | out | 11-20 (dated) | 4 | 3 | the coordinator's check-ins (wslcb#270) | none |

\* The probe read 7 periods, because index#31's run directory was deleted. † Weekly only from 11-29, when `cadence weekly` landed; monthly before that.

**What it says:**
- **2 of 14 hosts are in an executor's scope.** Both have no data store, and both have been patched every week since 12-08. The 12-08 cycle dropped both hosts on drift (provisioner#301), and the next day's re-run patched them.
- **12 are out.** 11 of them have a data store and wait on provisioner#315. power-map, the only one without, isn't onboarded yet.
- **10 of the 12 ran nothing after 11-20.** broker ran from two dated catch-ups, and address-validator once.
- **A flag isn't a run.** archiver, broker, co-status, watcher and wslcb were flagged at almost every miss, mostly by a coordinator's session, and still didn't run.
- **Four hosts are 7 periods overdue and nobody flagged them:** notifier, observo, usa-wa and co-provisioner.
- **Prompting has failed once already:** co-processor's hourly `due` on 11-10 asked, and the window was still missed. What worked was `automatic` (11-24, on time), and the executor with one approval a cycle (12-15).
- **No patch-due check alerted on any of these misses.** Two monitors are live, and broker's and co-index's are still disabled.

**Two facts about the issue's proposed limits** [traced]:
- `standing <lane> no-reboot` refuses the **bulk**, not only the reboot, whenever the run reboots or might (`apply.sh:1520-1529`).
  - `no-datastore` does the same on a host whose knob declares a data store (`apply.sh:1512-1519`).
  - **19 of the 20 runs logged since 11-01 rebooted** (the index's headlines). So an unattended lane under the issue's "no reboot" would refuse almost every week.
- `--standing` takes a backup unit's off-node object only as typed (`executor.md`). `offnode backup-log` is a plan directive.
  - So no standing approval can pass Iron Law 2 on a data-store host with nobody present.
  - That covers 11 of the 12 hosts out of scope.

## Approach

Don't build a second runner. **The executor is the one runner, and an approval is what's missing.** A cycle's plan needs the owner's passkey every Tuesday, and from 12-25 every Friday (provisioner#326), so the operator still has to be there. **A standing line is the only approval that needs nobody.** So this set makes `standing` reach the hosts it can't reach today: data-store hosts and runs that reboot (D2, D3). Meanwhile, patch-due pages for every host (D11). Ask 2's flexible window and ask 4's Dependabot batch need no new mechanism, only the knob's existing grammar and the repo's own merge path (D5–D8). `references/policy.md` gains the decision table the issue asked for: per class, who applies it and when.

**Per class**, if the recommendations are taken:

| Class | Applied by | When |
|---|---|---|
| 1 security, 2 `-updates`, 3 followed origins | the executor: a cycle's plan, or the host's `standing` line | the shared weekday windows (Tue, Fri). A host out of scope uses a session in its own windows |
| held steps (data stores, containers) | the executor's plan, or a session; never under `standing` | the window |
| the reboot | as the plan or session approves it. Under standing with `defer-reboot`: owed to the next plan or session (D2) | the window |
| 4 ESM, 5 outside apt | as today: reported, each with its owner | — |
| 6 language dependencies | the repo: Dependabot, then CI, then the repo's own merge, then the deploy core | the repo's merge path, beside the run (D6, D7) |

## Decisions (numbered; each has a recommendation)

**D1: who runs a host outside the executor's scope.**
- (a) An on-host runner: a timer that runs a host's `standing` lane, rendered with `_unit-lib.sh`.
- (b) No on-host runner. The executor runs standing lines too (its D5). Until a host is onboarded, patch-due pages for it (D11), and a session runs it.
- (c) An interim `posture automatic` on power-map, the one out-of-scope host without a data store.

**Recommend (b).**
- The owner decided on 12-03 that every VM moves onto the executor.
- 11 of the 12 hosts out of scope have a data store, which an on-host runner couldn't touch without D3 anyway.
- A runner on each host would repeat the executor's sequencing, and its measured failure modes too: drift drops (provisioner#301) and a poweroff that boots again (provisioner#189). It would do so on 12 hosts, with nothing off the host watching a run that hangs mid-reboot.
- power-map is the executor's natural next host (provisioner#157, 12-03), and onboarding it is cheaper than a posture change.
- co-provisioner (provisioner#166) and the droplet (provisioner#76) stay outside every executor. That's #166's own design, and D11 makes their misses seen.

If (a) is picked, #486's `For #627` note governs it:
- `_unit-lib.sh`'s render, compare and write-on-difference, with a reload only on a difference;
- fixed unit names, and no unit ever enabled;
- an install that pins `--host` and `--config`, with `--check`.

**D2: the reboot under a standing approval.**
- (a) As today: `no-reboot`, and `no-datastore` on a data-store host, refuse the bulk whenever the run may reboot, which was 19 of 20 runs.
- (b) **A new limit, `defer-reboot`:** the bulk runs, the reboot chain refuses, and the record names the reboot as owed. A reboot owed for more than one period reads as `cadence:overdue`, so patch-due pages. Without that, a standing bulk would satisfy the cadence and hide the reboot.
- (c) The standing line takes the reboot, the chain stopping each data store as a session's does.

**Recommend (b).**
- It is Ubuntu's own `automatic` default (no automatic reboot), which policy.md takes as the reference.
- Services keep their old mappings until the next approved reboot, and needrestart's list names them.
- (c) puts an unattended data-store restart in, which the issue ruled out.

**D3: off-node evidence under a standing approval.**
- (a) **A standing limit, `offnode-log`:** with it, `--standing` takes each backup unit's object from its run's own log, through the knob's `backup … object=` line (#785), as a plan's `offnode backup-log` does. Without it, the name stays typed.
- (b) Keep it typed: standing on a data-store host stays attended.

**Recommend (a).** It reuses the plan's path whole. It changes nothing for a plan or a session. Without it, no host with a data store can be patched with nobody present, whoever runs it.

**D4: the issue's "defer when the set touches a declared `service` package."** The knob declares units, not packages. The nearest reading, a declared service mapping a pending library (`impact.md`), is true nearly every week: every service maps libc6.
- (a) A `no-service` limit on that reading, which would refuse almost every run.
- (b) **Drop it.**

**Recommend (b).** needrestart stays in list mode, so a standing bulk restarts no service itself. Held groups already cover the data stores and containers, and `no-held` refuses any of them. What a maintainer script restarts outside a held group (ssh, cron) is already in the record.

**D5: ask 2, a flexible window.** The knob already expresses it. Window lines are alternatives, and `cadence` counts a window only once it opens more than 6 days after the last run. So weekday lines Monday to Friday mean "any weekday, from a week after the last run". patch-due alerts once the first counted window closes, and the next day's window is still open.
- (a) **No grammar change:** document the pattern in `knob.md` and `due.md`.
- (b) A range form, `window Mon-Fri 15:00-23:00`.
- Either way, **`due` stays silent**, as decided on 12-14. The 11-10 miss above shows that a prompt alone doesn't make the run happen.

**Recommend (a).** Five lines say what one range would. The executor's planner (provisioner) reads the lines it already parses, and a range would have to be taught to it too.

**D6: ask 4, the Dependabot batch: in the run or beside it.**
- (a) In the run: a run.md step merges and deploys the batch before the reboot chain, so the boot is its restart. watcher did this on 11-16. The rebase on the day moved the rider's target to a later release than the one scheduled, and it needed an approval of its own.
- (b) **Beside the run.** The repo merges the batch on its own path: PR CI (13 of 14 host repos have it), `pr-merge.sh` on green (#760), then the deploy core. The deploy restarts its own units and verifies them, and it switches back on a failure.

**Recommend (b).**
- A runtime bump's restart costs its unit's restart, seconds, inside the repo's deploy. Its quiet ranges and in-flight gate apply, as policy.md already says.
- Putting it in the run would join two gates and two rollbacks in one window, to save that one restart.
- `adopting-dependabot` sets `schedule.day` so the batch lands, and deploys, before the window. The drift check (#641) reports a merge that was never deployed.

**D7: class 6 in the executor's envelope.**
- (a) **It stays apt-only.**
- (b) It reads class 6 too.

**Recommend (a).** The tree's owner is its repo (policy.md, #366). The envelope would otherwise have to deploy, which the operator's design doesn't own.

**D8: the issue's "dev-only minor and patch bumps merge unattended".** It's the repo's own merge policy: `adopting-dependabot`, `.skills/pr_merge` and #760's on-green merge.
- (a) **patching-hosts makes no rule.** policy.md points to that merge path.
- (b) A rule here.

**Recommend (a).**

**D9: #799's candidate: check each `.deb` against every mirror A record before the bulk.**
- (a) Build it here, as a probe reading that gates the bulk.
- (b) **File it as its own issue,** to come after D2 and D3.
- (c) Drop it.

**Recommend (b).**
- It has been seen once, and an attended run worked round it.
- It matters more once a standing bulk runs with nobody to wait 3 h. An abort then leaves its holds in place.

**D10: #799's entry.** As filed, it fails the version gate, and it lists 3 security packages still pending (corrections, item 2).
- (a) **Land it with four edits, and only after address-validator's Tue 12-22 run applies the three:**
  - `python3.12 3.12.3-1ubuntu0.19` → "a python3.12 security update";
  - vim `7.22` → vim;
  - `(16.15 → 16.16)` → "(a PostgreSQL 16 minor update)";
  - the two timestamps, by D10b.
- (b) Land it now with the three names cut to a count.
- (c) Land it now with the versions cut, and the names left in.

**Recommend (a).** "Adding an entry"'s third rule holds the entry until the three are applied, and a count still says what's pending.

**D10b:** `06:15:55.4` reads as an epoch.
- (i) **Tighten the regex,** red first, so a time with a colon before it doesn't match: `(?<![\d:])` on the epoch alternative. An epoch is never preceded by a colon.
- (ii) Round the entry's timestamps.

**Recommend (i).** The tenths carry the entry's "~2 s".

**D11: the cohort rollout, as steps posted on #627 for you to relay.** Nothing is posted to a cohort repo.
- (a) **Now:** patch-due on the 9 hosts that have no check, the four that nobody flagged first (notifier, observo, usa-wa and co-provisioner), and broker's and co-index's monitors turned on after their catch-ups. Each step is the host owner's.
- (b) Wait for each host's onboarding.

**Recommend (a).** It turns "nobody" into a page within the hour of a miss, at the cost of one unit and one monitor per host.

Under D2 and D3, a host's `standing … defer-reboot offnode-log` line comes only once the executor runs `--standing`, which is provisioner's step.

## Decisions at review (operator, 2026-12-19)

Every recommendation taken: D1 (b), D2 (b), D3 (a), D4 (b), D5 (a), D6 (b), D7 (a), D8 (a), D9 (b), D10 (a) with D10b (i), D11 (a).

## Steps

1. **#799, its own PR.** The regex test, red first (D10b). The entry with D10's edits, and its index row. The PR opens after address-validator's 12-22 record shows the three applied.
2. **D2, `defer-reboot`,** each test red first:
   - the knob parses it, and `read-knob.sh` prints it;
   - the standing gate passes a bulk whose run reboots;
   - `reboot-chain.sh --standing` refuses;
   - the run records the reboot as owed;
   - the probe counts a reboot owed for a period as `cadence:overdue`.
3. **D3, `offnode-log`,** each test red first:
   - `--standing` takes `backup[].object`;
   - without the limit, the bulk refuses an untyped name, as today;
   - a typed name that isn't one of the unit's own is refused.
4. **The docs.**
   - `knob.md`: the `standing` row, and the flexible-window pattern (D5).
   - `executor.md`: the standing tables.
   - `policy.md`: the per-class table above, Dependabot beside the run, and class 6's path (D6–D8).
   - `due.md`: what an owed reboot reads as.
   - `SKILL.md` only if a line has to move (budget: 5,186 exact).
5. **The gate:** `scripts/pre-ship.sh`, and every script change on the Linux rig (`ubuntu:24.04`, `GNUBIN_REQUIRED=1`, a non-root user).
6. **On #627:**
   - the rollout steps (D11);
   - the post-merge steps for a host's owner;
   - a `For provisioner` note on running `--standing`;
   - the D9 issue, once filed;
   - what was skipped.

   Then #627 closes on the merge, and the epic tracks the rollout.

## Tradeoffs / alternatives

- **An on-host runner (D1 a)** is the issue's option 1 as written. It's the only option that patches a host no executor will ever reach, such as co-provisioner. It's rejected here because it would be built for a population the owner has already decided to move, and because under its own limits it would refuse most weeks.
- **`automatic` everywhere** patches the security pocket daily with no one present. co-processor ran under it until 12-13, and on time on 11-24. But postgres's maintainer script restarts the cluster unattended, and 11 of the 12 hosts have a data store.
- **Doing nothing in this repo,** and leaving it all to provisioner#315. That would leave every data-store host needing a passkey each cycle for good, since only D3 lets a standing line reach one.

## Open questions / risks

- **D2 and D3 pay off only once provisioner runs `--standing`.** Its D5 plans standing approvals, starting with hosts that have no data store, and no issue there schedules it. Without that, the two limits are grammar nobody uses yet.
- **Under `defer-reboot`, an owed reboot can stack up.** A second standing bulk on top of an owed reboot is allowed. Should it be? Proposed: yes, while it's within one period.
- **co-index's overdue reading is inflated (7 against 4)** because its run directory was deleted. The cadence trusts run directories alone. It's a candidate issue, not in this set.
- **The owner's skip.** watcher skipped two weeks on purpose. `exception cadence:overdue <review-by> <reason>` already declares a freeze, contrary to provisioner#326's "no knob mechanism". That's a correction to relay, below.

## For later issues

- **For provisioner (to relay; nothing posted):**
  - `exception cadence:overdue <review-by> <reason>` is the knob's way to skip a date on purpose (`due.md`: excepted reads `ok`);
  - D2 and D3's standing limits, once they ship;
  - co-index's deleted run directory.
- **For #799's D9 issue:** the 12-16 measurement. 3 of the 9 security IPs still served 404 for packages published the same day, 4 h after publication.

## Skipped

- No host was read directly. Every reading is from issues, commits and committed knobs, so a hand run with no record can't be ruled out (co-provisioner and observo especially).
- co-replicator's gap from 11-14 to 12-09 wasn't checked for a flag beyond its run-record issues.
