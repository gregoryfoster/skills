## Session 2026-12-16 — address-validator

The host's fourth run under the scripts ([2026-11-20](2026-11-20-address-validator.md)). It was a catch-up for **three** missed weekly windows, the first on 2026-11-26. This was the first time `cadence:overdue` caught a miss on this host: the 11-13 and 11-20 misses weren't flagged.

- **Skill version:** run from the vendored skill at `3303f52e`, merged at the owner's approval before the run. The earlier `4cfaaee0` had no `--cadence-only`, which the issue's done check needed.
- **Lane and windows:** maintenance lane. Two dated windows in a `--config` copy, each set when an approval arrived.
- **Record:** CannObserv/address-validator#478. The epic is CannObserv/address-validator#483.

### Environment

As on 2026-11-20: exe.dev (exeuntu), the Feb-2026 image, Ubuntu 24.04. A local PostgreSQL 16, backed up off the node by its own unit. A Docker sidecar in the production path. Tailscale and NodeSource followed. The journal is persistent and the apt timers are masked. Sessions are at adj 0 since the 2026-12-08 exe-init generation.

### Readings

- **Pending after four weeks:** 154 security packages (libc6, openssl, dbus, python3.12, sudo, git, perl, gcc-13/14 runtimes), 15 `-updates` (gnupg, nftables, landscape-common, tmux), nodejs and tailscale.
  - Phasing deferred nothing.
  - Two hold groups were non-empty: `postgres` (a PostgreSQL 16 minor update) and `tailscale`.
- **The dry runs, both on `--refresh-into` lists:**
  - maintenance: **171 in 413 s**, max RSS 267 MiB, 239 MiB to download;
  - security: **exit 1** on a 404 from a mirror, so its count stayed a lower bound.
- **The bulk:** **167 packages in 989 s, 2.39× the dry run.** Max RSS 267 MiB.
  - Nothing was auto-removed, nothing moved version, and nothing was uncounted.
  - The API, libpostal and Postgres didn't restart.
  - The reprobe: `reboot-required` from libc6 and dbus; PID 1 mapped 5 deleted files; needrestart listed 14 units. `stale_binary` flagged the API still running the replaced `/usr/bin/python3.12`: its `.venv` points at the system interpreter.
- **The `postgres` step:** Postgres was down for ~2 s, from shut down at 06:15:55.4 to ready at 06:15:57.4.
  - **The first API health poll failed at 06:16:10, 13 s after ready**, and the rest passed. This is the stale-pool 503 that run.md already describes, from a pool opened before the restart.
  - The recovery line passed.
- **The `tailscale` step:** 13 s, and Client = Daemon afterwards.
- **Down ~15 s** at the reboot, from 06:19:18.3 to the startup-complete line at 06:19:33.4. `--post-boot`: 0 findings. tailscaled logged `ret=direct`.
- **After:** `cadence:overdue` cleared, with 0 periods missed. `cadence:off-window` stays, as expected, since the run was in dated windows.
  - 3 security packages had appeared, published after the bulk.

### Decisions

- **The owner merged the daily skills refresh before the recovery point,** so the count, the run and the done check share one skill. The knob and the skill then stayed frozen until `--post-boot`.
- **Maintenance lane,** since the security lane's dry run had failed. It covers all 154 security packages.
- **The bulk waited for every mirror IP.** After the 404, the owner approved the bulk on the condition that every package URL the dry run fetched returns 200 from every IPv4 address behind its host. That was 171 URLs × 9 security and archive IPs, checked every 5 minutes. It took **3 h 6 min** (20:01 → 23:07).
- **The second window was set after the first closed under a late approval,** this time ahead of the slot: the owner chose 06:15–07:25, the gap between two quiet ranges, and left the session open. A background timer started the held steps at 06:15:30.

### Surprises

- **Mirror propagation can fail one lane's dry run and pass the other's.**
  - A python3.12 security update reached the security index at about 15:19Z. At 18:50 the security dry run's download hit 91.189.91.82, which returned 404, and unattended-upgrade aborted. Eight minutes later the maintenance dry run hit a synced IP and fetched all 8 python3.12 packages.
  - At 19:43, 3 of the 9 IPs behind security.ubuntu.com (91.189.91.81–83) still returned 404, for python3.12, vim and rsync, all published the same day.
  - The probe has no reading for this. A bulk started then would have had roughly a 1-in-3 chance of the abort branch, with its holds left in place.
  - **Candidate:** before the bulk, `probe.sh` or `apply.sh` could HEAD each `.deb` in the dry run's selection against every A record of its host, and report the IPs that lag ([#818](https://github.com/gregoryfoster/skills/issues/818)).
- **3(a)/3(b) came 3 h 16 min after they were asked,** 12 min after the window closed and inside `quiet 02:30-06:15`. Nothing was launched. This is the third run on this host where an approval outlasted its window (11-20: 8 h).
- **A dated window's reason truncates at a word-initial `#`.** `read-knob.sh` caught it as `window-reason-cut`, and `address-validator#478` fixes it.
- **The reboot ends the session that launched it** when the session runs on the host. The chain's `NEXT` suggests reading the log once the fire time passes, but the session dropped at 06:19 and the owner resumed it at 10:57. The resume notes were kept under `$HOME`, since the boot empties `/tmp` (the chain's `tmp_staged` warned: 15 paths).
