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

The next two catch regrowth *between* those weekly measurements.

### Review-time delta

`context-delta.sh` reports the branch's effect on the surface — token delta and
budget position per changed file, nothing at all when the diff touches no
context-surface file. The four `reviewing-code*` variants already call it from
their `gather-context.sh` when this skill is vendored alongside them, so it needs
no wiring there. It is informational by construction and exits 0 on every path
but one: when git can't list the changed files (a bad `--base`, a shallow
clone), it prints "delta unknown" where the table would be, puts git's error on
stderr and exits 2, rather than print nothing, which reads as "no change"
([#570](https://github.com/gregoryfoster/skills/issues/570)). The `gather-context.sh` callers ignore the exit
code, so the review shows the line and goes on.

It sees what the write guard cannot, twice over: the guard evaluates one edit at a
time, so a 400-token addition that replaced 600 elsewhere reads the same as a
straight gain; and it matches `Edit|Write|MultiEdit`, so a shell redirect
(`cat >> AGENTS.md <<'EOF'`) or a `NotebookEdit` never reaches it
([#103](https://github.com/gregoryfoster/skills/issues/103)). Review sees the
whole branch however the bytes arrived, while the tradeoff is still cheap.

As Phase 8 summarised it inline until v1.14:

- **Review-time delta** — `context-delta.sh`, already wired into the four
  `reviewing-code*` variants. It sees what the guard's `Edit|Write|MultiEdit`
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
