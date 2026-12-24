# The cadence under a PR-only ruleset: `merge_mode` `pr`

Split out of [cadence.md](../cadence.md#under-a-pr-only-ruleset-merge_mode-pr)
in v1.32: this section was over a quarter of that document, and it grows with every
`pr`-mode fix. cadence.md keeps why the mode exists; this is what the `pr`
render adds, how it keeps one PR, why the knob is read twice, and what
GitHub needs.

- **`direct` or absent: nothing changes.** `install-cadence.sh` renders
  today's workflow, byte for byte, and the job does what it did.
- **`pr`: the same workflow plus six insertions and a second job,** none
  removed or rewritten. `pull-requests: write`; the measure job's `pushed`
  output; a `Read the merge
  mode` step before the credential preflight, which reads the committed knob
  with `merge-mode.sh`'s grammar and fails on an unusable one, and a `Hold
  the run to the default branch` step after it (below); a `Take in the measurement PR's
  rows` step after the preflight (below); `GH_TOKEN` and an `id` on the
  commit step; after `# --- push ---`, a path that pushes
  `context/weekly-measurement` and opens or updates one PR into the default
  branch; and a `start-checks` job that approves the runs GitHub holds on
  that push (below).
- **Only on the default branch.** The PR path merges the measurement
  branch into the branch the run is on and pushes the result, and
  `workflow_dispatch:` can name any branch. Dispatched on `feature/x`, the
  row carried `feature/x`'s commits into the open PR into the default
  branch, unreviewed under a bot's title, and opened a second PR into
  `feature/x` ([#683](https://github.com/gregoryfoster/skills/issues/683)).
  So a `pr` run stops before the credential is spent unless it is on the
  default branch, read from `origin` (`git ls-remote --symref origin HEAD`)
  rather than the event, and unread is a refusal. The run's full
  `GITHUB_REF` is compared with `refs/heads/<default>`, so a tag named like
  the default branch doesn't pass. It binds the workflow as
  rendered: a branch that edits its own copy is past it, as anyone with
  write access already is. `direct` is not held. Its row lands on the
  dispatched branch itself and is reviewed in that branch's own PR; no
  branch's commits reach another's.
- **One PR, not one a week.** While the branch carries rows no finished PR
  took (an open PR's, or a run's whose PR was never opened), each run merges
  its row *into* that branch. Those rows stay first and in order, the default
  branch comes in with the row, and the push is a fast-forward, so the PR
  never conflicts with its base. When no PR is open and the branch's tip was
  the head of a PR that merged or closed, the branch restarts at the default
  branch plus the row. A merged PR's rows are already there, and a squash
  merge would otherwise carry them twice; a closed PR was a no. An open PR
  always wins, even when a closed one shares its head. Only this repo's PRs
  count: `gh pr list --head` matches a branch *name*, so a fork's PR from a
  branch of the same name is filtered out by `isCrossRepository`.
- **Each row is measured after the one before it.** The job checks out the
  default branch, whose ledger lacks the open PR's rows. Measured there,
  every row after the first took its `delta_days` and `delta_tokens`, and
  the seam sweep its `--base-ledger` interval, from the last *merged* row:
  [the delta check](../cadence.md#the-delta-check) warned on every run while the PR was
  open, and the merge landed the wrong deltas. So when the push would keep
  the branch, the take-in step merges it in before the sweep, deciding
  which PR with the fragment the push runs, written once in the installer
  ([#683](https://github.com/gregoryfoster/skills/issues/683)). It merges with `--no-commit`: `HEAD`
  stays the default branch's tip, so the row's `repo_commit` is a commit
  that branch keeps even after a squash merge, and the commit step records
  the merge with the row. The push decides again, since a PR can merge
  mid-run. When the PR it took in has ended by then (squash-merged, with
  or without its branch deleted, or closed), the row is refused. Pushed,
  it would have reopened those rows in a new PR whose merge base is the old
  default tip, the squash's rows shown again; reproduced on
  [#683](https://github.com/gregoryfoster/skills/issues/683). A fresh
  run measures after them: dispatch it (`gh workflow run
  context-cadence.yml`) or let the next scheduled run, never GitHub's
  *Re-run jobs*, which reuses the run's `GITHUB_SHA`, so checkout gives it
  the commit from before the merge again. A PR merged with a merge commit
  is the exception: its tip is in the default branch's history, so the
  branch restarts with the row merged into the default branch's new tip.
  Into it, as the open-PR path merges into the PR's branch: the row then
  follows any row that landed mid-run, and the PR has one merge base, the
  default tip, so its diff is the row alone. `record-telemetry.sh --repair` after the fact was the other way,
  and it can't do this: it rewrites deltas, never the observed `seams`.
- **A refused push is reported once.** On the PR's branch a refusal is a
  rule or a concurrent push, not a race a rebase fixes. A `GH013` or
  protected-branch refusal is named as one, and nothing is retried.

**The knob is read twice, on purpose.** The permissions block is static, so
the installer reads the primary checkout's knob and renders by it: widening
the token for every consumer would have changed every direct repo's
workflow. A `pr` render then follows the *committed* knob at run time.
Switched back to `direct`, it pushes to the default branch without a
re-render, and `--check` prints a `merge mode:` line saying so. Switched to
`pr` under a direct render, the runs keep pushing to the default branch, so
`--check` reports `STALE` and exits 3. Re-running the installer re-renders
either way. The job reads the checked-out file, so a `pr` knob not committed
as it reads (untracked, only staged, or edited after a `direct` commit)
renders the PR path and then runs `direct`; the installer and `--check` say
so.

**What GitHub needs, and what it won't do:**

- **Actions must be allowed to open PRs** [documented]: Settings → Actions →
  General → Workflow permissions → *Allow GitHub Actions to create and
  approve pull requests* (an organization can hold it off). Off, the branch
  is still pushed, the job fails naming the setting, and the next run keeps
  that row.
- **A PR opened with `GITHUB_TOKEN` gets its `pull_request` runs, but GitHub
  holds them for a maintainer's approval** (`action_required`, no jobs).
  Unapproved, they expire as `failure` when the PR closes, whether it merges
  or is closed to reopen. This workflow approves the held runs on each commit
  it pushes here, so they run as on any PR; a refused approval fails the
  workflow's run. A green `start-checks` job doesn't prove that checks started:
  it also passes when no held run appears within a minute, so read the PR's own
  checks. If a check still waits for approval, a human starts it:
  approve the held runs, push to the branch (merge the default branch in), or
  close and reopen the PR. [The hold measured on three cohort repos (#751);
  the rest on a scratch repo with a required check
  ([#803](https://github.com/gregoryfoster/skills/issues/803)).] So the
  measurement PR reaches `CLEAN` with no human step, for a new PR and for a
  later run's push, which gets a held run of its own. The `start-checks` job
  polls a minute for them (they appear 7–8 s after a push). It runs whenever
  the row was pushed, even if a later step then failed the measure job
  ([#865](https://github.com/gregoryfoster/skills/issues/865)). It holds
  `actions: write` alone, with no checkout or secret: that token may approve
  any held run and dispatch workflows. Not a `workflow_dispatch` of
  the CI: its check never satisfied the required one. A strict ruleset still
  blocks the PR once the default branch moves;
  [`shipping-work`'s *Merge on green*](../../../shipping-work/references/pr-mode.md#merge-on-green)
  recommends strict off. *Known limit:* GitHub accepts the approval for a
  bot's own run, but documents it only for a fork's. If that stops, a GitHub
  App token avoids the hold, at the cost of a secret.
- **The late merge is safe where git merges it, not on GitHub's button.** The
  union attribute is in the tree, and the runner defines the other two
  drivers, so every merge *this job* makes is clean. GitHub's merge has no
  config, so `context-counts` can't run there, and its handling of `union` is
  undocumented. If the PR shows a conflict, run the workflow by hand: its
  merge brings the default branch in with every driver.
