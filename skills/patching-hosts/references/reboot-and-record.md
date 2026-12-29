# The run, continued: the reboot and the record

[run.md](run.md)'s steps 1 to 3 come first: the approvals, the gate, the recovery point and the apply.

## 4. The reboot decision

After the last step:
- `sudo needrestart -b -r l`;
- `sudo grep -c '(deleted)' /proc/1/maps`;
- `/var/run/reboot-required` and its `.pkgs`.

`/proc/<pid>/maps` of another user's process needs root: without `sudo` it's "Permission denied", and a read that failed is `unknown`, never 0.

Reboot when any of them calls for it: dbus, logind, `user@`, a data store, PID 1 mapping deleted libraries, or a pending kernel (needrestart's `NEEDRESTART-KSTA` of 2 or 3). **On exe.dev, never decide from a kernel:** there's no guest kernel, so its kernel lines mean nothing ([the profile](environments/exe-dev-exeuntu.md#update-channels)). PID 1 re-executing itself during the apply (it did on most hosts) doesn't mean no reboot: `pid1_deleted_maps` then reads 0, while dbus, logind and polkit still map the old `libsystemd0` (co-processor, 2026-11-24).

**A `service` still on a replaced binary** is each step's `stale_binary` (#699): a process in its cgroup reads `/proc/<pid>/exe` ending ` (deleted)`, not a memfd or the like needrestart passes over. A postinst that restarts nothing leaves it there, as with a unit an installer subcommand wrote outside the package's files (`cloudflared service install`). The step stays `verdict.ok`, and `verdict.not_in_effect` says the update hasn't taken effect. Restart the unit with the owner's approval, or reboot. It needs no reboot on its own.

## 5. The reboot chain

Run it detached, as a 0700 root script, so the operator's disconnect can't cut it off. `reboot-chain.sh --run <dir>` prints the chain for the owner to read; with `--approve` it writes it into the run's directory, with its log and the journal copy beside it, and launches it:

```
sudo systemd-run --unit=patching-hosts-reboot-<utc> --on-active=120 --timer-property=AccuracySec=1s <dir>/reboot-chain.sh
```

`AccuracySec=1s` matters: by default the transient timer fired 41 s late (CannObserv/wslcb-licensing-tracker#184). The script's steps:

1. **The gate** again: no package manager is running, since a reboot then could cut dpkg off mid-run, and every `inflight` is 0, run as the non-root user recorded when the chain was written (`runuser -u <user> --`), never as root. While it reads busy, it reads it again each second, logging each busy read, for up to 60 s, which the launch's span includes: a short oneshot is waited out, a long one isn't overridden. Then it aborts: an aborted chain stopped nothing, and `reboot-chain.sh` launches it again once the gate would pass. The script shows each knob command verbatim, so the owner approves exactly what runs ([knob.md](knob.md)).
2. Stop each `restarter`, then each `service`. A timer with `Requires=` on the service stops with it anyway.
3. Checkpoint, then stop each data store. Postgres: `sudo -u postgres psql -c CHECKPOINT`. Redis: `systemctl stop` saves the RDB file where save points are set, and fsyncs the AOF under `appendonly yes`; with neither, `SAVE` first ([datastores.md](datastores.md#the-chains-stop)). Qdrant: no checkpoint, since its container's `docker stop` is its clean shutdown.
4. `journalctl --sync`, then log which journal directory journald has open: `/etc/machine-id` can already hold the ID the next boot writes under (#822).
5. **Copy the volatile journal, last**, so it holds every stop line. This copy is the only record of the shutdown:

   ```
   install -d -m 700 <run>/journal/_run_log_journal
   cp -a /run/log/journal/. <run>/journal/_run_log_journal/
   chmod -R go-rwx <run>/journal/_run_log_journal
   journalctl -D <run>/journal/_run_log_journal -n 5                   # the read-back
   ```

   That's where `reboot-chain.sh` puts it, and where `probe.sh --post-boot` looks for it (#356). It copies a source only where it fits, its `du -sk` plus the space gate's 128 MiB ([downloads-and-space.md](downloads-and-space.md)) within the free space under `<run>/journal` (#390). Otherwise, or where either can't be read, the chain logs why and copies nothing of it, and it removes a copy that fails part-way: a partial one would fill the disk the host boots from. One copied whole but not read back is kept, and logged so.

   `cp -a` alone keeps the source's `systemd-journal` group and its 2755 mode, so the copy would stay readable by that group. A journal can hold secrets: archiver's setup-script key was in its journal. The copy is a recovery-point file, so it gets a stated retention ([recovery-point.md](recovery-point.md)). A persistent journal, in `/var/log/journal`, survives the boot, so it isn't copied: a copy of one, up to journald's 4 GiB cap, would land on the disk the data stores boot from.
6. `sync`, then `systemctl reboot`. **In-guest only**: a platform restart is a hard reset.

Before launching:
- post the post-boot checklist in the record;
- list anything staged under `/tmp`, where the boot empties it. `reboot-chain.sh` reads the tmpfiles rule: under a `d` rule, as on the exeuntu images since 2026-07-17, the boot keeps `/tmp`, and nothing is listed (#355). Elsewhere its NEXT says how many paths the boot empties, or may: read that out before 3(b), since `tmp_staged` alone went unread on power-map (#680).

**Once the fire time has passed, read the outcome**, rather than wait for the session to drop: the launch returns once the timer is set. Its NEXT gives the time and the command, `sudo tail -n 5 <run>/reboot-chain.log` (`launched.outcome`). co-status's chain fired into a 60 s sweep, aborted, and nobody knew for 70 minutes (#646).

**Work that starts inside the delay aborts the chain**, since the launch's gate and the chain's are `--delay` apart. On co-index a client began indexing 78 s into the default 120 s (#900). So where the knob has an `inflight` line, NEXT names `--delay`, before 3(b) too, which covers the delay: a shorter one suits a host whose clients start work at any time.

If the reboot slips out of the window, say so, and redo the gate and the quiet-hour check.

## 6. After the boot

`probe.sh --post-boot` takes these checks, and each one that fails is a finding. The downtime, and any `Persistent=` catch-up, are left to you.

**It waits for the host to finish starting first** (#932). A unit can be `active` seconds before it answers: a `Type=simple` one always can, and so can one that runs `docker run`. address-validator's API listened 6 s after systemd called it started, the probe came in between, and a healthy host read as failed. So, in this order:
1. it asks every `health` line once a second until all pass twice in a row, for up to `--health-within` seconds (default 300), as `apply.sh` does after a held step;
2. each Qdrant, then each Redis, is asked until it has loaded, within what's left of that limit, and at least once;
3. every other check is taken once, so a unit that came up meanwhile passes, and one that died doesn't;
4. the `recovery` lines run last, once each, and only where the `health` lines passed. Otherwise each reads `null`: it writes a real row, so it's never retried.

`post_boot_wait` gives the wait's `seconds`, its `polls` and the limit. The seconds count from the probe's start, not from the stop, so they're part of the downtime, not all of it. **What no `health` line covers isn't waited for:** a `service`, `restarter` or container still starting then reads as failed. So give each service that callers use a line. A host with `recovery` lines and no `health` line has nothing to wait for, and they run at once.

- **A clean shutdown:** the data store's own log, no EXT4 orphan recovery, and the journal's record. For Postgres: `database system was shut down at …` and no `redo starts`; for Redis, `ready to exit, bye bye`. A volatile journal's record is the chain's copy in `<run>/journal`: `--post-boot --run <dir>` names the run, and without it the newest `/var/backups/patching-hosts-<UTC>` is read. A persistent journal's is `Journal stopped` among the previous boot's last lines, and PID 1's own shutdown lines where they're present: their absence says nothing (#684). Where the machine ID changed since, `-b -1` finds no previous boot, so `--post-boot` reads the directory the chain logged, or else one that ends within an hour before this boot, and says which (#822).
- **Each `service`:**
  - `NRestarts` and **the first start's result**, not just `is-active`. address-validator's first start failed on a dependency that wasn't ready yet (CannObserv/address-validator#239). A start by hand after a failure leaves `NRestarts` at 0, so read `InactiveEnterTimestamp`: unset, the unit never stopped or failed after it started. Set, only PID 1's lines in the journal tell a failure from a stop by hand;
  - **its ordering**: `systemd-analyze critical-chain <service>` includes its data store, and the unit has `After=` on it. wslcb's first start succeeded by luck, until `After=postgresql.service` made it configured. Don't add `Wants=`: it would start a cluster an operator stopped on purpose.
- **Each Redis**, from its own log: a clean shutdown before the boot, then a load and a ready. **Each Qdrant** against its recovery point's counts. Each also after a held step that restarted it ([datastores.md](datastores.md)).
- **Each `restarter`** is active.
- **The timers** are scheduled. Record any `Persistent=` catch-up, and whether any run was cut off: `Persistent=` catches up a run *missed* while down, not one *killed* part-way.
- **needrestart is clean**, `sudo grep -c '(deleted)' /proc/1/maps` reads 0, and `reboot-required` is gone.
- **The session adj, read directly** up the chain to PID 1. Never trust a test that can skip. The knob's `exception session:adj` covers `post-boot:session-adj` too (#581).
- **Containers are back.** On power-map, qdrant waited for first use despite `unless-stopped`. On wslcb, with `docker.service` enabled, both came back at boot. The difference is `docker.service`: disabled, nothing starts dockerd at boot, so no restart policy runs until something asks Docker through `docker.socket` (measured in the exeuntu image, 2026-10-01). Check before the reboot whether it's enabled, and after it, start by hand what should be back. The probe reads the containers from disk while dockerd is down, and fails the check for each one a restart policy should have brought back.
- **The downtime**, from the stop line or the last request to the first good response.
- **Every `health` check passes**, so does each `recovery` line (#423), and `systemctl --failed` is empty.

**Its knob is the run's copy.** The first step given `--config` keeps the knob it read in the run's directory as `knob-<its sha256's first 12>`, root's at 600, and records the path and sha256 as `knob_copy`. The chain's NEXT names the copy, since a scratch copy under `/tmp` went with watcher's boot (#681). A knob changed between steps, as a fresh one-off window is, is kept beside the earlier one and named, never refused; so is a file edited after a step read it, and a run's copy a step without `--config` didn't run under. The scripts read a knob the caller can't through `sudo -n`; one root can't read, or finds no file at, is an error, never the defaults.

## 7. The record

**Take the after reading last, in every run, whether it rebooted or not:** `probe.sh --refresh-into <dir> --run <the run's directory>`. `--run` names the run it belongs to: without it, the reading reads no run's records. **A late after reading is read by its split** (#721, [pending-set.md](pending-set.md)): the done-when "nothing pending after a fresh refresh" reads `by_class.left_by_run` as 0, and `published_since` is no failure of the run, but what the next run takes, which `since_run.notice` counts. The record gives both, and each class's own count as the probe reads it. **A finding `unjudged` names isn't resolved** (#906): give it beside the count of findings, as not read. It's the only probe that reads the language class: `--post-boot`, `--dry-run-into` alone, `--no-language` (#702) and `apply.sh`'s probe after each step leave it in `not_read`, so the after reading never takes `--no-language`. It takes no `--lane`, which scopes only a dry run: one passed is ignored with a warning (#593). A class in `not_read`, or a tree not audited (`audited: false`, `lockfile: null` among them), is recorded as *no read*, never as 0. A run that found nothing pending writes the marker the next probe dates it by, or reads as a missed window ([run.md](run.md#a-run-with-nothing-pending), #592).

Post the before and after readings where the knob's `records` says:
- counts;
- times and RSS;
- restarts by maintainer scripts;
- auto-removals;
- the downtime;
- what's left pending, by class ([policy.md](policy.md)), language dependencies included;
- the skill's commit: one where every step and reading ran the same, and each where they differ, from the run's `skill-commits` and each reading's `probe.skill` (#720). Ship the scripts to a host with no checkout by `git archive <commit> skills/patching-hosts`, which writes the commit in; `<commit>:<path>` doesn't, and reads as null (#821). A host's bump can land inside a run, at the reconnect after a reboot: `probe.skill.notice` then gives the range as `git -C <the skill's checkout> log`, from any directory, which tells a finding the skill turned on from one the host caused;
- for each tree with a repo as its owner, that repo's own update mechanism: an audit gate in CI, and whether its bot is working, not just configured. A config alone reads "on" while the bot is silent behind a full PR limit, as notifier's was for five weeks (#366), or while the dependency graph is off and no advisory opens a PR (CannObserv/notifier#140). `adopting-dependabot`'s `check-dependabot.sh --repo <owner/name>` reads both; read a Renovate config by hand.

A record that lists pending security updates is published only after they're applied, and gives counts and families, not versions. The language advisories' `ids` and `fixed_in` follow the same rule: a public record gives each tree's counts and "fix available" or "no fix", and names the IDs and versions only once the fix has shipped on the host, or in the repo's own private tracking (#594).
