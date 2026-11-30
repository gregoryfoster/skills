## Session 2026-11-24 — private-feature

One new CLI command in a private host repo. It reads an export from one private sibling, resolves identities through a second, and publishes records to a private site, using a private library released to a private package index. The host and three of its four siblings are private and this log is public, so this entry names mechanisms only. It was filed upstream as gregoryfoster/skills#714. The run closed 2026-11-24 (UTC). Findings are numbered F1 to F12 within this entry.

### Shape

- **Way in:** a design doc's Steps table plus an implementation plan. 9 children were filed at creation, with 7 cross-repo and in-repo waits.
- **Growth:** 31 children at close. 4 were added before the first live publish (a library bump split out, a package-index migration moved in from another epic). 22 came after it, filed at the operator's request as follow-ups to the first publish.
- **Check-ins:** 37 log entries, 2026-11-13 to 2026-11-24. The test baseline went from 6,010 to 7,266 collected.
- **Operator decisions recorded:** 19. **Claims corrected in place:** 7.
- **Coordinator writes:** 19 docs-only PRs amending the design after each child, each merged only on the operator's "merge PR N". Plus issues filed at the operator's request and relays to siblings with consent.
- **Live writes:** production only, each under a per-task operator exception. The operator ran several post-merge live steps themselves; the coordinator verified each by read-only probe.

### What was different

- **The exit criterion was met twice and extended twice.** The original one (first real publish) was met on day 5. The operator then added a tier of follow-ups. When those were done, they held the epic open for one upstream fix. The "exhausted epic" decision point came up as "met, then extended", and each extension was written beside the criterion with its date.
- **The run outlived several compactions of the coordinator's own context.** Each resumed from the epic body, the scan cursors and the host memory file alone, with nothing re-derived from the thread.
- **Most children adopted something upstream:** five library releases, two client releases, one package-index move. So the pre-flight was usually a changelog and public-API-record read across every release crossed, not only the target.

### Findings

**Verify**
- **F1. Re-derive the live state from a pure function at close.** The final check rendered the saved plan locally under the newly adopted library, and compared its hash with both the recorded hash and the live body's hash, from read-only GETs. That proved "unchanged" independently of the implementer's dry run.
- **F2. Run read-only production probes behind a guard.** Patch the HTTP session to raise on any non-GET before importing the host's services. That made "GET-only reads are fine" safe to run from the coordinator thread.
- **F3. An upstream release may be a tag with no release object.** `gh release view` said "not found" for a published version. Verify by the tag, the changelog at the tag, and the publish run.

**Harvest**
- **F4. A sibling's relay can land on the epic, not on the child the operator names.** The operator said "update posted on the child"; it was an epic comment. The scan's epic-comments cursor found it.
- **F5. A note addressed to a closed issue goes to whichever open issue inherited its subject,** with a line saying so.
- **F6. Check every review-finding number in the ship report has a disposition.** One report said "CR 5 below" and gave none. The implementer contract's "fix or record each finding" can fail silently.

**Hand-off**
- **F7. Measure a [stated] impact claim before the brief.** "The reference record is unaffected" came from a builder. The coordinator re-ran the shaping on the saved inputs with the upstream predicate copied verbatim, and counted 0 affected parts and 0 flipped flags, so the brief could promise no live write.
- **F8. A pre-flight can find the mirror of an upstream rule.** When a library changes a rule the host mirrors, the brief names the mirror, the predicate verbatim, the decision order, and what isn't persisted (so no plan fingerprint moves).
- **F9. A declined recommendation cost one line.** The operator declined the coordinator's recommendation on a numbering rule. It was recorded once, dated, on the child and in Boundary decisions, and the brief dropped that part of the scope.

**Tooling**
- **F10. The editor's lint caught a bare `#N` after a cross-repo ref on the same line,** which would read as the other repo's issue. Two siblings had issues with the same number as the host's; the host memory carries a "sibling #N ≠ host #N" line.
- **F11. A shared memory index was rewritten by another thread between read and edit.** Re-read immediately before an exact-string replace.
- **F12. The host's pre-commit hook runs the full suite, so a docs-only PR met an unrelated flaky test.** It was recorded in Measured state at once, and filed at close; a flake shouldn't wait for a theme.
