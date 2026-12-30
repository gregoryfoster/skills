# Moving a host onto a new VM

The knob's rebuild section ([knob.md](knob.md), #673) says how an executor moves a host onto a new VM: it rehearses there well before the cutover, running `rebuild-install`, then `rebuild-restore` and each `rebuild-check`. No script here runs any of them. This page is the contract between that executor, the host's own commands, and `recovery-point.sh`, which takes what a host with a `datastore` is restored from (#935).

## The plan's section

A `[host <name>]` section of a plan ([executor.md](executor.md#the-plan-file)) approves a patch run or a rebuild, never both:

```
plan move-web-1-2026-12-30
approved 2026-12-30T15:02:11Z owner, by passkey
not-after 2026-12-30T23:00:00Z

[host web-1]
rebuild
offnode backup-log
```

- **It approves the recovery point alone,** under the checks any plan gets: it covers the host, and `not-after` hasn't passed. `apply.sh` and `reboot-chain.sh` refuse it.
- **A rebuild gets a plan file of its own.** A skill from before #935 reads `rebuild` as a malformed line, and that refuses the whole file, every other host's section included.
- **The recovery point has to be whole when it's taken,** since no bulk follows to refuse a bad one. `recovery-point.sh` refuses, with nothing written, where it would dump a data store (one no usable `backup` line covers, or `--dump`), and where a `backup` line has no one `object=` pattern. It fails, with no record, where the run's own log names no object, or two: `backup[].object_not_found` says which. The host's `inflight` lines must print `0`, as before any recovery point.
- **Take one for the rehearsal and one at the cutover, each in its own run directory:** `/var/backups/patching-hosts-rebuild-<UTC>` by default. The probe counts only `patching-hosts-<UTC>` as a patch run, so a rebuild moves neither the cadence nor `last_run`. A `--run` under a patch run's name is refused, and so is a directory that holds a recovery point already.
- **A patch run never uses it:** its record says `rebuild <plan id>`, which the bulk refuses.

## `REBUILD_OBJECTS`

The executor sets it for each run of `rebuild-restore`: one line per backup unit that ran, `<unit> <object>`, as that recovery point's record has them on its `object` lines, and its JSON in `backup[]`:

```
app-backup.service app/20261229T151725Z.dump
```

- **On a host with a `datastore`, `rebuild-restore` refuses to run without it,** and never falls back to the latest object: the latest can be older than the cutover's, or not the one that was rehearsed. On a host with none, it's unset.
- **It holds names, never a secret.** What `rebuild-secret` names travels as files, never in it.
- **`sudo` drops it by default,** so a restore that uses `sudo` passes it on: `sudo --preserve-env=REBUILD_OBJECTS <command>`.

**The restore runs on the new VM while the old one still holds the host's name,** so:
- **reach the store by loopback or its local socket,** never by the host's own name or address. That's still the old VM, and the restore would overwrite production, or drop it;
- **create the roles first,** with the settings they have in every database (`ALTER ROLE ... SET`). `pg_dump -Fc` holds neither, and without the roles the restore fails. The roles `recovery-point.sh` writes under `local` hold password hashes and stay on the old VM.

### What Postgres restores only with `--create`

**A restore into a database made beforehand loses what belongs to the database itself, and still exits 0:**
- its owner. Without it, the application's role may not be able to create a table;
- its settings, `ALTER DATABASE ... SET` and `ALTER ROLE ... IN DATABASE ... SET`;
- its grants and revokes, such as `GRANT CONNECT ON DATABASE`. A lost `REVOKE` lets in roles that were kept out.

The dump holds all of these, but `pg_restore` applies them only with `--create`. Tables keep their own grants either way. There are two ways to keep the rest, and each can run again at the cutover, over the rehearsal's database.

**With `--create`,** the database's name comes from the dump, and `-d` names another one to connect to:

```bash
pg_restore --clean --if-exists --create --exit-on-error -d postgres <dump>
```

- **`--clean --if-exists` drops the database first,** if it's there, so the rule above about loopback matters most here.
- **Keep `--exit-on-error`.** The drop fails while a session is open on the database. Without the flag, `pg_restore` goes on and loads the data into the old one: a table with no primary key then holds each row twice.
- **Leave out `--no-owner` and `--no-privileges`:** they drop the owner and the grants, `--create` or not.

**By hand,** print the lines once, and keep them with the host's restore:

```bash
pg_restore --create --schema-only --file=- <dump> | grep -E '^(ALTER|GRANT|REVOKE) .*DATABASE '
```

Then apply them at every restore, since dropping the database drops them too:

```bash
dropdb --if-exists <db> &&
createdb <db> &&
pg_restore --exit-on-error -d <db> <dump> &&
psql -X -v ON_ERROR_STOP=1 -d postgres -f <lines>
```

These lines leave out who made a grant. One made by a role that held it `WITH GRANT OPTION` comes back as the owner's own.

Each command above was run twice in a row on 2026-12-29, restoring a dump from Postgres 16.16 into 16.16 and into 18.7 (#944).

**Either way, a `rebuild-check` tests them,** since the restore's exit status doesn't. Run these on the old VM, keep the output, and compare it with the same queries on the new one:

```sql
select d.datdba::regrole, a::text
from pg_database d
left join unnest(coalesce(d.datacl, acldefault('d', d.datdba))) a on true
where d.datname = '<db>' order by a::text collate "C";

select coalesce(r.rolname, '(every role)'), c
from pg_db_role_setting s
join pg_database d on d.oid = s.setdatabase
left join pg_roles r on r.oid = s.setrole
cross join unnest(s.setconfig) c
where d.datname = '<db>' order by 1, c collate "C";
```

- **They compare names, not ids.** The database's id changes at every restore, and a role's can differ on a new server, so raw `datdba`, `setdatabase` and `setrole` can fail a good restore.
- **They compare one grant or setting per row, sorted.** A good restore can store the same grants in another order, or store none where they equal the default. `collate "C"` keeps the order the same on servers with different locales.
- **Keep the `left join` to `pg_roles`.** A setting for every role is stored with role 0, which has no row there.
- **A row that starts with `=` is every role's.** `=Tc/<owner>` is the default, where every role may connect.

The queries were tried on 2026-12-30, from Postgres 16.15 into 16.15 and 18.7, with the roles created in another order (#948). They matched after each good restore, and differed without the owner, a setting, a grant or a revoke. No other version was tried.

## What the knob names for a move

- **`rebuild-unit <unit>`:** a timer, or another unit, that writes, consumes or checks in as this host, and is neither a `service` nor a `restarter`, such as a scraper's or a sweep's. Without it, the old VM goes on writing after its last backup. A unit that `service`, `restarter` or `backup` also names is `rebuild-unit-named`: each has its own place in the order. Whether an enabled timer no line names stops the move is the executor's to decide; no script here looks for one.
- **`rebuild-gate-close <command>` and `rebuild-gate-open <command>`:** what keeps other hosts out of a Redis, Valkey or Qdrant this one serves, since stopping the host's own units doesn't. Closed, the store answers its own host and no other, so the backup, the restore and the checks still work. Each can be run twice, and must exit 0. **Closed survives a restart of the store,** since one that listens on the host's own address is restarted during the move. One line without the other is `rebuild-gate-half`. Whether a host may move with neither is the executor's to decide.
- **`rebuild-leaves <what>` or `rebuild-leaves none`:** if the backup runs right after every writer stops, what does it leave behind? A backup can succeed and still skip files, such as those changed in its last few minutes: `rebuild-leaves files under data/ changed in the last 10 minutes`. It's text for a person and for the plan, never a command or a pattern, and it names no secret. It's the owner's claim, as `rebuild-sync none` is: no script here checks it.
  - A host with a `backup` line and a rebuild section of its own needs one, or it's `rebuild-incomplete`.
  - Something left, beside `rebuild-sync none`, is `rebuild-leaves-unshipped`: nothing would carry it.
- **`rebuild-secret <path>`:** a file carried over from the old VM, by absolute path (`rebuild-secret-path` otherwise). No script here opens one.
- **`rebuild-step <host> <name> <command>` and `rebuild-undo <host> <name> <command>`:** in a dependent's own knob, each step it runs when `<host>` moves, with its undo. A step with none is `rebuild-no-undo`, since the move couldn't be rolled back.

A section missing the image, install, restore, sync or a check is `rebuild-incomplete`. `read-knob.sh` prints the section as `rebuild`, or null.

## A rebuild's cutover

**On the old VM, in this order:**
1. close the gate;
2. stop the `rebuild-unit` units and the skill's own two timers (below), then the `restarter` units, then the `service` units. A unit that is itself a declared data store stays up until step 6;
3. wait for every `inflight` line to print `0`. A job a timer had already started finishes here, within the same wait;
4. run `rebuild-sync`;
5. run `recovery-point.sh`, with the backup's timer still active: with none, systemd keeps no state of the run (#862);
6. stop the backup's timer, then the data stores.

**On the new VM:**
1. from the install until step 4, its gate is closed and its `rebuild-unit` units are stopped;
2. run `rebuild-restore` with that recovery point's `REBUILD_OBJECTS`, then each `rebuild-check`;
3. once it holds the host's name, start the services;
4. then the `rebuild-unit` units, open the gate, and start the backup's timer last.

**If the move is undone,** the old VM's units start again, and its gate is opened again. Where the new VM runs Ubuntu 26.04, what its stores wrote can't be restored on 24.04 as it is ([datastores.md](datastores.md#going-back-from-2604-to-2404)), so that's settled before it takes writes.

The rehearsal, earlier, takes its own recovery point and runs the same restore and checks, while the host serves.

**`rebuild-sync` (#716) runs on the old VM:**
- after the host's `restarter` and `service` units are stopped and every `inflight` line prints `0`, and before the cutover's recovery point;
- it must exit 0. What a failure does is the executor's own rollback, never this skill's: no script here runs it;
- the cutover's `rebuild-restore` then takes what it wrote, so nothing written between the rehearsal and the cutover is lost.
- **it also ships what `rebuild-leaves` names,** since every writer has stopped by then. **A `rebuild-check` proves those files arrived:** the line is a claim, and so is a sync that exits 0.

`rebuild-sync none` runs nothing: it's the owner's claim that the host keeps no state beyond its repo, its image and its `rebuild-secret` files, never inferred. A section of the host's own without the line is `rebuild-incomplete`. It changes nothing for a declared `datastore`, which keeps its recovery point through `recovery-point.sh`; the sync is the host's own command, and may well start the backup unit a `backup` line names.

## The skill's own timers

Neither needs a `rebuild-unit` line. Both check in as the host, so only one VM may run them at a time.

**The daily report moves with the host** (#486, [report.md](report.md)). A host whose knob has a `report` line reports once a day, and the cohort's service plans nothing for one with no reading in 36 hours. So the executor carries it, whatever the knob's rebuild section says:
- **In the rehearsal,** on `<name>-next`: run `install-report.sh --host <name>` from the checkout `rebuild-install` made, and copy the key file `read-knob.sh` prints as `report.key_file` from the old VM, with its mode and owner, as a `rebuild-secret` is copied. The key is minted for `<name>`, which the new VM becomes, so the same key serves.
- **The timer stays off until the cutover renames the VM.** The old VM's stops with its `rebuild-unit` units, step 2 above. Before then, `<name>-next` would push under `<name>`'s key, and the service would take it as `<name>`'s reading.
- **After the cutover:** `systemctl enable --now patching-hosts-report.timer` (`--now` starts it: a plain `enable` waits for a boot the cutover may not do), then `systemctl start patching-hosts-report.service` as the move's last check. A non-zero exit stops the move, rather than the host going stale a day and a half later.

**So does the patch-due check** (#625, [due.md](due.md)), on a host whose knob has a `patch-due` line. Its timer checks in as the host every hour:
- **In the rehearsal,** run `install-due.sh --host <name>` from the same checkout, and copy the key file `read-knob.sh` prints as `patch_due.key_file`, with its mode and owner. The monitor stays the same.
- **The timer stays off until the cutover renames the VM,** and the old VM's stops at step 2 above. Two VMs checking in would hide each other's silence.
- **Carry the run history first,** or the new VM has no run on record: the check reads `no-run`, and pages if anything is pending. From the old VM's `/var/backups`, that's each `patching-hosts-<UTC>` directory with only its `steps` and `reboot-chain.unit` files, and `patching-hosts-last-reading`; and `/var/lib/patching-hosts-report/quiet-reading`. Leave the rest behind: those are dumps and roles, under their own retention.
- **After the cutover:** `systemctl start patching-hosts-due.service`, then `systemctl enable --now patching-hosts-due.timer`. A non-zero exit means co-status didn't take the check-in, and stops the move.

## Which version reads which line

**An older skill reads what #935 added as malformed,** so each line waits for every reader that meets it:

| Line | Needs #935's version first in | An older one there |
|---|---|---|
| `rebuild-unit`, `rebuild-gate-close`, `rebuild-gate-open`, `rebuild-leaves` in the knob | the host's own checkout and release, and the executor | `unknown directive`: the host is report-only, so nothing is applied |
| `rebuild` in a plan | whichever copy of the skill the executor runs on the host | refuses every step under that plan file |
