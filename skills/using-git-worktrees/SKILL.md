---
name: using-git-worktrees
description: A workflow for parallel branch checkouts via `git worktree`. Standardizes creation, lifecycle, and cleanup so multiple branches can be worked on simultaneously without colliding. Use when the user says "create worktree", "new worktree", "destroy worktree", "merge worktree", or "wt".
compatibility: Designed for Claude (claude.ai, Claude Code, or similar). Requires git. `lsof` is used for port cleanup in Phase 5 when a worktree records its dev-server port; install if needed.
metadata:
  author: gregoryfoster
  version: "1.1"
  triggers: create worktree, new worktree, destroy worktree, merge worktree, wt
---

# Using Git Worktrees

## The Iron Law

```
NO WORKTREE DESTROY WITHOUT VERIFIED MERGE OR EXPLICIT DESCOPE
NO BRANCH CHECKED OUT IN TWO WORKTREES SIMULTANEOUSLY
```

If the branch hasn't been merged (or the user hasn't explicitly waived the merge), you cannot destroy the worktree.
If the target branch is already checked out in another worktree (visible in `git worktree list`), you cannot create another worktree for it — git refuses, and so do we.

## Rationalization prevention

| Thought | Reality |
|---|---|
| "I'll merge later, just destroy it" | Destroy = work loss if commits aren't on a tracked branch. Merge or document descope first. |
| "Same branch in two worktrees is fine, I'll be careful" | Git refuses for a reason — divergent commits race. Use a different branch or a separate clone. |
| "The dev server is still running, but I want to destroy now" | Free the port first. A live process pinning files in the worktree blocks cleanup and leaks state. |
| "Every branch needs a worktree" | Short patches don't. Phase 1 exists to filter; skip it and you pay the overhead for nothing. |
| "The project has no wrapper, I'll just `cd ~/wherever`" | Resolution order is explicit: env var → `.skills/worktree_root` → default. Ad-hoc paths defeat reproducibility. |

## Parameterized invocation

Trigger phrases may include the target branch inline — e.g., `create worktree feature/foo`, `wt feature/foo`, `destroy worktree feature/foo`. Use it as the target; don't ask for a branch name.

## Script path resolution

The skill's `scripts/` ships inside the skill, not at the project root. Resolve each script once, then substitute its printed path wherever its `<name.sh>` appears below ([#63](https://github.com/gregoryfoster/skills/issues/63)):

<!-- skill:required id=skill-scripts -->
```bash
N=using-git-worktrees
for S in resolve-worktree-root.sh worktree-create.sh worktree-list.sh worktree-destroy.sh audit-worktree-zombies.sh merge-mode.sh; do SD=
  for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
    [ -f "$d/$S" ] && { SD="$d"; break; }
  done
  [ -n "$SD" ] || echo "$S not found in scripts/, .claude/skills/$N/scripts/, or ~/.claude/skills/$N/scripts/" >&2
  echo "<$S>=${SD:?}/$S"
done
```

A project-local `scripts/<name>` wins for that script alone ([#301](https://github.com/gregoryfoster/skills/issues/301)). Each `<name.sh>` is a **placeholder** for the literal path printed here, not an inherited shell variable — each Bash invocation runs in a fresh shell.

## Worktree root resolution

Every operation resolves the worktree directory in this order (first match wins):

1. **`WORKTREE_ROOT` env var** (highest priority) — explicit override for one-off invocations
2. **`.skills/worktree_root` file** — single-line path in the primary checkout (relative to it); the persistent default
3. **`<repo-root>/.worktrees/`** — fallback when neither of the above is set

Invoke `bash "<resolve-worktree-root.sh>"` to print the resolved root. Every other script that needs the root runs the `resolve-worktree-root.sh` beside it — the skill's own, unless that script is itself a project `scripts/` copy — so set the root with `WORKTREE_ROOT` or `.skills/worktree_root`: overriding the resolver changes only what this prints. A project that copies any of these scripts copies the whole `scripts/` directory, never single files. The final worktree path is always `<resolved-root>/<branch-slug>`, where `<branch-slug>` is the branch name with `/` replaced by `-` (e.g., `feature/foo` → `feature-foo`).

## Venv linking — `.skills/worktree_venv`

A worktree inherits no virtualenv, so `worktree-create.sh` symlinks the main checkout's `.venv` into it. The knob turns that off:

```bash
echo none > .skills/worktree_venv    # `link` (default) | `none`
```

Set it to `none` when **the main checkout is also a running service's `WorkingDirectory=`**. The symlink then hands every worktree one shared *mutable* environment while isolating it in every other respect, and the service's own tooling rewrites that environment under a worktree's test run. Two symptoms identify the case (uv 0.10.4; the shape generalizes to any tool whose *run* verb reinstalls the project):

- **`uv run` reinstalls the project.** A readiness timer running `uv run …` in the main checkout restamps `importlib.metadata.version(...)` to *main's* version mid-run, so a worktree suite on a bumped version fails `assert '0.38.0' == '0.37.0'` in a full run and passes in isolation.
- **`uv sync` prunes groups it was not asked for.** An `ExecStartPre=uv sync` deletes an opt-in dependency group whose test modules `pytest.importorskip` at module scope. Those become skips, not errors: hundreds of tests silently stop running against a suite that still reports green.

With `.skills/deploy_command` set, the service runs what the deploy built, but an editable project still needs `none` wherever that `.venv` runs anything (tests, a hook, a script):

- **A worktree runs the primary's code:** a console script, `python -I` or a `src/` layout imports it ([#853](https://github.com/gregoryfoster/skills/issues/853)).
- **A worktree breaks the primary:** its `uv sync` points the main checkout's imports at the worktree, then at nothing once it is removed (CannObserv/status#146).

With `none`, `worktree-create.sh` creates no `.venv` and says so on stderr; provision one (`uv sync`) — sub-second against a warm cache.

**Tracking.** Read from the **primary checkout**, so untracked works: such a file does not exist in a linked worktree at all, and reading the current checkout would drop the opt-out exactly where it is needed. Commit it only if it holds for every clone — a service's working directory is a property of one machine, not of the repo.

## Procedure

### Phase 1 — Decide whether a worktree is appropriate

A worktree is appropriate when at least one applies:
- Branch is long-lived (days+, not minutes)
- You need to work on a different branch without disturbing the current branch's environment
- The branch requires an isolated dev server, env config, or DB state
- A reviewer needs a clean main checkout to compare against

A worktree is **not** appropriate for:
- Short patches that will be committed and merged in one sitting (`git switch` is faster)
- Branches the user will switch back to immediately

If none apply, stop. Don't create a worktree just because the trigger phrase fired.

### Phase 2 — Create the worktree

```bash
bash "<worktree-create.sh>" <branch>          # existing branch
bash "<worktree-create.sh>" --new <branch>    # create the branch too
```

Flags are position-independent; `--help` works anywhere and never provisions; a stray second word is an error.

The script:
- Resolves the worktree root, refusing (exit 2) one inside the repo that git does not ignore: add it to `.gitignore`
- Refuses if `<branch>` is already checked out elsewhere (per the Iron Law)
- Runs `git worktree add <root>/<slug>` (with `-b <branch>` under `--new`)
- Symlinks the main checkout's `.venv` into the worktree when it has one, unless `.skills/worktree_venv` is `none`
- Prints the absolute worktree path on stdout
- Exits 0 on success, 1 on Iron Law violation (double checkout), 2 otherwise

### Phase 3 — Work inside the worktree

`cd` into the worktree path printed by Phase 2. Three responsibilities are yours (projects vary, so the skill cannot prescribe specifics):

- **Interpreter environment** — a worktree inherits no `.venv` / `node_modules`. `worktree-create.sh` links a `.venv` for you, but a worktree made by something else — notably the Agent tool's `isolation: "worktree"`, which calls `git worktree add` directly — never runs it. There, **before the first test run**, link the main checkout's by hand, `ln -s <main>/.venv .venv`, unless its `.skills/worktree_venv` says `none`: then provision one ([references/main-checkout.md](references/main-checkout.md)). Under `link`, don't re-create: a freshly resolved environment is a *different* one that can silently collect fewer tests and still report green.
- **Env separation** — if the project ships env files (`.env`, `/etc/<project>/.env`), copy or symlink them into the worktree. Consult the project's AGENTS.md.
- **Port allocation** — if the branch runs a dev server, allocate a distinct port so it doesn't collide with the main checkout's. Project AGENTS.md is authoritative for the scheme; if none is documented, pick an unused port and record it in `<worktree>/.port` so destroy can free it.

### Phase 3.5 — Verify worktree health

Before doing substantial work:

- `git rev-parse --show-toplevel` prints the **worktree** path (not the main checkout)
- `git status` is clean (or shows only the expected branch state)
- The dev server (if any) listens on the allocated port

Fix any failure first: work in the wrong checkout silently lands on the wrong branch.

### Phase 4 — Merge back to the main checkout

When the branch is ready:

1. Commit and push from inside the worktree
2. `cd` to the main checkout: `bash "<worktree-list.sh>"` lists the rows, and [references/main-checkout.md](references/main-checkout.md) says which one it is
3. `git switch main` (or the project's default branch)
4. `git merge <branch>` (a project whose AGENTS.md requires PRs sets `.skills/merge_mode` to `pr`; see below)
5. Confirm the merge succeeded before Phase 5

**`pr` mode** (`bash "<merge-mode.sh>"` prints `pr` from `.skills/merge_mode`; its exit 2 is never `direct`): no local merge. Push, then open the PR or hand off to `shipping-work`; once it merges, pull the main checkout and run Phase 5 ([references/pr-mode.md](references/pr-mode.md)).

If the branch is **descoped** (will not be merged), document why before Phase 5: a one-line note in the related issue or PR. The descope reason is required input to `worktree-destroy.sh --descoped <reason>`.

### Phase 5 — Destroy the worktree

```bash
bash "<worktree-destroy.sh>" <branch>
bash "<worktree-destroy.sh>" <branch> --descoped "<reason>"
bash "<worktree-destroy.sh>" <branch> --base <ref>   # verify merge into <ref> instead of project default
bash "<worktree-destroy.sh>" <branch> --force        # skip the clean check; discards uncommitted work
bash "<worktree-destroy.sh>" <branch> --unlock       # only when the destroy reports a held lock
bash "<worktree-destroy.sh>" <branch> --dry-run      # preview the decision, change nothing
```

Flags are position-independent here too (`--force <branch>` works).

The script:
- **Finds the worktree by branch**, via `git worktree list --porcelain`, so any layout works, whatever the directory is named. Only when the branch has no registered worktree does it fall back to the `<root>/<slug>` scheme `worktree-create.sh` uses, so a mistyped branch still names a concrete path.
- Verifies the branch is an ancestor of the base ref (the actual "merged" check, not just "pushed"). Default base resolution: `.skills/default_branch` → origin's HEAD → a bare clone's HEAD → `main`, preferring `origin/<base>` over local `<base>` so unpublished local merges don't fool the gate. `--base <ref>` verifies against an explicit integration branch instead (e.g., `batch/<x>` in a multi-agent orchestration), used as given. Refuses if the branch is not merged AND `--descoped <reason>` was not supplied. In `pr` mode it fetches first and also accepts a merged PR headed at the tip (squash, rebase); gh failing is exit 2.
- Refuses to destroy the worktree it is being run from, naming the main checkout to `cd` to.
- If `<worktree>/.port` exists, kills any process bound to that port via `lsof -ti tcp:<port>` (portable to macOS + Linux). Falls back to a warning if `lsof` isn't installed.
- Runs `git worktree remove <path>`. git refuses one holding submodules unless forced, so the script forces it only once verified clean (status, local-only submodule commits and stashes), else exit 2 before any kill
- Runs `git worktree prune` to clean stale metadata
- Exits 0 on success, 1 on Iron Law violation (unmerged work without `--descoped`), 2 on tooling failure

**Choosing a flag.** `--force` rarely: it discards what that check protects. `--unlock` normally never: a held lock means the owner is still running **or** died without releasing — check which before overriding, and note `--force` is not the remedy. `--dry-run` previews the decision and exits with the code the real run would return. Harness-provisioned worktrees (`.claude/worktrees/agent-<id>`) need no flags — branch-first lookup reaches them. The reasoning behind each: [references/destroy-flags.md](references/destroy-flags.md).

The branch ref itself is **not** deleted: dropping it, `git branch -d <branch>` afterward, is a separate decision.

### Auditing for zombie processes

Operators sometimes bypass `worktree-destroy.sh` (raw `git worktree remove`, manual `rm -rf`), leaving behind processes spawned from inside the now-gone worktree. Run the audit script to surface them. From the consuming project's repo root:

```bash
bash "<audit-worktree-zombies.sh>"         # prints zombies, exits 1 if any
bash "<audit-worktree-zombies.sh>" --quiet # silent; exit code only — wire into pre-flight
```

Detection-only — it does not kill anything. The operator decides whether to kill the listed PIDs: read each command line first, since another live session's shell whose text names a destroyed worktree is listed too. The audit never lists the shell that ran it or that shell's parents. It checks only the first worktree path in a command line, under the root as given, resolved through symlinks, or as the caller spells it. Exit 2 means it could not read the process table, not that none were found.

## Project-local wrapper scripts

When a project ships a wrapper (e.g., `./infrastructure/scripts/dev.sh worktree create|destroy`), it must invoke the upstream scripts under the hood, not reimplement them. The wrapper may:

- Pre-populate env files
- Allocate a port and write it to `<worktree>/.port`
- Run extra bootstrap (`composer install`, `npm install`, `uv sync`)

Wrappers must not silently bypass the Iron Law gates. If the wrapper genuinely needs to skip a gate, it must pass the explicit `--descoped <reason>` flag through to the upstream script — never delete the check.

## Notes

- `git worktree list` is authoritative — never maintain a separate registry
- A branch may be deleted while a worktree on it exists; reattach with `git worktree repair` if you need to recover
- A bare primary has no work tree: its `.skills/` knobs are read from the current checkout, and the root's `.gitignore` check skips it; `.bare` [differs](references/main-checkout.md)

## Detail Docs

- [references/destroy-flags.md](references/destroy-flags.md) — when each `worktree-destroy.sh` flag is the right instrument, and what each does not cover
- [references/pr-mode.md](references/pr-mode.md) — `pr` mode: Phase 4, and destroy's merged-PR evidence
- [references/main-checkout.md](references/main-checkout.md) — finding the main checkout in every layout, and linking its `.venv` by hand

**Self-budget:** held to a **6,000-token ratchet (estimate and exact)** by
`tests/structural/test_skill_self_budget.py` — both readings must clear it, so
no choice of measurement can loosen it.
