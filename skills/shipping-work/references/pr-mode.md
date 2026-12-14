# Shipping in `pr` mode

`.skills/merge_mode` set to `pr` means work reaches the default branch
through a pull request merged on GitHub, never through a local merge
([#342](https://github.com/gregoryfoster/skills/issues/342)). Absent, or
`direct`, SKILL.md applies as written. The knob is one word, read from the
primary checkout; `bash "<merge-mode.sh>"` prints it. Its exit 2 means the
file is unusable: fix it, and never read it as `direct`. One exit 2 is not
about the file. From a linked worktree of a primary made with `git init
--separate-git-dir`, git knows no path to the primary's work tree, so the
message says to run from the primary checkout: do that.

A PR-mode ship is two passes, both started by "ship it":

- **The PR pass** runs while the branch has no PR, or an open one: Steps 1–7,
  ending with the PR open.
- **The post-merge pass** runs once the PR shows as merged: the main checkout
  moves to the merge, and Step 8 runs there.

With `.skills/pr_merge` set to `on-green`, one "ship it" runs both: the PR
merges once its CI is green, and the post-merge pass follows
([Merge on green](#merge-on-green)).

**A `direct` repo whose default branch needs a PR** fails at Step 4's push. In
`direct` mode, `bash "<pr-merge.sh>" requires-pr` prints `required` when a
ruleset on the default branch requires a pull request and this user can't
bypass it: stop before the push, and point the user to `.skills/merge_mode`.
`bypassable` and `none` go on. Its exit 2 is no answer, so the push decides.
Classic branch protection isn't read, because seeing it needs admin.

## Which pass

From the feature branch, after Step 1:

```bash
gh pr view --json number,state,url
```

| Answer | Pass |
|---|---|
| exit 1, `no pull requests found for branch "<branch>"` | the PR pass: none exists yet |
| `"state":"OPEN"` | the PR pass: Step 4's push updates it |
| `"state":"MERGED"` | the post-merge pass |
| `"state":"CLOSED"` | stop and ask. A push to a closed PR's branch neither reopens nor updates it, and a new PR is the user's call |
| any other failure | no answer. Fix gh (`gh auth status`) first |

**A found PR is not proof that a push updates it.** `gh pr view` finds the
branch's PR in any state, merged and closed included: against gh 2.102.0,
`gh pr view <branch>` on a branch whose PR merged exits 0 with
`"state":"MERGED"`. Read `state`, not the exit code.

On the default branch itself there is no PR to look up: that is Step 3's
refusal.

## The PR pass

- **Steps 1, 1.5 and 2** run as written. `doc-check.sh` compares the branch
  against the default branch either way.
- **Step 2.5.** No `using-git-worktrees` Phase 4 merge. Stay on the branch,
  in the worktree or not; every later step of this pass runs there.
- **Step 3.** No merge. Refuse when `git branch --show-current` prints the
  default branch, or nothing (a detached HEAD): there is nothing to open a PR
  from. Stop and ask; moving commits off the default branch is the user's
  call.
- **The HARD-GATE runs here,** before the PR opens, against each in-scope
  issue: re-read the body, confirm each requirement in the commits, and ask
  about anything missing. An issue that fails it gets no `Closes` line.
- **Step 4.** `bash "<push.sh>"` pushes the current branch with `-u`, so the
  branch is what's pushed. Then open or update the PR:
  - an open PR: the push updated it. Edit its body (`gh pr edit
    --body-file <file>`) only if the scope changed, and never to drop a
    `Closes` line alone (below);
  - none: `gh pr create --base <default> --head <branch> --title "<title>"
    --body-file <file>`. The default branch is `.skills/default_branch` when
    the project has one, else `gh repo view --json defaultBranchRef --jq
    .defaultBranchRef.name`.
- **The PR body** summarises the change and carries one `Closes #<n>` line per
  in-scope issue that passed the HARD-GATE. GitHub closes those issues when
  the PR merges into the default branch. These closing keywords are
  deliberate, and only here: the house rule against them in commit and
  comment prose still holds, since a keyword in a commit also closes its
  issue when the commit reaches the default branch.
- **A closing keyword cannot be retracted by editing the body**
  ([#565](https://github.com/gregoryfoster/skills/issues/565)). GitHub kept
  the link of an edited-out `Closes #<n>` and closed the issue at the merge,
  and it parses a checklist line to a human ("Close #<n> once they pass"), a
  negation or `Closes #<n>?` alike: a `Refs` issue closed that way and
  stayed closed ([#768](https://github.com/gregoryfoster/skills/issues/768)).
  So an intended close is a line that reads exactly `Closes #<n>`. Before
  `gh pr create` and before any body edit:

  ```bash
  bash "<pr-merge.sh>" check-body <file>
  ```

  Exit 5 prints each other line with a closing keyword, `owner/repo#<n>` and
  issue URLs included, as `stray <line> <text>`: reword each. Once the PR is
  open, and after any edit, `bash "<pr-merge.sh>" check-pr <m>` exits 5
  unless what the merge will close, sidebar links included
  (`closingIssuesReferences`), is exactly the `Closes` lines, and no commit
  message on the branch closes an issue they don't declare. To drop one
  still listed, remove it in the PR's Development sidebar; the post-merge
  pass reopens it if the merge closed it anyway. Exit 2 is no answer, and a
  gh without that field gives it: never skip the check.
- **With `.skills/deploy_command` or `.skills/pre_restart` set**, an issue
  whose requirement concerns what production runs gets `Refs #<n>`, not
  `Closes #<n>`. The merge would close it before the deploy or the check
  ran, which the HARD-GATE forbids. The post-merge pass closes it once the
  deploy exits 0, or, without one, once the check passes (the restart
  itself stays the user's).
- **Step 5.** Each issue comment links the PR (`PR #<m>: <url>`) beside the
  usual bullets, above the `Follow-up:`, `Known limits:` and `For #N:`
  sections.
- **Step 6.** Close nothing. The merge closes the `Closes` issues.
- **Step 7.** The Status column reads `PR #<m> open, awaiting review`. A
  `Refs` issue reads `PR #<m> open; closes after the deploy` (or `after
  the check`).
- **Step 8** waits for the post-merge pass. Say so in the report.

## Merge on green

`.skills/pr_merge` set to `on-green` carries the ship through the merge
([#760](https://github.com/gregoryfoster/skills/issues/760)). It is for a repo
where nobody reviews and a PR merges once CI is green. `bash "<pr-merge.sh>"
mode` prints `review` (no file: the PR pass ends at Step 7, as above) or
`on-green`, reading the primary checkout like `merge_mode`. Exit 2 means the
file is unusable: fix it, and never read it as either word. A user who says
"ship it and merge" opts in for that ship alone.

After Step 6, in place of Step 7's report:

```bash
bash "<pr-merge.sh>" merge <m> "$(git rev-parse HEAD)"
```

The SHA is the head that Step 4 pushed and the gate passed. The wait is
bounded by `--timeout`, 30 minutes by default. A shell that stops long
commands sooner runs it in the background, or passes a shorter `--timeout`
and runs it again on exit 4. Claude Code's Bash tool, for example, stops
them at 10 minutes.

- **Green** means every check run and every commit status on that SHA ended
  `success`, `skipped` or `neutral`, in two polls in a row. GitHub's
  required checks aren't the test. Auto-merge (`gh pr merge --auto`) waits on
  those alone, and a repo can require none.
- **An attested PR is green** by the attestation's own design
  ([attestation.md](attestation.md)): its `Tests` step skipped on
  `gate/local`, a `success` status. The full suite runs in the default
  branch's push run after the merge, which `wait-main` waits on before the
  pull (below). Name that run in the report.
- **Refused (exit 5)**, both before the wait and before the merge, is a PR
  that:
  - isn't open, or is a draft;
  - has a head other than the SHA;
  - needs an approval: a ruleset's `required_approving_review_count` above 0
    or code-owner review, or a `reviewDecision` of `REVIEW_REQUIRED` or
    `CHANGES_REQUESTED`;
  - merges through a merge queue;
  - is `CONFLICTING`, `BEHIND` or `DIRTY`, or stays `BLOCKED` past
    `--settle` once every check is green;
  - has no merge method that both the base branch's rulesets
    (`allowed_merge_methods`) and the repository's settings allow;
  - would close anything but its `Closes` lines, or leave one open, as
    `check-pr` reads it, or whose subject or `--body` would close an issue
    they don't declare.
- **The merge** uses the first allowed of merge, squash and rebase.
  `--method` picks one, and it is refused unless allowed. The command is
  `gh pr merge <m> --<method> --match-head-commit <sha>`, so GitHub refuses a
  push that lands during the wait instead of merging it unseen.
- **The subject** is GitHub's default unless `--subject <text>` names one
  or `.skills/pr_merge_subject` holds a template, one line with `{number}`
  and `{title}`, such as `Merge PR #{number}: {title}`
  ([#762](https://github.com/gregoryfoster/skills/issues/762)). `--subject`
  beats the template, and `--body <text>` sets the body. A rebase makes no
  merge commit: `--subject` or `--body` with one is exit 2, and the template
  isn't applied. A subject that makes the host's CI skip the default
  branch's push run, such as a `release:` subject whose tag run re-validates
  the tree, leaves `wait-main` no check to wait on (exit 3) or only skipped
  ones (green). Pass `--allow-no-checks` to `wait-main` for that merge only
  when the host's runbook says the skip is by design.

| Exit | Then |
|---|---|
| 0 | Merged, or already merged at the SHA. The last line is `merged <method> <merge-sha> <deleteBranchOnMerge>`. Run the post-merge pass now |
| 1 | A check is red. Report its line, and for an Actions job the tail of `gh run view --job <id> --log-failed`, with the id from the URL's `/job/<id>`. Don't retry it or fix it without the user |
| 3 | Nothing ran on the SHA: a path-filtered workflow can run nothing. Ask before merging. On a yes, run it again with `--allow-no-checks` |
| 4 | Still pending at the timeout. Report what is pending. "ship it" resumes: the push changes nothing, Step 5 posts no second comment where one already links the PR, the PR body stays as it is, and this runs again |
| 5 | Refused, for the reason printed. The PR stays open |
| 2 | No verdict: gh or the knob failed. Fix what it names. After a failed `gh pr merge`, whether it merged is unknown: run it again, which answers 0 if it did |

On any exit but 0, Step 7 reports as above, with the Status `PR #<m> open`
followed by why it stopped. After exit 0 the post-merge pass runs as
written, with three additions:

- **In its step 1, before the pull,** wait for the default branch's push
  run on the merge commit
  ([#766](https://github.com/gregoryfoster/skills/issues/766)). Where the
  main checkout is a unit's `WorkingDirectory=`, the pull is production,
  and with strict required checks off (below) or an attested PR, that run
  is the first test of the tree that lands. The SHA is the `merged` line's,
  or, on a resumed ship, `gh pr view <m> --json mergeCommit --jq
  .mergeCommit.oid`:

  ```bash
  bash "<pr-merge.sh>" wait-main <merge-sha>
  ```

  | Exit | Then |
  |---|---|
  | 0 | The last line is `green <sha>`: that SHA, or the default branch's later tip, is proved. The pull is `git fetch origin`, then `git merge --ff-only <sha>`, landing exactly what was proved. Should the deploy then find HEAD behind its upstream, the tip moved again: run this again |
  | 1 | Red. Nothing is pulled or deployed, and no `Refs` issue closes. Run step 3's `post-merge` check, since the `Closes` issues closed at the merge, and report the red job as for exit 1 above. A revert PR is the user's call. Red on a later tip is a later merge's: the message says so and names the merge commit if it was proved, and pulling only that is the user's call. A run cancelled because a later push landed isn't red: the wait moves to the tip |
  | 3 | No push-triggered check ran on the merge commit. Ask before pulling. On a yes, run it again with `--allow-no-checks` |
  | 4 | Still pending at the timeout. "ship it" resumes: the PR shows `MERGED`, so the post-merge pass runs this again |
  | 2 | No verdict: fix what it names, and run it again |

- **In its step 1,** after the pull, run `git submodule update --init
  --recursive` when the repo has a `.gitmodules`.
- **In its step 4,** after Phase 5, run `git push origin --delete <branch>`
  when the `merged` line ends in `false`: GitHub deleted nothing.

Its report (step 5) is the ship's one report. It gives the Step 7 table with
each issue's final state, the merge commit, each check by job from the
`check` and `status` lines, the push run `wait-main` proved, and the deploy's
exit.

**Recommended: required checks with strict off.** In the default branch's
ruleset, set "require branches to be up to date before merging" off. With
it on, every merge puts every other open PR behind, and `merge` refuses
`BEHIND` (exit 5), so each one needs an update, another gate and another CI
run first. Dependabot doesn't rebase a PR for being behind. Strict off gives
up one thing, the pre-merge test of the combined tree, and `wait-main` puts
that test back in front of the pull. In the ruleset JSON (`gh api
repos/<owner>/<repo>/rulesets/<id>`), the rule reads:

```json
{
  "type": "required_status_checks",
  "parameters": {
    "strict_required_status_checks_policy": false,
    "required_status_checks": [{ "context": "gate" }]
  }
}
```

The ruleset is the repo's own: this is a recommendation, not a check.

## The post-merge pass

Started by "ship it" once `gh pr view` shows `MERGED`:

1. **Move to the main checkout,** which `git -C <row> rev-parse
   --show-toplevel` names, `<row>` being the path on the first row of `git
   worktree list`. That holds for a plain primary and for a submodule, whose
   first row is its git dir. When it fails with "must be run in a work
   tree", the row has no work tree. Any other error from git, such as
   "dubious ownership", is a refusal, not a layout: stop and report it.
   With no work tree:
   - **Marked `(bare)`:** a bare repository
     ([#587](https://github.com/gregoryfoster/skills/issues/587)). The main
     checkout is the linked worktree that holds the default branch, the row
     ending `[<default>]`. If no worktree holds it, stop and ask which
     checkout is deployed. Don't add one, since no unit runs from it.
   - **Unmarked:** the store of a primary made with `git init
     --separate-git-dir`, which names no work tree
     ([#605](https://github.com/gregoryfoster/skills/issues/605)). Ask where
     the primary checkout is.

   There, run `git switch <default>`, then `git pull --ff-only`. Only a pull
   that refuses to fast-forward means the local default branch has commits
   of its own: stop and report. Don't merge or rebase them. A bare clone
   sets no upstream. With a fetch refspec, its pull says "There is no
   tracking information". A plain `git clone --bare` has no refspec either,
   so its pull fetches origin's HEAD and fast-forwards, and only step 2
   notices, saying the branch has no upstream. Either way, set it, in this
   order: when `git
   config --get-all remote.origin.fetch` prints nothing, `git config
   remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'`; then `git
   fetch origin`; then `git branch --set-upstream-to=origin/<default>`. Pull
   again, and report it.

   Then, when `.skills/doctor.sh` exists, run `bash .skills/doctor.sh`. A
   pull does not move submodules, so a merged pointer bump leaves
   `skills-vendor/` on the old commit; the doctor fast-forwards it, or says
   why it can't ([#761](https://github.com/gregoryfoster/skills/issues/761)).
2. **Step 8 runs there.** Without `.skills/deploy_command`, a checkout that is
   a unit's `WorkingDirectory=` became production at the pull, so the next
   steps table follows it, and a restart row waits on `.skills/pre_restart`
   as Step 8 says; a refusal closes no `Refs` issue. With
   `.skills/deploy_command`, Step 8's `--check` and offer run from there,
   and `bash "<run-deploy-command.sh>"` deploys. In `pr` mode it refuses
   (exit 2) unless HEAD is the default branch and equals its upstream. The
   deploy runs the merge commit, or a later one on the default branch,
   never the branch tip.
3. **Close the held issues.** First, in place of checking by hand:

   ```bash
   bash "<pr-merge.sh>" post-merge <m>
   ```

   It prints `closed <n>` or `open <n>` for each `Closes` issue (a PR merged
   into any other base closes nothing, so report an `open` one), and
   reopens, with a comment, each issue this PR closed that no `Closes` line
   declares, printing `reopened <n>`. Its candidates are the body's closing
   keywords, `closingIssuesReferences`, and the issues closed in the five
   minutes after `mergedAt`: a link dropped in the Development sidebar is
   gone from the links, yet the merge can close its issue. For each, it asks
   GitHub for the closer, the closing PR or the PR that brought a closing
   commit in, rather than comparing `closedAt` with `mergedAt`, since the
   gap varies. A manual close or a commit pushed straight to the branch is
   not this PR's. Exit 2 is no answer: run it again. Report what it printed.

   Then close each `Refs` issue only after the deploy
   exited 0, or, without one, the check passed, under the HARD-GATE. This
   comes last, since one the merge closed through a kept sidebar link was
   just reopened.
4. **Destroy the worktree** with `using-git-worktrees` Phase 5. In `pr` mode
   `worktree-destroy.sh` fetches first, then accepts the merged PR as evidence
   when a squash or rebase merge left no ancestry. A worktree that holds
   initialized submodules is removed unattended too, once the script has
   verified it clean, and anything it finds stops it with exit 2, named.
   To delete the local branch
   afterwards: `git branch -d` deletes a squash-merged branch only while its
   pushed upstream ref is still here (with a warning), and refuses it once
   that ref is gone, so `git branch -D` is the instrument once destroy has
   accepted the PR.
5. **Report** the merge commit, the deploy's exit, and each issue's final
   state.
