---
name: pruning-dead-code
description: Installs a vulture-based dead-code check in a Python uv project, for a new project or as a retrofit, and runs triage sweeps over what it finds. Install mode adds vulture as a dev dependency, writes [tool.vulture], drafts an import-form allowlist in which every entry has a reason, and copies in the test that keeps that allowlist honest. With the config in place, the shipping-work gate's advisory dead-code block turns on. Sweep mode scans, triages each candidate against a checklist, deletes and re-runs until nothing new appears, and keeps one tracking issue current. Use when the user says "dead code", "prune dead code", "vulture", "unused functions", "install the dead-code check", or "dead-code sweep".
compatibility: Python projects managed by uv, in a git repository. vulture 2.16 (pinned by install mode). The allowlist test needs Python 3.11 or later (tomllib). scan.sh needs bash and git; its --json needs python3.
metadata:
  author: gregoryfoster
  version: "1.0"
  triggers: dead code, prune dead code, vulture, unused functions, install the dead-code check, dead-code sweep
---

# Pruning Dead Code

Finds code that nothing calls, and removes it with evidence.

**Self-budget:** held to a **6,000-token ratchet (estimate and exact)** by `tests/structural/test_skill_self_budget.py`; both readings must clear it. Each `references/` doc is held to the 10,000-token per-doc budget.

**Activation triggers:** "dead code", "prune dead code", "vulture", "unused functions", "install the dead-code check", "dead-code sweep".

## What vulture can and can't tell you

Measured with vulture 2.16:

- **It matches names, not references.** Any use of a name counts for every definition with that name, so a name collision hides dead code. A cascade shows up one level per run: a function reachable only through a dead function is reported only once that function is deleted.
- **Its confidence is fixed per kind**, not measured: 60% for most definitions, 90% for imports, 100% for unreachable code and unused function arguments. `min_confidence` filters by kind, not by certainty.
- **It's blind to** decorator registration, framework callbacks, `getattr`, and names written as strings in config ([false-positives.md](references/false-positives.md)).
- **Its exit code can't prove the scan covered every file.** A syntax error prints a line on stderr, and the run still exits 3 when another file has findings. `scan.sh` and the gate both treat any line that isn't a finding as a failed scan.
- **Most raw findings are field noise.** On usa-wa, 99 of 155 were unused variables and attributes: Pydantic, SQLAlchemy `Mapped` and settings fields. `scan.sh` and the gate drop `unused variable`, `unused attribute` and `unused import`. Field deadness is a schema question, not a caller question, and imports are ruff F401's job.

## The Iron Law

```
NOTHING IS DELETED WITHOUT THE TRIAGE CHECKLIST.
NOTHING IS ALLOWLISTED WITHOUT A REASON.
```

A vulture finding is a candidate, not a verdict.

## Script path resolution

The skill's scripts ship inside it, not at the project root. Resolve each script once, then substitute the printed path wherever `<scan.sh>` appears below ([#63](https://github.com/gregoryfoster/skills/issues/63)):

<!-- skill:required id=skill-scripts -->
```bash
N=pruning-dead-code
for S in scan.sh; do SD=
  for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
    [ -f "$d/$S" ] && { SD="$d"; break; }
  done
  [ -n "$SD" ] || echo "$S not found in scripts/, .claude/skills/$N/scripts/, or ~/.claude/skills/$N/scripts/" >&2
  echo "<$S>=${SD:?}/$S"
done
```

`<scan.sh>` is a **placeholder** for the literal path printed here, not a shell variable. The allowlist test, `test_vulture_whitelist.py`, is in the skill's `assets/`, beside `scripts/`.

## `scan.sh`

`bash "<scan.sh>" [--json] [--attribute]` runs `uv run vulture` from the git toplevel with the project's own `[tool.vulture]`, then drops the three noise kinds.

- **`--json`** prints `[{kind, name, file, line, confidence}]`. `name` is null for unreachable code and unsatisfiable conditions.
- **`--attribute`** adds `likely_orphaned_by`, the newest commit that changed how often the name appears outside its defining file (`git log -S<name> -1`). It's "likely" because the pickaxe also matches docs and comments.

| Exit | Meaning |
|---|---|
| 0 | No candidates |
| 1 | Candidates, listed on stdout |
| 2 | Tooling failure: not a git repo, no `[tool.vulture]` table, uv or vulture missing, vulture exit 1 or 2, a line that isn't a finding, or `--attribute` in a repo with no commits. Fix this before reading anything into the result. |
| 127 | The script never ran (a wrong path). This is no verdict, and certainly not a clean scan. |

## The gate's dead-code block

`shipping-work`'s `pre-ship.sh` runs the same scan, with the same filter, in every uv repo whose root `pyproject.toml` has a `[tool.vulture]` table header. It runs after a passing test phase, and again when the gate reuses a recorded pass. It is **advisory forever**: nothing it finds changes the gate's exit code.

The allowlist holds everything already known, so every candidate the gate reports came from the branch being shipped. That catches the problem in the PR that causes it, with no comparison step. The gate's possible lines:

- nothing at all, when there's no config;
- vulture is not installed;
- the scan failed;
- `N new dead-code candidate(s)`;
- `No new dead-code candidates.`

## Install mode (a new project or a retrofit)

Show every change below to the user as a diff for review. Never apply wiring silently.

1. **Preflight.** The project needs a `pyproject.toml` with `uv.lock` (or `[tool.uv]`), in git. If `[tool.vulture]` already exists, this is a review of that config, not a rewrite. Either way, drop `verbose = true`: its `Scanning:` lines aren't findings, so every scan would read as failed.
2. **Add the dev dependency:** `uv add --dev vulture==2.16`.
3. **Write `[tool.vulture]`** in the root `pyproject.toml`, as a table header on its own line. The gate looks for exactly that line, so dotted keys or an inline table read as unconfigured.

   ```toml
   [tool.vulture]
   paths = ["src", "scripts", "vulture_whitelist.py"]  # production roots, then the allowlist
   exclude = ["src/mypkg/testing/"]  # test-support modules shipped under src
   ignore_decorators = ["@*.get", "@*.post", "@*.put", "@*.patch", "@*.delete"]  # per framework
   min_confidence = 60
   ```

   - `paths` lists production code only. A caller that exists only in tests isn't a caller.
   - Choose `ignore_decorators` per framework you detect, from [false-positives.md](references/false-positives.md).
4. **Draft the allowlist.**
   - Leave `vulture_whitelist.py` out of `paths` for this step; vulture exits 1 on a path that doesn't exist yet. Run `uv run vulture --make-whitelist > vulture_whitelist.py`, then put the entry back.
   - Convert every entry to **import form with a reason**: `from mypkg.db import ULIDType`, then `ULIDType.process_bind_param  # SQLAlchemy TypeDecorator hook, called by the ORM`.
   - vulture's `_.name` form is refused because nothing can check it for staleness. An import-form entry fails the allowlist test once its symbol is gone. Neither form is narrower: vulture matches names, so `A.hook` keeps `B.hook` alive too.
   - Delete variable, attribute and import entries: they're filtered already.
   - The generated `# unreachable code` and `# unsatisfiable` comments aren't entries. Fix that code, or leave it for the first sweep.
   - **A retrofit with a backlog** allowlists each untriaged finding with the reason `seed backlog #<tracking issue> — untriaged`. The first sweep works through them.
5. **Copy `assets/test_vulture_whitelist.py`** unedited into the project's tests, for example `tests/test_vulture_whitelist.py`. It finds the allowlist through `[tool.vulture] paths`. It fails on a missing reason, a generated reason, an `_.name` entry, or a stale entry, meaning an import or attribute that no longer resolves.
6. **ruff.**
   - Import-form lines pass E, F, I, W and UP (measured).
   - `Name.attr` lines trip B018, but only when the project selects `B` (or `ALL`). Only then add `[tool.ruff.lint.per-file-ignores]` `"vulture_whitelist.py" = ["B018"]`.
7. **Document the commands** in the project's command reference (`docs/COMMANDS.md`, or AGENTS.md): `uv run vulture`, and the scan with `--json --attribute`.
8. **Verify:**
   - `bash "<scan.sh>"` exits 0;
   - the allowlist test passes;
   - the gate prints `No new dead-code candidates.`;
   - on a throwaway branch, deleting one live caller makes the scan exit 1, naming the callee. That proves detection.

## Sweep mode

1. Run `bash "<scan.sh>" --json --attribute`. On exit 2, fix the tooling first; on 127, fix the path.
2. Triage every candidate with the checklist in [triage.md](references/triage.md). Delete only what passes it. When you delete a symbol, also delete the tests that exist only for it.
3. **Re-run until nothing new appears.** Each deletion can orphan the next level down.
4. Update the module docs that described the deleted code as live.
5. Keep the one tracking issue current, as [triage.md](references/triage.md#the-tracking-issue) describes. Allowlist a deliberate keep with its reason, in the same PR.

## Out of scope

- a timer or cron job;
- any failing ratchet;
- variables, attributes and imports;
- stacks other than Python (knip for JS/TS, or shipmonk's dead-code-detector for PHP, when one needs it);
- reachability analysis beyond vulture's name matching.
