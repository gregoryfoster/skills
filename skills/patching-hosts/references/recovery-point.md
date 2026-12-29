# The recovery point

Section 2 of [run.md](run.md) in full. A § number here is run.md's.

Every host records its before-versions, which the bulk writes to its run directory (below). A host that declares a `datastore` also needs a dump that has left the node before the apply. `recovery-point.sh --approve --retain-until <date>` takes it, as below, and writes the record the bulk reads from the directory passed as its `--run`. **A host with none, such as a pure bus worker, has nothing to dump, and skips `recovery-point.sh`**, which exits 3 there: `recovery-point: refused: the knob declares no datastore, so there's nothing to dump: a host with none needs only its before-versions, which apply.sh records`. Its bulk takes no `--run`: it makes `/var/backups/patching-hosts-<UTC>` itself, records the before-versions there, and prints it as its JSON's `run`, which each held step and the reboot chain take. Like a step, it takes minutes: run it in the background. Each disk it writes, the run's and Docker's root for a Qdrant snapshot, must hold its share with §3's 128 MiB floor still free.

- **Prefer the host's own backup regime** when one exists and succeeded recently, for the datastores it covers: its `backup` line names them, and the rest are dumped. Start it by hand, then confirm the new object, its verification and its check-in (CannObserv/watcher#331).
  First, each Qdrant it covers is counted for the check after a restart, and each Redis saved, since the unit ships the RDB file as it stands ([datastores.md](datastores.md#the-recovery-point)).
- **Otherwise, dump each data store as root**, mode 600 from creation. A `>` from the session shell can't write to `/var/backups` (CannObserv/address-validator#235):

  ```
  sudo -u postgres pg_dump -Fc <db> | sudo sh -c 'umask 077; cat > /var/backups/<db>-<utc>.dump'; \
    echo "${PIPESTATUS[@]}"                                               # gate 1: must be "0 0"
  sudo pg_restore --list /var/backups/<db>-<utc>.dump >/dev/null          # gate 2: the TOC
  sudo pg_restore -f /dev/null /var/backups/<db>-<utc>.dump               # gate 3: a full read
  stat -c %a /var/backups/<db>-<utc>.dump                                  # 600
  sha256sum /var/backups/<db>-<utc>.dump
  ```

  **`--list` alone isn't a gate.** A custom-format dump written to a pipe puts its table of contents first, so a dump cut off mid-data (pg_dump killed, disk full) still lists cleanly. The pipeline's exit status and a full read are what catch it. watcher's backup regime does the full read too.

  **Send the pipeline and gate 1 as one command.** `PIPESTATUS` belongs to the shell that ran the pipeline, and an agent's tool starts a fresh shell for each call. There, it describes whatever that shell ran last, not the dump.

  For Redis and Qdrant, each with what it takes, the logins and the snapshots: [datastores.md](datastores.md).

  A unit may carry its suffix or not: `postgresql@16-main` is `postgresql@16-main.service`, as in the knob. A `dump` is a file meant to leave the node, and the owner attests each one with `--offnode-sha256`, typed from their own copy. A `backup` is the host's own backup unit, which writes off the node itself, and one the knob's `backup` lines name (or the service a named timer starts), with the datastore units it covered (`<unit>:<db>` per database, [knob.md](knob.md), #480): its run must have *started* after `began` and succeeded, read from systemd, or from the record's `ran` line where systemd holds none, as after a boot (#862). It stands in for the dumps of those datastores and no others, which its knob line must name too, and the owner names its object with `--offnode-object`. The script shows the run's own log, by its invocation ID, where the name usually is: what the unit said it wrote, not proof that the object left the node (#682). Its secrets are redacted by name only, best-effort, as `live_args`' are ([impact.md](impact.md)), so read it before you copy it: a failed run's is shown too, and either can name the bucket. So a public record takes only the counts and `backup[].object`, and that only where its `object=` pattern leaves the bucket out (#900). A datastore or database no backup covered needs its own dump. A `local` file, such as the globals dump, stays on the node and is never attested, and so does a Qdrant's `counts` file, which the checks after a restart read. `retain` is the stated retention. **When it comes, delete the files and keep the directory,** with its `steps`: it is the run's record, and the probe dates the last run by it. co-index's were deleted whole, and its cadence read seven weeks missed with two runs in between (#829). `personal` flags a dump that holds personal data. `persistence` says how each Redis keeps what it holds, read from its own file and arguments, whether it was dumped or shipped by a backup. `rebuild <plan id>` marks one taken to move the host ([rebuild.md](rebuild.md), #935), which the bulk refuses. The bulk refuses a record that began more than 24 hours ago, or that misses a database a `datastore` line names.
- **A Redis restore under `appendonly yes` isn't a copy of the RDB file**, but the file staged as the AOF's base (#381; [datastores.md](datastores.md#a-restore-under-appendonly-yes)).
- A package rollback reinstalls the recorded version. Where the image carries `docker-clean`, as exeuntu does, apt's `.deb` cache is emptied after every dpkg run, so fetch it from snapshot.ubuntu.com ([the image's packages](environments/exe-dev-packages.md)).
