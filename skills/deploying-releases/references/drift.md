# The drift check: does live lag main, or the host live?

Once units run releases, a merge changes nothing production runs until `scripts/deploy.sh` does, and nothing else reports a merge that was never deployed. Nor does anything report a host that has drifted from the live release: a unit edited in place, a `systemctl edit` drop-in, a host config never installed, or a deploy cut short. The drift check is one stdlib-only module that `install.sh --drift` copies in under the core's markers ([#641](https://github.com/gregoryfoster/skills/issues/641), decisions C1–C3; the host half from version 2, [#741](https://github.com/gregoryfoster/skills/issues/741)). It's seeded from CannObserv/broker's `src/broker/drift.py` at `ed8d138eb627`, with broker's `checkin` and `revision` folded in, and archiver's units tests ported into the consumer's copy.

## What it says

Hourly, from `<p>-drift.timer`, it asks GitHub how far the live release's `REVISION` is behind `main`, and checks in to a co-status monitor:

| Verdict | When | Check-in | Exit |
|---|---|---|---|
| ok | live is `main`; behind only in paths that never run; behind in code within the grace; and the host matches | `ok` | 0 |
| alert, `fault` its kind | `lag`: code has waited past the grace since the push that brought it (names `main`'s CI); `off_main`; `unstamped` (`dev`, `unknown`, not a commit id); `unproved`, `unit` and `host_config` (below); `test` | `alert` | 0 |
| nothing | GitHub can't say (a refusal, a timeout, an unexpected answer, or a repo GitHub won't show) and the host matches; or the host half hit a bug, with its traceback, and GitHub had no alert (one it had is sent, saying the host check failed) | none, so the monitor's grace reads `missing` | 1 |
| refused | the table is missing or wrong, Python is older than 3.11, or `auth = "token"` has no `github-token` credential | none, and nothing asked | 2 |

No monitor, no key, or co-status refusing the check-in is also exit 1. One `drift check` record per run on stdout, a JSON line with `revision`, `main`, `kind`, `body`, `clock`, `host` and `checkin`. An answer of an unexpected shape adds an `unexpected answer` record before it, with the traceback.

**`clock`** (version 3, [#787](https://github.com/gregoryfoster/skills/issues/787)) says how the clock's push was found, in the record and in the check-in's `variables`, so a template need not parse the body. The values:
- `measured`: the push brought code.
- `within_grace`: a push inside the grace, not shown to bring code, so maybe docs only. The verdict is ok either way.
- `walk_limit`: the first push past the walk ([below](#githubs-budget)).
- `""`: the verdict has no clock.

**A 404 is checked against the repo.** Every earlier copy read a 404 on live's commit as `off_main`, an alert. But GitHub answers 404 everywhere for a private repo read anonymously, or by a token without access, which would alert every hour. The module asks for the repo itself first: a repo GitHub won't show is silence.

## The host half

Each run also compares the host with the live release. It reads files only: no GitHub request, no D-Bus. The rules are a copy of the core's (`is_unit_name`, `target_of`, `units_for`, the unit `cmp`, the `HOST_CONFIGS` half of `compare_host_configs`), and this repo's differential test runs the core's bash and the module over the same unit sets, so neither copy changes alone.

- **`unproved`** (version 5, [#925](https://github.com/gregoryfoster/skills/issues/925)): the core's `live.unproved` [mark](hook-contract.md#a-target-not-yet-proved) stands, so `live` names a build its services may not run. The body names that build, the last one proved (or `none`), and `scripts/deploy.sh --target live --verify <sha12>`. `--no-restart` leaves the mark on purpose, so an hourly run before its `--verify` sends one notice. A core older than version 4 leaves no mark, and `dev.unproved` isn't read.
- **`unit`:** a live unit that isn't installed, differs from the release's, or carries a drop-in the release doesn't own. Drop-ins are read from `<unit>.d/*.conf` and each dash prefix's (`acme-.service.d/` reaches every `acme-*.service`), under `/etc/systemd/system`, `/etc/systemd/system.control`, `/run/systemd/system`, `/run/systemd/system.control` and `/usr/local/lib/systemd/system` (a template's and every instance's), since `systemctl edit` leaves the unit byte-identical. The remedy is removing the drop-in and `systemctl daemon-reload`, or putting it in the release; a deploy of the live build puts the release's units back.
- **`host_config`:** a `host_configs` file that isn't installed, differs, or can't be read at its destination. It's installed by hand, in a window, as the core notes it. A file the release doesn't have is skipped, as the core skips it.
- **Live units only,** by the core's `target_of`: dev runs another build. A unit installed but in no release is named in the body, never a fault.
- **Never mid-deploy.** The core switches the link before it installs the units, and holds `flock` on `/srv/<p>` throughout. The check takes that lock shared for the milliseconds it reads the host, and while a deploy holds it, reads the host next run instead. A deploy starting in those milliseconds is refused as "another deploy is running"; run it again.

**One check-in carries one fault,** so the kinds rank: `unstamped` > `off_main` > `unproved` > `unit` > `lag` > `host_config`. The fault's own findings lead the body, which names every finding, and `variables.host` lists the host's. A host finding is sent even when GitHub is silent, and the body says GitHub didn't answer. co-status reports a fault once and then only per the monitor's `renotify_seconds`, so a `host_config` alert is one notice, then quiet until it clears. When a higher fault clears and a lower one stays, the key changes, and co-status reports the lower one as a new fault.

**What the unit's sandbox can read** [measured, systemd 255 container]: units and drop-ins (root 0644), a `postgres:postgres 0644` file, and the core's mark, whose target needn't exist. A root 0600 file is `Permission denied`, which is a `host_config` fault that says so: drop it from `host_configs`, or make it world-readable. A destination under `/home`, `/root` or `/run/user` is refused in the table, since `ProtectHome=yes` hides it whatever its mode. No cohort host was measured.

**Not seen:** a unit file restored by hand without `daemon-reload` reads as the release's while systemd still runs the old one, and type-wide drop-ins (`service.d/`) and `/usr/lib`'s are never the project's.

## Install

1. **From the release root**, `bash "<install.sh>" --drift`. That's the repo root, or `--repo <repo>/<SERVICE_DIR>` when `SERVICE_DIR` isn't `.` (provisioner), since the module reads `REVISION` and `pyproject.toml` beside itself. It writes `scripts/deploy_drift.py` and, once, `tests/deploy/test_deploy_drift.py`, which is the repo's from then on: to take a newer one, delete it and run this again, or apply its diff by hand.
2. **Fill in the two tables** in `pyproject.toml`: what a release runs, and what in it production never runs:

   ```toml
   [tool.deploying-releases.drift]
   repo = "CannObserv/acme"
   runtime_paths = ["src/*", "alembic/*", "alembic.ini", "deploy/acme-*", "scripts/deploy_drift.py"]
   monitor = "01M46EXP45TVCVAMQXK043N1Q7"

   [tool.deploying-releases.not_run]
   ".github" = "CI"
   docs = "prose"
   scripts = "the deploy and developer tools, run from the checkout"
   tests = "the suite"
   ```

   **Every directory gets a decision** ([#886](https://github.com/gregoryfoster/skills/issues/886)). Each file git tracks under a top-level directory counts, or it's under a path `not_run` names, with why. A pattern that counts part of a directory settles that part alone: with `src/*.py`, `src/acme/templates/` still needs one. A `not_run` path is a directory at any depth, never a pattern, and is quoted when it holds a dot or a slash. The copied test reads this table and the module never does, so it changes nothing on a host. It's in `pyproject.toml`, which always counts, so a new entry is a change to deploy.

   The drift table's keys:

   | Key | Default | Meaning |
   |---|---|---|
   | `repo` | — | `<owner>/<name>`; with the core, its `GITHUB_REPO` |
   | `runtime_paths` | — | What a release runs, relative to the release root, as `fnmatchcase` patterns (`*` crosses `/`). `pyproject.toml` and `uv.lock` always count |
   | `service_dir` | `"."` | Where the release root is in the repo; with the core, its `SERVICE_DIR`. GitHub names files from the repo's root, so a wrong one counts nothing: an ok forever |
   | `grace` | `"8h"` | How long code may wait undeployed; hours or minutes (`"90m"`) |
   | `monitor` | none | The co-status monitor's id. Without it, the check runs and sends nothing, so the unit can ship first |
   | `checkin_url` | `http://status:9000/api/v1/monitors` | co-status's monitors base. A wrong one inverts the monitor (healthy reads dead), so it lives in the committed table, never on a host |
   | `auth` | `"anonymous"` | `"token"` for a private repo, or a public one whose host shares [its anonymous budget](#githubs-budget) |
   | `workflow` | `"ci.yml"` | The CI workflow whose push runs date each push; with the core, its `CI_WORKFLOW`. `""` under `CI=none`: each commit is dated by its own commit date, an alert sooner, never later |
   | `units_dir` | `"deploy"` | Where the units are, under the release root; with the core, its `UNITS_DIR`. The units' prefix is that of the one `<p>-drift.service` there that runs `scripts/deploy_drift.py` |
   | `host_configs` | `[]` | Files the operator installs by hand, `"<file>=<installed path>"`, the file under `units_dir` and the path absolute; with the core, its `HOST_CONFIGS` |

   An unknown key is refused, so a typo can't go unnoticed.
3. **Render the units** from `assets/units/drift.service.tmpl` and `drift.timer.tmpl`, substituting `<PROJECT>`. Under `auth = "token"`, uncomment the `github-token` pair.
4. **Exclude the module from ruff:** `extend-exclude = ["scripts/deploy_drift.py"]`. `install.sh` names this, and a missing table, on every run.
5. **Run the copied test**, which holds:
   - the module unedited;
   - the table loading;
   - every path, script and module a unit runs counting, a script run through python or a shell (`sh`, `bash`, `dash`) too. A module is looked up at the root, under `src/`, in each `[tool.uv.workspace]` member, and where hatch's `packages` say; one found nowhere fails;
   - every file that a counted shell script sources counting, through the chain, whatever `not_run` says of it ([#894](https://github.com/gregoryfoster/skills/issues/894));
   - every directory in the release counted or declared, and every `not_run` entry giving a reason and excusing something;
   - every unit the deploy installs counting;
   - the drift unit's shape;
   - `service_dir` being where the release root is in the checkout;
   - with the core, `repo`, `workflow`, `units_dir` and `host_configs` agreeing with the hooks;
   - the drift unit naming the project and running live, and every `host_configs` file in the release.

   A new directory that neither table names fails here, not silently on the host.

   **What the test can't see,** so name it in `runtime_paths` by hand:
   - a file at the release's root that production reads (`alembic.ini`), unless a script sources it;
   - a script the *service's own process* runs from a directory `not_run` names (replicator's `browser_exec.sh`, which Playwright launches);
   - a script that another script runs (`bash x.sh`), or one that a Python script imports;
   - a file sourced by a path the test can't work out. It reads a literal path, and one after a single expansion (`${HERE}/x.sh`, `$(dirname "$0")/x.sh`), looked up beside the script, then in each directory above it. A path all in a variable (`. "$HOOKS"`) or with an expansion further in (`${HERE}/${name}.sh`) passes in silence. It isn't a warning, because some repos' pytest makes a warning an error.
6. **With the core, in the hooks:**
   - `verify` returns 2 for `<p>-drift.service`: its exit code is GitHub's state, not the build's.
   - `ENABLE_NEW` names `<p>-drift.timer` only once the monitor exists. It enables only a unit that deploy adds, read from the checkout's hooks. When the units went in before the monitor, or from a checkout not yet pulled, enable the timer by hand: `sudo systemctl enable --now <p>-drift.timer`.

**From version 1:** `install.sh --drift` (a reviewable diff), then delete `tests/deploy/test_deploy_drift.py` and run it again for the new test, then add `host_configs` (and `units_dir`, if it isn't `deploy`). Nothing changes on the host or in the units. The later **From version** notes apply too.

**From version 2:** `install.sh --drift --check` reads `drift 2 5`, and `install.sh --drift` takes the diff straight to version 5. The repo's test stays as it is. Version 3's changes are below, and the later ones under **From version 3** and **From version 4**:
- Within the walk limit, the body is unchanged.
- Past the limit, it says "or later" after the push's time and "walk limit 8 reached" in the parentheses.
- A template or match that runs up to `the clock started at the push of <time>` still matches. One that runs on to `<time> (` doesn't, in that case alone.
- Every check-in carries `variables.clock`. `metadata` and the fault key are unchanged.

**From version 3:** `install.sh --drift --check` reads `drift 3 5`, and `install.sh --drift` takes the diff. The repo's test stays as it is. Version 4 ([#795](https://github.com/gregoryfoster/skills/issues/795)) changes one case: the host half hitting a bug. GitHub's verdict is kept, with its `live`, `main` and `clock`, and its body is followed by the host failure. A verdict with no alert still becomes silence:
- An unstamped alert sends `live: unknown`, as an unstamped release always should. Before, it sent what `REVISION` read as: `dev` when the file is absent, or a value that names no commit.
- The silent run's record keeps GitHub's `clock`, which it had dropped, and GitHub's body, such as why GitHub didn't answer. Before, the body was the host failure alone.

**From version 4:** `install.sh --drift --check` reads `drift 4 5`, and `install.sh --drift` takes the diff. The repo's test, the table and the units stay as they are. Version 5 adds the `unproved` fault, which needs core version 4. It runs once a deploy puts it live.

**A test copied before #886** asked only about what the units name, so it passes with `templates/` or `alembic/` in neither table. **One copied before #894** passes when `not_run` covers a script that a counted one sources. `install.sh --drift --check` still reads `current 5 5`, and names a copy that lags on stderr. An unedited one: delete it and run `install.sh --drift`. An edited one: merge by hand, or delete it if the new test covers the edit (a module under `src/`, a test holding paths no unit names). Then run it, and put each directory it lists in one of the tables, and each sourced script in `runtime_paths`. The module's version doesn't change.

**The timer's comment,** in a repo that rendered `deploy/<p>-drift.timer` before core version 3 ([#844](https://github.com/gregoryfoster/skills/issues/844)): it says `systemctl disable --now` silences a lag. It doesn't ([below](#silencing-a-lag-kept-on-purpose)). The template reaches no existing repo, so replace the comment with the one in `assets/units/drift.timer.tmpl`. The next deploy reinstalls the timer.

## Silencing a lag kept on purpose

It takes both steps. With the timer alone stopped, the monitor pages `missing` 2.5 h after the last check-in. With the monitor alone paused, co-status still sends an `alert` check-in's notice.

- **Pause:** `sudo systemctl disable --now <p>-drift.timer`, then `PATCH` the monitor to `{"enabled": false}`.
- **Resume:** `sudo systemctl enable --now <p>-drift.timer`, then `sudo systemctl start <p>-drift.service` for a check-in now, and only then `PATCH` it to `{"enabled": true}`. Enabled before a check-in, it pages `missing`.

The `PATCH` goes to `<checkin_url>/<monitor>` with the check-in key as `X-API-Key`, read from its file on curl's stdin (`-H @-`), never on the command line:

```bash
sudo sh -c 'printf "X-API-Key: "; cat /etc/<p>/status-checkin.key' |
  curl -fsS -X PATCH -H @- -H 'Content-Type: application/json' -d '{"enabled": false}' \
    http://status:9000/api/v1/monitors/<monitor>
```

## The operator's prerequisites

In the host's own session:

1. **A co-status monitor** that expects a check-in every 3,600 s with a 5,400 s grace, so one missed run is absorbed and two alarm. Its id goes in `monitor`.
2. **Its key** at `/etc/<p>/status-checkin.key`, `root 0400`.
3. **Under `auth = "token"`,** a read-only token at `/etc/<p>/github-token`, `root 0400`: a fine-grained token with Contents and Actions read on the one repo.
4. **The tailnet rule** to `status:9000`.
5. **Prove the channel** with one deliberate alert:

   ```bash
   sudo systemd-run --wait --pipe -p DynamicUser=yes -p WorkingDirectory=/srv/<p>/live \
     -p LoadCredential=status-checkin-key:/etc/<p>/status-checkin.key \
     /srv/<p>/live/.venv/bin/python scripts/deploy_drift.py --test-alert
   ```

6. **Only then, the timer:** `sudo systemctl enable --now <p>-drift.timer`. With no monitor, every run exits 1.

## GitHub's budget

Anonymous requests are 60 an hour per outbound address, shared with the deploy's CI gate and with every host behind that address. A run costs:
- 1 request in sync or behind in docs;
- 2 behind in code;
- at most 2 + 8 past the grace, walking the pushes.

Past the limit, the clock starts at the first push the walk didn't check, the earliest the code can have come. So its age is the most the code can have waited, and the alert comes sooner, never later. The body says "the push of X **or later** (N h ago; grace G h; walk limit 8 reached)", and `clock` is `walk_limit`. A repo that merges docs often meets this once more than eight undeployed pushes come before `main`'s. Raising the limit would buy a later bound at one request a push, not a measured clock.

A deploy's CI gate spends 2 to about 22, so a host's own worst hour is about 32–35. **The cohort's hosts share one budget,** as far as it can be read from outside: on two of them, deploys were refused on requests the host hadn't made ([#845](https://github.com/gregoryfoster/skills/issues/845)). When it runs out, the check says nothing that hour, and a second hour running pages `missing`. `auth = "token"` moves the check to the budget of the token's account (5,000 an hour, shared by all of that account's tokens), for a public repo as for a private one. The deploy's half is `CI_AUTH=token` ([hook-contract.md](hook-contract.md#asking-github)).

## Who keeps their own

- **CannObserv/status keeps its own copy.** It *is* co-status, and it watches itself from outside on purpose (healthchecks.io). A pluggable check-in target for one repo isn't worth v1.
- **`DERIVED_CONFIGS` stay out of the host half:** the core compares them with the previous release, not the host.
