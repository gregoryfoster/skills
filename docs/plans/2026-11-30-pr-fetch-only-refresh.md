---
title: A fetch-only refresh in merge_mode pr (#727)
date: 2026-11-30
status: draft
---

# A fetch-only refresh in merge_mode pr (#727)

## Problem

In `merge_mode` `pr`, `skills-submodule-update.sh` still runs `git submodule
update --init --remote --merge` in the primary checkout (`:2496` at
`c96dd729`), builds the bump in a private index, then checks the content back
out (`_pr_restore`, `:2649`). Between the two, the checkout holds the
unreviewed bump. A concurrent SessionStart hook that runs a vendored script
runs it. So does the next session after a kill in that window, or after a
restore git refuses: the hook itself (through its symlink) and `_install_doctor`'s call site 1 both run.
`pr` mode promises that nothing moves until someone reads the range.

## Approach

In `pr` mode, replace the in-place update with a fetch-only refresh. The
primary checkout never leaves the pointer the index records. For each
registered `skills-vendor/` submodule in the update's scope (the pins already
narrow it), with a gitlink in the index:

1. **`--init`.** A path `git submodule status` marks `-` is initialised with
   `git submodule update --init --checkout`, without `--remote`. That checks
   out the recorded pointer, which is main's and reviewed.
2. **The fetch.** `git -C <sub> fetch`, the call `--remote` itself makes.
3. **`--remote`'s tip.** The tip is `refs/remotes/<remote>/<branch>`. The
   branch is `submodule.<name>.branch` from `.git/config`, then from
   `.gitmodules`, else `HEAD`; `.` means main's branch. The remote is the
   current branch's remote, else the sole remote, else `origin`, as git's
   `repo_default_remote`. A tip that doesn't resolve fails the update, as
   git's "Unable to find … revision" does.
4. **`--merge`, from objects.** The new pointer is computed from the
   submodule's HEAD `H` and the tip `T`:
   - `T` contains nothing past `H`: `H`;
   - `H` is an ancestor of `T`: `T`;
   - otherwise, diverged: a merge commit, from `git merge-tree --write-tree H
     T` and `commit-tree -p H -p T`, with `git merge`'s message.
5. **The private index.** Gitlinks go in with `update-index --cacheinfo
   160000,…`. The doctor is read with `cat-file --filters <new>:…/doctor.sh`,
   with `_pr_doctor_source`'s installer, mode and link rules applied to the
   tree.

`_pr_restore` stays, and still runs before the network. It now moves only
reviewed content onto the index's pointer, for example after a merged PR is
pulled. That is what `_pr_check_merged` and the renders check rely on. A sync
git refuses leaves no bump on disk, so the run still proposes.

The `mode pr` marker stays. It is the in-flight lock and the kill count. Its
`_heal_pr` stays too, for a marker an older hook left. `direct` mode is
unchanged.

## Tradeoffs / alternatives

- **The measured-reason exit (keep the in-place update).** Rejected.
  `--remote`'s tip, the pins and `--init` reduce to a fetch, a ref read and a
  checkout of main's own pointer. `--merge` reduces to an ancestry test, plus
  `merge-tree` for the diverged case. None needs the bump checked out.
- **The diverged merge in a temporary worktree of the submodule** (`git
  worktree add --detach`, then a real `git merge`). Measured to work on git
  2.54. Rejected: a kill leaves a worktree registration and directory to
  heal, and the merge runs the submodule's `post-merge` hook.
- **Drop `--merge` for a submodule with local commits.** Rejected: the brief
  requires the semantics be kept. Measured at `c96dd729`, though, today's
  `pr` run proposes a pointer only this clone holds: a local merge commit,
  or the local commit itself. That's filed as a note, not fixed here.

## Steps

1. Post this plan's decision and the brief's corrections on #727.
2. Write the red test first, at `c96dd729`. A fake bump's `install-doctor.sh`,
   `doctor.sh`, renderer and the hook itself each write a marker. Run it in
   the three cases: a probe at every git call the hook makes, a kill
   mid-run, and a refused restore.
3. Add the fetch-only path (`_pr_fetch_bump`), its `_pr_tree` gitlinks and
   the object-read doctor source. Rewrite the `:2592` comment.
4. Write a semantics test for each kept behaviour: the branch config, the
   remote's `HEAD`, a pin, local commits (ahead and diverged), `--init` on a
   deinit'd checkout, and an out-of-scope submodule left untouched.
5. Re-point the tests that change meaning: the refused restore, the old
   marker's heal (built by hand now), and the link-out doctor's log line.
6. Compare old and new hooks over the current `pr` tests' fixtures. `old..new`
   and the PR's tree must be byte-identical.
7. Update `pr-mode.md`: "What stays exposed" loses the three cases. Re-anchor
   the exact token counts.
8. Linux (`ubuntu:24.04`, bash 5.2, mawk, git 2.43), bash 3.2, then the
   forced gate.

## Open questions / risks

- The sole-remote default arrived late in git. On an older git, a
  submodule whose only remote isn't `origin` differs, only where git's own
  update would fail.
- `merge-tree --write-tree` needs git ≥ 2.38, and `pr` mode states ≥ 2.31.
  On an older git a diverged submodule is refused, and the refusal says so.
- The submodule's local branch is no longer moved by a `pr` run. Today
  `--merge` advanced it, then the restore detached it.
- Today's `git add skills-vendor/` also staged stray untracked files under
  `skills-vendor/` into the PR. A gitlink-only index drops that.
