# Triage

Every candidate goes through this checklist before anything is deleted or
allowlisted. A candidate that fails a step is not dead, or not yet.

## The checklist

1. **Search every non-Python file for the name as text.** Search for
   `rg -w '<name>' -g '!*.py'` (word match), and its dotted path
   `rg -F 'pkg.mod.<name>'`. Look in:
   - JSON, YAML and TOML (logging config, `[project.scripts]`);
   - systemd units and shell scripts;
   - dbt models and SQL;
   - templates and front-end code.

   A hit there is a caller vulture can't see. Allowlist the name, naming the
   file in the reason ([false-positives.md](false-positives.md)).
2. **A docstring or Markdown mention isn't a caller.** Prose about a function
   doesn't keep it alive. Fix the prose when the function goes.
3. **A caller only in tests isn't a caller.** Delete the symbol, and delete
   the tests that exist only for it. A test that also covers live code loses
   only the assertions about the deleted symbol.
4. **A deliberate keep is allowlisted with its reason.** Examples: a public
   API for another repo, a hook a framework calls, a function kept for a
   migration that runs once. The reason says who calls it, or why it stays
   uncalled. `# keep` is not a reason.
5. **Delete, then re-run until nothing new appears.** vulture sees a cascade
   one level per run. A helper whose only caller was the function you just
   deleted appears on the next scan.
6. **Update the module docs.** Module docstrings, `docs/` pages and AGENTS.md
   sections that describe the deleted code as live are now wrong.

`--attribute`'s `likely_orphaned_by` names the newest commit that changed how
often the name appears outside its defining file. That is usually the change
that removed the last caller, and so the PR to ask whether the removal was
deliberate. Because the pickaxe also matches comments and docs, treat it as a
lead, not proof.

## The tracking issue

One open issue per repo tracks the sweep, so each sweep starts where the last
one stopped. It's found by a body marker, never by its title:

```bash
gh api "repos/{owner}/{repo}/issues?state=open&per_page=100" --paginate \
  --jq '.[] | select(.pull_request | not) | select(.body // "" | contains("<!-- pruning-dead-code:tracking -->")) | .number'
```

- **None:** create one with the marker as the body's first line.
- **More than one:** stop and ask which one to keep.

Each sweep rewrites the body in full, as one table:

```markdown
<!-- pruning-dead-code:tracking -->
Dead-code candidates from `scan.sh --json --attribute`, swept YYYY-MM-DD at <sha>.

| Symbol | File:line | Kind | Likely orphaned by | Triage |
|---|---|---|---|---|
| `orphan` | `src/pkg/app.py:41` | function | abc1234 | deleted in #NN |
| `ULIDType.process_bind_param` | `src/pkg/db/ulid.py:12` | method | — | allowlisted: ORM hook |
| `old_export` | `src/pkg/io.py:88` | function | def5678 | open |
```

Write the body through REST, from a file, never with `gh issue edit`. Below
gh v2.78.0, `gh issue edit` fails on the deprecated-projects GraphQL field
(see the `using-github-cli` skill). REST works on every version:

```bash
gh api -X PATCH "repos/{owner}/{repo}/issues/<N>" -F body=@tracking-body.md
```

Close the issue when its table has no `open` rows. The next sweep that finds a
candidate opens a new one.
