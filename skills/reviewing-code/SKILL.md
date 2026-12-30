---
name: reviewing-code
description: "Performs a structured code and documentation review using a severity-tiered findings format. One skill for every stack: it detects the toolchain (uv, composer) and framework (FastAPI, Click, PHP/WordPress), runs each one's checks and loads its review checklist, and any other stack (Go, Rust, TypeScript, Java) gets the general review. Use when the user says 'CR', 'code review', or 'perform a review'. Produces a numbered findings report, waits for terse directives (fix/stet/GH), then implements and commits approved changes. Also accepts a blanket 'address the findings' directive that applies them all in one pass."
compatibility: Designed for Claude (claude.ai, Claude Code, or similar). Requires git and gh CLI; uv, composer and php where the repo uses them.
metadata:
  author: gregoryfoster
  version: "2.3"
  triggers: CR, code review, perform a review
---

# Code & Documentation Review

A systematic review workflow that produces a numbered findings report, waits for directives, then implements approved changes. One skill for every stack: `gather-context.sh` detects the stack and names the references the review loads.

**Activation triggers:** CR (shorthand for code review), "code review", "perform a review".

## The Iron Law

```
NO FINDINGS REPORT WITHOUT RUNNING GATHER-CONTEXT FIRST
NO CHANGES WITHOUT A FINDINGS REPORT AND EXPLICIT USER DIRECTIVES
NO BLANKET DIRECTIVE SKIPS THE FINDINGS REPORT
```

If you haven't run `gather-context.sh` and confirmed it passed, you have not completed Phase 1.
If the user hasn't responded with directives, you cannot implement anything.
A directive given up front is a response that arrived early: it satisfies the wait, it never excuses the report.

## Rationalization prevention

| Thought | Reality |
|---|---|
| "It's a small change, no need for a full review" | Size doesn't determine risk. Run the review. |
| "I just implemented this, I know it's correct" | Familiarity bias. A fresh pass finds what implementation blindness missed. |
| "Tests are passing, that's the review" | Tests verify behavior, not convention compliance or docs. |
| "The user seems in a hurry" | A fast broken change is slower than a thorough correct one. |
| "I'll fix things as I find them" | Phase 4 exists. Present first, implement after directives. |
| "They pre-authorized the fixes, so the report is a formality" | The report is the audit trail for changes nobody reviewed before they landed. Present it in full, then implement. |
| "They said address everything, so this migration is in scope too" | A blanket directive covers findings whose fix you can name. Hold the rest and say why. |
| "This file wasn't in the diff" | Related files need review too. Check call sites, tests, AGENTS.md. |

## Parameterized invocation

Trigger phrases may include scope inline — e.g., `CR #14`, `code review src/api/routes/v1.py`, `CR <commit-range>`. Apply the appended context as the explicit scope (step 1 of Scope detection); skip the conversation-context and branch's-changes fallbacks.

Trailing text may also carry a **blanket directive** that pre-authorizes Phase 4 — `CR --fix`, `CR, address the findings`, `code review src/, address the findings, emphasizing technical correctness`. Parse that as a directive, not as scope, and follow **Blanket directives** in Phase 4. The report is still produced in full; only the wait is satisfied in advance.

## Scope detection

Determine what to review (priority order):
1. **Explicit scope** — files, branch, commit range, or issue number specified by the user
2. **Conversation context** — changes implemented in this conversation
3. **The branch's changes** — what `gather-context.sh` lists under Changed files: every change since the merge base with the default branch, plus the working tree and untracked files (#549)
4. **Ask** — if scope is ambiguous, ask before proceeding

## Procedure

### Phase 1 — Gather context

<!-- skill:required id=skill-scripts -->
```bash
N=reviewing-code S=gather-context.sh SD=
{ [ ! -x .skills/doctor.sh ] || bash .skills/doctor.sh; } || exit 1
for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
  [ -f "$d/$S" ] && { SD="$d"; break; }
done
[ -n "$SD" ] || echo "$S not found in scripts/, .claude/skills/$N/scripts/, or ~/.claude/skills/$N/scripts/" >&2
bash "${SD:?}/$S"
```

The first line is a preflight: when `.skills/doctor.sh` is present, it heals any dangling vendor symlinks (or reports an actionable error); when absent, the group is a no-op. `|| exit 1` skips `gather-context.sh` if the doctor reports unrecoverable state so the original "No such file or directory" noise doesn't drown out the doctor's message. The loop then resolves the script against the skill directory rather than the cwd — a bare `scripts/` path resolves relative to the project root, where the script does not exist ([#63](https://github.com/gregoryfoster/skills/issues/63)). A project-local `scripts/` copy still wins if one exists; when no candidate resolves, the block stops, naming the script and the searched paths. Resolution runs *after* the doctor so a freshly healed symlink chain is visible to it.

**Stack.** The script's `=== Stack ===` section lists what it detected (`toolchain`, `framework`, `nested` for a project one directory down, `tracks`, `knob`) and one `load` line per reference the review uses. Read each one before Phase 2, from the `references/` beside this SKILL.md: [stack-python.md](references/stack-python.md) for a Python repo, [stack-service.md](references/stack-service.md) for a tracked systemd unit, and [stack-fastapi.md](references/stack-fastapi.md), [stack-click.md](references/stack-click.md) or [stack-php.md](references/stack-php.md) for the framework. A reference adds lines to the sections it names (phases, rationalization rows, the documentation sweep), and its Phase 2 dimension of the same name as one below replaces that one. With no `load` line, this file is the whole review. A detection that cannot run stops the script with exit 2: report that, and don't review without it.

**Tests during a review: targeted runs only.** The full suite belongs to the ship gate, which keys its pass to the tree. When a finding needs test evidence, run the tests the change reaches, `pytest <paths>` (under `uv run` with uv), with no `-m`, which would replace the project's own `addopts` marker expression rather than narrow it.

Also:
- Read AGENTS.md conventions relevant to changed files
- Identify all files touched and their roles
- Check the live app if UI changes are involved (browser screenshot)
- Run the app/imports to catch syntax errors
- If the script printed a **Context budget** block, treat an OVER row on `AGENTS.md` as a documentation finding when this branch is what pushed it over — the fix is usually to move the addition into a `docs/` reference doc rather than to shorten it. It is informational, never a blocker, and it prints nothing when the diff touches no context-surface file.

### Phase 2 — Analyze

Evaluate against these dimensions:
- **Correctness** — bugs, logic errors, edge cases, off-by-ones
- **Data integrity** — schema constraints, migration safety
- **Convention compliance** — AGENTS.md patterns (logging, naming, style)
- **Documentation** — do AGENTS.md, README.md, and comments reflect changes?
- **Robustness** — error handling, idempotency, graceful degradation
- **UX consistency** — if templates changed, do they follow the style guide?

### Phase 3 — Present findings

Required report structure:
- `## Code & Documentation Review — [scope]`
- `### What's solid` — genuine positives, not filler
- `### Findings` — numbered findings grouped by severity
- Group by severity: 🔴 Bugs → 🟡 Issues to fix → 💭 Minor/observations
- Numbered findings are **sequential across ALL severity groups** — never reset
- Sub-items under a single finding use `2a.`, `2b.` etc.
- `### Summary` — 1–2 sentences on overall assessment and top priorities

Each finding within `### Findings` must follow this format:

> N. **[file:line]** What: \<precise description\>. Why it matters: \<impact\>. Suggested fix: \<concrete action\>.

All three labels (`What:`, `Why it matters:`, `Suggested fix:`) are required in every finding, verbatim.

### Phase 3.5 — Verify before reporting

```
NO COMPLETION CLAIMS WITHOUT FRESH VERIFICATION
```

- Re-run the tests the change reaches if any implementation happened in this conversation
- If tests fail: report the failure as a 🔴 finding regardless of cause
- Do NOT claim "tests pass" unless you have output from this session confirming it
- If the project ships lint and format checks (e.g., `ruff check` + `ruff format --check`, `pint --test`, `eslint --max-warnings 0`), run them against the changed files and report any violations as findings — they're verification, not optional polish
- Lint/format violations are 🟡 by default, 🔴 if they signal a real bug (e.g., undefined name, unreachable code)
- Shell lint: `gather-context.sh` runs the repo's own `scripts/shellcheck.sh` when it has one. Treat its violations like any lint violation, and a non-zero exit with none in the output as a check that didn't run. When it prints `shellcheck: not configured` and the change touches a shell script, say so in the Summary: this review ran no shell lint. That is not a finding, and it never fails the review

### Phase 4 — Wait for feedback

**Stop. Do not make changes until the user responds.**

Accept terse directives referencing item numbers, or a blanket directive covering all of them at once:

| Directive | Meaning |
|---|---|
| `1: fix` | Implement the suggested fix |
| `3: stet` | Leave as-is (acknowledged, no action) |
| `5: fix, but use X approach` | Fix with the user's preferred approach |
| `2: document as TODO` | Add a code comment or AGENTS.md note instead of fixing |
| `7: investigate further` | Gather more information before deciding |
| `10: GH` | Create or update a corresponding GitHub issue |
| `address the findings` | Blanket: apply every finding — see below |
| `address the findings, emphasizing X` | Blanket, with `X` as the tie-breaker |

After directives, implement all requested changes. Before committing, run the tests the changes reach and confirm they pass — report any failures before committing; the ship gate runs the full suite. Then commit and present a summary table:

| Item | Action | Result |
|---|---|---|
| 1 | Fixed | `services/parser.py:42 — added bounds check` |
| 3 | Stet | — |
| 10 | GH | Issue #22 created |

#### Blanket directives

`address the findings` answers every finding at once, in all three severity tiers. It may arrive **after** the report or **up front** in the trigger phrase (`CR --fix`, `CR, address the findings, emphasizing technical correctness`); the up-front form is the same explicit directive, simply arrived early. Present the report as its own message before the first edit — the chance to interrupt it is the only review these fixes get.

**Emphasis is not decoration.** Echo it on the Phase 3 title line, after the scope, so a mistyped one cannot silently no-op, then spend it twice: in Phase 2 it reweights which dimensions get scrutiny and can promote severity within the one named; at implementation it breaks ties between viable fixes — `emphasizing technical correctness` takes the fix that provably removes the failure mode over the one that is smaller or tidier.

**Hold, do not apply.** However broad the directive, it reaches only findings whose fix you can *name*:
- `Suggested fix:` is speculative — "consider whether…", "investigate"
- the fix needs a schema migration or a data backfill
- the fix changes a contract that callers outside the reviewed scope depend on

Report each held finding with its reason; a following `4: fix` overrides one.

**Never fire on a red baseline.** A blanket directive makes Phase 3.5's test run **unconditional** — its "if any implementation happened in this conversation" clause does not apply, because the highest-value case for a blanket directive is a branch you did not write, and that is exactly the case where the clause would skip the run and leave this rail consulting nothing. If the branch is already failing its tests or lint as received, present the report and stop: a fix committed on top of a broken baseline cannot be told apart from what broke it.

**One commit per finding**, its number in the message (`fix: CR 3 — bounds check on parse offset`). If the reviewed scope is itself uncommitted, commit it first under its own message: otherwise finding 1's commit sweeps up the whole change under review, every later message misdescribes its contents, and reverting a bad auto-fix reverts the work it was fixing. Nobody reviewed these before they landed, so per-finding commits are what let one bad auto-fix be reverted without unpicking the rest. Run the full gate once after the last fix; if it goes red, that granularity names the offending commit — revert it, re-run, and report the finding as `Reverted`.

Two outcomes only a blanket run produces:

| Item | Action | Result |
|---|---|---|
| 6 | Held | Fix needs a schema migration — outside a blanket directive |
| 9 | Reverted | Gate red after the fix; commit `a1b2c3d` reverted |

## Second review rounds

Continue numbering from where the previous round ended. Never reset.

## Documentation sweep

If changes affect schema, new APIs, user-facing behavior, or deployment — flag missing documentation updates as numbered findings. A loaded reference's Documentation sweep adds its stack's triggers.

**Self-budget:** held to a **6,000-token ratchet (estimate and exact)** by
`tests/structural/test_skill_self_budget.py` — both readings must clear it, so
no choice of measurement can loosen it.
