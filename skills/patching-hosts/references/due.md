# The patch-due check

A `scheduled` host is patched only when someone starts its run. #592 gave the probe the reading, `cadence:overdue`, but only a session runs the probe, and the session is what goes missing: CannObserv/broker missed six weekly windows between 2026-11-02 and 12-07, and only a coordinator's session-scoped wake-up saw them (CannObserv/broker#140). The patch-due check runs hourly from a unit, with no session, and checks in to a co-status monitor (#625). It never starts a run: the run stays the owner's, in the host's own session.

## What it reads

Each hour, `probe.sh --cadence-only`: the knob, the run directories and the two markers, `dpkg.log` where the cadence is overdue, and nothing else of apt, dpkg, needrestart or systemd ([readings.md](readings.md#what-updates-this-host)). It costs about 0.05 s and 11 MB (measured in `ubuntu:24.04`, 2026-12-14), against a full reading's 12.3 s and 105 MB (#486's measurement).

When a weekday or `#N` window has closed with nothing on record after it, or nothing is on record at all, the check takes **one full reading**, the daily report's own: `probe.sh --refresh-into <its temp dir> --no-language --report-facts`. It refreshes the lists into its temp dir, so a host whose apt timers are masked, as `scheduled` wants them, isn't read on stale lists. The reading says which week it was:

- **Quiet:** nothing a lane takes was pending and no reboot was due ([report.md](report.md#a-quiet-week)). The check writes the quiet marker, `/var/lib/patching-hosts-report/quiet-reading`, which the probe dates the last run by, and checks in `ok`. A marker that couldn't be written settles nothing: the body says so, and the next hour reads again. A host with no daily report needs no report for this.
- **Owed:** something a lane takes is pending, or a reboot is due: `missed`, or `no-run` with nothing on record. A `missed` body also names upgrades `dpkg.log` holds after the last run on record: a run whose directory was deleted whole reads as none (#829).
- **Unread:** the reading failed, or something it needs couldn't be read (the refresh, the simulation, needrestart, PID 1's maps): `unreadable`, and the next hour reads again.

What a reading settled is kept in `/var/lib/patching-hosts-due/settled`, keyed on the last run, the windows missed and the last window closed, so each closed window costs one reading, not one an hour, a host with no run on record included. A run, a marker or the next window closing changes the key.

**A reboot a standing line deferred** (`defer-reboot`, [executor.md](executor.md#a-run-with-nobody-present-627)) moves where the count starts: from the oldest run that deferred one since the host last booted, read from `/proc/stat`'s `btime`. So weekly standing bulks with the reboot still owed read `missed` once a window counts past that run, and the body says the reboot is owed and since when. A boot settles it.

There's **no grace**: the first check after a window closes (30 s after the hour) reads it, so a real miss alerts then, and a quiet week is settled then by the host's own reading, whether or not a report runs (the operator's call, 2026-12-14). Nothing reads GitHub: the run directories and the markers are the record.

## What it sends

One check-in an hour, in co-status's shape (status#51), as deploying-releases' drift check sends it: `status`, `variables`, and on an alert `metadata.fault`, its kind. Every check-in carries every variable, since the templates render under StrictUndefined: `kind`, `host`, `last_run`, `window` (the weekday and `#N` lines) and `body`.

| Kind | Status | When |
|---|---|---|
| `ok` | ok | within the cadence; a quiet week; or an excepted `cadence:overdue`, a freeze the owner declared (`exception cadence:overdue <review-by> <reason>`, [knob.md](knob.md)) |
| `due` | ok | a weekday or `#N` window is open that a run is due in: it would count toward `cadence:overdue` if it closed now, so a run within the period's floor before it leaves it not due. It asks nobody to run: it says so on the monitor (the operator's call, 2026-12-14, kept by #627: co-processor's hourly `due` on 2026-11-10 asked, and the window was still missed). CannObserv/processor#118's `due` alerted |
| `missed` | alert | a window closed with no run since, and something is owed |
| `no-run` | alert | nothing on record, and something is owed |
| `unreadable` | alert | a reading failed or couldn't be taken, or a miss when a run record couldn't be counted (dated past the clock, or a marker that isn't a stamp), since it may be the run that clears it; any other kind's body names such a record. Never `ok`, never silence |
| `knob` | alert | the posture isn't `scheduled`, or no weekday or `#N` window says when a run is due |
| `test` | alert | `--test-alert`, sent by hand, reading nothing |

A dated window never counts, as `cadence:overdue` never counts one; `cadence:off-window` is a line in the body, never an alert. The key reaches curl on stdin, from `$CREDENTIALS_DIRECTORY/status-checkin-key`. One attempt: the next hour is the retry, and a check-in co-status didn't take (exit 1) leaves the monitor's grace to turn the silence into *missing*. `--print` shows the check-in and sends nothing, and writes neither the marker nor the record.

## Turning it on

Every step that changes the host needs the owner's approval, given in the host's own session. The monitor request goes to another repo, so it needs that approval like any filing.

1. **The monitor**, on the host's co-status tenant, as [maintaining-host-disk](../../maintaining-host-disk/references/turning-on.md) requests its sensor's:

   | Field | Value |
   |---|---|
   | interval | 3600 |
   | grace | 5400 |
   | renotify | 3600 |
   | `title_template` | `{{ host }} patching: {{ kind }}` |
   | `body_template` | `{{ body }}` |
   | enabled | `false`, until step 6 |

   The faults are `missed`, `no-run`, `unreadable`, `knob` and `test`.
2. **The knob line**, in the host's exact section, committed, naming the monitor: `patch-due <monitor-id> [<key-file>] [<url>]` ([knob.md](knob.md)). The key file defaults to `/etc/patching-hosts/status-checkin.key`, the URL to the drift check's co-status base.
3. **The key**, the tenant's (keys are per tenant, status#48), root's and `0600`, put in with an editor so it never appears in a command line:

   ```bash
   sudo install -D -m 0600 -o root -g root /dev/null /etc/patching-hosts/status-checkin.key
   sudoedit /etc/patching-hosts/status-checkin.key
   ```
4. **The units:** `sudo bash "<install-due.sh>" --host <name>`. It refuses a host with no `patch-due` line, not `scheduled`, or with no weekday or `#N` window, never enables the timer, and prints `key_file_ok`. **Where to run it from:** the units keep that path.
   - **A host whose units run its checkout:** the deploy checkout. It refuses a linked worktree, whose removal would leave the units pointing at nothing.
   - **A host whose units run a release:** through the `live` link, with `--scripts-dir` ([below](#on-a-host-that-runs-releases)). From the checkout, the check would run code that was never deployed, as root, every hour.
5. **The first reading:** `sudo bash "<patch-due.sh>" --host <name> --print`. **A disabled monitor still pages on an alert** (found on CannObserv/processor#118): where it reads `missed` or `no-run`, run the catch-up first, in a dated window if need be ([knob.md](knob.md)).
6. **The first check-in, then the monitor, then the timer:** `sudo systemctl start patching-hosts-due.service`, and read `checked in ok (…): HTTP 202` in `sudo journalctl -u patching-hosts-due.service -n 5`. Then enable the monitor, then:

   ```bash
   sudo systemctl enable --now patching-hosts-due.timer
   ```

   **On a host up more than five minutes, that runs the check again at once** (#783): `OnBootSec=` is already past, so the timer elapses as it starts, and co-status gets a second check-in within a second of the enable. It's harmless, since a check-in is idempotent, but the newer journal line, the timer's run, is the one co-status holds. **After a catch-up that rebooted, there may be no second check-in:** on a host up less than five minutes, the timer's first run is `OnBootSec=`'s, five minutes after the boot (co-index, 2026-12-22).
7. **The rehearsal**, a real page; the next hourly check clears it:

   ```bash
   sudo systemd-run --wait --collect --pipe -u patching-hosts-due-rehearsal \
     -p LoadCredential=status-checkin-key:/etc/patching-hosts/status-checkin.key \
     /bin/bash <patch-due.sh> --host <name> --config <knob> --test-alert
   ```

   Success is `checked in alert (test): HTTP 202`, **on the terminal only**: `--pipe` sends the output to the caller, so no journal holds it. Copy the line into the record from there.

A host that runs a check of its own (CannObserv/processor#118) retires it onto this one in the same change that turns this one on, so the monitor hears one check.

## On a host that runs releases

Where [deploying-releases](../../deploying-releases/SKILL.md) lays the host out, both installers take the skill's own directory by way of the link ([#882](https://github.com/gregoryfoster/skills/issues/882)):

```bash
S=/srv/<p>/live/skills-vendor/gregoryfoster-skills/skills/patching-hosts/scripts
sudo bash "$S/install-due.sh" --host <name> --scripts-dir "$S" \
  --config /srv/<p>/live/.skills/patching-hosts
```

`--scripts-dir` goes into `ExecStart=` as given, so each deploy moves the script and the knob together, and `--check` with the same options stays clean until a release changes the templates. Without it, the unit names the one release behind the link, and has no script once that's pruned. A run that spans a deploy keeps to one release's files: each script resolves its own directory once, at the start.

**What the release must carry:** the skill's `scripts/` and `assets/`, since the installer runs from there too, and the knob. A committed knob is there already. `git archive` leaves a submodule's files out, so the build adds them, at the commit the release pins, in `scripts/deploy_hooks.sh`:

```bash
build_extra() {
  local vendor=skills-vendor/gregoryfoster-skills checkout pin
  checkout="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
  pin="$(git -C "$checkout" rev-parse "$sha:$vendor")"
  mkdir -p "$release/$vendor"
  git -C "$checkout/$vendor" archive "$pin" skills/patching-hosts | tar -x -C "$release/$vendor"
}
```

Then deploy, and only then install the units. If the drift check runs here, count `skills-vendor/gregoryfoster-skills` and `.skills/patching-hosts` in its `runtime_paths`: both now run. A rollback to a release built before this has no scripts, so the unit fails until the next deploy, and the monitor's grace says so.

**The link and everything on the way to it must be root's.** The unit runs as root whatever `live` leads to, so the installer refuses `--scripts-dir` when a directory or link on that path, or a script in it, belongs to anyone else or is writable by them. The deploy core holds `/srv/<p>` to the same.

## The units

`install-due.sh` renders `patching-hosts-due.service` and `.timer` from `assets/due/`, as `install-report.sh` renders the report's, and writes only on a difference. The service is a root `Type=oneshot` with the report's sandbox (`ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=yes`), `TimeoutStartSec=15min`, the key as `LoadCredential=status-checkin-key:`, and `StateDirectory=patching-hosts-report patching-hosts-due`: the quiet marker's directory, on a host with no report too, and the check's own. The timer is hourly at `:00:30`, to the second, and five minutes after a boot. `OnCalendar=` catches up no missed hour, having no `Persistent=`; an `OnBootSec=` already past when the timer starts, as at step 6's enable, elapses at once. A re-install after the skill moves rewrites only what changed: `--check` says what would, and exits 1 on any difference. Its `directives` names those that differ in each unit, `[]` when only comments do: that install can wait (#849).
