# A fleet executor: a plan approved off the host, and a standing approval

A cohort can move its patch runs off each host's own session and onto an executor: a short-lived machine that runs this skill's own scripts on hosts. The owner approves, once a cycle and off any host, a plan listing each host's pending updates, its held steps and its reboot. The Iron Law's first line accepts that plan in place of the host's own session, and so does the host's own standing approval, a line in its knob (#673). This page is what the skill does with each.

Diagnosis stays where it is. A host the plan doesn't cover, or whose reading falls outside the plan's envelope, stops: it's worked on in a session, as before.

## What the skill can and can't see

**The approval itself happens off the host**, a passkey on the executor's side, for example. The skill can't verify it and doesn't claim to. What it can do:
- **read the plan file, and hash it itself** (SHA-256), so the record binds the exact plan that gated each step;
- **hold each step to the plan:** the plan must cover this host and this step, and must not have passed its `not-after`;
- **hold the bulk to the plan's envelope,** from its own fresh reading (below).

Each step's JSON records its approval:

| `approval` | When |
|---|---|
| `{"by": "plan", "plan", "sha256", "approved_at", "approved_by"}` | `--approve --plan FILE`. `approved_at` and `approved_by` are the plan's own statement, copied, never verified; `sha256` is the skill's. |
| `{"by": "standing", "lane", "review_by", "reason", "line"}` | `--approve --standing`: the knob's line, [below](#a-standing-approval) |
| `{"by": "session"}` | `--approve` alone: approval given in the host's own session |
| `null` | no `--approve` |

The skill can't tell an executor's bare `--approve` from a session's. **An executor always passes `--plan`**, and its own record carries the plan too. `approved` stays beside `approval`, as before.

## The plan file

The knob's grammar ([knob.md](knob.md)): one directive a line, `#` a comment at the start of a line or after whitespace, and `[host <name>]` sections. Each section names one host exactly: no glob. Lines end in LF, and words are separated by spaces: unlike the knob, a CR or a tab makes the plan malformed. It's a line file, not JSON: the scripts read no JSON, and a host needs no `jq` or `python3` for it.

| Directive | Where | Meaning |
|---|---|---|
| `plan <id>` | once, before any section | the plan's id: letters, digits, `.`, `_`, `:` and `-` |
| `approved <YYYY-MM-DDTHH:MM:SSZ> <by...>` | once, before any section | when, and by whom, as the executor states it |
| `not-after <YYYY-MM-DDTHH:MM:SSZ>` | once, before any section | a step whose span, as its gate reckons it, runs past this is refused: the bulk's is the rest of the run, the reboot chain's its delay and the boot. The executor's statement, taken as given; the knob's windows still gate every step |
| `lane security\|maintenance\|origin:<origin>` | once a section, required | the bulk's lane, which its held steps run too |
| `reboot yes\|no` | once a section, required | whether the plan approves the reboot, 3(b) |
| `envelope strict\|policy` | at most once a section | the bulk's envelope, [below](#the-envelope-policy): `strict` when absent |
| `offnode backup-log` | at most once a section | the bulk names each backup unit's object from its run's own log, [below](#an-objects-name-from-its-runs-log) |
| `package <name> <version> <class>` | a section, repeated | each planned package, at its candidate, of the class `probe.sh` names: `security`, `updates`, `esm`, `ubuntu-other` or `third-party:<origin>` |
| `held <step>` | a section, repeated | each held step the plan approves, 3(a) |

```
plan cycle-2026-11-20
approved 2026-11-20T15:02:11Z owner, by passkey
not-after 2026-11-20T23:00:00Z

[host co-watcher]
lane security
reboot yes
held postgres
package libc6 2.39-0ubuntu8.7 security
package postgresql-16 16.11-0ubuntu0.24.04.1 security
```

**A line that doesn't parse makes the whole plan malformed,** and every step under it is refused, never guessed at: an unknown directive, a directive out of place, a value set twice, a section repeated, or a covered section with no `lane` or `reboot`.

## What each step checks

| Script | Refused unless |
|---|---|
| `recovery-point.sh --approve --plan FILE` | the plan covers the host, and hasn't passed its `not-after` |
| `apply.sh --approve --plan FILE --step bulk` | that, the plan's `lane` is the bulk's, and the bulk's reading is inside the envelope. Then again against the lists the bulk refreshes, before it holds anything: each package it will install, its own or one held for a step the plan approves, at the plan's version or a newer one; an unplanned one held for an approved step, or any held for a step the plan doesn't name, stops it. Where a backup unit stands in for a dump, the section says `offnode backup-log`, [below](#an-objects-name-from-its-runs-log) |
| `apply.sh --approve --plan FILE --step <held step>` | that, the plan's `lane` is the one its bulk ran in, a `held` line names the step, the run's bulk ran under this plan, and each package the step releases is one the plan lists, at its version or a newer one |
| `reboot-chain.sh --approve --plan FILE` | that, the plan says `reboot yes`, and the run's bulk ran under it |

The bulk records which approval it ran under in the run's `approval` file, the plan by its sha256, so a held step or a reboot under another plan is refused. **One gap stays:** a package the dry run didn't select and no group holds, published in the lane between the dry run and the bulk, looks like one outside the lane, so the bulk can't hold it to the plan. Count shortly before the run.

Each reports `gate.plan`: the plan's file, id, `sha256`, `not_after`, `lane`, `reboot`, `envelope` and `offnode`, whether it `covers` the step and, if not, `why`, and for the bulk, `inside` and its `differences`, each saying whether the envelope's `policy` took it.

## An object's name from its run's log

A backup unit writes off the node itself, and `--offnode-object` is its object's name, typed once the owner confirms it exists (#785). No owner is present under a plan, so a plan names it another way, or the bulk stops:
- **the name:** the knob's `backup` line carries `object=<ERE>` ([knob.md](knob.md)). `recovery-point.sh` matches it against each redacted line it read from that run's own log, its last 200, and keeps the one name its group captured as `backup[].object` and in the record. No name, two, one redaction touched, or a log longer than those 200, is `null`, with `backup[].object_not_found` saying why;
- **the approval:** the section's `offnode backup-log`. The bulk then takes each unit's recorded name, refuses a unit with none, and refuses a typed `--offnode-object` that isn't one of them. **Without it, the bulk refuses** wherever a backup unit stands in, a typed name or not.

What the plan approves is the unit's own claim: a run that started after the recovery point began, ended `success`, and logged that name. Its `success` is the only sign the upload happened, so `object=` belongs only on a unit that exits non-zero when its upload fails. Nothing here checks the object from off the node. `gate.recovery_point.offnode` records how the names were given: `plan`, `standing`, `typed`, or `null` with no backup unit. A session types them, and so does `--standing` unless its line says `offnode-log`.

## The envelope

`apply.sh` compares the plan against the bulk's own fresh reading: the dry run's selection, each selected package's candidate and class (the summary `probe.sh --dry-run-into` writes), the held steps the selection reaches, and the reboot prediction, an already-due reboot included (#655).

| Difference | Inside? |
|---|---|
| `version-newer`: a planned package whose candidate is newer than planned | inside |
| `new-security`: an unplanned package in the security lane: of class `security`, or any package a security lane whose origins are security alone selected, since the step takes its `-security` version whatever newer one the simulation shows (its detail says the version is the simulation's) | inside |
| `not-pending`: a planned package the dry run no longer selects | inside, noted |
| `version-other`: a planned package at a candidate that isn't newer | outside |
| `class-changed`: a planned package whose candidate is of another class than planned. In a security lane whose origins are security alone, a planned security package that reads `updates` is inside: the simulation shows the newer `-updates` version over the `-security` one the step installs | outside |
| `new-package`: any other unplanned package, from `-updates`, ESM, Ubuntu's other pockets, or a followed origin | outside |
| `new-origin`: a package from an origin the plan's packages don't name | outside |
| `held-step`: a held step the selection reaches that the plan doesn't name. A data store restarts in a held step, so this is the new data-store restart | outside |
| `reboot`: the run reboots, or whether it does can't be read, and the plan says `reboot no` | outside |
| `unread`: the selection, a package's candidate or class, or the reboot couldn't be read. Unknown never passes | outside |

That's the `strict` envelope. A section's `envelope policy` moves some `class-changed`, `new-origin` and `new-package` rows inside: [below](#the-envelope-policy).

With `--approve`, each outside difference is a refusal: the host stops for this cycle. The step's JSON lists every difference, inside ones included, so the owner sees what the envelope let through.

**The read-only check:** after a fresh `probe.sh --refresh-into DIR --dry-run-into DIR`, `apply.sh --step bulk --plan FILE --dry-run DIR`, without `--approve`, runs the whole gate and changes nothing. Its only refusal for the plan is the missing `--approve`; `gate.plan.inside` says whether the host is in. An executor runs it before the recovery point, and drops a host that's out.

### The envelope policy

**A plan is taken from a report hours old, and the lists move under it** (#753). In the 2026-12-08 and -09 cycles, 3 of 5 host runs drifted, and all 3 were refused. `linux-libc-dev`, planned as `updates`, read `security` by the run. `nodejs` from NodeSource, an origin the knob follows, was published 46 minutes after the report. Each host then waited a week for its next window.

`envelope policy` in a host's section takes that drift: the owner approving the plan approves a policy for those classes, not only the list. It's the scope a maintenance lane's standing line already takes (`lane-scope`, [below](#a-standing-approval)):

| Under `envelope policy` | Inside when |
|---|---|
| `class-changed`, `new-origin`: a planned package now of class `security`, or from an origin the knob follows | it wasn't planned as `security`, and its candidate is the planned version or a newer one; a followed origin only in the maintenance lane or an origin lane |
| `new-origin`, `new-package`: an unplanned package from an origin the knob follows | in the maintenance lane or an origin lane |

**Everything else is as strict:** a reboot the plan doesn't include, a held step, `version-other`, a move away from `security`, an origin the knob doesn't follow (`origin <o> follow`, by its `o=` name or its site, as the lanes read it: a site through the host's own lists, so one they don't map stays outside), a class change to or a new package from `-updates`, ESM or Ubuntu's other pockets, and `unread`. So is every check after the dry run: a package the bulk would hold for a step must be in the plan's list (CR 2545). Each difference the policy took says so in its `policy` and its detail, so the record shows what it let through.

**A daily report taken just before the plan narrows the gap,** without closing it: the knob's `report ... at HH:MM` ([report.md](report.md#setting-it-up-on-a-host)).

## A standing approval

`standing <lane> [no-reboot] [no-datastore] [no-held] [defer-reboot] [offnode-log] <review-by> <reason>` ([knob.md](knob.md)) is **the owner's declaration, in the host's committed knob,** that a step of one lane needs no approval in the session and no plan, within its limits. It's adopted host by host, and reviewed like any other knob change. Its review-by date keeps it from outliving that review: once passed, it's an `expired-standing` finding and approves nothing, until it's renewed. `--standing` reads that date against the host's own clock, never `--today`, which is the caller's.

`--standing`, beside `--approve` and never with `--plan`, holds each step to it:

| Script | Refused unless |
|---|---|
| `recovery-point.sh` | an unexpired line for its `--lane`, `security` by default; the next bulk it suggests carries the lane |
| `apply.sh --step bulk` | an unexpired line for the bulk's `--lane`, and the bulk's reading within its limits. Under `no-held` or `no-datastore` it holds nothing: one the refreshed lists would have it hold stops it, with nothing held |
| `apply.sh --step <held step>` | an unexpired line for the lane its bulk ran in, read from the run's `dry-run` record (unread, it's refused); the run's bulk ran under that same lane's line, as its `approval` record says; the step within its limits; and each package it releases of a class the lane takes, as the bulk recorded it in `hold-versions` (unknown refuses) |
| `reboot-chain.sh` | an unexpired line for the run's lane, under which the run's bulk ran, without `no-reboot` or `defer-reboot`, nor `no-datastore` where the knob declares a data store: the chain stops each one |

**An origin lane the knob doesn't follow approves nothing** (`standing-origin`).

**The limits, and what stops a host.** `gate.standing` reports each difference in `gate.plan`'s shape, and with `--approve` each one is a refusal:

| Difference | When |
|---|---|
| `reboot` | `no-reboot`, and the run reboots: certain, already due (#655), or unknown. Under `defer-reboot` it's reported inside: the bulk runs and the reboot is owed |
| `held-step` | `no-held`, and the selection reaches a held group, or the step is one |
| `datastore` | `no-datastore`, and the run reaches a held step, or is one: a hold group exists to restart a data store or a container, the knob's own or a default, declared or not, and its name doesn't say which, so every one is refused. The reboot is refused too, where the knob declares a data store, unless the line says `defer-reboot`. An undeclared data store is a probe finding already |
| `lane-scope` | the selection holds what the lane doesn't take: in the security lane, anything but security, unless the dry run's origins are security alone; in the maintenance lane, anything but security, `-updates` and followed origins |
| `unread` | the selection, a package's class or the reboot couldn't be read |

Without `--approve` nothing is refused for it, and `gate.standing.inside` is the read-only check, as for a plan.

### A run with nobody present (#627)

`no-reboot`, and `no-datastore` where the knob declares a data store, refuse the bulk itself whenever its run may reboot, and 19 of the 20 runs logged from 2026-11-01 to 12-16 rebooted. So two more limits let a standing line patch with nobody present:
- **`defer-reboot`:** the bulk runs where its run would reboot, a difference `reboot` that's inside, and writes `reboot-deferred` in the run, the line and why, just before the hold; one the upgrade itself leaves due (`/run/reboot-required` after it) is written there too, and a bulk that fails before its hold owes none. `reboot-chain.sh --standing` refuses: the reboot is owed to a plan or the owner's session, and services keep their old mappings until then, as under `automatic`. **The cadence counts from the oldest run that deferred a reboot since the host last booted**, not from the newest run, so a reboot owed past a period is `cadence:overdue`, and the patch-due check pages ([due.md](due.md)). A boot time that can't be read leaves it owed. It can't stand beside `no-reboot`.
- **`offnode-log`:** `--standing` names each backup unit's object from its run's own log, as a plan's `offnode backup-log` does ([below](#an-objects-name-from-its-runs-log)). A dump still needs its sha256 typed, so only a host whose `backup` lines cover every declared database runs with nobody there.

A host with a data store runs unattended under `standing security no-datastore defer-reboot offnode-log <review-by> <reason>`: the security bulk alone, nothing held, no reboot. There's no limit on a declared `service`'s packages: needrestart stays in list mode, so the bulk restarts no service itself, and what a maintainer script restarts is in the record.

## The checks after a reboot

`probe.sh --post-boot` is safe to start as soon as the host answers: it waits for the services itself ([reboot-and-record.md](reboot-and-record.md#6-after-the-boot), #932). **So the step can take minutes, and the executor's own timeout must allow for it:**
- **up to `--health-within` seconds** (default 300) for the `health` lines and then each Qdrant and Redis, together. A host that's up spends about a second: two passes in a row;
- **past that, one more round.** The limit is read between rounds. A round runs every `health` line, and each may take 60 s, or 70 s where it ignores its TERM. A Qdrant attempt may take 30 s, and 120 s more for each collection;
- **then the other checks,** with 60 s for each `recovery` line.

A Qdrant that did lose a collection, or a Redis whose log never says it's ready, uses up what's left of the limit before it's reported.

Ten minutes covers the default for a host whose lines answer. A step cut off at a timeout prints no JSON, so nothing was read: run it again. That runs the `recovery` lines again too.

Each poll is a line on stderr. In the JSON, `post_boot_wait` holds `declared`, `passed`, `polls`, `seconds`, `within_seconds` and `why`. `passed` is `false` where the time ran out, and each line that failed is then a `post-boot:health:<line>` finding. It's `null` where no `health` line ran, and `why` says so. A `recovery` check whose `ok` is `null` proved nothing: read it as not done, never as passed.

## A rebuild's cutover

The knob's rebuild section ([knob.md](knob.md), #673) says how an executor moves a host onto a new VM: it rehearses there well before the cutover, running `rebuild-install`, then `rebuild-restore` and each `rebuild-check`. No script here runs any of them. At the cutover, **`rebuild-sync` (#716) runs on the old VM:**
- after the host's `restarter` and `service` units are stopped and every `inflight` line prints `0`, and before anything else in the cutover;
- it must exit 0. What a failure does is the executor's own rollback, never this skill's: no script here runs it;
- the cutover's `rebuild-restore` then takes what it wrote, so nothing written between the rehearsal and the cutover is lost.

`rebuild-sync none` runs nothing: it's the owner's claim that the host keeps no state beyond its repo, its image and its `rebuild-secret` files, never inferred. A section of the host's own without the line is `rebuild-incomplete`. It changes nothing for a declared `datastore`, which keeps its recovery point through `recovery-point.sh`; the sync is the host's own command, and may well start the backup unit a `backup` line names.

**The daily report moves with the host** (#486, [report.md](report.md)). A host whose knob has a `report` line reports once a day, and the cohort's service plans nothing for one with no reading in 36 hours. So the executor carries it, whatever the knob's rebuild section says:
- **In the rehearsal,** on `<name>-next`: run `install-report.sh --host <name>` from the checkout `rebuild-install` made, and copy the key file `read-knob.sh` prints as `report.key_file` from the old VM, with its mode and owner, as a `rebuild-secret` is copied. The key is minted for `<name>`, which the new VM becomes, so the same key serves.
- **The timer stays off until the cutover renames the VM.** Before then, `<name>-next` would push under `<name>`'s key, and the service would take it as `<name>`'s reading.
- **After the cutover:** `systemctl enable --now patching-hosts-report.timer` (`--now` starts it: a plain `enable` waits for a boot the cutover may not do), then `systemctl start patching-hosts-report.service` as the move's last check. A non-zero exit stops the move, rather than the host going stale a day and a half later.

## The callers' notice

**Neither a plan nor a standing line tells the callers** (#825). On a host whose knob has `caller` lines, [run.md's gate](run.md#before-each-step-the-gate) still wants each one told before a step that interrupts it. No script checks that it was. So whoever schedules the run posts the notice, unless the owner tells the callers themselves (#849):
- one per host per patch day, ahead of the window, where the knob's `records` says, or on the caller's own repo with approval;
- with the window, the expected outage, and what each caller does meanwhile;
- naming no private caller in a public repo: that one is told apart;
- never in a chat channel alone, and never holding a channel's URL.

**The replies on it are read right before the first step that interrupts a caller,** and an objection goes to the owner. A reply comes from anyone who can comment there, so it approves nothing.

## What stays out of a plan or a standing approval

- **Pruning:** `prune.sh` takes the owner's approval in the host's own session only. A removal is one-way.
- **The needrestart drop-in,** approval 1: a change to the host's repo.
- **Nothing said in a chat channel counts as approval,** and neither a plan file nor a knob line is one.
