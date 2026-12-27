# This repo's gate: what runs when

The structural suite (`tests/structural/`) is this repo's test gate. It runs at
three points, and only the first may run part of it
([#537](https://github.com/gregoryfoster/skills/issues/537), plan
[2026-11-05-impacted-test-selection.md](plans/2026-11-05-impacted-test-selection.md)).

| When | Script | Runs |
|---|---|---|
| `git commit` (pre-commit hook) | `scripts/structural-tests.sh` | the test files the staged paths reach, or everything when a change is shared or no map exists |
| `bash scripts/pre-ship.sh` | the same script | the full suite, unless this exact tree already passed it |
| `git push` (pre-push hook) | `scripts/pre-push-gate.sh` | the full suite on the pushed commit's tree, unless that tree already passed it |

A partial run never records a pass. Only a full pass lets pre-ship or pre-push
skip, so a pushed commit's tree has passed the full suite.

That holds for one ref per push. pre-commit gates only the first ref in a
push that carries new commits, so `git push origin a b` checks `a` alone.
Push one ref at a time, as `git push origin <branch>` does.

## Landing on `main`

`main` takes no push: a ruleset on the default branch requires a pull
request, blocks force-pushes and deletion, and has no bypass
([#757](https://github.com/gregoryfoster/skills/issues/757)).
`.skills/merge_mode` reads `pr`, so `shipping-work` and the weekly cadence
workflow open PRs rather than push. No check is required and no approval
is: the gate is the pre-push hook's full pass on the pushed branch.

A set or a one-off ship brings its branch up to a fresh `origin/main`,
gates it, pushes the branch and opens the PR with `gh pr create`. If `main`
moves before the merge, bring it up again: only a head that contains `main`
gives a merge commit with the tree that was gated. The operator's go is the
merge, and the ruleset allows only a merge commit, which keeps each CR fix
its own revertable commit (squash and rebase are refused):

```bash
gh pr merge <N> --merge --match-head-commit <sha> \
  --subject 'Merge #<issue>: <summary>' --body '<body and co-author trailer>'
```

`--match-head-commit` makes GitHub refuse the merge if the head moved after
the gate.

The weekly `context-cadence` run opens one standing PR from
`context/weekly-measurement`, and later runs add their rows to it. It
carries only the measurement files, so no gate runs on it. Until someone
merges it, `main`'s ledger stops at the last merged row. Merge it with
`gh pr merge <N> --merge` when convenient: later rows wait on the PR and are
not lost.

## The map

Every full run that passes is traced by `tests/utils/gate_trace.py`. Its
audit hook records which repo paths each test file opens, checks for, lists
or hands to a subprocess, and which commands it runs from inside the repo.
`scripts/gate_select.py build` turns that into
`<git-common-dir>/gate-map.json`. The map is not committed: it is rebuilt by
each full pass, and shared by every worktree.

Each test file depends on some of:

- a skill directory: anything under `skills/<name>/`;
- a file it opened or checked for, or a directory it listed;
- the whole tree: it listed the repo root or `skills/`, or ran an
  interpreter, a script by its path, or git not aimed at a fixture, from
  inside the repo.

## What a commit runs

| Staged change | Runs |
|---|---|
| a test file | that file |
| `skills/<name>/…` | every test depending on that skill |
| `docs/plans/…` | nothing extra |
| `tests/…` but a test file, `scripts/…`, hooks, `pyproject.toml`, requirements, `.pre-commit-config.yaml`, `.github/` | the full suite |
| anything else | every test that read it or checked for it |

Every whole-tree test, and every test file the map has never seen, runs on
every commit. So does every test file whose content differs from the version
the map traced. The map is shared by every worktree, so it may come from
another branch's tree, and a test's dependencies are only as current as the
version traced (#618). A map that records no versions runs the full suite.

## Knobs and logs

- `GATE_SELECT=off` makes the commit hook run everything.
- `GATE_STAMP=off` makes every gate run, reusing nothing.
- Every run that runs pytest appends a tab-separated line to
  `<git-common-dir>/gate-select.log`. The columns are: the time, the seconds
  it took, the files run, the files on disk, the exit code, the kind
  (`selected`, `hook-full` or `full`), and the tree it ran on (`+dirty` when
  it ran on uncommitted edits). A failed run writes no stamp, so this line is
  its only record. A full-run failure after selected passes is what a false
  skip looks like.

## The browser tests

`test_ensuring_accessibility_guard_interaction.py` runs the copied asset in a
real Chromium ([#888](https://github.com/gregoryfoster/skills/issues/888)). Run
`playwright install chromium` once after `pip install`. Without it those tests
skip and say so; `A11Y_BROWSER_REQUIRED=1` fails them instead. They use a stub
of axe, so the suite makes no network call. To use the real one, point
`A11Y_AXE_VENDOR` at a directory filled by the skill's `fetch-axe.sh --dest`.

`test_ensuring_accessibility_guard_announce.py` runs the tier for hosts with no
browser. It needs Node, and a pinned jsdom and htmx, installed once in the main
checkout, which linked worktrees then use:

```bash
npm ci --ignore-scripts --prefix tests/fixtures/a11y-announce
```

Without it those tests skip and say so; `A11Y_JSDOM_REQUIRED=1` fails them. The
pages in `a11y_announce_pages.py` run in Chromium too, where the interaction tier
has to give the same verdict.

## Installing the hooks

`pre-commit install` installs both stages, because `.pre-commit-config.yaml`
sets `default_install_hook_types`. A checkout that installed the hooks before
the pre-push stage existed needs `pre-commit install --hook-type pre-push`
once.

The pre-push hook blocks when the suite cannot run (no venv), as pre-ship does.
