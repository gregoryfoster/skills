# The Self-Curation Pass

Every learning folded into this skill has been **additive** — six from the first
live run, five review rounds' worth before that, and nothing removed. That is
the documented failure mode of accumulating skill knowledge:
[Library Drift](https://arxiv.org/html/2605.19576v1) calls it "the frozen-weight
counterpart to catastrophic forgetting", and
[SkillOps](https://arxiv.org/html/2605.13716v1) frames the answer as
library-time maintenance. Per-run learnings are additive by nature;
[SkillOpt](https://arxiv.org/abs/2605.23904) — a third system, not a typo for
SkillOps — supplies the counterweight: "an epoch-wise slow/meta update
consolidates longer-horizon lessons that single batches cannot reveal." This
document is that slower clock for this skill
([#96](https://github.com/gregoryfoster/skills/issues/96)).

## What the pass is

Phases 1–7 of [SKILL.md](../SKILL.md), unchanged, with one substitution: the
policy file is `skills/curating-context/SKILL.md` and the docs tree is
`skills/curating-context/references/`. The tooling takes this without
modification — `tests/structural/test_skill_self_budget.py` already measures
every skill surface with the same flags, so the measurement dependency #96
recorded as open is satisfied in fact:

```bash
# Phase 1 — measure. The budget is the 7,500 ratchet, not the repo's 6,000 knob.
# --no-write stays, for parity with the self-budget gate's command in
# exact_cmd(). Since #263 a run scoped by --file/--docs-dir writes neither
# .skills/context-token-ratio nor -counts without --calibrate (or, for -counts
# alone, --anchor) anyway; before
# that, this run refit the ratio to this skill's files — not the repo's policy
# surface — re-baselining every skill's estimate (the #230 incident). Never
# add --calibrate here: it refits the repo-wide ratio to this skill's files.
# Re-anchor after the pass instead, with --exact --anchor on the same --file
# and --docs-dir: it persists this skill's rows and never the ratio (#294).
bash "<measure-context.sh>" --exact --no-write --budget 7500 \
  --file skills/curating-context/SKILL.md \
  --docs-dir skills/curating-context/references \
  | tee /tmp/self-baseline.json \
  | bash "<record-telemetry.sh>" --baseline

# Phase 2 — verify facts. --also each live reference doc.
bash "<verify-facts.sh>" --issues \
  --file skills/curating-context/SKILL.md \
  --also skills/curating-context/references/telemetry.md   # ... and the rest

# Phase 6 — prove no loss, the same flags the self-budget gate already uses.
# --claims is not optional here: this pass is demote/tighten only, so every
# round produces class-C rewrites, and `tighten` is refused without it.
bash "<prove-no-loss.sh>" --base <branch-point> --claims \
  --file skills/curating-context/SKILL.md \
  --docs-dir skills/curating-context/references
```

Phase 4 plans to the ratchet, and its escape clause applies unchanged: an
irreducible file is reported, never forced. Phase 3's classes read as #96
sharpened them — prose written to justify a decision that has since become
uncontroversial is class C; a worked example a newer worked example supersedes
is class-D-shaped — but see the eviction rule below for what class D becomes
here.

Two Phase 2 specifics, learned by running it on this surface:

- **Known FALSE rows to adjudicate, not fix.** SKILL.md's Phase 5 explains link
  re-aiming with literal examples — `](tests/x.py)`, `](../tests/x.py)`,
  `](docs/X.md)`, `](X.md)` — and `verify-facts.sh` extracts them and reports
  FALSE. They are illustrations: the rationalization table's "the path doesn't
  exist, so the claim is stale" row, live on the skill's own file.
- **The script cannot see stale numbers in prose.** #96 credits
  `verify-facts.sh` with catching the two reference docs that kept claiming a
  measured 8,376 tokens after the curation landed. It would not have: a token
  figure matches none of its claim classes (path, link, command, unit, issue).
  That catch is Phase 2's manual half
  ([fact-verification.md](fact-verification.md)) — re-check every count and
  token figure the surface quotes against the fresh Phase 1 measurement. This
  surface quotes many, and they rot fastest.

**Grep the tests before you tighten or demote a sentence.** The structural suite
pins parts of this surface, so a clause that reads as class C may be one a test
requires. Tests often pin one word inside a section's slice, so search for each
distinctive word, not the whole sentence, and then for the section's heading:

```bash
git grep -nF -e '<word>' -e '<another word>' -- tests
git grep -nF '## Phase <N>' -- tests   # then read what that slice asserts
```

If a test needs the clause, keep it, or change the test in the same commit and
say why. In the v1.32 pass, Phase 8's guard-gap clause looked like class C, and
tightening it failed `test_guard_install_paths` in the commit hook: that test
wants the word `redirect` in Phase 8's text, and no whole phrase of the clause
appears in any test
([#817](https://github.com/gregoryfoster/skills/issues/817)). No hits isn't
proof, because a test can match a pattern, so the suite still decides.

## The ratchet and the edit budget, in full

SKILL.md's "This skill's own surface" carried these three justifications inline
until v1.14, which demoted them here and kept the two figures and the four
pointers. The words it carried:

> …**7,600-token ratchet (estimate and exact)** — not the 6,000 it enforces on
> `AGENTS.md`: this file was 10,902, and the last 1,600 cannot go without
> deleting procedure (Phase 4's escape clause, not a licence — the ratchet only
> ever comes down). Both readings bind, so no measurement choice loosens it.

> The ratchet is the ceiling, the budget a rate limit, and the ceiling usually
> binds first, so measure before writing. Uncapped, a skill walks to its ceiling
> one plausible addition at a time.

> Changes to the skill itself carry extra procedure: an abandoned change goes to
> [references/rejected-changes.md](rejected-changes.md) with what
> refuted it, and nothing is adopted on judgement — the cohort is a held-out
> validation split ([references/validation-gate.md](validation-gate.md);
> runs: [references/experiment-log.md](experiment-log.md)). Quarterly
> the skill turns on itself: Phases 1–7 over this file,
> demote/tighten only, never delete
> ([references/self-curation.md](self-curation.md)).

The last of the three is why this document exists, and the first is why the pass
has anything to do: a file that reaches its ratchet can only take a new phase by
demoting an old justification, which is the eviction rule below in one sentence.

## Cadence: quarterly

Quarterly, not every-Nth-run. Runs in this repo are event-driven — review
rounds, orchestration batches — so "every Nth run" has no stable clock, and the
drift the pass counters is time-shaped: claims rot whether or not runs happen.

The pass is **due when the newest curation row for
`skills/curating-context/SKILL.md`** in `.skills/context-metrics.jsonl` (actions
not purely `baseline*` — any real curation of this surface resets the clock)
**is more than 92 days old**; before the first such row, 92 days from the
mechanism's adoption (2026-08-27). `tests/structural/test_self_curation.py`
carries that epoch and **warns, never fails**, when the pass is overdue — the
budget blind-spot's shape (#217): time passing must not redden an unrelated
commit.

## The eviction rule: demote and tighten only

**Self-curation never deletes.** Decided on #96 (2026-08-27), taking the body's
own lean:

- A class D finding becomes a **demotion**: a superseded rationale, a worked
  example replaced by a newer one, prose defending a now-uncontroversial
  decision — each moves into `references/` (a refuted proposal to
  [rejected-changes.md](rejected-changes.md)) rather than vanishing.
- The Iron Law and the three warrants stay **unchanged**. No fourth warrant:
  "this learning no longer earns its tokens" is a judgement the pass makes
  about its own instructions, unfalsifiable from inside the pass — and a
  demotion is reversible and visible to `prove-no-loss.sh`, where a deletion is
  neither.
- Pinned executably: `test_self_curation.py` refuses a `self:curation` ledger
  row that carries any `delete:*` tag.

## Recording the pass

Two rows, like any run ([telemetry.md](telemetry.md)): Phase 1's `--baseline`,
then the Phase 7 curation row whose `--actions` list **leads with
`self:curation`**, followed by the normal `verb:target` tags. The `file` field
already separates the pass from a repo curation, but pass-kind is contract, not
inference from a path.

No cohort reader sees these rows: this repo is not in `.skills/cohort` (the
roster is the CannObserv members), so `score-cohort.sh` and
`cohort-report.sh` never read this ledger, and the "one policy file per repo,
most rows" rule cannot be tipped by them. Within this repo, trend readers group
by file.

## What "gated by #94" means now

#96's body closes with "should be gated by #94 like any other change to the
skill." Verified against the tree on 2026-08-27, that sentence is stale as
written:

- **What shipped**: #94/#98 built the pairwise validation gate —
  `score-cohort.sh`, pre-registration under `.skills/experiments/`,
  adopt-only-if-strictly-better ([validation-gate.md](validation-gate.md)).
- **What retired**: #168 ended the wave A/B assignment the sentence assumed.
  The `.skills/cohort` header records it — `wave:`/`pair:` are rollout order,
  never an assignment in force, and the arm a run belongs to is the
  `skill_version` on its own row. There is no held-back wave for a
  self-curation pass to be staged against.

What gating means for this pass, wired to what exists:

- A pass that edits SKILL.md plausibly alters what a run does, so it **bumps
  the frontmatter `version`** (Phase 7's rule). The bump is what makes the
  pass's effect observable as an arm.
- An edit refuted mid-pass goes to [rejected-changes.md](rejected-changes.md) —
  unchanged.
- When a verdict on the pass's effect is wanted, **pre-register**
  (`.skills/experiments/NN-<slug>.yml`) and score with
  `score-cohort.sh --experiment NN`, like any skill change since #194.
- What the gate cannot do: score the pass's **own** token delta. It scores
  cohort curations, and the rows this pass writes are for a file no scorer
  reads. The before/after pair in this repo's ledger is the pass's own
  evidence, and the safety half — `no_loss`, `seams` — travels on the row like
  any other.
