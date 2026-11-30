# Finding the main checkout

Phase 4 merges in the main checkout, destroy runs from it, and a worktree
made without `worktree-create.sh` links its `.venv`. The first row of `git
worktree list` is not always that checkout
([#614](https://github.com/gregoryfoster/skills/issues/614)), so ask git, as
`shipping-work`'s post-merge pass does:

1. **`git -C <row> rev-parse --show-toplevel`,** `<row>` being the path on
   the first row of `git worktree list`. That holds for a plain primary and
   for a submodule, whose first row is its git dir. It names the main
   checkout.
2. **"must be run in a work tree",** or on git before 2.25 nothing at all:
   the row has no work tree.
   - **Marked `(bare)`:** a bare repository. The main checkout is the
     linked worktree that holds the default branch, the row ending
     `[<default>]`. If no worktree holds it, ask which checkout is meant.
   - **Unmarked:** the store of a primary made with `git init
     --separate-git-dir`. Only that primary knows its work tree: ask where
     it is.
3. **Any other error from git,** such as "dubious ownership," is a refusal,
   not a layout: stop and report it.

One layout answers wrong at step 1: a `--separate-git-dir` store whose path
ends in `/.git` is listed as the directory above it, which git takes for a
work tree. From a linked worktree nothing tells the two apart, so if the
path it names isn't your checkout, ask where the primary is.

## Linking a `.venv` by hand

A worktree that something else made, such as the Agent tool's `isolation:
"worktree"`, never ran `worktree-create.sh`. Link the main checkout's
`.venv` before the first test run, unless that checkout's
`.skills/worktree_venv` says `none`:

```bash
main=$(git -C "$(git worktree list --porcelain | sed -n '1s/^worktree //p')" rev-parse --show-toplevel) &&
  [ -n "$main" ] && { grep -qsxE '[[:space:]]*none[[:space:]]*' "$main/.skills/worktree_venv" || ln -s "$main/.venv" .venv; }
```

Under `none` the command links nothing: provision the worktree's own venv
instead, `uv sync`, sub-second against a warm cache. Only under `link`,
don't re-create: a freshly resolved environment is a different one, which
can collect fewer tests and still report green.

Where `$main` fails, step 2 applies, and the knob still holds. Read
`.skills/worktree_venv` where `worktree-create.sh` does, in the checkout
`bash "<resolve-worktree-root.sh>" --project-root` prints (`<dir>` in a
`.bare` layout, below). Unless it says `none`, link the `.venv` of the
checkout step 2 names, by hand.

## A `.bare` layout

Git's store in `<dir>/.bare`, a gitfile `<dir>/.git` pointing at it, and
every branch a worktree under `<dir>`. Its `.skills/` knobs are read from
two places, a split parked in
[#663](https://github.com/gregoryfoster/skills/issues/663):

- **`<dir>`:** `worktree_root`, `worktree_venv`, and `.skills/typesafe`
  with its key.
- **The current checkout:** every other knob, `merge_mode`,
  `deploy_command`, `pre_restart` and `default_branch` among them.

Nothing in `<dir>/.skills/` can be committed, since `<dir>` is not a work
tree.
