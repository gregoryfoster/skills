# What a step downloads, and the space it writes

`apply.sh` settles both before it installs anything. This is the detail behind [run.md](run.md) section 3.

## The run's own archives

**The bulk downloads everything the run takes before it holds or installs anything** (#818), its held steps' packages included, into `/var/cache/apt/patching-hosts/`. Every step then installs from there. After its `apt-get update`, the bulk:
1. empties the directory;
2. copies in each `.deb` the dry run downloaded that the refreshed index still lists, where its sha256 is the index's;
3. runs `unattended-upgrade --download-only` for the rest: what was published since the dry run, and what didn't match.

**Why not apt's own cache.** unattended-upgrade downloads the whole set, then installs it in small steps. An image's `docker-clean`, as exeuntu carries, empties `/var/cache/apt/archives` after every dpkg run, so each later step downloaded its packages again, over a new connection. A package can be in the index for hours before every address behind the mirror's name has it: on address-validator's 2026-12-16 run, 3 of 9 still answered 404 after 4 hours, and its owner held the bulk for 3 h 6 min. A step that reaches such an address fails with the set half-installed. On noble (apt 2.8.4, unattended-upgrades 2.9.1, 2026-12-23), with the address changing after the first step, 1 package of 4 was installed; from the run's own archives, all 4 were, with no request to the mirror.

**The hash is the skill's to check.** apt checks a file already in its archives by size alone: one damaged at the same size went to dpkg, which failed mid-run. The dry run's directory is the session user's, so the file is copied as root first, and the copy is what's hashed.

**What the bulk's `archives` says:** how many it `reused` and `fetched`, each file `not_reused` because its hash didn't match, and its `log`. `reused` also counts a version superseded since the dry run, where the index still lists it: it's copied but not installed, the space gate doesn't count it, and it's emptied with the rest. In two cases it changes the outcome:
- **A `.deb` that won't download stops the bulk with nothing held or upgraded** (exit 1), naming the package and the address that refused it. Run the bulk again: another try may reach an address that has it. `--download-only` exits 0 on a 404, and when the fetch itself raises, so its log is what's read: it must say the fetch completed, or the bulk stops the same way.
- **Where the host's own apt configuration sets `Dir::Cache::archives`,** that wins, since `APT_CONFIG` is read before `apt.conf.d`. `dir` is null, `why` says so, and the bulk downloads as it installs, with the risk above.

The directory is emptied again once the last held step is done. After a failed run it stays until the next bulk; it's only space.

**Not covered:** an address that lags can also serve the bulk's `apt-get update` an older index. The bulk then takes the older versions, which every address has, and the after reading shows what's left.

## The space it writes

**Each step is gated on the space it writes** (#390). Its download, each candidate's `Size` less a `.deb` already in the run's archives at that size, must fit there; the bulk's counts its held steps' too, since it downloads for them. The dry run's own files need no second count: they're on disk when the free space is read. Its install growth, `Installed-Size` against the installed version's, plus its largest upgrade, must fit on `/`: dpkg unpacks an upgrade beside the files it replaces, so for a moment both are there. Each filesystem also keeps **128 MiB free** for what no `Installed-Size` counts: a kernel install used 46 MiB more than apt said, 19 MiB of it the initrd (noble, 2026-10-26). Where the archives and `/` share a filesystem, the sum is checked once.

The figures are apt's own, read from its metadata. `apt-get --assume-no` prints the same two, but it's no dry run: an install of exactly the packages it names asks no question, so it installs them.

A held step is refused before it changes anything. The bulk reads its figures after its `apt-get update`, since only then are they the host's, and a shortfall stops it there with nothing held (exit 1): free space, then run it again.

**Where the host runs the canonical disk GC** (`/etc/cannobserv/disk-gc/disk-gc.conf`, [maintaining-host-disk](../../maintaining-host-disk/references/turning-on.md#picking-the-lines)), a step whose download and growth would take the sensor's `[sensor] mount` to its `alert_at_percent` or past it, by its sensor's own `df` Use%, rounded up, is refused too: a patch run must not push the host into a headroom page. A key the file leaves out takes the GC's own default in VERSION 2 to 5 (85, `/`). A file that can't be read or parsed stops the step and never passes it, as it stops the GC.
