# Live-drift guard — snapshot vs the running producer

The CI drift gate is hermetic: it proves `generated/` == regen-from-snapshot,
but cannot see the snapshot going stale relative to the live producer. The
live-drift guard closes that gap by periodically fetching the producer's
live `/openapi.json`, canonicalizing it EXACTLY as the refresh script does,
and comparing against the committed snapshot.

**Failure mode is "drifted," not "broken."** Live drift is surfaced on a
schedule, never as a merge blocker — the producer can change at any moment,
and a PR author shouldn't be blocked by an unrelated upstream deploy.
Remediation is always the same bundle: refresh the snapshot, regenerate,
run the consumer's adapter tests, PR the result.

Two flavors, chosen by producer reachability:

## Flavor A — scheduled GitHub workflow (producer publicly reachable)

Runs on GitHub-hosted runners. Appropriate when the producer's spec endpoint
is public (or reachable with a repo-secret API key).

```yaml
name: <PRODUCER_NAME>-spec-drift

on:
  schedule:
    - cron: '0 14 * * *'   # daily; pick a time an operator will see
  workflow_dispatch:

permissions:
  contents: read

jobs:
  drift-check:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    # Drift surfacing should never block other workflows.
    continue-on-error: true
    env:
      # Public spec endpoint → workflow variable. If the producer locks the
      # endpoint: move the URL to a secret and add the API-key header to curl.
      <PRODUCER_BASE_URL_ENV>: <PRODUCER_BASE_URL>
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2
        with:
          enable-cache: true
          python-version: "3.12"
      - run: uv sync --frozen
      - name: Fetch live producer spec
        run: |
          curl --fail --silent --show-error --max-time 30 \
            "${<PRODUCER_BASE_URL_ENV>%/}/openapi.json" > /tmp/live-openapi.json
      # Compare like with like: reduce BOTH the live spec and the committed raw
      # snapshot the same way, then diff. Use ONE variant — whichever matches
      # FILTER_SPEC. Both mirror the refresh script's canonicalization exactly
      # (see references/layouts.md "Canonicalization").
      #
      # FILTER_SPEC=no (default) — canonicalize live; diff vs the committed raw
      # snapshot (already canonical from the refresh script):
      - name: Diff live vs vendored snapshot (FILTER_SPEC=no)
        run: |
          uv run python -c "import json,sys; d=json.load(open(sys.argv[1])); open(sys.argv[2],'w').write(json.dumps(d, indent=2)+'\n')" \
            /tmp/live-openapi.json /tmp/live.reduced.json
          if ! diff -u "<SNAPSHOT_PATH>" /tmp/live.reduced.json; then
            echo "::warning::<PRODUCER_NAME> spec has drifted from the vendored snapshot."
            echo "::warning::Refresh (scripts/refresh-<PRODUCER_NAME>-spec.sh), regenerate,"
            echo "::warning::run the adapter tests, and PR the bundle."
            exit 1
          fi
      # FILTER_SPEC=yes — replace the step above with this. Filter BOTH sides to
      # the consumed surface: the live spec, AND the committed RAW snapshot
      # (sdk-package commits no filtered file, so re-derive it here; this is
      # also correct for generated-tree). Diffing raw-vs-raw would flag surfaces
      # the client never consumes.
      # - name: Diff live vs vendored snapshot (FILTER_SPEC=yes)
      #   run: |
      #     uv run python scripts/filter_openapi_spec.py \
      #       /tmp/live-openapi.json /tmp/live.reduced.json --keep-prefix "<KEEP_PREFIX>"
      #     uv run python scripts/filter_openapi_spec.py \
      #       "<SNAPSHOT_PATH>" /tmp/committed.reduced.json --keep-prefix "<KEEP_PREFIX>"
      #     if ! diff -u /tmp/committed.reduced.json /tmp/live.reduced.json; then
      #       echo "::warning::<PRODUCER_NAME> consumed surface has drifted; refresh + regen + PR."
      #       exit 1
      #     fi
```

## Flavor B — on-VM systemd timer + auto-PR (producer not publicly reachable)

When the producer only listens on localhost (or inside a private network) a
GitHub runner can't reach it — run the check on the VM that co-hosts the
producer. This flavor is inherently deployment-specific: the templates below
are the generic shape; user names, paths, env files, and the deploy-checkout
convention belong to the consuming project (a project-level skill override or
the project's deploy docs), not to this skill. `<CONSUMER_NAME>` in the unit
filenames below is the consumer service's name (the systemd unit prefix).

Three pieces:

1. **Detector script** (stdlib-only): fetch live `/openapi.json`, canonicalize
   exactly as the refresh script does, byte-compare vs the committed snapshot.
   Distinct exit codes matter: `0` no drift · `1` drift (print the live spec's
   sha256 for branch keying) · `2` internal error · `3` producer unreachable
   (a *skip*, never reported as drift).
   Fetch with [the code below](#the-detectors-fetch): `URLError` alone misses a
   response that breaks off.

2. **PR-opener wrapper**: on exit 1, regenerate snapshot + tree in an isolated
   `git worktree` off `origin/main`, commit, push, and `gh pr create`. Key the
   branch on the live spec's SHA-256 so re-runs while a PR is open are no-ops
   (one PR per distinct upstream shape). Exit 0 on no-drift and on unreachable.
   The opened PR runs the hermetic CI gate (a no-op post-regen) plus the test
   suite, so real upstream drift becomes a reviewable PR instead of a runtime
   incident.

3. **systemd units**:

```ini
# <CONSUMER_NAME>-<PRODUCER_NAME>-live-drift.timer
[Unit]
Description=Daily <PRODUCER_NAME> client live-drift check

[Timer]
OnCalendar=daily
Persistent=true            # run a missed timer after the VM was off
RandomizedDelaySec=1h      # don't stampede other daily jobs

[Install]
WantedBy=timers.target
```

```ini
# <CONSUMER_NAME>-<PRODUCER_NAME>-live-drift.service
[Unit]
Description=Detect <PRODUCER_NAME> spec drift vs live service; open a PR
After=network.target

[Service]
Type=oneshot
User=<DEPLOY_USER>
WorkingDirectory=<DEPLOY_CHECKOUT>
# systemd gives a minimal PATH; make uv/gh/git discoverable.
Environment=PATH=/usr/local/bin:/usr/bin:/bin
# GH_TOKEN for gh + git credentials.
EnvironmentFile=<DEPLOY_ENV_FILE>
ExecStart=/bin/bash <DEPLOY_CHECKOUT>/scripts/<PRODUCER_NAME>_live_drift_pr.sh
```

Non-blocking by design: an unreachable producer exits 0 (skip); a non-zero
exit is a genuine tooling failure worth a journal entry, not a restart loop.

### The detector's fetch

```python
import http.client
import json
import sys
import urllib.error
import urllib.request

INTERNAL_ERROR, UNREACHABLE = 2, 3


def fetch_live(url: str, timeout: float = 30) -> dict:
    """The live spec. Exits 3 if the producer can't answer, 2 if a retry won't help."""
    try:
        if not url.startswith(("http://", "https://")):
            raise ValueError("not an http(s) URL")
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return json.loads(response.read())
    except (http.client.InvalidURL, ValueError) as exc:  # a bad URL, or not JSON
        code, why = INTERNAL_ERROR, exc
    except urllib.error.HTTPError as exc:  # 5xx: restarting; 4xx: wrong path or key
        code, why = (UNREACHABLE if exc.code >= 500 else INTERNAL_ERROR), exc
    except (OSError, http.client.HTTPException) as exc:
        code, why = UNREACHABLE, exc
    print(f"{url}: {type(why).__name__}: {why}", file=sys.stderr)
    sys.exit(code)
```

- **Catch `http.client.HTTPException` beside `OSError`, around `.read()` too.**
  urllib wraps errors only while *sending*. A response that breaks off
  (`IncompleteRead`) or a malformed status line (`BadStatusLine`) comes through
  unwrapped and isn't an `OSError`, so a detector that catches `URLError` alone
  crashes, and the skip is reported as an internal error
  ([#378](https://github.com/gregoryfoster/skills/issues/378)).
- **The order matters.** `InvalidURL` is an `HTTPException`, and `HTTPError` is an
  `OSError`. Caught last, a malformed URL or a 404 would be skipped every day.
  So would a URL with no scheme, a `URLError`, hence the check before the fetch.
- **Test it with a real socket, or a stub that raises.** One that returns
  `BytesIO` can never raise an `HTTPException`, so its tests pass over the gap.

## Choosing a flavor

| Producer spec endpoint | Flavor |
|---|---|
| Public URL (or secret-key reachable from GH runners) | A — scheduled workflow |
| localhost / private network only | B — on-VM timer |
| Producer app lives in the consumer repo itself | Neither — use the offline freshness test in [ci-drift-job.md](ci-drift-job.md) |
