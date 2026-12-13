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
  negation or `Closes #<n>?` alike. Before `gh pr create` and before any body
  edit, reword every hit in the body file that isn't an intended close (this
  pattern also finds `owner/repo#<n>` and issue URLs, on BSD and GNU grep):

  ```bash
  grep -niE '\b(close[sd]?|fix(e[sd])?|resolve[sd]?)\b[^[:alnum:]#]{0,3}([[:alnum:]_.-]+/[[:alnum:]_.-]+#|#|https?://[^[:space:]]+/issues/)[0-9]+' <file>
  ```

  Then `gh pr view --json closingIssuesReferences --jq
  '[.closingIssuesReferences[].number]'` lists what the merge will close,
  sidebar links included, and must be exactly the `Closes` issues. To drop
  one still listed, remove it in the PR's Development sidebar; the
  post-merge pass reopens it if the merge closed it anyway.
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
  branch's push run after the merge. Name that run in the report.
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
    (`allowed_merge_methods`) and the repository's settings allow.
- **The merge** uses the first allowed of merge, squash and rebase.
  `--method` picks one, and it is refused unless allowed. The command is
  `gh pr merge <m> --<method> --match-head-commit <sha>`, so GitHub refuses a
  push that lands during the wait instead of merging it unseen. The merge
  commit gets GitHub's default subject.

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
written, with two additions:

- **In its step 1,** after the pull, run `git submodule update --init
  --recursive` when the repo has a `.gitmodules`.
- **In its step 4,** after Phase 5, run `git push origin --delete <branch>`
  when the `merged` line ends in `false`: GitHub deleted nothing.

Its report (step 5) is the ship's one report. It gives the Step 7 table with
each issue's final state, the merge commit, each check by job from the
`check` and `status` lines, and the deploy's exit.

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
3. **Close the held issues.** For each `Closes` issue, check that the merge closed it (`gh issue view <n>
   --json state`); a PR merged into any other base closes nothing. Then
   check that it closed nothing else. A link dropped in the Development
   sidebar is gone from `closingIssuesReferences`, yet the merge can close
   its issue, so take the candidates from the issues closed in the five
   minutes after `mergedAt` (`gh pr view <m> --json mergedAt`), both ends
   in its ISO 8601 form, such as `2026-08-07T16:16:07Z..2026-08-07T16:21:07Z`:

   ```bash
   gh issue list --state closed --limit 100 --json number --search "closed:<mergedAt>..<mergedAt+5m>"
   ```

   Keep each whose closer is this PR, or a commit it brought in: a keyword
   in a commit message closes once the merge lands it. Ask GitHub for the
   closer rather than comparing `closedAt` with `mergedAt`, since the gap
   varies. This prints the closing PR, or the PR that brought the closing
   commit in. Nothing printed is a manual close or a commit pushed straight
   to the branch, neither of them this PR's:

   ```bash
   gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n){timelineItems(itemTypes:[CLOSED_EVENT],last:1){nodes{... on ClosedEvent{closer{... on PullRequest{number} ... on Commit{associatedPullRequests(first:5){nodes{number}}}}}}}}}}' -f o=<owner> -f r=<repo> -F n=<n> --jq '.data.repository.issue.timelineItems.nodes[0].closer | .number // .associatedPullRequests.nodes[]?.number'
   ```

   Reopen each kept issue that isn't on a `Closes` line (`gh issue reopen
   <n>`), and say why. Then close each `Refs` issue only after the deploy
   exited 0, or, without one, the check passed, under the HARD-GATE. This
   comes last, since one the merge closed through a kept sidebar link was
   just reopened.
4. **Destroy the worktree** with `using-git-worktrees` Phase 5. In `pr` mode
   `worktree-destroy.sh` fetches first, then accepts the merged PR as evidence
   when a squash or rebase merge left no ancestry. To delete the local branch
   afterwards: `git branch -d` deletes a squash-merged branch only while its
   pushed upstream ref is still here (with a warning), and refuses it once
   that ref is gone, so `git branch -D` is the instrument once destroy has
   accepted the PR.
5. **Report** the merge commit, the deploy's exit, and each issue's final
   state.
