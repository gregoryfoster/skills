# Branch Hygiene Rules

Loaded from [`SKILL.md`](../SKILL.md) for Rule 1 at Step 0, whole at Step 8, and
before any batch launches, beside [`execution.md`](execution.md), whose
Orchestrator-step and Worker-step numbers it cites. Step and Q numbers refer to
`SKILL.md`; Rule numbers refer to this file.

These rules prevent the class of failures that produced the Batch B→C conflict:

## Rule 1 — Work in your own worktree, synced before conflict analysis AND before every agent launch

**Never check out a branch in the main checkout** — it may be the user's, mid-work, and shared with other sessions. Cut a worktree from a freshly fetched `origin/main` (agents branch from `origin/main`, not local `main` — Rule 3), whose branch, `orchestrate/<topic>`, stands in for local `main` throughout.
```bash
git fetch origin
git branch orchestrate/<topic> origin/main   # not --new below, which cuts from the main checkout's HEAD
bash <main>/skills/using-git-worktrees/scripts/worktree-create.sh orchestrate/<topic>   # prints the path
```
Where the host has its own create script, use it instead — look now, since Q5 comes after Step 0: step 6's suite runs here, and the tree holds a slot of Rule 5's ceiling. Run skill scripts by absolute path from the main checkout (Worker step 1). A fresh tree has no stray to sweep, and its hooks lock nothing the user stands in (2026-10-27 skills).

Any push advances `origin/main` without moving this tree, and a stale tree corrupts the *plan*, less visibly: it produces a conflict map of a repo layout that no longer exists, and every downstream instruction inherits the fiction (process-log 2026-08-10: three workers were assigned an ownership boundary in a file that two merged PRs had already split apart; it surfaced only because a worker said so in its report). **So sync at Step 1–2 as well** — by launch time the plan is written and the tracking issue is filed.

**Before analysing the backlog, and before launching any batch**, in the orchestrator's worktree:
```bash
git fetch origin
git switch orchestrate/<topic> && git merge --ff-only origin/main
```

If `--ff-only` fails, the branches have diverged — stop and investigate. Fast-forward local `main` only where the main checkout is already on `main` and clean (`git -C <main> merge --ff-only origin/main`); otherwise leave it alone — nothing here reads it.

## Rule 2 — Advance main only by a fast-forward push, rebased on a fresh fetch

`origin/main` moves under the orchestrator (2026-10-27 skills: 17 commits during two commit hooks), so fetch immediately before every push, and never force:
```bash
git fetch origin
git rebase --rebase-merges origin/main   # the plan commit on orchestrate/<topic>
git push origin orchestrate/<topic>:main # refused unless a fast-forward: repeat
```

**Re-make a batch's merge, don't rebase it:** `--rebase-merges` replays its worker merges, re-asking each hand-resolved conflict. Fast-forward `orchestrate/<topic>` to the fresh `origin/main`, then `merge --no-ff batch/<X>` (2026-11-02 skills).

If the rebase moved the tip, what was measured on the old one is stale: re-run a batch's gate before the push, and re-measure the baseline after it (Rule 3). Where the human merges and pushes the batch themselves, Rule 1's sync is the whole sequence.

**Under a PR-only ruleset** (`.skills/merge_mode` `pr`), `main` refuses this push: after the same rebase and gate, push `orchestrate/<topic>` and open one PR. Its merge is the human's go, and Orchestrator step 10's sync waits for it: workers are cut from `origin/main` (Rule 3).

## Rule 3 — Do not assume `isolation: "worktree"` auto-merges; verify and merge per worker

The `isolation: "worktree"` parameter runs the agent in a temporary worktree. Its post-completion behavior is **inconsistent** — parallel volleys have produced all four of: an un-merged `worktree-agent-<id>` branch (most common), a commit straight onto the orchestrator's current branch, a custom-named branch the agent picked, and work left **uncommitted** despite a "completed" signal (process-log 2026-05-09, 2026-05-11).

**The base, by contrast, does not vary: worktrees are cut from `origin/main`, independent of the orchestrator's checked-out branch.** Sub-wave 1 hides this — `batch/<X>` still equals `main` — and by sub-wave 2 the batch branch carries everything merged since, so the gap widens with batch depth. Rule 1 does not cover it: local `main` can be current and the agent's tree still wrong. Two obligations follow, both the orchestrator's:
- **Brief every worker to `git merge batch/<X>`** — worker protocol step 3, immediately after the isolation pre-flight. Expect a fast-forward.
- **Give every worker prompt the expected test count on `batch/<X>`**, plus "stop if it does not match" — the only detector that has caught this. In #144 Batch A two of four agents found it because a briefed `1740 passed` read `1644` in their tree; one had been told to trim a file to a target measured on a version it lacked, and the other two would have edited a tree missing eight merged issues. Give a number, not an exhortation to "verify your assumptions" — that gets confirmation.
  - **Measure that number in a tree cut the way the workers' are** — not in the orchestrator's checkout, and not by adjusting its count for the causes you know of — **at the commit the plan lands on**, after the Step 8 push (2026-10-27 skills) — **and name any expected delta and its cause in the brief**; at the gate, run the suite in a tree cut the same way where you can, so the arithmetic needs no delta (observo did, and every gate closed exactly), and otherwise reconcile the difference by file (`pytest -rs`), not by a number carried from the baseline. A worktree can differ from the main checkout structurally, not by drift (uninitialised submodules, absent build artifacts), and a number carried across trees makes this stop condition fire on every worker it exists to protect (process-log 2026-09-16 observo, whose counts the entry keeps: a third test skips wherever no frontend bundle has been built). The skipped tests are a finder as well as a correction: [`batch-design.md`](batch-design.md).

**Operating rule: the orchestrator owns the merge** — reconcile, then merge explicitly, on every completion signal. Its checklist is **Orchestrator step 5**, the one authoritative copy; the deploying-checkout caveat is Orchestrator step 2's.

*Batch work* moves `main` only when the human merges the batch branch, via Rule 2's push sequence. The one thing the orchestrator pushes on its own authority is the Step 8 design doc, before any batch branch exists — and it must, since worktrees are cut from `origin/main` and an unpushed plan reaches no worker.

## Rule 4 — Fix commit messages before continuing after a rebase conflict

A message `git rebase --continue` generates from a conflict resolution replaces the `#N type: description` format with a verbose blob. Fix it immediately with `git commit --amend` on that commit **before** continuing the rebase or adding more commits — amending the wrong commit requires a `reset --soft` recovery.

```bash
git rebase --continue          # resolves conflict, creates commit with bad message
git commit --amend -m "..."    # fix message before doing anything else
# only then: git rebase --continue for the next patch (if any)
```

## Rule 5 — Cap per-batch parallelism at the host project's worktree provisioning ceiling

`isolation: "worktree"` is an Agent tool parameter; it does not control the host project's worktree-create tooling. If that tooling has a finite resource ceiling (port pool, docker port range, license slot), exceeding it produces **silent fall-through**, not a graceful error: the agent's worktree-create script may print a warning and fall back to plain `git worktree add` (losing project-specific provisioning), or — worse — drop the agent into the main checkout where it modifies tracked files in place.

**Before launching any batch**, verify `len(agents) ≤ project ceiling` established in Q5; past it, chunk into sub-waves (Step 7) rather than narrowing.

**Slot-reclaim semantics**: a well-behaved host-project `worktree destroy` synchronously frees its slot (port, vhost, DB clone), and the next `worktree create` reclaims the lowest free number. So the ceiling counts *concurrently live* worktrees, not lifetime allocations; a slot leaks only when `destroy` fails partway. That is what makes chunking work: destroy a sub-wave's completed worktrees before launching the next, and no wider pool is needed.

**Recording the ceiling**: capture it in the design doc's "Approved approach" section so subsequent sessions inherit it without re-interviewing. To *re-verify* it in a later session, read the port number off any `worktree create` output (e.g. the plan-doc worktree): the pool's bounds don't change between sessions, so one assignment confirms it. **That confirms the provisioning pool and nothing else.** A recorded ceiling can name the wrong resource entirely, and this shortcut re-confirms the number that was already right: one repo carried "9 (dev.sh port pool)" for five weeks while a single 2-CPU / 4-GiB VM ran every worktree's database and suite, capping concurrent *verification* at 3 (2026-09-16 wordpress). Re-read which resource binds, not only the number — Q5's capacity half is in [`shared-backing-services.md`](shared-backing-services.md).

## Rule 6 — Detect worktree fall-through at runtime

A ceiling check is a precondition, not a guarantee — Q5 answers can be wrong, port pools can shrink mid-run, scripts can fail in new ways — so the orchestrator MUST detect an agent that fell through into the main checkout.

**Between worker signals**, the orchestrator runs:
```bash
git -C <main checkout> rev-parse --is-inside-work-tree   # must print true
git -C <main checkout> status --porcelain
```

**Read the exit code, not only stdout.** A linked worktree *shares* `.git/config` with the main checkout, so a worker's stray `git config` — or a bare `git init --bare` whose path mis-resolves — can set `core.bare = true` there, and that makes `git status` **fail** with empty stdout. To a caller reading output alone, that is indistinguishable from "clean": the corruption **disables** this detector rather than tripping it, and keeps answering "clean" forever (#189, twice in one four-agent batch). Hence the canary above, and hence a non-zero exit is as much a halt as any output. Brief workers to give every repo-creating git command an explicit path (`git -C <tmpdir> init`).

**Snapshot both, and the main checkout's HEAD and branch (`rev-parse HEAD`, `branch --show-current`), before the first launch**: the main checkout may hold the user's own work (Rule 1), so the signal is any line or HEAD that differs from the snapshot — but a change the user made is not one: ask before salvaging.

A difference means a worker fell through and is modifying the main checkout. Stop processing this batch's completion signals until the salvage completes and `git -C <main> status --porcelain` matches the snapshot again. Identify the responsible agent (most recently signaled, or — if commits ended up on the wrong branch — via `git -C <main> log <snapshot HEAD>..HEAD`), and salvage per the Recovery procedure in [`references/recovery.md`](recovery.md).

It is cheap and runs on the orchestrator's host: do it on every signal, not just on suspicion.
