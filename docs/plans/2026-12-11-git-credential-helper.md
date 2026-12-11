---
title: using-github-cli — a repo-scoped git credential helper for HTTPS pushes (#754)
date: 2026-12-11
status: draft
---

# using-github-cli: a git credential helper for HTTPS pushes

## Problem

git doesn't read `GH_TOKEN`. The `using-github-cli` hook (#334) gets the
token into each Bash call for `gh`, but a `git push` to an HTTPS origin
still needs a credential helper. On a host with none, the push fails with
`could not read Username for 'https://github.com'`. That's true whether or
not `GH_TOKEN` is set.

Measured 2026-12-11, read-only:

- **The refresh hook's `direct` mode is not affected.** Five repos run it:
  notifier, broker, wslcb-licensing-tracker, index and provisioner, with no
  `.skills/merge_mode`. All five have hook bumps landing on `main` between
  2026-11-26 and today, so their pushes authenticate, either over SSH or
  through a helper the host already has. `pr` mode brings its own helper
  (`gh auth git-credential`, #576).
- **Agents' own pushes are affected on co-status.** status's AGENTS.md
  (status#137) says "`git push` has no credentials here". Its workaround
  sources `.env` through `scripts/load_env.sh`, which `using-github-cli`
  forbids, and passes `gh` as the helper through `GIT_CONFIG_*` on every
  push.
- **co-provisioner solved this for itself.** It has a global helper,
  `scripts/git_credential_cohort_pat.sh` (provisioner#44). That helper reads
  `~/provisioner/.env`, where every repo's PAT is kept, so it doesn't carry
  to other hosts.
- **Other hosts' origins are unknown from GitHub.** `init-project-fastapi`
  sets up SSH deploy keys (Phase 1), so most clones are probably SSH. Only
  the hosts can say. See open question 1.

## Approach

Add to `using-github-cli`, following #334's 2026-09-28 design comment
(5877606023):

- **`scripts/git-credential-env.sh <ENV_FILE> <op>`**, the helper:
  - answers `get` only, with `username=x-access-token` and
    `password=<GH_TOKEN>`, read through `env-value.sh` from the given
    `.env`;
  - treats `store` and `erase` as no-ops, so git never keeps a copy;
  - prints nothing and exits 0 when there's no token, so git falls through
    to its usual failure;
  - never puts the token on a command line, because git reads the helper's
    stdout.
- **`scripts/install-git-credential.sh [--check|--uninstall]`**, the
  installer. It writes to the clone's **local** `.git/config`, which
  linked worktrees share, scoped to origin's own URL:
  ```
  credential.<origin-url>.helper = !bash '<primary>/…/git-credential-env.sh' '<primary>/.env'
  credential.<origin-url>.useHttpPath = true
  ```
  - With `useHttpPath`, the token goes only to this repository's own
    remote: never to other repos, other hosts, or `skills-vendor/`'s public
    fetches. git matches the URL it actually contacts, so the scope is
    `git remote get-url --push origin`, after `insteadOf` and `pushurl`.
    `--check` reports a stale entry when that URL changes. Probed on git
    2.54: origin's URL got the token, while another repo, another host and
    the same URL without `.git` got nothing.
  - The paths are the primary checkout's, using the same rule as
    `gh-env.sh`, CR 4070 included.
  - An SSH origin needs nothing: the installer says so and exits 0.
  - Re-running it changes nothing. `--check` exits 1 when origin is HTTPS
    and this entry is missing or stale. `--uninstall` removes exactly the
    entries it wrote.
  - Helpers the host already has stay in place and are asked first. Ours is
    added after them, as `pr` mode adds `gh`'s.
- **`gh-env.sh` adds one line of warning.** When origin is HTTPS and no
  `credential.helper` matches origin's URL, the hook prints the install
  line. It doesn't install anything itself, because a SessionStart hook
  shouldn't edit `.git/config` without being asked.
- **SKILL.md:** a section "HTTPS pushes" replaces the "Not here" bullet.

The refresh hook (`skills-submodule-update.sh`) is not changed. In
`direct` mode, a repo-local helper is simply there for its push. In `pr`
mode, the consumer's helpers already answer before `gh`'s. That keeps
managing-skills and #745's files untouched.

### Revision: the PR-only posture (operator, 2026-12-11)

Every cohort repo is moving to a protected `main` that requires PRs. Ten
issues were filed that day for the repos not yet there. That changes three
things in this plan, and the design itself stays the same:

- **Who needs the helper.** `direct` mode goes away, and `pr` mode brings
  `gh`'s own helper for the refresh hook, so the hook is out of scope. What
  remains is agents' own pushes. Under a PR-only `main`, every ship pushes a
  branch (`shipping-work`'s PR pass), so on a host with an HTTPS origin and
  no helper, nothing can ship at all. status is that case today.
- **How much the token can do.** With a ruleset that has no bypass, a token
  the helper hands out can push branches and tags, but it can't move `main`.
  The control is GitHub's rule, not the helper, which can't see refs anyway.
  So the helper becomes part of standard setup: `init-project-fastapi`'s
  Phase 11 runs the installer after the gh-env hook, and it does nothing
  when origin is SSH. That's a ruleset **without** bypass. A rule that lets
  the Admin role bypass it, as cannobserv's does, lets an admin's PAT move
  `main` through this helper as well.
- **Open question 1 (reading the hosts' origins) carries less weight.** The
  helper is safe to install everywhere, so it doesn't matter which hosts
  are HTTPS.

## Tradeoffs / alternatives

- **`gh auth setup-git`**: rejected. It writes a global helper that offers
  the token to every github.com URL, and it reads `GH_TOKEN` from the
  environment, so it fails wherever the export hasn't happened. That
  includes other SessionStart hooks and non-agent shells.
- **The token in the remote URL**: rejected. It shows in `git remote -v`, in
  logs and in `.git/config`.
- **Promote provisioner's global per-repo-PAT helper**: rejected for the
  cohort. It needs a `.env` holding every repo's PAT, which only
  co-provisioner keeps. A repo's own `GH_TOKEN` is the token every cohort
  `.env` already holds.
- **Have the gh-env hook install the helper itself**: rejected. A
  SessionStart hook that silently edits `.git/config` would surprise
  people. A one-line warning with the install command is enough.
- **A doctor warning in `managing-skills` instead of in the gh-env hook**:
  rejected. The refresh hook isn't the case that fails, and the hook
  already runs in every session that would need the warning.
- **Close #754 as unneeded**: rejected. status documents the failure today,
  and its workaround sources `.env`.

## Steps

1. Write `git-credential-env.sh` with tests:
   - drive it through `git credential fill` with no network;
   - origin's URL gets the token; another repo, another host and a
     different path get nothing;
   - `git credential approve` and `reject` write nothing;
   - CRLF and quotes are handled through `env-value.sh`;
   - the token never appears in any argv;
   - it works from a subdirectory and from a linked worktree.
2. Write `install-git-credential.sh` with tests:
   - HTTPS and SSH origins; idempotence; `--check` exit codes;
   - `--uninstall` removes only its own entries, leaving a pre-existing
     helper alone and asked first;
   - paths with spaces; a submodule root.
3. Add the warning to `gh-env.sh` (HTTPS origin, no matching helper), with
   tests that it fires, stays quiet for SSH or an existing helper, and
   still always exits 0.
4. Update `SKILL.md`: "HTTPS pushes" replaces the "Not here" bullet, and the
   description gains its triggers ("git push credentials", "could not read
   Username"). Update the README row and anchor the exact token count.
5. Verify for real:
   - a scratch clone with an HTTPS origin and a fake token must reach
     GitHub's authentication (401, not "could not read Username");
   - one dry-run push with a real token against a repo you name, if you
     want that;
   - a Linux run of the new tests in the docker rig.
   - `init-project-fastapi` Phase 11 runs the installer after the gh-env
     hook (the PR-only revision above).
6. Review (CR 4121–4170), merge `--no-ff` onto a fresh `origin/main`, run
   `pre-ship.sh` once, then wait for your go to push.
7. Write the wrap-up on #754 and a draft adoption issue for status. That
   draft replaces status#137's workaround and is filed only on your word.

## Open questions / risks

1. **Check the hosts' origins?** One read-only
   `git -C <checkout> remote get-url origin` per host would say which hosts
   push over HTTPS. Only you can approve SSH to the production VMs.
   Recommended: skip it and ship anyway. The helper is harmless on an SSH
   clone, and status is already a confirmed case.
2. **CR numbers:** #754 has no brief on #516. I've taken CR 4121–4170, the
   next free block after #753's 4114–4120. The coordinator may want a
   different block.
3. **Order of helpers on a host that already has one:** ours is asked after
   the host's. A stale global helper (an old PAT) would answer first, and
   the push would fail with a 401. `--check` lists the helpers that match
   origin's URL so that case can be seen, but the installer won't reset
   them. Resetting would override the host owner's choice.
4. **Pushes to another repo** (`GH_TOKEN_<REPO>`) stay outside this, as
   `gh` calls do: the helper answers only for origin.

## Revisions during the build

- **Host helpers are cleared for origin (CR 4121).** The plan kept the host's
  helpers and asked them first. Review showed that git sends `store` to every
  helper after a push, so a host's osxkeychain or `store` kept the token and
  answered with the stale copy after a rotation. The installer now writes an
  empty `helper` entry before ours, which clears them for origin's URL alone.
  That also settles open question 3, and `--check` no longer lists other
  helpers (CR 4122).
- **Marker keys** (`usingGithubCliHelper`, `usingGithubCliAdded`) record what
  the installer wrote, so it removes exactly that (CR 4125).
- **Only github.com origins** are accepted (CR 4123), and the installer needs
  git 2.31 or later (CR 4128).
