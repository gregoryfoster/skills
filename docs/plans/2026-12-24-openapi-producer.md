---
title: vendoring-openapi-client — a producer that publishes its own client (#651, #378)
date: 2026-12-24
status: approved
---

# A producer that publishes its own client (#651, #378)

## Problem

`vendoring-openapi-client` covers a consumer that vendors another service's spec. It has one paragraph for a producer that generates a client from its own app and publishes it by git tag. Four CannObserv services do this, and each worked it out alone. The step nothing in our skills covers is the release tag: without it, consumers have nothing to install.

#378's section 3, a defect in advice already shipped, is separate and goes first in its own PR.

## What the producers do today

Read 2026-12-24 from fresh clones of the three public repos. observo is private, so it appears only as #651 describes it.

| | power-map | notifier | archiver |
|---|---|---|---|
| Client's version | the app's | the app's | its own (client 5.31.0, service 4.70.0) |
| Tag | `v<version>` | `v<version>` | `sdk-v<version>` |
| Committed snapshot | yes | no | yes |
| Snapshot vs app | a test, in-process | regenerate and diff, in CI | a test, in-process |
| `--fail-on-warning` | yes | yes | no |
| Tag guard | daily, on the host | a test in CI | a script in CI, which also makes the tag |

### Corrections to the brief

- **There are three tag guards, not two.** archiver has `scripts/sdk_tag.py` (archiver#409): `check` in CI, and `tag` to make the tag.
- **#378's GitHub API recipe is out of date.** power-map replaced it with one anonymous `git ls-remote` (power-map#824). The API's 60 requests an hour belong to the egress IP, which other services share, and once spent, the check went dark.
- **#378's section 3 needs one change.** It lists `InvalidURL` with the errors to skip. That is a mistyped URL, so a skip would repeat every day, unseen. The fix makes it an error.

### The three guards compared

I ran archiver's script, with only its constants changed, on each repo's real history, and notifier's test on a small made-up one.

| | archiver, in CI | notifier, in CI | power-map, on a timer |
|---|---|---|---|
| Rule | every release on the PR's base has its tag, on the commit that set the version | the current version has a tag, unless HEAD set it | the served version has a tag, and the snapshot there equals the served schema |
| **Releases back to back, none tagged** | caught | **missed**: three bumps in a row passed; the first commit without a bump failed | caught, if one is still served at the daily run |
| Tag on the wrong commit | caught | caught only if that commit has another version | caught if the snapshot differs |
| Served schema isn't the tagged one | no | no | caught |
| When | the next PR | the next push or PR | within a day |
| Needs | full history | full history and tags | a host, a timer, git |
| Both version shapes | yes, by two constants | `v` only | `v` only |

On real history, archiver's script passed archiver (13 releases). In power-map's 72 releases it found none missing, 13 lightweight tags (the last is v0.88.0) and one tag a merge late (v0.63.0). In notifier it found one early tag on another commit (v0.3.1). Each repo would start its floor after those.

## Approach

**A producer mode of this skill:** one new reference, one tested asset, and short pointers. The invariants carry over: a lockfile pin, one canonical rendering, no hand edits to `generated/`, and the carve-outs.

### `references/producer.md` (new)

1. **When it applies:** the app is in this repo, and others install its client. No fetch, refresh script or sidecar: the source is the app at that commit, and git records it.
2. **Layout:** `clients/python/`, with a committed `openapi.json`.
3. **Generate in-process:** one function renders `app.openapi()`, and the regen script and the freshness test both call it. `check_client_drift.py` already checks the snapshot against the tree and works here unchanged. Generate with `--fail-on-warning`.
4. **Version:** one version by default (below), with every place it appears and a test that they agree.
5. **Publishing part of the API:** choose routes with a predicate, `get_openapi(routes=[...])`. Models used only by the other routes drop out by themselves (checked on FastAPI 0.168.4), so there is no pruning step.
6. **Values added later:** a closed `enum` in a response makes an old client raise `ValueError` on a new value. An unknown key doesn't: it is kept in `additional_properties`, or dropped if the model is closed. Checked on generator 0.28.3 and 0.30.0, the two in use. The remedy is on the server: declare a growing vocabulary as `str` and list the known values in its description, as archiver does for two fields. An enum used only in requests is safe. Two tests: an unknown value and an unknown key both parse.
7. **The release step and the tag guard,** below.

### The version rule

**Default: one version.** Client `X.Y.Z` = app `X.Y.Z` = tag `vX.Y.Z`. A consumer can read `info.version` from the running service and know which client matches. The cost is a client release for each app release.

**Alternative: the client's own version, tagged `sdk-v<version>`,** when the app releases much more often than its API changes. The prefix keeps the two series apart.

### The tag guard: `assets/sdk_tag.py` (new)

archiver's script, made general: the version file, tag prefix, floor and branch become constants to fill in, as in `check_client_drift.py`. About 200 lines, stdlib only.

- `check <base>` runs in CI and fails while any release on the base lacks an annotated tag on the right commit. The PR that bumps the version stays green, because its base is the release before.
- `tag [--push]` makes the missing tags. Without `--push` it prints the push line, so a person approves the push.
- No workflow gets permission to create tags. A pushed tag is never moved, because consumers' lockfiles pin its commit.

**Alternative: the daily host check,** as text and not a script. Add it when a served schema can differ from the committed one, or when a daily check of the served schema already runs. The text takes power-map's current shape (`git ls-remote`, a 2-hour grace after a deploy, its own exit code). It can run beside the CI check.

### The consumer's side: `references/install-by-tag.md` (new)

In scope: five pins in four repos already do this. **When the producer publishes its client by tag, install that and stop**: no snapshot, sidecar, generated tree or drift guard. The brief asks what the sidecar records, and the answer is nothing, because there isn't one: `uv.lock` already holds the tag and the commit. The page gives the `tool.uv.sources` line, says uv enforces no version floor against a git source, and says Dependabot doesn't move these pins.

`SKILL.md` asks this before it collects any parameters.

### Pointers

| Where | Change | Room |
|---|---|---|
| `vendoring-openapi-client/SKILL.md` | the producer mode, the install-by-tag question, the description; v1.1 | 573 tokens |
| `shipping-work/references/stack-fastapi.md` | one Step 8 row: the version was bumped, so tag the merge commit. #378's section 1 | plenty; `SKILL.md` is untouched |
| `enforcing-architecture/references/fitness-functions.md` | one clause naming the tag guard. #378's section 4 | plenty |
| `ci-drift-job.md` | its producer paragraph links to `producer.md` | plenty |

`init-project-fastapi` is untouched. For #854: a new service that will publish a client could link to `producer.md` from its next steps.

## Tradeoffs / alternatives

- **A skill of its own:** rejected. It would repeat the invariants, the drift script and the carve-outs, and the two descriptions would compete for the same requests.
- **notifier's test as the default guard:** rejected. It is the smallest, but it passes while release after release goes untagged, if each merge is itself a bump.
- **power-map's timer as the default:** rejected. It needs a host and a deploy, and says nothing on the PR. It stays as the alternative because only it reads the served schema.
- **Rewriting enums in the generated code:** rejected. It breaks the rule against editing `generated/`.
- **A generator script as an asset:** rejected. It imports the app, so each differs; the reference shows the function.

## What the four producers would change

**Nothing is required.** Notes for the operator; I've posted nothing to those repos:

- **notifier:** its guard has the back-to-back gap. Every version since v0.3.1 is tagged.
- **archiver:** generates without `--fail-on-warning`.
- **power-map:** no gap found.
- **observo:** not read.

## Decisions

**All five taken as recommended, 2026-12-24.**

- **D1. A mode, or a skill of its own?** Recommended: a mode.
- **D2. The default version rule.** Recommended: one version, tagged `v<version>`; the client's own version as the alternative.
- **D3. The tag guard.** Recommended: ship `sdk_tag.py` with tests, and describe the host check. Otherwise: describe both and ship no script.
- **D4. The consumer's install by tag.** Recommended: in, with no sidecar. Otherwise: leave it for a later issue.
- **D5. `--fail-on-warning` in the consumer's commands too.** On a route it can't model, the generator warns, leaves the route out and exits 0, so the client loses an endpoint and every check stays green (seen on 0.30.0). `check_client_drift.py` and the regen commands in `layouts.md` don't pass the flag. Recommended: add it to all of them here. A repo that copies the new script could go red on a route it is already missing. Otherwise: file it.

## Steps, once decided

1. Tests first: `sdk_tag.py` against throwaway repos (both prefixes, back-to-back releases, a wrong commit, a lightweight tag, a shallow clone, a reverted bump), and a structural test for the producer page and its pointers.
2. The asset, the two references, the pointers, D5.
3. Run `sdk_tag.py check` on the three clones again.
4. Token counts, then a code review (CR 6016 on), the full gate when A15 isn't running its own, and the affected tests on Linux as a non-root user.
5. Pause before the push. Both issues can close when it merges.

## Not verified

- observo's side, beyond what #651 says.
- notifier's release-tag test in its own CI: I ran the test file itself, on a made-up history.
- The generated client's behaviour on generator versions other than 0.28.3 and 0.30.0.
