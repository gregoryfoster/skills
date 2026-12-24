## Session 2026-12-23 — CannObserv/address-validator#483

A cross-repo epic created from an assessment issue: join one host to a sibling repo's operator patch cycles. It ran from 2026-12-16 to 12-23, and was then handed to the host's standing epic coordinator with every host-side build merged. The exit criterion, a first real cycle, is still ahead.

### Shape
- **Way in:** an assessment's follow-up issues, adopted onto the template.
- **Children:** 8 at creation (5 host, 1 skills, 2 sibling), 2 slotted. The first carried a skills change back to the host; the second came from the epic's own onboarding steps.
- **Parallelism:** one thread per repo's VM, with briefs as issue comments and 4–8 line kickoff prompts.

### Findings
1. **A follow-up about paths needs the rendered unit, not the design.** A `For #N` note told a release-move issue that a skill-rendered timer "adds no checkout path". `systemctl cat` showed it running from the checkout. It stood for six days, and was found only because the next unit had the same shape.
2. **A brief that predicts an upstream interface goes stale when that interface ships.** The sibling's brief assumed the operator would parse a log and pass a flag. The skill shipped a knob pattern and a plan directive instead. The sibling's coordinator found it first. Re-read every brief that names an upstream child when that child closes.
3. **"The live release" is a reading with a time.** The coordinator named the previous release's skills pin as live in a verification record, about 13 hours after it had changed. Re-read the pin in the check-in that quotes it.
4. **Steps written only in the epic's body can be a child nobody has filed.** Three host steps sat in an "Onboarding steps" list until every filed child was done. Turn such steps into an issue when their blocker is filed, not when it clears.
5. **A dated window the coordinator noted passed with no run,** and the check meant to page read `ok`, correctly, because the cadence rule didn't count that window. A date in the log isn't a watch: give it an owner or a scheduled check.
6. **A hand-over to another epic's coordinator needs one record.** The runbook went into this epic's body, and the receiving epic got a pointer, the dates, its own stale header lines, and which new issues are its to rank. The old thread's scheduled check was cancelled, so two coordinators can't act on one trigger.
7. **Run read-only checks read-only.** The coordinator ran a repair script as a check in the deploy checkout, and it rewrote committed links. It was reverted in the same turn.

### Scripts
- **`verify-ci.sh` false negative:** `incomplete`, "gate never ran", for a head whose own rows held a passing `gate` (CannObserv/address-validator, `f46626b`). It was a merged pull request's head, which has no push run; it is now judged by its `pull_request` run (gregoryfoster/skills#863).
- **`epic-edit.sh` and `comment.sh` caught** five bad refs: three short, one bare after a qualified ref, and one above the repo's highest number. They also refused a compact link whose URL named the wrong issue.

*Note on landing (#859):* findings 2 to 7 are promoted, each with a second run: see [process-log.md](../../process-log.md). 1 has one run.
