---
title: using-github-cli — a GH_TOKEN SessionStart hook that never writes the value (#334, #748)
date: 2026-12-11
status: draft
---

# using-github-cli: the GH_TOKEN hook in its safe form

## Problem

Four cohort repos (power-map, processor, status, and archiver until
2026-12-08) run a local SessionStart hook that appends
`export GH_TOKEN=<%q value>` to `CLAUDE_ENV_FILE`. Claude Code inlines that
file into every Bash call's `bash -c` command line, which any local user can
read from `/proc/<pid>/cmdline` or `ps` (#748). No skill here writes
`CLAUDE_ENV_FILE`, so nothing shared reaches those repos. #334 designed that
shared hook, but in the value-writing form. The env file also survives resume
and compaction, so a session started under the old hook keeps leaking after
an upgrade (archiver had 70 such files, 113 value lines).

## Approach

Ship a new skill, `skills/using-github-cli/`, with three scripts:

- **`env-value.sh <KEY> [file]`** prints one value from a `.env` file. It
  reads the file as data and uses the grammar of doctor's `env_value` and the
  refresh hook's `_env_value`: leading `export ` stripped, one layer of
  matching quotes stripped, last assignment wins. Exit codes: 0 printed,
  1 key absent or empty, 2 file unreadable or bad usage.
- **`gh-env.sh`**, the hook. It appends one line, and only when the file
  doesn't already hold that exact line:

  `export GH_TOKEN="$(bash <primary>/skills/using-github-cli/scripts/env-value.sh GH_TOKEN <primary>/.env 2>/dev/null)"; [ -n "$GH_TOKEN" ] || unset GH_TOKEN`

  The paths are `%q`-quoted, and both belong to the primary checkout
  (`resolve_primary`, a tenth held-identical copy). So a removed worktree
  doesn't break the line. A failed read leaves `GH_TOKEN` unset, prints
  nothing and doesn't fail the call. The hook leaves a `GH_TOKEN` that is
  already set alone. When `.env` has no key, or `CLAUDE_ENV_FILE` is unset,
  the hook says so and prints the manual per-call export. It warns when `gh`
  is missing or older than v2.78.0 (`sort -V`). It never prints the token and
  always exits 0. This is archiver's measured shape (archiver#624), with the
  `.env` named explicitly.
- **`gh-env.install`**:
  `--hook gh-env.sh --skill using-github-cli --marker gh-env --copy-fallback --timeout 5`

`SKILL.md` carries #334's conventions as written: per-call `GH_TOKEN_X` read
with an anchored grep, no stored login, the floor and GitHub's apt repository,
the REST fallback, and `${VAR:+set}`, never `${VAR:-…}`.

## Tradeoffs / alternatives

- **gh's stored login** (`gh auth login --with-token`, `hosts.yml`) — rejected.
  It's the second copy of the PAT that #334 blames for stale 401s, and it's
  per user, so it collides where one user runs several repos with different
  PATs.
- **`load-env.sh` plus a `.skills/system-env-file` knob** (#334) — rejected.
  The hook needs one key, and nothing else calls a loader. #517 already moved
  `init-project-fastapi` off `set -a`. No knob ships, so `docs/KNOBS.md`
  doesn't change.
- **De-duplicating by rewriting the env file** — rejected in general.
  cannobserv's and cli's `cloudsdk-config-env.sh` write the same file in
  parallel. See D7 for the one narrow exception, for migration.
- **A git credential helper in this set** — deferred to a follow-up issue.
  #576 covers `pr` mode. A `direct`-mode HTTPS host can't be measured from
  here, and the helper is a second path for the secret.

## Decisions (recommendations; brief D1–D6 accepted as written, D7 new)

- **D1–D6:** as recommended in the brief, with the shapes above.
  - D1: the cost per Bash call gets measured on macOS and Linux during the
    build. Archiver measured about 20–30 ms.
  - D2: a moved checkout appends a second line. The dead line unsets, the new
    line sets, and it costs one extra subprocess until a fresh session.
- **D7 (new, from archiver's 2026-12-08 comment): migrating the old value
  lines.** Appending alone never removes the value lines that a resumed
  session already holds.
  - **Recommended:** a guarded one-time removal. It runs only when the file
    holds a `GH_TOKEN` line whose value is literal, not this hook's `"$(`
    reference. It removes only those lines, keeps the inode and the other
    lines' order, re-reads the file just before writing, and gives up with a
    warning if the file changed.
  - **Why it's safe:** only the four repos that ran the old hook can hold such
    lines, and in them `gh-env.sh` is the only repo-side writer of
    `CLAUDE_ENV_FILE` [measured 2026-12-11: code search, CannObserv org]. In
    cannobserv and cli, the trigger never fires.
  - **Pass the line through `ENVIRON`, never `awk -v`** (archiver's trap).
  - **Alternative:** accept a fresh start, and warn when a value line is seen.
- **Optional edits:**
  - `orchestrating-issue-backlog` is **out**: the #289 note lives only in
    append-only process logs.
  - `verify-facts.sh` is **out**: it's curating-context, the lane of the
    unrun #745 set. A follow-up gets filed.
  - The `init-project-fastapi` pointer is **in** (chain C). It's one line in
    `agents-md-template.md` §env, plus "install the gh-env hook" in bootstrap.

## Steps

1. **Chain A, red first.** Write `tests/structural/test_gh_env_hook.py` and
   `test_env_value.py`, and confirm they fail against a hook that writes the
   value (the cohort's shape). The tests cover:
   - no fake-token sentinel in the env file;
   - one line after two runs and after a resume;
   - value lines removed (D7) while other hooks' lines are kept, in order,
     same inode;
   - `%q` paths with spaces and metacharacters;
   - `2.9.0 < 2.78.0`;
   - an unset `CLAUDE_ENV_FILE`, a missing key, an unreadable `.env`;
   - a worktree that resolves to the primary;
   - a parity case: `env-value.sh` agrees with doctor's `env_value` on the
     same inputs;
   - a harness-shaped case: `bash -c '<file text> && eval "<cmd>"'` sets
     `GH_TOKEN`, and the shell's command line holds no token.
2. **Chain A, green.** Add `env-value.sh`, `gh-env.sh` and `gh-env.install`,
   with shellcheck clean.
3. **Chain B.** Add:
   - `SKILL.md`, under the 6,000-token ratchet, exact;
   - the README table row;
   - entries in `test_scripts.py` and `test_per_script_resolution.py`;
   - rows in `.skills/context-token-counts`.

   Also check that `install-hook.sh --check` recognises the entry and that
   `doctor.sh` prints the manifest's repair line for an unregistered hook.
4. **Chain C.** The `init-project-fastapi` pointer.
5. **The CR** (4064–4113) on the merged tree, then the forced gate against
   the base's figures, with `uv` on PATH.
6. **Linux run** in `ubuntu:24.04`, `--init`, non-root, mawk, pytest 9.0.3,
   `GNUBIN_REQUIRED=1`, with a clone whose `origin` is the GitHub URL. One run
   reads `/proc/<pid>/cmdline` as `nobody`. Measure the per-call cost on both
   OSes.
7. **One real session** in a scratch repo, with the hook installed through
   `install-hook.sh` and a throwaway fake token. Check that `GH_TOKEN` is set,
   that the env file holds one line after a resume, and that `ps` shows no
   value.
8. **Wrap-up on #334.**
   - Adoption-issue drafts for power-map, processor, status and archiver:
     each swaps its local hook and tests for a symlink plus `install-hook.sh`.
   - The post-merge steps.
   - The follow-ups: the credential helper, `verify-facts.sh`.
   - Then pause for the operator's go before pushing.

## Open questions / risks

- **D7:** a guarded removal, or a fresh start? This is the operator's call;
  the recommendation is the guarded removal.
- **Not measured** (#748): whether OTel exports the wrapped `bash -c` string.
  After this set, that string holds only paths either way.
- **Rotating the exposed tokens** and `hidepid` are the repos' and the
  provisioner's work, not this set's.

## Revisions during the build

- **No tenth `resolve_primary` copy.** The block is held byte-identical, and
  its header says "one body in nine readers". A tenth copy would rewrite all
  nine, in four skills, one of them curating-context (#745's lane). The hook
  needs only the primary's directory. It takes that from the parent of
  `git rev-parse --git-common-dir`, as pre-ship.sh's `ENV_FILE` recipe
  does, and falls back to the project dir's own `.env` and skill link.
- **The reader is found where the project links the skill**
  (`skills/`, `.claude/skills/`), the primary's first. Failing that, it's
  found beside the hook's own symlink target. When none is found, the hook
  says so and writes nothing.
