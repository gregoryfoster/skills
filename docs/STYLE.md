# Style — scripts and SKILL.md bodies

Conventions with a reference implementation. The short rules that apply to every
script live inline in [AGENTS.md](../AGENTS.md) under `## Scripts`; this file
carries the conventions that need a full template and a rationale.

Token budgets are next door: the SKILL.md ratchet, the two readings that bind
it and how to anchor a file are in [BUDGETS.md](BUDGETS.md), which split out of
this file when it reached its own per-doc budget.

## Invoking a skill's own scripts (per-script resolution)

**Never write `bash scripts/X.sh` in a SKILL.md.** The agent's cwd is the *project* root, but `scripts/` ships inside the skill directory, so a bare relative path names a file that doesn't exist, failing with "No such file or directory" in every project without its own `scripts/` copy ([#63](https://github.com/gregoryfoster/skills/issues/63)). [tests/structural/test_content_invariants.py](../tests/structural/test_content_invariants.py) (`TestNoBareScriptPaths`) fails the suite if the form reappears.

Instead, resolve and substitute — **per script, never per directory.** Each skill's SKILL.md carries one resolution block — for `shipping-*` it is folded into the Step 1 doctor preflight; `using-git-worktrees`, `using-mayfly-chat`, `writing-plans`, `curating-context` and `auditing-ci-cost` get a standalone "Script path resolution" section. It resolves **every script the skill's steps and references run** and prints one `<name.sh>=<path>` line each:

```bash
N=<skill-name>
# shipping-* only.
{ [ ! -x .skills/doctor.sh ] || bash .skills/doctor.sh; } || exit 1

for S in <script>.sh … <step-script>.sh; do SD=
  for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
    [ -f "$d/$S" ] && { SD="$d"; break; }
  done
  [ -n "$SD" ] || echo "$S not found in scripts/, .claude/skills/$N/scripts/, or ~/.claude/skills/$N/scripts/" >&2
  echo "<$S>=${SD:?}/$S"
done

# shipping-* only: runs the last script resolved, so pre-ship.sh ends the list.
bash "${SD:?}/$S"
```

Later steps are written `bash "<doc-check.sh>"` and substitute the path printed for that script. `reviewing-*` run one script from one block and feed no later step, so theirs is the degenerate case: header `N=<skill-name> S=gather-context.sh SD=`, the doctor, the inner loop and the not-found line, then `bash "${SD:?}/$S"`, publishing nothing.

Notes on the shape:

- **Resolve per script, never reuse a directory** ([#301](https://github.com/gregoryfoster/skills/issues/301)). The publishing block used to probe one anchor (`pre-ship.sh`), print its directory as `SKILL_SCRIPTS=`, and run every later step's *different* script from it. The wrapper override below breaks that: CannObserv/watcher and usa-wa keep a `pre-ship.sh` wrapper in `scripts/` (power-map a fork) and none of the skill's other five scripts, so Steps 1.5, 2, 4, 5 and 6 all exited 127 — a code no step anticipated, in the two steps whose purpose is to refuse a silent pass. Requiring `scripts/` to be complete instead would have taken `pre-ship.sh` off the wrapper and failed the gate on missing secrets.
- **Every script up front.** One found nowhere stops the block at Step 1, by name, where the Iron Law can still act — not as a 127 five steps later.
- **Clear `SD` on every pass** (`do SD=`; on the header line in the single form). Otherwise a script found nowhere inherits the previous one's directory and exits 0, and a value inherited from the environment defeats `${SD:?}`.
- **Probe for the script file, not the directory.** `[ -d "$d" ]` would falsely match any project that has an unrelated root `scripts/` — this repo does.
- **Name the script on its own line, then guard each path with a bare `${SD:?}`.** zsh (the Bash tool's shell where it is the login shell, as on macOS) prints `${SD:?word}`'s *word* unexpanded — a literal `$S`.
- **A project-local `scripts/<name>` wins, for that script alone.** Preserves consumers that worked around #63 with their own copies, and the wrapper override. A project script that merely shares a name wins too, and its printed `scripts/…` line is how that shows; no cohort repo had one when #301 was measured.
- **`$HOME/.claude/skills/…` last** covers user-level and plugin installs.
- **Resolution must run *after* `.skills/doctor.sh`,** so a freshly healed vendor symlink chain is visible to the probe.
- **`<name.sh>` is a placeholder, not a shell variable** — same convention as `init-project-fastapi` Phase 0's `<SKILL_DIR>`. Each Bash tool call is a fresh shell. There is deliberately no directory placeholder: a directory is what leaked from one script's resolution to another's.

`TestScriptResolutionBlock` in [tests/structural/test_content_invariants.py](../tests/structural/test_content_invariants.py) pins the lines both shapes share. [tests/structural/test_per_script_resolution.py](../tests/structural/test_per_script_resolution.py) owns the list — every placeholder published, every published script shipped and used, no directory placeholder left — and runs each block against watcher's layout, a single project copy, and a missing script, in bash and zsh.

## Gate-script discipline

A script whose output drives a ship/skip decision must never silently swallow a tool's stderr. The rule, its reference patterns and the scripts it binds: [GATE.md](GATE.md#gate-script-discipline).

## Project-local overrides: wrap, don't fork

A gate script that invites project-local customization must name the mechanism, or every consumer invents its own. The supported mechanism is a **wrapper**, never a fork: the resolution block above probes `scripts/` first for each script, so a project-local `scripts/<gate>.sh` wins for the gate alone, does its extra work, and `exec`s the vendored script through the `skills/…` symlink. A fork copies the whole gate to add a few lines and then drifts silently on every submodule update — the consumer keeps running a pre-fix script with no signal that it does.

Every `shipping-work*/scripts/pre-ship.sh` carries this as a commented `# --- Project-local env loading (optional override point) ---` block, the worked example being the env loading a conftest with a hard DSN requirement forces. Rules the recipe encodes, each a trap a lone consumer hits:

- **Delegate through the symlink** (`skills/<skill>/scripts/…`), never `skills-vendor/…`. The symlink is the stable interface; the vendor layout is submodule bookkeeping.
- **`exec`**, so the exit code the Iron Law gates on propagates unchanged — and, for `shipping-work`, so `$0` still points at the vendored copy and its sibling helpers (`detect-stack.sh`, `gate-stamp.sh`) resolve.
- **Forward `"$@"`**, so `--help` reaches the real script.
- **Guard the missing delegate and exit 2**, matching the gate's own tooling/infra code. An unpopulated submodule otherwise fails as bash's generic "No such file or directory".
- **Parse the env file line by line; never source it** (see [skills/curating-context/scripts/measure-context.sh](../skills/curating-context/scripts/measure-context.sh)), and never `export $(cat … | xargs)`. That one-liner shipped here until [#144](https://github.com/gregoryfoster/skills/issues/144) and had three defects, each found by executing it rather than reading it:
  - with both files absent the substitution was empty and `export` degenerated to a bare `export`, printing every exported variable — secrets included — into the gate transcript;
  - a `#` comment line reached `export` as `'#': not a valid identifier`, and the wrapper's own `set -e` killed it **before** `exec`, so the gate never ran and the operator got a bare shell error to adjudicate — precisely the environmental-vs-real judgement call the override point exists to remove;
  - `xargs` word-split `PW=two words` into a wrong value and exited 0, which is worse than the crash because it is silent.
- **Quote the export**: `export "$key=$val"` is what makes spaces, globs and quoted values survive, so the recipe needs no `set -f` dance and no shellcheck suppressions. **Skip a key that is not a plain identifier** rather than aborting — a malformed line in a secrets file must not decide whether the gate runs.
- **Follow worktrees, and key the stamp on the env.** A gitignored `.env` lives only in the primary checkout, so the recipe falls back to it through `--git-common-dir` and prints a `WARN` (paths, never a value) only when no env file, `/etc`'s included, is readable; the recipes export `PRE_SHIP_ENV_NAMES`, the names the files set, and the gate folds them into its stamp key, writing no stamp for an empty list. Before [#497](https://github.com/gregoryfoster/skills/issues/497) a linked worktree ran env-less, skipped every test needing the env, passed, and blessed the SHA for the corrected re-run; [tests/structural/test_pre_ship_env_worktree.py](../tests/structural/test_pre_ship_env_worktree.py) runs both.

`shipping-work`'s own `pre-ship.sh` was the documented exception until [#537](https://github.com/gregoryfoster/skills/issues/537): a stub that exited 1, with nothing to delegate to. It is now the one gate, detecting the repo's toolchains, and carries the same wrapper recipe. What survives of the stub is its refusal: a repo with no toolchain it can detect is told to write a repo-root `scripts/pre-ship.sh`, which there *is* the gate rather than a wrapper. The refusal names it and a test asserts that positively by running the gate in a bare repo, the old guard having matched nothing in any variant ([#320](https://github.com/gregoryfoster/skills/issues/320)). [tests/structural/test_pre_ship_env_override.py](../tests/structural/test_pre_ship_env_override.py) holds the block across all four variants, so a fifth cannot ship without one.

## A repo-creating git command must scrub `GIT_*`

**An inherited `GIT_DIR` or `GIT_INDEX_FILE` outranks `git -C <path>` and the cwd:** git takes the repository and config from one, the index from the other.

**A commit hook exports them:** `GIT_INDEX_FILE` always, absolute except for a plain `commit` from a main checkout, and an absolute `GIT_DIR` from a linked worktree only (git 2.43, 2.54). So a throwaway-repo fixture under a hook addresses the *real* repository. [#199](https://github.com/gregoryfoster/skills/issues/199)'s Batch A put `merge.ours.driver` into the real config, [#189](https://github.com/gregoryfoster/skills/issues/189)'s `core.bare = true` came the same way, and an adopter's fixture that scrubbed only `GIT_DIR` sent `git add` into the commit's own index: `Error building trees`, and `git read-tree HEAD` recovers ([#725](https://github.com/gregoryfoster/skills/issues/725)).

The rule, for any script or test that creates or configures a repository: drop every variable git calls repo-local.

```sh
( # Split on purpose: one name per word.
  # shellcheck disable=SC2046
  unset $(git rev-parse --local-env-vars)
  git -C "$tmpdir" init -q && git -C "$tmpdir" config user.email a@b )
```

In Python, strip `GIT_*` from the environment you pass to `subprocess`; `cwd=` is not enough. [tests/structural/test_doctor_uninit_submodules.py](../tests/structural/test_doctor_uninit_submodules.py)'s `_clean_env` is the reference, with the one variable it puts back (`protocol.file.allow`, for local-path submodules since CVE-2022-39253). `test_fixture_git_scrub.py` runs the template in a real hook, and its scan of tests/ trips on a by-name scrub.

**`-C` is not a fix:** four agents briefed to "always pass `-C`" still corrupted the repo. Files are addressed by path, config and the index by environment, so audit what a command *writes through*, not where it points.

**A fixture's identity goes in `git -c` or its own repo's config, never `git config --global`:** one such write left a month of a workstation's commits unattributed ([#759](https://github.com/gregoryfoster/skills/issues/759)). The suite's HOME mirror supplies a test identity.

Separately, `git config --local` from a **linked worktree** writes the main checkout's *shared* config: that is what `--local` means, and neither a scrub nor `extensions.worktreeConfig` (below) changes it. A script that sets repo-wide config detects a linked worktree (`.git` is a file) and refuses, naming the command to run in the main checkout; [skills/curating-context/scripts/install-cadence.sh](../skills/curating-context/scripts/install-cadence.sh)'s `ensure_driver` is the reference.

## A nested pytest uses `nested_pytest_env`

It keeps the outer gate's `PYTEST_*`, workers and temp root out of the child ([#554](https://github.com/gregoryfoster/skills/issues/554); [tests/utils/nested_pytest.py](../tests/utils/nested_pytest.py) says why). Strip `GIT_*` from its `base` first. `test_nested_pytest_env.py` checks files, not calls.

## `extensions.worktreeConfig` is refused here

[#189](https://github.com/gregoryfoster/skills/issues/189) proposed it "so a worktree's `--local` writes stay local". Measured on git 2.39.3 against a throwaway repo with a linked worktree, it does not do that, and no variant of it earns its cost. Every claim below is pinned by [tests/structural/test_worktree_config_extension.py](../tests/structural/test_worktree_config_extension.py), so a git release that changes one turns the decision red instead of leaving a stale rationale in prose.

- **It does not redirect `--local`.** The extension *adds* a `--worktree` scope; it does not move `--local`. A `git config --local` from a linked worktree lands in the shared `.git/config` with the extension on and off alike. Only an explicit `git config --worktree` writes per-worktree, and nothing in the observed corruption used it.
- **It does not stop the corruption that actually happened.** #189's `core.bare = true` arrives through an inherited `GIT_DIR`, not through `--local`. With the extension enabled, `GIT_DIR=<shared> git init --bare` still sets `core.bare = true` in the shared config and still makes `git status` in the main checkout exit 128 with empty stdout.
- **The one variant that changes the outcome makes detection worse.** Pinning `core.bare = false` into the main worktree's `.git/config.worktree` does restore the main checkout: `status` exits 0 and `rev-parse --is-inside-work-tree` prints `true` while the shared config still reads `bare = true`. That is not a repair, it is a **blindfold on Rule 6's canary** — and it shields only the main worktree, leaving every linked worktree at exit 128 with nothing visible on the orchestrator's host.
- **Two costs, no offsetting benefit.** A clone does not inherit the extension, so it cannot be a property of the repository anyone else gets; and this repo is at `core.repositoryformatversion = 0`, where `extensions.*` is out of contract. Git 2.39.3 honours it there anyway, which is worse than refusing it: the behaviour is version-dependent and unannounced.

The defences that do work are already in place — the `GIT_DIR` scrub above, and Rule 6 reading the exit code rather than stdout.

## A write through a temp file must be checked

- A write through a temp file must be checked — `set -e` exempts the first element
of an `&&` list — and a success message must sit inside the branch that succeeded
([#181](https://github.com/gregoryfoster/skills/issues/181)). Same family, second
spelling: `> "$F" || true` discards the failure of a write something later reads
back, so it shows up as state that never changed rather than as an error
([#193](https://github.com/gregoryfoster/skills/issues/193)). Both are gated by
`test_checked_temp_writes.py`; a deliberate one is allowed but must say so, with
`# unchecked-write-ok: <reason>` on the line or just above it

## Inline Python shared by copying must stay one definition

Every line of Python in `skills/curating-context/scripts/` lives inline in a `python3 - <<'PY'` heredoc — twelve blocks across eight scripts — so there is no module to import, and a helper two scripts both need is **copied** between them. The copies drift. `_erasable_prefixes` was copied under [#272](https://github.com/gregoryfoster/skills/issues/272) and had diverged textually before the day was out; `FENCE` existed three times in two spellings with two behaviours, `HEADING` three times in three. Three of those scripts gate one phase chain over the same file and each puts a count on the same telemetry row, and two of them disagreed about where a fenced block ends ([#275](https://github.com/gregoryfoster/skills/issues/275)).

Two pins, chosen by what can be exercised:

- **By behaviour**, where the rule has an end-to-end observable — `TestCurationRuleIsOneRule` feeds one mixed ledger through `is_curation_row` in two scripts and `classify_run` in a third and requires one answer; `test_fence_close.py` and `test_seam_relocation_gate.py` do the same for a stray `~~~` inside a ``` block. This is the stronger pin and the one to add when a twin's behaviour can be driven from outside.
- **By syntax**, for everything — [tests/structural/test_heredoc_twins.py](../tests/structural/test_heredoc_twins.py) discovers every top-level function and `re.compile` constant defined in more than one heredoc and requires each set to be one definition. Compared as an AST with docstrings dropped, so a comment or a docstring written for its own file is not drift, and a renamed parameter or a respelled condition is.

A difference that is **deliberate** goes in that file's `DELIBERATE` table with its reason — the one entry today is `check-seams.sh`'s `HEADING`, which starts at `##` because a document title is not a section — and the table is itself checked: an entry whose twin no longer differs fails, so it cannot go stale the way an acknowledgement file would. The discovery has a vacuity guard naming the twins known to exist, because a parser that quietly matched nothing would pass every other assertion, which is the failure #272's own review met twice.

What this does **not** do is deduplicate anything. Extracting a shared `_context_py.py` beside `_context-lib.sh` is the thorough fix and a convention change for every script in the family; it is written up as option 3 on [#275](https://github.com/gregoryfoster/skills/issues/275) and stays open. Until then, a helper needed in a second script is copied verbatim, the copy names its twin in a comment, and the suite holds them together.
