# Setting up the host (Phase 15b)

The bootstrap ends at a pull request. This is the rest: what makes a new VM a cohort host that runs the service, in order, with who does each step and where it's documented. It repeats none of them. The bootstrap does none of them either: it lists them as still to do ([#959](https://github.com/gregoryfoster/skills/issues/959)).

**Who:**

- **operator**: whoever holds the cohort's accounts, from their own machine. An agent can draft the change or the request, and the operator makes it.
- **host**: a session on the new VM. Each step that needs root is approved there first.
- **repo**: a pull request here.

A step that asks something of another repo (a monitor, a grant, a place in a list) is a request to that repo, sent once the operator approves it. Where a bootstrap runs on the host itself, steps 1 to 9 come before it.

With `DEPLOY_TARGET=none` there's no `DEPLOYMENT.md` yet: steps 16, 17 and 20 wait until the service has a unit, and steps 23 and 24 run from the checkout.

## 1. Before the VM exists

| # | Step | Who | Where |
|---|---|---|---|
| 1 | **Settle the name and the size:** the VM's name, its tailnet name, CPU, memory, disk, and the Ubuntu release, which is `HOST_RELEASE`. If the name is taken, ask. Other repos will refer to it | operator | [index: the VM](https://github.com/CannObserv/index/blob/main/docs/provisioning.md#create-the-vm) |
| 2 | **The tailnet tag, and a rule for each direction:** the callers to this service's port; this host to co-status, to the inventory service, to the shared index, and to each service it calls; the patch executor to this host, over Tailscale SSH. A peer that no rule names is missing, and looks like a DNS fault | operator | [index: the ACL](https://github.com/CannObserv/index/blob/main/docs/provisioning.md#acl) |
| 3 | **A join key:** one tag, pre-approved, not ephemeral, single use, and minted after step 2, since a node takes its tag when it registers | operator | [index: prerequisites](https://github.com/CannObserv/index/blob/main/docs/provisioning.md#operator-prerequisites) |
| 4 | **The VM,** from the cohort's base image, joined with that key. The key is shredded after the join | operator | The image is CannObserv/provisioner's, a private repo: ask there |
| 5 | **A co-status tenant, its key, and a monitor for each check in part 4,** all requested disabled | operator | [CannObserv/status](https://github.com/CannObserv/status), and each check's own doc |
| 6 | **A place in the cohort's lists:** the inventory service, which mints this host's report key; the patch executor's plan; the shared index's [repo list](https://github.com/CannObserv/index/blob/main/deploy/README.md) | operator | Each list's own repo. For a private one, ask its owner |

## 2. The machine

| # | Step | Who | Where |
|---|---|---|---|
| 7 | **Check the join:** the hostname, the tag, a key that doesn't expire, `CorpDNS: true`, and that a tailnet name and a public one both resolve. Then check that a connection no rule lists is refused. A path relayed through DERP is slower, and no fault. With `BIND=tailnet`, exactly one address in 100.64.0.0/10 | host | [index: verify](https://github.com/CannObserv/index/blob/main/docs/provisioning.md#verify-before-any-data-lands), [`tailnet-bind.md`](tailnet-bind.md) |
| 8 | **Public names still resolve after `tailscaled` restarts.** `systemd-resolved`'s `/usr/sbin/resolvconf` can leave it with no resolver. If the image doesn't divert that file, divert it. Have a way in that isn't the tailnet | host | [power-map#944](https://github.com/CannObserv/power-map/issues/944) |
| 9 | **Tailscale's settings:** auto-update off, its apt pins, Tailscale SSH on for the patch executor, and an OOM rank below the service's -500, so that it's killed later still. A later `tailscale up` resets each flag it isn't given | host | [`exe-dev-tailscale.md`](../../patching-hosts/references/environments/exe-dev-tailscale.md), [processor: network](https://github.com/CannObserv/processor/blob/main/docs/NETWORK.md#tailscaleds-oom-rank) |
| 10 | **Disk cleanup and the headroom check:** the install, the config and a report-only run. Patching reads its line as a floor | host | [`maintaining-host-disk`](../../maintaining-host-disk/SKILL.md) |
| 11 | **`.skills/patching-hosts`,** before the first run: without a posture and a window, nothing is applied. A service whose connections must be let finish [counts them](#a-service-with-long-connections) | repo | [`knob.md`](../../patching-hosts/references/knob.md) |
| 12 | **The first patch run, by hand:** a new VM is as old as its image. It starts with needrestart's drop-in, and likely ends in a reboot | host | [`patching-hosts`](../../patching-hosts/SKILL.md) |
| 13 | **Remove what the service doesn't use.** The image enables `docker.socket`, and group `docker` is as good as root | host | [`pruning.md`](../../patching-hosts/references/pruning.md) |

## 3. The service

| # | Step | Who | Where |
|---|---|---|---|
| 14 | **Its database,** with `DB_BACKED=yes`, and a backup off the host, restored once as a test. Name it in the knob's `datastore` and `backup` lines | host | [`postgres-provisioning.md`](postgres-provisioning.md), [`recovery-point.md`](../../patching-hosts/references/recovery-point.md). The backup is the repo's own; an example is [status's](https://github.com/CannObserv/status/blob/main/docs/RECOVERY.md) |
| 15 | **Its credentials on other systems:** a bus user, a bucket and its service account, another service's API key, and the co-pypi reader key. Each goes straight into a root-only file, never on a command line or in an issue. Whatever must exist before the first message, such as a consumer group, is made now | operator | [processor: provisioning](https://github.com/CannObserv/processor/blob/main/docs/PROVISIONING.md#prerequisites-operator), [`private-index.md`](private-index.md) |
| 16 | **Its user, `/srv/<PROJECT_NAME>` and `/etc/<PROJECT_NAME>`.** For a worker with no port, the deploy user also joins `adm` or `systemd-journal`, or no deploy can prove it started | host | `DEPLOYMENT.md`, steps 1 to 4; [`hook-contract.md`](../../deploying-releases/references/hook-contract.md#a-workers-ready-record) |
| 17 | **The first deploy,** once the bootstrap's PR is merged and CI passed on `main`. The drift timer stays off. Then the service's own checks, such as its sandbox | host | `DEPLOYMENT.md`, step 5; an example is [processor's](https://github.com/CannObserv/processor/blob/main/docs/PROVISIONING.md#containment) |
| 18 | **Memory the agents' sessions can't take** | host | [`production-memory.md`](../../init-socraticode/references/production-memory.md) |
| 19 | **A certificate,** if it serves HTTPS on the tailnet. Renewing it is this host's job, and so is an alert when that stops | host | [index: TLS](https://github.com/CannObserv/index/blob/main/docs/provisioning.md#tls-is-mandatory-not-defence-in-depth-d14) |

## 4. What reports on it

**The monitor and the key come before the timer,** for every check but the daily report, which needs only its key. A timer without them fails each run, or reports to nobody. From there each check's own doc has the order. A monitor is enabled only once a check-in has reached it, or it pages that the host stopped reporting.

**One key, several files.** co-status's keys are per tenant, and each unit loads its own root-only copy. A rotation replaces them all.

| # | Check | Key file | Who | Where |
|---|---|---|---|---|
| 20 | **Drift:** a merge that was never deployed. Put the monitor's id in `pyproject.toml` and deploy, then the timer | `/etc/<PROJECT_NAME>/status-checkin.key` | host | `DEPLOYMENT.md`, step 6; [`drift.md`](../../deploying-releases/references/drift.md#the-operators-prerequisites) |
| 21 | **Liveness.** A worker checks in by itself: its `LIVE_MONITOR_ID` goes in the unit, never in the env file. An API has no check of its own from the bootstrap, so decide who is told when it stops | `/etc/<PROJECT_NAME>/credentials/status_checkin_key` | host | [`worker.md`](worker.md#phase-7b-the-unit-and-the-deploy); [co-status's monitors](https://github.com/CannObserv/status/blob/main/docs/reference/monitors.md) |
| 22 | **Disk headroom,** and the cleanup's own timer | `/etc/cannobserv/disk-gc/checkin.key` | host | [`turning-on.md`](../../maintaining-host-disk/references/turning-on.md) |
| 23 | **The daily report,** which the patch executor plans from. Its key is the inventory service's, not co-status's | `/etc/patching-hosts/inventory-key` | host | [`report.md`](../../patching-hosts/references/report.md) |
| 24 | **Patch due:** a window that closed with no run | `/etc/patching-hosts/status-checkin.key` | host | [`due.md`](../../patching-hosts/references/due.md#turning-it-on) |
| 25 | **Reboot once more, with everything on.** The same name, address and tag come back, both names resolve, each unit is up with `NRestarts=0`, and each check reports. Close what the setup opened: an admin rule, a key file | | host | [`reboot-and-record.md`](../../patching-hosts/references/reboot-and-record.md#6-after-the-boot) |

**Steps 23 and 24 run from the release,** so it has to carry the `patching-hosts` skill first. That takes a `build_extra` hook, two more entries in the drift check's `runtime_paths`, and a deploy: [`due.md`](../../patching-hosts/references/due.md#on-a-host-that-runs-releases).

## 5. In the repo

Skills the bootstrap doesn't run, and how many of the cohort's 14 services have each (2026-12-31). None waits for the host but the index, which needs step 2's rule.

| # | Step | Services | Who | Where |
|---|---|---|---|---|
| 26 | Dependabot, which moves the pinned actions from here on | 13 | repo | [`adopting-dependabot`](../../adopting-dependabot/SKILL.md) |
| 27 | Code search, on the shared index. It needs [Node on the host](https://github.com/CannObserv/processor/blob/main/docs/PATCHING.md#nodejs-agent-tooling-only) | 13 | repo | [`init-socraticode`](../../init-socraticode/SKILL.md), [the index's key](https://github.com/CannObserv/index/blob/main/docs/installing-the-key.md) |
| 28 | The weekly measure of AGENTS.md | 12 | repo | [`curating-context`](../../curating-context/references/cadence.md) |
| 29 | A GitHub token for the host's agent sessions | | host | [`using-github-cli`](../../using-github-cli/SKILL.md) |

## A service with long connections

A patch run's reboot cuts every open connection. Where they must be let finish (a tunnel, a stream, a long download), the knob's `inflight` line counts them, and the run goes on only at `0`:

```
inflight n=$(ss -Htn state established '( sport = :<API_PORT> )') && printf %s "$n" | awk 'END{print NR}'
```

Never `ss … | wc -l`: where `ss` fails, that prints `0`, and the reboot goes ahead.

A client that never disconnects would hold off every run, so count only what will end.
