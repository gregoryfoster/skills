# The drift check: does live lag main in code that runs?

Once units run releases, a merge changes nothing production runs until `scripts/deploy.sh` does, and nothing else reports a merge that was never deployed. The drift check is one stdlib-only module that `install.sh --drift` copies in under the core's markers ([#641](https://github.com/gregoryfoster/skills/issues/641), decisions C1–C3). It's seeded from CannObserv/broker's `src/broker/drift.py` at `ed8d138eb627`, with broker's `checkin` and `revision` folded in, and archiver's units tests ported into the consumer's copy.

## What it says

Hourly, from `<p>-drift.timer`, it asks GitHub how far the live release's `REVISION` is behind `main`, and checks in to a co-status monitor:

| Verdict | When | Check-in | Exit |
|---|---|---|---|
| ok | live is `main`; behind only in paths that never run; behind in code within the grace | `ok` | 0 |
| alert, `fault` its kind | `lag`: code has waited past the grace since the push that brought it (names `main`'s CI); `off_main`; `unstamped` (`dev`, `unknown`, not a commit id); `test` | `alert` | 0 |
| nothing | GitHub can't say: a refusal, a timeout, an unexpected answer, or a repo GitHub won't show | none, so the monitor's grace reads `missing` | 1 |
| refused | the table is missing or wrong, Python is older than 3.11, or `auth = "token"` has no `github-token` credential | none, and nothing asked | 2 |

No monitor, no key, or co-status refusing the check-in is also exit 1. One `drift check` record per run on stdout, a JSON line with `revision`, `kind`, `body` and `checkin`. An answer of an unexpected shape adds an `unexpected answer` record before it, with the traceback.

**A 404 is checked against the repo.** Every earlier copy read a 404 on live's commit as `off_main`, an alert. But GitHub answers 404 everywhere for a private repo read anonymously, or by a token without access, which would alert every hour. The module asks for the repo itself first: a repo GitHub won't show is silence.

## Install

1. **From the release root**, `bash "<install.sh>" --drift`. That's the repo root, or `--repo <repo>/<SERVICE_DIR>` when `SERVICE_DIR` isn't `.` (provisioner), since the module reads `REVISION` and `pyproject.toml` beside itself. It writes `scripts/deploy_drift.py` and, once, `tests/deploy/test_deploy_drift.py`, which is the repo's from then on: to take a newer one, delete it and run this again, or apply its diff by hand.
2. **Fill in the table** in `pyproject.toml`:

   ```toml
   [tool.deploying-releases.drift]
   repo = "CannObserv/acme"
   runtime_paths = ["src/*", "deploy/acme-*", "scripts/deploy_drift.py"]
   monitor = "01M46EXP45TVCVAMQXK043N1Q7"
   ```

   | Key | Default | Meaning |
   |---|---|---|
   | `repo` | — | `<owner>/<name>`; with the core, its `GITHUB_REPO` |
   | `runtime_paths` | — | What a release runs, relative to the release root, as `fnmatchcase` patterns (`*` crosses `/`). `pyproject.toml` and `uv.lock` always count |
   | `service_dir` | `"."` | Where the release root is in the repo; with the core, its `SERVICE_DIR`. GitHub names files from the repo's root, so a wrong one counts nothing: an ok forever |
   | `grace` | `"8h"` | How long code may wait undeployed; hours or minutes (`"90m"`) |
   | `monitor` | none | The co-status monitor's id. Without it, the check runs and sends nothing, so the unit can ship first |
   | `checkin_url` | `http://status:9000/api/v1/monitors` | co-status's monitors base. A wrong one inverts the monitor (healthy reads dead), so it lives in the committed table, never on a host |
   | `auth` | `"anonymous"` | `"token"` for a private repo |
   | `workflow` | `"ci.yml"` | The CI workflow whose push runs date each push; with the core, its `CI_WORKFLOW`. `""` under `CI=none`: each commit is dated by its own commit date, an alert sooner, never later |

   An unknown key is refused, so a typo can't go unnoticed.
3. **Render the units** from `assets/units/drift.service.tmpl` and `drift.timer.tmpl`, substituting `<PROJECT>`. Under `auth = "token"`, uncomment the `github-token` pair.
4. **Exclude the module from ruff:** `extend-exclude = ["scripts/deploy_drift.py"]`. `install.sh` names this, and a missing table, on every run.
5. **Run the copied test**, which holds:
   - the module unedited;
   - the table loading;
   - every path, script and module a unit runs counting, a script run through python or a shell (`sh`, `bash`, `dash`) too;
   - every unit the deploy installs counting;
   - the drift unit's shape;
   - `service_dir` being where the release root is in the checkout;
   - with the core, `repo` and `workflow` agreeing with the hooks.

   A new runtime directory that's missing from `runtime_paths` fails here, not silently on the host.

   A script the *service's own process* runs (replicator's `browser_exec.sh`, which Playwright launches) is in no unit, so the test can't see it: name it in `runtime_paths` by hand.
6. **With the core, in the hooks:**
   - `verify` returns 2 for `<p>-drift.service`: its exit code is GitHub's state, not the build's.
   - `ENABLE_NEW` names `<p>-drift.timer` only once the monitor exists.

## The operator's prerequisites

In the host's own session:

1. **A co-status monitor** that expects a check-in every 3,600 s with a 5,400 s grace, so one missed run is absorbed and two alarm. Its id goes in `monitor`.
2. **Its key** at `/etc/<p>/status-checkin.key`, `root 0400`.
3. **For a private repo,** a read-only token at `/etc/<p>/github-token`, `root 0400`: a fine-grained token with Contents and Actions read on the one repo.
4. **The tailnet rule** to `status:9000`.
5. **Prove the channel** with one deliberate alert:

   ```bash
   sudo systemd-run --wait --pipe -p DynamicUser=yes -p WorkingDirectory=/srv/<p>/live \
     -p LoadCredential=status-checkin-key:/etc/<p>/status-checkin.key \
     /srv/<p>/live/.venv/bin/python scripts/deploy_drift.py --test-alert
   ```

## GitHub's budget

Anonymous requests are 60 an hour per address, shared with the deploy's CI gate. A run costs:
- 1 request in sync or behind in docs;
- 2 behind in code;
- at most 2 + 8 past the grace, walking the pushes.

A deploy's CI gate spends 2 to about 22, so a host's worst hour is about 32–35. **Not measured:** whether the cohort's VMs share one egress address, and so one budget. A token raises the limit, and a private repo needs one anyway.

## Who keeps their own

- **CannObserv/status keeps its own copy.** It *is* co-status, and it watches itself from outside on purpose (healthchecks.io). A pluggable check-in target for one repo isn't worth v1.
- **Host drift** (units or host configs that differ from the live release) is [#741](https://github.com/gregoryfoster/skills/issues/741), not this check.
