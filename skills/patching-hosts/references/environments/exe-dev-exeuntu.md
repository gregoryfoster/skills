# Profile: exe.dev VMs on the exeuntu image

This profile records how exe.dev's exeuntu image behaves where it differs from stock Ubuntu 24.04. Every fact carries its source and date, and names a package by its family, never its version ([process-log.md](../process-log.md#adding-an-entry), #610). Most come from the step 0 round: ten hosts patched by hand, 2026-09-21 to 09-29, synthesised in [#313 comment 5898628226](https://github.com/gregoryfoster/skills/issues/313#issuecomment-5898628226). A measurement is an event: it stays true of the run that made it, and a newer image may differ. Re-measure before relying on it.

## Detection

The guest can't see its own image digest (CannObserv/broker#65, 2026-09-25), and `ssh exe.dev ls --json` names every image `boldsoftware/exeuntu`, with no tag. What the guest can read is `/exe.dev/etc/image.conf`, the image's OCI config. All 13 cohort hosts read on 2026-10-01 have it, the Feb-2026 images included (#346). Its labels give:
- the build's time, `org.opencontainers.image.created`;
- its commit, `org.opencontainers.image.revision`;
- its channel, `org.opencontainers.image.version`: `main` on 11 hosts, `nightly` on 2.

The probe reports the three labels in `environment.image_conf` (#388), and the image's `source` and `ref.name` beside them (#486), each null where the file lacks it or can't be read. It still detects the image by markers, since `image.conf` comes with the platform's `/exe.dev/` and an offline tree of the image has none. It reads each marker on its own, and names the profile and the generation in `environment.profile`.

The platform's exist only on an exe.dev VM:
- the kernel's `init=/exe.dev/bin/exe-init` in `/proc/cmdline`;
- `/exe.dev/`, which the platform supplies at boot. The image doesn't carry it. `/exe.dev/etc/init-style` (it reads `metadata`) appears from the May-2026 image on, and `/exe.dev/etc/shelley-version` from the August one;
- a platform kernel (the 6.12 series in the round), with no installed `linux-image-*` package. It can change at any reboot ([below](#update-channels)).

The image's are in any tree of it, so they're all an offline read sees. Their dates come from [boldsoftware/exeuntu](https://github.com/boldsoftware/exeuntu)'s history, read 2026-10-01:
- the `exedev` account, named "exe.dev user", and `/usr/local/bin/init`, the init wrapper that names the image: since its import (`6f88f30`, 2026-01-22);
- `exe-setup.service`: since `6d610ee`, 2026-03-26;
- `/usr/local/bin/exeuntu`: since `f292b54`, 2026-06-12.

The image built from `1b74aabd` (2026-09-29), read offline and booted on 2026-10-01, had every image marker and no `/exe.dev/`, and the probe named it `newer`.

## Two image generations

The round met two generations. The probe reports which one it's on, because the checks differ. The image's history dates them: a Feb-2026 image predates `exe-setup.service` (2026-03-26), and a newer one has both it and the `exeuntu` binary (2026-06-12). The probe calls them `feb-2026` and `newer`, and dates a host only by the image's markers.

| | Feb-2026 images | Newer images |
|---|---|---|
| Hosts | power-map, address-validator, wslcb-licensing-tracker | broker, archiver, notifier, replicator, watcher |
| `exe-setup.service` | none, and no `/exe.dev/setup` | present; re-runs the creation-time script on every boot |
| Journal | **volatile**: `systemd-journal-flush.service` is masked, so `/var/log/journal` stays empty despite `Storage=persistent` | persistent |
| `/tmp` at boot | emptied, by Ubuntu's `D` rule | kept, on every image built from 2026-08-25 the cohort runs ([below](#tmp-and-vartmp)) |

Not every row was read on every host. For the newer images, the unit's presence comes from all five hosts, but its re-run on every boot was counted on replicator and watcher only. notifier's failed on every boot, which is consistent with it. The journal row comes from notifier, replicator and watcher. For the Feb-2026 images, the journal row comes from all three. The `/tmp` row comes from 13 hosts (#346, 2026-10-01). address-validator and wslcb-licensing-tracker have since moved to the guestd layout ([below](#exe-inits-layout-is-a-separate-axis)). Their disks survived, so their markers probably didn't change; since then only the journal has been re-read, persistent on both by their hosts' own earlier change.

usa-wa's image (May 2026) sat between the two: it has `exe-setup.service` but no `exeuntu` (CannObserv/usa-wa#430). The probe calls it `may-2026`. Detect each marker on its own rather than inferring one from another.

On a volatile journal the reboot erases everything before it. That's how address-validator lost 51 days (CannObserv/address-validator#241, 2026-09-29), and wslcb 10 (CannObserv/wslcb-licensing-tracker#186). Copy the journal as the last step of the reboot chain ([reboot-and-record.md](../reboot-and-record.md)).

### `exe-init`'s layout is a separate axis

Read across 13 cohort hosts on 2026-10-01 (#346):

| Layout | Seen on, 2026-10-01 | Resident | A session's parent |
|---|---|---|---|
| init only | the Feb and Mar 2026 images, and one Apr 2026 | nothing: `exe-init` runs as `init=`, execs exeuntu's `/usr/local/bin/init`, which execs systemd | `sshd-session`, under exe.dev's own `/exe.dev/bin/sshd` |
| op-ssh + memd | usa-wa's, May 2026 | `exe-init op-ssh` and `exe-init memd`; no `exe-scroll` | `sshd-session`, under exe.dev's `sshd` |
| guestd | the images from 2026-08-25 | `exe-init guestd`, with `exe-scroll` | `exe-init`, until the session is reparented to PID 1 |

The April image has `exe-setup.service`, so its markers date it `may-2026`, but its layout is init-only: the layout doesn't follow the generation. Nor does it stay put: exe.dev can replace the build in place, and it has moved two Feb-2026 hosts, address-validator and wslcb-licensing-tracker, from init-only to guestd ([Sessions and OOM](#sessions-and-oom)). So the probe reads it from what's resident, in `environment.exe_init` (#388): `guestd`, `op-ssh+memd` or `init-only`, with each resident `exe-init`'s role. Resident means root's process running `/exe.dev/bin/exe-init` with a role, so the `exe-init --version` below doesn't count. A role it doesn't know is `unknown`, and so is an `exe` link root can't read, or a `/proc` that hides PID 1, since it would hide `exe-init` too. exe.dev's `sshd` and a resident `exe-init` read adj -1000 on every host. What a session reads is under [Sessions and OOM](#sessions-and-oom).

`exe-init --version` prints `exe-init version <build>`. Where it prints `next-dev (HEAD) linux/amd64` (two Feb-2026 hosts on 2026-10-01, both since moved to guestd) or `unknown` (one guestd host), the version names no build, so hash the binary: `14fd603` is `6403375d…` (#313).

## Update channels

| Channel | State on the image | Owner |
|---|---|---|
| apt (Ubuntu archive + security) | **off**: 5 units are masked, `apt-daily.timer`, `apt-daily-upgrade.timer`, `unattended-upgrades.service` and both `update-notifier` timers. That holds on all 13 cohort hosts read, usa-wa's May image included, and every mask predates its VM, so each came with the image (#346, 2026-10-01). So do exeuntu `main` at `ae8be4d` (#313, 2026-09-24) and the image built from `1b74aabd` (read 2026-10-01) | the host's run ([policy.md](../policy.md)) |
| `APT::Periodic::Enable` | **0**, from `/etc/apt/apt.conf.d/docker-disable-periodic-update`, a Docker-base-image file. It makes the timers no-ops even when they're unmasked (CannObserv/archiver#278). A policy that turns them on must set `"1"` in a file sorting after it. | image |
| Kernel | the platform's; no guest kernel, so a kernel never decides a reboot. **It can change at any reboot, in-guest ones included:** host 6, co-status, notifier and co-processor each came back on a newer build, with the image unchanged (2026-10-20 to 10-26). `markers.kernel` holds only for the boot it's read on | platform |
| `exeuntu update` | the agent binaries the image ships under `/usr/local/bin` | image / platform |
| Third-party apt | NodeSource or Tailscale on some hosts; not on others | per origin ([policy.md](../policy.md)) |
| Outside apt | `uv`, `claude`, `codex`, `gh`, `shelley`, container images, repo-installed pins | image, or the repo that installed it |

**Tailscale**, where a host has it: its lane, its security bulletins, its own auto-update, what an upgrade's tailnet drop costs, and its apt pins are in [exe-dev-tailscale.md](exe-dev-tailscale.md).

`20auto-upgrades` may say `1`/`1` while all of the above holds. Read the effective value with `apt-config shell E APT::Periodic::Enable`, never the file.

## Packages that restart their own services

The needrestart drop-in (`$nrconf{restart} = 'l';`) governs needrestart's apt hook only. Maintainer scripts restart what they like. Measured across the round:

| Package | Behaviour | Hosts |
|---|---|---|
| `postgresql-16` | stops and starts its cluster; 1.46–2.8 s down, no `redo starts` | every Postgres host that took it |
| `containerd` | restarts itself; containers survive on their shims | 3 of 4 (not power-map) |
| `docker.io` | **does not** restart dockerd (debconf `docker.io/restart` is false when noninteractive); the old daemon runs until a restart or reboot | 4 of 4 |
| `polkit` | restarts itself | 3 of 4 (not watcher) |
| `libc6` / `systemd` | PID 1 re-executes itself, so `pid1_deleted_maps` reads 0 and needrestart's list decides | replicator, watcher, address-validator, wslcb, co-processor (2026-11-24). Not on `libc6` without `systemd` ([broker, 2026-12-24](../process-log/2026/2026-12-24-broker.md)) |
| `systemd` | the user manager re-executes, and journald and timesyncd restart | wslcb. Not on address-validator: needrestart still listed both after the apply. |
| `redis-server` | restarts the server from its postinst on upgrade (read in noble's package, 2026-09-30); not measured in the round | — |
| `tailscale` | restarts `tailscaled` from its postinst (`deb-systemd-invoke restart 'tailscaled.service'`), whatever needrestart's mode. needrestart in list mode then reported nothing to restart: the restart had happened already (#432) | co-provisioner, co-processor, co-status, co-index, usa-wa |
| `packagekit` | D-Bus-activated, not restarted. apt's hooks start packagekitd, a dry run's too, and needrestart can list it after a bulk. It quits after 5 idle minutes (306 s in a container), so read needrestart again before deciding from it (#928) | co-index, one reading (2026-12-29) |

A data store needs a restart when its processes map a library in the set (`libc6`, `libssl3t64`, `libxml2`, `libsystemd0`), **even if its own package isn't in the set** (watcher, address-validator, wslcb).

`noble-security` shipped major bumps in the round: docker.io 28→29 and containerd 1.7→2.2. With no `/etc/containerd/config.toml` there was nothing to migrate (CannObserv/power-map#574).

## Package removals during a security apply

u-u's `Remove-New-Unused-Dependencies` removed packages the upgrade left unused: `libde265-0` and `libheif-plugin-libde265`, on both Feb-2026 hosts that measured it (address-validator, wslcb). They count in the dry run's selection. Record removals apart from upgrades.

## `/tmp` and `/var/tmp`

**Whether the boot empties `/tmp` depends on the image, not the package.**
- noble's systemd ships `D /tmp 1777 root root 30d`, and `systemd-tmpfiles-setup.service` runs `--create --remove --boot`. Under that rule the boot empties `/tmp` (read in the package, 2026-09-29; measured on wslcb).
- exeuntu overrides it since `120bf12` (2026-07-17) with `/etc/tmpfiles.d/tmp.conf`, which reads `d /tmp 1777 root root 30d`. Lowercase `d` keeps the 30-day age cleanup, but empties nothing at boot. On an image built 2026-09-29, a marker in `/tmp` survived a platform restart and an in-guest reboot, with the same systemd (#346).
- Across 13 cohort hosts on 2026-10-01, the 8 on images built from 2026-08-25 had `d`, and the 5 built from February to May had `D`.

The probe reads the effective rule as `environment.tmp`: the rule, its file, `cleared_at_boot`, and what's staged. `reboot-chain.sh` lists what's staged only where the boot empties it (#355). By hand: `systemd-tmpfiles --cat-config | grep -E '[[:space:]]/tmp[[:space:]]'`. `/var/tmp` isn't emptied at boot under either rule.

## Provisioning leftovers: `exe-setup.service`

- `ConditionPathExists=/exe.dev/setup`, `User=exedev`. Its cleanup is an `ExecStartPost=` `rm`, which runs only if `ExecStart` succeeded. So a failing script leaves itself, and any secret in it, on disk (CannObserv/notifier#93, 2026-09-28).
- **The platform delivers the creation-time script again on every boot.** On replicator it ran 5 of 5 in-guest reboots and 1 of 1 platform reset (CannObserv/replicator#122). On watcher it ran 4 of 4 (CannObserv/watcher#331). On a VM created 2026-09-30 it ran 3 of 3: at first boot, after a platform restart, and after an in-guest reboot (#346). exe.dev's docs say it runs once, at first boot. The file is absent between boots, so an absent file isn't evidence of cleanup.
- **A variable set with `new --env` doesn't reach the script** (#346). It's in PID 1's environment, `/exe.dev/etc/env` and `/etc/profile.d/exe-env.sh`, which only login shells read, but not in `exe-setup.service`'s.
- A VM created without a script has nothing to deliver ("condition unmet"). A Feb-2026 image has no consumer at all.
- **Contain it in place, root's alone** (CannObserv/notifier#99, verified across an in-guest reboot on 2026-10-02):

  ```
  sudo systemctl disable exe-setup.service
  sudo systemctl reset-failed exe-setup.service
  sudo chmod 600 /exe.dev/setup                 # never print it
  ```

  At 0600 and owned by root, `exedev` can't read the script, so even a re-enabled unit fails at exec without running it. After the reboot, the unit hadn't started, and the file was still `600 root:root`, with the same inode and mtime: the platform left it alone. **Don't shred it**: with the unit disabled, the next boot delivers it again at 0755, and nothing then makes it 0600. **Don't run `systemctl preset` or `preset-all`**: the unit's preset is `enabled`. The probe reads this state as `contained`, not a finding.
- **The remedy that lasts is revoking the key.** Shredding the file removes only the current copy. Asking the platform to clear its stored script is an open question. The probe can't see a revocation, so the owner records it in the knob, `exception setup-script:redelivered <review-by> <reason>`. Otherwise a remedied host reports the same finding on every run (#352).

## Clean-shutdown and boot evidence

- **PID 1 logs to the journal only until the first reload** (#684). A boot runs on exe-init's `--log-target=syslog`, read as `journal`. The first daemon-reload, which every apply makes, applies the image's `LogTarget=console` (a re-exec restores argv's), unless a later drop-in sets the journal. wslcb-licensing-tracker's host lost PID 1's lines from 2026-11-12 to 11-18 that way (measured [2026-11-20](../process-log/2026/2026-11-20-wslcb-licensing-tracker.md)). PID 1's lines are evidence where present; otherwise use:
  - the service's own stop line;
  - journald's `Journal stopped`, where the journal is persistent;
  - the data store's own log (Postgres: `CHECKPOINT` → `fast shutdown request` → `database system is shut down`);
  - no EXT4 orphan recovery at the next boot;
  - on a volatile journal, the copy the reboot chain took.
- **A service's first start** shows in its `InactiveEnterTimestamp`, not the journal: unset, the unit never stopped or failed after it started. `NRestarts` doesn't count a start by hand.
- **A platform restart or resize is a hard reset.** replicator's resize left no stop line and forced orphan recovery. On an image built 2026-09-29, both platform restarts left `EXT4-fs (vda): recovery complete`, journald reported its files corrupted or uncleanly shut down, and each restart gave the VM a new MAC address (#346). Reboot in-guest only.
- `who -b` was wrong on three hosts. Read `/proc/stat` btime.

## `ssh exe.dev cp` is not a pre-patch snapshot

A copy of the whole VM looks like a rollback point. Measured on two throwaway VMs on 2026-09-30, it's a second live host (#346):
- **The copy takes** the whole disk as it stood when `cp` ran, the `/exe.dev/bin` base and `image.conf`, the `--env` variables, and the VM's tags, size and region. **Its enabled units start at its first boot.** `/var/lib/tailscale` is on the disk, so a copy would join the tailnet as the source's node (inferred, not tested).
- **It changes** the hostname and `/etc/hosts`, `/etc/machine-id` (so its journal starts fresh), exe.dev's host key and `authorized_keys`, and the MAC. The private IP is the same, behind each VM's own NAT. The stored setup script never ran on the copy, over 3 boots.
- **The source isn't paused:** a 1-second ticker on it showed no gap, and `cp` returned in 0.7 s. The copy's first boot needed no ext4 recovery, in one sample.

So a copy isn't the recovery point: that's the data store's own ([run.md](../run.md)). Don't copy a host whose units touch shared state, such as a bus, a bucket or a tailnet name, unless those units are guarded, for example with `ConditionHost=<vm-name>`. The copy's new hostname then keeps a guarded unit down.

## Sessions and OOM

- **On the affected `exe-init` builds, agent sessions start at `oom_score_adj` -1000** (CannObserv/notifier#88; the platform confirmed some builds do this, CannObserv/wslcb-licensing-tracker#182). Neither the kernel nor earlyoom will kill them there, so under pressure a production service goes first. Fixed builds start them at 0, so read the chain rather than assume either.
- **`exe-init` itself stays at -1000**, as the platform's agent. Its fixed build starts each session's processes at 0: on co-replicator on 2026-10-06, every process the session owned read 0 under an `exe-init` at -1000 (CannObserv/replicator#125, #131), and so did address-validator's under `exe-init guestd` on 2026-12-09 (CannObserv/address-validator#465; build `82ea4a7` per #752). So the probe's session minimum stops below `exe-init`, whose adj it reports apart, as `platform_agent` (#353). On the older layouts the session's parent is `sshd-session`, under exe.dev's `sshd` at -1000 on every build. There the session follows `sshd-session`, which read 0 on builds `7f05521` and `b862c44` and -1000 on `2275ca7` and `next-dev` (#346, 13 hosts, 2026-10-01). So the probe stops at `sshd` too.
- **exe.dev can move a host to another `exe-init` build and layout with no operator action.** On 2026-12-08 it replaced address-validator's `exe-init` and `exe-get` and power-cycled the VM, uncleanly: the journal read "uncleanly shut down" and Postgres ran crash recovery. The VM came back on the guestd layout, with sessions at 0 where its `next-dev` build had them at -1000 (CannObserv/address-validator#465, #752). wslcb-licensing-tracker moved between 2026-11-20 (sessions at -1000) and 2026-12-22 (0, under guestd); the day wasn't measured (#833). A pinned premise test is what catches it.
- **Run an apply at adj 0**: `choom -n 0 -- …`. Don't use a hard memory cap: a kill mid-dpkg is worse than the risk it covers. A dry run peaked at 261–268 MiB in the round.
- **A session's path to PID 1 changes over its life.** A long-lived VS Code server is reparented to PID 1 through an `sh`, so a host test that looks for `exe-init` or `sshd` as the parent skips and reads green (CannObserv/watcher#333, CannObserv/address-validator#236). Read the adj of every process up the chain directly.

## Other facts

- `docker-clean` empties apt's `.deb` cache after every dpkg run, so a bulk keeps its own ([downloads-and-space.md](../downloads-and-space.md)), and a rollback fetches the recorded version from snapshot.ubuntu.com.
- The ingress is exe.dev's own `sshd` in `init.scope`. `ssh.service` is disabled and `ssh.socket` masked, so an openssh-server upgrade touches nothing live (power-map, address-validator, wslcb, #313). On the two hosts moved to guestd, sessions come in under `exe-init guestd` instead (CannObserv/address-validator#465, #833).
- **Every exeuntu image read for it so far, Feb-2026 and `may-2026`, deletes `fwupd`'s conffile `/etc/update-motd.d/85-fwupd`,** and masks its three units, `fwupd.service`, `fwupd-refresh.service` and `fwupd-refresh.timer`, at the image's build. When a new `fwupd` changes that conffile, unattended-upgrade passes it over at a conffile prompt and exits 1, though dpkg itself would keep the deletion without asking. Read with the trap:
  - the Feb-2026 image, on wslcb, 2026-10-07: the image's fwupd installed, a major-version upgrade pending in `-updates`, the masks dated 2026-02-06 (CannObserv/wslcb-licensing-tracker#192, CannObserv/wslcb-licensing-tracker#193);
  - `may-2026`, on usa-wa, 2026-10-14: a later build of the same series installed, the same upgrade pending, the masks dated May 23 (CannObserv/usa-wa#497, #392);
  - `may-2026`, on host 6, 2026-10-20: the same exit at the same conffile (#460);
  - the Feb-2026 image, on address-validator, 2026-11-06: the Feb-2026 image's build installed, the same upgrade pending (#582).

  The probe's `dry-run:conffile:fwupd` catches it on any image: it reads the dry run, not the generation. On host 6's newer-generation VM, 2026-10-26, fwupd wasn't pending, so the dry run couldn't show the trap either way (#489). Hosts held it, as `exception held:fwupd`, or purged it: it's a prune candidate on a VM with no firmware of its own (CannObserv/wslcb-licensing-tracker#193, CannObserv/usa-wa#497). Both purges ran by hand; `prune-plan.sh --component apt:fwupd --take-orphans` plans one now ([pruning.md](../pruning.md#any-other-apt-package)). **A hold doesn't move with the host:** on host 6's new VM, `apt-mark showhold` was empty while the knob still declared `held:fwupd`, and the probe raised nothing, since fwupd wasn't pending (#489).

  **On every exeuntu image read so far, every `/etc/update-motd.d/*` conffile is absent:** 11 besides fwupd's, across `base-files` (3), `overlayroot`, `ubuntu-pro-client`, `ubuntu-release-upgrader-core`, `unattended-upgrades` and `update-notifier-common` (4), read with `dpkg-query -W -f='${Conffiles}'`:
  - the Feb-2026 image, on address-validator, 2026-11-06 (#582);
  - a 2026-09-23 build with `may-2026` markers, on co-status, 2026-11-17: 12 registered, fwupd's among them, and `/etc/update-motd.d` empty (CannObserv/status#111, #676). Only co-status was read for this generation.

  Any of the seven packages whose new version changes its motd script hits the same prompt, `dry-run:conffile:<pkg>`, with #582's remedy below.

  **A `--force-confmiss` reinstall must name the installed build, and the conffile restore needs no package operation** ([policy.md](../policy.md#exceptions)). On address-validator, `apt-cache policy fwupd` listed the installed build from `/var/lib/dpkg/status` alone, and an unnamed reinstall resolved to a three-package upgrade (#582). The restore worked: the build's `.deb` came from snapshot.ubuntu.com, at `/ubuntu/20260301T000000Z/pool/main/f/fwupd/fwupd_<the installed build>_amd64.deb`, the file `./etc/update-motd.d/85-fwupd`, with md5 `ded254e0…` (matching the snapshot `.deb`, 2026-11-07), installed `-o root -g root -m 0755`. The dry run then exited 0, and the bulk replaced the unmodified conffile without asking (CannObserv/address-validator#311).
- nginx ships with the image, disabled, and was in the security set on six hosts: patched for nothing. A dormant-component candidate ([policy.md](../policy.md)).
- **Docker is socket-activated:** the image disables `docker.service` and enables `docker.socket`, so the first `docker` call starts dockerd (read in the image built from `1b74aabd`, 2026-10-01). Don't ask an idle Docker anything you'd want to read as idle. And a restart policy does nothing at boot: a container with `unless-stopped` stayed down after a reboot until dockerd was started, which is why power-map's qdrant waited for first use. A host whose containers must come back by themselves needs `docker.service` enabled, the owner's change.

## What belongs to the image owner

These are image findings, not host findings. They go to the repo the knob's `image-owner` line names ([knob.md](../knob.md)), not to each host. With no such line, they're reported and nothing is proposed:

1. the masked apt timers and `Periodic::Enable "0"`;
2. the volatile journal on the Feb-2026 images;
3. the setup script re-delivered on every boot;
4. `exe-init` builds that start sessions at -1000.
