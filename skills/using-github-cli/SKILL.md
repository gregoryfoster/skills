---
name: using-github-cli
description: Gives a repo's agent sessions GH_TOKEN without putting the token on any command line. A SessionStart hook writes one line to CLAUDE_ENV_FILE that reads the token from the primary checkout's .env, as data, inside each Bash call, and removes value lines an older hook left in a resumed session. It also warns when gh is missing or older than v2.78.0, the release that fixed `gh issue view` and `gh pr view`, and ships an installer for a git credential helper scoped to origin, so a push to an HTTPS origin gets the same token. It states the conventions around the token, namely cross-repo tokens per call, no stored gh login, presence checks that never expand a secret, and the REST fallback below the floor. Use when the user says "GH_TOKEN", "gh auth", "gh 401", "Bad credentials", "install the gh-env hook", "gh version", "projectCards", "export the token", "git push credentials", or "could not read Username".
compatibility: Designed for Claude Code (SessionStart hooks, CLAUDE_ENV_FILE) with bash and git. The hook is installed by managing-skills' install-hook.sh. gh itself is optional; the hook warns when it's missing.
metadata:
  author: gregoryfoster
  version: "0.1"
  triggers: GH_TOKEN, gh auth, gh 401, Bad credentials, install the gh-env hook, gh version, projectCards, export the token, git push credentials, could not read Username
---

# Using GitHub CLI

Every cohort repo keeps `GH_TOKEN` in its git-ignored `.env`. This skill gets it into each Bash call of an agent session, and writes down the rules that keep it out of transcripts, command lines and stale stores. Built from [#334](https://github.com/gregoryfoster/skills/issues/334), in the form [#748](https://github.com/gregoryfoster/skills/issues/748) asked for.

**Activation triggers:** "GH_TOKEN", "gh auth", "gh 401", "Bad credentials", "install the gh-env hook", "gh version", "projectCards", "export the token", "git push credentials", "could not read Username".

## The Iron Law

<!-- skill:required id=iron-law -->
```
NO TOKEN VALUE IN CLAUDE_ENV_FILE, ON A COMMAND LINE, OR IN OUTPUT
NO STORED gh LOGIN BESIDE THE .env TOKEN
```

Claude Code inlines `CLAUDE_ENV_FILE`'s text into every Bash call's `bash -c` command line. Any local user can read a command line: `/proc/<pid>/cmdline` is world-readable, and `ps` shows it. A process's environment is not readable by others. So the value may live in a shell's environment, never in the text that starts it.

## Rationalization prevention

| Thought | Reality |
|---|---|
| "`export GH_TOKEN=<value>` into `CLAUDE_ENV_FILE` is simplest" | That's #748: the value then sits in every call's command line. Write a line that reads it: this hook's. |
| "`set -a; . .env; set +a` loads everything I need" | It executes the file and exports every secret in it. Read one key, as data, per call. |
| "`echo ${GH_TOKEN:-unset}` checks it's there" | That prints the token when it's set. Use `${GH_TOKEN:+set}` or `[ -n "$GH_TOKEN" ]`. |
| "`gh auth login` once and stop worrying" | A second copy of the PAT goes stale on rotation, and a call that misses the export falls through to it: `HTTP 401: Bad credentials`. |
| "`gh issue view` exited 1, so the issue is gone" | Below v2.78.0, gh asks for the removed Projects (classic) field. Check `gh --version`; use `gh api`. |

## Script path resolution

The skill's `scripts/` directory ships inside the skill, not at the project root. Resolve its scripts once, and substitute each printed path wherever `<env-value.sh>` or `<install-git-credential.sh>` appears below ([#63](https://github.com/gregoryfoster/skills/issues/63), [#301](https://github.com/gregoryfoster/skills/issues/301)):

<!-- skill:required id=skill-scripts -->
```bash
N=using-github-cli
for S in env-value.sh install-git-credential.sh; do SD=
  for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
    [ -f "$d/$S" ] && { SD="$d"; break; }
  done
  [ -n "$SD" ] || echo "$S not found in scripts/, .claude/skills/$N/scripts/, or ~/.claude/skills/$N/scripts/" >&2
  echo "<$S>=${SD:?}/$S"
done
```

## Install the hook

Link the skill (`managing-skills`), then install the hook. Don't retype it and don't wire it by hand:

```bash
bash "<SKILL_DIR>/../managing-skills/scripts/install-hook.sh" \
  --hook gh-env.sh --skill using-github-cli --marker gh-env --copy-fallback \
  --timeout 5
```

This writes `.claude/hooks/gh-env.sh`, a symlink into `skills-vendor/`, and its `SessionStart` entry in `.claude/settings.json`. Commit both. `--check` reports both halves. `.skills/doctor.sh` prints this line for a hook that's on disk but unregistered ([`gh-env.install`](scripts/gh-env.install)).

**Replacing a local hook** that wrote the value (power-map, processor, status, archiver): delete it and its tests, then run the line above. A resumed session still holds the old hook's value lines. The new hook removes them at that session's next start and says how many, so prefer a fresh session.

## What the hook does

[`scripts/gh-env.sh`](scripts/gh-env.sh) appends this line to `CLAUDE_ENV_FILE`, once:

```bash
export GH_TOKEN="$(bash <primary>/skills/using-github-cli/scripts/env-value.sh GH_TOKEN <primary>/.env 2>/dev/null)"; [ -n "$GH_TOKEN" ] || unset GH_TOKEN
```

- **The value is read inside each call**, so a rotated token reaches the next call without a restart. It costs one small `bash` per call.
- **The paths are the primary checkout's**, `%q`-quoted. A session started in a linked worktree keeps the token after the worktree is removed. If only the worktree links the skill, as while adopting it on a branch, the line names the worktree's copy and the hook warns that it will stop working.
- **A read that fails** leaves `GH_TOKEN` unset, prints nothing, and the call runs. Examples: `.env` was moved, or the key was removed.
- **Appended only when the file doesn't hold that exact line.** The hook never rewrites the file to remove a duplicate: other SessionStart hooks write it in parallel. A moved checkout adds a second line; the later one wins.
- **The one edit in place:** a line that an older hook wrote, assigning `GH_TOKEN` a literal value, is blanked where it stands: each one is overwritten with `:` and spaces of the same length. Nothing is truncated and no byte moves, so a line another hook appends meanwhile is never lost. A line that reads the token (`$(…)`, `$VAR`, backticks) is kept.
- **It leaves a `GH_TOKEN` alone** if Claude Code was started with one.
- **It names what it can't do,** printing the per-call export where that applies:
  - no `GH_TOKEN` in `.env`;
  - an unreadable `.env`;
  - no `env-value.sh`;
  - `CLAUDE_ENV_FILE` unset ([anthropics/claude-code#15840](https://github.com/anthropics/claude-code/issues/15840)).
- **It warns when `gh` is missing or older than v2.78.0,** and when origin is HTTPS with no git credential helper (see below).

Other SessionStart hooks run beside this one, so they never see its export. A hook that needs the token reads `.env` itself. The refresh hook does that in `pr` mode.

## Conventions

**`GH_TOKEN` lives in the repo's `.env`**, git-ignored, and nowhere else. Read a value with `<env-value.sh>`, never by sourcing the file. It exits 0 when it printed a value, 1 for an absent or empty key, and 2 for an unreadable file. With no file argument, it reads `./.env`, or the primary's from a linked worktree. It drops a line's trailing CR, so a CRLF `.env` doesn't give `gh` a token that GitHub refuses.

**Cross-repo tokens go per call.** `GH_TOKEN_<REPO>` is never exported for the session:

```bash
GH_TOKEN="$(bash "<env-value.sh>" GH_TOKEN_NOTIFIER)" gh issue list --repo CannObserv/notifier
```

If you use `grep` instead, anchor it: `grep -E '^GH_TOKEN_NOTIFIER='`. Unanchored, `GH_TOKEN` matches every `GH_TOKEN_*` line.

**No stored `gh` login.** Don't run `gh auth login` on an agent host. If a host already has one in `~/.config/gh/hosts.yml`, tell its owner rather than relying on it. A stale second copy turns a missed export into `HTTP 401: Bad credentials`, which reads as a bad token rather than a missing one. On a host where one user runs several repos, a stored login also gives each repo the wrong PAT.

**Check a secret's presence without expanding it.** Use `${GH_TOKEN:+set}` or `[ -n "$GH_TOKEN" ]`. Never use `${GH_TOKEN:-…}`: when the variable is set, that expands to the value. It printed a PAT into a transcript while this hook was being verified in power-map.

## The gh floor: v2.78.0

Ubuntu's archive `gh` (2.45.x) asks for the removed Projects (classic) `projectCards` field. So `gh issue view`, `gh pr view` and `gh pr edit` exit 1, and `pr edit` writes nothing. The fix is [cli/cli#11514](https://github.com/cli/cli/pull/11514), released in v2.78.0. Upgrading a host is `patching-hosts`' job ([#313](https://github.com/gregoryfoster/skills/issues/313)). Install `gh` from GitHub's own apt repository, following cli/cli's [`docs/install_linux.md`](https://github.com/cli/cli/blob/trunk/docs/install_linux.md). Check the keyring with `gpg --show-keys` against the fingerprints that page lists. On 2026-12-11 they were `2C6106201985B60E6C7AC87323F3D4EA75716059` and `7F38BBB59D064DBCB3D84D725612B36462313325`.

**Below the floor, use REST:**

```bash
gh api repos/<owner>/<repo>/issues/<n>                         # issue view
gh api repos/<owner>/<repo>/issues/<n>/comments --paginate     # its comments
gh api -X PATCH repos/<owner>/<repo>/pulls/<n> -F body=@body.md   # pr edit --body-file
```

## HTTPS pushes

git doesn't read `GH_TOKEN`, so on a host with no credential helper a push to an HTTPS origin fails with `could not read Username for 'https://github.com'`. Under a PR-only `main`, every ship pushes a branch. Install the helper once per clone ([#754](https://github.com/gregoryfoster/skills/issues/754)):

```bash
bash "<install-git-credential.sh>"            # or --check, --uninstall
```

- **It's scoped to origin.** The entry goes in the clone's local `.git/config`, which linked worktrees share, keyed on `git remote get-url --push origin` with `useHttpPath`. It names the primary checkout's helper and `.env`, and warns when only a linked worktree's exist. Other repos, other hosts and public submodule fetches get nothing.
- **It reads `.env` on each push,** through `env-value.sh`, so a rotated token is used at once.
- **No other helper sees origin's token.** An empty `helper` entry before ours clears the host's helpers (osxkeychain, libsecret, `store`) for origin's URL alone, so none answers with a stale PAT or keeps a copy after a push. Other URLs keep them.
- **It removes only what it wrote,** which marker keys record. A look-alike entry is reported and left alone. An entry for a URL that is no longer origin's is stale; `--check` reports it, and the installer removes it.
- **An SSH origin needs nothing,** and the installer says so. It refuses an origin that isn't on github.com, or whose URL carries credentials, without printing them. It needs git 2.31 or later.
- **The token can push branches and tags.** Only a ruleset on `main` with no bypass stops it moving `main`.

The refresh hook in `pr` mode brings its own credential ([#576](https://github.com/gregoryfoster/skills/issues/576)); a repo-local helper answers before it.

## Not here

- **Rotating a token that leaked:** that's the repo's job.
- **`/proc` `hidepid`** hides a process only from other UIDs, never from its own user or root. Where one user runs the sessions and the services, it adds nothing this hook doesn't: that user can read `.env` anyway. Where several UIDs share a host, it's the provisioner's hardening, with two caveats: daemons that read other users' processes (polkit, logind) need `gid=`, and a patching-hosts `inflight` line that counts another user's processes, run as its non-root user, needs it absent or exempted.

**Self-budget:** held to a **6,000-token ratchet (estimate and exact)** by
`tests/structural/test_skill_self_budget.py`. Both readings must clear it, so
no choice of measurement can loosen it.
