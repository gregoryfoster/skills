# Data stores: Redis, Valkey and Qdrant

What each engine a `datastore` line names takes, beyond [run.md](run.md)'s steps, [what no line names](#what-no-line-names), and [what can't go back](#going-back-from-2604-to-2404) from Ubuntu 26.04. Postgres's dump and its three gates are [recovery-point.md](recovery-point.md)'s own example.

## What no line names

Each is a finding, because the recovery point wouldn't cover it:
- **a database the cluster holds,** `database:<db>`. `template0` and `template1` are exempt, and so is `postgres` while it holds no table of its own: it's the default database, so an app may keep its tables there.
- **a running `qdrant/qdrant` container,** `datastore:<container>`, which an owner who'd rebuild the store instead excepts.

## Redis

### Reaching it

- **Whether the unit's own Redis listens at its address is read from the socket**, as root (`ss -Hltnp`, or `ss -Hlxp` for a socket path), with no login: the unit's `MainPID` must be among the listeners. The address comes from the unit's file and its own arguments, which Redis takes over the file's.
- **A command that needs a login** (a dump's `BGSAVE`, a save before a backup runs, the chain's `SAVE`) logs in as the `datastore redis <unit> <user> <key-file>` line's user. Its key file is root-only, or a `systemd-creds` credential under `/etc/credstore.encrypted/`, which root decrypts. The password reaches `REDISCLI_AUTH` inside root's own sh, never an argv.
- **With no user on the line**, the scripts log in as `default` with the file's `requirepass`. **Where an `aclfile` or a `user` line sets the users they don't try it**: broker's `requirepass` is a password nobody holds, and an inline `user default` line can set another (host 6, #458). A command that needs a login then refuses before it runs, naming which of the two it read. The probe raises it first, as the knob finding `redis-login:<unit>`, wherever the recovery point or the chain would refuse. An `include`d file isn't read: where one may set the users, the probe says so in `not_read`.
- **A refused login is an `ACL LOG` entry** the host has to attribute (CannObserv/broker#48). So the scripts try one only where a command needs it, and only once. They name it (`NOAUTH`, `WRONGPASS` or `NOPERM`), never "reaches no Redis" (#379). Never re-enable `default`, or widen an ACL, to get past one.
- Measured on noble's 7.0:
  - an anonymous command gets `NOAUTH` and writes nothing to `ACL LOG`;
  - a failed login prints `AUTH failed: …` on stderr and `NOAUTH` on stdout, exits 0, and writes an `ACL LOG` entry;
  - a save's child closes the listening sockets.

### The recovery point

- **A dump:** `BGSAVE`, wait until `LASTSAVE` moves past the request and the save reports ok, then copy the RDB file as root at mode 600, and read it back with `redis-check-rdb` where it's installed.
- **A backup unit that ships the RDB file ships it as it stands**, and Redis rewrites the file only at a save point: broker's was 44 minutes old, with 91 changes since (#382). So `recovery-point.sh` saves each Redis a `backup` line covers before it starts the unit: a `BGSAVE` and the wait, where it can log in. Where it can't, it reads the file's own time (`dir` and `dbfilename` from the file, as root), and refuses one written more than `--rdb-within` (600 s) before the run began. Then `SAVE` by hand, as a user that may, and take the recovery point again.
- **The record says how each Redis persists:** `persistence redis <unit> aof|rdb|none|unknown`, read from its file and arguments, whether it was dumped or shipped.
- **Under `appendonly yes` it also holds the AOF's base** (#733): `aof-base redis <unit> <file> <seq>`, the manifest's `type b` line, read as root with no login from `<dir>/<appenddirname>/<appendfilename>.manifest` (defaults `appendonlydir`, `appendonly.aof`); `aof-base redis <unit> unknown` where it can't be read. The base is what a rewrite replaces. Measured on noble's 7.0 and Valkey 7.2:
  - `BGREWRITEAOF` writes the next seq's base (`appendonly.aof.2.base.rdb seq 2`), and a restart, clean or `kill -9`, keeps it;
  - an old single-file AOF becomes base `appendonly.aof seq 1` at its first start, with no rewrite;
  - Valkey starting on 7.0's AOF keeps its base, and 7.0 still loads it; once Valkey rewrites it, 7.0 refuses the new base (`Can't handle RDB format version 11`). So a moved base ends an in-place engine rollback.

### The chain's stop

`systemctl stop` fsyncs the AOF under `appendonly yes`, and saves the RDB file where save points are set. With no `save` line, Redis keeps its default save points; `save ""` clears them, and a later `save` line adds them back (measured on 7.0). `reboot-chain.sh` reads which from the file and the unit's arguments, as root, so it logs in only to `SAVE` a Redis with neither. Where an `include`, or a file root can't read, leaves it unknown, the chain asks at the stop. A Redis that isn't running at the gate needs no login to pass it; where its stop wouldn't persist it, the chain asks at the stop whether it started since, and saves it, or logs that it can't for want of a login.

### A restore under `appendonly yes`

**It isn't a copy of the RDB file** (#381). Redis then loads its AOF at start and ignores `dump.rdb`, so an RDB file copied back into place restores nothing: the server comes up from whatever AOF is there, or an empty one.

Stage the RDB file as the AOF's base instead, with Redis stopped. Under multi-part AOF (7.0 and later):
- it becomes a new `appendonly.aof.<n>.base.rdb` in `appenddirname`;
- beside an empty `appendonly.aof.<n>.incr.aof`;
- and `appendonly.aof.manifest` names just those two (`file … seq <n> type b`, then `type i`).

Measured on noble's 7.0: a snapshot copied over `dump.rdb` came up with the AOF's keys, and the same file staged as the base came up with its own. Or use the host's own restore procedure, as broker's `docs/RECOVERY.md` is. The record's `persistence redis <unit> aof` says when this applies, and so does `recovery-point.sh`'s `next`. A backup line that ships the RDB file carries the same caveat.

### After a restart

`probe.sh --post-boot` reads each Redis from its own log, and so does a held step that restarted one (noble's `redis-server` postinst does). That log is the `logfile` its file sets, read as root, or the unit's journal where it sets none. broker's logs to a file, so a check of the journal alone would read an empty pass (#380). Its run starts at its main PID's banner, or its first line after another process's, since a PID can come round again after a boot. The check wants:
- **the process before it** to have ended on `Redis is now ready to exit, bye bye...`, a clean shutdown;
- **this one** to have logged `DB loaded from …` where it persists anything, then `Ready to accept connections`.

Under `appendonly yes`, `Creating AOF base file … on server start` means it found no AOF, so it loaded nothing: the check fails, and the recovery point is what restores it. `keys loaded: <N>` counts the RDB base alone, not the incr's keys, so it's no total (measured on 7.0). A held step asks once a second, for up to `--health-within` seconds, until it logs that it's ready.

**Whether the AOF was rewritten** is the manifest's base against the record's `aof-base` line, never `INFO persistence`: `aof_rewrites` and `aof_last_rewrite_*` reset with the process, so a before-and-after across a restart reads 0 and -1 either way (broker's 2026-12-01 run; measured on 7.0 and Valkey 7.2). `aof_base_size` survives, as the base's size at load, but 0 for a base created at start, and two bases of one size read alike, so it doesn't say which. `--post-boot` reads it as its own check, `redis-aof:<unit>`, ok with whether the base moved and from what to what, unknown where the record or the manifest can't be read, never a failure: a rewrite loses nothing. A held step that restarted one reads the base just before the step and again after, records both (`aof_base_before`, `aof_base_after`), and says in `next` when it moved. Under `appendonly no` at the recovery point there's neither; one switched off since is still read against its recorded base.

**Stream groups are the host's own `recovery` line's to check** (#734; the probe reads none, since a login per check costs an `ACL LOG` entry wherever it's refused). Measured on 7.0 and Valkey 7.2:
- **List streams without `TYPE`**, which a least-privilege user may lack: the `SCAN` command's own `TYPE stream` option, or `SCAN` plus `XINFO STREAM` per key, skipping `WRONGTYPE`. Neither `redis-cli` 7.0 nor `valkey-cli` 7.2 takes `--scan --type`.
- **A group is at its tip when its `last-delivered-id` (`XINFO GROUPS`) equals the stream's `last-generated-id` (`XINFO STREAM`)**, never by `lag`. `lag` read 0 at the tip after `XDEL`, `XTRIM`, a group created at `0` or `$`, and a restart where no rewrite fell among the group's reads. But where a group's reads straddle an AOF rewrite, a restart leaves it nonzero at the tip (3), and it stayed so through later reads, restarts and a rewrite (4): the base keeps `entries-read` as at the rewrite, and the incr replays each read as `XCLAIM … LASTID`, which moves `last-delivered-id` alone. broker's groups read nonzero at the tip on its 2026-12-01 run; that this was why there isn't measured.
- **The line's user needs `%R~* +scan +xinfo|stream +xinfo|groups`**, the narrowest measured (narrow `~*` to the streams' prefix where there is one). That reads all three, and refuses `TYPE`, `INFO`, `XRANGE` and `XINFO CONSUMERS`; without `+scan` or a key pattern, the listing or `XINFO` is refused, and `ACL LOG` logs each refusal.

### Valkey

A `datastore redis <unit>` line covers Ubuntu's `valkey-server` too (7.2 in `noble-updates`), which takes Redis's commands and replies, and co-installs with `redis-server` (#706). It renames everything: `valkey-server.service`, `/etc/valkey/valkey.conf`, `/var/lib/valkey`, `/var/log/valkey`, and its `valkey-tools` ships `valkey-cli` and `valkey-check-rdb`, no `redis-cli`. `valkey-redis-compat` only links `redis-cli`, `redis-check-rdb`, `redis-check-aof` and `redis-benchmark` to Valkey's; it replaces `redis-server` and `redis-tools`, and its migration moves `/var/lib/redis` to `/var/lib/redis-old`, which a `redis` prune counts as its data. So the scripts take the client by the server the unit runs: `valkey-cli` and `valkey-check-rdb` for `valkey-server`, `redis-cli` and `redis-check-rdb` otherwise. The server is the one `ExecStart`'s `path=` names (an `@` prefix makes argv[0] anything), or the one `env` runs; through a wrapper, the running main process's binary; else the unit's name, Valkey's where it starts with `valkey`. A Valkey host needs `valkey-tools`, not `redis-tools`. `valkey-cli` takes `REDISCLI_AUTH`, and answers an anonymous command with the same `NOAUTH`; its log's banner and shutdown say `Valkey`, which the restart check reads (measured on 7.2.14).
- **Its AOF is Redis's multi-part AOF**: the same manifest and base line, which `aof-base` records and `redis-aof:<unit>` reads, and the same `aof_rewrites` and `aof_last_rewrite_*`, reset with the process, so a before-and-after across a restart reads nothing (measured on 7.2.14; "After a restart" above).
- **The default `redis` hold step takes `valkey-server valkey-tools` too** ([knob.md](knob.md)): its postinst restarts the unit on an upgrade, so in the bulk it would restart outside a held step. A host's own `hold … redis` line replaces the default, so it must name them itself: one that leaves an installed server uncovered is the knob finding `hold:<server>`.
- **The probe reads Valkey as its own engine, `valkey`**, by its unit, `valkey-cli INFO` at the address its own file sets, over TCP wherever it has a port, a `unixsocket`'s too, since the probe isn't root and `unixsocketperm` usually keeps the socket to the server's own user, and `/var/log/valkey`; a stopped engine lists no listeners, since its port may be the other's, and prunes it as `--component valkey`. A datastore line counts for the engine its unit runs, so a `redis-server` kept stopped for rollback reads by its own idleness: `dormant` after 30 days, until a `keep:redis` exception covers it or it's removed.

## Qdrant

### The recovery point

Each collection's exact point count, kept on the node, then a full-storage snapshot through its API (`POST /snapshots?wait=true`), as #367 decided. **Copy it out of the container:** its snapshots directory isn't on a volume, so under `docker run --rm` the next restart deletes it (co-index: 1.56 GB in 48 s). The copy counts when it reads back with `tar -tf`, at mode 600, with its sha256 read; then delete the copy inside. The API key never reaches a command line (#367).

**A `backup` line that covers it changes the snapshot, not the counts** (#848). Its unit takes the snapshot and writes it off the node, so `recovery-point.sh` takes none and asks Docker nothing. It still counts each collection into the run first, and starts the unit only once every Qdrant the line covers is counted, then every Redis saved. A key file or an API that can't be read refuses the run before anything is written; a count that fails later fails the recovery point, with the unit not started. `backup[].counted_first` lists what was counted. So a Qdrant that's down stops the recovery point, whichever way its snapshot leaves the node.

### After a restart

Its collections are checked against the recovery point's counts after the boot, a dump's or a backup unit's alike. A record from before #848 holds none under a `backup` line: the check reads `null`, and `next` or the evidence says to list them by hand. A held step that restarted it gets the same check (Docker's restart does, through `Requires=`). The check asks once a second, for up to `--health-within` seconds, while it loads its collections; a held step's span budgets that time on top of its health checks (CR 218). Clients may still be writing, so a count may move either way: only a collection gone or emptied is a loss, and counts that can't be read fail. A real query stays a `health` line, since the embedding model is the host's own.

## Going back from 26.04 to 24.04

Ubuntu 26.04 ships a newer major version of Postgres, Redis and Valkey. **For the two tried, the old version can't read the new one's backup,** so once a host moved to 26.04 has taken writes, restoring that backup on 24.04 isn't a way back:
- **Postgres 18 to 16:** 16's `pg_restore` refuses 18's archive (`unsupported version (1.16) in file header`). A plain SQL dump taken by 18 does load into 16, once its `SET transaction_timeout` line is removed, as long as the schema uses nothing 16 lacks.
- **Valkey 9.0 to 7.2:** 7.2 refuses an RDB file 9.0 saved, and exits at start (`Wrong signature trying to load DB from file`).

Read 2026-12-29 with seeded data on exe.dev VMs (#935), and again the same day in upstream's containers. Redis 8.0 to 7.0, and Qdrant, weren't tried. What a move does about it is the executor's: until the new VM takes writes, the old VM's own store is still whole ([rebuild.md](rebuild.md#a-rebuilds-cutover)).
