---
name: ensuring-accessibility
description: Keeps a repo's web pages and command-line output accessible, for any stack it renders (Jinja2 with HTMX, WordPress Blade, static HTML, Click and bash CLIs). Style mode documents the repo's a11y practice in docs/ACCESSIBILITY.md with a machine-read contract (target WCAG 2.2 AA, surfaces in scope, the guard that holds each rule) and reports gaps against the target and the cohort baseline. Audit mode requires that contract, runs the repo's own guards, reviews templates and scripts against the rules, and lists the manual checks owed. Guard mode installs the missing test tiers (template lint, rendered pages, SHA-pinned axe, keyboard and swaps, CLI colour) as a reviewed diff. Design-review mode drafts a11y done-when lines for issues. Findings use numbered fix/stet/GH directives. Use when the user says "a11y", "accessibility", "WCAG", "a11y style", "a11y audit", "a11y guard", or "accessibility design review".
compatibility: Designed for Claude (claude.ai, Claude Code, or similar). Requires bash, git, awk and python3; gh for design-review and GH findings; curl and tar once, for guard's axe download. Audit runs only the guards a repo carries; guard installs them as a diff.
metadata:
  author: gregoryfoster
  version: "2.6"
  triggers: a11y, accessibility, WCAG, a11y style, a11y audit, a11y guard, accessibility design review
---

# Ensuring Accessibility

Makes a repo's a11y practice written, guarded and checked. One skill for
every stack. `detect-surface.sh` finds what the repo puts in front of a
person, and the procedure loads one reference per surface.

**Self-budget:** held to a **6,000-token ratchet (estimate and exact)** by
`tests/structural/test_skill_self_budget.py`; both readings must clear it.
Each `references/` doc is held to the 10,000-token per-doc budget.

**Activation triggers:** "a11y", "accessibility", "WCAG", "a11y style", "a11y
audit", "a11y guard", "accessibility design review".

## The Iron Law

```
NO AUDIT OR GUARD WITHOUT A CONTRACT: read-contract.sh MUST EXIT 0
NO COMMIT, ISSUE, COMMENT OR AMENDMENT WITHOUT A REPORT AND A DIRECTIVE
NO GUARD OR MANUAL CHECK COUNTS AS PASSED UNLESS IT RAN
```

## Rationalization prevention

| Thought | Reality |
|---|---|
| "axe is green, so it's accessible" | axe catches about 57% of issues by volume. The rest is [manual-checks.md](references/manual-checks.md). |
| "I'll run pa11y against it quickly" | `audit` runs only the guards the contract lists. A missing tier is a finding that proposes one ([tooling.md](references/tooling.md)). |
| "The rules are in STYLE.md; I'll move them" | Link them from `docs/ACCESSIBILITY.md`. Don't move another doc's rules. |
| "They're on 2.1 AA; I'll just write 2.2" | Each 2.2 criterion is a finding the operator can stet ([standards.md](references/standards.md)). |
| "The browser tier skipped, but nothing failed" | A skip is **not run**, and the guard is a finding. |
| "No one will screen-read this, so call it done" | A manual check nobody did is **not done**, or **descoped** when a contract row says so. |
| "These are just dev scripts" | Shell scripts are in scope unless the contract excludes them. |
| "I'll tweak the copied test for this repo" | Copies stay unedited; the repo's part goes in its conftest. `check-copies.sh` reports an edited copy. |

## Script path resolution

<!-- skill:required id=skill-scripts -->
```bash
N=ensuring-accessibility
for S in detect-stack.sh detect-surface.sh read-contract.sh check-copies.sh fetch-axe.sh; do SD=
  for d in scripts ".claude/skills/$N/scripts" "$HOME/.claude/skills/$N/scripts"; do
    [ -f "$d/$S" ] && { SD="$d"; break; }
  done
  [ -n "$SD" ] || echo "$S not found in scripts/, .claude/skills/$N/scripts/, or ~/.claude/skills/$N/scripts/" >&2
  echo "<$S>=${SD:?}/$S"
done
```

`<detect-stack.sh>`, `<read-contract.sh>` and the rest are **placeholders**
for the literal paths printed here, not shell variables. `detect-stack.sh` is
a byte-equal copy of `shipping-work`'s. `<assets>` is the `assets/` directory
beside that `scripts/`: it holds
[ACCESSIBILITY.md.template](assets/ACCESSIBILITY.md.template) and `guard/`.

## Step 0 — Detect (every mode)

Run `bash "<detect-stack.sh>"` and `bash "<detect-surface.sh>"` (`--help`
documents each line). An exit 2 is reported. If the cause is a malformed
contract, `read-contract.sh`'s error names the line, and the next step
depends on the mode:
- `audit` stops;
- `style` repairs the contract first, reports the repair as finding 1, and
  re-runs;
- `design-review` goes on with the baseline.

Any other exit 2 stops every mode.

Load the references the surfaces need, from `references/` beside this file:

| When | Load |
|---|---|
| always | [standards.md](references/standards.md) |
| `surface jinja`, `blade`, `html` or `htmx` | [baseline.md](references/baseline.md) |
| `surface jinja` or `htmx` | [stack-jinja.md](references/stack-jinja.md) |
| `surface blade` | [stack-blade.md](references/stack-blade.md) |
| `surface shell` or `python-cli`, `uncounted python`, or `framework click` | [stack-cli.md](references/stack-cli.md) |
| `style`, `audit` or `guard` | [tooling.md](references/tooling.md) |
| `guard`, or `audit` finding a copied asset | [guard.md](references/guard.md) |
| `audit` or `design-review` | [manual-checks.md](references/manual-checks.md) |

**No surface or `uncounted` line, and no contract:** say "nothing here is
read by a person", and stop without writing anything. That's the case for a
service with no HTML and no scripts. A contract's `surface:` lines declare what the
repo holds itself to. When they disagree with what's detected, that's a
`style` finding, and `audit` reviews the declared surfaces.

**Picking the mode:** "a11y style" or "document a11y" means `style`. "a11y
audit" or "audit accessibility" means `audit`. "a11y guard" or "install a11y
tests" means `guard`. "accessibility design review #N" means
`design-review`. If the request is ambiguous, ask.

## Mode: `style`

Writes or updates `docs/ACCESSIBILITY.md`. It is the repo's a11y
configuration: there is no `.skills/` knob.

1. **Read the practice the repo has.** That means each `doc` line's heading,
   and the tests behind each `tooling` line. Grep the tests for `aria`,
   `axe`, `contrast` and `a11y`. Read `scripts/pre-ship.sh` for a11y steps.
2. **Start the doc.** Begin from the template, or keep the existing doc.
   Fill the contract:
   - **target:** the repo's stated level. With none stated, `WCAG 2.2 AA`.
   - **surface:** one line per detected kind. `shell` and `python-cli` are
     both `cli`.
   - **exclude:** a path only when the operator names it.
   - **guard:** a line only for a guard that exists, with its real command
     and where it really runs.
3. **Write the rules.** Rules already written in another doc are **linked**,
   not copied. Adopt the stack reference's rules and the baseline's, each
   naming its guard or "manual".
4. **Validate.** `bash "<read-contract.sh>"` must exit 0, and a re-run of
   `detect-surface.sh` must report the contract as `present`.
5. **Report the gaps** (format below). One finding for each of these:
   - a baseline rule the repo lacks;
   - a rule with no guard, proposing the `guard` tier that would hold it;
   - a guard whose runs-at is `manual`;
   - a second theme the browser guard doesn't sweep;
   - a contrast failure, measuring everything the baseline's *What a contrast
     pass looks at* lists, not only text;
   - `uncounted` Python scripts: ask which a person runs;
   - a detected surface the contract doesn't declare, or a declared one
     nothing in scope has;
   - each 2.2 criterion over a 2.1 target;
   - an engine pin four or more minor versions behind, or axe run without
     `wcag22aa`;
   - no a11y block in the repo's issue or PR templates.
6. **Wait for directives.** Then commit the doc together with the approved
   fixes.

## Mode: `audit`

1. **Check the contract.** Run `bash "<read-contract.sh>"`:
   - exit 3: stop, and offer `style`;
   - exit 2: show the error and stop.
2. **Set the scope,** in this order: what the user named (paths, a commit
   range, a PR), else the branch's changes against the default branch, else
   the whole repo. Then filter as `detect-surface.sh` scopes: skip the
   default directories its `--help` lists and tracked symlinks, apply the
   contract's `exclude`, and put back what its `include` names.
3. **Run the guards.** Show each guard's command, then run it from the repo
   root. Record one of three results:
   - **passed**, with how many checks ran;
   - **failed**;
   - **not run**, with the reason (missing browser, database or
     dependency).

   A guard that ran zero checks, or skipped to green, is a finding. So is a
   command or path that no longer exists, and a failure that is really
   infrastructure is reported as infrastructure. Each failing check becomes
   a finding. Then run `bash "<check-copies.sh>"`: each copied asset that
   isn't `current` is a 🟡 finding ([guard.md](references/guard.md)).
4. **Review the scoped templates and scripts** against three sources, in
   order:
   - the doc's rules;
   - the stack reference, ending with its "findings `audit` looks for" list;
   - the baseline, where the doc is silent (mark those "baseline").

   Start the template review with `python3 "<assets>/guard/a11y_html.py"
   --template <the scoped templates>`; it works on Jinja, Blade and HTML
   alike. Each `finding` line is a finding, and a `skipped` tag still gets
   read. Cite `file:line`.
5. **List the manual checks** the scoped changes owe
   ([manual-checks.md](references/manual-checks.md), *When a manual pass is
   owed*). Leave out what a guard that passed settles, and say which guard.
   The rest are **not done** until the operator reports them, except one a
   contract row descopes: read the issue it names
   (`gh issue view N -R owner/repo --json state`). While it's open, the check
   is **descoped until owner/repo#N**; once it's closed, the check is
   **not done** and the row is a 🟡 finding.

   Then offer what could settle the rest, naming the checks. Start neither
   without the operator's word:
   - **a guard**, where that table names a tier the repo lacks, or one that
     doesn't list this check: `guard` can add it;
   - **Orca with Firefox**, for a screen-reader check on a web page (same
     file, *Orca, scripted, on demand*).
6. **Report, then wait for directives.**

## Mode: `guard`

Installs the tiers the contract lacks, as a diff, from
[guard.md](references/guard.md).

1. **Check the contract** as `audit` does. Pick the tiers its surfaces need
   and its `guard:` rows don't hold.
2. **Report the plan** as findings, one per tier: the files it would copy,
   the fixtures it would draft, the dependency, and the contract row. Wait
   for directives.
3. **Install what was approved:**
   - copy each asset unedited from `<assets>/guard/`, and `read-contract.sh`
     beside `a11y-gate.sh`;
   - draft `tests/a11y/conftest.py` (or `a11y-screens.json`);
   - add pinned dependencies through the repo's own tool;
   - for axe: `bash "<fetch-axe.sh>" --dest tests/a11y/vendor`. Its exit 3
     is a refusal: stop, never work around it.
4. **Fill and record.**
   - Run each installed tier once and set its floor to the count it
     reported.
   - Add the `trigger:` and `guard:` rows, and the gate call in the repo's
     `scripts/pre-ship.sh`.
   - `git add -N` the copies (`check-copies.sh` compares only tracked files),
     then re-run it and `read-contract.sh`.

   A tier that can't reach a verdict here (no browser, no database) is
   recorded with what it needs, never as passing.
5. **Commit** the install as one change, with an Item / Action / Result
   table.

## Mode: `design-review`

1. **Read each issue:** `gh issue view N --comments`. For an epic, read its
   children. From `writing-plans`, the subject is the plan file: read it
   instead, and in step 5 fold the done-when lines into its steps, in place
   of the `post` and `amend` directives.
2. **Read the rules.** Read `docs/ACCESSIBILITY.md` when the contract reads
   exit 0. Otherwise use [baseline.md](references/baseline.md), and say so in
   every draft.
3. **Sort the issues by surface.** For each issue, name the surfaces it will
   touch (templates, swaps, CLI output) and their paths, if known. An issue
   that touches none is listed in the summary, and nothing is drafted for it.
4. **Draft one comment per issue** with these parts:
   - `### Accessibility review`
   - **surfaces touched**;
   - **the rules that apply**, each with its criterion;
   - **proposed done-when lines**, each naming a guard tier or "manual",
     e.g. `- [ ] Row actions carry aria-label "Edit <name>" (2.4.6) — lint`;
   - **the manual checks** the change will owe.
5. **Present the drafts as the report.** These directives apply:
   - `post` comments a draft on its issue;
   - `amend` folds its done-when lines into the issue body, under an
     `## Accessibility` heading;
   - `skip` drops it.

   Nothing is posted without a directive.

## Findings report

`## Accessibility <mode> — [scope]`. It has five parts, in order:

- **`### Guards`** (audit only): a table of guard, tier, result and checks
  run.
- **`### What's solid`.**
- **`### Findings`.** Numbered sequentially across the three severity
  groups:
  - 🔴 **blocks a user**: a task can't be completed with a keyboard or a
    screen reader, or a guard is vacuous;
  - 🟡 **fails a criterion**;
  - 💭 **best practice or observation**.
- **`### Manual checks`** (audit only): step 5's list, then its offers.
- **`### Summary`.**

Each finding:

> N. **[file:line]** What: \<the defect\>. Criterion: \<SC number and name, or "baseline", or the best-practice rule\>. Why it matters: \<who is blocked and how\>. Suggested fix: \<concrete change, and the guard that would hold it\>.

`What:`, `Criterion:`, `Why it matters:` and `Suggested fix:` are required,
verbatim.

| Directive | Meaning |
|---|---|
| `1: fix` | Implement the fix, and the guard if one is proposed |
| `3: stet` | Leave as-is |
| `5: GH` | File an issue in this repo labelled `a11y` (create the label first if it's missing), carrying the finding verbatim |
| `address the findings` | Every finding, as `reviewing-code`'s blanket directive |
| `post`, `amend`, `skip` | `design-review` only (above) |

After directives, implement, run the tests the change reaches, then commit and
present an Item / Action / Result table.

## Out of scope

- **Scheduled scans.** Not planned: power-map's weekly run was always
  green, and a repo with no gate has no served site to scan (#790 decision
  10). Propose one only when a repo shows what its gate misses.
- **Never in a skill run:** billed tools (the WAVE API); `npx` or `pip
  install` at run time (`guard` adds dependencies to the repo's own
  manifest); scanning a production URL.
