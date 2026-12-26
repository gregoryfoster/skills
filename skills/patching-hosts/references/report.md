# The daily report

A host reports a few facts about itself once a day, with no session: its pending set, its image, its kernel markers, Tailscale, its disk GC's hold and its runtimes. The cohort's inventory service takes the reading over the tailnet. Its executor plans nothing for a host whose newest reading is more than 36 hours old, so a host that stops reporting stops being patched ([#486](https://github.com/gregoryfoster/skills/issues/486)).

`scripts/report.sh` builds the reading and sends it. `scripts/install-report.sh` installs the units that run it daily. Nothing here turns the timer on: that's the owner's step.

## Setting it up on a host

The owner's steps, once:

1. **Bump the vendored skill first.** A knob older than this skill reads a `report` line as malformed, and a malformed line makes the host report-only for patching too.
2. **Add the knob line,** in the host's own `[host <name>]` section, or in the global lines of a one-host knob ([knob.md](knob.md)):

   ```
   report <vm> http://<service>:<port> /etc/patching-hosts/inventory-key [at HH:MM]
   ```

   `<vm>` is the VM's name as the service knows it, never read from `hostname`. `at HH:MM` is the timer's UTC time (#753): set it ahead of the executor's plan by the 5-minute delay plus the report's own run, which `TimeoutStartSec=15min` bounds: 20 minutes ahead is safe, and the plan reads a report minutes old, not up to a day.
3. **Install the units,** as root, from the repo's deploy checkout, never a linked worktree, which it refuses (#829): `sudo bash <install-report.sh> --host <name>`. On a host whose units run a release, run it through the link instead (#882), so the report runs what was deployed: `sudo bash "$S/install-report.sh" --host <name> --scripts-dir "$S" --config /srv/<p>/live/.skills/patching-hosts`, with `$S` the skill's `scripts/` under `/srv/<p>/live/`. The release must carry the skill's `scripts/` and `assets/`, and the knob: [due.md](due.md#on-a-host-that-runs-releases) has the build step. It prints JSON naming what it wrote, the timer's state and whether the key file is ready. It needs no key, and re-running it changes nothing that already matches.
4. **Put the key file in place:** root's, mode `0600`, at the path the line names. The service mints the key for `<vm>`; it never goes in the knob, an environment, argv or this repo.
5. **Send one by hand,** and read the answer: `sudo systemctl start patching-hosts-report.service; journalctl -u patching-hosts-report.service -n 20`. A failure is the unit's, so `systemctl --failed` shows it.
6. **Turn the timer on:** `sudo systemctl enable --now patching-hosts-report.timer`. With no `at`, it's `OnCalendar=daily`, `RandomizedDelaySec=1h`. With one, it's `OnCalendar=*-*-* HH:MM:00 UTC`, `RandomizedDelaySec=5min` and `FixedRandomDelay=yes`: each host's offset is the same every day, so its report starts by HH:MM+5. `FixedRandomDelay=` needs systemd 247; noble has 255. Both are `Persistent=true`.

`sudo bash <report.sh> --host <name> --print` prints the reading and sends nothing, with no key.

## What it sends

One JSON object, schema `1`, built key by key from values each checked against the contract: never filtered from the probe's JSON, which carries cmdlines, apt URIs and findings. The contract is the service's model as it states it on #486 ([issuecomment-7314948327](https://github.com/gregoryfoster/skills/issues/486#issuecomment-7314948327), [-7315482995](https://github.com/gregoryfoster/skills/issues/486#issuecomment-7315482995), [-7326789228](https://github.com/gregoryfoster/skills/issues/486#issuecomment-7326789228)). [assets/report/contract.schema.json](../assets/report/contract.schema.json) copies it.

| Key | From |
|---|---|
| `schema`, `vm`, `read_at`, `hostname` | `1`; the knob's line; the time the read began, with its offset; `hostname` |
| `image_conf` | `/exe.dev/etc/image.conf`'s five OCI labels, through the probe; null off exe.dev or where the file doesn't read |
| `tailscale` | null with no `tailscale` binary; else `systemctl is-enabled` / `is-active tailscaled` as printed, and `tailscale status --json --peers=false`'s `Version`, `BackendState`, and `Self`'s `HostName`, `DNSName` (its dot dropped) and first IPv4, each null when that fails |
| `probe` | the probe's block (`version`, `privilege`, `live`, `skill`), `profile`, `generation`, `markers`, and `pending`: `packages` by class, `reboot_required`, `candidates`, `maps` (unit and packages only), `pid1_deleted_maps`, `lists_refreshed`. Null when the probe fails |
| `disk_gc` | maintaining-host-disk's GC: `VERSION`, and `sensor.json`'s hold as the GC itself reads it, or null where it isn't installed |
| `disk`, `runtimes` | `df -B1 /`; PHP, nginx, OpenSSL and Node in #486's 11-13 order, each `{version, origin}` or null |

**How it reads them.** `probe.sh --refresh-into <its own temp dir> --no-language --report-facts <file>`: the lists it fetches into its temp dir are removed with it, and the host's `/var/lib/apt/lists` is never written. `--report-facts` writes the facts the report takes, one per line (`probe.sh --help` names it); the classes are the probe's own, keyed on each repo's Origin (#695). `runtimes` reads `apt-cache policy` against the same fresh lists, so an installed version they no longer list reads `origin: dpkg`. Otherwise `origin` is the index's Origin where the contract's pattern takes it, else the site apt prints under the index, the host alone, as a knob's `origin` line names it: NodeSource's Origin `. nodistro` reads `deb.nodesource.com` (#747). With no Origin and no site that passes, it's `unlabeled`; an Origin that fails with no site that passes nulls `runtimes`, as the next paragraph says. A runtime's binary that no package owns reads `origin: binary`, its version from its own first line: `php --version`'s and `openssl version`'s second word, `nginx -v`'s `nginx/<v>`, `node --version` without its `v`.

**A field the contract would refuse is sent as null, never failing the push.** One refused field refuses the whole push, and the host goes stale for every answer the reading feeds. Each field is all or nothing: a name, version or class the pattern refuses nulls `candidates`, a name nulls `packages` too, a unit nulls `maps`. The journal says which field and which pattern, never the value: `NOTE probe.pending.candidates is null: a candidate's class fails the class pattern` is apt's Label text standing in for an Origin it couldn't map.

**The cap is 262,144 bytes.** Over it, `maps` goes first (the host plans a reboot instead), then `candidates` (it loses the day's run), then the run fails. A full set measured 215,407 bytes on the service's side.

## A quiet week

**A scheduled host's quiet reading is recorded as its last run** (#749): a fleet executor plans only hosts with something pending, so a week with nothing pending runs nothing, and nothing wrote the marker the probe dates runs by. Quiet is the probe's call, in its facts:
- the lists refreshed;
- nothing is pending that a lane takes: security, `-updates`, ESM, or an origin the knob follows. A phased update apt defers here doesn't count, but only under `phasing respect`. A third-party package whose origin can't be told counts;
- no reboot is due: no `/run/reboot-required`, no PID 1 mapping a deleted file, no service needrestart names, and off exe.dev no pending kernel. One that can't be read counts as due.

The report then writes the reading's start to `/var/lib/patching-hosts-report/quiet-reading`, whatever the push does. The probe reads it beside run.md's marker ([readings.md](readings.md#what-updates-this-host)). A quiet reading isn't a run: a window that opens after it and closes with no run still reads `cadence:overdue` at once, until a later quiet reading shows nothing was owed. The journal says `quiet reading: written`, or why not. `--print` writes nothing. The patch-due check writes the same marker from its own reading of a closed window, on a host with no report too ([due.md](due.md)).

## What costs a host its plan

The service's planner leaves a host out of the day's plan, as the service states it:
- `probe.pending.packages` absent, null or empty;
- `candidates` null;
- `lists_refreshed` anything but `true`;
- `read_at` more than 36 hours old at launch;
- `tailscale` null, or a `dns_name` that isn't a MagicDNS name. **A host without Tailscale reports, but is never planned.**

With `maps: null` it stays in, and plans a reboot.

## The answers

| Exit | Meaning |
|---|---|
| 0 | 201, a new reading; 200, the same bytes again |
| 1 | the report couldn't be built: the host's name unreadable, or still over the cap |
| 2 | a usage error; no `report` line for the host, or a glob section's only; no key under `$CREDENTIALS_DIRECTORY`, or a key file that isn't one line of printable characters without spaces |
| 3 | 401 (the key is missing, unknown or revoked), 403 (a key for another `vm`), 413, 422 (the service names the path), another 4xx, or a redirect: the knob's URL isn't the service's own |
| 4 | a 5xx or a transport error, twice: one retry, 60 s after the first; or a code the service never answers, once |

## The units

`patching-hosts-report.service` and `.timer`, in `/etc/systemd/system`, rendered from [assets/report/](../assets/report/patching-hosts-report.service.tmpl). The service is a `Type=oneshot` as root, so `systemctl start` blocks and fails on anything but a 200 or 201. It runs under `ProtectSystem=strict`, `ProtectHome=read-only` and `PrivateTmp`, the sandbox #486 measured, with `TimeoutStartSec=15min`. `StateDirectory=patching-hosts-report` is the one path past `PrivateTmp` it writes, the quiet reading's: never `/var/backups`, where the recovery points are. Its `ExecStart=` pins the `report.sh` it was installed from, or `--scripts-dir`'s, `--host` and `--config`; `LoadCredential=inventory-key:<key-file>` hands the key over, which `report.sh` passes to curl on stdin. As root with no `SUDO_USER`, the probe refuses the knob's `health` commands: the report carries no findings.

**It runs those scripts as root, daily,** so whoever can change them gets code run as root once a day:
- **From a checkout,** that's whoever can write it, or the vendored skill in it: no change where that user already has `sudo`, as a cohort host's owner does, but an escalation for anything else running as that user. Keep the checkout writable by its owner alone.
- **Through `live`,** it's whoever can move the link or write what it leads to. They must be root's all the way, as the deploy core makes them, and the installer refuses `--scripts-dir` otherwise.

`install-report.sh --check` writes nothing and exits 1 when a unit would change: an executor's verify. Give it the options the install had: without `--scripts-dir`, a host installed with it always reads as changed. `directives` names what differs in each, `[]` when only comments do: that install can wait (#849). A timer at another time than the knob's `at` is a change. `--at HH:MM` stands in for the knob's time in one install or check, and a later run without it renders the knob's again: keep a lasting time in the knob, where it moves with the host. To remove it: `systemctl disable --now patching-hosts-report.timer`, remove both files and `/var/lib/patching-hosts-report`, `systemctl daemon-reload`.

**For another scheduled job on a host** (#625, #627): `scripts/_unit-lib.sh` is the pattern. Fixed unit names, templates in `assets/`, render, compare the bytes, write through a temp file only on a difference, reload only then, and never enable: the owner turns a timer on. What they'd share is that library and this page's shape; each keeps its own templates and knob line.

## The fixtures, for the service's gate

`assets/report/fixtures/*.json` are `report.sh`'s own output on three fixture hosts, and pass; `fixtures/*.invalid.json` are one mutation per refusal class, and fail. The service globs both through its vendored checkout, so a contract break shows on its gate before its live API sees one. `tests/structural/test_patching_hosts_report_contract.py` regenerates each byte for byte.
