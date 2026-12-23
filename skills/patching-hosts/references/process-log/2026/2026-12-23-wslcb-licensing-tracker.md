## Session 2026-12-23 — wslcb-licensing-tracker

This is the host's fifth run. The earlier ones: [2026-09-29](2026-09-29-wslcb-licensing-tracker.md), [2026-10-07](2026-10-07-wslcb-licensing-tracker.md), [2026-11-07](2026-11-07-wslcb-licensing-tracker.md), [2026-11-20](2026-11-20-wslcb-licensing-tracker.md). It ran on 2026-12-22 in the maintenance lane, every step and reading from the vendored skill at `daedb8e3`. The record is CannObserv/wslcb-licensing-tracker#270 (comments 7964523390 and 7967265500).

### Environment
- **Platform:** exe.dev (`exe-dev-exeuntu`), Feb-2026 image, Ubuntu 24.04.
- **`exe-init` layout:** `guestd`, with the session at `oom_score_adj` 0. It read -1000 on the 11-20 run.
- **Data stores:** one local PostgreSQL 16 cluster. The app's database is backed up off the node by its own nightly unit. The pytest database is dumped by the recovery point.
- **Docker:** none; purged since the last run.
- **Followed origins:** Tailscale and NodeSource, each its own held step, and GitHub's CLI repo, which the bulk takes.
- **Journal:** persistent.

### Readings
- **Overdue.** The last run was 2026-11-20. Three Tuesday windows closed with no run (12-01, 12-08, 12-15), and the probe reported `cadence:overdue` and `cadence:off-window`. This run was inside the knob's weekly window, with no dated line, and cleared both.
- **Pending** (`--refresh-into`, lists 0 h old), 178 packages:
  - 159 security (lower bound): glibc, OpenSSL, dbus, util-linux, dpkg, perl, Python 3.12, GCC, binutils, Kerberos, curl, git, vim, sudo and PostgreSQL 16 among them;
  - 16 `-updates`: the GnuPG set, nftables, tmux, `linux-libc-dev` and `landscape-common`;
  - `gh` 1, Tailscale 1 and NodeSource 1;
  - ESM: Pro isn't attached; 33 esm-apps listed;
  - language: 0 advisories in `uv.lock`.
- **The set grew while windows passed:** security read 34 on 11-27, 55 on 12-02 and 159 on 12-22.
- **The maintenance dry run:** 178 selected, 353 s, max RSS 274 MiB, a 261 MiB download, no conffile prompts. `/` projected at 54%, against the GC's 80% alert.
- **The recovery point:** 16 s. `recovery-point.sh` started the backup unit, and dumped the pytest database. The owner confirmed the object and checked their off-node copy's sha256.
- **The bulk:** 173 packages in **1026 s, 2.91× the dry run**. Max RSS 270 MiB. Nothing auto-removed, nothing taken unheld, no version moved. `run_span` budgeted 4098 s, the reboot included.
  - PID 1 re-executed once, and still mapped 5 deleted files afterwards.
  - `stale_binary` named the web service, still on the replaced Python 3.12. The reboot cleared it.
- **The held steps:**
  - postgres, 23 s: its maintainer script restarted the cluster, **1.9 s down**, clean, no redo;
  - tailscale, 16 s: tailscaled restarted from its postinst, and `--daemon` matched the client;
  - nodejs, 24 s: the bundled npm changed, but the `_npx` key SocratiCode is pinned by didn't.
- **One 503 after Postgres was ready.** The first health poll, 13 s after `ready to accept connections`, met a pooled connection from before the restart. The next, 1 s later, passed. It's the pattern `run.md` §3 describes for an engine without `pool_pre_ping`; the health poll absorbed it.
- **The reboot was certain:** `reboot-required` named dbus and libc6, and needrestart listed dbus, logind, PID 1's manager and the web service.
- **Down 14.0 s,** from the app's `Finished server process` to `Uvicorn running` (12.3 s on the last two runs).
- **After the boot:** 15 of 15 post-boot checks passed, `session-adj` included for the first time on this host. The after-probe counted 0 in every apt class, with no findings. The host repo's test suite passed with 0 skipped.

### What the skill got wrong or lacked
Nothing that stopped or misled the run. Two notes:
- **Two alarming lines in the bulk's journal are harmless on this image:** `Failed to listen on systemd-udevd-control.socket` and `-kernel.socket`, when `sockets.target` restarted. `systemd-udevd.service` is masked, so its sockets refuse to load. Nothing was left failed.
- **The profile's layout table was out of date for this host.** It listed the Feb-2026 images as init-only on 2026-10-01, and recorded only address-validator's move to `guestd` (since corrected, [exe-dev-exeuntu.md](../../environments/exe-dev-exeuntu.md#exe-inits-layout-is-a-separate-axis)). This host now reads `guestd` too. When it moved wasn't measured; the platform rebooted it on 2026-12-08, the day address-validator moved.

### Decisions
- **One approval per step.** The owner approved the recovery point, the bulk, each held step and the reboot separately, as each came up.
- **No repo change during the run.** A pull request renaming the host's units, the knob's included, was held until the run's record was posted, so the knob never named units that weren't installed.
