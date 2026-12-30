# Conventions — project overrides and reference files

Detail behind the conventions whose binding rules are stated inline in
[AGENTS.md](../AGENTS.md). Read this when authoring a project-level override,
when adding a `references/*.md` file that gates content on a parameter, when
repointing a `.skills/` resolution knob, or when writing a skill
script that calls TypeSafe.

## Project overrides

The resolution model — local replaces global, completely, with no inheritance —
is in AGENTS.md. What follows is what an override author needs.

### Signal that a project override is needed

A project-level override is appropriate when the global skill would require project-specific knowledge to function correctly, such as:
- Commit message format conventions
- Deployment commands (`systemctl restart`, `fly deploy`, etc.)
- Test runner invocation (`uv run pytest`, `go test ./...`, etc.)
- Project-specific CI/CD steps
- Custom severity criteria for that codebase

### Required override frontmatter

Every project-level override **must** declare two fields in its `metadata` block:

- `overrides: <vendor>/<upstream-skill-name>` — the upstream skill being replaced, qualified by the vendor it comes from
- `override-reason: <one-line rationale>` — why a full replacement was needed

And **should** declare a third, `synced-from: "<repo> <version-or-tag> (<commit>)"` — the vendor commit last synced from:

```yaml
metadata:
  author: gregoryfoster
  version: "1.0"
  overrides: gregoryfoster-skills/reviewing-code
  override-reason: Adds project-specific commit convention and systemctl restart step
  synced-from: "gregoryfoster-skills 1.0 (178ec64)"
```

`version:` records the vendor version last synced from, so the two look redundant and are not: `version:` only moves when the vendor bumps it, and a vendor that edits a `SKILL.md` without bumping leaves the stamps matching over changed text. Every versioned skill in this repo but one had changed since its last bump when [#286](https://github.com/gregoryfoster/skills/issues/286) measured it, so `synced-from:` is the comparand that actually tracks content — the doctor diffs that commit against the submodule's `HEAD`, scoped to the override's own real files, and reads the history to say which side moved: a commit *ahead* of `HEAD` is the pointer lagging, not the override ([#290](https://github.com/gregoryfoster/skills/issues/290)). Bump both on every re-sync. Omitting it warns nothing (for a versioned vendor the stamps still compare); it only gives up the detection.

The `<vendor>` token matches the submodule directory name under `skills-vendor/` (e.g. `gregoryfoster-skills`, `obra-superpowers`). This is the same `<owner>-<repo>` convention documented in [`managing-skills`](../skills/managing-skills/). When the same upstream skill name exists in two vendored sources (e.g. both `gregoryfoster-skills/writing-plans` and `obra-superpowers/writing-plans`), the vendor prefix is the only thing that disambiguates which parent the override is replacing — a reader (or audit tool) should never have to consult git history to figure that out.

If the same upstream repo is vendored from two forks, the submodule directory name still disambiguates (e.g. `gregoryfoster-skills` vs `someone-else-skills`); the vendor token is whatever the project actually checked out, not the canonical upstream.

These keys make it possible to audit divergence across downstream repos (e.g. "which overrides have drifted from upstream") without inspecting every SKILL.md by hand. Upstream skills in this repo do not carry these keys — they aren't overrides.

### Fragments an override may not silently drop

`version:` in an override records **the vendor version last synced from**, and comparing it to the vendor's catches an override that has fallen *behind* ([#238](https://github.com/gregoryfoster/skills/issues/238)). It cannot catch divergence at the *same* version — an override synced honestly from v1.1 whose text replaced upstream v1.1 with something worse — and [#63](https://github.com/gregoryfoster/skills/issues/63) was reintroduced a second time through exactly that opening ([#260](https://github.com/gregoryfoster/skills/issues/260)): a `shipping-work-php` override at a matching `1.1` had swapped `bash "<SKILL_SCRIPTS>/pre-ship.sh"` for `bash scripts/pre-ship.sh`, with a note explaining that the scripts `cd "$(git rev-parse --show-toplevel)"` so the path was safe. True, and beside the point — that resolves the root the scripts *operate on*, not the path `bash` uses to *open the file*.

An override exists to differ, so no diff-and-warn can work here. Instead an upstream skill fences the small set that is **not** optional:

Shown four-backticked so the inner fence survives; a zero-width space would
have hidden an invisible character in text people copy.

````markdown
<!-- skill:required id=skill-scripts -->
```bash
N=<skill-name> S=<script>.sh SD=
for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
  [ -f "$d/$S" ] && { SD="$d"; break; }
done
```
````

The marker arms **the fenced block that follows it**, and only a fenced block — prose gets legitimately reworded, so a fragment check over prose would flag every honest edit. `.skills/doctor.sh` reads each override's `overrides:` target, extracts the vendor's armed blocks, and warns when the override does not carry one, compared insensitive to whitespace. It runs whatever the version stamps say, because a matching stamp is the state being reported.

`id=<slug>` **names** the fragment so a consumer can declare it inapplicable (below). Every marker in this repo carries one, and [tests/structural/test_override_required_fragments.py](../tests/structural/test_override_required_fragments.py) holds that: an un-idded fragment cannot be declared, so a vendor that arms one leaves its consumers no move but to paste it back or to fork away from it. Ids are unique within a file — a declaration that resolved to two fragments would excuse the wrong one — and stable across releases, because renaming one silently voids every declaration naming it.

Write the marker exactly: a near miss (`id=` with nothing after it, `id=two words`, a stray attribute) arms **nothing**, which turns the strongest claim a vendor makes about its own file into a comment. The doctor reports one against the vendor file it found it in, since a consumer cannot repair a claim it does not own. Either fence character may be armed, and the block ends on a run of that same character at least as long as the opening one, alone on its line — so a ````-fenced block may quote ``` without ending there. A file that *ends* inside an unclosed fence is reported: everything below that fence is code, so every marker under it is inert.

Three rules for an override author:

- **Carry every armed block verbatim.** Re-indent it if you must; do not rewrite it.
- **Never write a bare `bash scripts/X.sh`.** The doctor reports that shape in an override regardless of any fence, because it needs no vendor cooperation and it is what the two occurrences of #63 had in common. Use the per-script placeholder the resolution block prints, `bash "<X.sh>"`. A path that *exists at the project root* is exempt — that is the project's own `scripts/`, not the skill's ([#266](https://github.com/gregoryfoster/skills/issues/266)).
- **Declare a fragment that genuinely cannot apply; do not paste it back dead** ([#265](https://github.com/gregoryfoster/skills/issues/265)). An override that ships none of the scripts a block resolves cannot satisfy it by carrying it — the fence would be a runnable-looking instruction that fails, which is the #63 shape arriving through the remedy. Say so in the frontmatter instead:

  ```yaml
  metadata:
    overrides: <owner>-<repo>/using-git-worktrees
    omits-required: "skill-scripts: this project ships none of the vendor's
      worktree scripts, so the per-script resolution block resolves nothing here"
  ```

  The grammar is `"<id>[, <id>…]: <why>"`, ids **first** because the doctor reads one line and a reason worth writing gets folded across two. A declaration excuses the fragment it names and nothing else, so a fragment armed in a later release still reports against a file that already carries one — the property that keeps this from becoming a blanket mute. A declaration that matches no armed fragment (a renamed id, a fragment the override has since re-synced) is itself reported: a mute with nothing under it reads to the next reader as a decision taken.

All three findings are advisory in every mode, like the drift check beside them: re-syncing an override is debt paid down on a schedule, and a probe that failed on it would push consumers toward deleting overrides rather than repairing them. The most durable fix is to need less override — per-file symlinks for everything not genuinely local, leaving `SKILL.md` as the one file no symlink can reach.

#### Legacy unqualified form

The earlier convention allowed bare `overrides: <skill-name>` without a vendor prefix. That form is **tolerated for existing downstream files** but should be migrated to the qualified form during the next routine touch (e.g., as part of a downstream sweep). New overrides must use the qualified form. Bare entries are ambiguous as soon as a second vendor ships a skill of the same name, so the tolerance window closes once the audited downstreams have been updated.

### Project-name suffix on the H1

When an override is active, suffix the `SKILL.md` body's top-level heading with the project name so users can tell at a glance which version is loaded:

```markdown
# Code & Documentation Review — Address Validator
```

The suffix is recommended (not required) and applies to the H1 only — not the skill `name` field (which must continue to match the directory name).

## Reference files

Skills may carry supplementary `references/*.md` files for content that exceeds the SKILL.md body cap (SKILL.md is recommended to stay under 500 lines). References files are loaded on demand by the agent, not on skill activation.

- **No frontmatter.** Plain markdown, no YAML preamble.
- **Linked from the sibling SKILL.md.** Every `references/<name>.md` must appear as a `[label](references/<name>.md)` link in its sibling SKILL.md body. Orphans are blocked by [tests/structural/test_references.py](../tests/structural/test_references.py).
- **Flat at the top level; nested only where a doc links what it nests.** `TestReferences` enforces reachability rather than shape: a top-level reference must be linked *directly* from `SKILL.md`, and anything deeper need only be reachable through a chain of reference links ([#152](https://github.com/gregoryfoster/skills/issues/152)). Every other check over `references/` is recursive for the same reason. Two layouts use that, and they are the only two the rule can express — both put a link on every nested file:
  - an **index** whose entries are many small files, as `orchestrating-issue-backlog`'s process log does;
  - a doc that **annexes one oversized section**, as `curating-context` does for its cadence workflow and its token-measurement chapter — the parent keeps the design and links the annex, which is how a section leaves a full document without costing `SKILL.md` a link it has no tokens for.

  Do not nest for tidiness. The rule is not "subdirectories are allowed"; it is "something reachable must link the file", and a subdirectory nobody links still fails.
- **No length cap.** The whole point of a references file is escaping the SKILL.md body recommendation — don't reimpose one.
- **Naming:** `lowercase-kebab.md`, matching the broader skill naming convention.
- **Conditional blocks are delimited.** A reference that gates content on a branch-point parameter opens the block with `> Include when <COND>:` and closes it with `> end include` — always both. Conditions may be `AND`-joined. The renderer drops the whole block when the condition is false, so an unterminated open has no boundary and silently takes following prose with it. `TestConditionalBlockMarkers` in [tests/structural/test_references.py](../tests/structural/test_references.py) fails the suite on an unterminated open or a stray close ([#82](https://github.com/gregoryfoster/skills/issues/82)).

The same conventions apply to `assets/` (templates, schemas, copy-into-place artifacts), with the obvious adjustment that `assets/` files are typically not markdown.

## Worktree root convention

Skills and project-local scripts that operate on `git worktree`s resolve the worktree root via a three-step lookup (see [`using-git-worktrees`](../skills/using-git-worktrees/)):

1. `WORKTREE_ROOT` env var (highest priority — one-off overrides)
2. `.skills/worktree_root` file, read from the primary checkout (single-line path, a relative one resolved against that checkout; the project's persistent default). `worktree-create.sh` refuses a root inside the repo that git does not ignore ([#567](https://github.com/gregoryfoster/skills/issues/567))
3. `<repo-root>/.worktrees/` (fallback)

The helper `bash skills/using-git-worktrees/scripts/resolve-worktree-root.sh` prints the resolved root. Project-local wrapper scripts (e.g., `dev.sh worktree create`) should invoke the upstream `worktree-*.sh` scripts rather than reimplement them, and may pre-populate env files, allocate ports, or run extra bootstrap — but must not bypass the Iron Law gates.

## Plans directory convention

Skills that read or write plan documents resolve the plans directory via the same three-step lookup pattern (see [`writing-plans`](../skills/writing-plans/)):

1. `PLANS_DIR` env var (highest priority — one-off overrides)
2. `.skills/plans_dir` file, read from the primary checkout (single-line path, a relative one resolved against that checkout; the project's persistent default)
3. `<repo-root>/docs/plans/` (fallback)

The helper `bash skills/writing-plans/scripts/resolve-plans-dir.sh` prints the resolved directory. Downstream projects that previously carried a `writing-plans` override solely to repoint the storage path can drop the override and configure `.skills/plans_dir` instead — the upstream skill's resolution order makes the path a knob rather than a fork.

## Submodule pin convention

The auto-refresh hook — and the doctor, when an override is ahead of a pinned pointer — resolves per-submodule pins via the same three-step lookup (see [`managing-skills`](../skills/managing-skills/)):

1. `SKILLS_PIN_FILE` env var (highest priority — one-off overrides)
2. `.skills/skills-pin` file under the repo root (one `<submodule-path> <commit-ish>` per line; `#` comments ignored)
3. no pins — every `skills-vendor/` submodule refreshes (prior behaviour)

A pinned submodule is excluded from both the update and the auto-commit, and each honoured pin is logged by name. Use it to hold one vendored repo at a known-good commit — an experiment control arm, say — while the rest keep refreshing; before this the only remedy was deleting the hook's `SessionStart` entry, which also stopped the sibling refreshes and the `.skills/doctor.sh` self-heal ([#100](https://github.com/gregoryfoster/skills/issues/100)).

## TypeSafe client convention

A skill script that asks TypeSafe for a judgment uses the standard-library client
[`scripts/_typesafe.py`](../scripts/_typesafe.py) ([#448](https://github.com/gregoryfoster/skills/issues/448)). Its `--help` is the contract. Four rules bind a consumer:

- **Copy, don't import across skills.** The skill carries its own copy in its
  `scripts/`. [tests/structural/test_typesafe_copies.py](../tests/structural/test_typesafe_copies.py)
  holds every copy byte-equal to the root one, and fails a script that imports
  the client with no copy beside it. Edit the root copy, then re-copy.
- **Off until the repo opts in.** The opt-in resolves through the same three-step
  lookup as the knobs above: `TYPESAFE_OPT_IN`, then `.skills/typesafe` (`on` or
  `off`), then off. Judged text leaves the machine, so the default is the safe
  one, and a malformed value reads as off.
- **A skip is not a result, and not an exit code.** `connect()` raises `Skipped`.
  Print its one `.line` to stderr, and leave the host script's exit code alone,
  because exit 3 already means a finding or a loss in several scripts. A new
  standalone script documents its own skip code.
- **A failure is advisory too.** Inside an existing script, print a
  `TypeSafeError` and leave the exit code alone, as for a skip: no TypeSafe step
  changes a verdict (epic #451). Only a new standalone script maps it to exit 2.

Measure a judgment before anything gates on it.
[`scripts/typesafe-eval.py`](../scripts/typesafe-eval.py) ([#449](https://github.com/gregoryfoster/skills/issues/449))
takes a labelled JSONL set and reports agreement and calibration. It is repo
tooling, so it imports the root client and is never copied. Its `--help` is the
schema.

## Variant selection surface

A variant is created by copying its baseline, so it inherits that baseline's
`description:` — and the runtime selects on `name` + `description` alone. Three
rules follow, each checked by `tests/structural/test_variant_families.py` over
every declared variant. None is declared today: `shipping-work` (#537) and
`reviewing-code` (#536) each fold their stack variants into one skill that
detects the stack.

**State the fallback on the baseline, and only there.** A baseline with variants
says it is the fallback of last resort for whatever has no dedicated variant
(#240 — on a Go project, Haiku-tier models otherwise picked *no* skill at all,
8/8 in #97's probe). A variant repeating that claim tells the runtime to pick it
for stacks it does not handle. A skill with no variants makes no such claim: it
says that it detects the stack, which `test_folded_skill_descriptions.py` holds.

**Add a stack-distinguishing parenthetical.** Name what this variant actually
covers, in terms traceable to its own body: `Click decorator order, custom
ParamTypes` versus `async route handlers, Alembic migration safety`. Before
#241 the Click and FastAPI pairs carried byte-identical toolchain parentheticals
(`uv + ruff + pytest + Pydantic v2`), leaving a single differentiating token at
0.94 pairwise similarity — the thinnest margin in the library. Do not describe
capabilities the skill does not have; an unhonoured coverage claim on the
selection surface is the same defect as a missing one, pointed the other way.

**Leave `metadata.triggers` byte-identical to the baseline's.** The check is
exact equality, so editing a baseline's triggers turns every variant in its
family red at once. This equality is also what licenses trigger xfails to be inherited
family-wide (#243).

### Declaring the family

`tests/utils/skill_families.py`'s `VARIANT_FAMILIES` is the single authority on
which skills are variants of which baseline; both the drift assertions and the
trigger-xfail keying read it. Add `(baseline, variant, stack_keyword)` there.

Membership is **declared, not inferred from the name**, so a future
`reviewing-code-orders` — a different skill that merely reads like a variant —
cannot silently inherit the family's xfails and turn a real routing regression
into a quiet pass. Because an authoritative list is also a list you can forget
to update, the name inference survives as a *detector*:
`undeclared_variant_candidates()` flags anything shaped like `<baseline>-<suffix>`
that is undeclared, and `test_naming.py` fails on it by name. It watches the
folded skills too (`FOLDED_SKILLS`), which have no declared variant to be
derived from. If a lookalike is
genuinely not a variant, record it in `NOT_VARIANTS` with the reason.

## Claims about another repository

A sentence about what a cohort repo **keeps, runs or is** right now describes a
tree this repo cannot see, and nothing here re-checks it. One such claim called
`CannObserv/power-map`'s `scripts/pre-ship.sh` a fork on 2026-09-21. The file
was deleted the next day, and #320 cited the claim two days later as evidence
([#322](https://github.com/gregoryfoster/skills/issues/322)). The date read as
a credential when it was really an expiry. So write the claim in one of two
forms:

- **The shape, without names.** Use this when the argument only needs the
  pattern to exist: "a consumer may keep a one-file `scripts/` holding a
  wrapper". This is the default, and it cannot rot.
- **An observation.** Use this when the names carry the argument. Write it in
  the past tense, with the date and the command that re-derives it, so the
  reader can re-check it and does not take it on trust:
  "observed 2026-09-24, not re-verified: two of thirteen kept one
  (`gh api repos/CannObserv/<r>/contents/scripts/pre-ship.sh`)".

**Never write another repo's state in the present tense** ("every cohort repo
runs…", "ten of the twelve are in today"). **An event needs neither form**: what
a run measured, or what a commit did on a date, stays true. **Do not gate this**:
a test that calls the GitHub API for thirteen repos adds a network dependency to
a suite that has none, and it would fail for reasons unrelated to this repo.
