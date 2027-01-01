# Starting from the repo as it is, and landing through a PR (Phases 2 and 13–15)

The bootstrap changes a repo that may already have commits and issues. It works on a branch, opens a pull request and stops there. It never pushes the scaffold to `main`, and never touches an issue it wasn't given ([#958](https://github.com/gregoryfoster/skills/issues/958)).

## Start (Phase 2)

**From a clone,** since `configure-remote.sh` points an existing `origin` at the deploy key. Unless the session is already in one:

```bash
gh repo clone <GITHUB_ORG>/<PROJECT_NAME>
```

Run every later phase from its root. A repo created on GitHub with a LICENSE, a README or a `.gitignore` is normal: its commit is the base of the PR.

**The branch,** after Phase 2a, because it may commit:

```bash
set -euo pipefail
git fetch origin
if [ -z "$(git ls-remote --heads origin)" ]; then
  # No commit at all: a PR needs a base branch, so main gets one empty commit.
  git switch --orphan main
  git commit --allow-empty -m "chore: start the repository"
  git push -u origin main
fi
git rev-parse --verify --quiet origin/main >/dev/null ||
  { echo "origin has branches but no main: rename its default branch first" >&2; exit 1; }
git switch chore/foundation 2>/dev/null || git switch --no-track -c chore/foundation origin/main
git ls-files
```

The scaffold's CI and its deploys both take `main`, so another default branch is renamed before going on. An aborted run's branch is reused.

**The files `git ls-files` prints are the repo's own.** Before any phase writes over one:

| File | Do |
|---|---|
| `LICENSE` | Keep it |
| `.gitignore` | Keep its lines, and add the scaffold's that are missing |
| `README.md` with only GitHub's title and description | Replace it |
| Anything else a phase would write | Show the user both versions and ask. No answer means keep theirs, and say so in the PR |

## The issue and the commit (Phase 13)

**`ISSUE`** is the number the commit and the PR name. When the user gave one, use it, and don't edit, comment on or close it. Otherwise open one now. `gh issue create` prints a URL, whose last part is the number:

```bash
url=$(gh issue create --title "Set up project foundation" --body-file <ISSUE_BODY_FILE>)
echo "ISSUE=${url##*/}"
```

Its body has a one- or two-sentence summary, `Design doc: N/A`, and the scope: a list of the scaffold's components.

```bash
set -euo pipefail
test "$(git branch --show-current)" = chore/foundation
git add -A
git commit -m "#<ISSUE> feat: set up project foundation" -m "<the key components, one per line>"
```

## Push (Phase 14)

```bash
bash skills/shipping-work/scripts/push.sh
```

It pushes the current branch and sets its upstream. If the push is refused, read why. Never force it, and never rebase onto unrelated history.

## The pull request (Phase 15)

Its body, in a file:

- **The summary and the scope.**
- **`Closes #<ISSUE>`** on a line of its own, when this run opened the issue. For an issue the user gave, `Refs #<ISSUE>`, unless they confirm the scaffold is all it asks for. No other closing keyword, even in prose.
- **`## Bootstrap provenance`:** `gregoryfoster/skills@<SKILL_SHA>`, so the run can be repeated from the same skill.
- **`## Follow-ups`:** everything an earlier phase said to note for the PR, such as a skipped test run. Under `PRIVATE_INDEX=co-pypi`, also (f) in [`private-index.md`](private-index.md).

```bash
set -euo pipefail
bash skills/shipping-work/scripts/pr-merge.sh check-body <PR_BODY_FILE>
gh pr create --base main --head chore/foundation \
  --title "#<ISSUE> feat: set up project foundation" --body-file <PR_BODY_FILE>
```

Then `bash skills/shipping-work/scripts/pr-merge.sh check-pr <m>` confirms the merge would close only what the body declares.

**Stop there.** Merging is the user's. The merge closes the `Closes` issue, and nothing else does.

## After the PR: the ruleset (the user's)

`main` takes no push once its ruleset is on. **When** depends on `GITHUB_CI`:

- **`yes` or `pre-commit`:** after the PR's first CI run has finished. GitHub offers a check by name only once it has run, and a wrong name blocks every merge. Require `test`, never `merge-check`, which skips on a PR.
- **`no`:** as soon as the PR has merged. There is no check to require, so leave out the `required_status_checks` rule. The ruleset still holds that `main` changes only through a PR. Add the rule when CI arrives.

The cohort's ruleset, for `gh api -X POST repos/<GITHUB_ORG>/<PROJECT_NAME>/rulesets --input <file>`, which needs admin:

```json
{
  "name": "main: PRs only",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [],
  "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    {
      "type": "pull_request",
      "parameters": {
        "allowed_merge_methods": ["merge"],
        "required_approving_review_count": 0,
        "dismiss_stale_reviews_on_push": false,
        "require_code_owner_review": false,
        "require_last_push_approval": false,
        "required_review_thread_resolution": false
      }
    },
    {
      "type": "required_status_checks",
      "parameters": {
        "strict_required_status_checks_policy": false,
        "required_status_checks": [{ "context": "test" }]
      }
    }
  ]
}
```

`merge` alone, because `merge-check` reads the PR's head from the merge commit's second parent. Why strict is off: [`pr-mode.md`](../../shipping-work/references/pr-mode.md#merge-on-green).
