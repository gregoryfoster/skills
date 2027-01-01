# Producer mode — publish a client generated from your own app

For the repo that **holds the app** and lets others install its client. The rest
of this skill is for a consumer that vendors someone else's spec.

There is no fetch, refresh script or provenance sidecar here: the source is the
app at this commit, and git records it. These carry over unchanged: the lockfile
pin on the generator and ruff, one canonical rendering, no hand edits to
`generated/`, and [carve-outs.md](carve-outs.md).

**Settle with the user before writing files:** which version rule
([below](#the-version)), whether the whole API is published or part of it, and the
first release to check.

A service in this position (CannObserv's power-map, notifier and archiver, read
2026-12-24) needs four guards. The last is the one that gets forgotten:

| Guard | Fails when |
|---|---|
| Snapshot = app | the API changed and nobody regenerated |
| `generated/` = snapshot | the tree was hand-edited, or regenerated in part |
| Every version site agrees | a bump missed one |
| **Every release is tagged** | consumers have nothing to install |

## Layout

```
clients/python/
  pyproject.toml            # name, version; generator + ruff in the dev group
  uv.lock
  openapi.json              # committed snapshot of app.openapi()
  scripts/regen.sh
  src/<CLIENT_PACKAGE>/
    __init__.py             # hand-written exports
    generated/              # never edited
scripts/
  dump_openapi.py
  check_client_drift.py     # from assets/, with one CLIENTS entry
  sdk_tag.py                # from assets/, with its settings filled in
```

`clients/python/`, not `clients/<PRODUCER_NAME>-python/`: that name tells several
vendored clients apart, and a producer has one of its own.

## Generate in-process

One function renders the schema. The regen script and the freshness test both
call it, so they can't disagree. It needs no server and no database:

```python
"""Print the published OpenAPI schema (scripts/dump_openapi.py)."""

import json

from src.api.main import app


def render() -> str:
    # Order-preserving, never sort_keys: the generator emits fields in this order.
    return json.dumps(app.openapi(), indent=2) + "\n"


if __name__ == "__main__":
    print(render(), end="")
```

```bash
#!/usr/bin/env bash
# clients/python/scripts/regen.sh — snapshot, then tree, from the app.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
DUMP="$(mktemp)"
trap 'rm -f "$DUMP"' EXIT
# To a temp file first: a failed import must not truncate the committed snapshot.
uv run python -m scripts.dump_openapi > "$DUMP"
cat "$DUMP" > clients/python/openapi.json
uv run --no-project python scripts/check_client_drift.py --write <PRODUCER_NAME>
```

`check_client_drift.py` writes the tree as well as checking it, so there is one way
to generate. Its `Client` entry has `sdk_dir=REPO_ROOT / "clients" / "python"` and
`spec_path` at `openapi.json`; the CI job is the one in
[ci-drift-job.md](ci-drift-job.md). The freshness test goes in the main suite:

```python
def test_the_snapshot_is_the_published_schema():
    assert SNAPSHOT.read_text() == render(), "run clients/python/scripts/regen.sh"
```

**A test is enough here; no live-drift guard is needed** unless the served schema can
differ from the committed one (see [the host check](#alternative-a-daily-check-on-the-host)).

## Publish part of the API

Choose the routes in the app, by a predicate, and render that instead of
`app.openapi()`. A path prefix can't say "every route that declares an auth scope":

```python
schema = get_openapi(
    title=app.title,
    version=app.version,
    routes=[route for route in app.routes if is_published(route)],
)
```

Models that only the other routes use drop out by themselves, so nothing needs
pruning (`filter_openapi_spec.py` is for a consumer, who has no app). Pass whatever
else the app sets, such as `description`, `servers` and `tags`: `app.openapi()`
would have, and `get_openapi` leaves out what it isn't given.

## A value added later

Adding a value to a vocabulary is a compatible change for the server and a breaking
one for a client already installed. A closed `enum` becomes a Python enum, and an
unknown value in a **response** raises `ValueError`. An unknown *key* is harmless: it
lands in `additional_properties`, or is dropped where the model forbids extras.

- **A vocabulary that will grow:** declare it `str` on the server, and list the known
  values in its description. Don't rewrite `generated/` instead.
- **A closed set** (a direction, a unit), or one used only in requests: keep the enum.

Hold it with two tests on the client, each parsing a response: one with a value the
schema doesn't list, one with a key it doesn't have.

## The version

**Default: one version.** Client `X.Y.Z` = app `X.Y.Z` = tag `vX.Y.Z`. A consumer
reads `info.version` from the running service and knows which client matches. The
cost is a client release for every app release.

**Otherwise, the client's own version, tagged `sdk-v<version>`,** when the app is
released much more often than its API changes. The prefix keeps the two series
apart. A bump is then due whenever the snapshot or the hand-written code changes.

With one version, a test reads every place it appears and compares them:

- `[project].version` in the app's `pyproject.toml`, and in the client's
- FastAPI's `version=`, which becomes `info.version` (`importlib.metadata.version`
  makes it follow the first)
- the client's `__version__`, if it isn't read from its own metadata
- the newest changelog heading, and `package.json` where there is one

The snapshot carries `info.version`, so every bump changes it: bump, run
`regen.sh`, and refresh both lockfiles, in one commit.

## The release tag

Tagging is a step after the merge, and nothing fails if it is skipped until a
consumer tries to install. `sdk_tag.py` makes the tags and checks them:

```bash
cp "<SKILL_DIR>/assets/sdk_tag.py" scripts/sdk_tag.py   # fill in its EDIT ME block
python3 scripts/sdk_tag.py tag          # after the merge: annotate, print the push
python3 scripts/sdk_tag.py tag --push   # the same, and push
```

- **A person approves the push,** and no workflow gets `contents: write` to do it: a
  tag on a public repo is outward-facing.
- **The tag marks the merge commit** on `main`, not the bump inside the branch.
- **A pushed tag is never moved.** Consumers' lockfiles hold its commit. Release a new
  version, tag it, and raise `FLOOR` past the bad one.
- **`FLOOR`** is the first release to check. When adopting this in a repo with tags
  already, set it to the oldest release from which `check` passes.

In CI, check the **base**, in a job with full history. The PR that bumps the version
stays green, and every PR after it is red until the tag is pushed. Not on pushes to a
feature branch, where the commit before may be the bump itself:

```yaml
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          fetch-depth: 0
      - name: every client release on the base is tagged
        if: |
          github.event_name == 'pull_request' ||
          (github.event_name == 'push' && github.ref == 'refs/heads/main')
        env:
          PR_BASE: ${{ github.event.pull_request.base.sha }}
          PUSH_BASE: ${{ github.event.before }}
        run: |
          base="${PR_BASE:-$PUSH_BASE}"
          case "$base" in *[!0]*) ;; *) echo "no base commit"; exit 0 ;; esac
          python3 scripts/sdk_tag.py check "$base"
```

A shorter rule, "the current version has a tag, unless HEAD set it", passes for as long
as every merge is itself a bump, however many releases go untagged.

### Alternative: a daily check on the host

Add it beside the CI check when the served schema can differ from the committed one
(it depends on runtime settings, or a deploy can skip the restart), or when the host
already compares the two each day. Only this check sees what is served.

- **Rule:** `v<served info.version>` exists on the remote, and the snapshot at that
  commit equals the served schema. Compare content, not commits: a later commit with
  the same snapshot is still a correct pin.
- **Find the tag** with one `git ls-remote --exit-code <https url> refs/tags/<tag>
  'refs/tags/<tag>^{}'`. Exit 2 means untagged, and the `^{}` line is the commit. Not
  the REST API: its anonymous quota, 60 requests an hour, belongs to the IP address,
  and once other services spend it the check goes dark (power-map#824). Drop `GIT_*`
  from its environment and set `GIT_TERMINAL_PROMPT=0`.
- **Read the snapshot** from `raw.githubusercontent.com/<owner>/<repo>/<commit>/<path>`,
  catching what [the detector's fetch](live-drift.md#the-detectors-fetch) catches, but
  return instead of exiting: its exit would hide a drift already found. A 404 here is a
  finding. A private repo needs a credential for both calls.
- **Exit codes:** a tag finding gets its own, and schema drift outranks it. GitHub not
  answering skips this check with a warning, and never fails the schema check.
- **Grace:** skip while the service has been up for under about 2 hours, since a deploy
  just before the run can't have been tagged yet.
