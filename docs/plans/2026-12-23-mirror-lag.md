---
title: patching-hosts — the bulk doesn't meet a lagging mirror (#818)
date: 2026-12-23
status: accepted
---

# The bulk doesn't meet a lagging mirror (#818)

Rank C6 of #516, 2026-12-23. Base `9a090715`. The operator took every recommendation, D1–D5, on 2026-12-23. Posted as [#818's plan](https://github.com/gregoryfoster/skills/issues/818#issuecomment-8002529997).

## Problem

A package can be in the index while some of the mirror's addresses still answer 404 for it. On address-validator's 2026-12-16 run, 3 of 9 addresses did, 4 hours after publication, and the owner held the bulk for 3 h 6 min until all nine served everything (#799).

**It's worse than the issue says.** On an image with `docker-clean`, as exeuntu is, a lagging address can leave the host **half-patched**, not just stopped. unattended-upgrade downloads the whole set, then installs it in small steps. `docker-clean` empties `/var/cache/apt/archives` after every dpkg run, so each later step downloads its packages again, over a new connection that may reach another address.

## What was measured

On noble's own apt 2.8.4 and unattended-upgrades 2.9.1, in containers with no network: a signed local repo of four packages and a local HTTP server that answers 404 by address and name. The tests sent nothing to Canonical's mirrors.

| Case | `.deb` requests | Result |
|---|---|---|
| Today, with `docker-clean` | 7 for 4 packages | all installed |
| Today, one package 404s from the start | 4 | exit 1, nothing installed |
| **Today, the address changes after the first install step, and the new one lags** | 5 | **exit 1, 1 of 4 installed** |
| Dry run's files copied into `/var/cache/apt/archives`, mirror 404s | 1 | **exit 1, 1 of 4 installed** |
| The run's own archive directory, nothing reused, same address change | 4 | all installed |
| **Own directory, dry run's files reused, every `.deb` 404s** | **0** | **all installed** |
| The same, one package held, then released as a held step | 0 | all installed |
| The same, in the security lane, with a newer version in `-updates` | 0 | all installed, at the `-security` version |
| A reused file damaged at the same size, no check of ours | 0 | **dpkg fails mid-run: apt doesn't hash a file it already has** |
| The same, with its sha256 checked against the index first | 1 | not reused, fetched again, all installed |
| A reused file cut short, or too long | 1 | apt fetches it again, all installed |

Also measured:
- A dry run that meets a 404 keeps what it fetched, so counting again fetches only the missing file.
- `unattended-upgrade --download-only` exits 0 on a 404, but logs it with the address.
- A host's own `apt.conf.d` line for the archive directory overrides ours, and `apt-config` shows it.

## Approach

**The bulk gets an archive directory of its own, filled from the dry run's downloads.** After its `apt-get update`, `apply.sh`:
1. empties `/var/cache/apt/patching-hosts/`, which is root's and which `docker-clean` doesn't touch;
2. copies in each `.deb` from the dry run's `DIR/archives` whose sha256 matches the refreshed index, hashing the copy, not the original;
3. fetches what's still missing, before any hold (D3);
4. points unattended-upgrade there for the bulk and every held step, through the `APT_CONFIG` file the other lanes already use; the security lane gets one too.

Every lane, the held steps and a standing run go through the same function, so all of them get it.

**Space needs no new sum.** The gate reads free space after the dry run's files are on disk, and a copy takes what the download it replaces would have. The gate only has to look for files already present in the new directory.

## Decisions

**D1: the shape.**
- (a) Check every address with HEAD requests, and report. About 1,500 requests a check on that run.
- (b) The same check, and refuse the bulk until all of them serve everything.
- (c) Own directory, filled from the dry run.
- (d) Own directory only. It ends the half-patched case and the second download, but a lagging address still stops the bulk.

**Recommend (c).** It needs no wait and no extra requests. (a) and (b) cost a standing run its window: that wait was 3 h. IPv6, how often to check and where a refusal lands then stop being questions.

**D2: where the directory is.**
- (a) `/var/cache/apt/patching-hosts/`, emptied when each bulk starts.
- (b) Inside the run directory, which is kept as the run's record, so any leftover files stay with it.
- (c) The dry run's own directory. No copy, but root would install from a directory the session's user owns.

**Recommend (a).** unattended-upgrade deletes what it installs, so only packages that are still held stay there.

**D3: a package published after the dry run.** It isn't in the dry run's files, and it's the likeliest to lag.
- (a) Leave it to unattended-upgrade. A 404 then stops the bulk with nothing installed, but with the holds in place until someone looks, as today.
- (b) Fetch it first, with `--download-only`, before any hold. A 404 stops the bulk with nothing held or upgraded, so it can simply be run again.

**Recommend (b).** It's what makes this safe for a run with nobody present. Its cost on a real host isn't measured: it works out the selection once more.

**D4: when a file or the directory can't be used** (a hash that doesn't match, a file that can't be read, a host setting that overrides the directory).
- (a) Fetch as today, and say so in the step's JSON.
- (b) Refuse the bulk.

**Recommend (a).** The worst case is today's behaviour, and it's reported.

**D5: name the lagging address.** When the dry run or the bulk meets a 404, its finding or failure names the package and the address, and says to count again. Today that's only in the log. **Recommend yes:** it's the part of the issue's "report" that (c) doesn't replace.

## Steps, if the recommendations are taken

1. `_probe-lib.sh`: the directory, the copy with its hash check, and the space gate's lookup. `apply.sh`: fill it, fetch the rest, and point each step there. `probe.sh`: D5's finding.
2. Report `archives` in the step's JSON: how many were reused, how many fetched, and what wasn't taken and why.
3. Docs. `run.md` is at 9,911 of 10,000 tokens, so its space-gate paragraph (about 600 tokens) moves to a new `references/downloads-and-space.md`, which also takes this. `SKILL.md` gains one link.
4. Correct two lines that say `docker-clean` empties the cache "after every run": it's after every dpkg run (`run.md:69`, `exe-dev-exeuntu.md:153`).

**Verification:** stub tests red first, run on Linux as a non-root user; then the real `apply.sh` against the container rig above, in every lane, with a held step, a standing line and a host that overrides the directory.

## Not covered

- **A lagging address can also serve an older index** to the bulk's `apt-get update`. The bulk then takes the older versions, which every address has. That's today's behaviour.
- **The dry run can still meet a lagging address.** It changes nothing on the host, and a second count fetches only what's missing.

## Not verified

- The double download was measured on the rig, not on a cohort host. That exeuntu carries `docker-clean` comes from our profile; I didn't read it on a host today.
- How much of a bulk's time is downloading isn't known, so I make no claim about how much faster it gets.
