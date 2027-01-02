# The Continuous Surfaces

The three surfaces Phase 8 offers once per repo, as SKILL.md carried them before
v1.7 demoted them here: the prompt to put to the user, what each one covers that
the others do not, and the wiring etiquette. Design of the weekly job lives in
[cadence.md](cadence.md); guard semantics in
[write-guard-hook.md](write-guard-hook.md).

## Phase 8 — Wire the continuous surfaces

Three surfaces keep the ground this run won. Offer all three once per repo, after
the first successful curation:

### The cadence

```bash
bash "<install-cadence.sh>"
```

What goes on the clock is a **measurement, not a curation** — regrowth, budget
adherence and seam accrual all come from measuring, and judgement on a timer is
what this skill avoids everywhere else. The weekly job records a `baseline` row
and warns when the surface drifts — over budget on the policy file *or any live
reference doc*, and a quieter notice for each file approaching its budget; a
human or an agent curates on that evidence. It never runs on `pull_request`.

**It needs the `ANTHROPIC_API_KEY` repository secret.** Without it the job
records *nothing*, silently, every week — `record-telemetry.sh` refuses an
estimate against exact rows. Set the secret first, then run it once by hand.
Behind a PR-only ruleset, set `.skills/merge_mode` to `pr` before installing,
so the row arrives as one standing PR ([cadence/pr-mode.md](cadence/pr-mode.md), #560).

Design, the annotated template, and what it deliberately does not do:
[references/cadence.md](cadence.md) ([#118](https://github.com/gregoryfoster/skills/issues/118)).

As Phase 8 summarised it inline until v1.14:

- **The cadence** — `install-cadence.sh`. A **measurement, not a curation**, and
  it needs the `ANTHROPIC_API_KEY` repository secret or records *nothing*
  ([references/cadence.md](cadence.md)).

The next two catch regrowth *between* those weekly measurements, and neither
stops it. A [commit gate](#commit-gate) can.

### Review-time delta

`context-delta.sh` reports the branch's effect on the surface — token delta and
budget position per changed file, nothing at all when the diff touches no
context-surface file. `reviewing-code` already calls it from its
`gather-context.sh` when this skill is vendored alongside it, so it needs no
wiring there. It is informational by construction and exits 0 on every path
but one: when git can't list the changed files (a bad `--base`, a shallow
clone), it prints "delta unknown" where the table would be, puts git's error on
stderr and exits 2, rather than print nothing, which reads as "no change"
([#570](https://github.com/gregoryfoster/skills/issues/570)). `gather-context.sh` ignores the exit
code, so the review shows the line and goes on.

It sees what the write guard cannot, twice over: the guard evaluates one edit at a
time, so a 400-token addition that replaced 600 elsewhere reads the same as a
straight gain; and it matches `Edit|Write|MultiEdit`, so a shell redirect
(`cat >> AGENTS.md <<'EOF'`) or a `NotebookEdit` never reaches it
([#103](https://github.com/gregoryfoster/skills/issues/103)). Review sees the
whole branch however the bytes arrived, while the tradeoff is still cheap.

As Phase 8 summarised it inline until v1.14:

- **Review-time delta** — `context-delta.sh`, already wired into
  `reviewing-code`. It sees what the guard's `Edit|Write|MultiEdit`
  matcher cannot: a shell redirect or `NotebookEdit`.

### Write guard

> Install the context-budget write guard? It is a `PostToolUse` hook that flags an
> edit which pushes `AGENTS.md` or a live reference doc further over budget, or
> into the last stretch before one. It never blocks, and it stays silent when an
> edit *reduces* the count.

On yes:

```bash
bash "<install-guard.sh>" --budget 6000 --doc-budget 10000
```

Add `--proximity-pct N` only to move the approach band off its 90% default; all
three surfaces read the one knob
([write-guard-hook.md § What it watches](write-guard-hook.md#what-it-watches)).

The guard and the weekly run are two halves of one ratchet: the guard stops
regrowth cheaply, in the turn that caused it, on the common path; the run and the
review-time delta recover ground and catch what the matcher never saw. A repo with
the run but no guard sawtooths, and no curation fixes a file something else keeps
appending to. Semantics, the growth-plus-tier rule, the uncovered
write paths, and uninstall:
[references/write-guard-hook.md](write-guard-hook.md).

The installer prints its `git add` line rather than committing, and names the log
path to tail. Hook wiring lands through the project's normal gate — a hook that
starts running because something committed it unannounced is a bad surprise.

As Phase 8 summarised it inline until v1.14:

- **Write guard** — `install-guard.sh --budget 6000 --doc-budget 10000`, a
  `PostToolUse` hook that never blocks
  ([references/write-guard-hook.md](write-guard-hook.md)).

## Commit gate

Optional, and not one of the three above: a pre-commit hook that refuses a commit
taking a reference doc over its budget
([#967](https://github.com/gregoryfoster/skills/issues/967)). It needs no
credential. Offer it to a repo whose docs keep crossing the line between weekly
runs.

**Count the docs first,** once, where there is a credential, and commit the
counts with the hook:

```bash
bash "<measure-context.sh>" --exact >/dev/null
git add .skills/context-token-counts .skills/context-token-ratio
```

A doc with its own count is estimated from it. One without is priced at the
repo-wide ratio, which can be hundreds of tokens out either way, so the gate
would miss real breaches and refuse docs that fit. A new doc has no count until
someone takes one.

```yaml
- repo: local
  hooks:
    - id: doc-budget-gate
      name: Doc Budget Gate
      entry: bash -c 'bash skills/curating-context/scripts/measure-context.sh --gate-docs >/dev/null'
      language: system
      pass_filenames: false
      always_run: true
      stages: [pre-commit]
```

`--gate` is the same for `AGENTS.md`; pass both to hold both. Exit 5 is a doc over
budget, 4 is the policy file, and 4 wins when both are. Any other non-zero exit
means the gate did not run.

**What it refuses.** A doc whose estimate plus a margin is over budget, and which
this commit made bigger. So a doc that is already over blocks only the commit
that grows it, never an unrelated one or a trim. A new or renamed doc counts as
grown, and an untracked draft is ignored until it is staged.

**A close call.** The estimate can run low, so 50 tokens are added to it
(`.skills/context-doc-margin`). That refuses some docs that are within budget. To
settle one, count it where there is a credential, and commit the count with the
doc:

```bash
bash "<measure-context.sh>" --exact --anchor >/dev/null
git add .skills/context-token-counts
```

An exact count gets no margin, for as long as the doc stays that size.

**What it doesn't see:**

- **CI.** Growth is measured since `HEAD`, and a clean checkout has none, so there
  the gate always passes.
- **A merge with no conflict,** which runs no pre-commit hook. In one that needed
  a commit by hand, only growth beyond every parent counts.
- **What is staged, apart from what is on disk.** It reads the files on disk, as
  `--gate` does. pre-commit sets unstaged edits aside first; a hook script of your
  own doesn't, so there an unstaged trim can hide a staged breach.
- **A commit made with `--no-verify`,** or an amend of one: that growth is already
  in `HEAD`. The weekly run still reports the doc.
