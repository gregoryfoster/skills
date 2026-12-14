# Destroy flags in depth

When each `worktree-destroy.sh` flag is the right instrument, and what each one
does **not** cover. The invocations and the one-line rules stay in
[SKILL.md](../SKILL.md#phase-5--destroy-the-worktree); this is the reasoning
behind them, which a destroy needs only when a flag is actually in question.

## Worktrees the harness provisioned

The Claude Code Agent tool's `isolation: "worktree"` checks out branch `worktree-agent-<id>` at `.claude/worktrees/agent-<id>/` — branch and directory leaf under different names, so no `WORKTREE_ROOT` override can reach it. Branch-first lookup handles it with no configuration and no extra flags.

## Submodules, and `--force`

git's `worktree remove` refuses any worktree with checked-out submodules (`fatal: working trees containing submodules cannot be moved or removed`), clean or dirty, before it looks at dirtiness; only `--force` gets past, and that skips the dirty check too. A project that ships submodules (e.g., `skills-vendor/*` consumed via `managing-skills`, initialized in a worktree by `.skills/doctor.sh`) hits this on every destroy. So the script checks such a worktree itself and forces the removal only when nothing would be lost ([#763](https://github.com/gregoryfoster/skills/issues/763)):

- `git status --porcelain --ignore-submodules=none` prints nothing: no change in the worktree or inside a submodule, and no moved submodule pointer;
- no submodule holds a commit that no remote-tracking ref reaches, even one whose pointer the superproject already committed (status is clean then), unless the primary's own copy of that submodule (`<common>/modules/<path>`) holds it, since the removal doesn't touch that copy. That covers a pin to a commit whose upstream branch was deleted, and a shallow pin behind upstream's tip;
- no submodule holds a stash entry.

The last two live only in the worktree's own submodule git dirs (`<common>/worktrees/<wt>/modules/<sub>`), which a forced removal deletes. Anything found is exit 2, naming it, before the lock is released or any process is killed; the check runs once more just before the forced removal, after the kills. A superproject stash made on the branch is named but not refused: stashes are shared across worktrees, so it survives the removal, and a refusal there would make `--force` the routine way out again.

**What the check cannot see.** A submodule commit reachable only from its reflog, or from a local tag; a deinit'd submodule's leftover git dir beside checked-out ones (a worktree with *only* such a dir still refuses, as git does); paths `skip-worktree` or `assume-unchanged` hide from status. A worktree whose only submodules keep their `.git` directory inside it is left to git, which refuses it. A pin that neither a remote-tracking ref nor the primary's copy holds, such as one only a remote tag reaches in a primary that never checked it out, is refused: the safe direction, and `--force` overrides it.

`--force` skips the check above and git's own: any uncommitted change, and anything in the worktree's submodule git dirs, is discarded. The Iron Law's merge gate is unaffected — `--force` only controls the final removal mechanics.

## `--unlock`

Normally never. The Agent tool releases its lock when the agent exits, and teardown runs after that, so the plain invocation is the normal path. Pass `--unlock` only when a destroy actually reports a held lock — which means the owner is still running or died without releasing, so check which before overriding. git refuses to remove a locked worktree and `--force` is *not* the remedy: it is a single `-f`, and git demands `-f -f` for a lock. `--unlock` releases the lock and changes nothing else, so uncommitted work still blocks removal. A gitignored `.venv` symlink is invisible to git's clean check and needs neither flag.

## `--dry-run`

It reports the resolved path, base ref, merge verdict, lock state, the submodule check and removal command, then exits without side effects — with the exit code the real run would return (1 on an Iron Law violation, 2 on a lock with no `--unlock` or a submodule worktree the check refuses). Safe to point at a live worktree, including one an agent is working in.
