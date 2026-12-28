# This repo's gate: what runs when, and how its scripts must fail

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

## Gate-script discipline

Scripts whose output drives a control-flow decision (will-we-ship vs. will-we-skip) must never silently swallow stderr from the tool that produces that output. The two-bucket rule:

- **Gate-like commands** — output drives a `for` loop, a "did we find anything?" branch, a "is the tree clean?" check, or a stamp-write. Capture exit code explicitly and treat non-zero as ERROR + exit 2. Use a tempfile when the command runs inside a process substitution (`done < <(...)`), since process-substitution exit codes aren't visible in the parent shell.
- **Reporting-only commands** — output is shown to the user as context (status output, log snippet, diff stat). Silent `2>/dev/null || true` is fine: degraded output is acceptable, false-success on a gate is not.

Reference patterns — search by the named anchor below rather than line number, since line numbers drift. Each bullet calls out which reference script carries the canonical implementation; the three canonical scripts are [skills/shipping-work/scripts/pre-ship.sh](../skills/shipping-work/scripts/pre-ship.sh), [skills/shipping-work/scripts/doc-check.sh](../skills/shipping-work/scripts/doc-check.sh) and [skills/reviewing-code-php/scripts/gather-context.sh](../skills/reviewing-code-php/scripts/gather-context.sh).

All three exit-code-capture patterns below (`LS_RC`, `FIND_RC`, `DIFF_RC`) require an `RC=0` pre-init *before* the capturing line. Under `set -u`, a success path doesn't fire `|| RC=$?`, so any subsequent expansion of `$RC` would abort with `RC: unbound variable`. Don't omit the pre-init when adapting these patterns.

- **Tempfile + exit-code capture for process substitution** — grep for `LS_RC` (shipping-work's pre-ship.sh). Use when a command runs inside `done < <(...)` and you need its exit status: capture stdout to a tempfile, capture `$?` into a scalar, branch on it.
- **Three-case `find` handler** — grep for `FIND_RC` (reviewing-code-php's gather-context.sh). Non-zero exit → ERROR + exit 2; exit-0 with stderr → WARN + proceed; exit-0 silent → proceed.
- **Command substitution + exit-code capture (simpler variant)** — grep for `DIFF_RC` (doc-check.sh). Use when the output fits in a scalar and there's no process substitution; `$?` is directly observable via `RC=0; OUT=$(cmd) || RC=$?`, no tempfile needed.
- **Consolidated EXIT trap** — grep for `trap '` (reviewing-code-php's gather-context.sh), set right after the scalars it names are initialized empty. Multiple tempfile *scalars* (not an array) in one trap line for bash 3.2 + `set -u` compatibility.
- **`--help` exit-code block** — search the `--help` block (pre-ship.sh, doc-check.sh). Enumerates which infra failures map to exit 2 (vs. silently degrading).
- **Checked open of a project list file** — grep for `exec 3<` (doc-check.sh). A `while read` loop fed by `done < "$file"` cannot branch on the open, so `set -e` reports an unreadable committed file as bash's `Permission denied` at **exit 1** — a gate's act-on-this code. Open under `if ! exec 3<"$file"`, read from `<&3`, close with `exec 3<&-`. On bash 3.2.57 a failed `exec` in an `if` returns rather than exits.
- **Classify a config path before opening it** — grep for `override_present` (doc-check.sh). `-f` follows symlinks, so it reads false for a dangling link, a loop and a directory, silently restoring the defaults on a repo that tailored the file. Test `-e || -L`, then reject a broken link and a non-regular file by name — which also stops a FIFO blocking the open forever ([#261](https://github.com/gregoryfoster/skills/issues/261)).

Document any intentional silent fallback (e.g., `git rev-parse --show-toplevel 2>/dev/null || pwd`) with a one-line comment describing what the fallback actually does, not the rationale you assume it has.

This convention is enforced by [tests/structural/test_content_invariants.py](../tests/structural/test_content_invariants.py) (`TestGateScriptHardening`). Reverting a hardened site to `done < <(...)` form fails the structural suite. **The rule is wider than that detector**: `cmd || true` straight to stdout and `[ -n "$(cmd)" ]` in a condition swallow a failure just as completely, and no regex over the text catches them — they are pinned by behaviour instead, in [tests/structural/test_gate_producer_exit_codes.py](../tests/structural/test_gate_producer_exit_codes.py). If process substitution is genuinely required, tag the loop with `# unhardened: <reason>` either on the `done` line itself or anywhere within the prior 10 lines as an opt-out.

**Which files it examines is derived from the discipline, not from one filename** — and not from this heading, which named `(pre-ship, doc-check)` until [#255](https://github.com/gregoryfoster/skills/issues/255): two filenames in a title read as the scope, and the enforcement followed the title rather than the rule. Every script under `skills/shipping-work*/scripts/`, `skills/reviewing-code*/scripts/`, `skills/coordinating-epics/scripts/` and this repo's own `scripts/` is classified in that file as `GATE_SCRIPTS` or `NON_GATE_SCRIPTS`, with a reason, and a new script cannot ship unclassified — the same forcing function [tests/structural/test_pre_ship_env_override.py](../tests/structural/test_pre_ship_env_override.py) applies to a new variant. Until [#255](https://github.com/gregoryfoster/skills/issues/255) the gate ran against `pre-ship.sh` alone, though this section named both scripts and cites `doc-check.sh` as canonical: a `done < <(git ls-files)` duly shipped in `doc-check.sh` with the suite green, feeding a did-we-match-anything branch whose empty answer is reported as *"the list is misconfigured for this repo"* — a confident diagnosis of the wrong problem, at the same exit code as the real one.

These classifications are worth stating, since none is obvious from the filename:

- `reviewing-code*/scripts/gather-context.sh` is **reporting-only** — its output is context for a human, not a branch — and keeps its process-substitution sites.
- `check-status.sh` is a **gate**: its exit code *is* the working-tree verdict Step 2 branches on. It decided that verdict with `[ -n "$(git status --porcelain)" ]` until [#257](https://github.com/gregoryfoster/skills/issues/257) — a failing git substitutes the empty string, which is exactly what a clean tree substitutes to, so a dirty tree was reported clean with the modification printed four lines above the verdict denying it. Note where `set -e` does and does not help: it aborts on a failing simple command, but not on one inside `if [ -n "$(…)" ]`, so the three reporting commands failed loudly and the single deciding one failed silently.
- This repo's own `scripts/` is in the set since [#318](https://github.com/gregoryfoster/skills/issues/318): `python-lint.sh` and `structural-tests.sh` are **gates** — each exit code is a verdict `scripts/pre-ship.sh` branches on — and `run-integration-tests.sh` is an **action** off the ship path. The glob was anchored at `skills/` until then, so the gate this repo *runs* was held below the ones it *publishes*.
- `detect-import-targets.sh` and `detect-test-dirs.sh` are **gate producers**, because `pre-ship.sh` skips the import check or pytest entirely when either answers with an empty list. Both used to run `uv run python -c …` under a `|| true`, so a `uv` that could not run at all was indistinguishable from a project with no package name and no test directories — while the caller's own careful exit-code capture around them reported a pass. Their behaviour is pinned by [tests/structural/test_gate_producer_exit_codes.py](../tests/structural/test_gate_producer_exit_codes.py): a resolver that cannot run exits 2, a resolver that answers nothing exits 0.
- `coordinating-epics/scripts/` is in the set since [#398](https://github.com/gregoryfoster/skills/issues/398): `epic-edit.sh`, `comment.sh` ([#395](https://github.com/gregoryfoster/skills/issues/395)), `create-from-plan.sh` ([#396](https://github.com/gregoryfoster/skills/issues/396)) and `verify-ci.sh` ([#394](https://github.com/gregoryfoster/skills/issues/394)) are **gates**, each deciding whether a write happens or a child counts as verified; `scan.sh` and `harvest-candidates.sh` ([#436](https://github.com/gregoryfoster/skills/issues/436)) are **reporting**. The `.sh` wrappers are the unit, not the Python engines they `exec`, which the detector can't read. Each is pinned by behaviour through its wrapper, as in [tests/structural/test_coordinating_epics_edit.py](../tests/structural/test_coordinating_epics_edit.py): gh's stderr is shown on exit 2, and git's own stderr reaches the scan report's warnings.
