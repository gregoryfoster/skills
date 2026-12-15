---
title: pruning-dead-code, and the gate's advisory dead-code block (#377)
date: 2026-12-15
status: draft
---

# pruning-dead-code, and the gate's advisory dead-code block (#377)

## Problem

Dead code is found by hand today, and the hand scan is wrong in both
directions (#377 §1, from CannObserv/usa-wa#471). The design is approved
(D1–D6 in #377) and written up in usa-wa's
`docs/specs/2026-10-09-pruning-dead-code-design.md`. This plan carries it onto
`origin/main` as it stands at aca36606, where four of its premises have moved
(the brief on #377, 2026-12-15).

## Approach

**One new skill, `skills/pruning-dead-code/`, and one advisory block in the one
uv gate.** No new knob (D4), so no `docs/KNOBS.md` row.

- **`SKILL.md`**: install mode (a new project or a retrofit) and sweep mode, as
  #377 §6 lists them, with its hard rules. It names its self-budget figure in
  prose: the 6,000 standard.
- **`scripts/scan.sh`**: `uv run vulture` from the git toplevel with the
  project's own config, then the §4 filter. Exit 0 clean, 1 findings, 2
  tooling (not configured, uv missing, vulture not importable, vulture exit
  1/2, a line that isn't a finding, not a git repo). `--json` prints
  `[{kind, name, file, line, confidence, likely_orphaned_by?}]`, built by
  `python3` from the filtered lines. `--attribute` runs
  `git log -S<name> -1 --format=%h -- . ':!<file>'` with
  `GIT_LITERAL_PATHSPECS=0`, for findings that have a name.
- **`references/false-positives.md`** and **`references/triage.md`**, per §6.
  `triage.md` holds the tracking-issue body marker and the REST `PATCH`.
- **`assets/test_vulture_whitelist.py`**: walks up from its own file to the
  `pyproject.toml` with `[tool.vulture]`, and checks each `.py` entry of
  `paths` (vulture's whitelist convention). It skips when there is none. Each
  top-level statement must be an import or an expression. An expression needs
  a trailing `# <reason>` that isn't vulture's generated
  `unused <kind> (<file>:<line>)` and doesn't use `_`. The file must run
  under `runpy.run_path`.

### The gate block

It lives in `skills/shipping-work/scripts/pre-ship.sh` as one function,
`dead_code`, defined after `uv_run` so `.skills/pre-ship-uv-args` reaches each
call. It's called from two places.

1. **After the pytest phase, inside `if [[ $UV -eq 1 ]]`**, before composer and
   npm. It runs only when the test phase passed (`PYTEST_RC` 0 or 5), so a
   failing suite never reaches it (§7.1).
2. **On the stamp-reuse path**, just before its `exit 0`, when `UV=1`. A
   reused pass means the tests passed. Without this, the stamp hides the block
   exactly when an author re-gates an unchanged tree (decision 2).

The block never touches `FAILED` or an exit code (D5). The call is
`dead_code || echo "WARN: ..."`, so an error inside it is said rather than
fatal.

| State | Detection | Output |
|---|---|---|
| not configured | no `[tool.vulture]` header line in the root `pyproject.toml` | nothing |
| not installed | `uv_run python -c "import vulture"` fails | `WARN: [tool.vulture] configured but vulture is not installed — dead-code check did not run` |
| scan failed | `uv_run vulture` (stdout and stderr together) exits other than 0 or 3, or prints a non-blank line that isn't a finding | `WARN: dead-code scan failed — check did not run`, then the output |
| candidates | at least one finding survives the filter | `WARN: N new dead-code candidate(s)`, the lines, and the triage pointer |
| clean | none survive | `No new dead-code candidates.` |

**The filter** is a bash function, `dead_code_filter`. It's copied verbatim
into `scan.sh` and held together by a behavioural twins test: one fixture
stream through both, through a stub `uv`. A line is a finding when it matches
`^(.+):([0-9]+): (.+) \(([0-9]+)% confidence\)$`. It's dropped when the message
starts with `unused variable`, `unused attribute` or `unused import`.
Otherwise it's kept and printed. Any other non-blank line makes the function
return 1. A trailing CR is dropped first.

**Docs.** `pre-ship.sh --help` describes the block. `shipping-work/SKILL.md`
stays as it is: it's at 5,992 of 6,000 exact. `references/gate-topology.md`
gets row 25, since the gate's header says each check's decision is a row
there, and `test_gate_topology_table.py`'s expected range moves to 25.

### Decisions (the brief's 1–4, as settled in the corrections on #377)

1. **Placement**: as recommended. One block, under `has uv`, after pytest and
   before composer and npm. It never runs when the test phase failed.
2. **The stamp**: as recommended. The block also runs on the reuse path.
3. **The pin**: `vulture==2.16`, both in install mode's dev dependency and in
   `requirements-test.txt`. The main checkout's `.venv` needs
   `pip install -r requirements-test.txt` before the next gate; until then the
   real-vulture tests skip, and say why.
4. **init-project-fastapi**: one short phase that runs install mode, with exact
   token counts before and after, and no new parameter. It is a new
   **Phase 7d**, not a line in Phase 3. Phase 3 writes `pyproject.toml` before
   any source exists, and install mode drafts the allowlist from the
   scaffold's source and documents commands in the `docs/COMMANDS.md` that
   Phase 7 writes.

## Tradeoffs

- **The header grep, not `tomllib`.** The gate looks for a `[tool.vulture]`
  table header line. The other spellings, such as dotted keys or an inline
  `tool = {vulture = …}`, read as not configured. Asking Python would cost a
  `uv run` on every uv repo's gate, including the many with no config.
  Install mode writes the header form, and `SKILL.md` says so (CR 4477).
- **`uv_run vulture`, after an import probe.** Without the probe, a missing
  console script reads as uv's spawn failure, which can't be told apart from
  vulture's own exit 2.
- **scan.sh doesn't read `.skills/pre-ship-uv-args`.** vulture is a default
  dev dependency, which plain `uv run` syncs. Reading the file would add a
  second reader of the knob to `docs/KNOBS.md` for no measured need.
- **JSON through `python3`.** Names and paths need real escaping. Every
  project install mode applies to is a Python project.

## Steps

1. This plan (first commit), and the corrections on #377.
2. Red:
   - `tests/structural/test_pre_ship_dead_code.py`: stub `uv`, one case per
     state, the failing-suite case, dropped kinds absent, syntax error plus
     exit 3 is "scan failed", the uv args reach both calls, and the reuse
     path;
   - `test_pruning_dead_code_twins.py`;
   - `test_pruning_dead_code_scan.py`: real vulture behind a pass-through
     `uv` shim; exit codes 0, 1 and 2; the `--json` shape; `--attribute` in a
     fixture repo;
   - `test_pruning_dead_code_allowlist.py`: the asset under a nested pytest,
     one pass and four fails;
   - the topology row count.
3. Green: the gate block, the skill, the asset, the `vulture==2.16` pin.
4. Docs:
   - `--help`;
   - gate-topology row 25;
   - init-project-fastapi Phase 7d (exact before and after);
   - the README row;
   - anchored token rows for the new skill and each file I edit.
5. `skills-ref validate`, the gate in the worktree, then an independent CR
   (4466–4515), then the PR.

## Open questions

None that block the build. The post-merge steps for usa-wa (#377 §9) go on
#377, for the operator to relay to CannObserv/usa-wa#475.
