# A production service on the same host

The host's half of row U in [`troubleshooting.md`](troubleshooting.md): give the
production service memory the sessions cannot take, then check that the setting
does. The install peak, and the pin that removes it, are in
[`host-memory.md`](host-memory.md).

Measure, pin, reserve, and keep the kernel ahead of exhaustion — all four,
whatever the first step finds. The first step decides only what an early
killer is worth (§4). Five CannObserv VMs — broker, notifier,
wslcb-licensing-tracker, address-validator (the templated-slice clamp,
measured there alone) and replicator — and most
findings rest on one of them, named where it is stated; where they disagreed, the
disagreement is stated rather than resolved
([#295](https://github.com/gregoryfoster/skills/issues/295),
[#303](https://github.com/gregoryfoster/skills/issues/303),
[#307](https://github.com/gregoryfoster/skills/issues/307),
[#331](https://github.com/gregoryfoster/skills/issues/331)).

## 1. Measure which kind of host this is

Whether the kernel's OOM killer can pick a session process at all **varies by
host, and on one host by the path the session came in on**. It decides which
half of the mitigation is load-bearing. Read it
off the processes themselves — `comm` is what the kernel and earlyoom both see:

```bash
for p in $(pgrep -x 'claude|MainThread|npm exec socrat'); do
  printf '%s %s oom_score_adj=%s\n' "$p" "$(cat "/proc/$p/comm")" "$(cat "/proc/$p/oom_score_adj")"
done
```

| Sessions at | Measured on | What follows |
|---|---|---|
| **-1000** | broker; notifier after its 2026-09-28 reboot | An `exe-init` build bug (below): inherited from `sshd` and `exe-init` on broker. **No killer can pick a session** — not the kernel's, and not earlyoom, which skips a -1000 process exactly as the kernel does, `--prefer` or not (`kill.c`, v1.7 and since), so its `--prefer` reaches only a `choom`'d launch (§4). No session process is ever the victim, so under real exhaustion something else goes, the production service included, and a cgroup cap on a session **stalls** it rather than killing it. The service's `OOMScoreAdjust=` only reorders what *is* killable. The lever that works here is the session's own score: launch it under `choom -n 500 --` (raising is unprivileged), or inside [row U](troubleshooting.md)'s capped scope, which applies the same `choom` and bounds what it can take. |
| **0** | notifier, 09-18 and 09-24, with the session root under `sshd` → `sshd-session`; replicator since its `exe-init` was replaced (2026-09-29), with the session root directly under `exe-init`; address-validator since 2026-12-08, under a resident `exe-init guestd` (`82ea4a7`, per #752) | Only `sshd` and `exe-init` at -1000; every `claude`, `MainThread` and `npm exec socrat` at 0. The kernel's killer *can* pick a session, and so can earlyoom, so the production unit's `OOMScoreAdjust=` is what creates the gap, and a cap on a session **kills** rather than stalls. |

**On exe.dev the class is the `exe-init` build, not the path in**
([#339](https://github.com/gregoryfoster/skills/issues/339)). The platform
confirmed (2026-09-29) that some builds start sessions at -1000, a bug fixed
in new VMs and by a replaced build: replicator's sessions read 0 once its
build was replaced, and address-validator's once exe.dev replaced its build
unasked (CannObserv/address-validator#465). notifier has been in both rows —
at 0 under `sshd-session`, at -1000 after the reboot for CannObserv/notifier#91
started its editor's server under `exe-init` (CannObserv/notifier#88) — a
flip not re-read against its build. Which builds,
how to read one, and the fix: [patching-hosts' exe.dev profile](../../patching-hosts/references/environments/exe-dev-exeuntu.md#sessions-and-oom).
**The service-side actions below are the same either way.** Do not skip them
after measuring a 0: the reservation keeps reclaim off the service on any host,
and `OOMScoreAdjust=` puts the service behind every process a killer can take —
which, where sessions sit at 0, makes a session the one that goes. Where they
sit at -1000 nothing on the service's side can: add the `choom` launch above.

**Pin the reading, since nothing pins its cause.** A host can change class
under you, and the earlyoom configuration in §4 then silently means something
else. notifier did, across one reboot, and its pinned test was what caught
it. CannObserv/replicator holds its reading with a test
(`tests/test_deploy.py::TestTheSessionPremise`, `297c339`): it asserts 0, fails
naming `exe-init --version` against the fixed build, and skips in CI and
outside a session.

## 2. Pin

[The pinned pre-install](host-memory.md#dont-install-at-launch-the-pinned-pre-install). It removes the 1.2 G peak (broker's), the only step that makes
the launch itself small.

## 3. Reserve — on the unit, and on every slice above it

Give the production unit a reservation and a lower OOM score:

```ini
# /etc/systemd/system/<unit>.d/10-memory.conf
[Service]
# wslcb's figure — size it to the service.
MemoryLow=256M
# At adj 0 a service reads ~667 (broker), like any small process at 0;
# -500 puts it behind them. It cannot make a -1000 session killable.
OOMScoreAdjust=-500
```

systemd reads a `#` only at the start of a line: a comment after a value
becomes part of it, which is why these sit above.

**Then grant it on the parent, or it is inert.** cgroup v2 caps a unit's
effective protection at what every ancestor grants — the kernel scales a
child's protection by its parent's effective protection
(`effective_protection()` in `mm/page_counter.c`), and systemd documents that
"it is generally required to set a corresponding allocation on all ancestors".
`system.slice` ships `memory.low` 0, so a unit under it is protected by
nothing. The `memory_recursiveprot` mount option does not change that: it
shares a parent's *unclaimed* grant among children that set none, and a parent
at 0 has none to share.

```ini
# /etc/systemd/system/system.slice.d/10-memory-protection.conf
[Slice]
# At least the sum of every child's MemoryLow=.
MemoryLow=512M
```

**A templated unit needs one more.** `foo@bar.service` lives in an implicit
`system.slice/system-foo.slice/`, created with no settings, so it grants 0.
Without `memory_recursiveprot` (address-validator's bare `rw` mount) that
clamps the unit exactly as `system.slice` did: there
`postgresql@16-main.service` stayed unprotected under a working `system.slice`
grant until `system-postgresql.slice.d/` had its own; the chain then read
1G / 384M / 384M. With it — systemd's mount wherever the kernel supports it —
the slice passes down a share of `system.slice`'s unclaimed grant in
proportion to usage: no clamp, and no reservation either, so grant it anyway.
A plain unit needs only the `system.slice` grant.

`systemctl daemon-reload` applies the slice grants with no restart.
`OOMScoreAdjust=` is set on the service's process when it starts, so restart
the service for that half, then check its `oom_score`.

**Verify the EFFECTIVE protection — nothing else is evidence.** On
wslcb-licensing-tracker a unit at `MemoryLow=256M` was protected by nothing
while `systemctl show -p MemoryLow`, the unit's own `memory.low`, a clean
`daemon-reload` and a healthy service all agreed it worked. The effective value
is at most the smallest `memory.low` on the way up from the unit — without
`memory_recursiveprot`; with it, a link granting less passes a usage-dependent
share this walk cannot read — so grant every link, which makes its figure the
unit's reservation either way. The number of links depends on templating, so
walk the unit's real `ControlGroup`, not an assumed path:

```bash
unit=<unit>
fs=/sys/fs/cgroup
cg="$(systemctl show "$unit" -p ControlGroup --value)"
eff=max n=0
while [ -n "$cg" ] && [ "$cg" != / ]; do
  v="$(cat "$fs$cg/memory.low")" || break
  n=$((n + 1))
  if [ "$v" != max ] && { [ "$eff" = max ] || [ "$v" -lt "$eff" ]; }; then eff="$v"; fi
  cg="${cg%/*}"
done
if [ "$n" -eq 0 ]; then
  echo "$unit: no memory.low read — is it running?"
else
  [ "$eff" = max ] || eff="$((eff / 1048576)) MiB"
  echo "$unit keeps at most $eff ($n levels read)"
fi
```

"At most": if the children's grants add up past the parent's, each keeps a
share in proportion to its usage, which is why the parent's grant is at least
their sum. `preflight.sh` reads the same chain, top down, for every unit under
`system.slice` that claims a `MemoryLow=`, through nested slices six levels
deep; it names the slice that clamps one (with `memory_recursiveprot`, that
passes it only a share), and the slice whose children's claims add up past its
grant.
On wslcb, after the fix, the service read 256 MiB effective. Its
`OOMScoreAdjust=-700` (`oom_score` 208) was calibrated below 300, the floor of
an earlyoom `--prefer` match. That floor is a match whose own `oom_score` is 0,
a -1000 process, which earlyoom never takes, though a dry run prints the 300
(§4); a session at 0 reads ~667 or more, ~967 as a `--prefer` match. 300 is no
line to calibrate to.

## 4. Keep the kernel ahead of exhaustion — `vm.min_free_kbytes`, and earlyoom where it reaches a session

Set `vm.min_free_kbytes` so the kernel keeps headroom for atomic allocations —
their failure, not an OOM kill, is how broker's outage presented
(CannObserv/broker#21, #25). That holds on either kind of host. earlyoom acts
before the kernel has to, and what it can act on is §1's reading:

| Sessions at | What its `--prefer` reaches | So |
|---|---|---|
| **0** | every session process — `MainThread`, `claude`, `npm exec socrat` | run it as configured below; it takes a session before the service. Or decline it: replicator declined at 0, since the kernel's own order already takes the heaviest session process first, so earlyoom adds only an earlier kill on `MemAvailable`, which counts reclaimable page cache |
| **-1000** | only a launch raised with `choom -n 500 --`; nothing else in a session | it is only as useful as the `choom` discipline around what it would need to kill. Otherwise it sheds small adj-0 daemons — the user manager, cron, logind, `tailscaled` unless avoided — in the kernel's own order, just sooner, freeing tens of MiB. That is a legitimate reason to decline it |

On replicator's dry run at -1000 a `choom`'d `node` was the victim at badness
1313; without one it was `(sd-pam)` at 733, and it declined. At 0 it declined
again (CannObserv/replicator#112, PR #126): stock arguments picked
`systemd --user` (11 MiB), tuned ones VS Code's `MainThread` (476 MiB), the
kernel's own next choice. Two cohort hosts at -1000 installed
earlyoom and documented it as preferring dev tooling, which it never selects
there ([#331](https://github.com/gregoryfoster/skills/issues/331)).

**Read a dry run by its verdict, not its scores.** This kills nothing and
needs no root:

```bash
apt-get download earlyoom && dpkg-deb -x earlyoom_*.deb x
# Thresholds forced so it selects a victim at once; --dryrun sends no signal.
timeout -s INT 2 ./x/usr/bin/earlyoom --dryrun -d -r 0 -m 99,98 -s 100,100 \
  --prefer '^(MainThread|claude|npm|node|npx)' 2>&1 | grep -E '^pid|^sending' | head -20
```

The `-d` table prints each badness **before** the -1000 skip, which runs after
the `--prefer` bonus is added (`kill.c:242-253`, v1.7). So a -1000
`MainThread` at 300 there means "would be 300 if it were eligible" — how a
cohort table came to list eight of them as candidates. Read the row marked
`<--- new victim` and the `sending` line, never the badness column.

Five ways it silently runs something other than what you wrote:

- **No space inside a regex.** Debian's unit is
  `ExecStart=/usr/bin/earlyoom $EARLYOOM_ARGS`, expanded **unquoted**, so
  systemd splits the value into words. The split honours quotes (systemd 255:
  `EXTRACT_RELAX|EXTRACT_UNQUOTE`, confirmed through a transient unit on
  255.4), but the file's own double quotes are gone by then, so a bare space
  inside a `--prefer` or `--avoid` regex becomes a second argument, and
  earlyoom does not run the configuration you wrote — no early killer, under a
  unit that looks active (#303, notifier). Keep spaces out rather than quoting around
  them.
- **No backslash either.** The same split drops a backslash and keeps the
  character after it, so `\.` reaches earlyoom as `.`, which matches anything,
  with no error. A literal dot is `[.]`.
- **Never `$`-anchor `--prefer`.** The regexes match `/proc/<pid>/comm`, which
  the kernel truncates to 15 characters: `npm exec socraticode@latest` is
  `npm exec socrat`, so `^(node|npm|npx)$` never matches the server, with no
  startup error (#307, wslcb). Spell it `^npm`, start-anchored, which also keeps the
  spaces out. Name `MainThread`: node renames its main thread, so sessions do
  not appear under a matchable binary name.
- **Installing starts it on stock arguments.** `apt install earlyoom` starts
  the daemon before any configuration exists, and `systemctl enable --now` on
  an already-active unit reloads nothing — wslcb and address-validator both sat
  `active` and `enabled` on Debian's `-r 3600`, with no `--prefer` and no
  `--avoid`. **Restart it** after writing the file.
- **With swap, the memory threshold waits for swap.** earlyoom acts only when
  memory **and** swap are both below their minimums, and the package default
  is `-s 10`. On a host with swap, `-m 12,6` alone acts only after swap is ~90%
  used: on replicator (8 GiB, 4 G swap when #331 measured it,
  `vm.swappiness=10`) ~3.7 GB paged out before the
  first SIGTERM, and a dry run's startup line says so (`swap <= 10.00%`).
  `-s 100,100` lets memory alone decide, and changes nothing where there is no
  swap. Both figures: `-s 100` alone leaves SIGKILL's at half of it, so
  SIGKILL still waits until swap is half used. Keep the default only where
  paging first is the trade you mean.

One working configuration — name *this* host's production service in
`--avoid`. At -1000 its `--prefer` reaches only `choom`'d launches (above):

```sh
# /etc/default/earlyoom
EARLYOOM_ARGS="-r 3600 -m 12,6 -s 100,100 --avoid ^(uv|uvicorn|postgres|tailscaled|systemd|sshd|exe-init)$ --prefer ^(MainThread|claude|npm|node|npx)"
```

```bash
sudo systemctl restart earlyoom
# Each regex must come back as ONE argument:
tr '\0' '\n' < "/proc/$(systemctl show earlyoom -p MainPID --value)/cmdline"
# …and the daemon states what it parsed at startup:
journalctl -u earlyoom -b | grep -E 'Preferring|avoid|SIGTERM'
```
