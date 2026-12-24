## Session 2026-12-24 — private-design

A new operator-facing surface in a private service, with the automatic passes that feed it. The host is private and this log is public, so this entry names mechanisms only. Findings are numbered 1 to 9 within this entry.

### Shape

- **Way in:** a design doc's slice table, approved by the operator the day the epic was created. 12 children were filed at creation.
- **Growth:** 29 lines at close, 25 of them done. 17 were slotted mid-run. Four children went through their own design and split into 20 grandchildren, kept on the parent's line and not as lines of their own.
- **Check-ins:** 32 log comments, 2026-12-03 to 12-24, the second coordinator's included.
- **Ending:** closed short of the exit criterion on the operator's decision. Three open children and one parked one went to the host's standing backlog epic.

### What was different

- **The exit criterion depended on a live event nobody on the project controls.** The code for most of the children it named was live within days. What stayed open was a check during a real event, which comes only when an outside party holds one and the operator schedules it.
- **One child's design was run by a second coordinator thread writing to the same epic.** Each of its log comments said "cursors not moved", and named the new issues it was leaving for the main thread. That one phrase kept two threads from skipping each other's window.
- **A measuring child came back with "no candidate clears the bar".** It stopped there, with the full table, and the later children waited. The operator restated the bar and the work shipped. The null result was the useful output.

### Findings

**Live events**

1. **A brief posted minutes before a live event isn't a plan for it.** The brief went up shortly before the one event in the window, and the event ran and ended with nobody working the issue. The access log gave part of the measurement back: request counts, but not latency or anything that needed a write.
   - **Candidate:** when a done-when needs a live event, the brief names who is present, and is posted a check-in ahead.
2. **Checks owed to the same event scatter across closed children.** Nine children, most of them already ticked, each owed one, recorded on their own issues and in log comments. They became one ordered runbook only at close: set up, read-only checks, writes that need a go, checks afterwards, what closes what. It should have existed from the second debt on. close-out.md asks for this for the operator's final child; it applies as soon as two debts share an event.
3. **Trace the event's default configuration before relying on it.** The host's normal way of scheduling an event would have left out the stage that the owed checks were about. The runbook now lists the set-up first.
4. **An outside event's time is a reading, not a fact.** The next candidate moved by four hours between check-ins. The runbook says to read it again on the day.

**The coordinator's own claims**

5. **A gate can already be met by evidence on file.** One child was held for the next live event although the last one had met its condition, and the note saying so was already on a sibling issue. Before writing "waits on X", search for whether X has happened.
6. **A count in a brief treated "nobody" as a somebody.** The coordinator's measurement counted unassigned items as changes between owners, so it overstated how often the problem occurred. The implementer's recount found it. The brief was corrected at its top. When a brief's number sizes the work, say how nulls were counted.

**Handing on**

7. **Check the receiving epic's own debts against what happened during your run.** Its last check-in was three weeks old. Three live events since one of its open checks was written had met most of it, two of them before that last check-in, and this thread could measure it in a minute. One part could no longer be read, because the service's log had rotated past those events. A debt whose evidence expires needs its reading before the retention runs out, whoever holds it.
8. **A park trigger that counts something needs to say what makes the count grow.** The parked child waits for about 50 decisions, at 11 today. The setting that would produce them is off by default, so the trigger may never fire by itself. The parking note says that, and whose call the setting is.
9. **Live isn't published.** A version was deployed and verified while its client package had no tag, and a session in another repo was waiting for that package. The verify recipe covered the deploy only. For a host that ships both, it needs a line for each. That session was also told, at close, who its new contact is.

### Scripts

- **`scan.sh`** gave the empty re-scan the close depends on, and was run again just before the final write.
- **`epic-edit.sh`** did the whole final body in one call: open lines turned into "moved to" lines, the operator's decision beside the exit criterion, the header, and the log comment.
- **Hand-over order that worked:** the parking note, the runbook, the hand-off comment on the receiving epic, pointers on the moved children, the final body, the summary, then the close. Each step links the ones before it, so no link had to be patched afterwards.

*Note on landing (#864):* findings 1, 2, 4, 5, 7 and 9 are promoted, each with a second run: see [process-log.md](../../process-log.md). 3, 6 and 8 have one run.
