---
title: Fold reviewing-code-* into one stack-detecting reviewing-code (#536)
date: 2026-12-16
status: accepted
---

# Fold `reviewing-code-*` into one stack-detecting `reviewing-code`

Issue [#536](https://github.com/gregoryfoster/skills/issues/536), #516 Rank C2.
Base `origin/main` at `d419224c`. The brief, with corrections, is on #536
([brief](https://github.com/gregoryfoster/skills/issues/536#issuecomment-7778753501),
[corrections](https://github.com/gregoryfoster/skills/issues/536#issuecomment-7782210710)).

## Problem

Four review skills share one procedure and drift apart. When to run tests
contradicts itself across them:
- fastapi says "do not run pytest" (`:77`) but makes passing tests a Phase 1
  condition (`:25`);
- click runs the full suite inside `gather-context.sh`;
- all four run "the test suite" before committing fixes.

Fixes land four times or in one copy only. #549's Scope-detection prose is
still stale in all four, and click's import check swallows its resolver's
exit 2 (`gather-context.sh:191`). #537 folded `shipping-work-*` for the same
reason. Every cohort repo already links `shipping-work`, but each review still
runs from a variant picked by name. processor and one other repo link both
the baseline and fastapi.

## Approach

`reviewing-code` becomes the one skill.
- Its `gather-context.sh` runs its own byte-equal copy of `detect-stack.sh`
  and prints a `=== Stack ===` section naming each reference to load. The
  decision stays in a script a test can run.
- It runs each check where its toolchain is:
  - **uv:** ruff, plus the import check through a byte-equal
    `detect-import-targets.sh` with its exit code captured;
  - **composer:** `composer validate` over php's tracked-dirs lister, and
    `php -l` on changed PHP files.
- Stack prose moves to `references/`, in two layers:
  - **by toolchain:** `stack-python.md`;
  - **by what the repo tracks:** `stack-service.md`, for systemd units;
  - **by framework:** `stack-fastapi.md`, `stack-click.md`, `stack-php.md`.
- Each clause keeps its words, and a parity harness matches every old-versus-new
  output difference to a decision below.
- Migration follows #537: release 1 ships the fold and three `retired-skills`
  lines, keeping the variants deprecated. Release 2 deletes them.

## Decisions (settled 2026-12-16: all six as recommended)

The operator took every recommendation on 2026-12-16. The steps assume them.

1. **Detection: copy `detect-stack.sh` byte-equal into `reviewing-code/scripts/`,
   held by a test** (recommended). The alternative is a cwd probe of
   `skills/shipping-work/scripts/detect-stack.sh` that stops loudly when it's
   missing. That would pass `test_skill_scripts_stay_in_their_skill.py`, but:
   - #537 refused the shape ("a skill may not reach into another's scripts");
   - it makes every review depend on a second skill being linked;
   - pre-commit's test map can't see the dependency.

   The copy costs 314 lines, and one equality test keeps it from drifting.
2. **Tests during a review: targeted runs only** (as briefed). This changes:
   - click's `gather-context.sh` pytest goes;
   - the Iron Law asks only that `gather-context.sh` ran (fastapi `:25`,
     click `:25`);
   - Phase 3's "re-run tests" and Phase 4's "run the test suite" become "run
     the tests the change reaches, `pytest <paths>` with no `-m`; the ship
     gate runs the rest".

   `detect-test-dirs.sh` loses its only consumer and retires with click. Its
   bare `uv run` (`:62`) dies with it.
3. **Stack prose lives in `reviewing-code/references/`, not shared with
   `shipping-work`'s stack files** (as briefed). Python clauses the two Python
   variants share go to `stack-python.md` once:
   - Pydantic v2 idioms;
   - the datetime convention and its rationalization row;
   - `uv.lock` committed;
   - the ruff gate and its severities.

   The framework files keep the rest, word for word.
4. **Migration: two releases, and release 2 waits for adoption.**
   - The both-linked repos need nothing new. The doctor's `retire_one` already
     removes `skills/<old>` when `skills/<new>` is the vendor's link, and does
     the same under `.claude/skills/`
     (`test_the_new_skill_already_linked_just_drops_the_old`).
   - Release 1 adds a fixture for the exact pair, `reviewing-code` beside
     `reviewing-code-python-fastapi`.
   - Release 2 starts when a read-only probe of all 17 repos finds no variant
     link, or names each hold the doctor reports.
5. **Triggers: the merged description ships in release 2**, in the deleting
   commit, with the `VARIANT_FAMILIES` drop and the xfail-keying examples. #537
   found that either half alone fails the suite. The draft is 672
   characters, under 1,024. The billed `test_trigger_routing` re-run waits for
   #578's go.
6. **New: clauses about something the repo tracks key on that thing, not on
   FastAPI** (recommended).
   - **`stack-service.md`** loads when git tracks a `*.service` or `*.timer`
     file. It carries Deploy artifacts and the journald half of Logging (#500).
     - Deploy artifacts checks "no unit runs the development checkout" only
       when `.skills/deploy_command` is set.
     - Without the knob, the checkout *is* the deployment, so the review checks
       that the units point at it.
     - This folds the Wave 7 and set D notes together.
   - **Migration safety** (Alembic) loads when git tracks an `alembic.ini`.
   - Keyed on FastAPI, these would vanish for processor: 3 units, no framework.
     Keyed on the files, index (9 units, baseline today) gains them. Both
     changes are recorded parity differences.

## Fixture repos (parity harness)

All are built in `tmp_path` with `gate_fakes` (fake uv, composer, php, npm).
Each runs the variant the cohort links for that shape (old) against the folded
script (new):

| Fixture | Shape | Old side |
|---|---|---|
| `fastapi` | fastapi dependency, `uv.lock`, `deploy/x.service`, `alembic.ini` | fastapi |
| `click` | click dependency, `uv.lock`, `tests/` | click |
| `php` | root `composer.json`, a tracked `themes/site/composer.json`, a changed `.php` | php |
| `uv-service` | `uv.lock`, no framework, `deploy/x.service` (processor's shape) | fastapi |
| `uv-workspace` | an unreadable member (`undetermined framework`) | fastapi |
| `npm-alongside` | fastapi plus `package.json` | fastapi |
| `none` | `go.mod` only | baseline |

Expected differences, each tied to its decision:
- click loses its pytest section (2);
- fastapi gains the import check (#537 row 7: every uv repo);
- every fixture gains `=== Stack ===`, and the baseline gains `=== Branch ===`;
- `uv-service` loses `stack-fastapi.md` and gains `stack-python.md` and
  `stack-service.md` (6);
- a failed `detect-stack.sh` exits 2.

Anything else fails the harness.

## Steps

**Release 1** (one PR, built red then green):

1. **Red: the parity harness and the new structural tests.**
   - `test_reviewing_code_parity.py` runs the fixtures above.
   - `test_reviewing_code_stack_references.py`: each variant clause appears
     exactly once across `SKILL.md` and `references/`, and each reference loads
     only for its key.
   - The byte-equality class gains the two copies.
   - `test_composer_reach_parity.py` points `REVIEW` at the folded script.
   - The both-linked doctor fixture.
2. **The folded `gather-context.sh` and the two copies.**
   - It starts from the baseline's.
   - It adds `=== Branch ===`, `=== Stack ===`, the uv block (with click's
     resolver exit captured) and php's composer and `php -l` block.
   - An argument is still exit 2, and so is a failed `detect-stack.sh`.
3. **`SKILL.md`.**
   - A "Stack" section: load what `=== Stack ===` names.
   - The decision-2 test rule.
   - Scope detection (#549): "changes since the review base, plus the working
     tree".
   - Neutral example paths, and version 2.0.
   - The fallback description stays until release 2.
4. **The five references,** word for word from the variants, except decision 6's
   two conditional clauses.
5. **The three variants deprecate.** `metadata.deprecated`, the banner, and
   three `retired-skills` lines. `init-project-fastapi`'s vendor loop links
   `reviewing-code`.
6. **Docs and counts.**
   - Rows in `.skills/context-token-counts`.
   - `docs/KNOBS.md` reader columns: `import-targets`, and `deploy_command` as
     a review-time read.
   - The README skills table.
   - The `pre-ship.sh` gate passes in the worktree.

**Release 2**, a later brief, after decision 4's adoption probe:

7. Delete the three variant directories. In the same commit:
   - drop their `VARIANT_FAMILIES` rows;
   - merge the description;
   - rewrite `test_trigger_xfail_keying.py`'s examples;
   - drop the variant rows and classes from the family tests;
   - delete the parity harness.

**Release 1 files and estimated tokens** (chars ÷ 2.76, the ratio of
`.skills/context-token-counts`):

| File | Estimate | Limit |
|---|---|---|
| `reviewing-code/SKILL.md` | ~4,750 (4,238 today) | 6,000 |
| `references/stack-python.md` | ~900 | 10,000 |
| `references/stack-service.md` | ~450 | 10,000 |
| `references/stack-fastapi.md` | ~1,150 | 10,000 |
| `references/stack-click.md` | ~1,450 | 10,000 |
| `references/stack-php.md` | ~1,100 | 10,000 |
| variant `SKILL.md` ×3 (deprecation) | +~60 each; click ~5,700 | 6,000 |
| `scripts/gather-context.sh` | ~330 lines | — |
| `scripts/detect-stack.sh`, `detect-import-targets.sh` | 314 + 101, byte-equal | — |

Also changed: `retired-skills` (+3), `init-project-fastapi/references/skill-symlinks.md`,
`.skills/context-token-counts`, `docs/KNOBS.md`, `README.md`, and the tests in
step 1.

## Tradeoffs / alternatives

- **A cwd probe of `shipping-work`'s `detect-stack.sh`** — rejected under
  decision 1.
- **Keep the variants and tighten the content-invariant tests** — rejected.
  Those tests haven't stopped the drift (#536's body), and every fix still
  lands four times.
- **Merge the review prose into `shipping-work`'s stack files** — rejected.
  Those serve the ship's Step 8, these serve the review checklist, and loading
  one loads the other's text.
- **Key every former fastapi clause on the framework** — rejected under
  decision 6, since it drops service clauses for processor.

## Open questions / risks

- **npm repos get no review-time check,** as today. Adding one would be a new
  behavior outside parity, so it waits for a `For #N:` issue if wanted.
- **Discovery during release 1:** a repo the doctor hasn't run in yet shows the
  deprecated variant beside `reviewing-code`. The banner names the
  replacement, as `shipping-work-*` did.
- **The click variant sits at 5,642 of 6,000 tokens.** Its deprecation
  addition is held to the banner and one metadata line.
