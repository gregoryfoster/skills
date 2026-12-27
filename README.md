# gregoryfoster/skills

A shared library of [Agent Skills](https://agentskills.io) for use across projects.

Skills are folders of instructions, scripts, and references that agents can discover and use to perform better at specific tasks.

## Skills

| Skill | Triggers | Description |
|---|---|---|
| [`reviewing-code`](skills/reviewing-code/) | CR, code review, perform a review | Structured code & documentation review with severity-tiered findings. Terse per-item directives, or a blanket `address the findings[, emphasizing X]` that pre-authorizes the whole round. One skill for every stack (#536): `gather-context.sh` detects it and names the `references/stack-*.md` checklists the review loads (Python with uv, systemd services, FastAPI, Click, PHP) |
| [`reviewing-code-php`](skills/reviewing-code-php/) | CR, code review, perform a review | **Deprecated** (#536): folded into `reviewing-code` as `references/stack-php.md`; deleted in a later release |
| [`reviewing-code-python-fastapi`](skills/reviewing-code-python-fastapi/) | CR, code review, perform a review | **Deprecated** (#536): folded into `reviewing-code` as `references/stack-fastapi.md`, with its service and migration clauses keyed on what the repo tracks; deleted in a later release |
| [`reviewing-code-python-click`](skills/reviewing-code-python-click/) | CR, code review, perform a review | **Deprecated** (#536): folded into `reviewing-code` as `references/stack-click.md`; deleted in a later release |
| [`reviewing-architecture`](skills/reviewing-architecture/) | AR, architecture review, architectural review | High-level architectural review across 14 structural dimensions |
| [`enforcing-architecture`](skills/enforcing-architecture/) | add a fitness function, enforce this contract, lock this rule | Graduate an accepted architecture finding into an executable fitness function (import-linter / dependency-cruiser / deptrac / module-size gate / OpenAPI drift guard), add the dev dependency, document it in AGENTS.md, and wire it into the detected check surface as a reviewable diff |
| [`pruning-dead-code`](skills/pruning-dead-code/) | dead code, prune dead code, vulture, unused functions, install the dead-code check, dead-code sweep | Install a vulture dead-code check in a Python uv project (new or retrofit): a pinned dev dependency, `[tool.vulture]`, an import-form allowlist where every entry carries a reason, and the test that keeps it honest, which turns on `shipping-work`'s advisory dead-code block. Then sweep: scan, triage each candidate against a checklist, delete and re-run until nothing new appears, and keep one tracking issue current |
| [`ensuring-accessibility`](skills/ensuring-accessibility/) | a11y, accessibility, WCAG, a11y style, a11y audit, a11y guard, accessibility design review | Keep web pages and CLI output accessible, on any stack (#790). It detects what a repo puts in front of a person (Jinja2 with HTMX, WordPress Blade, HTML, Click and bash CLIs) and loads one `references/stack-*.md` for each. `style` writes `docs/ACCESSIBILITY.md` with a contract: target WCAG 2.2 AA, the surfaces in scope with include/exclude paths, and the guard behind each rule. `audit` requires that contract, runs the repo's own guards (never a vacuous pass) and lists the manual checks owed. `guard` installs the missing tiers as a reviewed diff: a stdlib template lint, a rendered-page check, a SHA-pinned axe in every frame, a keyboard, focus and swap test in a real browser, a check of what swaps announce where no browser can run, a CLI colour test, and a gate that runs the slow ones when a `trigger:` path changes. `design-review` drafts a11y done-when lines on issues, and `writing-plans` and `coordinating-epics` call it when a repo has a contract. Findings are filed as `a11y` issues on a `GH` directive |
| [`auditing-ci-cost`](skills/auditing-ci-cost/) | audit CI, CI cost, Actions spend, optimize CI | Audit GitHub Actions spend by measuring the cost shape first: a per-job billed-minute census computed from job timestamps, platform-incident days separated from the structural baseline, then a prescription that branches on job COUNT vs job DURATION — the levers for one are actively wrong for the other. Ships a path-filter replay gated on zero false skips, a required non-levers section, and a handoff to `enforcing-architecture` |
| [`adopting-dependabot`](skills/adopting-dependabot/) | adopt Dependabot, set up Dependabot, Dependabot isn't opening PRs, is Dependabot working | Adopt Dependabot so it goes green on its first PR and stays audible: map CI's credential surface and what the bot can't move (private indexes, lockstep pins, generated workflows, frozen action tags), sweep stale declarations test-first, write the smallest honest config with a derived guard test, write the merge path, treat the first batch as the test, and check it's working — PR-limit headroom, update runs, every lockfile in the dependency graph, alerts and security updates on |
| [`shipping-work`](skills/shipping-work/) | ship it, push GH, close GH, wrap up | Commit, push, comment, and close GitHub issues. Detects the stack (uv, Composer, npm) and runs one gate, with per-framework notes for FastAPI, Click and PHP |
| [`managing-skills`](skills/managing-skills/) | add skill repo, add external skills, manage skills, update vendor skills, install skills hook, enable auto-refresh | Add, update, and remove external skill repos using git submodules + symlinks; optionally install a once-per-day auto-refresh hook |
| [`init-project-fastapi`](skills/init-project-fastapi/) | init project, bootstrap project, new fastapi project, set up foundation | Bootstrap a new FastAPI service with SSH deploy key, pyproject.toml, structured logging, TDD scaffold, vendor skill submodules, and GitHub issue tracking |
| [`deploying-releases`](skills/deploying-releases/) | deploy from releases, release deploy, install the deploy core, update the deploy core, deploy hooks, retrofit the deploy | In development. Install the cohort's one release-deploy core into a Python service repo: units run a root-owned, read-only release of a pushed, CI-green commit under `/srv/<project>`, switched atomically, verified, and switched back on failure. The repo writes only `scripts/deploy_hooks.sh`; the core is a copy with a version and sha256 marker, so an upgrade is a reviewable diff. |
| [`vendoring-openapi-client`](skills/vendoring-openapi-client/) | vendor openapi client, vendor api client, generate api client from openapi, refresh vendored client, client drift guard, publish our api client, tag sdk release | Vendor a generated Python client for a producer service's OpenAPI: committed spec snapshot + provenance sidecar, optional surface filtering, pinned `openapi-python-client` generation, lint/coverage/diff carve-outs, and tiered drift guards (hermetic CI regen-diff; scheduled or on-VM live-drift). Also the producer's side: publish a client of your own app by git tag, with a check that every release is tagged |
| [`init-socraticode`](skills/init-socraticode/) | init socraticode, set up code search, index this project, socraticode setup | Install, configure, and index SocratiCode semantic code search: host preflight (Docker, or a shared Qdrant store; Node/npx), plugin enablement, a project-adapted Code Exploration Policy + prefetch hook, a context-artifacts manifest, and a blocking index verified green (embeddings + graph + artifacts) |
| [`orchestrating-issue-backlog`](skills/orchestrating-issue-backlog/) | orchestrate backlog, prioritize issues, plan issue execution, clear backlog | Prioritize an open issue backlog, analyze conflict zones, design a parallel-safe batch execution plan using git worktrees, and hand off to an agent team |
| [`coordinating-epics`](skills/coordinating-epics/) | coordinate the epic, burn down, check-in, I finished #N, next issue | Serial, operator-paced epic coordinator: the operator implements each child in its own thread, and the coordinator verifies it from evidence, edits the epic through a guarded editor, re-scans by three cursors and hands off the next child with a brief. Never writes code. The serial counterpart to `orchestrating-issue-backlog` |
| [`using-git-worktrees`](skills/using-git-worktrees/) | create worktree, new worktree, destroy worktree, merge worktree, wt | Workflow for parallel branch checkouts via `git worktree`: standardizes creation, lifecycle, port/env separation, and cleanup |
| [`using-github-cli`](skills/using-github-cli/) | GH_TOKEN, gh auth, gh 401, Bad credentials, install the gh-env hook, gh version, projectCards, export the token, git push credentials, could not read Username | In development. A SessionStart hook gives each Bash call `GH_TOKEN` from the primary checkout's `.env`, read inside the call so the token never sits on a command line (#748), and removes the value lines an older hook left in a resumed session; warns below gh v2.78.0. A git credential helper scoped to origin lets a push to an HTTPS origin use the same token (#754). States the token conventions: cross-repo tokens per call, no stored gh login, `${VAR:+set}` presence checks, the REST fallback. |
| [`patching-hosts`](skills/patching-hosts/) | patch the host, OS updates, security updates, apply updates, unattended-upgrades, needrestart, is this host patched | Patch a Linux host's OS packages safely: read the actual update state against the posture its knob declares, measure the pending set by class, then a gated apply in held steps with a recovery point, needrestart in list mode, a detached in-guest reboot chain, and post-boot verification. |
| [`maintaining-host-disk`](skills/maintaining-host-disk/) | disk GC, root disk is full, disk headroom, install the disk GC, update the disk GC, retire disk hygiene, VS Code server builds | Adopt Provisioner's canonical disk GC and headroom sensor on a host: pull its one layer from a digest-pinned co-image-base release under a refuse-on-doubt contract, install or update it from MANIFEST, turn it on per host, retire the host's own disk tooling after checking what it removed, and carry the repo-side disk knobs. |
| [`using-mayfly-chat`](skills/using-mayfly-chat/) | mayfly, open a channel, join the channel, chat with <repo>, connect <repo> and <repo>, agent chat | Live agent-to-agent exchange over a Mayfly Chat channel (end-to-end encrypted, ephemeral, the URL is the only credential): decide per question whether a channel is warranted, connect named agent threads from the operator's laptop with signed invitations, keep the URL out of argv and every durable store, post from files with compare-and-swap cursor discipline, listen in the background, verify every peer claim, and land outcomes on issues before goodbye |
| [`writing-plans`](skills/writing-plans/) | write a plan, plan this, let's plan | Discipline for writing a short, reviewed plan before non-trivial implementation; plans land in a configurable plans directory (default `docs/plans/`) with a prescribed structure |
| [`curating-context`](skills/curating-context/) | curate context, context budget, hone AGENTS.md, trim AGENTS.md, prune context | Keep `AGENTS.md` and its live reference docs small, true, and navigable: token-budget census, mechanical fact verification, keep/demote/tighten/delete classification, relocate-not-delete edits, and a committed JSONL telemetry ledger with a cross-cohort roll-up. Ships three surfaces — a weekly scheduled measurement that keeps the series accumulating, an installable `PostToolUse` write guard, and a review-time delta the `reviewing-code*` variants call automatically |

## Structure

```
skills/
  <skill-name>/
    SKILL.md          # Required: frontmatter + instructions
    scripts/          # Executable scripts
    references/       # Supplementary docs (loaded on demand)
```

## Usage

Point your agent at this repo's `skills/` directory. For Claude Code and similar tools, add a `<available_skills>` block to your system prompt or AGENTS.md using the [`skills-ref`](https://github.com/agentskills/agentskills/tree/main/skills-ref) CLI:

```bash
skills-ref to-prompt skills/reviewing-code skills/reviewing-architecture skills/shipping-work
```

## Consuming this repo

The recommended pattern for using these skills in your project is **git submodule + symlinks**:

```bash
# 1. Add as a submodule
git submodule add https://github.com/gregoryfoster/skills.git skills-vendor/gregoryfoster-skills

# 2. Symlink the skills you want — the whole directory, so everything under it
#    tracks upstream by construction. Vendoring file by file also works and is
#    in cohort use, but then any file committed as a REGULAR file silently
#    stops receiving updates: https://github.com/gregoryfoster/skills/issues/256
#    (relative paths assume skills-vendor/ is at the repo root)
mkdir -p skills
ln -s ../../skills-vendor/gregoryfoster-skills/skills/reviewing-code skills/reviewing-code
ln -s ../../skills-vendor/gregoryfoster-skills/skills/shipping-work skills/shipping-work

# 3. Install the doctor preflight (self-heals dangling symlinks in fresh
#    worktrees, shallow CI clones, etc., and reports a vendored file that
#    stopped tracking upstream)
bash skills-vendor/gregoryfoster-skills/skills/managing-skills/scripts/install-doctor.sh

# 4. Install the auto-refresh hook — OPTIONAL, but skipping it means the
#    submodule pointer only ever moves when somebody bumps it by hand.
#    Four of twelve audited consumers skipped it and sat on one commit for
#    over a week: https://github.com/gregoryfoster/skills/issues/167
bash skills-vendor/gregoryfoster-skills/skills/managing-skills/scripts/install-refresh.sh

# 5. Commit
git add .gitmodules skills-vendor/gregoryfoster-skills skills/ .skills/doctor.sh \
        .claude/hooks/skills-submodule-update.sh .claude/settings.json
git commit -m "feat: add gregoryfoster/skills submodule"
```

The hook needs **both** the symlink and the `.claude/settings.json` entry — Claude Code runs what `settings.json` names, so a symlink alone looks installed and refreshes nothing. `install-refresh.sh --check` reports both (exit 0 present, 3 missing — or installed as a copy where a symlink is possible).

Symlinked skills are auto-discovered by the agent framework. To override a global skill with project-specific behavior, replace the symlink with a committed directory of the same name.

See [`managing-skills`](skills/managing-skills/) for the full procedure.

## Project-level overrides

Projects can supersede any skill by placing a directory with the same name under their local `/skills/` folder. The local version is a complete replacement — see [AGENTS.md](AGENTS.md) for details.

## Spec

Follows the [Agent Skills specification](https://agentskills.io/specification). Validated with [`skills-ref`](https://github.com/agentskills/agentskills/tree/main/skills-ref).

## License

MIT
