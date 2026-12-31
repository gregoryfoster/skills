# Policy: postures, lanes, exceptions and owners

What a host is compared against. The probe reports a host's actual state, and any difference from the posture it declares is a **finding** unless an exception covers it. The skill never changes a host's posture on its own initiative: unmasking timers or editing apt or needrestart config is provisioning's job, or an owner-approved remedy.

## Two postures

A host declares one in its knob ([knob.md](knob.md)). **With no knob, or no `posture` line, the probe compares the host against `automatic`**, the reference policy, and reports every deviation, but never applies anything. A cohort that runs `scheduled` commits its knob to say so.

### `automatic`: the generic reference policy

Ubuntu's stock unattended-upgrades posture, plus one needrestart setting:

- the apt timers enabled, and `APT::Periodic::Enable "1"` effective. On the Docker base image it must be set in a file sorting after `docker-disable-periodic-update`, which sets it to 0;
- `unattended-upgrades` taking `-security` only;
- no automatic reboot;
- needrestart set to **list** restarts rather than perform them (`$nrconf{restart} = 'l';` in a `conf.d` drop-in).

It suits a host with **no local data store**. On a host with one it means unscheduled data-store restarts: `postgresql-16`'s maintainer script restarts the cluster whatever needrestart is set to, and so do others ([environments/exe-dev-exeuntu.md](environments/exe-dev-exeuntu.md)).

### `scheduled`: an owner-approved run at the host's cadence

The host is patched in a scheduled, gated run at the host's cadence, and the apt timers stay masked. The knob's `cadence` says which: `weekly`, the default, or `monthly` (#529). The probe checks the last run against it: a weekday or `#N` window that closed since is `cadence:overdue`, wherever the probe runs ([readings.md](readings.md#what-updates-this-host), #592). It makes a miss visible; it doesn't ask anyone to start the run. A run is:

- a chosen window, clear of whatever the knob says constrains it;
- a fresh recovery point, copied off the node, for each declared data store. A host with no data store records its before-versions;
- the apply in held steps, each approved;
- a reboot if needrestart's list or `reboot-required` calls for one;
- the verification;
- a record.

The procedure is [run.md](run.md). This is the answer to #313's D4 (decided 2026-09-29), and the posture the CannObserv cohort took. The host repo's owner is accountable for the window, and approves each run: in that host's own session, or by a plan an executor carries ([executor.md](executor.md)).

The needrestart drop-in is part of both postures: every run relies on the hook restarting nothing.

## Two lanes

| Lane | Selection | Cadence |
|---|---|---|
| **security** | Ubuntu `-security` | daily under `automatic` (the apt timers); the host's cadence under `scheduled` |
| **maintenance** | the security lane's, plus Ubuntu `-updates` and each third-party origin whose policy is *follow*: `apply.sh --lane maintenance`; under `phasing respect`, less the phased updates apt defers ([knob.md](knob.md)) | the host's cadence |

- **Under `scheduled`, both lanes run in the same window, at the host's cadence.** A week with nothing pending costs a probe ([run.md](run.md#a-run-with-nothing-pending)).
- **A security package never waits for the maintenance lane.** docker.io 29 and containerd 2.2 shipped in `noble-security`, so holding them "for the maintenance lane" leaves a security fix with no lane at all. Deferring one is an exception, with a reason and a review-by date.
- **Third-party origins** each get a policy in the knob: *follow* (taken in the maintenance lane), *pin* (a stated version), or *hold, with a reason*. The lane never takes a pinned or held one: a pin moves only by hand (in a run, [after the held steps](run.md#before-each-step-the-gate)).
- **To take an origin only as its own approved step, follow it and hold the package whose upgrade needs the approval; don't pin it** (#954). The bulk takes anything else the origin serves, such as Tailscale's keyring:

  ```
  origin pkgs.tailscale.com follow
  hold tailscale tailscale
  ```

  - **What that gives:** the bulk leaves the package alone, and `--step tailscale` takes it, with its own approval, gate, latest start and `steps` line. If the owner declines the step, release the run's hold by hand (`sudo apt-mark unhold tailscale`): left on, it reads as the owner's own, and every later run skips the package.
  - **Under a `standing` line, it can stop the bulk too:** with `no-held` or `no-datastore`, a run that reaches the held step is refused whole, so it waits for a session or a plan ([executor.md](executor.md#a-standing-approval)).
  - **The version is apt's newest, not one the knob names.** Read it in the bulk's `holds.versions`, before approving the step: with the apt timers masked, only the bulk refreshes the lists, and its `verdict.version_moved` says whether the version changed since the dry run.
  - **`origin <origin> hold <reason>` is the opposite:** no lane takes that origin at all.
  - **`pin` is for an owner who must choose the exact version**, and accepts installing it by hand. A minimum version isn't a pin: `gh`, which `using-github-cli` needs at v2.78.0 or later, is `follow` alone, since its upgrade restarts nothing. SocratiCode's pin is npm's, which no apt lane reaches (`init-socraticode`).
- **A *follow* origin is scoped to the packages it was added for, by apt pins.** Named by its site, it selects every upgradable package that site serves. At apt's default priority, 500, which ties Ubuntu's, a package it serves under an Ubuntu name, at a higher version, replaces Ubuntu's: on noble, an unpinned NodeSource replaced Ubuntu's `nodejs` 18 with its own 22 (apt 2.8.3, 2026-10-05). So:
  - a `Package: *` pin for its site goes below 500, so Ubuntu's version stays for everything else;
  - each package it was added for gets a package pin above 500. The catch-all alone doesn't scope what's already installed from the origin: at 100, an installed NodeSource `nodejs` was still upgraded, and only below 100 was it kept;
  - to keep one where it is, pin its installed version (`Pin: version <v>`) above 500. At 501 it was kept; at 500 with no catch-all, and at 100 under one, the newer version tied it and won. A package pin below 100 doesn't keep it either, since it lowers the installed version's priority too.

  The processor's pins are the example (#344), in a file under `/etc/apt/preferences.d/`:

  ```
  Package: *
  Pin: origin deb.nodesource.com
  Pin-Priority: 100

  Package: nodejs
  Pin: origin deb.nodesource.com
  Pin-Priority: 600

  Package: nsolid
  Pin: origin deb.nodesource.com
  Pin-Priority: 100
  ```

  The probe reports each followed origin's priority, and each installed package it serves that no package pin names (`updates.origin_scope`): the findings `unscoped:<origin>` and `unpinned:<package>`.
- **NodeSource is a third-party apt origin, policy *follow*** (decided 2026-10-05, #344): apt is how it updates, and the repo-owned class under [Owners](#owners) is for what updates outside apt. Its `o=` field is `. nodistro`, which holds a dot, so the knob names it by its site: `origin deb.nodesource.com follow`.
- **A deploy that restarts a declared `service` takes a window**, as any restart does, though the skill runs no deploy. That includes a deploy of the repo's own dependency bumps: on notifier, merging them changed nothing until `systemctl restart`. A bump that fixes an advisory may take an out-of-cycle window, as a Tailscale bulletin does, and the run records it (decided 2026-10-09, #366).
- **Tailscale** belongs in the maintenance lane, because upgrading tailscaled drops the host's tailnet path and needs a planned window. A Tailscale security bulletin expedites it into an out-of-cycle window: `apply.sh --lane origin:<its origin>` takes that one origin and nothing else, and where a `hold` line names `tailscale`, that run's `--step tailscale` installs it. Its own auto-update takes it out of any window, so the probe reports it under either posture.

### A pre-announced security release

A project may announce a security release ahead of time: a fixed date and time, T, with the affected versions published only at release. Where the fix comes from a third-party origin the knob follows, the route is the bulletin's: a dated `window` line ([knob.md](knob.md), #421) and `apply.sh --lane origin:<origin>`, with the owner's approval. No knob line expedites an origin; the window does (#464). What the advance notice adds is the work that can be done before T, so none of it is done under time pressure. The same route, from "Then" below, answers an `exposure:<origin>` finding, a serving runtime's origin with a fix already pending ([impact.md](impact.md)).

**Before T:**

1. **Record the before-versions**, the rollback path: `dpkg-query -W` of each package the origin serves on the host. An origin whose index lists only its newest version drops the old one at T, so where the rollback needs it, keep its `.deb` (`apt-get download <pkg>=<version>`). The bulk records the before-versions again in its run directory.
2. **Refresh the lists and confirm the origin is reachable**: `probe.sh --refresh-into DIR`, with no lane: it reads every class, and without `--dry-run-into` a `--lane` would be ignored, with a warning (#593). A source that fails to fetch fails the whole refresh, `pending.lists.refreshed` false and a `lists:refresh` finding ([pending-set.md](pending-set.md)), and stops the lane until it fetches again.
3. **Take the recovery point early** where the host declares a `datastore` ([recovery-point.md](recovery-point.md)). The bulk refuses one that began more than 24 hours before it, so take it within the day before the run, and again if the release slips past that.

**After T**, poll until the fixed version is in the origin's lists: refresh with `probe.sh --refresh-into DIR` again, then read `apt-cache -o Dir::State::Lists=DIR/lists/ policy <pkg>`. Plain `apt-cache policy` reads the host's own lists, which the probe never refreshes. A PPA can lag the upstream tag by hours: record the lag measured, from T to the version's first appearance, and never assume one.

**Then**, with the owner's approval:

1. add a dated `window` line from `date -u`, as for any owner-attended run ([run.md](run.md#before-each-step-the-gate));
2. count with `probe.sh --lane origin:<origin> --refresh-into DIR --dry-run-into DIR`, only now: a dry run from before the fix counted nothing from the origin, and the gate refuses it;
3. run `apply.sh --step bulk --lane origin:<origin> --dry-run DIR --approve`, with the recovery point's directory as `--run` where there is one, then each held step its selection reaches;
4. **verify the runtime itself, not the package**: its version (`php -v`, `php-fpm<ver> -v`) and a real request through the service. One the step's reprobe lists under `impact.reboot.needrestart_services` still runs the replaced binary. Where a reload replaces the binary, as php-fpm's does, run its config test first (`php-fpm<ver> -t`) and reload rather than restart it; otherwise restart it, inside the window either way;
5. record the CVE IDs in the run's record when upstream publishes them, which may be after the run.

## What a run leaves pending, by class

Every run records what it didn't take, in six classes:

1. **security**: should be 0 after a security-lane run;
2. **`-updates`**: the maintenance lane;
3. **third-party**: by origin and its policy;
4. **Ubuntu Pro / ESM**: `noble-security` doesn't patch `universe`. On wslcb, 546 of 1,617 installed packages came from universe, and 29 esm-apps security updates were pending on a host not attached to Pro (CannObserv/wslcb-licensing-tracker#184). Read it with `pro security-status` where `pro` exists. **"0 security pending" never covers this class.** Attaching Pro is the owner's decision; the skill only reports;
5. **outside apt**: agent binaries, container images, pinned tools, each with its owner (below);
6. **language dependencies**: the tree a service runs from, such as a venv built from `uv.lock`, with advisories from OSV and the repo whose tree it is as its owner (#366). **"0 security pending" never covers this class either.** A wheel bundles its own native libraries: `cryptography`'s OpenSSL, `psycopg[binary]`'s libpq, `lxml`'s libxml2, `grpcio`'s BoringSSL. Patching the system's copy patches none of these. On notifier, the apt lane left 0 pending while its venv held about 22 advisories, among them the OpenSSL its credential encryption runs on. The probe audits a `uv.lock` and reports any other lockfile as found but not audited ([pending-set.md](pending-set.md)). The skill updates no tree: the repo does, through its own deploy (below). A tree whose advisories were fixed on the repo's `main` but not deployed is still pending here. Dependabot security updates are the repo's early PR for such an advisory, transitive ones included, but only with the dependency graph, alerts and security updates all on (`adopting-dependabot`, #376).

### Who applies each class, and when (#627)

A run happens without the owner at the keyboard only through an approval that needs nobody: a plan an executor carries needs the owner once a cycle, and a standing line needs nobody ([executor.md](executor.md#a-run-with-nobody-present-627)). There's no runner on the host: the executor runs both.

| Class | Applied by | When |
|---|---|---|
| 1 security, 2 `-updates`, 3 followed origins | the executor, under a plan or the host's `standing` line; a host out of its scope, the owner's session | the knob's weekday windows |
| a held step (data stores, containers) | a plan or a session, never a standing line | its window |
| the reboot | a plan or a session; under `defer-reboot`, owed to the next one, and `cadence:overdue` past a period | its window |
| 4 ESM, 5 outside apt | reported, each with its owner (below) | — |
| 6 language dependencies | the repo: Dependabot, its CI, its own merge path, then its deploy | beside the run |

**The Dependabot batch runs beside the run, never in it** (#627, decided 2026-12-19). The repo merges it on its own path (CI, `.skills/pr_merge`'s on-green merge, `adopting-dependabot`), and its deploy restarts and verifies its own units, a few seconds each, under the quiet and in-flight rules above. A rider merged before the reboot chain saves one restart, but joins two gates and two rollbacks in one window, and its rebase on the day moved its target on watcher's 2026-11-16 run. Set Dependabot's `schedule.day` so the batch is merged and deployed before the window; the drift check reports a merge never deployed. Whether a dev-only minor or patch bump merges unattended is the repo's merge policy, not this skill's. **An executor's envelope reads apt alone**: class 6's owner is its repo.

## Exceptions

A deviation the owner accepts is declared, not ignored:

```
exception <what> <review-by YYYY-MM-DD> <reason>
```

- A passed review-by date **expires** the exception, and the deviation becomes a finding again. The expiry is itself a knob finding: `expired-exception`, or `soak-ended` for a `disabled:` or `removed:` prune stage, below.
- Keeping a dormant component is an exception: `exception keep:<component> <review-by> <reason>`.
- Each prune stage is declared the same way, as `disabled:<component>`, `removed:<component>` or `purged:<component>`. The review-by date is the prune calendar: when a `disabled:` or `removed:` line's passes, its expiry is `soak-ended`, not `expired-exception`, and the probe proposes the next stage for a component it reads, one of the seven (#636). A `purged:` line has no next stage, so its expiry stays `expired-exception`. The probe doesn't read an `apt:<package>` component, so only `soak-ended` prompts it, and its next stage is `prune-plan.sh`'s `stage` ([pruning.md](pruning.md#any-other-apt-package)). A `purged:` line stays until the base image stops shipping the component.
- **A package hold is declared as `held:<package>`.** A hold on a package in the pending set defers its update, and a security package never waits without an exception ([Two lanes](#two-lanes)). So an undeclared hold on a pending package is a finding, whether the owner placed it or an aborted run left it ([run.md](run.md)).
- **A package the dry run passes over at a conffile prompt** (`dry-run:conffile:<pkg>`) is held this way, pruned, or settled by hand. A `--force-confmiss` reinstall must name the installed build, `'<pkg>=<version>'`: unnamed, apt takes the pending candidate, an upgrade; named, it refuses a build no archive lists. The finding gives the command where it applies (#582, CR 1955). **The conffile restore:** a deleted conffile can be restored alone, touching no package state:
  1. fetch the installed build's `.deb` into an empty scratch directory, from its origin's pool while that still serves it, or for an Ubuntu build from snapshot.ubuntu.com;
  2. extract only the conffile: `dpkg-deb --fsys-tarfile <deb> | tar -x ./<path>`;
  3. check its md5 against the one `dpkg-query -W -f='${Conffiles}' <pkg>` records;
  4. `install` it in place as root, with the owner and mode the `.deb` gives it.

  The next upgrade replaces the unmodified file without asking. fwupd on the exeuntu image is the worked example ([the image's packages](environments/exe-dev-packages.md)).

**What `<what>` names.** Each probe finding an exception can cover carries it as `exception_what`:

| `<what>` | The deviation |
|---|---|
| `timer:<unit>` | `apt-daily.timer` or `apt-daily-upgrade.timer` isn't enabled under `automatic`, or isn't masked under `scheduled` |
| `periodic:<key>` | `APT::Periodic::Enable` isn't 1, `Update-Package-Lists` or `Unattended-Upgrade` is under 1, or one is set nowhere (`automatic`) |
| `package:unattended-upgrades` | it isn't installed (`automatic`) |
| `uu:origins` | unattended-upgrades takes more than `-security` and the release pocket, or no origin is set (`automatic`). `apply.sh` refuses the first under either posture unless this covers it, since the security lane would apply the rest too |
| `uu:automatic-reboot` | `Unattended-Upgrade::Automatic-Reboot` is true, or set nowhere (`automatic`) |
| `needrestart:restart` | no file sets `$nrconf{restart}` to `l`, or the file doesn't load (both postures) |
| `unscoped:<origin>` | a followed origin at apt priority 500 or more: no `Package: *` pin below 500 for its site (both postures) |
| `unpinned:<package>` | an installed package whose candidate comes from a followed origin, and that no package pin names (both postures) |
| `cadence:overdue` | under `scheduled`, a weekday or `#N` window closed since the last run with no run (#592): a freeze the owner chose |
| `cadence:off-window` | under `scheduled`, the newest two run directories' bulks both started outside every weekday and `#N` window (#708): runs the owner keeps elsewhere for a while |
| `exposure:<origin>` | a running service maps a pending package from a third-party origin, so its pending set is a security exposure (#464). Keyed as the knob names the origin. A security fix waits only on a declared exception, as for `held:`. It covers `exposure-blocked:<origin>` too, the same exposure where apt keeps back the package the service maps: no lane closes that one, so the owner either pins the dependency it names to the origin that ships it, whose build and security fixes every package using it then takes, or declares this (#820) |
| `pending:blocked` | packages with a newer version apt can't install as things stand, so no lane takes them at that version (`pending.blocked`, #819) |
| `tailscale:auto-update` | Tailscale updates itself (`tailscale set --auto-update`), or nothing ever set it on the node, so nothing on record says whether it does (both postures). The node's own setting isn't enough: on co-replicator, tailscaled re-applied the tailnet's default, on, over `--auto-update=false` at a later boot (2026-10-06, #357). Turn it off for the tailnet too, in the admin console's auto-updates. `--post-boot` reads it again |
| `held:<package>` | an owner's hold on a pending package |
| `database:<name>` | a cluster database no `datastore` line names. `<name>` may be a glob, `*` and `?`, so `database:app_test*` covers a test suite's per-worker databases; an exact name wins over a glob, and the more specific glob over another (#455). Only `not-restarter:` takes one too (#656) |
| `datastore:<container>` | a running Qdrant container no `datastore` line names, because the owner rebuilds the store rather than snapshot it (#367) |
| `ordering:<service>` | a `service` with no `After=` on a data store, before a run and under `--post-boot` (#534) |
| `depends:<datastore>:<unit>` | a data store with no `After=` on a unit its `depends` line names; under `--post-boot`, that unit entering `active` after it. A unit that isn't up takes none |
| `journal:volatile` | the journal doesn't survive a reboot |
| `not-restarter:<service>` | a timer's service runs a program the restarter scan can't follow (a binary, `uv run`), and the owner says it starts or restarts nothing (#368). `<service>` may be a glob, as `database:`'s may, covering only what the scan couldn't read: a script line it matched takes an exact line, so even `not-restarter:*` silences nothing it read (#656). Also an `OnFailure=` target the scan can't read, which the owner says only notifies: its `restarter:<unit>` finding names the target, or its template for an instance (`not-restarter:unit-failure@.service`), and one line covers every unit hooked to it (#420). Also a script line the scan matched that the owner says isn't a call, such as a docstring naming `systemctl start`: the finding names the file and every line it matched, the first three with their text, and takes the same `<what>`, the target's or the timer's service's (#419). A restart on an Exec line the scan read takes none, whatever a script also matched: the unit's own, or one in any file of its target or its timer's service, a drop-in's included |
| `session:adj` | a process of the session's own, below the platform's agent (`exe-init` or `sshd`), runs at `oom_score_adj` -1000, before a run and under `--post-boot` (#581) |
| `setup-script:redelivered` | the platform delivers the VM's creation-time setup script at every boot, and it ran at each one. The host can stop the runs and contain the file in place (the profile), which the probe reads as `contained`. Revoking the script's key changes nothing the probe reads, so the owner declares the remedy here, such as the key's revocation date. The review-by date makes someone re-check it |
| `keep:<component>` | a dormant component the owner keeps; a prune stage is `disabled:`, `removed:` or `purged:` |

The rest take no exception, because each is fixed where it is:
- a provisioning leftover the host can fix, such as a setup script on disk that isn't contained;
- a knob gap: an undeclared restarter (unless found only through what the scan couldn't read or a script line it matched, above), backup regime or third-party origin, or a `datastore redis` line with no user where the Redis's config sets the users, which the recovery point or the chain would refuse (`redis-login:<unit>`, #458);
- a failing health check;
- a pending reboot;
- no run on record (`cadence:no-run`), which the next run records.

## Dormant components

An installed engine or daemon that nothing uses is patch surface, disk and attack surface for no benefit. nginx was disabled on six hosts yet in every one's security set. The probe reports the evidence; it never removes anything.

- **The verdict** is `in-use`, `dormant`, `kept` (an exception), `named` or `unknown`. **Text isn't use** (#491): only a `deploy/` line that isn't a comment, or a host unit's `Requires=`, `After=` or `Exec*` line naming it, reads `in-use`, and only where its name begins a word: `check_redis_floor.sh` doesn't name Redis (#634). A `deploy/` comment or prose that names it reads `named`, which is never a prune candidate until the operator has read what it says ([pruning.md](pruning.md)).
- **`dormant` needs 30 days of evidence** (decided 2026-09-27): uptime, or for a unit not started since the boot its logs or its install date ([readings.md](readings.md#dormant-components), #633), database statistics since their reset, container history. Anything younger is `unknown`, as is anything the probe couldn't read. **No row written isn't idleness:** an app may only read, so a database with no write but a session since its statistics were reset is `unknown`. Likewise a Redis with no key may be a cache whose keys expired, or a bus: a lookup, an expiry, a subscription or another client since it started means it's in use. A volatile journal (see the profile) often can't reach back 30 days, so name the evidence source for each verdict.
- **A prune** runs on a disable → remove → purge calendar with a 30–90-day soak. With a savepoint (config tarball, before-versions, an off-node dump where data exists), the remove stage is skipped. The operator chooses the path, and can shorten any soak (decided 2026-09-27). The stages and their scripts: [pruning.md](pruning.md).
- **A prune covers groups and memberships, not only packages and units.** watcher's Docker removal left the `docker` group with `exedev` in it, which would make `exedev` root-equivalent the moment Docker returned (CannObserv/watcher#336).

## Owners

Every component apt doesn't reach has an update owner:

- **the image** (on exe.dev, also the platform's `exeuntu update`) owns what the image ships. A repo names whose image it is with a knob line, `image-owner <owner/name>`, and can assign one component elsewhere with `owner <glob> <repo>`. Until a knob names the image owner, what the image ships is recorded as owned by `image`, and no notice is proposed;
- **the repo** that installed a component owns it (a pinned tool, a container image), and a service's dependency tree is its own repo's;
- **the skill** only reports staleness and the owner. It updates none of them.

When an update is available for a component another repo owns, the skill proposes an issue in that repo. It files one only on approval, one per component, and deduplicates against an open issue by a hidden marker. A notice to a public repo carries no private-repo identifier, and no notice carries a secret.
